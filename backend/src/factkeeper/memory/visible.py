"""What a reader may see. Every query over documents or facts filters with a condition from here."""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from sqlalchemy import TextClause, text


@dataclass(frozen=True)
class Where:
    """One workspace, perhaps one scope in it, and perhaps a day in the past."""

    workspace: int
    source: int | None = None
    as_of: date | None = None

    @property
    def values(self) -> dict[str, Any]:
        return asdict(self)


_THEN = """
    CASE WHEN CAST(:as_of AS date) IS NULL THEN d.retired_at IS NULL
    ELSE coalesce(d.written_on, d.recorded_at::date) <= :as_of
        AND (d.ended_on IS NULL OR d.ended_on > :as_of) END
"""

# For "documents d": the version of each document that was current on that day.
DOCUMENTS = f"""
    d.workspace_id = :workspace
    AND (CAST(:source AS bigint) IS NULL OR d.source_id = :source)
    AND {_THEN}
"""

# People and agents name days of their own time zone, and the service does not know which one that
# is. So a day counts as begun once it has begun anywhere. Otherwise a fact that somebody in Jakarta
# approves at one in the morning, true "since today", would only count from seven.
_TODAY = "(now() AT TIME ZONE 'UTC' + interval '14 hours')::date"
_DAY = f"coalesce(CAST(:as_of AS date), {_TODAY})"


def stands(f: str) -> str:
    """For the table or alias f of facts: does anybody answer for it on that day?

    A person does, once they have approved it. If nobody has, one of the owner's documents has to
    state it. When that sentence goes, so does the fact, and no rule has to remember to close it.
    That an agent says a document states it does not help.
    """
    return f"""({f}.decided_by_member_id IS NOT NULL OR EXISTS (
        SELECT FROM fact_quotes q
        JOIN documents d ON (d.workspace_id, d.id) = (q.workspace_id, q.document_id)
        JOIN sources s ON (s.workspace_id, s.id) = (d.workspace_id, d.source_id)
        WHERE (q.workspace_id, q.fact_id) = ({f}.workspace_id, {f}.id)
            AND NOT q.by_agent AND s.origin = 'owner' AND {_THEN}
    ))"""


# For "facts f": what was true on that day, as far as anyone trusted has said.
FACTS = f"""
    f.workspace_id = :workspace
    AND (CAST(:source AS bigint) IS NULL OR f.source_id = :source OR f.source_id IS NULL)
    AND (f.status = 'active' OR f.status = 'superseded' AND (
        CAST(:as_of AS date) IS NOT NULL
        OR EXISTS (  -- what takes its place is agreed on, but has not begun yet
            SELECT FROM facts n WHERE (n.workspace_id, n.id) = (f.workspace_id, f.superseded_by_id)
                AND coalesce(n.valid_from, n.stated_on) > {_TODAY}
        )
    ))
    AND coalesce(f.valid_from, f.stated_on) <= {_DAY}
    AND (f.valid_to IS NULL OR f.valid_to > {_DAY})
    AND {stands("f")}
"""

# For the table facts: everything that counts, planned changes too, and what came before it.
STORY = f"(facts.status = 'superseded' OR facts.status = 'active' AND {stands('facts')})"

# For the table facts: what a person still has to decide. What a model read in an imported document
# is off the list as soon as no document says it any more. What an agent said stays.
WAITING = """
    facts.status = 'proposed' AND (facts.origin <> 'imported' OR EXISTS (
        SELECT FROM fact_quotes q
        JOIN documents d ON (d.workspace_id, d.id) = (q.workspace_id, q.document_id)
        WHERE (q.workspace_id, q.fact_id) = (facts.workspace_id, facts.id)
            AND d.retired_at IS NULL
    ))
"""


def today(condition: str) -> TextClause:
    """One of these conditions as part of another query, for what is so now."""
    return text(condition).bindparams(as_of=None) if ":as_of" in condition else text(condition)
