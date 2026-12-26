"""Would a second model, which reads question and passage together, put the passages in order?

    uv run --project backend --with pyarrow python -m benchmark.second.run choose <miracl>
    uv run --project backend --with pyarrow python -m benchmark.second.run decide
    uv run --project backend --with pyarrow python -m benchmark.second.run time

It follows the rule in ../../docs/adr/0012-second-ranking.md, which was committed before anything
was measured. "choose" lets three models order the best 20 passages of the 148 questions in
../search. MIRACL is the folder that ../search/run.py takes. "decide" gives the best of them the
development questions of the benchmark, and "time" measures what it costs there. `python -m
benchmark search` and `search --part B` have to have stored their documents before that.

The models are fetched into .cache/second the first time, 634 MB. "choose" takes about eight
minutes, because the models read 9,000 passages. The other two take two minutes each. Results go to
results.json.
"""

import json
import os
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from math import comb, exp
from pathlib import Path
from statistics import mean, median, quantiles
from typing import Any
from unittest import mock

os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # has to be set before the import

import numpy as np
import onnxruntime as ort
from sqlalchemy import select
from sqlalchemy.orm import Session
from tokenizers import Tokenizer

from benchmark import chats
from benchmark.arms import BUDGET
from benchmark.memory import Memory, database
from benchmark.projects import ROOT
from benchmark.questions import Evidence, Language, holds, load
from benchmark.search import run as first
from factkeeper import logs, model_files
from factkeeper.config import Settings
from factkeeper.db.models import Document, Passage
from factkeeper.embedding import OnnxEmbedder
from factkeeper.memory import recall, search
from factkeeper.memory.caller import Caller
from factkeeper.memory.search import Hit
from factkeeper.memory.visible import Where

Row = dict[str, Any]
Passages = Callable[[Session, Where, str, np.ndarray, int], Sequence[Hit]]
Score = Callable[[Session, str, Sequence[Hit]], list[float]]

HERE = Path(__file__).parent
MODELS = {  # name: (address, revision, file, its SHA-256, the one of tokenizer.json)
    "hs-rerank-1": (
        "hindsight-ai/hs-rerank-1",
        "6bc7caf42bfcd5873ed76309cd0785cb1f550f51",
        "onnx/model.onnx",
        "c866580692c6bf274b11ca622db4329f4cbfd6f08f96af964badc31d748ef243",
        "609d8f4c067cd3950f88594c5a802616cea245823836ef5848ee4fc40aab5b6f",
    ),
    "mMARCO MiniLM": (
        "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        "1427fd652930e4ba29e8149678df786c240d8825",
        "onnx/model_qint8_avx512_vnni.onnx",
        "1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4",
        "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    ),
    "Horizon small": (
        "Horizon-Labs/multilingual-reranker-small",
        "71cee4be46041e0d204350b57189e5903fe735e1",
        "onnx/model_quantized.onnx",
        "f913154682468bfe92d6a7e02ed4e994e548c112fddc74452b573b17c949046e",
        "7925f638b5444897efe3b4608eed56c1652f0ed39c2662c8302de1bc264c6088",
    ),
}
LANGUAGES: tuple[Language, ...] = ("en", "id")
MOST = 20  # passages that a model reads while it is compared
SHARES = (0.0, 0.5, 1.0, 2.0)  # how much the first score counts next to the second

# Chosen on the 148 questions. Two models were equally good, and this one is almost three times as
# fast. More than twelve passages take longer than the rule allows.
CHOSEN = "mMARCO MiniLM"
BEST_OF = 12
SHARE = 1.0
WITHIN = 0.6
NO_LIMIT = 9.0


class Second:
    """One of the models. It remembers what it has read."""

    def __init__(self, name: str) -> None:
        address, revision, file, weights, tokenizer = MODELS[name]
        folder = ROOT / ".cache" / "second" / address.split("/")[1]
        for remote, digest in ((file, weights), ("tokenizer.json", tokenizer)):
            target = folder / Path(remote).name
            if not target.exists():
                url = f"https://huggingface.co/{address}/resolve/{revision}/{remote}"
                model_files.fetch(url, digest, target)
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.no_padding()
        self._tokenizer.enable_truncation(512, strategy="only_second")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(folder / Path(file).name), options, ["CPUExecutionProvider"]
        )
        self._workers = ThreadPoolExecutor(8)
        self._known: dict[tuple[str, int], float] = {}
        self._seconds = 0.0

    def forget(self) -> None:
        self._known.clear()

    @property
    def ms_per_passage(self) -> float:
        return round(self._seconds * 1000 / len(self._known), 1)

    def fit(self, session: Session, question: str, hits: Sequence[Hit]) -> list[float]:
        """How well each passage fits the question, from 0 to 1."""
        new = [hit.id for hit in hits if (question, hit.id) not in self._known]
        rows = session.execute(
            select(Passage.id, Document.path, Passage.heading, Passage.body)
            .join(Document, Passage.document_id == Document.id)
            .where(Passage.id.in_(new))
        )
        # The text that the first model gets too.
        texts = {row.id: f"{row.path}\n{row.heading or ''}\n{row.body}" for row in rows}
        started = time.perf_counter()
        read = self._workers.map(lambda passage: self._read(question, texts[passage]), new)
        self._known |= {(question, passage): fit for passage, fit in zip(new, read, strict=True)}
        self._seconds += time.perf_counter() - started
        return [self._known[question, hit.id] for hit in hits]

    def both(self, session: Session, question: str, hits: Sequence[Hit]) -> list[float]:
        """The score of the first search counts too."""
        fits = self.fit(session, question, hits)
        return [fit + SHARE * hit.score for fit, hit in zip(fits, hits, strict=True)]

    def _read(self, question: str, text: str) -> float:
        ids = np.array([self._tokenizer.encode(question, text).ids], np.int64)
        output = self._session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})
        return 1 / (1 + exp(-float(np.asarray(output[0]).reshape(-1)[0])))


