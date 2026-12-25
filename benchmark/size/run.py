"""How does a recall slow down as a memory grows, and would an index for the vectors help?

    uv run --project backend python -m benchmark.size.run

Everything happens in a database of its own, which is deleted at the end. It gets four memories with
passages that `python -m benchmark search --part B` has stored, 49,000 of them in the largest. The
questions are the development questions of LongMemEval-S. Two of the memories also get one fact for
each passage. Those facts are made up from the beginning of the passage, and like in real text a few
things are in many of them.

It takes about six minutes. Results go to results.json. With a name, as in
`python -m benchmark.size.run before`, only the recalls are timed and the file gets that name.
before.json comes from commit ca051ed, the last one in which every passage went through all of its
words and the vectors were stored apart.
"""

import json
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from random import Random
from statistics import mean, median
from typing import Any

import numpy as np
import psycopg
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from benchmark import chats
from benchmark.memory import DATABASE as FILLED
from benchmark.memory import Memory
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.embedding import OnnxEmbedder
from factkeeper.memory import recall, search, visible
from factkeeper.memory.visible import Where

Row = dict[str, Any]

HERE = Path(__file__).parent
DATABASE = "factkeeper_size"
SIZES = (5_000, 10_000, 20_000, 49_000)
WITH_FACTS = (5_000, 20_000)
# Every question is asked in three rounds, and the middle one of its times counts. Otherwise a busy
# moment of the laptop looks like a slow memory.
ROUNDS = 3
# A connection that has worked for a while can behave differently from a new one.
WARM_UP = 12

# Postgres compiles a query that it expects to be expensive, and from a higher limit on it also
# optimizes the result. db/engine.py forbids both. The estimate for a search among 20,000 facts lies
# close to the higher limit, so chance decides, and the second line takes chance out.
COMPILING = {
    "not compiled": "-c jit=off",
    "compiled": "-c jit=on",
    "compiled and optimized": "-c jit=on -c jit_inline_above_cost=0 -c jit_optimize_above_cost=0",
}

# Whole documents in a mixed but fixed order, until there are enough passages.
PICKED = """
    WITH counted AS (
        SELECT d.workspace_id, d.id, count(*) AS passages
        FROM documents d JOIN passages p
            ON (p.workspace_id, p.document_id) = (d.workspace_id, d.id)
        WHERE d.retired_at IS NULL GROUP BY 1, 2
    ), added_up AS (
        SELECT *, sum(passages) OVER (ORDER BY md5(workspace_id || '-' || id)) AS so_far
        FROM counted
    )"""
# What goes into each table, and the query that takes it from the filled database.
TABLES = {
    "documents (workspace_id, id, source_id, path, body, sha256, written_on)": """
        SELECT {workspace}, d.id, {source}, d.id || '/' || d.path, d.body, d.sha256, d.written_on
        FROM added_up a JOIN documents d USING (workspace_id, id)
        WHERE so_far <= {size} ORDER BY d.id""",
    "passages (workspace_id, id, document_id, position, heading, body, start_char, end_char,"
    " tokens, search, embedding)": """
        SELECT {workspace}, p.id, p.document_id, p.position, p.heading, p.body, p.start_char,
            p.end_char, p.tokens, p.search, p.embedding
        FROM added_up a JOIN passages p ON (p.workspace_id, p.document_id) = (a.workspace_id, a.id)
        WHERE so_far <= {size} ORDER BY p.id""",
}
FACTS = """
    INSERT INTO facts (workspace_id, id, source_id, subject_id, predicate, object_id, statement,
        stated_on, status, origin, decided_by_rule, decided_at, tokens, search, embedding)
    OVERRIDING SYSTEM VALUE
    SELECT :workspace, p.id, :source, subject, 'mentions', object, said, '2023-01-01', 'active',
        'owner', 'owner-file', now(), length(said) / 4, setweight(to_tsvector('english', said), 'A')
        || setweight(to_tsvector('indonesian', said), 'B'), p.embedding::real[]::vector
    FROM (
        SELECT *, left(body, 100) AS said, row_number() OVER (ORDER BY id) AS place
        FROM passages WHERE workspace_id = :workspace
    ) AS p
    JOIN unnest(CAST(:subjects AS bigint[]), CAST(:objects AS bigint[]))
        WITH ORDINALITY AS pair (subject, object, place) USING (place)"""
