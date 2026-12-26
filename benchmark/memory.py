"""The memory that the arms ask, in a database of its own that is filled as the service does it."""

import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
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
from factkeeper.db.models import Member, ModelCall, Passkey, Signature, Workspace
from factkeeper.embedding import Embedder
from factkeeper.errors import Refused
from factkeeper.llm import OpenRouter, Usage
from factkeeper.memory import facts, recall, sync
from factkeeper.memory.caller import Caller

DATABASE = "factkeeper_bench"
WORKSPACE = "benchmark"
# What a model may look into. The private project is not in there.
PUBLIC = "public"


@dataclass(frozen=True)
class Filled:
    """What it took to store one scope in the memory. No language model is involved."""

    documents: int
    passages: int
    seconds: float
    refused: dict[str, str] = field(default_factory=dict)
    at: str = ""


class Memory:
    def __init__(self, engine: Engine, embedder: Embedder, slug: str = WORKSPACE) -> None:
        self.engine = engine
        self.embedder = embedder
        self.slug = slug
        with Session(self.engine) as session, session.begin():
            workspace = session.scalar(select(Workspace).where(Workspace.slug == slug))
            if workspace is None:
                workspace = Workspace(slug=slug, name="Benchmark")
                session.add(workspace)
                session.flush()
            signature = session.scalar(
                select(Signature.id).where(Signature.workspace_id == workspace.id).limit(1)
            )
            self._signature = signature or _nobody_signs(session, workspace.id)
            self.caller = Caller(workspace.id, frozenset({"recall", "sync"}), "cli", "benchmark")

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            yield session

    def fill(self, project: Project) -> Filled | None:
        """Read the folder of a project. Returns None when everything was there already."""
        found = folder.read(project.folder)
        filled = self.store(project.name, project.folder.as_uri(), "folder", found.files)
        return filled and replace(filled, refused=found.refused | filled.refused)

    def store(
        self, scope: str, uri: str, kind: str, files: Sequence[folder.File], own: bool = True
    ) -> Filled | None:
        """Store what is new, one document after the other so that every run gives the same IDs.

        The texts count as the owner's own, so the facts in them need no review.
        """
        started = time.perf_counter()
        by_path = {file.path: file for file in files}
        workspace = self.caller.workspace_id
        with self.transaction() as session:
            listed = [sync.Listed(file.path, file.sha256) for file in files]
            plan = sync.plan(session, workspace, scope, uri, kind, listed)
            if own:
                facts.vouch(session, sync.find_source(session, workspace, scope), self._signature)
        passages, refused = 0, dict[str, str]()
        for path in plan.wanted:
            file = by_path[path]
            try:
                with self.transaction() as session:
                    stored = sync.store(
                        session, self.embedder, workspace, scope, path, file.body, file.written_on
                    )
                passages += stored.passages
            except Refused as error:
                refused[path] = str(error)
        documents = len(plan.wanted) - len(refused)
        if not documents:
            return None
        seconds = round(time.perf_counter() - started, 1)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        return Filled(documents, passages, seconds, refused, now)

    def read_on(
        self, scope: str, model: OpenRouter, batch_tokens: int = extraction.BATCH_TOKENS
    ) -> extraction.Step | None:
        """Let the model read the next part of a scope for facts. None when all of it is done."""
        workspace = self.caller.workspace_id
        with self.transaction() as session:
            source = sync.find_source(session, workspace, scope).id
        reader = extraction.Extractor(self.engine, self.embedder, model, workspace, batch_tokens)
        step = reader.step(source)
        return step if step.passages or step.compared else None

    def unread(self, scope: str) -> int:
        """How many passages no model has read for facts."""
        workspace = self.caller.workspace_id
        with self.transaction() as session:
            source = sync.find_source(session, workspace, scope).id
            return extraction.count_unread(session, workspace, source)

    def forget_facts(self, scope: str) -> None:
        """Another prompt or model has to read everything again."""
        with self.transaction() as session:
            source = sync.find_source(session, self.caller.workspace_id, scope)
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

    def graph(self, scope: str) -> dict[str, int]:
        """How many facts the scope has, and how many things they are about."""
        with self.transaction() as session:
            source = sync.find_source(session, self.caller.workspace_id, scope)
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
        with self.transaction() as session:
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

    def recall(self, scope: str, question: str, budget: int, using: recall.Using) -> recall.Answer:
        with self.transaction() as session:
            return recall.recall(
                session, self.embedder, self.caller, question, budget, scope, using=using
            )


@contextmanager
def alone(engine: Engine) -> Iterator[None]:
    """Two runs at once would ask everything twice, and write over each other's results."""
    # A run takes hours, and a lock of this kind needs no open transaction. It ends with the
    # connection, so a run that was killed does not leave it behind.
    engine = engine.execution_options(isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        if not connection.scalar(text("SELECT pg_try_advisory_lock(hashtext('benchmark'))")):
            raise SystemExit("Another run is going on. Wait for it to end.")
        try:
            yield
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(hashtext('benchmark'))"))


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


def _nobody_signs(session: Session, workspace: int) -> int:
    """There is no person at a benchmark. `factkeeper verify` would say so about this row."""
    owner = Member(workspace_id=workspace, subject="b", display_name="Benchmark", role="owner")
    session.add(owner)
    session.flush()
    key = Passkey(
        workspace_id=workspace, member_id=owner.id, name="none",
        credential_id=f"benchmark-{workspace}".encode(), public_key=b"", sign_count=0,
    )  # fmt: skip
    session.add(key)
    session.flush()
    signature = Signature(
        workspace_id=workspace, member_id=owner.id, passkey_id=key.id, document="{}",
        client_data=b"", authenticator_data=b"", signature=b"",
    )  # fmt: skip
    session.add(signature)
    session.flush()
    return signature.id
