"""What a person can decide, and the document they sign for it.

The service writes the document, so the person signs what the database is about to do, together with
the state they saw. When the signature comes back, it writes the document again. If anything has
changed in between, nothing happens and the person looks again.
"""

import hashlib
import json
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy import Integer, cast, delete, func, select, true, update
from sqlalchemy.orm import Session
from webauthn.helpers import bytes_to_base64url

from factkeeper import accounts, audit, programs
from factkeeper.accounts import Json, Person, Role, Site
from factkeeper.db.models import (
    AccessRequest,
    ApiToken,
    Document,
    Fact,
    FactQuote,
    Invitation,
    Member,
    Passkey,
    Signature,
    SignIn,
    Workspace,
)
from factkeeper.embedding import Embedder
from factkeeper.errors import Conflict, NotFound, Refused
from factkeeper.memory import facts
from factkeeper.memory.reading import parse_handle
from factkeeper.memory.sync import find_source

KIND = "factkeeper-decisions"
# A person reads all of it before they sign, so this is more than enough.
MOST_AT_ONCE = 200

Short = Annotated[str, Field(min_length=1, max_length=100)]


class Approve(BaseModel):
    decision: Literal["approve"]
    fact: str
    replaces: str | None = None  # a fact that ends with this one


class Reject(BaseModel):
    decision: Literal["reject"]
    fact: str


class Correct(BaseModel):
    """Reject a fact, and say in your own words what the same text says."""

    decision: Literal["correct"]
    fact: str
    subject: Short
    relation: Short
    object: Annotated[str, Field(min_length=1, max_length=300)]
    since: date | None = None
    until: date | None = None
    replaces: str | None = None


class Vouch(BaseModel):
    """Say that you wrote a folder. From then on a rule trusts what a model reads in it."""

    decision: Literal["vouch"]
    scope: str


class Disown(BaseModel):
    """Take that back. Facts that only a rule trusted wait for a person again."""

    decision: Literal["disown"]
    scope: str


class Invite(BaseModel):
    decision: Literal["invite"]
    name: Short
    role: Role


class AddDevice(BaseModel):
    """An invitation for yourself, to be opened on another device."""

    decision: Literal["add_device"]


class CreateToken(BaseModel):
    decision: Literal["create_token"]
    name: Short
    scopes: Annotated[list[Literal["recall", "propose", "sync"]], Field(min_length=1)]
    days: Annotated[int, Field(ge=1, le=3650)] | None = None


class LetIn(BaseModel):
    """Let an account from the identity provider in. It has tried to connect before."""

    decision: Literal["let_in"]
    request: int
    name: Short
    scopes: Annotated[list[Literal["recall", "propose"]], Field(min_length=1)]


class Revoke(BaseModel):
    """Nothing is deleted, because decisions and facts still name it."""

    decision: Literal["revoke"]
    what: Literal["token", "passkey", "member"]
    id: int


Decision = Annotated[
    Approve | Reject | Correct | Vouch | Disown | Invite | AddDevice | CreateToken | LetIn | Revoke,
    Field(discriminator="decision"),
]
DECISIONS: TypeAdapter[list[Decision]] = TypeAdapter(list[Decision])


@dataclass(frozen=True)
class Asked:
    document: str
    options: Json  # for the browser, which passes them to the passkey


@dataclass(frozen=True)
class Done:
    decision: str
    subject: str
    secret: str | None  # a token or the code of an invitation, shown this once


@dataclass(frozen=True)
class Desk:
    """What carrying out a decision needs."""

    session: Session
    embedder: Embedder
    person: Person
    signature: Signature


def ask(session: Session, site: Site, person: Person, wanted: Sequence[Decision]) -> Asked:
    if not 1 <= len(wanted) <= MOST_AT_ONCE:
        raise Refused(f"Sign 1 to {MOST_AT_ONCE} decisions at once.")
    handles = [one.fact for one in wanted if isinstance(one, Approve | Reject | Correct)]
    if len(set(handles)) < len(handles):
        raise Refused("There are two decisions about the same fact.")
    document = {
        "kind": KIND,
        "workspace": session.get_one(Workspace, person.workspace_id).slug,
        "by": person.name,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        # Two documents are never the same, not even about the same facts in the same second.
        "nonce": secrets.token_urlsafe(16),
        "decisions": [_describe(session, person, one) for one in wanted],
    }
    text = json.dumps(document, ensure_ascii=False, indent=1)
    asked = DECISIONS.dump_python(list(wanted), mode="json")
    return Asked(text, accounts.ask_to_sign(session, site, person, text, asked))


