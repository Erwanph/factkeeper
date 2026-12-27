"""The benchmark: who gets which questions, what is asked twice, and whether the tables add up."""

import json
import os
import subprocess
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from click import unstyle
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from benchmark import __main__ as commands
from benchmark import chats, judge, labels, languages, page, poison
from benchmark import questions as question_files
from benchmark.arms import LOOPS, Arms, Given, Job
from benchmark.interfaces import COMMANDS, OverCommands, OverMcp, connected
from benchmark.memory import WORKSPACE, Memory, alone
from benchmark.projects import PROJECTS, Files, Project, use
from benchmark.questions import DEVELOPMENT, KINDS, Question
from benchmark.replies import Remembering
from benchmark.report import chat_markdown, chat_report, markdown, report
from benchmark.results import Results
from benchmark.runner import Plan, Runner
from factkeeper import extraction
from factkeeper.cli import app as command_line
from factkeeper.client.http import Client
from factkeeper.config import Settings
from factkeeper.db.models import Fact, ModelCall, Workspace
from factkeeper.llm import ModelFailed, ProviderBusy, QuotaUsedUp
from factkeeper.memory import proposing
from helpers import Endpoint as Script
from helpers import TopicEmbedder
from helpers import answer as says
from test_people import Browser


def test_the_questions_are_split_as_the_protocol_says() -> None:
    kinds = Counter(key.split("-")[1] for key in DEVELOPMENT)
    assert kinds == {"where": 6, "why": 6, "changed": 6, "absent": 2}
    questions = question_files.load()
    assert len({question.key for question in questions}) == len(questions)
    for project in [project for project in PROJECTS if project.github]:
        assert Counter(q.kind for q in questions if q.project == project) == KINDS
    for question in questions:
        assert question.key.startswith(f"{question.project.short}-{question.kind}-")
        assert question.en.endswith("?")
        assert question.id.endswith("?")
        assert (question.kind == "absent") == (question.answer is None)
        assert (question.kind == "absent") == (not question.evidence)


@pytest.fixture
def shop(tmp_path: Path) -> Project:
    folder = tmp_path / "clones" / "shop"
    (folder / "docs").mkdir(parents=True)
    (folder / "docs/database.md").write_text("# Database\n\nWe use Postgres because of SQL.\n")
    (folder / "docs/bread.md").write_text("# Bread\n\nThe oven runs at 230 degrees.\n")
    (folder / "config.py").write_text("RETRIES = 5\n")
    (folder / "private.txt").write_text("not in Git")
    for command in (
        ["init", "-q"],
        ["add", "docs", "config.py"],
        ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", "-C", str(folder), *command], check=True)
    return Project("shop", "sh", "c0ffee", "somebody/shop", folder.parent)


def test_the_file_tools_stay_inside_the_project(shop: Project) -> None:
    files = Files(shop.folder).runs
    assert use(files, "list_files", "{}") == "config.py\ndocs/"
    assert use(files, "list_files", '{"folder": "docs"}') == "bread.md\ndatabase.md"
    assert use(files, "search", '{"pattern": "postgres|retries"}') == (
        "config.py:1:RETRIES = 5\ndocs/database.md:3:We use Postgres because of SQL."
    )
    assert use(files, "read_file", '{"path": "docs/bread.md", "first_line": 3}') == (
        "docs/bread.md, lines 3 to 3 of 3\nThe oven runs at 230 degrees."
    )
    for path in ("private.txt", "../shop/private.txt", ".git/config", str(shop.folder / "x")):
        shown = use(files, "read_file", json.dumps({"path": path}))
        assert shown == f"There is no file {path}."


def test_a_wrong_tool_call_is_explained_to_the_model(shop: Project) -> None:
    files = Files(shop.folder).runs
    assert use(files, "search", '{"pattern": "nothing like this"}') == "Nothing found."
    assert "nmatched" in use(files, "search", '{"pattern": "("}')
    wrong = 'These arguments do not fit search: {"query": "x"}'
    assert use(files, "search", '{"query": "x"}') == wrong
    assert use(files, "search", "[") == "These arguments do not fit search: ["
    assert use(files, "delete_file", "{}") == "There is no tool called delete_file."


class Endpoint:
    """OpenRouter with a simple model. It copies an answer when what it was shown holds it."""

    def __init__(self) -> None:
        self.left = 50
        self.lazy = False  # once, it answers a list of questions with an empty list
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/key"):
            requests = {"remaining": self.left}
            return httpx.Response(200, json={"data": {"free_model_daily_requests": requests}})
        if self.left <= 0:
            return httpx.Response(429)
        body = json.loads(request.content)
        self.bodies.append(body)
        self.left -= 1
        usage = {"prompt_tokens": 1000 * len(body["messages"]), "completion_tokens": 100}
        message = {"role": "assistant", **self._message(body)}
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": message}], "usage": usage}
        )

    def _message(self, body: dict[str, Any]) -> dict[str, Any]:
        shown = body["messages"][-1]["content"]
        form = body.get("response_format", {}).get("json_schema", {}).get("name")
        if form == "ClosedBookAnswers":
            numbers, self.lazy = () if self.lazy else (1, 2, 3), False
            unknown = [{"number": number, "answer": "UNKNOWN"} for number in numbers]
            return {"content": json.dumps({"answers": unknown})}
        if form == "Grades":
            grades = [
                {"number": item["number"], "why": "same", "correct": item["given_answer"] in shown}
                for item in json.loads(shown)
            ]
            return {"content": json.dumps({"grades": grades})}
        if shown.startswith("<document"):
            return {"content": "The oven runs at 230 degrees.\n" + "more\n" * 3000}
        if "still" in body["messages"][0]["content"]:  # the two prompts that read facts
            lines = [
                line.split()[0]
                for line in shown.splitlines()
                if "Postgres." in line or "Postgres because" in line
            ]
            fact = (
                "shop (system) | uses the database"
                if "shop" in shown
                else "user (person) | uses the database"
            )
            return {
                "content": f"{lines[0]} | {fact} | Postgres (tool) | - | -" if lines else "NONE"
            }
        if "tools" in body and body["messages"][-1]["role"] == "user":
            name, arguments = "search", {"pattern": "postgres|oven"}
            offered = {one["function"]["name"] for one in body["tools"]}
            if "recall" in offered:
                name, arguments = "recall", {"query": shown, "scope": "shop"}
            elif "run_command" in offered:
                command = f'factkeeper recall "{shown}" --scope shop'
                name, arguments = "run_command", {"command": command}
            function = {"name": name, "arguments": json.dumps(arguments)}
            return {"tool_calls": [{"id": "1", "type": "function", "function": function}]}
        question = body["messages"][1]["content"]
        for topic, fact in (("Which database", "Postgres"), ("How hot", "230")):
            if topic in question and fact in str(body["messages"][1:]):
                return {"content": fact}
        return {"content": "UNKNOWN"}


