"""The files that every table is computed from.

A run takes days, and the computer may stop at any moment of it. That costs at most one answer.
"""

import json
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from benchmark.questions import HERE

Row = dict[str, Any]

TRIES = 100


def write_whole(file: Path, text: str) -> None:
    """The old text or the new one, and never a part of it, also when the power fails meanwhile."""
    file.parent.mkdir(parents=True, exist_ok=True)
    draft = file.with_name(f"{file.name}.draft")
    with draft.open("w", encoding="utf-8", newline="\n") as lines:
        lines.write(text)
        lines.flush()
        os.fsync(lines.fileno())
    for tried in range(1, TRIES + 1):
        try:
            draft.replace(file)
            return
        except PermissionError:
            # Windows refuses this while somebody reads the old file, such as a virus scanner.
            if tried == TRIES:
                raise
            time.sleep(0.05)


def write_lines(file: Path, rows: Iterable[Row]) -> None:
    write_whole(file, "".join(f"{json.dumps(row, ensure_ascii=False)}\n" for row in rows))


def read_lines(file: Path) -> list[Row]:
    # Not splitlines(), which also cuts at characters that an answer may contain.
    lines = file.read_text("utf-8").split("\n") if file.exists() else []
    return [json.loads(line) for line in lines if line]


class Results:
    def __init__(self, folder: Path = HERE / "results") -> None:
        self.folder = folder
        self.answers = self._read("answers.jsonl")
        self.grades = self._read("grades.jsonl")
        # Grades that Erwan gave without seeing the arm or what the model thought.
        self.own_grades = self._read("own-grades.jsonl")

    def add_answer(self, row: Row) -> None:
        self._add(self.answers, "answers.jsonl", row)

    def add_grade(self, row: Row) -> None:
        self._add(self.grades, "grades.jsonl", row)

    def add_own_grade(self, row: Row) -> None:
        self._add(self.own_grades, "own-grades.jsonl", row)

    def write(self, name: str, content: Row) -> None:
        text = json.dumps(content, indent=2, ensure_ascii=False)
        write_whole(self.folder / name, f"{text}\n")

    def read(self, name: str) -> Row:
        file = self.folder / name
        return json.loads(file.read_text("utf-8")) if file.exists() else {}

    def _add(self, rows: dict[str, Row], name: str, row: Row) -> None:
        rows[row["id"]] = row
        write_lines(self.folder / name, rows.values())

    def _read(self, name: str) -> dict[str, Row]:
        return {row["id"]: row for row in read_lines(self.folder / name)}
