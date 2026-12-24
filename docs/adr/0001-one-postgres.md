# 1. One PostgreSQL for graph, vectors, text and audit

Accepted, 24 December 2026.

## Context

Factkeeper needs a graph of facts, vector search, full-text search and an audit trail. Many memory
tools give each of these its own database. The memory of one project is small. I expect thousands
of documents and tens of thousands of facts, which is an estimate and not yet a measurement.

## Decision

Everything lives in one PostgreSQL 18 with pgvector. A fact is a row with a subject and an object,
and a recursive query walks one or two hops from there.

## Rejected

- **A graph database such as Neo4j next to Postgres.** Long graph queries are easier to write
  there, but recall needs two hops at most. The price is a second system to run, back up and
  secure. A fact and its audit event could also disagree after a crash, because they would no
  longer share a transaction.
- **A vector database such as Qdrant.** It has the same price, and its strengths begin at millions
  of vectors.
- **SQLite.** It is the simplest thing to install, and it was the closest call. An agent, the web
  app and ingestion all write at the same time, and the public demo needs a managed host.

## Consequences

- One backup covers everything, and a fact and its audit event are saved together or not at all.
- Versions follow Neon, where the demo will run. On this date that means PostgreSQL 18 and
  pgvector 0.8.7.
- Look at this again if recall ever needs three hops, or if two hops take more than 100 ms on a
  real workspace.
