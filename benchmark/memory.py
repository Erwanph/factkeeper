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
from factkeeper.client import folder
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Workspace
from factkeeper.embedding import Embedder
from factkeeper.errors import Refused
from factkeeper.memory import recall, sync
from factkeeper.memory.caller import Caller

DATABASE = "factkeeper_bench"
WORKSPACE = "benchmark"


@dataclass(frozen=True)
class Filled:
    """What it took to read one project into the memory. No language model is involved."""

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
            self.caller = Caller(workspace.id, frozenset({"recall", "sync"}), "cli", "benchmark")

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with Session(self.engine) as session, session.begin():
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

    def recall(self, project: Project, question: str, budget: int) -> recall.Answer:
        with self._transaction() as session:
            return recall.recall(
                session, self.embedder, self.caller, question, budget, scope=project.name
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
