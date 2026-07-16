#!/usr/bin/env python3
"""
jira.py — Interactive Jira CLI for viewing, updating, and creating issues.

Usage (with shell alias `ticket`):
    ticket view            # look up an issue or browse/filter
    ticket update          # edit fields and/or add a comment
    ticket create          # create a new issue
    ticket git-convert     # import a GHE tracker issue as a new Jira issue

Required environment variables:
    JIRA_BASE_URL    e.g. https://yourcompany.atlassian.net
    JIRA_EMAIL       your Atlassian account email
    JIRA_API_TOKEN   your Jira API token (generated at id.atlassian.com)

Optional environment variables:
    GITHUB_TOKEN     Personal access token for private GitHub repos
"""

import base64
import csv
import json
import os
import sys
from datetime import date, timedelta
from urllib.parse import urlencode

import requests

# ── ANSI helpers ──────────────────────────────────────────────────────────────

def colour(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"

def bold(text: str)    -> str: return colour(text, "1")
def green(text: str)   -> str: return colour(text, "32")
def yellow(text: str)  -> str: return colour(text, "33")
def red(text: str)     -> str: return colour(text, "31")
def cyan(text: str)    -> str: return colour(text, "36")
def muted(text: str)   -> str: return colour(text, "90")

def divider() -> None:
    print(muted("─" * 60))

def prompt(label: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    value = input(f"  {bold('▶')} {label}{hint}: ").strip()
    return value if value else default

def confirm(question: str) -> bool:
    ans = input(f"\n  {bold('?')} {question} [y/N]: ").strip().lower()
    return ans in ("y", "yes")

def prompt_multiline(label: str) -> str:
    """Prompt for multi-line input; blank line finishes entry."""
    print(f"  {bold('▶')} {label} (blank line to finish):")
    lines = []
    while True:
        line = input("    ")
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)

# ── ADF helpers ───────────────────────────────────────────────────────────────

def text_to_adf(text: str) -> dict:
    """Convert a plain-text string (may contain newlines) to minimal ADF."""
    paragraphs = []
    for para in text.split("\n"):
        para = para.strip()
        content = [{"type": "text", "text": para}] if para else []
        paragraphs.append({"type": "paragraph", "content": content})
    return {"version": 1, "type": "doc", "content": paragraphs}

def adf_to_text(node: dict | None, depth: int = 0) -> str:
    """Recursively extract plain text from an ADF node."""
    if not node or not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("text", "")
    parts = []
    for child in node.get("content", []):
        parts.append(adf_to_text(child, depth + 1))
    sep = "\n" if node.get("type") in ("paragraph", "heading", "listItem") else ""
    return sep.join(parts)

# ── Environment & auth ────────────────────────────────────────────────────────

def load_env() -> tuple[str, str, str]:
    """Read and validate required env vars. Exits with an error if any are missing."""
    missing = []
    base_url = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
    email    = os.environ.get("JIRA_EMAIL", "")
    token    = os.environ.get("JIRA_API_TOKEN", "")

    if not base_url: missing.append("JIRA_BASE_URL")
    if not email:    missing.append("JIRA_EMAIL")
    if not token:    missing.append("JIRA_API_TOKEN")

    if missing:
        print(red(f"\n  ✗ Missing required environment variable(s): {', '.join(missing)}"))
        print(muted("    Set them in your shell profile or a .env file and try again.\n"))
        sys.exit(1)

    return base_url, email, token

# ── JiraClient ────────────────────────────────────────────────────────────────

class JiraClient:
    def __init__(self, base_url: str, email: str, token: str) -> None:
        self.api_base = f"{base_url}/rest/api/3"
        raw = f"{email}:{token}".encode()
        self.auth_header = {"Authorization": f"Basic {base64.b64encode(raw).decode()}"}

    def _headers(self, extra: dict | None = None) -> dict:
        h = {**self.auth_header, "Accept": "application/json"}
        if extra:
            h.update(extra)
        return h

    def _raise_for_status(self, resp: requests.Response, context: str = "") -> None:
        if not resp.ok:
            try:
                detail = resp.json()
                msgs = detail.get("errorMessages", []) or []
                errs = detail.get("errors", {})
                if errs:
                    msgs += [f"{k}: {v}" for k, v in errs.items()]
                msg = "; ".join(msgs) if msgs else resp.text[:200]
            except Exception:
                msg = resp.text[:200]
            label = f" ({context})" if context else ""
            print(red(f"\n  ✗ Jira API error {resp.status_code}{label}: {msg}\n"))
            sys.exit(1)

    def get(self, path: str, params: dict | None = None) -> dict | list:
        url = f"{self.api_base}{path}"
        resp = requests.get(url, headers=self._headers(), params=params)
        self._raise_for_status(resp, path)
        return resp.json()

    def post(self, path: str, body: dict) -> dict:
        url = f"{self.api_base}{path}"
        resp = requests.post(
            url,
            headers=self._headers({"Content-Type": "application/json"}),
            data=json.dumps(body),
        )
        self._raise_for_status(resp, path)
        return resp.json() if resp.content else {}

    def put(self, path: str, body: dict) -> None:
        url = f"{self.api_base}{path}"
        resp = requests.put(
            url,
            headers=self._headers({"Content-Type": "application/json"}),
            data=json.dumps(body),
        )
        self._raise_for_status(resp, path)

# ── Issue renderer ────────────────────────────────────────────────────────────

def render_issue(issue: dict) -> None:
    """Print a formatted summary card for a Jira issue."""
    fields = issue.get("fields", {})
    key     = issue.get("key", "?")
    summary = fields.get("summary", "(no summary)")

    status   = (fields.get("status") or {}).get("name", "—")
    priority = (fields.get("priority") or {}).get("name", "—")
    assignee_obj = fields.get("assignee") or {}
    assignee = assignee_obj.get("displayName", "Unassigned")
    reporter_obj = fields.get("reporter") or {}
    reporter = reporter_obj.get("displayName", "—")

    print()
    divider()
    print(f"  {bold(cyan(key))}  {bold(summary)}")
    divider()
    print(f"  {'Status':<12} {yellow(status)}")
    print(f"  {'Priority':<12} {priority}")
    print(f"  {'Assignee':<12} {assignee}")
    print(f"  {'Reporter':<12} {reporter}")

    # Description
    raw_desc = fields.get("description")
    if raw_desc:
        desc_text = adf_to_text(raw_desc).strip()
        if desc_text:
            print()
            print(f"  {bold('Description')}")
            lines = desc_text.splitlines()
            for line in lines[:40]:
                print(f"    {line}")
            if len(lines) > 40:
                print(muted(f"    … ({len(lines) - 40} more lines)"))

    # Comments (most recent 5)
    comments = (fields.get("comment") or {}).get("comments", [])
    if comments:
        print()
        print(f"  {bold('Comments')} {muted(f'(showing {min(5, len(comments))} of {len(comments)})')}")
        for c in comments[-5:]:
            author = (c.get("author") or {}).get("displayName", "?")
            created = c.get("created", "")[:10]
            body_text = adf_to_text(c.get("body")).strip()
            print()
            print(f"    {bold(author)} {muted(created)}")
            for line in body_text.splitlines()[:10]:
                print(f"      {line}")

    divider()

# ── Date parsing ──────────────────────────────────────────────────────────────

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
    """
    Parse flexible date input into YYYY-MM-DD.
    Returns None and prints an error if the input cannot be understood.
    """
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
            days_ahead = (target_wd - today.weekday() + 7) % 7 or 7  # always ≥1 day ahead
            return (today + timedelta(days=days_ahead)).isoformat()
    if s.startswith("this "):
        day_name = s[5:].strip()
        if day_name in _WEEKDAYS:
            target_wd = _WEEKDAYS.index(day_name)
            days_ahead = (target_wd - today.weekday()) % 7  # 0 if today is that weekday
            return (today + timedelta(days=days_ahead)).isoformat()

    # Normalise multiple spaces
    s = " ".join(raw.strip().split())

    for fmt in _DATE_FORMATS:
        try:
            parsed = date(*__import__("time").strptime(s, fmt)[:3])
            # For year-less formats, roll to next year if date is already past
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

# ── view command ──────────────────────────────────────────────────────────────

def cmd_view(client: JiraClient) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║          Jira — View Issues          ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    print()
    divider()
    print(bold("  How would you like to find issues?"))
    divider()
    print(f"    {bold('1')}.  Look up a single issue by key")
    print(f"    {bold('2')}.  Browse / filter a project or user's issues")
    print()

    while True:
        choice = prompt("Enter number")
        if choice in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    if choice == "1":
        _view_by_key(client)
    else:
        _view_browse(client)


def _prompt_issue_key() -> str:
    """Prompt until the user enters a non-empty issue key. Returns the key uppercased."""
    while True:
        key = prompt("Issue key (e.g. PROJ-123)").upper()
        if key:
            return key
        print(red("  ✗ Issue key cannot be empty."))


def _browse_issues(
    client: JiraClient,
    action_label: str = "view",
    multi: bool = False,
) -> str | list[str] | None:
    """
    Browse/filter issues via JQL and let the user pick one (or many).
    multi=False  → returns a single key string, or None.
    multi=True   → returns a list of key strings (may be empty list), or None on no results.
    """
    print()
    divider()
    print(bold("  Browse / filter issues"))
    divider()
    print(muted("  Leave blank to skip a filter.\n"))

    project  = prompt("Project key (e.g. PROJ)").upper()
    assignee = prompt("Assignee (email, display name, or 'me' for yourself)")

    jql_parts = []
    if project:
        jql_parts.append(f"project = {project}")
    if assignee:
        if assignee.lower() == "me":
            jql_parts.append("assignee = currentUser()")
        else:
            jql_parts.append(f"assignee in membersOf(\"{assignee}\") OR assignee = \"{assignee}\"")
    jql_parts.append("ORDER BY updated DESC")
    jql = " AND ".join(jql_parts[:-1]) + " " + jql_parts[-1] if len(jql_parts) > 1 else jql_parts[0]

    print(muted("\n  Searching…"))
    data = client.post("/search/jql", {
        "jql": jql,
        "fields": ["summary", "status", "priority", "assignee", "reporter", "description", "comment"],
        "maxResults": 25,
    })

    issues = data.get("issues", [])
    total  = data.get("total", 0)

    if not issues:
        print()
        divider()
        print(bold(red("  ✗ No issues found matching your filters.")))
        divider()
        print()
        return None

    print()
    divider()
    print(bold(f"  {len(issues)} issue{'s' if len(issues) != 1 else ''} found") +
          (f"  {muted(f'(showing {len(issues)} of {total})')}" if total > len(issues) else ""))
    divider()
    print()

    for i, issue in enumerate(issues, start=1):
        fields  = issue.get("fields", {})
        status  = (fields.get("status") or {}).get("name", "—")
        summary = fields.get("summary", "(no summary)")
        print(f"    {bold(str(i))}.  {cyan(issue['key'])}  {muted(f'[{status}]')}  {summary}")

    if total > len(issues):
        print(yellow(f"\n  ⚠  {total - len(issues)} more issue(s) not shown — narrow your filters."))

    print()
    if multi:
        while True:
            raw = prompt(f"Enter numbers to {action_label} (comma-separated, or 0 for all)")
            if raw.strip() == "0":
                return [iss["key"] for iss in issues]
            indices = [p.strip() for p in raw.split(",")]
            if all(p.isdigit() and 1 <= int(p) <= len(issues) for p in indices if p):
                return [issues[int(p) - 1]["key"] for p in indices if p]
            print(red(f"  ✗ Enter comma-separated numbers between 1 and {len(issues)}, or 0 for all."))
    else:
        while True:
            raw = prompt(f"Select an issue to {action_label} (1–{len(issues)}), or 0 to view all")
            if raw.strip() == "0":
                return [iss["key"] for iss in issues]
            if raw.isdigit() and 1 <= int(raw) <= len(issues):
                return issues[int(raw) - 1]["key"]
            print(red(f"  ✗ Please enter a number between 0 and {len(issues)}."))


def _view_by_key(client: JiraClient) -> None:
    print()
    divider()
    print(bold("  Look up issue by key"))
    divider()

    key = _prompt_issue_key()
    print(muted("\n  Fetching…"))
    issue = client.get(f"/issue/{key}", params={"fields": "summary,status,priority,assignee,reporter,description,comment"})
    render_issue(issue)


def _view_browse(client: JiraClient) -> None:
    result = _browse_issues(client, action_label="view")
    if not result:
        return
    keys = result if isinstance(result, list) else [result]
    for key in keys:
        print(muted("\n  Fetching…"))
        issue = client.get(f"/issue/{key}", params={"fields": "summary,status,priority,assignee,reporter,description,comment"})
        render_issue(issue)

# ── update command ────────────────────────────────────────────────────────────

def fetch_priorities(client: "JiraClient") -> list[dict]:
    """Return the list of priority objects from the Jira instance."""
    data = client.get("/priority")
    return data if isinstance(data, list) else []

def cmd_update(client: JiraClient) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║         Jira — Update Issue          ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    print()
    divider()
    print(bold("  Step 1 — Select issue to update"))
    divider()
    print(f"    {bold('1')}.  Enter issue key directly")
    print(f"    {bold('2')}.  Browse / filter a project or user's issues")
    print()

    while True:
        choice = prompt("Enter number")
        if choice in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    if choice == "1":
        print()
        key = _prompt_issue_key()
    else:
        key = _browse_issues(client, action_label="update")
        if not key:
            return  # no results found — already printed a message

    print(muted("\n  Fetching…"))
    issue = client.get(f"/issue/{key}", params={"fields": "summary,status,priority,assignee,reporter,description,comment"})
    render_issue(issue)

    # Collect pending changes
    field_changes: dict = {}
    change_labels: dict[str, str] = {}   # human-readable display value per field
    pending_transition: dict | None = None
    pending_comment: str | None = None

    EDIT_MENU = [
        "Summary",
        "Description",
        "Assignee",
        "Priority",
        "Due date",
        "Status (transition)",
        "Add comment",
        "Done — apply changes",
    ]

    while True:
        print()
        divider()
        print(bold("  What would you like to change?"))
        divider()
        for i, label in enumerate(EDIT_MENU, start=1):
            pending_flag = ""
            if label == "Summary"           and "summary" in field_changes:       pending_flag = green("  ✓ pending")
            if label == "Description"       and "description" in field_changes:   pending_flag = green("  ✓ pending")
            if label == "Assignee"          and "assignee" in field_changes:      pending_flag = green("  ✓ pending")
            if label == "Priority"          and "priority" in field_changes:      pending_flag = green("  ✓ pending")
            if label == "Due date"          and "duedate" in field_changes:       pending_flag = green("  ✓ pending")
            if label == "Status (transition)" and pending_transition:             pending_flag = green("  ✓ pending")
            if label == "Add comment"       and pending_comment:                  pending_flag = green("  ✓ pending")
            print(f"    {bold(str(i))}.  {label}{pending_flag}")
        print()

        while True:
            raw = prompt("Enter number")
            if raw.isdigit() and 1 <= int(raw) <= len(EDIT_MENU):
                break
            print(red(f"  ✗ Please enter a number between 1 and {len(EDIT_MENU)}."))

        choice_idx = int(raw) - 1

        if choice_idx == 0:  # Summary
            new_val = prompt("New summary")
            if new_val:
                field_changes["summary"] = new_val
                change_labels["summary"] = new_val
                print(green("  ✓ Summary staged."))

        elif choice_idx == 1:  # Description
            print()
            new_val = prompt_multiline("New description")
            if new_val.strip():
                field_changes["description"] = text_to_adf(new_val)
                preview_lines = new_val.splitlines()
                preview = preview_lines[0][:80] + ("…" if len(preview_lines[0]) > 80 or len(preview_lines) > 1 else "")
                change_labels["description"] = preview
                print(green("  ✓ Description staged."))

        elif choice_idx == 2:  # Assignee
            query = prompt("Search by email or display name")
            if query:
                users_data = client.get("/user/search", params={"query": query, "maxResults": 10})
                users = users_data if isinstance(users_data, list) else []
                if not users:
                    print(yellow("  ⚠ No users found."))
                else:
                    print()
                    for i, u in enumerate(users, start=1):
                        print(f"    {bold(str(i))}.  {u.get('displayName', '?')}  {muted(u.get('emailAddress', ''))}")
                    print()
                    while True:
                        idx = prompt(f"Select user (1–{len(users)})")
                        if idx.isdigit() and 1 <= int(idx) <= len(users):
                            selected = users[int(idx) - 1]
                            field_changes["assignee"] = {"accountId": selected["accountId"]}
                            change_labels["assignee"] = selected.get("displayName", selected["accountId"])
                            print(green(f"  ✓ Assignee staged: {selected.get('displayName')}"))
                            break
                        print(red(f"  ✗ Please enter a number between 1 and {len(users)}."))

        elif choice_idx == 3:  # Priority
            priorities = fetch_priorities(client)
            if not priorities:
                print(yellow("  ⚠ Could not fetch priorities — skipping."))
            else:
                print()
                for i, p in enumerate(priorities, start=1):
                    print(f"    {bold(str(i))}.  {p['name']}")
                print()
                while True:
                    idx = prompt(f"Select priority (1–{len(priorities)})")
                    if idx.isdigit() and 1 <= int(idx) <= len(priorities):
                        chosen_p = priorities[int(idx) - 1]
                        field_changes["priority"] = {"name": chosen_p["name"]}
                        change_labels["priority"] = chosen_p["name"]
                        print(green(f"  ✓ Priority staged: {chosen_p['name']}"))
                        break
                    print(red(f"  ✗ Please enter a number between 1 and {len(priorities)}."))

        elif choice_idx == 4:  # Due date
            while True:
                raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01')")
                if not raw_date.strip():
                    break  # skipped
                parsed = parse_due_date(raw_date)
                if parsed:
                    field_changes["duedate"] = parsed
                    change_labels["duedate"] = parsed
                    print(green(f"  ✓ Due date staged: {parsed}"))
                    break

        elif choice_idx == 5:  # Status transition
            print(muted("\n  Fetching available transitions…"))
            trans_data = client.get(f"/issue/{key}/transitions")
            transitions = trans_data.get("transitions", [])
            if not transitions:
                print(yellow("  ⚠ No transitions available for this issue."))
            else:
                print()
                for i, t in enumerate(transitions, start=1):
                    print(f"    {bold(str(i))}.  {t['name']}")
                print()
                while True:
                    idx = prompt(f"Select transition (1–{len(transitions)})")
                    if idx.isdigit() and 1 <= int(idx) <= len(transitions):
                        pending_transition = transitions[int(idx) - 1]
                        print(green(f"  ✓ Transition staged: {pending_transition['name']}"))
                        break
                    print(red(f"  ✗ Please enter a number between 1 and {len(transitions)}."))

        elif choice_idx == 6:  # Add comment
            print()
            new_comment = prompt_multiline("Comment text")
            if new_comment.strip():
                pending_comment = new_comment
                print(green("  ✓ Comment staged."))

        elif choice_idx == 7:  # Done
            break

    # Nothing staged?
    has_changes = bool(field_changes) or pending_transition or pending_comment
    if not has_changes:
        print(yellow("\n  ⚠ No changes staged. Nothing to apply."))
        return

    # Summary of pending changes
    FIELD_LABELS = {
        "summary":     "Summary",
        "description": "Description",
        "assignee":    "Assignee",
        "priority":    "Priority",
        "duedate":     "Due date",
    }
    print()
    divider()
    print(bold("  Pending changes"))
    divider()
    for k, human_label in FIELD_LABELS.items():
        if k in change_labels:
            print(f"  {bold(human_label + ':'):<22} {change_labels[k]}")
    if pending_transition:
        print(f"  {bold('Status:'):<22} → {pending_transition['name']}")
    if pending_comment:
        first_line = pending_comment.splitlines()[0]
        preview = first_line[:80] + ("…" if len(first_line) > 80 or pending_comment.count("\n") > 0 else "")
        print(f"  {bold('Comment:'):<22} {preview}")

    if not confirm(f"Apply these changes to {bold(key)}?"):
        print(yellow("\n  ⚠ Aborted. No changes were applied."))
        return

    # Apply field changes
    if field_changes:
        client.put(f"/issue/{key}", {"fields": field_changes})
        print(green(f"\n  ✓ Fields updated on {key}."))

    # Apply transition
    if pending_transition:
        client.post(f"/issue/{key}/transitions", {"transition": {"id": pending_transition["id"]}})
        print(green(f"  ✓ Status transitioned to '{pending_transition['name']}'."))

    # Apply comment
    if pending_comment:
        client.post(f"/issue/{key}/comment", {"body": text_to_adf(pending_comment)})
        print(green(f"  ✓ Comment added."))

    print()
    divider()
    print(bold(green(f"  ✓ Done! {key} updated successfully.")))
    divider()
    print()

# ── create command ────────────────────────────────────────────────────────────

def cmd_create(client: JiraClient, base_url: str) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║         Jira — Create Issue          ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    # Step 1: Project key
    print()
    divider()
    print(bold("  Step 1 of 3 — Project"))
    divider()

    while True:
        project_key = prompt("Project key (e.g. PROJ)").upper()
        if project_key:
            break
        print(red("  ✗ Project key cannot be empty."))

    # Step 2: Issue type
    print()
    divider()
    print(bold("  Step 2 of 3 — Issue type"))
    divider()
    print(muted("  Fetching issue types…"))

    meta = client.get(f"/issue/createmeta/{project_key}/issuetypes")
    issue_types = meta.get("issueTypes", [])
    if not issue_types:
        print(red(f"\n  ✗ Project '{project_key}' not found, you lack access, or it has no issue types.\n"))
        sys.exit(1)

    print()
    for i, it in enumerate(issue_types, start=1):
        print(f"    {bold(str(i))}.  {it['name']}")
    print()

    while True:
        raw = prompt(f"Select issue type (1–{len(issue_types)})")
        if raw.isdigit() and 1 <= int(raw) <= len(issue_types):
            selected_type = issue_types[int(raw) - 1]
            print(green(f"\n  ✓ Issue type: {selected_type['name']}\n"))
            break
        print(red(f"  ✗ Please enter a number between 1 and {len(issue_types)}."))

    # Step 3: Summary
    print()
    divider()
    print(bold("  Step 3 of 3 — Required fields"))
    divider()

    while True:
        summary = prompt("Summary (required)")
        if summary:
            break
        print(red("  ✗ Summary cannot be empty."))

    # Optional fields
    print()
    divider()
    print(bold("  Optional fields") + muted("  (press Enter to skip each one)"))
    divider()

    # Description
    print()
    raw_desc = prompt_multiline("Description (blank line to finish, or just press Enter twice to skip)")
    description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None

    # Assignee
    assignee_field: dict | None = None
    assignee_display: str = ""
    assignee_query = prompt("Assignee — email/display name, 'me' to self-assign, or Enter to skip")
    if assignee_query.strip().lower() == "me":
        myself = client.get("/myself")
        assignee_field = {"accountId": myself["accountId"]}
        assignee_display = myself.get("displayName", "me")
        print(green(f"  ✓ Assignee: {assignee_display}"))
    elif assignee_query.strip():
        users_data = client.get("/user/search", params={"query": assignee_query, "maxResults": 10})
        users = users_data if isinstance(users_data, list) else []
        if not users:
            print(yellow("  ⚠ No users found — assignee will be unset."))
        else:
            print()
            for i, u in enumerate(users, start=1):
                print(f"    {bold(str(i))}.  {u.get('displayName', '?')}  {muted(u.get('emailAddress', ''))}")
            print()
            while True:
                idx = prompt(f"Select assignee (1–{len(users)}), or 0 to skip")
                if idx == "0":
                    break
                if idx.isdigit() and 1 <= int(idx) <= len(users):
                    selected_user = users[int(idx) - 1]
                    assignee_field = {"accountId": selected_user["accountId"]}
                    assignee_display = selected_user.get("displayName", "")
                    print(green(f"  ✓ Assignee: {assignee_display}"))
                    break
                print(red(f"  ✗ Please enter a number between 0 and {len(users)}."))

    # Priority
    priority_field: dict | None = None
    priorities = fetch_priorities(client)
    if priorities:
        print()
        print(f"  {bold('▶')} Priority — leave blank to skip, or pick a number:")
        for i, p in enumerate(priorities, start=1):
            print(f"    {bold(str(i))}.  {p['name']}")
        print()
        raw_p = prompt(f"Select priority (1–{len(priorities)}), or Enter to skip")
        if raw_p.isdigit() and 1 <= int(raw_p) <= len(priorities):
            chosen_p = priorities[int(raw_p) - 1]
            priority_field = {"name": chosen_p["name"]}
            print(green(f"  ✓ Priority: {chosen_p['name']}"))

    # Due date
    due_date_val: str | None = None
    print()
    while True:
        raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01'), or Enter to skip")
        if not raw_date.strip():
            break
        parsed_date = parse_due_date(raw_date)
        if parsed_date:
            due_date_val = parsed_date
            print(green(f"  ✓ Due date: {due_date_val}"))
            break

    # Pre-submission summary
    print()
    divider()
    print(bold("  Issue to be created"))
    divider()
    print(f"  {'Project':<12} {cyan(project_key)}")
    print(f"  {'Type':<12} {selected_type['name']}")
    print(f"  {'Summary':<12} {summary}")
    if description_adf:
        preview = raw_desc[:80] + ("…" if len(raw_desc) > 80 else "")
        print(f"  {'Description':<12} {preview}")
    if assignee_field:
        print(f"  {'Assignee':<12} {assignee_display}")
    if priority_field:
        print(f"  {'Priority':<12} {priority_field['name']}")
    if due_date_val:
        print(f"  {'Due date':<12} {due_date_val}")

    if not confirm("Create this issue?"):
        print(yellow("\n  ⚠ Aborted. No issue was created."))
        return

    # Build fields body
    fields: dict = {
        "project":   {"key": project_key},
        "issuetype": {"id": selected_type["id"]},
        "summary":   summary,
    }
    if description_adf:
        fields["description"] = description_adf
    if assignee_field:
        fields["assignee"] = assignee_field
    if priority_field:
        fields["priority"] = priority_field
    if due_date_val:
        fields["duedate"] = due_date_val

    result = client.post("/issue", {"fields": fields})
    new_key = result.get("key", "?")
    issue_url = f"{base_url}/browse/{new_key}"

    print()
    divider()
    print(bold(green(f"  ✓ Created: {new_key}")))
    print(f"  {cyan(issue_url)}")
    divider()
    print()

# ── git-convert command ───────────────────────────────────────────────────────

_GHE_BASE  = "https://github.ibm.com"
_GHE_OWNER = "DataStage"
_GHE_REPO  = "tracker"


import getpass as _getpass


def _load_github_token_from_profile() -> str:
    """Read GITHUB_TOKEN from the managed shell-profile block, if present.
    Sets os.environ["GITHUB_TOKEN"] as a side-effect so subsequent calls
    to os.environ.get() see it without re-reading the file.
    Returns the token string, or "" if not found.
    """
    import re as _re2

    profile = _detect_shell_profile()
    if not profile.exists():
        return ""
    content = profile.read_text(encoding="utf-8")
    start_idx = content.find(_PROFILE_BLOCK_START)
    end_idx   = content.find(_PROFILE_BLOCK_END, start_idx + 1) if start_idx != -1 else -1
    if start_idx == -1 or end_idx == -1:
        return ""
    block = content[start_idx:end_idx + len(_PROFILE_BLOCK_END)]
    m = _re2.search(r'^export GITHUB_TOKEN="?([^"\n]+)"?', block, _re2.MULTILINE)
    if m:
        token = m.group(1).strip()
        os.environ["GITHUB_TOKEN"] = token
        return token
    return ""


def _ghe_headers() -> dict:
    """Build headers for the GitHub Enterprise REST API."""
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "") or _load_github_token_from_profile()
    if token:
        # GitHub Enterprise Server requires the 'token' scheme, not 'Bearer'
        headers["Authorization"] = f"token {token}"
    return headers


