"""What the library that runs the embedding model does on its own."""

import os
import subprocess
import sys
from pathlib import Path


def test_it_does_not_report_to_its_maker(tmp_path: Path) -> None:
    """ONNX Runtime does that by default. It starts with an ID for this computer in a folder."""
    home = {name: str(tmp_path) for name in ("HOME", "USERPROFILE", "LOCALAPPDATA")}
    command = [sys.executable, "-c", "import factkeeper.embedding"]
    subprocess.run(command, env={**os.environ, **home}, check=True)
    assert not list(tmp_path.iterdir())
