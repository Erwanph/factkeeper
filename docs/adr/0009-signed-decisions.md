# 9. A person signs what they decide

Accepted, 25 December 2026.

## Context

[Decision 2](0002-database-enforces-trust.md) keeps an agent from approving its own facts through
the API. It leaves two gaps. An agent that runs on the owner's laptop could use the browser session
of the owner. And whoever has the database password could write a row that claims a person approved
something.

## Decision

**A session only looks.** Being signed in shows the inbox, the graph and the log. Whatever changes
what counts as true, or who gets in, needs the passkey again, with a PIN, a finger or a face.

**The passkey signs the decision itself.** The service writes a JSON document that says what is about
to happen: each fact with its sentence, its status and the hashes of its evidence, and what will
count or end because of it. The SHA-256 of that document is the WebAuthn challenge. So the signature
covers every word of it. The browser hashes what it shows, and does not sign anything else.

**Three roles.** A reader looks and searches. A reviewer also decides on facts. An owner also lets
people and programs in, and says which folders are their own. A session ends after 7 days. Whoever is
taken off the list is out at once, because every request looks at it.

**An invitation is a link that works once, for 7 days.** Whoever opens it first gets in. The service
only stores a hash of its code, and the code stands behind the `#` of the link, so that it appears in
no log.

**It is written twice.** When the signature comes back, the service writes the document again. If a
fact has changed in the meantime, nothing is stored and the person looks again.

**One mechanism for everything that gives power.** Approving, rejecting and correcting facts, saying
"I wrote this folder", inviting people, creating tokens, letting accounts in and taking all of that
back. A token that nobody signed for would be a way around the rule.

**Anybody can check it later.** `factkeeper verify` gets the facts, the documents, the signatures and
the public keys, and compares them on the client. It finds a fact that counts without a signature, and
one that says something other than what was signed.

**The service has a role that owns nothing.** `factkeeper init` works as the owner of the tables. The
service signs in with a role that can add to the signatures and the log, and never change them. A
trigger refuses the same to the owner.

## Rejected

- **A password and a session, with a confirm button.** An agent that can drive the browser can press
  the button.
- **An identity provider for people.** It proves who signed in. It does not prove what they decided,
  and the memory would stop working when the provider does.
- **A key pair made by the web app.** Something would have to keep the secret half. A passkey does
  that in hardware, and checks who is holding it.

## Consequences

- Twenty facts take one signature, because the document lists all of them.
- A passkey belongs to one address. On one machine that is `http://localhost:3100`, and 127.0.0.1
  does not work.
- A second device needs an invitation that the first one signs. Somebody who loses the only device
  makes a new invitation on the command line, where the database password is.

## What it does not stop

- **A web app that lies.** If somebody changes the code of the page, it can show one thing and have
  another one signed. `factkeeper verify` then shows what was really signed.
- **An agent with the whole computer and the owner's database password.** It can make an invitation,
  join with a key of its own and sign with that. It cannot sign with the owner's passkey. The new
  person is on the Access page and in the log, and `factkeeper verify --key` finds every decision
  that another key signed.
- **The first visitor.** On localhost, whoever comes first becomes the owner. So compare the
  fingerprint that `factkeeper verify` prints with the one on your own Access page. A service that
  others can reach refuses this, and wants an invitation.
- **A person who approves without reading.** The inbox shows the quote next to each fact, and says
  when there is nothing behind it but the words of an agent. More it cannot do.
