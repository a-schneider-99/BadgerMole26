#!/usr/bin/env python3
"""
jira.py — Interactive Jira CLI for viewing, updating, and creating issues.

Run directly:   python3 /path/to/jira_proj/jira.py <command>
Run as package: python3 -m jira_proj <command>

Usage (with shell alias `ticket`):
    ticket view              # look up an issue or browse/filter
    ticket update            # edit fields and/or add a comment
    ticket create            # create a new issue
    ticket git-convert       # import a GHE tracker issue as a new Jira issue
    ticket bulk-git-convert  # bulk import GHE tracker issues as Jira issues
    ticket jira-convert      # export a Jira issue as a new GHE tracker issue
    ticket bulk-jira-convert # bulk export Jira issues as GHE tracker issues
    ticket sync              # sync comments and fields between a Jira issue and its linked GHE issue
    ticket bulk-update       # update multiple issues with per-issue change sets
    ticket bulk-create       # create multiple issues interactively or from a CSV file
    ticket summary           # AI-powered summary of a Jira, GHE, or linked pair of issues

Required environment variables:
    JIRA_BASE_URL    e.g. https://yourcompany.atlassian.net
    JIRA_EMAIL       your Atlassian account email
    JIRA_API_TOKEN   your Jira API token (generated at id.atlassian.com)

Optional environment variables:
    GITHUB_TOKEN         Personal access token for private GitHub repos
    WATSONX_API_KEY      IBM Cloud API key for watsonx.ai (enables AI-assisted sync)
    WATSONX_PROJECT_ID   watsonx.ai project ID
    WATSONX_URL          watsonx.ai endpoint (default: https://us-south.ml.cloud.ibm.com)
"""

import sys
from pathlib import Path

# ── Path bootstrap ────────────────────────────────────────────────────────────
# Ensure the directory that *contains* the jira_proj package is on sys.path.
# This makes the package importable whether this file is run as:
#   python3 jira_proj/jira.py          (direct script, CWD-relative)
#   python3 /abs/path/jira_proj/jira.py  (absolute, as set by 'ticket' alias)
#   python3 -m jira_proj               (module invocation)
_pkg_root = str(Path(__file__).resolve().parent.parent)
if _pkg_root not in sys.path:
    sys.path.insert(0, _pkg_root)

from jira_proj.core.auth import load_env          # noqa: E402
from jira_proj.core.jira_client import JiraClient # noqa: E402
from jira_proj.core.ui import bold, cyan, red     # noqa: E402

from jira_proj.commands.view    import cmd_view                                     # noqa: E402
from jira_proj.commands.update  import cmd_update, cmd_bulk_update                  # noqa: E402
from jira_proj.commands.create  import cmd_create, cmd_bulk_create                  # noqa: E402
from jira_proj.commands.convert import (                                            # noqa: E402
    cmd_git_convert,
    cmd_bulk_git_convert,
    cmd_jira_convert,
    cmd_bulk_jira_convert,
)
from jira_proj.commands.sync    import cmd_sync                                     # noqa: E402
from jira_proj.commands.summary import cmd_summary                                  # noqa: E402

_VALID_COMMANDS = (
    "view", "update", "create",
    "bulk-update", "bulk-create",
    "git-convert", "bulk-git-convert",
    "jira-convert", "bulk-jira-convert",
    "sync", "summary",
    "window",
)

USAGE = f"""
  {bold('Usage:')}  ticket <command>

  {bold('Commands:')}
    {cyan('view')}                 Look up an issue by key or browse/filter a project
    {cyan('update')}               Edit fields and/or add a comment to an issue
    {cyan('create')}               Create a new issue
    {cyan('bulk-update')}          Update multiple issues, with per-issue change sets
    {cyan('bulk-create')}          Create multiple issues interactively or from a CSV file
    {cyan('git-convert')}          Import a GHE tracker issue as a new Jira issue (cross-links both)
    {cyan('bulk-git-convert')}     Bulk import GHE tracker issues as Jira issues (cross-links both)
    {cyan('jira-convert')}         Export a Jira issue as a new GHE tracker issue (cross-links both)
    {cyan('bulk-jira-convert')}    Bulk export Jira issues as GHE tracker issues (cross-links both)
    {cyan('sync')}                 Sync comments between a linked Jira issue and its GHE counterpart
    {cyan('summary')}              AI-powered summary of a Jira, GHE, or linked pair of issues
    {cyan('window')}               Open the desktop GUI (graphical alternative to all commands)

  {bold('Required env vars:')}
    JIRA_BASE_URL    e.g. https://yourcompany.atlassian.net
    JIRA_EMAIL       your Atlassian account email
    JIRA_API_TOKEN   your Jira API token

  {bold('Optional env vars:')}
    GITHUB_TOKEN     Personal access token for github.ibm.com
    WATSONX_API_KEY / WATSONX_PROJECT_ID   Required for 'summary' and 'sync'
"""


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(USAGE)
        sys.exit(0)

    command = sys.argv[1].lower()
    if command not in _VALID_COMMANDS:
        print(red(f"\n  ✗ Unknown command: '{command}'"))
        print(USAGE)
        sys.exit(1)

    if command == "window":
        from jira_proj.gui.window import run_window
        run_window()
        return

    base_url, email, token = load_env()
    client = JiraClient(base_url, email, token)

    dispatch = {
        "view":             lambda: cmd_view(client),
        "update":           lambda: cmd_update(client),
        "create":           lambda: cmd_create(client, base_url),
        "bulk-update":      lambda: cmd_bulk_update(client),
        "bulk-create":      lambda: cmd_bulk_create(client, base_url),
        "git-convert":      lambda: cmd_git_convert(client, base_url),
        "bulk-git-convert": lambda: cmd_bulk_git_convert(client, base_url),
        "jira-convert":     lambda: cmd_jira_convert(client, base_url),
        "bulk-jira-convert":lambda: cmd_bulk_jira_convert(client, base_url),
        "sync":             lambda: cmd_sync(client, base_url),
        "summary":          lambda: cmd_summary(client, base_url),
    }
    dispatch[command]()


if __name__ == "__main__":
    main()
