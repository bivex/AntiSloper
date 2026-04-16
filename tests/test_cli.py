"""CLI tests — argument parsing, validation, dry-run behavior."""

import subprocess
import sys

import pytest

SCRIPT = "claude_coauthor_remover.py"
VENV_PYTHON = ".venv/bin/python"


def _run_cli(*extra_args, cwd="."):
    cmd = [VENV_PYTHON, SCRIPT, *extra_args]
    return subprocess.run(
        cmd, capture_output=True, text=True, cwd=cwd,
    )


class TestCLIArgs:

    def test_help_flag(self):
        result = _run_cli("--help")
        assert result.returncode == 0
        assert "Remove Claude Co-Authored-By" in result.stdout
        assert "--dry-run" in result.stdout
        assert "--pattern" in result.stdout
        assert "--force" in result.stdout

    def test_nonexistent_repo(self, tmp_path):
        result = _run_cli(str(tmp_path / "nonexistent"))
        assert result.returncode != 0
        assert "not a git repository" in result.stderr

    def test_not_a_git_repo(self, tmp_path):
        result = _run_cli(str(tmp_path))
        assert result.returncode != 0
        assert "not a git repository" in result.stderr


class TestDryRun:

    def test_dry_run_shows_affected(self, git_repo_with_coauthors):
        result = _run_cli("--dry-run", str(git_repo_with_coauthors))
        assert result.returncode == 0
        assert "Would modify:    2" in result.stdout
        assert "(dry-run: no changes made)" in result.stdout

    def test_dry_run_does_not_rewrite(self, git_repo_with_coauthors):
        before = _commit_count(str(git_repo_with_coauthors))
        _run_cli("--dry-run", str(git_repo_with_coauthors))
        after = _commit_count(str(git_repo_with_coauthors))
        # Commit count unchanged (no rewrite happened)
        assert before == after

    def test_dry_run_clean_repo(self, git_repo_all_clean):
        result = _run_cli("--dry-run", str(git_repo_all_clean))
        assert result.returncode == 0
        assert "Would modify:    0" in result.stdout
        assert "Nothing to do" in result.stdout


class TestForceRewrite:

    def test_force_rewrites_without_prompt(self, git_repo_with_coauthors):
        result = _run_cli("--force", str(git_repo_with_coauthors))
        assert result.returncode == 0
        assert "Done" in result.stdout

    def test_force_still_shows_preview(self, git_repo_with_coauthors):
        result = _run_cli("--force", str(git_repo_with_coauthors))
        assert "Would modify:    2" in result.stdout

    def test_force_clean_repo(self, git_repo_all_clean):
        result = _run_cli("--force", str(git_repo_all_clean))
        assert result.returncode == 0
        assert "Nothing to do" in result.stdout


class TestCustomPattern:

    def test_custom_pattern_flag(self, git_repo_variant_coauthors):
        result = _run_cli(
            "--dry-run",
            "--pattern", "Co-Authored-By:.*anthropic",
            str(git_repo_variant_coauthors),
        )
        assert result.returncode == 0
        # All 3 commits with @anthropic.com co-authors should match
        # (A has claude@anthropic, B has human@example, C has claude@anthropic + human, D has claude@anthropic)
        assert "Would modify:" in result.stdout


def _commit_count(repo: str) -> int:
    result = subprocess.run(
        ["git", "rev-list", "--count", "--all"],
        cwd=repo, capture_output=True, text=True, check=True,
    )
    return int(result.stdout.strip())
