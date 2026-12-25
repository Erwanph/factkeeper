"""Which thing does a name mean?

Two names are one thing when they are written alike, or when a text says so: "Open Policy Agent
(OPA)". Everything else stays apart, because a wrong merge mixes up facts and nobody notices it,
while two entries for one thing only cost a little recall.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from factkeeper.db.models import Entity, EntityAlias, Fact
from factkeeper.text.names import key

# Agents and people do not say whether the object is a thing or a value. Up to four words that all
# begin with a capital letter are read as a name, and so is everything that has an entry already.
_LIKE_A_NAME = re.compile(r"[^\W\d_a-z]\S*(?: [^\W\d_a-z]\S*){0,3}")


@dataclass(frozen=True)
class Named:
    name: str
    kind: str


def resolve(
    session: Session, workspace: int, things: Iterable[Named], explained: Mapping[str, str]
) -> dict[str, int]:
    """The ID for each name, new ones included. explained maps short names to their long ones."""
    long_names = {key(short): long for short, long in explained.items()}
    first: dict[str, Named] = {}
    for thing in things:
        first.setdefault(thing.name, thing)
    return {
        name: _entity_for(session, workspace, thing, long_names.get(key(name)))
        for name, thing in first.items()
    }


def _entity_for(session: Session, workspace: int, thing: Named, long: str | None) -> int:
    known = [entity for entity, _ in _called(session, workspace, key(long or thing.name))]
    if long:
        # Somebody may have used the short name before anybody explained it. If it already stands
        # for something else, that is another thing with the same abbreviation.
        unexplained = [
            entity
            for entity, has_no_other_name in _called(session, workspace, key(thing.name))
            if has_no_other_name and entity not in known
        ]
        for entity in unexplained if known else unexplained[1:]:
            merge(session, workspace, (known or unexplained)[0], entity)
        known = known or unexplained[:1]
    if known:
        entity = known[0]
    else:
        row = Entity(workspace_id=workspace, kind=thing.kind, name=long or thing.name)
        session.add(row)
        session.flush()
        entity = row.id
    session.execute(
        insert(EntityAlias)
        .values(
            [
                {"workspace_id": workspace, "entity_id": entity, "alias": name, "key": key(name)}
                for name in {thing.name, long or thing.name}
            ]
        )
        .on_conflict_do_nothing()
    )
    return entity


def _called(session: Session, workspace: int, name: str) -> list[tuple[int, bool]]:
    """Everything with this name, the oldest first, and whether it has no other name."""
    every = aliased(EntityAlias)
    rows = session.execute(
        select(EntityAlias.entity_id, func.bool_and(every.key == name))
        .join(
            every,
            (every.workspace_id == EntityAlias.workspace_id)
            & (every.entity_id == EntityAlias.entity_id),
        )
        .where(EntityAlias.workspace_id == workspace, EntityAlias.key == name)
        .group_by(EntityAlias.entity_id)
        .order_by(EntityAlias.entity_id)
    )
    return [(entity, only) for entity, only in rows]


def is_name(session: Session, workspace: int, words: str) -> bool:
    return bool(_LIKE_A_NAME.fullmatch(words) or _called(session, workspace, key(words)))


def merge(session: Session, workspace: int, keep: int, gone: int) -> None:
    """Two entries turned out to be one thing. The facts and names of the second go to the first."""
    for column in (Fact.subject_id, Fact.object_id):
        session.execute(
            update(Fact)
            .where(Fact.workspace_id == workspace, column == gone)
            .values({column: keep})
        )
    names = select(
        EntityAlias.workspace_id, literal(keep), EntityAlias.alias, EntityAlias.key
    ).where(EntityAlias.workspace_id == workspace, EntityAlias.entity_id == gone)
    session.execute(
        insert(EntityAlias)
        .from_select(["workspace_id", "entity_id", "alias", "key"], names)
        .on_conflict_do_nothing()
    )
    session.execute(delete(Entity).where(Entity.workspace_id == workspace, Entity.id == gone))


def most_used(session: Session, workspace: int, source: int, most: int) -> list[str]:
    """The names of the things that facts mention most, beginning with those of one source."""
    ends = (
        select(Fact.subject_id.label("entity"), Fact.source_id)
        .where(Fact.workspace_id == workspace)
        .union_all(
            select(Fact.object_id, Fact.source_id).where(
                Fact.workspace_id == workspace, Fact.object_id.is_not(None)
            )
        )
        .subquery()
    )
    in_this_source = func.count().filter(ends.c.source_id == source)
    return list(
        session.scalars(
            select(Entity.name)
            .join(ends, ends.c.entity == Entity.id)
            .where(Entity.workspace_id == workspace)
            .group_by(Entity.workspace_id, Entity.id)
            .order_by(in_this_source.desc(), func.count().desc(), Entity.id)
            .limit(most)
        )
    )
