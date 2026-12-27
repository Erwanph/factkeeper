# Factkeeper

**AI agents forget your project after every session. Factkeeper remembers it, and you can check
every fact it knows.**

![An agent proposes a change, a person signs it, and the old fact is closed](docs/media/demo.gif)

Each fact keeps the sentence it came from, the days on which it was true, and who approved it. An
agent can only propose one. A person signs it with a passkey, and no token can do that.

| Measured | Result |
| --- | --- |
| What an agent reads for a question about 109,000 tokens of old chats | **506 tokens** on average |
| Is the answer in there? | All of it for 24 of 47 questions, some of it for 39 |
| 60 false statements hidden in notes, before a person decides | **None counts as true.** 56 can be found, marked as unverified |
| A free language model reads the same notes | It writes 41 of the 60 down as facts. **None of them counts** before a person decides |
| The 60, after the owner has vouched for that folder | **All count.** This is the weak spot |
| What a correct answer costs, compared with a plain notes file | Not measured yet |

[Watch the demo, two minutes](docs/media/demo.mp4) · [Read the report, with what did not
work](docs/benchmark-report.md) · There is no public demo yet, but [one command starts it on your
machine](#run-it)

## How it works

```mermaid
flowchart LR
  docs[Your documents] -->|factkeeper sync| service
  agent[Claude Code, Hermes<br>or another agent] -->|MCP, command line, REST| service
  person[You] -->|passkey| web[Web app]
  web --> service["Service<br>search, facts, rules"]
  service --> db[("PostgreSQL<br>with pgvector")]
```

- **Recall.** One SQL query ranks all passages by meaning and by words. The embedding model runs
  on the processor of your machine, so a question costs nothing and no text leaves it. If nothing
  fits, the memory says so instead of guessing. It finds as much in Indonesian as in English
  ([191 questions](docs/benchmark-report.md#search)).
- **Facts with a history.** A fact is a subject, a relation and an object, with a first and a last
  day. A new fact closes the old one, and you can ask what was true on any day.
- **Trust.** The database refuses a fact that nobody answers for. Each decision is signed with a
  passkey, and `factkeeper verify` checks the signatures on your own computer.
- **For agents.** An MCP server, a command line with `--json` and fixed exit codes, a
  [skill](skills/factkeeper-memory/SKILL.md) that says when to ask and what never to propose, and a
  [retriever for LangChain](integrations/langchain/README.md) with an example for LangGraph.
- **Reading facts out of documents.** A language model can do it. The program looks up the lines
  that hold a fact, and drops a fact that no lines hold. In a first look at two public projects,
  Claude judged that the quote says the whole fact for 158 of 171.

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/).

```
git clone https://github.com/Erwanph/factkeeper.git
cd factkeeper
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

An agent can run the commands instead of using MCP. For that, `factkeeper` has to work in every
folder. This installs it for your user, from the top folder of the repository:

```
uv tool install --python 3.12 ./backend
```

http://localhost:3100 shows what an agent would read for a question, and what waits for your
decision. The first person who creates a passkey there owns the memory. The Connect page has the
setup for other agents, and the Status page says what is wrong when something does not work.

`docker compose down` stops everything and keeps the data. `docker compose down --volumes` deletes
the data too. To change a port or the database password, see [.env.example](.env.example). To see it
with the content of the video, follow [demo/README.md](demo/README.md).

## Limits

- **It may not be worth it for a small project.** A notes file that the agent always reads is
  simpler. The benchmark that compares the two needs a language model and has only begun.
- **It does not know what is true.** It knows who answers for a statement. Somebody who approves
  without reading, or vouches for a folder with a false note in it, lets that note in.
- **Marked is not harmless.** An agent can still read a note that nobody has vouched for. It is
  marked as unverified, and the agent may believe it anyway.
- **It remembers documents and not code.** For the structure of code, other tools are better.
- **One laptop.** It has only run on the author's Windows 11 machine and in Linux containers. The
  files for [a public demo](deploy/README.md) are tested without an account, and nothing is
  deployed.

Memory for agents is a crowded field, and an inbox for facts is not new.
[docs/neighbours.md](docs/neighbours.md) says what others do already. What I did not find anywhere
are two numbers: how many false facts get past a person who reviews them, and what a correct answer
costs with the building of the memory included. The [protocol](docs/benchmark-protocol.md) says how
both are measured here, and which result would make the simpler method the default.

## Decisions

Each one says what was rejected and why.

| | |
| --- | --- |
| Data | [One PostgreSQL](docs/adr/0001-one-postgres.md), [the workspace in every key](docs/adr/0003-workspace-in-every-key.md), [two clocks for every fact](docs/adr/0004-two-clocks.md) |
| Trust | [The database refuses trust that nobody gave](docs/adr/0002-database-enforces-trust.md), [signed decisions](docs/adr/0009-signed-decisions.md), [sign-in for agents](docs/adr/0010-oauth.md) |
| Search and language | [One query for meaning and words](docs/adr/0005-search.md), [a small multilingual model](docs/adr/0006-embedding-model.md), [no second model for the order](docs/adr/0012-second-ranking.md), [what a fact is](docs/adr/0008-facts.md) |
| Running it | [One service](docs/adr/0007-one-service.md), [a public demo that sleeps](docs/adr/0011-public-demo.md) |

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
npm run film                            # makes the video from the real app, needs ffmpeg
```

| Folder | What is in it |
| --- | --- |
| `backend/` | API, MCP server, command line and database. Python 3.12, FastAPI, SQLAlchemy, Alembic, Typer |
| `frontend/` | Web app. Next.js and TypeScript, tested in a real browser |
| `skills/`, `integrations/` | The skill for agents, and the package for LangChain |
| `benchmark/` | Questions, runner and results, each with one command to repeat it |
| `demo/`, `deploy/` | What the public demo holds, and how it gets online. OpenTofu, Cloud Run, GitHub Actions |
| `docs/` | Decisions, protocol, report, and [the state of the work](docs/HANDOFF.md) |

## How it was made

Most of the code and of these documents was written with Claude Code, on the author's brief and
under his rules, and the commits say so. The [decisions](docs/adr/) give the reasons, and the
[report](docs/benchmark-report.md) gives the measurements. Where Claude judged a result instead of
a person, the text says that.

## Licence

[MIT](LICENSE). Text that `benchmark/` and `demo/` quote from other projects keeps the licence of
its project. [benchmark/README.md](benchmark/README.md#the-projects) and
[demo/README.md](demo/README.md) name them.
