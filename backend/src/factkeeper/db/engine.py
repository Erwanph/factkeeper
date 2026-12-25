"""How Factkeeper connects to Postgres."""

from collections.abc import Iterator
from contextlib import contextmanager

import structlog
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session

from factkeeper.config import Settings
from factkeeper.errors import Unavailable

log = structlog.get_logger(__name__)


def make_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        # Neon and Cloud Run both drop idle connections. Test each one before using it.
        pool_pre_ping=True,
        # An error ends up in the log, and what somebody asked or wrote must not.
        hide_parameters=True,
        connect_args={
            # A Neon database that went to sleep needs a moment to wake up.
            "connect_timeout": 10,
            "application_name": "factkeeper",
            # Every day in the memory is a UTC day, however the database is set up. And compiling a
            # search first (jit) can take ten times as long as the search itself.
            "options": "-c timezone=UTC -c jit=off",
        },
    )


@contextmanager
def transaction(engine: Engine) -> Iterator[Session]:
    """What is read in here can still be used after the end."""
    try:
        with Session(engine, expire_on_commit=False) as session, session.begin():
            yield session
    except (OperationalError, TimeoutError) as error:
        # The driver's message names the host and the user, so it goes to the log only.
        log.warning("the database gave no answer", error=str(getattr(error, "orig", error)))
        raise Unavailable("The database gives no answer.", "Try it again in a moment.") from error
