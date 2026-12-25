"""How facts come in, how they get trusted, and how one replaces another.

Three roads lead to a trusted fact, and an agent can take none of them alone:

- A rule trusts what one of the owner's own documents says. Such a fact counts as unreviewed.
- A person approves a proposal.
- A person writes the fact.

docs/adr/0002-database-enforces-trust.md and docs/adr/0008-facts.md have the reasons.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import numpy as np
from sqlalchemy import BigInteger, func, literal, literal_column, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from factkeeper.db.models import Entity, Fact, FactPair, FactQuote, Source
from factkeeper.embedding import Embedder
from factkeeper.memory import entities, visible
from factkeeper.memory.entities import Named
from factkeeper.memory.visible import Where
from factkeeper.text.names import key
from factkeeper.text.words import words

OWNER_RULE = "owner-file"
SAME_RULE = "same-fact"
OUTDATED_RULE = "outdated"

# Two facts that share a thing and are at least this alike get compared, and at most so many for
# each new fact. Measured in docs/adr/0008-facts.md.
ALIKE = 0.5
MOST_COMPARED = 3

Verdict = Literal["same", "replaced", "contradiction", "fine"]


@dataclass(frozen=True)
class Quote:
    """Where a document says it."""

    document: int
    start: int
    end: int


@dataclass(frozen=True)
class Claim:
    """What a text says, before anybody decided whether to trust it."""

    subject: Named
    predicate: str
    object: Named | str  # a plain string is a value, such as "90 days"
    quote: Quote
    stated_on: date
    valid_from: date | None = None
    valid_to: date | None = None

    @property
    def statement(self) -> str:
        end = self.object if isinstance(self.object, str) else self.object.name
        return f"{self.subject.name} {self.predicate} {end}"


@dataclass(frozen=True)
class Author:
    """Who says it. A token means an agent. Nobody means that a model read it in a document."""

    origin: str
    token_id: int | None = None
    member_id: int | None = None
    program: str | None = None  # as the program of an agent names itself


def record(
    session: Session,
    embedder: Embedder,
    workspace: int,
    source: Source | None,
    claims: Sequence[Claim],
    author: Author,
    explained: Mapping[str, str] | None = None,
    replaces: Fact | None = None,
) -> list[Fact]:
    """Store claims as facts. One that is known already only gets another quote.

    Gives back one fact for each claim. A fact that a person rejected stays rejected, however often
    a text repeats it. An agent changes nothing about a fact that is trusted already, or that was
    until another one took its place.
    """
    things = [claim.subject for claim in claims]
    things += [claim.object for claim in claims if isinstance(claim.object, Named)]
    ids = entities.resolve(session, workspace, things, explained or {})
    recorded, new = [], []
    vectors = embedder.encode([claim.statement for claim in claims])
    for claim, vector in zip(claims, vectors, strict=True):
        subject = ids[claim.subject.name]
        thing = ids[claim.object.name] if isinstance(claim.object, Named) else None
        source_id = source.id if source else None
        known = fact = _known(session, workspace, source_id, subject, thing, claim)
        if fact and author.origin == "agent" and fact.status == "active":
            if is_current(session, fact):
                recorded.append(fact)
                continue
            fact = None  # the owner's documents do not say it any more, so a person has to agree
        elif fact is None and author.origin == "agent":
            ended = _ended(session, workspace, source_id, subject, thing, claim)
            if ended:
                recorded.append(ended)
                continue
        if fact is None:
            fact = _new(workspace, source_id, subject, thing, claim, vector, author)
            fact.tokens = embedder.count(claim.statement)
            session.add(fact)
            session.flush()
            new.append(fact.id)
        elif author.origin == "owner" and fact.status == "proposed":
            fact.source_id = source_id
            _trust_by_rule(fact)
        if fact.decided_by_member_id is None:
            fact.valid_from = fact.valid_from or claim.valid_from
            fact.valid_to = fact.valid_to or claim.valid_to
            fact.replaces_id = fact.replaces_id or (replaces.id if replaces else None)
        add_quote(session, workspace, fact.id, claim.quote, author.origin == "agent")
        if fact is known and fact.status == "active":
            _follow(session, fact)
        recorded.append(fact)
    session.flush()
    if new:
        session.execute(_FIND_PAIRS, {"workspace": workspace, "new": new})
    return recorded


def _new(
    workspace: int,
    source_id: int | None,
    subject: int,
    thing: int | None,
    claim: Claim,
    vector: np.ndarray,
    author: Author,
) -> Fact:
    found = " ".join(words(claim.statement))
    fact = Fact(
        workspace_id=workspace,
        source_id=source_id,
        subject_id=subject,
        predicate=claim.predicate,
        object_id=thing,
        object_text=claim.object if isinstance(claim.object, str) else None,
        statement=claim.statement,
        valid_from=claim.valid_from,
        valid_to=claim.valid_to,
        stated_on=claim.stated_on,
        status="proposed",
        origin=author.origin,
        proposed_by_token_id=author.token_id,
        proposed_by_member_id=author.member_id,
        proposed_with=author.program,
        search=func.setweight(func.to_tsvector("english", found), literal_column("'A'")).op("||")(
            func.setweight(func.to_tsvector("indonesian", found), literal_column("'B'"))
        ),
        embedding=vector,
    )
    if author.origin == "owner" and author.member_id is None:
        _trust_by_rule(fact)
    return fact


def _trust_by_rule(fact: Fact) -> None:
    fact.status, fact.origin = "active", "owner"
    fact.decided_by_rule, fact.decided_at = OWNER_RULE, func.now()


def _known(
    session: Session,
    workspace: int,
    source: int | None,
    subject: int,
    thing: int | None,
    new: Claim,
) -> Fact | None:
    """The fact that says the same already, whether it is trusted, waiting or rejected.

    One that was dropped because another fact says the same leads to that other fact.
    """
    for fact in _in_the_same_words(session, workspace, source, subject, thing, new):
        same_dates = None in (fact.valid_from, new.valid_from) or fact.valid_from == new.valid_from
        if same_dates and fact.status != "superseded":
            return _same_as(session, fact) if fact.decided_by_rule == SAME_RULE else fact
    return None


def _ended(
    session: Session,
    workspace: int,
    source: int | None,
    subject: int,
    thing: int | None,
    new: Claim,
) -> Fact | None:
    """The fact that said this until another one took its place, if the agent means that time.

    It does when it gives the same first day, or points at the same words. Otherwise things may have
    gone back to what they were, and that is for a person to decide.
    """
    for fact in _in_the_same_words(session, workspace, source, subject, thing, new):
        if fact.status != "superseded":
            continue
        same_day = new.valid_from is not None and fact.valid_from == new.valid_from
        same_words = select(FactQuote).where(
            FactQuote.workspace_id == workspace,
            FactQuote.fact_id == fact.id,
            FactQuote.document_id == new.quote.document,
            FactQuote.start_char < new.quote.end,
            FactQuote.end_char > new.quote.start,
        )
        if same_day or session.scalar(select(same_words.exists())):
            return fact
    return None


def _in_the_same_words(
    session: Session,
    workspace: int,
    source: int | None,
    subject: int,
    thing: int | None,
    new: Claim,
) -> list[Fact]:
    """Facts with this subject, relation and object. The ones that count come first."""
    about_the_same = session.scalars(
        select(Fact)
        .where(
            Fact.workspace_id == workspace,
            or_(
                literal(source, BigInteger).is_(None),
                Fact.source_id == source,
                Fact.source_id.is_(None),
            ),
            Fact.subject_id == subject,
            Fact.object_id.is_not_distinct_from(thing),
        )
        .order_by((Fact.status == "active").desc(), Fact.id)
    )
    return [
        fact
        for fact in about_the_same
        if key(fact.predicate) == key(new.predicate)
        and (thing or key(fact.object_text or "") == key(str(new.object)))
    ]


def _same_as(session: Session, dropped: Fact) -> Fact:
    pair, other = aliased(FactPair), aliased(Fact)
    ends = pair.older_id, pair.newer_id
    kept = session.scalar(
        select(other)
        .join(pair, (pair.workspace_id == other.workspace_id) & other.id.in_(ends))
        .where(
            other.workspace_id == dropped.workspace_id,
            other.id != dropped.id,
            literal(dropped.id).in_(ends),
            pair.verdict == "same",
            other.status.in_(["active", "proposed"]),
        )
        .order_by(other.id)
        .limit(1)
    )
    return kept or dropped


def is_current(session: Session, fact: Fact) -> bool:
    """Does a recall find it today?"""
    where = Where(fact.workspace_id)
    return bool(session.scalar(_IS_CURRENT, where.values | {"fact": fact.id}))


_IS_CURRENT = text(
    f"SELECT EXISTS (SELECT FROM facts f WHERE f.id = :fact AND {visible.FACTS})"  # noqa: S608
)


def add_quote(
    session: Session, workspace: int, fact: int, quote: Quote, by_agent: bool = False
) -> None:
    new = insert(FactQuote).values(
        workspace_id=workspace,
        fact_id=fact,
        document_id=quote.document,
        start_char=quote.start,
        end_char=quote.end,
        by_agent=by_agent,
    )
    session.execute(
        new.on_conflict_do_update(
            index_elements=[
                FactQuote.workspace_id,
                FactQuote.fact_id,
                FactQuote.document_id,
                FactQuote.start_char,
            ],
            # What a model read in a document stays that, also when an agent cites the same place.
            set_={"by_agent": FactQuote.by_agent & new.excluded.by_agent},
        )
    )


# Which facts might a new one contradict? Those that share a thing with it and sound alike.
_FIND_PAIRS = text(f"""
INSERT INTO fact_pairs (workspace_id, older_id, newer_id)
SELECT :workspace, least(new.id, other.id), greatest(new.id, other.id)
FROM facts new CROSS JOIN LATERAL (
    SELECT id FROM facts o
    WHERE o.workspace_id = :workspace AND o.id <> new.id AND o.status IN ('proposed', 'active')
        AND (o.source_id = new.source_id OR o.source_id IS NULL OR new.source_id IS NULL)
        AND (o.subject_id IN (new.subject_id, new.object_id)
            OR o.object_id IN (new.subject_id, new.object_id))
        AND 1 - (o.embedding <=> new.embedding) >= {ALIKE}
    ORDER BY o.embedding <=> new.embedding, o.id LIMIT {MOST_COMPARED}
) AS other
WHERE new.workspace_id = :workspace AND new.id = ANY(:new)
ON CONFLICT DO NOTHING
""")  # noqa: S608 (only constants from this file are inserted)


def approve(session: Session, fact: Fact, member: int, signature: int, old: Fact | None) -> None:
    """A person says that a fact is true, and perhaps that an older one ended with it."""
    if fact.status == "superseded":
        _reopen(fact)
    fact.status, fact.replaces_id = "active", old.id if old else None
    _signed(fact, member, signature)
    session.flush()  # the database lets only an approved fact replace another approved one
    if old:
        replace(old, fact)
        return
    # The person saw what disagrees with it, and says that both are true.
    session.execute(
        update(FactPair)
        .where(
            FactPair.workspace_id == fact.workspace_id,
            or_(FactPair.older_id == fact.id, FactPair.newer_id == fact.id),
            FactPair.verdict == "contradiction",
        )
        .values(verdict="fine")
    )


def reject(session: Session, fact: Fact, member: int, signature: int) -> None:
    """A person says that a fact is not true. What it had pushed out comes back."""
    _let_back_in(session, fact, (member, signature))
    fact.status = "rejected"
    _signed(fact, member, signature)
    session.flush()


def replaced_by(session: Session, fact: Fact) -> Sequence[Fact]:
    return session.scalars(
        select(Fact)
        .where(Fact.workspace_id == fact.workspace_id, Fact.superseded_by_id == fact.id)
        .order_by(Fact.id)
        .with_for_update()
    ).all()


def comes_back(session: Session, fact: Fact) -> list[Fact]:
    """What counts again once the fact does not count any more."""
    again = list[Fact]()
    for old in replaced_by(session, fact):
        again += [old] if _stands(session, old) else comes_back(session, old)
    return again


def write_instead(
    session: Session,
    embedder: Embedder,
    wrong: Fact,
    member: int,
    subject: str,
    predicate: str,
    thing: str,
    since: date | None,
    until: date | None,
) -> Fact:
    """What a person writes in place of a fact. It rests on the same words of the same texts."""
    workspace = wrong.workspace_id
    kind = session.get_one(Entity, (workspace, wrong.subject_id)).kind
    is_a_name = entities.is_name(session, workspace, thing)
    claim = Claim(
        subject=Named(subject, kind),
        predicate=predicate,
        object=Named(thing, "topic") if is_a_name else thing,
        quote=Quote(0, 0, 0),
        stated_on=wrong.stated_on,
        valid_from=since,
        valid_to=until,
    )
    named = [claim.subject, *([claim.object] if isinstance(claim.object, Named) else [])]
    ids = entities.resolve(session, workspace, named, {})
    [vector] = embedder.encode([claim.statement])
    author = Author("owner", member_id=member)
    end = ids[thing] if is_a_name else None
    fact = _new(workspace, wrong.source_id, ids[subject], end, claim, vector, author)
    fact.tokens = embedder.count(claim.statement)
    session.add(fact)
    session.flush()
    _give_quotes(session, wrong, fact)
    return fact


def _signed(fact: Fact, member: int, signature: int) -> None:
    fact.decided_by_member_id, fact.decided_by_rule = member, None
    fact.signature_id, fact.decided_at = signature, func.now()


def _reopen(fact: Fact) -> None:
    """Its successor turned out to be wrong, so nothing is known about its end any more."""
    fact.status, fact.superseded_by_id, fact.retired_at, fact.valid_to = "active", None, None, None


def vouch(session: Session, source: Source, signature: int) -> int:
    """A person says that a folder is their own. From now on a rule trusts what it states.

    Gives back how many facts that were waiting count now.
    """
    source.origin, source.signature_id = "owner", signature
    waiting = session.scalars(
        select(Fact)
        .where(
            Fact.workspace_id == source.workspace_id,
            Fact.source_id == source.id,
            Fact.status == "proposed",
            Fact.origin == "imported",
        )
        .order_by(func.coalesce(Fact.valid_from, Fact.stated_on), Fact.id)
    ).all()
    for fact in waiting:
        _trust_by_rule(fact)
    session.flush()
    for fact in waiting:
        _follow(session, fact)
    session.flush()
    return len(waiting)


def disown(session: Session, source: Source, signature: int) -> int:
    """The folder was not theirs. What only the rule trusted in it waits for a person again."""
    source.origin, source.signature_id = "imported", signature
    trusted = session.scalars(
        select(Fact).where(
            Fact.workspace_id == source.workspace_id,
            Fact.source_id == source.id,
            Fact.decided_by_rule == OWNER_RULE,
        )
    ).all()
    for fact in trusted:
        _let_back_in(session, fact)
        if fact.status == "superseded":
            _reopen(fact)
        fact.status, fact.origin = "proposed", "imported"
        fact.decided_by_rule = fact.decided_at = None
    session.flush()
    return len(trusted)


def follow_documents(session: Session, workspace: int, documents: Collection[int]) -> None:
    """Documents came or went, and with them the sentences of facts that nobody reviewed."""
    stated_there = select(FactQuote.fact_id).where(
        FactQuote.workspace_id == workspace, FactQuote.document_id.in_(documents)
    )
    facts = session.scalars(
        select(Fact)
        .where(
            Fact.workspace_id == workspace,
            Fact.id.in_(stated_there),
            Fact.status == "active",
            Fact.decided_by_member_id.is_(None),
        )
        .order_by(Fact.id)
    ).all()
    for fact in facts:
        _follow(session, fact)
    session.flush()


def _follow(session: Session, fact: Fact) -> None:
    """What a trusted fact pushes out stays out exactly as long as somebody answers for the fact."""
    if _stands(session, fact):
        _push_out(session, fact)
    else:
        _let_back_in(session, fact)


def _stands(session: Session, fact: Fact) -> bool:
    if fact.decided_by_member_id is not None:
        return True
    this_one = Fact.workspace_id == fact.workspace_id, Fact.id == fact.id
    found = select(Fact.id).where(*this_one, visible.today(visible.stands("facts")))
    return session.scalar(found) is not None


def _push_out(session: Session, fact: Fact) -> None:
    """Close what it replaces, as far as a rule may do that. A person's decisions stay."""
    for old in _said_to_be_replaced_by(session, fact):
        if old.status == "active" and old.decided_by_member_id is None:
            replace(old, fact)
            _push_out(session, old)
        elif old.status == "proposed":
            _reject_by_rule(old, OUTDATED_RULE)


