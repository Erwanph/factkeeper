# 12. Does a second model put the passages in order?

Being measured, 26 December 2026. The rule below was written and committed before anything was
measured with a second model.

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
   exact sign test between those that got better and those that got worse has to give a p below 0.05.
2. No other set loses more than 2 of 100 questions. That includes the 191 decisions that exist in
   both languages.
3. On the author's laptop, half of the recalls over the two repositories take at most 500 ms, and
   95% of them at most one second. An agent waits for it, but its own answer takes seconds.
4. The service needs less than 1 GiB of memory with both models.

If it is only too slow or too large for the one processor of the public demo, the demo goes without
it and says so.

Two cheaper changes are measured next to it: the first order with twice the budget, and the first
order without the limit that leaves out passages far behind the best.
