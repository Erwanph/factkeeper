# 7. One service owns the data, everything else is a client

Accepted, 24 December 2026.

## Context

There are five ways in: REST, MCP over HTTP, MCP over stdio, the command line and the web app. Each
could open the database itself. Then each would need the database password and its own copy of the
rules, and whoever has the password can write whatever they like (see
[decision 2](0002-database-enforces-trust.md)).

## Decision

- Only the service has the database password and the embedding model.
- REST is the contract. The command line, MCP over stdio and the web app are clients of it.
- MCP over HTTP runs inside the service and calls the same functions as REST.
- `factkeeper init` and `factkeeper doctor` are the exception. They look at the database, because
  they are needed when the service does not run yet.
- On one machine nobody has to sign in to read or to propose. The service listens on 127.0.0.1,
  answers only to host names it knows, and refuses requests that a browser sends for another site.
  A wrong token is refused even where none is needed.
- A service that others can reach sets `FACTKEEPER_OPEN_SCOPES` to `recall`, or to nothing. Then
  nobody adds documents or proposes facts without a token.

## Rejected

- **Each client opens the database.** An agent that can run commands could then approve its own
  facts with one SQL statement.
- **A local file without a service.** It is simpler for one person, but an agent, the web app and
  the sync of a folder write at the same time.

## Consequences

- `factkeeper recall` needs a running service, and says so when there is none.
- A recall on the command line takes about 1.7 seconds, nearly all of it for starting Python. Over
  MCP it takes under 0.1 seconds.
- A new way in cannot forget a rule, because the rules are behind the contract.
- An agent with access to Docker can still read the password from the container. That password
  belongs to a role that cannot change a signature or empty the log, and an approval needs a
  signature that no password can fake. See [decision 9](0009-signed-decisions.md).
