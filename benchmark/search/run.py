"""Measure how passages are ranked, when recall should stay silent, and what fits into a budget.

    cd backend
    uv run --with pyarrow python ../benchmark/search/run.py <folder with miracl>

It fills the database "factkeeper_search" on the local Postgres and keeps it, so a second run is
quick. The documents are two public repositories, cloned into .cache/repos at the commits that
../README.md names. The questions are the ones from ../embedding: 24 about those repositories in
English and in Indonesian, and 100 from MIRACL, which people wrote and judged in Indonesian.

Results go to results.json. The 24 questions and the 16 without an answer were written by Claude and
not checked by a person.
"""

import json
import random
import sys
import time
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from factkeeper.client import folder
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.models import Document, Passage, Workspace
from factkeeper.embedding import OnnxEmbedder
from factkeeper.memory import recall, search, sync
from factkeeper.memory.caller import Caller
from factkeeper.memory.visible import Where

HERE = Path(__file__).parent
REPOS = HERE.parents[1] / ".cache" / "repos"
DATABASE = "factkeeper_search"
RRF_K = 60

# Nothing in the two repositories answers these.
UNANSWERABLE = [
    "Dimana James Hepburn meninggal?",
    "What is the capital of Mongolia?",
    "How do I bake sourdough bread?",
    "Siapa presiden pertama Indonesia?",
    "Resep rendang padang yang enak?",
    "Who won the 2018 world cup?",
    "What is the airspeed velocity of a swallow?",
    "Bagaimana cara merawat kucing yang sakit?",
    "Which payment provider handles customer refunds?",
    "What is the salary of the lead engineer?",
    "How do we train the speech recognition model?",
    "Berapa gaji ketua tim?",
    "Apa warna logo perusahaan?",
    "Which mobile game engine did we choose?",
    "When does the office lease end?",
    "Which blockchain do we use for settlement?",
]

Question = tuple[int, str, set[int]]  # workspace, text, the passages that answer it
Texts = dict[str, dict[str, str]]  # scope, path, text


def ranks(order: list[int]) -> dict[int, int]:
    return {passage: rank for rank, passage in enumerate(order, 1)}


def by(hits: list[search.Hit], key: Callable[[search.Hit], float]) -> list[int]:
    return [hit.id for hit in sorted(hits, key=key, reverse=True)]


def fused(hits: list[search.Hit]) -> list[int]:
    """Reciprocal rank fusion of the first fifty of each list, the usual way to merge two."""
    points: dict[int, float] = {}
    for order in (
        by(hits, lambda hit: hit.similarity)[:50],
        by([hit for hit in hits if hit.words], lambda hit: hit.words)[:50],
    ):
        for passage, rank in ranks(order).items():
            points[passage] = points.get(passage, 0) + 1 / (RRF_K + rank)
    return sorted(points, key=lambda passage: -points[passage])


WAYS: dict[str, Callable[[list[search.Hit]], list[int]]] = {
    "words only": lambda hits: by([hit for hit in hits if hit.words], lambda hit: hit.words),
    "meaning only": lambda hits: by(hits, lambda hit: hit.similarity),
    "reciprocal rank fusion": fused,
    "added scores (chosen)": lambda hits: by(hits, lambda hit: hit.score),
}


def quality(orders: list[list[int]], questions: list[Question]) -> dict[str, float]:
    first = [
        next((rank for rank, passage in enumerate(order, 1) if passage in right), 0)
        for order, (_, _, right) in zip(orders, questions, strict=True)
    ]
    found = {f"hit@{k}": sum(0 < rank <= k for rank in first) / len(first) for k in (1, 3, 5)}
    mrr = sum(1 / rank for rank in first if 0 < rank <= 10) / len(first)
    return {name: round(value, 3) for name, value in (*found.items(), ("mrr@10", mrr))}


def fill(session: Session, embedder: OnnxEmbedder, name: str, texts: Texts) -> None:
    """Store documents the way the service does. The key of the outer dictionary is the scope."""
    workspace = Workspace(slug=name, name=name)
    session.add(workspace)
    session.flush()
    for scope, bodies in texts.items():
        listed = [sync.Listed(p, sha256(body.encode()).hexdigest()) for p, body in bodies.items()]
        sync.plan(session, workspace.id, scope, scope, "folder", listed)
        for path, body in bodies.items():
            sync.store(session, embedder, workspace.id, scope, path, body, None)
    session.commit()


def repositories() -> Texts:
    names = ("cloud-platform", "simpler-grants-gov")
    return {name: {f.path: f.body for f in folder.read(REPOS / name).files} for name in names}


def wikipedia(miracl: Path, asked: list[dict[str, str]]) -> Texts:
    """Twenty judged passages for each question, up to five of them right."""
    corpus = {row["_id"]: row for row in pq.read_table(miracl / "id-corpus.parquet").to_pylist()}
    judged = judgements(miracl)
    chosen: dict[str, str] = {}
    for question in asked:
        scored = judged[question["_id"]]
        right = [doc for doc, score in scored if score > 0][:5]
        wrong = [doc for doc, score in scored if score == 0][: 20 - len(right)]
        chosen |= {doc: corpus[doc]["text"] for doc in [*right, *wrong]}
    return {"wikipedia": chosen}


def judgements(miracl: Path) -> dict[str, list[tuple[str, int]]]:
    judged: dict[str, list[tuple[str, int]]] = {}
    for row in pq.read_table(miracl / "id-qrels.parquet").to_pylist():
        judged.setdefault(row["query-id"], []).append((row["corpus-id"], int(row["score"])))
    return judged


