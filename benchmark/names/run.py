"""Measure when two ways of writing are taken for one name, and what a text tells about its own
short names.

    uv run --project backend python benchmark/names/run.py

names.json holds 2,967 things that a project note may talk about, such as databases, protocols and
file formats, with every name that people have entered for them in Wikidata, in English and in
Indonesian. Wikidata is in the public domain (CC0). The snapshot is from 25 December 2026.

The second part reads the first paragraphs of Wikipedia articles about them. Those texts have
another licence (CC BY-SA), so the script fetches them once, slowly, into .cache/names.

The rules in factkeeper/text/names.py were changed after looking at the development part. The test
part was measured after that. Where Wikidata cannot say whether a reading is right, Claude decided
and not a person, see judged.json. Results go to results.json.
"""

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx2 as httpx
import numpy as np

from factkeeper.config import Settings
from factkeeper.embedding import OnnxEmbedder
from factkeeper.text.names import abbreviations, key

HERE = Path(__file__).parent
CACHE = HERE.parents[1] / ".cache" / "names"
LANGUAGES = {"en": "English", "id": "Indonesian"}
ALIKE = (0.95, 0.9, 0.85, 0.8)
PAUSE = 15  # seconds between two requests, because Wikipedia limits them
_NUMBER = re.compile(r"\d+(?:\.\d+)*")

Thing = dict[str, Any]


def quality(merged: np.ndarray, owner: np.ndarray) -> dict[str, float]:
    """Over all pairs of names: which are merged, and which belong to one thing?"""
    merged = np.triu(merged, 1)
    one = np.triu(owner[:, None] == owner[None, :], 1)
    right, claimed, true = (int(pairs.sum()) for pairs in (merged & one, merged, one))
    return {
        "merged": claimed,
        "right": right,
        "precision": round(right / claimed, 3) if claimed else 1.0,
        "recall": round(right / true, 3),
        "f1": round(2 * right / (claimed + true), 3),
    }


def alike(texts: list[str]) -> np.ndarray:
    """Which of these texts are the same?"""
    codes = np.unique(np.array(texts), return_inverse=True)[1]
    same: np.ndarray = codes[:, None] == codes[None, :]
    return same


def names_of(things: dict[str, Thing], languages: tuple[str, ...]) -> tuple[list[str], np.ndarray]:
    rows = [
        (at, name)
        for at, thing in enumerate(things.values())
        for name in dict.fromkeys(name for lang in languages for name in thing[lang])
    ]
    return [name for _, name in rows], np.array([at for at, _ in rows])


def merging(things: dict[str, Thing], embedder: OnnxEmbedder) -> dict[str, Any]:
    """Compare the rule with simpler ones, and with how alike two names sound to the model.

    Two things that share exactly the same name are left out. No look at the names tells them apart.
    """
    names, owner = names_of(things, tuple(LANGUAGES))
    vectors = np.stack(embedder.encode(names))
    near = vectors @ vectors.T
    twins = alike(names)
    rule = alike([key(name) for name in names])
    same_numbers = alike([" ".join(_NUMBER.findall(name)) for name in names])
    ways = {
        "alike but for capitals": alike([name.casefold() for name in names]),
        "the rule": rule,
        **{f"sounds at least {limit} alike": near >= limit for limit in ALIKE},
        "the rule, or 0.9 alike with the same numbers": rule | ((near >= 0.9) & same_numbers),
    }
    wrong = np.argwhere(np.triu(rule & ~twins & (owner[:, None] != owner[None, :]), 1))
    report: dict[str, Any] = {
        "names": len(names),
        "pairs that are one thing": int(np.triu(owner[:, None] == owner[None, :], 1).sum()),
        "pairs left out": int(np.triu(twins, 1).sum()),
        "ways": {way: quality(merged & ~twins, owner) for way, merged in ways.items()},
        "the rule by language": {},
        "wrongly merged by the rule": sorted(f"{names[a]} | {names[b]}" for a, b in wrong),
    }
    for lang, called in LANGUAGES.items():
        some, owners = names_of(things, (lang,))
        report["the rule by language"][called] = {
            "names": len(some),
            **quality(alike([key(name) for name in some]) & ~alike(some), owners),
        }
    return report


