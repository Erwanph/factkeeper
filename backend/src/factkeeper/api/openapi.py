"""Write the description of the REST API, from which the web app gets its types.

Run `npm run types` in frontend/ after a change of a route. A test compares the two.
"""

import json
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from factkeeper.api.app import create_app


class _NoModel:
    """The description does not depend on the embedding model, so nothing has to be loaded."""

    def count(self, text: str) -> int:
        raise NotImplementedError

    def encode(self, texts: Sequence[str]) -> list[np.ndarray]:
        raise NotImplementedError


def describe() -> str:
    return json.dumps(create_app(embedder=_NoModel()).openapi(), indent=1) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(describe(), "utf-8", newline="\n")
