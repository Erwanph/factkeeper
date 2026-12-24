"""The Benchmark page of the web app, as data.

The page shows these texts and computes nothing, so it cannot say anything else than the committed
results. A part without results says so.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmark.projects import ROOT
from benchmark.report import Table, chat_tables, checks, summary, tables
from benchmark.results import Results, Row

FILE = ROOT / "frontend" / "src" / "app" / "benchmark" / "results.json"
KINDS = {
    "where": "Where something is",
    "why": "Why it was decided",
    "changed": "What changed",
    "all": "All",
}


def write(results: Results, file: Path = FILE) -> None:
    parts = [_projects(results), _chats(results), _search(results)]
    text = json.dumps({"parts": parts}, indent=2, ensure_ascii=False)
    file.write_text(f"{text}\n", "utf-8", newline="\n")


def _part(title: str, about: str, **measured: Any) -> Row:
    empty: Row = {"summary": None, "bars": [], "tables": [], "checks": []}
    return {"title": title, "about": about} | empty | measured


def _latest(results: Results, name: str) -> Row:
    """The test questions count. Those for development only stand in until there are any."""
    return results.read(f"{name}-test.json") or results.read(f"{name}-dev.json")


def _projects(results: Results) -> Row:
    title = "What does a correct answer cost?"
    about = (
        "The same agent answers questions about three real projects. Once it reads files, and once"
        " it asks a memory. Lower is better."
    )
    found = _latest(results, "report")
    if not found:
        return _part(title, about)
    return _part(
        title,
        about,
        summary=summary(found),
        bars=[{"name": arm["name"], **arm["cents_per_correct"]} for arm in found["arms"]],
        tables=[asdict(table) for table in tables(found)],
        checks=checks(found),
    )


def _chats(results: Results) -> Row:
    title = "Does the graph help?"
    about = (
        "LongMemEval-S is a public benchmark. It asks about things that were said in one of about"
        " fifty earlier chats. The arms get the same number of tokens and differ in how they"
        " search."
    )
    found = _latest(results, "report-chats")
    if not found:
        return _part(title, about)
    return _part(
        title,
        about,
        summary=summary(found, "questions of LongMemEval-S"),
        tables=[asdict(table) for table in chat_tables(found)],
        checks=checks(found),
    )


def _search(results: Results) -> Row:
    made = []
    if found := _latest(results, "search").get("A2"):
        counts = found["questions_some_all"]
        rows = [
            [name, *(str(n) for n in (counts["en"][kind][0], *_both(counts, kind)))]
            for kind, name in KINDS.items()
        ]
        about = f"With at most {found['budget']} tokens for each question."
        head = ["Question", "Asked", "English, all lines", "some", "Indonesian, all lines", "some"]
        made.append(Table("Real projects", about, head, rows))
    for name, kinds in _latest(results, "search-chats").items():
        _, budget = name.split()
        rows = [
            [
                kind.replace("-", " ").capitalize(),
                *(str(one[key]) for key in ("questions", "all", "some", "tokens")),
            ]
            for kind, one in kinds.items()
        ]
        head = ["Question", "Asked", "All turns", "Some", "Tokens on average"]
        about = f"With at most {budget} tokens for each question."
        made.append(Table("LongMemEval-S", about, head, rows))
    return _part(
        "Does search find the answer?",
        "No language model is needed to measure this. The lines that hold the answer are known, and"
        " a question counts when they are in what the agent gets. These are the questions for"
        " development, which were also used to choose the settings.",
        summary="Text search alone, without facts." if made else None,
        tables=[asdict(table) for table in made],
    )


def _both(counts: dict[str, dict[str, list[int]]], kind: str) -> list[int]:
    return [counts[language][kind][place] for language in ("en", "id") for place in (2, 1)]
