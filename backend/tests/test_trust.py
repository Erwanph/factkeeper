"""The database itself refuses to trust what an agent wrote.

Each case below is a row that a bug or an attacker might try to write. The point of the test
is the name of the constraint that stops it, so nobody can remove one without noticing.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from factkeeper.db.models import (
    EMBEDDING_WIDTH,
    ApiToken,
    AuditEvent,
    Entity,
    Fact,
    Member,
    Signature,
    Workspace,
)
from passkey import unsigned

NOW = datetime(2026, 12, 24, tzinfo=UTC)


class World:
    """One workspace with a person, an agent's token and something to state facts about."""

    def __init__(self, session: Session, slug: str) -> None:
        self.session = session
        self.workspace = Workspace(slug=slug, name=slug)
        session.add(self.workspace)
        session.flush()
        self.person = self.add(Member(subject="p1", display_name="Rina", role="owner"))
        self.signature = unsigned(session, self.person)
        self.token = self.add(
            ApiToken(
                signature_id=self.signature,
                name="agent",
                token_sha256=slug.encode(),
                scopes=["recall", "propose"],
            )
        )
        self.service = self.add(Entity(kind="system", name="billing"))

    @property
    def signed(self) -> dict[str, Any]:
        return {
            "status": "active",
            "decided_at": NOW,
            "decided_by_member_id": self.person.id,
            "signature_id": self.signature,
        }

    def add[Row: (Member, ApiToken, Entity, Fact, AuditEvent)](self, row: Row) -> Row:
        row.workspace_id = self.workspace.id
        self.session.add(row)
        self.session.flush()
        return row

    def fact(self, **changes: Any) -> Fact:
        """A fact the agent proposed and nobody has decided on, changed as the test asks."""
        columns: dict[str, Any] = {
            "subject_id": self.service.id,
            "predicate": "runs on",
            "object_text": "PostgreSQL 18",
            "statement": "The billing service runs on PostgreSQL 18.",
            "stated_on": NOW.date(),
            "tokens": 9,
            "search": "",
            "embedding": [0.0] * EMBEDDING_WIDTH,
            "status": "proposed",
            "origin": "agent",
            "proposed_by_token_id": self.token.id,
        }
        return self.add(Fact(**(columns | changes)))


@pytest.fixture
def world(session: Session) -> World:
    return World(session, "one")


def test_an_agent_can_propose_and_a_person_can_approve(world: World) -> None:
    fact = world.fact()
    world.session.execute(update(Fact).where(Fact.id == fact.id).values(world.signed))
    assert world.session.scalar(select(Fact.status)) == "active"


def test_a_rule_can_trust_what_the_owner_wrote(world: World) -> None:
    fact = world.fact(
        origin="owner",
        proposed_by_token_id=None,
        status="active",
        decided_at=NOW,
        decided_by_rule="owner-file",
    )
    assert fact.id


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        pytest.param({"status": "active"}, "decision_is_recorded", id="active, nobody decided"),
        pytest.param(
            {"status": "active", "decided_at": NOW},
            "decision_is_recorded",
            id="active, decider not named",
        ),
        pytest.param(
            {"status": "active", "decided_at": NOW, "decided_by_member_id": 1},
            "person_signed",
            id="a person without a signature",
        ),
        pytest.param(
            {"status": "active", "decided_at": NOW, "decided_by_rule": "owner-file"},
            "rule_trusts_only_owner",
            id="agent text trusted by a rule",
        ),
        pytest.param(
            {
                "origin": "imported",
                "proposed_by_token_id": None,
                "status": "active",
                "decided_at": NOW,
                "decided_by_rule": "owner-file",
            },
            "rule_trusts_only_owner",
            id="imported text trusted by a rule",
        ),
        pytest.param({"origin": "owner"}, "token_writes_as_agent", id="agent posing as the owner"),
        pytest.param(
            {
                "origin": "owner",
                "proposed_by_token_id": None,
                "status": "approved",
                "decided_at": NOW,
                "decided_by_rule": "owner-file",
            },
            "status",
            id="invented status",
        ),
        pytest.param(
            {"valid_from": date(2026, 2, 1), "valid_to": date(2026, 1, 1)},
            "valid_range",
            id="ends before it starts",
        ),
        pytest.param({"object_text": None}, "one_object", id="no object"),
    ],
)
def test_the_database_refuses(world: World, changes: dict[str, Any], constraint: str) -> None:
    with pytest.raises(IntegrityError) as refused:
        world.fact(**changes)
    assert f"ck_facts_{constraint}" in str(refused.value.orig)


