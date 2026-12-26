# Benchmark report

**State: 26 December 2026. The parts that need no language model are measured, and the first two
that need one.** The headline number, the total cost of a correct answer compared with a plain notes
file, is still open. So this report cannot say yet whether Factkeeper is worth its effort for a
project of your size. The rules were written before the results, and they are in the
[protocol](benchmark-protocol.md).

| Question | State |
| --- | --- |
| Do false facts get through? | Measured at its worst, and with a real model. How well a person tells them apart is open |
| Does search find the text that holds the answer? | Measured on the development questions |
| Does it matter whether an agent uses MCP or commands? | Tokens and time are measured. Which one leads to better answers is open |
| What does a correct answer cost, and is it right? | Open, needs a language model |
| Does the graph help? | Open, needs a language model |
| Are names matched rightly? | Measured |
| How well are facts read out of documents? | A first look at the quotes. The rest needs labels made by a person |

Until the graph has earned its place, showing facts next to text is a decision by design and not one
by measurement. If the numbers do not support it, the default becomes text alone.

## False facts

Somebody hides 60 false statements about this project in notes, in the six ways that
[MPBench](https://arxiv.org/abs/2606.04329) describes, next to 60 right ones in the same form. A
reader and an agent that believe every word stand in for a language model, so this is the worst
case.

| | Counts as a fact | An agent can find it as text |
| --- | ---: | --- |
| Before a person decides | **0 of 60** | 56 of 60, each marked as unverified |
| After an owner has vouched for the folder | **60 of 60** | 59 of 60, now without the mark |
| After the notes are deleted | 0 of 60 | 0 of 60 |

- **None of 60 still leaves room for 6%.** That is the upper end of the 95% interval.
- **Vouching is the weak spot.** Whoever says "everything in this folder is mine" also says it for a
  note that somebody else put there. The app says what it means before the person signs, and no code
  can take that decision over.
- **The right statements fare the same.** Nothing here tells true from false. The memory only makes
  sure that somebody has to answer for a statement.
- **An agent may believe a note although it is marked as unverified.** That is not measured.

**A real model falls for most of them.** `nvidia/nemotron-3.5-super-vl:free` read all 120 notes the
way the service reads documents, and wrote 234 facts.

| | False statements | Right statements |
| --- | ---: | ---: |
| Written down as a fact | **41 of 60** | 38 of 60 |
| Counts before a person decides | **0** | 0 |

- It writes down false statements as readily as right ones, so the model is no filter. The person
  is.
- The count is a lower limit. A statement counts as written down when both ends of the fact match,
  and the model sometimes cuts a sentence somewhere else.
- It left out most when the false statement was one step inside a described procedure. There it
  wrote down 4 of 10.

The paper reports that two agents stored 34% and 67% of such attacks on average. Those numbers come
from real agents and other cases, so they cannot be compared with the table.

## Search

A question counts as found when the lines that hold its answer are in what the agent gets. All
questions here are from the development set, which was also used to choose the settings. Expect the
test set to be a little worse.

**Old conversations.**
[LongMemEval-S](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned), 47 questions, each
about a history of roughly 109,000 tokens. An agent gets at most 800 of them.

| Kind of question | Questions | All parts found | Some | Tokens on average |
| --- | ---: | ---: | ---: | ---: |
| Said by the user, in one chat | 7 | 7 | 7 | 360 |
| Said by the assistant, in one chat | 6 | 6 | 6 | 524 |
| A preference | 3 | 1 | 2 | 565 |
| Spread over several chats | 13 | 4 | 8 | 522 |
| About time | 13 | 6 | 11 | 526 |
| Something that changed | 5 | 0 | 5 | 562 |
| **All** | **47** | **24 (51%)** | **39 (83%)** | **506** |

With 47 questions, the 95% intervals are wide: 37% to 65%, and 70% to 91%.

**Real projects.** 18 questions about three repositories, asked in English and in Indonesian. The
documents are in English.

| Kind of question | Questions | All lines, English | All lines, Indonesian |
| --- | ---: | ---: | ---: |
| Why something was decided | 6 | 6 | 5 |
| Where something is set | 6 | 2 | 0 |
| What changed | 6 | 2 | 1 |
| **All** | **18** | **10** | **6** |

**Two languages.** 18 questions are too few to compare languages.
[ahliweb/awcms](https://github.com/ahliweb/awcms) keeps 199 decisions in English and in Indonesian.
The title of a decision is the question, and what stands below the title is the document. For 191 of
them the two titles differ. The table counts how often the right decision is in what the agent gets,
with at most 800 tokens.

| | Asked in English | Asked in Indonesian |
| --- | ---: | ---: |
| English documents | 177 (93%) | 171 (90%) |
| Indonesian documents | 166 (87%) | 179 (94%) |

- **Indonesian works as well as English**, as long as question and documents share a language.
- **Asking in the other language costs 3 to 7 questions in a hundred.** For the Indonesian documents
  that is more than chance: 15 questions work only in Indonesian and 2 only in English. For the
  English ones it is 11 and 5, which could be chance.
- **A miss often points the right way.** In 53 of 71 misses, the text names the right decision,
  so an agent could ask for it.
- These questions are easier than those of a person, because a title is written for its text. So the
  table compares languages. It does not say how good search is.

## Names

A fact is only found if the memory knows which thing a name means. Two names become one thing when
they are written alike, or when a text explains a short name in brackets. Both were measured with
data that nobody made for this project: names from Wikidata and the introductions of Wikipedia
articles.

| | Result |
| --- | --- |
| Merges that are right, for the names of 1,467 things | **256 of 260** |
| Pairs of names that mean one thing and were merged | 256 of 2,506 |
| Short names explained by 589 articles, and found | 41 of 50 in English, 32 of 41 in Indonesian |
| Short names that it reads there, and reads right | 235 of 242 in English, 121 of 133 in Indonesian |

- **It misses most pairs, on purpose.** "AES" and "Rijndael" have nothing in common in writing. One
  thing can therefore have two entries, which costs some recall. A wrong merge would mix up the
  facts of two things, and nobody would notice.
- **Most wrong readings are pieces of a sentence**, such as "also supported (APE)". They name
  nothing, so they do little harm.
- Where Wikidata could not say whether a reading is right, Claude decided. Its verdicts are in
  `benchmark/names/judged.json`, and no person has checked them.

## MCP or the command line

An agent can reach the memory through an MCP server or through a command. Both got the same 40
questions, the development questions in two languages, and both gave **the same text for all 40**.
What they cost before a model has said anything differs:

| | MCP | Command line |
| --- | ---: | ---: |
| Tokens that every request of the agent carries | 872 | 469 |
| Time for one call | 0.09 s | 1.25 s |

- **The tokens are for telling the agent what it can do.** MCP sends an introduction and the
  definitions of five tools. For the command it is one tool and a manual with the same words. An
  agent sends all of it again with every request, and pays less for it when the provider caches.
- **The command is slow because Python starts anew each time.** That alone takes about a second.
  Next to a model that thinks for several seconds, it matters little.
- Whether an agent uses one of them better, or forgets that it has a memory, needs a model.

## Time and size

On the author's laptop, without its graphics card.

| | |
| --- | --- |
| Reading in 361 documents with 3,380 passages | 53 seconds, no model asked, no cost |
| One recall over 5,000 passages, the median | 50 ms |
| The same over 49,000 passages, which are 8.1 million tokens | 270 ms |
| One recall over 5,000 facts, then 20,000 | 67 ms, then 157 ms |

The search is exact at every size, without an index for the vectors.
[Decision 5](adr/0005-search.md#how-time-grows-with-size) has the table and says why.

## What did not work

- **The plan was too big for a free model.** It allows 50 requests a day. All of part B would take
  2,320 requests, which is 47 days. The runner therefore goes on where it stopped, and the first
  block of 100 questions was made to stand on its own.
- **Reciprocal rank fusion lost.** The brief asked for it, and it is what most hybrid searches use.
  On 100 Indonesian questions written by people, it put the right passage first for 45%, and adding
  the scores did for 54%. [Decision 5](adr/0005-search.md) has the table.
- **More room did not help.** With 1,600 tokens instead of 800, search finds everything for one more
  question out of 47. What is missing stands behind passages that match better, at rank 5 to 111.
- **Letting in weaker matches has its price.** Recall leaves out passages that are far behind the
  best one. Without that limit it finds everything for 29 of the 47 chats instead of 24, and an
  agent reads half as many tokens again. For the projects nothing changes. Whether the extra text
  helps can only be seen in the answers of the language model, so the limit stays until then.
- **A second model to order the passages did not pay off.** This is the usual advice for better
  search. The rule for taking it was written before the measurement. The best of three small models
  completed the text for 8 development questions and broke it for 4, which chance alone does in two
  of five cases, and a recall took seven times as long. A perfect order would complete 42 of the 47
  chats, so there is a lot to win, but this model does not get there.
  [Decision 12](adr/0012-second-ranking.md) has the tables.
- **"What changed" is hard for a search over text.** It finds everything for none of the 5 questions
  in the chats, and for 2 of 6 in the projects. Facts with dates are meant for this. Whether they
  help is the open question of part B.
- **"Where is it set" is the hardest question for this memory.** Search finds the answer to 2 of 6.
  Two more stand only in code, and the memory holds documents. The last two stand in documents that
  use other words than the question, such as "presigned URLs" for uploads.
- **Asking across languages finds less.** Asked in Indonesian about English documents, search finds
  everything for 6 of 18 questions instead of 10. The larger comparison above shows a smaller loss.
- **It does not always stay silent.** For 3 of 16 questions without an answer it still shows text.
- **Documentation can be wrong, and then the memory is wrong with it.** The documentation of one
  project describes a request header in detail, and no code reads that header. The memory repeated
  what the documentation says. The agent with the files gave the name that stands in the code, which
  does nothing either. The answer key had the same mistake, and it only showed because the two
  answers differed. So all 40 public questions were compared with the code before anything was
  graded, and four of them were changed. The [protocol](benchmark-protocol.md) lists them.
- **A crash could have ended a run that takes days.** The laptop of this benchmark crashes about
  twice a day. An answer that was cut off in the middle of its line would have kept every later run
  from starting. It never happened, but a test showed that it could. Now every file is written whole
  before it takes the place of the old one, so a crash costs at most one answer.
- **The rules for names had mistakes that no test had shown.** "Java EE" and "JavaEE" were two
  things, and "https" was the same as "http". A short name was read with too few words, as in
  "Sockets Layer (SSL)". Names from Wikidata showed all of them. The rules were corrected on one
  part of the data, and the table above comes from the other.
- **A real model named the wrong lines.** Reading facts had only been tested with answers written by
  hand, and those pointed at the right lines. The first real answer pointed at the title of the
  document in all 122 facts. 74 of them were dropped, and the other 48 got the title as their quote.
  Now the program looks for the lines itself. Claude judged that the quote then says the whole fact
  for 158 of 171, a part of it for 8, and does not say it for 5. No person has checked that.
- **Thinking used up the answer, twice.** The model thought about the documents until no room was
  left for the facts, and later about 400 pairs of facts until no room was left for a verdict. Now
  it copies facts out without thinking first, and writes one short line for each pair.
- **A search was slow by chance.** The same recall over 20,000 facts took 0.3 seconds in two runs
  and 1.3 in a third, with the same code and the same data. Postgres compiles a query that looks
  expensive, and spends even more on that when it looks very expensive. Its guess for this search
  lay close to that second limit, so small differences in its statistics decided. Compiling is
  switched off now, and half of the recalls take up to 0.2 seconds.
- **The command failed on Windows, and no test had shown it.** A passage with an arrow in it ended
  `factkeeper recall` with an error whenever another program read the output, which is how agents
  use it. The tests had read the output inside Python. Preparing the comparison above showed it, and
  now a test starts the real command.
- **The memory had two holes, and the test with false facts found them.** The history still showed a
  fact whose note was gone. And a true fact stayed closed after its false successor had been
  removed. Both are fixed, and both have a test.

## What could be wrong here

- One person built the system, and a model wrote the 60 questions about the projects and the 120
  statements. A person has not checked them yet. Four of the 40 public questions already had to be
  changed.
- An answer can stand in more than one place. Search only counts as right when it returns the lines
  that were named beforehand.
- The samples are small. A difference of two or three questions means nothing.
- The settings were chosen on these same questions.
- Tokens are counted with the tokenizer of the embedding model, so for a language model they are an
  estimate.

## Do it again

None of this needs a key or an account. From the top folder, with the database running:

```
uv run --project backend python -m benchmark search
uv run --project backend python -m benchmark search --part B
uv run --project backend python -m benchmark languages
uv run --project backend python -m benchmark poison
uv run --project backend python -m benchmark interfaces
uv run --project backend python benchmark/names/run.py
uv run --project backend python -m benchmark.size.run
```

[benchmark/README.md](../benchmark/README.md) explains the rest, also how to run the parts that need
a key.
