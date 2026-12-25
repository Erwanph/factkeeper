"""Agents that sign in through an identity provider."""

import json
import os
import re
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx2 as httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient
from mcp.client import Client
from mcp.client.oauth import BrowserAuth
from mcp.shared.exceptions import MCPError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from conftest import as_service, serve
from factkeeper import programs
from factkeeper.api.app import create_app
from factkeeper.config import Settings
from factkeeper.db.models import AccessRequest
from factkeeper.identity import Account
from helpers import Memory, TopicEmbedder
from test_people import Browser, settings

__all__ = ["settings"]  # a fixture that the tests below use

ADDRESS = "https://memory.example.org/mcp"
SIGNPOST = "/.well-known/oauth-protected-resource/mcp"


class Provider:
    """What Factkeeper needs of an identity provider: a page about itself, and its public keys."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(65537, 2048)
        provider = self

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                page = provider.pages.get(self.path)
                self.send_response(200 if page else 404)
                self.end_headers()
                self.wfile.write(json.dumps(page).encode())

            def log_message(self, *_: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        self.issuer = f"http://localhost:{self.server.server_port}"
        where = f"http://127.0.0.1:{self.server.server_port}/keys"
        self.pages = {
            "/.well-known/openid-configuration": {"issuer": self.issuer, "jwks_uri": where},
            "/keys": {"keys": [self.published(self.key.public_key())]},
        }
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def published(key: rsa.RSAPublicKey) -> dict[str, Any]:
        return {**jwt.algorithms.RSAAlgorithm.to_jwk(key, as_dict=True), "kid": "1", "use": "sig"}

    def token(self, key: Any = None, algorithm: str = "RS256", **changes: Any) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": ADDRESS,
            "sub": "rina",
            "client_id": "an-agent",
            "scope": "recall propose",
            "iat": now,
            "exp": now + 600,
        }
        kept = {name: value for name, value in (claims | changes).items() if value is not None}
        return jwt.encode(kept, key or self.key, algorithm, {"kid": "1"})

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def provider() -> Iterator[Provider]:
    provider = Provider()
    yield provider
    provider.close()


@pytest.fixture
def client(settings: Settings, provider: Provider) -> Iterator[TestClient]:
    """A service that others can reach. Without a token it does nothing."""
    ours = {"open_scopes": "", "public_url": ADDRESS[:-4], "oauth_issuer": provider.issuer}
    app = create_app(as_service(settings.model_copy(update=ours)), TopicEmbedder())
    with TestClient(app, base_url="http://localhost") as client:
        yield client


def call(client: TestClient, token: str | None, tool: str = "list_scopes", **given: Any) -> Any:
    asked = {"name": tool, "arguments": given}
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": asked},
        headers={"Accept": "application/json, text/event-stream"}
        | ({"Authorization": f"Bearer {token}"} if token else {}),
    )


def said(answer: Any) -> str:
    assert answer.status_code == 200, answer.text
    text: str = answer.json()["result"]["content"][0]["text"]
    return text


def test_a_client_hears_where_to_sign_in(client: TestClient, provider: Provider) -> None:
    refused = call(client, None)
    assert refused.status_code == 401
    challenge = refused.headers["www-authenticate"]
    assert f'resource_metadata="https://memory.example.org{SIGNPOST}"' in challenge
    assert 'scope="recall propose"' in challenge
    page = client.get(SIGNPOST).json()
    assert (page["resource"], page["authorization_servers"]) == (ADDRESS, [provider.issuer])


def test_an_owner_lets_an_account_in_and_out_again(client: TestClient, provider: Provider) -> None:
    rina = Browser(client, "Rina")
    refused = call(client, provider.token())
    assert refused.status_code == 403
    [asked] = rina.get("/v1/access")["requests"]
    assert asked["client"] == "an-agent"
    # The person reads the code from the agent, and compares it with the one on the page.
    assert f"It shows as {asked['account']} " in refused.json()["error"]["message"]

    rina.decide("let_in", request=asked["id"], name="laptop", scopes=["recall"])
    access = rina.get("/v1/access")
    assert access["requests"] == []
    [program] = access["tokens"]
    assert (program["name"], program["account"]) == ("laptop", asked["account"])
    assert "The memory is empty" in said(call(client, provider.token()))
    # The provider would allow this, and the owner did not.
    fact = {"subject": "A", "relation": "is", "object": "B", "evidence": "x"}
    assert "scope 'propose'" in said(call(client, provider.token(), "propose_fact", **fact))
    # The owner allows this, and the person did not agree to it at the provider.
    assert "scope 'recall'" in said(call(client, provider.token(scope="openid")))

    rina.decide("revoke", what="token", id=program["id"])
    assert call(client, provider.token()).status_code == 403


def forged(provider: Provider) -> dict[str, str]:
    other = rsa.generate_private_key(65537, 2048)
    header, claims, signature = provider.token().split(".")
    longer = jwt.utils.base64url_encode(
        jwt.utils.base64url_decode(claims).replace(b"rina", b"budi")
    ).decode()
    return {
        "for another address": provider.token(aud="https://other.example.org/mcp"),
        "for no address": provider.token(aud=None),
        "from another provider": provider.token(iss="https://other.example.org"),
        "too old": provider.token(exp=int(time.time()) - 60),
        "good for ever": provider.token(exp=None),
        "about nobody": provider.token(sub=None),
        "signed by somebody else": provider.token(other),
        "signed in another way": provider.token(ec.generate_private_key(ec.SECP256R1()), "ES256"),
        "signed with a secret": provider.token("x" * 32, "HS256"),
        "not signed": jwt.encode(
            jwt.decode(provider.token(), options={"verify_signature": False}), "", "none"
        ),
        "changed later": f"{header}.{longer}.{signature}",
        "no token at all": "a.b.c",
    }


def test_a_forged_token_opens_nothing(client: TestClient, provider: Provider) -> None:
    rina = Browser(client, "Rina")
    for what, token in forged(provider).items():
        answer = call(client, token)
        assert answer.status_code == 401, what
        assert "This token is not valid." in answer.json()["error"]["message"]
    assert rina.get("/v1/access")["requests"] == []


def test_it_is_good_for_mcp_only(client: TestClient, provider: Provider) -> None:
    headers = {"Authorization": f"Bearer {provider.token()}"}
    assert client.post("/v1/recall", json={"query": "x"}, headers=headers).status_code == 401


def test_a_provider_that_is_away_does_not_sign_anybody_out(
    client: TestClient, provider: Provider
) -> None:
    pages, provider.pages = provider.pages, {}
    # With a 401 here, every agent would throw its token away and ask its person to sign in again.
    assert call(client, provider.token()).status_code == 503
    provider.pages = pages
    assert call(client, provider.token()).status_code == 403


def test_only_the_newest_requests_are_kept(session: Session) -> None:
    memory = Memory(session, "mine")
    codes = [
        programs.knock(
            session, memory.id, Account("https://a.example", f"user-{n}", "x", frozenset())
        )
        for n in range(programs.MOST_WAITING + 5)
    ]
    assert len(set(codes)) == len(codes)
    here = AccessRequest.workspace_id == memory.id
    assert session.scalar(select(func.count(AccessRequest.id)).where(here)) == programs.MOST_WAITING


def test_strangers_share_a_limit(settings: Settings) -> None:
    app = create_app(
        as_service(settings.model_copy(update={"open_per_minute": 3})), TopicEmbedder()
    )
    with TestClient(app, base_url="http://localhost") as client:
        answers = [client.post("/v1/recall", json={"query": "x"}) for _ in range(8)]
        # A new minute may begin in between, so at most the first six get through.
        assert answers[0].status_code == 200
        assert answers[-1].status_code == 429
        assert 0 < int(answers[-1].headers["Retry-After"]) <= 60
        assert client.get("/health/live").status_code == 200
        # A wrong token is looked at, and turned away for what it is.
        assert client.get("/v1/scopes", headers={"Authorization": "Bearer x"}).status_code == 401


HERE = Path(__file__).parent / "identity"


@pytest.mark.skipif(
    not (HERE / "node_modules").exists() and "CI" not in os.environ,
    reason="needs `npm ci` in tests/identity",
)
@pytest.mark.anyio
async def test_the_whole_way_with_a_certified_provider(settings: Settings, engine: Engine) -> None:
    """The official MCP client, a real provider, and a person who clicks through its pages."""
    with socket.create_server(("127.0.0.1", 0)) as free:
        issuer = f"http://localhost:{free.getsockname()[1]}"

    async def click_through(start: str) -> None:
        async with httpx.AsyncClient(follow_redirects=True) as person:
            page = await person.get(start)
            while form := re.search(r'<form[^>]* action="([^"]+)"', page.text):
                prompt = re.search(r'name="prompt" value="(\w+)"', page.text)
                assert prompt
                answers = {"prompt": prompt[1], "login": "rina", "password": "x"}
                page = await person.post(form[1], data=answers)

    def app_at(url: str) -> Any:
        ours = {"open_scopes": "", "public_url": url, "oauth_issuer": issuer}
        return create_app(as_service(settings.model_copy(update=ours)), TopicEmbedder())

    with serve(app_at) as url:
        command = ["node", "provider.mjs", issuer, f"{url}/mcp"]
        with subprocess.Popen(command, cwd=HERE, stdout=subprocess.PIPE, text=True) as process:
            try:
                assert process.stdout
                assert any("ready" in line for line in process.stdout)
                agent = BrowserAuth("An agent", open_url=click_through)
                told = pytest.RaisesExc(MCPError, match=r"It shows as [A-Z2-7]{4}-[A-Z2-7]{4} on")
                with pytest.RaisesGroup(told, flatten_subgroups=True):
                    async with Client(f"{url}/mcp", auth=agent) as client:
                        await client.list_tools()
                with httpx.Client(base_url=url) as web:
                    rina = Browser(web, "Rina")  # type: ignore[arg-type]
                    [asked] = rina.get("/v1/access")["requests"]
                    rina.decide("let_in", request=asked["id"], name="laptop", scopes=["recall"])
                async with Client(f"{url}/mcp", auth=agent) as client:
                    answer = await client.call_tool("list_scopes", {})
                    assert "The memory is empty" in answer.content[0].text  # type: ignore[union-attr]
            finally:
                process.terminate()
