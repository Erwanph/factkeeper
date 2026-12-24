"""Download the embedding model into a folder: python model_files.py <folder>

This uses the standard library only, because the image runs it before anything is installed.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

NAME = "hotchpotch/bekko-embedding-v1-a8m"  # MIT licence
REVISION = "c721113d59a1d91b447450324f51c4b3332c924a"
FILES = {
    "tokenizer.json": (
        "tokenizer.json",
        "8bd47075711f75a143d1b78e01a41cc65c1c591b00d3cfeffc23db07adce1392",
    ),
    "model.onnx": (
        "onnx/model.onnx",
        "96d8cc6199e96357b21b2fb12f6d7ffd2d4abc7b182fe94b5468fbd6dc819af7",
    ),
}


def missing(folder: Path) -> list[str]:
    return [name for name in FILES if not (folder / name).is_file()]


def download(folder: Path) -> None:
    for name in missing(folder):
        remote, expected = FILES[name]
        url = f"https://huggingface.co/{NAME}/resolve/{REVISION}/{remote}"
        fetch(url, expected, folder / name)


def fetch(url: str, expected: str, target: Path) -> None:
    """Download one file. It only appears under its name when the checksum is right."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    digest = hashlib.sha256()
    answer = urllib.request.urlopen(url, timeout=60)  # noqa: S310 (every caller names an https URL)
    with answer as response, partial.open("wb") as file:
        while block := response.read(1 << 20):
            digest.update(block)
            file.write(block)
    if digest.hexdigest() != expected:
        partial.unlink()
        raise SystemExit(f"{url} does not have the expected checksum.")
    partial.replace(target)


if __name__ == "__main__":
    download(Path(sys.argv[1]))
