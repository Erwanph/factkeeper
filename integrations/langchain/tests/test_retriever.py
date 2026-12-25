"""These tests need a running service. backend/tests/test_integrations.py starts one for them.

It holds the four notes that are named there, and one approved fact.
"""

import os
from datetime import date
from typing import Any

import httpx
import pytest
from cited_answers import NOT_KNOWN, build
from langchain_core.language_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.retrievers import BaseRetriever
from langchain_tests.integration_tests import RetrieversIntegrationTests

from langchain_factkeeper import FactkeeperRefused, FactkeeperRetriever

URL = os.environ["FACTKEEPER_URL"]
QUESTION = "Which database?"


class TestWhatEveryRetrieverHasToDo(RetrieversIntegrationTests):
    @property
    def retriever_constructor(self) -> type[BaseRetriever]:
        return FactkeeperRetriever

    @property
    def retriever_constructor_params(self) -> dict[str, Any]:
        return {"url": URL}

    @property
    def retriever_query_example(self) -> str:
        return QUESTION


def test_every_document_says_where_it_comes_from_and_whom_to_trust() -> None:
    documents = FactkeeperRetriever(url=URL).invoke(QUESTION)
    trust = [document.metadata["trust"] for document in documents]
    assert trust[0] == "approved"
    assert set(trust[1:]) == {"unverified"}
    fact, passage = documents[:2]
    assert fact.page_content.startswith("Facts that a person approved:\n[F")
    source, handle = passage.metadata["source"], passage.id
    assert passage.page_content.startswith(f"shop: {source} (2026-03-04, unverified)\n[{handle}]")


def test_what_is_not_known_gives_no_document() -> None:
    assert FactkeeperRetriever(url=URL).invoke("What is the capital of Peru?") == []


def test_the_past_can_be_asked_about() -> None:
    retriever = FactkeeperRetriever(url=URL)
    assert retriever.invoke(QUESTION, as_of=date(2026, 3, 3)) == []
    then = FactkeeperRetriever(url=URL, as_of=date(2026, 3, 4)).invoke(QUESTION)
    assert {document.metadata["trust"] for document in then} == {"unverified"}


def test_a_refusal_says_why() -> None:
    with pytest.raises(FactkeeperRefused, match="attic"):
        FactkeeperRetriever(url=URL, scope="attic").invoke(QUESTION)
    with pytest.raises(FactkeeperRefused, match="token"):
        FactkeeperRetriever.model_validate({"url": URL, "token": "wrong"}).invoke(QUESTION)
    with pytest.raises(httpx.ConnectError):
        FactkeeperRetriever(url="http://127.0.0.1:9").invoke(QUESTION)


def asked(question: str, *answers: str) -> tuple[str, int]:
    """What the example agent says when the model gives these answers, and how many it needed."""
    left = iter([AIMessage(answer) for answer in answers])
    graph = build(FactkeeperRetriever(url=URL), GenericFakeChatModel(messages=left))
    said = graph.invoke({"question": question})["answer"]
    return said, len(answers) - len(list(left))


def test_the_example_lets_no_made_up_citation_through() -> None:
    [handle] = [document.id for document in FactkeeperRetriever(url=URL, k=1).invoke(QUESTION)]
    good = f"Billing runs on Postgres [{handle}]."
    assert asked(QUESTION, good, "never used") == (good, 1)
    assert asked(QUESTION, "It is Postgres [P999999].", good) == (good, 2)
    said, tries = asked(QUESTION, "It is Postgres.", "It is Postgres [P999999].", "never used")
    assert (said, tries) == ("No answer with a source. No note is called P999999.", 2)
    assert asked("What is the capital of Peru?", "Lima.") == (NOT_KNOWN, 0)
