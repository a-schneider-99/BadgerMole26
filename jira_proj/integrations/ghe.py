"""integrations/ghe.py — GitHub Enterprise (github.ibm.com) API helpers for the Jira CLI."""

import getpass
import os
import re
from typing import Optional

import requests

from ..core.auth import (
    detect_shell_profile,
    load_github_token_from_profile,
    save_github_token_to_profile,
)
from ..core.ui import green, muted, red, yellow

_GHE_BASE  = "https://github.ibm.com"
_GHE_OWNER = "DataStage"
_GHE_REPO  = "tracker"


# ── Auth headers ───────────────────────────────────────────────────────────────

def _ghe_headers() -> dict:
    """Build headers for the GitHub Enterprise REST API."""
    headers = {"Accept": "application/vnd.github+json"}
    token   = os.environ.get("GITHUB_TOKEN", "") or load_github_token_from_profile()
    if token:
        # GitHub Enterprise Server requires the 'token' scheme, not 'Bearer'
        headers["Authorization"] = f"token {token}"
    return headers


# ── Error handling ─────────────────────────────────────────────────────────────

def _ghe_raise(resp: requests.Response, context: str) -> None:
    if resp.status_code == 404:
        raise RuntimeError(f"{context} not found (check your issue number or GITHUB_TOKEN).")
    if not resp.ok:
        raise RuntimeError(f"GitHub API error {resp.status_code}: {resp.text[:200]}")


# ── Request wrapper — handles 401 by prompting for a new token ────────────────

def ghe_request(method: str, url: str, **kwargs) -> requests.Response:
    """Make a GHE API request, prompting for a token on 401 and retrying once."""
    resp = requests.request(method, url, headers=_ghe_headers(), **kwargs)
    if resp.status_code != 401:
        return resp

    token_was_set = bool(os.environ.get("GITHUB_TOKEN", ""))
    if token_was_set:
        print(red(
            "\n  ✗ GitHub returned 401 — your GITHUB_TOKEN was rejected.\n"
            "    Check that it is valid and has 'repo' scope on github.ibm.com."
        ))
    else:
        print(yellow("\n  ⚠ GitHub requires authentication for this repository."))

    print()
    new_token = getpass.getpass("  ▶ Enter your github.ibm.com personal access token: ")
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
    saved = save_github_token_to_profile(new_token)
    if saved:
        profile = detect_shell_profile()
        print(green(f"\n  ✓ GITHUB_TOKEN saved to {profile}."))
        print(muted(f"    Run 'source {profile}' to make it permanent in this terminal."))
    else:
        print(muted(
            "\n  ℹ  Token cached for this session only.\n"
            "     To persist it, add the following to your shell profile:\n"
            f"       export GITHUB_TOKEN=\"{new_token}\""
        ))

    return resp


# ── Issue CRUD ─────────────────────────────────────────────────────────────────

def ghe_fetch_issue(number: int) -> dict:
    """Fetch a single issue from DataStage/tracker."""
    url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{number}"
    resp = ghe_request("GET", url, timeout=15)
    _ghe_raise(resp, f"Issue #{number}")
    return resp.json()


def ghe_create_issue(title: str, body: str) -> dict:
    """Create a new issue in the GHE tracker repository."""
    url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues"
    resp = ghe_request("POST", url, json={"title": title, "body": body}, timeout=15)
    _ghe_raise(resp, "Create GHE issue")
    return resp.json()


def ghe_update_issue_title(number: int, new_title: str) -> None:
    """PATCH the title of a GHE tracker issue."""
    url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{number}"
    resp = ghe_request("PATCH", url, json={"title": new_title}, timeout=15)
    _ghe_raise(resp, f"Issue #{number} title update")


def ghe_add_comment(number: int, body: str) -> dict:
    """POST a new comment to a GHE tracker issue."""
    url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{number}/comments"
    resp = ghe_request("POST", url, json={"body": body}, timeout=15)
    _ghe_raise(resp, f"Add comment to #{number}")
    return resp.json()


def ghe_get_comments(number: int) -> list[dict]:
    """Return all comments for a GHE tracker issue (handles pagination)."""
    url     = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{number}/comments"
    results: list[dict] = []
    page = 1
    while True:
        resp = ghe_request("GET", url, params={"per_page": 100, "page": page}, timeout=15)
        _ghe_raise(resp, f"Comments for #{number}")
        batch = resp.json()
        if not isinstance(batch, list) or not batch:
            break
        results.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return results


