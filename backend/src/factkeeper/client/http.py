"""Talk to a running Factkeeper service."""

from dataclasses import asdict
from datetime import date
from types import TracebackType
from typing import Any, Self

import httpx2 as httpx

from factkeeper import __version__
from factkeeper.config import Settings
from factkeeper.contract import Proposal
from factkeeper.errors import Refused


class Unreachable(Exception):
    """No Factkeeper service answers at the configured address."""


class Client:
    """One method per REST route. The answers are the JSON of the service, unchanged."""

    def __init__(self, settings: Settings, interface: str, on_behalf_of: str | None = None) -> None:
        agent = f"factkeeper-{interface}/{__version__}"
        headers = {"User-Agent": f"{agent} ({on_behalf_of})" if on_behalf_of else agent}
        if settings.token is not None:
            headers["Authorization"] = f"Bearer {settings.token.get_secret_value()}"
        # Storing a long document takes a while, because every passage goes through the model.
        self._http = httpx.Client(
            base_url=settings.url, headers=headers, timeout=httpx.Timeout(300, connect=5)
        )
        self._url = settings.url

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, _: type[BaseException] | None, __: BaseException | None, ___: TracebackType | None
    ) -> None:
        self._http.close()

    def _send(self, method: str, path: str, **options: Any) -> Any:
        try:
            response = self._http.request(method, path, **options)
        except httpx.TransportError as error:
            raise Unreachable(f"No answer from {self._url} ({type(error).__name__}).") from error
        if response.headers.get("content-type", "").startswith("application/problem+json"):
            problem = response.json()
            raise Refused(problem["detail"], problem.get("hint", ""))
        if response.status_code == httpx.codes.UNPROCESSABLE_CONTENT:
            errors = response.json()["detail"]
            raise Refused("; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in errors))
        response.raise_for_status()
        return response.json()

    def recall(
        self, query: str, budget: int, scope: str | None = None, as_of: date | None = None
    ) -> dict[str, Any]:
        asked = {"query": query, "budget": budget, "scope": scope}
        answer: dict[str, Any] = self._send(
            "POST", "/v1/recall", json={**asked, "as_of": _iso(as_of)}
        )
        return answer

    def open_source(self, handle: str, budget: int) -> dict[str, Any]:
        handle = handle.strip().strip("[]")
        opened: dict[str, Any] = self._send("GET", f"/v1/open/{handle}", params={"budget": budget})
        return opened

    def history(self, about: str, budget: int) -> dict[str, Any]:
        asked = {"about": about, "budget": budget}
        found: dict[str, Any] = self._send("GET", "/v1/history", params=asked)
        return found

    def propose(self, proposal: Proposal) -> dict[str, Any]:
        sent = asdict(proposal) | {"since": _iso(proposal.since)}
        proposed: dict[str, Any] = self._send("POST", "/v1/facts", json=sent)
        return proposed

    def proposals(self) -> list[dict[str, Any]]:
        waiting: list[dict[str, Any]] = self._send("GET", "/v1/proposals")
        return waiting

    def export(self, scope: str | None) -> list[dict[str, Any]]:
        asked = {"scope": scope} if scope else {}
        facts: list[dict[str, Any]] = self._send("GET", "/v1/export", params=asked)
        return facts

    def signatures(self) -> list[dict[str, Any]]:
        signed: list[dict[str, Any]] = self._send("GET", "/v1/signatures")
        return signed

    def extract(self, scope: str) -> dict[str, Any]:
        """One request to the model, which may think for minutes."""
        step: dict[str, Any] = self._send(
            "POST", "/v1/extract", json={"scope": scope}, timeout=httpx.Timeout(1800, connect=5)
        )
        return step

    def scopes(self) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = self._send("GET", "/v1/scopes")
        return listed

    def plan_sync(self, name: str, uri: str, files: list[dict[str, str]]) -> dict[str, Any]:
        plan: dict[str, Any] = self._send(
            "POST", "/v1/sync", json={"name": name, "uri": uri, "files": files}
        )
        return plan

    def store_document(
        self, scope: str, path: str, body: str, written_on: date | None
    ) -> dict[str, Any]:
        sent = {"scope": scope, "path": path, "body": body, "written_on": _iso(written_on)}
        stored: dict[str, Any] = self._send("PUT", "/v1/documents", json=sent)
        return stored


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day else None
