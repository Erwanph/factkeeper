# Benchmark

What does a correct answer cost with Factkeeper, and what without it? The rules are in
[docs/benchmark-protocol.md](../docs/benchmark-protocol.md). This page says how to run it.

## Run it

You need the database (`docker compose up --wait db`) and the embedding model
(`uv run factkeeper init` in `backend/`). From the top folder:

```
uv run --project backend python -m benchmark check     # fetches the projects, checks the questions
uv run --project backend python -m benchmark search    # does search find the answer? Needs no key
uv run --project backend python -m benchmark run       # asks the model, needs a key
uv run --project backend python -m benchmark report    # writes the tables again from the answers
uv run --project backend python -m benchmark grade     # grade answers yourself, without the arm
```

`run` reads `FACTKEEPER_OPENROUTER_API_KEY` from the environment. To take it from `.env`, add
`--env-file .env` after `uv run`. The free models answer 50 requests a day. When those are used up
it stops, and the same command goes on the next day. Nothing is asked twice.

All commands use the development questions. `--split test` needs a commit with a tag such as
`benchmark-1`, because the test questions count once for each frozen version.

## What is where

| File | What it holds |
| --- | --- |
| `questions/` | The questions, their answers and the lines that support them |
| `results/answers.jsonl` | Every answer with its tokens, cost and date |
| `results/grades.jsonl` | What the judge thought of each answer |
| `results/own-grades.jsonl` | The same from a person |
| `results/ingestion.json` | What it cost to read each project in |
| `results/run-dev.json` | Which answer belongs to which question, arm and round |
| `results/report-dev.md`, `.json` | The tables. The web app shows the second |
| `private/` | Texts about the private project. Git ignores this folder |

| Module | What it does |
| --- | --- |
| `projects.py` | The pinned repositories, and the file tools of arm A0 |
| `questions.py` | Reads the questions and draws the development set |
| `memory.py` | Fills a database of its own the way the service does it |
| `arms.py` | What each arm shows the model |
| `runner.py` | Asks what is missing, and stops when the quota is used up |
| `judge.py` | Compares answers with the correct ones |
| `report.py` | Turns the stored answers into tables |

## The projects

| Project | Licence | Commit |
| --- | --- | --- |
| [ministryofjustice/cloud-platform](https://github.com/ministryofjustice/cloud-platform) | MIT | `4dadd1881d98bc4b66d097b45eb9115da78f1c8b` |
| [HHS/simpler-grants-gov](https://github.com/HHS/simpler-grants-gov) | CC0 | `1158a83014aaf4cdd98afdb98da79b83c122c1e2` |
| A private research platform by the author | not public | `625188e7f24ced5f848bba044a0f83d3f720242b` |

Without the private project everything still runs, with 40 questions instead of 60.

## Two smaller measurements

They chose the embedding model and the way of ranking, and each has its own set of questions.

| Folder | What it compares | Decision |
| --- | --- | --- |
| `embedding/` | Four embedding models | [6](../docs/adr/0006-embedding-model.md) |
| `search/` | Four ways to rank passages, and the limits of recall | [5](../docs/adr/0005-search.md) |

Both need the four Indonesian files (`id-*.parquet`) of
[mteb/MIRACLReranking](https://huggingface.co/datasets/mteb/MIRACLReranking) in one folder, 30 MB in
all. The head of each script says how to start it.
