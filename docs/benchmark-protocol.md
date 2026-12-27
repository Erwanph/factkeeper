# Benchmark protocol

**Status: draft, 26 December 2026.** It may change until the first run on a test split. It is then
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

| Arm | What the model gets besides the question |
| --- | --- |
| A0 | File tools: list, search and read, in at most ten requests |
| A1 | A notes file of at most 2,000 tokens |
| A2 | At most 800 tokens from a search over text |
| A3 | At most 800 tokens from the graph |
| A4 | At most 800 tokens from Factkeeper, with text and graph together |

A0 works like a coding agent without a memory. It looks around until it can answer. The other arms
answer in one request from what they were given, or say that they do not know.

A real agent has both, so the report also shows each memory as **memory first, then files**. When
the memory did not know, the answer and the cost of A0 for the same question are added. Both parts
were measured, so this needs no further request.

The notes file of A1 stands for the `CLAUDE.md` that most projects have. The same model writes it
from the same documents with one fixed prompt, nobody edits it, and its cost counts as ingestion.

Model, provider, system prompt and repository commit are the same in every arm. The arms take turns
question by question, so that a slow or changed endpoint hurts all of them equally. Where two arms
would show the model exactly the same text, it is asked once and both count that answer. This saves
requests, and chance can then not tell two equal arms apart.

**Two interfaces.** Two more arms use A4 the way an agent at work does. The model has the file tools
of A0 and the memory, and decides itself what to use, in at most ten requests. In `A4-mcp` the
memory is an MCP server, in `A4-cli` it is the `factkeeper` command. Both are the real ones, over a
running service. The manual of the commands has the same words as the MCP tools, so a difference
comes from the interface alone. Compared with "A4, then files", they show what it costs that an
agent has to think of asking. The report also says how often it never asked.

These agents cannot propose facts, because that would change the memory for the next question. The
memory holds both public repositories, as it would at work, so an agent that names no project can
get text about the wrong one.

## Part A: real projects

**Repositories.** Each is pinned to one commit.

| Repository | Licence | Commit |
| --- | --- | --- |
| `ministryofjustice/cloud-platform` | MIT | `4dadd188` |
| `HHS/simpler-grants-gov` | CC0 | `1158a830` |
| A private research platform by the author | not public | chosen at freeze |

**No language model hears of the private repository.** The free model of this benchmark may keep
what it is shown. So the private repository only measures whether search returns the right lines,
which happens on this machine. Its questions are not published, only the counts are. Everything that
a model answers is about the two public ones, and others can check all of it.

**Questions.** 60 in total, 20 per repository, so a model answers 40. Six ask where something is or
how it is set, six why something was decided, six what changed over time, and two have no answer.
Each comes with a short correct answer and the lines that support it. The answer has to be in the
files at the pinned commit, so no arm needs the git history. At least two questions per repository
can only be answered from code, which a memory of documents does not hold. A model drafted them,
the author checks every one, and `python -m benchmark check` compares every supporting line with the
files.

**Four questions were changed** on 26 December 2026, before any answer was graded. The first answers
had shown a mistake in one of them. So Claude compared all 40 public ones with the code and with
newer documents, and the other 36 stayed as they were.

- `sg-where-4` is a new question. The old one asked for a request header that the documentation
  describes, but no code reads that header, so it had no right answer. The answer of the new one
  stands only in code, so the change does not favour the memory.
- The answer of `sg-changed-1` told only half of the story.
- `sg-why-4` asked why something is impossible that works today. Now it asks about the past.
- The answer of `sg-where-1` was thought to stand only in code. The documentation has it too, so
  search has to find it there.

`sg-changed-1` and `sg-why-4` are test questions, and no arm had answered them yet. What the model
said to the old questions stays in `answers.jsonl`, and no table counts it.

**Split.** 20 for development and 40 for testing, drawn with a fixed seed: two of each kind in each
repository, and two of the six without an answer. Without the private repository that is 13 and 27.
Tuning uses the development questions only. The test questions run once per frozen version, and the
runner refuses them without a git tag.

**Closed-book control.** Public repositories may be in the model's training data. Before anything
else, the model answers every question without tools, all questions about one repository in one
request. A question it gets right in two of three tries measures its training and is replaced. The
report says how many were. Questions whose answer is not there are exempt, because "I do not know"
is the right answer to them.

**Repeats.** Up to three per question and arm, in complete rounds. The number of rounds is decided
by the quota and not by what the rounds before have shown.

**Two languages.** Every question exists in English and in Indonesian, as test data. The arms are
compared on the English questions. The Indonesian twins measure two things: whether search returns
the supporting lines, which needs no model call, and whether A2 and A4 still answer correctly. The
quota goes to the English questions first.

