# Handoff

Updated 26 December 2026. Keep this current. A new session has to be able to continue from this file
alone.

## Where it stands

Everything is built and tested, apart from what needs an account in the cloud. The benchmark with a
free language model has begun: 27 of the 52 answers of its first part are there, and none is graded
yet. What is left takes days, because of 50 free requests a day, or waits for something that only
Erwan can give, see the end of this page.

| Phase | State | What is still open |
| --- | --- | --- |
| 0. Ground | Done | The checks on GitHub have never run. The account is blocked there because of its billing |
| 1. Recall | Done | Three questions in a fresh Claude Code session, by Erwan |
| 2. Measure before the graph | The rules, 60 questions, the runner for all arms and the tables are done. The development questions are running | The rest of them, then the test questions |
| 3. Facts and the graph | Built. A real model has read the first part of two projects | Whether the graph helps, and for which questions. How well facts are read |
| 4. The web app | Done | |
| 5. Trust and sign-in for agents | Done. The report says what became of 60 false facts, at worst and with a real model | The review by a person |
| 6. Ship | Report, README, film, LangChain package, demo content and deployment files are done | The test questions, the deployment, the licence |

How it works is in the [README](../README.md) and the [decisions](adr/). The results, also the bad
ones, are in the [report](benchmark-report.md).

## Verified

