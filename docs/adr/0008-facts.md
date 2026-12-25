# 8. A fact is one sentence with a place in a document

Accepted, 25 December 2026.

## Context

A passage says what a document says. It cannot say what is true now, what was true in March, or
that two documents disagree. Facts can, if each one keeps its evidence. Facts come from three
places: a language model that reads documents, an agent that proposes one, and a person who corrects
one.

A free model reads the documents, with 50 requests a day. So every request has to carry a lot of
text, and the answer has to be short.

## Decision

**What a fact is.** A subject, a relation and an object, which read as one sentence: "Billing runs
on Postgres". The object is another thing or a plain value. The sentence is what people see, sign
and search. The triple is what the graph uses.

**Quotes are cut from the document.** The model sees numbered lines and answers with their numbers,
so it cannot make up a quote and spends no tokens on copying. But it may name the wrong lines for a
right fact. So the program takes the number only as a hint which document is meant. In that document
it looks for the one, two or three lines that hold most of the fact, where a rare word counts more
than a common one. All numbers of the object have to be in there, and at least half of its words by
that count. If no lines hold that, the fact is dropped.

**One request, not two.** The same request finds things, their kinds and their relations. One line
per fact, not JSON, because that takes half the tokens and a broken line costs one fact only. When
most lines are broken, the answer is asked for again.

**Which name means which thing.** Names are one thing when they are written alike ("risk veto",
`risk_veto`) or when a text explains a short form, as in "Open Policy Agent (OPA)". For that, the
first letters of the words count, and otherwise the algorithm of Schwartz and Hearst. Everything
else stays apart. A wrong merge mixes up facts and nobody notices, while two entries for one thing
only cost a little recall.

**Who may trust what.** The origin of the document decides, as
[decision 2](0002-database-enforces-trust.md) says. A fact from one of the owner's own documents
counts at once and is marked as unreviewed. Everything else waits.

**An unreviewed fact lives as long as its sentence.** It counts exactly while a current document
states it. When the sentence goes, so does the fact, and no rule has to remember to close it. A fact
that a person approved does not depend on a document.

**What a fact has pushed out comes back when it falls.** A fact closes the one that it replaces, and
makes a proposal outdated that says something older. When nobody answers for the new one any more,
because its note is deleted or a person rejects it, the others count or wait again. Otherwise one
false note could switch off a true fact for good. A fact that a person rejected stays in the
database, so that the same statement does not come back as a new proposal.

**What nobody vouches for says so.** A passage from a folder that no owner has called their own
carries the word "unverified" in everything that an agent reads.

**What may disagree gets compared.** A new fact is paired with at most three facts that share a
thing with it and sound alike. When all documents are read, the model gets these pairs, up to 400 in
one request, and writes a short line for each that ends with "fine", "same", "replaced" or
"contradiction". What a person approved is never closed that way. The conflict goes to the inbox.

**Search.** Facts are searched like passages, by meaning and by words. From the ten best ones, and
from things that the question names, a walk of at most two steps goes through the graph. Each step
keeps 80% of the score. No step leads over a thing with more than 30 facts, because that connects
everything with everything.

**Days are UTC days.** A person in Jakarta who approves a fact at one in the morning means a day
that has not begun in UTC. So "today" counts as begun once it has begun anywhere on earth.

## Measured

