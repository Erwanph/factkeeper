"""Who asked the memory what, who changed it, and what the language model cost."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

Kind = Literal["recall", "change", "model"]
DAYS = 30


@dataclass(frozen=True)
class Event:
    at: datetime
    kind: Kind
    who: str
    action: str
    subject: str
    tokens: int | None  # what a recall gave back, or what a model read and wrote
    detail: dict[str, Any]


@dataclass(frozen=True)
class Reader:
    """A program that asks the memory, as it names itself."""

    who: str
    interface: str
    recalls: int
    tokens: int  # what the answers added to its context
    empty: int  # how often nothing was found
    last: datetime


@dataclass(frozen=True)
class Day:
    day: date
    recalls: int
    tokens: int


@dataclass(frozen=True)
class Models:
    calls: int
    input_tokens: int
    output_tokens: int
    billed_usd: Decimal
    list_price_usd: Decimal


@dataclass(frozen=True)
class Activity:
    events: list[Event]
    readers: list[Reader]
    days: list[Day]
    models: Models


# The name that a program gives itself is not proof of anything. The name of its token is.
_WHO = "concat_ws(', ', coalesce(r.client, r.interface), 'token ' || t.name)"

_EVENTS = text(f"""
WITH happened AS (
    SELECT r.created_at AS at, 'recall' AS kind, {_WHO} AS who, 'recall' AS action,
        r.query AS subject, r.returned_tokens AS tokens,
        jsonb_strip_nulls(jsonb_build_object('scope', r.scope, 'as_of', r.as_of,
            'found', r.item_count, 'ms', r.latency_ms)) AS detail
    FROM recalls r LEFT JOIN api_tokens t ON (t.workspace_id, t.id) = (r.workspace_id, r.token_id)
    WHERE r.workspace_id = :workspace
    UNION ALL
    SELECT happened_at, 'change', actor, action, subject, NULL, detail
    FROM audit_events WHERE workspace_id = :workspace
    UNION ALL
    SELECT created_at, 'model', model, role, run_id, input_tokens + output_tokens,
        jsonb_build_object('outcome', outcome, 'list_price_usd', list_price_usd, 'ms', latency_ms)
    FROM model_calls WHERE workspace_id = :workspace
)
SELECT * FROM happened
WHERE (CAST(:kind AS text) IS NULL OR kind = :kind)
    AND (CAST(:before AS timestamptz) IS NULL OR at < :before)
ORDER BY at DESC LIMIT :most
""")  # noqa: S608

_READERS = text(f"""
SELECT {_WHO} AS who, r.interface, count(*) AS recalls, sum(r.returned_tokens)::bigint AS tokens,
    count(*) FILTER (WHERE r.item_count = 0) AS empty, max(r.created_at) AS last
FROM recalls r LEFT JOIN api_tokens t ON (t.workspace_id, t.id) = (r.workspace_id, r.token_id)
WHERE r.workspace_id = :workspace AND r.created_at > now() - make_interval(days => {DAYS})
GROUP BY 1, 2 ORDER BY last DESC
""")  # noqa: S608

# Days on which nobody asked are part of the picture.
_DAYS = text(f"""
SELECT day::date, count(r.id), coalesce(sum(r.returned_tokens), 0)::bigint
FROM generate_series(current_date - {DAYS - 1}, current_date, interval '1 day') AS day
LEFT JOIN recalls r ON r.workspace_id = :workspace AND r.created_at::date = day::date
GROUP BY 1 ORDER BY 1
""")  # noqa: S608

_MODELS = text(f"""
SELECT count(*), coalesce(sum(input_tokens), 0)::bigint, coalesce(sum(output_tokens), 0)::bigint,
    coalesce(sum(billed_usd), 0), coalesce(sum(list_price_usd), 0)
FROM model_calls
WHERE workspace_id = :workspace AND created_at > now() - make_interval(days => {DAYS})
""")  # noqa: S608


def activity(
    session: Session, workspace: int, kind: Kind | None, before: datetime | None, most: int
) -> Activity:
    here = {"workspace": workspace}
    asked = here | {"kind": kind, "before": before, "most": most}
    return Activity(
        [Event(*row) for row in session.execute(_EVENTS, asked)],
        readers(session, workspace),
        [Day(*row) for row in session.execute(_DAYS, here)],
        Models(*session.execute(_MODELS, here).one()),
    )


def readers(session: Session, workspace: int) -> list[Reader]:
    return [Reader(*row) for row in session.execute(_READERS, {"workspace": workspace})]
