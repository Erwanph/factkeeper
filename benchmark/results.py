"""The files that every table is computed from.

They are written line by line while a run goes on, so an interrupted run loses at most one answer.
Text that may come from the private project goes to a folder that Git ignores. Its numbers go with
the others.
"""

import json
from pathlib import Path
from typing import Any

from benchmark.projects import Project
from benchmark.questions import HERE, PRIVATE

Row = dict[str, Any]
# What a published line leaves out when the text may come from the private project.
TEXTS = ("answer", "why")


class Results:
    def __init__(
        self, public: Path = HERE / "results", private: Path = PRIVATE / "results"
    ) -> None:
        self._public = public
        self._private = private
        self.answers = self._read("answers.jsonl")
        self.grades = self._read("grades.jsonl")
        # Grades that Erwan gave without seeing the arm or what the model thought.
        self.own_grades = self._read("own-grades.jsonl")

    def add_answer(self, project: Project, row: Row) -> None:
        self._add(self.answers, "answers.jsonl", project, row)

    def add_grade(self, project: Project, row: Row) -> None:
        self._add(self.grades, "grades.jsonl", project, row)

    def add_own_grade(self, project: Project, row: Row) -> None:
        self._add(self.own_grades, "own-grades.jsonl", project, row)

    def folder_for(self, project: Project) -> Path:
        return self._public if project.github else self._private

    def write(self, name: str, content: Row) -> None:
        self._public.mkdir(parents=True, exist_ok=True)
        text = json.dumps(content, indent=2, ensure_ascii=False)
        (self._public / name).write_text(f"{text}\n", "utf-8", newline="\n")

    def read(self, name: str) -> Row:
        file = self._public / name
        return json.loads(file.read_text("utf-8")) if file.exists() else {}

    def _add(self, rows: dict[str, Row], name: str, project: Project, row: Row) -> None:
        rows[row["id"]] = row
        # An agent that asks the memory itself can also find the private project in there.
        if project.github is None or self.answers.get(row["id"], {}).get("private"):
            _append(self._private / name, row)
            row = {key: value for key, value in row.items() if key not in TEXTS}
        _append(self._public / name, row)

    def _read(self, name: str) -> dict[str, Row]:
        """By ID. A later line replaces an earlier one, and private lines add their text."""
        rows: dict[str, Row] = {}
        for file in (self._public / name, self._private / name):
            if file.exists():
                for line in file.read_text("utf-8").splitlines():
                    row = json.loads(line)
                    rows[row["id"]] = rows.get(row["id"], {}) | row
        return rows


def _append(file: Path, row: Row) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8", newline="\n") as lines:
        lines.write(json.dumps(row, ensure_ascii=False) + "\n")
