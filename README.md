# Factkeeper

Agent memory you can audit.

People who work with AI agents explain the same project again in every new session. Factkeeper
remembers it for them. Each fact keeps the sentence it came from, its history and who approved it,
and an agent can only propose a fact. A person decides.

**Status: phase 0 of 6.** The service starts, sets up its database and checks itself. It cannot
store or recall anything yet. [docs/HANDOFF.md](docs/HANDOFF.md) has the next step.

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/).

```
docker compose up --build --wait
```

Then open http://localhost:3100. It should say "Factkeeper is running". If it does not, it says
which check failed and what to do about it.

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

You also need [uv](https://docs.astral.sh/uv/), Node 22.11 or newer and
[gitleaks](https://github.com/gitleaks/gitleaks).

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
npm run e2e                             # tests the running stack, including outages
```

| Folder | What is in it |
| --- | --- |
| `backend/` | API, command line and database. Python 3.12, FastAPI, SQLAlchemy, Alembic, Typer |
| `frontend/` | Web app. Next.js and TypeScript |
| `docs/adr/` | The decisions that shape the design, each with what was rejected and why |

## Licence

Not chosen yet, so all rights are reserved for now.