def _let_back_in(session: Session, fact: Fact, by: tuple[int, int] | None = None) -> None:
    """Nobody answers for the fact any more. What it had pushed out counts, or waits, again.

    When a person approved something of that, their word on this one covers it: member, signature.
    """
    for old in replaced_by(session, fact):
        _reopen(old)
        if old.decided_by_member_id and by:
            _signed(old, *by)
        if not _stands(session, old):
            _let_back_in(session, old)
    for old in _said_to_be_replaced_by(session, fact):
        if old.decided_by_rule == OUTDATED_RULE:
            old.status, old.decided_by_rule, old.decided_at = "proposed", None, None


def _said_to_be_replaced_by(session: Session, fact: Fact) -> list[Fact]:
    """Older facts that end with this one, says a comparison or whoever proposed it."""
    pair, other = aliased(FactPair), aliased(Fact)
    ends = pair.older_id, pair.newer_id
    compared = session.scalars(
        select(other)
        .join(pair, (pair.workspace_id == other.workspace_id) & other.id.in_(ends))
        .where(
            other.workspace_id == fact.workspace_id,
            other.id != fact.id,
            literal(fact.id).in_(ends),
            pair.verdict == "replaced",
        )
        .order_by(other.id)
    ).all()
    named = session.get(Fact, (fact.workspace_id, fact.replaces_id)) if fact.replaces_id else None
    return [old for old in (*compared, *([named] if named else [])) if _begin(old) < _begin(fact)]


