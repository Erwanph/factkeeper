# 10. Agents can sign in at an identity provider

Accepted, 25 December 2026.

## Context

A token from the web app works everywhere, and somebody has to copy it into a file. For a service
that others can reach, MCP describes another way: OAuth 2.1. The agent opens a page in the browser,
the person signs in there, and no secret passes through anybody's hands.

Factkeeper would need an authorization server for that. Writing one is a project of its own, and
mistakes in it are security holes.

## Decision

- Factkeeper is only the resource server. `FACTKEEPER_OAUTH_ISSUER` names an existing provider, and
  without it nothing changes.
- An agent without a token gets a 401 that points to
  `/.well-known/oauth-protected-resource/mcp`. That page names the provider (RFC 9728). The client
  does the rest.
- Every token is checked for its signature, the issuer, the address it is made out to, and its end.
  Only signatures with a key pair count. PyJWT does this work.
- A token is good for `/mcp` and for nothing else, because that is the address in it.
- **Being known to the provider is not enough.** The first time an account comes, it gets a 403 and a
  short code. The owner sees the same code on the Access page and lets the account in with a signed
  decision, as [decision 9](0009-signed-decisions.md) describes. From then on it is a program in the
  list like any other, and can be revoked.
- What it may do is what the owner allowed, and of that only what the person agreed to at the
  provider. `recall` and `propose` exist there. Approving does not exist.

## Rejected

- **An authorization server of our own.** The MCP library has the endpoints for one. Sign-in,
  consent, key rotation and abuse would still be ours.
- **Let in everybody whom the provider knows.** Many providers let anybody sign up.
- **A list of e-mail addresses.** The token for an agent holds an ID and often no address.
- **Ask for a new scope in the middle of a call.** Clients differ in how they handle that. The first
  challenge names both scopes instead.

## Consequences

- The provider has to put the requested address into its tokens (RFC 8707), issue them as JWT, and
  know the scopes `recall` and `propose`. A test runs the whole way with
  [oidc-provider](https://github.com/panva/node-oidc-provider), a certified implementation, and the
  official MCP client. No provider in the cloud was tried yet.
- When the provider does not answer, the service says 503. With a 401 every agent would throw its
  token away and ask its person to sign in again.
- A revoked account loses access at once, because each request looks at the list. The provider could
  only stop renewing its token.
- One service holds one workspace for such accounts, because a token names the address and not a
  workspace.
- `/mcp` used to answer with a redirect to `/mcp/`. Behind a proxy that would have led to an address
  that starts with `http://`, where a client does not send its token. It answers directly now.
