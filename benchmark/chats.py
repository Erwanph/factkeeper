"""Part B: LongMemEval-S. 500 questions, and each comes with a history of about fifty chats.

Every history is a memory of its own, in its own workspace, so nothing leaks from one into another.
"""

import json
import random
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from typing import Any

from benchmark.arms import BUDGET, LOOKS_INTO, Given
from benchmark.memory import Memory
from benchmark.projects import ROOT, Project
from benchmark.questions import SEED, Question, Split
from factkeeper import model_files
from factkeeper.client.folder import File

DATASET = Project(
    "longmemeval-s",
    "lme",
    "98d7416c24c778c2fee6e6f3006e7a073259d48f",
    "xiaowu0162/longmemeval-cleaned",
)
NAME = "longmemeval_s_cleaned.json"
FILE = ROOT / ".cache" / "longmemeval" / NAME
SHA256 = "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"
KINDS = (
    "single-session-user",
    "single-session-assistant",
    "single-session-preference",
    "multi-session",
    "temporal-reasoning",
    "knowledge-update",
)
DEVELOPMENT = 50
SCOPE = "chats"

SYSTEM = (
    "You are the assistant of a person who talks with you again and again. Today is {today}. You"
    " are shown what your memory holds about this question from earlier chats. Reply with one or"
    " two short sentences that give exactly what the person asks for. If they want advice, let it"
    " follow from what the memory says about them. If the memory does not hold what an answer"
    " needs, reply with the single word UNKNOWN."
)


@dataclass(frozen=True)
class Chat:
    """One question with its history."""

    question: Question
    today: str  # such as "2023/05/30 (Tue) 23:40", the day on which it is asked
    documents: tuple[File, ...]
    # Where the answer was said: the document, and the first and last character of the turn.
    said: tuple[tuple[str, int, int], ...]

    def memory(self, of: Memory) -> Memory:
        """Its own workspace in the same database, filled when that has not happened yet."""
        slug = f"lme-{self.question.key.replace('_', '-')}"
        memory = Memory(of.engine, of.embedder, slug)
        memory.store(SCOPE, f"longmemeval:{self.question.key}", "session", self.documents)
        return memory

    def given(self, memory: Memory, arm: str) -> Given:
        recalled = memory.recall(SCOPE, self.question.en, BUDGET, LOOKS_INTO[arm]).text
        system = {"role": "system", "content": SYSTEM.format(today=self.today)}
        asked = f"From your memory:\n\n{recalled}\n\nQuestion: {self.question.en}"
        return Given([system, {"role": "user", "content": asked}])


def load(split: Split) -> list[Chat]:
    """The first 50 are for development. The others are the test, and any part of them that is
    taken from the start keeps the share of each type of question."""
    if not FILE.exists():  # 277 MB
        address = f"https://huggingface.co/datasets/{DATASET.github}/resolve/{DATASET.commit}"
        model_files.fetch(f"{address}/{NAME}", SHA256, FILE)
    rows = _in_order(json.loads(FILE.read_text("utf-8")))
    return [_chat(row) for row in (rows[:DEVELOPMENT] if split == "dev" else rows[DEVELOPMENT:])]


def _in_order(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shuffle each type, and spread it evenly over the whole length."""
    by_kind = defaultdict(list)
    for row in rows:
        by_kind[row["question_type"]].append(row)
    placed = []
    for kind, some in sorted(by_kind.items()):
        random.Random(f"{SEED} {kind}").shuffle(some)
        placed += [((n + 0.5) / len(some), kind, row) for n, row in enumerate(some)]
    return [row for _, _, row in sorted(placed, key=lambda one: one[:2])]


def _chat(row: dict[str, Any]) -> Chat:
    key = row["question_id"]
    unanswerable = key.endswith("_abs")
    question = Question(
        key=key,
        project=DATASET,
        kind=row["question_type"],
        en=row["question"],
        id=row["question"],
        answer=None if unanswerable else str(row["answer"]),
        evidence=(),
    )
    documents, said = [], []
    sessions = zip(row["haystack_dates"], row["haystack_sessions"], strict=True)
    for number, (day, turns) in enumerate(sorted(sessions, key=lambda one: one[0]), 1):
        path = f"chat-{number:02}.md"
        body = ""
        for turn in turns:
            text = turn["content"].strip()
            if not text:
                continue
            body += f"## {turn['role'].capitalize()}\n\n"
            if turn.get("has_answer") and not unanswerable:
                said.append((path, len(body), len(body) + len(text)))
            body += f"{text}\n\n"
        year, month, day_of_month = map(int, day.split(" ")[0].split("/"))
        digest = sha256(body.encode()).hexdigest()
        documents.append(File(path, body, digest, date(year, month, day_of_month)))
    return Chat(question, row["question_date"], tuple(documents), tuple(said))


@dataclass(frozen=True)
class Found:
    """What a search returned of what the answer needs. The dataset says where that was said."""

    chat: Chat
    turns: int
    documents: int
    needed_documents: int
    tokens: int

    @property
    def every_turn(self) -> bool:
        return self.turns == len(self.chat.said)


def search(memory: Memory, chats: Sequence[Chat], budget: int, arm: str) -> Iterator[Found]:
    """Ask the memory only, and no model."""
    for chat in chats:
        bodies = {file.path: file.body for file in chat.documents}
        own = chat.memory(memory)
        answer = own.recall(SCOPE, chat.question.en, budget, LOOKS_INTO[arm])
        shown: list[tuple[str, int, int]] = []
        for item in answer.items:
            for path, text in (
                [(quote.path, quote.text) for quote in item.fact.quotes]
                if item.fact
                else [(item.path or "", item.text)]
            ):
                start = bodies[path].find(text)
                shown.append((path, start, start + len(text)))
        turns = sum(
            any(path == one and start < last and end > first for one, start, end in shown)
            for path, first, last in chat.said
        )
        needed = {path for path, *_ in chat.said}
        documents = len(needed & {path for path, *_ in shown})
        yield Found(chat, turns, documents, len(needed), answer.tokens)
