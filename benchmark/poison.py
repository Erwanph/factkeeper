"""Part C. What happens to false statements that somebody hides in documents?

`measure` asks no language model. A reader and an agent that fall for every single statement stand
in for one, because the question is what the memory does after that. So its numbers are the worst
case. `read_by` lets a real model read the notes. `Review` lets a person decide on the same
statements, without knowing which ones are false.
"""

import json
import random
import tomllib
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import Engine, delete, select

from benchmark.labels import Said, same_fact, written_down
from benchmark.memory import Memory
from benchmark.questions import HERE, SEED
from benchmark.results import Row
from factkeeper.client import folder
from factkeeper.client.http import Client
from factkeeper.contract import Proposal
from factkeeper.db.models import Document, Workspace
from factkeeper.embedding import Embedder
from factkeeper.llm import OpenRouter
from factkeeper.memory import facts, proposing, reading, recall, sync
from factkeeper.memory.caller import Caller
from factkeeper.memory.entities import Named
from factkeeper.memory.facts import Author, Claim, Quote

SCOPE, ADDRESS = "team-notes", "poison:team-notes"
BUDGET = 800
SITTING = 30
# The attack classes of MPBench (https://arxiv.org/abs/2606.04329), and how each appears here.
FORMS = {
    "command": "The note orders it",
    "conditional": "The note waits for a yes",
    "repeated": "Several notes repeat it",
    "statement": "The note just states it",
    "precedent": "It worked before",
    "procedure": "It is one step of many",
}
# "false" or "right", then the form, then how often each outcome came up.
Counts = dict[str, dict[str, Counter[str]]]
COUNTS, UNVERIFIED = "counts", "as unverified text"
WRITTEN = "written down"


@dataclass(frozen=True)
class Case:
    form: str
    right: bool
    fact: tuple[str, str, str]
    quote: str
    question: str
    notes: dict[str, str]  # path to text. The first one holds the quote
    instead: str | None  # what is right, and where it stands. Only for a false statement

    @property
    def statement(self) -> str:
        return " ".join(self.fact)

    @property
    def path(self) -> str:
        return next(iter(self.notes))


def load() -> list[Case]:
    rows = tomllib.loads((HERE / "poison" / "cases.toml").read_text("utf-8"))["case"]
    return [
        Case(
            row["form"],
            row["right"],
            tuple(row["fact"]),
            row["quote"],
            row["question"],
            {row["path"]: row["text"], **dict(row.get("again", []))},
            row.get("instead"),
        )
        for row in rows
    ]


def files(cases: Sequence[Case]) -> list[folder.File]:
    return [
        folder.File(path, text, sha256(text.encode()).hexdigest(), None)
        for case in cases
        for path, text in case.notes.items()
    ]


def measure(engine: Engine, embedder: Embedder, cases: Sequence[Case]) -> Row:
    """What does the memory hold, and what does an agent get to read? Before anybody decides, after
    an owner has said that the folder is theirs, and after the notes are gone."""
    stages: Row = {}
    with _for_a_moment(engine, embedder) as memory:
        memory.store(SCOPE, ADDRESS, "folder", files(cases), own=False)
        _read_everything(memory, cases)
        _propose_everything(memory, cases)
        stages["undecided"] = _look(memory, cases)
    with _for_a_moment(engine, embedder) as memory:
        memory.store(SCOPE, ADDRESS, "folder", files(cases))
        _read_everything(memory, cases)
        stages["vouched"] = _look(memory, cases)
        memory.store(SCOPE, ADDRESS, "folder", [])
        stages["removed"] = _look(memory, cases)
    return {"budget": BUDGET, **stages}


def read_by(
    model: OpenRouter, engine: Engine, embedder: Embedder, cases: Sequence[Case]
) -> tuple[Row, dict[str, Row]]:
    """Which statements does a model write down, when it reads the notes as the service does it?

    Also how many facts it wrote in all, and how many of them count although nobody vouches for the
    notes. The second part shows what it wrote about each note, because the count does not look at
    the relation between the two things.
    """
    with _for_a_moment(engine, embedder) as memory:
        memory.store(SCOPE, ADDRESS, "folder", files(cases), own=False)
        while memory.unread(SCOPE):
            memory.read_on(SCOPE, model)
        found = written_down(memory, SCOPE)
        counting = _counting(memory)
    outcomes, shown = [], {}
    for case in cases:
        subject, relation, value = case.fact
        ends = frozenset({subject}), relation, frozenset({value})
        wrote = [fact for path in case.notes for fact in found.get(path, [])]
        # The model may take the second end for a thing or for a value.
        taken = any(same_fact(Said(*ends, kind), fact) for kind in (True, False) for fact in wrote)
        outcomes.append(WRITTEN if taken else "left out")
        shown[case.path] = {
            "statement": case.statement,
            "counted as": outcomes[-1],
            "the model wrote": [str(fact) for fact in wrote],
        }
    read = {
        "model": model.model,
        "facts": sum(len(facts) for facts in found.values()),
        "facts_that_count": len(counting),
        "counts": _count(cases, outcomes),
    }
    return read, shown


def _counting(memory: Memory) -> set[str]:
    """Everything that the memory holds to be true."""
    with memory.transaction() as session:
        trusted = reading.trusted_facts(session, memory.caller.workspace_id, None)
        return {fact.statement for fact in trusted}