# ── GitHub token persistence ──────────────────────────────────────────────────

_PROFILE_BLOCK_START = "# >>> jira-cli setup >>>"
_PROFILE_BLOCK_END   = "# <<< jira-cli setup <<<"
_GH_TOKEN_LINE       = 'export GITHUB_TOKEN='


def _detect_shell_profile() -> "Path":
    from pathlib import Path
    shell = os.environ.get("SHELL", "")
    home  = Path.home()
    if "zsh" in shell:
        return home / ".zshrc"
    profile = home / ".bash_profile"
    return profile if profile.exists() else home / ".bashrc"


def _save_github_token_to_profile(token: str) -> bool:
    """Add or update GITHUB_TOKEN inside the managed jira-cli block.

    Returns True if the profile was updated, False if it was left unchanged
    or if no managed block exists (token is still live in os.environ only).
    """
    import re as _re2
    from pathlib import Path

    profile = _detect_shell_profile()
    if not profile.exists():
        return False

    content = profile.read_text(encoding="utf-8")

    # Locate the managed block using plain string search — avoids regex
    # replacement quirks with special characters in the token value.
    start_idx = content.find(_PROFILE_BLOCK_START)
    end_idx   = content.find(_PROFILE_BLOCK_END, start_idx + 1) if start_idx != -1 else -1
    if start_idx == -1 or end_idx == -1:
        # No managed block — nothing to update
        return False

    # Everything between (and including) the sentinel lines
    block_end_full = end_idx + len(_PROFILE_BLOCK_END)
    block          = content[start_idx:block_end_full]

    new_line = f'export GITHUB_TOKEN="{token}"\n'

    # Replace an existing GITHUB_TOKEN line inside the block, or insert one
    # just before the closing sentinel.
    line_re = _re2.compile(r"^export GITHUB_TOKEN=.*\n?", _re2.MULTILINE)
    if line_re.search(block):
        new_block = line_re.sub(new_line, block)
    else:
        # Insert before the closing sentinel, ensuring a trailing newline
        insert_at = block.rfind(_PROFILE_BLOCK_END)
        new_block = block[:insert_at] + new_line + block[insert_at:]

    if new_block == block:
        return False

    new_content = content[:start_idx] + new_block + content[block_end_full:]
    profile.write_text(new_content, encoding="utf-8")
    return True


