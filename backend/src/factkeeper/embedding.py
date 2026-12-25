"""Turn text into vectors with a small model that runs on the CPU, inside this process.

benchmark/embedding shows how the model was chosen.
"""

import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

# ONNX Runtime tells Microsoft how it is used, unless this is set before it starts.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from factkeeper import model_files

# The model reads more, but a passage never has more than 1,400 characters.
LONGEST = 512
# Many texts at a time with one thread each: 7 ms per passage on eight cores. One text at a time
# with eight threads took 11.
WORKERS = min(8, os.cpu_count() or 1)


class Embedder(Protocol):
    def count(self, text: str) -> int:
        """Tokens in the text. Other models count differently, so it is an estimate for them."""
        ...

    def encode(self, texts: Sequence[str]) -> list[np.ndarray]: ...


class OnnxEmbedder:
    def __init__(self, folder: Path) -> None:
        if model_files.missing(folder):
            raise SystemExit(
                f"The embedding model is not in {folder}. Download it (165 MB) with"
                f' `python -m factkeeper.model_files "{folder}"`.'
            )
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(folder / "model.onnx"), options, ["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._workers = ThreadPoolExecutor(WORKERS, "embedding")

    def count(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)

    def encode(self, texts: Sequence[str]) -> list[np.ndarray]:
        return list(self._workers.map(self._encode, texts))

    def _encode(self, text: str) -> np.ndarray:
        """One text at a time. Batches need padding, and on a CPU that made them slower."""
        tokens = self._tokenizer.encode(text).ids
        if len(tokens) > LONGEST:
            tokens = [*tokens[: LONGEST - 1], tokens[-1]]  # the last one marks the end
        ids = np.array([tokens], np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        output = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})
        vector: np.ndarray = np.asarray(output[0], np.float32)[0].mean(axis=0)
        vector /= np.linalg.norm(vector)
        return vector
