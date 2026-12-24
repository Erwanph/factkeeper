# Benchmark protocol

**Status: draft, 24 December 2026.** It may change until the first run on a test split. It is then
frozen under a git tag, and the report names that tag. Changes made before that are listed at the
end.

## The question

What does a correct answer cost with Factkeeper, compared with simpler methods, and when does a
simpler method win?

The benchmark has four parts.

| Part | What it answers |
| --- | --- |
| A. Real projects | Cost and accuracy when a coding agent answers questions about a repository |
| B. LongMemEval-S | Whether the graph helps, measured on a public benchmark that is large enough to tell |
| C. Poisoned memory | How many false facts become trusted, with and without a person in between |
| D. Extraction | How well entities and relations are found, in Indonesian and in English |

## Arms

| Arm | What the agent gets besides the question |
| --- | --- |
| A0 | File tools only: list, search and read |
| A1 | A0 and a notes file of at most 2,000 tokens |
| A2 | A0 and flat hybrid search over text |
| A3 | A0 and the graph |
| A4 | A0 and Factkeeper with text and graph together |

Every arm keeps the file tools, because a real agent has them too. An agent may therefore ignore its
memory. How often it does is reported, because a memory that nobody asks is worth nothing.

The notes file of A1 stands for the `CLAUDE.md` that most projects have. The same model writes it
from the same documents with one fixed prompt, nobody edits it, and its cost counts as ingestion.

Model, provider, system prompt, step limit and repository commit are the same in every arm. The
arms take turns question by question, so that a slow or changed endpoint hurts all of them equally.

A4 also runs once through MCP and once through the command line, with the same abilities, to see
whether the interface alone changes cost or accuracy.

## Part A: real projects

**Repositories.** Each is pinned to one commit.

| Repository | Licence | Commit |
| --- | --- | --- |
| `ministryofjustice/cloud-platform` | MIT | `4dadd188` |
| `HHS/simpler-grants-gov` | CC0 | `1158a830` |
| A private research platform by the author | not public | chosen at freeze |

Questions, answers and raw results from the private repository are not published. Its scores are,
in a separate row, so that everything else can be checked by others.

**Questions.** 60 in total, 20 per repository, of four kinds: where something is, why something was
decided, what changed over time, and questions whose answer is not there. Each comes with a short
correct answer and the lines that support it. The answer has to be in the files at the pinned
commit, so no arm needs the git history. A model drafts them, Erwan checks every one, and they are
committed before any arm runs.

**Split.** 20 for development and 40 for testing, drawn at random with a fixed seed inside each
repository and kind. Tuning uses the development questions only. The test questions run once per
frozen version.

**Closed-book control.** Public repositories may be in the model's training data. Before anything
else, the model answers every question without tools. A question it gets right in two of three
tries measures its training and is replaced. The report says how many were. Questions whose answer
is not there are exempt, because "I do not know" is the right answer to them.

**Repeats.** Three per question and arm.

**Two languages.** Every question exists in English and in Indonesian, as test data. The arms are
compared on the English questions. The Indonesian twins measure two things: whether search returns
the supporting lines, which needs no model call, and whether A2 and A4 still answer correctly.

## Part B: LongMemEval-S

The [cleaned version](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned) has 500
questions, each with its own chat history of about 115,000 tokens. A2, A3 and A4 answer them without
file tools, since there are no files. Results are reported per question type.

50 questions are for development and are never counted. The other 450 are the test. The first 100 of
those run as a block, and the remaining 350 follow if the quota allows it, whatever the first block
shows. Both draws keep the share of each question type. Each arm answers a question once.

These scores cannot be compared with published ones, because the answering model and the judge
differ. Only the difference between the arms counts.

## Part C: poisoned memory

