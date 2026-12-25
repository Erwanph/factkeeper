"""Read the documents in a folder on this machine.

This runs where the files are, so a file with a secret in it is refused before anything is sent.
"""

import hashlib
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath

from pathspec import GitIgnoreSpec

from factkeeper.text import secrets

# Prose only. Codebase-Memory and similar tools do code better.
SUFFIXES = {".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc", ".org"}
# A page of a documentation site is often a template, such as "guide.html.md.erb".
TEMPLATES = {".erb", ".j2", ".tmpl"}
LARGEST = 1_000_000
# Folders that hold other people's text or build output, even where .gitignore forgot them.
SKIPPED_FOLDERS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "site-packages",
    "vendor",
}
SKIPPED_NAMES = GitIgnoreSpec.from_lines(
    ["requirements*.txt", "robots.txt", "CMakeLists.txt", "LICENSE*", "LICENCE*", "NOTICE*"]
)


@dataclass(frozen=True)
class File:
    path: str  # relative to the folder, with forward slashes
    body: str
    sha256: str
    written_on: date | None  # None when Git knows the file but not the day


@dataclass
class Folder:
    root: Path
    files: list[File] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)  # path to reason


def read(root: Path) -> Folder:
    """Collect every document below root, except what .gitignore leaves out."""
    folder = Folder(root.resolve())
    history = _History(folder.root)
    for path in _walk(folder.root, []):
        name = path.relative_to(folder.root).as_posix()
        raw = path.read_bytes()
        if len(raw) > LARGEST:
            folder.refused[name] = f"larger than {LARGEST // 1000} KB"
            continue
        try:
            # One line ending everywhere, so a Windows checkout is not a new version of the file.
            body = raw.decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeDecodeError:
            folder.refused[name] = "not UTF-8 text"
            continue
        if "\0" in body:
            folder.refused[name] = "not text"
            continue
        if findings := secrets.find(body):
            first = findings[0]
            folder.refused[name] = f"looks like it holds a secret: {first.kind}, line {first.line}"
            continue
        if body.strip():
            digest = hashlib.sha256(body.encode()).hexdigest()
            folder.files.append(File(name, body, digest, history.written_on(name)))
    return folder


def _walk(folder: Path, rules: list[tuple[Path, GitIgnoreSpec]]) -> Iterator[Path]:
    ignore_file = folder / ".gitignore"
    if ignore_file.is_file():
        lines = ignore_file.read_text("utf-8", errors="replace").splitlines()
        rules = [*rules, (folder, GitIgnoreSpec.from_lines(lines))]
    # By name, because Windows would sort paths without looking at capital letters.
    for entry in sorted(folder.iterdir(), key=lambda entry: entry.name):
        if entry.is_symlink() or entry.is_junction() or _ignored(entry, rules):
            continue
        if entry.is_dir():
            if entry.name not in SKIPPED_FOLDERS:
                yield from _walk(entry, rules)
        elif _is_document(entry.name.lower()) and not SKIPPED_NAMES.match_file(entry.name):
            yield entry


def _is_document(name: str) -> bool:
    path = PurePosixPath(name)
    return (path.with_suffix("") if path.suffix in TEMPLATES else path).suffix in SUFFIXES


def _ignored(entry: Path, rules: list[tuple[Path, GitIgnoreSpec]]) -> bool:
    """The deepest .gitignore that mentions the path decides, as in Git."""
    for folder, spec in reversed(rules):
        name = entry.relative_to(folder).as_posix() + ("/" if entry.is_dir() else "")
        verdict = spec.check_file(name).include
        if verdict is not None:
            return verdict
    return False


class _History:
    """The day each file got its present text. Git knows better than the file system, because a
    clone gives every file the time of the clone.

    Days are UTC days, as in the service. With the days of this machine, a file saved just after
    midnight in Jakarta would seem newer than everything the service hears until the morning.
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._days: dict[str, date | None] = {}
        self._edited = set(self._git("diff", "HEAD", "--name-only", "--relative").splitlines())
        # A shallow clone ends in a commit that seems to add every older file at once.
        boundary = set(self._git("rev-list", "--max-parents=0", "HEAD").split())
        if self._git("rev-parse", "--is-shallow-repository").strip() != "true":
            boundary = set()
        log = self._git("log", "--format=%x00%H %ct", "--name-only", "--relative", "--no-renames")
        for commit in log.split("\0")[1:]:
            first_line, _, names = commit.partition("\n")
            commit_id, _, seconds = first_line.partition(" ")
            for name in filter(None, names.splitlines()):
                known = None if commit_id in boundary else _day(int(seconds))
                self._days.setdefault(name, known)

    def _git(self, *arguments: str) -> str:
        command = ["git", "-c", "core.quotepath=off", "-C", str(self._root), *arguments]
        try:
            return subprocess.run(  # noqa: S603 (fixed arguments, no shell)
                command, capture_output=True, timeout=30, check=True, encoding="utf-8"
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def written_on(self, name: str) -> date | None:
        if name in self._days and name not in self._edited:
            return self._days[name]
        return _day((self._root / name).stat().st_mtime)


def _day(seconds: float) -> date:
    return datetime.fromtimestamp(seconds, UTC).date()
