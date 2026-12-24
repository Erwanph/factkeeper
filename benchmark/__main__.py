"""The commands. From the top folder: uv run --project backend python -m benchmark --help"""

import random
import sys
from collections import Counter
from collections.abc import Sequence
from typing import Annotated, get_args

import typer

from benchmark import judge
from benchmark import questions as question_files
from benchmark.arms import ARMS, BUDGET, LOOKS_INTO, Arms
from benchmark.memory import Memory, database
from benchmark.projects import PROJECTS, ROOT, GitFailed, Project, fetch, git
from benchmark.questions import KINDS, Language, Question, Split, holds, missing_evidence
from benchmark.report import markdown
from benchmark.report import report as tables
from benchmark.results import Results
from benchmark.runner import Plan, Runner
from factkeeper import logs
from factkeeper.config import Settings
from factkeeper.embedding import OnnxEmbedder
from factkeeper.llm import ModelFailed, OpenRouter, QuotaUsedUp

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)

Which = Annotated[Split, typer.Option(help="dev for tuning, test only once a version is frozen")]


def _questions(split: Split) -> list[Question]:
    return [question for question in question_files.load() if question.split == split]


def _projects(questions: Sequence[Question]) -> list[Project]:
    names = {question.project.name for question in questions}
    return [project for project in PROJECTS if project.name in names]


def _memory(projects: Sequence[Project], results: Results) -> Memory:
    settings = Settings()
    memory = Memory(database(settings), OnnxEmbedder(settings.model_dir))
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
def search(split: Which = "dev", budget: int = BUDGET, arm: str = "A2") -> None:
    """Does the memory return the passage that holds the answer? Asks no language model.

    A fact counts when the lines it was read from hold the answer.
    """
    questions = [question for question in _questions(split) if question.answer]
    results = Results()
    memory = _memory(_projects(questions), results)
    found: dict[str, dict[str, list[int]]] = {}
    for language in get_args(Language):
        for question in questions:
            asked = question.asked(language)
            answer = memory.recall(question.project, asked, budget, LOOKS_INTO[arm])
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
    for language, groups in found.items():
        for group in (*KINDS, "all"):
            if group in groups:
                count, some, every = groups[group]
                print(f"{language} {group}: {count} questions, {some} with some, {every} with all")


@app.command()
def run(
    split: Which = "dev",
    arms: Annotated[str, typer.Option(help="Separated by commas")] = ",".join(ARMS),
    rounds: Annotated[int, typer.Option(min=1, max=3)] = 1,
) -> None:
    """Ask the model everything that is missing. Repeat it every day until nothing is left."""
    logs.configure("WARNING", as_json=False)
    chosen = arms.split(",")
    if unknown := set(chosen) - set(ARMS):
        raise SystemExit(f"There is no arm {', '.join(sorted(unknown))}. Known: {', '.join(ARMS)}.")
    commit = _version(split)
    questions, results = _questions(split), Results()
    memory = _memory(_projects(questions), results)
    in_indonesian = [arm for arm in chosen if arm in ("A2", "A4")]
    plan = Plan(split, questions, chosen, rounds, in_indonesian, question_files.load())

    def notes_of(project: Project) -> str:
        return (results.folder_for(project) / "notes" / f"{project.name}.md").read_text("utf-8")

    try:
        model = OpenRouter(Settings(), memory.engine, f"benchmark {split}")
        print(f"{model.left_today()} free requests left today.")
        runner = Runner(model, Arms(memory, notes_of), memory, results, commit)
        runner.run(plan)
    except QuotaUsedUp as error:
        print(f"{error} Run the same command again after that.")
    except ModelFailed as error:
        raise SystemExit(str(error)) from None
    report(split)


@app.command()
def report(split: Which = "dev") -> None:
    """Write the tables from the stored answers. Asks nobody anything."""
    results = Results()
    if not results.read(f"run-{split}.json"):
        raise SystemExit(
            f"Nothing was asked yet. Start with: python -m benchmark run --split {split}"
        )
    found = tables(results, split, question_files.load())
    results.write(f"report-{split}.json", found)
    file = results.folder_for(PROJECTS[0]) / f"report-{split}.md"
    file.write_text(markdown(found), "utf-8", newline="\n")
    print(markdown(found))


@app.command()
def grade(split: Which = "dev", count: int = 20) -> None:
    """Grade answers yourself. You see neither the arm nor what the model thought of them."""
    results = Results()
    known = {question.key: question for question in question_files.load()}
    ids = dict.fromkeys(results.read(f"run-{split}.json").get("jobs", {}).values())
    waiting = [
        row
        for answer_id in ids
        if (row := results.answers.get(answer_id))
        and row["question"] in known
        and not row["unknown"]
        and answer_id not in results.own_grades
    ]
    random.Random(question_files.SEED).shuffle(waiting)
    for number, row in enumerate(waiting[:count], 1):
        question = known[row["question"]]
        print(
            f"\n{number} of {min(count, len(waiting))}\nQuestion: {question.asked(row['language'])}"
        )
        print(f"Correct:  {question.answer or judge.NOT_THERE}\nGiven:    {row['answer']}")
        while (
            key := typer.prompt("Is it correct? y, n or q to stop").strip().lower()
        ) not in "ynq":
            pass
        if key == "q":
            break
        results.add_own_grade(question.project, {"id": row["id"], "correct": key == "y"})


def _version(split: Split) -> str:
    """The version of Factkeeper being measured. Test questions need one that is frozen."""
    version = git(ROOT, "describe", "--tags", "--always", "--dirty").strip()
    if split == "test":
        try:
            git(ROOT, "describe", "--tags", "--exact-match", "--match", "benchmark-*")
        except GitFailed:
            version = "dirty"
        if version.endswith("dirty"):
            raise SystemExit("Test questions need a clean commit with a tag such as benchmark-1.")
    return version


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    app()
