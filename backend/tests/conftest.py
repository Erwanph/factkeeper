"""Tests run against a real Postgres, in databases they create and drop themselves.

The server is the one FACTKEEPER_DATABASE_URL points to: `docker compose up -d db` on a
laptop, a service container in CI. The database named in that URL is never touched.
"""

import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, delete, insert, make_url, text
from sqlalchemy.orm import Session

from factkeeper.api.app import create_app
from factkeeper.config import Settings
from factkeeper.db import migrate, rights
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Workspace
from factkeeper.llm import OpenRouter
from helpers import SimpleModel, TopicEmbedder

# A new checkout does not have the real model. This way no test needs it without anybody noticing.
os.environ["FACTKEEPER_MODEL_DIR"] = "no-model-in-tests"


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
            connection.execute(text(f"DROP ROLE IF EXISTS {name}_service"))
        admin.dispose()


def as_service(owner: Settings) -> Settings:
    """The settings of the running service: the same database, with the role that owns nothing."""
    url = make_url(owner.database_url.get_secret_value())
    role = f"{url.database}_service"
    password = f"{uuid4().hex}'%s"  # with characters that would break a careless statement
    engine = make_engine(owner)
    with engine.begin() as connection:
        rights.give(connection, role, password)
    engine.dispose()
    theirs = url.set(username=role, password=password).render_as_string(hide_password=False)
    return owner.model_copy(update={"database_url": SecretStr(theirs)})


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
def embedder() -> TopicEmbedder:
    return TopicEmbedder()


@contextmanager
def serve(app_at: Callable[[str], FastAPI]) -> Iterator[str]:
    """Run an app on a free port. It hears its own address first, because it tells it to others."""
    listener = socket.create_server(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app_at(url), log_config=None))
    thread = threading.Thread(target=server.run, args=([listener],))
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield url
    finally:
        server.should_exit = True
        thread.join()


@pytest.fixture(scope="module")
def service() -> Iterator[Settings]:
    """A running service with an empty memory. The settings are the ones its clients need."""
    with temporary_database() as settings:
        engine = make_engine(settings)
        migrate.upgrade(engine)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO workspaces (slug, name) VALUES ('default', 'x')"))
        engine.dispose()

        def model_for(workspace: int, run: str) -> OpenRouter:
            return SimpleModel().connect(calls, run, workspace)

        running = as_service(settings)
        calls = make_engine(running)
        with serve(lambda _: create_app(running, TopicEmbedder(), model_for)) as url:
            yield settings.model_copy(update={"url": url})
        calls.dispose()


@pytest.fixture
def use_service(service: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Point the command line at the running service."""
    monkeypatch.setenv("FACTKEEPER_URL", service.url)
    monkeypatch.setenv("FACTKEEPER_DATABASE_URL", service.database_url.get_secret_value())
    return service


@pytest.fixture
def settings(database: Settings, engine: Engine) -> Iterator[Settings]:
    """A workspace of its own, because what these requests do is not rolled back."""
    slug = f"people-{uuid4().hex}"
    with engine.begin() as connection:
        connection.execute(insert(Workspace).values(slug=slug, name=slug))
    yield database.model_copy(update={"open_workspace": slug})
    with engine.begin() as connection:
        connection.execute(delete(Workspace).where(Workspace.slug == slug))


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(as_service(settings), TopicEmbedder())
    with TestClient(app, base_url="http://localhost") as client:
        yield client
