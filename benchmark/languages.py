"""Does search find as much in Indonesian as in English? Asks no language model.

One public project keeps each of its decisions in both languages. The title of a decision is the
question, and what stands below the title is the document. So every question can be asked in four
ways, and nothing differs but the language.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from benchmark.memory import Memory
from benchmark.projects import Project
from factkeeper.client.folder import File
from factkeeper.text import secrets

PROJECT = Project("awcms", "aw", "83c128d05b6a8a2e403eace4bb9111bc13e04d81", "ahliweb/awcms")
DECISIONS = PROJECT.folder / "docs/adr"
LANGUAGES = ("en", "id")
_TITLE = re.compile(r"^# ADR-\d+ — (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Decision:
    number: str
    titles: dict[str, str]  # one for each language
    texts: dict[str, str]


def load(folder: Path = DECISIONS) -> list[Decision]:
    """Leaves out what has no title, and what the memory would refuse because of a secret."""
    found = []
    for indonesian in sorted(folder.glob("*.id.md")):
        english = indonesian.with_name(indonesian.name.replace(".id.md", ".md"))
        parts = {
            language: _TITLE.split(file.read_text("utf-8"), maxsplit=1)
            for language, file in zip(LANGUAGES, (english, indonesian), strict=True)
        }
        if all(len(part) == 3 and not secrets.find(part[2]) for part in parts.values()):
            titles = {language: part[1].strip() for language, part in parts.items()}
            texts = {language: part[2] for language, part in parts.items()}
            found.append(Decision(indonesian.name[:4], titles, texts))
    return found


def measure(memory: Memory, decisions: Sequence[Decision], budget: int) -> dict[str, Any]:
    """How often does recall show the right decision, and how often first?"""
    for language in LANGUAGES:
        files = []
        for one in decisions:
            text = one.texts[language]
            # The real name of the file holds the English title.
            files.append(File(f"{one.number}.md", text, sha256(text.encode()).hexdigest(), None))
        address = f"https://github.com/{PROJECT.github}#{language}"
        memory.store(_scope(language), address, "folder", files)
    asked = [one for one in decisions if one.titles["en"] != one.titles["id"]]
    found: dict[tuple[str, str], set[str]] = {}
    rows = []
    for documents in LANGUAGES:
        for questions in LANGUAGES:
            first, named, nothing, tokens = 0, 0, 0, 0
            shown = found.setdefault((documents, questions), set())
            for one in asked:
                answer = memory.recall(_scope(documents), one.titles[questions], budget, "text")
                numbers = [(item.path or "").removesuffix(".md") for item in answer.items]
                first += numbers[:1] == [one.number]
                nothing += not numbers
                tokens += answer.tokens
                if one.number in numbers:
                    shown.add(one.number)
                else:
                    named += any(f"ADR-{one.number}" in item.text for item in answer.items)
            rows.append(
                {
                    "documents": documents,
                    "questions": questions,
                    "first": first,
                    "shown": len(shown),
                    "only_named": named,  # by the text of another decision
                    "nothing": nothing,
                    "tokens": round(tokens / len(asked)),
                }
            )
    return {
        "commit": PROJECT.commit,
        "budget": budget,
        "documents": len(decisions),
        "questions": len(asked),
        "rows": rows,
        # Which questions does only one of the two languages answer?
        "shown_for_one_only": {
            documents: {
                "en": len(found[documents, "en"] - found[documents, "id"]),
                "id": len(found[documents, "id"] - found[documents, "en"]),
            }
            for documents in LANGUAGES
        },
    }


def _scope(language: str) -> str:
    return f"decisions-{language}"
