"""What a client sends. It lives apart from the service, so that a client loads no database code."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Proposal:
    """A fact that somebody would like the memory to keep."""

    subject: str
    relation: str
    object: str
    evidence: str  # the words it is based on, or a citation such as P12
    scope: str | None = None
    since: date | None = None
    replaces: str | None = None  # a citation such as F12