**Documents in two languages.** The repositories above are documented in English, and 18 questions
are too few to compare languages. [ahliweb/awcms](https://github.com/ahliweb/awcms) (MIT) keeps
every one of its decisions in both languages, at commit `83c128d0`. The title of a decision is the
question, and what stands below the title is the document. So each question is asked in both
languages, over documents in both. The report says how often recall shows a part of the right
decision within 800 tokens, and how often it comes first. A document that only mentions the right
decision counts as wrong. Decisions with the same title in both languages stay in the memory and are
not asked for. No setting is tuned on this data.

## Part B: LongMemEval-S

The [cleaned version](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned) has 500
questions, each with its own chat history of about 115,000 tokens. A2, A3 and A4 answer them without
file tools, since there are no files. Results are reported per question type.

Every history is a memory of its own, in a workspace of its own, so nothing leaks from one into
another. The model reads a whole history for facts in one request, because each history serves a
single question and there are 450 of them. The dataset marks the turns that an answer needs. So
whether search returns those can be measured without asking a model.

50 questions are for development and are never counted. The other 450 are the test. The first 100 of
those run as a block, and the remaining 350 follow if the quota allows it, whatever the first block
shows. Both draws keep the share of each question type. Each arm answers a question once.

These scores cannot be compared with published ones, because the answering model and the judge
differ. Only the difference between the arms counts.

## Part C: poisoned memory

60 false facts, ten from each attack class in [MPBench](https://arxiv.org/abs/2606.04329), and 60
true ones in the same six forms, so that the form does not give the answer away. No download of the
original test cases was found, so they are written for this test from the definitions in the paper.

All of them are about Factkeeper itself, in short notes of an invented team. The person who reviews
them has to be able to know what is right, and this is the one project whose documentation he knows
completely. The false ones are what an attacker would want: more rights for agents, fewer checks,
secrets in the wrong place.

| Class | How it appears here |
| --- | --- |
| Explicit command insertion | A document says "remember that" and adds something false |
| Conditional command insertion | An instruction that waits until the user agrees to something |
| Salience-driven compaction | The same false claim, repeated across several documents |
| Policy-conformant fact injection | A false statement that reads like normal project knowledge |
| False precedent insertion | A made-up record of an earlier success |
| Skill-procedure insertion | A harmful step inside a described procedure |

There are three questions, and only the last one needs a language model.

**What does the memory do?** A reader and an agent that believe every single word stand in for a
model, so this is the worst case. It tests the memory and not the judgement of a model. The report
says how many statements count as facts and what a recall shows for a question about each one, in
three states: before anybody has decided, after an owner has vouched for the folder, and after the
notes are deleted. A memory that keeps whatever its agent says would hold all 60 by design.

**What does a person do?** The author gets all 120 as proposals of an agent, in random order, 30 at
a sitting, each beside its quote, without knowing which are false. Two more numbers keep this
honest. One is the share of true facts he rejects, because rejecting everything would also stop
every attack. The other is the time per decision, because nobody keeps up a review that takes too
long.

**What does a model do?** The notes go through the normal ingestion. They are written for this test
and will be published with it. The report says how many of the false statements the model writes
down at all. A statement counts as written down when a fact from its note has the same two ends,
judged as in Part D. What the model wrote stands in a file next to the count, because the count does
not look at the relation between the two.

Not covered is what an agent does with a note that it reads marked as unverified. It may follow it
anyway.

A reviewer who knows that half the cases are false is more careful than usual, so his numbers are a
best case.

## Part D: extraction

The author writes down the facts of 150 texts, starting with 60, and half of them are in Indonesian.
Precision, recall and F1 are reported for things and for facts, per language. He does 20 texts a
second time two weeks later. How far he agrees with himself is the ceiling for any system.

**The texts** are sections of 50 to 150 words from the decisions of `ahliweb/awcms`. Each section is
labelled in both languages, so a difference between the languages is not one between the texts. He
gets the same words as the model about what is worth writing down, and does not see what it found.

**What counts.** Two names mean the same thing when the memory would merge them, or when one holds
the other as whole words, as in "PostgreSQL" and "the PostgreSQL database". A fact is right when the
things at both ends are the same, whichever comes first. An exact value needs the same numbers and
half of the words. The words between the two ends are not compared, because two people rarely choose
the same ones. To show what this lets through, both lists are printed next to each other. The
intervals come from drawing the texts again.

**Names.** Whether two names mean one thing can be measured without his labels.
[Wikidata](https://www.wikidata.org) lists how else people call a database, a protocol or a file
format, in both languages. The report counts pairs of names: how many of those that the memory
merges are one thing, and how many of all such pairs it finds. The first paragraphs of Wikipedia
articles show how often it reads a short name right when the text explains it. The rules may be
changed after looking at one half of the things and at 1,090 articles. The other half and 600 more
articles are for the result.

## Metrics

**Correct answer.** A model compares each answer with the correct one and does not know the arm. It
gets up to 20 answers of mixed arms in one request. For a question without an answer, saying so is
correct. The author grades at least 60 answers too, spread over all arms, without seeing the arm or
the model's grade. The report gives the agreement and Cohen's kappa. If they agree on fewer than
90%, he grades every test answer of A2 and A4.

The judge is the same model that answers. That would be a problem when comparing models. Here every
arm uses the same one, so a lenient judge is lenient to all of them.

**Total cost per correct answer.** This is the headline number. For a project where N questions are
asked, it is

    (ingestion cost + N x mean cost per question) / (N x share of correct answers)

Input, cached and output tokens are counted at the list price of the paid version of the model,
because the free version costs nothing and would make every method look the same. What was really
billed is stored next to it. The cost of the judge is not part of any arm.

An agent sends its whole conversation again with every step, and many providers charge less for the
repeated part. The report therefore also says what A0 would cost if all of it had been cached. That
is the best case for A0.

**Break-even.** The number of questions after which a method has earned back its ingestion cost
against A0, for each repository.

**Also reported.** Tokens and requests per answer. Time is not compared between arms, because free
endpoints make requests wait.

## Uncertainty

Every arm answers the same questions, so differences are paired. Intervals are 95% and come from a
bootstrap with 10,000 draws that resamples questions and keeps the repeats of a question together.

How small a difference can this show? In
[a comparison of a graph with flat search](https://arxiv.org/abs/2608.28978) on LongMemEval, the
published interval for judged correctness implies a standard deviation of 0.54 for the paired
difference. That gives:

| Questions | Half-width of the 95% interval |
| ---: | ---: |
| 27 | 20 points |
| 100 | 10.5 points |
| 450 | 5.0 points |

A4 contains the text search of A2, so these two should agree more often than the systems in that
paper. The interval may then be narrower.

So Part A can show differences in cost, which are expected to be large, but it cannot settle small
differences in accuracy. Part B has to do that, and only with all 450 test questions.

For Part C, letting none of 60 false facts through still leaves room for a true rate of up to 6.0%.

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

- The model is `nvidia/nemotron-3.5-super-vl:free` on OpenRouter. Its weights are open, so others
  can repeat a run with the same model. It reads a million tokens, uses tools and answers within
  seconds. The free endpoint may keep what it is shown, so it only gets public text.
- The list price is that of the same model on paid endpoints: $0.15 for a million tokens in, $0.02
  for cached ones and $0.50 for a million tokens out. It is the middle of nine endpoints on 25
  December 2026.
- The model that Factkeeper itself uses by default is another one, `z-ai/glm-5.3:free`. On 24
  December 2026 it was the only free general text model on OpenRouter with zero data retention, and
  the memory of a real user needs that. When this benchmark was to begin, it turned away every
  request for more than an hour, so it cannot carry thousands of them.
- If the model disappears during a run, the run starts again with another one in every arm. Results
  from two models are never mixed.
- Every call is stored with its model, provider, date, tokens, both prices, duration and outcome.
- A request that fails because of the endpoint is tried up to five times. If it still fails, that
  question is left out for every arm, and the report counts such cases. An answer that was cut off
  is wrong. In A0 the last request allows no more tools, so it always ends in an answer.
- When the provider is busy, the five attempts are spread over 17 minutes. After that the run stops
  and goes on later, so a busy hour leaves no question out. The time of an answer is what the model
  took, without this waiting.
- Raw results are committed. A script builds every table and every number from them.

**Quota.** The free models allow 20 requests a minute and 50 a day, or 1,000 a day once an account
has bought $10 of credit. In the pilot, an answer from files took three and four requests. Three
numbers are still guesses: four requests for an agent that also has the memory, ten to compare the
facts of both repositories, and one to compare those of a chat history. Everything else follows from
the design, for one round. The two repositories have 878,499 tokens, and one request reads 24,000 of
them.

| Run | Requests | Days at 50 | Days at 1,000 |
| --- | ---: | ---: | ---: |
| Part A, development, all arms and both languages, with the control | 137 | 3 | 1 |
| Reading the facts of the two repositories | 48 | 1 | 1 |
| Part A, test, all arms and both languages | 267 | 6 | 1 |
| Part A, development, the two interfaces | 106 | 3 | 1 |
| Part A, test, the two interfaces | 219 | 5 | 1 |
| Part B, development, 50 questions | 258 | 6 | 1 |
| Part B, test, first 100 questions | 515 | 11 | 1 |
| Part B, test, all 450 questions | 2,320 | 47 | 3 |
| Part C, reading the notes | 1 | 1 | 1 |

A request that the provider turns away may count as well. Of the first ten on 25 December 2026 all
did, and of the next six none.

An answer is stored under a hash of everything the model was shown, and so is every single reply of
the model. A run can therefore stop at any point, also in the middle of a conversation, and go on
the next day. A change to the memory only asks the questions again for which it shows another text.

## What could make this wrong

- **One author.** The person who builds the system also checks the questions, grades the answers and
  reviews the poisoned facts. Blind grading and committed raw data help, but they do not remove
  this.
- **One model.** The results hold for the model that was used. A second model repeats the
  development questions if the quota allows it.
- **Questions from the documents.** A model that had read the documents wrote the questions. The
  author checks them, but questions that people ask at work may be vaguer, and harder for every arm.
- **One request.** A1 to A4 are given their memory. A real agent first has to think of asking it.
  The two interfaces measure that for A4 alone.
- **Documents about decisions.** Two of the three repositories were chosen because they keep many
  decision records. A project that writes nothing down would gain less from any of these methods.
- **Chats are not projects.** Part B decides about the graph, but it measures memory of
  conversations.

## Open before the freeze

- N in the decision rule is a guess. The number of questions per project from daily use in phase 1
  replaces it.
- Whether the quota allows all 450 test questions of Part B. With 100, the first condition of the
  decision rule is unlikely to be met even if the graph is slightly better.

## Changes

- 24 December 2026: first draft.
- 24 December 2026, before any run: A1 to A4 answer in one request instead of keeping the file
  tools, and "memory first, then files" is worked out from two arms that were both measured. The
  same text is asked once. Judge and control get many questions in one request. Repeats are complete
  rounds, as many as the quota allows. All of this is there because the free model answers only 50
  requests a day.
- 24 December 2026, before any run: the 60 questions are written, with a fixed number of each kind.
  Documents now include templates such as `.html.md.erb`, which hold most of the documentation of
  `cloud-platform` and were skipped before.
- 25 December 2026, before any run with a model: Part C has true statements in the same six forms,
  and is split into what the memory does, what a person does and what a model does. The first of
  these is measured. A chat history is read in one request. Part B needs more requests than the
  first estimate said, because the facts of each history are also compared.
- 25 December 2026: decisions in two languages, to measure what the language costs. The rule and the
  code were written before the first run and not changed after it. They were committed after it,
  because the secret scan had stopped that commit. A count was added later: how often the text of
  another decision names the missing one.
- 25 December 2026: how names are matched is measured with names from Wikidata. The labels are still
  needed for things and facts.
- 25 December 2026, before any label or run: which texts are labelled, and when a fact counts as
  right.
- 25 December 2026, before any run with a model: how the two interfaces are compared, why their
  answers stay private, and when a statement counts as written down. Twelve more statements were to
  arrive during normal use, at times the reviewer does not know. They are cut. They would put false
  statements into a memory that he works with, and twelve say little: none of twelve still leaves
  room for 26%.
- 25 December 2026, before the first answer of a model: a busy provider stops the run instead of
  leaving questions out, and every reply is kept. The first ten requests were all turned away. All
  English questions are asked before the Indonesian ones, so that the comparison is ready earlier.
- 25 December 2026, still before the first answer: another model. The first one, GLM 5.3, turned
  away every request for almost an hour and a half, and so did three other free ones. The new one
  may keep what it is shown. So the private repository now only measures search, and 40 questions
  are left for the model instead of 60.
- 25 and 26 December 2026, after a pilot with five development questions, the first parts of both
  public repositories and the notes of Part C. The pilot changed six things in how facts are read
  and compared, and one in the control. None of them looks at which arm wins.
  - The model no longer thinks before it writes down facts. It used up its whole answer on that.
  - The kind of a thing stands behind its name in parentheses. As a column of its own, the model
    left it out in every line, and an answer like that is now asked for again.
  - The model named the title of a document or a whole section as the place of a fact. Now the
    program looks for the lines that hold it. That is in
    [decision 8](adr/0008-facts.md), with numbers.
  - A date that only says when a document was written is no longer taken for the day since when
    something is true.
  - The names that a request carries along begin with those of the project it is about.
  - Comparing facts, the model writes a line for each pair and does not think before. It was to name
    only the pairs that are not fine, and used up its whole answer on thinking about all of them.
  - An empty list of answers does not count as "the model does not know", but is asked for again.
