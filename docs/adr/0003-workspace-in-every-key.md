# 3. The workspace is part of every key

Accepted, 24 December 2026.

## Context

One installation holds several memories, for example a private project and the public demo. The
usual way such data leaks is a query that forgets its filter, or an ID from one workspace that is
accepted in another.

## Decision

Every primary key is `(workspace_id, id)`, and every foreign key carries `workspace_id` too. A row
cannot point into another workspace, and code cannot load a row without naming its workspace.

The `id` is a small integer. Agents pay for every citation they read, and measured with the
`o200k_base` tokenizer `F1234` costs 3 tokens while a UUID costs 23.

## Rejected

- **UUID keys and a filter in each query.** An ID that nobody can guess hides a missing filter
  instead of preventing it, and it makes every citation seven times longer.
- **One database per workspace.** It separates best, but every workspace then needs its own
  migrations, connections and backups.

## Consequences

- The database refuses a fact in one workspace about an entity in another. A test proves it.
- A query that lists rows can still forget the filter, because constraints do not guard reads.
  Every read path needs a test with two workspaces.
- IDs come from one counter for all workspaces, so a member can guess how much the others hold.
