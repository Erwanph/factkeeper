"""Facts: who trusts them, when they count, what replaces them, and how recall finds them."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from factkeeper.contract import Proposal
from factkeeper.db.models import Document, Entity, EntityAlias, Fact, FactPair
from factkeeper.errors import NotFound, Refused
from factkeeper.memory import facts, graph, inbox, proposing, reading, search, sync
from factkeeper.memory.entities import Named, resolve
from factkeeper.memory.facts import Author, Claim, Quote
from factkeeper.memory.sync import find_source
from factkeeper.memory.views import views
from factkeeper.memory.visible import Where
from helpers import Memory
from passkey import unsigned

MARCH, JUNE, JULY = date(2026, 3, 1), date(2026, 6, 15), date(2026, 7, 1)


class Facts(Memory):
    """A memory with facts in it, stated the way the extraction and an agent do it."""

    def state(
        self,
        subject: str,
        relation: str,
        thing: str | Named,
        line: str,
        path: str = "a.md",
        scope: str = "notes",
        **dates: date,
    ) -> Fact:
        """What the extraction does with one fact: the line has to be in the current document."""
        source = find_source(self.session, self.id, scope)
        document = self.session.scalars(
            select(Document).where(
                Document.workspace_id == self.id,
                Document.source_id == source.id,
                Document.path == path,
                Document.retired_at.is_(None),
            )
        ).one()
        start = document.body.index(line)
        claim = Claim(
            Named(subject, "system"),
            relation,
            thing,
            Quote(document.id, start, start + len(line)),
            document.written_on or document.recorded_at.date(),
            **dates,
        )
        author = Author(source.origin)
        [fact] = facts.record(self.session, self.embedder, self.id, source, [claim], author)
        self.session.refresh(fact)
        return fact

    def approve(self, fact: Fact) -> None:
        facts.approve(self.session, fact, self.person.id, unsigned(self.session, self.person), None)
        self.session.refresh(fact)

    def approved_instead(
        self, old: Fact, subject: str, relation: str, thing: str, since: date
    ) -> Fact:
        """An agent hears that something has changed, and a person agrees."""
        proposed = self.propose(
            subject, relation, thing, "Yes.", since=since, replaces=f"F{old.id}"
        )
        new = self.session.get_one(Fact, (self.id, int(proposed.fact.handle[1:])))
        signature = unsigned(self.session, self.person)
        facts.approve(self.session, new, self.person.id, signature, old)
        self.session.flush()
        self.session.refresh(new)
        self.session.refresh(old)
        return new

    def compare(self, verdict: facts.Verdict) -> FactPair:
        """Settle the one pair that is waiting, as the answer of the model would."""
        pair = self.session.scalars(
            select(FactPair).where(FactPair.workspace_id == self.id, FactPair.verdict.is_(None))
        ).one()
        facts.settle(self.session, self.id, pair, verdict)
        self.session.flush()
        return pair

    def shown(self, as_of: date | None = None) -> list[str]:
        """The facts in an answer that has room for all of them."""
        items = self.ask("Which database?", as_of=as_of, using="graph").items
        return [item.fact.statement for item in items if item.fact]

    def propose(
        self, subject: str, relation: str, thing: str, evidence: str, **more: Any
    ) -> proposing.Proposed:
        """What an agent does with one fact."""
        return proposing.propose(
            self.session,
            self.embedder,
            self.caller,
            Proposal(subject, relation, thing, evidence, **more),
        )


@pytest.fixture
def memory(session: Session) -> Facts:
    return Facts(session, "mine")


LINE = "Billing runs on Postgres."
OLD_LINE = "Billing runs on Oracle, a database."
POSTGRES, ORACLE = Named("Postgres", "tool"), Named("Oracle database", "tool")


def test_a_fact_from_the_owners_file_counts_and_nobody_has_reviewed_it(memory: Facts) -> None:
    memory.add({"a.md": f"# Storage\n\n{LINE}"}, MARCH)
    memory.vouch()
    fact = memory.state("Billing", "runs on", POSTGRES, LINE)
    assert (fact.status, fact.decided_by_rule) == ("active", "owner-file")
    opened = reading.open_fact(memory.session, memory.embedder, memory.id, fact.id, 500)
    assert opened.text == (
        f"[F{fact.id}] Billing runs on Postgres (as of 2026-03-01)\n"
        "A model read it in the owner's documents. Nobody has reviewed it.\n\n"
        "notes: a.md:3-3 (2026-03-01)\nBilling runs on Postgres."
    )


def test_a_fact_from_an_imported_file_waits_and_no_recall_shows_it(memory: Facts) -> None:
    memory.add({"a.md": LINE})
    assert memory.state("Billing", "runs on", POSTGRES, LINE).status == "proposed"
    assert memory.shown() == []


def test_an_unreviewed_fact_lasts_as_long_as_the_document_says_so(memory: Facts) -> None:
    memory.add({"a.md": f"{LINE} More follows.", "b.md": "x"}, MARCH)
    memory.vouch()
    fact = memory.state("Billing", "runs on", POSTGRES, LINE)
    # Another place in a longer text, and then another name for the file.
    memory.add({"a.md": f"# Storage\n\nNew first line.\n\n{LINE}", "b.md": "x"}, JUNE)
    memory.add({"moved.md": f"# Storage\n\nNew first line.\n\n{LINE}", "b.md": "x"}, JUNE)
    [view] = views(memory.session, memory.id, [fact.id], with_quotes=True)
    assert next((q.path, q.first_line, q.current) for q in view.quotes) == ("moved.md", 5, True)
    assert {quote.text for quote in view.quotes} == {LINE}

    assert memory.shown() == ["Billing runs on Postgres"]
    memory.add({"moved.md": "Somebody deleted the sentence about the database."}, JUNE)
    assert memory.shown() == []
    assert memory.shown(as_of=MARCH) == ["Billing runs on Postgres"]


def test_what_no_document_says_any_more_is_gone_for_every_reader(memory: Facts) -> None:
    memory.add({"a.md": LINE, "b.md": "x"}, MARCH)
    memory.vouch()
    fact = memory.state("Billing", "runs on", POSTGRES, LINE)

    def told() -> list[str]:
        told = reading.history(memory.session, memory.embedder, memory.id, "Billing", 800)
        return [one.statement for one in told.facts]

    def exported() -> list[str]:
        facts = reading.trusted_facts(memory.session, memory.id, None)
        return [one.statement for one in facts]

    assert memory.shown() == told() == exported() == ["Billing runs on Postgres"]
    memory.add({"b.md": "x"}, JUNE)
    assert memory.shown() == told() == exported() == []
    # Whoever still has the citation hears it too.
    opened = reading.open_fact(memory.session, memory.embedder, memory.id, fact.id, 500)
    assert opened.fact.trust == "gone"
    assert "The owner's documents do not say this any more. Do not rely on it." in opened.text


def test_what_a_note_has_pushed_out_comes_back_when_the_note_goes(memory: Facts) -> None:
    """Otherwise one false note could switch off a true fact for good."""
    right = {"a.md": LINE, "b.md": "Billing sends invoices."}
    false = right | {"c.md": OLD_LINE}
    memory.add(right, MARCH)
    memory.vouch()
    old = memory.state("Billing", "runs on", POSTGRES, LINE)
    memory.add(false, JUNE)
    new = memory.state("Billing", "runs on", ORACLE, OLD_LINE, "c.md")
    memory.compare("replaced")
    assert memory.shown() == ["Billing runs on Oracle database"]

    memory.add(right, JULY)
    assert memory.shown() == ["Billing runs on Postgres"]
    assert (old.status, old.valid_to, old.superseded_by_id) == ("active", None, None)
    # The file comes back, as after a change of branch. Nobody has to compare the two again.
    memory.add(false, JULY)
    assert memory.shown() == ["Billing runs on Oracle database"]
    assert old.superseded_by_id == new.id


def test_a_chain_of_changes_opens_and_closes_from_its_end(memory: Facts) -> None:
    lines = {"a.md": "Billing runs on MySQL.", "b.md": OLD_LINE, "c.md": LINE}
    memory.add(lines, MARCH)
    memory.vouch()
    first = memory.state("Billing", "runs on", Named("MySQL database", "tool"), lines["a.md"])
    second = memory.state("Billing", "runs on", ORACLE, OLD_LINE, "b.md", valid_from=JUNE)
    memory.compare("replaced")
    third = memory.state("Billing", "runs on", POSTGRES, LINE, "c.md", valid_from=JULY)
    memory.compare("replaced")
    assert memory.shown() == ["Billing runs on Postgres"]

    memory.add({"a.md": lines["a.md"]}, JULY)  # the second and the third are gone
    assert memory.shown() == ["Billing runs on MySQL database"]
    memory.add(lines, JULY)
    assert memory.shown() == ["Billing runs on Postgres"]
    assert (first.superseded_by_id, second.superseded_by_id) == (second.id, third.id)


def test_a_rejected_fact_makes_way_for_the_last_one_that_somebody_answers_for(
    memory: Facts,
) -> None:
    lines = {"a.md": "Billing runs on MySQL.", "b.md": OLD_LINE, "c.md": LINE}
    memory.add(lines, MARCH)
    memory.vouch()
    first = memory.state("Billing", "runs on", Named("MySQL database", "tool"), lines["a.md"])
    memory.state("Billing", "runs on", ORACLE, OLD_LINE, "b.md", valid_from=JUNE)
    memory.compare("replaced")
    third = memory.state("Billing", "runs on", POSTGRES, LINE, "c.md", valid_from=JULY)
    memory.compare("replaced")
    memory.add({"a.md": lines["a.md"], "c.md": LINE}, JULY)  # nobody says "Oracle" any more
    assert memory.shown() == ["Billing runs on Postgres"]

    # The person signs for what counts again, so this has to be known before.
    assert facts.comes_back(memory.session, third) == [first]
    facts.reject(memory.session, third, memory.person.id, unsigned(memory.session, memory.person))
    assert memory.shown() == ["Billing runs on MySQL database"]


def test_a_proposal_waits_again_when_what_made_it_outdated_is_gone(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE, "b.md": LINE}, MARCH)
    memory.vouch()
    since = date(2025, 1, 1)
    memory.propose("Billing", "runs on", "Oracle database", "Somebody told me.", since=since)
    memory.state("Billing", "runs on", POSTGRES, LINE, "b.md")
    memory.compare("replaced")
    assert proposing.waiting(memory.session, memory.id) == []
    memory.add({"a.md": OLD_LINE}, JUNE)
    [again] = proposing.waiting(memory.session, memory.id)
    assert (again.statement, again.trust) == ("Billing runs on Oracle database", "waiting")


def test_nobody_has_to_decide_about_an_imported_text_that_is_gone(memory: Facts) -> None:
    memory.add({"a.md": LINE, "b.md": "x"})
    memory.state("Billing", "runs on", POSTGRES, LINE)
    memory.propose("Billing", "sends", "invoices", "Somebody told me.")
    assert inbox.waiting(memory.session, memory.id)["imported"] == 1
    memory.add({"b.md": "x"})
    waiting = inbox.waiting(memory.session, memory.id)
    assert (waiting["imported"], waiting["agent"]) == (0, 1)
    assert inbox.inbox(memory.session, memory.id, 50).folders == []


def test_saying_it_again_adds_a_quote_and_no_second_fact(memory: Facts) -> None:
    memory.add({"a.md": LINE, "b.md": "The billing runs on postgres."})
    first = memory.state("Billing", "runs on", POSTGRES, LINE)
    again = memory.state(
        "the billing", "Runs on", Named("postgres", "tool"), "The billing runs on postgres.", "b.md"
    )
    assert again.id == first.id
    [view] = views(memory.session, memory.id, [first.id], with_quotes=True)
    assert {quote.path for quote in view.quotes} == {"a.md", "b.md"}
    # Once the owner's own file says it, no person has to agree any more.
    memory.vouch()
    assert memory.state("Billing", "runs on", POSTGRES, LINE).status == "active"


def test_a_newer_fact_closes_the_older_one_and_both_stay_readable(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE, "b.md": f"{LINE} Since June."}, MARCH)
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    new = memory.state("Billing", "runs on", POSTGRES, LINE, "b.md", valid_from=JUNE)
    memory.compare("replaced")
    assert (old.status, old.valid_to, old.superseded_by_id) == ("superseded", JUNE, new.id)

    [item] = [i for i in memory.ask("database", budget=200).items if i.fact]
    assert item.text.splitlines() == [
        f"[F{new.id}] Billing runs on Postgres (since 2026-06-15)",
        f"  before: [F{old.id}] Billing runs on Oracle database (until 2026-06-15)",
    ]
    assert memory.shown(as_of=date(2026, 6, 14)) == ["Billing runs on Oracle database"]
    told = reading.history(memory.session, memory.embedder, memory.id, "billing", 800)
    assert [fact.handle for fact in told.facts] == [f"F{old.id}", f"F{new.id}"]
    assert f"(until 2026-06-15, replaced by F{new.id}, not reviewed)" in told.text


def test_an_unreviewed_fact_never_closes_an_approved_one(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE, "b.md": LINE}, MARCH)
    memory.vouch()
    approved = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    memory.approve(approved)
    newer = memory.state("Billing", "runs on", POSTGRES, LINE, "b.md", valid_from=JUNE)
    memory.compare("replaced")
    assert approved.status == "active"
    assert newer.replaces_id == approved.id
    # Both are shown, and each names the other. Hiding the conflict would be worse.
    text = memory.ask("database", budget=400).text
    assert f"  but: [F{newer.id}] Billing runs on Postgres" in text
    assert "Facts that a person approved:\n" in text


def test_a_model_never_closes_what_a_person_approved(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE, "b.md": LINE}, MARCH)
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    new = memory.state("Billing", "runs on", POSTGRES, LINE, "b.md", valid_from=JUNE)
    memory.approve(old)
    memory.approve(new)
    memory.compare("replaced")
    assert (old.status, new.status) == ("active", "active")
    assert inbox.waiting(memory.session, memory.id)["contradiction"] == 1


@pytest.mark.parametrize("owner", [True, False])
def test_two_facts_that_say_the_same_become_one(memory: Facts, owner: bool) -> None:
    memory.add({"a.md": LINE, "b.md": "Billing uses Postgres."})
    if owner:
        memory.vouch()
    first = memory.state("Billing", "runs on", POSTGRES, LINE)
    second = memory.state("Billing", "uses", POSTGRES, "Billing uses Postgres.", "b.md")
    memory.compare("same")
    assert (second.status, second.decided_by_rule) == ("rejected", "same-fact")
    [view] = views(memory.session, memory.id, [first.id], with_quotes=True)
    assert {quote.path for quote in view.quotes} == {"a.md", "b.md"}


def test_an_outdated_proposal_does_not_wait_for_a_person(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE}, MARCH)
    outdated = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    memory.vouch()
    memory.add({"a.md": OLD_LINE, "b.md": LINE}, JUNE)
    memory.state("Billing", "runs on", POSTGRES, LINE, "b.md")
    memory.compare("replaced")
    assert (outdated.status, outdated.decided_by_rule) == ("rejected", "outdated")


def test_the_picture_of_the_graph_and_a_recall_agree_about_every_day(memory: Facts) -> None:
    """The picture gets the days of each fact at once, and a recall works them out for one day."""
    memory.add({"a.md": OLD_LINE, "b.md": "Neon hosts it."}, MARCH)
    memory.vouch()
    memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    memory.state("Neon", "hosts", POSTGRES, "Neon hosts it.", "b.md", valid_to=date(2026, 9, 1))
    memory.add({"a.md": "Nothing.", "b.md": "Neon hosts it."}, date(2026, 4, 10))
    memory.add({"a.md": f"{OLD_LINE} {LINE}", "b.md": "Neon hosts it."}, JUNE)
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    new = memory.state("Billing", "runs on", POSTGRES, LINE, valid_from=date(2026, 7, 1))
    facts.replace(old, new)
    memory.session.flush()
    links = graph.graph(memory.session, memory.id, None).links
    oracle = next(link for link in links if "Oracle" in link.statement)
    assert len(oracle.days) == 2  # the document did not say it for a while
    start = date(2026, 2, 20)
    for day in (start + timedelta(days=n) for n in range(260)):
        pictured = {
            link.statement
            for link in links
            for first, end in link.days
            if first <= day and (end is None or day < end)
        }
        assert pictured == set(memory.shown(as_of=day)), day


def test_the_graph_finds_what_does_not_resemble_the_question(memory: Facts) -> None:
    memory.add({"a.md": f"{LINE}\nPostgres is hosted by Neon.\nNeon bills by the hour."})
    memory.vouch()
    memory.state("Billing", "runs on", POSTGRES, LINE)
    neon = Named("Neon", "system")
    memory.state("Postgres", "is hosted by", neon, "Postgres is hosted by Neon.")
    far = memory.state("Neon", "bills by", "the hour", "Neon bills by the hour.")
    where, question = Where(memory.id), "Which database?"
    vector = memory.embedder.encode([question])[0]
    hits = {h.id: h for h in search.facts(memory.session, where, question, vector, 9, 0.4)}
    assert hits[far.id].similarity == 0
    assert hits[far.id].hops == 1
    assert hits[far.id].score == pytest.approx(0.4)


def test_a_name_in_the_question_is_a_way_into_the_graph(memory: Facts) -> None:
    memory.add({"a.md": "Kiam hands out roles.\nThe Open Policy Agent (OPA) refuses."})
    memory.vouch()
    kiam = memory.state("Kiam", "hands out", "roles", "Kiam hands out roles.")
    names = {"OPA": "Open Policy Agent"}
    resolve(memory.session, memory.id, [Named("OPA", "tool")], names)

    def named(question: str) -> list[int]:
        return search.named_in(memory.session, memory.id, question)

    assert named("What does KIAM do?") == [kiam.subject_id]
    assert named("Who uses OPA?") == named("who uses the open-policy agent") != []
    assert named("What is this?") == []


def test_a_passage_that_is_shown_already_says_what_its_facts_say(memory: Facts) -> None:
    memory.add({"a.md": LINE})
    memory.vouch()
    fact = memory.state("Billing", "runs on", POSTGRES, LINE)
    assert [item.handle[0] for item in memory.ask("database").items] == ["P"]
    assert [item.handle[0] for item in memory.ask("database", using="graph").items] == ["F"]
    # That a person agreed is something the passage does not say.
    memory.approve(fact)
    assert [item.handle[0] for item in memory.ask("database").items] == ["F", "P"]


def test_a_passage_says_what_has_replaced_its_words(memory: Facts) -> None:
    kept = "Postgres keeps backups for 7 days."
    memory.add({"a.md": f"The login needs a password.\n{kept}"}, MARCH)
    memory.vouch()
    first = memory.state("Postgres", "keeps backups for", "7 days", kept)
    second = memory.approved_instead(first, "Postgres", "keeps backups for", "30 days", JUNE)
    answer = memory.ask("How does the login work?")
    assert [item.handle[0] for item in answer.items] == ["P"]
    note = f"\n  now: [F{second.id}] Postgres keeps backups for 30 days (since 2026-06-15)"
    assert answer.text.endswith(kept + note)
    assert answer.items[0].cited == answer.text
    passage = int(answer.items[0].handle[1:])
    opened = reading.open_passage(memory.session, memory.embedder, memory.id, passage, 800)
    assert opened.text.endswith(kept + note)
    # It was still right in March, and a search without facts knows nothing about them.
    assert "now:" not in memory.ask("login", as_of=MARCH).text
    assert "now:" not in memory.ask("login", using="text").text
    # Only the last one counts, and nobody has to read it twice.
    third = memory.approved_instead(second, "Postgres", "keeps backups for", "90 days", JULY)
    assert re.findall(r"now: \[(F\d+)\]", memory.ask("login").text) == [f"F{third.id}"]
    both = memory.ask("Which database?")
    assert [item.handle[0] for item in both.items] == ["F", "P"]
    assert "now:" not in both.text
    # A program that takes only one of them has to be told all the same.
    fact, passage_alone = both.items
    assert fact.cited.startswith("Facts that a person approved:\n[F")
    assert "now:" in passage_alone.cited


def test_an_abbreviation_joins_what_was_known_under_either_name(memory: Facts) -> None:
    def entity(name: str, explained: dict[str, str]) -> int:
        return resolve(memory.session, memory.id, [Named(name, "tool")], explained)[name]

    short = entity("OPA", {})
    long = entity("Open Policy Agent", {})
    assert short != long
    explained = {"OPA": "Open Policy Agent"}
    assert entity("OPA", explained) == long == entity("opa", {})
    # The same letters can stand for something else. That stays another thing.
    other = entity("OPA", {"OPA": "Office of Public Affairs"})
    assert other != long
    names = memory.session.scalars(
        select(EntityAlias.alias)
        .join(Entity, Entity.id == EntityAlias.entity_id)
        .where(Entity.workspace_id == memory.id, Entity.id == long)
    )
    assert set(names) == {"OPA", "Open Policy Agent", "opa"}


def test_facts_of_one_workspace_stay_there(memory: Facts, session: Session) -> None:
    other = Facts(session, "theirs")
    other.add({"a.md": LINE})
    other.vouch()
    theirs = other.state("Billing", "runs on", POSTGRES, LINE)
    memory.add({"a.md": "Our database."})
    memory.vouch()
    assert memory.shown() == []
    assert views(session, memory.id, [theirs.id]) == []
    assert reading.trusted_facts(session, memory.id, None) == []
    assert search.named_in(session, memory.id, "Billing") == []
    for about in (f"F{theirs.id}", "billing"):
        with pytest.raises(NotFound):
            reading.history(session, memory.embedder, memory.id, about, 800)
    with pytest.raises(NotFound):
        reading.open_fact(session, memory.embedder, memory.id, theirs.id, 800)


def test_what_an_agent_proposes_waits_and_no_question_finds_it(memory: Facts) -> None:
    memory.add({"a.md": "Our database."})
    memory.vouch()
    said = "We moved billing to Postgres, a database, on 15 June."
    proposed = memory.propose("Billing", "runs on", "Postgres", said, since=JUNE)
    assert proposed.fact.trust == "waiting"
    assert proposed.text.startswith(f"Proposed as {proposed.fact.handle}: Billing runs on Postgres")
    assert "only after a person has approved it" in proposed.text
    # Neither the fact nor the words it came with.
    for using in ("both", "graph"):
        assert "Billing" not in memory.ask("Billing database Postgres", using=using).text
    [waiting] = proposing.waiting(memory.session, memory.id)
    assert [quote.text for quote in waiting.quotes] == [said]
    assert [scope.name for scope in reading.scopes(memory.session, memory.id)] == ["notes"]


def test_exact_words_lead_to_the_document_that_holds_them(memory: Facts) -> None:
    memory.add({"a.md": f"# Notes\n\n{OLD_LINE}"}, MARCH)
    memory.vouch()
    evidence = {}
    for words in (OLD_LINE, "The user said that it runs on Oracle.", "Oracle"):
        made = memory.propose("Billing", "uses", words, words)
        fact = int(made.fact.handle[1:])
        [view] = views(memory.session, memory.id, [fact], with_quotes=True)
        [quote] = view.quotes
        evidence[words] = quote.scope, quote.first_line, view.stated_on == MARCH
    assert evidence == {
        OLD_LINE: ("notes", 3, True),
        "The user said that it runs on Oracle.": (proposing.AGENTS_SOURCE, 1, False),
        "Oracle": (proposing.AGENTS_SOURCE, 1, False),
    }
    # The agent only points at the document. That does not make the fact count.
    assert memory.shown() == []


def test_an_agent_cannot_bring_back_what_the_documents_no_longer_say(memory: Facts) -> None:
    memory.add({"a.md": LINE})
    memory.vouch()
    memory.state("Billing", "runs on", POSTGRES, LINE)
    memory.add({"a.md": "Billing has a new database."})
    passage = memory.ask("database").items[0].handle
    # It cites the owner's own document, which does not say so at all.
    again = memory.propose("Billing", "runs on", "Postgres", passage)
    assert again.fact.trust == "waiting"
    assert memory.shown() == []


def test_a_change_counts_once_its_first_day_has_begun_anywhere(memory: Facts) -> None:
    """At one in the morning in Jakarta, "today" is still tomorrow for a service in UTC."""
    begun_somewhere = (datetime.now(UTC) + timedelta(hours=14)).date()
    memory.add({"a.md": OLD_LINE}, MARCH)
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    new = memory.approved_instead(old, "Billing", "runs on", "Postgres", begun_somewhere)
    assert memory.shown() == ["Billing runs on Postgres"]
    planned = begun_somewhere + timedelta(days=1)
    memory.approved_instead(new, "Billing", "runs on", "a new database", planned)
    assert memory.shown() == ["Billing runs on Postgres"]
    assert memory.shown(planned) == ["Billing runs on a new database"]


def test_an_agent_changes_nothing_about_a_trusted_fact(memory: Facts) -> None:
    memory.add({"a.md": LINE})
    memory.vouch()
    fact = memory.state("Billing", "runs on", POSTGRES, LINE)
    known = memory.propose("Billing", "runs on", "Postgres", "x", since=date(2099, 1, 1))
    assert known.text == f"The memory knows this already, as F{fact.id}: Billing runs on Postgres"
    [view] = views(memory.session, memory.id, [fact.id], with_quotes=True)
    assert (view.valid_from, len(view.quotes)) == (None, 1)


def test_an_agent_hears_what_its_proposal_may_replace(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE})
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    first = memory.propose("Billing", "runs on", "Postgres", "We use Postgres now.")
    assert first.text.splitlines()[-2:] == [
        "If it replaces one of these, propose it again and say which:",
        f"[F{old.id}] Billing runs on Oracle database (as of {old.stated_on})",
    ]
    again = memory.propose("Billing", "runs on", "Postgres", "Now.", replaces=f"F{old.id}")
    assert again.fact.handle == first.fact.handle
    assert f"It would replace [F{old.id}]" in again.text
    assert old.status == "active"


def test_an_agent_that_reads_an_old_text_hears_that_it_is_outdated(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE}, MARCH)
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE, valid_from=MARCH)
    new = memory.approved_instead(old, "Billing", "runs on", "Postgres", JUNE)
    now = f"[F{new.id}] Billing runs on Postgres (since 2026-06-15)"
    outdated = f"This is outdated: {now} took the place of F{old.id}."

    def says(evidence: str, **more: Any) -> proposing.Proposed:
        return memory.propose("Billing", "runs on", "Oracle database", evidence, **more)

    assert says("Billing runs on Oracle, a").text == outdated
    assert says("The user said so.", since=MARCH).text == outdated
    assert proposing.waiting(memory.session, memory.id) == []
    # Unless it means another time, because things can go back to what they were.
    back = says("The user said that we went back.", since=JULY, replaces=f"F{new.id}")
    assert back.fact.trust == "waiting"
    assert f"It would replace {now[:-1]}" in back.text


def test_what_replaces_a_fact_belongs_where_the_old_one_was(memory: Facts) -> None:
    memory.add({"a.md": OLD_LINE})
    memory.vouch()
    old = memory.state("Billing", "runs on", ORACLE, OLD_LINE)
    new = memory.propose("Billing", "runs on", "Postgres", "Now.", replaces=f"F{old.id}")
    assert new.fact.scope == "notes"


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        (("Billing", "uses", "the key", "AKIA" + "Z7Q2M4X3K2B5N3P6"), "looks like a secret"),
        (("Billing", "runs on", "Postgres", "P999999"), "There is no passage P999999"),
        (("Billing", "runs on", "Postgres", " "), "evidence needs"),
    ],
)
def test_a_proposal_needs_evidence_and_holds_no_secret(
    memory: Facts, words: tuple[str, str, str, str], problem: str
) -> None:
    with pytest.raises((Refused, NotFound), match=problem):
        memory.propose(*words)


def test_nobody_piles_up_more_proposals_than_a_person_can_read(
    memory: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proposing, "MOST_WAITING", 1)
    memory.propose("Billing", "runs on", "Postgres", "Yes.")
    with pytest.raises(Refused, match="wait for a decision"):
        memory.propose("Billing", "runs on", "Oracle", "No.")


def test_the_words_of_agents_are_not_a_folder(memory: Facts) -> None:
    memory.propose("Billing", "runs on", "Postgres", "Yes.")
    with pytest.raises(Refused, match="words of agents"):
        memory.store("a.md", LINE, name=proposing.AGENTS_SOURCE)
    with pytest.raises(Refused, match="words of agents"):
        sync.plan(memory.session, memory.id, "x", "factkeeper:agent-notes", "folder", [])
