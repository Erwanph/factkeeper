"""The public demo: its facts are quoted exactly, and its loader goes on after each signing."""

from pathlib import Path

import httpx2 as httpx
import pytest

import demo.__main__ as demo
from benchmark.interfaces import serve
from conftest import as_service
from factkeeper.api.app import create_app
from factkeeper.client.http import Client
from factkeeper.client.syncing import send_folder
from factkeeper.config import Settings
from helpers import TopicEmbedder
from test_people import Browser

ROWS = demo.load()
OWN = {"factkeeper", "outside-mail"}


@pytest.mark.parametrize(("scope", "folder"), demo.folders().items())
def test_every_fact_rests_on_the_words_of_a_document(scope: str, folder: Path) -> None:
    if scope not in OWN and not folder.is_dir():
        pytest.skip("`python -m demo` has not fetched this project yet")
    texts = [path.read_text("utf-8") for path in folder.glob("**/*.md")]
    unsupported = [
        row["key"]
        for row in ROWS
        if row.get("found_in", row["scope"]) == scope
        and not any(row["words"] in text for text in texts)
    ]
    assert unsupported == (["only-a-claim"] if scope == "factkeeper" else [])


def test_it_goes_on_after_each_signing_until_nothing_is_left(settings: Settings) -> None:
    running = as_service(settings)
    clusters = [row for row in ROWS if "decided to separate workloads by" in row["says"]]
    with (
        serve(lambda _: create_app(running, TopicEmbedder())) as url,
        httpx.Client(base_url=url) as web,
        Client(settings.model_copy(update={"url": url}), "cli") as client,
    ):
        send_folder(client, demo.folders()["outside-mail"], "cloud-platform")
        rina = Browser(web, "Rina")
        for left in (["two-clusters", "clusters-per-unit"], ["clusters-per-unit"], []):
            assert demo.propose(client, clusters) == left
            [waiting] = client.proposals()
            rina.decide("approve", fact=waiting["handle"], replaces=_ends(waiting))
        assert demo.propose(client, clusters) == []
        assert client.proposals() == []
        told = client.history("Cloud Platform", 800)["facts"]
    assert [(fact["object"], fact["when"]) for fact in told] == [
        ("namespaces in one cluster", "2019-06 to 2022-09-16"),
        ("a production and a non-production cluster", "2022-09-16 to 2026-06-05"),
        ("a live and a non-live cluster for each business unit", "since 2026-06-05"),
    ]


def _ends(fact: dict[str, dict[str, str] | None]) -> str | None:
    old = fact["would_replace"]
    return old["handle"] if old else None
