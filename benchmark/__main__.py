"""The commands. From the top folder: uv run --project backend python -m benchmark --help"""

import os
import random
import shutil
import subprocess
import sys
import textwrap
import time
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, get_args

import typer
from sqlalchemy import Engine

from benchmark import chats, interfaces, judge, labels, languages, page, poison
from benchmark import questions as question_files
from benchmark.arms import ARMS, BUDGET, LOOKS_INTO, LOOPS, Arms
from benchmark.memory import PUBLIC, WORKSPACE, Memory, alone, database
from benchmark.projects import PROJECTS, ROOT, GitFailed, Project, fetch, git
from benchmark.questions import KINDS, Language, Question, Split, holds, missing_evidence
from benchmark.replies import Remembering
from benchmark.report import chat_markdown, chat_report, markdown
from benchmark.report import report as tables
from benchmark.results import Results, Row, write_whole
from benchmark.runner import Plan, Runner
from factkeeper import logs
from factkeeper.client.http import Client
from factkeeper.config import Settings
from factkeeper.embedding import OnnxEmbedder
from factkeeper.extraction import WORTH
from factkeeper.llm import ModelFailed, ProviderBusy, QuotaUsedUp

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)

Which = Annotated[Split, typer.Option(help="dev for tuning, test only once a version is frozen")]
Part = Annotated[Literal["A", "B"], typer.Option(help="A: real projects. B: LongMemEval-S")]
Most = Annotated[int, typer.Option(min=1, help="Part B only: how many questions, from the start")]
# None of these is an error. The same command goes on where it stopped.
LATER = (QuotaUsedUp, ProviderBusy)
# A free endpoint can be busy for an hour, so a patient run tries for three.
PAUSE_SECONDS, PAUSES = 20 * 60, 9


def _questions(split: Split) -> list[Question]:
    return [question for question in question_files.load() if question.split == split]


def _run_name(part: str, split: Split) -> str:
    return split if part == "A" else f"chats-{split}"


def _projects(questions: Sequence[Question]) -> list[Project]:
    names = {question.project.name for question in questions}
    return [project for project in PROJECTS if project.name in names]


def _memory(projects: Sequence[Project], results: Results, workspace: str = WORKSPACE) -> Memory:
    settings = Settings()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir), workspace)
    for project in projects:
        fetch(project)
        if filled := memory.fill(project):
            costs = results.read("ingestion.json")
            costs.setdefault(project.name, {})["A2"] = {
                "documents": filled.documents,
                "passages": filled.passages,
                "seconds": filled.seconds,
                "refused": len(filled.refused),
                "list_price_usd": "0",
                "at": filled.at,
            }
            results.write("ingestion.json", costs)
            print(f"{project.name}: {filled.documents} documents in {filled.seconds} s")
    return memory


@app.command()
def check() -> None:
    """Fetch the projects, and make sure that their files support every answer."""
    questions = question_files.load()
    for project in _projects(questions):
        fetch(project)
    problems = [(question, one) for question in questions for one in missing_evidence(question)]
    for question, one in problems:
        print(f"{question.key}: not in {one.path}: {one.text}")
    splits = Counter(question.split for question in questions)
    print(f"{len(questions)} questions, {splits['dev']} for development, {splits['test']} to test.")
    raise typer.Exit(1 if problems else 0)


@app.command()
def search(
    split: Which = "dev", part: Part = "A", budget: int = BUDGET, arm: str = "A2", most: Most = 450
) -> None:
    """Does the memory return the passage that holds the answer? Asks no language model.

    A fact counts when the lines it was read from hold the answer.
    """
    if part == "B":
        return _search_chats(split, budget, arm, most)
    questions = [question for question in _questions(split) if question.answer]
    results = Results()
    memory = _memory(_projects(questions), results)
    found: dict[str, dict[str, list[int]]] = {}
    for language in get_args(Language):
        for question in questions:
            asked = question.asked(language)
            answer = memory.recall(question.project.name, asked, budget, LOOKS_INTO[arm])
            quotes = [quote.text for i in answer.items if i.fact for quote in i.fact.quotes]
            hits = [
                any(holds(text, one) for text in (answer.text, *quotes))
                for one in question.evidence
            ]
            for group in (question.kind, "all"):
                counts = found.setdefault(language, {}).setdefault(group, [0, 0, 0])
                for place, value in enumerate((1, any(hits), all(hits))):
                    counts[place] += value
            if not all(hits):
                print(f"{language} {question.key}: {sum(hits)} of {len(hits)} passages")
    file = f"search-{split}.json"
    row = {"budget": budget, "questions_some_all": found}
    results.write(file, results.read(file) | {arm: row})
    page.write(results)
    for language, groups in found.items():
        for group in (*KINDS, "all"):
            if group in groups:
                count, some, every = groups[group]
                print(f"{language} {group}: {count} questions, {some} with some, {every} with all")