def carry_out(
    session: Session, embedder: Embedder, site: Site, person: Person, credential: Json
) -> list[Done]:
    signature, asked = accounts.sign(session, site, person, credential)
    desk = Desk(session, embedder, person, signature)
    wanted = DECISIONS.validate_python(asked)
    shown = json.loads(signature.document)["decisions"]
    for decision, seen in zip(wanted, shown, strict=True):
        if _describe(session, person, decision) != seen:
            raise Conflict(
                f"{_subject(decision)} changed while you were reading, so nothing was stored.",
                "Look at it again.",
            )
    done = []
    for decision in wanted:
        result = _CARRY_OUT[type(decision)](desk, decision)
        session.flush()
        audit.note(
            session, person.workspace_id, "member", person.name, decision.decision,
            result.subject, signature=signature.id,
        )  # fmt: skip
        done.append(result)
    return done


# What the person sees and signs


def _describe(session: Session, person: Person, one: Decision) -> Json:
    """The decision as it is signed. Locks the rows, so that they stay as they are described.

    "counts" lists every statement that counts as true because of this decision, and "ends" those
    that stop. `factkeeper verify` compares the facts with these lists.
    """
    workspace = person.workspace_id
    described = one.model_dump(mode="json", exclude_none=True)
    match one:
        case Approve():
            person.needs("owner", "reviewer")
            fact = _fact(session, workspace, one.fact)
            until = None if fact.status == "superseded" else fact.valid_to
            described |= _as_seen(session, fact)
            described["counts"] = [_counts(fact.statement, fact.valid_from, until)]
            described |= _ends(session, fact, one.replaces)
        case Reject():
            person.needs("owner", "reviewer")
            fact = _fact(session, workspace, one.fact)
            described |= _as_seen(session, fact)
            if fact.status in ("superseded", "rejected"):
                raise Refused(f"{one.fact} does not count at the moment anyway.")
            if again := facts.replaced_by(session, fact):
                described["counts"] = [_counts(f.statement, f.valid_from, None) for f in again]
        case Correct():
            person.needs("owner", "reviewer")
            fact = _fact(session, workspace, one.fact)
            described |= _as_seen(session, fact)
            if fact.status == "superseded":
                raise Refused(f"{one.fact} was replaced by F{fact.superseded_by_id}.")
            if one.since and one.until and one.until <= one.since:
                raise Refused("A fact has to end after it began.")
            statement = f"{one.subject} {one.relation} {one.object}"
            described["counts"] = [_counts(statement, one.since, one.until)]
            described |= _ends(session, fact, one.replaces)
        case Vouch() | Disown():
            person.needs("owner")
            source = find_source(session, workspace, one.scope)
            before = "imported" if isinstance(one, Vouch) else "owner"
            if source.origin != before:
                raise Refused(f"The origin of {one.scope!r} is {source.origin!r} already.")
            described["uri"] = source.uri
        case Invite() | CreateToken():
            person.needs("owner")
        case LetIn():
            person.needs("owner")
            asked = _access_request(session, workspace, one.request)
            code = programs.code_of(asked.issuer, asked.subject)
            described |= {"account": code, "issuer": asked.issuer, "subject": asked.subject}
        case AddDevice():
            described["name"] = person.name
        case Revoke():
            described |= _to_revoke(session, person, one)
    return described


def _fact(session: Session, workspace: int, handle: str) -> Fact:
    kind, number = parse_handle(handle)
    fact = session.get(Fact, (workspace, number), with_for_update=True) if kind == "F" else None
    if fact is None:
        raise NotFound(f"There is no fact {handle}.")
    return fact


def _access_request(session: Session, workspace: int, number: int) -> AccessRequest:
    found = session.get(AccessRequest, (workspace, number), with_for_update=True)
    if found is None:
        raise NotFound("This account does not wait any more.", "Let it try to connect again.")
    return found


