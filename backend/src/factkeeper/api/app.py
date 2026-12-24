"""The FastAPI application."""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response, status

from factkeeper import __version__, health
from factkeeper.config import Settings
from factkeeper.db.engine import make_engine

log = structlog.get_logger(__name__)

# Shorter than the 5 seconds the web app waits, so that it hears which check failed. The driver's
# own timeout is no help: it leaves out the host name lookup, measured at up to 7 seconds.
READY_WITHIN_S = 3.0


def create_app(settings: Settings | None = None) -> FastAPI:
    engine = make_engine(settings or Settings())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Factkeeper", version=__version__, lifespan=lifespan)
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
        return report

    return app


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
