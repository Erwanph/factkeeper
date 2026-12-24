"""Cutting text into passages and words, and finding secrets in it."""

import random
from string import ascii_letters, digits

import pytest

from factkeeper.text import passages, secrets
from factkeeper.text.words import words

DOCUMENT = """Intro without a heading.

# Decision

We chose one thing over another.

## Why

{long}

```python
# this is a comment and not a heading

x = 1
```

| a | b |
| - | - |
| 1 | 2 |
""".format(long=" ".join(["A sentence about the reason."] * 80))


def test_a_passage_is_an_exact_slice_and_nothing_gets_lost() -> None:
    cut = passages.split(DOCUMENT)
    assert "".join("".join(DOCUMENT[p.start : p.end].split()) for p in cut) == "".join(
        DOCUMENT.split()
    )
    assert all(p.end - p.start <= passages.LONGEST for p in cut)
    assert [p.start for p in cut] == sorted(p.start for p in cut)


def test_a_passage_knows_the_headings_above_it() -> None:
    headings = [p.heading for p in passages.split(DOCUMENT)]
    assert headings[-1] == "Decision > Why"
    assert not any("comment" in (heading or "") for heading in headings)


@pytest.mark.parametrize("text", ["", "\n\n", "word", "#", "```\nnever closed", "a" * 5000])
def test_odd_documents_do_not_break_the_splitter(text: str) -> None:
    joined = "".join(text[p.start : p.end] for p in passages.split(text))
    assert "".join(joined.split()) == "".join(text.split())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("risk_veto", ["risk", "veto", "riskveto"]),
        ("app/risk/engine.py", ["app", "risk", "engine", "py", "appriskenginepy"]),
        ("LoadTransformJob", ["load", "transform", "job", "loadtransformjob"]),
        ("PostgreSQL", ["postgre", "sql", "postgresql"]),
        ("The cluster is down", ["cluster"]),  # Postgres drops "down" as well
        ("Kenapa tim memilih EKS?", ["tim", "memilih", "eks"]),
        ("Verschlüsselung für 数据", ["verschlüsselung", "für", "数据"]),
    ],
)
def test_words(text: str, expected: list[str]) -> None:
    assert words(text) == expected


def _random(length: int, alphabet: str = ascii_letters + digits) -> str:
    # Made up while the test runs, so that no scanner finds a key in this file.
    return "".join(random.Random(length).choices(alphabet, k=length))  # noqa: S311


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"export KEY=AKIA{_random(16, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567')}", "AWS access key"),
        (f"gh auth login with ghp_{_random(36)}", "GitHub token"),
        (f"postgres://app:{_random(12)}@db.internal/app", "password in a URL"),
        (f'client_secret = "{_random(32)}"', "assigned secret"),
        ("-----BEGIN " + "RSA PRIVATE KEY-----", "private key"),
    ],
)
def test_a_secret_is_found_and_not_repeated(line: str, kind: str) -> None:
    found = secrets.find(f"fine\n{line}\n")
    assert found == [secrets.Finding(kind, 2)]
    assert secrets.find(f"{line}  # gitleaks:allow") == []


@pytest.mark.parametrize(
    "line",
    [
        "postgresql://factkeeper:factkeeper@127.0.0.1:5543/factkeeper",
        "Set OPENROUTER_API_KEY=your-key-goes-here first",
        "token: ${{ secrets.GITHUB_TOKEN }}",
        "The secret is to keep passages short.",
        "api_key_rotation_policy_document_v2",
        "The compromised access key was AKIAXXXXXXXXXXXXXXXX.",
        "aws_access_key_id = AKIAIOSFODNN7EXAMPLE",
    ],
)
def test_documentation_about_secrets_is_not_a_secret(line: str) -> None:
    assert secrets.find(line) == []
