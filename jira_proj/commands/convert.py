"""commands/convert.py — GHE ↔ Jira conversion commands.

Handles:
  ticket git-convert        Import one GHE issue → Jira
  ticket bulk-git-convert   Import multiple GHE issues → Jira
  ticket jira-convert       Export one Jira issue → GHE
  ticket bulk-jira-convert  Export multiple Jira issues → GHE
"""

from __future__ import annotations

from ..core.adf import adf_to_text, text_to_adf
from ..integrations.ghe import (
    _GHE_BASE, _GHE_OWNER, _GHE_REPO,
    ghe_create_issue,
    ghe_update_issue_title,
)
from ..core.jira_client import JiraClient
from ..core.ui import bold, cyan, divider, green, muted, prompt, red, yellow
from .helpers import (
    browse_issues,
    fetch_priorities,
    print_gh_issues_table,
    prompt_assignee,
    prompt_issue_key,
    prompt_jira_project,
    prompt_optional_fields,
    select_gh_issues,
)


# ── Duplicate-summary detection ───────────────────────────────────────────────

def _find_duplicate_summaries(
    client: JiraClient,
    project_key: str,
    summary: str,
    gh_number: int | None = None,
) -> list[dict]:
    """Search Jira for a likely duplicate of *summary* in *project_key*.

    When *gh_number* is given the check looks for the cross-link suffix
    '[#<gh_number>]' — authoritative evidence the GHE issue was already imported.
    Without *gh_number* falls back to a JQL fuzzy summary search.
    """
    if gh_number is not None:
        escaped_tag = f"[#{gh_number}]".replace('"', '\\"')
        jql = f'project = "{project_key}" AND summary ~ "{escaped_tag}" ORDER BY updated DESC'
    else:
        escaped = summary.replace('"', '\\"')
        jql = f'project = "{project_key}" AND summary ~ "{escaped}" ORDER BY updated DESC'

    try:
        data = client.post("/search/jql", {
            "jql":        jql,
            "maxResults": 10,
            "fields":     ["summary", "assignee", "duedate", "status"],
        })
    except SystemExit:
        return []

    issues = data.get("issues", []) if isinstance(data, dict) else []
    if gh_number is not None:
        suffix = f"[#{gh_number}]"
        issues = [i for i in issues if i.get("fields", {}).get("summary", "").endswith(suffix)]
    return issues


def _render_duplicate_matches(matches: list[dict], base_url: str) -> None:
    col_key, col_sum, col_ass, col_due = 12, 48, 20, 12
    print(yellow("  ⚠ Possible duplicate(s) found in this project:"))
    print()
    print(bold(
        f"  {'Key':<{col_key}}  {'Summary':<{col_sum}}  "
        f"{'Assignee':<{col_ass}}  {'Due date':<{col_due}}"
    ))
    print("  " + "─" * (col_key + col_sum + col_ass + col_due + 8))
    for issue in matches:
        key     = issue.get("key", "?")
        fields  = issue.get("fields", {})
        sum_txt = fields.get("summary", "")[:col_sum]
        ass     = (fields.get("assignee") or {}).get("displayName", "—")[:col_ass]
        due     = fields.get("duedate") or "—"
        print(f"  {key:<{col_key}}  {sum_txt:<{col_sum}}  {ass:<{col_ass}}  {due:<{col_due}}")
    print()


def _check_single_duplicate(
    client: JiraClient,
    base_url: str,
    project_key: str,
    summary: str,
    gh_number: int | None = None,
) -> bool:
    """Returns True if the user wants to proceed (no duplicates or user confirmed)."""
    from ..ui import confirm
    print(muted("  Checking for duplicate issues in Jira…"))
    matches = _find_duplicate_summaries(client, project_key, summary, gh_number=gh_number)
    if not matches:
        return True
    print()
    _render_duplicate_matches(matches, base_url)
    return confirm("Possible duplicate(s) exist. Create this issue anyway?")


