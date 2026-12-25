"""Find passages and facts by their meaning and by their words, each in one query.

Everything visible gets two scores. "similarity" compares its embedding with the question's. "words"
is BM25, divided by the most a text could reach for this question, so it says which share of the
question's rare words the text holds. Their weighted sum decides the order.

Postgres has no ranking of its own that knows how rare a word is, and in technical text that matters
most: "Gatekeeper" says more than "cluster". docs/adr/0005-search.md has the measurements.

Facts are also found through the graph. See docs/adr/0008-facts.md.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from factkeeper.db.models import EntityAlias
from factkeeper.memory import visible
from factkeeper.memory.visible import Where
from factkeeper.text import names
from factkeeper.text.words import words

# The usual BM25 constants: how fast repeating a word stops helping, and how much length matters.
K1, B = 1.2, 0.75
# A word in the path or the heading counts as this many in the body.
HEAD_WEIGHT = 2
# How much the words count next to the meaning.
WORDS_WEIGHT = 0.2

# The walk through the graph starts at the best facts, and at the things that the question names.
SEEDS = 10
NAMED = 0.8
MOST_HOPS = 2
# What is left of a score after one step.
DECAY = 0.8
# A thing with more facts than this connects everything with everything, so no step leads over it.
HUB = 30


@dataclass(frozen=True)
class Hit:
    id: int
    similarity: float
    words: float
    score: float
    hops: int = 0  # steps through the graph from what resembles the question


# Labels A and B hold the body stemmed for English and for Indonesian, C and D the path and heading.
# A word often has the same stem in both, so the larger count is the true one and not the sum.
# Going through the words is the slow part, so only the candidates have to do it.
#
# "IN (...) IS TRUE" looks each row up in a table of hashes. With a join Postgres could choose, and
# because it expects far too few rows here, it sometimes compares each with each.
def _scored(table: str, visible_rows: str, candidates: str, holding: str) -> str:
    return f"""
visible AS MATERIALIZED (
    {visible_rows}
),
corpus AS (
    SELECT count(*)::float AS size, avg(tokens)::float AS mean_length FROM visible
),
asked AS (
    SELECT word, stem.lexeme
    FROM unnest(CAST(:words AS text[])) AS word
    CROSS JOIN LATERAL (
        SELECT lexeme FROM unnest(to_tsvector('english', word))
        UNION SELECT lexeme FROM unnest(to_tsvector('indonesian', word))
    ) AS stem
),
candidates AS MATERIALIZED (
    {candidates}
),
found AS (
    SELECT stored.id, stored.tokens, asked.word, max(
        greatest(
            cardinality(array_positions(term.weights, 'A')),
            cardinality(array_positions(term.weights, 'B'))
        ) + {HEAD_WEIGHT} * greatest(
            cardinality(array_positions(term.weights, 'C')),
            cardinality(array_positions(term.weights, 'D'))
        )
    )::float AS times
    FROM {table} AS stored
    CROSS JOIN LATERAL unnest(stored.search) AS term(lexeme, positions, weights)
    JOIN asked ON asked.lexeme = term.lexeme
    WHERE stored.workspace_id = :workspace
        AND stored.search @@ (SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery FROM asked)
        AND (stored.id IN (SELECT id FROM candidates)) IS TRUE
    GROUP BY stored.id, stored.tokens, asked.word
),
holding AS (
    {holding}
),
rarity AS MATERIALIZED (
    SELECT word, ln(1 + (size - texts + 0.5) / (texts + 0.5)) AS weight
    FROM holding CROSS JOIN corpus
),
worded AS (
    SELECT id, sum(weight * times / (times + {K1} * (1 - {B} + {B} * tokens / mean_length)))
        / (SELECT sum(weight) FROM rarity) AS share
    FROM found JOIN rarity USING (word) CROSS JOIN corpus
    GROUP BY id
),
scored AS MATERIALIZED (
    SELECT visible.*, coalesce(share, 0)::float AS words,
        similarity + {WORDS_WEIGHT} * coalesce(share, 0)::float AS score
    FROM visible LEFT JOIN worded USING (id)
)"""  # noqa: S608 (only constants are inserted, here and below)


_VISIBLE_PASSAGES = f"""
    SELECT p.id, p.tokens, 1 - (p.embedding <=> CAST(:vector AS vector)) AS similarity
    FROM passages p JOIN documents d ON (d.workspace_id, d.id) = (p.workspace_id, p.document_id)
    WHERE {visible.DOCUMENTS}
"""  # noqa: S608
# Words add at most WORDS_WEIGHT. So whatever is further than that behind the last of the best by
# meaning cannot get in front of it, and leaving it out changes nothing.
_WITHIN_REACH = f"""
    SELECT id FROM visible WHERE similarity >= (
        SELECT min(similarity) FROM (
            SELECT similarity FROM visible ORDER BY similarity DESC LIMIT :most
        ) AS best
    ) - {WORDS_WEIGHT}