| What | How |
| --- | --- |
| The backend | 359 tests on a real PostgreSQL 18, with the role that the service has in use. mypy is strict |
| A clean Linux machine | Three of the five jobs of the workflow, gone through by hand in containers. On 26 December: 357 backend tests on Python 3.12 and the checks of the frontend, and the version of the night before on Python 3.14. The day before: the search for secrets. The other two tests need the documents of the demo |
| No token can approve a fact | Every way in is tried in `test_trust.py`, `test_people.py` and `test_rights.py` |
| The web app | 41 tests in Chrome against a stack of their own, from the first passkey to a signed review, with outages, two widths, light and dark, and an accessibility check on every page |
| MCP | The official client over HTTP and stdio. With sign-in, the whole way with a certified provider and the official client |
| The skill | Passes `skills-ref`, the check of the standard |
| The LangChain package | The standard tests that LangChain has for retrievers, against a real service |
| The infrastructure files | `tofu validate`, and 5 tests with a stand-in for Google |
| The demo | Its facts stand word for word in their documents (`test_demo.py`). The film plays the whole story on a fresh stack |
| How names are matched | Names of 1,467 things from Wikidata and 589 articles, see the [report](benchmark-report.md) |
| Search in a large memory | Four sizes up to 49,000 passages, see [decision 5](adr/0005-search.md#how-time-grows-with-size). For 300 searches the faster version gave the same results as the one before |
| Search in two languages | 191 decisions that exist in both, asked in both. Run three times with the same result |
| A second model that puts the passages in order | Three of them, against a rule that was committed before. Not taken, see [decision 12](adr/0012-second-ranking.md) |
| MCP and the command line | The same 40 questions through both gave the same text 40 times. Both are the real ones, over a running service |
| A real model | 87 answers on 25 and 26 December: reading documents, comparing facts, answering with and without file tools, grading. Every call is in the database with its tokens and price |
| The size of the public demo | The image with one processor and 1 GiB on the laptop: ready after 3.7 to 4.1 seconds, 40 questions at once without an error. Afterwards it held 673 MiB of memory, and 818 at the highest moment |
| Nothing calls home | In a container without a network, the service looked up no name but that of its database |
| The workflows of GitHub Actions | Read by `actionlint` and `zizmor`, which found no error. They have never run at GitHub |

## Weak or not verified

- **Whether it is worth it is not known.** No answer of the comparison is graded yet.
- **Comparing facts has not worked with a real model yet.** The first way failed with 400 pairs, and
  the new one waits for its first try. The comparison comes after all documents of a project are
  read.
- **Quotes can miss.** Of 171 facts that a real model read, Claude judged that the quote says the
  whole fact for 158, and does not say it for 5. No person has checked that.
- **Nothing is deployed.** The rights of the account that deploys, `factkeeper init` at Neon and all
  of [deploy/README.md](../deploy/README.md) have never met a real account.
- **The 60 questions and the 120 statements were written by a model.** No person has checked them.
  Claude compared the 40 public questions with the code, and four had to be changed.
- **The memory believes the documentation.** Where that is behind the code, the memory is wrong with
  it. This happened with one of the first ten questions.
- **Asking across languages finds less**, by 3 to 7 questions in a hundred.
- **The order of the passages is the weak part of the search.** With a perfect order, a recall would
  show everything that is needed for 42 of 47 chats, and it does for 24. A second model did not help
  enough. Without the limit for passages that are far behind the best one it would be 29, for half
  as many tokens again. [Decision 12](adr/0012-second-ranking.md) says when to look at it again.
- **Four numbers of the walk through the graph are guesses**, and so is its limit for a busy thing.
  They stand at the top of `memory/search.py`.
- **One thing can have two entries.** The rule for names merges 98% rightly, and only a tenth of
  what it could. [Decision 8](adr/0008-facts.md) names what to try next.
- **A session at the identity provider was only tried with one provider**, and not in the cloud.
- **The first visitor on localhost becomes the owner.** Compare the fingerprint that
  `factkeeper verify` prints with the one on the Access page.
- **The policy for scripts in the web app allows inline ones**, because Next.js writes them.
- **Search slows down with size.** With 49,000 passages, 8.1 million tokens, half of the recalls
  take up to 270 ms, and one in twenty more than 534.
- **An example of a signed URL looks like a secret**, so its file is refused. The comment
  `gitleaks:allow` on that line lets it in.
- **Tokens are counted with the tokenizer of the embedding model.** For a language model that is an
  estimate.
- **The neighbours were read and not tried.**
- **Only one Windows 11 laptop and Linux containers were tested.** Nothing has run on macOS.

## Next

1. **The development questions.** On Erwan's laptop the Claude desktop app does this every morning
   at 07:14, with the task `factkeeper-daily-benchmark` under Scheduled. It starts Docker, runs the
   command below, commits `benchmark/results/` and pushes. It changes no code, leaves the test
   questions alone, and pauses itself when nothing is left to ask or when two days bring nothing
   new. Its schedule has not started it yet. By hand it is this, every day:

   ```
   uv run --env-file .env --project backend python -m benchmark run --arms A0,A1,A2 --keep-trying
   ```

   Then the same without `--arms`. That begins with reading the facts of both projects, which takes
   about 48 requests, so the main comparison goes first. About 135 requests are left for all of it.

   The free models answer 50 requests a day, for everything that uses the key together. A day begins
   at 00:00 UTC, which is 07:00 in Jakarta. The command stops by itself and goes on where it was.
   The tables follow by themselves, also on the Benchmark page. Commit every change in
   `backend/src` and in the benchmark before the next morning, or the task does not run.
2. **Look at the results with the rule in the [protocol](benchmark-protocol.md).** If text and facts
   together do not clearly win, recall shows only text by default. If wrong answers mostly come from
   a missing passage, try the full budget of [decision 12](adr/0012-second-ranking.md) before the
   next step.
3. **Freeze.** Commit, set the tag `benchmark-1`, and run the same command with `--split test`,
   about 267 requests. Results may be committed in between. A change in `backend/src` or in the
   benchmark itself ends the run, because the test questions belong to one version.
4. **Fill the open rows** in the report and the README.
5. **The two arms where an agent asks the memory itself**, with `--arms A4-mcp,A4-cli`. Then part B
   with `--part B`. The protocol has the number of requests for each.
6. **Deploy** with [deploy/README.md](../deploy/README.md), and correct what does not work there.
7. **Part D, how well facts are read.** Once Erwan has labelled some texts, `python -m benchmark
   extraction` lets the model read the same ones in two to four requests, and prints precision,
   recall and F1. Then read `results/extraction-side-by-side.json`, because the score does not look
   at the words between two things. The result has no place on the Benchmark page yet.

## Waiting for Erwan

| What | What it opens | How |
| --- | --- | --- |
| The mode of the daily task | Results every morning without a click. In the mode it has now, it stops at every command and asks | Scheduled in the sidebar, "Benchmark Factkeeper", Edit, then Auto. It still asks before each push, because `.claude/settings.json` says so |
| The billing block at GitHub | The checks on every push, and the deployment | Billing and licensing in the settings of the account. Then `gh run rerun 51598254774` |
| Three questions in a new Claude Code session in this folder | The end of phase 1 | Allow the MCP server `factkeeper` when it asks |
| The review of 120 statements, 30 at a sitting | How many false facts get past a person | `python -m benchmark review`. Before that, read neither `benchmark/poison/cases.toml` nor `benchmark/results/poison-model-side-by-side.json` |
| The facts of 60 short texts, as many at a time as he likes | How well the model reads facts, in both languages | `python -m benchmark label`. Two weeks later 20 of them again, with `--again` |
| The first passkey at http://localhost:3100 | His own memory | Then vouch for his own folders in the Inbox |
| Accounts at Google Cloud, Neon and Vercel | The public demo | `deploy/README.md`. Google wants a payment card |
| A licence | Others may use the code | Without one all rights are reserved |
| Whether the repository becomes public | The link in a CV | Read [notes and history](#before-it-becomes-public) first |

### Before it becomes public

- gitleaks found no secret in the whole history on 25 December 2026. A hook scans every new commit.
- `notes/`, `benchmark/private/` and `.cache/` are ignored by git and were never committed.
- The report names a private research platform by its kind and its scores, and nothing else about
  it.

## Traps

- A new checkout has neither the embedding model nor anything else that git ignores, and CI starts
  with one. So no test may need them. `conftest.py` hides the model from the tests.
- The free model of the benchmark may keep what it is shown. It only gets public text. The questions
  about the private project never go to it, and a test checks that.
- A request that reads documents names the things that are already known. So after a change in what
  `extraction.py` makes of an answer, the benchmark has to read almost all documents again, about 38
  requests. It only notices a change of the prompt by itself. For any other, take `A3` and `A4` out
  of `results/ingestion.json`. A change in how facts are compared costs no reading.
- Postgres in its container asks for no password on a connection from inside that container. Tests
  that run there have to use its address in the network, or one of them fails.
- Docker does not start with Windows on this laptop. Start it in a terminal with
  `docker desktop start`. The laptop also crashes about twice a day, and Windows installs updates in
  the morning, so nothing should depend on a program that waits through the night.
- Windows does not replace a file while another program reads it. `write_whole` in
  `benchmark/results.py` tries again for five seconds.
- Docker on this laptop has less than 2 GB of memory for everything. Run the browser tests, the
  film, the demo and the tests of the infrastructure one after the other.
- The browser tests use the ports 3190, 8190 and 5590, the film 3160, 8160 and 5560, the blind
  review 3180, 8180 and 5580. The normal stack may stay up beside them.
- Passkeys belong to `localhost`. At `127.0.0.1` they do not work.
- `next dev` on Node 22.11 needs `NODE_OPTIONS=--experimental-require-module`.
- Days in the memory are UTC days. A fact counts once its first day has begun anywhere on Earth, so
  a planned change can show up to 14 hours early.
