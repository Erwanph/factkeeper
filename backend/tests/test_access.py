"""Who may use the service, over REST and over MCP."""

import hashlib
import os
import sys
from typing import Any

import httpx2 as httpx
import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from factkeeper import mcp_tools
from factkeeper.config import Settings
from factkeeper.db.models import Member, Workspace
from passkey import unsigned


@pytest.fixture(scope="module")
def tokens(service: Settings) -> dict[str, str]:
    """One token per case. The database only ever holds their hashes."""
    engine = create_engine(service.database_url.get_secret_value())
    cases = {
        "reads": (["recall"], None, None),
        "syncs": (["sync"], None, None),
        "expired": (["recall"], "2020-01-01", None),
        "revoked": (["recall"], None, "2020-01-01"),
    }
    with Session(engine) as session, session.begin():
        workspace = session.scalar(select(Workspace.id))
        person = Member(workspace_id=workspace, subject="x", display_name="Rina", role="owner")
        session.add(person)
        session.flush()
        signature = unsigned(session, person)
    with engine.begin() as connection:
        for name, (scopes, expires, revoked) in cases.items():
            connection.execute(
                text(
                    "INSERT INTO api_tokens (workspace_id, signature_id, name,"
                    " token_sha256, scopes, expires_at, revoked_at)"
                    " SELECT id, :signature, :name, :hash, :scopes, :expires, :revoked"
                    " FROM workspaces"
                ),
                {
                    "signature": signature,
                    "name": name,
                    "hash": hashlib.sha256(name.encode()).digest(),
                    "scopes": scopes,
                    "expires": expires,
                    "revoked": revoked,
                },
            )
    engine.dispose()
    return {name: f"Bearer {name}" for name in cases}


def ask(service: Settings, **headers: str) -> httpx.Response:
    names = {name.replace("_", "-"): value for name, value in headers.items()}
    return httpx.post(f"{service.url}/v1/recall", json={"query": "x"}, headers=names)


def test_a_token_can_do_what_its_scopes_say(service: Settings, tokens: dict[str, str]) -> None:
    assert ask(service, authorization=tokens["reads"]).status_code == 200
    refused = ask(service, authorization=tokens["syncs"])
    assert refused.status_code == 403
    assert refused.headers["content-type"] == "application/problem+json"
    assert refused.json()["detail"] == "This needs the scope 'recall'."
    plan = {"name": "a", "uri": "a", "files": []}
    headers = {"Authorization": tokens["reads"]}
    assert httpx.post(f"{service.url}/v1/sync", json=plan, headers=headers).status_code == 403


@pytest.mark.parametrize("header", ["expired", "revoked", "Bearer wrong", "Basic reads", ""])
def test_a_bad_token_is_refused_even_where_none_is_needed(
    service: Settings, tokens: dict[str, str], header: str
) -> None:
    assert ask(service).status_code == 200
    assert ask(service, authorization=tokens.get(header, header)).status_code == 401


def test_a_web_page_cannot_reach_the_service_through_the_browser(service: Settings) -> None:
    assert ask(service, origin="http://localhost:3100").status_code == 200
    assert ask(service, origin="https://evil.example").status_code == 403
    # An address that an attacker points at this machine still carries the attacker's name.
    assert ask(service, host="evil.example").status_code == 400


@pytest.fixture(params=["http", "stdio"])
def agent(request: pytest.FixtureRequest, service: Settings) -> Client:
    """The two ways an agent can connect. Both have to behave the same."""
    if request.param == "http":
        return Client(f"{service.url}/mcp")
    environment = {**os.environ, "FACTKEEPER_URL": service.url}
    arguments = ["-m", "factkeeper.cli", "mcp"]
    return Client(StdioServerParameters(command=sys.executable, args=arguments, env=environment))


def said(result: Any) -> str:
    return "\n".join(block.text for block in result.content)


@pytest.mark.anyio
async def test_an_agent_recalls_and_opens_a_source(service: Settings, agent: Client) -> None:
    files = [{"path": "db.md", "sha256": hashlib.sha256(b"We picked Postgres.").hexdigest()}]
    plan = {"name": "shop", "uri": "shop", "files": files}
    if httpx.post(f"{service.url}/v1/sync", json=plan).json()["wanted"]:
        sent = {"scope": "shop", "path": "db.md", "body": "We picked Postgres."}
        httpx.put(f"{service.url}/v1/documents", json=sent).raise_for_status()

    async with agent as client:
        assert client.instructions == mcp_tools.INSTRUCTIONS
        answer = await client.call_tool("recall", {"query": "Which database?"})
        assert said(answer).startswith("shop: db.md (unverified)\n[P")
        assert answer.structured_content is None
        handle = said(answer).split("[")[1].split("]")[0]
        opened = await client.call_tool("open_source", {"handle": handle})
        assert said(opened) == "shop: db.md:1-1 (unverified)\nWe picked Postgres."
        wrong = await client.call_tool("open_source", {"handle": "P999999"})
        assert wrong.is_error
        assert "There is no passage P999999" in said(wrong)


@pytest.mark.anyio
async def test_an_agent_proposes_a_fact_and_cannot_rely_on_it(
    service: Settings, agent: Client
) -> None:
    fact = {"subject": "Oven", "relation": "bakes", "object": "bread", "evidence": "It does."}
    async with agent as client:
        proposed = await client.call_tool("propose_fact", fact)
        assert "only after a person has approved it" in said(proposed)
        handle = said(proposed).split()[2].rstrip(":")
        opened = said(await client.call_tool("open_source", {"handle": handle}))
        assert "Nobody has approved it yet" in opened
        assert "Oven" not in said(await client.call_tool("recall", {"query": "Oven bread"}))
        nothing = await client.call_tool("history", {"about": "a thing nobody knows"})
        assert nothing.is_error
        assert "agent-notes" not in said(await client.call_tool("list_scopes", {}))


@pytest.mark.anyio
async def test_the_tool_definitions_stay_small(agent: Client) -> None:
    async with agent as client:
        listed = await client.list_tools()
    names = [tool.name for tool in listed.tools]
    assert names == ["recall", "open_source", "propose_fact", "history", "list_scopes"]
    size = sum(len(tool.model_dump_json(by_alias=True, exclude_none=True)) for tool in listed.tools)
    # 900 tokens is the limit. This kind of JSON has about 3.6 characters per token.
    assert size + len(mcp_tools.INSTRUCTIONS) < 900 * 3.6


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