def _ghe_request(method: str, url: str, **kwargs) -> requests.Response:
    """Make a GHE API request, prompting for a token on 401 and retrying once."""
    resp = requests.request(method, url, headers=_ghe_headers(), **kwargs)
    if resp.status_code == 401:
        token_was_set = bool(os.environ.get("GITHUB_TOKEN", ""))
        if token_was_set:
            print(red(
                "\n  ✗ GitHub returned 401 — your GITHUB_TOKEN was rejected.\n"
                "    Check that it is valid and has 'repo' scope on github.ibm.com."
            ))
        else:
            print(yellow(
                "\n  ⚠ GitHub requires authentication for this repository."
            ))
        print()
        new_token = _getpass.getpass("  ▶ Enter your github.ibm.com personal access token: ")
        if not new_token.strip():
            raise RuntimeError("No token provided — cannot reach GitHub.")
        new_token = new_token.strip()
        os.environ["GITHUB_TOKEN"] = new_token
        # Retry once with the new token
        resp = requests.request(method, url, headers=_ghe_headers(), **kwargs)
        if resp.status_code == 401:
            raise RuntimeError(
                "GitHub returned 401 again — the token you entered was also rejected.\n"
                "  Check that it is valid and has 'repo' scope on github.ibm.com."
            )
        # Token verified — offer to cache it in the shell profile
        saved = _save_github_token_to_profile(new_token)
        if saved:
            profile = _detect_shell_profile()
            print(green(f"\n  ✓ GITHUB_TOKEN saved to {profile}."))
            print(muted(f"    Run 'source {profile}' to make it permanent in this terminal."))
        else:
            print(muted(
                "\n  ℹ  Token cached for this session only.\n"
                "     To persist it, add the following to your shell profile:\n"
                f"       export GITHUB_TOKEN=\"{new_token}\""
            ))
    return resp


