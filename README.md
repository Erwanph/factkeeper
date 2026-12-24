# Factkeeper

Agent memory you can audit.

People who work with AI agents explain the same project again in every new session. Factkeeper
remembers it for them. Each fact keeps the sentence it came from, its history and who approved it,
and an agent can only propose a fact. A person decides.

**Status: in development.** Documents go in, and cited passages come out. The facts, the review by a
person and the benchmark are not there yet. [docs/HANDOFF.md](docs/HANDOFF.md) has the next step.

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/).

```
docker compose up --build --wait
```

Give it a folder with documents, and ask a question. The command line needs
[uv](https://docs.astral.sh/uv/).

```
cd backend
uv run factkeeper add path/to/your/project
uv run factkeeper recall "Why did we choose Postgres?"
```

It reads Markdown and plain text, follows `.gitignore`, and refuses files that hold a secret. Run
`uv run factkeeper sync` after the documents have changed.

Connect Claude Code, and it can ask by itself:

```
claude mcp add --transport http factkeeper http://127.0.0.1:8100/mcp
```

http://localhost:3100 shows exactly what an agent would read for a question, how many tokens that
costs, and where each part comes from. If something does not work, its Status page says what is
wrong and how to fix it.

`docker compose down` stops everything and keeps the data. `docker compose down --volumes` deletes
the data too. To change a port or the database password, see [.env.example](.env.example).

## The three claims

Memory for agents is a crowded field, and [docs/neighbours.md](docs/neighbours.md) lists what others
already do. Factkeeper makes three claims, and none of them is proven yet:

1. **Trust.** What an agent writes stays a proposal until a person approves it beside its quote. The
   result will show how many false facts get through anyway.
2. **Honest cost.** The full price of a correct answer, with the cost of building the memory
   included, compared with a plain notes file and with simple search.
3. **Small and bilingual.** One PostgreSQL, five tools, and quality measured in Indonesian and in
   English.

[docs/benchmark-protocol.md](docs/benchmark-protocol.md) says how each one is tested, and which
result would make the simpler method the default.

## Work on it

You also need Node 22.11 or newer and [gitleaks](https://github.com/gitleaks/gitleaks).

```
git config core.hooksPath .githooks     # stops a commit that contains a secret

docker compose up --wait db
cd backend
uv run factkeeper init                  # creates or upgrades the tables
uv run factkeeper doctor                # says what works and what does not
uv run pytest

cd ../frontend
npm ci
npm run dev                             # needs the api, and port 3100 to be free
npm run e2e                             # starts its own stack, and also tests outages
```

| Folder | What is in it |
| --- | --- |
| `backend/` | API, command line and database. Python 3.12, FastAPI, SQLAlchemy, Alembic, Typer |
| `frontend/` | Web app. Next.js and TypeScript |
| `docs/adr/` | The decisions that shape the design, each with what was rejected and why |
| `benchmark/` | The measurements behind those decisions, each with one command to repeat it |

## Licence

Not chosen yet, so all rights are reserved for now.
