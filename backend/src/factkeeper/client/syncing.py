"""Send a folder to the service: only what is new or changed."""

import re
import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from factkeeper.client import folder
from factkeeper.client.http import Client
from factkeeper.errors import Refused

# The service works on four passages at once, and most documents have fewer.
AT_ONCE = 4


@dataclass
class Result:
    scope: str
    stored: int
    unchanged: int
    retired: list[str]
    refused: dict[str, str] = field(default_factory=dict)


def send_folder(client: Client, root: Path, name: str | None = None) -> Result:
    found = folder.read(root)
    plan = client.plan_sync(
        name or slug(found.root.name),
        uri_of(found.root),
        [{"path": file.path, "sha256": file.sha256} for file in found.files],
    )
    wanted = set(plan["wanted"])
    result = Result(plan["source"], 0, plan["unchanged"], plan["retired"], found.refused)

    def send(file: folder.File) -> str | None:
        try:
            client.store_document(plan["source"], file.path, file.body, file.written_on)
        except Refused as error:
            return str(error)
        return None

    files = [file for file in found.files if file.path in wanted]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for file, problem in zip(files, pool.map(send, files), strict=True):
            if problem is None:
                result.stored += 1
            else:
                result.refused[file.path] = problem
    return result


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-._")[:63] or "folder"


def uri_of(root: Path) -> str:
    """A file address with the name of this computer, because another one can have the same path."""
    return root.as_uri().replace("file://", f"file://{socket.gethostname().lower()}", 1)


def path_of(uri: str) -> Path | None:
    """The folder behind the address, if it is on this computer and still there."""
    parts = urlsplit(uri)
    if parts.scheme != "file" or parts.hostname != socket.gethostname().lower():
        return None
    path = Path(url2pathname(parts.path))
    return path if path.is_dir() else None
