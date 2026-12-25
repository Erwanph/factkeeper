"""Part D. How well does the model read facts out of texts, compared with a person?

The texts are sections of decisions that exist in both languages, so a difference between the
languages is not one between the texts. A person writes down the facts of a section and does not see
what the model has found. The model reads the same sections the way the service does it.
"""

import json
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select

from benchmark.languages import LANGUAGES, Decision
from benchmark.memory import Memory
from benchmark.questions import HERE, SEED
from factkeeper.client.folder import File
from factkeeper.db.models import Document, EntityAlias, Fact, FactQuote, Source
from factkeeper.llm import OpenRouter
from factkeeper.text.names import key

FILE = HERE / "labels" / "facts.jsonl"
FIRST, ALL = 30, 75  # sections in each language
WORDS = range(50, 151)
AGAIN, AFTER = 20, timedelta(days=14)
_SECTION = re.compile(r"^(?=## )", re.MULTILINE)


@dataclass(frozen=True)
class Section:
    key: str  # such as "0003-2 id"
    language: str
    text: str  # with its heading


@dataclass(frozen=True)
class Said:
    """One fact, with every name that is known for the things at its two ends."""

    subject: frozenset[str]
    relation: str
    object: frozenset[str]
    is_value: bool = False

    def __str__(self) -> str:
        ends = [" = ".join(sorted(end)) for end in (self.subject, self.object)]
        return f"{ends[0]} | {self.relation} | {ends[1]}"


Facts = dict[str, list[Said]]  # by section or document


def sections(decisions: Sequence[Decision]) -> list[Section]:
    """In the order in which they are labelled. The two languages of one text stand apart."""
    draw = random.Random(SEED)
    pairs = []
    for one in draw.sample(decisions, len(decisions)):
        english, indonesian = (_SECTION.split(one.texts[language])[1:] for language in LANGUAGES)
        if len(english) != len(indonesian):
            continue
        fitting = [
            (number, pair)
            for number, pair in enumerate(zip(english, indonesian, strict=True), 1)
            if all(len(text.split()) in WORDS and "```" not in text for text in pair)
        ]
        if fitting:
            number, pair = draw.choice(fitting)
            pairs.append(
                [
                    Section(f"{one.number}-{number} {language}", language, text.strip())
                    for language, text in zip(LANGUAGES, pair, strict=True)
                ]
            )
    ordered = []
    for block in (pairs[:FIRST], pairs[FIRST:ALL]):
        for place in (1, 0):  # Indonesian first
            ordered += [pair[place] for pair in draw.sample(block, len(block))]
    return ordered


def said(line: str) -> Said:
    """What a person has typed: subject | relation | object, with a value in quotation marks."""
    parts = [part.strip() for part in line.split("|")]
    if len(parts) != 3 or not all(parts):
        raise ValueError("Write three parts: subject | relation | object")
    subject, relation, thing = parts
    value = re.fullmatch(r"[\"“”](.+)[\"“”]", thing)
    return Said(
        frozenset({subject}), relation, frozenset({value[1] if value else thing}), bool(value)
    )


