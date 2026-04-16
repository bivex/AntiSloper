# Claude Co-Author Remover

Remove `Co-Authored-By: Claude` lines from git commit history.
All commits, diffs, and files are preserved — only the trailer lines in commit messages are stripped.

## Prerequisites

- Python 3.10+
- git
- [git-filter-repo](https://github.com/newren/git-filter-repo) (auto-installed in `.venv`)

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install git-filter-repo
```

## Usage

```bash
# Preview which commits will be affected (no changes made)
python claude_coauthor_remover.py --dry-run /path/to/repo

# Rewrite history with confirmation prompt
python claude_coauthor_remover.py /path/to/repo

# Rewrite without prompt
python claude_coauthor_remover.py --force /path/to/repo

# Current directory
python claude_coauthor_remover.py .

# Custom pattern (e.g. strip all Anthropic co-authors)
python claude_coauthor_remover.py --pattern 'Co-Authored-By:.*anthropic' /path/to/repo

# Specify Python interpreter directly
.venv/bin/python claude_coauthor_remover.py --dry-run .
```

## What happens

1. Scans all commits across all branches for lines matching the pattern
2. Shows how many commits will be modified
3. Rewrites commit messages via `git-filter-repo --message-callback`
4. Commits, file contents, diffs, tags — everything else stays intact

## After rewriting a shared repository

```bash
git push --force --all
git push --force --tags
```

> **Warning**: This rewrites git history. All commit hashes change.
> Anyone with a clone will need to re-clone or reset.

## Default pattern

Strips any line matching:

```
Co-Authored-By: ...Claude...
```

This covers all known Claude model signatures:
- `Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>`
- `Co-Authored-By: Claude <noreply@anthropic.com>`
- `Co-Authored-By: claude-sonnet-4-20250514 <noreply@anthropic.com>`
- Any future variant containing "Claude" or "claude"

## Running tests

```bash
.venv/bin/python -m pytest tests/ -v
```

## License

MIT
