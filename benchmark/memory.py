"""The memory that the arms ask, in a database of its own that is filled as the service does it."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url, select, text
from sqlalchemy.orm import Session

from benchmark.projects import Project
from factkeeper import extraction
from factkeeper.client import folder
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Member, ModelCall, Workspace
from factkeeper.embedding import Embedder
from factkeeper.errors import Refused
from factkeeper.llm import OpenRouter, Usage
from factkeeper.memory import facts, recall, sync
from factkeeper.memory.caller import Caller

DATABASE = "factkeeper_bench"
WORKSPACE = "benchmark"


@dataclass(frozen=True)
class Filled:
    """What it took to store one project in the memory. No language model is involved."""

    documents: int
    passages: int
    seconds: float
    refused: dict[str, str] = field(default_factory=dict)
    at: str = ""


class Memory:
    def __init__(self, engine: Engine, embedder: Embedder) -> None:
        self.engine = engine
        self.embedder = embedder
        with Session(self.engine) as session, session.begin():
            workspace = session.scalar(select(Workspace).where(Workspace.slug == WORKSPACE))
            if workspace is None:
                workspace = Workspace(slug=WORKSPACE, name="Benchmark")
                session.add(workspace)
                session.flush()
            owner = session.scalar(select(Member).where(Member.workspace_id == workspace.id))
            if owner is None:
                owner = Member(
                    workspace_id=workspace.id, subject="b", display_name="B", role="owner"
                )
                session.add(owner)
                session.flush()
            self._owner = owner.id
            self.caller = Caller(workspace.id, frozenset({"recall", "sync"}), "cli", "benchmark")

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            yield session

    def fill(self, project: Project) -> Filled | None:
        """Read the project, one document after the other so that every run gives the same IDs.

        Returns None when everything was there already.
        """
        started = time.perf_counter()
        found = folder.read(project.folder)
        files = {file.path: file for file in found.files}
        with self._transaction() as session:
            listed = [sync.Listed(file.path, file.sha256) for file in found.files]
            workspace, uri = self.caller.workspace_id, project.folder.as_uri()
            plan = sync.plan(session, workspace, project.name, uri, "folder", listed)
            # The projects count as the owner's own, so the facts in them need no review.
            facts.vouch(session, sync.find_source(session, workspace, project.name), self._owner)
        passages, refused = 0, dict(found.refused)
        for path in plan.wanted:
            file = files[path]
            try:
                with self._transaction() as session:
                    stored = sync.store(
                        session, self.embedder, workspace, project.name, path, file.body,
                        file.written_on,
                    )  # fmt: skip
                passages += stored.passages
            except Refused as error:
                refused[path] = str(error)
        documents = len(plan.wanted) - len(refused.keys() & set(plan.wanted))
        if not documents:
            return None
        seconds = round(time.perf_counter() - started, 1)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        return Filled(documents, passages, seconds, refused, now)

    def read_on(self, project: Project, model: OpenRouter) -> extraction.Step | None:
        """Let the model read the next part of a project for facts. None when all of it is done."""
        with self._transaction() as session:
            source = sync.find_source(session, self.caller.workspace_id, project.name).id
        reader = extraction.Extractor(self.engine, self.embedder, model, self.caller.workspace_id)
        step = reader.step(source)
        return step if step.passages or step.compared else None

    def forget_facts(self, project: Project) -> None:
        """Another prompt or model has to read everything again."""
        with self._transaction() as session:
            source = sync.find_source(session, self.caller.workspace_id, project.name)
            mine = {"workspace": source.workspace_id, "source": source.id}
            session.execute(
                text("DELETE FROM facts WHERE (workspace_id, source_id) = (:workspace, :source)"),
                mine,
            )
            session.execute(
                text(
                    "DELETE FROM entities e WHERE workspace_id = :workspace AND NOT EXISTS ("
                    " SELECT FROM facts f WHERE f.workspace_id = e.workspace_id"
                    " AND e.id IN (f.subject_id, f.object_id))"
                ),
                mine,
            )
            session.execute(
                text(
                    "UPDATE passages p SET read_at = NULL FROM documents d"
                    " WHERE (d.workspace_id, d.id) = (p.workspace_id, p.document_id)"
                    " AND (d.workspace_id, d.source_id) = (:workspace, :source)"
                ),
                mine,
            )

    def graph(self, project: Project) -> dict[str, int]:
        """How many facts the project has, and how many things they are about."""
        with self._transaction() as session:
            source = sync.find_source(session, self.caller.workspace_id, project.name)
            row = session.execute(
                text(
                    "SELECT count(DISTINCT f.id) AS facts, count(DISTINCT entity) AS things"
                    " FROM facts f, unnest(ARRAY[subject_id, object_id]) AS entity"
                    " WHERE (workspace_id, source_id) = (:workspace, :source) AND status = 'active'"
                ),
                {"workspace": source.workspace_id, "source": source.id},
            ).one()
        return {"facts": row.facts, "things": row.things}

    def spent(self, run_id: str) -> Usage:
        """What all calls of one run cost together, those that failed included."""
        with self._transaction() as session:
            calls = session.scalars(select(ModelCall).where(ModelCall.run_id == run_id)).all()
        return sum(
            (
                Usage(
                    call.input_tokens,
                    call.cached_tokens,
                    call.output_tokens,
                    call.billed_usd,
                    call.list_price_usd,
                )
                for call in calls
            ),
            Usage(),
        )

    def recall(
        self, project: Project, question: str, budget: int, using: recall.Using
    ) -> recall.Answer:
        with self._transaction() as session:
            return recall.recall(
                session, self.embedder, self.caller, question, budget, project.name, using=using
            )


def database(settings: Settings) -> Engine:
    """The benchmark's database on the same server. It is created when it is missing."""
    server = make_url(settings.database_url.get_secret_value())
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        known = text("SELECT 1 FROM pg_database WHERE datname = :name")
        if connection.scalar(known, {"name": DATABASE}) is None:
            connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    admin.dispose()
    url = server.set(database=DATABASE).render_as_string(hide_password=False)
    engine = make_engine(settings.model_copy(update={"database_url": SecretStr(url)}))
    migrate.upgrade(engine)
    return engine
