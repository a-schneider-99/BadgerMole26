"""commands/sync.py — 'ticket sync' command (Jira ↔ GHE two-way sync)."""

from __future__ import annotations

from ..core.adf import adf_to_text, text_to_adf
from ..integrations.ghe import (
    _GHE_BASE, _GHE_OWNER, _GHE_REPO,
    ghe_add_comment,
    ghe_get_comments,
    ghe_request,
    ghe_fetch_issue,
    ghe_search_issues,
    is_noise_comment,
    extract_gh_number_from_summary,
    extract_gh_number_from_text,
    _ghe_raise,
)
from ..core.jira_client import JiraClient
from ..core.ui import bold, cyan, divider, green, muted, prompt, red, yellow
from ..integrations.watsonx_client import WatsonxClient
from .helpers import browse_issues, prompt_issue_key


def cmd_sync(client: JiraClient, base_url: str) -> None:
    """Sync fields and comments between a Jira issue and its linked GHE tracker issue.

    With watsonx.ai configured, produces a full alignment plan covering fields
    and comments on both sides.  Without it, falls back to simple comment-copy.

    The Jira summary must end with '[#NNN]' (added by git-convert / jira-convert).
    """
    from ..ui import confirm
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║      Jira — Sync Issue with GHE      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    wx = WatsonxClient.from_env()
    if wx:
        print(muted("  AI-assisted sync enabled (watsonx.ai Granite)."))
    else:
        print(muted("  Basic sync mode (set WATSONX_API_KEY + WATSONX_PROJECT_ID for AI-assisted sync)."))

    # Step 1: Select the Jira issue
    print()
    divider()
    print(bold("  Step 1 of 2 — Select Jira issue"))
    divider()
    print(f"    {bold('1')}.  Enter issue key directly")
    print(f"    {bold('2')}.  Browse / filter a project")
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
        jira_key = browse_issues(client, action_label="sync", single_only=True)
        if not jira_key:
            return

    print(muted("\n  Fetching Jira issue…"))
    issue = client.get(
        f"/issue/{jira_key}",
        params={"fields": "summary,description,assignee,priority,status,labels,comment"},
    )
    jira_fields  = issue.get("fields", {})
    jira_summary = jira_fields.get("summary", "")
    jira_desc_raw    = jira_fields.get("description")
    jira_desc_text   = adf_to_text(jira_desc_raw).strip()
    jira_assignee    = (jira_fields.get("assignee") or {}).get("displayName", "")

    # ── Resolve the GHE issue number ──────────────────────────────────────────
    gh_number = extract_gh_number_from_summary(jira_summary)

    if gh_number is None:
        # Try the description text: look for a GitHub URL or bare #NNN reference
        gh_number = extract_gh_number_from_text(jira_desc_text)
        if gh_number is not None:
            print(muted(f"\n  Found GHE issue #{gh_number} referenced in the description."))

    if gh_number is None:
        # No direct cross-link found — attempt watsonx.ai-assisted matching
        gh_number = _find_gh_number_with_ai(
            client, jira_key, jira_summary, jira_desc_text, jira_assignee, wx,
        )
        if gh_number is None:
            print(red(
                f"\n  ✗ Could not find a matching GHE issue for {jira_key}.\n"
                f"    No '[#NNN]' suffix in the summary, no GitHub link in the\n"
                f"    description, and AI matching found no confident candidate.\n"
                f"    Use 'ticket git-convert' or 'ticket jira-convert' to\n"
                f"    create and cross-link a GHE issue first.\n"
            ))
            return

    print(muted(f"\n  Fetching GHE #{gh_number}…"))
    try:
        gh_issue = ghe_fetch_issue(gh_number)
    except RuntimeError as exc:
        print(red(f"\n  ✗ {exc}"))
        return

    try:
        gh_comments_raw = ghe_get_comments(gh_number)
    except RuntimeError as exc:
        print(red(f"\n  ✗ Could not fetch GHE comments: {exc}"))
        return

    gh_title  = gh_issue.get("title", "")
    gh_body   = gh_issue.get("body") or ""
    gh_labels = [lbl["name"] for lbl in gh_issue.get("labels", [])]
    gh_url    = gh_issue.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")

    print(f"\n  {bold('Jira:')}  {cyan(jira_key)}  —  {jira_summary}")
    print(f"  {bold('GHE:')}   {cyan(gh_url)}  —  {gh_title}")

    # If the gh_number was NOT already in the Jira summary, offer to write it back now
    # so future syncs find it directly.
    if not extract_gh_number_from_summary(jira_summary):
        from ..ui import confirm as _confirm
        new_summary = f"{jira_summary} [#{gh_number}]"
        print(yellow(
            f"\n  ⚠ The Jira summary does not contain a GHE cross-link suffix.\n"
            f"    Proposed updated summary: {new_summary}"
        ))
        if _confirm("Add '[#NNN]' suffix to the Jira summary now?"):
            try:
                client.put(f"/issue/{jira_key}", {"fields": {"summary": new_summary}})
                jira_summary = new_summary
                print(green(f"  ✓ Jira {jira_key} summary updated."))
            except Exception as exc:
                print(red(f"  ✗ Could not update Jira summary: {exc}"))

    # Step 2: Analyse & apply
    print()
    divider()
    print(bold("  Step 2 of 2 — Analyse & apply"))
    divider()

    jira_comments_raw = (jira_fields.get("comment") or {}).get("comments", [])

    # Filter bot/label-warning noise before sending to the AI or copying
    gh_comments_raw = [
        c for c in gh_comments_raw
        if not is_noise_comment(c.get("body") or "")
    ]

    if wx:
        jira_snapshot = {
            "key":         jira_key,
            "summary":     jira_summary,
            "description": adf_to_text(jira_fields.get("description")).strip()[:2000],
            "status":      (jira_fields.get("status")   or {}).get("name", ""),
            "priority":    (jira_fields.get("priority") or {}).get("name", ""),
            "assignee":    (jira_fields.get("assignee") or {}).get("displayName", ""),
            "labels":      jira_fields.get("labels", []),
            "comments": [
                {
                    "author":  (c.get("author") or {}).get("displayName", "?"),
                    "created": c.get("created", "")[:10],
                    "body":    adf_to_text(c.get("body")).strip()[:500],
                }
                for c in jira_comments_raw
            ],
        }
        gh_snapshot = {
            "number":   gh_number,
            "title":    gh_title,
            "body":     gh_body[:2000],
            "labels":   gh_labels,
            "comments": [
                {
                    "author":  (c.get("user") or {}).get("login", "?"),
                    "created": c.get("created_at", "")[:10],
                    "body":    (c.get("body") or "")[:500],
                }
                for c in gh_comments_raw
            ],
        }
        print(muted("  Asking watsonx.ai to produce a full alignment plan…"))
        try:
            plan = wx.sync_plan(jira_key, jira_snapshot, gh_number, gh_snapshot)
        except Exception as wx_exc:
            print(yellow(f"  ⚠ watsonx.ai failed ({wx_exc}) — falling back to basic comment sync."))
            plan = None
    else:
        plan = None

    if plan is not None:
        _apply_ai_plan(client, jira_key, gh_number, plan)
    else:
        _basic_comment_sync(client, jira_key, gh_number, jira_comments_raw, gh_comments_raw)