def explained(text: str, names: list[str]) -> dict[str, str]:
    """The short names that a text puts into brackets right behind the long one, or the reverse.

    It looks for names that Wikidata knows, so it does not depend on the algorithm it checks.
    """
    found: dict[str, str] = {}
    for first in names:
        for match in re.finditer(rf"(?<!\w){re.escape(first)}\s*\(([^()]*)\)", text):
            for second in names:
                short, long = sorted((first, second), key=len)
                is_short = re.fullmatch(r"(?=.*[A-Z])\S{2,10}", short) and len(long.split()) > 1
                if is_short and re.search(rf"(?<!\w){re.escape(second)}(?!\w)", match[1]):
                    found.setdefault(short, long)
    return found


def explaining(things: list[Thing], texts: dict[str, str], lang: str) -> dict[str, Any]:
    """What the articles tell about short names, and what the algorithm of the service reads."""
    about = {thing["article"].get(lang): thing for thing in things}
    told = found = read = 0
    missed: list[str] = []
    others: list[str] = []
    for title, text in texts.items():
        names = list(dict.fromkeys(about[title]["en"] + about[title]["id"]))
        known = {key(name) for name in names}
        pairs = abbreviations(text)
        long_of = {key(short): key(long) for short, long in pairs.items()}
        for short, long in explained(text, names).items():
            told += 1
            if long_of.get(key(short)) in known:
                found += 1
            else:
                missed.append(f"{long} ({short})")
        read += len(pairs)
        others += [
            f"{long} ({short})"
            for short, long in pairs.items()
            if not {key(short), key(long)} <= known
        ]
    return {
        "articles": sum(bool(text) for text in texts.values()),
        "told": told,
        "found": found,
        "missed": missed,
        "read": read,
        "in Wikidata": read - len(others),
        "others": others,
    }


def judged(pairs: list[str]) -> dict[str, Any]:
    verdicts = json.loads((HERE / "judged.json").read_text("utf-8"))
    return {
        "judged right": sum(pair in verdicts["right"] for pair in pairs),
        "judged wrong": [pair for pair in pairs if pair in verdicts["wrong"]],
        "not judged": [p for p in pairs if p not in verdicts["right"] + verdicts["wrong"]],
    }


def intros(titles: list[str], lang: str, file: Path) -> dict[str, str]:
    """The first paragraphs of these articles, 20 with each request."""
    if file.exists():
        stored: dict[str, str] = json.loads(file.read_text("utf-8"))
        return stored
    texts: dict[str, str] = {}
    agent = {"User-Agent": "name-matching-measurement/1.0 (python httpx)"}
    ask: dict[str, str | int] = {
        "action": "query",
        "prop": "extracts",
        "exintro": 1,
        "explaintext": 1,
        "exlimit": 20,
        "format": "json",
        "formatversion": 2,
        "maxlag": 5,
    }
    with httpx.Client(headers=agent, timeout=40) as web:
        for at in range(0, len(titles), 20):
            some = "|".join(titles[at : at + 20])
            url = f"https://{lang}.wikipedia.org/w/api.php"
            while (answer := web.get(url, params={**ask, "titles": some})).status_code == 429:
                time.sleep(int(answer.headers.get("retry-after", 60)))
            for page in answer.raise_for_status().json()["query"]["pages"]:
                texts[page["title"]] = page.get("extract", "")
            time.sleep(PAUSE)
    CACHE.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(texts, ensure_ascii=False), "utf-8")
    return texts


def main() -> None:
    data = json.loads((HERE / "names.json").read_text("utf-8"))
    every = [thing for things in data["things"].values() for thing in things.values()]
    embedder = OnnxEmbedder(Settings().model_dir)
    report: dict[str, Any] = {}
    for split, things in data["things"].items():
        report[split] = {"things": len(things), "merging": merging(things, embedder)}
        report[split]["explaining"] = {}
        for lang, called in LANGUAGES.items():
            titles = data["articles"][split][lang]
            texts = intros(titles, lang, CACHE / f"{split}-{lang}.json")
            result = explaining(every, texts, lang)
            others = result.pop("others")
            if split == "test":
                result |= judged(others)
            report[split]["explaining"][called] = result
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (HERE / "results.json").write_text(text + "\n", "utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
