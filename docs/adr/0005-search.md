# 5. One exact query adds meaning and words

Accepted, 24 December 2026. Replaces reciprocal rank fusion from the project brief. Made faster for
large memories on 25 December 2026, with the same results.

## Context

A question can match a passage by meaning ("Why is the policy engine strict?") or by an exact name
(`risk_veto`). Recall needs both. The usual way to join two result lists is reciprocal rank fusion.
It looks only at positions, so it cannot tell a passage that is almost the answer from one that is
merely the best of a bad list. Recall also has to know when to say nothing.

## Decision

One SQL query ranks all passages that the caller may see.

- `similarity` is the cosine similarity between the question and the passage.
- `words` is BM25, divided by the most a passage could reach for this question. It is 1 when a
  passage holds every rare word of the question.
- The order follows `similarity + 0.2 * words`.
- Below 0.40 a passage is not about the question. If none is above, the answer is "Nothing relevant
  found".
- A passage more than 0.15 behind the best one is left out, even when the budget has room.

There is no vector index. Every vector is read, so the result is exact.

**Only passages within reach go through their words.** That is the slow part of a search. Words add
at most 0.2. A passage that is further behind the twentieth best by meaning cannot get in front of
it, whatever it says, so it is left out. The result is the same, and a test compares the two. How
rare a word is still counts over all passages, and the index for words says that quickly.

**Postgres gets less to decide.** It had moved the vectors out of their rows, because they are
large, and then fetched each one separately. Migration 0006 keeps them in the rows. In the middle of
the query it expected far too few rows, and then sometimes compared each with each. Now the query
asks for a table of hashes. And it compiled a query that looked expensive before running it, which
costs more time than it saves. `db/engine.py` switches that off.

## Measured

`benchmark/search/run.py` compares four ways of ranking. The first two columns are 24 questions
about two public repositories (5,026 passages), once in English and once in Indonesian. The third is
100 Indonesian questions from MIRACL, which people wrote and judged (2,069 passages). Each cell is
the share of questions whose right passage comes first, then the mean reciprocal rank.

| Ranking | Documents, English | Documents, Indonesian | MIRACL, Indonesian |
| --- | --- | --- | --- |
| Words only | 0.67, 0.74 | 0.42, 0.52 | 0.33, 0.48 |
| Meaning only | 0.58, 0.69 | 0.46, 0.64 | 0.52, 0.66 |
| Reciprocal rank fusion | 0.63, 0.75 | 0.42, 0.58 | 0.45, 0.59 |
| **Added scores** | 0.67, 0.77 | 0.50, 0.66 | 0.54, 0.67 |

In English the two mergers are level: the gap is one question of 24. In Indonesian the documents are
in another language than the question, so words rarely match, and fusion lets a poor list of words
push the right passage down.

| | |
| --- | --- |
| Questions with an answer where recall says nothing | 0 of 148 |
| Questions without an answer where recall says nothing | 13 of 16 |
| The right passage is in the text at 800 tokens, English | 88%, with 643 tokens on average |
| The same, Indonesian | 83%, with 722 tokens on average |

### How time grows with size

`benchmark/size/run.py` fills four memories with chats from LongMemEval-S. They share their tables,
so there are 84,000 passages in all. The largest holds 49,000 of them, with 8.1 million tokens.
Fifty questions are asked in three rounds, and the middle one of the three times counts. A cell says
how long half of the recalls take at most, and then 95% of them. The first column of times is from
the version before.

| Passages in the memory | Before | Now |
| ---: | ---: | ---: |
| 5,000 | 74 ms, 124 ms | 50 ms, 93 ms |
| 10,000 | 134 ms, 237 ms | 66 ms, 126 ms |
| 20,000 | 242 ms, 397 ms | 102 ms, 203 ms |
| 49,000 | 683 ms, 1,150 ms | 270 ms, 534 ms |

What compiling costs, with ten of the questions and 20,000 passages or facts. The last line is what
Postgres does when it expects a query to be very expensive. Its guess for the search over facts lies
close to that limit, so with the same code one run was fast and the next one slow.

| Half of the recalls take at most | Over text | Over facts |
| --- | ---: | ---: |
| Not compiled, as it is now | 107 ms | 156 ms |
| Compiled | 159 ms | 256 ms |
| Compiled and optimized | 731 ms | 1,422 ms |

An index for the vectors (HNSW) would help only with the first step, finding the nearest passages.
The table says how many of the right twenty it finds, and how long that step takes.

| Passages in the memory | Reading all vectors | Index | Index that goes on until it has twenty |
| ---: | ---: | ---: | ---: |
| 5,000 | 6.1 ms | 3.3 in 1.7 ms | 15.4 in 4.9 ms |
| 49,000 | 34.2 ms | 16.9 in 1.3 ms | 16.9 in 1.3 ms |

## Rejected

- **Reciprocal rank fusion**, for the reasons above.
- **The ranking built into Postgres** (`ts_rank_cd`). It does not know how rare a word is, and in
  technical text "Gatekeeper" says more than "cluster".
- **A vector index (HNSW).** Reading all vectors is the fast part of a search, so there is little to
  win. And it loses passages, most of all for a small memory next to large ones: it looks for the
  nearest forty in all memories and then drops those that belong to others. The memories here hold
  the same kind of chats, which makes that worse than with subjects that differ.
- **A second model that ranks again.** It was measured later, with a rule written beforehand. It
  makes a recall seven times slower, and the gain cannot be told from chance. See
  [decision 12](0012-second-ranking.md), which also looks at the limit of 0.15 again.

## Consequences

- Every score can be explained. The Recall page shows both parts for each passage.
- The four numbers (0.2, 0.40, 0.15 and the length of a passage) were chosen on these same
  questions, so the table flatters them a little. The benchmark in phase 2 uses other questions.
- The 24 questions and the 16 without an answer were written by a model and not checked by a person.
- Time still grows with the number of passages. At 49,000 half of the recalls take up to 270 ms. The
  three projects of the benchmark have 1.1 million tokens together, about an eighth of that. A
  memory that grows far beyond it needs another look.
