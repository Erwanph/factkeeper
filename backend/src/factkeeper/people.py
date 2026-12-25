"""Everything a signed-in person can ask for in the web app, one transaction each.

MCP and the command line have no way in here. A program signs in with a token, and no token leads to
a person. See service.py for what programs can do.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from factkeeper import accounts, decisions, programs
from factkeeper.accounts import Json, Person, Site
from factkeeper.activity import Activity, Kind, activity
from factkeeper.db.engine import transaction
from factkeeper.db.models import (
    AccessRequest,
    ApiToken,
    Invitation,
    Member,
    Passkey,
    Workspace,
)
from factkeeper.embedding import Embedder
from factkeeper.errors import Refused
from factkeeper.memory.inbox import Inbox, inbox, waiting


@dataclass(frozen=True)
class Key:
    id: int
    name: str
    fingerprint: str
    created_at: datetime
    last_used_at: datetime | None


@dataclass(frozen=True)
class Known:
    """A member, with the passkeys they can sign with."""

    id: int
    name: str
    role: str
    passkeys: list[Key]


@dataclass(frozen=True)
class Token:
    id: int
    name: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime | None
    account: str | None  # the code of an account at the identity provider, or no account


@dataclass(frozen=True)
class Knock:
    """An account at the identity provider that wants in. Whoever uses it sees the same code."""

    id: int
    account: str
    issuer: str
    client: str
    last_at: datetime


@dataclass(frozen=True)
class Invited:
    name: str
    role: str
    expires_at: datetime


@dataclass(frozen=True)
class Access:
    """Who gets in, and with what. What was revoked is left out."""

    people: list[Known]
    tokens: list[Token]
    requests: list[Knock]
    invitations: list[Invited]


@dataclass(frozen=True)
class Welcome:
    """What somebody hears who is not signed in yet."""

    has_owner: bool  # without one, the next person to join becomes the owner
    origin: str  # the only address where passkeys work
    api: str  # where programs connect
    open_scopes: list[str]  # what a program may do without a token
    issuer: str | None  # the identity provider where an agent can sign in


@dataclass(frozen=True)
class Me:
    name: str
    role: str
    waiting: int  # facts in the inbox


class People:
    def __init__(
        self,
        engine: Engine,
        embedder: Embedder,
        site: Site,
        workspace: str,
        *,
        public_url: str,
        open_scopes: frozenset[str],
        issuer: str | None = None,
    ) -> None:
        self._engine = engine
        self._embedder = embedder
        self._site = site
        self._workspace = workspace
        self._public_url = public_url.rstrip("/")
        self._open_scopes = open_scopes
        self._issuer = issuer

    def welcome(self) -> Welcome:
        with transaction(self._engine) as session:
            has_owner = accounts.has_people(session, self._default(session))
        scopes = sorted(self._open_scopes)
        return Welcome(has_owner, self._site.origin, self._public_url, scopes, self._issuer)

    def ask_to_join(self, name: str, code: str | None) -> Json:
        with transaction(self._engine) as session:
            return accounts.ask_to_join(session, self._site, self._default(session), name, code)

    def join(self, credential: Json, device: str) -> accounts.SignedIn:
        with transaction(self._engine) as session:
            return accounts.join(session, self._site, credential, device)

    def ask_to_sign_in(self) -> Json:
        with transaction(self._engine) as session:
            return accounts.ask_to_sign_in(session, self._site)

    def sign_in(self, credential: Json) -> accounts.SignedIn:
        with transaction(self._engine) as session:
            return accounts.sign_in(session, self._site, credential)

    def sign_out(self, token: str) -> None:
        with transaction(self._engine) as session:
            accounts.sign_out(session, token)

    def who(self, token: str) -> Person:
        with transaction(self._engine) as session:
            return accounts.who(session, token)

    def me(self, person: Person) -> Me:
        with transaction(self._engine) as session:
            counts = waiting(session, person.workspace_id)
        return Me(person.name, person.role, sum(counts.values()))

    def inbox(self, person: Person, fact: str | None, most: int) -> Inbox:
        with transaction(self._engine) as session:
            return inbox(session, person.workspace_id, most, fact)

    def ask_to_decide(
        self, person: Person, wanted: Sequence[decisions.Decision]
    ) -> decisions.Asked:
        with transaction(self._engine) as session:
            return decisions.ask(session, self._site, person, wanted)

    def decide(self, person: Person, credential: Json) -> list[decisions.Done]:
        with transaction(self._engine) as session:
            return decisions.carry_out(session, self._embedder, self._site, person, credential)

    def activity(
        self, person: Person, kind: Kind | None, before: datetime | None, most: int
    ) -> Activity:
        with transaction(self._engine) as session:
            return activity(session, person.workspace_id, kind, before, most)

    def access(self, person: Person) -> Access:
        here = person.workspace_id
        with transaction(self._engine) as session:
            keys = session.scalars(
                select(Passkey)
                .where(Passkey.workspace_id == here, Passkey.revoked_at.is_(None))
                .order_by(Passkey.id)
            ).all()
            people = session.scalars(
                select(Member)
                .where(Member.workspace_id == here, Member.removed_at.is_(None))
                .order_by(Member.id)
            )
            tokens = session.scalars(
                select(ApiToken)
                .where(ApiToken.workspace_id == here, ApiToken.revoked_at.is_(None))
                .order_by(ApiToken.id)
            )
            requests = session.scalars(
                select(AccessRequest)
                .where(
                    AccessRequest.workspace_id == here,
                    AccessRequest.last_at > func.now() - programs.WAITS_FOR,
                )
                .order_by(AccessRequest.last_at.desc())
            )
            invitations = session.scalars(
                select(Invitation)
                .where(
                    Invitation.workspace_id == here,
                    Invitation.used_at.is_(None),
                    Invitation.expires_at > func.now(),
                )
                .order_by(Invitation.id)
            )
            return Access(
                [
                    Known(
                        m.id, m.display_name, m.role, [_key(k) for k in keys if k.member_id == m.id]
                    )
                    for m in people
                ],
                [_token(t) for t in tokens],
                [
                    Knock(
                        r.id, programs.code_of(r.issuer, r.subject), r.issuer, r.client, r.last_at
                    )
                    for r in requests
                ],
                [Invited(i.name, i.role, i.expires_at) for i in invitations],
            )

    def _default(self, session: Session) -> int:
        found = session.scalar(select(Workspace.id).where(Workspace.slug == self._workspace))
        if found is None:
            raise Refused("The memory is not set up yet.", "Run `factkeeper init`.")
        return found


def _token(token: ApiToken) -> Token:
    issuer, subject = token.issuer, token.subject
    account = programs.code_of(issuer, subject) if issuer and subject else None
    return Token(token.id, token.name, token.scopes, token.created_at, token.expires_at, account)


def _key(key: Passkey) -> Key:
    return Key(
        key.id, key.name, accounts.fingerprint(key.public_key), key.created_at, key.last_used_at
    )