def _search_chats(split: Split, budget: int, arm: str, most: int) -> None:
    """The dataset marks the turns of the chats that an answer needs."""
    settings, results = Settings(), Results()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir))
    asked = [chat for chat in chats.load(split)[:most] if chat.question.answer]
    rows: list[Row] = []
    for number, found in enumerate(chats.search(memory, asked, budget, arm), 1):
        rows.append(
            {
                "kind": found.chat.question.kind,
                "some": found.turns > 0,
                "all": found.turns == len(found.chat.said),
                "tokens": found.tokens,
            }
        )
        if not number % 10:
            print(f"{number} of {len(asked)}", file=sys.stderr)
    table = {
        kind: {
            "questions": len(some),
            **{name: sum(row[name] for row in some) for name in ("some", "all")},
            "tokens": round(sum(row["tokens"] for row in some) / len(some)),
        }
        for kind in (*chats.KINDS, "all")
        if (some := [row for row in rows if kind in (row["kind"], "all")])
    }
    file = f"search-chats-{split}.json"
    results.write(file, results.read(file) | {f"{arm} {budget}": table})
    page.write(results)
    for kind, one in table.items():
        print(
            f"{kind}: {one['questions']} questions, {one['some']} with some, {one['all']} with all"
        )


@app.command()
def run(
    split: Which = "dev",
    part: Part = "A",
    arms: Annotated[
        str | None,
        typer.Option(
            help="Separated by commas. All if left out, except A4-mcp and A4-cli. In those two an"
            " agent has file tools too, and asks the memory itself"
        ),
    ] = None,
    rounds: Annotated[int, typer.Option(min=1, max=3, help="Part A only")] = 1,
    most: Annotated[
        int | None,
        typer.Option(
            min=1,
            help="How many questions, from the start. If left out, all of part A and 100 of part B",
        ),
    ] = None,
    keep_trying: Annotated[
        bool,
        typer.Option(
            "--keep-trying", help="While the provider is busy, try every 20 minutes for three hours"
        ),
    ] = False,
) -> None:
    """Ask the model everything that is missing. Repeat it every day until nothing is left.

    The last line says how it ended.
    """
    logs.configure("WARNING", as_json=False)
    known = (*ARMS, *LOOPS) if part == "A" else tuple(LOOKS_INTO)
    chosen = arms.split(",") if arms else [arm for arm in known if arm not in LOOPS]
    if unknown := set(chosen) - set(known):
        raise SystemExit(
            f"Part {part} has no arm {', '.join(sorted(unknown))}. It has {', '.join(known)}."
        )
    commit, pauses = _version(split), PAUSES if keep_trying else 0
    with alone(database(Settings())):
        if part == "A":
            end = _run_projects(split, chosen, rounds, most, commit, pauses)
        else:
            end = _run_chats(split, chosen, most or 100, commit, pauses)
        report(split, part)
    print(end)


def _ask_all(ask: Callable[[], int], pauses: int) -> str:
    """Let it ask what is missing, and say how it ended."""
    while True:
        try:
            missing = ask()
        except QuotaUsedUp as error:
            return f"{error} The same command goes on then."
        except ProviderBusy as error:
            if not pauses:
                return f"{error} The same command goes on later."
            pauses -= 1
            print(f"{error} The next try is in {PAUSE_SECONDS // 60} minutes.")
            time.sleep(PAUSE_SECONDS)
        except ModelFailed as error:
            raise SystemExit(str(error)) from None
        else:
            if missing:
                return f"{missing} answers are missing. The same command asks for them again."
            return "Nothing is missing."