def _ghe_raise(resp: requests.Response, context: str) -> None:
    if resp.status_code == 404:
        raise RuntimeError(f"{context} not found (check your issue number or GITHUB_TOKEN).")
    if not resp.ok:
        raise RuntimeError(f"GitHub API error {resp.status_code}: {resp.text[:200]}")


def _fetch_tracker_issue(number: int) -> dict:
    """Fetch a single issue from DataStage/tracker."""
    url = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{number}"
    resp = _ghe_request("GET", url, timeout=15)
    _ghe_raise(resp, f"Issue #{number}")
    return resp.json()


def _search_tracker_issues_by_assignee(assignee_login: str) -> list[dict]:
    """Return open issues in DataStage/tracker assigned to *assignee_login*."""
    url = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues"
    params: dict = {
        "assignee": assignee_login,
        "state":    "open",
        "per_page": 50,
    }
    resp = _ghe_request("GET", url, params=params, timeout=15)
    _ghe_raise(resp, f"Issues assigned to '{assignee_login}'")
    return resp.json() if isinstance(resp.json(), list) else []


def _print_gh_issues_table(issues: list[dict]) -> None:
    print()
    for i, iss in enumerate(issues, start=1):
        number  = iss.get("number", "?")
        title   = iss.get("title", "")[:60]
        labels  = ", ".join(lbl["name"] for lbl in iss.get("labels", []))
        label_s = f"  {muted('[' + labels + ']')}" if labels else ""
        print(f"    {bold(str(i))}.  #{number}  {title}{label_s}")
    print()


# ── Shared helpers for git-convert and bulk-convert ──────────────────────

def _prompt_jira_project(client: JiraClient) -> tuple[str, dict]:
    """Prompt for project key and issue type; return (project_key, selected_type)."""
    while True:
        project_key = prompt("Project key (e.g. PROJ)").upper()
        if project_key:
            break
        print(red("  ✗ Project key cannot be empty."))

    print(muted("  Fetching issue types…"))
    meta = client.get(f"/issue/createmeta/{project_key}/issuetypes")
    issue_types = meta.get("issueTypes", [])
    if not issue_types:
        print(red(f"\n  ✗ Project '{project_key}' not found, you lack access, or it has no issue types.\n"))
        sys.exit(1)

    print()
    for i, it in enumerate(issue_types, start=1):
        print(f"    {bold(str(i))}.  {it['name']}")
    print()
    while True:
        raw = prompt(f"Select issue type (1–{len(issue_types)})")
        if raw.isdigit() and 1 <= int(raw) <= len(issue_types):
            selected_type = issue_types[int(raw) - 1]
            print(green(f"  ✓ Issue type: {selected_type['name']}"))
            return project_key, selected_type
        print(red(f"  ✗ Please enter a number between 1 and {len(issue_types)}."))


def _prompt_jira_optional_fields(
    client: JiraClient,
) -> tuple[dict | None, str, dict | None, str | None]:
    """Prompt for Assignee, Priority, Due date. Returns (assignee_field, assignee_display, priority_field, due_date)."""
    # Assignee
    assignee_field: dict | None = None
    assignee_display: str = ""
    assignee_query = prompt("Assignee — email/display name, 'me' to self-assign, or Enter to skip")
    if assignee_query.strip().lower() == "me":
        myself = client.get("/myself")
        assignee_field = {"accountId": myself["accountId"]}
        assignee_display = myself.get("displayName", "me")
        print(green(f"  ✓ Assignee: {assignee_display}"))
    elif assignee_query.strip():
        users_data = client.get("/user/search", params={"query": assignee_query, "maxResults": 10})
        users = users_data if isinstance(users_data, list) else []
        if not users:
            print(yellow("  ⚠ No users found — assignee will be unset."))
        else:
            print()
            for i, u in enumerate(users, start=1):
                print(f"    {bold(str(i))}.  {u.get('displayName', '?')}  {muted(u.get('emailAddress', ''))}")
            print()
            while True:
                idx = prompt(f"Select assignee (1–{len(users)}), or 0 to skip")
                if idx == "0":
                    break
                if idx.isdigit() and 1 <= int(idx) <= len(users):
                    selected_user = users[int(idx) - 1]
                    assignee_field = {"accountId": selected_user["accountId"]}
                    assignee_display = selected_user.get("displayName", "")
                    print(green(f"  ✓ Assignee: {assignee_display}"))
                    break
                print(red(f"  ✗ Please enter a number between 0 and {len(users)}."))

    # Priority
    priority_field: dict | None = None
    priorities = fetch_priorities(client)
    if priorities:
        print()
        print(f"  {bold('▶')} Priority — leave blank to skip, or pick a number:")
        for i, p in enumerate(priorities, start=1):
            print(f"    {bold(str(i))}.  {p['name']}")
        print()
        raw_p = prompt(f"Select priority (1–{len(priorities)}), or Enter to skip")
        if raw_p.isdigit() and 1 <= int(raw_p) <= len(priorities):
            chosen_p = priorities[int(raw_p) - 1]
            priority_field = {"name": chosen_p["name"]}
            print(green(f"  ✓ Priority: {chosen_p['name']}"))

    # Due date
    due_date_val: str | None = None
    print()
    while True:
        raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01'), or Enter to skip")
        if not raw_date.strip():
            break
        parsed_date = parse_due_date(raw_date)
        if parsed_date:
            due_date_val = parsed_date
            print(green(f"  ✓ Due date: {due_date_val}"))
            break

    return assignee_field, assignee_display, priority_field, due_date_val


def _select_gh_issues(single: bool) -> list[dict]:
    """Prompt the user to select one (single=True) or multiple GHE issues.
    Returns a list of raw GHE issue dicts."""
    print(f"    {bold('1')}.  Enter issue number{'s' if not single else ''}")
    print(f"    {bold('2')}.  Search by assignee")
    print()
    while True:
        mode = prompt("Select mode (1 or 2)")
        if mode in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    if mode == "1":
        if single:
            while True:
                raw_num = prompt("Issue number")
                if not raw_num.strip().isdigit():
                    print(red("  ✗ Please enter a numeric issue number."))
                    continue
                number = int(raw_num.strip())
                print(muted(f"  Fetching #{number}…"))
                try:
                    return [_fetch_tracker_issue(number)]
                except RuntimeError as exc:
                    print(red(f"  ✗ {exc}"))
        else:
            while True:
                raw = prompt("Issue numbers (comma-separated, e.g. 42, 43, 44)")
                parts = [p.strip() for p in raw.split(",") if p.strip()]
                if not parts:
                    print(red("  ✗ Please enter at least one issue number."))
                    continue
                if not all(p.isdigit() for p in parts):
                    print(red("  ✗ All entries must be numeric issue numbers."))
                    continue
                numbers = [int(p) for p in parts]
                fetched: list[dict] = []
                for num in numbers:
                    print(muted(f"  Fetching #{num}…"))
                    try:
                        fetched.append(_fetch_tracker_issue(num))
                    except RuntimeError as exc:
                        print(red(f"  ✗ #{num}: {exc}"))
                if fetched:
                    return fetched
                print(red("  ✗ No issues could be fetched. Please try again."))

    else:  # assignee search
        issues: list[dict] = []
        while not issues:
            assignee_login = prompt("GitHub username (login) to search by assignee")
            if not assignee_login.strip():
                print(red("  ✗ Username cannot be empty."))
                continue
            print(muted(f"  Fetching open issues assigned to '{assignee_login}'…"))
            try:
                issues = _search_tracker_issues_by_assignee(assignee_login.strip())
            except RuntimeError as exc:
                print(red(f"  ✗ {exc}"))
                continue
            if not issues:
                print(yellow(f"  ⚠ No open issues found for '{assignee_login}'. Try a different username."))

        _print_gh_issues_table(issues)
        if single:
            while True:
                raw = prompt(f"Select issue (1–{len(issues)})")
                if raw.isdigit() and 1 <= int(raw) <= len(issues):
                    return [issues[int(raw) - 1]]
                print(red(f"  ✗ Please enter a number between 1 and {len(issues)}."))
        else:
            while True:
                raw = prompt(f"Select issues — comma-separated numbers, or 0 for all (1–{len(issues)})")
                if raw.strip() == "0":
                    return issues
                parts = [p.strip() for p in raw.split(",") if p.strip()]
                if not parts:
                    print(red("  ✗ Please enter at least one number."))
                    continue
                valid = [p for p in parts if p.isdigit() and 1 <= int(p) <= len(issues)]
                if len(valid) != len(parts):
                    print(red(f"  ✗ All numbers must be between 1 and {len(issues)}."))
                    continue
                return [issues[int(p) - 1] for p in valid]

    return []  # unreachable, satisfies type checker


def _build_jira_fields_from_gh(
    gh_issue: dict,
    project_key: str,
    selected_type: dict,
    assignee_field: dict | None,
    priority_field: dict | None,
    due_date_val: str | None,
) -> dict:
    """Build a Jira fields payload from a GHE issue dict and resolved Jira metadata."""
    gh_number = gh_issue.get("number", 0)
    gh_url = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")
    gh_body = gh_issue.get("body") or ""
    summary = gh_issue.get("title", f"GHE #{gh_number}")

    backlink = f"\n\n---\n_Imported from GitHub: {gh_url}_"
    desc_text = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"

    fields: dict = {
        "project":     {"key": project_key},
        "issuetype":   {"id": selected_type["id"]},
        "summary":     summary,
        "description": text_to_adf(desc_text),
    }
    if assignee_field:
        fields["assignee"] = assignee_field
    if priority_field:
        fields["priority"] = priority_field
    if due_date_val:
        fields["duedate"] = due_date_val
    return fields


