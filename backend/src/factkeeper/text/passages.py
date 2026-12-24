"""Cut a document into passages, the unit that search returns.

A passage is an exact slice of its document. It is never rewritten, so a citation can always be
checked against the original.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

# In characters. About 220 tokens on average, so a budget of 800 holds three or four passages.
TARGET = 900
LONGEST = 1400
# A section shorter than this shares a passage with the next one.
SHORTEST = 300

_HEADING = re.compile(r"(#{1,6})[ \t]+(.+?)[ \t#]*$")
_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Passage:
    heading: str | None  # where it stands, such as "Decision > Rejected"
    start: int
    end: int


@dataclass(frozen=True)
class _Block:
    """Lines that belong together: a paragraph, a list, a table, a fenced block or a heading."""

    start: int
    end: int
    level: int = 0  # 1 to 6 for a heading
    title: str = ""


def split(text: str) -> list[Passage]:
    """Fill passages with whole blocks, and start a new one at a heading."""
    passages: list[Passage] = []
    titles: list[tuple[int, str]] = []  # the headings above the current line
    heading: str | None = None  # the same, for the passage being filled
    start = end = 0

    def close() -> None:
        if end > start:
            passages.append(Passage(heading, start, end))

    for block in _blocks(text):
        size = end - start
        if block.level:
            titles = [(level, title) for level, title in titles if level < block.level]
            titles.append((block.level, block.title))
        too_long = size and block.end - start > (LONGEST if size < SHORTEST else TARGET)
        if (block.level and size >= SHORTEST) or too_long:
            close()
            start = end = 0
        if end == start:
            start, heading = block.start, " > ".join(title for _, title in titles) or None
        if block.end - start <= LONGEST:
            end = block.end
            continue
        # One block that is too long by itself, such as a big table.
        pieces = list(_pieces(text, start, block.end))
        passages += [Passage(heading, *piece) for piece in pieces[:-1]]
        start, end = pieces[-1]
    close()
    return passages


def _blocks(text: str) -> Iterator[_Block]:
    start: int | None = None
    end = position = 0
    fence = ""
    for line in text.splitlines(keepends=True):
        line_start, position = position, position + len(line)
        content = line.rstrip()
        line_end = line_start + len(content)
        mark = _FENCE.match(content)
        if fence:
            end = line_end
            if mark and mark[1].startswith(fence):
                fence = ""
            continue
        heading = _HEADING.match(content)
        if start is not None and (not content or heading or mark):
            yield _Block(start, end)
            start = None
        if heading:
            yield _Block(line_start, line_end, len(heading[1]), heading[2])
        elif content:
            start = line_start if start is None else start
            end = line_end
            fence = mark[1] if mark else ""
    if start is not None:
        yield _Block(start, end)


def _pieces(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """Cut at the end of a line, else of a sentence, else of a word."""
    while end - start > LONGEST:
        window = text[start : start + LONGEST]
        sentences = [match.start() for match in _SENTENCE_END.finditer(window)]
        cut = window.rfind("\n")
        if cut < SHORTEST:
            cut = sentences[-1] if sentences and sentences[-1] >= SHORTEST else window.rfind(" ")
        if cut < SHORTEST:
            cut = LONGEST
        yield start, start + len(window[:cut].rstrip())
        start += cut
        while start < end and text[start].isspace():
            start += 1
    yield start, end
