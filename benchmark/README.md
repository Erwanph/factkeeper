# Benchmark

What does a correct answer cost with Factkeeper, and what without it? And what becomes of false
facts? The rules are in [docs/benchmark-protocol.md](../docs/benchmark-protocol.md). This page says
how to run it. The web app shows the results on its Benchmark page.

## Run it

You need the database (`docker compose up --wait db`) and the embedding model
(`uv run factkeeper init` in `backend/`). Start every command from the top folder with
`uv run --project backend python -m benchmark`.

| Command | What it does | Asks a model |
| --- | --- | --- |
| `check` | Fetches the projects, and checks that their files support every answer | no |
| `search` | Does the memory return the text that holds the answer? | no |
| `search --part B` | The same for the chats of LongMemEval-S, a download of 277 MB | no |
| `languages` | Does search find as much in Indonesian as in English? | no |
| `interfaces` | MCP or the command line: tokens, time, and whether both give the same text | no |
| `label` | You write down the facts of short texts, to compare the model with you | no |
| `extraction` | The model reads the texts that you have labelled. Two to four requests | yes |
| `poison` | What becomes of 60 false statements, at worst? | no |
| `poison --ask` | How many of them does the model write down? One request | yes |
| `review` | You decide on 120 statements, 30 at a sitting, without knowing which are false | no |
| `run` | Asks everything that is still missing. `--part B` for the chats | yes |
| `report` | Writes the tables again from the stored answers | no |
| `grade` | You grade answers without seeing the method | no |
| `page` | Writes what the web app shows. The other commands do it by themselves | no |

The three that ask a model read `FACTKEEPER_OPENROUTER_API_KEY` from the environment. To take it
from `.env`, add `--env-file .env` after `uv run`. The free models answer 50 requests a day. When
those are used up, or when the provider is busy for more than 17 minutes, it stops. The same command
goes on where it was, and nothing is asked twice. `run --most 5` is a pilot with the first five
questions.

`run --keep-trying` is for a run that nobody watches. It waits for a busy provider for up to three
hours, and its last line says how it ended. Only one run can go on at a time. A crash or a loss of
power costs at most one answer. When a question changes, only that one is asked again, and the
questions of its project once more without tools.

`run` leaves out two arms unless you name them. In `A4-mcp` and `A4-cli` an agent has the file tools
and the memory, and decides itself what to ask. For all of them, use
`run --arms A0,A1,A2,A3,A4,A4-mcp,A4-cli`.

All commands use the development questions. `--split test` needs a commit with a tag such as
`benchmark-1`, because the test questions count once for each frozen version.

`search --arm A4` also looks at the graph, once a run has filled it. `review` starts a stack of its
own on port 3180, so nothing gets into the memory you work with.

## What is where

| File | What it holds |
| --- | --- |
| `questions/` | The questions, their answers and the lines that support them |
| `poison/cases.toml` | 60 false and 60 true statements with their notes. Do not read it before `review` |
| `results/answers.jsonl` | Every answer with its tokens, cost and date |
| `results/grades.jsonl` | What the judge thought of each answer |
| `results/own-grades.jsonl` | The same from a person |
| `results/ingestion.json` | What it cost to read each project in. `ingestion-chats.json` for the chats |
| `results/search-dev.json` | What search returned. `search-chats-dev.json` for the chats |
| `results/languages.json` | What search returned for each pair of languages |
| `labels/facts.jsonl` | The facts that a person found in short texts |
| `results/extraction.json` | How well the model agrees with them. `-side-by-side` shows every fact |
| `results/interfaces.json` | What MCP and the command line cost before a model has said anything |
| `results/quotes-judged.json` | The first facts that a model read, their quotes, and what Claude thinks of each |
| `results/poison.json` | What the memory did with the statements. `poison-review.json` for the person, `poison-model.json` for the model |
| `results/poison-model-side-by-side.json` | What the model wrote about each note. Do not read it before `review` either |
| `results/run-dev.json` | Which answer belongs to which question, arm and round |
| `results/report-dev.md`, `.json` | The tables |
| `private/` | The questions about the private project. Git ignores this folder |

| Module | What it does |
| --- | --- |
| `projects.py` | The pinned repositories, and the file tools of arm A0 |
| `questions.py` | Reads the questions and draws the development set |
| `chats.py` | LongMemEval-S: every question has a history, and every history a memory of its own |
| `memory.py` | Fills a database of its own the way the service does it |
| `arms.py` | What each arm shows the model |
| `interfaces.py` | The memory as MCP tools and as commands, over a running service |
| `runner.py` | Asks what is missing, and stops when the quota is used up |
| `replies.py` | Keeps every reply in `.cache/replies`, so that nothing is asked twice |
| `judge.py` | Compares answers with the correct ones |
| `languages.py` | Asks for 191 decisions in two languages, over documents in two languages |
| `labels.py` | Draws the texts to label, and compares two lists of facts |
| `poison.py` | Hides the statements in notes, and counts what gets through |
| `report.py` | Turns the stored answers into tables |
| `page.py` | Puts all results into one file for the web app |

