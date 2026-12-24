# Handoff

Updated 24 December 2026, at the end of phase 0. Keep this current. A new session has to be able to
continue from this file alone.

## State

Nothing can be stored or recalled yet. What exists:

- **Database.** 13 tables and the first migration. The rules about trust and about workspaces are
  constraints, and the audit table only accepts new rows.
- **Command line.** `factkeeper init` creates or upgrades the tables. `factkeeper doctor` says what
  works and what to fix. Both take `--json`.
- **API.** `/health/live` and `/health/ready`, and nothing else.
- **Web.** One page that shows the result of those checks. The Recall page replaces it in phase 1.
- **Guards.** A commit hook and CI look for secrets. CI also runs the linters, the type checks, the
  tests, the whole stack in a browser, and a scan of both images.
- **Documents.** Four [decisions](adr), a draft of the [benchmark protocol](benchmark-protocol.md),
  and what the [neighbours](neighbours.md) already do.

How to run and test it is in the [README](../README.md).

## Verified on 24 December 2026

| What | How |
| --- | --- |
| A clean clone starts with one command | Cloned into an empty folder with no database volume, then `docker compose up --build --wait`. With the base images already downloaded, the build took 43 seconds and the start 9. All tests below also passed from that clone |
| Trust and workspace rules hold | 32 backend tests on a real PostgreSQL 18. They try each forbidden row and check which constraint refuses it |
| Migrations and models agree | A test compares columns, constraints and indexes of both, then undoes and repeats the migration |
| The page tells the truth during an outage | 8 browser tests stop the API, stop the database and freeze the API, then check that the page recovers |
| The page is usable | Automatic accessibility checks at 1280 and 375 pixels, in light and dark mode, and once with the keyboard only |
| The images have no known serious holes | Trivy finds nothing rated high or critical that has a fix |
| The secret guards work | A random fake key was refused by the commit hook, and found by the CI scan even after a later commit had removed it |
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
- **The neighbours were read, not tried.**
- **Only this Windows 11 laptop was tested.** The backend checks also passed in a Linux container.
  The browser tests have not run on Linux, and nothing has run on macOS.

## Next: phase 1, a thin slice

A folder goes in, and a cited answer comes out through the command line, local MCP and a plain
Recall page. In this order:

1. `factkeeper add <folder>` and `factkeeper sync`. Read Markdown and plain text, respect
   `.gitignore`, and refuse a file that contains a secret. Store each version of a file once.
   Record who wrote a source from the start, and make "imported" the default. A folder of the owner
   can hold text that an agent wrote.
2. Choose the embedding model by measuring. Take about 30 questions with a known passage, in both
   languages, and compare a few multilingual models that run on a CPU: does the passage come back,
   how long does it take, how large is the download. Ask before a download of more than 1 GB.
3. Add the search and embedding columns in migration 0002.
4. Recall: run full-text and vector search, merge them with reciprocal rank fusion, pack the best
   passages into the caller's token budget with short citations, and say so when nothing fits.
   Log every recall.
5. MCP over stdio with two tools, `recall` and `open_source`. Read the specification of 2026-07-28
   first. Add `factkeeper recall`.
6. The Recall page.

**Done when** a fresh Claude Code session answers three real questions about one of Erwan's projects
through Factkeeper, with sources, using at most 800 tokens of recalled text for each.

## Waiting for Erwan

| Decision | Needed before | Why |
| --- | --- | --- |
| Buy $10 of OpenRouter credit once, or not | Phase 2 | It raises the free quota from 50 to 1,000 requests a day. The benchmark needs about 13,000 requests, so 262 days or 15. The credit itself stays unspent |
| Unblock GitHub Actions | CI can run | The reason is on the Billing and licensing page of the account, which only he can open |
| Licence | The repository goes public | Without one nobody may use the code |