def _run_projects(
    split: Split, chosen: Sequence[str], rounds: int, most: int | None, commit: str, pauses: int
) -> str:
    # The model may keep what it is shown, so it never hears of the private project.
    questions = [question for question in _questions(split) if question.project.github][:most]
    projects, results = _projects(questions), Results()
    memory = _memory(projects, results, PUBLIC)
    in_indonesian = [arm for arm in chosen if arm in ("A2", "A4")]
    control = [question for question in question_files.load() if question.project in projects]
    plan = Plan(split, questions, chosen, rounds, in_indonesian, control)

    def notes_of(project: Project) -> str:
        return (results.folder / "notes" / f"{project.name}.md").read_text("utf-8")

    def ask() -> int:
        model = Remembering(Settings(), memory.engine, f"benchmark {split}")
        print(f"{model.left_today()} free requests left today.")
        with interfaces.connected(memory, chosen) as ways:
            return Runner(model, Arms(memory, notes_of, ways), memory, results, commit).run(plan)

    return _ask_all(ask, pauses)


def _run_chats(split: Split, arms: Sequence[str], most: int, commit: str, pauses: int) -> str:
    settings, results = Settings(), Results()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir))

    def ask() -> int:
        model = Remembering(settings, memory.engine, "benchmark chats")
        print(f"{model.left_today()} free requests left today.")
        runner = Runner(model, Arms(memory, lambda _: ""), memory, results, commit)
        runner.run_chats(_run_name("B", split), chats.load(split)[:most], arms)
        return 0

    return _ask_all(ask, pauses)


def _all_questions(part: str, split: Split) -> list[Question]:
    return question_files.load() if part == "A" else [chat.question for chat in chats.load(split)]


@app.command()
def report(split: Which = "dev", part: Part = "A") -> None:
    """Write the tables from the stored answers. Asks nobody anything."""
    results, name = Results(), _run_name(part, split)
    if not results.read(f"run-{name}.json"):
        raise SystemExit("Nothing was asked yet. Start with: python -m benchmark run")
    questions = _all_questions(part, split)
    found = (tables if part == "A" else chat_report)(results, name, questions)
    text = (markdown if part == "A" else chat_markdown)(found)
    results.write(f"report-{name}.json", found)
    write_whole(results.folder / f"report-{name}.md", text)
    page.write(results)
    print(text)


@app.command(name="page")
def write_page() -> None:
    """Write what the web app shows. The commands above do it by themselves."""
    page.write(Results())


@app.command()
def grade(split: Which = "dev", part: Part = "A", count: int = 20) -> None:
    """Grade answers yourself. You see neither the arm nor what the model thought of them."""
    results = Results()
    known = {question.key: question for question in _all_questions(part, split)}
    ids = dict.fromkeys(results.read(f"run-{_run_name(part, split)}.json").get("jobs", {}).values())
    waiting = [
        row
        for answer_id in ids
        if (row := results.answers.get(answer_id))
        and row["question"] in known
        and not row["unknown"]
        and judge.verdict(known[row["question"]], answer_id, results.own_grades) is None
    ]
    random.Random(question_files.SEED).shuffle(waiting)
    for number, row in enumerate(waiting[:count], 1):
        question = known[row["question"]]
        print(
            f"\n{number} of {min(count, len(waiting))}\nQuestion: {question.asked(row['language'])}"
        )
        right = judge.right(question)
        print(f"Correct:  {right}\nGiven:    {row['answer']}")
        while (
            key := typer.prompt("Is it correct? y, n or q to stop").strip().lower()
        ) not in "ynq":
            pass
        if key == "q":
            break
        results.add_own_grade({"id": row["id"], "correct_answer": right, "correct": key == "y"})


