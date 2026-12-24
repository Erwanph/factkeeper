"""What each arm gives the model besides the question, and how the model comes to an answer."""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from benchmark.memory import Memory
from benchmark.projects import Files, Project
from benchmark.questions import Language, Question
from factkeeper.llm import Message, OpenRouter, Usage
from factkeeper.memory.recall import Using

# A0 reads files, and A1 has a notes file. The others have a memory, and look into it in three ways.
LOOKS_INTO: dict[str, Using] = {"A2": "text", "A3": "graph", "A4": "both"}
ARMS = ("A0", "A1", *LOOKS_INTO)
BUDGET = 800  # tokens of recalled text
MOST_REQUESTS = 10  # for one answer with file tools

# The same words for every arm.
SYSTEM = (
    'You answer questions about the software project "{project}". Reply with one or two short'
    " sentences that give the exact names, numbers, dates or reasons the question asks for, in the"
    " language of the question. Use only what the project itself says. If you do not find the"
    " answer there, reply with the single word UNKNOWN."
)
LAST_REQUEST = "There are no more tool calls. Answer now, or reply UNKNOWN."


@dataclass(frozen=True)
class Job:
    arm: str
    question: Question
    language: Language = "en"
    round: int = 1

    @property
    def name(self) -> str:
        return f"{self.arm} {self.question.key} {self.language} {self.round}"


@dataclass(frozen=True)
class Given:
    """What the model sees first, and what it may do then."""

    messages: list[Message]
    tools: tuple[dict[str, Any], ...] = ()
    most_requests: int = 1

    def id_for(self, model: str, job: Job) -> str:
        """Two jobs with the same ID would ask the model the same thing, so it is asked once.

        That saves requests while the memory is being tuned. It also makes the comparison of two
        arms sharper: where both show the model the same text, chance cannot tell them apart.
        """
        asked = [
            model,
            job.question.project.commit,
            job.round,
            self.messages,
            self.tools,
            self.most_requests,
        ]
        return sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Answered:
    text: str
    outcome: str  # "ok", or "cut off" when it reached the token limit
    steps: list[Usage] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def unknown(self) -> bool:
        return re.match(r"\W*UNKNOWN\b", self.text) is not None


class Arms:
    def __init__(self, memory: Memory, notes_of: Callable[[Project], str]) -> None:
        self._memory = memory
        self._notes_of = notes_of
        self._files: dict[str, Files] = {}

    def given(self, job: Job) -> Given:
        project, question = job.question.project, job.question.asked(job.language)
        system = {"role": "system", "content": SYSTEM.format(project=project.name)}
        if job.arm == "A0":
            return Given(
                [system, {"role": "user", "content": question}], Files.TOOLS, MOST_REQUESTS
            )
        if job.arm == "A1":
            shown = f"Notes about the project:\n\n{self._notes_of(project)}"
        else:
            using = LOOKS_INTO[job.arm]
            recalled = self._memory.recall(project.name, question, BUDGET, using).text
            shown = f"From the project's memory:\n\n{recalled}"
        return Given([system, {"role": "user", "content": f"{shown}\n\nQuestion: {question}"}])

    def answer(self, model: OpenRouter, job: Job, given: Given) -> Answered:
        messages, steps, started = list(given.messages), [], time.perf_counter()
        for more in reversed(range(given.most_requests)):
            if given.tools and not more:
                messages.append({"role": "user", "content": LAST_REQUEST})
            reply = model.ask("answer", messages, tools=given.tools, may_use_tools=more > 0)
            steps.append(reply.usage)
            if reply.truncated or not reply.tool_calls:
                break
            messages.append(reply.message)
            for call in reply.tool_calls:
                result = self._files_of(job.question.project).use(call.name, call.arguments)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        seconds = round(time.perf_counter() - started, 1)
        return Answered(reply.text, "cut off" if reply.truncated else "ok", steps, seconds)

    def _files_of(self, project: Project) -> Files:
        if project.name not in self._files:
            self._files[project.name] = Files(project.folder)
        return self._files[project.name]