def _deduplicate_staged(
    client: JiraClient, base_url: str, staged: list[tuple[dict, dict]]
) -> list[tuple[dict, dict]]:
    """Check every staged issue for duplicates and let the user remove issues.

    Returns the (possibly reduced) staged list.
    """
    from ..ui import confirm
    print(muted(f"  Checking {len(staged)} issue(s) for duplicate issues in Jira…"))

    hits: dict[int, list[dict]] = {}
    for i, (gh, jf) in enumerate(staged):
        project_key = jf["project"]["key"]
        summary     = jf["summary"]
        gh_number   = gh.get("number") if gh else None
        matches     = _find_duplicate_summaries(client, project_key, summary, gh_number=gh_number)
        if matches:
            hits[i] = matches

    if not hits:
        print(green("  ✓ No duplicate summaries found."))
        return staged

    col_idx, col_num, col_sum = 4, 6, 44
    print()
    print(yellow(f"  ⚠ {len(hits)} staged issue(s) have possible duplicates in Jira:"))
    print()
    print(bold(f"  {'#':<{col_idx}}  {'GHE':<{col_num}}  {'New summary':<{col_sum}}  Existing matches"))
    print("  " + "─" * 80)
    for i, (gh, jf) in enumerate(staged):
        if i not in hits:
            continue
        gh_num  = str(gh.get("number", "?"))
        summary = jf["summary"][:col_sum]
        print(f"  {i + 1:<{col_idx}}  #{gh_num:<{col_num - 1}}  {summary:<{col_sum}}")
        for m in hits[i]:
            mkey   = m.get("key", "?")
            mf     = m.get("fields", {})
            mass   = (mf.get("assignee") or {}).get("displayName", "—")
            mdue   = mf.get("duedate") or "—"
            msum   = mf.get("summary", "")[:50]
            print(
                f"  {'':>{col_idx}}  {'':>{col_num}}    "
                f"{cyan(mkey)}  {msum}  {muted('assignee: ' + mass + '  due: ' + mdue)}"
            )
        print()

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
            raw   = prompt(f"Enter numbers to remove (e.g. 1, 3) from 1–{len(staged)}")
            parts = [p.strip() for p in raw.split(",") if p.strip()]
            to_remove: set[int] = set()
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
            kept         = [(i, gh, jf) for i, (gh, jf) in enumerate(staged) if i not in to_remove]
            removed_nums = [str(staged[i][0].get("number", "?")) for i in to_remove]
            print(yellow(f"  ⚠ Removed GHE #{', #'.join(removed_nums)} from batch."))
            if not kept:
                print(yellow("  ⚠ No issues remaining. Nothing to create."))
                return []
            return [(gh, jf) for _, gh, jf in kept]
        print(red("  ✗ Please enter 'a', 'n', or 'r'."))


# ── Cross-link helper ─────────────────────────────────────────────────────────

def _cross_link(
    jira_key: str,
    jira_summary: str,
    gh_number: int,
    gh_title: str,
) -> tuple[str, str]:
    """Return (new_jira_summary, new_gh_title) with cross-link bracket suffixes."""
    j = jira_summary if f"[#{gh_number}]" in jira_summary else f"{jira_summary} [#{gh_number}]"
    g = gh_title     if f"[{jira_key}]"   in gh_title     else f"{gh_title} [{jira_key}]"
    return j, g


# ── Staged-create helper ──────────────────────────────────────────────────────

def _print_staged_table(staged: list[tuple[dict, dict]]) -> None:
    col_num, col_sum, col_proj, col_type, col_pri = 6, 50, 8, 12, 10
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
    """POST each staged issue, cross-link both sides, and print results."""
    created: list[str] = []
    failed:  list[str] = []

    for gh, jf in staged:
        gh_num   = gh.get("number", "?")
        gh_title = gh.get("title", "")
        # Strip display-hint keys before posting
        clean             = {k: v for k, v in jf.items() if not (isinstance(v, dict) and "_name" in v)}
        clean["issuetype"] = {"id": jf["issuetype"]["id"]}
        try:
            result          = client.post("/issue", {"fields": clean})
            new_key         = result.get("key", "?")
            orig_summary    = clean.get("summary", "")
            created.append(new_key)
            new_jira_sum, new_gh_title = _cross_link(new_key, orig_summary, gh_num, gh_title)
            client.put(f"/issue/{new_key}", {"fields": {"summary": new_jira_sum}})
            try:
                ghe_update_issue_title(gh_num, new_gh_title)
            except Exception as gh_exc:
                print(yellow(f"  ⚠ Could not update GHE #{gh_num} title: {gh_exc}"))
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


