"""The MCP tools in a small process beside the agent. Everything they return comes over HTTP."""

from collections.abc import Callable
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context

from factkeeper import mcp_tools
from factkeeper.client.http import Client, Unreachable
from factkeeper.config import Settings
from factkeeper.errors import Refused


class OverHttp:
    def __init__(self, client: Client) -> None:
        self._client = client

    def recall(self, query: str, budget: int, scope: str | None, as_of: date | None) -> str:
        return self._text(lambda: self._client.recall(query, budget, scope, as_of))

    def open_source(self, handle: str, budget: int) -> str:
        return self._text(lambda: self._client.open_source(handle, budget))

    @staticmethod
    def _text(ask: Callable[[], dict[str, Any]]) -> str:
        try:
            return str(ask()["text"])
        except Unreachable as error:
            raise Refused(str(error), "Ask the user to start Factkeeper.") from error


def serve(settings: Settings) -> None:
    clients: dict[str | None, Client] = {}

    def backend_for(context: Context) -> OverHttp:
        params = context.session.client_params
        name = f"{params.client_info.name} {params.client_info.version}" if params else None
        if name not in clients:
            clients[name] = Client(settings, "mcp", name)
        return OverHttp(clients[name])

    mcp_tools.build(backend_for).run("stdio")
