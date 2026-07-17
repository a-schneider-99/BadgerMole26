"""commands/helpers.py — Shared interactive helpers used by multiple commands."""

from __future__ import annotations

import sys

from ..core.adf import adf_to_text, text_to_adf
from ..core.dates import parse_due_date
from ..integrations.ghe import _GHE_BASE, _GHE_OWNER, _GHE_REPO, ghe_fetch_issue, ghe_search_issues_by_assignee
from ..core.jira_client import JiraClient
from ..core.ui import (
    bold, cyan, divider, green, muted, prompt,
    prompt_multiline, red, yellow,
)


# ── Issue rendering ────────────────────────────────────────────────────────────

def render_issue(issue: dict) -> None:
    """Print a formatted summary card for a Jira issue."""
    fields   = issue.get("fields", {})
    key      = issue.get("key", "?")
    summary  = fields.get("summary", "(no summary)")
    status   = (fields.get("status")   or {}).get("name", "—")
    priority = (fields.get("priority") or {}).get("name", "—")
    assignee = (fields.get("assignee") or {}).get("displayName", "Unassigned")
    reporter = (fields.get("reporter") or {}).get("displayName", "—")

    print()
    divider()
    print(f"  {bold(cyan(key))}  {bold(summary)}")
    divider()
    print(f"  {'Status':<12} {yellow(status)}")
    print(f"  {'Priority':<12} {priority}")
    print(f"  {'Assignee':<12} {assignee}")
    print(f"  {'Reporter':<12} {reporter}")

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

    comments = (fields.get("comment") or {}).get("comments", [])
    if comments:
        print()
        print(f"  {bold('Comments')} {muted(f'(showing {min(5, len(comments))} of {len(comments)})')}")
        for c in comments[-5:]:
            author    = (c.get("author") or {}).get("displayName", "?")
            created   = c.get("created", "")[:10]
            body_text = adf_to_text(c.get("body")).strip()
            print()
            print(f"    {bold(author)} {muted(created)}")
            for line in body_text.splitlines()[:10]:
                print(f"      {line}")

    divider()


# ── Issue key prompts ──────────────────────────────────────────────────────────

def prompt_issue_key() -> str:
    """Prompt until the user enters a non-empty issue key. Returns the key uppercased."""
    while True:
        key = prompt("Issue key (e.g. PROJ-123)").upper()
        if key:
            return key
        print(red("  ✗ Issue key cannot be empty."))


