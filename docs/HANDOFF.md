# Handoff

Updated 24 December 2026, at the end of phase 1. Keep this current. A new session has to be able to
continue from this file alone.

## State

Documents go in and cited passages come out, through REST, MCP (HTTP and stdio), the command line
and a web page.

- **Service.** It owns the database and the embedding model. Everything else is a client of its REST
  interface, see [decision 7](adr/0007-one-service.md).
- **Command line.** `add`, `sync`, `recall`, `open`, `scopes` and `mcp` talk to the service. `init`
  and `doctor` look at the database. All take `--json`. Exit codes: 0 fine, 1 error, 2 wrong use, 3
  not ready, 4 refused.
- **MCP.** Two tools, `recall` and `open_source`, which cost an agent 275 tokens. `.mcp.json`
  connects this repository to its own memory.
- **Search.** One exact query that adds meaning and words, see [decision 5](adr/0005-search.md). The
  embedding model runs on the CPU, see [decision 6](adr/0006-embedding-model.md).
- **Web.** Recall shows what an agent reads and where it comes from. Each citation leads to the
  lines in the document. Status shows the health checks.
- **Database.** 13 tables. Facts, decisions and the audit log have their tables and rules, and
  nothing writes to them yet.

How to run and test it is in the [README](../README.md).

## Verified on 24 December 2026

| What | How |
| --- | --- |
| A folder goes in and an answer comes out | Two public repositories: 70 documents in 9 seconds, 361 in 40. A second sync changes nothing |
| Search finds the right passage | `benchmark/search`: at 800 tokens it is in the text for 92% of the English and 83% of the Indonesian questions |
| Recall stays silent when it should | 13 of 16 questions without an answer, and none of 148 with one |
| MCP works over HTTP and over stdio | The official client calls both tools, and gets the same text |
| Tokens and hosts are checked | Expired, revoked and wrong tokens, missing scopes, foreign origins and foreign host names are refused |
| One workspace cannot see another | Search, open and scopes are tried with two workspaces |
| Backend | 94 tests on a real PostgreSQL 18 |
| Web | 18 browser tests with their own stack, at two sizes, in light and dark mode, with accessibility checks and three kinds of outage |
| A clean clone starts with one command | Checked in phase 0, before the model was part of the image |
| CI | Not run yet. GitHub did not start the jobs, because Actions is blocked on the account |

## Weak or not verified

- **Whoever has the database password can fake an approval.** The constraints check that a decision
  is complete, not that it is true. Phase 5 has to close this. See
  [decision 2](adr/0002-database-enforces-trust.md).
- **Nothing writes to the audit table yet**, and the owner of the database can switch its trigger
  off.
- **A query that lists rows can forget its workspace.** Every read path needs a test with two
  workspaces.
- **An unreviewed fact could replace an approved one.** No check constraint can prevent that,
  because it spans two rows. It belongs in the code of phase 3.
- **`/health/ready` tells everyone the versions in use.** Hide it before the public demo.
- **The benchmark numbers for quota and size are guesses** until the pilot of five questions.
- **The questions behind the search numbers** were written by a model and not checked by a person.
  The limits of recall were chosen on the same questions.
- **A false alarm.** An example of a signed URL looks like a secret, so its file is refused. The
  comment `gitleaks:allow` on that line lets it in.
- **Tokens are counted with the tokenizer of the embedding model.** For a language model the budget
  is an estimate.
- **The neighbours were read, not tried.**
- **Only this Windows 11 laptop was tested.** The backend checks also passed in a Linux container.
  The browser tests have not run on Linux, and nothing has run on macOS.

## Next: phase 2, measure before the graph

The benchmark runner, and the arms A0, A1 and A2 on the 20 development questions. See
[the protocol](benchmark-protocol.md). The key for OpenRouter is still missing, so the runner is
built and tested with a stand-in for the model first.

## Waiting for Erwan

| Decision | Needed before | Why |
| --- | --- | --- |
| Paste an OpenRouter key into `.env` | Any call to a model | Only he can create one. Decided: free models only, so at most 50 requests a day |
| Ask three questions in a fresh Claude Code session | Phase 1 counts as accepted | Open a new session in this folder and allow the MCP server `factkeeper`. The Claude Code program on this laptop is not signed in outside the app, so no script can do it |
| Unblock GitHub Actions | CI can run | The reason is on the Billing and licensing page of the account, which only he can open |
| Licence | The repository goes public | Without one nobody may use the code |
