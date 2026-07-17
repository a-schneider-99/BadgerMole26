"""integrations/watsonx_client.py — Thin wrapper around the watsonx.ai text-generation REST API."""

import json
import os
import re

import requests

_WATSONX_DEFAULT_URL = "https://us-south.ml.cloud.ibm.com"
_WATSONX_MODEL       = "ibm/granite-3-8b-instruct"


class WatsonxClient:
    """Thin wrapper around the watsonx.ai text-generation REST API.

    Lazily obtains an IAM bearer token on first use and caches it for the
    lifetime of the process.  Call ``WatsonxClient.from_env()`` to build an
    instance from environment variables; returns ``None`` if the required vars
    are absent so callers can gracefully degrade.
    """

    def __init__(self, api_key: str, project_id: str, url: str = _WATSONX_DEFAULT_URL) -> None:
        self._api_key    = api_key
        self._project_id = project_id
        self._url        = url.rstrip("/")
        self._token: str = ""

    @classmethod
    def from_env(cls) -> "WatsonxClient | None":
        """Return a WatsonxClient built from env vars, or None if unconfigured."""
        api_key    = os.environ.get("WATSONX_API_KEY", "")
        project_id = os.environ.get("WATSONX_PROJECT_ID", "")
        if not api_key or not project_id:
            return None
        url = os.environ.get("WATSONX_URL", _WATSONX_DEFAULT_URL)
        return cls(api_key, project_id, url)

    # ── IAM token ──────────────────────────────────────────────────────────────

    def _refresh_token(self) -> None:
        resp = requests.post(
            "https://iam.cloud.ibm.com/identity/token",
            data={
                "apikey":     self._api_key,
                "grant_type": "urn:ibm:params:oauth:grant-type:apikey",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=20,
        )
        if not resp.ok:
            raise RuntimeError(
                f"watsonx.ai IAM token request failed ({resp.status_code}): {resp.text[:200]}"
            )
        self._token = resp.json()["access_token"]

    def _auth_header(self) -> dict:
        if not self._token:
            self._refresh_token()
        return {"Authorization": f"Bearer {self._token}"}

    # ── Text generation ────────────────────────────────────────────────────────

    def generate(self, prompt: str, max_new_tokens: int = 1200) -> str:
        """Call the watsonx.ai text generation endpoint and return the raw text."""
        headers = {**self._auth_header(), "Content-Type": "application/json"}
        body = {
            "model_id":   _WATSONX_MODEL,
            "project_id": self._project_id,
            "input":      prompt,
            "parameters": {
                "decoding_method":    "greedy",
                "max_new_tokens":     max_new_tokens,
                "repetition_penalty": 1.05,
            },
        }
        endpoint = f"{self._url}/ml/v1/text/generation?version=2023-05-29"
        resp = requests.post(endpoint, headers=headers, json=body, timeout=60)

        if resp.status_code == 401:
            # Token may have expired — refresh once and retry
            self._refresh_token()
            headers = {**self._auth_header(), "Content-Type": "application/json"}
            resp = requests.post(endpoint, headers=headers, json=body, timeout=60)

        if not resp.ok:
            raise RuntimeError(
                f"watsonx.ai generation failed ({resp.status_code}): {resp.text[:300]}"
            )
        return resp.json()["results"][0]["generated_text"].strip()

    # ── High-level helpers ─────────────────────────────────────────────────────

    def sync_plan(
        self,
        jira_key: str,
        jira_snapshot: dict,
        gh_number: int,
        gh_snapshot: dict,
    ) -> dict:
        """Ask watsonx.ai to analyse two issue snapshots and return a sync plan.

        Returns a dict with keys:
            jira_updates  – dict of Jira field changes (summary, description,
                            labels, priority, assignee — only fields that differ)
            gh_updates    – dict of GHE field changes (title, body, labels)
            jira_comments – list of str: new comments to post to Jira
                            (already prefixed with "login: ")
            gh_comments   – list of str: new comments to post to GHE
                            (already prefixed with "displayName: ")
        """
        prompt = (
            "You are a two-way issue tracker synchronisation assistant.\n"
            "Given the current state of a Jira issue and its linked GitHub issue,\n"
            "produce a JSON sync plan that makes both issues fully aligned.\n\n"
            "Rules:\n"
            "1. Compare every field: summary/title, description/body, labels, priority,\n"
            "   assignee, and all comments.\n"
            "2. Cross-link suffixes already present — Jira summary ending '[#NNN]' and\n"
            "   GHE title ending '[KEY-NNN]' — must be preserved in any updated text.\n"
            "3. For comments that exist on one side but not the other, include them in\n"
            "   the appropriate list, prefixed with 'author: ' (GHE login for gh_comments,\n"
            "   Jira displayName for jira_comments). Use the first 200 chars as a\n"
            "   fingerprint to avoid duplicating already-synced comments.\n"
            "4. Output ONLY valid JSON — no prose, no markdown fences. Schema:\n"
            "{\n"
            '  "jira_updates":  { "summary": "...", "description": "...", '
            '"labels": ["..."], "priority": "..." },\n'
            '  "gh_updates":    { "title": "...", "body": "...", "labels": ["..."] },\n'
            '  "jira_comments": ["login: comment text", ...],\n'
            '  "gh_comments":   ["DisplayName: comment text", ...]\n'
            "}\n"
            "Omit any key whose value is unchanged or empty.\n\n"
            f"=== JIRA ISSUE {jira_key} ===\n"
            f"{json.dumps(jira_snapshot, indent=2)}\n\n"
            f"=== GITHUB ISSUE #{gh_number} ===\n"
            f"{json.dumps(gh_snapshot, indent=2)}\n\n"
            "JSON sync plan:"
        )
        raw = self.generate(prompt, max_new_tokens=1500)
        m = re.search(r'\{[\s\S]*\}', raw)
        if not m:
            raise RuntimeError(f"watsonx.ai returned no JSON in response:\n{raw[:400]}")
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"watsonx.ai JSON parse error: {exc}\nRaw:\n{raw[:400]}"
            ) from exc

    def cross_link_titles(
        self,
        jira_key: str,
        jira_summary: str,
        gh_number: int,
        gh_title: str,
    ) -> tuple[str, str]:
        """Return cross-linked versions of both titles by appending bracket suffixes.

        Appends '[#<gh_number>]' to the Jira summary and '[<jira_key>]' to the
        GHE title if those suffixes are not already present.  No AI call is made —
        the operation is purely deterministic string manipulation.
        """
        j = jira_summary if f"[#{gh_number}]" in jira_summary else f"{jira_summary} [#{gh_number}]"
        g = gh_title     if f"[{jira_key}]"   in gh_title     else f"{gh_title} [{jira_key}]"
        return j, g

    def find_matching_gh_issue(
        self,
        jira_key: str,
        jira_summary: str,
        jira_description: str,
        jira_assignee: str,
        gh_candidates: list[dict],
    ) -> dict | None:
        """Ask watsonx.ai to pick the best matching GHE issue from *gh_candidates*.

        Each candidate dict should contain: number, title, body, assignee.

        Returns the candidate dict that matches best, or None if no confident
        match is found.  The model is instructed to return JSON:
            {"match": <number>}   — confident match
            {"match": null}       — no match found
        """
        if not gh_candidates:
            return None

        candidates_text = json.dumps(
            [
                {
                    "number":   c["number"],
                    "title":    c["title"],
                    "body":     (c.get("body") or "")[:600],
                    "assignee": c.get("assignee", ""),
                }
                for c in gh_candidates
            ],
            indent=2,
        )

        prompt = (
            "You are an issue-tracker assistant. "
            "A Jira issue has no linked GitHub issue number. "
            "Given the Jira issue details and a list of GitHub issue candidates, "
            "decide which candidate (if any) is the same issue.\n\n"
            "Rules:\n"
            "1. Compare summary/title, description/body, and assignee.\n"
            "2. Only return a match if you are confident (>= 85% similarity).\n"
            "3. Output ONLY valid JSON — no prose, no markdown fences.\n"
            '   Schema: {"match": <number>}  or  {"match": null}\n\n'
            f"=== JIRA ISSUE {jira_key} ===\n"
            f"Summary:     {jira_summary}\n"
            f"Description: {jira_description[:800]}\n"
            f"Assignee:    {jira_assignee}\n\n"
            "=== GITHUB CANDIDATES ===\n"
            f"{candidates_text}\n\n"
            "JSON:"
        )
        raw = self.generate(prompt, max_new_tokens=60)
        m = re.search(r'\{[\s\S]*?\}', raw)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
        match_num = data.get("match")
        if match_num is None:
            return None
        for c in gh_candidates:
            if c.get("number") == match_num:
                return c
        return None

    def summarize(self, snapshot: dict) -> str:
        """Ask watsonx.ai to produce a concise, structured plain-text summary of an issue snapshot.

        *snapshot* is a dict built by ``cmd_summary``; it may contain keys from
        Jira, GHE, or both.  The returned string is ready to print to the terminal.
        """
        prompt = (
            "You are a helpful software-engineering assistant. "
            "Produce a concise, well-structured plain-text summary of the issue data below. "
            "Use sections with headings (no markdown, just UPPERCASE headings followed by a colon). "
            "Cover: overview, current status, assignee, due date / sprint, "
            "linked pull requests, recent activity, key comments, and any open blockers. "
            "Be specific — include names, dates, PR numbers, and sprint names where available. "
            "Omit sections that have no data. "
            "Do not add information that is not present in the input.\n\n"
            f"{json.dumps(snapshot, indent=2)}\n\n"
            "SUMMARY:"
        )
        return self.generate(prompt, max_new_tokens=800)
