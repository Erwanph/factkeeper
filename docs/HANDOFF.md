# Handoff

Updated 25 December 2026. Keep this current. A new session has to be able to continue from this file
alone.

## Where it stands

Everything that needs neither a language model nor an account is built and tested. What is left
waits for something that only Erwan can give, see the end of this page.

| Phase | State | What is still open |
| --- | --- | --- |
| 0. Ground | Done | The checks on GitHub have never run. The account is blocked there because of its billing |
| 1. Recall | Done | Three questions in a fresh Claude Code session, by Erwan |
| 2. Measure before the graph | The rules, 60 questions, the runner for all arms and the tables are done | Every run that asks a model |
| 3. Facts and the graph | Built, and tested with a stand-in for the model | Whether the graph helps, and for which questions. How well facts are read |
| 4. The web app | Done | |
| 5. Trust and sign-in for agents | Done, and the table of false facts is in the report | The review by a person |
| 6. Ship | Report, README, film, LangChain package, demo content and deployment files are done | The test questions, the deployment, the licence |

How it works is in the [README](../README.md) and the [decisions](adr/). The results, also the bad
ones, are in the [report](benchmark-report.md).

## Verified

| What | How |
| --- | --- |
| The backend | 336 tests on a real PostgreSQL 18, with the role that the service has in use. mypy is strict |
| A clean Linux machine | Three of the five jobs of the workflow, gone through by hand in containers: 334 backend tests on Python 3.12 and on 3.14, the checks of the frontend, and the search for secrets. The other two tests need the documents of the demo |
| No token can approve a fact | Every way in is tried in `test_trust.py`, `test_people.py` and `test_rights.py` |
| The web app | 41 tests in Chrome against a stack of their own, from the first passkey to a signed review, with outages, two widths, light and dark, and an accessibility check on every page |
| MCP | The official client over HTTP and stdio. With sign-in, the whole way with a certified provider and the official client |
| The skill | Passes `skills-ref`, the check of the standard |
| The LangChain package | The standard tests that LangChain has for retrievers, against a real service |
| The infrastructure files | `tofu validate`, and 5 tests with a stand-in for Google |
| The demo | Its facts stand word for word in their documents (`test_demo.py`). The film plays the whole story on a fresh stack |
| How names are matched | Names of 1,467 things from Wikidata and 589 articles, see the [report](benchmark-report.md) |
| Search in two languages | 191 decisions that exist in both, asked in both. Run three times with the same result |
| MCP and the command line | The same 40 questions through both gave the same text 40 times. Both are the real ones, over a running service |
| The size of the public demo | The image with one processor and 1 GiB on the laptop: ready after 3.7 to 4.1 seconds, 40 questions at once without an error. Afterwards it held 673 MiB of memory, and 818 at the highest moment |
| Nothing calls home | In a container without a network, the service looked up no name but that of its database |
| The workflows of GitHub Actions | Read by `actionlint` and `zizmor`, which found no error. They have never run at GitHub |

## Weak or not verified

- **Nothing has asked a real language model.** Reading facts out of documents, comparing them, the
  answers and the judge of the benchmark have only seen a stand-in.
- **Nothing is deployed.** The rights of the account that deploys, `factkeeper init` at Neon and all
  of [deploy/README.md](../deploy/README.md) have never met a real account.
- **The 60 questions and the 120 statements were written by a model.** No person has checked them.
- **Asking across languages finds less**, by 3 to 7 questions in a hundred.
- **Four numbers of the walk through the graph are guesses**, and so is its limit for a busy thing.
  They stand at the top of `memory/search.py`.
- **One thing can have two entries.** The rule for names merges 98% rightly, and only a tenth of
  what it could. [Decision 8](adr/0008-facts.md) names what to try next.
- **A session at the identity provider was only tried with one provider**, and not in the cloud.
- **The first visitor on localhost becomes the owner.** Compare the fingerprint that
  `factkeeper verify` prints with the one on the Access page.
- **The policy for scripts in the web app allows inline ones**, because Next.js writes them.
- **Search slows down with size.** At about 20,000 passages a recall would take 300 ms, which is an
  estimate.
- **An example of a signed URL looks like a secret**, so its file is refused. The comment
  `gitleaks:allow` on that line lets it in.
- **Tokens are counted with the tokenizer of the embedding model.** For a language model that is an
  estimate.
- **The neighbours were read and not tried.**
- **Only one Windows 11 laptop and Linux containers were tested.** Nothing has run on macOS.

## Next

1. **With a key in `.env`**, run `uv run --env-file .env --project backend python -m benchmark run`
   for the development questions. The free model answers 50 requests a day, and the same command
   goes on the next day. Start with a pilot of five questions, because all numbers about quota and
   size are guesses until then: part A about 265 requests, part B 260, all of part B 2,320. The two
   arms where an agent asks the memory itself take about 165 more. They only run when `--arms` names
   them. `poison --ask` takes one or two, so it is the cheapest first result.
2. **Look at the results with the rule in the [protocol](benchmark-protocol.md).** If text and facts
   together do not clearly win, recall shows only text by default.
3. **Freeze.** Commit, set the tag `benchmark-1`, and run the test questions once.
4. **Fill the open rows** in the report, the README and the Benchmark page.
5. **Deploy** with [deploy/README.md](../deploy/README.md), and correct what does not work there.
6. **Part D, how well facts are read.** Once Erwan has labelled some texts, `python -m benchmark
   extraction` lets the model read the same ones in two to four requests, and prints precision,
   recall and F1. Then read `results/extraction-side-by-side.json`, because the score does not look
   at the words between two things. The result has no place on the Benchmark page yet.

## Waiting for Erwan

| What | What it opens | How |
| --- | --- | --- |
| A key for OpenRouter in `.env` | Steps 1 to 4 | Create it at openrouter.ai and put it behind `FACTKEEPER_OPENROUTER_API_KEY`. Only free models are used |
| The billing block at GitHub | The checks on every push, and the deployment | Billing and licensing in the settings of the account. Then `gh run rerun 51598254774` |
| Three questions in a new Claude Code session in this folder | The end of phase 1 | Allow the MCP server `factkeeper` when it asks |
| The review of 120 statements, 30 at a sitting | How many false facts get past a person | `python -m benchmark review`. Do not read `benchmark/poison/cases.toml` before |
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
- Docker on this laptop has less than 2 GB of memory for everything. Run the browser tests, the
  film, the demo and the tests of the infrastructure one after the other.
- The browser tests use the ports 3190, 8190 and 5590, the film 3160, 8160 and 5560, the blind
  review 3180, 8180 and 5580. The normal stack may stay up beside them.
- Passkeys belong to `localhost`. At `127.0.0.1` they do not work.
- `next dev` on Node 22.11 needs `NODE_OPTIONS=--experimental-require-module`.
- Days in the memory are UTC days. A fact counts once its first day has begun anywhere on Earth, so
  a planned change can show up to 14 hours early.
