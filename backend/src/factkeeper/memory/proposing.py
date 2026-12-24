"""What an agent may do with a fact: propose it, with the words it is based on.

A proposal is stored, and nobody sees it in a recall. docs/adr/0002-database-enforces-trust.md says
why no agent can change that, not even with a token of its own.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from factkeeper.contract import Proposal
from factkeeper.db.models import Document, Fact, Passage, Source
from factkeeper.embedding import Embedder
from factkeeper.errors import NotFound, Refused
from factkeeper.memory import facts
from factkeeper.memory.caller import Caller
from factkeeper.memory.entities import Named, is_known
from factkeeper.memory.facts import OUTDATED_RULE, Author, Claim, Quote
from factkeeper.memory.reading import parse_handle
from factkeeper.memory.sync import find_source
from factkeeper.memory.views import FactView, views
from factkeeper.text import secrets
from factkeeper.text.passages import LONGEST

# Where the words of agents are kept. They are evidence for a reviewer, and no search finds them.
AGENTS_SOURCE = "agent-notes"
# An agent does not say whether the object is a thing or a value. Up to four words that all begin
# with a capital letter are read as a name, and so is everything that has an entry already.
_LIKE_A_NAME = re.compile(r"[^\W\d_a-z]\S*(?: [^\W\d_a-z]\S*){0,3}")
# A person has to read every proposal, so nobody may pile up more than one can read.
MOST_WAITING = 200


@dataclass(frozen=True)
class Proposed:
    text: str  # what the agent reads
    fact: FactView


def propose(session: Session, embedder: Embedder, caller: Caller, proposal: Proposal) -> Proposed:
    workspace = caller.workspace_id
    said = "\n".join((proposal.subject, proposal.relation, proposal.object, proposal.evidence))
    if findings := secrets.find(said):
        raise Refused(f"This looks like a secret ({findings[0].kind}), so it is not stored.")
    source = find_source(session, workspace, proposal.scope) if proposal.scope else None
    old = _fact_to_replace(session, workspace, proposal.replaces) if proposal.replaces else None
    waiting = select(func.count(Fact.id)).where(
        Fact.workspace_id == workspace, Fact.status == "proposed", Fact.origin == "agent"
    )
    if (session.scalar(waiting) or 0) >= MOST_WAITING:
        raise Refused(
            f"{MOST_WAITING} proposals of agents wait for a decision already.",
            "Ask the user to look at the inbox.",
        )
    quote, day = _evidence(session, caller, proposal.evidence)
    is_a_thing = _LIKE_A_NAME.fullmatch(proposal.object) or is_known(
        session, workspace, proposal.object
    )
    claim = Claim(
        subject=Named(proposal.subject, "topic"),
        predicate=proposal.relation,
        object=Named(proposal.object, "topic") if is_a_thing else proposal.object,
        quote=quote,
        stated_on=day,
        valid_from=proposal.since,
    )
    author = Author("agent", token_id=caller.token_id)
    [fact] = facts.record(session, embedder, workspace, source, [claim], author, replaces=old)
    [view] = views(session, workspace, [fact.id])
    return Proposed(_answer(view), view)


def _answer(fact: FactView) -> str:
    if fact.trust == "rejected" and fact.decided_by == OUTDATED_RULE:
        return f"This is outdated: a newer fact took the place of {fact.handle}."
    if fact.trust == "rejected":
        return f"A person rejected this before, as {fact.handle}. Do not propose it again."
    if fact.trust != "waiting":
        return f"The memory knows this already, as {fact.handle}: {fact.statement}"
    lines = [
        f"Proposed as {fact.handle}: {fact.statement}",
        "It counts only after a person has approved it in the inbox. Do not rely on it before.",
    ]
    if old := fact.would_replace:
        lines.append(f"It would replace [{old.handle}] {old.statement} ({old.when})")
    elif fact.similar:
        lines.append("If it replaces one of these, propose it again and say which:")
        lines += [f"[{one.handle}] {one.statement} ({one.when})" for one in fact.similar]
    return "\n".join(lines)


def _fact_to_replace(session: Session, workspace: int, handle: str) -> Fact:
    kind, number = parse_handle(handle)
    fact = session.get(Fact, (workspace, number)) if kind == "F" else None
    if fact is None or fact.status != "active":
        raise NotFound(f"{handle} is not a current fact.", "Recall again to find the current one.")
    return fact


def _evidence(session: Session, caller: Caller, evidence: str) -> tuple[Quote, date]:
    """A citation points to the passage itself. Anything else is kept as the agent wrote it."""
    try:
        kind, number = parse_handle(evidence)
    except Refused:
        return _keep(session, caller, evidence)
    passage = session.get(Passage, (caller.workspace_id, number)) if kind == "P" else None
    if passage is None:
        raise NotFound(f"There is no passage {evidence}.", "Give the exact words instead.")
    document = session.get_one(Document, (caller.workspace_id, passage.document_id))
    day = document.written_on or document.recorded_at.date()
    return Quote(document.id, passage.start_char, passage.end_char), day


def _keep(session: Session, caller: Caller, words: str) -> tuple[Quote, date]:
    words = words.strip()
    if not words or len(words) > LONGEST:
        raise Refused(f"The evidence needs 1 to {LONGEST} characters.", "Quote only what matters.")
    source = session.scalar(
        select(Source).where(
            Source.workspace_id == caller.workspace_id, Source.name == AGENTS_SOURCE
        )
    )
    if source is None:
        source = Source(
            workspace_id=caller.workspace_id,
            name=AGENTS_SOURCE,
            uri="factkeeper:agent-notes",
            kind="session",
            origin="agent",
        )
        session.add(source)
        session.flush()
    now = datetime.now(UTC)
    digest = func.sha256(func.convert_to(words, "UTF8"))
    document = Document(
        workspace_id=caller.workspace_id,
        source_id=source.id,
        path=f"{caller.client or caller.interface} {now.isoformat(timespec='microseconds')}",
        body=words,
        sha256=digest,
        written_on=now.date(),
    )
    session.add(document)
    session.flush()
    return Quote(document.id, 0, len(words)), now.date()


def waiting(session: Session, workspace: int) -> list[FactView]:
    """What a person has to decide, the oldest first."""
    ids = session.scalars(
        select(Fact.id)
        .where(Fact.workspace_id == workspace, Fact.status == "proposed")
        .order_by(Fact.id)
    ).all()
    return views(session, workspace, ids, with_quotes=True)
