"""Shared test fixtures — temporary git repos for integration tests."""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest


@pytest.fixture()
def git_repo(tmp_path):
    """Create an empty git repo and return its path."""
    _init_repo(tmp_path)
    return tmp_path


@pytest.fixture()
def git_repo_with_coauthors(tmp_path):
    """Create a git repo with 4 commits, 3 of which have Claude co-author lines."""
    _init_repo(tmp_path)

    # Commit 1: clean
    _commit(tmp_path, "README.md", "init", "Initial commit")

    # Commit 2: Claude Opus co-author
    _commit(
        tmp_path, "feature1.txt", "feature1",
        "Add feature 1\n\nCo-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>",
    )

    # Commit 3: Claude co-author with body text
    _commit(
        tmp_path, "feature2.txt", "feature2",
        "Add feature 2\n\nSome description here.\n\nCo-Authored-By: Claude <noreply@anthropic.com>",
    )

    # Commit 4: clean
    _commit(tmp_path, "feature3.txt", "feature3", "Add feature 3")

    return tmp_path


@pytest.fixture()
def git_repo_all_clean(tmp_path):
    """Create a repo where no commits have co-author lines."""
    _init_repo(tmp_path)
    _commit(tmp_path, "a.txt", "a", "First commit")
    _commit(tmp_path, "b.txt", "b", "Second commit")
    return tmp_path


@pytest.fixture()
def git_repo_variant_coauthors(tmp_path):
    """Create a repo with various co-author formats."""
    _init_repo(tmp_path)

    _commit(
        tmp_path, "a.txt", "a",
        "Commit A\n\nCo-Authored-By: claude-haiku-4-5 <noreply@anthropic.com>",
    )
    _commit(
        tmp_path, "b.txt", "b",
        "Commit B\n\nCo-Authored-By: Some Human <human@example.com>",
    )
    _commit(
        tmp_path, "c.txt", "c",
        "Commit C\n\n"
        "Co-Authored-By: Claude Sonnet <noreply@anthropic.com>\n"
        "Co-Authored-By: Another Human <other@example.com>",
    )
    _commit(
        tmp_path, "d.txt", "d",
        "Commit D\n\n"
        "Co-authored-by: Claude Opus 4.6 <noreply@anthropic.com>",
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@test.com"],
        cwd=str(path), check=True, capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=str(path), check=True, capture_output=True,
    )


def _commit(repo: Path, filename: str, content: str, message: str) -> None:
    (repo / filename).write_text(content)
    subprocess.run(["git", "add", filename], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=str(repo), check=True, capture_output=True,
    )
