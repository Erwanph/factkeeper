"""The command line keeps its promises to agents: clean JSON, stable exit codes, no prompts."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from factkeeper import __version__
from factkeeper.cli import ExitCode, app
from factkeeper.config import Settings
from passkey import Device

runner = CliRunner()


def use(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """Point the command line at a database, and at a port where no service listens."""
    monkeypatch.setenv("FACTKEEPER_DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("FACTKEEPER_URL", "http://127.0.0.1:1")


def test_a_new_database_goes_from_not_ready_to_ready(
    empty_database: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(monkeypatch, empty_database)

    before = runner.invoke(app, ["doctor", "--json"])
    assert before.exit_code == ExitCode.NOT_READY
    states = {check["name"]: check["state"] for check in json.loads(before.stdout)["checks"]}
    assert states == {
        "service": "failed",
        "database": "ok",
        "vector": "failed",
        "schema": "skipped",
    }

    first = runner.invoke(app, ["init", "--json"])
    assert first.exit_code == ExitCode.OK
    created = json.loads(first.stdout)
    assert created["previous_revision"] is None

    again = runner.invoke(app, ["init", "--json"])
    assert json.loads(again.stdout)["previous_revision"] == created["revision"]

    after = json.loads(runner.invoke(app, ["doctor", "--json"]).stdout)
    assert [check["state"] for check in after["checks"]] == ["failed", "ok", "ok", "ok"]


@pytest.mark.parametrize("command", ["init", "doctor"])
def test_an_unreachable_database_is_explained_without_leaking_the_password(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = SecretStr("postgresql+psycopg://a:secret@127.0.0.1:1/x")
    use(monkeypatch, Settings(database_url=url))
    result = runner.invoke(app, [command, "--json"])
    assert result.exit_code == ExitCode.NOT_READY
    # Only stdout has to be JSON. The log line that names the cause goes to stderr.
    checks = {check["name"]: check for check in json.loads(result.stdout)["checks"]}
    assert checks["database"]["state"] == "failed"
    assert "docker compose up -d db" in checks["database"]["fix"]
    assert "secret" not in result.output


def test_people_get_readable_lines(use_service: Settings) -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == ExitCode.OK
    assert [line.split()[:2] for line in result.stdout.splitlines()] == [
        ["ok", "service"],
        ["ok", "database"],
        ["ok", "vector"],
        ["ok", "schema"],
    ]


def test_a_folder_goes_in_and_a_cited_answer_comes_out(
    use_service: Settings, tmp_path: Path
) -> None:
    root = tmp_path / "Shop"
    root.mkdir()
    (root / "storage.md").write_text("# Storage\n\nWe picked Postgres.\n")
    (root / "leak.md").write_text("postgres://app:Zk3vQ9pL2xTr@db/app")  # gitleaks:allow

    added = runner.invoke(app, ["add", str(root)])
    assert added.exit_code == ExitCode.OK
    assert added.stdout == "shop: 1 new or changed, 0 unchanged\n"
    assert "not stored: leak.md" in added.stderr

    text = runner.invoke(app, ["recall", "which database?", "--scope", "shop"]).stdout
    assert text.startswith("shop: storage.md")
    answer = json.loads(runner.invoke(app, ["recall", "which database?", "--json"]).stdout)
    assert answer["text"] + "\n" == text
    handle = answer["items"][0]["handle"]
    assert runner.invoke(app, ["open", f"[{handle}]"]).stdout.startswith("shop: storage.md:1-3")

    (root / "storage.md").write_text("# Storage\n\nWe moved to another database.\n")
    synced = json.loads(runner.invoke(app, ["sync", "shop", "--json"]).stdout)
    assert synced["scopes"][0]["stored"] == 1
    assert "moved" in runner.invoke(app, ["recall", "database"]).stdout
    assert "shop" in runner.invoke(app, ["scopes"]).stdout


def test_a_pipe_gets_utf8_whatever_the_system_uses(use_service: Settings, tmp_path: Path) -> None:
    """An agent reads a pipe. On Windows that has an old code page, which has no arrow in it."""
    root = tmp_path / "bakery"
    root.mkdir()
    (root / "oven.md").write_text("The oven goes from 20 → 230 °C.\n", "utf-8")
    runner.invoke(app, ["add", str(root)])
    done = subprocess.run(
        [sys.executable, "-m", "factkeeper.cli", "recall", "oven", "--scope", "bakery"],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
    )
    assert done.returncode == ExitCode.OK, done.stderr.decode()
    assert "20 → 230 °C" in done.stdout.decode("utf-8")


def test_facts_go_from_a_document_to_an_answer(use_service: Settings, tmp_path: Path) -> None:
    root = tmp_path / "plant"
    root.mkdir()
    (root / "a.md").write_text("Billing runs on Oracle.\n")
    (root / "b.md").write_text("Billing runs on Postgres.\n")
    runner.invoke(app, ["add", str(root)])

    def run(*arguments: str) -> str:
        result = runner.invoke(app, list(arguments))
        assert result.exit_code == ExitCode.OK, result.output
        return result.stdout

    assert run("extract", "plant") == "1: 2 facts from 2 passages, 0 dropped, 0 passages left\n"
    # Nobody has said that the folder is theirs, so both facts wait for a person.
    listed = run("review").splitlines()
    assert [line.split("] ")[-1].split(" (")[0] for line in listed if line.startswith("[")] == [
        "Billing runs on Oracle",
        "Billing runs on Postgres",
    ]
    assert "  plant: a.md:1" in listed
    assert run("export") == ""

    # A person signs in, and approves both with one touch.
    laptop = Device()

    def post(path: str, session: str = "", **sent: Any) -> Any:
        headers = {"Factkeeper-Session": session} if session else {}
        answer = httpx.post(f"{use_service.url}/v1/{path}", json=sent, headers=headers)
        assert answer.is_success, answer.text
        return answer.json()

    passkey = laptop.create(post("join/ask", name="Rina"))
    session = post("join", credential=passkey, device="laptop")["token"]
    waiting = [line[1:].split("]")[0] for line in listed if line.startswith("[")]
    wanted = [{"decision": "approve", "fact": handle} for handle in waiting]
    asked = post("decisions/ask", session, decisions=wanted)
    done = post("decisions", session, credential=laptop.get(asked["options"]))
    assert [one["subject"] for one in done] == waiting
    assert run("review") == "Nothing is waiting.\n"
    checked = run("verify").splitlines()
    assert "Rina, 2 decisions in 1 signatures" in checked[0]
    assert checked[1:] == ["2 approved facts, 0 that a rule trusts", "Everything is signed."]
    unknown = runner.invoke(app, ["verify", "--key", "0000 0000 0000 0000"])
    assert unknown.exit_code == ExitCode.NOT_SIGNED
    assert "unknown key" in unknown.stderr

    assert run("recall", "database", "--scope", "plant").startswith("Facts that a person approved:")
    assert run("history", "billing").count("Billing runs on") == 2
    exported = [json.loads(line) for line in run("export", "--scope", "plant").splitlines()]
    assert [fact["quotes"][0]["path"] for fact in exported] == ["a.md", "b.md"]


def test_a_proposal_from_the_command_line_waits_too(use_service: Settings) -> None:
    fact = ["propose", "Oven", "bakes", "bread", "--evidence", "It does.", "--since", "2026-01-02"]
    proposed = json.loads(runner.invoke(app, [*fact, "--json"]).stdout)
    assert proposed["fact"]["trust"] == "waiting"
    assert proposed["fact"]["valid_from"] == "2026-01-02"


@pytest.mark.parametrize(
    ("arguments", "code", "says"),
    [
        (["open", "P999999"], ExitCode.REFUSED, "There is no passage"),
        (["open", "hello"], ExitCode.REFUSED, "is not a citation"),
        (["recall", "x", "--scope", "nope"], ExitCode.REFUSED, "no scope called"),
        (["sync", "nope"], ExitCode.REFUSED, "no scope called"),
        (["extract", "nope"], ExitCode.REFUSED, "no scope called"),
        (["history", "nope"], ExitCode.REFUSED, "No fact is about"),
        (["recall", ""], ExitCode.REFUSED, "query: "),
        (["recall", "x", "--budget", "5"], ExitCode.USAGE, "budget"),
        (["add", "does-not-exist"], ExitCode.USAGE, "does-not-exist"),
    ],
)
def test_a_refusal_says_why_and_has_its_own_exit_code(
    use_service: Settings, arguments: list[str], code: ExitCode, says: str
) -> None:
    result = runner.invoke(app, arguments)
    assert result.exit_code == code
    assert result.stdout == ""
    assert says in result.stderr


def test_a_service_that_is_not_running_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTKEEPER_URL", "http://127.0.0.1:1")
    result = runner.invoke(app, ["recall", "x", "--json"])
    assert result.exit_code == ExitCode.NOT_READY
    assert "docker compose up" in json.loads(result.stdout)["hint"]


def test_version() -> None:
    assert runner.invoke(app, ["--version"]).stdout.strip() == __version__


def test_a_wrong_option_is_a_usage_error() -> None:
    assert runner.invoke(app, ["doctor", "--nope"]).exit_code == ExitCode.USAGE
