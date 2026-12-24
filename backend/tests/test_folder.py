"""Which files are read from a folder, and which day each one is from."""

import os
import subprocess
from datetime import date
from pathlib import Path

import pytest

from factkeeper.client import folder, syncing


def git(root: Path, *arguments: str, day: str = "2026-01-02") -> None:
    environment = {
        "GIT_AUTHOR_DATE": f"{day}T12:00:00Z",
        "GIT_COMMITTER_DATE": f"{day}T12:00:00Z",
        "GIT_CONFIG_GLOBAL": "",
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": os.environ["PATH"],
    }
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.org"]
    subprocess.run(["git", *identity, "-C", str(root), *arguments], check=True, env=environment)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "My Project"
    for name, body in {
        "README.md": "# Hello\n",
        "docs/old.md": "written first\n",
        "docs/draft.md": "ignored by the nested file\n",
        "docs/.gitignore": "draft.md\n",
        "build/out.md": "ignored\n",
        ".gitignore": "build/\n",
        "node_modules/pkg/README.md": "somebody else's\n",
        "requirements.txt": "flask\n",
        "app.py": "print()\n",
        "page.html.erb": "<%= yield %>\n",
        "site/guide.html.md.erb": "# Guide\n",
        "windows.md": "one\r\ntwo\r\n",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode())
    return root


def test_only_documents_that_belong_to_the_project(project: Path) -> None:
    found = folder.read(project)
    names = [file.path for file in found.files]
    assert names == ["docs/old.md", "README.md", "site/guide.html.md.erb", "windows.md"]
    assert found.files[-1].body == "one\ntwo\n"


def test_a_file_with_a_secret_or_without_text_is_refused_by_name(project: Path) -> None:
    (project / "keys.md").write_text("postgres://app:Zk3vQ9pL2xTr@db/app")  # gitleaks:allow
    (project / "photo.txt").write_bytes(b"\xff\xd8\xff\xe0")
    refused = folder.read(project).refused
    assert "password in a URL, line 1" in refused["keys.md"]
    assert "Zk3vQ9pL2xTr" not in str(refused)
    assert refused["photo.txt"] == "not UTF-8 text"


def test_git_knows_the_day(project: Path) -> None:
    git(project, "init", "-q")
    git(project, "add", "docs/old.md")
    git(project, "commit", "-qm", "first", day="2024-05-06")
    git(project, "add", ".")
    git(project, "commit", "-qm", "second", day="2025-07-08")
    (project / "README.md").write_text("# Hello again\n")
    days = {file.path: file.written_on for file in folder.read(project).files}
    assert days == {
        "docs/old.md": date(2024, 5, 6),
        "site/guide.html.md.erb": date(2025, 7, 8),
        "windows.md": date(2025, 7, 8),
        "README.md": date.today(),  # noqa: DTZ011 (edited just now, on this machine's clock)
    }


def test_a_shallow_clone_does_not_know_the_day(project: Path, tmp_path: Path) -> None:
    git(project, "init", "-q")
    git(project, "add", ".")
    git(project, "commit", "-qm", "all")
    git(tmp_path, "clone", "-q", "--depth=1", project.as_uri(), "copy")
    assert {file.written_on for file in folder.read(tmp_path / "copy").files} == {None}


def test_the_address_of_a_folder_leads_back_to_it(project: Path) -> None:
    assert syncing.path_of(syncing.uri_of(project)) == project
    assert syncing.path_of("file://another-computer/home/me") is None
    assert syncing.path_of("https://example.org/") is None
    assert syncing.slug(project.name) == "my-project"
