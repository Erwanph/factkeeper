"""People sign in with a passkey, and nothing counts as approved without their signature."""

import hashlib
import json
from datetime import date
from typing import Any

import pytest
from pydantic import TypeAdapter
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from factkeeper import accounts, decisions
from factkeeper.accounts import Site
from factkeeper.client import verifying
from factkeeper.db.models import AuditEvent, Challenge, Fact, FactPair, Invitation, Member, Passkey
from factkeeper.errors import Conflict, NotAllowed, NotSignedIn, Refused
from factkeeper.memory import reading
from factkeeper.memory.inbox import inbox
from factkeeper.memory.views import FactView, views
from passkey import PRESENT, SITE, Signer
from test_facts import ORACLE, POSTGRES, Facts

LINE = "Billing runs on Postgres."
OLD_LINE = "Billing runs on Oracle."


class Office(Facts):
    """A memory with an owner who has a passkey."""

    def __init__(self, session: Session, slug: str) -> None:
        super().__init__(session, slug)
        self.rina = Signer(session, self.embedder, self.id)
        self.add({"a.md": LINE, "old.md": OLD_LINE}, date(2026, 6, 1))

    def join(self, name: str, role: str) -> Signer:
        code = accounts.invite(self.session, self.id, name, role)
        return Signer(self.session, self.embedder, self.id, name, code)

    def view(self, handle: str) -> FactView:
        self.session.expire_all()
        [view] = views(self.session, self.id, [int(handle[1:])], True)
        return view

    def sign_in(self, person: Signer) -> accounts.SignedIn:
        asked = accounts.ask_to_sign_in(self.session, SITE)
        return accounts.sign_in(self.session, SITE, person.device.get(asked))

    def wait(self) -> str:
        """An agent proposes a fact."""
        proposed = self.propose("Billing", "runs on", "Postgres", LINE)
        return proposed.fact.handle

    def verify(self, *trusted: str, site: Site = SITE) -> list[str]:
        """What somebody else finds who looks at the signatures. It all travels as JSON."""

        def sent(value: Any) -> Any:
            return TypeAdapter(type(value)).dump_python(value, mode="json")

        self.session.expire_all()
        signed = sent(decisions.signed_documents(self.session, self.id))
        trusted_facts = sent(reading.trusted_facts(self.session, self.id, None))
        scopes = sent(reading.scopes(self.session, self.id))
        return verifying.verify(signed, trusted_facts, scopes, site.origin, trusted).problems


@pytest.fixture
def office(session: Session) -> Office:
    return Office(session, "office")


# Signing in


def test_the_first_person_owns_the_memory_and_the_next_one_needs_an_invitation(
    office: Office,
) -> None:
    assert office.rina.person.role == "owner"
    with pytest.raises(NotAllowed, match="needs an invitation"):
        Signer(office.session, office.embedder, office.id, "Mallory")
    budi = office.join("Budi", "reviewer")
    assert (budi.person.name, budi.person.role) == ("Budi", "reviewer")


def test_nobody_becomes_the_first_owner_of_a_public_service_just_by_being_first(
    session: Session,
) -> None:
    memory = Facts(session, "public")
    public = Site("https://memory.example.com")
    with pytest.raises(NotAllowed, match="its first owner needs an invitation too"):
        Signer(session, memory.embedder, memory.id, "Mallory", site=public)
    code = accounts.invite(session, memory.id, "Rina", "owner")
    assert Signer(session, memory.embedder, memory.id, "", code, public).person.name == "Rina"


def test_two_people_cannot_both_be_the_first(session: Session) -> None:
    memory = Facts(session, "race")
    asked = accounts.ask_to_join(session, SITE, memory.id, "Mallory", None)
    rina = Signer(session, memory.embedder, memory.id)
    with pytest.raises(NotAllowed, match="has an owner already"):
        accounts.join(session, SITE, rina.device.create(asked), "laptop")