def _build_jira_fields_from_gh(
    gh_issue: dict,
    project_key: str,
    selected_type: dict,
    assignee_field: dict | None,
    priority_field: dict | None,
    due_date_val: str | None,
) -> dict:
    """Build a Jira fields payload from a GHE issue dict."""
    gh_number = gh_issue.get("number", 0)
    gh_url    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")
    gh_body   = gh_issue.get("body") or ""
    summary   = gh_issue.get("title", f"GHE #{gh_number}")
    backlink  = f"\n\n---\n_Imported from GitHub: {gh_url}_"
    desc_text = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"

    fields: dict = {
        "project":     {"key": project_key},
        "issuetype":   {"id": selected_type["id"]},
        "summary":     summary,
        "description": text_to_adf(desc_text),
    }
    if assignee_field: fields["assignee"] = assignee_field
    if priority_field: fields["priority"] = priority_field
    if due_date_val:   fields["duedate"]  = due_date_val
    return fields


# ── Uniform / per-issue bulk helpers ─────────────────────────────────────────

def _bulk_uniform(client: JiraClient, base_url: str, gh_issues: list[dict]) -> None:
    from ..ui import confirm
    print()
    divider()
    print(bold("  Step 2 of 3 — Jira settings") + muted("  (applied to all issues)"))
    divider()
    print()
    project_key, selected_type = prompt_jira_project(client)
    print()
    assignee_field, assignee_display, priority_field, due_date_val = prompt_optional_fields(client)

    staged: list[tuple[dict, dict]] = []
    for gh in gh_issues:
        jf = _build_jira_fields_from_gh(
            gh, project_key, selected_type, assignee_field, priority_field, due_date_val
        )
        jf["issuetype"]["_name"] = selected_type["name"]
        staged.append((gh, jf))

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
    from ..ui import confirm
    total  = len(gh_issues)
    staged: list[tuple[dict, dict]] = []

    for idx, gh in enumerate(gh_issues, start=1):
        gh_num   = gh.get("number", "?")
        gh_title = gh.get("title", "")
        gh_body  = gh.get("body") or ""
        gh_url   = gh.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_num}")
        gh_labels = [lbl["name"] for lbl in gh.get("labels", [])]

        print()
        divider()
        print(bold(f"  Issue {idx} of {total}  —  #{gh_num}"))
        divider()
        print(f"  {bold('Title:')}  {gh_title}")
        if gh_labels:
            print(f"  {bold('Labels:')} {', '.join(gh_labels)}")
        print(f"  {bold('URL:')}    {cyan(gh_url)}")

        print()
        print(bold("  Project & issue type"))
        print()
        project_key, selected_type = prompt_jira_project(client)

        backlink     = f"\n\n---\n_Imported from GitHub: {gh_url}_"
        default_desc = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"

        print()
        print(muted(f"  GitHub title: {gh_title}"))
        from ..ui import prompt_multiline
        summary_raw = prompt("Summary (press Enter to use GitHub title)")
        summary     = summary_raw.strip() if summary_raw.strip() else gh_title
        print(green(f"  ✓ Summary: {summary}"))

        print()
        print(muted("  GitHub body will be used as description (press Enter to accept, or type 'edit'):"))
        print(muted(f"  {default_desc[:120]}{'…' if len(default_desc) > 120 else ''}"))
        print()
        desc_choice     = prompt("Press Enter to use GitHub body, or type 'edit' to replace")
        description_adf = (
            text_to_adf(prompt_multiline("Description (blank line to finish)"))
            if desc_choice.strip().lower() == "edit"
            else text_to_adf(default_desc)
        )

        print()
        print(bold("  Optional fields") + muted("  (press Enter to skip each one)"))
        print()
        assignee_field, assignee_display, priority_field, due_date_val = prompt_optional_fields(client)

        jf: dict = {
            "project":   {"key": project_key},
            "issuetype": {"id": selected_type["id"], "_name": selected_type["name"]},
            "summary":   summary,
        }
        if description_adf: jf["description"] = description_adf
        if assignee_field:  jf["assignee"]    = assignee_field
        if priority_field:  jf["priority"]    = priority_field
        if due_date_val:    jf["duedate"]     = due_date_val

        staged.append((gh, jf))
        print(green(f"\n  ✓ #{gh_num} staged."))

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


