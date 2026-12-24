# Neighbours

What similar projects already do, read on 24 December 2026. This comes from their own documentation.
None of them was installed or tested, so a gap listed here may only be a gap in what I read.

Factkeeper stands on three claims: an agent cannot trust its own writing, the full cost of a
correct answer is published, and it stays small and works in Indonesian as well as English.

## The five from the brief

| Project | What it does that matters here | What I did not find |
| --- | --- | --- |
| [Cognee](https://github.com/topoteretes/cognee) | The closest. A person can [settle conflicting facts](https://docs.cognee.ai/guides/resolve-conflicts.md), replaced facts are [kept and labelled](https://docs.cognee.ai/core-concepts/further-concepts/memory-versioning.md), an audit ledger is optional, and it can run on Postgres alone. It publishes a [break-even of 23 to 26 queries](https://www.cognee.ai/token-cost-of-persistent-ai-memory), compared with pasting the whole corpus | Approval before an agent's fact counts. A comparison with a notes file or flat search. Its docs state that recall has no "as of" filter |
| [Graphiti](https://github.com/getzep/graphiti) | Facts have a validity window and lead back to the raw data | Approval. The README says its reference servers leave out authentication and prompt-injection protection on purpose |
| [Mem0](https://github.com/mem0ai/mem0) | Published scores (94.4 on LongMemEval, for its hosted version) and open benchmark code | Approval. The README says facts from agents are stored "with equal weight" |
| [claude-mem](https://github.com/thedotmack/claude-mem) | Automatic memory of sessions across many agents, with token counts shown | Approval, and facts that end on a date |
| [Codebase-Memory](https://github.com/DeusData/codebase-memory-mcp) | The structure of code as a graph, with 17 MCP tools. Factkeeper leaves code structure to it | Approval. It answers a different question |

## Approval already exists elsewhere

| Project | What it does |
| --- | --- |
| [Hermes Agent](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory) | With `write_approval` on, memory written by the agent waits for a person. It is off by default |
| [Panella](https://www.panella.tech/) | Agents propose, a named person approves, and the approval is recorded in a chain that can be verified. SQLite, self-hosted |
| [provenance-gate](https://hermes-agent.nousresearch.com/marketplace/provenance-gate) | A Hermes plugin. It checks that a claimed user decision comes with a quote the user really typed. It publishes precision 1.0 and recall 0.69 on 133 lines |
| [Talamus](https://github.com/ampres-ai/talamus) | Questions about a past date, and a benchmark that includes its losses |

So an inbox is not new, and neither is a quote next to a fact.

## What seems to be missing

In several searches I did not find anyone who published:

1. How many poisoned facts still get through when a person reviews them.
2. The cost of a correct answer with ingestion included, compared with a notes file and with flat
   search.

These two numbers are what Factkeeper is for. If someone publishes them first, this page and the
README have to change.
