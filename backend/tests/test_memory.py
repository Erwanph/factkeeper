"""Storing documents and finding them again."""

from collections.abc import Sequence
from datetime import date
from random import Random
from zlib import crc32

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from factkeeper.db.models import EMBEDDING_WIDTH, Document, Passage, Recall
from factkeeper.errors import Conflict, NotFound, Refused
from factkeeper.memory import reading, search, sync
from factkeeper.memory.visible import Where
from helpers import Memory, TopicEmbedder


@pytest.fixture
def memory(session: Session) -> Memory:
    return Memory(session, "mine")


def test_only_new_and_changed_documents_are_wanted(memory: Memory) -> None:
    memory.add({"a.md": "one", "b.md": "two"})
    plan = memory.plan({"a.md": "one", "b.md": "changed", "c.md": "three"})
    assert (plan.wanted, plan.retired, plan.unchanged) == (["b.md", "c.md"], [], 1)
    assert memory.plan({"b.md": "two"}).retired == ["a.md"]


def test_a_changed_document_keeps_its_past_and_its_unchanged_vectors(memory: Memory) -> None:
    long = "\n\n".join(f"# Part {i}\n\n" + f"Sentence {i} about nothing. " * 20 for i in range(3))
    first = memory.store("a.md", long, date(2026, 1, 1)) if memory.plan({}) else None
    assert first == sync.Stored("a.md", 3, 3)
    changed = long.replace("Sentence 1", "Postgres 1")
    assert memory.store("a.md", changed, date(2026, 2, 1)) == sync.Stored("a.md", 3, 1)
    assert memory.store("a.md", changed, date(2026, 2, 1)).embedded == 0
    versions = memory.session.scalars(
        select(Document).where(Document.workspace_id == memory.id).order_by(Document.id)
    ).all()
    assert [(v.written_on, v.ended_on, v.retired_at is None) for v in versions] == [
        (date(2026, 1, 1), date(2026, 2, 1), False),
        (date(2026, 2, 1), None, True),
    ]


def test_a_secret_is_refused_by_the_service_too(memory: Memory) -> None:
    memory.plan({})
    with pytest.raises(Refused, match=r"Line 1 looks like a secret"):
        memory.store("a.md", "postgres://app:Zk3vQ9pL2xTr@db/app")  # gitleaks:allow
    assert memory.session.scalar(select(func.count(Document.id))) == 0


def test_two_folders_cannot_share_a_name(memory: Memory) -> None:
    memory.plan({}, "docs", "file://laptop/one")
    with pytest.raises(Conflict, match="file://laptop/one"):
        memory.plan({}, "docs", "file://laptop/two")
    # The same folder again keeps the name it has.
    assert memory.plan({}, "other-name", "file://laptop/one").source == "docs"


def test_recall_finds_by_meaning_and_by_words(memory: Memory) -> None:
    memory.add(
        {
            "db.md": "# Storage\n\nWe picked Postgres.",
            "food.md": "The oven is hot.",
            "names.md": "The flag risk_veto stops an order.",
        }
    )
    assert memory.ask("Which database?").items[0].path == "db.md"
    by_name = memory.ask("riskVeto")
    assert by_name.items[0].path == "names.md"
    assert by_name.items[0].words > 0.4


class Scattered(TopicEmbedder):
    """Texts point in all directions, so words cannot bring most of them to the front."""

    def encode(self, texts: Sequence[str]) -> list[np.ndarray]:
        vectors = []
        for one in texts:
            vector = np.zeros(EMBEDDING_WIDTH, np.float32)
            vector[:3] = np.random.default_rng(crc32(one.encode())).normal(size=3)
            vectors.append(vector / np.linalg.norm(vector))
        return vectors


def test_not_scoring_what_cannot_win_changes_nothing(memory: Memory) -> None:
    memory.embedder = Scattered()
    dice = Random(6)  # noqa: S311 (nothing secret)
    names = ["postgres", "oven", "login", "deploy", "risk", "veto", "cluster"]
    texts = [f"{dice.choice(names)} " * dice.randint(1, 9) + str(number) for number in range(150)]
    memory.add({f"{number}.md": text for number, text in enumerate(texts)})
    where, furthest = Where(memory.id), 0.0
    for one in names:
        vector = memory.embedder.encode([one])[0]
        # With room for all of them, every passage is scored in full.
        everything = search.passages(memory.session, where, one, vector, 1000)
        assert len(everything) == 150
        best = search.passages(memory.session, where, one, vector, 5)
        assert best == everything[:5]
        by_meaning = sorted((hit.similarity for hit in everything), reverse=True)
        furthest = max(furthest, by_meaning[4] - min(hit.similarity for hit in best))
    # Words brought one to the front from this far behind, so a shorter reach would have lost it.
    assert furthest > search.WORDS_WEIGHT / 2


