"""Facts the way people and agents read them: with dates, trust, sources and what they replaced."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session, aliased

from factkeeper.db.models import (
    ApiToken,
    Document,
    Entity,
    Fact,
    FactPair,
    FactQuote,
    Member,
    Passage,
    Source,
)
from factkeeper.memory.visible import stands, today

# "gone" is a fact that nobody has reviewed and that the owner's documents do not state any more.
Trust = Literal["approved", "unreviewed", "gone", "waiting", "rejected"]


@dataclass(frozen=True)
class QuoteView:
    scope: str
    path: str
    first_line: int
    last_line: int
    text: str
    written_on: date | None
    current: bool  # false when the document has changed since
    origin: str  # "agent" when these are only the words of an agent, and in no document
    passage: str | None  # a citation that shows the text around it


@dataclass(frozen=True)
class Mention:
    """Another fact, in one line."""

    handle: str
    statement: str
    when: str


@dataclass(frozen=True)
class FactView:
    handle: str
    statement: str
    subject: str
    predicate: str
    object: str
    subject_id: int
    object_id: int | None
    scope: str | None
    status: str
    trust: Trust
    origin: str  # who said it first: the owner, an imported text or an agent
    proposed_by: str | None  # the name of the agent's token, which an owner has signed
    proposed_with: str | None  # what its program calls itself, which proves nothing
    recorded_at: datetime
    decided_by: str | None  # a person, or the name of a rule
    decided_at: datetime | None
    signature: int | None  # what the person signed for it
    when: str
    valid_from: date | None
    valid_to: date | None
    stated_on: date
    replaced_by: Mention | None
    replaced: list[Mention]
    disagrees_with: list[Mention]
    similar: list[Mention]  # nobody has compared these with it yet
    would_replace: Mention | None
    quotes: list[QuoteView]


def period(fact: Fact) -> str:
    """When it was true. Without a date in the text, the day of the text is all there is to say."""
    if fact.valid_from and fact.valid_to:
        return f"{short(fact.valid_from)} to {short(fact.valid_to)}"
    if fact.valid_from:
        return f"since {short(fact.valid_from)}"
    if fact.valid_to:
        return f"until {short(fact.valid_to)}"
    return f"as of {fact.stated_on}"


def short(day: date) -> str:
    """The first of a month may only mean the month, and the first of January only the year.

    A text that says "in March" is stored as the first of March. Leaving the day out is true in both
    cases.
    """
    if day.day > 1:
        return day.isoformat()
    return f"{day:%Y-%m}" if day.month > 1 else f"{day:%Y}"


def mention(fact: Fact) -> Mention:
    return Mention(f"F{fact.id}", fact.statement, period(fact))


def views(
    session: Session, workspace: int, ids: Collection[int], with_quotes: bool = False
) -> list[FactView]:
    """In the order of the IDs. One that does not exist is left out."""
    subject, thing, successor, target = (
        aliased(Entity), aliased(Entity), aliased(Fact), aliased(Fact),
    )  # fmt: skip
    known = Source.name, Member.display_name, ApiToken.name
    rows = session.execute(
        select(Fact, subject.name, thing.name, *known, successor, target)
        .join(subject, _same(subject, Fact.subject_id))
        .outerjoin(thing, _same(thing, Fact.object_id))
        .outerjoin(Source, _same(Source, Fact.source_id))
        .outerjoin(Member, _same(Member, Fact.decided_by_member_id))
        .outerjoin(ApiToken, _same(ApiToken, Fact.proposed_by_token_id))
        .outerjoin(successor, _same(successor, Fact.superseded_by_id))
        .outerjoin(target, _same(target, Fact.replaces_id))
        .where(Fact.workspace_id == workspace, Fact.id.in_(ids))
    ).all()
    replaced = _by_fact(_replaced(session, workspace, ids))
    clashes = _by_fact(_paired(session, workspace, ids, "contradiction"))
    similar = _by_fact(_paired(session, workspace, ids, None))
    quotes = _quotes(session, workspace, ids) if with_quotes else {}
    gone = set(
        session.scalars(
            select(Fact.id).where(
                Fact.workspace_id == workspace,
                Fact.id.in_(ids),
                Fact.status == "active",
                today(f"NOT {stands('facts')}"),
            )
        )
    )
    found = {
        fact.id: FactView(
            handle=f"F{fact.id}",
            statement=fact.statement,
            subject=subject_name,
            predicate=fact.predicate,
            object=object_name or fact.object_text or "",
            subject_id=fact.subject_id,
            object_id=fact.object_id,
            scope=scope,
            status=fact.status,
            trust="gone" if fact.id in gone else trust_of(fact),
            origin=fact.origin,
            proposed_by=token,
            proposed_with=fact.proposed_with,
            recorded_at=fact.recorded_at,
            decided_by=member or fact.decided_by_rule,
            decided_at=fact.decided_at,
            signature=fact.signature_id,
            when=period(fact),
            valid_from=fact.valid_from,
            valid_to=fact.valid_to,
            stated_on=fact.stated_on,
            replaced_by=mention(next_one) if next_one else None,
            replaced=replaced.get(fact.id, []),
            disagrees_with=clashes.get(fact.id, []),
            similar=similar.get(fact.id, []),
            would_replace=mention(wanted) if wanted and fact.status == "proposed" else None,
            quotes=quotes.get(fact.id, []),
        )
        for fact, subject_name, object_name, scope, member, token, next_one, wanted in rows
    }
    return [found[one] for one in ids if one in found]


def trust_of(fact: Fact) -> Trust:
    if fact.status == "proposed":
        return "waiting"
    if fact.status == "rejected":
        return "rejected"
    return "approved" if fact.decided_by_member_id else "unreviewed"


def _same(table: Any, column: Any) -> ColumnElement[bool]:
    return and_(table.workspace_id == Fact.workspace_id, table.id == column)


def _replaced(session: Session, workspace: int, ids: Collection[int]) -> Iterable[tuple[int, Fact]]:
    rows = session.scalars(
        select(Fact)
        .where(Fact.workspace_id == workspace, Fact.superseded_by_id.in_(ids))
        .order_by(Fact.valid_to.desc())
    )
    return ((fact.superseded_by_id or 0, fact) for fact in rows)


def _paired(
    session: Session, workspace: int, ids: Collection[int], verdict: str | None
) -> Iterable[tuple[int, Fact]]:
    """Trusted facts that sound like one of these, with this result of comparing the two."""
    rows = session.execute(
        select(FactPair, Fact)
        .join(Fact, or_(Fact.id == FactPair.older_id, Fact.id == FactPair.newer_id))
        .where(
            FactPair.workspace_id == workspace,
            Fact.workspace_id == workspace,
            FactPair.verdict.is_not_distinct_from(verdict),
            Fact.status == "active",
            or_(FactPair.older_id.in_(ids), FactPair.newer_id.in_(ids)),
        )
        .order_by(Fact.id)
    )
    for pair, fact in rows:
        yield (pair.newer_id if fact.id == pair.older_id else pair.older_id), fact


def _by_fact(rows: Iterable[tuple[int, Fact]]) -> dict[int, list[Mention]]:
    found: dict[int, list[Mention]] = {}
    for fact_id, other in rows:
        found.setdefault(fact_id, []).append(mention(other))
    return found


def _quotes(session: Session, workspace: int, ids: Collection[int]) -> dict[int, list[QuoteView]]:
    around = (
        select(Passage.id)
        .where(
            Passage.workspace_id == workspace,
            Passage.document_id == FactQuote.document_id,
            Passage.start_char <= FactQuote.start_char,
            Passage.end_char > FactQuote.start_char,
        )
        .order_by(Passage.position.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = session.execute(
        select(FactQuote, Document, Source, around)
        .join(
            Document, (Document.workspace_id == workspace) & (Document.id == FactQuote.document_id)
        )
        .join(Source, (Source.workspace_id == workspace) & (Source.id == Document.source_id))
        .where(FactQuote.workspace_id == workspace, FactQuote.fact_id.in_(ids))
        .order_by(Document.retired_at.is_not(None), Document.id, FactQuote.start_char)
    )
    found: dict[int, list[QuoteView]] = {}
    for quote, document, source, passage in rows:
        words = document.body[quote.start_char : quote.end_char]
        others = found.setdefault(quote.fact_id, [])
        # The current version comes first. An older one that says the same adds nothing.
        if (source.name, document.path, words) in [(q.scope, q.path, q.text) for q in others]:
            continue
        others.append(
            QuoteView(
                scope=source.name,
                path=document.path,
                first_line=document.body.count("\n", 0, quote.start_char) + 1,
                last_line=document.body.count("\n", 0, quote.end_char) + 1,
                text=words,
                written_on=document.written_on,
                current=document.retired_at is None,
                origin=source.origin,
                passage=f"P{passage}" if passage else None,
            )
        )
    return found
