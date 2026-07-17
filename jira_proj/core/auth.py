"""core/auth.py — Environment loading and shell-profile management for the Jira CLI."""

import os
import re
import sys
from pathlib import Path

from .ui import red, muted


# ── Required environment variables ────────────────────────────────────────────

def load_env() -> tuple[str, str, str]:
    """Read and validate required env vars. Exits with an error if any are missing."""
    base_url = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
    email    = os.environ.get("JIRA_EMAIL", "")
    token    = os.environ.get("JIRA_API_TOKEN", "")

    missing = [name for name, val in [
        ("JIRA_BASE_URL", base_url),
        ("JIRA_EMAIL",    email),
        ("JIRA_API_TOKEN", token),
    ] if not val]

    if missing:
        print(red(f"\n  ✗ Missing required environment variable(s): {', '.join(missing)}"))
        print(muted("    Set them in your shell profile or a .env file and try again.\n"))
        sys.exit(1)

    return base_url, email, token


# ── Shell profile helpers ──────────────────────────────────────────────────────

_PROFILE_BLOCK_START = "# >>> jira-cli setup >>>"
_PROFILE_BLOCK_END   = "# <<< jira-cli setup <<<"
_GH_TOKEN_LINE       = 'export GITHUB_TOKEN='


def detect_shell_profile() -> Path:
    """Return the most appropriate shell profile path based on $SHELL."""
    shell = os.environ.get("SHELL", "")
    home  = Path.home()
    if "zsh" in shell:
        return home / ".zshrc"
    profile = home / ".bash_profile"
    return profile if profile.exists() else home / ".bashrc"


def load_github_token_from_profile() -> str:
    """Read GITHUB_TOKEN from the managed shell-profile block, if present.

    Sets os.environ["GITHUB_TOKEN"] as a side-effect so subsequent calls
    to os.environ.get() see it without re-reading the file.
    Returns the token string, or "" if not found.
    """
    profile = detect_shell_profile()
    if not profile.exists():
        return ""
    content = profile.read_text(encoding="utf-8")
    start_idx = content.find(_PROFILE_BLOCK_START)
    end_idx   = content.find(_PROFILE_BLOCK_END, start_idx + 1) if start_idx != -1 else -1
    if start_idx == -1 or end_idx == -1:
        return ""
    block = content[start_idx:end_idx + len(_PROFILE_BLOCK_END)]
    m = re.search(r'^export GITHUB_TOKEN="?([^"\n]+)"?', block, re.MULTILINE)
    if m:
        token = m.group(1).strip()
        os.environ["GITHUB_TOKEN"] = token
        return token
    return ""


def save_github_token_to_profile(token: str) -> bool:
    """Add or update GITHUB_TOKEN inside the managed jira-cli block.

    Returns True if the profile was updated, False if it was left unchanged
    or if no managed block exists (token is still live in os.environ only).
    """
    profile = detect_shell_profile()
    if not profile.exists():
        return False

    content   = profile.read_text(encoding="utf-8")
    start_idx = content.find(_PROFILE_BLOCK_START)
    end_idx   = content.find(_PROFILE_BLOCK_END, start_idx + 1) if start_idx != -1 else -1
    if start_idx == -1 or end_idx == -1:
        return False

    block_end_full = end_idx + len(_PROFILE_BLOCK_END)
    block          = content[start_idx:block_end_full]
    new_line       = f'export GITHUB_TOKEN="{token}"\n'

    line_re = re.compile(r"^export GITHUB_TOKEN=.*\n?", re.MULTILINE)
    if line_re.search(block):
        new_block = line_re.sub(new_line, block)
    else:
        insert_at = block.rfind(_PROFILE_BLOCK_END)
        new_block = block[:insert_at] + new_line + block[insert_at:]

    if new_block == block:
        return False

    new_content = content[:start_idx] + new_block + content[block_end_full:]
    profile.write_text(new_content, encoding="utf-8")
    return True