def _apply_ai_plan(
    client: JiraClient,
    jira_key: str,
    gh_number: int,
    plan: dict,
) -> None:
    from ..ui import confirm
    jira_updates  = plan.get("jira_updates",  {})
    gh_updates    = plan.get("gh_updates",    {})
    jira_new_cmts = plan.get("jira_comments", [])
    gh_new_cmts   = plan.get("gh_comments",   [])

    if not any([jira_updates, gh_updates, jira_new_cmts, gh_new_cmts]):
        print(green("  ✓ Issues are fully in sync. Nothing to do."))
        print()
        return

    print()
    print(bold("  Proposed changes:"))
    print()
    if jira_updates:
        print(f"  {bold('Jira field updates:')}")
        for field, val in jira_updates.items():
            print(f"    {cyan(field)}: {val}")
    if gh_updates:
        print(f"  {bold('GHE field updates:')}")
        for field, val in gh_updates.items():
            print(f"    {cyan(field)}: {val}")
    if jira_new_cmts:
        print(f"  {bold(str(len(jira_new_cmts)))} comment(s) → Jira:")
        for cmt in jira_new_cmts:
            print(f"    • {cmt[:120]}{'…' if len(cmt) > 120 else ''}")
    if gh_new_cmts:
        print(f"  {bold(str(len(gh_new_cmts)))} comment(s) → GHE:")
        for cmt in gh_new_cmts:
            print(f"    • {cmt[:120]}{'…' if len(cmt) > 120 else ''}")

    print()
    if not confirm("Apply these changes?"):
        print(yellow("\n  ⚠ Aborted. No changes were applied."))
        return

    if jira_updates:
        api_fields: dict = {}
        for field, val in jira_updates.items():
            if field == "description":
                api_fields["description"] = text_to_adf(val)
            elif field == "labels" and isinstance(val, list):
                api_fields["labels"] = val
            elif field == "priority" and isinstance(val, str):
                api_fields["priority"] = {"name": val}
            elif field == "summary":
                api_fields["summary"] = val
            else:
                api_fields[field] = val
        client.put(f"/issue/{jira_key}", {"fields": api_fields})
        print(green(f"  ✓ Jira {jira_key} fields updated."))

    if gh_updates:
        try:
            patch_body: dict = {}
            if "title" in gh_updates:
                patch_body["title"] = gh_updates["title"]
            if "body" in gh_updates:
                patch_body["body"] = gh_updates["body"]
            if "labels" in gh_updates and isinstance(gh_updates["labels"], list):
                patch_body["labels"] = gh_updates["labels"]
            if patch_body:
                url  = f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}"
                resp = ghe_request("PATCH", url, json=patch_body, timeout=15)
                _ghe_raise(resp, f"GHE #{gh_number} update")
                print(green(f"  ✓ GHE #{gh_number} fields updated."))
        except Exception as exc:
            print(red(f"  ✗ Could not update GHE fields: {exc}"))

    jira_copied = 0
    for cmt in jira_new_cmts:
        try:
            client.post(f"/issue/{jira_key}/comment", {"body": text_to_adf(cmt)})
            jira_copied += 1
        except Exception as exc:  # noqa: BLE001
            print(red(f"  ✗ Failed to post comment to Jira: {exc}"))

    gh_copied = 0
    for cmt in gh_new_cmts:
        try:
            ghe_add_comment(gh_number, cmt)
            gh_copied += 1
        except Exception as exc:  # noqa: BLE001
            print(red(f"  ✗ Failed to post comment to GHE: {exc}"))

    _print_sync_result(jira_key, gh_number, jira_copied, gh_copied)


