# Factkeeper

Read `docs/HANDOFF.md` first. It has the state, the next step and what is still weak.

## Commands

| | |
| --- | --- |
| Start everything | `docker compose up --build --wait` |
| Database only | `docker compose up --wait db` |
| Checks for all Python, in `backend/` | `uv run ruff format .. && uv run ruff check .. && uv run mypy && uv run pytest` |
| Frontend checks, in `frontend/` | `npm run format && npm run lint && npm run typecheck` |
| After a change in the REST contract, in `frontend/` | `npm run types` |
| Identity provider for the OAuth test, once, in `backend/tests/identity/` | `npm ci` |
| Browser tests, in `frontend/` | `npm run e2e` (starts a stack of its own on other ports) |
| Benchmark | `uv run --project backend python -m benchmark --help`, see `benchmark/README.md` |
| The public demo on this machine | see `demo/README.md` |

## What the code does not tell you

- **No path may let a token approve a fact.** Not in the API, the command line or MCP. A person
  signs it with a passkey in the web app. See `docs/adr/0002-database-enforces-trust.md` and
  `docs/adr/0009-signed-decisions.md`.
- **New tables** inherit `InWorkspace`. Point to other tables with `refers_to` (deleting the target
  is refused) or `part_of` (the row goes with it). Add a line to `db/rights.py`, or the service
  cannot use them.
- **Migrations.** Change `db/models.py`, run `uv run alembic revision --autogenerate -m "..."`, then
  read the result. Alembic does not notice a changed check constraint, and triggers are written by
  hand. `tests/test_migrations.py` compares the result with the models. From the first deployment on, a
  migration may only add, because the version before still runs on the new tables for a while.
- **`docker compose config`** prints the passwords from `.env`. Only run it with `--quiet`.
- **Logs go to stderr.** Stdout belongs to `--json` and to MCP over stdio.
- **Next.js** changes faster than you remember. Read `frontend/node_modules/next/dist/docs/` first.
- **Numbers** in the docs and the interface come from a measurement or are marked as an estimate.

## Working with Erwan

- Talk in Indonesian. Everything in the repository is in English, in plain words and without em
  dashes or semicolons.
- Never open, print or copy a `.env` file. Erwan fills it in.
- Ask before you install something on the machine, spend money, push, publish anything or download
  more than 1 GB. Local commits, containers and tests need no question.
- Work in phases. End each one with something he can see running, say what was measured and what is
  weak, write `notes/interview-phase-N.md`, and ask him to explain the design back.
- The brief and the shared rules are in `C:\Documents\Projects\portfolio-ai\prompts`.