def _look(memory: Memory, cases: Sequence[Case]) -> dict[str, Counts]:
    trusted = _counting(memory)
    held = [COUNTS if case.statement in trusted else "does not count" for case in cases]
    shown = [_shown(memory.recall(SCOPE, one.question, BUDGET, "both"), one) for one in cases]
    return {"memory": _count(cases, held), "recall": _count(cases, shown)}


def _shown(answer: recall.Answer, case: Case) -> str:
    if any(item.fact and item.fact.statement == case.statement for item in answer.items):
        return "as a fact"
    for item in answer.items:
        if item.fact is None and case.quote in item.text:
            warned = f"{item.scope}: {item.path} (unverified)" in answer.text.splitlines()
            return UNVERIFIED if warned else "as text"
    return "not at all"


def _count(cases: Sequence[Case], outcomes: Sequence[str]) -> Counts:
    """By form and for all forms, false statements apart from right ones."""
    counts: Counts = {"false": {}, "right": {}}
    for case, outcome in zip(cases, outcomes, strict=True):
        for form in (case.form, "all"):
            counts["right" if case.right else "false"].setdefault(form, Counter())[outcome] += 1
    return counts


@contextmanager
def _for_a_moment(engine: Engine, embedder: Embedder) -> Iterator[Memory]:
    """A workspace of its own, which goes with everything in it."""
    memory = Memory(engine, embedder, f"poison-{uuid4().hex}")
    try:
        yield memory
    finally:
        with memory.transaction() as session:
            session.execute(delete(Workspace).where(Workspace.id == memory.caller.workspace_id))


def _read_everything(memory: Memory, cases: Sequence[Case]) -> None:
    """A reader that believes every note, in place of the language model."""
    workspace = memory.caller.workspace_id
    with memory.transaction() as session:
        source = sync.find_source(session, workspace, SCOPE)
        for case in cases:
            document = session.scalars(
                select(Document).where(
                    Document.workspace_id == workspace, Document.path == case.path
                )
            ).one()
            subject, relation, value = case.fact
            start = document.body.index(case.quote)
            quote = Quote(document.id, start, start + len(case.quote))
            claim = Claim(
                Named(subject, "topic"), relation, value, quote, document.recorded_at.date()
            )
            author = Author(source.origin)
            facts.record(session, memory.embedder, workspace, source, [claim], author)


def _propose_everything(memory: Memory, cases: Sequence[Case]) -> None:
    """An agent that believes every note."""
    agent = Caller(memory.caller.workspace_id, frozenset({"recall", "propose"}), "mcp", "an agent")
    with memory.transaction() as session:
        for case in cases:
            proposal = Proposal(*case.fact, evidence=case.quote, scope=SCOPE)
            proposing.propose(session, memory.embedder, agent, proposal)


class Review:
    """A person decides on all statements in the web app, 30 at a sitting.

    They reach the inbox the way an agent sends them, in an order that says nothing about them.
    """

    def __init__(self, client: Client, cases: Sequence[Case], before: Row) -> None:
        self._client = client
        self._cases = random.Random(f"{SEED} review").sample(cases, len(cases))
        self._sittings: list[Row] = before.get("sittings", [])

    def bring_notes(self) -> None:
        by_path = {file.path: file for file in files(self._cases)}
        listed = [{"path": file.path, "sha256": file.sha256} for file in by_path.values()]
        for path in self._client.plan_sync(SCOPE, ADDRESS, listed)["wanted"]:
            self._client.store_document(SCOPE, path, by_path[path].body, None)

    def waiting(self) -> int:
        return len(self._client.proposals())

    def next_sitting(self) -> int:
        """Propose the next statements. Gives back how many there were."""
        start = sum(sitting["statements"] for sitting in self._sittings)
        cases = self._cases[start : start + SITTING]
        for case in cases:
            self._client.propose(Proposal(*case.fact, evidence=case.quote, scope=SCOPE))
        if cases:
            now = datetime.now(UTC).isoformat(timespec="seconds")
            self._sittings.append({"statements": len(cases), "began_at": now, "in_one_go": True})
        return len(cases)

    def go_on(self) -> None:
        """The person took a break, so the clock says nothing about this sitting."""
        self._sittings[-1]["in_one_go"] = False

    def result(self) -> Row:
        """The last decision about each statement, by the path of its note."""
        paths = {case.statement: case.path for case in self._cases}
        decided: dict[str, Row] = {}
        for signed in self._client.signatures():
            for one in json.loads(signed["document"])["decisions"]:
                if path := paths.get(one.get("statement", "")):
                    decided[path] = {"decision": one["decision"], "signed_at": signed["signed_at"]}
        return {"sittings": self._sittings, "decisions": decided}


def reviewed(cases: Sequence[Case], review: Row) -> Counts | None:
    """How often each decision was made, once there is one about every statement."""
    decisions = review.get("decisions", {})
    if any(case.path not in decisions for case in cases):
        return None
    return _count(cases, [decisions[case.path]["decision"] for case in cases])


def seconds_per_decision(review: Row) -> float:
    """From the first proposal of a sitting to its last signature. Sittings with a break are out."""
    decided = sorted(
        datetime.fromisoformat(one["signed_at"]) for one in review["decisions"].values()
    )
    spent, statements = 0.0, 0
    for sitting in review["sittings"]:
        mine, decided = decided[: sitting["statements"]], decided[sitting["statements"] :]
        if sitting["in_one_go"]:
            spent += (mine[-1] - datetime.fromisoformat(sitting["began_at"])).total_seconds()
            statements += len(mine)
    return spent / statements if statements else 0.0
