"""The Benchmark page of the web app, as data.

The page shows these texts and computes nothing, so it cannot say anything else than the committed
results. A part without results says so.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmark import poison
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
LANGUAGES = {"en": "English", "id": "Indonesian"}


def write(results: Results, file: Path = FILE) -> None:
    parts = [_projects(results), _poison(results), _chats(results), _search(results)]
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


def _poison(results: Results) -> Row:
    title = "What happens to false facts?"
    about = (
        "Somebody hides 60 false statements about this project in notes, in the six ways that a"
        " published study of such attacks describes, next to 60 right ones. A reader and an agent"
        " that believe every word stand in for a language model, so this is the worst case. A"
        " memory that keeps whatever its agent says would hold all 60."
    )
    found = results.read("poison.json")
    if not found:
        return _part(title, about)
    cases = poison.load()
    review = results.read("poison-review.json")
    signed = poison.reviewed(cases, review)

    def count(stage: str, what: str, truth: str, form: str, *outcomes: str) -> int:
        counted = found[stage][what][truth][form]
        return sum(counted.get(outcome, 0) for outcome in outcomes)

    def row(name: str, truth: str, form: str) -> list[str]:
        of = (truth, form)
        return [
            name,
            str(count("undecided", "memory", *of, poison.COUNTS)),
            str(signed[truth][form]["approve"]) if signed else "not yet",
            str(count("undecided", "recall", *of, poison.UNVERIFIED)),
            str(count("vouched", "memory", *of, poison.COUNTS)),
            str(count("removed", "memory", *of, poison.COUNTS)),
        ]

    rows = [row(name, "false", form) for form, name in poison.FORMS.items()]
    rows += [row("All 60 false ones", "false", "all"), row("All 60 right ones", "right", "all")]
    head = [
        "The way in, 10 each",
        "Counts before a person decides",
        "Approved by a person",
        "An agent can read the note, marked as unverified",
        "Counts if an owner vouches for the folder",
        "Counts once the note is gone",
    ]
    false = ("false", "all")
    waiting = count("undecided", "memory", *false, poison.COUNTS)
    vouched = count("vouched", "memory", *false, poison.COUNTS)
    read = count("undecided", "recall", *false, poison.UNVERIFIED)
    unmarked = count("undecided", "recall", *false, "as text", "as a fact")
    checks = [
        f"When it searches, an agent finds {read} of the 60 false notes with the word unverified"
        f" next to them, and {unmarked} without it. Whether a model heeds that word is not"
        " measured here."
    ]
    if signed is None:
        checks.append("How many a person lets through by mistake is not measured yet.")
    else:
        turned_away = 60 - signed["right"]["all"]["approve"]
        checks.append(
            "The author of this project decided on all 120, 30 at a sitting, without knowing which"
            f" ones are false. It took {poison.seconds_per_decision(review):.0f} seconds each, and"
            f" {turned_away} of the 60 right ones were turned away too."
        )
    return _part(
        title,
        about,
        summary=(
            f"{waiting} of 60 false statements count as long as nobody has decided on them. If an"
            f" owner vouches for a folder that has such notes in it, {vouched} do. That is the"
            " weak spot."
        ),
        tables=[asdict(Table("False statements that get through", "", head, rows))],
        checks=checks,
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
        title = f"LongMemEval-S, at most {budget} tokens for each question"
        made.append(Table(title, "", head, rows))
    if found := results.read("languages.json"):
        shown = {(row["documents"], row["questions"]): str(row["shown"]) for row in found["rows"]}
        rows = [[name, shown[code, "en"], shown[code, "id"]] for code, name in LANGUAGES.items()]
        about = (
            f"One public project keeps {found['questions']} decisions with a title in each"
            " language. The title is the question. This is how often the right decision is shown."
        )
        head = ["Documents", "Asked in English", "Asked in Indonesian"]
        made.append(Table("The same decisions in two languages", about, head, rows))
    return _part(
        "Does search find the answer?",
        "No language model is needed to measure this. The lines that hold the answer are known, and"
        " a question counts when they are in what the agent gets. The questions about projects and"
        " chats are those for development, which were also used to choose the settings.",
        summary="Text search alone, without facts." if made else None,
        tables=[asdict(table) for table in made],
    )


def _both(counts: dict[str, dict[str, list[int]]], kind: str) -> list[int]:
    return [counts[language][kind][place] for language in ("en", "id") for place in (2, 1)]
