"""Take in documents.

The client lists what it has, and is told what to send. Each document is then stored in its own
transaction, so an interrupted sync is simply repeated and carries on where it stopped.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, Passage, Source
from factkeeper.embedding import Embedder
from factkeeper.errors import Conflict, NotFound, Refused
from factkeeper.memory.search import to_sql
from factkeeper.text import passages, secrets
from factkeeper.text.words import words


@dataclass(frozen=True)
class Listed:
    path: str
    sha256: str


@dataclass(frozen=True)
class Plan:
    source: str
    wanted: list[str]
    retired: list[str]
    unchanged: int


@dataclass(frozen=True)
class Stored:
    path: str
    passages: int
    embedded: int  # the rest was already known from the previous version


def plan(
    session: Session, workspace_id: int, name: str, uri: str, kind: str, files: Sequence[Listed]
) -> Plan:
    """Compare a folder with what is stored, and retire the documents that are gone."""
    source = _find_or_create(session, workspace_id, name, uri, kind)
    current = {
        document.path: document
        for document in session.scalars(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.source_id == source.id,
                Document.retired_at.is_(None),
            )
        )
    }
    listed = {file.path: bytes.fromhex(file.sha256) for file in files}
    retired = sorted(current.keys() - listed.keys())
    for path in retired:
        _retire(session, current[path], None)
    wanted = [p for p, digest in listed.items() if p not in current or current[p].sha256 != digest]
    source.synced_at = func.now()
    return Plan(source.name, wanted, retired, len(listed) - len(wanted))


def store(
    session: Session,
    embedder: Embedder,
    workspace_id: int,
    source_name: str,
    path: str,
    body: str,
    written_on: date | None,
) -> Stored:
    """Store the current version of one document. Storing the same text again changes nothing."""
    if findings := secrets.find(body):
        first = findings[0]
        raise Refused(
            f"{path} was not stored. Line {first.line} looks like a secret ({first.kind}).",
            "Remove it, or mark an example with the comment gitleaks:allow.",
        )
    source = find_source(session, workspace_id, source_name)
    digest = func.sha256(func.convert_to(body, "UTF8"))
    cut = passages.split(body)
    known = _known_vectors(session, source, path)
    texts = [(p.heading, body[p.start : p.end]) for p in cut]
    missing = [key for key in dict.fromkeys(texts) if key not in known]
    vectors = embedder.encode([f"{path}\n{heading or ''}\n{part}" for heading, part in missing])
    known.update((key, to_sql(vector)) for key, vector in zip(missing, vectors, strict=True))

    # From here on, a second sync of the same source waits.
    session.refresh(source, with_for_update=True)
    previous = session.scalar(
        select(Document).where(
            Document.workspace_id == workspace_id,
            Document.source_id == source.id,
            Document.path == path,
            Document.retired_at.is_(None),
        )
    )
    if previous is not None:
        if previous.body == body:
            return Stored(path, len(cut), 0)
        _retire(session, previous, written_on)
    document = Document(
        workspace_id=workspace_id,
        source_id=source.id,
        path=path,
        body=body,
        sha256=digest,
        written_on=written_on,
    )
    session.add(document)
    session.flush()
    if cut:
        session.execute(
            _INSERT_PASSAGE,
            [
                {
                    "workspace": workspace_id,
                    "document": document.id,
                    "position": position,
                    "heading": passage.heading,
                    "body": part,
                    "start": passage.start,
                    "end": passage.end,
                    "tokens": embedder.count(part),
                    "head_words": " ".join(words(f"{path} {passage.heading or ''}")),
                    "body_words": " ".join(words(part)),
                    "vector": known[passage.heading, part],
                }
                for position, (passage, (_, part)) in enumerate(zip(cut, texts, strict=True))
            ],
        )
    return Stored(path, len(cut), len(missing))


# The labels A to D are explained in memory/search.py.
_INSERT_PASSAGE = text("""
INSERT INTO passages (
    workspace_id, document_id, position, heading, body, start_char, end_char, tokens, search,
    embedding
) VALUES (
    :workspace, :document, :position, :heading, :body, :start, :end, :tokens,
    setweight(to_tsvector('english', :body_words), 'A')
    || setweight(to_tsvector('indonesian', :body_words), 'B')
    || setweight(to_tsvector('english', :head_words), 'C')
    || setweight(to_tsvector('indonesian', :head_words), 'D'),
    CAST(:vector AS vector)
)
""")


def find_source(session: Session, workspace_id: int, name: str) -> Source:
    source = session.scalar(
        select(Source).where(Source.workspace_id == workspace_id, Source.name == name)
    )
    if source is None:
        names = session.scalars(
            select(Source.name).where(Source.workspace_id == workspace_id).order_by(Source.name)
        ).all()
        known = f"Known scopes: {', '.join(names)}." if names else "Nothing was added yet."
        raise NotFound(f"There is no scope called {name!r}.", known)
    return source


def _find_or_create(session: Session, workspace_id: int, name: str, uri: str, kind: str) -> Source:
    same_uri = session.scalar(
        select(Source)
        .where(Source.workspace_id == workspace_id, Source.uri == uri)
        .with_for_update()
    )
    if same_uri is not None:
        return same_uri
    taken = session.scalar(
        select(Source).where(Source.workspace_id == workspace_id, Source.name == name)
    )
    if taken is not None:
        raise Conflict(
            f"The name {name!r} already belongs to {taken.uri}.", "Choose another one with --name."
        )
    source = Source(workspace_id=workspace_id, name=name, uri=uri, kind=kind, origin="imported")
    session.add(source)
    session.flush()
    return source


def _known_vectors(
    session: Session, source: Source, path: str
) -> dict[tuple[str | None, str], str]:
    """Vectors of the latest version of this file. Most edits leave most passages alone."""
    latest = (
        select(Document.id)
        .where(
            Document.workspace_id == source.workspace_id,
            Document.source_id == source.id,
            Document.path == path,
        )
        .order_by(Document.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = session.execute(
        select(Passage.heading, Passage.body, Passage.embedding).where(
            Passage.workspace_id == source.workspace_id, Passage.document_id == latest
        )
    )
    return {(heading, body): to_sql(np.asarray(vector)) for heading, body, vector in rows}


def _retire(session: Session, document: Document, replaced_on: date | None) -> None:
    session.execute(
        update(Document)
        .where(Document.workspace_id == document.workspace_id, Document.id == document.id)
        .values(
            retired_at=func.now(),
            ended_on=func.greatest(
                Document.written_on, func.coalesce(replaced_on, func.current_date())
            ),
        )
    )