def cmd_git_convert(client: JiraClient, base_url: str) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║    Jira — Import from GHE Tracker    ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    # Step 1: Select the GitHub issue
    print()
    divider()
    print(bold("  Step 1 of 4 — Select GitHub issue"))
    divider()
    gh_issues = _select_gh_issues(single=True)
    gh_issue = gh_issues[0]

    gh_title: str  = gh_issue.get("title", "")
    gh_number: int = gh_issue.get("number", 0)
    gh_url: str    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")
    gh_labels: list[str] = [lbl["name"] for lbl in gh_issue.get("labels", [])]

    print()
    print(f"  {bold('Title:')}  {gh_title}")
    if gh_labels:
        print(f"  {bold('Labels:')} {', '.join(gh_labels)}")
    print(f"  {bold('URL:')}    {cyan(gh_url)}")

    # Step 2: Project + issue type
    print()
    divider()
    print(bold("  Step 2 of 4 — Project & issue type"))
    divider()
    print()
    project_key, selected_type = _prompt_jira_project(client)

    # Step 3: Summary & description (editable, pre-filled from GHE)
    gh_body: str = gh_issue.get("body") or ""
    backlink = f"\n\n---\n_Imported from GitHub: {gh_url}_"
    default_desc = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"

    print()
    divider()
    print(bold("  Step 3 of 4 — Summary & description") + muted("  (pre-filled from GHE issue)"))
    divider()
    print()
    print(muted(f"  GitHub title: {gh_title}"))
    summary_raw = prompt("Summary (press Enter to use GitHub title)")
    summary = summary_raw.strip() if summary_raw.strip() else gh_title
    print(green(f"  ✓ Summary: {summary}"))

    print()
    print(muted("  GitHub body will be used as description (press Enter to accept, or type 'edit'):"))
    preview = default_desc[:120] + ("…" if len(default_desc) > 120 else "")
    print(muted(f"  {preview}"))
    print()
    desc_choice = prompt("Press Enter to use GitHub body, or type 'edit' to write a new description")
    if desc_choice.strip().lower() == "edit":
        raw_desc = prompt_multiline("Description (blank line to finish)")
        description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None
    else:
        description_adf = text_to_adf(default_desc)

    # Step 4: Optional fields
    print()
    divider()
    print(bold("  Step 4 of 4 — Optional fields") + muted("  (press Enter to skip each one)"))
    divider()
    print()
    assignee_field, assignee_display, priority_field, due_date_val = _prompt_jira_optional_fields(client)

    # Duplicate check
    print()
    if not _check_single_duplicate(client, base_url, project_key, summary):
        print(yellow("\n  ⚠ Aborted. No issue was created."))
        return

    # Pre-submission summary
    print()
    divider()
    print(bold("  Issue to be created"))
    divider()
    print(f"  {'Source':<12} {cyan(gh_url)}")
    print(f"  {'Project':<12} {cyan(project_key)}")
    print(f"  {'Type':<12} {selected_type['name']}")
    print(f"  {'Summary':<12} {summary}")
    if description_adf:
        print(f"  {'Description':<12} {default_desc[:80]}{'…' if len(default_desc) > 80 else ''}")
    if assignee_field:
        print(f"  {'Assignee':<12} {assignee_display}")
    if priority_field:
        print(f"  {'Priority':<12} {priority_field['name']}")
    if due_date_val:
        print(f"  {'Due date':<12} {due_date_val}")

    if not confirm("Create this issue?"):
        print(yellow("\n  ⚠ Aborted. No issue was created."))
        return

    fields: dict = {
        "project":   {"key": project_key},
        "issuetype": {"id": selected_type["id"]},
        "summary":   summary,
    }
    if description_adf:
        fields["description"] = description_adf
    if assignee_field:
        fields["assignee"] = assignee_field
    if priority_field:
        fields["priority"] = priority_field
    if due_date_val:
        fields["duedate"] = due_date_val

    result = client.post("/issue", {"fields": fields})
    new_key = result.get("key", "?")
    issue_url = f"{base_url}/browse/{new_key}"

    print()
    divider()
    print(bold(green(f"  ✓ Created: {new_key}")))
    print(f"  {cyan(issue_url)}")
    divider()
    print()


# ── Duplicate-summary detection ───────────────────────────────────────────────

def _find_duplicate_summaries(client: JiraClient, project_key: str, summary: str) -> list[dict]:
    """Search Jira for open issues in *project_key* whose summary fuzzy-matches *summary*.
    Returns a list of issue dicts with key, summary, assignee, and duedate fields.
    """
    # Escape double-quotes inside the summary for JQL
    escaped = summary.replace('"', '\\"')
    jql = f'project = "{project_key}" AND summary ~ "{escaped}" ORDER BY updated DESC'
    try:
        data = client.post("/search/jql", {
            "jql":        jql,
            "maxResults": 10,
            "fields":     ["summary", "assignee", "duedate", "status"],
        })
    except SystemExit:
        # If the search itself fails (e.g. bad project key) don't abort the whole flow
        return []
    return data.get("issues", []) if isinstance(data, dict) else []


def _render_duplicate_matches(matches: list[dict], base_url: str) -> None:
    """Print a formatted table of potential duplicate issues."""
    col_key  = 12
    col_sum  = 48
    col_ass  = 20
    col_due  = 12
    print(yellow("  ⚠ Possible duplicate(s) found in this project:"))
    print()
    header = (
        f"  {'Key':<{col_key}}  {'Summary':<{col_sum}}  "
        f"{'Assignee':<{col_ass}}  {'Due date':<{col_due}}"
    )
    print(bold(header))
    print("  " + "─" * (col_key + col_sum + col_ass + col_due + 8))
    for issue in matches:
        key     = issue.get("key", "?")
        fields  = issue.get("fields", {})
        sum_txt = fields.get("summary", "")[:col_sum]
        ass_obj = fields.get("assignee") or {}
        ass     = ass_obj.get("displayName", "—")[:col_ass]
        due     = fields.get("duedate") or "—"
        print(
            f"  {key:<{col_key}}  {sum_txt:<{col_sum}}  "
            f"{ass:<{col_ass}}  {due:<{col_due}}"
        )
    print()


def _check_single_duplicate(
    client: JiraClient, base_url: str, project_key: str, summary: str
) -> bool:
    """Check for duplicates for a single issue. Returns True if the user wants to proceed."""
    print(muted("  Checking for duplicate summaries in Jira…"))
    matches = _find_duplicate_summaries(client, project_key, summary)
    if not matches:
        return True  # no duplicates — proceed silently

    print()
    _render_duplicate_matches(matches, base_url)
    return confirm("Possible duplicate(s) exist. Create this issue anyway?")


def _deduplicate_staged(
    client: JiraClient, base_url: str, staged: list[tuple[dict, dict]]
) -> list[tuple[dict, dict]]:
    """Check every staged issue for duplicate summaries and let the user remove issues.

    Returns the (possibly reduced) staged list.
    """
    print(muted(f"  Checking {len(staged)} issue(s) for duplicate summaries in Jira…"))

    # Collect matches keyed by position in staged
    hits: dict[int, list[dict]] = {}  # index → list of matching Jira issues
    for i, (gh, jf) in enumerate(staged):
        project_key = jf["project"]["key"]
        summary     = jf["summary"]
        matches     = _find_duplicate_summaries(client, project_key, summary)
        if matches:
            hits[i] = matches

    if not hits:
        print(green("  ✓ No duplicate summaries found."))
        return staged

    # Display all hits
    print()
    print(yellow(f"  ⚠ {len(hits)} staged issue(s) have possible duplicates in Jira:"))
    print()
    col_idx = 4
    col_num = 6
    col_sum = 44
    print(bold(f"  {'#':<{col_idx}}  {'GHE':<{col_num}}  {'New summary':<{col_sum}}  Existing matches"))
    print("  " + "─" * 80)
    for i, (gh, jf) in enumerate(staged):
        if i not in hits:
            continue
        gh_num  = str(gh.get("number", "?"))
        summary = jf["summary"][:col_sum]
        print(f"  {i + 1:<{col_idx}}  #{gh_num:<{col_num - 1}}  {summary:<{col_sum}}")
        for m in hits[i]:
            mkey    = m.get("key", "?")
            mfields = m.get("fields", {})
            mass    = (mfields.get("assignee") or {}).get("displayName", "—")
            mdue    = mfields.get("duedate") or "—"
            msum    = mfields.get("summary", "")[:50]
            print(f"  {'':>{col_idx}}  {'':>{col_num}}    {cyan(mkey)}  {msum}  {muted('assignee: ' + mass + '  due: ' + mdue)}")
        print()

    # Ask how to proceed
    print(f"    {bold('a')}.  Proceed with all — create every issue regardless")
    print(f"    {bold('n')}.  Proceed with none — abort the whole batch")
    print(f"    {bold('r')}.  Remove specific issues — enter comma-separated numbers from the list above")
    print()
    while True:
        choice = prompt("Choice (a / n / r)").strip().lower()
        if choice == "a":
            return staged
        if choice == "n":
            print(yellow("\n  ⚠ Aborted. No issues were created."))
            return []
        if choice == "r":
            raw = prompt(f"Enter numbers to remove (e.g. 1, 3) from 1–{len(staged)}")
            parts = [p.strip() for p in raw.split(",") if p.strip()]
            to_remove = set()
            valid = True
            for p in parts:
                if p.isdigit() and 1 <= int(p) <= len(staged):
                    to_remove.add(int(p) - 1)
                else:
                    print(red(f"  ✗ '{p}' is not a valid number between 1 and {len(staged)}."))
                    valid = False
                    break
            if not valid:
                continue
            kept = [(i, gh, jf) for i, (gh, jf) in enumerate(staged) if i not in to_remove]
            removed_nums = [str(staged[i][0].get("number", "?")) for i in to_remove]
            print(yellow(f"  ⚠ Removed GHE #{', #'.join(removed_nums)} from batch."))
            if not kept:
                print(yellow("  ⚠ No issues remaining. Nothing to create."))
                return []
            return [(gh, jf) for _, gh, jf in kept]
        print(red("  ✗ Please enter 'a', 'n', or 'r'."))


def _print_staged_table(staged: list[tuple[dict, dict]]) -> None:
    """Print a preview table of (gh_issue, jira_fields) pairs."""
    col_num  = 6
    col_sum  = 50
    col_proj = 8
    col_type = 12
    col_pri  = 10
    header = (
        f"  {'#GHE':<{col_num}}  {'Summary':<{col_sum}}  "
        f"{'Project':<{col_proj}}  {'Type':<{col_type}}  {'Priority':<{col_pri}}"
    )
    print(bold(header))
    print("  " + "─" * (col_num + col_sum + col_proj + col_type + col_pri + 12))
    for gh, jf in staged:
        gh_num  = str(gh.get("number", "?"))
        summary = jf["summary"][:col_sum]
        proj    = jf["project"]["key"][:col_proj]
        type_n  = jf["issuetype"].get("_name", "")[:col_type]
        pri_n   = (jf["priority"]["name"] if "priority" in jf else "—")[:col_pri]
        print(
            f"  {gh_num:<{col_num}}  {summary:<{col_sum}}  "
            f"{proj:<{col_proj}}  {type_n:<{col_type}}  {pri_n:<{col_pri}}"
        )
    print()