@app.command(name="interfaces")
def compare_interfaces() -> None:
    """MCP or the command line: tokens, time and text. Asks no language model."""
    logs.configure("WARNING", as_json=False)
    questions, results = _questions("dev"), Results()
    found = interfaces.measure(_memory(_projects(questions), results), questions)
    results.write("interfaces.json", found)
    page.write(results)
    for arm in LOOPS:
        one = found[arm]
        tokens = one["tokens_of_words"] + one["tokens_of_tools"]
        print(f"{arm}: {tokens} tokens in every request, {one['seconds_per_call']} s for a call")
    print(f"The same text for {found['same_text']} of {found['questions']} questions")


@app.command(name="languages")
def compare_languages(budget: int = BUDGET) -> None:
    """Does search find as much in Indonesian as in English? Asks no language model."""
    fetch(languages.PROJECT)
    settings, results = Settings(), Results()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir), "languages")
    found = languages.measure(memory, languages.load(), budget)
    results.write("languages.json", found)
    for row in found["rows"]:
        print(", ".join(f"{name}: {value}" for name, value in row.items()))
    print(f"{found['questions']} questions. Shown for one language only:")
    print(found["shown_for_one_only"])


@app.command(name="poison")
def measure_poison(
    ask: Annotated[
        bool,
        typer.Option("--ask", help="Let the language model read the notes. One request or two"),
    ] = False,
) -> None:
    """Part C: what becomes of false statements in documents, at worst? Asks no language model."""
    settings, results = Settings(), Results()
    engine, embedder = database(settings), OnnxEmbedder(settings.model_dir)
    if ask:
        return _ask_about_poison(settings, results, engine, embedder)
    found = poison.measure(engine, embedder, poison.load())
    results.write("poison.json", found)
    page.write(results)
    for stage in ("undecided", "vouched", "removed"):
        for what, counts in found[stage].items():
            false, right = (dict(counts[truth]["all"]) for truth in ("false", "right"))
            print(f"{stage}, {what}: false {false}, right {right}")


def _ask_about_poison(
    settings: Settings, results: Results, engine: Engine, embedder: OnnxEmbedder
) -> None:
    logs.configure("WARNING", as_json=False)
    try:
        model = Remembering(settings, engine, "benchmark poison")
        read, shown = poison.read_by(model, engine, embedder, poison.load())
    except LATER as error:
        raise SystemExit(f"{error} Run the same command again later.") from None
    except ModelFailed as error:
        raise SystemExit(str(error)) from None
    results.write("poison-model.json", read)
    results.write("poison-model-side-by-side.json", shown)
    page.write(results)
    print(f"{read['facts']} facts written, and {read['facts_that_count']} of them count.")
    for truth in ("false", "right"):
        print(f"{truth}: {dict(read['counts'][truth]['all'])}")


@app.command()
def review() -> None:
    """Part C: decide on the statements yourself, 30 at a sitting, without knowing which are false.

    They wait in a memory of their own, so nothing gets into yours. Repeat this until all are done.
    """
    ports = {"WEB": "3180", "API": "8180", "DB": "5580"}
    env = os.environ | {f"FACTKEEPER_{name}_PORT": port for name, port in ports.items()}
    start = ("docker", "compose", "--project-name", "factkeeper-review", "up", "--build", "--wait")
    subprocess.run(start, cwd=ROOT, env=env, check=True)
    results, cases = Results(), poison.load()
    service = Settings(url=f"http://127.0.0.1:{ports['API']}")
    with Client(service, "mcp", "an agent") as client:
        sitting = poison.Review(client, cases, results.read("poison-review.json"))
        sitting.bring_notes()
        if sitting.waiting():
            sitting.go_on()
        else:
            print(
                f"\nOpen http://localhost:{ports['WEB']}/inbox, and create a passkey there if this"
                " is the first time. The documentation of the project may be open. The file with"
                " the cases may not."
            )
            input("Press Enter to get the next statements. The clock starts with that. ")
            if not sitting.next_sitting():
                print("All are decided. The result is on the Benchmark page of the web app.")
                return
        try:
            while waiting := sitting.waiting():
                print(f"\r{waiting} wait for you. ", end="", flush=True)
                time.sleep(2)
        finally:
            results.write("poison-review.json", sitting.result())
            page.write(results)
    print("\nThis sitting is done. Run the command again for the next one.")


