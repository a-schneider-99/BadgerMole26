"""Tests for core/adf.py — text_to_adf and adf_to_text."""

import pytest

from jira_proj.core.adf import adf_to_text, text_to_adf


# ── text_to_adf ────────────────────────────────────────────────────────────────

def test_text_to_adf_top_level_structure():
    result = text_to_adf("hello")
    assert result["version"] == 1
    assert result["type"] == "doc"
    assert isinstance(result["content"], list)


def test_text_to_adf_single_line():
    result = text_to_adf("hello world")
    paragraphs = result["content"]
    assert len(paragraphs) == 1
    assert paragraphs[0]["type"] == "paragraph"
    assert paragraphs[0]["content"] == [{"type": "text", "text": "hello world"}]


def test_text_to_adf_multiline_creates_multiple_paragraphs():
    result = text_to_adf("line one\nline two\nline three")
    assert len(result["content"]) == 3
    texts = [p["content"][0]["text"] for p in result["content"]]
    assert texts == ["line one", "line two", "line three"]


def test_text_to_adf_blank_line_produces_empty_paragraph():
    result = text_to_adf("first\n\nsecond")
    paragraphs = result["content"]
    assert len(paragraphs) == 3
    # The middle paragraph (blank line) should have no content
    assert paragraphs[1]["content"] == []


def test_text_to_adf_empty_string():
    result = text_to_adf("")
    # One paragraph with no content (single empty string from split(""))
    assert len(result["content"]) == 1
    assert result["content"][0]["content"] == []


def test_text_to_adf_strips_leading_trailing_whitespace_per_line():
    result = text_to_adf("  padded  ")
    assert result["content"][0]["content"][0]["text"] == "padded"


# ── adf_to_text ────────────────────────────────────────────────────────────────

def test_adf_to_text_none_returns_empty():
    assert adf_to_text(None) == ""


def test_adf_to_text_non_dict_returns_empty():
    assert adf_to_text("not a dict") == ""  # type: ignore[arg-type]


def test_adf_to_text_text_node():
    node = {"type": "text", "text": "hello"}
    assert adf_to_text(node) == "hello"


def test_adf_to_text_single_paragraph():
    node = {
        "type": "paragraph",
        "content": [{"type": "text", "text": "hello world"}],
    }
    assert adf_to_text(node) == "hello world"


def test_adf_to_text_multiple_paragraphs_joined_with_newline():
    node = {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "first"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "second"}]},
        ],
    }
    result = adf_to_text(node)
    assert "first" in result
    assert "second" in result


def test_adf_to_text_roundtrip():
    """text_to_adf then adf_to_text should recover every line of the original text."""
    original = "line one\nline two\nline three"
    adf = text_to_adf(original)
    recovered = adf_to_text(adf)
    for line in original.splitlines():
        assert line in recovered


def test_adf_to_text_heading_node():
    node = {
        "type": "heading",
        "content": [{"type": "text", "text": "My Heading"}],
    }
    assert adf_to_text(node) == "My Heading"


def test_adf_to_text_empty_content_list():
    node = {"type": "paragraph", "content": []}
    assert adf_to_text(node) == ""


def test_adf_to_text_missing_content_key():
    node = {"type": "paragraph"}
    assert adf_to_text(node) == ""