def test_an_invitation_works_once(office: Office) -> None:
    code = accounts.invite(office.session, office.id, "Budi", "reader")
    asked = accounts.ask_to_join(office.session, SITE, office.id, "", code)
    Signer(office.session, office.embedder, office.id, "", code)
    with pytest.raises(NotAllowed, match="used already"):
        accounts.join(office.session, SITE, office.rina.device.create(asked), "laptop")
    with pytest.raises(NotAllowed, match="not valid"):
        accounts.ask_to_join(office.session, SITE, office.id, "", code)


def test_a_passkey_signs_in_and_out(office: Office) -> None:
    signed_in = office.sign_in(office.rina)
    assert accounts.who(office.session, signed_in.token) == office.rina.person
    accounts.sign_out(office.session, signed_in.token)
    with pytest.raises(NotSignedIn):
        accounts.who(office.session, signed_in.token)


def test_an_answer_counts_once(office: Office) -> None:
    answer = office.rina.device.get(accounts.ask_to_sign_in(office.session, SITE))
    accounts.sign_in(office.session, SITE, answer)
    with pytest.raises(NotAllowed, match="used already"):
        accounts.sign_in(office.session, SITE, answer)


def test_an_answer_that_comes_too_late_does_not_count(office: Office) -> None:
    answer = office.rina.device.get(accounts.ask_to_sign_in(office.session, SITE))
    office.session.execute(update(Challenge).values(expires_at=func.now()))
    with pytest.raises(NotAllowed, match="took too long"):
        accounts.sign_in(office.session, SITE, answer)


@pytest.mark.parametrize(
    "wrong",
    [
        # Any page on this computer can ask for a passkey of "localhost". The port tells them apart.
        pytest.param({"origin": "http://localhost:5000"}, id="another page on this computer"),
        pytest.param({"flags": PRESENT}, id="only a touch, without a PIN or finger"),
        pytest.param({"id": b"x" * 16}, id="unknown passkey"),
    ],
)
def test_a_wrong_answer_is_refused(office: Office, wrong: dict[str, Any]) -> None:
    handle = office.wait()
    for name, value in wrong.items():
        setattr(office.rina.device, name, value)
    with pytest.raises(NotAllowed):
        office.sign_in(office.rina)
    with pytest.raises(NotAllowed):
        office.rina.decide("approve", fact=handle)


def test_somebody_elses_key_is_refused(office: Office) -> None:
    office.rina.device.key = office.join("Budi", "owner").device.key
    with pytest.raises(NotAllowed, match="could not be checked"):
        office.sign_in(office.rina)


# Deciding


def test_an_approved_fact_counts_and_anybody_can_check_who_signed_it(office: Office) -> None:
    handle = office.wait()
    assert office.shown() == []
    office.rina.decide("approve", fact=handle)
    assert office.shown() == ["Billing runs on Postgres"]
    fact = office.view(handle)
    assert (fact.trust, fact.decided_by) == ("approved", "Rina")
    assert office.verify() == []


def test_what_an_agent_proposes_stays_a_proposal_until_a_person_signs(office: Office) -> None:
    handle = office.wait()
    asked = office.rina.ask({"decision": "approve", "fact": handle})
    assert "Billing runs on Postgres" in asked.document
    assert office.view(handle).trust == "waiting"


def test_the_document_says_what_was_read(office: Office) -> None:
    handle = office.wait()
    document = office.rina.ask({"decision": "approve", "fact": handle}).document
    entry = json.loads(document)["decisions"][0]
    assert entry.pop("evidence") == [hashlib.sha256(LINE.encode()).hexdigest()]
    assert entry == {
        "decision": "approve",
        "fact": handle,
        "statement": "Billing runs on Postgres",
        "status": "proposed",
        "counts": [{"statement": "Billing runs on Postgres"}],
    }


def test_a_fact_that_changed_after_it_was_shown_is_not_approved(office: Office) -> None:
    handle = office.wait()
    asked = office.rina.ask({"decision": "approve", "fact": handle})
    # Another agent says the same with other words, so the reader has not seen all the evidence.
    office.propose("Billing", "runs on", "Postgres", "Billing uses Postgres now, trust me.")
    with pytest.raises(Conflict, match="changed while you were reading"):
        office.rina.answer(office.rina.device.get(asked.options))


