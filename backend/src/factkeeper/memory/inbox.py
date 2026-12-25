"""What waits for a person, with everything they need to decide it."""

from dataclasses import dataclass
from typing import Literal, get_args

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, aliased

from factkeeper.db.models import Fact, FactPair, Source
from factkeeper.memory.reading import parse_handle
from factkeeper.memory.views import FactView, views
from factkeeper.memory.visible import WAITING, stands, today

# In the order in which they matter: what an agent wants the memory to believe, what cannot all be
# true, and what a model read in a folder that nobody has called their own.
Kind = Literal["agent", "contradiction", "imported"]
KINDS: tuple[Kind, ...] = get_args(Kind)


@dataclass(frozen=True)
class InboxItem:
    kind: Kind
    fact: FactView
    # What it would replace, contradicts or sounds like, with the words those rest on.
    against: list[FactView]


@dataclass(frozen=True)
class Folder:
    """An imported scope with facts that wait. One decision about the folder settles all of them."""

    scope: str
    uri: str
    waiting: int


@dataclass(frozen=True)
class Inbox:
    items: list[InboxItem]
    waiting: dict[Kind, int]
    folders: list[Folder]


def inbox(session: Session, workspace: int, most: int, fact: str | None = None) -> Inbox:
    """Everything that waits, or only one fact, whether it waits or not."""
    items = list[InboxItem]()
    if fact is not None:
        _, number = parse_handle(fact)
        items = _items(session, workspace, "agent", views(session, workspace, [number], True))
    else:
        for kind in KINDS:
            query = _of_kind(workspace, kind).order_by(Fact.id).limit(most - len(items))
            ids = session.scalars(query).all()
            items += _items(session, workspace, kind, views(session, workspace, ids, True))
    return Inbox(items, waiting(session, workspace), _folders(session, workspace))


def waiting(session: Session, workspace: int) -> dict[Kind, int]:
    counts = {kind: _of_kind(workspace, kind).subquery() for kind in KINDS}
    return {
        kind: session.scalar(select(func.count()).select_from(facts)) or 0
        for kind, facts in counts.items()
    }


def _of_kind(workspace: int, kind: Kind) -> Select[int]:
    query = select(Fact.id).where(Fact.workspace_id == workspace)
    if kind != "contradiction":
        return query.where(today(WAITING), Fact.origin == kind)
    # Two facts that count and cannot both be true. The one that was found later stands for both.
    older = aliased(Fact, name="older")
    clash = (
        select(FactPair.newer_id)
        .join(
            older, (older.workspace_id == FactPair.workspace_id) & (older.id == FactPair.older_id)
        )
        .where(
            FactPair.workspace_id == workspace,
            FactPair.verdict == "contradiction",
            older.status == "active",
            today(stands("older")),
        )
    )
    return query.where(Fact.status == "active", today(stands("facts")), Fact.id.in_(clash))


def _items(session: Session, workspace: int, kind: Kind, facts: list[FactView]) -> list[InboxItem]:
    named = {
        fact.handle: [
            one.handle
            for one in (
                *([fact.would_replace] if fact.would_replace else []),
                *fact.disagrees_with,
                *fact.similar,
            )
        ]
        for fact in facts
    }
    wanted = {handle for handles in named.values() for handle in handles}
    ids = [parse_handle(handle)[1] for handle in wanted]
    others = {fact.handle: fact for fact in views(session, workspace, ids, True)}
    return [
        InboxItem(kind, fact, [others[one] for one in dict.fromkeys(named[fact.handle])])
        for fact in facts
    ]


def _folders(session: Session, workspace: int) -> list[Folder]:
    rows = session.execute(
        select(Source.name, Source.uri, func.count(Fact.id))
        .join(Fact, (Fact.workspace_id == Source.workspace_id) & (Fact.source_id == Source.id))
        .where(
            Source.workspace_id == workspace,
            Source.origin == "imported",
            today(WAITING),
            Fact.origin == "imported",
        )
        .group_by(Source.workspace_id, Source.id)
        .order_by(Source.name)
    )
    return [Folder(*row) for row in rows]
