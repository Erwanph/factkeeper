"""Check that people signed what counts, without having to trust the service or its database.

Somebody who can write to the database can also write "approved by Rina" into it. What they cannot
do is sign for Rina. So this looks at the signatures, and compares the facts with the words that
were signed. One thing is left for a person to compare: that a key is really theirs.
"""

import json
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from webauthn import base64url_to_bytes, verify_authentication_response
from webauthn.helpers.exceptions import WebAuthnException

from factkeeper.accounts import digest, fingerprint

Json = dict[str, Any]


@dataclass
class Key:
    """A passkey that signed something."""

    fingerprint: str
    signed_by: str  # as the documents say, which the key signed
    documents: int = 0
    decisions: int = 0
    last: str = ""


@dataclass
class Report:
    approved: int = 0
    unreviewed: int = 0
    keys: list[Key] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def verify(
    signatures: list[Json],
    facts: list[Json],
    scopes: list[Json],
    site: str,
    trusted: Collection[str],
) -> Report:
    """trusted holds the fingerprints of the keys to accept. When it is empty, every key counts."""
    report = Report()
    keys: dict[str, Key] = {}
    good: dict[int, list[Json]] = {}
    for one in signatures:
        found = fingerprint(base64url_to_bytes(one["public_key"]))
        if problem := _problem(one, site):
            report.problems.append(f"Signature {one['id']} is not valid: {problem}")
            continue
        document = json.loads(one["document"])
        key = keys.setdefault(found, Key(found, document["by"]))
        key.documents += 1
        key.decisions += len(document["decisions"])
        key.last = one["signed_at"][:10]
        if trusted and found not in trusted:
            report.problems.append(f"Signature {one['id']} was made with the unknown key {found}.")
            continue
        good[one["id"]] = document["decisions"]
    report.keys = list(keys.values())

    own = {scope["name"]: scope for scope in scopes if scope["origin"] == "owner"}
    for scope in own.values():
        wanted = {"decision": "vouch", "scope": scope["name"], "uri": scope["uri"]}
        if wanted not in good.get(scope["signature"], []):
            report.problems.append(f"Nobody signed that the folder {scope['name']} is their own.")
    for fact in facts:
        if fact["trust"] == "approved":
            report.approved += 1
            if not _is_signed(fact, good.get(fact["signature"], [])):
                report.problems.append(
                    f"{fact['handle']} counts as approved by {fact['decided_by']}, and nobody"
                    f" signed it: {fact['statement']}"
                )
        else:
            report.unreviewed += 1
            if fact["status"] == "active" and fact["scope"] not in own:
                report.problems.append(
                    f"{fact['handle']} counts, but no person approved it or its folder:"
                    f" {fact['statement']}"
                )
    return report


def _problem(one: Json, site: str) -> str | None:
    response = {
        "clientDataJSON": one["client_data"],
        "authenticatorData": one["authenticator_data"],
        "signature": one["signature"],
    }
    try:
        verify_authentication_response(
            credential={"id": "AA", "rawId": "AA", "type": "public-key", "response": response},
            expected_challenge=digest(one["document"]),
            expected_rp_id=urlsplit(site).hostname or "",
            expected_origin=site,
            credential_public_key=base64url_to_bytes(one["public_key"]),
            credential_current_sign_count=0,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError) as error:
        return str(error)
    return None


def _is_signed(fact: Json, decisions: list[Json]) -> bool:
    """The person signed these words and these days. Being replaced later sets another end."""
    wanted = {"statement": fact["statement"], "since": fact["valid_from"]}
    if fact["status"] == "active":
        wanted["until"] = fact["valid_to"]
    return any(
        all(counted.get(name) == value for name, value in wanted.items())
        for decision in decisions
        for counted in decision.get("counts", [])
    )