def wiki_questions(miracl: Path) -> list[dict[str, str]]:
    judged = judgements(miracl)
    rows = pq.read_table(miracl / "id-queries.parquet").to_pylist()
    answered = [row for row in rows if any(score > 0 for _, score in judged[row["_id"]])]
    return random.Random(5).sample(answered, 100)


def prepare(embedder: OnnxEmbedder, miracl: Path) -> Engine:
    """The database with all documents. It is filled the first time."""
    local = create_engine(Settings().database_url.get_secret_value(), isolation_level="AUTOCOMMIT")
    with local.connect() as connection:
        known = text("SELECT 1 FROM pg_database WHERE datname = :name")
        if not connection.scalar(known, {"name": DATABASE}):
            connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    engine = create_engine(local.url.set(database=DATABASE))
    migrate.upgrade(engine)
    with Session(engine) as session:
        stored = set(session.scalars(select(Workspace.slug)))
        if "docs" not in stored:
            fill(session, embedder, "docs", repositories())
        if "miracl" not in stored:
            fill(session, embedder, "miracl", wikipedia(miracl, wiki_questions(miracl)))
    return engine


def written() -> list[dict[str, str]]:
    found: list[dict[str, str]] = json.loads(
        (HERE.parent / "embedding/questions.json").read_text("utf-8")
    )
    return found


def questions(session: Session, miracl: Path) -> dict[str, list[Question]]:
    """The 24 questions in both languages and the 100 of MIRACL."""
    ids = dict(session.execute(select(Workspace.slug, Workspace.id)).all())
    holding = text(
        "SELECT p.id FROM passages p JOIN documents d ON d.id = p.document_id"
        " JOIN sources s ON s.id = d.source_id"
        " WHERE s.name = :repo AND d.path = :path AND position(:passage in p.body) > 0"
    )
    asked = [(q, set(session.scalars(holding, q).all())) for q in written()]
    places: dict[str, set[int]] = {}
    for path, passage in session.execute(
        select(Document.path, Passage.id)
        .join(Passage, Passage.document_id == Document.id)
        .where(Passage.workspace_id == ids["miracl"])
    ):
        places.setdefault(path, set()).add(passage)
    judged = judgements(miracl)
    groups: dict[str, list[Question]] = {
        f"documents, {name}": [(ids["docs"], q[language], right) for q, right in asked]
        for name, language in (("English", "en"), ("Indonesian", "id"))
    }
    groups["MIRACL, Indonesian"] = [
        (
            ids["miracl"],
            question["text"],
            set().union(*(places.get(doc, set()) for doc, s in judged[question["_id"]] if s > 0)),
        )
        for question in wiki_questions(miracl)
    ]
    return groups


def main() -> None:
    miracl = Path(sys.argv[1])
    embedder = OnnxEmbedder(Settings().model_dir)
    with Session(prepare(embedder, miracl)) as session:
        ids = dict(session.execute(select(Workspace.slug, Workspace.id)).all())
        sizes = dict(
            session.execute(
                select(Workspace.slug, func.count(Passage.id))
                .join(Passage, Passage.workspace_id == Workspace.id)
                .group_by(Workspace.slug)
            ).all()
        )

        def ask(workspace: int, question: str, most: int) -> list[search.Hit]:
            vector = embedder.encode([question])[0]
            return list(search.passages(session, Where(workspace), question, vector, most))

        report: dict[str, Any] = {"passages": sizes, "ranking": {}, "silence": {}, "budget": {}}
        lowest = []
        for name, asked in questions(session, miracl).items():
            started = time.perf_counter()
            best = [ask(workspace, question, 20) for workspace, question, _ in asked]
            ms = (time.perf_counter() - started) * 1000 / len(asked)
            lowest += [hits[0].score for hits in best]
            every = [ask(workspace, question, 1_000_000) for workspace, question, _ in asked]
            report["ranking"][name] = {
                "questions": len(asked),
                "ms per question": round(ms),
                **{
                    way: quality([order(hits) for hits in every], asked)
                    for way, order in WAYS.items()
                },
            }
        silent = [ask(ids["docs"], question, 1)[0].score for question in UNANSWERABLE]
        report["silence"] = {
            "limit": recall.RELEVANT,
            "with an answer, wrongly silent": sum(score < recall.RELEVANT for score in lowest),
            "with an answer, lowest best score": round(min(lowest), 3),
            "with an answer": len(lowest),
            "without an answer, silent": sum(score < recall.RELEVANT for score in silent),
            "without an answer": len(silent),
        }
        me = Caller(ids["docs"], frozenset())
        for budget in (400, 800, 1200, 2000):
            for name, lang in (("English", "en"), ("Indonesian", "id")):
                answers = [
                    (q["passage"], recall.recall(session, embedder, me, q[lang], budget))
                    for q in written()
                ]
                n = len(answers)
                report["budget"][f"{budget}, {name}"] = {
                    "right passage in the text": round(
                        sum(passage in a.text for passage, a in answers) / n, 3
                    ),
                    "mean tokens": round(sum(a.tokens for _, a in answers) / n),
                    "most tokens": max(a.tokens for _, a in answers),
                    "mean ms": round(sum(a.ms for _, a in answers) / n),
                }
        session.rollback()
    (HERE / "results.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8", newline="\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