def _basic_comment_sync(
    client: JiraClient,
    jira_key: str,
    gh_number: int,
    jira_comments_raw: list[dict],
    gh_comments_raw: list[dict],
) -> None:
    from ..ui import confirm

    def _fp(text: str) -> str:
        return text.strip()[:200]

    jira_bodies = {
        _fp(adf_to_text(c.get("body")).strip())
        for c in jira_comments_raw
        if adf_to_text(c.get("body")).strip()
    }
    gh_bodies = {
        _fp((c.get("body") or "").strip())
        for c in gh_comments_raw
        if (c.get("body") or "").strip()
    }

    gh_to_jira = [
        c for c in gh_comments_raw
        if _fp((c.get("body") or "").strip()) not in jira_bodies
        and (c.get("body") or "").strip()
    ]
    jira_to_gh = [
        c for c in jira_comments_raw
        if _fp(adf_to_text(c.get("body")).strip()) not in gh_bodies
        and adf_to_text(c.get("body")).strip()
    ]

    if not gh_to_jira and not jira_to_gh:
        print(green("  ✓ Comments are already in sync. Nothing to do."))
        print()
        return

    if gh_to_jira:
        print(f"  {bold(str(len(gh_to_jira)))} GHE comment(s) will be copied to Jira.")
    if jira_to_gh:
        print(f"  {bold(str(len(jira_to_gh)))} Jira comment(s) will be copied to GHE.")
    print()
    if not confirm("Apply these changes?"):
        print(yellow("\n  ⚠ Aborted. No changes were applied."))
        return

    jira_copied = 0
    for c in gh_to_jira:
        login    = (c.get("user") or {}).get("login", "unknown")
        raw_body = (c.get("body") or "").strip()
        try:
            client.post(f"/issue/{jira_key}/comment", {"body": text_to_adf(f"{login}: {raw_body}")})
            jira_copied += 1
        except Exception as exc:  # noqa: BLE001
            print(red(f"  ✗ Failed to copy GHE comment to Jira: {exc}"))

    gh_copied = 0
    for c in jira_to_gh:
        author    = (c.get("author") or {}).get("displayName", "unknown")
        body_text = adf_to_text(c.get("body")).strip()
        try:
            ghe_add_comment(gh_number, f"{author}: {body_text}")
            gh_copied += 1
        except Exception as exc:  # noqa: BLE001
            print(red(f"  ✗ Failed to copy Jira comment to GHE: {exc}"))

    _print_sync_result(jira_key, gh_number, jira_copied, gh_copied)


