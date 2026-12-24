"""How Factkeeper connects to Postgres."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from factkeeper.config import Settings


def make_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        # Neon and Cloud Run both drop idle connections. Test each one before using it.
        pool_pre_ping=True,
        # A Neon database that went to sleep needs a moment to wake up.
        connect_args={"connect_timeout": 10, "application_name": "factkeeper"},
    )


@contextmanager
def transaction(engine: Engine) -> Iterator[Session]:
    """What is read in here can still be used after the end."""
    with Session(engine, expire_on_commit=False) as session, session.begin():
        yield session