def _create_staged_issues(
    client: JiraClient, base_url: str, staged: list[tuple[dict, dict]]
) -> None:
    """POST each staged issue and print per-issue results + a final tally."""
    created: list[str] = []
    failed:  list[str] = []
    for gh, jf in staged:
        gh_num = gh.get("number", "?")
        # _name is a display hint we added; strip it before posting
        fields = {k: v for k, v in jf.items() if k != "issuetype" or True}
        clean  = {k: v for k, v in jf.items() if not (isinstance(v, dict) and "_name" in v)}
        # rebuild issuetype without the _name hint
        clean["issuetype"] = {"id": jf["issuetype"]["id"]}
        try:
            result  = client.post("/issue", {"fields": clean})
            new_key = result.get("key", "?")
            created.append(new_key)
            print(green(f"  ✓ #{gh_num} → {new_key}  {base_url}/browse/{new_key}"))
        except Exception as exc:  # noqa: BLE001
            failed.append(str(gh_num))
            print(red(f"  ✗ #{gh_num} failed: {exc}"))

    print()
    divider()
    print(bold(green(f"  ✓ {len(created)} issue(s) created.")))
    if failed:
        print(yellow(f"  ⚠ {len(failed)} issue(s) failed: #{', #'.join(failed)}"))
    divider()
    print()


def _bulk_uniform(client: JiraClient, base_url: str, gh_issues: list[dict]) -> None:
    """Uniform mode: one set of Jira settings applied to every issue."""
    print()
    divider()
    print(bold(f"  Step 2 of 3 — Jira settings") + muted("  (applied to all issues)"))
    divider()
    print()
    project_key, selected_type = _prompt_jira_project(client)
    print()
    assignee_field, assignee_display, priority_field, due_date_val = _prompt_jira_optional_fields(client)

    # Build payloads
    staged: list[tuple[dict, dict]] = []
    for gh in gh_issues:
        jf = _build_jira_fields_from_gh(
            gh, project_key, selected_type, assignee_field, priority_field, due_date_val
        )
        # stash display name for the preview table
        jf["issuetype"]["_name"] = selected_type["name"]
        staged.append((gh, jf))

    # Duplicate check + preview + confirm
    print()
    divider()
    print(bold("  Step 3 of 3 — Review & confirm"))
    divider()
    print()
    staged = _deduplicate_staged(client, base_url, staged)
    if not staged:
        return

    print()
    _print_staged_table(staged)
    print(f"  Project: {cyan(project_key)}   Type: {selected_type['name']}", end="")
    if assignee_field:
        print(f"   Assignee: {assignee_display}", end="")
    if due_date_val:
        print(f"   Due: {due_date_val}", end="")
    print()

    if not confirm(f"\n  Create {len(staged)} Jira issue(s)?"):
        print(yellow("\n  ⚠ Aborted. No issues were created."))
        return

    print()
    _create_staged_issues(client, base_url, staged)


def _bulk_per_issue(client: JiraClient, base_url: str, gh_issues: list[dict]) -> None:
    """Per-issue mode: full field prompts for every GHE issue before a single confirm."""
    total = len(gh_issues)
    staged: list[tuple[dict, dict]] = []

    for idx, gh in enumerate(gh_issues, start=1):
        gh_num    = gh.get("number", "?")
        gh_title  = gh.get("title", "")
        gh_body   = gh.get("body") or ""
        gh_url    = gh.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_num}")
        gh_labels = [lbl["name"] for lbl in gh.get("labels", [])]

        print()
        divider()
        print(bold(f"  Issue {idx} of {total}  —  #{gh_num}"))
        divider()
        print(f"  {bold('Title:')}  {gh_title}")
        if gh_labels:
            print(f"  {bold('Labels:')} {', '.join(gh_labels)}")
        print(f"  {bold('URL:')}    {cyan(gh_url)}")

        # Project + issue type
        print()
        print(bold("  Project & issue type"))
        print()
        project_key, selected_type = _prompt_jira_project(client)

        # Summary (editable)
        backlink     = f"\n\n---\n_Imported from GitHub: {gh_url}_"
        default_desc = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"
        print()
        print(muted(f"  GitHub title: {gh_title}"))
        summary_raw = prompt("Summary (press Enter to use GitHub title)")
        summary = summary_raw.strip() if summary_raw.strip() else gh_title
        print(green(f"  ✓ Summary: {summary}"))

        # Description (editable)
        print()
        print(muted("  GitHub body will be used as description (press Enter to accept, or type 'edit'):"))
        print(muted(f"  {default_desc[:120]}{'…' if len(default_desc) > 120 else ''}"))
        print()
        desc_choice = prompt("Press Enter to use GitHub body, or type 'edit' to replace")
        if desc_choice.strip().lower() == "edit":
            raw_desc = prompt_multiline("Description (blank line to finish)")
            description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None
        else:
            description_adf = text_to_adf(default_desc)

        # Optional fields
        print()
        print(bold("  Optional fields") + muted("  (press Enter to skip each one)"))
        print()
        assignee_field, assignee_display, priority_field, due_date_val = _prompt_jira_optional_fields(client)

        # Build payload
        jf: dict = {
            "project":   {"key": project_key},
            "issuetype": {"id": selected_type["id"], "_name": selected_type["name"]},
            "summary":   summary,
        }
        if description_adf:
            jf["description"] = description_adf
        if assignee_field:
            jf["assignee"] = assignee_field
        if priority_field:
            jf["priority"] = priority_field
        if due_date_val:
            jf["duedate"] = due_date_val

        staged.append((gh, jf))
        print(green(f"\n  ✓ #{gh_num} staged."))

    # Duplicate check + final preview + single confirm
    print()
    divider()
    print(bold(f"  Review & confirm — all {total} issue(s)"))
    divider()
    print()
    staged = _deduplicate_staged(client, base_url, staged)
    if not staged:
        return

    print()
    _print_staged_table(staged)

    if not confirm(f"  Create {len(staged)} Jira issue(s)?"):
        print(yellow("\n  ⚠ Aborted. No issues were created."))
        return

    print()
    _create_staged_issues(client, base_url, staged)


def cmd_bulk_convert(client: JiraClient, base_url: str) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║  Jira — Bulk Import from GHE Tracker ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    # Step 1: Select GitHub issues
    print()
    divider()
    print(bold("  Step 1 of 3 — Select GitHub issues"))
    divider()
    gh_issues = _select_gh_issues(single=False)
    print()
    print(green(f"  ✓ {len(gh_issues)} issue(s) selected."))

    # Choose uniform vs per-issue
    print()
    divider()
    print(bold("  Step 2 of 3 — Import mode"))
    divider()
    print(f"    {bold('1')}.  Uniform   — set project, type, assignee, priority and due date once for all issues")
    print(f"    {bold('2')}.  Per-issue — configure each issue individually before a single final confirm")
    print()
    while True:
        bulk_mode = prompt("Select mode (1 or 2)")
        if bulk_mode in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    if bulk_mode == "1":
        _bulk_uniform(client, base_url, gh_issues)
    else:
        _bulk_per_issue(client, base_url, gh_issues)


# ── bulk-create command ───────────────────────────────────────────────────────

_CSV_FIELDS = {"project_key", "issue_type", "summary", "description", "assignee", "priority", "due_date"}

def _collect_one_issue_interactive(client: JiraClient) -> dict | None:
    """Collect fields for a single issue interactively. Returns a field dict or None if aborted."""
    divider()

    while True:
        project_key = prompt("Project key (e.g. PROJ)").upper()
        if project_key:
            break
        print(red("  ✗ Project key cannot be empty."))

    # Issue type
    meta = client.get(f"/issue/createmeta/{project_key}/issuetypes")
    issue_types = meta.get("issueTypes", [])
    if not issue_types:
        print(red(f"  ✗ Project '{project_key}' not found or has no issue types — skipping."))
        return None
    for i, it in enumerate(issue_types, start=1):
        print(f"    {bold(str(i))}.  {it['name']}")
    print()
    while True:
        raw = prompt(f"Issue type (1–{len(issue_types)})")
        if raw.isdigit() and 1 <= int(raw) <= len(issue_types):
            selected_type = issue_types[int(raw) - 1]
            break
        print(red(f"  ✗ Please enter a number between 1 and {len(issue_types)}."))

    while True:
        summary = prompt("Summary (required)")
        if summary:
            break
        print(red("  ✗ Summary cannot be empty."))

    print(muted("  Optional fields — press Enter to skip each one."))
    raw_desc = prompt_multiline("Description")
    description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None

    assignee_field: dict | None = None
    assignee_display: str = ""
    assignee_query = prompt("Assignee — email/display name, 'me', or Enter to skip")
    if assignee_query.strip().lower() == "me":
        myself = client.get("/myself")
        assignee_field = {"accountId": myself["accountId"]}
        assignee_display = myself.get("displayName", "me")
        print(green(f"  ✓ Assignee: {assignee_display}"))
    elif assignee_query.strip():
        users_data = client.get("/user/search", params={"query": assignee_query, "maxResults": 10})
        users = users_data if isinstance(users_data, list) else []
        if not users:
            print(yellow("  ⚠ No users found — assignee will be unset."))
        else:
            for i, u in enumerate(users, start=1):
                print(f"    {bold(str(i))}.  {u.get('displayName','?')}  {muted(u.get('emailAddress',''))}")
            while True:
                idx = prompt(f"Select assignee (1–{len(users)}), or 0 to skip")
                if idx == "0":
                    break
                if idx.isdigit() and 1 <= int(idx) <= len(users):
                    u = users[int(idx) - 1]
                    assignee_field = {"accountId": u["accountId"]}
                    assignee_display = u.get("displayName", "")
                    print(green(f"  ✓ Assignee: {assignee_display}"))
                    break
                print(red(f"  ✗ Please enter a number between 0 and {len(users)}."))

    priority_field: dict | None = None
    priorities = fetch_priorities(client)
    if priorities:
        print(f"  {bold('▶')} Priority — leave blank to skip, or pick a number:")
        for i, p in enumerate(priorities, start=1):
            print(f"    {bold(str(i))}.  {p['name']}")
        raw_p = prompt(f"Select priority (1–{len(priorities)}), or Enter to skip")
        if raw_p.isdigit() and 1 <= int(raw_p) <= len(priorities):
            chosen_p = priorities[int(raw_p) - 1]
            priority_field = {"name": chosen_p["name"]}
            print(green(f"  ✓ Priority: {chosen_p['name']}"))

    due_date_val: str | None = None
    while True:
        raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01'), or Enter to skip")
        if not raw_date.strip():
            break
        parsed_date = parse_due_date(raw_date)
        if parsed_date:
            due_date_val = parsed_date
            print(green(f"  ✓ Due date: {due_date_val}"))
            break

    fields: dict = {
        "project":   {"key": project_key},
        "issuetype": {"id": selected_type["id"]},
        "summary":   summary,
        # store display metadata for table preview
        "_type_name":       selected_type["name"],
        "_assignee_display": assignee_display,
    }
    if description_adf:  fields["description"] = description_adf
    if assignee_field:   fields["assignee"]    = assignee_field
    if priority_field:   fields["priority"]    = priority_field
    if due_date_val:     fields["duedate"]     = due_date_val
    return fields


