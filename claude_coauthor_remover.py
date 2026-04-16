#!/usr/bin/env python3
"""Remove Claude Co-Authored-By lines from git commit history.

Preserves all commits — only strips matching trailer lines from messages.
Uses git-filter-repo for safe, fast history rewriting.

Usage:
    # Preview changes (no modifications)
    python claude_coauthor_remover.py --dry-run /path/to/repo

    # Rewrite history
    python claude_coauthor_remover.py /path/to/repo

    # Custom pattern
    python claude_coauthor_remover.py --pattern 'Co-Authored-By:.*Anthropic' /path/to/repo
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Domain: what to strip
# ---------------------------------------------------------------------------

DEFAULT_PATTERN_STR = r"(?i)^\s*Co-Authored-By:.*Claude.*$"
DEFAULT_PATTERN = re.compile(DEFAULT_PATTERN_STR, re.MULTILINE)


def strip_coauthored(text: str, pattern: re.Pattern[str]) -> str:
    """Remove matched Co-Authored-By lines, collapse extra blank lines."""
    cleaned = pattern.sub("", text)
    # Collapse 3+ consecutive newlines down to 2
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    # Ensure single trailing newline
    return cleaned.rstrip("\n") + "\n" if cleaned.strip() else cleaned


# ---------------------------------------------------------------------------
# Infrastructure: git helpers
# ---------------------------------------------------------------------------

def git(*args: str, cwd: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=check,
        )
    except FileNotFoundError:
        # cwd does not exist
        return subprocess.CompletedProcess(args=["git", *args], returncode=128, stdout="", stderr="not a git repository")


def find_filter_repo() -> str:
    """Locate git-filter-repo binary (venv or system)."""
    venv_bin = Path(__file__).parent / ".venv" / "bin" / "git-filter-repo"
    if venv_bin.exists():
        return str(venv_bin)
    result = subprocess.run(
        ["which", "git-filter-repo"],
        capture_output=True, text=True,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return ""


# ---------------------------------------------------------------------------
# Infrastructure: remote and ref management
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Remote:
    name: str
    url: str


def save_remotes(repo_path: str) -> list[Remote]:
    """Save all remote names and URLs."""
    result = git("remote", "-v", cwd=repo_path, check=False)
    if result.returncode != 0:
        return []
    remotes: list[Remote] = []
    seen: set[str] = set()
    for line in result.stdout.strip().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in seen:
            seen.add(parts[0])
            remotes.append(Remote(name=parts[0], url=parts[1]))
    return remotes


def restore_remotes(repo_path: str, remotes: list[Remote]) -> None:
    """Re-add remotes that git-filter-repo removed."""
    for remote in remotes:
        git("remote", "add", remote.name, remote.url, cwd=repo_path, check=False)


def get_local_branches(repo_path: str) -> list[str]:
    result = git("branch", "--format=%(refname:short)", cwd=repo_path, check=True)
    return [b.strip() for b in result.stdout.strip().splitlines() if b.strip()]


def get_remote_tracking_branches(repo_path: str) -> dict[str, str]:
    """Return {remote/branch -> sha} for all remote-tracking refs."""
    result = git(
        "for-each-ref", "--format=%(refname:short) %(objectname)",
        "refs/remotes/", cwd=repo_path, check=False,
    )
    branches: dict[str, str] = {}
    for line in result.stdout.strip().splitlines():
        parts = line.strip().split()
        if len(parts) == 2:
            branches[parts[0]] = parts[1]
    return branches


def get_current_branch(repo_path: str) -> str:
    result = git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo_path, check=True)
    return result.stdout.strip()


def ensure_all_refs_local(repo_path: str) -> tuple[str, list[str]]:
    """Create local branches for any remote-only commit graphs.

    git-filter-repo with --force removes remotes BEFORE processing,
    which can drop commits that only exist on remote-tracking refs.

    Solution: create a temporary local branch pointing at each
    remote-tracking ref so filter-repo sees those commits.

    Returns (original_branch, list_of_temp_branches_created).
    """
    current = get_current_branch(repo_path)
    local_branches = set(get_local_branches(repo_path))
    remote_branches = get_remote_tracking_branches(repo_path)

    temp_branches: list[str] = []
    for remote_ref, sha in remote_branches.items():
        # e.g. "origin/main" -> check if "main" already exists locally
        local_name = remote_ref.split("/", 1)[-1] if "/" in remote_ref else remote_ref

        if local_name in local_branches:
            # Local branch already exists — skip
            continue

        # Create temp local branch at the remote-tracking SHA
        branch_name = f"_coauthor_tmp_{local_name}"
        git("branch", branch_name, sha, cwd=repo_path, check=False)
        temp_branches.append(branch_name)

    return current, temp_branches


def cleanup_temp_branches(repo_path: str, temp_branches: list[str]) -> None:
    """Remove temporary branches created by ensure_all_refs_local."""
    for branch in temp_branches:
        git("branch", "-D", branch, cwd=repo_path, check=False)


# ---------------------------------------------------------------------------
# Dry-run: preview
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CommitInfo:
    short_sha: str
    subject: str
    has_coauthor: bool


def scan_commits(repo_path: str, pattern: re.Pattern[str]) -> list[CommitInfo]:
    """Scan all commits and flag those with matching Co-Authored-By lines."""
    result = git(
        "log", "--format=%H%x00%s%x00%B%x01", "--all",
        cwd=repo_path, check=True,
    )
    commits: list[CommitInfo] = []
    for block in result.stdout.split("\x01"):
        block = block.strip()
        if not block:
            continue
        parts = block.split("\x00", 2)
        if len(parts) < 3:
            continue
        sha, subject, body = parts
        commits.append(CommitInfo(
            short_sha=sha[:12],
            subject=subject.split("\n")[0],
            has_coauthor=bool(pattern.search(body)),
        ))
    return commits


# ---------------------------------------------------------------------------
# Application: rewrite
# ---------------------------------------------------------------------------

def rewrite_history(repo_path: str, pattern: re.Pattern[str], force: bool) -> None:
    """Use git-filter-repo to strip matching lines from all commit messages."""
    filter_repo = find_filter_repo()
    if not filter_repo:
        print(
            "Error: git-filter-repo not found.\n"
            "  pip install git-filter-repo\n"
            "  or: brew install git-filter-repo",
            file=sys.stderr,
        )
        sys.exit(1)

    # 1. Save remotes (git-filter-repo will remove them)
    remotes = save_remotes(repo_path)

    # 2. Ensure all remote-tracking commits have local branches
    #    so filter-repo processes the full graph
    current_branch, temp_branches = ensure_all_refs_local(repo_path)
    if temp_branches:
        print(f"Preserving {len(temp_branches)} remote-only branch(es) for full rewrite")

    # 3. Build filter expression
    byte_pat = pattern.pattern.replace("(?i)", "").replace("\\n", "").encode()
    expr = (
        f'return b"\\n".join('
        f'  line for line in message.split(b"\\n")'
        f'  if not __import__("re").search({byte_pat!r}, line, __import__("re").IGNORECASE)'
        f')'
    )

    cmd = [filter_repo, "--message-callback", expr, "--force"]

    env = os.environ.copy()
    result = subprocess.run(
        cmd,
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=env,
    )

    # 4. Restore remotes regardless of outcome
    restore_remotes(repo_path, remotes)

    # 5. Clean up temp branches
    cleanup_temp_branches(repo_path, temp_branches)

    if result.returncode != 0:
        print(f"git-filter-repo error:\n{result.stderr}", file=sys.stderr)
        sys.exit(1)

    if result.stdout:
        print(result.stdout)
    if "nothing to do" in (result.stderr or "").lower():
        print("No changes needed.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Remove Claude Co-Authored-By trailers from git commit history",
        epilog=(
            "WARNING: This rewrites git history. "
            "Force-push is required on shared branches:\n"
            "  git push --force --all\n"
            "  git push --force --tags"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "repo",
        nargs="?",
        default=".",
        help="Path to git repository (default: current directory)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview affected commits without making changes",
    )
    p.add_argument(
        "--pattern",
        default=None,
        help=(
            "Custom regex for lines to strip (default: "
            r"'Co-Authored-By:.*[Cc]laude')"
        ),
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Skip confirmation prompt",
    )
    return p


def main() -> None:
    args = build_parser().parse_args()
    repo_path = os.path.abspath(args.repo)

    # Guard: must be a git repo
    result = git("rev-parse", "--is-inside-work-tree", cwd=repo_path, check=False)
    if result.returncode != 0:
        print(f"Error: {repo_path} is not a git repository", file=sys.stderr)
        sys.exit(1)

    pattern = re.compile(args.pattern, re.MULTILINE) if args.pattern else DEFAULT_PATTERN

    # Scan first
    commits = scan_commits(repo_path, pattern)
    affected = [c for c in commits if c.has_coauthor]

    print(f"Repository: {repo_path}")
    print(f"Total commits:   {len(commits)}")
    print(f"Would modify:    {len(affected)}")
    print()

    if not affected:
        print("No commits contain matching Co-Authored-By lines. Nothing to do.")
        return

    for c in affected[:30]:
        print(f"  {c.short_sha}  {c.subject}")
    if len(affected) > 30:
        print(f"  ... and {len(affected) - 30} more")
    print()

    if args.dry_run:
        print("(dry-run: no changes made)")
        return

    # Confirm
    if not args.force:
        try:
            answer = input("Proceed with rewrite? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            return
        if answer not in ("y", "yes"):
            print("Aborted.")
            return

    rewrite_history(repo_path, pattern, force=args.force)
    print("\nDone. Force-push to update remote:")
    print("  git push --force --all")
    print("  git push --force --tags")


if __name__ == "__main__":
    main()
