"""The same memory behind two interfaces: as MCP tools, and as commands.

An agent that also has file tools asks the memory when it wants to. What it asks goes through a
running service, and through the real MCP server or the real command line. Both are described in the
same words, so nothing but the interface differs.
"""

import json
import os
import shlex
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import partial
from statistics import median
from typing import Any

import anyio
import uvicorn
from fastapi import FastAPI
from mcp.client import Client
from mcp_types import TextContent
from pydantic import SecretStr

from benchmark.arms import LOOPS, Interface
from benchmark.memory import WORKSPACE, Memory
from benchmark.projects import Tools, function, tool
from benchmark.questions import Question
from benchmark.results import Row
from factkeeper.api.app import create_app
from factkeeper.config import Settings

# How each MCP tool is written as a command. A parameter that is missing here is an option.
COMMANDS = {
    "recall": "recall QUERY",
    "open_source": "open HANDLE",
    "propose_fact": "propose SUBJECT RELATION OBJECT --evidence EVIDENCE",
    "history": "history ABOUT",
    "list_scopes": "scopes",
}
NAMES = {usage.split()[0] for usage in COMMANDS.values()}
SECONDS = 60


class OverMcp:
    def __init__(self, url: str) -> None:
        self._url = f"{url}/mcp"
        self.words, self.tools = anyio.run(self._connect)
        names = [one["function"]["name"] for one in self.tools]
        self.runs: Tools = {name: partial(self._call, name) for name in names}

    async def _connect(self) -> tuple[str, list[Any]]:
        """What the server says about itself. A client passes it on to its model."""
        async with Client(self._url) as client:
            listed = await client.list_tools()
            words = client.instructions or ""
        return words, [
            function(one.name, one.description or "", one.input_schema) for one in listed.tools
        ]

    def _call(self, name: str, /, **arguments: Any) -> str:
        async def call() -> str:
            async with Client(self._url) as client:
                result = await client.call_tool(name, arguments)
            return "\n".join(one.text for one in result.content if isinstance(one, TextContent))

        return anyio.run(call)


class OverCommands:
    def __init__(self, url: str, words: str, tools: Sequence[Any]) -> None:
        self.words = f"{words}\n\n{manual(tools)}"
        about = "Run one factkeeper command. There is no shell around it."
        self.tools = [tool("run_command", about, "command", command={"type": "string"})]
        self.runs: Tools = {"run_command": self._run}
        # The settings of this process hold the key for the model. The command gets none of them.
        others = {k: v for k, v in os.environ.items() if not k.startswith("FACTKEEPER_")}
        self._environment = others | {"FACTKEEPER_URL": url}

    def _run(self, command: str) -> str:
        """A model wrote this command, so it can start nothing else and reach no other folder."""
        program, *words = shlex.split(command) or [""]
        if program != "factkeeper" or not words or words[0] not in NAMES:
            return "Only the factkeeper commands of the manual can be run here."
        done = subprocess.run(
            [sys.executable, "-m", "factkeeper.cli", *words],
            env=self._environment,
            capture_output=True,
            encoding="utf-8",
            timeout=SECONDS,
        )
        return (done.stdout + done.stderr).strip()


def manual(tools: Sequence[Any]) -> str:
    """The commands in the words of the MCP tools, so that both agents are told the same."""
    lines = ["The memory is the command factkeeper:"]
    for one in (listed["function"] for listed in tools):
        usage = COMMANDS[one["name"]]
        lines += ["", f"factkeeper {usage}", f"  {one['description']}"]
        for name, about in one["parameters"].get("properties", {}).items():
            written = name.upper() if name.upper() in usage.split() else _option(name, about)
            lines.append(f"  {written}  {about.get('description', '')}".rstrip())
    return "\n".join(lines)


def _option(name: str, about: Mapping[str, Any]) -> str:
    is_day = any(kind.get("format") == "date" for kind in about.get("anyOf", []))
    example = " 2026-03-24" if is_day else f" {about['default']}" if about.get("default") else ""
    return f"--{name.replace('_', '-')}{example}"


def measure(memory: Memory, questions: Sequence[Question]) -> Row:
    """What does an interface cost before a model has said anything? And do both say the same?

    Every question is asked in both languages. The MCP client connects anew for each one, which a
    real one does once.
    """
    asked = [(one.project.name, words) for one in questions for words in (one.en, one.id)]
    with connected(memory) as ways:
        mcp, commands = (ways[arm] for arm in LOOPS)
        ask = {
            "A4-mcp": lambda scope, query: mcp.runs["recall"](query=query, scope=scope),
            "A4-cli": lambda scope, query: commands.runs["run_command"](
                command=shlex.join(["factkeeper", "recall", query, "--scope", scope])
            ),
        }
        found: Row = {"questions": len(asked)}
        texts = []
        for arm, way in ways.items():
            took, said = [], []
            for one in asked:
                started = time.perf_counter()
                said.append(ask[arm](*one).strip())
                took.append(time.perf_counter() - started)
            texts.append(said)
            found[arm] = {
                "tokens_of_words": memory.embedder.count(way.words),
                "tokens_of_tools": sum(memory.embedder.count(json.dumps(t)) for t in way.tools),
                "seconds_per_call": round(median(took), 2),
            }
    found["same_text"] = sum(a == b for a, b in zip(*texts, strict=True))
    return found


@contextmanager
def connected(memory: Memory, arms: Sequence[str] = LOOPS) -> Iterator[dict[str, Interface]]:
    """Start the service on the benchmark's memory, and connect to it in both ways.

    The other arms look into the memory directly and need no service.
    """
    if not set(arms) & set(LOOPS):
        yield {}
        return
    settings = Settings(
        database_url=SecretStr(memory.engine.url.render_as_string(hide_password=False)),
        open_workspace=WORKSPACE,
        # An agent that could propose facts would change what the next one finds.
        open_scopes="recall",
        open_per_minute=0,
        oauth_issuer=None,
        allowed_hosts="127.0.0.1",
    )
    with serve(lambda _: create_app(settings, memory.embedder)) as url:
        mcp = OverMcp(url)
        yield {"A4-mcp": mcp, "A4-cli": OverCommands(url, mcp.words, mcp.tools)}


@contextmanager
def serve(app_at: Callable[[str], FastAPI]) -> Iterator[str]:
    """Run an app on a free port. It hears its own address first, because it tells it to others."""
    listener = socket.create_server(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app_at(url), log_config=None))
    thread = threading.Thread(target=server.run, args=([listener],))
    thread.start()
    while thread.is_alive() and not server.started:
        time.sleep(0.01)
    try:
        yield url
    finally:
        server.should_exit = True
        thread.join()
