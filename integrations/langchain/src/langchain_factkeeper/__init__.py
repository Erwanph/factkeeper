"""A LangChain retriever for Factkeeper, the agent memory you can audit."""

from datetime import date
from importlib.metadata import version
from typing import Any

import httpx
from langchain_core.callbacks import (
    AsyncCallbackManagerForRetrieverRun,
    CallbackManagerForRetrieverRun,
)
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import Field, SecretStr

__all__ = ["FactkeeperRefused", "FactkeeperRetriever"]


class FactkeeperRefused(Exception):
    """The service understood the question and said no. The message says why and what to do."""


class FactkeeperRetriever(BaseRetriever):
    """Ask a Factkeeper service. Returns facts first, then passages, the best of each kind first.

    `page_content` is what an agent would read: the text with its source, its day, its citation and
    a warning where nobody vouches for it. So a prompt that only joins the documents keeps all of
    that. The same is in `metadata`, for a program that wants to sort some of them out.

    An empty list means that the memory does not know. It never pads the result with weak matches.
    """

    url: str = "http://127.0.0.1:8100"
    token: SecretStr | None = None
    budget: int = Field(default=800, ge=100, le=8000)
    """Most tokens to return in all."""
    scope: str | None = None
    """Only this project."""
    as_of: date | None = None
    """What was true on this day."""
    k: int | None = Field(default=None, ge=1)
    """Most documents to return. The budget usually decides before this does."""

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
        k: int | None = None,
        as_of: date | None = None,
    ) -> list[Document]:
        with httpx.Client(**self._connection()) as http:
            return _documents(http.post("/v1/recall", json=self._ask(query, as_of)), k or self.k)

    async def _aget_relevant_documents(
        self,
        query: str,
        *,
        run_manager: AsyncCallbackManagerForRetrieverRun,
        k: int | None = None,
        as_of: date | None = None,
    ) -> list[Document]:
        async with httpx.AsyncClient(**self._connection()) as http:
            answer = await http.post("/v1/recall", json=self._ask(query, as_of))
        return _documents(answer, k or self.k)

    def _connection(self) -> dict[str, Any]:
        headers = {"User-Agent": f"langchain-factkeeper/{version('langchain-factkeeper')}"}
        if self.token is not None:
            headers["Authorization"] = f"Bearer {self.token.get_secret_value()}"
        return {"base_url": self.url, "headers": headers, "timeout": 30}

    def _ask(self, query: str, as_of: date | None) -> dict[str, Any]:
        day = as_of or self.as_of
        asked = {"query": query, "budget": self.budget, "scope": self.scope}
        return asked | {"as_of": day.isoformat() if day else None}


def _documents(answer: httpx.Response, most: int | None) -> list[Document]:
    if answer.headers.get("content-type", "").startswith("application/problem+json"):
        problem = answer.json()
        raise FactkeeperRefused(f"{problem['detail']} {problem.get('hint', '')}".strip())
    answer.raise_for_status()
    return [_document(item) for item in answer.json()["items"][:most]]


def _document(item: dict[str, Any]) -> Document:
    """`trust` is "approved" or "unreviewed" for a fact. A passage is "vouched" or "unverified"."""
    vouched = "unverified" if item["origin"] == "imported" else "vouched"
    return Document(
        id=item["handle"],
        page_content=item["cited"],
        metadata={
            "handle": item["handle"],
            "source": item["path"],
            "scope": item["scope"],
            "written_on": item["written_on"],
            "trust": item["fact"]["trust"] if item["fact"] else vouched,
            "similarity": item["similarity"],
        },
    )
