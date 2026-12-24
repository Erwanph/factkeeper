# 4. Facts have two clocks and are never overwritten

Accepted, 24 December 2026.

## Context

"What does the billing service run on?" has a different answer in March than in May. "What did the
agent believe when it wrote that code?" is another question again. A memory that overwrites its
facts can answer neither.

## Decision

- `valid_from` and `valid_to` are days. They say when the statement was true in the world.
- `recorded_at`, `decided_at` and `retired_at` are moments. They say what Factkeeper believed.
- A new fact that contradicts an old one closes it. The old row stays and names its successor.
- Documents keep every version. A quote is stored as a position in one version, so it cannot say
  something its source does not.

## Rejected

- **Update in place, with a history table beside it.** Reading the present gets simpler, but the
  past lives in another shape and needs its own queries.
- **One timestamp.** It cannot tell "this changed in March" from "we learned it in May".

## Consequences

- "What was true on this day" and "what did we believe on this day" are both plain filters.
- Every read has to apply those filters, so exactly one function may build them.
- Storage grows with every changed file. Nothing has been measured yet.
