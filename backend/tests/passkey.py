"""A passkey made of software, and a person who uses it as a browser would."""

import hashlib
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy.orm import Session
from webauthn.helpers import bytes_to_base64url, encode_cbor

from factkeeper import accounts, decisions
from factkeeper.accounts import Site
from factkeeper.db.models import Member, Passkey, Signature
from factkeeper.embedding import Embedder

SITE = Site("http://localhost:3100")
PRESENT, VERIFIED, HAS_KEY = 0x01, 0x04, 0x40


class Device:
    """Answers what a page asks. Tests change its fields to make it answer wrongly."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(16)
        self.origin = SITE.origin
        self.flags = PRESENT | VERIFIED
        self.count = 0

    def create(self, options: dict[str, Any]) -> dict[str, Any]:
        point = self.key.public_key().public_numbers()
        public = encode_cbor(
            {1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32), -3: point.y.to_bytes(32)}
        )
        attached = bytes(16) + len(self.id).to_bytes(2) + self.id + public
        said = self._authenticator(options["rp"]["id"], self.flags | HAS_KEY) + attached
        attestation = encode_cbor({"fmt": "none", "attStmt": {}, "authData": said})
        return self._answer(
            clientDataJSON=self._client("webauthn.create", options["challenge"]),
            attestationObject=attestation,
        )

    def get(self, options: dict[str, Any]) -> dict[str, Any]:
        self.count += 1
        client = self._client("webauthn.get", options["challenge"])
        said = self._authenticator(options["rpId"], self.flags)
        signed = said + hashlib.sha256(client).digest()
        signature = self.key.sign(signed, ec.ECDSA(hashes.SHA256()))
        return self._answer(clientDataJSON=client, authenticatorData=said, signature=signature)

    def _authenticator(self, host: str, flags: int) -> bytes:
        return hashlib.sha256(host.encode()).digest() + bytes([flags]) + self.count.to_bytes(4)

    def _client(self, kind: str, challenge: str) -> bytes:
        said = {"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}
        return json.dumps(said).encode()

    def _answer(self, **response: bytes) -> dict[str, Any]:
        name = bytes_to_base64url(self.id)
        encoded = {key: bytes_to_base64url(value) for key, value in response.items()}
        return {"id": name, "rawId": name, "type": "public-key", "response": encoded}


class Signer:
    """A person at their computer."""

    def __init__(
        self,
        session: Session,
        embedder: Embedder,
        workspace: int,
        name: str = "Rina",
        code: str | None = None,
        site: Site = SITE,
    ) -> None:
        self.session, self.embedder, self.site = session, embedder, site
        self.device = Device()
        self.device.origin = site.origin
        options = accounts.ask_to_join(session, site, workspace, name, code)
        self.signed_in = accounts.join(session, site, self.device.create(options), "laptop")
        self.person = self.signed_in.person

    def ask(self, *wanted: dict[str, Any]) -> decisions.Asked:
        parsed = decisions.DECISIONS.validate_python(list(wanted))
        return decisions.ask(self.session, self.site, self.person, parsed)

    def answer(self, credential: dict[str, Any]) -> list[decisions.Done]:
        return decisions.carry_out(self.session, self.embedder, self.site, self.person, credential)

    def decide(self, decision: str, **more: Any) -> decisions.Done:
        [done] = self.answer(self.device.get(self.ask({"decision": decision} | more).options))
        return done


def unsigned(session: Session, member: Member) -> int:
    """A row that looks like a signature. The rules of the database need no more than that."""
    here = member.workspace_id
    key = Passkey(
        workspace_id=here, member_id=member.id, name="none", credential_id=os.urandom(16),
        public_key=b"", sign_count=0,
    )  # fmt: skip
    session.add(key)
    session.flush()
    signature = Signature(
        workspace_id=here, member_id=member.id, passkey_id=key.id, document="{}",
        client_data=b"", authenticator_data=b"", signature=b"",
    )  # fmt: skip
    session.add(signature)
    session.flush()
    return signature.id
