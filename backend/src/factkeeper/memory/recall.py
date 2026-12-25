"""Answer a question with the best facts and passages that fit into the caller's token budget."""

import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from factkeeper.db.models import Document, Fact, FactQuote, Passage, Recall, Source
from factkeeper.embedding import Embedder
from factkeeper.memory import search, visible
from factkeeper.memory.caller import Caller
from factkeeper.memory.search import Hit
from factkeeper.memory.sync import find_source
from factkeeper.memory.views import FactView, Mention, mention, views
from factkeeper.memory.visible import Where

# Three limits, measured in docs/adr/0005-search.md. Below the first score, a text is not about the
# question. Further than the second behind the best one, it costs more tokens than it is worth.
RELEVANT = 0.40
WITHIN = 0.15
MOST_PASSAGES = 20
MOST_FACTS = 30
# While there are passages to show, they get this much of the budget before the facts get the rest.
PASSAGES_FIRST = 0.6

Using = Literal["both", "text", "graph"]


@dataclass(frozen=True)
class Item:
    handle: str
    scope: str | None
    path: str | None
    heading: str | None
    written_on: date | None
    text: str
    cited: str  # the text as an agent reads it, with its source, its day and every warning
    tokens: int
    similarity: float
    words: float
    hops: int  # how far through the graph a fact was found. 0 means that it fits by itself
    origin: str | None  # of a passage. "imported" means that nobody vouches for its folder
    fact: FactView | None


@dataclass(frozen=True)
class Answer:
    text: str  # exactly what an agent reads
    tokens: int
    budget: int
    found: bool
    items: list[Item]
    left_out: int  # relevant, but the budget was used up
    ms: int


@dataclass(frozen=True)
class _Passage:
    hit: Hit
    passage: Passage
    document: Document
    scope: str
    origin: str
    since: tuple[Mention, ...]  # what has replaced something that it still says


@dataclass(frozen=True)
class _Fact:
    hit: Hit
    view: FactView
    said_in: frozenset[int]  # passages that hold one of its quotes


@dataclass(frozen=True)
class _Choice:
    facts: tuple[_Fact, ...] = ()
    passages: tuple[_Passage, ...] = ()

    def __len__(self) -> int:
        return len(self.facts) + len(self.passages)

    def plus(self, one: _Fact | _Passage) -> "_Choice":
        if isinstance(one, _Fact):
            return replace(self, facts=(*self.facts, one))
        return replace(self, passages=(*self.passages, one))