def _print_sync_result(
    jira_key: str, gh_number: int, jira_copied: int, gh_copied: int
) -> None:
    print()
    divider()
    if jira_copied:
        print(green(f"  ✓ {jira_copied} comment(s) copied to Jira {jira_key}."))
    if gh_copied:
        print(green(f"  ✓ {gh_copied} comment(s) copied to GHE #{gh_number}."))
    print(bold(green("  ✓ Sync complete.")))
    divider()
    print()


def _find_gh_number_with_ai(
    client: JiraClient,
    jira_key: str,
    jira_summary: str,
    jira_desc_text: str,
    jira_assignee: str,
    wx: "WatsonxClient | None",
) -> "int | None":
    """Attempt to find a matching GHE issue via watsonx.ai.

    Uses the Jira summary keywords to search GHE, then passes the candidates
    to watsonx.ai for semantic matching.  If watsonx.ai is unavailable the
    keyword search results are shown to the user for manual selection.

    Returns the matched GHE issue number, or None.
    """
    from ..ui import confirm as _confirm

    # Build a keyword search query from the Jira summary (strip common stop-words)
    import re as _re
    keywords = _re.sub(r'[^\w\s]', ' ', jira_summary)
    keywords = " ".join(w for w in keywords.split() if len(w) > 3)[:100]

    if not keywords:
        return None

    print(muted(f"\n  No GHE cross-link found — searching GHE for: {keywords!r}…"))
    candidates = ghe_search_issues(keywords, max_results=10)

    if not candidates:
        print(yellow("  ⚠ GHE keyword search returned no candidates."))
        return None

    if wx:
        print(muted(f"  Found {len(candidates)} candidate(s) — asking watsonx.ai to match…"))
        matched = wx.find_matching_gh_issue(
            jira_key=jira_key,
            jira_summary=jira_summary,
            jira_description=jira_desc_text,
            jira_assignee=jira_assignee,
            gh_candidates=candidates,
        )
        if matched is not None:
            num   = matched["number"]
            title = matched["title"]
            url   = matched.get("html_url", f"{_GHE_BASE}/{_GHE_OWNER}/{_GHE_REPO}/issues/{num}")
            print(green(f"\n  ✓ watsonx.ai matched GHE #{num}: {title}"))
            print(muted(f"    {url}"))
            print()
            if _confirm(f"Use GHE #{num} as the linked issue for {jira_key}?"):
                return num
            return None
        else:
            print(yellow("  ⚠ watsonx.ai found no confident match among the candidates."))
            # Fall through to manual selection below

    # Manual selection from candidates (used when watsonx is absent or found no match)
    print()
    print(bold("  GHE candidates — select one to link, or 0 to abort:"))
    print()
    for i, c in enumerate(candidates, start=1):
        num   = c["number"]
        title = c["title"][:70]
        asgn  = f"  {muted('@' + c['assignee'])}" if c.get("assignee") else ""
        print(f"    {bold(str(i))}.  #{num}  {title}{asgn}")
    print(f"    {bold('0')}.  None of the above — abort sync")
    print()
    while True:
        raw = prompt(f"Select (0–{len(candidates)})")
        if raw == "0":
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(candidates):
            return candidates[int(raw) - 1]["number"]
        print(red(f"  ✗ Please enter a number between 0 and {len(candidates)}."))
