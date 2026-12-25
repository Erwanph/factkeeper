"""The health endpoints tell a load balancer the truth."""

import json
import socket
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from factkeeper import logs
from factkeeper.api import openapi
from factkeeper.api.app import create_app
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from helpers import TopicEmbedder


def connect(app: FastAPI) -> TestClient:
    """The service only answers to names it knows, and the test client's own is not one."""
    return TestClient(app, base_url="http://localhost")


UNREACHABLE = Settings(database_url=SecretStr("postgresql+psycopg://a:secret@127.0.0.1:1/x"))


def test_ready_when_the_database_is_migrated(database: Settings) -> None:
    with connect(create_app(database, TopicEmbedder())) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["ready"] is True


def test_not_ready_before_migration(empty_database: Settings) -> None:
    with connect(create_app(empty_database, TopicEmbedder())) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][1]["fix"] == "Run `factkeeper init`."


@pytest.mark.parametrize(("revision", "status"), [("0001", 503), ("9999", 200)])
def test_it_works_with_newer_tables_and_not_with_older_ones(
    empty_database: Settings, revision: str, status: int
) -> None:
    """During a deployment the tables are upgraded first. The version before has to live with it."""
    engine = make_engine(empty_database)
    migrate.upgrade(engine)
    with engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = :it"), {"it": revision})
    engine.dispose()
    with connect(create_app(empty_database, TopicEmbedder())) as client:
        assert client.get("/health/ready").status_code == status


def test_strangers_hear_that_it_works_and_nothing_else(database: Settings) -> None:
    public = database.model_copy(update={"web_origin": "https://memory.example.org"})
    with connect(create_app(public, TopicEmbedder())) as client:
        report = client.get("/health/ready").json()
    states = {check["name"]: check["state"] for check in report["checks"]}
    assert states == {"database": "ok", "vector": "ok", "schema": "ok"}
    assert {report["version"], *(check["detail"] for check in report["checks"])} == {""}


def test_a_database_outage_does_not_look_like_a_dead_process() -> None:
    with connect(create_app(UNREACHABLE, TopicEmbedder())) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
    assert response.status_code == 503
    # The driver's error names the user and host. It must stay in the log.
    assert "127.0.0.1" not in response.text


def test_during_an_outage_everybody_hears_that_trying_again_may_help() -> None:
    with connect(create_app(UNREACHABLE, TopicEmbedder())) as client:
        for_programs = client.post("/v1/recall", json={"query": "Why Postgres?"})
        for_agents = client.post("/mcp", json={}, headers={"Authorization": "Bearer fk_x"})
    assert (for_programs.status_code, for_agents.status_code) == (503, 503)
    assert for_programs.json()["hint"] == "Try it again in a moment."
    assert "Try it again in a moment." in for_agents.json()["error"]["message"]
    assert "127.0.0.1" not in for_programs.text + for_agents.text


def test_an_error_of_the_database_does_not_repeat_what_somebody_wrote(engine: Engine) -> None:
    with engine.connect() as connection, pytest.raises(DBAPIError) as raised:
        connection.execute(text("SELECT * FROM missing WHERE x = :x"), {"x": "a private question"})
    assert "private" not in str(raised.value)


def test_a_database_that_hangs_does_not_make_the_check_hang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factkeeper.api.app.READY_WITHIN_S", 0.2)
    # It accepts the connection and then says nothing.
    silent = socket.create_server(("127.0.0.1", 0))
    url = f"postgresql+psycopg://a:secret@127.0.0.1:{silent.getsockname()[1]}/x"
    with connect(create_app(Settings(database_url=SecretStr(url)), TopicEmbedder())) as client:
        response = client.get("/health/ready")
        silent.close()
    assert response.status_code == 503
    assert [(check["name"], check["state"]) for check in response.json()["checks"]] == [
        ("database", "failed"),
        ("vector", "skipped"),
        ("schema", "skipped"),
    ]
    assert response.json()["checks"][0]["detail"] == "no answer within 0.2 seconds"


def test_request_logs_leave_out_the_query_string(
    database: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    logs.configure("INFO", as_json=True)
    with connect(create_app(database, TopicEmbedder())) as client:
        response = client.get("/health/live?question=private")
    captured = capsys.readouterr()
    assert captured.out == ""
    # The test client logs its own requests too, so look at our logger only.
    lines = [json.loads(line) for line in captured.err.splitlines()]
    [ours] = [line for line in lines if line["logger"] == "factkeeper.api.app"]
    assert ours["request_id"] == response.headers["X-Request-ID"]
    assert ours["path"] == "/health/live"
    assert "private" not in json.dumps(ours)


def test_the_web_app_has_the_types_of_this_api() -> None:
    described = (Path(__file__).parents[2] / "frontend" / "openapi.json").read_text("utf-8")
    assert described == openapi.describe(), "Run `npm run types` in frontend/."
