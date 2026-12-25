"""Compare small multilingual embedding models on this project's kind of text.

    cd backend
    uv run --with pyarrow python ../benchmark/embedding/run.py <models> <miracl>

Both arguments are folders, one with the four models and one with the MIRACL files.

Speed: 48 passages, one at a time, on eight threads. Batches turned out to be slower on a CPU.

Technical documents: 24 questions about two public repositories, asked in English and again in
Indonesian. The model has to find the one passage that answers each among 1,000.

MIRACL: 60 Indonesian questions that people wrote for that benchmark, each with 12 passages that
people judged.

Results go to results.json. The questions were written by Claude and not checked by a person.
"""

import json
import os
import random
import sys
import time
from pathlib import Path

os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # has to be set before the import

import numpy as np
import onnxruntime as ort
import pyarrow.parquet as pq
from tokenizers import Tokenizer

from factkeeper.client import folder
from factkeeper.text.passages import split

HERE = Path(__file__).parent
REPOS = HERE.parents[1] / ".cache" / "repos"
MODELS = {
    # folder: (weights, how token vectors become one, prefix for a question, prefix for a passage)
    "bekko-embedding-v1-a8m": ("onnx/model.onnx", "mean", "", ""),
    "multilingual-e5-small": ("onnx/model_qint8_avx512_vnni.onnx", "mean", "query: ", "passage: "),
    "bekko-embedding-v1-a25m": ("onnx/model.onnx", "mean", "", ""),
    "granite-embedding-97m-multilingual-r2": ("onnx/model_quint8_avx2.onnx", "first", "", ""),
}


class Model:
    def __init__(self, path: Path, weights: str, pooling: str) -> None:
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(512)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 8
        self.session = ort.InferenceSession(str(path / weights), options, ["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.pooling = pooling

    def encode(self, texts: list[str]) -> np.ndarray:
        rows = []
        for text in texts:
            ids = np.array([self.tokenizer.encode(text).ids], np.int64)
            feed = {
                "input_ids": ids,
                "attention_mask": np.ones_like(ids),
                "token_type_ids": np.zeros_like(ids),
            }
            out = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0][0]
            if out.ndim == 2:
                out = out[0] if self.pooling == "first" else out.mean(0)
            rows.append(out / np.linalg.norm(out))
        return np.array(rows, np.float32)


def score(ranks: list[int]) -> dict[str, float]:
    n = len(ranks)
    return {
        "hit@1": round(sum(r == 1 for r in ranks) / n, 3),
        "hit@5": round(sum(r <= 5 for r in ranks) / n, 3),
        "mrr@10": round(sum(1 / r for r in ranks if r <= 10) / n, 3),
    }


def documents(size: int) -> tuple[list[str], list[dict[str, str]], list[set[int]]]:
    questions = json.loads((HERE / "questions.json").read_text("utf-8"))
    texts, where = [], []
    for repo in ("cloud-platform", "simpler-grants-gov"):
        for file in folder.read(REPOS / repo).files:
            for p in split(file.body):
                body = file.body[p.start : p.end]
                texts.append(f"{file.path}\n{p.heading or ''}\n{body}")
                where.append((repo, file.path, body))
    gold = [
        {
            i
            for i, (repo, path, body) in enumerate(where)
            if (repo, path) == (q["repo"], q["path"]) and q["passage"] in body
        }
        for q in questions
    ]
    missing = [q["passage"] for q, found in zip(questions, gold, strict=True) if not found]
    if missing:
        raise SystemExit(f"These passages are not in the documents: {missing}")
    # Every right passage, filled up with wrong ones, the same for each model.
    needed = set().union(*gold)
    others = [i for i in range(len(texts)) if i not in needed]
    kept = sorted(needed | set(random.Random(1).sample(others, size - len(needed))))
    place = {old: new for new, old in enumerate(kept)}
    return [texts[i] for i in kept], questions, [{place[i] for i in found} for found in gold]


def miracl(path: Path, questions: int, passages: int) -> list[tuple[str, list[str], set[int]]]:
    def rows(name: str) -> list[dict[str, str]]:
        return list(pq.read_table(path / f"{name}.parquet").to_pylist())

    text = {r["_id"]: r["text"] for r in rows("id-corpus")}
    judged: dict[str, list[tuple[str, int]]] = {}
    for r in rows("id-qrels"):
        judged.setdefault(r["query-id"], []).append((r["corpus-id"], int(r["score"])))
    # A few questions have no passage that was judged right.
    usable = [q for q in rows("id-queries") if any(s > 0 for _, s in judged[q["_id"]])]
    result = []
    for q in random.Random(1).sample(usable, questions):
        right = [d for d, s in judged[q["_id"]] if s > 0][: passages // 2]
        wrong = [d for d, s in judged[q["_id"]] if s == 0][: passages - len(right)]
        result.append((q["text"], [text[d] for d in right + wrong], set(range(len(right)))))
    return result


def first_right(similarity: np.ndarray, right: set[int]) -> int:
    return next(i for i, d in enumerate(np.argsort(-similarity), 1) if int(d) in right)


def main() -> None:
    models, miracl_path = Path(sys.argv[1]), Path(sys.argv[2])
    texts, questions, gold = documents(1000)
    judged = miracl(miracl_path, 60, 12)
    sample = random.Random(1).sample(texts, 48)
    loaded = {
        name: Model(models / name, weights, pooling)
        for name, (weights, pooling, _, _) in MODELS.items()
    }
    results: dict[str, dict[str, object]] = {}
    for name, model in loaded.items():
        started = time.perf_counter()
        model.encode(sample)
        files = (f for f in (models / name).rglob("*") if f.is_file())
        results[name] = {
            "download_mb": round(sum(f.stat().st_size for f in files) / 1e6),
            "ms_per_passage": round((time.perf_counter() - started) / len(sample) * 1000, 1),
        }
        print(name, results[name], flush=True)
    for name, model in loaded.items():
        _, _, ask, tell = MODELS[name]
        passages = model.encode([tell + t for t in texts])
        for language in ("en", "id"):
            asked = model.encode([ask + q[language] for q in questions])
            ranks = [first_right(passages @ a, g) for a, g in zip(asked, gold, strict=True)]
            results[name][f"documents_{language}"] = score(ranks)
        print(name, results[name], flush=True)
        results[name]["miracl_id"] = score(
            [
                first_right(
                    model.encode([tell + t for t in pool]) @ model.encode([ask + q])[0], right
                )
                for q, pool, right in judged
            ]
        )
        print(name, json.dumps(results[name]), flush=True)
        (HERE / "results.json").write_text(json.dumps(results, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main()