def ghe_get_pull_requests(number: int) -> list[dict]:
    """Return pull requests that reference a GHE tracker issue.

    Searches the GitHub API for PRs whose body or title mentions the issue
    number, then filters client-side to only genuinely linked PRs.
    """
    search_url = f"{_GHE_BASE}/api/v3/search/issues"
    query      = f"repo:{_GHE_OWNER}/{_GHE_REPO} is:pr #{number} in:body,title"
    try:
        resp = ghe_request("GET", search_url, params={"q": query, "per_page": 20}, timeout=15)
        if not resp.ok:
            return []
        items = resp.json().get("items", [])
    except Exception:
        return []

    ref_pat = re.compile(rf'(?:^|\s|/)#{number}(?:\D|$)')
    result: list[dict] = []
    for item in items:
        if item.get("pull_request") is None:
            continue
        body  = item.get("body") or ""
        title = item.get("title") or ""
        if ref_pat.search(body) or ref_pat.search(title) or f"#{number}" in body:
            result.append({
                "number": item.get("number"),
                "title":  title,
                "state":  item.get("state", ""),
                "url":    item.get("html_url", ""),
                "user":   (item.get("user") or {}).get("login", ""),
                "merged": (item.get("pull_request") or {}).get("merged_at") is not None,
            })
    return result


def ghe_search_issues_by_assignee(assignee_login: str) -> list[dict]:
    """Return open issues in DataStage/tracker assigned to *assignee_login*."""
    url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues"
    resp = ghe_request(
        "GET", url,
        params={"assignee": assignee_login, "state": "open", "per_page": 50},
        timeout=15,
    )
    _ghe_raise(resp, f"Issues assigned to '{assignee_login}'")
    return resp.json() if isinstance(resp.json(), list) else []


# ── Cross-link tag extractors ─────────────────────────────────────────────────

def extract_gh_number_from_summary(summary: str) -> Optional[int]:
    """Extract a GHE issue number appended to a Jira summary as ' [#NNN]'.

    Returns the integer number, or None if no such suffix exists.
    """
    m = re.search(r'\[#(\d+)\]$', summary.strip())
    return int(m.group(1)) if m else None


def extract_jira_key_from_gh_title(title: str) -> Optional[str]:
    """Extract a Jira issue key appended to a GHE title as ' [KEY-NNN]'.

    Returns the key string (e.g. 'PROJ-42'), or None if not found.
    """
    m = re.search(r'\[([A-Z][A-Z0-9_]+-\d+)\]$', title.strip())
    return m.group(1) if m else None


def extract_gh_number_from_text(text: str) -> Optional[int]:
    """Scan *text* for a github.ibm.com issue URL or a bare '#NNN' reference.

    Priority order:
      1. Full URL: https://github.ibm.com/<owner>/<repo>/issues/<N>
      2. Bare cross-link suffix: [#NNN] anywhere in the text
      3. Standalone '#NNN' token in the text

    Returns the first matching integer, or None.
    """
    # 1. Full GHE URL
    m = re.search(
        r'https?://github\.ibm\.com/[^/]+/[^/]+/issues/(\d+)',
        text,
    )
    if m:
        return int(m.group(1))

    # 2. Bracket cross-link [#NNN]
    m = re.search(r'\[#(\d+)\]', text)
    if m:
        return int(m.group(1))

    # 3. Standalone #NNN  (preceded by whitespace / start-of-string)
    m = re.search(r'(?:^|[\s(,])#(\d+)(?:\D|$)', text)
    if m:
        return int(m.group(1))

    return None


# ── GHE full-text / keyword search ────────────────────────────────────────────

def ghe_search_issues(query: str, max_results: int = 20) -> list[dict]:
    """Search open issues in DataStage/tracker using the GitHub search API.

    Returns a (possibly empty) list of issue dicts with at least:
        number, title, body, labels, assignee (login or ""), html_url
    """
    search_url = f"{_GHE_BASE}/api/v3/search/issues"
    scoped_q   = f"repo:{_GHE_OWNER}/{_GHE_REPO} is:issue is:open {query}"
    try:
        resp = ghe_request(
            "GET", search_url,
            params={"q": scoped_q, "per_page": max_results},
            timeout=15,
        )
        if not resp.ok:
            return []
        items = resp.json().get("items", [])
    except Exception:
        return []

    results: list[dict] = []
    for item in items:
        if item.get("pull_request") is not None:
            continue  # skip PRs that show up in search
        results.append({
            "number":   item.get("number"),
            "title":    item.get("title", ""),
            "body":     (item.get("body") or "")[:2000],
            "labels":   [lbl["name"] for lbl in item.get("labels", [])],
            "assignee": ((item.get("assignee") or {}).get("login") or ""),
            "html_url": item.get("html_url", ""),
        })
    return results


# ── Noise-comment filter ──────────────────────────────────────────────────────

_NOISE_PATTERNS = [
    re.compile(r'mandatory\s+labels', re.IGNORECASE),
    re.compile(r'missing\s+label',    re.IGNORECASE),
]


def is_noise_comment(body: str) -> bool:
    """Return True if this comment is repetitive bot/label-warning noise."""
    stripped = re.sub(r'^[^:]+:\s*', '', body.strip(), count=1)
    return any(p.search(stripped) for p in _NOISE_PATTERNS)