# ── git-convert ───────────────────────────────────────────────────────────────

def cmd_git_convert(client: JiraClient, base_url: str) -> None:
    from ..ui import confirm
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║    Jira — Import from GHE Tracker    ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    print()
    divider()
    print(bold("  Step 1 of 4 — Select GitHub issue"))
    divider()
    gh_issue  = select_gh_issues(single=True)[0]
    gh_title  = gh_issue.get("title", "")
    gh_number = gh_issue.get("number", 0)
    gh_url    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")
    gh_labels = [lbl["name"] for lbl in gh_issue.get("labels", [])]

    print()
    print(f"  {bold('Title:')}  {gh_title}")
    if gh_labels:
        print(f"  {bold('Labels:')} {', '.join(gh_labels)}")
    print(f"  {bold('URL:')}    {cyan(gh_url)}")

    print()
    divider()
    print(bold("  Step 2 of 4 — Project & issue type"))
    divider()
    print()
    project_key, selected_type = prompt_jira_project(client)

    gh_body      = gh_issue.get("body") or ""
    backlink     = f"\n\n---\n_Imported from GitHub: {gh_url}_"
    default_desc = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"

    print()
    divider()
    print(bold("  Step 3 of 4 — Summary & description") + muted("  (pre-filled from GHE issue)"))
    divider()
    print()
    print(muted(f"  GitHub title: {gh_title}"))
    summary_raw = prompt("Summary (press Enter to use GitHub title)")
    summary     = summary_raw.strip() if summary_raw.strip() else gh_title
    print(green(f"  ✓ Summary: {summary}"))

    print()
    print(muted("  GitHub body will be used as description (press Enter to accept, or type 'edit'):"))
    print(muted(f"  {default_desc[:120]}{'…' if len(default_desc) > 120 else ''}"))
    print()
    from ..ui import prompt_multiline
    desc_choice     = prompt("Press Enter to use GitHub body, or type 'edit' to write a new description")
    description_adf = (
        text_to_adf(prompt_multiline("Description (blank line to finish)"))
        if desc_choice.strip().lower() == "edit"
        else text_to_adf(default_desc)
    )

    print()
    divider()
    print(bold("  Step 4 of 4 — Optional fields") + muted("  (press Enter to skip each one)"))
    divider()
    print()
    assignee_field, assignee_display, priority_field, due_date_val = prompt_optional_fields(client)

    print()
    if not _check_single_duplicate(client, base_url, project_key, summary, gh_number=gh_number):
        print(yellow("\n  ⚠ Aborted. No issue was created."))
        return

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
    if assignee_field:  print(f"  {'Assignee':<12} {assignee_display}")
    if priority_field:  print(f"  {'Priority':<12} {priority_field['name']}")
    if due_date_val:    print(f"  {'Due date':<12} {due_date_val}")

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

    new_jira_summary, new_gh_title = _cross_link(new_key, summary, gh_number, gh_title)

    client.put(f"/issue/{new_key}", {"fields": {"summary": new_jira_summary}})
    try:
        ghe_update_issue_title(gh_number, new_gh_title)
        print(green(f"  ✓ GHE #{gh_number} title updated to include {new_key}."))
    except Exception as exc:
        print(yellow(f"  ⚠ Could not update GHE title: {exc}"))

    print()
    divider()
    print(bold(green(f"  ✓ Created: {new_key}")))
    print(f"  {cyan(issue_url)}")
    divider()
    print()


