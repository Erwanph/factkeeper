"""Ask the model everything that is still missing. A run can stop at any point and go on later.

The free model answers fifty requests a day, so a run takes days. Nothing is asked twice: an answer
is kept under a hash of everything the model was shown, and is used again wherever that is the same.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from hashlib import sha256

from pydantic import BaseModel, ConfigDict

from benchmark import judge
from benchmark.arms import LOOPS, SYSTEM, Answered, Arms, Job
from benchmark.chats import SCOPE, Chat
from benchmark.memory import Memory
from benchmark.projects import Project
from benchmark.questions import Question
from benchmark.results import Results, Row
from factkeeper import extraction
from factkeeper.client import folder
from factkeeper.embedding import Embedder
from factkeeper.llm import ModelFailed, OpenRouter, ProviderBusy, Usage

NOTES_TOKENS = 2000
NOTES = (
    "Write the notes file that a coding agent reads at the start of every session in the project"
    ' "{project}". You get all of its documents. Put in what helps most with later questions: what'
    " the project is, how it is built and run, where things are, the important decisions with their"
    " reasons and dates, and what changed over time. Use short lines of plain Markdown. There is"
    " room for about 1,300 words, and what comes after that is cut off."
)
CLOSED_BOOK_TRIES = 3
CLOSED_BOOK = (
    "\n\nYou are shown nothing about this project now. Use what you remember of it from your"
    " training, and reply UNKNOWN where you do not remember. Answer every question."
)
# After so many failures in a row, the endpoint is the problem and not the question.
MOST_FAILURES = 3
# One history of chats holds about 115,000 tokens. It is read in one request, because every history
# is needed for a single question, and there are 450 of them.
CHAT_BATCH_TOKENS = 200_000


class ClosedBookAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int
    answer: str


class ClosedBookAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[ClosedBookAnswer]


@dataclass(frozen=True)
class Plan:
    """Which arms get which questions, and how often."""

    name: str
    questions: Sequence[Question]
    arms: Sequence[str]
    rounds: int = 1
    in_indonesian: Sequence[str] = ()
    # Questions that the model also gets without any tool, to see what it knows from its training.
    control: Sequence[Question] = ()

    def jobs(self) -> list[Job]:
        """Arms take turns question by question, so a slow day at the endpoint hurts all of them."""
        return [
            Job(arm, question, language, number)
            for number in range(1, self.rounds + 1)
            for question in self.questions
            for language in ("en", "id")
            for arm in self.arms
            if language == "en" or arm in self.in_indonesian
        ]


class Runner:
    def __init__(
        self,
        model: OpenRouter,
        arms: Arms,
        memory: Memory,
        results: Results,
        commit: str,
        say: Callable[[str], None] = print,
    ) -> None:
        self._model = model
        self._arms = arms
        self._memory = memory
        self._results = results
        self._commit = commit
        self._say = say

    def run(self, plan: Plan) -> None:
        """Raises QuotaUsedUp when the requests of today are gone, or ProviderBusy.

        Call it again later. With a model that remembers its replies nothing is lost.
        """
        projects = {question.project.name: question.project for question in plan.questions}
        for project in projects.values():
            if "A1" in plan.arms:
                self._write_notes(project)
            if {"A3", "A4", *LOOPS} & set(plan.arms):
                self._read_facts(project)
        jobs = {job.name: (job, self._arms.given(job)) for job in plan.jobs()}
        ids = {name: given.id_for(self._model.model, job) for name, (job, given) in jobs.items()}
        batches = [
            ([question for question in plan.control if question.project.name == name], attempt)
            for name in dict.fromkeys(question.project.name for question in plan.control)
            for attempt in range(1, CLOSED_BOOK_TRIES + 1)
        ]
        closed_book = {
            f"closed {question.key} en {attempt}": self._closed_book_id(asked, question, attempt)
            for asked, attempt in batches
            for question in asked
        }
        self._results.write(
            f"run-{plan.name}.json",
            {
                "model": self._model.model,
                "commit": self._commit,
                "projects": {name: project.commit for name, project in projects.items()},
                "arms": list(plan.arms),
                "rounds": plan.rounds,
                "jobs": ids,
                "closed_book": closed_book,
            },
        )
        known = (*plan.control, *plan.questions)
        self._grade(plan.name, known, only_full=True)  # what was answered on an earlier day
        for asked, attempt in batches:
            self._ask_without_tools(asked, attempt)
        failed = 0
        for number, (name, (job, given)) in enumerate(jobs.items(), 1):
            if ids[name] in self._results.answers:
                continue
            self._model.run_id = ids[name]
            try:
                answered = self._arms.answer(self._model, job, given)
            except ProviderBusy:
                raise
            except ModelFailed as error:
                self._say(f"{name}: no answer. {error}")
                failed += 1
                if failed == MOST_FAILURES:
                    raise
                continue
            failed = 0
            self._save(ids[name], job, answered)
            self._say(f"{number}/{len(jobs)} {name}: {len(answered.steps)} request(s)")
        self._grade(plan.name, known)

    def run_chats(self, name: str, chats: Sequence[Chat], arms: Sequence[str]) -> None:
        """Part B. Every history is filled, read for facts and asked before the next one begins."""
        questions = [chat.question for chat in chats]
        plan: Row = {
            "model": self._model.model,
            "commit": self._commit,
            "projects": {chats[0].question.project.name: chats[0].question.project.commit},
            "arms": list(arms),
            "rounds": 1,
            "jobs": dict[str, str](),
            "closed_book": {},
        }
        for number, chat in enumerate(chats, 1):
            memory = chat.memory(self._memory)
            if {"A3", "A4"} & set(arms):
                self._read_history(chat, memory)
            for arm in arms:
                job, given = Job(arm, chat.question), chat.given(memory, arm)
                answer_id = given.id_for(self._model.model, job)
                plan["jobs"][job.name] = answer_id
                self._results.write(f"run-{name}.json", plan)
                if answer_id not in self._results.answers:
                    self._model.run_id = answer_id
                    self._save(answer_id, job, self._arms.answer(self._model, job, given))
                    self._say(f"{number}/{len(chats)} {job.name}")
            if number % judge.AT_ONCE == 0:
                self._grade(name, questions)
        self._grade(name, questions)

    def _read_history(self, chat: Chat, memory: Memory) -> None:
        """The facts of one history. Another prompt or another model starts from nothing."""
        key = chat.question.key
        reading_id = _hash(self._model.model, key, extraction.READ_CHATS, extraction.COMPARE)
        costs = self._results.read("ingestion-chats.json")
        before = costs.get(key, {})
        if before.get("id") == reading_id and before["finished"]:
            return
        if before.get("id") != reading_id:
            memory.forget_facts(SCOPE)
        self._model.run_id = reading_id
        finished = False
        try:
            while memory.read_on(SCOPE, self._model, CHAT_BATCH_TOKENS):
                pass
            finished = True
        finally:
            spent = cost_of(memory.spent(reading_id))
            costs[key] = {"id": reading_id, "finished": finished, **memory.graph(SCOPE), **spent}
            self._results.write("ingestion-chats.json", costs)

    def _save(self, answer_id: str, job: Job, answered: Answered) -> None:
        used = sum(answered.steps, Usage())
        self._results.add_answer(
            job.question.project,
            {
                "id": answer_id,
                "question": job.question.key,
                "language": job.language,
                "round": job.round,
                "model": self._model.model,
                "answer": answered.text,
                "unknown": answered.unknown,
                "outcome": answered.outcome,
                "calls": answered.calls,
                "private": job.arm in LOOPS,
                "steps": [list(astuple(step)[:3]) for step in answered.steps],
                "list_price_usd": str(used.list_price_usd),
                "billed_usd": str(used.billed_usd),
                "seconds": answered.seconds,
                "at": _now(),
            },
        )

    def _write_notes(self, project: Project) -> None:
        """The notes file of A1. The same model writes it from the documents. Nobody edits it."""
        documents = "\n\n".join(
            f'<document path="{file.path}">\n{file.body}\n</document>'
            for file in folder.read(project.folder).files
        )
        prompt = NOTES.format(project=project.name)
        notes_id = _hash(self._model.model, prompt, documents, NOTES_TOKENS)
        costs = self._results.read("ingestion.json")
        if costs.get(project.name, {}).get("A1", {}).get("id") == notes_id:
            return
        self._model.run_id = notes_id
        reply = self._model.ask(
            "notes",
            [{"role": "system", "content": prompt}, {"role": "user", "content": documents}],
            effort="high",
            most_tokens=32_000,
        )
        if reply.truncated:
            raise ModelFailed(f"The notes about {project.name} were cut off.")
        file = self._results.folder_for(project) / "notes" / f"{project.name}.md"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(_first_lines(reply.text, self._memory.embedder), "utf-8", newline="\n")
        costs.setdefault(project.name, {})["A1"] = {"id": notes_id} | cost_of(reply.usage)
        self._results.write("ingestion.json", costs)
        self._say(f"Notes about {project.name} written.")

    def _read_facts(self, project: Project) -> None:
        """Fill the graph of A3 and A4. Another prompt or another model starts from nothing."""
        prompts = extraction.READ, extraction.COMPARE, extraction.BATCH_TOKENS
        reading_id = _hash(self._model.model, project.commit, *prompts)
        costs = self._results.read("ingestion.json")
        before = costs.get(project.name, {}).get("A3", {})
        if before.get("id") != reading_id:
            self._memory.forget_facts(project.name)
        elif before["finished"]:
            return
        self._model.run_id = reading_id
        finished = False
        try:
            while step := self._memory.read_on(project.name, self._model):
                done = f"{step.facts} facts, {step.left} passages left"
                self._say(f"{project.name}: {done if step.passages else 'compared facts'}")
            finished = True
        finally:
            spent = cost_of(self._memory.spent(reading_id))
            row = {
                "id": reading_id,
                "finished": finished,
                **self._memory.graph(project.name),
                **spent,
            }
            costs.setdefault(project.name, {}).update({"A3": row, "A4": row})
            self._results.write("ingestion.json", costs)

    def _closed_book_id(self, asked: Sequence[Question], question: Question, attempt: int) -> str:
        questions = [one.en for one in asked]
        return _hash(self._model.model, SYSTEM, CLOSED_BOOK, questions, question.key, attempt)

    def _ask_without_tools(self, asked: Sequence[Question], attempt: int) -> None:
        """What does the model know from its training? Such a question would not measure an arm."""
        ids = {question.key: self._closed_book_id(asked, question, attempt) for question in asked}
        if all(answer_id in self._results.answers for answer_id in ids.values()):
            return
        project = asked[0].project
        self._model.run_id = f"closed book {project.name} {attempt}"
        system = SYSTEM.format(project=project.github or project.name) + CLOSED_BOOK
        numbered = "\n".join(f"{number}. {one.en}" for number, one in enumerate(asked, 1))
        reply = self._model.ask(
            "closed book",
            [{"role": "system", "content": system}, {"role": "user", "content": numbered}],
            schema=ClosedBookAnswers,
        )
        if reply.truncated:
            raise ModelFailed("The answers without tools were cut off.")
        given = {
            one.number: one.answer
            for one in ClosedBookAnswers.model_validate_json(reply.text).answers
        }
        for number, question in enumerate(asked, 1):
            answered = Answered(given.get(number, "UNKNOWN"), "ok")
            self._save(ids[question.key], Job("closed", question, "en", attempt), answered)
        self._say(f"Asked {len(asked)} questions about {project.name} without tools.")

    def _grade(self, name: str, questions: Sequence[Question], only_full: bool = False) -> None:
        """A request can grade many answers. only_full leaves the rest until there are enough."""
        known = {question.key: question for question in questions}
        written = self._results.read(f"run-{name}.json")
        ids = dict.fromkeys([*written["jobs"].values(), *written["closed_book"].values()])
        open_ones = [
            (known[row["question"]], row)
            for answer_id in ids
            if (row := self._results.answers.get(answer_id))
            and judge.is_correct(known[row["question"]], row, self._results.grades) is None
        ]
        if only_full:
            open_ones = open_ones[: len(open_ones) // judge.AT_ONCE * judge.AT_ONCE]
        self._model.run_id = f"judge {name}"
        for question, grade in judge.grade(self._model, open_ones):
            self._results.add_grade(question.project, grade)
        if open_ones:
            self._say(f"Graded {len(open_ones)} answers.")


def cost_of(usage: Usage) -> Row:
    return {
        "input_tokens": usage.input_tokens,
        "cached_tokens": usage.cached_tokens,
        "output_tokens": usage.output_tokens,
        "list_price_usd": str(usage.list_price_usd),
        "billed_usd": str(usage.billed_usd),
        "at": _now(),
    }


def _first_lines(text: str, embedder: Embedder) -> str:
    """As many whole lines as fit into the size of the notes file."""
    lines = text.splitlines()
    while lines and embedder.count("\n".join(lines)) > NOTES_TOKENS:
        lines.pop()
    return "\n".join([*lines, ""])


def _hash(*parts: object) -> str:
    return sha256(json.dumps(parts).encode()).hexdigest()[:16]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
