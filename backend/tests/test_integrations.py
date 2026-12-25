"""What others build on: the LangChain package against a real service, and the skill for agents."""

import asyncio
import os
import re
import shlex
import subprocess
from datetime import date
from hashlib import sha256
from pathlib import Path

import httpx2 as httpx
from typer.main import get_command

from benchmark.interfaces import serve
from conftest import as_service
from factkeeper import mcp_tools
from factkeeper.api.app import create_app
from factkeeper.cli import ExitCode, app
from factkeeper.client.http import Client
from factkeeper.config import Settings
from factkeeper.contract import Proposal
from factkeeper.memory import recall
from helpers import TopicEmbedder
from test_people import Browser

ROOT = Path(__file__).parents[2]
LANGCHAIN = ROOT / "integrations" / "langchain"
SKILL = ROOT / "skills" / "factkeeper-memory" / "SKILL.md"
NOTES = {
    "choice.md": "We picked Postgres as the database.",
    "before.md": "The database was Oracle before.",
    "limits.md": "Every SQL query has a time limit.",
    "backup.md": "The database has a backup every night.",
}


def test_the_langchain_package_works_with_a_real_service(settings: Settings) -> None:
    running = as_service(settings)
    with (
        serve(lambda _: create_app(running, TopicEmbedder())) as url,
        httpx.Client(base_url=url) as web,
        Client(settings.model_copy(update={"url": url}), "cli") as agent,
    ):
        listed = [
            {"path": path, "sha256": sha256(body.encode()).hexdigest()}
            for path, body in NOTES.items()
        ]
        for path in agent.plan_sync("shop", "file:///shop", listed)["wanted"]:
            agent.store_document("shop", path, NOTES[path], date(2026, 3, 4))
        said = "Billing runs on the Postgres database since today."
        proposed = agent.propose(Proposal("Billing", "runs on", "Postgres database", said, "shop"))
        Browser(web, "Rina").decide("approve", fact=proposed["fact"]["handle"])

        env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
        done = subprocess.run(
            ["uv", "run", "--locked", "pytest"],
            cwd=LANGCHAIN,
            env=env | {"FACTKEEPER_URL": url},
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr


def test_the_skill_describes_what_is_really_there() -> None:
    skill = SKILL.read_text("utf-8")
    assert len(skill.splitlines()) < 150
    assert f"name: {SKILL.parent.name}\n" in skill

    server = mcp_tools.build(lambda _: NotImplemented)
    tools = {tool.name: tool.input_schema for tool in asyncio.run(server.list_tools())}
    table = dict(re.findall(r"^\| [^|]+ \| `(\w+)` \| `factkeeper ([^`]+)` \|$", skill, re.M))
    assert table.keys() == tools.keys()
    commands = get_command(app).commands  # type: ignore[attr-defined]
    for example in table.values():
        name, *arguments = shlex.split(example)
        commands[name].make_context(name, arguments)  # refuses wrong arguments, runs nothing

    # Every name in the text is a tool or a setting of one, and every mark is one that agents see.
    settings = {name for schema in tools.values() for name in schema["properties"]}
    marks = {"unverified", "now:", "but:"}
    assert set(re.findall(r"`([a-z_:]+)`", skill)) - marks <= tools.keys() | settings
    assert "unverified" in recall.in_brackets(None, "imported")
    assert '"Nothing relevant found" means' in skill
    assert recall._nothing(None, None).startswith("Nothing relevant found")
    assert f"{ExitCode.NOT_READY} when the service" in skill
    assert f"{ExitCode.REFUSED} when it refused" in skill