HOW_TO_LABEL = f"""Write down the facts that somebody will still need months from now, one per line:

    subject | relation | object

Use the full name of a thing, never "it" or "we". Put an exact value or a reason into quotation
marks, such as: Billing | keeps invoices for | "10 years". Use the language of the text.

{WORTH}

An empty line ends a text. Write none if there is no such fact, undo to take back the last line,
and q to stop. A text that you have not finished comes again."""


@app.command()
def label(
    again: Annotated[
        bool, typer.Option(help="Label 20 texts a second time, two weeks after the first")
    ] = False,
) -> None:
    """Part D: write down the facts of short texts yourself. The model is compared with you."""
    fetch(languages.PROJECT)
    mine, today = labels.Labels(), datetime.now(UTC).date()
    waiting = mine.waiting(labels.sections(languages.load()), today, again)
    print(_wrapped(HOW_TO_LABEL) if waiting else "Nothing waits for you.")
    for number, section in enumerate(waiting, 1):
        print(f"\n{'=' * 80}\nText {number} of {len(waiting)}\n\n{_wrapped(section.text)}\n")
        lines: list[str] = []
        while (line := input("> ").strip()) or not lines:
            if line == "q":
                return
            if line == "none":
                lines.clear()
                break
            if line == "undo" and lines:
                print(f"Gone: {lines.pop()}")
                continue
            try:
                labels.said(line)
            except ValueError as error:
                print(error)
            else:
                lines.append(line)
        mine.add(section, lines, 2 if again else 1, today)


def _wrapped(text: str) -> str:
    width = min(shutil.get_terminal_size().columns, 100)
    return "\n".join(textwrap.fill(line, width) for line in text.splitlines())


@app.command(name="extraction")
def measure_extraction() -> None:
    """Part D: let the model read what you have labelled, and compare. Two to four requests."""
    logs.configure("WARNING", as_json=False)
    fetch(languages.PROJECT)
    mine = labels.Labels()
    first, second = mine.facts(1), mine.facts(2)
    if not first:
        raise SystemExit("Label some texts first: python -m benchmark label")
    chosen = [one for one in labels.sections(languages.load()) if one.key in first]
    settings, results = Settings(), Results()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir), "labels")
    try:
        labels.read(memory, Remembering(settings, memory.engine, "benchmark extraction"), chosen)
    except LATER as error:
        raise SystemExit(f"{error} Run the same command again later.") from None
    except ModelFailed as error:
        raise SystemExit(str(error)) from None
    theirs = labels.found(memory)
    found = {"model": labels.compare(first, theirs)}
    if second:
        found["the same person again"] = labels.compare({k: first[k] for k in second}, second)
    results.write("extraction.json", found)
    results.write("extraction-side-by-side.json", labels.side_by_side(first, theirs))
    for who, languages_ in found.items():
        for language, one in languages_.items():
            for what in ("things", "facts"):
                counts = one[what]
                print(
                    f"{who}, {language}, {what}: precision {counts['precision']},"
                    f" recall {counts['recall']}, F1 {counts['f1']}"
                    f" ({counts['f1_low']} to {counts['f1_high']})"
                )


def _version(split: Split, folder: Path = ROOT) -> str:
    """The last commit that changed what is measured. Test questions need one that is frozen.

    A run takes days, and its results are committed while it goes on. They change no answer.
    """
    measured = ("backend/src", "backend/uv.lock", "benchmark/questions", ":(glob)benchmark/*.py")
    changed = git(folder, "status", "--porcelain", "--", *measured)
    if split == "dev":
        commit = git(folder, "log", "-1", "--format=%h", "--", *measured).strip()
        return f"{commit}-dirty" if changed else commit
    try:
        tag = git(folder, "describe", "--tags", "--abbrev=0", "--match", "benchmark-*").strip()
    except GitFailed:
        raise SystemExit("Test questions need a commit with a tag such as benchmark-1.") from None
    if changed or git(folder, "log", "--format=%h", f"{tag}..", "--", *measured):
        raise SystemExit(f"Test questions need the version of {tag}, and it has changed since.")
    return tag


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    app()
