"""The FastAPI application: REST for programs, MCP for agents, and two health checks."""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Route

from factkeeper import __version__, health, mcp_tools
from factkeeper.accounts import Site
from factkeeper.api import memory, people
from factkeeper.api.door import Door, signpost, signpost_url
from factkeeper.config import Settings
from factkeeper.contract import Proposal
from factkeeper.db.engine import make_engine
from factkeeper.embedding import Embedder, OnnxEmbedder
from factkeeper.errors import NotAllowed, Refused, TooMany
from factkeeper.identity import IdentityProvider
from factkeeper.llm import OpenRouter
from factkeeper.memory.caller import Caller
from factkeeper.people import People
from factkeeper.service import Service

log = structlog.get_logger(__name__)

type Next = Callable[[Request], Awaitable[Response]]
type Middleware = Callable[[Request, Next], Awaitable[Response]]

# Shorter than the 5 seconds the web app waits, so that it hears which check failed. The driver's
# own timeout is no help: it leaves out the host name lookup, measured at up to 7 seconds.
READY_WITHIN_S = 3.0


def create_app(
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    model_for: Callable[[int, str], OpenRouter] | None = None,
) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings)
    embedder = embedder or OnnxEmbedder(settings.model_dir)
    open_scopes = frozenset(scope for scope in settings.open_scopes.split(",") if scope)
    address = f"{settings.public_url.rstrip('/')}/mcp"
    provider = IdentityProvider(settings.oauth_issuer, address) if settings.oauth_issuer else None
    service = Service(
        engine,
        embedder,
        settings.open_workspace,
        open_scopes,
        model_for or (lambda workspace, run: OpenRouter(settings, engine, run, workspace)),
        provider,
    )
    tools = mcp_tools.build(lambda context: InProcess(service, context))
    # One host check for the whole service, further down, instead of a second one with its own list.
    no_check = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    over_http = tools.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=no_check,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with tools.session_manager.run():
            yield
        engine.dispose()

    app = FastAPI(title="Factkeeper", version=__version__, lifespan=lifespan)
    app.state.service = service
    site = Site(settings.web_origin)
    app.state.people = People(
        engine,
        embedder,
        site,
        settings.open_workspace,
        public_url=settings.public_url,
        open_scopes=open_scopes,
        issuer=settings.oauth_issuer,
    )
    app.include_router(memory.router)
    app.include_router(people.router)
    # A route and not a mount, which would send everybody on to "/mcp/" first. Behind a proxy that
    # address would start with http://, and a client does not take its token along to there.
    app.router.routes.append(Route("/mcp", Door(over_http, service, address)))
    if provider:
        page = signpost(address, provider.issuer)
        app.get(urlsplit(signpost_url(address)).path, include_in_schema=False)(lambda: page)
    app.exception_handler(Refused)(explain)
    allowed = settings.allowed_hosts.split(",")
    if settings.open_per_minute:
        app.middleware("http")(limit_strangers(settings.open_per_minute))
    app.middleware("http")(refuse_other_sites(allowed))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)
    app.middleware("http")(log_request)

    # Neither path ends in z. Cloud Run, where this will be deployed, reserves some that do.
    @app.get("/health/live")
    def live() -> dict[str, str]:
        """The process answers. Leaves the database out, so an outage there causes no restart."""
        return {"status": "ok"}

    @app.get("/health/ready", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {}})
    async def ready(response: Response) -> health.Report:
        """Everything a request needs is in place. Answers 503 when something is not."""
        try:
            checks = asyncio.to_thread(health.run_checks, engine)
            report = await asyncio.wait_for(checks, READY_WITHIN_S)
        except TimeoutError:
            report = health.no_answer(READY_WITHIN_S)
        if not report.ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return health.for_strangers(report) if site.is_public else report

    return app


class InProcess:
    """The MCP tools when they run inside this process."""

    def __init__(self, service: Service, context: Context) -> None:
        self._service = service
        request: Any = context.request_context.request
        self._caller: Caller = request.state.caller  # from the door

    def recall(self, query: str, budget: int, scope: str | None, as_of: date | None) -> str:
        return self._service.recall(self._caller, query, budget, scope, as_of).text

    def open_source(self, handle: str, budget: int) -> str:
        return self._service.open_source(self._caller, handle, budget).text

    def propose_fact(self, proposal: Proposal) -> str:
        return self._service.propose(self._caller, proposal).text

    def history(self, about: str, budget: int) -> str:
        return self._service.history(self._caller, about, budget).text

    def list_scopes(self) -> str:
        return mcp_tools.scopes_in_words(
            (scope.name, scope.documents, f"{scope.synced_at:%Y-%m-%d}" if scope.synced_at else "")
            for scope in self._service.scopes(self._caller)
        )


def explain(_: Request, error: Exception) -> JSONResponse:
    """A refusal as Problem Details (RFC 9457), with a hint about what to do next."""
    if not isinstance(error, Refused):
        raise error
    problem = {"title": type(error).__name__, "status": error.status, "detail": error.message}
    if error.hint:
        problem["hint"] = error.hint
    return JSONResponse(problem, error.status, media_type="application/problem+json")


def limit_strangers(per_minute: int) -> Middleware:
    """Whoever shows neither a token nor a session shares this many requests with all the others.

    What takes work is open to nobody else, because a wrong token costs no more than one look into
    the database. So this keeps the bill small. It does not stop somebody who wants to block the
    others, which is a task for the platform in front.
    """
    minute, used = 0, 0

    async def check(request: Request, call_next: Next) -> Response:
        nonlocal minute, used
        known = "authorization" in request.headers or "factkeeper-session" in request.headers
        if known or request.url.path.startswith("/health/"):
            return await call_next(request)
        now, second = divmod(int(time.time()), 60)
        if now != minute:
            minute, used = now, 0
        used += 1
        if used <= per_minute:
            return await call_next(request)
        busy = TooMany("Too many people are asking right now.", "Try again in a minute.")
        response = explain(request, busy)
        response.headers["Retry-After"] = str(60 - second)
        return response

    return check


def refuse_other_sites(allowed: list[str]) -> Middleware:
    """Stop a page on another site from using this service through the visitor's browser."""

    async def check(request: Request, call_next: Next) -> Response:
        origin = request.headers.get("origin")
        if origin is not None and urlsplit(origin).hostname not in allowed:
            return explain(request, NotAllowed("Requests from this web page are not allowed."))
        return await call_next(request)

    return check


async def log_request(request: Request, call_next: Next) -> Response:
    """Log one line per request. The query string is left out, because it can hold a question."""
    request_id = uuid4().hex
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    started = time.perf_counter()
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    try:
        response = await call_next(request)
        status_code = response.status_code
    finally:
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=status_code,
            ms=round((time.perf_counter() - started) * 1000, 1),
        )
    response.headers["X-Request-ID"] = request_id
    return response