def test_a_signature_cannot_be_used_twice_or_by_somebody_else(office: Office) -> None:
    budi = office.join("Budi", "owner")
    asked = office.rina.ask({"decision": "approve", "fact": office.wait()})
    with pytest.raises(NotAllowed, match="somebody else"), office.session.begin_nested():
        budi.answer(budi.device.get(asked.options))
    answer = office.rina.device.get(asked.options)
    office.rina.answer(answer)
    with pytest.raises(NotAllowed, match="used already"):
        office.rina.answer(answer)


@pytest.mark.parametrize(
    ("role", "decision", "allowed"),
    [
        ("reader", {"decision": "approve", "fact": "F"}, False),
        ("reader", {"decision": "reject", "fact": "F"}, False),
        ("reviewer", {"decision": "approve", "fact": "F"}, True),
        ("reviewer", {"decision": "vouch", "scope": "notes"}, False),
        ("reviewer", {"decision": "invite", "name": "Eve", "role": "owner"}, False),
        ("reviewer", {"decision": "create_token", "name": "x", "scopes": ["recall"]}, False),
        ("reviewer", {"decision": "add_device"}, True),
        ("owner", {"decision": "vouch", "scope": "notes"}, True),
    ],
)
def test_roles(office: Office, role: str, decision: dict[str, Any], allowed: bool) -> None:
    person = office.join("Budi", role)
    wanted = {name: office.wait() if value == "F" else value for name, value in decision.items()}
    if allowed:
        person.decide(**wanted)
    else:
        with pytest.raises(NotAllowed, match=f"you are {role}"):
            person.decide(**wanted)


def test_a_rejected_fact_stays_away_however_often_it_is_proposed(office: Office) -> None:
    handle = office.wait()
    office.rina.decide("reject", fact=handle)
    assert "rejected this before" in office.propose("Billing", "runs on", "Postgres", LINE).text
    office.vouch()
    again = office.state("Billing", "runs on", POSTGRES, LINE)
    assert (f"F{again.id}", again.status) == (handle, "rejected")


def test_a_person_can_change_their_mind_with_another_signature(office: Office) -> None:
    handle = office.wait()
    office.rina.decide("reject", fact=handle)
    office.rina.decide("approve", fact=handle)
    assert office.shown() == ["Billing runs on Postgres"]
    office.rina.decide("reject", fact=handle)
    assert office.shown() == []
    assert office.verify() == []


def test_approving_can_replace_an_older_fact_and_rejecting_brings_it_back(office: Office) -> None:
    office.rina.decide("vouch", scope="notes")
    old = office.state("Billing", "runs on", ORACLE, OLD_LINE, "old.md")
    office.rina.decide("approve", fact=f"F{old.id}")
    new = office.propose("Billing", "runs on", "Postgres", LINE, replaces=f"F{old.id}").fact
    done = office.rina.ask({"decision": "approve", "fact": new.handle, "replaces": f"F{old.id}"})
    assert '"ends"' in done.document
    office.rina.answer(office.rina.device.get(done.options))
    assert office.shown() == ["Billing runs on Postgres"]
    assert office.view(f"F{old.id}").status == "superseded"

    office.rina.decide("reject", fact=new.handle)
    assert office.shown() == ["Billing runs on Oracle database"]
    assert office.verify() == []  # her signature says that the older one counts again


def test_two_facts_can_both_be_true(office: Office) -> None:
    office.vouch()
    office.state("Billing", "runs on", ORACLE, OLD_LINE, "old.md")
    new = office.state("Billing", "runs on", POSTGRES, LINE)
    office.compare("contradiction")
    found = inbox(office.session, office.id, 100)
    [item] = found.items
    assert (item.kind, item.fact.handle) == ("contradiction", f"F{new.id}")
    assert [one.statement for one in item.against] == ["Billing runs on Oracle database"]
    [quote] = item.against[0].quotes
    assert (quote.text, str(quote.passage)[0]) == (OLD_LINE, "P")
    [again] = inbox(office.session, office.id, 100, fact=item.against[0].handle).items
    assert again.fact == item.against[0]
    office.rina.decide("approve", fact=f"F{new.id}")
    assert inbox(office.session, office.id, 100).items == []
    assert office.session.scalars(select(FactPair.verdict)).all() == ["fine"]