def test_the_text_names_its_source_and_stays_in_the_budget(memory: Memory) -> None:
    body = "\n\n".join(f"# Part {i}\n\n" + f"Postgres note {i}. " * 30 for i in range(9))
    memory.add({"db.md": body}, date(2026, 3, 4))
    answer = memory.ask("postgres", budget=300)
    assert answer.found
    assert answer.tokens <= 300
    assert answer.left_out > 0
    assert answer.text.startswith("notes: db.md (2026-03-04, unverified)\n[P")
    assert all(
        one.cited.startswith("notes: db.md (2026-03-04, unverified)") for one in answer.items
    )
    assert answer.text.count("notes: db.md") == 1


def test_an_agent_hears_which_text_nobody_has_vouched_for(memory: Memory) -> None:
    memory.add({"a.md": "Backups go to Postgres."}, date(2026, 3, 1))
    before = memory.ask("Which database?")
    assert before.text.startswith("notes: a.md (2026-03-01, unverified)\n")
    opened = reading.open_passage(
        memory.session, memory.embedder, memory.id, int(before.items[0].handle[1:]), 500
    )
    assert opened.text.startswith("notes: a.md:1-1 (2026-03-01, unverified)\n")
    memory.vouch()
    assert memory.ask("Which database?").text.startswith("notes: a.md (2026-03-01)\n")


def test_it_says_when_it_knows_nothing(memory: Memory) -> None:
    assert not memory.ask("anything").found
    memory.add({"db.md": "Postgres"})
    answer = memory.ask("How long does bread need?")
    assert (answer.found, answer.items) == (False, [])
    assert "Nothing relevant found" in answer.text


def test_recall_can_look_at_a_past_day(memory: Memory) -> None:
    memory.add({"db.md": "Our database is Oracle."}, date(2026, 1, 1))
    memory.add({"db.md": "Our database is Postgres."}, date(2026, 6, 1))
    assert "Postgres" in memory.ask("database").text
    assert "Oracle" in memory.ask("database", as_of=date(2026, 5, 31)).text
    assert "Postgres" in memory.ask("database", as_of=date(2026, 6, 1)).text
    assert not memory.ask("database", as_of=date(2025, 12, 31)).found


def test_one_workspace_never_sees_another(session: Session, memory: Memory) -> None:
    other = Memory(session, "theirs")
    other.add({"db.md": "Their database password policy."}, name="theirs")
    theirs = other.ask("database").items[0].handle
    assert not memory.ask("database").found
    with pytest.raises(NotFound):
        reading.open_passage(session, memory.embedder, memory.id, int(theirs[1:]), 800)
    with pytest.raises(NotFound, match="Nothing was added yet"):
        memory.ask("database", scope="theirs")
    assert reading.scopes(session, memory.id) == []


def test_a_scope_limits_the_search(memory: Memory) -> None:
    memory.add({"a.md": "Postgres in the first"}, name="first")
    memory.add({"a.md": "Postgres in the second"}, name="second")
    assert {item.scope for item in memory.ask("postgres").items} == {"first", "second"}
    assert {item.scope for item in memory.ask("postgres", scope="second").items} == {"second"}


def test_every_recall_is_logged(memory: Memory) -> None:
    memory.add({"db.md": "Postgres"})
    answer = memory.ask("which database", budget=500)
    row = memory.session.scalars(select(Recall).where(Recall.workspace_id == memory.id)).one()
    assert (row.interface, row.client, row.query) == ("cli", "pytest", "which database")
    assert (row.budget_tokens, row.returned_tokens, row.item_count) == (500, answer.tokens, 1)


def test_opening_a_citation_shows_what_is_around_it(memory: Memory) -> None:
    parts = [f"# Part {i}\n\n" + f"Line {i}. " * 60 for i in range(5)]
    memory.add({"long.md": "\n\n".join(parts)})
    middle = memory.session.scalars(
        select(Passage.id).where(Passage.workspace_id == memory.id, Passage.position == 2)
    ).one()

    def opened(budget: int) -> reading.Opened:
        return reading.open_passage(memory.session, memory.embedder, memory.id, middle, budget)

    narrow, wide = opened(250), opened(5000)
    assert (narrow.first_line, narrow.last_line) == (9, 11)
    assert narrow.text.startswith("notes: long.md:9-11 (unverified)\n# Part 2")
    assert (wide.first_line, wide.last_line) == (1, 19)
    memory.add({"long.md": "short now"})
    assert "older version" in opened(250).text
