"""Find credentials in a text, so that Factkeeper can refuse to store it.

The patterns follow the public rules of gitleaks. They cover keys with a fixed shape, passwords
inside a URL, and long random values that are assigned to something called a secret.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

_SHAPES = {
    "private key": r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----",
    "AWS access key": r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b",
    "GitLab token": r"\bglpat-[\w-]{20,}",
    "Slack token": r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}|hooks\.slack\.com/services/T\w+/B\w+/\w{16,}",
    "Google API key": r"\bAIza[\w-]{35}\b",
    "Stripe key": r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}\b",
    "model provider key": r"\bsk-(?:ant|or|proj|svcacct|admin)-[\w-]{20,}|\bsk-[A-Za-z0-9]{40,}\b",
    "Hugging Face token": r"\bhf_[A-Za-z0-9]{30,}\b",
    "npm token": r"\bnpm_[A-Za-z0-9]{36}\b",
    "PyPI token": r"\bpypi-AgEIcHlwaS5vcmc[\w-]{50,}",
    "Telegram bot token": r"\b\d{8,10}:AA[\w-]{33}\b",
    "signed token": r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}",
}
_FIXED = re.compile("|".join(f"(?P<_{i}>{shape})" for i, shape in enumerate(_SHAPES.values())))
_IN_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://(?P<user>[^\s:/@]*):(?P<value>[^\s/@]{4,})@", re.I)
_ASSIGNED = re.compile(
    r"(?:secret|token|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|credential)s?\b"
    r"[\"'`]?\s*[:=]\s*[\"'`]?(?P<value>[A-Za-z0-9+/_=-]{16,})",
    re.IGNORECASE,
)
# "AKIAXXXXXXXXXXXXXXXX" has the shape of a key and is none.
_FILLER = re.compile(r"(.)\1{7}|EXAMPLE\b")
_PLACEHOLDER = re.compile(
    r"pass|user|secret|example|change|your|xxx|\*\*\*|[<>{}$]|test|dummy", re.I
)


@dataclass(frozen=True)
class Finding:
    kind: str
    line: int


def find(text: str) -> list[Finding]:
    """Say what kind of secret is on which line. The secret itself is never returned."""
    names = list(_SHAPES)
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if "gitleaks:allow" in line:  # the same mark that the commit hook accepts
            continue
        keys = (key for key in _FIXED.finditer(line) if not _FILLER.search(key.group()))
        if match := next(keys, None):
            found.append(Finding(names[int(str(match.lastgroup)[1:])], number))
        elif _url_password(line):
            found.append(Finding("password in a URL", number))
        elif (match := _ASSIGNED.search(line)) and _looks_random(match["value"]):
            found.append(Finding("assigned secret", number))
    return found


def _url_password(line: str) -> bool:
    match = _IN_URL.search(line)
    return bool(
        match
        # Examples in documentation repeat the user name or say "password".
        and match["value"] != match["user"]
        and not _PLACEHOLDER.search(match["value"])
    )


def _looks_random(value: str) -> bool:
    """Real secrets mix letters and digits evenly. Names and paths do not."""
    if _PLACEHOLDER.search(value) or not (
        re.search(r"\d", value) and re.search(r"[a-z]", value, re.I)
    ):
        return False
    counts = Counter(value).values()
    entropy = -sum(n / len(value) * math.log2(n / len(value)) for n in counts)
    return entropy >= 3.5
