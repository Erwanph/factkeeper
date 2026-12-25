"""People sign in with a passkey, and sign what they decide with it. There is no password.

A browser that is signed in may look at its workspace. Whatever changes what counts as true, or who
gets in, needs the passkey again. So neither a stolen cookie nor an agent gets a fact approved. See
docs/adr/0009-signed-decisions.md.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticationCredential,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from factkeeper import audit
from factkeeper.db.models import (
    Challenge,
    Invitation,
    Member,
    Passkey,
    Signature,
    SignIn,
    Workspace,
)
from factkeeper.errors import NotAllowed, NotSignedIn

ANSWER_WITHIN = timedelta(minutes=5)
SIGNED_IN_FOR = timedelta(days=7)
INVITED_FOR = timedelta(days=7)

Role = Literal["owner", "reviewer", "reader"]
Purpose = Literal["join", "sign_in", "sign"]
Json = dict[str, Any]

# A PIN, a finger or a face, and not only a touch. A program that moves the mouse has none of them.
VERIFIED = UserVerificationRequirement.REQUIRED


@dataclass(frozen=True)
class Site:
    """The address of the web app. A passkey only works for the address it was made for."""

    origin: str

    @property
    def host(self) -> str:
        return urlsplit(self.origin).hostname or ""

    @property
    def is_public(self) -> bool:
        """Others can reach it, and not only the person at this computer."""
        return self.host != "localhost"


@dataclass(frozen=True)
class Person:
    workspace_id: int
    member_id: int
    name: str
    role: Role

    def needs(self, *roles: Role) -> None:
        if self.role not in roles:
            raise NotAllowed(f"This needs the role {' or '.join(roles)}, and you are {self.role}.")


@dataclass(frozen=True)
class SignedIn:
    token: str
    person: Person


def has_people(session: Session, workspace: int) -> bool:
    return bool(session.scalar(select(Passkey.id).where(Passkey.workspace_id == workspace)))


def who(session: Session, token: str) -> Person:
    row = session.execute(
        select(Member)
        .join(
            SignIn, (SignIn.workspace_id == Member.workspace_id) & (SignIn.member_id == Member.id)
        )
        .where(
            SignIn.token_sha256 == digest(token),
            SignIn.expires_at > func.now(),
            Member.removed_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotSignedIn("You are not signed in any more.", "Sign in with your passkey.")
    return _person(row)


def invite(
    session: Session,
    workspace: int,
    name: str,
    role: str,
    member: int | None = None,
    signature: int | None = None,
) -> str:
    """Gives back the code for a link. Only its hash is stored."""
    code = secrets.token_urlsafe(24)
    session.add(
        Invitation(
            workspace_id=workspace,
            signature_id=signature,
            member_id=member,
            name=name,
            role=role,
            code_sha256=digest(code),
            expires_at=_now() + INVITED_FOR,
        )
    )
    return code


def ask_to_join(session: Session, site: Site, workspace: int, name: str, code: str | None) -> Json:
    """What the browser needs to create a passkey: for the first owner, or with an invitation."""
    subject = secrets.token_bytes(32)
    known: list[bytes] = []
    if code:
        invitation = _invitation(session, code)
        name = name or invitation.name
        detail: Json = {"invitation": [invitation.workspace_id, invitation.id]}
        if invitation.member_id:
            member = session.get_one(Member, (invitation.workspace_id, invitation.member_id))
            subject, name = base64url_to_bytes(member.subject), member.display_name
            known = [key.credential_id for key in _passkeys(session, member)]
    elif has_people(session, workspace):
        raise NotAllowed(
            "This workspace has an owner, so joining it needs an invitation.",
            "Ask the owner for one, or run `factkeeper invite` where the database is.",
        )
    elif site.is_public:
        raise NotAllowed(
            "Others can reach this service, so its first owner needs an invitation too.",
            "Run `factkeeper invite` where the database is.",
        )
    else:
        detail = {"workspace": workspace}
    options = generate_registration_options(
        rp_id=site.host,
        rp_name="Factkeeper",
        user_name=name,
        user_id=subject,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=VERIFIED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=one) for one in known],
    )
    detail |= {"name": name, "subject": bytes_to_base64url(subject)}
    _ask(session, "join", options.challenge, detail)
    return options_to_json_dict(options)


def join(session: Session, site: Site, credential: Json, device: str) -> SignedIn:
    try:
        sent = parse_registration_credential_json(credential)
        challenge = parse_client_data_json(sent.response.client_data_json).challenge
        verified = verify_registration_response(
            credential=sent,
            expected_challenge=challenge,
            expected_rp_id=site.host,
            expected_origin=site.origin,
            require_user_verification=True,
        )
    except WebAuthnException as error:
        raise NotAllowed("This passkey could not be checked.", str(error)) from error
    asked = _take(session, "join", challenge)
    member = _welcome(session, asked)
    session.add(
        Passkey(
            workspace_id=member.workspace_id,
            member_id=member.id,
            name=device,
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
        )
    )
    audit.note(
        session, member.workspace_id, "member", member.display_name, "passkey.add", device,
        role=member.role, fingerprint=fingerprint(verified.credential_public_key),
    )  # fmt: skip
    return _sign_in(session, member)


def _welcome(session: Session, asked: Json) -> Member:
    """The member that a new passkey belongs to."""
    if "invitation" in asked:
        invitation = session.get_one(Invitation, asked["invitation"], with_for_update=True)
        if invitation.used_at:
            raise NotAllowed("This invitation was used already.", "Ask for another one.")
        invitation.used_at = _now()
        if invitation.member_id:
            return session.get_one(Member, (invitation.workspace_id, invitation.member_id))
        workspace, role = invitation.workspace_id, invitation.role
    else:
        workspace, role = asked["workspace"], "owner"
        # Two people who both see an empty workspace must not both become its first owner.
        session.get_one(Workspace, workspace, with_for_update=True)
        if has_people(session, workspace):
            raise NotAllowed("This workspace has an owner already.", "Ask them for an invitation.")
    member = Member(
        workspace_id=workspace, subject=asked["subject"], display_name=asked["name"], role=role
    )
    session.add(member)
    session.flush()
    return member


def ask_to_sign_in(session: Session, site: Site) -> Json:
    options = generate_authentication_options(rp_id=site.host, user_verification=VERIFIED)
    _ask(session, "sign_in", options.challenge, {})
    return options_to_json_dict(options)


def sign_in(session: Session, site: Site, credential: Json) -> SignedIn:
    _, _, passkey = _check(session, site, "sign_in", credential)
    member = session.get_one(Member, (passkey.workspace_id, passkey.member_id))
    audit.note(session, member.workspace_id, "member", member.display_name, "sign_in", passkey.name)
    return _sign_in(session, member)


def sign_out(session: Session, token: str) -> None:
    session.execute(delete(SignIn).where(SignIn.token_sha256 == digest(token)))


def ask_to_sign(session: Session, site: Site, person: Person, document: str, asked: Any) -> Json:
    """The challenge is the hash of the document, so the signature covers every word of it."""
    member = session.get_one(Member, (person.workspace_id, person.member_id))
    options = generate_authentication_options(
        rp_id=site.host,
        challenge=digest(document),
        user_verification=VERIFIED,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=key.credential_id)
            for key in _passkeys(session, member)
        ],
    )
    detail = {
        "document": document,
        "asked": asked,
        "member": [person.workspace_id, person.member_id],
    }
    _ask(session, "sign", options.challenge, detail)
    return options_to_json_dict(options)


def sign(session: Session, site: Site, person: Person, credential: Json) -> tuple[Signature, Any]:
    """The signature, and what the person had asked for."""
    detail, sent, passkey = _check(session, site, "sign", credential)
    me = [person.workspace_id, person.member_id]
    if [passkey.workspace_id, passkey.member_id] != me or detail["member"] != me:
        raise NotAllowed("This was shown to somebody else.", "Sign in again and start over.")
    signature = Signature(
        workspace_id=person.workspace_id,
        member_id=person.member_id,
        passkey_id=passkey.id,
        document=detail["document"],
        client_data=sent.response.client_data_json,
        authenticator_data=sent.response.authenticator_data,
        signature=sent.response.signature,
    )
    session.add(signature)
    session.flush()
    return signature, detail["asked"]


def fingerprint(public_key: bytes) -> str:
    """Short enough to compare by eye, such as "3f9a 02c1 77de 40b8"."""
    found = hashlib.sha256(public_key).hexdigest()[:16]
    return " ".join(found[start : start + 4] for start in range(0, 16, 4))


def digest(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()


def _check(
    session: Session, site: Site, purpose: Purpose, credential: Json
) -> tuple[Json, AuthenticationCredential, Passkey]:
    """Did a passkey that we know sign what we asked for, and did it check who was holding it?"""
    try:
        sent = parse_authentication_credential_json(credential)
        challenge = parse_client_data_json(sent.response.client_data_json).challenge
        detail = _take(session, purpose, challenge)
        passkey = session.scalar(
            select(Passkey)
            .join(
                Member,
                (Member.workspace_id == Passkey.workspace_id) & (Member.id == Passkey.member_id),
            )
            .where(
                Passkey.credential_id == sent.raw_id,
                Passkey.revoked_at.is_(None),
                Member.removed_at.is_(None),
            )
            .with_for_update(of=Passkey)
        )
        if passkey is None:
            raise NotAllowed("This passkey does not belong to anybody here.")
        verified = verify_authentication_response(
            credential=sent,
            expected_challenge=challenge,
            expected_rp_id=site.host,
            expected_origin=site.origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException as error:
        raise NotAllowed("This passkey could not be checked.", str(error)) from error
    passkey.sign_count, passkey.last_used_at = verified.new_sign_count, _now()
    return detail, sent, passkey


def _ask(session: Session, purpose: Purpose, challenge: bytes, detail: Json) -> None:
    session.execute(delete(Challenge).where(Challenge.expires_at < func.now()))
    expires = _now() + ANSWER_WITHIN
    session.add(Challenge(value=challenge, purpose=purpose, detail=detail, expires_at=expires))
    session.flush()


def _take(session: Session, purpose: Purpose, challenge: bytes) -> Json:
    """Taking it out is what makes it count only once."""
    detail: Json | None = session.scalar(
        delete(Challenge)
        .where(
            Challenge.value == challenge,
            Challenge.purpose == purpose,
            Challenge.expires_at > func.now(),
        )
        .returning(Challenge.detail)
    )
    if detail is None:
        raise NotAllowed("This took too long, or it was used already.", "Start again.")
    return detail


def _invitation(session: Session, code: str) -> Invitation:
    found = session.scalar(
        select(Invitation).where(
            Invitation.code_sha256 == digest(code),
            Invitation.used_at.is_(None),
            Invitation.expires_at > func.now(),
        )
    )
    if found is None:
        raise NotAllowed(
            "This invitation is not valid. It may be used or too old.",
            "Ask for another one, or run `factkeeper invite` where the database is.",
        )
    return found


def _passkeys(session: Session, member: Member) -> list[Passkey]:
    theirs = Passkey.workspace_id == member.workspace_id, Passkey.member_id == member.id
    return list(session.scalars(select(Passkey).where(*theirs, Passkey.revoked_at.is_(None))))


def _sign_in(session: Session, member: Member) -> SignedIn:
    token = secrets.token_urlsafe(32)
    session.execute(delete(SignIn).where(SignIn.expires_at < func.now()))
    session.add(
        SignIn(
            workspace_id=member.workspace_id,
            member_id=member.id,
            token_sha256=digest(token),
            expires_at=_now() + SIGNED_IN_FOR,
        )
    )
    return SignedIn(token, _person(member))


def _person(member: Member) -> Person:
    return Person(member.workspace_id, member.id, member.display_name, cast(Role, member.role))


def _now() -> datetime:
    return datetime.now(UTC)
