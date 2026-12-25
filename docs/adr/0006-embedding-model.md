# 6. A small multilingual model on the CPU

Accepted, 24 December 2026.

## Context

Every passage and every question becomes a vector. Documents are mostly English and questions may be
Indonesian. Text should not leave the machine for this, and a recall should cost nothing.

## Decision

`hotchpotch/bekko-embedding-v1-a8m` (MIT licence, 384 numbers per vector) runs inside the service
through ONNX Runtime. The files are fetched once from a fixed revision and checked against their
SHA-256. In the Docker image they have their own layer, so changing code does not fetch them again.

## Measured

`benchmark/embedding/run.py` on the author's laptop. "First" is the share of questions whose right
passage comes first, "five" the share where it is among the first five, by meaning alone.

| Model | Download | Per passage | Documents, English | Documents, Indonesian | MIRACL |
| --- | ---: | ---: | --- | --- | --- |
| **bekko a8m** | 164 MB | 15 ms | first 0.75, five 0.96 | first 0.71, five 0.92 | first 0.53, five 0.82 |
| multilingual e5 small, 8 bit | 135 MB | 23 ms | first 0.71, five 0.92 | first 0.75, five 0.96 | first 0.57, five 0.87 |
| bekko a25m | 234 MB | 44 ms | first 0.79, five 0.88 | first 0.79, five 0.96 | first 0.55, five 0.87 |
| granite 97m, 8 bit | 124 MB | 37 ms | first 0.67, five 0.96 | first 0.67, five 0.83 | first 0.55, five 0.83 |

With 24 and 60 questions, differences of this size are mostly chance. So the fastest one wins.

The chosen model finds Indonesian documents as well as English ones. A larger comparison came later,
with 191 decisions that exist in both languages, and with text and meaning together. The right one
was shown for 179 when question and documents were Indonesian, and for 177 when both were English.
Across languages it was 166 and 171. The [report](../benchmark-report.md) has the table.

Eight passages at a time, each on one thread, take 6.9 ms per passage. One at a time on eight
threads takes 11.1 ms. Batches were slower still, because short texts are padded to the longest.

## Rejected

- **An embedding API.** It costs money per question, sends private text away and fails when the
  network does.
- **PyTorch.** It is a far larger install for the same vectors. ONNX Runtime takes 78 MB.

## Consequences

- **ONNX Runtime reports to Microsoft how it is used, unless somebody switches that off.** Texts are
  not part of it, according to its privacy notes, but nobody who runs a memory at home expects it.
  The service switches it off before the library starts, and a test watches over that. In a
  container without a network, the library alone called two times in 20 seconds, and the service
  never did.
- The service takes about 530 MiB of memory at rest, so the smallest cloud machine is too small. For
  the use under load see [decision 11](0011-public-demo.md).
- Another model means other vectors. All passages have to be embedded again, which takes about a
  minute and a half for the two repositories.
- Token counts in budgets come from this model's tokenizer. For a language model they are an
  estimate.