def _collect_issues_csv(client: JiraClient, path: str) -> tuple[list[dict], list[str]]:
    """Read a CSV file and resolve each row into a Jira fields dict."""
    issues: list[dict] = []
    errors: list[str]  = []
    type_cache: dict[str, list[dict]] = {}  # project_key → issue_types list

    try:
        fh = open(path, newline="", encoding="utf-8-sig")
    except OSError as e:
        return [], [f"Cannot open file: {e}"]

    with fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return [], ["CSV file appears to be empty."]

        unknown = [c for c in reader.fieldnames if c.strip().lower() not in _CSV_FIELDS]
        if unknown:
            print(yellow(f"  ⚠ Unrecognised columns (ignored): {', '.join(unknown)}"))

        for row_num, row in enumerate(reader, start=2):
            row = {k.strip().lower(): v.strip() for k, v in row.items()}
            project_key  = row.get("project_key", "").upper()
            issue_type   = row.get("issue_type", "")
            summary      = row.get("summary", "")

            if not project_key or not issue_type or not summary:
                errors.append(f"Row {row_num}: missing required field(s) — project_key, issue_type, summary.")
                continue

            # Resolve issue type ID (cached per project)
            if project_key not in type_cache:
                meta = client.get(f"/issue/createmeta/{project_key}/issuetypes")
                type_cache[project_key] = meta.get("issueTypes", [])
            matched_type = next(
                (t for t in type_cache[project_key] if t["name"].lower() == issue_type.lower()),
                None,
            )
            if not matched_type:
                errors.append(f"Row {row_num}: issue type '{issue_type}' not found in project '{project_key}'.")
                continue

            fields: dict = {
                "project":   {"key": project_key},
                "issuetype": {"id": matched_type["id"]},
                "summary":   summary,
                "_type_name":        matched_type["name"],
                "_assignee_display": "",
            }

            if row.get("description", "").strip():
                fields["description"] = text_to_adf(row["description"])

            if row.get("assignee", "").strip():
                users_data = client.get("/user/search", params={"query": row["assignee"], "maxResults": 1})
                users = users_data if isinstance(users_data, list) else []
                if not users:
                    errors.append(f"Row {row_num}: assignee '{row['assignee']}' not found — row will be created without assignee.")
                else:
                    fields["assignee"] = {"accountId": users[0]["accountId"]}
                    fields["_assignee_display"] = users[0].get("displayName", row["assignee"])

            if row.get("priority", "").strip():
                fields["priority"] = {"name": row["priority"]}

            if row.get("due_date", "").strip():
                parsed_date = parse_due_date(row["due_date"])
                if parsed_date:
                    fields["duedate"] = parsed_date
                else:
                    errors.append(f"Row {row_num}: could not parse due_date '{row['due_date']}' — field skipped.")

            issues.append(fields)

    return issues, errors


def _print_issues_table(issues: list[dict]) -> None:
    """Print a compact preview table of staged issues."""
    col_widths = [4, 8, 10, 38, 16, 10, 12]
    headers    = ["#", "Project", "Type", "Summary", "Assignee", "Priority", "Due date"]
    row_fmt    = "  {:<4} {:<8} {:<10} {:<38} {:<16} {:<10} {:<12}"
    print()
    divider()
    print(bold(row_fmt.format(*headers)))
    divider()
    for i, f in enumerate(issues, start=1):
        proj    = f.get("project", {}).get("key", "?")
        typ     = f.get("_type_name", "?")[:10]
        summ    = f.get("summary", "")[:38]
        asgn    = f.get("_assignee_display", "")[:16]
        prio    = (f.get("priority") or {}).get("name", "")[:10]
        due     = f.get("duedate", "")[:12]
        print(row_fmt.format(i, proj, typ, summ, asgn, prio, due))
    divider()


def cmd_bulk_create(client: JiraClient, base_url: str) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║       Jira — Bulk Create Issues      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    print()
    divider()
    print(bold("  How would you like to provide the issues?"))
    divider()
    print(f"    {bold('1')}.  Interactive — enter issues one at a time")
    print(f"    {bold('2')}.  CSV file — import from a .csv file")
    print()
    while True:
        mode = prompt("Enter number")
        if mode in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    staged: list[dict] = []
    csv_errors: list[str] = []

    if mode == "1":
        print()
        print(bold("  Enter each issue in turn. Type 'done' at the project key prompt to finish.\n"))
        issue_num = 1
        while True:
            print(bold(f"\n  Issue #{issue_num}"))
            raw_pk = prompt("Project key (e.g. PROJ), or 'done' to finish").upper()
            if raw_pk in ("DONE", ""):
                break
            # Re-use collection but inject the already-entered project key
            meta = client.get(f"/issue/createmeta/{raw_pk}/issuetypes")
            issue_types = meta.get("issueTypes", [])
            if not issue_types:
                print(red(f"  ✗ Project '{raw_pk}' not found or has no issue types — skipping."))
                continue
            print()
            for i, it in enumerate(issue_types, start=1):
                print(f"    {bold(str(i))}.  {it['name']}")
            print()
            while True:
                raw = prompt(f"Issue type (1–{len(issue_types)})")
                if raw.isdigit() and 1 <= int(raw) <= len(issue_types):
                    selected_type = issue_types[int(raw) - 1]
                    break
                print(red(f"  ✗ Please enter a number between 1 and {len(issue_types)}."))

            while True:
                summary = prompt("Summary (required)")
                if summary:
                    break
                print(red("  ✗ Summary cannot be empty."))

            print(muted("  Optional fields — press Enter to skip each one."))
            raw_desc = prompt_multiline("Description")
            description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None

            assignee_field: dict | None = None
            assignee_display: str = ""
            aq = prompt("Assignee — email/display name, 'me', or Enter to skip")
            if aq.strip().lower() == "me":
                myself = client.get("/myself")
                assignee_field   = {"accountId": myself["accountId"]}
                assignee_display = myself.get("displayName", "me")
                print(green(f"  ✓ Assignee: {assignee_display}"))
            elif aq.strip():
                users_data = client.get("/user/search", params={"query": aq, "maxResults": 10})
                users = users_data if isinstance(users_data, list) else []
                if not users:
                    print(yellow("  ⚠ No users found — assignee will be unset."))
                else:
                    for i, u in enumerate(users, start=1):
                        print(f"    {bold(str(i))}.  {u.get('displayName','?')}  {muted(u.get('emailAddress',''))}")
                    while True:
                        idx = prompt(f"Select assignee (1–{len(users)}), or 0 to skip")
                        if idx == "0":
                            break
                        if idx.isdigit() and 1 <= int(idx) <= len(users):
                            u = users[int(idx) - 1]
                            assignee_field   = {"accountId": u["accountId"]}
                            assignee_display = u.get("displayName", "")
                            print(green(f"  ✓ Assignee: {assignee_display}"))
                            break
                        print(red(f"  ✗ Please enter a number between 0 and {len(users)}."))

            priority_field: dict | None = None
            priorities = fetch_priorities(client)
            if priorities:
                print(f"  {bold('▶')} Priority — leave blank to skip, or pick a number:")
                for i, p in enumerate(priorities, start=1):
                    print(f"    {bold(str(i))}.  {p['name']}")
                raw_p = prompt(f"Select priority (1–{len(priorities)}), or Enter to skip")
                if raw_p.isdigit() and 1 <= int(raw_p) <= len(priorities):
                    chosen_p = priorities[int(raw_p) - 1]
                    priority_field = {"name": chosen_p["name"]}
                    print(green(f"  ✓ Priority: {chosen_p['name']}"))

            due_date_val: str | None = None
            while True:
                raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01'), or Enter to skip")
                if not raw_date.strip():
                    break
                pd = parse_due_date(raw_date)
                if pd:
                    due_date_val = pd
                    print(green(f"  ✓ Due date: {due_date_val}"))
                    break

            entry: dict = {
                "project":   {"key": raw_pk},
                "issuetype": {"id": selected_type["id"]},
                "summary":   summary,
                "_type_name":        selected_type["name"],
                "_assignee_display": assignee_display,
            }
            if description_adf: entry["description"] = description_adf
            if assignee_field:  entry["assignee"]    = assignee_field
            if priority_field:  entry["priority"]    = priority_field
            if due_date_val:    entry["duedate"]     = due_date_val
            staged.append(entry)
            print(green(f"  ✓ Issue #{issue_num} staged."))
            issue_num += 1

    else:  # CSV
        csv_path = prompt("Path to CSV file")
        if not csv_path.strip():
            print(red("  ✗ No path provided. Aborting."))
            return
        print(muted("\n  Reading CSV…"))
        staged, csv_errors = _collect_issues_csv(client, csv_path.strip())

    if not staged:
        print(yellow("\n  ⚠ No issues to create."))
        if csv_errors:
            print(red("\n  Errors:"))
            for e in csv_errors:
                print(red(f"    • {e}"))
        return

    _print_issues_table(staged)

    if csv_errors:
        print(yellow("\n  ⚠ Warnings / errors from CSV:"))
        for e in csv_errors:
            print(yellow(f"    • {e}"))

    if not confirm(f"Create all {len(staged)} issue(s)?"):
        print(yellow("\n  ⚠ Aborted. No issues were created."))
        return

    # Strip internal metadata keys before posting
    _META = {"_type_name", "_assignee_display"}
    created, failed = 0, 0
    for i, entry in enumerate(staged, start=1):
        fields = {k: v for k, v in entry.items() if k not in _META}
        result = client.post("/issue", {"fields": fields})
        new_key = result.get("key", "?")
        print(green(f"  ✓ [{i}/{len(staged)}] Created: {new_key}  {muted(base_url + '/browse/' + new_key)}"))
        created += 1

    print()
    divider()
    print(bold(green(f"  ✓ Done! {created} issue(s) created.")))
    if failed:
        print(bold(red(f"  ✗ {failed} issue(s) failed — see errors above.")))
    divider()
    print()


# ── bulk-update command ───────────────────────────────────────────────────────

