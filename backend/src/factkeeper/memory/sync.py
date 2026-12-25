"""Take in documents.

The client lists what it has, and is told what to send. Each document is then stored in its own
transaction, so an interrupted sync is simply repeated and carries on where it stopped.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

import numpy as np
from sqlalchemy import ColumnElement, func, or_, select, text, update
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, FactQuote, Passage, Source
from factkeeper.embedding import Embedder
from factkeeper.errors import Conflict, NotFound, Refused
from factkeeper.memory.facts import Quote, add_quote, follow_documents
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
    follow_documents(session, workspace_id, [current[path].id for path in retired])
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
    source = _not_the_agents(find_source(session, workspace_id, source_name))
    digest = func.sha256(func.convert_to(body, "UTF8"))
    cut = passages.split(body)
    before = _version_before(session, source, path, digest)
    known = _known_passages(session, before) if before else {}
    # A document under a new path gets new vectors, because the path is part of what is embedded.
    same_path = before is not None and before.path == path
    texts = [(p.heading, body[p.start : p.end]) for p in cut]
    missing = [key for key in dict.fromkeys(texts) if not (same_path and key in known)]
    embedded = embedder.encode([f"{path}\n{heading or ''}\n{part}" for heading, part in missing])
    vectors = {key: one.vector for key, one in known.items()} | {
        key: to_sql(vector) for key, vector in zip(missing, embedded, strict=True)
    }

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
                    "vector": vectors[passage.heading, part],
                    "read_at": known[passage.heading, part].read_at
                    if (passage.heading, part) in known
                    else None,
                }
                for position, (passage, (_, part)) in enumerate(zip(cut, texts, strict=True))
            ],
        )
    if before is not None:
        _carry_quotes_over(session, before, document)
        follow_documents(session, workspace_id, [before.id])
    return Stored(path, len(cut), len(missing))


# The labels A to D are explained in memory/search.py.
_INSERT_PASSAGE = text("""
INSERT INTO passages (
    workspace_id, document_id, position, heading, body, start_char, end_char, tokens, search,
    embedding, read_at
) VALUES (
    :workspace, :document, :position, :heading, :body, :start, :end, :tokens,
    setweight(to_tsvector('english', :body_words), 'A')
    || setweight(to_tsvector('indonesian', :body_words), 'B')
    || setweight(to_tsvector('english', :head_words), 'C')
    || setweight(to_tsvector('indonesian', :head_words), 'D'),
    CAST(:vector AS vector), :read_at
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
        return _not_the_agents(same_uri)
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


def _not_the_agents(source: Source) -> Source:
    if source.origin == "agent":
        raise Refused(f"{source.name} holds the words of agents. No folder can be stored there.")
    return source


def _version_before(
    session: Session, source: Source, path: str, digest: ColumnElement[bytes]
) -> Document | None:
    """The latest version of this file, or the same text under the path it had before."""
    return session.scalar(
        select(Document)
        .where(
            Document.workspace_id == source.workspace_id,
            Document.source_id == source.id,
            or_(Document.path == path, Document.sha256 == digest),
        )
        .order_by((Document.path == path).desc(), Document.id.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class _Known:
    vector: str
    read_at: datetime | None


def _known_passages(session: Session, document: Document) -> dict[tuple[str | None, str], _Known]:
    """Most edits leave most passages alone. Those need no new vector, and no model reads them."""
    rows = session.execute(
        select(Passage.heading, Passage.body, Passage.embedding, Passage.read_at).where(
            Passage.workspace_id == document.workspace_id, Passage.document_id == document.id
        )
    )
    return {
        (heading, body): _Known(to_sql(np.asarray(vector)), read_at)
        for heading, body, vector, read_at in rows
    }


def _carry_quotes_over(session: Session, before: Document, now: Document) -> None:
    """A fact stays as long as its words are still in the document, wherever they moved to."""
    quotes = session.scalars(
        select(FactQuote).where(
            FactQuote.workspace_id == before.workspace_id, FactQuote.document_id == before.id
        )
    ).all()
    for quote in quotes:
        words_of_it = before.body[quote.start_char : quote.end_char]
        start = now.body.find(words_of_it)
        if start >= 0:
            place = Quote(now.id, start, start + len(words_of_it))
            add_quote(session, now.workspace_id, quote.fact_id, place, quote.by_agent)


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