QUOTES = """
    INSERT INTO fact_quotes (workspace_id, fact_id, document_id, start_char, end_char)
    SELECT workspace_id, id, document_id, 0, 1 FROM passages WHERE workspace_id = :workspace"""
# Without these, Postgres may prefer to read and sort everything after all.
ONLY_THE_INDEX = ("enable_seqscan = off", "enable_bitmapscan = off", "enable_sort = off")
WAYS = {"as it comes": (), "until there are 20": ("hnsw.iterative_scan = strict_order",)}
NEAREST = text(f"""
    SELECT p.id FROM passages p
    JOIN documents d ON (d.workspace_id, d.id) = (p.workspace_id, p.document_id)
    WHERE p.workspace_id = :workspace AND {visible.DOCUMENTS}
    ORDER BY p.embedding <=> CAST(:vector AS vector) LIMIT 20
""")  # noqa: S608 (only constants are inserted)


@contextmanager
def database(settings: Settings) -> Iterator[tuple[Engine, str, str]]:
    """An empty database, and how psycopg reaches the filled one and this one."""
    server = make_url(settings.database_url.get_secret_value())
    admin = create_engine(server, isolation_level="AUTOCOMMIT")

    def address(name: str, driver: str = "postgresql") -> str:
        return server.set(database=name, drivername=driver).render_as_string(hide_password=False)

    url = SecretStr(address(DATABASE, server.drivername))
    engine = make_engine(settings.model_copy(update={"database_url": url}))
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE}"))
        connection.execute(text(f"CREATE DATABASE {DATABASE}"))
        try:
            migrate.upgrade(engine)
            yield engine, address(FILLED), address(DATABASE)
        finally:
            engine.dispose()
            connection.execute(text(f"DROP DATABASE {DATABASE}"))
    admin.dispose()


