"""commands/update.py — 'ticket update' and 'ticket bulk-update' commands."""

from __future__ import annotations

from ..core.adf import text_to_adf
from ..core.dates import parse_due_date
from ..core.jira_client import JiraClient
from ..core.ui import bold, cyan, divider, green, muted, prompt, prompt_multiline, red, yellow
from .helpers import (
    browse_issues,
    fetch_priorities,
    prompt_issue_key,
    render_issue,
)

_ISSUE_FIELDS = "summary,status,priority,assignee,reporter,description,comment"

_FIELD_LABELS = {
    "summary":     "Summary",
    "description": "Description",
    "assignee":    "Assignee",
    "priority":    "Priority",
    "duedate":     "Due date",
}

_EDIT_MENU = [
    "Summary",
    "Description",
    "Assignee",
    "Priority",
    "Due date",
    "Status (transition)",
    "Add comment",
]


# ── Shared edit-menu helpers ───────────────────────────────────────────────────

def _collect_changes(
    client: JiraClient,
    key: str,
    done_label: str = "Done — apply changes",
) -> tuple[dict, dict, dict | None, str | None]:
    """Run the interactive edit menu for a single issue and return staged changes.

    Returns (field_changes, change_labels, pending_transition, pending_comment).
    """
    field_changes:      dict       = {}
    change_labels:      dict[str, str] = {}
    pending_transition: dict | None    = None
    pending_comment:    str | None     = None

    menu = _EDIT_MENU + [done_label]

    while True:
        print()
        divider()
        print(bold("  What would you like to change?"))
        divider()
        for i, label in enumerate(menu, start=1):
            flag = ""
            if label == "Summary"             and "summary"     in field_changes: flag = green("  ✓ pending")
            if label == "Description"         and "description" in field_changes: flag = green("  ✓ pending")
            if label == "Assignee"            and "assignee"    in field_changes: flag = green("  ✓ pending")
            if label == "Priority"            and "priority"    in field_changes: flag = green("  ✓ pending")
            if label == "Due date"            and "duedate"     in field_changes: flag = green("  ✓ pending")
            if label == "Status (transition)" and pending_transition:             flag = green("  ✓ pending")
            if label == "Add comment"         and pending_comment:                flag = green("  ✓ pending")
            print(f"    {bold(str(i))}.  {label}{flag}")
        print()

        while True:
            raw = prompt("Enter number")
            if raw.isdigit() and 1 <= int(raw) <= len(menu):
                break
            print(red(f"  ✗ Please enter a number between 1 and {len(menu)}."))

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
                lines = val.splitlines()
                change_labels["description"] = (
                    lines[0][:80] + ("…" if len(lines[0]) > 80 or len(lines) > 1 else "")
                )
                print(green("  ✓ Description staged."))

        elif idx == 2:  # Assignee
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
                print()
                for i, p in enumerate(priorities, start=1):
                    print(f"    {bold(str(i))}.  {p['name']}")
                print()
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
            trans_data  = client.get(f"/issue/{key}/transitions")
            transitions = trans_data.get("transitions", [])
            if not transitions:
                print(yellow("  ⚠ No transitions available for this issue."))
            else:
                print()
                for i, t in enumerate(transitions, start=1):
                    print(f"    {bold(str(i))}.  {t['name']}")
                print()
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
    """Apply staged changes for a single issue."""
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
    for k, human_label in _FIELD_LABELS.items():
        if k in change_labels:
            print(f"  {bold(human_label + ':'):<22} {change_labels[k]}")
    if pending_transition:
        print(f"  {bold('Status:'):<22} → {pending_transition['name']}")
    if pending_comment:
        first_line = pending_comment.splitlines()[0]
        preview    = first_line[:80] + ("…" if len(first_line) > 80 or pending_comment.count("\n") > 0 else "")
        print(f"  {bold('Comment:'):<22} {preview}")


# ── Commands ──────────────────────────────────────────────────────────────────

def cmd_update(client: JiraClient) -> None:
    from ..ui import confirm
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
        key = prompt_issue_key()
    else:
        key = browse_issues(client, action_label="update", single_only=True)
        if not key:
            return

    print(muted("\n  Fetching…"))
    issue = client.get(f"/issue/{key}", params={"fields": _ISSUE_FIELDS})
    render_issue(issue)

    fc, cl, pt, pc = _collect_changes(client, key)

    has_changes = bool(fc) or pt or pc
    if not has_changes:
        print(yellow("\n  ⚠ No changes staged. Nothing to apply."))
        return

    print()
    divider()
    print(bold("  Pending changes"))
    divider()
    _print_pending_summary(cl, pt, pc)

    if not confirm(f"Apply these changes to {bold(key)}?"):
        print(yellow("\n  ⚠ Aborted. No changes were applied."))
        return

    _apply_changes(client, key, fc, pt, pc)

    print()
    divider()
    print(bold(green(f"  ✓ Done! {key} updated successfully.")))
    divider()
    print()


def cmd_bulk_update(client: JiraClient) -> None:
    from ..ui import confirm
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
        keys = browse_issues(client, action_label="select for bulk update", multi=True) or []
        if not keys:
            return

    print(green(f"\n  ✓ {len(keys)} issue(s) selected: {', '.join(keys)}\n"))

    # Collect staged changes per issue
    staged: list[tuple[str, dict, dict, dict | None, str | None]] = []
    for i, key in enumerate(keys, start=1):
        print()
        divider()
        print(bold(f"  Issue {i} of {len(keys)} — {cyan(key)}"))
        divider()
        print(muted("  Fetching…"))
        issue = client.get(f"/issue/{key}", params={"fields": _ISSUE_FIELDS})
        render_issue(issue)
        fc, cl, pt, pc = _collect_changes(client, key, done_label="Next issue / skip remaining edits")
        staged.append((key, fc, cl, pt, pc))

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
    print(bold(green(
        f"  ✓ Done! {applied} issue(s) updated." +
        (f" {skipped} skipped." if skipped else "")
    )))
    divider()
    print()
