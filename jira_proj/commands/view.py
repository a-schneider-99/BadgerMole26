"""commands/view.py — 'ticket view' command."""

from ..core.jira_client import JiraClient
from ..core.ui import bold, cyan, divider, prompt, red
from .helpers import browse_issues, prompt_issue_key, render_issue

_ISSUE_FIELDS = "summary,status,priority,assignee,reporter,description,comment"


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


def _view_by_key(client: JiraClient) -> None:
    print()
    divider()
    print(bold("  Look up issue by key"))
    divider()
    from ..ui import muted
    key   = prompt_issue_key()
    print(muted("\n  Fetching…"))
    issue = client.get(f"/issue/{key}", params={"fields": _ISSUE_FIELDS})
    render_issue(issue)


def _view_browse(client: JiraClient) -> None:
    from ..ui import muted
    result = browse_issues(client, action_label="view")
    if not result:
        return
    keys = result if isinstance(result, list) else [result]
    for key in keys:
        print(muted("\n  Fetching…"))
        issue = client.get(f"/issue/{key}", params={"fields": _ISSUE_FIELDS})
        render_issue(issue)