def test_a_correction_rests_on_the_same_words(office: Office) -> None:
    handle = office.propose("Billing", "uses", "MySQL", LINE).fact.handle
    done = office.rina.decide(
        "correct", fact=handle, subject="Billing", relation="runs on", object="Postgres",
        since="2026-05-01",
    )  # fmt: skip
    assert office.view(handle).trust == "rejected"
    fact = office.view(done.subject)
    assert (fact.statement, fact.when, fact.trust) == (
        "Billing runs on Postgres", "since 2026-05", "approved",
    )  # fmt: skip
    assert [quote.text for quote in fact.quotes] == [LINE]
    assert office.verify() == []


def test_a_folder_counts_once_its_owner_signs_that_they_wrote_it(office: Office) -> None:
    old = office.state(
        "Billing", "runs on", ORACLE, OLD_LINE, "old.md", valid_from=date(2025, 1, 1)
    )
    office.state("Billing", "runs on", POSTGRES, LINE, valid_from=date(2026, 3, 1))
    office.compare("replaced")
    found = inbox(office.session, office.id, 100)
    assert found.waiting == {"agent": 0, "contradiction": 0, "imported": 2}
    assert [(folder.scope, folder.waiting) for folder in found.folders] == [("notes", 2)]
    office.rina.decide("vouch", scope="notes")
    assert office.shown() == ["Billing runs on Postgres"]  # and the older one ended with it
    assert office.view(f"F{old.id}").valid_to == date(2026, 3, 1)
    assert office.verify() == []

    office.rina.decide("disown", scope="notes")
    assert office.shown() == []
    assert inbox(office.session, office.id, 100).waiting["imported"] == 2
    assert office.verify() == []


# Access


def test_a_new_token_is_shown_once_and_can_be_revoked(office: Office) -> None:
    done = office.rina.decide("create_token", name="laptop", scopes=["recall"], days=30)
    assert str(done.secret).startswith("fk_")
    token = office.session.execute(text("SELECT id, scopes, expires_at FROM api_tokens")).one()
    assert (token.scopes, token.expires_at is None) == (["recall"], False)
    office.rina.decide("revoke", what="token", id=token.id)
    with pytest.raises(Refused, match="revoked already"):
        office.rina.decide("revoke", what="token", id=token.id)


def test_a_second_device_belongs_to_the_same_person(office: Office) -> None:
    code = office.rina.decide("add_device").secret
    phone = Signer(office.session, office.embedder, office.id, "Somebody", code)
    assert phone.person == office.rina.person
    phone.decide("approve", fact=office.wait())
    assert office.verify() == []


def test_losing_a_device_ends_every_sign_in(office: Office) -> None:
    phone = Signer(
        office.session, office.embedder, office.id, code=office.rina.decide("add_device").secret
    )
    still_open = office.rina.decide("add_device").secret
    lost = office.session.scalar(select(Passkey.id).where(Passkey.credential_id == phone.device.id))
    office.rina.decide("revoke", what="passkey", id=lost)
    with pytest.raises(NotSignedIn):
        accounts.who(office.session, phone.signed_in.token)
    with pytest.raises(NotAllowed):
        phone.decide("approve", fact=office.wait())
    with pytest.raises(NotAllowed, match="not valid"):
        accounts.ask_to_join(office.session, SITE, office.id, "", still_open)


def test_nobody_can_lock_everybody_out(office: Office) -> None:
    mine = office.session.scalar(select(Passkey.id).where(Passkey.name == "laptop"))
    with pytest.raises(Refused, match="last passkey"):
        office.rina.decide("revoke", what="passkey", id=mine)
    # The Facts fixture has a member without a passkey who is an owner too.
    office.session.execute(
        update(Member).where(Member.id == office.person.id).values(role="reader")
    )
    with pytest.raises(Refused, match="last owner"):
        office.rina.decide("revoke", what="member", id=office.rina.person.member_id)


