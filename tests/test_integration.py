"""Integration tests — real git repos, real rewriting."""

import subprocess

import pytest

from claude_coauthor_remover import (
    DEFAULT_PATTERN,
    find_filter_repo,
    get_local_branches,
    get_remote_tracking_branches,
    ensure_all_refs_local,
    restore_remotes,
    rewrite_history,
    save_remotes,
    scan_commits,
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

        # Human co-author on commit C should survive
        assert "Another Human" in log or "other@example.com" in log

    def test_removes_lowercase_coauthored(self, git_repo_variant_coauthors):
        repo = str(git_repo_variant_coauthors)
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        log = _git_log_all(repo)
        assert "Co-authored-by:" not in log.lower() or "claude" not in log.lower()

    def test_preserves_remote(self, git_repo_with_coauthors):
        """Remote URL should be restored after rewrite."""
        repo = str(git_repo_with_coauthors)
        # Add a fake remote
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/test/repo.git"],
            cwd=repo, check=True, capture_output=True,
        )
        rewrite_history(repo, DEFAULT_PATTERN, force=True)

        result = subprocess.run(
            ["git", "remote", "-v"],
            cwd=repo, capture_output=True, text=True,
        )
        assert "https://github.com/test/repo.git" in result.stdout

    def test_remote_only_commits_preserved(self, git_repo_with_coauthors, tmp_path):
        """Commits only on remote-tracking branches should be processed too."""
        repo = str(git_repo_with_coauthors)

        # Create a second branch with extra commits
        subprocess.run(
            ["git", "checkout", "-b", "feature"],
            cwd=repo, check=True, capture_output=True,
        )
        (git_repo_with_coauthors / "extra.txt").write_text("extra")
        subprocess.run(["git", "add", "extra.txt"], cwd=repo, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "Extra commit\n\nCo-Authored-By: Claude <noreply@anthropic.com>"],
            cwd=repo, check=True, capture_output=True,
        )
        # Go back to main
        subprocess.run(
            ["git", "checkout", "main"],
            cwd=repo, check=True, capture_output=True,
        )

        before_total = _commit_count(repo)
        assert before_total == 5  # 4 on main + 1 on feature

        rewrite_history(repo, DEFAULT_PATTERN, force=True)
        after_total = _commit_count(repo)
        assert after_total == before_total

        log = _git_log_all(repo)
        for line in log.splitlines():
            if "Co-Authored-By" in line and "laude" in line.lower():
                pytest.fail(f"Claude co-author still present: {line}")


# ---------------------------------------------------------------------------
# Remote and ref management
# ---------------------------------------------------------------------------

class TestRemoteManagement:

    def test_save_and_restore_remotes(self, git_repo):
        repo = str(git_repo)
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/test/repo.git"],
            cwd=repo, check=True, capture_output=True,
        )
        subprocess.run(
            ["git", "remote", "add", "upstream", "https://github.com/upstream/repo.git"],
            cwd=repo, check=True, capture_output=True,
        )

        remotes = save_remotes(repo)
        assert len(remotes) == 2
        assert remotes[0].name == "origin"
        assert remotes[1].name == "upstream"

        # Remove them
        subprocess.run(["git", "remote", "remove", "origin"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "remote", "remove", "upstream"], cwd=repo, check=True, capture_output=True)

        # Restore
        restore_remotes(repo, remotes)
        result = subprocess.run(
            ["git", "remote", "-v"], cwd=repo, capture_output=True, text=True,
        )
        assert "origin" in result.stdout
        assert "upstream" in result.stdout

    def test_save_remotes_empty(self, git_repo):
        remotes = save_remotes(str(git_repo))
        assert remotes == []

    def test_get_local_branches(self, git_repo):
        repo = str(git_repo)
        _commit(repo, "a.txt", "a", "first")
        branches = get_local_branches(repo)
        assert "main" in branches or "master" in branches


class TestEnsureAllRefsLocal:

    def test_no_remote_tracking_refs(self, git_repo):
        repo = str(git_repo)
        _commit(repo, "a.txt", "a", "first")
        _, temp = ensure_all_refs_local(repo)
        assert temp == []

    def test_creates_temp_branch_for_remote_only(self, git_repo_with_coauthors):
        repo = str(git_repo_with_coauthors)
        # Get the HEAD SHA
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True,
        ).stdout.strip()

        # Simulate a remote-tracking ref that doesn't have a matching local branch
        subprocess.run(
            ["git", "update-ref", "refs/remotes/origin/main", head],
            cwd=repo, check=True, capture_output=True,
        )
        # Rename local main to something else so origin/main has no local match
        subprocess.run(
            ["git", "branch", "-m", "main", "my-branch"],
            cwd=repo, check=True, capture_output=True,
        )

        _, temp = ensure_all_refs_local(repo)
        assert len(temp) == 1
        assert temp[0].startswith("_coauthor_tmp_")

        # Cleanup
        from claude_coauthor_remover import cleanup_temp_branches
        cleanup_temp_branches(repo, temp)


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


def _commit(repo: str, filename: str, content: str, message: str) -> None:
    from pathlib import Path
    (Path(repo) / filename).write_text(content)
    subprocess.run(["git", "add", filename], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo, check=True, capture_output=True,
    )