def browse_issues(
    client: JiraClient,
    action_label: str = "view",
    multi: bool = False,
    single_only: bool = False,
) -> str | list[str] | None:
    """Browse/filter issues via JQL and let the user pick one (or many).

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

    jql_parts: list[str] = []
    if project:
        jql_parts.append(f"project = {project}")
    if assignee:
        if assignee.lower() == "me":
            jql_parts.append("assignee = currentUser()")
        else:
            jql_parts.append(
                f"assignee in membersOf(\"{assignee}\") OR assignee = \"{assignee}\""
            )
    jql_parts.append("ORDER BY updated DESC")
    jql = (
        " AND ".join(jql_parts[:-1]) + " " + jql_parts[-1]
        if len(jql_parts) > 1
        else jql_parts[0]
    )

    print(muted("\n  Searching…"))
    data = client.post("/search/jql", {
        "jql":        jql,
        "fields":     ["summary", "status", "priority", "assignee", "reporter", "description", "comment"],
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
    print(
        bold(f"  {len(issues)} issue{'s' if len(issues) != 1 else ''} found") +
        (f"  {muted(f'(showing {len(issues)} of {total})')}" if total > len(issues) else "")
    )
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
            suffix = (
                f"(1–{len(issues)})" if single_only
                else f"(1–{len(issues)}), or 0 to view all"
            )
            raw = prompt(f"Select an issue to {action_label} {suffix}")
            if not single_only and raw.strip() == "0":
                return [iss["key"] for iss in issues]
            if raw.isdigit() and 1 <= int(raw) <= len(issues):
                return issues[int(raw) - 1]["key"]
            limit_hint = (
                f"between 1 and {len(issues)}" if single_only
                else f"between 0 and {len(issues)}"
            )
            print(red(f"  ✗ Please enter a number {limit_hint}."))


# ── Jira field prompts ─────────────────────────────────────────────────────────

def fetch_priorities(client: JiraClient) -> list[dict]:
    """Return the list of priority objects from the Jira instance."""
    data = client.get("/priority")
    return data if isinstance(data, list) else []


def prompt_jira_project(client: JiraClient) -> tuple[str, dict]:
    """Prompt for project key and issue type; return (project_key, selected_type)."""
    while True:
        project_key = prompt("Project key (e.g. PROJ)").upper()
        if project_key:
            break
        print(red("  ✗ Project key cannot be empty."))

    print(muted("  Fetching issue types…"))
    meta        = client.get(f"/issue/createmeta/{project_key}/issuetypes")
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


def prompt_assignee(client: JiraClient) -> tuple[dict | None, str]:
    """Prompt for an assignee via email/display-name search or 'me'.

    Returns (assignee_field, display_name).  Both are empty/None if skipped.
    """
    query = prompt("Assignee — email/display name, 'me' to self-assign, or Enter to skip")
    if query.strip().lower() == "me":
        myself = client.get("/myself")
        return {"accountId": myself["accountId"]}, myself.get("displayName", "me")

    if not query.strip():
        return None, ""

    users_data = client.get("/user/search", params={"query": query, "maxResults": 10})
    users = users_data if isinstance(users_data, list) else []
    if not users:
        print(yellow("  ⚠ No users found — assignee will be unset."))
        return None, ""

    print()
    for i, u in enumerate(users, start=1):
        print(f"    {bold(str(i))}.  {u.get('displayName', '?')}  {muted(u.get('emailAddress', ''))}")
    print()
    while True:
        idx = prompt(f"Select assignee (1–{len(users)}), or 0 to skip")
        if idx == "0":
            return None, ""
        if idx.isdigit() and 1 <= int(idx) <= len(users):
            sel = users[int(idx) - 1]
            display = sel.get("displayName", "")
            print(green(f"  ✓ Assignee: {display}"))
            return {"accountId": sel["accountId"]}, display
        print(red(f"  ✗ Please enter a number between 0 and {len(users)}."))


def prompt_optional_fields(
    client: JiraClient,
) -> tuple[dict | None, str, dict | None, str | None]:
    """Prompt for Assignee, Priority, and Due date.

    Returns (assignee_field, assignee_display, priority_field, due_date).
    """
    assignee_field, assignee_display = prompt_assignee(client)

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


# ── GHE issue selection ────────────────────────────────────────────────────────

def print_gh_issues_table(issues: list[dict]) -> None:
    print()
    for i, iss in enumerate(issues, start=1):
        number  = iss.get("number", "?")
        title   = iss.get("title", "")[:60]
        labels  = ", ".join(lbl["name"] for lbl in iss.get("labels", []))
        label_s = f"  {muted('[' + labels + ']')}" if labels else ""
        print(f"    {bold(str(i))}.  #{number}  {title}{label_s}")
    print()


def select_gh_issues(single: bool) -> list[dict]:
    """Prompt the user to select one (single=True) or multiple GHE issues.

    Returns a list of raw GHE issue dicts.
    """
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
                    return [ghe_fetch_issue(number)]
                except RuntimeError as exc:
                    print(red(f"  ✗ {exc}"))
        else:
            while True:
                raw   = prompt("Issue numbers (comma-separated, e.g. 42, 43, 44)")
                parts = [p.strip() for p in raw.split(",") if p.strip()]
                if not parts:
                    print(red("  ✗ Please enter at least one issue number."))
                    continue
                if not all(p.isdigit() for p in parts):
                    print(red("  ✗ All entries must be numeric issue numbers."))
                    continue
                fetched: list[dict] = []
                for num in [int(p) for p in parts]:
                    print(muted(f"  Fetching #{num}…"))
                    try:
                        fetched.append(ghe_fetch_issue(num))
                    except RuntimeError as exc:
                        print(red(f"  ✗ #{num}: {exc}"))
                if fetched:
                    return fetched
                print(red("  ✗ No issues could be fetched. Please try again."))

    else:  # assignee search
        issues: list[dict] = []
        while not issues:
            login = prompt("GitHub username (login) to search by assignee")
            if not login.strip():
                print(red("  ✗ Username cannot be empty."))
                continue
            print(muted(f"  Fetching open issues assigned to '{login}'…"))
            try:
                issues = ghe_search_issues_by_assignee(login.strip())
            except RuntimeError as exc:
                print(red(f"  ✗ {exc}"))
                continue
            if not issues:
                print(yellow(f"  ⚠ No open issues found for '{login}'. Try a different username."))

        print_gh_issues_table(issues)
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

    return []  # unreachable; satisfies type checker
