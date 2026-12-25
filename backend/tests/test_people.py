"""What the web app asks for a signed-in person, over HTTP."""

from datetime import date
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from conftest import as_service
from factkeeper.api.app import create_app
from factkeeper.cli import app as cli
from factkeeper.config import Settings
from factkeeper.db.models import AuditEvent, FactQuote, Signature, Workspace
from helpers import TopicEmbedder
from passkey import Device, Signer
from test_facts import Facts

LINE = "Billing runs on Postgres."
PROPOSAL = {"subject": "Billing", "relation": "runs on", "object": "Postgres", "evidence": LINE}


class Browser:
    """The web app, on behalf of one person with a passkey."""

    def __init__(self, client: httpx.Client, name: str = "", code: str | None = None) -> None:
        self.client = client
        self.device = Device()
        self.session = ""
        asked = self.send("/v1/join/ask", {"name": name, "code": code})
        joined = {"credential": self.device.create(asked), "device": "Chrome on Windows"}
        self.session = self.send("/v1/join", joined)["token"]

    def send(self, path: str, body: Any) -> Any:
        answer = self.client.post(path, json=body, headers=self.headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def get(self, path: str, **query: Any) -> Any:
        answer = self.client.get(path, params=query, headers=self.headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def decide(self, decision: str, **more: Any) -> Any:
        [done] = self.sign([{"decision": decision} | more])
        return done

    def sign(self, decisions: list[dict[str, Any]]) -> Any:
        asked = self.send("/v1/decisions/ask", {"decisions": decisions})
        return self.send("/v1/decisions", {"credential": self.device.get(asked["options"])})

    @property
    def headers(self) -> dict[str, str]:
        return {"Factkeeper-Session": self.session} if self.session else {}


def test_from_the_first_passkey_to_an_approved_fact(client: TestClient) -> None:
    welcome = {
        "has_owner": False,
        "origin": "http://localhost:3100",
        "api": "http://localhost:8100",
        "open_scopes": ["propose", "recall", "sync"],
        "issuer": None,
    }
    assert client.get("/v1/welcome").json() == welcome
    rina = Browser(client, "Rina")
    assert client.get("/v1/welcome").json()["has_owner"] is True

    proposed = client.post("/v1/facts", json=PROPOSAL, headers={"User-Agent": "claude-code/2.1"})
    handle = proposed.json()["fact"]["handle"]
    assert rina.get("/v1/me") == {"name": "Rina", "role": "owner", "waiting": 1}
    [item] = rina.get("/v1/inbox")["items"]
    assert (item["kind"], item["fact"]["handle"]) == ("agent", handle)
    assert item["fact"]["quotes"][0]["origin"] == "agent"
    # Without a token there is only the name that the program gives itself.
    said = item["fact"]["proposed_by"], item["fact"]["proposed_with"]
    assert said == (None, "claude-code/2.1")

    assert rina.decide("approve", fact=handle)["subject"] == handle
    assert rina.get("/v1/inbox")["items"] == []
    [again] = rina.get("/v1/inbox", fact=handle)["items"]
    assert again["fact"]["decided_by"] == "Rina"
    [signed] = rina.get("/v1/signatures", only=again["fact"]["signature"])
    assert handle in signed["document"]


PRIVATE = [
    ("GET", "/v1/me"),
    ("GET", "/v1/access"),
    ("GET", "/v1/activity"),
    ("POST", "/v1/decisions/ask"),
    ("POST", "/v1/decisions"),
]


def test_a_token_never_counts_as_a_person(client: TestClient) -> None:
    rina = Browser(client, "Rina")
    scopes = ["recall", "propose", "sync"]
    token = rina.decide("create_token", name="laptop", scopes=scopes)["secret"]
    assert client.get("/v1/scopes", headers={"Authorization": f"Bearer {token}"}).is_success
    body = {"decisions": [{"decision": "approve", "fact": "F1"}], "credential": {}}
    for method, path in PRIVATE:
        for headers in (
            {},
            {"Authorization": f"Bearer {token}"},
            {"Factkeeper-Session": token},
            {"Factkeeper-Session": f"Bearer {token}"},
        ):
            answer = client.request(
                method, path, headers=headers, json=body if method == "POST" else None
            )
            assert answer.status_code == 401, (method, path, headers)


def test_every_route_for_people_is_in_that_list(client: TestClient) -> None:
    """A new route that forgets to ask for a person should not get past this file."""
    described = client.get("/openapi.json").json()["paths"]
    wants_a_person = {
        (method.upper(), path)
        for path, methods in described.items()
        for method, route in methods.items()
        if any(one["name"] == "Factkeeper-Session" for one in route.get("parameters", []))
        and not any(one["name"] == "authorization" for one in route["parameters"])
    }
    assert wants_a_person == {*PRIVATE, ("POST", "/v1/sign-out")}


def test_a_visitor_may_look_at_the_inbox_and_change_nothing(settings: Settings) -> None:
    public = settings.model_copy(update={"open_scopes": "recall"})
    app = create_app(as_service(public), TopicEmbedder())
    with TestClient(app, base_url="http://localhost") as visitor:
        rina = Browser(visitor, "Rina")
        token = rina.decide("create_token", name="agent", scopes=["propose"])["secret"]
        agent = {"Authorization": f"Bearer {token}"}
        handle = visitor.post("/v1/facts", json=PROPOSAL, headers=agent).json()["fact"]["handle"]
        [item] = visitor.get("/v1/inbox").json()["items"]
        assert (item["fact"]["handle"], item["fact"]["proposed_by"]) == (handle, "agent")
        assert visitor.post("/v1/facts", json=PROPOSAL).status_code == 403
        assert visitor.get("/v1/inbox", headers=agent).status_code == 403


def test_who_did_what(client: TestClient) -> None:
    rina = Browser(client, "Rina")
    token = rina.decide("create_token", name="laptop", scopes=["recall", "propose"])["secret"]
    agent = {"User-Agent": "claude-code/2.1", "Authorization": f"Bearer {token}"}
    client.post("/v1/facts", json=PROPOSAL, headers=agent)
    client.post("/v1/recall", json={"query": "What does billing run on?"}, headers=agent)
    folder = {"name": "shop", "uri": "shop", "files": [{"path": "a.md", "sha256": "0" * 64}]}
    client.post("/v1/sync", json=folder)
    client.post("/v1/sync", json=folder | {"files": []})  # changes nothing, a.md never arrived

    seen = rina.get("/v1/activity")
    actions = [(event["kind"], event["action"]) for event in seen["events"]]
    assert seen["events"][0]["detail"] == {"changed": 1, "gone": 0}
    assert actions == [
        ("change", "sync"),
        ("recall", "recall"),
        ("change", "propose"),
        ("change", "create_token"),
        ("change", "passkey.add"),
    ]
    [reader] = seen["readers"]
    assert reader["who"] == "claude-code/2.1, token laptop"
    assert (reader["recalls"], reader["empty"]) == (1, 1)
    assert len(seen["days"]) == 30
    assert sum(day["recalls"] for day in seen["days"]) == 1
    assert seen["models"]["calls"] == 0

    changes = rina.get("/v1/activity", kind="change", most=2)["events"]
    assert [event["action"] for event in changes] == ["sync", "propose"]
    earlier = rina.get("/v1/activity", kind="change", before=changes[-1]["at"])["events"]
    assert [event["action"] for event in earlier] == ["create_token", "passkey.add"]


def test_who_gets_in(client: TestClient) -> None:
    rina = Browser(client, "Rina")
    code = rina.decide("invite", name="Budi", role="reader")["secret"]
    rina.decide("create_token", name="laptop", scopes=["recall"], days=30)
    access = rina.get("/v1/access")
    assert [one["name"] for one in access["invitations"]] == ["Budi"]
    assert [one["name"] for one in access["tokens"]] == ["laptop"]

    budi = Browser(client, code=code)
    access = budi.get("/v1/access")
    assert access["invitations"] == []
    assert [(one["name"], one["role"]) for one in access["people"]] == [
        ("Rina", "owner"),
        ("Budi", "reader"),
    ]
    [key] = access["people"][1]["passkeys"]
    assert key["name"] == "Chrome on Windows"
    assert len(key["fingerprint"].split()) == 4

    rina.decide("revoke", what="member", id=access["people"][1]["id"])
    assert client.get("/v1/me", headers=budi.headers).status_code == 401
    assert [one["name"] for one in rina.get("/v1/access")["people"]] == ["Rina"]


def test_whoever_has_the_database_can_invite_and_it_shows(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    rina = Browser(client, "Rina")
    monkeypatch.setenv("FACTKEEPER_DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("FACTKEEPER_OPEN_WORKSPACE", settings.open_workspace)
    result = CliRunner().invoke(cli, ["invite", "Mallory", "--role", "owner"])
    assert result.exit_code == 0, result.output
    link = result.stdout.strip().split()[-1]
    # Behind the "#", so that no server on the way writes the code into its log.
    address, code = link.split("#")
    assert address == "http://localhost:3100/join"

    mallory = Browser(client, code=code)
    assert mallory.get("/v1/me")["role"] == "owner"
    who = {event["who"] for event in rina.get("/v1/activity", kind="change")["events"]}
    assert "factkeeper invite" in who


def test_a_workspace_goes_with_everything_in_it(session: Session) -> None:
    memory = Facts(session, "to-delete")
    memory.add({"a.md": LINE}, date(2026, 6, 1))
    memory.propose("Billing", "runs on", "Postgres", LINE)
    Signer(session, memory.embedder, memory.id).decide("vouch", scope="notes")
    for mine in (True, False):
        for table in (FactQuote, AuditEvent, Signature):
            rows = session.scalars(select(table).where(table.workspace_id == memory.id)).all()
            assert bool(rows) == mine
        session.execute(delete(Workspace).where(Workspace.id == memory.id))
        session.expire_all()
