"""core/jira_client.py — Thin HTTP wrapper around the Jira REST API v3."""

import base64
import json
import sys

import requests

from .ui import red


class JiraClient:
    """Authenticated Jira REST API client.

    All methods either return parsed JSON or exit the process with a
    human-readable error message on non-2xx responses.
    """

    def __init__(self, base_url: str, email: str, token: str) -> None:
        self.api_base    = f"{base_url}/rest/api/3"
        raw              = f"{email}:{token}".encode()
        self.auth_header = {"Authorization": f"Basic {base64.b64encode(raw).decode()}"}

    def _headers(self, extra: dict | None = None) -> dict:
        h = {**self.auth_header, "Accept": "application/json"}
        if extra:
            h.update(extra)
        return h

    def _raise_for_status(self, resp: requests.Response, context: str = "") -> None:
        if resp.ok:
            return
        try:
            detail = resp.json()
            msgs   = detail.get("errorMessages", []) or []
            errs   = detail.get("errors", {})
            if errs:
                msgs += [f"{k}: {v}" for k, v in errs.items()]
            msg = "; ".join(msgs) if msgs else resp.text[:200]
        except Exception:
            msg = resp.text[:200]
        label = f" ({context})" if context else ""
        print(red(f"\n  ✗ Jira API error {resp.status_code}{label}: {msg}\n"))
        sys.exit(1)

    def get(self, path: str, params: dict | None = None) -> dict | list:
        url  = f"{self.api_base}{path}"
        resp = requests.get(url, headers=self._headers(), params=params)
        self._raise_for_status(resp, path)
        return resp.json()

    def post(self, path: str, body: dict) -> dict:
        url  = f"{self.api_base}{path}"
        resp = requests.post(
            url,
            headers=self._headers({"Content-Type": "application/json"}),
            data=json.dumps(body),
        )
        self._raise_for_status(resp, path)
        return resp.json() if resp.content else {}

    def put(self, path: str, body: dict) -> None:
        url  = f"{self.api_base}{path}"
        resp = requests.put(
            url,
            headers=self._headers({"Content-Type": "application/json"}),
            data=json.dumps(body),
        )
        self._raise_for_status(resp, path)
