"""Tests for pure regex/string extraction functions in integrations/ghe.py."""

import pytest

from jira_proj.integrations.ghe import (
    extract_gh_number_from_summary,
    extract_gh_number_from_text,
    extract_jira_key_from_gh_title,
    is_noise_comment,
)


# ── extract_gh_number_from_summary ────────────────────────────────────────────

def test_extract_gh_number_from_summary_present():
    assert extract_gh_number_from_summary("Fix login timeout [#42]") == 42


def test_extract_gh_number_from_summary_absent():
    assert extract_gh_number_from_summary("Fix login timeout") is None


def test_extract_gh_number_from_summary_not_at_end():
    """[#NNN] must be at the end — a mid-string occurrence should not match."""
    assert extract_gh_number_from_summary("[#42] Fix login timeout") is None


def test_extract_gh_number_from_summary_trailing_whitespace():
    """Leading/trailing whitespace on the summary is stripped before matching."""
    assert extract_gh_number_from_summary("Fix login timeout [#42]  ") == 42


def test_extract_gh_number_from_summary_multidigit():
    assert extract_gh_number_from_summary("Some issue [#1234]") == 1234


# ── extract_jira_key_from_gh_title ───────────────────────────────────────────

def test_extract_jira_key_present():
    assert extract_jira_key_from_gh_title("Fix null pointer [PROJ-42]") == "PROJ-42"


def test_extract_jira_key_absent():
    assert extract_jira_key_from_gh_title("Fix null pointer") is None


def test_extract_jira_key_not_at_end():
    assert extract_jira_key_from_gh_title("[PROJ-42] Fix null pointer") is None


def test_extract_jira_key_trailing_whitespace():
    assert extract_jira_key_from_gh_title("Fix null pointer [PROJ-42]  ") == "PROJ-42"


def test_extract_jira_key_alphanumeric_project():
    """Project keys can contain digits after the first letter."""
    assert extract_jira_key_from_gh_title("Some title [ABC123-7]") == "ABC123-7"


def test_extract_jira_key_lowercase_not_matched():
    """Jira keys are uppercase — lowercase brackets should not match."""
    assert extract_jira_key_from_gh_title("Some title [proj-42]") is None


# ── extract_gh_number_from_text ──────────────────────────────────────────────

def test_extract_from_text_full_url():
    text = "See https://github.ibm.com/DataStage/tracker/issues/99 for details"
    assert extract_gh_number_from_text(text) == 99


def test_extract_from_text_bracket_crosslink():
    text = "Linked to [#55] in the description"
    assert extract_gh_number_from_text(text) == 55


def test_extract_from_text_standalone_hash():
    text = "Closes #77 when merged"
    assert extract_gh_number_from_text(text) == 77


def test_extract_from_text_url_takes_priority_over_bracket():
    """Full URL match should win over a bare [#NNN] in the same text."""
    text = "URL https://github.ibm.com/DataStage/tracker/issues/10 and also [#20]"
    assert extract_gh_number_from_text(text) == 10


def test_extract_from_text_none_when_no_match():
    assert extract_gh_number_from_text("Nothing relevant here") is None


def test_extract_from_text_standalone_hash_at_start():
    assert extract_gh_number_from_text("#123 is the issue") == 123


def test_extract_from_text_hash_inside_word_not_matched():
    """A hash immediately inside a word (e.g. 'abc#123xyz') should not be matched
    as a standalone reference."""
    assert extract_gh_number_from_text("abc#123xyz") is None


# ── is_noise_comment ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("body", [
    "Bot: mandatory labels are missing",
    "Warning: missing label on this issue",
    "Alert: This PR has missing labels",
    "ALERT: mandatory labels required",
])
def test_is_noise_comment_true(body):
    assert is_noise_comment(body) is True


@pytest.mark.parametrize("body", [
    "This looks good to me",
    "Fixed in the latest commit",
    "Please review when you get a chance",
    "",
])
def test_is_noise_comment_false(body):
    assert is_noise_comment(body) is False