| What | Result |
| --- | --- |
| Reading the two public projects of the benchmark | 878,499 tokens, 38 requests of 24,000 |
| Rehearsal with 30 facts written by hand, 22 questions | the right fact first for 21, second for 1 |
| The same, 12 questions without an answer | best scores 0.20 to 0.38, below the limit of 0.40 |
| Comparing facts that are at least 0.50 alike | finds 19 of 20 replacing pairs, compares 2 of 14 needlessly |
| The same at 0.60 | 15 of 20, and none needlessly |
| Recall over 5,000 facts, half of the time and 95% of it | up to 67 ms, up to 91 ms |
| The same over 20,000 facts, see [decision 5](0005-search.md#how-time-grows-with-size) | up to 157 ms, up to 186 ms |
| Names of 1,467 things, 2,506 pairs that mean the same | the rule merges 260 pairs, 256 of them rightly |
| Short names in 589 articles, 91 of them explained there | finds 73, and 356 of all 375 that it reads are right |

The 22 questions and the pairs of facts were written by the same person who wrote the facts, so
these numbers show that the parts work. How well a model reads real documents is a question for [the
benchmark](../benchmark-protocol.md). The first look at that is below.

**A free model on real documents, 26 December 2026.** `nvidia/nemotron-3.5-super-vl:free` read the
first 24,000 tokens of two public projects in one request each, without thinking first.

| | `cloud-platform` | `simpler-grants-gov` |
| --- | ---: | ---: |
| Facts written | 122 | 52 |
| Named as their place | the title of the document, always | a whole section, mostly |
| Kept when the lines had to be the right ones | 48 | not tried |
| Kept with the lookup | 120 | 51 |
| The quote says the whole fact | 111 | 47 |
| It says a part of it | 5 | 3 |
| It does not say it | 4 | 1 |

Claude judged the quotes and no person has checked that. All 171 are in
`benchmark/results/quotes-judged.json`. The rule was written while looking at the first project and
not changed for the second, apart from one simplification that made its quotes shorter. For three
of the five that do not say it, the right line is there and the program chose another one with
similar words, such as "application" for "applicants". In the other two the fact itself is wrong.

With twice as much text in one request, the model wrote 97 instead of 120 facts about the same
lines. So a request stays at 24,000 tokens.

Comparing failed at first. The model was to name only the pairs that are not fine. It thought about
all 400 of them, one after the other, until its 16,000 tokens were used up, and answered nothing.
Now it writes a line for each pair and does not think before. A real model has not tried that yet.

The names come from Wikidata and the articles from Wikipedia, see `benchmark/names/`. Nothing in
this part had been used to change the rule. A merge is hardly ever wrong, and nine of ten pairs stay
apart. Most of those have nothing in common in writing, like "AES" and "Rijndael". Of the short
names that it reads, 97% are right in English and 91% in Indonesian. Where Wikidata could not decide
that, Claude did and no person has checked it.

## Rejected

- **The model writes the quote.** It paraphrases without saying so, and copying costs output tokens,
  the most expensive kind.
- **Trusting the line numbers of the model.** That was the first version, and it was only tested
  with answers written by hand. With a real model it lost 74 of 122 facts, and the 48 it kept had a
  title as their quote.
- **An extraction model of its own for names, then a second step for relations.** GLiNER finds names
  well and runs without a key. It finds no relations, so the language model would still have to read
  everything.
- **Merging names that sound alike to the embedding model.** At a limit of 0.85 it finds more pairs
  than the rule and is wrong up to twice as often. "PostgreSQL" and "Postgres" are 0.90 alike. So
  are "Hypertext Transfer Protocol" and the same name with "Secure" behind it, with 0.89, and "Mac
  OS X 10.0" and "10.1" are even closer, with 0.92. What does look better is the rule together with
  a limit of 0.9 for names with the same numbers. That merges 314 pairs rightly instead of 256, and
  5 wrongly instead of 4. It needs a vector for every name, so it is the first thing to try if
  missed merges turn out to cost answers.
- **A graph database.** See [decision 1](0001-one-postgres.md). Two steps through a few thousand
  facts are one recursive query.

## Consequences

- One thing can have two entries. A question that uses one name then finds the facts under the other
  one only if their sentences fit.
- Reading is slow with a free model: the two projects take most of a day's requests. It can stop
  after any request and go on later.
- The numbers for the walk (ten facts, 0.8, two steps, 30) are guesses. The benchmark compares
  recall with and without the graph, and the default follows that result.
- An agent's proposal is no document. It cannot be found as a passage, only as a fact, and only
  after a person approved it.
- An approved fact can point at an old document that says something else. Recall then adds a line
  that starts with "now:" to the passage. It does not do so for rejected facts, because "this is
  wrong" without the right answer does not help an agent.
- A planned change can show up to 14 hours early.
- [The poisoning test](../benchmark-protocol.md) found two holes in the first version. Only recall
  asked whether a document still states a fact, while the history and the export still showed it.
  And a fact that had been replaced stayed closed after its successor was gone. One condition in
  `memory/visible.py` now decides for all of them.
