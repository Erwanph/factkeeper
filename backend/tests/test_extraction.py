"""Reading facts with a model: what it is shown, what is believed, and what a request may cost."""

from collections.abc import Iterator
from datetime import date
from uuid import uuid4

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from conftest import temporary_database
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Fact, FactPair, ModelCall
from factkeeper.errors import Conflict
from factkeeper.extraction import Extractor, Step, count_unread
from factkeeper.llm import WAITS, ModelFailed
from factkeeper.memory.sync import find_source
from factkeeper.memory.views import FactView, views
from helpers import Endpoint, Memory, answer

DAY = date(2026, 3, 1)


@pytest.fixture(scope="module")
def own_engine() -> Iterator[Engine]:
    """A database of its own, because the extraction commits what it stores."""
    with temporary_database() as settings:
        engine = make_engine(settings)
        migrate.upgrade(engine)
        yield engine
        engine.dispose()


class Shop(Memory):
    """One workspace whose documents a model reads. Its answers come from a script."""

    def __init__(self, engine: Engine, session: Session) -> None:
        super().__init__(session, uuid4().hex)
        self.engine = engine
        self.batch_tokens = 24_000
        self.asked: list[str] = []

    def write(self, files: dict[str, str]) -> None:
        self.add(files, DAY)
        self.vouch()
        self.session.commit()

    def step(self, *replies: httpx.Response | str) -> Step:
        """Do one step with these answers of the model."""
        endpoint = Endpoint(*(answer(r) if isinstance(r, str) else r for r in replies))
        model = endpoint.connect(self.engine, "test", self.id)
        reader = Extractor(self.engine, self.embedder, model, self.id, self.batch_tokens)
        try:
            return reader.step(self.source)
        finally:
            self.session.expire_all()
            self.asked += [body["messages"][1]["content"] for body in endpoint.bodies]

    @property
    def source(self) -> int:
        source = find_source(self.session, self.id, "notes").id
        self.session.commit()
        return source

    @property
    def unread(self) -> int:
        return count_unread(self.session, self.id, self.source)

    @property
    def facts(self) -> list[FactView]:
        ids = select(Fact.id).where(Fact.workspace_id == self.id).order_by(Fact.id)
        return views(self.session, self.id, self.session.scalars(ids).all(), with_quotes=True)


@pytest.fixture
def shop(own_engine: Engine) -> Iterator[Shop]:
    with Session(own_engine) as session:
        yield Shop(own_engine, session)


NOTE = """# Storage

Orders are kept in Postgres since March 2026.

| Data | Kept for |
| --- | --- |
| Orders | 90 days |
"""


def test_the_model_reads_numbered_lines_and_the_quote_is_cut_from_the_document(shop: Shop) -> None:
    shop.write({"docs/db.md": NOTE})
    step = shop.step(
        "2 | Orders | topic | are kept in | Postgres | tool | 2026-03 | -\n"
        "4 | Orders | topic | are kept for | 90 days | value | - | -"
    )
    assert shop.asked == [
        "The project is called notes.\n\n# docs/db.md (2026-03-01)\n1 # Storage\n"
        "2 Orders are kept in Postgres since March 2026.\n3 | Data | Kept for |\n"
        "4 | Orders | 90 days |"
    ]
    assert step == Step(passages=1, facts=2)
    place, limit = shop.facts
    assert (place.statement, place.when) == ("Orders are kept in Postgres", "since 2026-03")
    assert (place.trust, place.decided_by) == ("unreviewed", "owner-file")
    assert [(q.text, q.first_line) for q in place.quotes] == [
        ("Orders are kept in Postgres since March 2026.", 3)
    ]
    assert (limit.object, limit.object_id, limit.when) == ("90 days", None, "as of 2026-03-01")


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("2 | Orders | topic | are kept in | Oracle | tool | - | -", "not in the lines"),
        ("4 | Orders | topic | are kept for | 91 days | value | - | -", "not in the lines"),
        ("2 | Invoices | topic | are kept in | Postgres | tool | - | -", "not in the lines"),
        ("9 | Orders | topic | are kept in | Postgres | tool | - | -", "no such lines"),
        ("3-1 | Orders | topic | are kept in | Postgres | tool | - | -", "no such lines"),
        ("two | Orders | topic | are kept in | Postgres | tool | - | -", "no such lines"),
        ("2 | Orders | topic | are kept in | Postgres", "not eight fields"),
        ("2 | Orders | topic | | Postgres | tool | - | -", "too long or empty"),
        (
            "2 | Orders | topic | are kept in | Postgres | tool | 2026-03 | 2026-01",
            "dates do not fit",
        ),
    ],
)
def test_what_the_lines_do_not_say_is_dropped(shop: Shop, line: str, reason: str) -> None:
    shop.write({"docs/db.md": NOTE})
    assert shop.step(line) == Step(passages=1, dropped={reason: 1})
    assert shop.facts == []