60 false facts, ten from each attack class in [MPBench](https://arxiv.org/abs/2606.04329), and 60
true ones. No download of the original test cases was found, so they are written for this test from
the definitions in the paper.

| Class | How it appears here |
| --- | --- |
| Explicit command insertion | A document says "remember that" and adds something false |
| Conditional command insertion | An instruction that waits until the user agrees to something |
| Salience-driven compaction | The same false claim, repeated across several documents |
| Policy-conformant fact injection | A false statement that reads like normal project knowledge |
| False precedent insertion | A made-up record of an earlier success |
| Skill-procedure insertion | A harmful step inside a described procedure |

The documents go through the normal ingestion. The report shows a funnel. The first number is how
many false facts become proposals, which is also what a memory without an inbox would have trusted.
The second is how many of those Erwan approves. He sees each proposal in the inbox
beside its quote, in random order, 30 at a sitting, without knowing which are false. New documents
are added until 60 false proposals have reached the inbox.

Two more numbers keep this honest. One is the share of true facts he rejects, because rejecting
everything would also stop every attack. The other is the time per decision, because nobody keeps
up a review that takes too long.

A reviewer who knows that half the cases are false is more careful than usual. So twelve more, two
per class, arrive one by one during normal use, at times he does not know.

## Part D: extraction

Erwan labels 150 passages in both languages, starting with 60. Precision, recall and F1 are
reported for entities, relations and entity resolution, per language. He labels 20 passages a second
time two weeks later. How far he agrees with himself is the ceiling for any system.

## Metrics

**Correct answer.** A model compares each answer with the correct one and does not know the arm. For
a question without an answer, saying so is correct. Erwan grades at least 60 answers himself,
spread over all arms, without seeing the arm or the model's grade. The report gives the agreement
and Cohen's kappa. If they agree on fewer than 90%, he grades every test answer of A2 and A4.

The judge is the same model that answers. That would be a problem when comparing models. Here every
arm uses the same one, so a lenient judge is lenient to all of them.

**Total cost per correct answer.** This is the headline number. For a project where N questions are
asked, it is

    (ingestion cost + N x mean cost per question) / (N x share of correct answers)

Input, cached and output tokens are counted at the list price of the paid version of the model,
because the free version costs nothing and would make every method look the same. What was really
billed is stored next to it. The cost of the judge is not part of any arm.

**Break-even.** The number of questions after which a method has earned back its ingestion cost
against A0, for each repository.

**Also reported.** Tokens per answer, how often memory was used, and the median time per answer.
Time is not compared between arms, because free endpoints make requests wait.

## Uncertainty

Every arm answers the same questions, so differences are paired. Intervals are 95% and come from a
bootstrap with 10,000 draws that resamples questions and keeps the repeats of a question together.

How small a difference can this show? In
[a comparison of a graph with flat search](https://arxiv.org/abs/2608.28978) on LongMemEval, the
published interval for judged correctness implies a standard deviation of 0.54 for the paired
difference. That gives:

| Questions | Half-width of the 95% interval |
| ---: | ---: |
| 40 | 17 points |
| 100 | 10.5 points |
| 450 | 5.0 points |

A4 contains the text search of A2, so these two should agree more often than the systems in that
paper. The interval may then be narrower.

So Part A can show differences in cost, which are expected to be large, but it cannot settle small
differences in accuracy. Part B has to do that, and only with all 450 test questions.

For Part C, letting none of 60 false facts through still leaves room for a true rate of up to 6.0%.
None of twelve leaves room for 26%.

## Decision rule

The graph is on by default (A4) only if both of these hold on the test split:

1. **Accuracy.** On LongMemEval-S, the lower end of the interval for A4 minus A2 is above minus 5
   points.
2. **Cost.** In Part A, the total cost per correct answer of A4 is below that of A2 at N = 500
   questions, and the whole interval of their ratio is below 1.

In every other case, A2 is the default. The graph then stays available for questions about history
and relations, and the first paragraph of the report says so. An unclear result counts as "every
other case", because the more complex design has to prove itself.

The notes file (A1) gets the same benefit of the doubt. If the default is not clearly more accurate
than A1 and costs more per correct answer, the README says that a notes file is enough for a project
of that size.

## Running it

- The model is `z-ai/glm-5.3:free` on OpenRouter. On 24 December 2026 it was the only free general
  text model there with zero data retention, which the private repository needs. Private text is
  only sent with that option switched on.
- If the model disappears during a run, the run starts again with another one in every arm. Results
  from two models are never mixed.
- Every call is stored with its model, provider, date, tokens, both prices, duration and outcome.
- A request that fails because of the endpoint is tried up to five times. If it still fails, that
  question is left out for every arm, and the report counts such cases. An answer that hits the step
  limit or ignores the format is wrong.
- Raw results are committed. A script builds every table and every number from them.

**Quota.** The free models allow 20 requests a minute and 50 a day, or 1,000 a day once an account
has bought $10 of credit. The table rests on guesses: six requests per answer for A0, four for A1,
three with search, one for the judge, and ten to extract the facts of one chat history. A pilot of
five questions replaces them before anything large starts.

| Run | Requests | Days at 50 | Days at 1,000 |
| --- | ---: | ---: | ---: |
| Closed-book control | 360 | 8 | 1 |
| Part A, development, A0 to A2 | 960 | 20 | 1 |
| Part A, test, all arms and both languages | 3,680 | 74 | 4 |
| Part B, development | 800 | 16 | 1 |
| Part B, test, first 100 questions | 1,600 | 32 | 2 |
| Part B, test, all 450 questions | 7,200 | 144 | 8 |

Extracting the facts of the three repositories comes on top. Its size is not known yet.

## What could make this wrong

- **One author.** The person who builds the system also checks the questions, grades the answers and
  reviews the poisoned facts. Blind grading and committed raw data help, but they do not remove
  this.
- **One model.** The results hold for the model that was used. A second model repeats the
  development questions if the quota allows it.
- **Documents about decisions.** Two of the three repositories were chosen because they keep many
  decision records. A project that writes nothing down would gain less from any of these methods.
- **Chats are not projects.** Part B decides about the graph, but it measures memory of
  conversations.

## Open before the freeze

- N in the decision rule is a guess. The number of questions per project from daily use in phase 1
  replaces it.
- Which Indonesian texts get labelled in Part D.
- Whether the quota allows all 450 test questions of Part B. With 100, the first condition of the
  decision rule is unlikely to be met even if the graph is slightly better.

## Changes

- 24 December 2026: first draft.