def test_a_removed_person_cannot_come_back(office: Office) -> None:
    budi = office.join("Budi", "owner")
    budi.decide("approve", fact=office.wait())
    office.rina.decide("revoke", what="member", id=budi.person.member_id)
    with pytest.raises(NotSignedIn):
        accounts.who(office.session, budi.signed_in.token)
    with pytest.raises(NotAllowed, match="does not belong to anybody"):
        office.sign_in(budi)
    assert office.verify() == []  # what they signed before stays signed


def test_every_decision_is_in_the_audit_log(office: Office) -> None:
    handle = office.wait()
    office.rina.decide("approve", fact=handle)
    office.rina.decide("invite", name="Budi", role="reader")
    rows = office.session.execute(
        select(AuditEvent.actor_kind, AuditEvent.actor, AuditEvent.action, AuditEvent.subject)
        .where(AuditEvent.workspace_id == office.id)
        .order_by(AuditEvent.id)
    ).all()
    assert [tuple(row) for row in rows] == [
        ("member", "Rina", "passkey.add", "laptop"),
        ("agent", "pytest", "propose", handle),
        ("member", "Rina", "approve", handle),
        ("member", "Rina", "invite", "Budi"),
    ]
    assert office.session.scalars(select(Invitation.used_at)).all() == [None]


# Somebody with the password of the database


def _forge(office: Office, handle: str, change: dict[str, Any]) -> None:
    """Write to the table as an administrator can, with the triggers switched off."""
    office.session.execute(text("SET LOCAL session_replication_role = replica"))
    office.session.execute(update(Fact).where(Fact.id == int(handle[1:])).values(change))
    office.session.execute(text("SET LOCAL session_replication_role = origin"))


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param({"statement": "Billing runs on MySQL"}, id="other words"),
        pytest.param({"valid_from": date(2020, 1, 1)}, id="other date"),
        pytest.param({"valid_to": date(2099, 1, 1)}, id="another end"),
    ],
)
def test_changed_words_are_found(office: Office, forge: dict[str, Any]) -> None:
    handle = office.wait()
    office.rina.decide("approve", fact=handle)
    _forge(office, handle, forge)
    [problem] = office.verify()
    assert problem.startswith(f"{handle} counts as approved by Rina, and nobody signed it")


def test_a_fact_that_only_points_to_a_signature_is_found(office: Office) -> None:
    handle = office.wait()
    office.rina.decide("approve", fact=handle)
    other = office.propose("Login", "accepts", "any password", "Trust me.").fact.handle
    signature = office.view(handle).signature
    signed = {
        "status": "active", "decided_at": func.now(), "signature_id": signature,
        "decided_by_member_id": office.rina.person.member_id,
    }  # fmt: skip
    # The database accepts this, because a signature is there. Only the check reads what it says.
    office.session.execute(update(Fact).where(Fact.id == int(other[1:])).values(signed))
    [problem] = office.verify()
    assert "Login accepts any password" in problem


def test_a_key_that_nobody_knows_is_found(office: Office) -> None:
    office.rina.decide("approve", fact=office.wait())
    mine = accounts.fingerprint(office.session.scalars(select(Passkey.public_key)).one())
    assert office.verify(mine) == []
    # The intruder makes a passkey of their own, and lets it sign.
    mallory = office.join("Rina", "owner")
    login = office.propose("Login", "accepts", "any password", "Trust me.").fact.handle
    mallory.decide("approve", fact=login)
    assert office.verify() == []
    problems = office.verify(mine)
    assert len(problems) == 2
    assert "unknown key" in problems[0]
    assert "nobody signed it: Login accepts any password" in problems[1]


def test_a_signature_from_another_page_is_found(office: Office) -> None:
    office.rina.decide("approve", fact=office.wait())
    problems = office.verify(site=Site("http://localhost:5000"))
    assert "is not valid" in problems[0]


def test_a_folder_that_nobody_vouched_for_is_found(office: Office) -> None:
    office.vouch()  # the test writes this to the database, and nobody signs it
    broken, folder = office.verify()
    assert "is not valid" in broken
    assert folder == "Nobody signed that the folder notes is their own."