def _collect_changes(
    client: JiraClient,
    key: str,
    done_label: str = "Done — move to next issue",
) -> tuple[dict, dict, dict | None, str | None]:
    """
    Run the edit menu for a single issue and return staged changes.
    Returns (field_changes, change_labels, pending_transition, pending_comment).
    """
    field_changes: dict = {}
    change_labels: dict[str, str] = {}
    pending_transition: dict | None = None
    pending_comment: str | None = None

    EDIT_MENU = [
        "Summary",
        "Description",
        "Assignee",
        "Priority",
        "Due date",
        "Status (transition)",
        "Add comment",
        done_label,
    ]

    while True:
        print()
        divider()
        print(bold("  What would you like to change?"))
        divider()
        for i, label in enumerate(EDIT_MENU, start=1):
            flag = ""
            if label == "Summary"             and "summary" in field_changes:    flag = green("  ✓ pending")
            if label == "Description"         and "description" in field_changes: flag = green("  ✓ pending")
            if label == "Assignee"            and "assignee" in field_changes:   flag = green("  ✓ pending")
            if label == "Priority"            and "priority" in field_changes:   flag = green("  ✓ pending")
            if label == "Due date"            and "duedate" in field_changes:    flag = green("  ✓ pending")
            if label == "Status (transition)" and pending_transition:            flag = green("  ✓ pending")
            if label == "Add comment"         and pending_comment:               flag = green("  ✓ pending")
            print(f"    {bold(str(i))}.  {label}{flag}")
        print()

        while True:
            raw = prompt("Enter number")
            if raw.isdigit() and 1 <= int(raw) <= len(EDIT_MENU):
                break
            print(red(f"  ✗ Please enter a number between 1 and {len(EDIT_MENU)}."))

        idx = int(raw) - 1

        if idx == 0:  # Summary
            val = prompt("New summary")
            if val:
                field_changes["summary"] = val
                change_labels["summary"] = val
                print(green("  ✓ Summary staged."))

        elif idx == 1:  # Description
            print()
            val = prompt_multiline("New description")
            if val.strip():
                field_changes["description"] = text_to_adf(val)
                pl = val.splitlines()
                change_labels["description"] = pl[0][:80] + ("…" if len(pl[0]) > 80 or len(pl) > 1 else "")
                print(green("  ✓ Description staged."))

        elif idx == 2:  # Assignee
            query = prompt("Search by email or display name")
            if query:
                users_data = client.get("/user/search", params={"query": query, "maxResults": 10})
                users = users_data if isinstance(users_data, list) else []
                if not users:
                    print(yellow("  ⚠ No users found."))
                else:
                    for i, u in enumerate(users, start=1):
                        print(f"    {bold(str(i))}.  {u.get('displayName','?')}  {muted(u.get('emailAddress',''))}")
                    while True:
                        i2 = prompt(f"Select user (1–{len(users)})")
                        if i2.isdigit() and 1 <= int(i2) <= len(users):
                            sel = users[int(i2) - 1]
                            field_changes["assignee"] = {"accountId": sel["accountId"]}
                            change_labels["assignee"] = sel.get("displayName", sel["accountId"])
                            print(green(f"  ✓ Assignee staged: {sel.get('displayName')}"))
                            break
                        print(red(f"  ✗ Please enter a number between 1 and {len(users)}."))

        elif idx == 3:  # Priority
            priorities = fetch_priorities(client)
            if not priorities:
                print(yellow("  ⚠ Could not fetch priorities — skipping."))
            else:
                for i, p in enumerate(priorities, start=1):
                    print(f"    {bold(str(i))}.  {p['name']}")
                while True:
                    i2 = prompt(f"Select priority (1–{len(priorities)})")
                    if i2.isdigit() and 1 <= int(i2) <= len(priorities):
                        cp = priorities[int(i2) - 1]
                        field_changes["priority"] = {"name": cp["name"]}
                        change_labels["priority"] = cp["name"]
                        print(green(f"  ✓ Priority staged: {cp['name']}"))
                        break
                    print(red(f"  ✗ Please enter a number between 1 and {len(priorities)}."))

        elif idx == 4:  # Due date
            while True:
                raw_date = prompt("Due date (e.g. 'tomorrow', 'next Friday', '2025-12-01')")
                if not raw_date.strip():
                    break
                parsed = parse_due_date(raw_date)
                if parsed:
                    field_changes["duedate"] = parsed
                    change_labels["duedate"] = parsed
                    print(green(f"  ✓ Due date staged: {parsed}"))
                    break

        elif idx == 5:  # Status transition
            print(muted("\n  Fetching available transitions…"))
            trans_data = client.get(f"/issue/{key}/transitions")
            transitions = trans_data.get("transitions", [])
            if not transitions:
                print(yellow("  ⚠ No transitions available for this issue."))
            else:
                for i, t in enumerate(transitions, start=1):
                    print(f"    {bold(str(i))}.  {t['name']}")
                while True:
                    i2 = prompt(f"Select transition (1–{len(transitions)})")
                    if i2.isdigit() and 1 <= int(i2) <= len(transitions):
                        pending_transition = transitions[int(i2) - 1]
                        print(green(f"  ✓ Transition staged: {pending_transition['name']}"))
                        break
                    print(red(f"  ✗ Please enter a number between 1 and {len(transitions)}."))

        elif idx == 6:  # Add comment
            print()
            new_comment = prompt_multiline("Comment text")
            if new_comment.strip():
                pending_comment = new_comment
                print(green("  ✓ Comment staged."))

        elif idx == 7:  # Done / next
            break

    return field_changes, change_labels, pending_transition, pending_comment


def _apply_changes(
    client: JiraClient,
    key: str,
    field_changes: dict,
    pending_transition: dict | None,
    pending_comment: str | None,
) -> None:
    """Apply staged changes for a single issue. Prints result per action."""
    if field_changes:
        client.put(f"/issue/{key}", {"fields": field_changes})
        print(green(f"  ✓ Fields updated on {key}."))
    if pending_transition:
        client.post(f"/issue/{key}/transitions", {"transition": {"id": pending_transition["id"]}})
        print(green(f"  ✓ {key} transitioned to '{pending_transition['name']}'."))
    if pending_comment:
        client.post(f"/issue/{key}/comment", {"body": text_to_adf(pending_comment)})
        print(green(f"  ✓ Comment added to {key}."))


def _print_pending_summary(
    change_labels: dict,
    pending_transition: dict | None,
    pending_comment: str | None,
) -> None:
    FIELD_LABELS = {
        "summary":     "Summary",
        "description": "Description",
        "assignee":    "Assignee",
        "priority":    "Priority",
        "duedate":     "Due date",
    }
    for k, human_label in FIELD_LABELS.items():
        if k in change_labels:
            print(f"  {bold(human_label + ':'):<22} {change_labels[k]}")
    if pending_transition:
        print(f"  {bold('Status:'):<22} → {pending_transition['name']}")
    if pending_comment:
        fl = pending_comment.splitlines()[0]
        preview = fl[:80] + ("…" if len(fl) > 80 or pending_comment.count("\n") > 0 else "")
        print(f"  {bold('Comment:'):<22} {preview}")


def cmd_bulk_update(client: JiraClient) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║       Jira — Bulk Update Issues      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    print()
    divider()
    print(bold("  Step 1 — Select issues to update"))
    divider()
    print(f"    {bold('1')}.  Enter issue keys directly")
    print(f"    {bold('2')}.  Browse / filter a project or user's issues")
    print()
    while True:
        choice = prompt("Enter number")
        if choice in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    keys: list[str] = []

    if choice == "1":
        print()
        while True:
            raw = prompt("Issue keys (comma-separated, e.g. PROJ-1, PROJ-2)")
            keys = [k.strip().upper() for k in raw.split(",") if k.strip()]
            if keys:
                break
            print(red("  ✗ Please enter at least one issue key."))
    else:
        keys = _browse_issues(client, action_label="select for bulk update", multi=True) or []
        if not keys:
            return

    print(green(f"\n  ✓ {len(keys)} issue(s) selected: {', '.join(keys)}\n"))

    # Per-issue edit loop
    staged: list[tuple[str, dict, dict, dict | None, str | None]] = []
    # Each entry: (key, field_changes, change_labels, pending_transition, pending_comment)

    for i, key in enumerate(keys, start=1):
        print()
        divider()
        print(bold(f"  Issue {i} of {len(keys)} — {cyan(key)}"))
        divider()
        print(muted("  Fetching…"))
        issue = client.get(f"/issue/{key}", params={"fields": "summary,status,priority,assignee,reporter,description,comment"})
        render_issue(issue)

        fc, cl, pt, pc = _collect_changes(client, key, done_label="Next issue / skip remaining edits")
        staged.append((key, fc, cl, pt, pc))

    # Batch summary
    has_any = any(fc or pt or pc for _, fc, _, pt, pc in staged)
    if not has_any:
        print(yellow("\n  ⚠ No changes staged for any issue. Nothing to apply."))
        return

    print()
    divider()
    print(bold("  Pending changes — all issues"))
    divider()
    for key, fc, cl, pt, pc in staged:
        if not fc and not pt and not pc:
            print(f"\n  {cyan(key)}: {muted('no changes')}")
            continue
        print(f"\n  {cyan(key)}:")
        _print_pending_summary(cl, pt, pc)

    if not confirm("Apply all staged changes?"):
        print(yellow("\n  ⚠ Aborted. No changes were applied."))
        return

    applied, skipped = 0, 0
    for key, fc, cl, pt, pc in staged:
        if not fc and not pt and not pc:
            skipped += 1
            continue
        _apply_changes(client, key, fc, pt, pc)
        applied += 1

    print()
    divider()
    print(bold(green(f"  ✓ Done! {applied} issue(s) updated." + (f" {skipped} skipped." if skipped else ""))))
    divider()
    print()


# ── Main ──────────────────────────────────────────────────────────────────────

USAGE = f"""
  {bold('Usage:')}  ticket <command>

  {bold('Commands:')}
    {cyan('view')}              Look up an issue by key or browse/filter a project
    {cyan('update')}            Edit fields and/or add a comment to an issue
    {cyan('create')}            Create a new issue
    {cyan('bulk-update')}       Update multiple issues, with per-issue change sets
    {cyan('bulk-create')}       Create multiple issues interactively or from a CSV file
    {cyan('git-convert')}       Import a GHE tracker issue as a new Jira issue
    {cyan('bulk-convert')}       Import multiple GHE tracker issues as Jira issues

  {bold('Required env vars:')}
    JIRA_BASE_URL    e.g. https://yourcompany.atlassian.net
    JIRA_EMAIL       your Atlassian account email
    JIRA_API_TOKEN   your Jira API token

  {bold('Optional env vars:')}
    GITHUB_TOKEN     Personal access token for github.ibm.com
"""

def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(USAGE)
        sys.exit(0)

    command = sys.argv[1].lower()
    if command not in ("view", "update", "create", "bulk-update", "bulk-create", "git-convert", "bulk-convert"):
        print(red(f"\n  ✗ Unknown command: '{command}'"))
        print(USAGE)
        sys.exit(1)

    base_url, email, token = load_env()
    client = JiraClient(base_url, email, token)

    if command == "view":
        cmd_view(client)
    elif command == "update":
        cmd_update(client)
    elif command == "create":
        cmd_create(client, base_url)
    elif command == "bulk-update":
        cmd_bulk_update(client)
    elif command == "bulk-create":
        cmd_bulk_create(client, base_url)
    elif command == "git-convert":
        cmd_git_to_jira(client, base_url)
    elif command == "bulk-convert":
        cmd_bulk_convert(client, base_url)


if __name__ == "__main__":
    main()
