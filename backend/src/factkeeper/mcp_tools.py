"""The MCP tools. Their descriptions are part of every agent's prompt, so they stay short.

The same definitions serve two ways in. Over HTTP the tools call the service directly. Over stdio
they run in a small process next to the agent and call the service through its REST API.
"""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Protocol

from mcp.server.caching import CacheHint
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from factkeeper import __version__
from factkeeper.errors import Refused

INSTRUCTIONS = (
    "The user's own project memory: decisions, reasons, plans and notes, each with its source and"
    " date. Ask it with recall before you search files for why something was decided, how a"
    " project is set up, or what changed."
)
HOUR = 3_600_000


class Backend(Protocol):
    """What the tools need. Each method returns the text that the agent reads."""

    def recall(self, query: str, budget: int, scope: str | None, as_of: date | None) -> str: ...

    def open_source(self, handle: str, budget: int) -> str: ...


Budget = Annotated[int, Field(ge=100, le=8000, description="Most tokens to return")]


def build(backend_for: Callable[[Context], Backend]) -> MCPServer:
    server = MCPServer(
        "factkeeper",
        title="Factkeeper",
        version=__version__,
        instructions=INSTRUCTIONS,
        # The tools are the same for everyone and change only with a release.
        cache_hints={"tools/list": CacheHint(ttl_ms=HOUR, scope="public")},
        log_level=None,
    )
    reads = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(annotations=reads, structured_output=False)
    def recall(
        ctx: Context,
        query: Annotated[str, Field(max_length=2000, description="A full question")],
        budget: Budget = 800,
        scope: Annotated[str | None, Field(description="Only this project")] = None,
        as_of: Annotated[date | None, Field(description="What was true on this day")] = None,
    ) -> str:
        """Search the memory. Returns short passages, each with a citation such as [P12]."""
        with _shown():
            return backend_for(ctx).recall(query, budget, scope, as_of)

    @server.tool(annotations=reads, structured_output=False)
    def open_source(
        ctx: Context,
        handle: Annotated[str, Field(description="A citation from recall, such as P12")],
        budget: Budget = 1500,
    ) -> str:
        """Read the text around a citation, with its file and line numbers."""
        with _shown():
            return backend_for(ctx).open_source(handle, budget)

    return server


class _shown:
    """Turn a refusal into a tool error that the agent can read and act on."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, _: object, error: BaseException | None, __: object) -> None:
        if isinstance(error, Refused):
            raise ToolError(str(error)) from None