def perfect(needed: Mapping[str, Callable[[Passage, str], bool]]) -> Score:
    """What no model can beat: the passages that an answer needs come before all others."""

    def score(session: Session, question: str, hits: Sequence[Hit]) -> list[float]:
        rows = session.execute(
            select(Passage, Document.path)
            .join(Document, Passage.document_id == Document.id)
            .where(Passage.id.in_([hit.id for hit in hits]))
        )
        right = {passage.id for passage, path in rows if needed[question](passage, path)}
        return [hit.score + 2 * (hit.id in right) for hit in hits]

    return score


def reordered(best_of: int, score: Score) -> Passages:
    """The search of the service, and then another order. Whether to stay silent is not changed."""
    found = search.passages

    def passages(
        session: Session, where: Where, question: str, vector: np.ndarray, _: int
    ) -> list[Hit]:
        hits = found(session, where, question, vector, best_of)
        if not hits or hits[0].score < recall.RELEVANT:
            return []
        scores = score(session, question, hits)
        both = [replace(hit, score=one) for hit, one in zip(hits, scores, strict=True)]
        return sorted(both, key=lambda hit: -hit.score)

    return passages


@dataclass(frozen=True)
class Way:
    """How a recall works in one measurement. Without passages it works as it does today."""

    passages: Passages | None = None
    within: float | None = None  # how far behind the best a passage may be
    budget: int = BUDGET

    @contextmanager
    def used(self) -> Iterator[None]:
        def worth_it(hits: Sequence[Hit]) -> list[Hit]:
            if not hits or hits[0].score < recall.RELEVANT:
                return []
            return [hit for hit in hits if hit.score >= hits[0].score - (self.within or 0)]

        with (
            mock.patch.object(search, "passages", self.passages or search.passages),
            mock.patch.object(
                recall, "_worth_it", recall._worth_it if self.within is None else worth_it
            ),
        ):
            yield


def choose(session: Session, embedder: OnnxEmbedder, miracl: Path) -> Row:
    """The three models, and the settings of the chosen one, on questions that do not decide."""
    groups = first.questions(session, miracl)
    asked = {
        name: [
            (
                question,
                search.passages(
                    session, Where(workspace), question, embedder.encode([question])[0], MOST
                ),
                right,
            )
            for workspace, question, right in questions
        ]
        for name, questions in groups.items()
    }
    models: Row = {"none": {}}
    for name, rows in asked.items():
        orders = [[hit.id for hit in hits] for _, hits, _ in rows]
        models["none"][name] = first.quality(orders, groups[name])
    kept = {}
    for model in MODELS:
        second = kept[model] = Second(model)
        models[model] = {}
        for name, rows in asked.items():
            fits = [second.fit(session, question, hits) for question, hits, _ in rows]
            for share in SHARES:
                orders = [
                    [
                        hit.id
                        for hit, _ in sorted(
                            zip(hits, fit, strict=True),
                            key=lambda one: -(one[1] + share * one[0].score),
                        )
                    ]
                    for (_, hits, _), fit in zip(rows, fits, strict=True)
                ]
                found = first.quality(orders, groups[name])
                models[model].setdefault(f"first score times {share:g}", {})[name] = found
        models[model]["ms per passage"] = second.ms_per_passage
        print(model, models[model]["ms per passage"], "ms per passage", flush=True)

    second = kept[CHOSEN]
    ways = {"as it is": Way()} | {
        f"best {best_of}, within {within:g}": Way(reordered(best_of, second.both), within)
        for best_of in (10, 12, 15, 20)
        for within in (WITHIN, NO_LIMIT)
    }
    settings: Row = {}
    for way, how in ways.items():
        for name, questions in groups.items():
            shown, tokens = [], []
            for workspace, question, right in questions:
                me = Caller(workspace, frozenset())
                with how.used():
                    answer = recall.recall(session, embedder, me, question, BUDGET, using="text")
                shown.append(any(int(item.handle[1:]) in right for item in answer.items))
                tokens.append(answer.tokens)
            settings.setdefault(way, {})[name] = [round(mean(shown), 3), round(mean(tokens))]
        print(way, settings[way], flush=True)
    return {"models": models, "settings": settings}


