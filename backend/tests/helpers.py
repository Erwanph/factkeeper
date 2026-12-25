"""What several test files need: a memory with short names, and a stand-in for the model."""

import hashlib
import json
import re
from collections.abc import Sequence
from datetime import date
from typing import Any

import httpx2 as httpx
import numpy as np
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from factkeeper.config import Settings
from factkeeper.db.models import EMBEDDING_WIDTH, Member, Workspace
from factkeeper.llm import OpenRouter
from factkeeper.memory import recall, sync
from factkeeper.memory.caller import Caller
from passkey import unsigned


class TopicEmbedder:
    """Stands in for the model. Two texts mean the same when they are about the same topic."""

    TOPICS = (
        {"database", "postgres", "basis", "sql"},
        {"bread", "oven", "roti"},
        {"login", "password", "masuk"},
        {"deploy", "release", "rilis"},
    )

    def count(self, text: str) -> int:
        return len(re.findall(r"\w+|[^\w\s]", text))

    def encode(self, texts: Sequence[str]) -> list[np.ndarray]:
        vectors = []
        for one in texts:
            words = set(re.findall(r"\w+", one.lower()))
            vector = np.zeros(EMBEDDING_WIDTH, np.float32)
            for position, topic in enumerate(self.TOPICS):
                vector[position] = len(words & topic)
            if not vector.any():
                vector[-1] = 1
            vectors.append(vector / np.linalg.norm(vector))
        return vectors


class Memory:
    """One workspace, with short names for the calls under test."""

    def __init__(self, session: Session, slug: str) -> None:
        self.session = session
        self.embedder = TopicEmbedder()
        workspace = Workspace(slug=slug, name=slug)
        session.add(workspace)
        session.flush()
        self.id = workspace.id
        self.caller = Caller(self.id, frozenset({"recall", "propose"}), "cli", "pytest")
        self.person = Member(workspace_id=self.id, subject="p", display_name="Rina", role="owner")
        session.add(self.person)
        session.flush()

    def plan(self, files: dict[str, str], name: str = "notes", uri: str = "") -> sync.Plan:
        listed = [
            sync.Listed(path, hashlib.sha256(body.encode()).hexdigest())
            for path, body in files.items()
        ]
        return sync.plan(self.session, self.id, name, uri or name, "folder", listed)

    def add(self, files: dict[str, str], day: date | None = None, name: str = "notes") -> None:
        for path in self.plan(files, name).wanted:
            self.store(path, files[path], day, name)

    def store(
        self, path: str, body: str, day: date | None = None, name: str = "notes"
    ) -> sync.Stored:
        return sync.store(self.session, self.embedder, self.id, name, path, body, day)

    def vouch(self, scope: str = "notes") -> None:
        """Its owner says: I wrote this folder."""
        source = sync.find_source(self.session, self.id, scope)
        source.origin, source.signature_id = "owner", unsigned(self.session, self.person)
        self.session.flush()

    def ask(
        self,
        query: str,
        budget: int = 800,
        scope: str | None = None,
        as_of: date | None = None,
        using: recall.Using = "both",
    ) -> recall.Answer:
        return recall.recall(
            self.session, self.embedder, self.caller, query, budget, scope, as_of, using
        )


def answer(content: str | None = "Hi", finish: str = "stop", **message: Any) -> httpx.Response:
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "prompt_tokens_details": {"cached_tokens": 400},
        "cost": 0,
    }
    choice = {"finish_reason": finish, "message": {"role": "assistant", "content": content}}
    choice["message"] |= message  # type: ignore[operator]
    named = {"provider": "Decart", "model": "z-ai/glm-5.3:free"}
    return httpx.Response(200, json={**named, "choices": [choice], "usage": usage})


class Endpoint:
    """OpenRouter with a script: it gives these answers one after the other."""

    def __init__(self, *answers: httpx.Response | Exception, left: int = 50) -> None:
        self.answers = list(answers)
        self.left = left
        self.bodies: list[dict[str, Any]] = []
        self.slept: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/key"):
            requests = {"remaining": self.left}
            return httpx.Response(200, json={"data": {"free_model_daily_requests": requests}})
        self.bodies.append(json.loads(request.content))
        given = self.next_answer()
        if isinstance(given, Exception):
            raise given
        return given

    def next_answer(self) -> httpx.Response | Exception:
        return self.answers.pop(0)

    def connect(
        self, engine: Engine, run: str = "r", workspace: int | None = None, public: bool = False
    ) -> OpenRouter:
        """The real client, talking to this endpoint."""
        settings = Settings(openrouter_api_key="sk-test")  # type: ignore[arg-type]
        transport = httpx.MockTransport(self)
        return OpenRouter(settings, engine, run, workspace, transport, self.slept.append, public)


class SimpleModel(Endpoint):
    """Finds every "X runs on Y." in the numbered lines, and thinks that a later fact is newer."""

    def next_answer(self) -> httpx.Response:
        shown = self.bodies[-1]["messages"][-1]["content"]
        if " | A: " in shown:
            numbers = re.findall(r"^\d+", shown, re.MULTILINE)
            return answer("\n".join(f"{number} | the newer one | replaced" for number in numbers))
        found = re.findall(r"^(\d+) (\w+) runs on (\w+)\.$", shown, re.MULTILINE)
        facts = [f"{line} | {a} (system) | runs on | {b} (tool) | - | -" for line, a, b in found]
        return answer("\n".join(facts) or "NONE")