"""  # noqa: S608
# How many passages hold a word. This is about all of them, so the index has to say it.
_HOLDING_PASSAGES = """
    SELECT word, texts
    FROM (
        SELECT word, string_agg(quote_literal(lexeme), ' | ')::tsquery AS stems
        FROM asked GROUP BY word
    ) AS one
    CROSS JOIN LATERAL (
        SELECT count(*) AS texts FROM passages AS stored
        WHERE stored.workspace_id = :workspace AND stored.search @@ one.stems
            AND (stored.id IN (SELECT id FROM visible)) IS TRUE
    ) AS counted
"""

_VISIBLE_FACTS = f"""
    SELECT f.id, f.tokens, 1 - (f.embedding <=> CAST(:vector AS vector)) AS similarity,
        f.subject_id, f.object_id
    FROM facts f WHERE {visible.FACTS}
"""  # noqa: S608
# The graph can bring any fact to the front, so none of them is left out.
_EVERY_FACT = "SELECT id FROM visible"
_HOLDING_FACTS = """
    SELECT word, count(found.id) AS texts
    FROM (SELECT DISTINCT word FROM asked) AS one LEFT JOIN found USING (word) GROUP BY word
"""

_PASSAGES = text(f"""
WITH {_scored("passages", _VISIBLE_PASSAGES, _WITHIN_REACH, _HOLDING_PASSAGES)}
SELECT id, similarity, words, score, 0 AS hops
FROM scored ORDER BY score DESC, id LIMIT :most
""")  # noqa: S608

_FACTS = text(f"""
WITH RECURSIVE {_scored("facts", _VISIBLE_FACTS, _EVERY_FACT, _HOLDING_FACTS)},
ends AS MATERIALIZED (
    SELECT id, subject_id AS entity FROM visible
    UNION SELECT id, object_id FROM visible WHERE object_id IS NOT NULL
),
bridges AS MATERIALIZED (
    SELECT entity FROM ends GROUP BY entity HAVING count(*) <= {HUB}
),
walk(id, score, hops) AS (
    (
        (SELECT id, score, 0 FROM scored WHERE score >= :relevant ORDER BY score DESC LIMIT {SEEDS})
        UNION ALL
        SELECT ends.id, {NAMED}::float * {DECAY}, 1
        FROM ends JOIN bridges USING (entity) WHERE entity = ANY(CAST(:named AS bigint[]))
    )
    UNION
    SELECT there.id, walk.score * {DECAY}, walk.hops + 1
    FROM walk
    JOIN ends AS here ON here.id = walk.id
    JOIN bridges ON bridges.entity = here.entity
    JOIN ends AS there ON there.entity = here.entity AND there.id <> walk.id
    WHERE walk.hops < {MOST_HOPS}
)
-- What is only connected to a good fact also has to resemble the question a little.
SELECT scored.id, similarity, words,
    CASE WHEN scored.score >= :relevant THEN 0 ELSE coalesce(min(hops), 0) END AS hops,
    greatest(scored.score, (scored.score + max(walk.score)) / 2) AS score
FROM scored LEFT JOIN walk ON walk.id = scored.id
GROUP BY scored.id, similarity, words, scored.score
ORDER BY score DESC, scored.id LIMIT :most
""")  # noqa: S608


def passages(
    session: Session, where: Where, question: str, vector: np.ndarray, most: int
) -> Sequence[Hit]:
    """The best passages first. Whatever could be among them is scored, so the result is exact."""
    return _run(session, _PASSAGES, where, question, vector, most)


def facts(
    session: Session, where: Where, question: str, vector: np.ndarray, most: int, relevant: float
) -> Sequence[Hit]:
    """The best facts first, with those that the graph connects to them."""
    named = named_in(session, where.workspace, question)
    return _run(session, _FACTS, where, question, vector, most, named=named, relevant=relevant)


def _run(
    session: Session,
    query: object,
    where: Where,
    question: str,
    vector: np.ndarray,
    most: int,
    **more: object,
) -> list[Hit]:
    values = where.values | {
        "words": sorted(set(words(question))),
        "vector": to_sql(vector),
        "most": most,
    }
    rows = session.execute(query, values | more)  # type: ignore[call-overload]
    return [Hit(r.id, float(r.similarity), r.words, float(r.score), r.hops) for r in rows]


def named_in(session: Session, workspace: int, question: str) -> list[int]:
    """The things that a question names. Of two names in the same place, the longer one counts."""
    places: dict[str, list[tuple[int, int]]] = {}
    for name, start, end in names.spans(question):
        places.setdefault(name, []).append((start, end))
    rows = session.execute(
        select(EntityAlias.key, EntityAlias.entity_id).where(
            EntityAlias.workspace_id == workspace, EntityAlias.key.in_(places)
        )
    ).all()
    taken = [place for name, _ in rows for place in places[name]]

    def inside_a_longer_one(start: int, end: int) -> bool:
        return any(a <= start and end <= b and b - a > end - start for a, b in taken)

    return sorted(
        {
            entity
            for name, entity in rows
            if not all(inside_a_longer_one(*place) for place in places[name])
        }
    )


def to_sql(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"
