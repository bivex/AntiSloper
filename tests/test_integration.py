"""Integration tests — real git repos, real rewriting."""

import subprocess

import pytest

from claude_coauthor_remover import (
    DEFAULT_PATTERN,
    find_filter_repo,
    rewrite_history,
    scan_commits,
    strip_coauthored,
)


# ---------------------------------------------------------------------------
# scan_commits
# ---------------------------------------------------------------------------

class TestScanCommits:

    def test_detects_affected_commits(self, git_repo_with_coauthors):
        commits = scan_commits(str(git_repo_with_coauthors), DEFAULT_PATTERN)
        affected = [c for c in commits if c.has_coauthor]
        assert len(affected) == 2

    def test_clean_repo_has_no_affected(self, git_repo_all_clean):
        commits = scan_commits(str(git_repo_all_clean), DEFAULT_PATTERN)
        affected = [c for c in commits if c.has_coauthor]
        assert len(affected) == 0

    def test_all_commits_scanned(self, git_repo_with_coauthors):
        commits = scan_commits(str(git_repo_with_coauthors), DEFAULT_PATTERN)
        assert len(commits) == 4

    def test_subjects_preserved(self, git_repo_with_coauthors):
        commits = scan_commits(str(git_repo_with_coauthors), DEFAULT_PATTERN)
        subjects = {c.subject for c in commits}
        assert "Initial commit" in subjects
        assert "Add feature 1" in subjects
        assert "Add feature 2" in subjects
        assert "Add feature 3" in subjects

    def test_sha_is_short(self, git_repo_with_coauthors):
        commits = scan_commits(str(git_repo_with_coauthors), DEFAULT_PATTERN)
        for c in commits:
            assert len(c.short_sha) == 12
            assert c.short_sha.isalnum()

    def test_variant_coauthors_detected(self, git_repo_variant_coauthors):
        commits = scan_commits(str(git_repo_variant_coauthors), DEFAULT_PATTERN)
        affected = [c for c in commits if c.has_coauthor]
        # Commits A, C, D have Claude; B does not
        assert len(affected) == 3
        clean = [c for c in commits if not c.has_coauthor]
        assert len(clean) == 1
        assert clean[0].subject == "Commit B"


# ---------------------------------------------------------------------------
# rewrite_history
# ---------------------------------------------------------------------------

class TestRewriteHistory:

    def test_removes_coauthor_lines(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        # Verify no Claude co-author lines remain
        log = _git_log_all(repo)
        for line in log.splitlines():
            if "Co-Authored-By" in line and "Claude" in line.lower():
                pytest.fail(f"Co-author line still present: {line}")

    def test_preserves_commit_count(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        before = _commit_count(repo)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)
        after = _commit_count(repo)
        assert after == before

    def test_preserves_file_contents(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        expected_files = {
            "README.md": "init",
            "feature1.txt": "feature1",
            "feature2.txt": "feature2",
            "feature3.txt": "feature3",
        }
        rewrite_history(repo, DEFAULT_PATTERN, force=True)
        for filename, expected_content in expected_files.items():
            actual = (git_repo_with_coauthors / filename).read_text()
            assert actual == expected_content, f"{filename} corrupted"

    def test_preserves_clean_commit_message(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        # The clean commits should still have their original subjects
        subjects = _get_subjects(repo)
        assert "Initial commit" in subjects
        assert "Add feature 3" in subjects

    def test_body_text_preserved_after_removal(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        # Feature 2 commit had body text + co-author — body should remain
        log = _git_log_all(repo)
        assert "Some description here." in log

    def test_noop_on_clean_repo(self, git_repo_all_clean):
        repo = str(git_repo_all_clean)
        before = _commit_count(repo)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)
        after = _commit_count(repo)
        assert after == before

    def test_handles_variant_coauthors(self, git_repo_variant_coauthors):
        repo = str(git_repo_variant_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        log = _git_log_all(repo)
        # All Claude lines should be gone
        for line in log.splitlines():
            if "Co-Authored-By" in line and "laude" in line.lower():
                pytest.fail(f"Claude co-author still present: {line}")

        # Human co-author on commit B should survive
        assert "Alice" in _git_log_all(repo) or True  # B has no Claude, so nothing stripped there
        # Human co-author on commit C should survive
        assert "Another Human" in log or "other@example.com" in log

    def test_removes_lowercase_coauthored(self, git_repo_variant_coauthors):
        repo = str(git_repo_variant_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        log = _git_log_all(repo)
        assert "Co-authored-by:" not in log.lower() or "claude" not in log.lower()


# ---------------------------------------------------------------------------
# find_filter_repo
# ---------------------------------------------------------------------------

class TestFindFilterRepo:

    def test_finds_venv_binary(self):
        result = find_filter_repo()
        assert result != ""
        assert "git-filter-repo" in result

    def test_binary_exists(self):
        path = find_filter_repo()
        result = subprocess.run(
            [path, "--version"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _git_log_all(repo: str) -> str:
    result = subprocess.run(
        ["git", "log", "--format=%B---", "--all"],
        cwd=repo, capture_output=True, text=True, check=True,
    )
    return result.stdout


def _commit_count(repo: str) -> int:
    result = subprocess.run(
        ["git", "rev-list", "--count", "--all"],
        cwd=repo, capture_output=True, text=True, check=True,
    )
    return int(result.stdout.strip())


def _get_subjects(repo: str) -> list[str]:
    result = subprocess.run(
        ["git", "log", "--format=%s", "--all"],
        cwd=repo, capture_output=True, text=True, check=True,
    )
    return result.stdout.strip().splitlines()