def _begin(fact: Fact) -> tuple[date, int]:
    return fact.valid_from or fact.stated_on, fact.id


def replace(old: Fact, new: Fact) -> None:
    """Close a fact on the day its successor began. It stays, and names the successor."""
    ended = new.valid_from or new.stated_on
    if old.valid_from and ended <= old.valid_from:
        ended = old.valid_from + timedelta(days=1)
    old.valid_to = min(old.valid_to, ended) if old.valid_to else ended
    old.status, old.superseded_by_id, old.retired_at = "superseded", new.id, func.now()


def settle(session: Session, workspace: int, pair: FactPair, verdict: Verdict) -> None:
    """Act on what the comparison of two facts said, as far as no person has to agree."""
    pair.verdict = verdict
    facts = session.scalars(
        select(Fact).where(
            Fact.workspace_id == workspace, Fact.id.in_([pair.older_id, pair.newer_id])
        )
    ).all()
    if any(fact.status not in ("active", "proposed") for fact in facts):
        return
    if verdict == "same":
        keep, extra = sorted(facts, key=lambda f: (-_trust(f), f.id))
        if extra.decided_by_member_id is None:
            _give_quotes(session, extra, keep)
            _reject_by_rule(extra, SAME_RULE)
    elif verdict == "replaced":
        old, new = sorted(facts, key=_begin)
        if _trust(new) > 0 and _trust(old) < 2:
            _follow(session, new)
            return
        # No rule closes what a person approved, and none acts for a fact that waits itself. A
        # person decides, and sees what the new one would replace.
        pair.verdict = "contradiction"
        if _trust(new) < 2:
            new.replaces_id = old.id


def _trust(fact: Fact) -> int:
    """2 for a fact that a person approved, 1 for one that a rule trusts, 0 for a proposal."""
    if fact.status == "proposed":
        return 0
    return 2 if fact.decided_by_member_id else 1


def _reject_by_rule(fact: Fact, rule: str) -> None:
    fact.status, fact.decided_by_rule, fact.decided_at = "rejected", rule, func.now()


def _give_quotes(session: Session, giver: Fact, taker: Fact) -> None:
    quotes = session.scalars(
        select(FactQuote).where(
            FactQuote.workspace_id == giver.workspace_id, FactQuote.fact_id == giver.id
        )
    ).all()
    for one in quotes:
        quote = Quote(one.document_id, one.start_char, one.end_char)
        add_quote(session, taker.workspace_id, taker.id, quote, one.by_agent)