# ── bulk-git-convert ──────────────────────────────────────────────────────────

def cmd_bulk_git_convert(client: JiraClient, base_url: str) -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║  Jira — Bulk Import from GHE Tracker ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    print()
    divider()
    print(bold("  Step 1 of 3 — Select GitHub issues"))
    divider()
    gh_issues = select_gh_issues(single=False)
    print()
    print(green(f"  ✓ {len(gh_issues)} issue(s) selected."))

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


# ── jira-convert ──────────────────────────────────────────────────────────────

def cmd_jira_convert(client: JiraClient, base_url: str) -> None:
    from ..ui import confirm
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║    Jira — Export to GHE Tracker      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    print()
    divider()
    print(bold("  Step 1 of 3 — Select Jira issue"))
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
        jira_key = prompt_issue_key()
    else:
        jira_key = browse_issues(client, action_label="export", single_only=True)
        if not jira_key:
            return

    print(muted("\n  Fetching Jira issue…"))
    issue        = client.get(f"/issue/{jira_key}", params={"fields": "summary,description,comment"})
    jira_fields  = issue.get("fields", {})
    jira_summary = jira_fields.get("summary", "")
    jira_desc    = adf_to_text(jira_fields.get("description")).strip()

    print()
    print(f"  {bold('Key:')}     {cyan(jira_key)}")
    print(f"  {bold('Summary:')} {jira_summary}")

    print()
    divider()
    print(bold("  Step 2 of 3 — GHE issue title & body") + muted("  (pre-filled from Jira)"))
    divider()
    print()
    print(muted(f"  Jira summary: {jira_summary}"))
    title_raw = prompt("GHE title (press Enter to use Jira summary)")
    gh_title  = title_raw.strip() if title_raw.strip() else jira_summary
    print(green(f"  ✓ Title: {gh_title}"))

    backlink     = f"\n\n---\n_Exported from Jira: {base_url}/browse/{jira_key}_"
    default_body = (jira_desc + backlink) if jira_desc else f"_Exported from Jira: {base_url}/browse/{jira_key}_"
    print()
    print(muted("  Jira description will be used as body (press Enter to accept, or type 'edit'):"))
    print(muted(f"  {default_body[:120]}{'…' if len(default_body) > 120 else ''}"))
    print()
    from ..ui import prompt_multiline
    body_choice = prompt("Press Enter to use Jira description, or type 'edit' to write a new body")
    gh_body     = (
        prompt_multiline("Body (blank line to finish)") or default_body
        if body_choice.strip().lower() == "edit"
        else default_body
    )

    print()
    divider()
    print(bold("  Step 3 of 3 — Confirm"))
    divider()
    print(f"  {bold('Title:'):<12} {gh_title}")
    print(f"  {bold('Body:'):<12} {gh_body[:80]}{'…' if len(gh_body) > 80 else ''}")
    print()

    if not confirm(f"Create this GHE issue and link it to {bold(jira_key)}?"):
        print(yellow("\n  ⚠ Aborted. No issue was created."))
        return

    gh_issue  = ghe_create_issue(gh_title, gh_body)
    gh_number = gh_issue.get("number", 0)
    gh_url    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")

    new_jira_summary, new_gh_title = _cross_link(jira_key, jira_summary, gh_number, gh_title)

    client.put(f"/issue/{jira_key}", {"fields": {"summary": new_jira_summary}})
    try:
        ghe_update_issue_title(gh_number, new_gh_title)
    except Exception as exc:
        print(yellow(f"  ⚠ Could not update GHE title: {exc}"))

    print()
    divider()
    print(bold(green(f"  ✓ Created GHE #{gh_number}")))
    print(f"  {cyan(gh_url)}")
    print(green(f"  ✓ Jira {jira_key} summary updated with [#{gh_number}]."))
    divider()
    print()