def decide(embedder: OnnxEmbedder) -> Row:
    """The development questions, with the present way, the second model and two cheaper changes."""
    memory = Memory(database(Settings()), embedder)
    questions = [q for q in load() if q.split == "dev" and q.answer]
    histories = [chat for chat in chats.load("dev") if chat.question.answer]
    needed: dict[str, Callable[[Passage, str], bool]] = {
        chat.question.en: partial(_in_chat, chat.said) for chat in histories
    } | {
        question.asked(language): partial(_in_project, question.evidence)
        for question in questions
        for language in LANGUAGES
    }
    second = Second(CHOSEN)
    ways = {
        "as it is": Way(),
        "second model": Way(reordered(BEST_OF, second.both), WITHIN),
        "budget always filled": Way(within=NO_LIMIT),
        "twice the budget": Way(budget=2 * BUDGET),
        "second model, budget always filled": Way(reordered(BEST_OF, second.both), NO_LIMIT),
        "perfect order of the best 50": Way(reordered(50, perfect(needed)), NO_LIMIT),
    }
    report: Row = {}
    complete: dict[str, Counter[str]] = {}
    for name, way in ways.items():
        whole = complete[name] = Counter[str]()
        counts: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
        with way.used():
            for question in questions:
                for language in LANGUAGES:
                    answer = memory.recall(
                        question.project.name, question.asked(language), way.budget, "text"
                    )
                    pieces = sum(holds(answer.text, one) for one in question.evidence)
                    needs = len(question.evidence)
                    counts[f"projects, {language}"].append((pieces, needs, answer.tokens))
                    whole[question.key] += pieces == needs
            for found in chats.search(memory, histories, way.budget, "A2"):
                counts["chats"].append((found.turns, len(found.chat.said), found.tokens))
                whole[found.chat.question.key] += found.every_turn
        report[name] = {
            group: {
                "questions": len(rows),
                "everything shown": sum(pieces == needs for pieces, needs, _ in rows),
                "pieces shown": sum(pieces for pieces, _, _ in rows),
                "pieces needed": sum(needs for _, needs, _ in rows),
                "tokens": round(mean(tokens for _, _, tokens in rows)),
            }
            for group, rows in counts.items()
        } | {"against": {other: compared(whole, complete[other]) for other in report}}
        print(name, report[name], flush=True)
    return report


def how_long(embedder: OnnxEmbedder) -> Row:
    """Milliseconds that half of the recalls take at most, and 95% of them.

    The ways take turns with every question, so other programs on the computer slow all of them down
    alike. The middle one of three rounds counts.
    """
    memory = Memory(database(Settings()), embedder)
    second = Second(CHOSEN)
    ways = {
        "as it is": Way(),
        "second model": Way(reordered(BEST_OF, second.both), WITHIN),
        "budget always filled": Way(within=NO_LIMIT),
    }
    taken: dict[str, list[float]] = defaultdict(list)
    for question in load():
        if question.split != "dev" or not question.answer:
            continue
        for language in LANGUAGES:
            rounds: dict[str, list[int]] = defaultdict(list)
            for _ in range(3):
                second.forget()
                for name, way in ways.items():
                    with way.used():
                        answer = memory.recall(
                            question.project.name, question.asked(language), BUDGET, "text"
                        )
                    rounds[name].append(answer.ms)
            for name, ms in rounds.items():
                taken[name].append(median(ms))
    return {name: [round(median(ms)), round(quantiles(ms, n=20)[-1])] for name, ms in taken.items()}


def _in_project(evidence: Sequence[Evidence], passage: Passage, _: str) -> bool:
    return any(holds(passage.body, one) for one in evidence)


def _in_chat(said: Sequence[tuple[str, int, int]], passage: Passage, path: str) -> bool:
    return any(
        path == one and passage.start_char < last and passage.end_char > begin
        for one, begin, last in said
    )


def compared(one: Counter[str], other: Counter[str]) -> Row:
    """Questions that got better and worse, and an exact sign test in both directions."""
    change = [one[key] - other[key] for key in one | other]
    better, worse = sum(more > 0 for more in change), sum(more < 0 for more in change)
    n = better + worse
    p = min(1.0, 2 * sum(comb(n, k) for k in range(min(better, worse) + 1)) / 2**n)
    return {"better": better, "worse": worse, "p": round(p, 3)}


def main() -> None:
    logs.configure("ERROR", as_json=False)
    embedder = OnnxEmbedder(Settings().model_dir)
    file = HERE / "results.json"
    report: Row = json.loads(file.read_text("utf-8")) if file.exists() else {}
    if sys.argv[1] == "choose":
        miracl = Path(sys.argv[2])
        with Session(first.prepare(embedder, miracl)) as session:
            report |= choose(session, embedder, miracl)
            session.rollback()
    elif sys.argv[1] == "decide":
        report["decision"] = decide(embedder)
    else:
        report["ms, half and 95%"] = how_long(embedder)
    file.write_text(json.dumps(report, indent=2) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
