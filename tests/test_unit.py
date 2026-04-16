"""Unit tests for pattern matching and message stripping."""

import re

import pytest

from claude_coauthor_remover import DEFAULT_PATTERN, strip_coauthored


# ---------------------------------------------------------------------------
# strip_coauthored: basic cases
# ---------------------------------------------------------------------------

class TestStripCoauthored:
    """Test the pure message-stripping function."""

    def test_strips_claude_opus_line(self):
        msg = "Add feature\n\nCo-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Co-Authored-By" not in result
        assert result.strip() == "Add feature"

    def test_strips_plain_claude_line(self):
        msg = "Fix bug\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Co-Authored-By" not in result
        assert result.strip() == "Fix bug"

    def test_strips_lowercase_claude(self):
        msg = "Fix bug\n\nCo-authored-by: claude-sonnet <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "claude-sonnet" not in result
        assert "noreply@anthropic" not in result
        assert result.strip() == "Fix bug"

    def test_preserves_human_coauthor(self):
        msg = (
            "Add feature\n\n"
            "Co-Authored-By: Alice <alice@example.com>\n"
        )
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Alice" in result
        assert "Co-Authored-By: Alice" in result

    def test_preserves_body_text(self):
        msg = (
            "Add feature 2\n\n"
            "Some description here.\n\n"
            "Co-Authored-By: Claude <noreply@anthropic.com>\n"
        )
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Some description here." in result
        assert "Co-Authored-By" not in result

    def test_no_match_returns_original(self):
        msg = "Just a normal commit\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert result == msg

    def test_empty_message(self):
        result = strip_coauthored("\n", DEFAULT_PATTERN)
        assert result == "\n"

    def test_only_coauthor_line(self):
        msg = "Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert result.strip() == ""

    def test_multiple_coauthor_lines(self):
        msg = (
            "Big commit\n\n"
            "Co-Authored-By: Claude <noreply@anthropic.com>\n"
            "Co-Authored-By: claude-haiku <noreply@anthropic.com>\n"
        )
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Co-Authored-By" not in result
        assert result.strip() == "Big commit"

    def test_mixed_human_and_claude_coauthors(self):
        msg = (
            "Commit\n\n"
            "Co-Authored-By: Alice <alice@example.com>\n"
            "Co-Authored-By: Claude <noreply@anthropic.com>\n"
            "Co-Authored-By: Bob <bob@example.com>\n"
        )
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Alice" in result
        assert "Bob" in result
        assert "Claude" not in result

    def test_indented_coauthor_line(self):
        msg = "Commit\n\n  Co-Authored-By: Claude <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        assert "Co-Authored-By" not in result

    def test_trailing_newline_cleanup(self):
        msg = (
            "Commit\n\n"
            "Description.\n\n\n\n\n"
            "Co-Authored-By: Claude <noreply@anthropic.com>\n"
        )
        result = strip_coauthored(msg, DEFAULT_PATTERN)
        # Should not have excessive blank lines
        assert "\n\n\n" not in result

    def test_custom_pattern(self):
        pattern = re.compile(r"Co-Authored-By:.*anthropic", re.IGNORECASE)
        msg = "Commit\n\nCo-Authored-By: Someone <noreply@anthropic.com>\n"
        result = strip_coauthored(msg, pattern)
        assert "Co-Authored-By" not in result

    def test_custom_pattern_does_not_affect_others(self):
        pattern = re.compile(r"Co-Authored-By:.*anthropic", re.IGNORECASE)
        msg = "Commit\n\nCo-Authored-By: Alice <alice@example.com>\n"
        result = strip_coauthored(msg, pattern)
        assert "Alice" in result


# ---------------------------------------------------------------------------
# DEFAULT_PATTERN matching
# ---------------------------------------------------------------------------

class TestDefaultPattern:
    """Test the compiled default regex directly."""

    @pytest.mark.parametrize("line", [
        "Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>",
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "Co-authored-by: claude-sonnet-4-20250514 <noreply@anthropic.com>",
        "  Co-Authored-By: Claude Haiku <noreply@anthropic.com>",
    ])
    def test_matches_claude_variants(self, line):
        assert DEFAULT_PATTERN.search(line), f"Should match: {line}"

    @pytest.mark.parametrize("line", [
        "Co-Authored-By: Alice <alice@example.com>",
        "Co-Authored-By: Bob <bob@company.com>",
        "Just some text about claude the AI",
        "Reviewed-by: Claude Smith",
    ])
    def test_does_not_match_non_claude(self, line):
        assert not DEFAULT_PATTERN.search(line), f"Should not match: {line}"