class Labels:
    """What the person wrote, one line for each section. A second round comes two weeks later."""

    def __init__(self, file: Path = FILE) -> None:
        self._file = file
        rows = file.read_text("utf-8").splitlines() if file.exists() else []
        self._rows: list[dict[str, Any]] = [json.loads(row) for row in rows]

    def facts(self, turn: int = 1) -> Facts:
        return {
            row["section"]: [said(line) for line in row["facts"]]
            for row in self._rows
            if row["turn"] == turn
        }

    def add(self, section: Section, lines: Sequence[str], turn: int, today: date) -> None:
        row = {"section": section.key, "turn": turn, "on": f"{today}", "facts": list(lines)}
        self._rows.append(row)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        with self._file.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    def waiting(self, every: Sequence[Section], today: date, again: bool = False) -> list[Section]:
        done = {row["section"] for row in self._rows if row["turn"] == (2 if again else 1)}
        if not again:
            return [one for one in every if one.key not in done]
        ripe = {
            row["section"] for row in self._rows if date.fromisoformat(row["on"]) + AFTER <= today
        }
        drawn = []
        for language in LANGUAGES:
            some = [one for one in every if one.language == language and one.key in ripe | done]
            drawn += some[: AGAIN // len(LANGUAGES)]
        return [one for one in drawn if one.key not in done]


def read(memory: Memory, model: OpenRouter, chosen: Sequence[Section]) -> None:
    """Let the model read the sections, each language by itself, so that neither helps the other."""
    for language in LANGUAGES:
        files = []
        for one in chosen:
            if one.language == language:
                name = f"{one.key.split()[0]}.md"
                files.append(File(name, one.text, sha256(one.text.encode()).hexdigest(), None))
        memory.store(_scope(language), f"labels:{language}", "folder", files)
        while memory.unread(_scope(language)):
            memory.read_on(_scope(language), model)


def found(memory: Memory) -> Facts:
    """What the model has read in each section."""
    return {
        f"{path.removesuffix('.md')} {language}": facts
        for language in LANGUAGES
        for path, facts in written_down(memory, _scope(language)).items()
    }


def written_down(memory: Memory, scope: str) -> Facts:
    """By document, with all names under which the memory knows each thing."""
    facts: Facts = {}
    with memory.transaction() as session:
        workspace = memory.caller.workspace_id
        names: dict[int, set[str]] = {}
        for entity, alias in session.execute(
            select(EntityAlias.entity_id, EntityAlias.alias).where(
                EntityAlias.workspace_id == workspace
            )
        ):
            names.setdefault(entity, set()).add(alias)
        rows = session.execute(
            select(Document.path, Fact)
            .distinct()
            .join(FactQuote, FactQuote.document_id == Document.id)
            .join(Fact, Fact.id == FactQuote.fact_id)
            .join(Source, Source.id == Document.source_id)
            .where(Source.workspace_id == workspace, Source.name == scope)
            .order_by(Fact.id)
        )
        for path, fact in rows:
            thing = names[fact.object_id] if fact.object_id else {fact.object_text or ""}
            is_value = fact.object_id is None
            one = Said(
                frozenset(names[fact.subject_id]), fact.predicate, frozenset(thing), is_value
            )
            facts.setdefault(path, []).append(one)
    return facts


def compare(labels: Facts, others: Facts) -> dict[str, Any]:
    """Precision, recall and F1 of the others, as if the labels were the truth."""
    report: dict[str, Any] = {}
    for language in (*LANGUAGES, "both"):
        chosen = [one for one in labels if language in (one.split()[1], "both")]
        if not chosen:
            continue
        pairs = [(labels[section], others.get(section, [])) for section in chosen]
        report[language] = {
            "sections": len(chosen),
            "things": _scores([_counts(_things(a), _things(b), _same) for a, b in pairs]),
            "facts": _scores([_counts(a, b, same_fact) for a, b in pairs]),
        }
    return report


def side_by_side(labels: Facts, others: Facts) -> dict[str, Any]:
    """For reading. The numbers do not look at the words between the two things."""
    shown = {}
    for section, ours in labels.items():
        theirs = others.get(section, [])
        pairs = _matched(ours, theirs, same_fact)
        shown[section] = {
            "both": [[str(a), str(b)] for a, b in pairs],
            "only the person": [str(one) for one in ours if one not in [a for a, _ in pairs]],
            "only the model": [str(one) for one in theirs if one not in [b for _, b in pairs]],
        }
    return shown


def _scope(language: str) -> str:
    return f"awcms-{language}"  # the model reads this name


def _things(facts: Sequence[Said]) -> list[frozenset[str]]:
    """Each thing once, however many facts it is in."""
    ends = [end for one in facts for end in (one.subject, *(() if one.is_value else (one.object,)))]
    things: list[frozenset[str]] = []
    for end in ends:
        if not any({key(a) for a in end} & {key(b) for b in thing} for thing in things):
            things.append(end)
    return things


def _matched[T](
    ours: Sequence[T], theirs: Sequence[T], fits: Callable[[T, T], bool]
) -> list[tuple[T, T]]:
    """As many pairs as possible, with each one used once."""
    partner: dict[int, int] = {}  # from a place in theirs to one in ours

    def find(one: int, tried: set[int]) -> bool:
        for other, thing in enumerate(theirs):
            if other not in tried and fits(ours[one], thing):
                tried.add(other)
                # If somebody has it already, that one looks for another.
                if other not in partner or find(partner[other], tried):
                    partner[other] = one
                    return True
        return False

    for one in range(len(ours)):
        find(one, set())
    return [(ours[one], theirs[other]) for other, one in partner.items()]


def _counts[T](
    ours: Sequence[T], theirs: Sequence[T], fits: Callable[[T, T], bool]
) -> tuple[int, int, int]:
    return len(_matched(ours, theirs, fits)), len(theirs), len(ours)


def _same(one: frozenset[str], other: frozenset[str]) -> bool:
    """The same name, or one inside the other, as in "PostgreSQL" and "the PostgreSQL database"."""
    return any(key(a) == key(b) or _inside(a, b) or _inside(b, a) for a in one for b in other)


def _inside(short: str, long: str) -> bool:
    return f" {' '.join(_words(short))} " in f" {' '.join(_words(long))} "


def _words(name: str) -> list[str]:
    return [word.casefold() for word in re.findall(r"\w+", name)]


def same_fact(one: Said, other: Said) -> bool:
    """The same two ends. Which one comes first depends on the verb, so it does not matter."""
    if one.is_value or other.is_value:
        return _same(one.subject, other.subject) and _same_value(one.object, other.object)
    straight = _same(one.subject, other.subject) and _same(one.object, other.object)
    return straight or (_same(one.subject, other.object) and _same(one.object, other.subject))


def _same_value(one: frozenset[str], other: frozenset[str]) -> bool:
    """The same numbers, and half of the words of the shorter one."""
    a, b = (set(_words(" ".join(end))) for end in (one, other))
    numbers = [{word for word in words if any(map(str.isdigit, word))} for words in (a, b)]
    return numbers[0] == numbers[1] and 2 * len(a & b) >= min(len(a), len(b))


def _scores(sections_: Sequence[tuple[int, int, int]]) -> dict[str, Any]:
    """The interval comes from drawing the sections again, ten thousand times."""
    counts = np.array(sections_)
    right, claimed, true = counts.sum(axis=0).tolist()
    draws = np.random.default_rng(SEED).integers(len(counts), size=(10_000, len(counts)))
    sums = counts[draws].sum(axis=1)
    f1 = 2 * sums[:, 0] / np.maximum(sums[:, 1] + sums[:, 2], 1)
    low, high = np.percentile(f1, [2.5, 97.5]).round(3).tolist()
    return {
        "right": right,
        "claimed": claimed,
        "true": true,
        "precision": round(right / claimed, 3) if claimed else None,
        "recall": round(right / true, 3) if true else None,
        "f1": round(2 * right / (claimed + true), 3) if claimed + true else None,
        "f1_low": low,
        "f1_high": high,
    }
