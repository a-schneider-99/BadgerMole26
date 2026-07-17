"""core/dates.py — Flexible human-friendly date parsing for Jira due dates."""

from datetime import date, timedelta

_DATE_FORMATS = [
    "%Y-%m-%d",   # 2025-12-01
    "%d/%m/%Y",   # 01/12/2025
    "%m/%d/%Y",   # 12/01/2025
    "%d-%m-%Y",   # 01-12-2025
    "%b %d %Y",   # Dec 01 2025
    "%d %b %Y",   # 01 Dec 2025
    "%b %d",      # Dec 01  (current/next year)
    "%d %b",      # 01 Dec  (current/next year)
    "%B %d %Y",   # December 01 2025
    "%d %B %Y",   # 01 December 2025
    "%B %d",      # December 01
    "%d %B",      # 01 December
]

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_due_date(raw: str) -> str | None:
    """Parse flexible date input into YYYY-MM-DD.

    Accepts natural-language shortcuts ('today', 'tomorrow', 'next Friday',
    'this Friday') as well as all common numeric and abbreviated formats.
    Returns None and prints an error if the input cannot be understood.
    """
    import time as _time
    from .ui import red

    s = raw.strip().lower()
    today = date.today()

    if s == "today":
        return today.isoformat()
    if s == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    if s.startswith("next "):
        day_name = s[5:].strip()
        if day_name in _WEEKDAYS:
            target_wd = _WEEKDAYS.index(day_name)
            days_ahead = (target_wd - today.weekday() + 7) % 7 or 7
            return (today + timedelta(days=days_ahead)).isoformat()
    if s.startswith("this "):
        day_name = s[5:].strip()
        if day_name in _WEEKDAYS:
            target_wd = _WEEKDAYS.index(day_name)
            days_ahead = (target_wd - today.weekday()) % 7
            return (today + timedelta(days=days_ahead)).isoformat()

    # Normalise multiple spaces before trying format strings
    s = " ".join(raw.strip().split())

    for fmt in _DATE_FORMATS:
        try:
            parsed = date(*_time.strptime(s, fmt)[:3])
            # For year-less formats, roll to next year if the date is already past
            if "%Y" not in fmt and "%y" not in fmt:
                if parsed.replace(year=today.year) < today:
                    parsed = parsed.replace(year=today.year + 1)
                else:
                    parsed = parsed.replace(year=today.year)
            return parsed.isoformat()
        except (ValueError, OverflowError):
            continue

    print(red(
        f"\n  ✗ Could not parse date: '{raw}'\n"
        "    Accepted formats: YYYY-MM-DD, DD/MM/YYYY, MM/DD/YYYY,\n"
        "    'Dec 1', '1 Dec', 'December 1', 'today', 'tomorrow',\n"
        "    'this Friday' (this week), 'next Friday' (always future)\n"
    ))
    return None