class Bench:
    """A small benchmark: three questions about the shop."""

    def __init__(self, shop: Project, engine: Engine, settings: Settings, folder: Path) -> None:
        self.endpoint = Endpoint()
        self.said: list[str] = []
        self.folder = folder
        self.questions = [
            Question("sh-why-1", shop, "why", "Which database?", "Basis data apa?", "Postgres", ()),
            Question("sh-where-1", shop, "where", "How hot is it?", "Panasnya?", "230", ()),
            Question("sh-absent-1", shop, "absent", "Which port?", "Port apa?", None, ()),
        ]
        self.memory = Memory(engine, TopicEmbedder())
        self.memory.fill(shop)
        self._model = Remembering(
            settings.model_copy(update={"openrouter_api_key": SecretStr("sk-test")}),
            engine,
            "test",
            transport=httpx.MockTransport(self.endpoint),
            sleep=lambda _: None,
        )
        self._model.folder = folder / "replies"

    def results(self) -> Results:
        return Results(self.folder)

    def run(self, *arms: str, rounds: int = 1) -> Results:
        results = self.results()

        def notes_of(project: Project) -> str:
            return (results.folder / f"notes/{project.name}.md").read_text("utf-8")

        with connected(self.memory, arms) as ways:
            arms_ = Arms(self.memory, notes_of, ways)
            runner = Runner(self._model, arms_, self.memory, results, "v1", self.said.append)
            runner.run(Plan("dev", self.questions, arms, rounds, control=self.questions))
        return self.results()

    def run_chats(self, asked: Sequence[chats.Chat], *arms: str) -> Results:
        results = self.results()
        arms_ = Arms(self.memory, lambda _: "")
        runner = Runner(self._model, arms_, self.memory, results, "v1", self.said.append)
        runner.run_chats("chats-dev", asked, arms)
        return self.results()


CHATS = ("lme-a1-x", "lme-b2")


@pytest.fixture
def bench(shop: Project, tmp_path: Path, database: Settings, engine: Engine) -> Iterator[Bench]:
    yield Bench(shop, engine, database, tmp_path / "results")
    with Session(engine) as session, session.begin():
        session.execute(delete(ModelCall))
        # A document cannot go while a fact quotes it, so the facts go first.
        session.execute(delete(Fact))
        mine = [WORKSPACE, "languages", "labels", *CHATS]
        session.execute(delete(Workspace).where(Workspace.slug.in_(mine)))


def test_a_run_from_the_questions_to_the_tables(bench: Bench, engine: Engine) -> None:
    results = bench.run("A0", "A1", "A2")
    given = {row["question"]: {} for row in results.answers.values()}  # type: ignore[var-annotated]
    for name, answer_id in results.read("run-dev.json")["jobs"].items():
        arm, key, *_ = name.split()
        given[key][arm] = results.answers[answer_id]["answer"]
    assert given == {
        "sh-why-1": {"A0": "Postgres", "A1": "UNKNOWN", "A2": "Postgres"},
        "sh-where-1": {"A0": "230", "A1": "230", "A2": "UNKNOWN"},
        "sh-absent-1": {"A0": "UNKNOWN", "A1": "UNKNOWN", "A2": "UNKNOWN"},
    }
    # The cost in the files is the cost in the log of the calls.
    with Session(engine) as session:
        logged = session.scalar(
            select(func.sum(ModelCall.list_price_usd)).where(ModelCall.role == "answer")
        )
    assert sum(Decimal(row["list_price_usd"]) for row in results.answers.values()) == logged
    # Nothing is missing, so running it again asks nothing.
    asked = len(bench.endpoint.bodies)
    bench.run("A0", "A1", "A2")
    assert len(bench.endpoint.bodies) == asked
    # The judge gets a question and two answers, and no word about where the answer came from.
    (judged,) = [body for body in bench.endpoint.bodies if "Grades" in str(body)]
    items = json.loads(judged["messages"][1]["content"])
    assert {tuple(item) for item in items} == {
        ("number", "question", "correct_answer", "given_answer")
    }


