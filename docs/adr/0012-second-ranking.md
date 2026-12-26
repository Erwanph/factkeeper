# 12. No second model puts the passages in order

Decided, 26 December 2026. The rule below was written and committed (`65d5c3d`) before anything was
measured with a second model. It has not been changed since.

## Context

Recall finds the right passages more often than it shows them. Everything that an answer needs is
among the best 50 passages for 15 of the 18 development questions in English, for 13 in Indonesian,
and for 43 of 47 chats of LongMemEval. The 800 tokens that an agent reads hold all of it for 10, 6
and 24. So finding is not the weak part. The order is.

The embedding model never sees a question and a passage together. A second model can read both at
once and say how well they fit. That is more exact and much slower, so it only reads the best
passages of the first search. Decision 5 turned it down because of the time, and said when to look
at it again: when the right passage is found but not first. That is the case now.

## The rule

**Candidates.** They run with ONNX Runtime on a processor, know many languages, may be used for
anything, and take less than 350 MB to download.

| Model | Licence | Download | Trained with Indonesian |
| --- | --- | ---: | --- |
| `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | Apache 2.0 | 136 MB | yes, machine translated |
| `hindsight-ai/hs-rerank-1` | MIT | 195 MB | no |
| `Horizon-Labs/multilingual-reranker-small` | Apache 2.0 | 303 MB | yes |

**Choosing** the model and its settings happens on questions that do not decide: the 24 about two
repositories in both languages, and the 100 Indonesian ones of MIRACL.

**Deciding** happens once, with that one model, on the development questions of the benchmark. It is
taken when all of this is true:

1. More questions get everything that the answer needs, in the same 800 tokens. The 18 questions and
   the 47 chats count together. A question in two languages counts once, by the sum of both. An
   exact sign test between those that got better and those that got worse has to give a p below
   0.05.
2. No other set loses more than 2 of 100 questions. That includes the 191 decisions that exist in
   both languages.
3. On the author's laptop, half of the recalls over the two repositories take at most 500 ms, and
   95% of them at most one second. An agent waits for it, but its own answer takes seconds.
4. The service needs less than 1 GiB of memory with both models.

If it is only too slow or too large for the one processor of the public demo, the demo goes without
it and says so.

Two cheaper changes are measured next to it: the first order with twice the budget, and the first
order without the limit that leaves out passages far behind the best.

## Measured

`benchmark/second/run.py` does all of this, and `results.json` next to it holds more than the tables
here.

**Choosing.** Each model orders the best 20 passages, and the score of the first search is added to
its own. A cell is the mean reciprocal rank. It would be 1 if the right passage always came first.

| Order by | Documents, English | Documents, Indonesian | MIRACL | One passage takes |
| --- | ---: | ---: | ---: | ---: |
| The search as it is | 0.77 | 0.66 | 0.67 | |
| [hs-rerank-1](https://huggingface.co/hindsight-ai/hs-rerank-1), MIT, 195 MB | 0.86 | 0.74 | 0.72 | 24 ms |
| [mMARCO MiniLM](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1), Apache 2.0, 136 MB | 0.85 | 0.80 | 0.72 | 27 ms |
| [Horizon small](https://huggingface.co/Horizon-Labs/multilingual-reranker-small), Apache 2.0, 303 MB | 0.86 | 0.77 | 0.72 | 76 ms |

mMARCO MiniLM went on to the decision. It is as good as Horizon small and reads almost three times
as fast. It gets the best twelve passages, because more of them take too long.

**Deciding.** For so many questions, the text holds everything that the answer needs:

| | English, of 18 | Indonesian, of 18 | Chats, of 47 | Tokens in the chats | Better, worse | p |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| The search as it is | 10 | 6 | 24 | 506 |  |  |
| **With the second model** | 10 | 9 | 26 | 531 | 8, 4 | 0.39 |
| Without it, the budget always filled | 10 | 6 | 29 | 748 | 5, 0 | 0.06 |
| Without it, twice the budget | 11 | 8 | 25 | 693 | 3, 0 | 0.25 |
| With it, the budget always filled | 10 | 9 | 30 | 741 | 10, 2 | 0.04 |
| A perfect order of the best 50 passages | 15 | 12 | 42 | 761 | 26, 0 | under 0.001 |

Half of the recalls take up to 685 ms with the second model, and up to 97 ms without it. The two
took turns, on a laptop with other programs running.

## Decision

**There is no second model.** It completes the text for 8 questions and breaks it for 4. Chance
alone gives such a difference in two of five cases, and the rule allows one in twenty. It is also
slower than the rule allows. The other two conditions were not looked at any more.

## What this says

- **If there is a gain, it is small.** With the second model the text holds 79 of the 128 pieces
  that the answers need, and without it 71. More than 65 questions would be needed to tell that from
  chance.
- **There is a lot to win.** A perfect order would complete 42 of the 47 chats in the same 800
  tokens, and not 24. This model does not get there.
- **Filling up the budget helps the chats more than the second model does.** Recall leaves out a
  passage that is far behind the best one, even when there is room. Without that limit it completes
  29 chats. An agent then reads half as many tokens again, and for the projects nothing changes. The
  limit stays until the answers of the language model show that the extra text helps.
- **One line of the table would have passed.** But most of that comes from the full budget. Next to
  the full budget alone, the second model makes 6 better and 3 worse. It is not what was chosen
  before the decision, and just as slow, so it does not count.

Two more ways only had a quick try, and no script of that is kept: the larger embedding model from
[decision 6](0006-embedding-model.md), and comparing the question with the best part of a passage
instead of the whole. Neither completed the text for more questions than it broke it for.

## Look at it again

When the graded answers show that wrong answers mostly come from a missing passage. Then the full
budget comes first, because it needs nothing new, and a larger model after that.
