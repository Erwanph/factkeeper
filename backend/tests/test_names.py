"""When two ways of writing are one name, and what a text says about its own abbreviations."""

import pytest

from factkeeper.text.names import abbreviations, key, spans


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("risk_veto", "Risk Veto"),
        ("risk-veto", "riskVeto"),
        ("GitHub", "the Github"),
        ("Node.js", "NodeJS"),
        ("Node.js", "Nodejs"),
        ("Kafka Connect", "kafka-connect"),
        ("C#", "C♯"),
        ("feature flags", "Feature flag"),
        ("simpler.grants.gov", "Simpler Grants gov"),
        ("ＡＷＳ", "AWS"),  # noqa: RUF001 (full-width letters are the point)
    ],
)
def test_these_are_one_name(one: str, other: str) -> None:
    assert key(one) == key(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("PostgreSQL 1.8", "PostgreSQL 18"),
        ("C++", "C"),
        ("C♯", "C"),
        ("HTTPS", "HTTP"),
        ("https", "http"),
        ("AWS", "AW"),
        ("access", "acces"),
        ("Redis", "Redi"),
        ("staging", "stage"),
    ],
)
def test_these_are_two_names(one: str, other: str) -> None:
    assert key(one) != key(other)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("We run on Amazon Web Services (AWS) only.", {"AWS": "Amazon Web Services"}),
        ("The [Open Policy Agent](https://opa.dev) (OPA) decides.", {"OPA": "Open Policy Agent"}),
        ("EKS (Elastic Kubernetes Service) hosts it.", {"EKS": "Elastic Kubernetes Service"}),
        ("Rencana Anggaran Biaya (RAB) sudah final.", {"RAB": "Rencana Anggaran Biaya"}),
        ("The cluster (London) is new.", {}),
        ("It failed twice (see ADR 12).", {}),
        ("Call it (ABC) if you like.", {}),
    ],
)
def test_a_text_can_explain_its_abbreviations(text: str, found: dict[str, str]) -> None:
    assert abbreviations(text) == found


def test_every_run_of_words_in_a_question_may_be_a_name() -> None:
    found = {name for name, _, _ in spans("Why did we drop the Open Policy Agent?")}
    assert {"openpolicyagent", "drop", "agent"} <= found
    assert not {"why", "the", "we"} & found
