"""The three repositories, and the tools an agent reads them with when it has no memory."""

import json
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[1]
Tools = Mapping[str, Callable[..., str]]  # what a model may call, by name


@dataclass(frozen=True)
class Project:
    name: str
    short: str  # starts the key of every question about it
    commit: str
    github: str | None  # None means private. Only its scores are published.
    clones: Path = ROOT / ".cache" / "repos"

    @property
    def folder(self) -> Path:
        return self.clones / self.name


PROJECTS = (
    Project(
        "cloud-platform",
        "cp",
        "4dadd1881d98bc4b66d097b45eb9115da78f1c8b",
        "ministryofjustice/cloud-platform",
    ),
    Project(
        "simpler-grants-gov",
        "sg",
        "1158a83014aaf4cdd98afdb98da79b83c122c1e2",
        "HHS/simpler-grants-gov",
    ),
    Project("research-platform", "rp", "625188e7f24ced5f848bba044a0f83d3f720242b", None),
)


def fetch(project: Project) -> None:
    """Put the pinned commit into .cache/repos, or say that something else is there."""
    folder = project.folder
    if not folder.exists():
        if project.github is None:
            raise SystemExit(f"{project.name} is private. Clone it into {folder} yourself.")
        folder.mkdir(parents=True)
        git(folder, "init", "--quiet")
        git(folder, "remote", "add", "origin", f"https://github.com/{project.github}.git")
        # The history gives every document its date. Old contents of files are not needed.
        git(folder, "fetch", "--quiet", "--filter=blob:none", "--no-tags", "origin", project.commit)
        git(folder, "checkout", "--quiet", "--detach", "FETCH_HEAD")
    if git(folder, "rev-parse", "HEAD").strip() != project.commit:
        raise SystemExit(f"{folder} is not at the pinned commit {project.commit[:8]}.")
    if git(folder, "status", "--porcelain").strip():
        raise SystemExit(f"{folder} has changes. The benchmark needs the files as they were.")


def git(folder: Path, *arguments: str) -> str:
    """Run Git and return what it prints. "git grep" ends with 1 when it finds nothing."""
    command = ["git", "-c", "core.quotepath=off", "-C", str(folder), *arguments]
    done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode > (1 if arguments[0] == "grep" else 0):
        raise GitFailed(done.stderr.strip())
    return done.stdout


class GitFailed(Exception):
    pass


def function(name: str, description: str, parameters: Mapping[str, Any]) -> Any:
    """A tool the way OpenRouter wants to hear about it."""
    about = {"name": name, "description": description, "parameters": parameters}
    return {"type": "function", "function": about}


def tool(name: str, description: str, required: str, **parameters: dict[str, str]) -> Any:
    schema = {
        "type": "object",
        "properties": parameters,
        "required": [required] if required else [],
        "additionalProperties": False,
    }
    return function(name, description, schema)


def use(tools: Tools, name: str, arguments: str) -> str:
    """Run one tool. Mistakes go back to the model as text, so that it can try again."""
    if name not in tools:
        return f"There is no tool called {name}."
    try:
        return tools[name](**json.loads(arguments or "{}"))
    except (TypeError, ValueError):
        return f"These arguments do not fit {name}: {arguments[:200]}"


class Files:
    """Look around, search and read, the way a coding agent does."""

    MOST_LINES = 300
    MOST_MATCHES = 40
    LONGEST_LINE = 400

    TOOLS = (
        tool(
            "list_files",
            "List a folder of the project. Folders end with a slash.",
            "",
            folder={"type": "string", "description": "The top folder if left out"},
        ),
        tool(
            "search",
            "Find lines in all files. Upper and lower case do not matter.",
            "pattern",
            pattern={"type": "string", "description": "An extended regular expression"},
            folder={"type": "string", "description": "Only below this folder or file"},
        ),
        tool(
            "read_file",
            f"Read up to {MOST_LINES} lines of a file.",
            "path",
            path={"type": "string"},
            first_line={"type": "integer", "description": "Where to start, 1 if left out"},
        ),
    )

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._names = git(folder, "ls-files").splitlines()
        self.runs: Tools = {
            "list_files": self._list,
            "search": self._search,
            "read_file": self._read,
        }

    def _list(self, folder: str = "") -> str:
        prefix = _clean(folder)
        inside = [name.removeprefix(prefix) for name in self._names if name.startswith(prefix)]
        children = {name.partition("/")[0] + ("/" if "/" in name else "") for name in inside}
        return "\n".join(sorted(children)) or f"There is no folder {folder}."

    def _search(self, pattern: str, folder: str = "") -> str:
        where = [_clean(folder).rstrip("/")] if _clean(folder) else []
        try:
            found = git(
                self._folder, "grep", "-n", "-I", "-i", "-E", "-e", pattern, "HEAD", "--", *where
            ).splitlines()
        except GitFailed as error:
            return str(error)
        lines = [line.removeprefix("HEAD:")[: self.LONGEST_LINE] for line in found]
        if len(lines) > self.MOST_MATCHES:
            more = len(lines) - self.MOST_MATCHES
            lines = [*lines[: self.MOST_MATCHES], f"{more} more lines match. Search more exactly."]
        return "\n".join(lines) or "Nothing found."

    def _read(self, path: str, first_line: int = 1) -> str:
        name = _clean(path).rstrip("/")
        if name not in self._names:  # so nothing outside the project can be read
            return f"There is no file {path}."
        lines = (self._folder / name).read_text("utf-8", errors="replace").splitlines()
        first = max(first_line, 1)
        shown = lines[first - 1 : first - 1 + self.MOST_LINES]
        head = f"{name}, lines {first} to {first + len(shown) - 1} of {len(lines)}\n"
        return head + "\n".join(line[: 5 * self.LONGEST_LINE] for line in shown)


def _clean(folder: str) -> str:
    """A folder as Git writes it, with a slash at the end, or nothing for the top folder."""
    parts = [part for part in folder.replace("\\", "/").split("/") if part not in ("", ".")]
    return "/".join(parts) + "/" if parts else ""
