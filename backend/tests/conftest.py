"""Tests run against a real Postgres, in databases they create and drop themselves.

The server is the one FACTKEEPER_DATABASE_URL points to: `docker compose up -d db` on a
laptop, a service container in CI. The database named in that URL is never touched.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine


@contextmanager
def temporary_database() -> Iterator[Settings]:
    server = make_url(Settings().database_url.get_secret_value())
    name = f"factkeeper_test_{uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        url = server.set(database=name).render_as_string(hide_password=False)
        yield Settings(database_url=SecretStr(url))
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture
def empty_database() -> Iterator[Settings]:
    """A database nobody has migrated yet."""
    with temporary_database() as settings:
        yield settings


@pytest.fixture(scope="session")
def database() -> Iterator[Settings]:
    """A migrated database, shared by every test that cleans up after itself."""
    with temporary_database() as settings:
        engine = make_engine(settings)
        migrate.upgrade(engine)
        engine.dispose()
        yield settings


@pytest.fixture(scope="session")
def engine(database: Settings) -> Iterator[Engine]:
    engine = make_engine(database)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """A session whose work is always rolled back."""
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()


@pytest.fixture
def cli_database(monkeypatch: pytest.MonkeyPatch) -> Callable[[Settings], None]:
    """Point the command line at a test database."""

    def use(settings: Settings) -> None:
        monkeypatch.setenv("FACTKEEPER_DATABASE_URL", settings.database_url.get_secret_value())

    return use
