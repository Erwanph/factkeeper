"""What programs sign in with: a token from this service, or an account at the identity provider."""

import base64
import hashlib
from datetime import timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from factkeeper.db.models import AccessRequest, ApiToken
from factkeeper.identity import Account

# Whoever stops trying is forgotten, and the newest push out the oldest. So nobody can fill it up.
WAITS_FOR = timedelta(days=7)
MOST_WAITING = 20

_COUNTS = (
    ApiToken.revoked_at.is_(None),
    or_(ApiToken.expires_at.is_(None), ApiToken.expires_at > func.now()),
)


def with_token(session: Session, secret: str) -> ApiToken | None:
    found = hashlib.sha256(secret.encode()).digest()
    return session.scalar(select(ApiToken).where(ApiToken.token_sha256 == found, *_COUNTS))


def with_account(session: Session, workspace: int, account: Account) -> ApiToken | None:
    return session.scalar(
        select(ApiToken).where(
            ApiToken.workspace_id == workspace,
            ApiToken.issuer == account.issuer,
            ApiToken.subject == account.subject,
            *_COUNTS,
        )
    )


def knock(session: Session, workspace: int, account: Account) -> str:
    """Write down that an account wants in. Gives back the code that an owner will see."""
    session.execute(
        insert(AccessRequest)
        .values(
            workspace_id=workspace,
            issuer=account.issuer,
            subject=account.subject,
            client=account.client,
        )
        .on_conflict_do_update(
            index_elements=["workspace_id", "issuer", "subject"],
            set_={"client": account.client, "last_at": func.now()},
        )
    )
    here = AccessRequest.workspace_id == workspace
    newest = (
        select(AccessRequest.id)
        .where(here, AccessRequest.last_at > func.now() - WAITS_FOR)
        .order_by(AccessRequest.last_at.desc(), AccessRequest.id.desc())
        .limit(MOST_WAITING)
    )
    session.execute(delete(AccessRequest).where(here, AccessRequest.id.not_in(newest)))
    return code_of(account.issuer, account.subject)


def code_of(issuer: str, subject: str) -> str:
    """Short enough to compare by eye, such as "K7QF-2M9P". The name that a provider gives an
    account says nothing to an owner, so the person reads them this code instead."""
    found = base64.b32encode(hashlib.sha256(f"{issuer} {subject}".encode()).digest()).decode()
    return f"{found[:4]}-{found[4:8]}"
