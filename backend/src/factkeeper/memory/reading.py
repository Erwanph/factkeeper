"""Open a citation, follow a thing through time, and list what the memory holds."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, Entity, EntityAlias, Fact, Passage, Source
from factkeeper.embedding import Embedder
from factkeeper.errors import NotFound, Refused
from factkeeper.memory.recall import also, in_brackets, line_of, replaced_since
from factkeeper.memory.views import FactView, views
from factkeeper.memory.visible import STORY, Where, today
from factkeeper.text.names import key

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
class OpenedFact:
    text: str
    tokens: int
    handle: str
    fact: FactView


@dataclass(frozen=True)
class History:
    text: str
    tokens: int
    about: list[str]
    facts: list[FactView]
    left_out: int


@dataclass(frozen=True)
class Scope:
    name: str
    kind: str
    uri: str
    origin: str
    documents: int
    passages: int
    synced_at: datetime | None
    signature: int | None  # where its owner said that they wrote it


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
        select(Passage, Document, Source.name, Source.origin)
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
    wanted, document, scope, origin = row
    around = session.execute(
        select(Passage.id, Passage.start_char, Passage.end_char)
        .where(Passage.workspace_id == workspace_id, Passage.document_id == document.id)
        .order_by(Passage.position)
    ).all()
    since = replaced_since(session, Where(workspace_id), [one.id for one in around])

    def lines(first: int, last: int) -> tuple[int, int]:
        start, end = around[first].start_char, around[last].end_char
        return document.body.count("\n", 0, start) + 1, document.body.count("\n", 0, end) + 1

    def write(first: int, last: int) -> str:
        from_line, to_line = lines(first, last)
        about = in_brackets(document.written_on, origin)
        old = "" if document.retired_at is None else "\nThis is an older version of the document."
        body = document.body[around[first].start_char : around[last].end_char]
        now = {new.handle: new for one in around[first : last + 1] for new in since.get(one.id, ())}
        notes = also("now", now.values())
        return f"{scope}: {document.path}:{from_line}-{to_line}{about}{old}\n{body}{notes}"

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


def open_fact(
    session: Session, embedder: Embedder, workspace_id: int, fact_id: int, budget: int
) -> OpenedFact:
    """A fact with the words it was read from, and how it became trusted."""
    found = views(session, workspace_id, [fact_id], with_quotes=True)
    if not found:
        raise NotFound(f"There is no fact F{fact_id}.", "Recall again to get a current one.")
    fact = found[0]
    blocks = [f"{line_of(fact)}\n{_trust_in_words(fact)}"]
    for quote in fact.quotes:
        about = in_brackets(quote.written_on, quote.origin)
        old = "" if quote.current else ", an older version"
        lines = f"{quote.first_line}-{quote.last_line}"
        block = f"{quote.scope}: {quote.path}:{lines}{about}{old}\n{quote.text}"
        if embedder.count("\n\n".join([*blocks, block])) <= budget:
            blocks.append(block)
    text = "\n\n".join(blocks)
    return OpenedFact(text, embedder.count(text), fact.handle, fact)


def _trust_in_words(fact: FactView) -> str:
    who, day = fact.decided_by, fact.decided_at.date() if fact.decided_at else None
    if fact.trust == "waiting":
        return "Proposed. Nobody has approved it yet, so do not rely on it."
    if fact.trust == "rejected":
        return f"Rejected on {day} ({who}). Do not rely on it."
    replaced = f" Replaced by {fact.replaced_by.handle}." if fact.replaced_by else ""
    if fact.trust == "approved":
        return f"Approved by {who} on {day}.{replaced}"
    if fact.trust == "gone":
        return "The owner's documents do not say this any more. Do not rely on it."
    return f"A model read it in the owner's documents. Nobody has reviewed it.{replaced}"


def history(
    session: Session, embedder: Embedder, workspace_id: int, about: str, budget: int
) -> History:
    """What counts about one thing, and what each of these facts has replaced, the oldest first."""
    named = _things(session, workspace_id, about)
    ids = session.scalars(
        select(Fact.id)
        .where(
            Fact.workspace_id == workspace_id,
            today(STORY),
            or_(Fact.subject_id.in_(named), Fact.object_id.in_(named)),
        )
        .order_by(func.coalesce(Fact.valid_from, Fact.stated_on).desc(), Fact.id.desc())
    ).all()
    facts = views(session, workspace_id, ids)
    title = ", ".join(named.values())

    def write(shown: Sequence[FactView]) -> str:
        older = len(facts) - len(shown)
        more = f" {older} older ones are left out." if older else ""
        lines = [_with_successor(fact) for fact in reversed(shown)]
        if not facts:
            return f"No fact about {title} counts at the moment."
        return "\n".join([f"{title}, the oldest fact first.{more}", *lines])

    # The newest ones matter most when the budget is too small for all of them.
    shown = 0
    while shown < len(facts) and embedder.count(write(facts[: shown + 1])) <= budget:
        shown += 1
    text = write(facts[:shown])
    left_out = len(facts) - shown
    return History(text, embedder.count(text), list(named.values()), facts[:shown][::-1], left_out)


def trusted_facts(session: Session, workspace_id: int, source_id: int | None) -> list[FactView]:
    """All facts that count and what they have replaced, with the words behind them."""
    query = select(Fact.id).where(Fact.workspace_id == workspace_id, today(STORY))
    if source_id is not None:
        query = query.where(Fact.source_id == source_id)
    return views(session, workspace_id, session.scalars(query.order_by(Fact.id)).all(), True)


def _with_successor(fact: FactView) -> str:
    then = f", replaced by {fact.replaced_by.handle}" if fact.replaced_by else ""
    trust = "" if fact.trust == "approved" else ", not reviewed"
    return f"[{fact.handle}] {fact.statement} ({fact.when}{then}{trust})"


def _things(session: Session, workspace_id: int, about: str) -> dict[int, str]:
    """What a name means, or what a cited fact is about."""
    in_workspace = Entity.workspace_id == workspace_id
    if _HANDLE.fullmatch(about.strip()):
        kind, number = parse_handle(about)
        if kind != "F":
            raise Refused(f"{about} is a passage.", "Give a name, or a fact such as F12.")
        same = select(Fact.subject_id).where(Fact.workspace_id == workspace_id, Fact.id == number)
        rows = session.execute(
            select(Entity.id, Entity.name).where(in_workspace, Entity.id.in_(same))
        )
        if found := {entity: name for entity, name in rows}:
            return found
        raise NotFound(f"There is no fact F{number}.", "Recall again to get a current one.")
    names = select(EntityAlias.entity_id).where(EntityAlias.workspace_id == workspace_id)
    wanted = key(about)
    rows = session.execute(
        select(Entity.id, Entity.name).where(
            in_workspace, Entity.id.in_(names.where(EntityAlias.key == wanted))
        )
    )
    if found := {entity: name for entity, name in rows}:
        return found
    near = session.scalars(
        select(Entity.name)
        .where(
            in_workspace,
            Entity.id.in_(names.where(EntityAlias.key.contains(wanted, autoescape=True))),
        )
        .order_by(func.length(Entity.name), Entity.id)
        .limit(5)
    ).all()
    hint = f"Did you mean one of these: {', '.join(near)}?" if wanted and near else "Try recall."
    raise NotFound(f"No fact is about {about!r}.", hint)


def scopes(session: Session, workspace_id: int) -> list[Scope]:
    """Without the words of agents, because no question ever finds those."""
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
        .where(Source.workspace_id == workspace_id, Source.origin != "agent")
        .group_by(Source.workspace_id, Source.id)
        .order_by(Source.name)
    )
    return [
        Scope(s.name, s.kind, s.uri, s.origin, documents, passages, s.synced_at, s.signature_id)
        for s, documents, passages in rows
    ]
