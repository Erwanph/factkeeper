"""The door in front of the MCP tools. An agent without a valid token hears where to sign in."""

from dataclasses import replace
from typing import Any

from mcp.server.auth.routes import build_resource_metadata_url
from mcp_types import INVALID_REQUEST
from pydantic import AnyHttpUrl
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from factkeeper.errors import NotSignedIn, Refused
from factkeeper.service import Service

# What an agent can ask for. Adding documents is for the command line, which has a token.
FOR_AGENTS = ["recall", "propose"]


class Door:
    """Finds out who is calling before anything else happens, and leaves it for the tools."""

    def __init__(self, inside: ASGIApp, service: Service, address: str) -> None:
        self._inside = inside
        self._service = service
        self._challenge = 'Bearer realm="factkeeper"'
        if service.provider:
            scopes = " ".join(FOR_AGENTS)
            where = f'resource_metadata="{signpost_url(address)}", scope="{scopes}"'
            self._challenge += f", {where}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            try:
                caller = await run_in_threadpool(
                    self._service.agent, headers.get("authorization"), headers.get("user-agent")
                )
            except Refused as error:
                await self._refuse(error)(scope, receive, send)
                return
            scope.setdefault("state", {})["caller"] = replace(caller, interface="mcp")
        await self._inside(scope, receive, send)

    def _refuse(self, error: Refused) -> JSONResponse:
        """As a JSON-RPC error, because that is what an MCP client shows to the person."""
        body = {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": INVALID_REQUEST, "message": str(error)},
        }
        challenge = {"WWW-Authenticate": self._challenge} if isinstance(error, NotSignedIn) else {}
        return JSONResponse(body, error.status, challenge)


def signpost_url(address: str) -> str:
    """Where a client looks for the page below. RFC 9728 puts it at the root of the host."""
    return str(build_resource_metadata_url(AnyHttpUrl(address)))


def signpost(address: str, issuer: str) -> dict[str, Any]:
    """The public page that tells a client which provider to go to (RFC 9728).

    The library can write it too, and adds a slash to the name of some providers. A client compares
    that name letter by letter, so it stays as it was set.
    """
    return {
        "resource": address,
        "resource_name": "Factkeeper",
        "authorization_servers": [issuer],
        "scopes_supported": FOR_AGENTS,
        "bearer_methods_supported": ["header"],
    }