def _as_seen(session: Session, fact: Fact) -> Json:
    """What the fact says and rests on. The words themselves stay in their documents."""
    start, end = cast(FactQuote.start_char, Integer), cast(FactQuote.end_char, Integer)
    quotes = session.scalars(
        select(func.substr(Document.body, start + 1, end - start))
        .join(
            FactQuote,
            (FactQuote.workspace_id == Document.workspace_id)
            & (FactQuote.document_id == Document.id),
        )
        .where(FactQuote.workspace_id == fact.workspace_id, FactQuote.fact_id == fact.id)
    )
    evidence = sorted(hashlib.sha256(quote.encode()).hexdigest() for quote in quotes)
    return {"statement": fact.statement, "status": fact.status, "evidence": evidence}


def _counts(statement: str, since: date | None, until: date | None) -> Json:
    days = {"since": since, "until": until}
    return {"statement": statement} | {key: day.isoformat() for key, day in days.items() if day}


def _ends(session: Session, fact: Fact, handle: str | None) -> Json:
    if handle is None:
        return {}
    old = _fact(session, fact.workspace_id, handle)
    if old.status != "active" or old.id == fact.id:
        raise Refused(f"{handle} does not count at the moment, so nothing can replace it.")
    return {"ends": [{"fact": f"F{old.id}", "statement": old.statement}]}


def _to_revoke(session: Session, person: Person, one: Revoke) -> Json:
    row = person.workspace_id, one.id
    match one.what:
        case "token":
            person.needs("owner")
            token = session.get(ApiToken, row, with_for_update=True)
            if token and not token.revoked_at:
                return {"name": token.name}
        case "member":
            person.needs("owner")
            member = session.get(Member, row, with_for_update=True)
            if member and not member.removed_at:
                if member.role == "owner" and _owners(session, person.workspace_id) == 1:
                    raise Refused("This is the last owner.", "Invite another one first.")
                return {"name": member.display_name}
        case "passkey":
            passkey = session.get(Passkey, row, with_for_update=True)
            if passkey and passkey.member_id != person.member_id:
                person.needs("owner")
            if passkey and not passkey.revoked_at:
                if _passkeys(session, passkey) == 1:
                    hint = "Add another device first, or remove the person."
                    raise Refused("This is their last passkey.", hint)
                key = accounts.fingerprint(passkey.public_key)
                return {"name": passkey.name, "fingerprint": key}
    raise NotFound(f"There is no such {one.what}, or it is revoked already.")


def _owners(session: Session, workspace: int) -> int:
    owners = Member.workspace_id == workspace, Member.role == "owner", Member.removed_at.is_(None)
    return session.scalar(select(func.count(Member.id)).where(*owners)) or 0


def _passkeys(session: Session, passkey: Passkey) -> int:
    theirs = (
        Passkey.workspace_id == passkey.workspace_id,
        Passkey.member_id == passkey.member_id,
        Passkey.revoked_at.is_(None),
    )
    return session.scalar(select(func.count(Passkey.id)).where(*theirs)) or 0


def _subject(one: Decision) -> str:
    match one:
        case Approve() | Reject() | Correct():
            return one.fact
        case Vouch() | Disown():
            return f"The scope {one.scope!r}"
    return "Something"


# What happens then


def _approve(desk: Desk, one: Approve) -> Done:
    session, me = desk.session, desk.person
    fact = _fact(session, me.workspace_id, one.fact)
    old = _fact(session, me.workspace_id, one.replaces) if one.replaces else None
    facts.approve(session, fact, me.member_id, desk.signature.id, old)
    return Done(one.decision, one.fact, None)


def _reject(desk: Desk, one: Reject) -> Done:
    fact = _fact(desk.session, desk.person.workspace_id, one.fact)
    facts.reject(desk.session, fact, desk.person.member_id, desk.signature.id)
    return Done(one.decision, one.fact, None)


def _correct(desk: Desk, one: Correct) -> Done:
    session, me = desk.session, desk.person
    wrong = _fact(session, me.workspace_id, one.fact)
    old = _fact(session, me.workspace_id, one.replaces) if one.replaces else None
    fact = facts.write_instead(
        session, desk.embedder, wrong, me.member_id,
        one.subject, one.relation, one.object, one.since, one.until,
    )  # fmt: skip
    facts.reject(session, wrong, me.member_id, desk.signature.id)
    facts.approve(session, fact, me.member_id, desk.signature.id, old)
    return Done(one.decision, f"F{fact.id}", None)


