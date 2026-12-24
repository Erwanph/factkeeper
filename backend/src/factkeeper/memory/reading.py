"""Open a citation, and list what the memory holds."""

import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, Passage, Source
from factkeeper.embedding import Embedder
from factkeeper.errors import NotFound, Refused

_HANDLE = re.compile(r"\[?([PF])(\d{1,18})\]?", re.IGNORECASE)


@dataclass(frozen=True)
class Opened:
    text: str
    tokens: int
    handle: str
    scope: str
    path: str
    first_line: int
    last_line: int
    written_on: date | None
    current: bool


@dataclass(frozen=True)
class Scope:
    name: str
    kind: str
    uri: str
    origin: str
    documents: int
    passages: int
    synced_at: datetime | None


def parse_handle(handle: str) -> tuple[str, int]:
    match = _HANDLE.fullmatch(handle.strip())
    if match is None:
        raise Refused(f"{handle!r} is not a citation.", "Use one from a recall, such as P123.")
    return match[1].upper(), int(match[2])


def open_passage(
    session: Session, embedder: Embedder, workspace_id: int, passage_id: int, budget: int
) -> Opened:
    """The passage with as much of the text around it as the budget allows."""
    row = session.execute(
        select(Passage, Document, Source.name)
        .join(Document, Passage.document_id == Document.id)
        .join(Source, Document.source_id == Source.id)
        .where(
            Passage.workspace_id == workspace_id,
            Document.workspace_id == workspace_id,
            Source.workspace_id == workspace_id,
            Passage.id == passage_id,
        )
    ).one_or_none()
    if row is None:
        raise NotFound(f"There is no passage P{passage_id}.", "Recall again to get a current one.")
    wanted, document, scope = row
    around = session.execute(
        select(Passage.position, Passage.start_char, Passage.end_char)
        .where(Passage.workspace_id == workspace_id, Passage.document_id == document.id)
        .order_by(Passage.position)
    ).all()

    def lines(first: int, last: int) -> tuple[int, int]:
        start, end = around[first].start_char, around[last].end_char
        return document.body.count("\n", 0, start) + 1, document.body.count("\n", 0, end) + 1

    def write(first: int, last: int) -> str:
        from_line, to_line = lines(first, last)
        day = f" ({document.written_on})" if document.written_on else ""
        old = "" if document.retired_at is None else "\nThis is an older version of the document."
        body = document.body[around[first].start_char : around[last].end_char]
        return f"{scope}: {document.path}:{from_line}-{to_line}{day}{old}\n{body}"

    # Grow in both directions, one passage at a time, until neither side fits any more.
    first = last = wanted.position
    growing = True
    while growing:
        growing = False
        for step in ((0, 1), (-1, 0)):
            left, right = first + step[0], last + step[1]
            inside = left >= 0 and right < len(around)
            if inside and embedder.count(write(left, right)) <= budget:
                first, last, growing = left, right, True
    text = write(first, last)
    return Opened(
        text=text,
        tokens=embedder.count(text),
        handle=f"P{passage_id}",
        scope=scope,
        path=document.path,
        first_line=lines(first, last)[0],
        last_line=lines(first, last)[1],
        written_on=document.written_on,
        current=document.retired_at is None,
    )


def scopes(session: Session, workspace_id: int) -> list[Scope]:
    rows = session.execute(
        select(Source, func.count(Document.id.distinct()), func.count(Passage.id))
        .outerjoin(
            Document,
            (Document.workspace_id == Source.workspace_id)
            & (Document.source_id == Source.id)
            & Document.retired_at.is_(None),
        )
        .outerjoin(
            Passage,
            (Passage.workspace_id == Document.workspace_id) & (Passage.document_id == Document.id),
        )
        .where(Source.workspace_id == workspace_id)
        .group_by(Source.workspace_id, Source.id)
        .order_by(Source.name)
    )
    return [
        Scope(s.name, s.kind, s.uri, s.origin, documents, passages, s.synced_at)
        for s, documents, passages in rows
    ]
