"""Fill the memory of the public demo: uv run --project backend python -m demo

No language model is asked. The facts in facts.toml are written by hand, each with the exact words
of a document, and they wait in the Inbox like every other proposal until a person signs them. A
fact can only replace one that is approved. So sign, run this again, and go on until nothing is
left. What the memory knows already does not change. The token in FACTKEEPER_TOKEN needs all three
scopes.

Keys such as `opensearch` leave those facts out. In the video an agent proposes them.
"""

import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmark.projects import PROJECTS, fetch
from factkeeper.client.http import Client
from factkeeper.client.syncing import send_folder
from factkeeper.config import Settings
from factkeeper.contract import Proposal

HERE = Path(__file__).parent
# The decision records of two public projects. Their licences, MIT and CC0, allow this.
RECORDS = {
    "cloud-platform": "architecture-decision-record",
    "simpler-grants-gov": "documentation/wiki/product/decisions/adr",
}


def folders() -> dict[str, Path]:
    public = {one.name: one.folder / RECORDS[one.name] for one in PROJECTS if one.name in RECORDS}
    own = {"factkeeper": HERE.parent / "docs" / "adr", "outside-mail": HERE / "outside-mail"}
    return public | own


def load() -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = tomllib.loads((HERE / "facts.toml").read_text("utf-8"))["fact"]
    return facts


def propose(client: Client, rows: Sequence[dict[str, Any]]) -> list[str]:
    """Gives back the keys of the facts that have to wait for the approval of another one."""
    known: dict[str, dict[str, Any]] = {}
    too_early = []
    for row in rows:
        old = known.get(row["replaces"]) if "replaces" in row else None
        if "replaces" in row and (old is None or old["status"] == "proposed"):
            too_early.append(row["key"])
            continue
        ends = old["handle"] if old and old["status"] == "active" else None
        subject, relation, thing = row["says"]
        since, words, scope = row.get("since"), row["words"], row["scope"]
        proposal = Proposal(subject, relation, thing, words, scope, since, ends)
        known[row["key"]] = client.propose(proposal)["fact"]
    return too_early


def main(left_out: Sequence[str]) -> None:
    for project in PROJECTS:
        if project.name in RECORDS:
            fetch(project)
    with Client(Settings(), "cli", "The demo script") as client:
        for scope, folder in folders().items():
            sent = send_folder(client, folder, scope)
            print(f"{scope}: {sent.stored} documents stored, {sent.unchanged} unchanged")
        too_early = propose(client, [row for row in load() if row["key"] not in left_out])
        print(f"{len(client.proposals())} facts wait in the Inbox.")
    if too_early:
        print(f"{len(too_early)} more replace one of them. Sign those, then run this again.")


if __name__ == "__main__":
    main(sys.argv[1:])
