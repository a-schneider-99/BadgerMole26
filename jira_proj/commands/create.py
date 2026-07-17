"""commands/create.py — 'ticket create' and 'ticket bulk-create' commands."""

from __future__ import annotations

import csv
import sys

from ..core.adf import text_to_adf
from ..core.dates import parse_due_date
from ..core.jira_client import JiraClient
from ..core.ui import (
    bold, cyan, divider, green, muted, prompt,
    prompt_multiline, red, yellow,
)
from .helpers import fetch_priorities, prompt_assignee, prompt_jira_project

_CSV_FIELDS = {"project_key", "issue_type", "summary", "description", "assignee", "priority", "due_date"}
_META_KEYS  = {"_type_name", "_assignee_display"}


# ── Shared table helper ────────────────────────────────────────────────────────

def _print_issues_table(issues: list[dict]) -> None:
    """Print a compact preview table of staged issues."""
    row_fmt = "  {:<4} {:<8} {:<10} {:<38} {:<16} {:<10} {:<12}"
    headers = ["#", "Project", "Type", "Summary", "Assignee", "Priority", "Due date"]
    print()
    divider()
    print(bold(row_fmt.format(*headers)))
    divider()
    for i, f in enumerate(issues, start=1):
        proj = f.get("project", {}).get("key", "?")
        typ  = f.get("_type_name", "?")[:10]
        summ = f.get("summary", "")[:38]
        asgn = f.get("_assignee_display", "")[:16]
        prio = (f.get("priority") or {}).get("name", "")[:10]
        due  = f.get("duedate", "")[:12]
        print(row_fmt.format(i, proj, typ, summ, asgn, prio, due))
    divider()


# ── CSV ingestion ─────────────────────────────────────────────────────────────

def _collect_issues_csv(client: JiraClient, path: str) -> tuple[list[dict], list[str]]:
    """Read a CSV file and resolve each row into a Jira fields dict."""
    issues:     list[dict] = []
    errors:     list[str]  = []
    type_cache: dict[str, list[dict]] = {}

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
            project_key = row.get("project_key", "").upper()
            issue_type  = row.get("issue_type", "")
            summary     = row.get("summary", "")

            if not project_key or not issue_type or not summary:
                errors.append(
                    f"Row {row_num}: missing required field(s) — project_key, issue_type, summary."
                )
                continue

            if project_key not in type_cache:
                meta = client.get(f"/issue/createmeta/{project_key}/issuetypes")
                type_cache[project_key] = meta.get("issueTypes", [])

            matched_type = next(
                (t for t in type_cache[project_key] if t["name"].lower() == issue_type.lower()),
                None,
            )
            if not matched_type:
                errors.append(
                    f"Row {row_num}: issue type '{issue_type}' not found in project '{project_key}'."
                )
                continue

            fields: dict = {
                "project":           {"key": project_key},
                "issuetype":         {"id": matched_type["id"]},
                "summary":           summary,
                "_type_name":        matched_type["name"],
                "_assignee_display": "",
            }

            if row.get("description", "").strip():
                fields["description"] = text_to_adf(row["description"])

            if row.get("assignee", "").strip():
                users_data = client.get("/user/search", params={"query": row["assignee"], "maxResults": 1})
                users = users_data if isinstance(users_data, list) else []
                if not users:
                    errors.append(
                        f"Row {row_num}: assignee '{row['assignee']}' not found "
                        "— row will be created without assignee."
                    )
                else:
                    fields["assignee"]          = {"accountId": users[0]["accountId"]}
                    fields["_assignee_display"] = users[0].get("displayName", row["assignee"])

            if row.get("priority", "").strip():
                fields["priority"] = {"name": row["priority"]}

            if row.get("due_date", "").strip():
                parsed_date = parse_due_date(row["due_date"])
                if parsed_date:
                    fields["duedate"] = parsed_date
                else:
                    errors.append(
                        f"Row {row_num}: could not parse due_date '{row['due_date']}' — field skipped."
                    )

            issues.append(fields)

    return issues, errors


# ── create command ─────────────────────────────────────────────────────────────

def cmd_create(client: JiraClient, base_url: str) -> None:
    from ..ui import confirm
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
            print(green(f"\n  ✓ Issue type: {selected_type['name']}\n"))
            break
        print(red(f"  ✗ Please enter a number between 1 and {len(issue_types)}."))

    # Step 3: Required + optional fields
    print()
    divider()
    print(bold("  Step 3 of 3 — Required fields"))
    divider()
    while True:
        summary = prompt("Summary (required)")
        if summary:
            break
        print(red("  ✗ Summary cannot be empty."))

    print()
    divider()
    print(bold("  Optional fields") + muted("  (press Enter to skip each one)"))
    divider()

    print()
    raw_desc        = prompt_multiline("Description (blank line to finish, or just press Enter twice to skip)")
    description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None

    assignee_field, assignee_display = prompt_assignee(client)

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

    # Pre-submission preview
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

    fields: dict = {
        "project":   {"key": project_key},
        "issuetype": {"id": selected_type["id"]},
        "summary":   summary,
    }
    if description_adf: fields["description"] = description_adf
    if assignee_field:  fields["assignee"]    = assignee_field
    if priority_field:  fields["priority"]    = priority_field
    if due_date_val:    fields["duedate"]     = due_date_val

    result    = client.post("/issue", {"fields": fields})
    new_key   = result.get("key", "?")
    issue_url = f"{base_url}/browse/{new_key}"

    print()
    divider()
    print(bold(green(f"  ✓ Created: {new_key}")))
    print(f"  {cyan(issue_url)}")
    divider()
    print()


# ── bulk-create command ────────────────────────────────────────────────────────

def cmd_bulk_create(client: JiraClient, base_url: str) -> None:
    from ..ui import confirm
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

    staged:     list[dict] = []
    csv_errors: list[str]  = []

    if mode == "1":
        print()
        print(bold("  Enter each issue in turn. Type 'done' at the project key prompt to finish.\n"))
        issue_num = 1
        while True:
            print(bold(f"\n  Issue #{issue_num}"))
            raw_pk = prompt("Project key (e.g. PROJ), or 'done' to finish").upper()
            if raw_pk in ("DONE", ""):
                break

            meta        = client.get(f"/issue/createmeta/{raw_pk}/issuetypes")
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
            raw_desc        = prompt_multiline("Description")
            description_adf = text_to_adf(raw_desc) if raw_desc.strip() else None

            assignee_field, assignee_display = prompt_assignee(client)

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
                "project":           {"key": raw_pk},
                "issuetype":         {"id": selected_type["id"]},
                "summary":           summary,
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

    created = 0
    for i, entry in enumerate(staged, start=1):
        fields  = {k: v for k, v in entry.items() if k not in _META_KEYS}
        result  = client.post("/issue", {"fields": fields})
        new_key = result.get("key", "?")
        print(green(f"  ✓ [{i}/{len(staged)}] Created: {new_key}  {muted(base_url + '/browse/' + new_key)}"))
        created += 1

    print()
    divider()
    print(bold(green(f"  ✓ Done! {created} issue(s) created.")))
    divider()
    print()
