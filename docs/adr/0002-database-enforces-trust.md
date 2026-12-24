# 2. The database refuses trust that nobody gave

Accepted, 24 December 2026.

## Context

An agent that writes its own memory can be poisoned by a document it reads. In
[MPBench](https://arxiv.org/abs/2606.04329) two agents stored 34% and 67% of the attacks on
average. Factkeeper's answer is that an agent can only propose a fact, and a person decides. That
rule is the product, so where it lives matters.

## Decision

The rule lives in PostgreSQL, as named check constraints on `facts` and `api_tokens`:

- A fact leaves `proposed` only with a date and exactly one decider, a person or a rule.
- A rule can only trust a fact whose text the owner wrote.
- A fact proposed with a token always counts as written by an agent.
- A token can hold the scopes `recall` and `propose`. There is no scope for approving.
- A replaced fact must name its successor and the day it stopped being true.

A person approves in the web app, after signing in. The command line can list proposals but not
approve them, because an agent with a shell can run any command its user can.

## Rejected

- **Checks in Python only.** Every new endpoint, script or migration would have to remember them.
- **Row-level security.** It decides who may see a row. The question here is which combinations of
  values may exist at all. It may still come later as a second layer for workspaces.

## Consequences

- A bug in the API cannot turn an agent's text into a trusted fact. It causes an error instead.
  `backend/tests/test_trust.py` tries each forbidden combination and names the constraint that
  stopped it.
- The constraints check the shape of a decision and not its truth. Whoever has the database
  password can still write a row that claims a person approved it. On a laptop that includes an
  agent with a shell. Phase 5 has to close this, with a database role for the API and a check that
  every approval has a matching audit event.
- One rule spans two rows, so no check constraint can hold it: an unreviewed fact must not replace
  a fact that a person approved. It is written down here and gets built in phase 3.
