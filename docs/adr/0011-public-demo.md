# 11. The public demo sleeps until somebody comes

Accepted, 25 December 2026. Nothing of it is running yet.

## Context

People should be able to try Factkeeper without an account. The demo has almost no visitors most of
the time, nobody watches it, and it must not produce a bill. It also shows a product about trust, so
a stranger must not be able to change anything in it.

## Decision

- **The API runs on Google Cloud Run** and stops when nobody asks. At most one instance runs.
- **The database is at Neon**, which sleeps after five quiet minutes and wakes up by itself. If it
  gives no answer, every way in says so with status 503 and the advice to try it again.
- **The web app is at Vercel.** All three are in Singapore.
- **Strangers may search, and nothing else.** They get the scope `recall`, all of them together 120
  requests a minute, and no language model, because the service has no key for one. The embedding
  model runs inside the service, so a recall costs nothing but its time.
- **Not even the first owner can just sign up.** At an address that others can reach, a passkey
  needs an invitation, and only somebody who can open the database can make the first one.
- **The Google part is written in OpenTofu**, and its tests run without an account. Neon and Vercel
  are set up by hand, once. Two more providers would mean two more long-lived keys.
- **GitHub deploys without a stored key.** Google trusts runs of this repository on the main branch,
  and gives each one a password for an hour.
- A new version gets no visitors before it has answered a question. A migration may only add, and a
  version works with tables that are newer than itself. So the version before goes on during a
  deployment, and can come back after a bad one.
- The facts of the demo are written by hand and signed by a person, like everybody else's.

## Measured

The image is 252 MB when it is sent. On the author's laptop, limited to one processor and 1 GiB like
the instance on Cloud Run, three starts took 3.7 to 4.1 seconds until the health check passed. The
first question then took 151 to 261 ms, and later ones 56 to 89 ms. On Cloud Run, the start of the
container and the wake-up of the database come on top. That is not measured yet.

**Many visitors at once.** The same limits, and the database held to a quarter of a processor, which
is the smallest size at Neon. The memory held the 136 documents of the demo.

| Questions at the same time | Half answered within | 95% within | Answers a second |
| ---: | ---: | ---: | ---: |
| 1 | 0.1 s | 0.2 s | 8.6 |
| 5 | 0.6 s | 1.1 s | 7.9 |
| 20 | 3.4 s | 5.7 s | 5.6 |
| 40 | 6.9 s | 10.2 s | 5.3 |

No question failed. Strangers may ask two a second, all of them together, so they reach that limit
before the service reaches its own. Cloud Run sends an instance at most 20 at a time.

**Memory.** This is where it gets narrow. After the documents had been sent in and 320 questions had
been asked, the service held 809 MiB of its 1,024, because every thread kept what it had once used.
With `MALLOC_ARENA_MAX=2`, which the image now sets, it held 673 MiB. The highest moment was 818
MiB, counting files that the system keeps in memory and can drop. It was hardly slower: 18 answers a
second instead of 19, here with a database that had no limit.

What the free plans allowed on 25 December 2026, according to their own pages:

| | Free every month | What it means here |
| --- | --- | --- |
| [Cloud Run](https://cloud.google.com/run/pricing) | 180,000 processor seconds, 2 million requests | More than the demo needs. Singapore is in the more expensive group, so the allowance is used up faster there |
| [Artifact Registry](https://cloud.google.com/artifact-registry/pricing) | 0.5 GB | Two versions of the image, which share most of their parts |
| [Secret Manager](https://cloud.google.com/secret-manager/pricing) | 6 versions of secrets | Three are used |
| [Neon](https://neon.com/docs/introduction/plans) | 100 compute hours, 1 GB | 400 hours awake at the smallest size. After that the demo is down until the next month |
| [Vercel](https://vercel.com/docs/plans/hobby) | 1 million calls | More than the demo needs |

## Rejected

- **Supabase for the database.** A free project pauses after a week without visitors, and a person
  has to start it again.
- **Cloud SQL.** It costs money from the first hour.
- **One small server for everything.** It is the easiest to understand, and somebody has to keep it
  patched for as long as the link is in a CV.
- **Let visitors decide in the Inbox.** It would show more. But then every visitor sees what the
  last one did, and somebody has to clean up. The video shows it instead.
- **Two instances.** The limit for strangers is counted in memory, so each instance would allow the
  full number, and the highest possible bill would double.

## Consequences

- The first visitor after a quiet time waits some seconds.
- A budget at Google only sends mail. If somebody keeps the instance busy day and night, it costs
  about 3 dollars a day until a person reacts. That is an estimate from the list price.
- Somebody who asks one question every few minutes keeps the database awake and uses up its hours in
  about 16 days. Then the demo is down, and still costs nothing.
- The owner's database password never reaches the service. A separate job uses it before each
  deployment, under an account of its own.
