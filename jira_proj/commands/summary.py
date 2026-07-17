"""commands/summary.py — 'ticket summary' AI-powered issue summary command."""

from __future__ import annotations

from ..core.adf import adf_to_text
from ..integrations.ghe import (
    ghe_fetch_issue,
    ghe_get_comments,
    ghe_get_pull_requests,
    is_noise_comment,
    extract_gh_number_from_summary,
)
from ..core.jira_client import JiraClient
from ..core.ui import bold, cyan, divider, green, muted, prompt, red, yellow
from ..integrations.watsonx_client import WatsonxClient
from .helpers import browse_issues, prompt_issue_key, select_gh_issues


def cmd_summary(client: JiraClient, base_url: str) -> None:
    """Generate an AI-powered summary of a Jira issue, a GHE issue, or a linked pair.

    Fetches all available metadata — fields, comments, sprint, worklogs, and
    pull requests — then asks watsonx.ai (Granite) to produce a concise
    structured plain-text summary.  Requires WATSONX_API_KEY and
    WATSONX_PROJECT_ID to be set.
    """
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║        Jira — Issue Summary          ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    wx = WatsonxClient.from_env()
    if not wx:
        print(red(
            "\n  ✗ WATSONX_API_KEY and WATSONX_PROJECT_ID are required for this command.\n"
            "    Run 'python3 setup.py' to configure them, or set the env vars manually.\n"
        ))
        return

    # Step 1: choose source
    print()
    divider()
    print(bold("  Step 1 — Choose what to summarise"))
    divider()
    print(f"    {bold('1')}.  Jira issue only")
    print(f"    {bold('2')}.  GHE issue only")
    print(f"    {bold('3')}.  Linked pair  (Jira issue + its cross-linked GHE counterpart)")
    print()
    while True:
        mode = prompt("Enter number")
        if mode in ("1", "2", "3"):
            break
        print(red("  ✗ Please enter 1, 2, or 3."))

    snapshot: dict = {}
    jira_key: str  = ""

    # Step 2a: Fetch Jira data
    if mode in ("1", "3"):
        print()
        divider()
        print(bold("  Jira issue"))
        divider()
        print(f"    {bold('1')}.  Enter issue key directly")
        print(f"    {bold('2')}.  Browse / filter a project")
        print()
        while True:
            sel = prompt("Enter number")
            if sel in ("1", "2"):
                break
            print(red("  ✗ Please enter 1 or 2."))

        if sel == "1":
            print()
            jira_key = prompt_issue_key()
        else:
            result = browse_issues(client, action_label="summarise", single_only=True)
            if not result or not isinstance(result, str):
                return
            jira_key = result

        print(muted("\n  Fetching Jira issue…"))
        issue = client.get(
            f"/issue/{jira_key}",
            params={
                "fields": (
                    "summary,description,status,priority,assignee,reporter,"
                    "labels,duedate,created,updated,comment,worklog,"
                    "customfield_10020"   # sprint — standard Jira Cloud field
                ),
            },
        )
        fields = issue.get("fields", {})

        worklogs_raw = (fields.get("worklog") or {}).get("worklogs", [])
        if not worklogs_raw:
            try:
                wl_data      = client.get(f"/issue/{jira_key}/worklog", params={"maxResults": 50})
                worklogs_raw = wl_data.get("worklogs", [])
            except Exception:
                worklogs_raw = []

        sprint_field = fields.get("customfield_10020") or []
        sprints = [
            {
                "name":      sp.get("name", ""),
                "state":     sp.get("state", ""),
                "startDate": sp.get("startDate", ""),
                "endDate":   sp.get("endDate", ""),
                "goal":      sp.get("goal", ""),
            }
            for sp in (sprint_field if isinstance(sprint_field, list) else [sprint_field])
            if sp and isinstance(sp, dict)
        ]

        snapshot["jira"] = {
            "key":         jira_key,
            "url":         f"{base_url}/browse/{jira_key}",
            "summary":     fields.get("summary", ""),
            "description": adf_to_text(fields.get("description")).strip()[:3000],
            "status":      (fields.get("status")   or {}).get("name", ""),
            "priority":    (fields.get("priority") or {}).get("name", ""),
            "assignee":    (fields.get("assignee") or {}).get("displayName", "Unassigned"),
            "reporter":    (fields.get("reporter") or {}).get("displayName", ""),
            "labels":      fields.get("labels", []),
            "due_date":    fields.get("duedate") or "",
            "created":     (fields.get("created") or "")[:10],
            "updated":     (fields.get("updated") or "")[:10],
            "sprints":     sprints,
            "worklogs": [
                {
                    "author":     (w.get("author") or {}).get("displayName", "?"),
                    "started":    (w.get("started") or "")[:10],
                    "time_spent": w.get("timeSpent", ""),
                    "comment":    adf_to_text(w.get("comment")).strip()[:200],
                }
                for w in worklogs_raw[:20]
            ],
            "comments": [
                {
                    "author":  (c.get("author") or {}).get("displayName", "?"),
                    "created": (c.get("created") or "")[:10],
                    "body":    adf_to_text(c.get("body")).strip()[:600],
                }
                for c in (fields.get("comment") or {}).get("comments", [])
            ],
        }
        print(green(f"  ✓ Jira {jira_key} fetched."))

    # Step 2b: Fetch GHE data (for mode 2 or 3)
    gh_number: int | None = None

    if mode == "3":
        jira_summary = snapshot.get("jira", {}).get("summary", "")
        gh_number    = extract_gh_number_from_summary(jira_summary)
        if gh_number is None:
            print(yellow(
                f"\n  ⚠ Jira issue {jira_key} does not have a '[#NNN]' suffix — "
                "cannot auto-locate linked GHE issue.\n"
                "  Falling back to Jira-only summary.\n"
            ))
            mode = "1"

    if mode == "2":
        print()
        divider()
        print(bold("  GHE issue"))
        divider()
        print(f"    {bold('1')}.  Enter issue number directly")
        print(f"    {bold('2')}.  Search by assignee")
        print()
        gh_issues = select_gh_issues(single=True)
        gh_number = gh_issues[0].get("number") if gh_issues else None
        if gh_number is None:
            print(red("  ✗ Could not resolve a GHE issue number."))
            return

    if mode in ("2", "3") and gh_number is not None:
        print(muted(f"\n  Fetching GHE #{gh_number} + pull requests…"))
        try:
            gh_issue = ghe_fetch_issue(gh_number)
        except RuntimeError as exc:
            print(red(f"\n  ✗ {exc}"))
            return

        try:
            gh_comments = ghe_get_comments(gh_number)
        except RuntimeError:
            gh_comments = []

        prs       = ghe_get_pull_requests(gh_number)
        gh_labels = [lbl["name"] for lbl in gh_issue.get("labels", [])]

        snapshot["github"] = {
            "number":    gh_number,
            "url":       gh_issue.get("html_url", ""),
            "title":     gh_issue.get("title", ""),
            "body":      (gh_issue.get("body") or "")[:3000],
            "state":     gh_issue.get("state", ""),
            "labels":    gh_labels,
            "assignees": [a.get("login", "") for a in gh_issue.get("assignees", [])],
            "created_at": (gh_issue.get("created_at") or "")[:10],
            "updated_at": (gh_issue.get("updated_at") or "")[:10],
            "closed_at":  (gh_issue.get("closed_at")  or "")[:10],
            "milestone":  (gh_issue.get("milestone") or {}).get("title", ""),
            "pull_requests": prs,
            "comments": [
                {
                    "author":  (c.get("user") or {}).get("login", "?"),
                    "created": (c.get("created_at") or "")[:10],
                    "body":    (c.get("body") or "")[:600],
                }
                for c in gh_comments
                if not is_noise_comment(c.get("body") or "")
            ],
        }
        print(green(f"  ✓ GHE #{gh_number} fetched."))

    # Step 3: Generate summary
    print()
    divider()
    print(bold("  Generating AI summary…"))
    divider()
    print(muted("  Asking watsonx.ai Granite — this may take a few seconds…"))

    try:
        summary_text = wx.summarize(snapshot)
    except Exception as exc:
        print(red(f"\n  ✗ watsonx.ai error: {exc}"))
        return

    # Print the summary
    print()
    divider()
    title_parts = []
    if "jira"   in snapshot: title_parts.append(snapshot["jira"]["key"])
    if "github" in snapshot: title_parts.append(f"GHE #{snapshot['github']['number']}")
    print(bold(f"  Summary — {' + '.join(title_parts)}"))
    divider()
    print()
    for line in summary_text.splitlines():
        stripped = line.strip()
        # Highlight UPPERCASE section headings
        if stripped.endswith(":") and stripped == stripped.upper() and stripped:
            print(bold(f"  {stripped}"))
        else:
            print(f"  {line}")
    print()
    divider()
    print()
