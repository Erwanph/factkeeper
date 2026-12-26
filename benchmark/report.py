"""Turn the stored answers into tables. This asks no model and no database, so anyone can run it.

Every arm answered the same questions. Repeats of a question are averaged first, and the bootstrap
then draws whole questions, because repeats of one question are not independent of each other.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Any

import numpy as np

from benchmark.arms import LOOPS
from benchmark.chats import KINDS as CHAT_KINDS
from benchmark.judge import agreement, is_correct, verdict
from benchmark.projects import Files, Project
from benchmark.questions import KINDS, SEED, Question
from benchmark.results import Results, Row
from factkeeper.llm import LIST_PRICES, Usage

# N in docs/benchmark-protocol.md: the cost of reading a project in is shared by so many questions.
ASKED = 500
DRAWS = 10_000
FILES = "A0"
THEN_FILES = " then files"
NAMES = {
    FILES: "Files only",
    "A1": "Notes file",
    "A2": "Text search",
    "A3": "Graph",
    "A4": "Text and graph",
    "A4-mcp": "Files, and the memory through MCP",
    "A4-cli": "Files, and the memory through commands",
}
FILE_TOOLS = {one["function"]["name"] for one in Files.TOOLS}


@dataclass(frozen=True)
class Outcome:
    """How one question went, or the mean of its rounds."""

    correct: float
    unknown: float
    usd: float
    usd_if_cached: float  # had the provider charged every repeated token as cached
    tokens: float
    requests: float
    asked: float  # how often it called the memory, and 0 for the arms that are given theirs
    unasked: float  # 1 if it never did

    def then(self, files: "Outcome") -> "Outcome":
        """The memory did not know, so files are read. They decide, and both are paid for."""
        both = {name: value + getattr(files, name) for name, value in asdict(self).items()}
        return Outcome(**both | {"correct": files.correct, "unknown": files.unknown})


@dataclass(frozen=True)
class Arm:
    code: str
    outcomes: dict[Question, Outcome]
    reading_in: dict[str, float]  # what it cost to read each project in, in dollars

    @property
    def name(self) -> str:
        code = self.code.removesuffix(THEN_FILES)
        return NAMES[code] + (", then files" if code != self.code else "")

    def of(self, field: str, sets: np.ndarray) -> np.ndarray:
        """The mean of one field in each set of questions."""
        values = np.array([getattr(outcome, field) for outcome in self.outcomes.values()])
        means: np.ndarray = values[sets].mean(1)
        return means

    def total(self, sets: np.ndarray, field: str = "usd") -> np.ndarray:
        """Cents for one correct answer, with reading in included."""
        shared = mean(self.reading_in.values()) / ASKED
        with np.errstate(divide="ignore", invalid="ignore"):
            cents: np.ndarray = 100 * (shared + self.of(field, sets)) / self.of("correct", sets)
        return cents

    def mean(self, field: str, keep: Callable[[Question], bool]) -> float | None:
        kept = [getattr(outcome, field) for q, outcome in self.outcomes.items() if keep(q)]
        return mean(kept) if kept else None


def report(results: Results, run: str, questions: Iterable[Question]) -> dict[str, Any]:
    plan = results.read(f"run-{run}.json")
    known = {question.key: question for question in questions}
    outcomes, left_out = _outcomes(results, plan, known, plan["arms"], "en")
    asked = list(outcomes[plan["arms"][0]])
    projects = list({question.project.name: question.project for question in asked}.values())
    costs = results.read("ingestion.json")
    arms = {
        code: Arm(code, of, _reading_in(costs, code, projects)) for code, of in outcomes.items()
    }
    first, *others = arms
    pairs = [(code, first) for code in others] + [("A3", "A2"), ("A4", "A2")]
    # What the interface changes, and what it costs that an agent has to think of asking.
    pairs += [LOOPS, *((loop, f"A4{THEN_FILES}") for loop in LOOPS)]
    sets = _sets(asked) if asked else None
    return {
        "run": run,
        "model": plan["model"],
        "commit": plan["commit"],
        "rounds": plan["rounds"],
        "asked_per_project": ASKED,
        "questions": len(asked),
        "left_out": left_out,
        "arms": []
        if sets is None
        else [_arm(arm, arms.get(FILES), projects, sets) for arm in arms.values()],
        "differences": []
        if sets is None
        else [
            _difference(arms[one], arms[other], sets)
            for one, other in dict.fromkeys(pairs)
            if one in arms and other in arms
        ],
        "languages": _languages(results, plan, known),
        "without_tools": _without_tools(results, plan, known),
        "judge": _judge(results, plan, known),
    }


def chat_report(results: Results, run: str, questions: Iterable[Question]) -> dict[str, Any]:
    """Part B decides about accuracy, so its table holds no cost of a correct answer."""
    plan = results.read(f"run-{run}.json")
    known = {question.key: question for question in questions}
    outcomes, left_out = _outcomes(results, plan, known, plan["arms"], "en")
    asked = list(outcomes[plan["arms"][0]])
    costs = results.read("ingestion-chats.json")
    read = [float(costs[q.key]["list_price_usd"]) for q in asked if q.key in costs]
    arms = {code: Arm(code, of, {}) for code, of in outcomes.items()}
    sets = _sets(asked) if asked else np.empty((0, 0), int)
    pairs = [("A4", "A2"), ("A3", "A2")]
    return {
        "run": run,
        "model": plan["model"],
        "commit": plan["commit"],
        "rounds": plan["rounds"],
        "questions": len(asked),
        "left_out": left_out,
        "cents_to_read_one_history": round(100 * mean(read), 2) if read else None,
        "kinds": {kind: sum(question.kind == kind for question in asked) for kind in CHAT_KINDS},
        "arms": [
            {
                "arm": arm.code,
                "name": arm.name,
                "correct": _estimate(arm.of("correct", sets), 4),
                "unknown": round(float(arm.of("unknown", sets)[0]), 4),
                "tokens_per_question": round(float(arm.of("tokens", sets)[0])),
                "by_kind": {kind: arm.mean("correct", _is(kind)) for kind in CHAT_KINDS},
            }
            for arm in arms.values()
            if asked
        ],
        "differences": [
            {"arm": one, "other": other, "points": _points(arms[one], arms[other], sets)}
            for one, other in pairs
            if asked and one in arms and other in arms
        ],
        "judge": _judge(results, plan, known),
    }


def _outcomes(
    results: Results, plan: Row, known: dict[str, Question], arms: Sequence[str], language: str
) -> tuple[dict[str, dict[Question, Outcome]], list[str]]:
    """What happened by arm and question, and which questions are not complete.

    A question without an answer or a grade in one arm is left out for every arm. Otherwise an arm
    could look better by failing to answer.

    Each memory appears twice: by itself, and as an agent would use it that reads files whenever its
    memory does not know. Both parts were measured, so the second needs no further request. An arm
    that has the files anyway appears once.
    """
    memories = [arm for arm in arms if arm not in (FILES, *LOOPS) and FILES in arms]
    found: dict[str, dict[Question, Outcome]] = {
        arm: {} for arm in [*arms, *(arm + THEN_FILES for arm in memories)]
    }
    left_out = []
    asked = dict.fromkeys(name.split()[1] for name in plan["jobs"] if name.split()[2] == language)
    for key in asked:
        rounds: dict[str, list[Outcome]] = {arm: [] for arm in found}
        for number in range(1, plan["rounds"] + 1):
            ids = {arm: plan["jobs"][f"{arm} {key} {language} {number}"] for arm in arms}
            rows = {arm: results.answers.get(answer_id) for arm, answer_id in ids.items()}
            this = {
                arm: outcome
                for arm, row in rows.items()
                if row and key in known and (outcome := _outcome(known[key], row, results.grades))
            }
            if len(this) == len(arms):
                for arm in memories:
                    memory = this[arm]
                    this[arm + THEN_FILES] = memory.then(this[FILES]) if memory.unknown else memory
                for arm, outcome in this.items():
                    rounds[arm].append(outcome)
        if all(rounds.values()):
            for arm in found:
                found[arm][known[key]] = _mean(rounds[arm])
        else:
            left_out.append(key)
    return found, left_out


def _outcome(question: Question, row: Row, grades: dict[str, Row]) -> Outcome | None:
    correct = is_correct(question, row, grades)
    if correct is None:
        return None
    price = LIST_PRICES[row["model"].removesuffix(":free")]
    steps = [Usage(*step) for step in row["steps"]]
    # Every request repeats the one before it and adds to it.
    repeated = [0, *(step.input_tokens for step in steps[:-1])]
    if_cached = sum(
        (step.input_tokens - again) * price.input
        + again * price.cached
        + step.output_tokens * price.output
        for step, again in zip(steps, repeated, strict=True)
    )
    usd = float(row["list_price_usd"])
    asked = sum(call not in FILE_TOOLS for call in row.get("calls", []))
    return Outcome(
        correct=float(correct),
        unknown=float(row["unknown"]),
        usd=usd,
        usd_if_cached=min(usd, float(if_cached) / 1_000_000),
        tokens=sum(step.input_tokens + step.output_tokens for step in steps),
        requests=len(steps),
        asked=asked,
        unasked=float(not asked),
    )


def _mean(outcomes: list[Outcome]) -> Outcome:
    rows = [asdict(outcome) for outcome in outcomes]
    return Outcome(**{name: mean(row[name] for row in rows) for name in rows[0]})


def _reading_in(costs: Row, code: str, projects: Sequence[Project]) -> dict[str, float]:
    arm = "A4" if code in LOOPS else code.removesuffix(THEN_FILES)
    return {
        project.name: float(costs.get(project.name, {}).get(arm, {}).get("list_price_usd", 0))
        for project in projects
    }


def _sets(questions: Sequence[Question]) -> np.ndarray:
    """Sets of questions, as positions. The first is the real one, the others are drawn from it.

    Each project is drawn by itself, so that every set holds the same share of it.
    """
    names = np.array([question.project.name for question in questions])
    places = [np.flatnonzero(names == name) for name in dict.fromkeys(names)]
    rng = np.random.default_rng(SEED)
    drawn = [rng.choice(place, (DRAWS, len(place))) for place in places]
    return np.vstack([np.concatenate(places), np.concatenate(drawn, axis=1)])


def _estimate(values: np.ndarray, digits: int = 3) -> dict[str, float | None]:
    """The value in the real set, and the middle 95% of the values in the drawn sets."""
    low, high = np.nanpercentile(values[1:], [2.5, 97.5], method="nearest")
    named = {"value": values[0], "low": low, "high": high}
    # JSON has no infinity. It appears when no answer was right.
    return {n: round(float(v), digits) if np.isfinite(v) else None for n, v in named.items()}


def _arm(arm: Arm, files: Arm | None, projects: Sequence[Project], sets: np.ndarray) -> Row:
    def by_project(project: Project) -> Row:
        def about(question: Question) -> bool:
            return question.project == project

        usd, reading_in = arm.mean("usd", about) or 0, arm.reading_in[project.name]
        usd_of_files = files.mean("usd", about) if files else None
        saved = usd_of_files - usd if usd_of_files is not None and arm is not files else 0
        return {
            "correct": arm.mean("correct", about),
            "cents_per_question": round(100 * usd, 3),
            "reading_in_usd": round(reading_in, 4),
            # After how many questions it has cost less than reading files. None means never.
            "break_even": int(np.ceil(reading_in / saved)) if saved > 0 else None,
        }

    return {
        "arm": arm.code,
        "name": arm.name,
        "correct": _estimate(arm.of("correct", sets), 4),
        "unknown": round(float(arm.of("unknown", sets)[0]), 4),
        "cents_per_question": _estimate(100 * arm.of("usd", sets)),
        "tokens_per_question": round(float(arm.of("tokens", sets)[0])),
        "requests_per_question": round(float(arm.of("requests", sets)[0]), 1),
        "asked_per_question": round(float(arm.of("asked", sets)[0]), 1),
        "unasked": round(float(arm.of("unasked", sets)[0]), 4),
        "reading_in_usd": round(mean(arm.reading_in.values()), 4),
        "cents_per_correct": _estimate(arm.total(sets)),
        "cents_per_correct_if_cached": _estimate(arm.total(sets, "usd_if_cached"))["value"],
        "by_kind": {kind: arm.mean("correct", _is(kind)) for kind in KINDS},
        "by_project": {project.name: by_project(project) for project in projects},
    }


def _is(kind: str) -> Callable[[Question], bool]:
    return lambda question: question.kind == kind


def _difference(arm: Arm, other: Arm, sets: np.ndarray) -> Row:
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = arm.total(sets) / other.total(sets)
    return {
        "arm": arm.code,
        "other": other.code,
        "points": _points(arm, other, sets),
        "cost_ratio": _estimate(ratio),
    }


def _points(arm: Arm, other: Arm, sets: np.ndarray) -> dict[str, float | None]:
    return _estimate(100 * (arm.of("correct", sets) - other.of("correct", sets)), 1)


def _languages(results: Results, plan: Row, known: dict[str, Question]) -> list[Row]:
    """Arms that were also asked in Indonesian, on the questions answered in both languages."""
    rows = []
    for arm in dict.fromkeys(n.split()[0] for n in plan["jobs"] if n.split()[2] == "id"):
        english, indonesian = (
            _outcomes(results, plan, known, [arm], language)[0][arm] for language in ("en", "id")
        )
        if both := english.keys() & indonesian.keys():
            rows.append(
                {
                    "arm": arm,
                    "questions": len(both),
                    "english": mean(english[question].correct for question in both),
                    "indonesian": mean(indonesian[question].correct for question in both),
                }
            )
    return rows


def _without_tools(results: Results, plan: Row, known: dict[str, Question]) -> Row:
    """Questions that the model answers from its training. They would not measure any arm."""
    tries: dict[str, list[bool]] = {}
    for name, answer_id in plan["closed_book"].items():
        question, row = known.get(name.split()[1]), results.answers.get(answer_id)
        if question and question.answer and row:
            correct = is_correct(question, row, results.grades)
            if correct is not None:
                tries.setdefault(question.key, []).append(correct)
    known_ones = sorted(key for key, given in tries.items() if sum(given) >= 2)
    return {"checked": len(tries), "known": known_ones}


def _judge(results: Results, plan: Row, known: dict[str, Question]) -> Row:
    """How often a person, who saw neither the arm nor the grade of the model, came to the same."""
    pairs = []
    for answer_id in dict.fromkeys(plan["jobs"].values()):
        row = results.answers.get(answer_id)
        if row and row["question"] in known:
            question = known[row["question"]]
            own = verdict(question, answer_id, results.own_grades)
            grade = is_correct(question, row, results.grades)
            if own is not None and grade is not None:
                pairs.append((own, grade))
    if not pairs:
        return {"checked_by_a_person": 0}
    same, kappa = agreement([own for own, _ in pairs], [grade for _, grade in pairs])
    return {
        "checked_by_a_person": len(pairs),
        "agreement": round(same, 3),
        "kappa": round(kappa, 3),
    }


@dataclass(frozen=True)
class Table:
    """What the report in Markdown and the web app both show, so that they cannot differ."""

    title: str
    about: str
    head: list[str]
    rows: list[list[str]]


def tables(found: dict[str, Any]) -> list[Table]:
    """Part A."""
    made = []
    if found["arms"]:
        made = [_costs(found), _differences(found)]
        if loops := [arm for arm in found["arms"] if arm["arm"] in LOOPS]:
            made.append(_asking(loops))
        made += [_by_kind(found["arms"]), _by_project(found)]
    if found["languages"]:
        rows = [
            [
                NAMES[r["arm"]],
                str(r["questions"]),
                _percent(r["english"]),
                _percent(r["indonesian"]),
            ]
            for r in found["languages"]
        ]
        head = ["Arm", "Questions", "English", "Indonesian"]
        made.append(Table("The same questions in Indonesian", "", head, rows))
    return made


def chat_tables(found: dict[str, Any]) -> list[Table]:
    """Part B."""
    head = ["Arm", "Correct", "Said it does not know", "Tokens"]
    rows = [
        [
            f"{arm['name']} ({arm['arm']})",
            _range(arm["correct"], _percent),
            _percent(arm["unknown"]),
            f"{arm['tokens_per_question']:,}",
            *(_percent(arm["by_kind"][kind]) for kind in found["kinds"]),
        ]
        for arm in found["arms"]
    ]
    differences = [
        [
            f"{one['arm']} against {one['other']}",
            _range(one["points"], lambda value: f"{value:+.1f}"),
        ]
        for one in found["differences"]
    ]
    kinds = [f"{kind} ({count})" for kind, count in found["kinds"].items()]
    cents = found["cents_to_read_one_history"]
    about = f"Reading the facts of one history costs {cents:.2f} cents at list price."
    return [
        Table("Correct answers", "Brackets hold 95% intervals.", [*head, *kinds], rows),
        Table(
            "Differences",
            about if cents is not None else "",
            ["Compared", "Correct, in points"],
            differences,
        ),
    ]


def summary(found: dict[str, Any], questions: str = "questions") -> str:
    return (
        f"{found['questions']} {questions} in {found['rounds']} round(s), asked of"
        f" `{found['model']}` with Factkeeper at `{found['commit']}`."
        f" {len(found['left_out'])} more are not complete yet and left out for every arm."
    )


def checks(found: dict[str, Any]) -> list[str]:
    judge = found["judge"]
    person = f"A person graded {judge['checked_by_a_person']} answers without seeing the arm."
    if judge["checked_by_a_person"]:
        same = _percent(judge["agreement"])
        person += f" The model agreed on {same}, kappa {judge['kappa']:.2f}."
    if (alone := found.get("without_tools")) is None:
        return [person]
    knew = f"{len(alone['known'])} of {alone['checked']}"
    return [
        f"Without any tool, the model knew {knew} answers in two of three tries."
        + "".join(f" `{key}`" for key in alone["known"]),
        person,
    ]


def markdown(found: dict[str, Any]) -> str:
    """The same for people. The JSON file next to it holds everything shown here and more."""
    return _page(found, "python -m benchmark report", summary(found), tables(found))


def chat_markdown(found: dict[str, Any]) -> str:
    about = summary(found, "questions of LongMemEval-S")
    return _page(found, "python -m benchmark report --part B", about, chat_tables(found))


def _page(found: dict[str, Any], command: str, about: str, shown: Iterable[Table]) -> str:
    lines = [f"# Run {found['run']}", ""]
    lines += [f"`{command}` writes this file from the answers next to it.", "", about]
    for table in shown:
        lines += ["", f"## {table.title}", ""]
        if table.about:
            lines += [table.about, ""]
        lines += [
            f"| {' | '.join(table.head)} |",
            f"| --- |{' ---: |' * (len(table.head) - 1)}",
            *(f"| {' | '.join(row)} |" for row in table.rows),
        ]
    return "\n".join([*lines, "", "## Checks", "", *(f"- {one}" for one in checks(found)), ""])


def _costs(found: dict[str, Any]) -> Table:
    about = (
        "In US cents at the list price of the paid model. The free version was used, so nothing was"
        " billed. The total shares the cost of reading a project in over"
        f" {found['asked_per_project']} questions. Brackets hold 95% intervals."
    )
    if files := next((arm for arm in found["arms"] if arm["arm"] == FILES), None):
        about += (
            " An agent sends its whole conversation again with every step. Had the provider charged"
            " all of that at the cached price, a correct answer from files alone would cost"
            f" {_two(files['cents_per_correct_if_cached'])} cents."
        )
    head = ["Arm", "Correct", "Cents per question", "Tokens", "Requests", "Reading in", "Total"]
    rows = [
        [
            f"{arm['name']} ({arm['arm'].partition(' ')[0]})",
            _range(arm["correct"], _percent),
            _range(arm["cents_per_question"], _two),
            f"{arm['tokens_per_question']:,}",
            f"{arm['requests_per_question']:.1f}",
            f"${arm['reading_in_usd']:.2f}",
            _range(arm["cents_per_correct"], _two),
        ]
        for arm in found["arms"]
    ]
    return Table("Cost of a correct answer", about, head, rows)


def _differences(found: dict[str, Any]) -> Table:
    rows = [
        [
            f"{one['arm']} against {one['other']}",
            _range(one["points"], lambda value: f"{value:+.1f}"),
            _range(one["cost_ratio"], _two),
        ]
        for one in found["differences"]
    ]
    return Table("Differences", "", ["Compared", "Correct, in points", "Total cost, ratio"], rows)


def _asking(arms: Sequence[Row]) -> Table:
    about = (
        "These two get the question, the file tools and the memory. They decide themselves what to"
        " use. Both read the same words about the memory, so only the interface differs."
    )
    head = ["Arm", "Requests", "Times it asked the memory", "Never asked it"]
    rows = [
        [
            arm["name"],
            f"{arm['requests_per_question']:.1f}",
            f"{arm['asked_per_question']:.1f}",
            _percent(arm["unasked"]),
        ]
        for arm in arms
    ]
    return Table("Does an agent think of its memory?", about, head, rows)


def _by_kind(arms: Sequence[Row]) -> Table:
    rows = [[arm["name"], *(_percent(arm["by_kind"][kind]) for kind in KINDS)] for arm in arms]
    return Table("Correct by kind of question", "", ["Arm", *KINDS], rows)


def _by_project(found: dict[str, Any]) -> Table:
    rows = []
    for name in found["arms"][0]["by_project"]:
        for arm in found["arms"]:
            one = arm["by_project"][name]
            rows.append(
                [
                    name,
                    arm["name"],
                    _percent(one["correct"]),
                    _two(one["cents_per_question"]),
                    f"${one['reading_in_usd']:.2f}",
                    _cheaper(one["break_even"]) if arm["arm"] != FILES else "",
                ]
            )
    head = ["Project", "Arm", "Correct", "Cents per question", "Reading in", "Cheaper than files"]
    return Table("By project", "", head, rows)


def _cheaper(break_even: int | None) -> str:
    return "never" if break_even is None else f"after {break_even} questions"


def _percent(share: float | None) -> str:
    return "" if share is None else f"{100 * share:.0f}%"


def _two(value: float | None) -> str:
    return "no limit" if value is None else f"{value:.2f}"


def _range(estimate: dict[str, float | None], write: Callable[[Any], str]) -> str:
    value, low, high = (write(estimate[name]) for name in ("value", "low", "high"))
    return f"{value} ({low} to {high})"
