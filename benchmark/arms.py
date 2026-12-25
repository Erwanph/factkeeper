"""What each arm gives the model besides the question, and how the model comes to an answer."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any, Protocol

from benchmark.memory import Memory
from benchmark.projects import Files, Project, Tools, use
from benchmark.questions import Language, Question
from factkeeper.llm import Message, OpenRouter, Usage
from factkeeper.memory.recall import Using

# A0 reads files, and A1 has a notes file. The others have a memory, and look into it in three ways.
LOOKS_INTO: dict[str, Using] = {"A2": "text", "A3": "graph", "A4": "both"}
ARMS = ("A0", "A1", *LOOKS_INTO)
# File tools, and the memory of A4 behind an interface. The model decides what it asks, and when.
LOOPS = ("A4-mcp", "A4-cli")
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
    # What a tool would say to the question itself. An agent is asked again when this changes.
    rests_on: str = ""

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
            self.rests_on,
        ]
        return sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Answered:
    text: str
    outcome: str  # "ok", or "cut off" when it reached the token limit
    steps: list[Usage] = field(default_factory=list)
    seconds: float = 0.0  # what the model took. Waiting for the endpoint is not in it
    calls: list[str] = field(default_factory=list)  # the tools it used, in this order

    @property
    def unknown(self) -> bool:
        return re.match(r"\W*UNKNOWN\b", self.text) is not None


class Interface(Protocol):
    """How an agent reaches a memory that it asks by itself."""

    words: str  # what it is told about the memory before the question
    tools: list[Any]
    runs: Tools


class Arms:
    def __init__(
        self,
        memory: Memory,
        notes_of: Callable[[Project], str],
        interfaces: Mapping[str, Interface] | None = None,
    ) -> None:
        self._memory = memory
        self._notes_of = notes_of
        self._interfaces = interfaces or {}
        self._files: dict[str, Files] = {}

    def given(self, job: Job) -> Given:
        project, question = job.question.project, job.question.asked(job.language)
        system = {"role": "system", "content": SYSTEM.format(project=project.name)}
        if job.arm == "A0":
            return Given(
                [system, {"role": "user", "content": question}], Files.TOOLS, MOST_REQUESTS
            )
        if job.arm in LOOPS:
            interface = self._interfaces[job.arm]
            told = {"role": "system", "content": f"{system['content']}\n\n{interface.words}"}
            return Given(
                [told, {"role": "user", "content": question}],
                (*Files.TOOLS, *interface.tools),
                MOST_REQUESTS,
                self._memory.recall(project.name, question, BUDGET, "both").text,
            )
        if job.arm == "A1":
            shown = f"Notes about the project:\n\n{self._notes_of(project)}"
        else:
            using = LOOKS_INTO[job.arm]
            recalled = self._memory.recall(project.name, question, BUDGET, using).text
            shown = f"From the project's memory:\n\n{recalled}"
        return Given([system, {"role": "user", "content": f"{shown}\n\nQuestion: {question}"}])

    def answer(self, model: OpenRouter, job: Job, given: Given) -> Answered:
        messages, steps, seconds = list(given.messages), list[Usage](), 0.0
        tools = self._tools_of(job) if given.tools else {}
        calls: list[str] = []
        for more in reversed(range(given.most_requests)):
            if given.tools and not more:
                messages.append({"role": "user", "content": LAST_REQUEST})
            reply = model.ask("answer", messages, tools=given.tools, may_use_tools=more > 0)
            steps.append(reply.usage)
            seconds += reply.seconds
            if reply.truncated or not reply.tool_calls:
                break
            messages.append(reply.message)
            for call in reply.tool_calls:
                if call.name in tools:  # and not one that the model made up
                    calls.append(call.name)
                result = use(tools, call.name, call.arguments)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        outcome = "cut off" if reply.truncated else "ok"
        return Answered(reply.text, outcome, steps, round(seconds, 1), calls)

    def _tools_of(self, job: Job) -> Tools:
        interface = self._interfaces.get(job.arm)
        files = self._files_of(job.question.project).runs
        return {**files, **interface.runs} if interface else files

    def _files_of(self, project: Project) -> Files:
        if project.name not in self._files:
            self._files[project.name] = Files(project.folder)
        return self._files[project.name]