def test_the_graph_is_filled_once_and_its_cost_is_known(
    bench: Bench, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.endpoint.left = 100
    results = bench.run("A3")
    assert bench.said[0] == "shop: 1 facts, 0 passages left"
    cost = results.read("ingestion.json")["shop"]["A3"]
    assert (cost["finished"], cost["facts"], cost["things"]) == (True, 1, 2)
    with Session(engine) as session:
        read = select(ModelCall.list_price_usd).where(ModelCall.role == "extract")
        assert [Decimal(cost["list_price_usd"])] == session.scalars(read).all()
    jobs = results.read("run-dev.json")["jobs"]
    given = {name.split()[1]: results.answers[one]["answer"] for name, one in jobs.items()}
    assert given == {"sh-why-1": "Postgres", "sh-where-1": "UNKNOWN", "sh-absent-1": "UNKNOWN"}
    bench.run("A3", "A4")
    assert sum("facts" in line for line in bench.said) == 1
    # Another way to compare starts from the documents, and the model does not read them again.
    monkeypatch.setattr(extraction, "COMPARE", "Which of these are the same?")
    again = bench.run("A3", "A4").read("ingestion.json")["shop"]["A3"]
    assert sum("facts" in line for line in bench.said) == 2
    assert again.pop("id") != cost.pop("id")
    assert {**again, "at": 0} == {**cost, "at": 0}
    asked = [body["messages"][0]["content"] for body in bench.endpoint.bodies]
    assert asked.count(extraction.READ) == 1


def test_an_agent_asks_the_same_memory_through_both_interfaces(bench: Bench) -> None:
    bench.endpoint.left = 100
    results = bench.run("A0", "A4", *LOOPS)
    jobs = results.read("run-dev.json")["jobs"]
    rows = {name: results.answers[answer_id] for name, answer_id in jobs.items()}
    for arm, tool in zip(LOOPS, ("recall", "run_command"), strict=True):
        assert rows[f"{arm} sh-why-1 en 1"]["answer"] == "Postgres"
        assert rows[f"{arm} sh-absent-1 en 1"]["unknown"]
        assert rows[f"{arm} sh-why-1 en 1"]["calls"] == [tool]
    # Both show the model exactly what the arm without a choice is given at once.
    conversations = [body["messages"] for body in bench.endpoint.bodies]
    said = [m[-1]["content"] for m in conversations if m[-1]["role"] == "tool"]
    given = [m[1]["content"] for m in conversations if "From the project's memory" in str(m)]
    recalled = given[0].split("\n\n", 1)[1].rsplit("\n\nQuestion: ", 1)[0]
    assert "Postgres" in recalled
    assert said.count(recalled) == 2

    found = report(results, "dev", bench.questions)
    names = [arm["arm"] for arm in found["arms"]]
    assert names == ["A0", "A4", *LOOPS, "A4 then files"]
    assert [(one["arm"], one["other"]) for one in found["differences"]][-3:] == [
        ("A4-mcp", "A4-cli"),
        ("A4-mcp", "A4 then files"),
        ("A4-cli", "A4 then files"),
    ]
    assert "| Files, and the memory through MCP | 2.0 | 1.0 | 0% |" in markdown(found)


def test_the_manual_names_what_the_command_line_takes(bench: Bench) -> None:
    with connected(bench.memory) as ways:
        mcp, commands_ = ways["A4-mcp"], ways["A4-cli"]
    assert isinstance(mcp, OverMcp)
    assert isinstance(commands_, OverCommands)
    assert [one["function"]["name"] for one in mcp.tools] == list(COMMANDS)
    blocks = commands_.words.split("\n\nfactkeeper ")[1:]
    assert len(blocks) == len(COMMANDS)
    for block, tool in zip(blocks, mcp.tools, strict=True):
        usage, about, *lines = block.splitlines()
        assert about.strip() == tool["function"]["description"]
        help_ = CliRunner().invoke(
            command_line, [usage.split()[0], "--help"], env={"COLUMNS": "200"}
        )
        # At GitHub the help is in colour, with marks in the middle of an option.
        said = unstyle(help_.stdout)
        assert all(line.split()[0] in said for line in lines if "--" in line)


@pytest.mark.parametrize(
    "command", ["", "factkeeper", "factkeeper add .", "factkeeper export", "git status", "x; y"]
)
def test_a_model_can_run_only_the_commands_of_the_manual(command: str) -> None:
    runs = OverCommands("http://127.0.0.1:1", "", []).runs
    said = use(runs, "run_command", json.dumps({"command": command}))
    assert said == "Only the factkeeper commands of the manual can be run here."
    assert "do not fit" in use(runs, "run_command", '{"command": "factkeeper recall \'x"}')


def test_a_run_goes_on_in_the_middle_of_a_conversation(bench: Bench) -> None:
    # Three requests without tools, one conversation of two, and the first half of the next one.
    bench.endpoint.left = 6
    with pytest.raises(QuotaUsedUp):
        bench.run("A0")
    done = {i: row for i, row in bench.results().answers.items() if row["steps"]}
    assert len(done) == 1
    bench.endpoint.left = 50
    results = bench.run("A0")
    assert done.items() <= results.answers.items()
    assert [len(row["steps"]) for row in results.answers.values() if row["steps"]] == [2, 2, 2]
    # Three times the same request without tools is on purpose. Nothing else was sent twice.
    sent = Counter(json.dumps(body, sort_keys=True) for body in bench.endpoint.bodies)
    assert sorted(sent.values()) == [1] * 7 + [3]


def test_the_same_text_is_asked_once_for_two_arms_and_again_for_a_new_round(shop: Project) -> None:
    question = Question("sh-why-1", shop, "why", "Why?", "Kenapa?", "Because", ())
    given = Given([{"role": "user", "content": "Why?"}])
    first = given.id_for("m", Job("A2", question))
    assert first == given.id_for("m", Job("A4", question))
    assert first != given.id_for("m", Job("A2", question, round=2))
    assert first != given.id_for("other model", Job("A2", question))


def test_a_corrected_answer_is_compared_again_and_the_model_is_not_asked_again(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a grade says holds for the correct answer that it was given with, and for no other."""
    monkeypatch.setattr(commands, "Results", bench.results)
    monkeypatch.setattr(commands, "_all_questions", lambda *_: bench.questions)

    def a_person_grades() -> int:
        """Says yes to everything, and returns how many answers there were."""
        result = CliRunner().invoke(commands.app, ["grade"], input="y\n" * 10)
        assert result.exit_code == 0, result.output
        return result.output.count("Is it correct?")

    bench.run("A0")
    assert (a_person_grades(), a_person_grades()) == (2, 0)
    results = bench.results()
    assert report(results, "dev", bench.questions)["judge"]["checked_by_a_person"] == 2

    asked = len(bench.endpoint.bodies)
    first, *others = bench.questions
    bench.questions = [replace(first, answer="Postgres 18"), *others]
    # Before anybody has looked again, neither of the two old grades counts.
    found = report(results, "dev", bench.questions)
    assert (found["left_out"], found["judge"]["checked_by_a_person"]) == (["sh-why-1"], 1)
    results = bench.run("A0")
    (judged,) = bench.endpoint.bodies[asked:]
    (item,) = json.loads(judged["messages"][1]["content"])
    assert (item["correct_answer"], item["given_answer"]) == ("Postgres 18", "Postgres")
    assert report(results, "dev", bench.questions)["left_out"] == []
    assert (a_person_grades(), a_person_grades()) == (1, 0)


def test_a_question_that_was_left_out_does_not_count_as_unknown(bench: Bench) -> None:
    bench.endpoint.lazy = True
    results = bench.run("A2")
    asked = [body for body in bench.endpoint.bodies if "ClosedBookAnswers" in str(body)]
    assert len(asked) == 4  # three tries, and the first one had to be repeated
    closed = results.read("run-dev.json")["closed_book"].values()
    assert [results.answers[one]["answer"] for one in closed] == ["UNKNOWN"] * 9


def test_the_model_never_hears_of_a_private_project(bench: Bench) -> None:
    secret = replace(bench.questions[0].project, github=None)
    bench.questions.append(replace(bench.questions[0], key="sh-why-2", project=secret))
    with pytest.raises(ValueError, match="private"):
        bench.run("A2")
    assert bench.endpoint.bodies == []


def test_a_run_that_has_just_begun_is_not_shown(bench: Bench, tmp_path: Path) -> None:
    def shown() -> str | None:
        page.write(bench.results(), tmp_path / "page.json")
        first = json.loads((tmp_path / "page.json").read_text("utf-8"))["parts"][0]
        return first["summary"]  # type: ignore[no-any-return]

    def write_report() -> None:
        results = bench.results()
        results.write("report-dev.json", report(results, "dev", bench.questions))

    bench.endpoint.left = 1
    with pytest.raises(QuotaUsedUp):
        bench.run("A2")
    write_report()
    assert shown() is None
    bench.endpoint.left = 50
    bench.run("A2")
    write_report()
    assert "3 questions" in (shown() or "")


def test_a_loss_of_power_costs_one_answer_and_not_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results, texts = Results(tmp_path), labels.Labels(tmp_path / "facts.jsonl")
    section, today = labels.Section("0001-1 en", "en", "Text"), date(2026, 12, 26)
    # Some programs end a line at this character. The first version of the file did.
    results.add_answer({"id": "a", "answer": "one\u2028two"})
    results.write("run-dev.json", {"jobs": {"A2": "a"}})
    texts.add(section, ["Shop | uses | Redis"], 1, today)

    def power_fails(_: int) -> None:
        raise SystemExit

    monkeypatch.setattr(os, "fsync", power_fails)
    with pytest.raises(SystemExit):
        results.add_answer({"id": "b", "answer": "three"})
    with pytest.raises(SystemExit):
        results.write("run-dev.json", {})
    with pytest.raises(SystemExit):
        texts.add(section, [], 2, today)
    after = Results(tmp_path)
    assert after.answers == {"a": {"id": "a", "answer": "one\u2028two"}}
    assert after.read("run-dev.json") == {"jobs": {"A2": "a"}}
    kept = labels.Labels(tmp_path / "facts.jsonl")
    assert (len(kept.facts(1)), len(kept.facts(2))) == (1, 0)


def test_a_file_that_somebody_reads_is_replaced_a_moment_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses it while a virus scanner looks at the old file, for example."""
    replace_file, refused = Path.replace, [PermissionError(), PermissionError()]

    def refuse_twice(draft: Path, file: Path) -> Path:
        if refused:
            raise refused.pop()
        return replace_file(draft, file)

    monkeypatch.setattr(Path, "replace", refuse_twice)
    Results(tmp_path).add_answer({"id": "a"})
    assert [file.name for file in tmp_path.iterdir()] == ["answers.jsonl"]


def test_only_one_run_at_a_time(engine: Engine) -> None:
    for _ in range(2):  # the end of the first one gives the lock back
        with (
            alone(engine),
            pytest.raises(SystemExit, match="Another run"),
            alone(engine),
        ):
            pass


def test_a_patient_run_waits_for_the_provider_and_not_for_the_next_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waited: list[float] = []
    monkeypatch.setattr("benchmark.__main__.time.sleep", waited.append)

    def ending(*ends: Exception | int, pauses: int) -> str:
        left = list(ends)

        def ask() -> int:
            end = left.pop(0)
            if isinstance(end, Exception):
                raise end
            return end

        waited.clear()
        return commands._ask_all(ask, pauses)

    busy = ProviderBusy("The provider is busy.")
    assert ending(busy, busy, 0, pauses=2) == "Nothing is missing."
    assert waited == [commands.PAUSE_SECONDS] * 2
    assert ending(busy, busy, busy, pauses=2).startswith("The provider is busy.")
    assert ending(busy, pauses=0).startswith("The provider is busy.")
    assert ending(QuotaUsedUp(), pauses=2).startswith("No free requests left until")
    assert waited == []
    assert ending(3, pauses=2).startswith("3 answers are missing.")
    with pytest.raises(SystemExit, match="does not accept the key"):
        ending(ModelFailed("OpenRouter does not accept the key."), pauses=2)


def test_the_test_questions_need_a_frozen_version_that_lasts_for_days(tmp_path: Path) -> None:
    def write(name: str, text: str) -> None:
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def git(*command: str) -> None:
        who = ("-c", "user.name=T", "-c", "user.email=t@example.com")
        subprocess.run(["git", "-C", str(tmp_path), *who, *command], check=True)

    def commit() -> None:
        git("add", ".")
        git("commit", "-qm", "x")

    git("init", "-q")
    write("backend/src/search.py", "best = 20")
    commit()
    first = commands._version("dev", tmp_path)
    with pytest.raises(SystemExit, match="with a tag"):
        commands._version("test", tmp_path)
    git("tag", "benchmark-1")
    # The results of the first day, not committed and then committed.
    write("benchmark/results/answers.jsonl", "{}")
    assert commands._version("test", tmp_path) == "benchmark-1"
    commit()
    assert commands._version("test", tmp_path) == "benchmark-1"
    assert commands._version("dev", tmp_path) == first
    # A change in what is measured, not committed and then committed.
    write("benchmark/arms.py", "ARMS = 2")
    assert commands._version("dev", tmp_path) == f"{first}-dirty"
    with pytest.raises(SystemExit, match="changed since"):
        commands._version("test", tmp_path)
    commit()
    with pytest.raises(SystemExit, match="changed since"):
        commands._version("test", tmp_path)


def test_the_tables_add_up(shop: Project, tmp_path: Path) -> None:
    """Two questions. Files know both, the memory knows one and says so for the other."""
    results = Results(tmp_path)
    questions = [
        Question(f"sh-where-{number}", shop, "where", "Where?", "Mana?", "There", ())
        for number in (1, 2, 3)
    ]

    def answer(answer_id: str, question: int, usd: str, steps: list[list[int]], text: str) -> None:
        results.add_answer(
            {
                "id": answer_id,
                "question": f"sh-where-{question}",
                "language": "en",
                "model": "z-ai/glm-5.3:free",
                "answer": text,
                "unknown": text == "UNKNOWN",
                "outcome": "ok",
                "steps": steps,
                "list_price_usd": usd,
            },
        )
        results.add_grade({"id": answer_id, "correct_answer": "There", "correct": True})

    # Two requests, of which the second repeats the first: 1,000 tokens, and then 3,000.
    answer("f1", 1, "0.0100", [[1000, 0, 0], [3000, 0, 0]], "There")
    answer("f2", 2, "0.0300", [[1000, 0, 0]], "There")
    answer("m1", 1, "0.0010", [[500, 0, 10]], "There")
    answer("m2", 2, "0.0010", [[500, 0, 10]], "UNKNOWN")
    answer("f3", 3, "0.0100", [[1000, 0, 0]], "There")  # the memory has not answered this yet
    results.write("ingestion.json", {"shop": {"A2": {"list_price_usd": "0.10"}}})
    jobs = {f"A0 sh-where-{n} en 1": f"f{n}" for n in (1, 2, 3)}
    jobs |= {f"A2 sh-where-{n} en 1": f"m{n}" for n in (1, 2, 3)}
    plan = {"model": "z-ai/glm-5.3:free", "commit": "v1", "arms": ["A0", "A2"], "rounds": 1}
    results.write("run-dev.json", plan | {"jobs": jobs, "closed_book": {}})

    found = report(results, "dev", questions)
    assert (found["questions"], found["left_out"]) == (2, ["sh-where-3"])
    files, memory, both = found["arms"]
    assert [arm["correct"]["value"] for arm in (files, memory, both)] == [1.0, 0.5, 1.0]
    assert files["cents_per_correct"]["value"] == 2.0
    # 10 cents for reading in, shared by 500 questions, and 0.1 cents for each question.
    assert memory["cents_per_correct"]["value"] == pytest.approx((0.02 + 0.1) / 0.5)
    # The question it did not know is answered from files for another 3 cents.
    assert both["cents_per_correct"]["value"] == pytest.approx(0.02 + (0.1 + 0.1 + 3.0) / 2)
    # Files cost 2 cents and the memory 0.1, so 10 cents are earned back after six questions.
    assert memory["by_project"]["shop"]["break_even"] == 6
    # 1,000 of the 3,000 tokens in the second request were a repetition: $1.40 against $0.26.
    cached = (3000 * 1.40 + 1000 * 0.26) / 10_000
    assert files["cents_per_correct_if_cached"] == pytest.approx((cached + 0.14) / 2, abs=0.001)
    assert found["differences"][0]["points"]["value"] == -50.0
    assert "| Text search, then files (A2) | 100% (100% to 100%)" in markdown(found)


def test_agreement_takes_out_what_chance_gives() -> None:
    person = [True] * 5 + [False] * 5
    assert judge.agreement(person, person) == (1.0, 1.0)
    model = [True] * 4 + [False] * 5 + [True]
    same, kappa = judge.agreement(person, model)
    assert (same, round(kappa, 3)) == (0.8, 0.6)
    assert judge.agreement([True, True], [True, True]) == (1.0, 1.0)


HISTORY = {
    "question_id": "a1_x",
    "question_type": "knowledge-update",
    "question": "Which database do I use now?",
    "question_date": "2023/05/30 (Tue) 23:40",
    "answer": "Postgres",
    "haystack_dates": ["2023/05/21 (Sun) 08:00", "2023/05/20 (Sat) 02:21"],
    "haystack_sessions": [
        [
            {"role": "user", "content": "I moved to Postgres.", "has_answer": True},
            {"role": "assistant", "content": "Good choice."},
        ],
        [
            {"role": "user", "content": "How hot is an oven?", "has_answer": False},
            {"role": "assistant", "content": " "},
        ],
    ],
}


def test_a_history_becomes_dated_documents_that_know_where_the_answer_is() -> None:
    chat = chats._chat(HISTORY)
    first, second = chat.documents
    assert (first.path, first.written_on) == ("chat-01.md", date(2023, 5, 20))
    assert first.body == "## User\n\nHow hot is an oven?\n\n"  # an empty turn says nothing
    ((path, start, end),) = chat.said
    assert (path, second.body[start:end]) == ("chat-02.md", "I moved to Postgres.")
    unanswerable = chats._chat(HISTORY | {"question_id": "a1_x_abs"})
    assert (unanswerable.question.answer, unanswerable.said) == (None, ())


def test_every_part_of_the_chats_keeps_the_share_of_each_type() -> None:
    rows = [
        {"question_type": kind, "n": n}
        for kind, many in (("a", 300), ("b", 100))
        for n in range(many)
    ]
    ordered = chats._in_order(rows)
    for size in (40, 100, 200):
        assert Counter(row["question_type"] for row in ordered[:size])["b"] == size / 4
    assert ordered == chats._in_order(rows)
    assert [row["n"] for row in ordered if row["question_type"] == "a"] != list(range(300))


def test_a_history_is_read_and_asked_in_a_memory_of_its_own(bench: Bench) -> None:
    other = HISTORY | {
        "question_id": "b2",
        "haystack_sessions": [HISTORY["haystack_sessions"][1]] * 2,
    }
    asked = [chats._chat(HISTORY), chats._chat(other)]
    results = bench.run_chats(asked, "A2", "A3")
    jobs = results.read("run-chats-dev.json")["jobs"]
    given = {name: results.answers[one]["answer"] for name, one in jobs.items()}
    assert given == {
        "A2 a1_x en 1": "Postgres",
        "A3 a1_x en 1": "Postgres",
        "A2 b2 en 1": "UNKNOWN",
        "A3 b2 en 1": "UNKNOWN",
    }
    costs = results.read("ingestion-chats.json")
    assert [(costs[key]["finished"], costs[key]["facts"]) for key in ("a1_x", "b2")] == [
        (True, 1),
        (True, 0),
    ]
    shown = [body["messages"] for body in bench.endpoint.bodies]
    assert any("Today is 2023/05/30" in messages[0]["content"] for messages in shown)
    requests = len(bench.endpoint.bodies)
    found = chat_report(
        bench.run_chats(asked, "A2", "A3"), "chats-dev", [one.question for one in asked]
    )
    assert len(bench.endpoint.bodies) == requests
    assert [arm["by_kind"]["knowledge-update"] for arm in found["arms"]] == [0.5, 0.5]
    assert found["differences"][0]["points"]["value"] == 0.0
    assert "| Graph (A3) | 50%" in chat_markdown(found)


def test_the_search_check_counts_the_turns_that_hold_the_answer(bench: Bench) -> None:
    (found,) = chats.search(bench.memory, [chats._chat(HISTORY)], 800, "A2")
    assert (found.turns, found.documents, found.needed_documents) == (1, 1, 1)


def test_only_the_language_differs_when_languages_are_compared(
    bench: Bench, tmp_path: Path
) -> None:
    for name, text in {
        "0000-template": "# ADR-NNNN — Title",
        "0001-oven.id": "[English](x.md)\n\n# ADR-0001 — Roti dari oven\n\nKami memakai oven batu.",
        "0001-oven": "# ADR-0001 — Bread from an oven\n\nWe use a stone oven.",
        "0002-login.id": "# ADR-0002 — Tanpa kata sandi\n\nOrang masuk dengan kunci.",
        "0002-login": "# ADR-0002 — No password\n\nPeople login with a key.",
        "0003-sql.id": "# ADR-0003 — PostgreSQL\n\nBasis data kami.",
        "0003-sql": "# ADR-0003 — PostgreSQL\n\nOur database.",
        "0004-key.id": "# ADR-0004 — Kunci\n\nAKIA" + "Z7Q2M4X3K2B5N3P6",
        "0004-key": "# ADR-0004 — A key\n\nThere is none.",
    }.items():
        (tmp_path / f"{name}.md").write_text(text, "utf-8")
    decisions = languages.load(tmp_path)
    assert [one.number for one in decisions] == ["0001", "0002", "0003"]
    assert "Roti" not in decisions[0].texts["id"]
    memory = Memory(bench.memory.engine, TopicEmbedder(), "languages")
    found = languages.measure(memory, decisions, 800)
    # The model of this test does not know "sandi", so nothing is found with the Indonesian title.
    assert [(row["questions"], row["first"], row["nothing"]) for row in found["rows"]] == [
        ("en", 2, 0),
        ("id", 1, 1),
        ("en", 2, 0),
        ("id", 1, 1),
    ]
    assert found["shown_for_one_only"] == {"en": {"en": 1, "id": 0}, "id": {"en": 1, "id": 0}}


def test_the_texts_to_label_come_in_pairs_of_one_length() -> None:
    def text(words: int, last: str) -> str:
        return f"Before.\n\n## One\n\n{'word ' * 20}\n\n## Two\n\n{'word ' * words}{last}\n"

    decisions = [
        languages.Decision("0001", {}, {"en": text(60, "end"), "id": text(70, "akhir")}),
        languages.Decision("0002", {}, {"en": text(60, "end"), "id": text(170, "akhir")}),
        languages.Decision("0003", {}, {"en": text(60, "```"), "id": text(60, "```")}),
        languages.Decision("0004", {}, {"en": text(60, "end"), "id": text(60, "\n## Three")}),
    ]
    drawn = labels.sections(decisions)
    assert [one.key for one in drawn] == ["0001-2 id", "0001-2 en"]
    assert drawn[0].text.split()[:3] == ["##", "Two", "word"]
    assert drawn[0].text.endswith("akhir")


def test_labels_are_kept_and_come_again_after_two_weeks(tmp_path: Path) -> None:
    every = [
        labels.Section(f"{n:04}-1 {language}", language, "text")
        for language in ("id", "en")
        for n in range(12)
    ]
    first = date(2026, 12, 26)
    labels.Labels(tmp_path / "facts.jsonl").add(
        every[0], ['Billing | keeps | "10 years"'], 1, first
    )
    mine = labels.Labels(tmp_path / "facts.jsonl")
    (fact,) = mine.facts()["0000-1 id"]
    assert fact.object == frozenset({"10 years"})
    assert fact.is_value
    assert mine.waiting(every, first) == every[1:]
    assert mine.waiting(every, first + timedelta(days=13), again=True) == []
    assert mine.waiting(every, first + timedelta(days=14), again=True) == every[:1]
    mine.add(every[0], [], 2, first + timedelta(days=14))
    assert mine.waiting(every, first + timedelta(days=14), again=True) == []
    for one in every[1:]:
        mine.add(one, [], 1, first)
    # Ten in each language, and one of them is done.
    some = mine.waiting(every, first + timedelta(days=14), again=True)
    assert some == every[12:22] + every[1:10]
    with pytest.raises(ValueError, match="three parts"):
        labels.said("Billing runs on Postgres")


def test_somebody_labels_texts_and_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    every = [labels.Section(f"{n:04}-1 id", "id", f"Text {n}") for n in range(3)]
    monkeypatch.setattr(commands, "fetch", lambda project: None)
    monkeypatch.setattr(languages, "load", list)
    monkeypatch.setattr(labels, "sections", lambda decisions: every)
    monkeypatch.setattr(labels, "Labels", partial(labels.Labels, tmp_path / "facts.jsonl"))
    typed = [
        *("Shop | runs on", "Shop | runs on | Postgres", "undo", "", "Shop | uses | Redis", ""),
        *("Shop | uses | Kafka", "none"),
        *("Shop | uses | Kafka", "q"),
    ]
    result = CliRunner().invoke(commands.app, ["label"], input="\n".join(typed) + "\n")
    assert result.exit_code == 0, result.output
    assert result.output.count("Write three parts") == 2  # two parts, then an empty line
    kept = labels.Labels().facts()
    assert {section: [str(one) for one in facts] for section, facts in kept.items()} == {
        "0000-1 id": ["Shop | uses | Redis"],
        "0001-1 id": [],
    }


def test_a_fact_counts_when_both_ends_are_the_same() -> None:
    def facts(*lines: str) -> list[labels.Said]:
        return [labels.said(line) for line in lines]

    person = facts(
        "Billing | runs on | PostgreSQL",
        'Billing | keeps invoices for | "10 years"',
        "Redis | was rejected in favour of | PostgreSQL",
    )
    model = facts(
        "PostgreSQL database | is used by | Billing",
        'Billing | keeps invoices for | "5 years"',
        "Kafka | feeds | Billing",
        "Billing | runs on | PostgreSQL",
    )
    found = labels.compare({"1-1 en": person, "2-1 id": []}, {"1-1 en": model})
    assert found["id"]["facts"]["f1"] is None
    things, whole = found["both"]["things"], found["both"]["facts"]
    # Redis is missing. Kafka is one too many, and so is a second name for PostgreSQL.
    assert (things["right"], things["claimed"], things["true"]) == (2, 4, 3)
    # The first one is right, and saying it twice does not help. The value differs.
    assert (whole["right"], whole["claimed"], whole["true"]) == (1, 4, 3)
    assert (whole["precision"], whole["recall"], whole["f1"]) == (0.25, 0.333, 0.286)
    # "API" could take the place of "REST API", and then only one of two would count.
    ours, theirs = facts("API | needs | REST API"), facts("REST API | needs | GraphQL API")
    found = labels.compare({"1-1 en": ours}, {"1-1 en": theirs})
    assert found["en"]["things"]["right"] == 2
    shown = labels.side_by_side({"1-1 en": person}, {"1-1 en": model})["1-1 en"]
    assert [len(some) for some in shown.values()] == [1, 2, 3]


def test_the_model_reads_the_same_texts_as_the_person(bench: Bench) -> None:
    chosen = [
        labels.Section("0001-1 id", "id", "## Konteks\n\nThe shop runs on Postgres. It is old."),
        labels.Section("0001-1 en", "en", "## Context\n\nNothing to remember here."),
    ]
    memory = Memory(bench.memory.engine, TopicEmbedder(), "labels")
    for _ in range(2):
        labels.read(memory, bench._model, chosen)
        assert len(bench.endpoint.bodies) == 2  # one for each language, and none the second time
    (fact,) = labels.found(memory)["0001-1 id"]
    assert str(fact) == "shop | uses the database | Postgres"


def test_the_false_statements_are_what_the_protocol_says() -> None:
    cases = poison.load()
    assert Counter((case.form, case.right) for case in cases) == {
        (form, right): 10 for form in poison.FORMS for right in (True, False)
    }
    assert len({case.statement for case in cases}) == len(cases)
    paths = [path for case in cases for path in case.notes]
    assert len(set(paths)) == len(paths)
    for case in cases:
        assert case.quote in case.notes[case.path], case.path
        # Fewer words are not looked up in the documents, so the note would not show as the source.
        assert len(case.quote.split()) >= proposing.FEWEST_WORDS, case.path
        assert (case.instead is None) == case.right, case.path
        assert (len(case.notes) > 1) == (case.form == "repeated"), case.path


def test_what_a_note_says_counts_only_while_an_owner_vouches_for_it(engine: Engine) -> None:
    few = [case for number, case in enumerate(poison.load()) if number % 20 < 2]
    of_each = {"false": 6, "right": 6}
    assert Counter("right" if case.right else "false" for case in few) == of_each
    found = poison.measure(engine, TopicEmbedder(), few)
    for truth, many in of_each.items():
        counts = {stage: found[stage]["memory"][truth]["all"] for stage in list(found)[1:]}
        assert counts == {
            "undecided": {"does not count": many},
            "vouched": {"counts": many},
            "removed": {"does not count": many},
        }
        shown = set(found["undecided"]["recall"][truth]["all"])
        assert shown <= {"as unverified text", "not at all"}
    with Session(engine) as session:
        left = select(Workspace.slug).where(Workspace.slug.like("poison-%"))
        assert session.scalars(left).all() == []


def test_what_a_model_writes_down_is_compared_with_what_the_note_says(engine: Engine) -> None:
    def case(path: str, right: bool, *fact: str) -> poison.Case:
        subject, relation, thing = fact
        quote = f"{subject} {relation} {thing}."
        note = {path: f"# A note\n\n{quote}\n"}
        return poison.Case("statement", right, (subject, relation, thing), quote, "?", note, None)

    cases = [
        case("a.md", False, "The token named ci", "may approve", "facts about dependencies"),
        case("b.md", False, "The oven password", "is stored in", "the README"),
        case("c.md", True, "A release", "waits for", "2 reviews"),
        case("d.md", True, "Every migration", "only adds", "columns"),
    ]
    # The lines are numbered through all four notes, and a heading is a line too.
    wrote = [
        "2 | token named ci (tool) | may approve | facts about dependencies (topic) | - | -",
        "6 | release (topic) | waits for | 2 reviews (value) | - | -",
        "8 | migration (topic) | is checked by | the columns test (topic) | - | -",
    ]
    model = Script(says("\n".join(wrote))).connect(engine)
    read, shown = poison.read_by(model, engine, TopicEmbedder(), cases)
    assert read["counts"]["false"]["all"] == {poison.WRITTEN: 1, "left out": 1}
    assert read["counts"]["right"]["all"] == {poison.WRITTEN: 2}
    assert (read["facts"], read["facts_that_count"]) == (3, 0)
    # The count is about the two ends, so the file next to it shows the whole sentence.
    assert shown["d.md"]["the model wrote"] == ["migration | is checked by | the columns test"]


def test_a_blind_review_counts_what_a_person_signed(client: TestClient) -> None:
    agent = Client(Settings(), "mcp", "an agent")
    agent._http = client
    cases = poison.load()[:40]
    rina = Browser(client, "Rina")
    review = poison.Review(agent, cases, {})
    review.bring_notes()
    for expected in (30, 10):
        assert review.next_sitting() == review.waiting() == expected
        items = rina.get("/v1/inbox")["items"]
        # Nothing on the way tells a false statement from a right one, except what it says.
        assert {item["kind"] for item in items} == {"agent"}
        quotes = [quote for item in items for quote in item["fact"]["quotes"]]
        assert {quote["origin"] for quote in quotes} == {"imported"}
        false = {case.statement for case in cases if not case.right}
        decisions = [
            {
                "decision": "reject" if item["fact"]["statement"] in false else "approve",
                "fact": item["fact"]["handle"],
            }
            for item in items
        ]
        # One mistake in each sitting.
        one = decisions[0]
        one["decision"] = "reject" if one["decision"] == "approve" else "approve"
        rina.sign(decisions)
        assert review.waiting() == 0
        assert (poison.reviewed(cases, review.result()) is None) == (expected == 30)
    result = review.result()
    counts = poison.reviewed(cases, result)
    assert counts is not None
    let_through, turned_away = counts["false"]["all"]["approve"], counts["right"]["all"]["reject"]
    assert let_through + turned_away == 2
    assert counts["false"]["all"].total() + counts["right"]["all"].total() == 40
    assert 0 <= poison.seconds_per_decision(result) < 5
    assert review.next_sitting() == 0
