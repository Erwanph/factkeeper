"""The FastAPI application: REST for programs, MCP for agents, and two health checks."""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from urllib.parse import urlsplit
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.trustedhost import TrustedHostMiddleware

from factkeeper import __version__, health, mcp_tools
from factkeeper.accounts import Site
from factkeeper.api import memory, people
from factkeeper.config import Settings
from factkeeper.contract import Proposal
from factkeeper.db.engine import make_engine
from factkeeper.embedding import Embedder, OnnxEmbedder
from factkeeper.errors import NotAllowed, Refused
from factkeeper.llm import OpenRouter
from factkeeper.memory.caller import Caller
from factkeeper.people import People
from factkeeper.service import Service

log = structlog.get_logger(__name__)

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
    service = Service(
        engine,
        embedder,
        settings.open_workspace,
        open_scopes,
        model_for or (lambda workspace, run: OpenRouter(settings, engine, run, workspace)),
    )
    tools = mcp_tools.build(lambda context: InProcess(service, context))
    # One host check for the whole service, further down, instead of a second one with its own list.
    no_check = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    over_http = tools.streamable_http_app(
        streamable_http_path="/",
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
    )
    app.include_router(memory.router)
    app.include_router(people.router)
    app.mount("/mcp", over_http)
    app.exception_handler(Refused)(explain)
    allowed = settings.allowed_hosts.split(",")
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
        self._headers = context.headers or {}

    def _caller(self) -> Caller:
        caller = self._service.caller(
            self._headers.get("authorization"), self._headers.get("user-agent")
        )
        return Caller(caller.workspace_id, caller.scopes, "mcp", caller.client, caller.token_id)

    def recall(self, query: str, budget: int, scope: str | None, as_of: date | None) -> str:
        return self._service.recall(self._caller(), query, budget, scope, as_of).text

    def open_source(self, handle: str, budget: int) -> str:
        return self._service.open_source(self._caller(), handle, budget).text

    def propose_fact(self, proposal: Proposal) -> str:
        return self._service.propose(self._caller(), proposal).text

    def history(self, about: str, budget: int) -> str:
        return self._service.history(self._caller(), about, budget).text

    def list_scopes(self) -> str:
        return mcp_tools.scopes_in_words(
            (scope.name, scope.documents, f"{scope.synced_at:%Y-%m-%d}" if scope.synced_at else "")
            for scope in self._service.scopes(self._caller())
        )


def explain(_: Request, error: Exception) -> JSONResponse:
    """A refusal as Problem Details (RFC 9457), with a hint about what to do next."""
    if not isinstance(error, Refused):
        raise error
    problem = {"title": type(error).__name__, "status": error.status, "detail": error.message}
    if error.hint:
        problem["hint"] = error.hint
    return JSONResponse(problem, error.status, media_type="application/problem+json")


def refuse_other_sites(
    allowed: list[str],
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    """Stop a page on another site from using this service through the visitor's browser."""

    async def check(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        if origin is not None and urlsplit(origin).hostname not in allowed:
            return explain(request, NotAllowed("Requests from this web page are not allowed."))
        return await call_next(request)

    return check


async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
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
