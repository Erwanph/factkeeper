"""Who did what. The database refuses to change or delete these rows, see AuditEvent."""

from typing import Any, Literal

from sqlalchemy.orm import Session

from factkeeper.db.models import AuditEvent
from factkeeper.memory.caller import Caller

Kind = Literal["member", "agent", "rule", "system"]


def note(
    session: Session,
    workspace: int,
    kind: Kind,
    actor: str,
    action: str,
    subject: str = "",
    **detail: Any,
) -> None:
    session.add(
        AuditEvent(
            workspace_id=workspace,
            actor_kind=kind,
            actor=actor,
            action=action,
            subject=subject,
            detail=detail,
        )
    )


def note_caller(
    session: Session, caller: Caller, action: str, subject: str = "", **detail: Any
) -> None:
    """A program did it. The token says whose it is, and the name is what it calls itself."""
    if caller.token_id is not None:
        detail["token"] = caller.token_id
    name = caller.client or caller.interface
    note(session, caller.workspace_id, "agent", name, action, subject, **detail)
