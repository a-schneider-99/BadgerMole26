"""Tests for core/dates.py — parse_due_date."""

from datetime import date, timedelta
from unittest.mock import patch

import pytest

from jira_proj.core.dates import parse_due_date


# ── helpers ────────────────────────────────────────────────────────────────────

def _today() -> date:
    return date.today()


# ── shortcuts ──────────────────────────────────────────────────────────────────

def test_today():
    assert parse_due_date("today") == _today().isoformat()


def test_today_case_insensitive():
    assert parse_due_date("TODAY") == _today().isoformat()


def test_tomorrow():
    assert parse_due_date("tomorrow") == (_today() + timedelta(days=1)).isoformat()


# ── "this <weekday>" ───────────────────────────────────────────────────────────

def test_this_weekday_future():
    """'this friday' when today is Monday should return the Friday of this week."""
    monday = date(2025, 6, 2)  # a known Monday
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = monday
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("this friday")
    assert result == "2025-06-06"


def test_this_weekday_is_today():
    """'this monday' when today IS Monday should return today."""
    monday = date(2025, 6, 2)
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = monday
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("this monday")
    assert result == "2025-06-02"


# ── "next <weekday>" ──────────────────────────────────────────────────────────

def test_next_weekday_future():
    """'next friday' when today is Monday should return the Friday of this week."""
    monday = date(2025, 6, 2)
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = monday
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("next friday")
    assert result == "2025-06-06"


def test_next_weekday_never_today():
    """'next friday' when today IS Friday should return next week's Friday, not today."""
    friday = date(2025, 6, 6)  # a known Friday
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = friday
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("next friday")
    assert result == "2025-06-13"


def test_next_weekday_case_insensitive():
    monday = date(2025, 6, 2)
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = monday
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        assert parse_due_date("Next Friday") == "2025-06-06"


# ── absolute formats ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("2025-12-01", "2025-12-01"),
    ("01/12/2025", "2025-12-01"),   # DD/MM/YYYY → 1 Dec 2025
    ("12/01/2025", "2025-01-12"),   # DD/MM/YYYY takes precedence → 12 Jan 2025
    ("Dec 1 2025", "2025-12-01"),
    ("1 Dec 2025", "2025-12-01"),
    ("December 1 2025", "2025-12-01"),
    ("1 December 2025", "2025-12-01"),
])
def test_absolute_formats(raw, expected):
    assert parse_due_date(raw) == expected


# ── year-less formats roll over to next year when the date has already passed ──

def test_yearless_past_rolls_to_next_year():
    """'Jan 1' when today is March should resolve to next year's Jan 1."""
    today = date(2025, 3, 15)
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = today
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("Jan 1")
    assert result == "2026-01-01"


def test_yearless_future_stays_this_year():
    """'Dec 1' when today is March should resolve to this year's Dec 1."""
    today = date(2025, 3, 15)
    with patch("jira_proj.core.dates.date") as mock_date:
        mock_date.today.return_value = today
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        result = parse_due_date("Dec 1")
    assert result == "2025-12-01"


# ── whitespace normalisation ───────────────────────────────────────────────────

def test_extra_whitespace_is_normalised():
    assert parse_due_date("  2025-12-01  ") == "2025-12-01"


# ── invalid input returns None ─────────────────────────────────────────────────

def test_invalid_input_returns_none():
    assert parse_due_date("not a date") is None


def test_empty_string_returns_none():
    assert parse_due_date("") is None