def test_replacing_a_fact_closes_it_and_keeps_it(world: World) -> None:
    old, new = world.fact(**world.signed), world.fact(**world.signed)

    replace = update(Fact).where(Fact.id == old.id)
    link = {"status": "superseded", "superseded_by_id": new.id}

    # Pointing at the replacement is not enough. The end of the old fact has to be recorded.
    with pytest.raises(IntegrityError, match="superseded_is_closed"), world.session.begin_nested():
        world.session.execute(replace.values(link))

    world.session.execute(replace.values(link | {"valid_to": NOW.date(), "retired_at": NOW}))
    world.session.refresh(old)
    assert old.decided_by_member_id == world.person.id


def test_an_unreviewed_fact_cannot_replace_an_approved_one(world: World) -> None:
    old = world.fact(**world.signed)
    by_rule = {"origin": "owner", "proposed_by_token_id": None, "decided_by_rule": "owner-file"}
    new = world.fact(status="active", decided_at=NOW, **by_rule)
    closed = {"superseded_by_id": new.id, "valid_to": NOW.date(), "retired_at": NOW}
    with pytest.raises(IntegrityError, match="an unreviewed fact cannot replace"):
        world.session.execute(
            update(Fact).where(Fact.id == old.id).values(status="superseded", **closed)
        )


@pytest.mark.parametrize(
    "tamper",
    [
        pytest.param({"statement": "It runs on MySQL."}, id="other words"),
        pytest.param(
            {
                "decided_by_member_id": None,
                "signature_id": None,
                "decided_by_rule": "x",
                "status": "rejected",
            },
            id="other decider",
        ),
        pytest.param({"valid_from": date(2020, 1, 1)}, id="other date"),
        pytest.param({"status": "rejected"}, id="rejected without a new signature"),
    ],
)
def test_only_a_person_changes_what_a_person_decided(world: World, tamper: dict[str, Any]) -> None:
    fact = world.fact(**world.signed)
    with pytest.raises(IntegrityError, match="only a person can change"):
        world.session.execute(update(Fact).where(Fact.id == fact.id).values(**tamper))


@pytest.mark.parametrize("scopes", [["approve"], ["recall", "approve"], []])
def test_no_token_can_hold_a_scope_to_approve(world: World, scopes: list[str]) -> None:
    token = ApiToken(signature_id=world.signature, name="x", token_sha256=b"x", scopes=scopes)
    with pytest.raises(IntegrityError, match="ck_api_tokens_scopes"):
        world.add(token)


def test_a_fact_cannot_point_into_another_workspace(world: World, session: Session) -> None:
    other = World(session, "two")
    with pytest.raises(IntegrityError, match="fk_facts_workspace_id_subject_id"):
        world.fact(subject_id=other.service.id)


def test_a_person_who_decided_something_cannot_be_deleted(world: World) -> None:
    world.fact(**world.signed)
    with pytest.raises(IntegrityError, match="members"):
        world.session.execute(delete(Member).where(Member.id == world.person.id))


@pytest.mark.parametrize(
    "tamper",
    [
        pytest.param(lambda s: s.execute(update(AuditEvent).values(actor="someone")), id="change"),
        pytest.param(lambda s: s.execute(delete(AuditEvent)), id="delete"),
    ],
)
def test_the_audit_trail_only_grows(world: World, tamper: Callable[[Session], None]) -> None:
    world.add(AuditEvent(actor_kind="member", actor="p1", action="approve", subject="F1"))
    with pytest.raises(IntegrityError, match="append-only"):
        tamper(world.session)


@pytest.mark.parametrize("change", [update(Signature).values(document="x"), delete(Signature)])
def test_nobody_changes_what_was_signed(world: World, change: Any) -> None:
    with pytest.raises(IntegrityError, match="signatures is append-only"):
        world.session.execute(change)


def test_deleting_a_workspace_takes_everything_with_it(world: World, session: Session) -> None:
    world.fact(**world.signed)
    world.add(AuditEvent(actor_kind="member", actor="p1", action="approve", subject="F1"))
    session.execute(delete(Workspace).where(Workspace.id == world.workspace.id))
    left = [session.scalar(text(f"SELECT count(*) FROM {t}")) for t in ("facts", "audit_events")]  # noqa: S608
    assert left == [0, 0]