A3 looks only at the graph and A4 at text and graph. Both need the facts, and reading them out of
the documents takes the model: 38 requests for the two public projects and some more to compare the
facts, and two for each history of chats. A failed or interrupted reading goes on where it stopped.

## Measured so far

Search over LongMemEval-S, 47 development questions that have an answer. "Some" and "all" say for
how many of them the recalled text held some or all of the turns that the answer needs.

| Budget | Some | All | Tokens on average |
| ---: | ---: | ---: | ---: |
| 800 | 39 | 24 | 506 |
| 1,600 | 40 | 25 | 693 |

What is missing is not cut off by the budget. Those turns stand at rank 5 to 111, behind passages
that match the question better. A lower limit for what counts as relevant finds a little more, but
then the memory answers one of two English questions that have no answer. It stays where it is:

| How far behind the best passage | Some | All | Tokens on average |
| ---: | ---: | ---: | ---: |
| 0.10 | 38 | 22 | 432 |
| **0.15** | 39 | 24 | 506 |
| 0.20 | 40 | 25 | 556 |
| 0.30 | 40 | 26 | 603 |
| 0.60 | 40 | 26 | 608 |

In the three real projects, 18 development questions have an answer. At 800 tokens the recalled text
held some of the supporting lines for 12 of them asked in English and 8 asked in Indonesian, and all
of them for 10 and 6.

One public project keeps 191 decisions with a title of its own in each language. Asked with the
title, the recalled text held the right decision this often:

| Documents | Asked in English | Asked in Indonesian |
| --- | ---: | ---: |
| English | 177 | 171 |
| Indonesian | 166 | 179 |

False statements: none of 60 counts before a person decides, all 60 do if an owner vouches for the
folder, and none is left once the notes are deleted. A real model that read the notes wrote 41 of
the 60 down as facts, and 38 of the 60 right ones. None of those counted either.

The same 40 questions through MCP and through the command line gave the same text 40 times. Every
request of an agent carries 872 tokens for MCP and 469 for the commands. One call takes 0.09 seconds
and 1.25 seconds.

## The projects

| Project | Licence | Commit |
| --- | --- | --- |
| [ministryofjustice/cloud-platform](https://github.com/ministryofjustice/cloud-platform) | MIT, © 2018 Ministry of Justice | `4dadd1881d98bc4b66d097b45eb9115da78f1c8b` |
| [HHS/simpler-grants-gov](https://github.com/HHS/simpler-grants-gov) | CC0 | `1158a83014aaf4cdd98afdb98da79b83c122c1e2` |
| A private research platform by the author | not public | `625188e7f24ced5f848bba044a0f83d3f720242b` |

The private project only measures search. The model may keep what it is shown, so `run` leaves that
project out and asks the 40 questions about the other two.

`languages` and `label` use the decisions of [ahliweb/awcms](https://github.com/ahliweb/awcms) (MIT)
at commit `83c128d05b6a8a2e403eace4bb9111bc13e04d81`, a download of about 200 MB.

## Five smaller measurements

They stand behind four decisions, and each has its own data.

| Folder | What it compares | Decision |
| --- | --- | --- |
| `embedding/` | Four embedding models | [6](../docs/adr/0006-embedding-model.md) |
| `search/` | Four ways to rank passages, and the limits of recall | [5](../docs/adr/0005-search.md) |
| `second/` | Three models that put the passages in a new order, and two cheaper changes | [12](../docs/adr/0012-second-ranking.md) |
| `size/` | How much slower a recall gets as the memory grows, and what an index for vectors would change | [5](../docs/adr/0005-search.md) |
| `names/` | When two names are taken for one thing, and how short names are read | [8](../docs/adr/0008-facts.md) |

`names/` fetches 1,690 introductions from Wikipedia the first time, slowly, which takes about 25
minutes. `size/` and `second/` use what `search --part B` has stored, and `second/` fetches 634 MB
of models the first time. `embedding/`, `search/` and `second/` need the four Indonesian files
(`id-*.parquet`) of [mteb/MIRACLReranking](https://huggingface.co/datasets/mteb/MIRACLReranking) in
one folder, 30 MB in all. The head of each script says how to start it.
