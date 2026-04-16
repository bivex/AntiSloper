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
# Infrastructure: git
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
    # Check system PATH
    result = subprocess.run(
        ["which", "git-filter-repo"],
        capture_output=True, text=True,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return ""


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

    # git-filter-repo --message-callback: receives bytes, must return bytes
    # Callback body must end with a return statement
    # Build a bytes regex for line-by-line filtering
    byte_pat = pattern.pattern.replace("(?i)", "").replace("\\n", "").encode()
    expr = (
        f'return b"\\n".join('
        f'  line for line in message.split(b"\\n")'
        f'  if not __import__("re").search({byte_pat!r}, line, __import__("re").IGNORECASE)'
        f')'
    )

    cmd = [filter_repo, "--message-callback", expr, "--force"]
    if force:
        cmd.append("--force")

    env = os.environ.copy()
    result = subprocess.run(
        cmd,
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=env,
    )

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