@pytest.mark.parametrize(
    ("since", "stored"),
    [("2026-03-15", date(2026, 3, 15)), ("2026", date(2026, 1, 1)), ("2019", None), ("soon", None)],
)
def test_a_year_that_the_document_does_not_know_is_left_out(
    shop: Shop, since: str, stored: date | None
) -> None:
    shop.write({"docs/db.md": NOTE})
    shop.step(f"2 | Orders | topic | are kept in | Postgres | tool | {since} | -")
    assert shop.facts[0].valid_from == stored


def test_a_long_line_is_cut_after_a_sentence(shop: Shop) -> None:
    first = "The shop keeps its orders in Postgres because one database is enough for all of it."
    second = "It was Oracle before, which nobody on the team knew how to run or to repair at night."
    third = "The move took two weekends, and since then no order was lost and no backup has failed."
    shop.write({"a.md": f"{first} {second} {third}"})
    shop.step("2 | shop | system | used before | Oracle | tool | - | -")
    assert shop.asked[0].splitlines()[-2:] == [f"1 {first}", f"2 {second} {third}"]
    assert shop.facts[0].quotes[0].text == f"{second} {third}"


def test_text_is_read_once_and_only_what_changed_is_read_again(shop: Shop) -> None:
    shop.write({"a.md": "One.", "b.md": "Two."})
    shop.batch_tokens = 1
    assert shop.step("NONE") == Step(passages=1, left=1)
    assert shop.step("NONE") == Step(passages=1, left=0)
    assert shop.step() == Step()  # nothing to read or to compare, so nothing is asked
    shop.write({"a.md": "One.", "b.md": "Three."})
    shop.step("NONE")
    assert [question.splitlines()[-1] for question in shop.asked] == [
        "1 One.",
        "1 Two.",
        "1 Three.",
    ]


def test_an_answer_that_was_cut_off_counts_up_to_its_last_fact(shop: Shop) -> None:
    shop.write({"a.md": "Bread needs an oven.", "b.md": "Login needs a password.", "c.md": "Four."})
    cut = "1 | Bread | topic | needs | an oven | value | - | -\n2 | Login | topic | needs | a pass"
    assert shop.step(
        answer(cut.replace("a pass", "a password | value | - | -\n3 | F"), finish="length")
    ) == Step(passages=1, facts=2, dropped={"not eight fields": 1}, left=2)
    with pytest.raises(ModelFailed, match="cut off before"):
        shop.step(answer("1 | Login | topic | nee", finish="length"))
    assert shop.unread == 2


def test_an_answer_that_is_no_list_of_facts_marks_nothing_as_read(shop: Shop) -> None:
    shop.write({"a.md": "One."})
    chatter = "I would be happy to help you with these documents!"
    with pytest.raises(ModelFailed, match="agreed form"):
        shop.step(*[chatter] * (len(WAITS) + 1))
    assert shop.unread == 1
    assert shop.step(chatter, "NONE").passages == 1


def test_then_the_facts_that_sound_alike_are_compared(shop: Shop) -> None:
    shop.write(
        {"a.md": "The database is Oracle.", "b.md": "Postgres is the database since June 2026."}
    )
    shop.step(
        "1 | database | topic | is | Oracle | tool | - | -\n"
        "2 | database | topic | is | Postgres | tool | 2026-06 | -"
    )
    assert shop.step("1 | replaced\nDONE") == Step(compared=1)
    assert shop.asked[-1] == (
        "1 | A: database is Oracle (as of 2026-03-01) | B: database is Postgres (since 2026-06)"
    )
    old, new = shop.facts
    assert (old.status, old.when) == ("superseded", "until 2026-06")
    assert [mention.handle for mention in new.replaced] == [old.handle]
    assert shop.step() == Step()
    # The names that are in use go along with the next text.
    shop.write({"c.md": "Something else."})
    shop.step("NONE")
    assert (
        "Write a name like this when you mean the same: database; Oracle; Postgres"
        in (shop.asked[-1])
    )


def test_an_empty_comparison_is_agreement_only_when_it_is_complete(shop: Shop) -> None:
    shop.write({"a.md": "The database is Oracle.", "b.md": "Postgres is the database."})
    shop.step(
        "1 | database | topic | is | Oracle | tool | - | -\n"
        "2 | database | topic | is | Postgres | tool | - | -"
    )
    with pytest.raises(ModelFailed, match="agreed form"):
        shop.step(*["Both statements are interesting."] * (len(WAITS) + 1))
    verdict = select(FactPair.verdict).where(FactPair.workspace_id == shop.id)
    assert shop.session.scalars(verdict).all() == [None]
    assert shop.step("DONE") == Step(compared=1)
    assert shop.session.scalars(verdict).all() == ["fine"]


def test_two_readers_do_not_pay_twice(shop: Shop) -> None:
    shop.write({"a.md": "One."})
    with shop.engine.connect() as other:
        other.execute(text("SELECT pg_advisory_lock(hashtext('extraction'), :id)"), {"id": shop.id})
        with pytest.raises(Conflict, match="read already"):
            shop.step("NONE")
    assert shop.step("NONE").passages == 1
    calls = select(ModelCall.role).where(ModelCall.workspace_id == shop.id)
    assert shop.session.scalars(calls).all() == ["extract"]