def recall(
    session: Session,
    embedder: Embedder,
    caller: Caller,
    query: str,
    budget: int,
    scope: str | None = None,
    as_of: date | None = None,
    using: Using = "both",
) -> Answer:
    started = time.perf_counter()
    source = find_source(session, caller.workspace_id, scope) if scope else None
    where = Where(caller.workspace_id, source.id if source else None, as_of)
    vector = embedder.encode([query])[0]
    facts: list[_Fact] = []
    passages: list[_Passage] = []
    if using != "text":
        hits = search.facts(session, where, query, vector, MOST_FACTS, RELEVANT)
        facts = _load_facts(session, where, _worth_it(hits))
    if using != "graph":
        hits = search.passages(session, where, query, vector, MOST_PASSAGES)
        passages = _load_passages(session, where, _worth_it(hits), with_facts=using == "both")
    chosen = _fit(facts, passages, budget, embedder.count)
    written = _write(chosen) if len(chosen) else _nothing(scope, as_of)
    answer = Answer(
        text=written,
        tokens=embedder.count(written),
        budget=budget,
        found=bool(len(chosen)),
        items=_items(session, where, chosen, embedder.count),
        left_out=len(facts) + len(passages) - len(chosen),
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


def _worth_it(hits: Sequence[Hit]) -> list[Hit]:
    least = max(RELEVANT, hits[0].score - WITHIN) if hits else 0
    return [hit for hit in hits if hit.score >= least]


def _load_passages(
    session: Session, where: Where, hits: Sequence[Hit], with_facts: bool
) -> list[_Passage]:
    ids = [hit.id for hit in hits]
    since = replaced_since(session, where, ids) if with_facts else {}
    rows = session.execute(
        select(Passage, Document, Source.name, Source.origin)
        .join(Document, Passage.document_id == Document.id)
        .join(Source, Document.source_id == Source.id)
        .where(
            Passage.workspace_id == where.workspace,
            Document.workspace_id == where.workspace,
            Source.workspace_id == where.workspace,
            Passage.id.in_(ids),
        )
    )
    found = {
        passage.id: (passage, document, name, origin) for passage, document, name, origin in rows
    }
    return [_Passage(hit, *found[hit.id], tuple(since.get(hit.id, ()))) for hit in hits]


def replaced_since(
    session: Session, where: Where, passages: Collection[int]
) -> dict[int, list[Mention]]:
    """A document can go on saying what a trusted fact has replaced. Its readers have to know."""
    values = where.values | {"source": None, "passages": list(passages)}
    pairs = session.execute(_REPLACED_SINCE, values).all()
    facts = session.scalars(
        select(Fact).where(
            Fact.workspace_id == where.workspace, Fact.id.in_({fact for _, fact in pairs})
        )
    )
    mentions = {fact.id: mention(fact) for fact in facts}
    found: dict[int, list[Mention]] = {}
    for passage, fact in pairs:
        found.setdefault(passage, []).append(mentions[fact])
    return found


_REPLACED_SINCE = text(f"""
WITH RECURSIVE later(passage, document, start_char, end_char, fact) AS (
    SELECT p.id, p.document_id, p.start_char, p.end_char, old.superseded_by_id
    FROM passages p
    JOIN fact_quotes q ON (q.workspace_id, q.document_id) = (p.workspace_id, p.document_id)
        AND q.start_char >= p.start_char AND q.end_char <= p.end_char
    JOIN facts old ON (old.workspace_id, old.id) = (q.workspace_id, q.fact_id)
    WHERE p.workspace_id = :workspace AND p.id = ANY(:passages) AND old.status = 'superseded'
    UNION
    SELECT passage, document, start_char, end_char, next.superseded_by_id
    FROM later JOIN facts next ON (next.workspace_id, next.id) = (:workspace, later.fact)
    WHERE next.status = 'superseded'
)
SELECT later.passage, f.id FROM later JOIN facts f ON f.id = later.fact
WHERE {visible.FACTS} AND NOT EXISTS (  -- a passage that tells both needs no help
    SELECT FROM fact_quotes q
    WHERE (q.workspace_id, q.fact_id, q.document_id) = (:workspace, f.id, later.document)
        AND q.start_char >= later.start_char AND q.end_char <= later.end_char
)
ORDER BY later.passage, f.id
""")  # noqa: S608 (only a constant is inserted)


def _load_facts(session: Session, where: Where, hits: Sequence[Hit]) -> list[_Fact]:
    ids = [hit.id for hit in hits]
    said_in: dict[int, set[int]] = {}
    rows = session.execute(
        select(FactQuote.fact_id, Passage.id)
        .join(Passage, Passage.document_id == FactQuote.document_id)
        .where(
            FactQuote.workspace_id == where.workspace,
            Passage.workspace_id == where.workspace,
            FactQuote.fact_id.in_(ids),
            Passage.start_char <= FactQuote.start_char,
            Passage.end_char >= FactQuote.end_char,
        )
    )
    for fact, passage in rows:
        said_in.setdefault(fact, set()).add(passage)
    shown = views(session, where.workspace, ids)
    return [
        _Fact(hit, view, frozenset(said_in.get(hit.id, ())))
        for hit, view in zip(hits, shown, strict=True)
    ]


def _fit(
    facts: Sequence[_Fact],
    passages: Sequence[_Passage],
    budget: int,
    count: Callable[[str], int],
) -> _Choice:
    """Take the best of each kind downwards, and skip what is too long for what is left."""

    def fill(chosen: _Choice, candidates: Sequence[_Fact | _Passage], most: int) -> _Choice:
        for one in candidates:
            more = chosen.plus(one)
            if count(_write(more)) <= most:
                chosen = more
        return chosen

    chosen = fill(_Choice(), passages, round(budget * PASSAGES_FIRST) if facts else budget)
    shown = {one.passage.id for one in chosen.passages}
    # A passage that is shown already says what its facts say. It does not say that a person agreed,
    # that something changed since, or that another text says otherwise.
    news = [
        one
        for one in facts
        if one.view.trust == "approved"
        or one.view.replaced
        or one.view.disagrees_with
        or not one.said_in & shown
    ]
    chosen = fill(chosen, news, budget)
    return fill(chosen, [one for one in passages if one not in chosen.passages], budget)


def _write(chosen: _Choice) -> str:
    """Facts first, because they are short. Then the passages, with each document named once."""
    blocks = []
    for approved, title in (
        (True, "Facts that a person approved:"),
        (False, "Facts that a model read in the documents, not reviewed:"),
    ):
        lines = [
            line_of(one.view) for one in chosen.facts if (one.view.trust == "approved") == approved
        ]
        if lines:
            blocks.append("\n".join([title, *lines]))
    said = {one.view.handle for one in chosen.facts}
    documents: dict[int, list[_Passage]] = {}
    for one in chosen.passages:
        documents.setdefault(one.document.id, []).append(one)
    for group in documents.values():
        first = group[0]
        about = in_brackets(first.document.written_on, first.origin)
        block = f"{first.scope}: {first.document.path}{about}"
        for one in sorted(group, key=lambda each: each.passage.position):
            block += f"\n[P{one.passage.id}]{_place(one.passage)}\n{one.passage.body}"
            block += also("now", [other for other in one.since if other.handle not in said])
        blocks.append(block)
    return "\n\n".join(blocks)


def in_brackets(written_on: date | None, origin: str) -> str:
    """The day of a document. When no owner has said that a folder is theirs, an agent has to know
    that, because anybody may have written what it reads there."""
    notes = [str(written_on)] if written_on else []
    if origin == "imported":
        notes.append("unverified")
    return f" ({', '.join(notes)})" if notes else ""


def line_of(fact: FactView) -> str:
    """One fact with its dates, what it replaced, and who says otherwise."""
    own = f"[{fact.handle}] {fact.statement} ({fact.when})"
    return own + also("before", fact.replaced[:1]) + also("but", fact.disagrees_with[:2])


def also(word: str, others: Iterable[Mention]) -> str:
    return "".join(f"\n  {word}: [{one.handle}] {one.statement} ({one.when})" for one in others)


def _place(passage: Passage) -> str:
    """The headings above the passage, without the one its text starts with."""
    titles = (passage.heading or "").split(" > ")
    if passage.body.startswith("#"):
        titles = titles[:-1]
    return f" {' > '.join(titles)}" if any(titles) else ""


def _items(
    session: Session, where: Where, chosen: _Choice, count: Callable[[str], int]
) -> list[Item]:
    ids = [one.hit.id for one in chosen.facts]
    full = views(session, where.workspace, ids, with_quotes=True) if ids else []
    items = []
    for one, view in zip(chosen.facts, full, strict=True):
        quote = next(iter(view.quotes), None)
        items.append(
            Item(
                handle=view.handle,
                scope=view.scope,
                path=quote.path if quote else None,
                heading=None,
                written_on=view.stated_on,
                text=line_of(view),
                cited=_write(_Choice(facts=(one,))),
                tokens=count(line_of(view)),
                similarity=round(one.hit.similarity, 3),
                words=round(one.hit.words, 3),
                hops=one.hit.hops,
                origin=None,
                fact=view,
            )
        )
    items += [
        Item(
            handle=f"P{loaded.passage.id}",
            scope=loaded.scope,
            path=loaded.document.path,
            heading=loaded.passage.heading,
            written_on=loaded.document.written_on,
            text=loaded.passage.body,
            cited=_write(_Choice(passages=(loaded,))),
            tokens=loaded.passage.tokens,
            similarity=round(loaded.hit.similarity, 3),
            words=round(loaded.hit.words, 3),
            hops=0,
            origin=loaded.origin,
            fact=None,
        )
        for loaded in chosen.passages
    ]
    return items


def _nothing(scope: str | None, as_of: date | None) -> str:
    where = f" in {scope}" if scope else ""
    when = f" as of {as_of}" if as_of else ""
    return f"Nothing relevant found{where}{when}. The memory does not know this, so do not guess."
