"""Agents that sign in through an identity provider, the way MCP does it for remote servers (OAuth).

Factkeeper hands out no such tokens itself. It names the provider that it trusts, and checks what
comes back: the signature, who issued the token, for which address, and until when. What an account
may do is up to an owner of the memory. See docs/adr/0010-oauth.md.
"""

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2 as httpx
import jwt
from mcp.client.auth.utils import build_oauth_authorization_server_metadata_discovery_urls

from factkeeper.errors import NotSignedIn, Unavailable

# Only signatures made with a key pair. With "none", or a secret that both sides know, somebody
# other than the provider could write a token.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "EdDSA"]
WITHIN_S = 5
# Two clocks are never quite the same.
LEEWAY_S = 30


@dataclass(frozen=True)
class Account:
    """Somebody who signed in at the provider, and the program they did it with."""

    issuer: str
    subject: str
    client: str
    scopes: frozenset[str]


class IdentityProvider:
    def __init__(self, issuer: str, audience: str) -> None:
        url = urlsplit(issuer)
        if url.scheme != "https" and url.hostname != "localhost":
            raise ValueError("FACTKEEPER_OAUTH_ISSUER has to start with https://.")
        self.issuer = issuer
        self._audience = audience
        self._keys: jwt.PyJWKClient | None = None

    def check(self, token: str) -> Account:
        try:
            # Keeps the keys for five minutes, and looks for a new one at most every 30 seconds.
            key = self._find_keys().get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key,
                ALGORITHMS,
                audience=self._audience,
                issuer=self.issuer,
                leeway=LEEWAY_S,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWKClientConnectionError, httpx.HTTPError) as error:
            raise Unavailable("The identity provider does not answer.", "Try it again.") from error
        except jwt.PyJWTError as error:
            raise NotSignedIn("This token is not valid.", f"{error}.") from error
        return Account(
            self.issuer,
            claims["sub"],
            str(claims.get("client_id") or claims.get("azp") or "unknown"),
            frozenset(str(claims.get("scope", "")).split()),
        )

    def _find_keys(self) -> jwt.PyJWKClient:
        """Asks the provider where its keys are, the first time that somebody shows a token."""
        if self._keys is None:
            for url in build_oauth_authorization_server_metadata_discovery_urls(self.issuer, ""):
                found = httpx.get(url, timeout=WITHIN_S)
                if found.is_success and found.json().get("issuer") == self.issuer:
                    self._keys = jwt.PyJWKClient(found.json()["jwks_uri"], timeout=WITHIN_S)
                    return self._keys
            raise Unavailable("The identity provider does not say where its keys are.")
        return self._keys
