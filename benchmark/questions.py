"""The sixty questions, and which of them may be used for tuning."""

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from benchmark.projects import PROJECTS, Project

HERE = Path(__file__).parent
PRIVATE = HERE / "private"
SEED = 20261224
KINDS = {"where": 6, "why": 6, "changed": 6, "absent": 2}  # for each project

Language = Literal["en", "id"]
Split = Literal["dev", "test"]


@dataclass(frozen=True)
class Evidence:
    path: str
    text: str


@dataclass(frozen=True)
class Question:
    key: str  # such as "cp-why-3"
    project: Project
    kind: str
    en: str
    id: str
    answer: str | None  # None when nothing in the project answers it
    evidence: tuple[Evidence, ...]

    @property
    def split(self) -> Split:
        return "dev" if self.key in DEVELOPMENT else "test"

    def asked(self, language: Language) -> str:
        return self.en if language == "en" else self.id


def _development() -> frozenset[str]:
    """Draw twenty keys: two of each project and kind, and two of the six without an answer.

    Every draw has its own seed, so it does not depend on which files are present.
    """
    chosen: list[str] = []
    for project in PROJECTS:
        for kind, count in KINDS.items():
            if kind != "absent":
                draw = random.Random(f"{SEED} {project.short} {kind}")
                numbers = draw.sample(range(1, count + 1), 2)
                chosen += [f"{project.short}-{kind}-{number}" for number in numbers]
    absent = [f"{p.short}-absent-{n}" for p in PROJECTS for n in range(1, KINDS["absent"] + 1)]
    return frozenset(chosen + random.Random(f"{SEED} absent").sample(absent, 2))


DEVELOPMENT = _development()


def load() -> list[Question]:
    """All questions. Those about the private project are left out where its file is missing."""
    questions = []
    for project in PROJECTS:
        folder = HERE if project.github else PRIVATE
        file = folder / "questions" / f"{project.name}.json"
        if project.github is None and not file.exists():
            continue
        for row in json.loads(file.read_text("utf-8")):
            evidence = tuple(Evidence(**one) for one in row.pop("evidence"))
            questions.append(Question(project=project, evidence=evidence, **row))
    return questions


def missing_evidence(question: Question) -> list[Evidence]:
    """Supporting passages that are not in the files at the pinned commit."""
    folder = question.project.folder
    return [
        one
        for one in question.evidence
        if not holds((folder / one.path).read_text("utf-8", errors="replace"), one)
    ]


def holds(text: str, evidence: Evidence) -> bool:
    return _flat(evidence.text) in _flat(text)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)
