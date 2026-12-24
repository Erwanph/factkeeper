"""Find passages by their meaning and by their words, in one query.

Every visible passage gets two scores. "similarity" compares its embedding with the question's.
"words" is BM25, divided by the most a passage could reach for this question, so it says which share
of the question's rare words the passage holds. Their weighted sum decides the order.

Postgres has no ranking of its own that knows how rare a word is, and in technical text that matters
most: "Gatekeeper" says more than "cluster". docs/adr/0005-search.md has the measurements.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from factkeeper.text.words import words

# The usual BM25 constants: how fast repeating a word stops helping, and how much length matters.
K1, B = 1.2, 0.75
# A word in the path or the heading counts as this many in the body.
HEAD_WEIGHT = 2
# How much the words count next to the meaning.
WORDS_WEIGHT = 0.2


@dataclass(frozen=True)
class Where:
    """What a search may see."""

    workspace_id: int
    source_id: int | None = None
    as_of: date | None = None


@dataclass(frozen=True)
class Hit:
    passage_id: int
    similarity: float
    words: float

    @property
    def score(self) -> float:
        return self.similarity + WORDS_WEIGHT * self.words


# Labels A and B hold the body stemmed for English and for Indonesian, C and D the path and heading.
# A word often has the same stem in both, so the larger count is the true one and not the sum.
_SEARCH = text(f"""
WITH visible AS MATERIALIZED (
    SELECT p.id, p.tokens, 1 - (p.embedding <=> CAST(:vector AS vector)) AS similarity
    FROM passages p JOIN documents d ON (d.workspace_id, d.id) = (p.workspace_id, p.document_id)
    WHERE p.workspace_id = :workspace
        AND (CAST(:source AS bigint) IS NULL OR d.source_id = :source)
        AND CASE WHEN CAST(:as_of AS date) IS NULL THEN d.retired_at IS NULL
            ELSE coalesce(d.written_on, d.recorded_at::date) <= :as_of
                AND (d.ended_on IS NULL OR d.ended_on > :as_of) END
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
found AS (
    SELECT visible.id, visible.tokens, asked.word, max(
        greatest(
            cardinality(array_positions(term.weights, 'A')),
            cardinality(array_positions(term.weights, 'B'))
        ) + {HEAD_WEIGHT} * greatest(
            cardinality(array_positions(term.weights, 'C')),
            cardinality(array_positions(term.weights, 'D'))
        )
    )::float AS times
    FROM passages p
    JOIN visible ON visible.id = p.id
    CROSS JOIN LATERAL unnest(p.search) AS term(lexeme, positions, weights)
    JOIN asked ON asked.lexeme = term.lexeme
    WHERE p.workspace_id = :workspace
        AND p.search @@ (SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery FROM asked)
    GROUP BY visible.id, visible.tokens, asked.word
),
rarity AS (
    SELECT word, ln(1 + (size - count(found.id) + 0.5) / (count(found.id) + 0.5)) AS weight
    FROM (SELECT DISTINCT word FROM asked) AS every_word
    LEFT JOIN found USING (word) CROSS JOIN corpus
    GROUP BY word, size
),
worded AS (
    SELECT id, sum(weight * times / (times + {K1} * (1 - {B} + {B} * tokens / mean_length)))
        / (SELECT sum(weight) FROM rarity) AS share
    FROM found JOIN rarity USING (word) CROSS JOIN corpus
    GROUP BY id
)
SELECT id, similarity, coalesce(share, 0)::float AS words
FROM visible LEFT JOIN worded USING (id)
ORDER BY similarity + {WORDS_WEIGHT} * coalesce(share, 0) DESC, id
LIMIT :most
""")  # noqa: S608 (only constants from this file are inserted)


def search(
    session: Session, where: Where, question: str, vector: np.ndarray, most: int
) -> Sequence[Hit]:
    """The best passages first. All of them are scored, so the result is exact."""
    rows = session.execute(
        _SEARCH,
        {
            "workspace": where.workspace_id,
            "source": where.source_id,
            "as_of": where.as_of,
            "words": sorted(set(words(question))),
            "vector": to_sql(vector),
            "most": most,
        },
    )
    return [Hit(row.id, float(row.similarity), row.words) for row in rows]


def to_sql(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"
