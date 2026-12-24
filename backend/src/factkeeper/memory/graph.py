"""Things and the facts that connect them, for a picture that can go back in time."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

# A picture with more lines than this shows nothing any more, and takes long to draw.
MOST_FACTS = 1500


@dataclass(frozen=True)
class Thing:
    id: int
    name: str
    kind: str


@dataclass(frozen=True)
class Link:
    handle: str
    statement: str
    subject: int
    object: int | None  # nothing when the fact ends in a value, such as "90 days"
    value: str | None
    predicate: str
    approved: bool
    # The days on which the fact counts, as pairs of first day and day after the last. The end is
    # empty while it still does.
    days: list[tuple[date, date | None]]


@dataclass(frozen=True)
class Graph:
    things: list[Thing]
    links: list[Link]
    left_out: int


# On which days did a recall find each fact? This has to say the same as visible.FACTS for every
# single day, and a test compares the two. A document counted from the day it was written until the
# next version of it.
_LINKS = text("""
SELECT f.id, f.statement, f.subject_id, f.object_id, f.object_text, f.predicate,
    f.decided_by_member_id IS NOT NULL AS approved, days.counted
FROM facts f CROSS JOIN LATERAL (
    SELECT datemultirange(daterange(coalesce(f.valid_from, f.stated_on), f.valid_to))
        * CASE WHEN f.decided_by_member_id IS NOT NULL THEN datemultirange(daterange(NULL, NULL))
        ELSE (
            SELECT range_agg(daterange(coalesce(d.written_on, d.recorded_at::date), d.ended_on))
            FROM fact_quotes q
            JOIN documents d ON (d.workspace_id, d.id) = (q.workspace_id, q.document_id)
            JOIN sources s ON (s.workspace_id, s.id) = (d.workspace_id, d.source_id)
            WHERE (q.workspace_id, q.fact_id) = (f.workspace_id, f.id)
                AND NOT q.by_agent AND s.origin = 'owner'
                AND coalesce(d.ended_on > coalesce(d.written_on, d.recorded_at::date), true)
        ) END AS counted
) AS days
WHERE f.workspace_id = :workspace AND f.status IN ('active', 'superseded')
    AND (CAST(:source AS bigint) IS NULL OR f.source_id = :source OR f.source_id IS NULL)
    AND NOT isempty(days.counted)
ORDER BY f.decided_by_member_id IS NULL, f.id DESC
""")


def graph(session: Session, workspace: int, source: int | None) -> Graph:
    rows = session.execute(_LINKS, {"workspace": workspace, "source": source}).all()
    links = [_link(row) for row in rows[:MOST_FACTS]]
    ends = {end for link in links for end in (link.subject, link.object) if end}
    things = session.execute(
        text(
            "SELECT id, name, kind FROM entities"
            " WHERE workspace_id = :workspace AND id = ANY(:ends) ORDER BY id"
        ),
        {"workspace": workspace, "ends": sorted(ends)},
    )
    return Graph([Thing(*row) for row in things], links, max(0, len(rows) - MOST_FACTS))


def _link(row: Row[tuple[object, ...]]) -> Link:
    days: Sequence[tuple[date, date | None]] = [(one.lower, one.upper) for one in row.counted]
    return Link(
        f"F{row.id}",
        row.statement,
        row.subject_id,
        row.object_id,
        row.object_text,
        row.predicate,
        row.approved,
        list(days),
    )
