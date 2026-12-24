"""The command line keeps its promises to agents: clean JSON, stable exit codes, no prompts."""

import json
from collections.abc import Callable

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from factkeeper import __version__
from factkeeper.cli import ExitCode, app
from factkeeper.config import Settings

UNREACHABLE = Settings(database_url=SecretStr("postgresql+psycopg://a:secret@127.0.0.1:1/x"))
UsesDatabase = Callable[[Settings], None]

runner = CliRunner()


def test_a_new_database_goes_from_not_ready_to_ready(
    empty_database: Settings, cli_database: UsesDatabase
) -> None:
    cli_database(empty_database)

    before = runner.invoke(app, ["doctor", "--json"])
    assert before.exit_code == ExitCode.NOT_READY
    states = {check["name"]: check["state"] for check in json.loads(before.stdout)["checks"]}
    assert states == {"database": "ok", "vector": "failed", "schema": "skipped"}

    first = runner.invoke(app, ["init", "--json"])
    assert first.exit_code == ExitCode.OK
    created = json.loads(first.stdout)
    assert created["previous_revision"] is None

    again = runner.invoke(app, ["init", "--json"])
    assert json.loads(again.stdout)["previous_revision"] == created["revision"]

    after = runner.invoke(app, ["doctor", "--json"])
    assert after.exit_code == ExitCode.OK
    assert json.loads(after.stdout)["ready"] is True


@pytest.mark.parametrize("command", ["init", "doctor"])
def test_an_unreachable_database_is_explained_without_leaking_the_password(
    command: str, cli_database: UsesDatabase
) -> None:
    cli_database(UNREACHABLE)
    result = runner.invoke(app, [command, "--json"])
    assert result.exit_code == ExitCode.NOT_READY
    # Only stdout has to be JSON. The log line that names the cause goes to stderr.
    first_check = json.loads(result.stdout)["checks"][0]
    assert first_check["state"] == "failed"
    assert "docker compose up -d db" in first_check["fix"]
    assert "secret" not in result.output


def test_people_get_readable_lines(database: Settings, cli_database: UsesDatabase) -> None:
    cli_database(database)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == ExitCode.OK
    assert [line.split()[:2] for line in result.stdout.splitlines()] == [
        ["ok", "database"],
        ["ok", "vector"],
        ["ok", "schema"],
    ]


def test_version() -> None:
    assert runner.invoke(app, ["--version"]).stdout.strip() == __version__


def test_a_wrong_option_is_a_usage_error() -> None:
    assert runner.invoke(app, ["doctor", "--nope"]).exit_code == ExitCode.USAGE
