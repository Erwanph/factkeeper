# 5. One exact query adds meaning and words

Accepted, 24 December 2026. Replaces reciprocal rank fusion from the project brief.

## Context

A question can match a passage by meaning ("Why is the policy engine strict?") or by an exact name
(`risk_veto`). Recall needs both. The usual way to join two result lists is reciprocal rank fusion.
It looks only at positions, so it cannot tell a passage that is almost the answer from one that is
merely the best of a bad list. Recall also has to know when to say nothing.

## Decision

One SQL query scores every passage the caller may see.

- `similarity` is the cosine similarity between the question and the passage.
- `words` is BM25, divided by the most a passage could reach for this question. It is 1 when a
  passage holds every rare word of the question.
- The order follows `similarity + 0.2 * words`.
- Below 0.40 a passage is not about the question. If none is above, the answer is "Nothing relevant
  found".
- A passage more than 0.15 behind the best one is left out, even when the budget has room.

There is no vector index. The scan is exact, and it is fast enough at this size.

## Measured

`benchmark/search/run.py` compares four ways of ranking. The first two columns are 24 questions
about two public repositories (3,946 passages), once in English and once in Indonesian. The third is
100 Indonesian questions from MIRACL, which people wrote and judged (2,069 passages). Each cell is
the share of questions whose right passage comes first, then the mean reciprocal rank.

| Ranking | Documents, English | Documents, Indonesian | MIRACL, Indonesian |
| --- | --- | --- | --- |
| Words only | 0.71, 0.78 | 0.42, 0.53 | 0.33, 0.48 |
| Meaning only | 0.58, 0.73 | 0.54, 0.69 | 0.52, 0.66 |
| Reciprocal rank fusion | 0.75, 0.83 | 0.42, 0.59 | 0.45, 0.59 |
| **Added scores** | 0.71, 0.81 | 0.58, 0.71 | 0.54, 0.67 |

In English the two mergers are level: the gap is one question of 24. In Indonesian the documents are
in another language than the question, so words rarely match, and fusion lets a poor list of words
push the right passage down.

| | |
| --- | --- |
| Questions with an answer where recall says nothing | 0 of 148 |
| Questions without an answer where recall says nothing | 13 of 16 |
| The right passage is in the text at 800 tokens, English | 92%, with 654 tokens on average |
| The same, Indonesian | 83%, with 676 tokens on average |
| Time for a whole recall at 800 tokens, over 3,946 passages | 61 to 86 ms |

## Rejected

- **Reciprocal rank fusion**, for the reasons above.
- **The ranking built into Postgres** (`ts_rank_cd`). It does not know how rare a word is, and in
  technical text "Gatekeeper" says more than "cluster".
- **A vector index (HNSW).** It makes results approximate and hides rows when a filter is added.
  Scanning all 3,946 vectors takes 17 ms.
- **A second model that ranks again.** It costs more time than everything else together. Try it if
  daily use shows that the right passage is found but not first.

## Consequences

- Every score can be explained. The Recall page shows both parts for each passage.
- The four numbers (0.2, 0.40, 0.15 and the length of a passage) were chosen on these same
  questions, so the table flatters them a little. The benchmark in phase 2 uses other questions.
- The 24 questions and the 16 without an answer were written by a model and not checked by a person.
- Time grows with the number of passages. At about 20,000, which is an estimate from the line above,
  a recall takes 300 ms, and this decision needs another look.