def _vouch(desk: Desk, one: Vouch) -> Done:
    source = find_source(desk.session, desk.person.workspace_id, one.scope)
    facts.vouch(desk.session, source, desk.signature.id)
    return Done(one.decision, one.scope, None)


def _disown(desk: Desk, one: Disown) -> Done:
    source = find_source(desk.session, desk.person.workspace_id, one.scope)
    facts.disown(desk.session, source, desk.signature.id)
    return Done(one.decision, one.scope, None)


def _invite(desk: Desk, one: Invite) -> Done:
    workspace, signature = desk.person.workspace_id, desk.signature.id
    code = accounts.invite(desk.session, workspace, one.name, one.role, signature=signature)
    return Done(one.decision, one.name, code)


def _add_device(desk: Desk, one: AddDevice) -> Done:
    me = desk.person
    code = accounts.invite(
        desk.session, me.workspace_id, me.name, me.role, me.member_id, desk.signature.id
    )
    return Done(one.decision, me.name, code)


def _create_token(desk: Desk, one: CreateToken) -> Done:
    # The prefix lets a scanner for secrets recognise a token that ended up in a file.
    secret = f"fk_{secrets.token_urlsafe(32)}"
    desk.session.add(
        ApiToken(
            workspace_id=desk.person.workspace_id,
            signature_id=desk.signature.id,
            name=one.name,
            token_sha256=accounts.digest(secret),
            scopes=sorted(set(one.scopes)),
            expires_at=datetime.now(UTC) + timedelta(days=one.days) if one.days else None,
        )
    )
    return Done(one.decision, one.name, secret)


def _let_in(desk: Desk, one: LetIn) -> Done:
    asked = _access_request(desk.session, desk.person.workspace_id, one.request)
    desk.session.add(
        ApiToken(
            workspace_id=desk.person.workspace_id,
            signature_id=desk.signature.id,
            name=one.name,
            issuer=asked.issuer,
            subject=asked.subject,
            scopes=sorted(set(one.scopes)),
        )
    )
    desk.session.delete(asked)
    return Done(one.decision, one.name, None)


def _revoke(desk: Desk, one: Revoke) -> Done:
    session, row = desk.session, (desk.person.workspace_id, one.id)
    now = datetime.now(UTC)
    if one.what == "token":
        session.get_one(ApiToken, row).revoked_at = now
        return Done(one.decision, f"token {one.id}", None)
    if one.what == "passkey":
        passkey = session.get_one(Passkey, row)
        passkey.revoked_at, member = now, passkey.member_id
    else:
        session.get_one(Member, row).removed_at, member = now, one.id
    # The lost device may be signed in, and an open invitation would bring its holder back.
    theirs = SignIn.workspace_id == row[0], SignIn.member_id == member
    session.execute(delete(SignIn).where(*theirs))
    session.execute(
        update(Invitation)
        .where(Invitation.workspace_id == row[0], Invitation.member_id == member)
        .values(used_at=func.coalesce(Invitation.used_at, now))
    )
    return Done(one.decision, f"{one.what} {one.id}", None)


_CARRY_OUT: dict[type[BaseModel], Callable[[Desk, Any], Done]] = {
    Approve: _approve,
    Reject: _reject,
    Correct: _correct,
    Vouch: _vouch,
    Disown: _disown,
    Invite: _invite,
    AddDevice: _add_device,
    CreateToken: _create_token,
    LetIn: _let_in,
    Revoke: _revoke,
}


@dataclass(frozen=True)
class SignedDocument:
    """What a passkey signed, with its key, so that somebody else can check it."""

    id: int
    signed_at: datetime
    document: str
    # The rest as base64url
    public_key: str
    client_data: str
    authenticator_data: str
    signature: str


def signed_documents(
    session: Session, workspace: int, only: int | None = None
) -> list[SignedDocument]:
    rows = session.execute(
        select(Signature, Passkey.public_key)
        .join(
            Passkey,
            (Passkey.workspace_id == Signature.workspace_id) & (Passkey.id == Signature.passkey_id),
        )
        .where(
            Signature.workspace_id == workspace, true() if only is None else Signature.id == only
        )
        .order_by(Signature.id)
    )
    return [
        SignedDocument(
            one.id,
            one.signed_at,
            one.document,
            *map(bytes_to_base64url, (key, one.client_data, one.authenticator_data, one.signature)),
        )
        for one, key in rows
    ]
