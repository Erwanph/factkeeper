"""Answer a question with the best passages that fit into the caller's token budget."""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, Passage, Recall, Source
from factkeeper.embedding import Embedder
from factkeeper.memory import search
from factkeeper.memory.caller import Caller
from factkeeper.memory.sync import find_source

# Three limits, measured in docs/adr/0005-search.md. Below the first score, a passage is not about
# the question. Further than the second behind the best one, it costs more tokens than it is worth.
RELEVANT = 0.40
WITHIN = 0.15
MOST_ITEMS = 20


@dataclass(frozen=True)
class Item:
    handle: str
    scope: str
    path: str
    heading: str | None
    written_on: date | None
    text: str
    tokens: int
    similarity: float
    words: float


@dataclass(frozen=True)
class Answer:
    text: str  # exactly what an agent reads
    tokens: int
    budget: int
    found: bool
    items: list[Item] = field(default_factory=list)
    left_out: int = 0  # relevant, but the budget was used up
    ms: int = 0


@dataclass(frozen=True)
class _Loaded:
    hit: search.Hit
    passage: Passage
    document: Document
    scope: str


def recall(
    session: Session,
    embedder: Embedder,
    caller: Caller,
    query: str,
    budget: int,
    scope: str | None = None,
    as_of: date | None = None,
) -> Answer:
    started = time.perf_counter()
    source = find_source(session, caller.workspace_id, scope) if scope else None
    where = search.Where(caller.workspace_id, source.id if source else None, as_of)
    hits = search.search(session, where, query, embedder.encode([query])[0], MOST_ITEMS)
    least = max(RELEVANT, hits[0].score - WITHIN) if hits else 0
    relevant = _load(session, where, [hit for hit in hits if hit.score >= least])
    chosen = _fit(relevant, budget, embedder.count)
    text = _write(chosen) if chosen else _nothing(scope, as_of)
    answer = Answer(
        text=text,
        tokens=embedder.count(text),
        budget=budget,
        found=bool(chosen),
        items=[_item(loaded) for loaded in chosen],
        left_out=len(relevant) - len(chosen),
        ms=round((time.perf_counter() - started) * 1000),
    )
    session.add(
        Recall(
            workspace_id=caller.workspace_id,
            token_id=caller.token_id,
            interface=caller.interface,
            client=caller.client,
            query=query,
            scope=scope,
            as_of=as_of,
            budget_tokens=budget,
            returned_tokens=answer.tokens,
            item_count=len(chosen),
            latency_ms=answer.ms,
        )
    )
    return answer


def _load(session: Session, where: search.Where, hits: list[search.Hit]) -> list[_Loaded]:
    rows = session.execute(
        select(Passage, Document, Source.name)
        .join(Document, Passage.document_id == Document.id)
        .join(Source, Document.source_id == Source.id)
        .where(
            Passage.workspace_id == where.workspace_id,
            Document.workspace_id == where.workspace_id,
            Source.workspace_id == where.workspace_id,
            Passage.id.in_([hit.passage_id for hit in hits]),
        )
    )
    found = {passage.id: (passage, document, name) for passage, document, name in rows}
    return [_Loaded(hit, *found[hit.passage_id]) for hit in hits]


def _fit(ranked: list[_Loaded], budget: int, count: Callable[[str], int]) -> list[_Loaded]:
    """Take passages from the best downwards, and skip one that is too long for what is left."""
    chosen: list[_Loaded] = []
    for candidate in ranked:
        if count(_write([*chosen, candidate])) <= budget:
            chosen.append(candidate)
    return chosen


def _write(chosen: Iterable[_Loaded]) -> str:
    """Name each document once, and keep its passages in reading order."""
    documents: dict[int, list[_Loaded]] = {}
    for loaded in chosen:
        documents.setdefault(loaded.document.id, []).append(loaded)
    blocks = []
    for group in documents.values():
        first = group[0]
        day = f" ({first.document.written_on})" if first.document.written_on else ""
        blocks.append(f"{first.scope}: {first.document.path}{day}")
        for loaded in sorted(group, key=lambda one: one.passage.position):
            blocks[-1] += f"\n[P{loaded.passage.id}]{_place(loaded.passage)}\n{loaded.passage.body}"
    return "\n\n".join(blocks)


def _place(passage: Passage) -> str:
    """The headings above the passage, without the one its text starts with."""
    titles = (passage.heading or "").split(" > ")
    if passage.body.startswith("#"):
        titles = titles[:-1]
    return f" {' > '.join(titles)}" if any(titles) else ""


def _item(loaded: _Loaded) -> Item:
    return Item(
        handle=f"P{loaded.passage.id}",
        scope=loaded.scope,
        path=loaded.document.path,
        heading=loaded.passage.heading,
        written_on=loaded.document.written_on,
        text=loaded.passage.body,
        tokens=loaded.passage.tokens,
        similarity=round(loaded.hit.similarity, 3),
        words=round(loaded.hit.words, 3),
    )


def _nothing(scope: str | None, as_of: date | None) -> str:
    where = f" in {scope}" if scope else ""
    when = f" as of {as_of}" if as_of else ""
    return f"Nothing relevant found{where}{when}. The memory does not know this, so do not guess."
