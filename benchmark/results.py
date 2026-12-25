"""The files that every table is computed from.

They are written line by line while a run goes on, so an interrupted run loses at most one answer.
"""

import json
from pathlib import Path
from typing import Any

from benchmark.questions import HERE

Row = dict[str, Any]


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
        self.folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(content, indent=2, ensure_ascii=False)
        (self.folder / name).write_text(f"{text}\n", "utf-8", newline="\n")

    def read(self, name: str) -> Row:
        file = self.folder / name
        return json.loads(file.read_text("utf-8")) if file.exists() else {}

    def _add(self, rows: dict[str, Row], name: str, row: Row) -> None:
        rows[row["id"]] = row
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / name).open("a", encoding="utf-8", newline="\n") as lines:
            lines.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _read(self, name: str) -> dict[str, Row]:
        """By ID. A later line replaces an earlier one."""
        file = self.folder / name
        lines = file.read_text("utf-8").splitlines() if file.exists() else []
        return {row["id"]: row for row in map(json.loads, lines)}