def fill(memory: Memory, size: int, filled: str, target: str) -> None:
    """Copy the passages, and make up a fact for each when this size gets facts."""
    memory.store("chats", "chats", "folder", [])
    workspace = memory.caller.workspace_id
    with memory.transaction() as session:
        source = session.scalar(
            text("SELECT id FROM sources WHERE workspace_id = :id"), {"id": workspace}
        )
    with psycopg.connect(filled) as there, psycopg.connect(target) as here:
        for table, query in TABLES.items():
            wanted = PICKED + query.format(workspace=workspace, source=source, size=size)
            with (
                there.cursor().copy(f"COPY ({wanted}) TO STDOUT".encode()) as reading,
                here.cursor().copy(f"COPY {table} FROM STDIN".encode()) as writing,
            ):
                for block in reading:
                    writing.write(block)
    if size not in WITH_FACTS:
        return
    ids = {"workspace": workspace, "source": source}
    with memory.transaction() as session:
        things = session.scalars(
            text(
                "INSERT INTO entities (workspace_id, kind, name)"
                " SELECT :workspace, 'topic', 'thing ' || n FROM generate_series(1, :count) AS n"
                " RETURNING id"
            ),
            {"workspace": workspace, "count": size // 3},
        ).all()
        dice, often = Random(1), [1 / (place + 1) ** 0.8 for place in range(len(things))]
        pairs = {end: dice.choices(things, often, k=size) for end in ("subjects", "objects")}
        session.execute(text(FACTS), ids | pairs)
        session.execute(text(QUOTES), ids)


def recalls(memories: dict[int, Memory], questions: Sequence[str]) -> dict[str, dict[int, Row]]:
    """The whole recall as the service does it. Only the way over the network is left out."""
    cases: list[tuple[str, int, recall.Using]] = [
        *(("passages", size, "text") for size in memories),
        *(("facts", size, "graph") for size in memories if size in WITH_FACTS),
    ]
    took: dict[tuple[str, int], list[list[float]]] = {}
    for round_number in range(ROUNDS):
        for what, size, using in cases:
            for question in [] if round_number else questions[:WARM_UP]:
                memories[size].recall("chats", question, 800, using)
            times = []
            for question in questions:
                started = time.perf_counter()
                memories[size].recall("chats", question, 800, using)
                times.append(1000 * (time.perf_counter() - started))
            took.setdefault((what, size), []).append(times)
    found: dict[str, dict[int, Row]] = {"passages": {}, "facts": {}}
    for (what, size), rounds in took.items():
        middle = np.median(rounds, axis=0)
        p95 = float(np.percentile(middle, 95))
        found[what][size] = {"median_ms": round(float(np.median(middle))), "p95_ms": round(p95)}
    return found


def with_an_index(engine: Engine, memories: dict[int, Memory], vectors: list[str]) -> Row:
    """The twenty nearest passages: read all vectors, or ask an index that may miss some."""
    with Session(engine) as session:

        def nearest(size: int, *settings: str) -> tuple[list[set[int]], float]:
            for setting in settings:
                session.execute(text(f"SET LOCAL {setting}"))
            where, ids, took = Where(memories[size].caller.workspace_id), [], []
            plan = text(f"EXPLAIN {NEAREST.text}")
            steps = session.scalars(plan, where.values | {"vector": vectors[0]}).all()
            if any("by_meaning" in step for step in steps) != bool(settings):
                raise SystemExit("Postgres chose another way than the one to measure.")
            for vector in vectors:
                started = time.perf_counter()
                ids.append(set(session.scalars(NEAREST, where.values | {"vector": vector})))
                took.append(1000 * (time.perf_counter() - started))
            session.rollback()
            return ids, round(median(took), 1)

        exact = {size: nearest(size) for size in (SIZES[0], SIZES[-1])}
        session.execute(text("SET LOCAL maintenance_work_mem = '300MB'"))
        # Several workers would need more shared memory than a container has by default.
        session.execute(text("SET LOCAL max_parallel_maintenance_workers = 0"))
        started = time.perf_counter()
        session.execute(
            text("CREATE INDEX by_meaning ON passages USING hnsw (embedding vector_cosine_ops)")
        )
        session.commit()
        built = {
            "built_in_s": round(time.perf_counter() - started),
            "size_mb": session.scalar(text("SELECT pg_relation_size('by_meaning') / 1048576")),
            "nearest": [],
        }
        for size, (right, exact_ms) in exact.items():
            for way, more in WAYS.items():
                ids, ms = nearest(size, *ONLY_THE_INDEX, *more)
                shared = round(mean(len(a & b) for a, b in zip(right, ids, strict=True)), 1)
                row = {"passages": size, "index": way, "right_of_20": shared, "ms": ms}
                built["nearest"].append(row | {"ms_without": exact_ms})
        return built


def main() -> None:
    settings = Settings()
    embedder = OnnxEmbedder(settings.model_dir)
    questions = [chat.question.en for chat in chats.load("dev")]
    name = sys.argv[1] if len(sys.argv) > 1 else "results"
    with database(settings) as (engine, filled, target):
        memories = {size: Memory(engine, embedder, f"size-{size}") for size in SIZES}
        for size, memory in memories.items():
            fill(memory, size, filled, target)
        with psycopg.connect(target, autocommit=True) as here:
            here.execute("VACUUM (ANALYZE)")
        print("filled", flush=True)
        found: Row = {"questions": len(questions), "recall": recalls(memories, questions)}
        print(found, flush=True)
        if name == "results":
            found["compiling"] = {}
            for way, options in COMPILING.items():
                other = create_engine(engine.url, connect_args={"options": options})
                same = {size: Memory(other, embedder, f"size-{size}") for size in WITH_FACTS}
                found["compiling"][way] = recalls(same, questions[::5])
                other.dispose()
            print(found["compiling"], flush=True)
            vectors = [search.to_sql(vector) for vector in embedder.encode(questions)]
            found["index"] = with_an_index(engine, memories, vectors)
            print(found["index"], flush=True)
    (HERE / f"{name}.json").write_text(f"{json.dumps(found, indent=2)}\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
