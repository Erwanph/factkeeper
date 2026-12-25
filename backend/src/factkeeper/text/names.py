"""Names as people write them: "risk veto", risk_veto and RiskVeto are one name."""

import re
import unicodedata
from collections.abc import Iterator

from factkeeper.text.words import is_filler

# A number keeps its dots, because version 1.8 is not version 18. C++ and C# keep their signs.
_PART = re.compile(r"\d+(?:\.\d+)+|[^\W_]+[+#]*")
_ARTICLE = re.compile(r"^(?:the|an?)\s+(?=\S)", re.IGNORECASE)
_MARKUP = re.compile(r"\[([^\]]*)\]\([^)]*\)|[*`]")
_IN_BRACKETS = re.compile(r"\s*\(([^()]+)\)")
_LONGEST_NAME = 5  # words
# Here the last letter stands for "secure", and HTTPS is something else than HTTP.
_SECURE = {"amqps", "ftps", "https", "imaps", "ldaps", "mqtts", "smtps"}


def key(name: str) -> str:
    """The same text for every way of writing one name. It is compared, and never shown.

    The database keeps it with every name. Once somebody has facts, a change here needs a migration
    that works out entity_aliases.key again.
    """
    name = unicodedata.normalize("NFKC", name).replace("♯", "#").strip()
    parts = _PART.findall(_ARTICLE.sub("", name))
    if parts and _is_plural(parts[-1]):
        parts[-1] = parts[-1][:-1]
    return "".join(parts).casefold()


def _is_plural(word: str) -> bool:
    ends = word.endswith("s") and not word.endswith(("ss", "us", "is", "js"))
    return ends and len(word) > 3 and word.casefold() not in _SECURE


def abbreviations(text: str) -> dict[str, str]:
    """Short names that the text explains, such as "Amazon Web Services (AWS)" or the reverse.

    This is the algorithm of Schwartz and Hearst (2003). It reads both forms from the end and looks
    for every letter of the short one in the long one, whose first letter has to start a word.
    """
    text = _MARKUP.sub(r"\1", text)
    found: dict[str, str] = {}
    for match in _IN_BRACKETS.finditer(text):
        before, inside = text[: match.start()].rsplit("\n", 1)[-1], match[1].strip()
        last = before.rsplit(None, 1)[-1:]
        if _is_short(inside) and (long := _long_form(inside, before)):
            found.setdefault(inside, long)
        elif last and _is_short(last[0]) and _long_form(last[0], inside) == inside:
            found.setdefault(last[0], inside)
    return found


def _is_short(text: str) -> bool:
    return re.fullmatch(r"(?=.*[A-Z])[A-Za-z0-9][\w/&-]{1,9}", text) is not None


def _long_form(short: str, before: str) -> str | None:
    most_words = min(len(short) + 5, len(short) * 2)
    at = len(before)
    for place in reversed(range(len(short))):
        letter = short[place].casefold()
        if not letter.isalnum():
            continue
        at -= 1
        while at >= 0 and (
            before[at].casefold() != letter or (place == 0 and at and before[at - 1].isalnum())
        ):
            at -= 1
        if at < 0:
            return None
    long = before[at:].strip()
    fits = len(long) > len(short) and 1 < len(long.split()) <= most_words
    return long if fits else None


def spans(question: str) -> Iterator[tuple[str, int, int]]:
    """Every run of words in a question that might be a name, as its key and its place."""
    words = [word.strip("?!.,;:()\"'") for word in question.split()]
    for start in range(len(words)):
        for end in range(start + 1, min(start + _LONGEST_NAME, len(words)) + 1):
            if end - start == 1 and is_filler(words[start]):
                continue
            if name := key(" ".join(words[start:end])):
                yield name, start, end
