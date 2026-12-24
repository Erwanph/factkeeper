"""What a reader may see. Every query over documents or facts filters with one of these two."""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any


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

# For "facts f": what was true on that day, as far as anyone trusted has said.
#
# A fact that nobody reviewed counts exactly as long as one of the owner's documents states it. When
# the sentence goes, so does the fact, and no rule has to remember to close it. That an agent says a
# document states it does not help. A fact that a person approved does not depend on a document.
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
    AND (f.decided_by_member_id IS NOT NULL OR EXISTS (
        SELECT FROM fact_quotes q
        JOIN documents d ON (d.workspace_id, d.id) = (q.workspace_id, q.document_id)
        JOIN sources s ON (s.workspace_id, s.id) = (d.workspace_id, d.source_id)
        WHERE (q.workspace_id, q.fact_id) = (f.workspace_id, f.id)
            AND NOT q.by_agent AND s.origin = 'owner' AND {_THEN}
    ))
"""  # noqa: S608 (only constants are inserted)