# ── bulk-jira-convert ─────────────────────────────────────────────────────────

def cmd_bulk_jira_convert(client: JiraClient, base_url: str) -> None:
    from ..ui import confirm
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║  Jira — Bulk Export to GHE Tracker   ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print(muted(f"  Repository: {_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}"))

    print()
    divider()
    print(bold("  Step 1 of 3 — Select Jira issues"))
    divider()
    print()
    print(f"    {bold('1')}.  Enter issue keys directly (comma-separated)")
    print(f"    {bold('2')}.  Browse / filter a project")
    print()
    while True:
        choice = prompt("Enter number")
        if choice in ("1", "2"):
            break
        print(red("  ✗ Please enter 1 or 2."))

    jira_keys: list[str] = []
    if choice == "1":
        while True:
            raw_keys = prompt("Issue keys (e.g. PROJ-1, PROJ-2)")
            parts    = [p.strip().upper() for p in raw_keys.split(",") if p.strip()]
            if parts:
                jira_keys = parts
                break
            print(red("  ✗ Please enter at least one issue key."))
    else:
        result = browse_issues(client, action_label="export", multi=True)
        if not result:
            return
        jira_keys = result if isinstance(result, list) else [result]

    print(green(f"\n  ✓ {len(jira_keys)} issue(s) selected: {', '.join(jira_keys)}"))

    print()
    divider()
    print(bold("  Step 2 of 3 — Review"))
    divider()
    print(muted("  Fetching Jira issue summaries…"))
    previews: list[tuple[str, str]] = []
    for key in jira_keys:
        try:
            iss  = client.get(f"/issue/{key}", params={"fields": "summary"})
            summ = iss.get("fields", {}).get("summary", key)
            previews.append((key, summ))
            print(f"  {cyan(key)}  {summ}")
        except SystemExit:
            print(red(f"  ✗ Could not fetch {key} — skipping."))

    if not previews:
        print(red("\n  ✗ No valid issues to export."))
        return

    print()
    divider()
    print(bold("  Step 3 of 3 — Confirm"))
    divider()
    if not confirm(f"Create {len(previews)} GHE issue(s) from these Jira issues?"):
        print(yellow("\n  ⚠ Aborted. No issues were created."))
        return

    created = 0
    failed  = 0
    print()
    for jira_key, jira_summary in previews:
        try:
            iss       = client.get(f"/issue/{jira_key}", params={"fields": "summary,description"})
            jira_desc = adf_to_text(iss.get("fields", {}).get("description")).strip()
            backlink  = f"\n\n---\n_Exported from Jira: {base_url}/browse/{jira_key}_"
            gh_body   = (jira_desc + backlink) if jira_desc else f"_Exported from Jira: {base_url}/browse/{jira_key}_"
            gh_issue  = ghe_create_issue(jira_summary, gh_body)
            gh_number = gh_issue.get("number", 0)
            gh_url    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")

            new_jira_sum, new_gh_title = _cross_link(jira_key, jira_summary, gh_number, jira_summary)
            client.put(f"/issue/{jira_key}", {"fields": {"summary": new_jira_sum}})
            try:
                ghe_update_issue_title(gh_number, new_gh_title)
            except Exception as gh_exc:
                print(yellow(f"  ⚠ Could not update GHE #{gh_number} title: {gh_exc}"))
            print(green(f"  ✓ {jira_key} → GHE #{gh_number}  {gh_url}"))
            created += 1
        except Exception as exc:  # noqa: BLE001
            print(red(f"  ✗ {jira_key} failed: {exc}"))
            failed += 1

    print()
    divider()
    print(bold(green(f"  ✓ {created} GHE issue(s) created.")))
    if failed:
        print(yellow(f"  ⚠ {failed} issue(s) failed."))
    divider()
    print()
