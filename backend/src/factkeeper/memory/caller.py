"""Who is asking, and what they may do."""

import re
from dataclasses import dataclass

from factkeeper.errors import NotAllowed

_OURS = re.compile(r"factkeeper-(cli|mcp|web)/\S+(?: \((.+)\))?")


@dataclass(frozen=True)
class Caller:
    workspace_id: int
    scopes: frozenset[str]
    interface: str = "rest"
    client: str | None = None
    token_id: int | None = None

    def needs(self, scope: str) -> None:
        if scope not in self.scopes:
            raise NotAllowed(
                f"This needs the scope {scope!r}.",
                "Create a token that has it, and set FACTKEEPER_TOKEN.",
            )


def interface_of(user_agent: str | None) -> tuple[str, str | None]:
    """Our own programs name themselves, and the program they work for, in the User-Agent."""
    if match := _OURS.fullmatch(user_agent or ""):
        return match[1], match[2]
    return "rest", user_agent
