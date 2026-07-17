"""jira_proj/ghe.py — Compatibility shim. Use jira_proj.integrations.ghe instead."""
from jira_proj.integrations.ghe import (  # noqa: F401
    _GHE_BASE, _GHE_OWNER, _GHE_REPO,
    _ghe_headers, _ghe_raise,
    ghe_add_comment, ghe_create_issue, ghe_fetch_issue, ghe_get_comments,
    ghe_get_pull_requests, ghe_request, ghe_search_issues,
    ghe_search_issues_by_assignee, ghe_update_issue_title,
    extract_gh_number_from_summary, extract_gh_number_from_text,
    extract_jira_key_from_gh_title,
    is_noise_comment,
)
