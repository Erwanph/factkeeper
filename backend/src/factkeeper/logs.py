"""One log format for our own code and for libraries such as Uvicorn and Alembic."""

import logging
import sys

import structlog


def configure(level: str, *, as_json: bool) -> None:
    """Send every log line to stderr.

    Stdout belongs to the caller: `--json` output and, later, the MCP stdio protocol would
    both break if a log line landed there.
    """
    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    renderer: structlog.typing.Processor
    if as_json:
        shared.append(structlog.processors.format_exc_info)
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
    )
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(foreign_pre_chain=shared, processor=renderer)
    )
    logging.basicConfig(handlers=[handler], level=level, force=True)
    # Alembic describes its connection at INFO every time the readiness check reads the revision.
    logging.getLogger("alembic.runtime.migration").setLevel("WARNING")
