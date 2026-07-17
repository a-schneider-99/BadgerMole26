#!/usr/bin/env python3
"""
setup.py — One-time interactive setup for the Jira CLI (`ticket`).

Guides the user through setting JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN,
then adds the `ticket` alias — all written to the detected shell profile.

Usage:
    python3 jira_proj/setup.py
"""

import os
import re
import sys
from pathlib import Path

# ── ANSI helpers ──────────────────────────────────────────────────────────────

def colour(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"

def bold(text: str)   -> str: return colour(text, "1")
def green(text: str)  -> str: return colour(text, "32")
def yellow(text: str) -> str: return colour(text, "33")
def red(text: str)    -> str: return colour(text, "31")
def cyan(text: str)   -> str: return colour(text, "36")
def muted(text: str)  -> str: return colour(text, "90")

def divider() -> None:
    print(muted("─" * 60))

def prompt(label: str, default: str = "", secret: bool = False) -> str:
    hint = f" [{mask(default) if secret and default else default}]" if default else ""
    value = input(f"  {bold('▶')} {label}{hint}: ").strip()
    return value if value else default

def confirm(question: str) -> bool:
    ans = input(f"\n  {bold('?')} {question} [y/N]: ").strip().lower()
    return ans in ("y", "yes")

def mask(value: str) -> str:
    """Show only the first 4 and last 4 characters of a secret."""
    if len(value) <= 8:
        return "****"
    return value[:4] + "****" + value[-4:]

# ── Shell profile detection ───────────────────────────────────────────────────

def detect_profile() -> Path:
    """Return the most appropriate shell profile path based on $SHELL."""
    shell = os.environ.get("SHELL", "")
    home  = Path.home()
    if "zsh" in shell:
        return home / ".zshrc"
    if "bash" in shell:
        # macOS uses .bash_profile; Linux typically uses .bashrc
        profile = home / ".bash_profile"
        return profile if profile.exists() else home / ".bashrc"
    # Fallback
    return home / ".bashrc"

# ── Profile read/write helpers ────────────────────────────────────────────────

# Sentinel comments that bracket the managed block in the shell profile
_BLOCK_START = "# >>> jira-cli setup >>>"
_BLOCK_END   = "# <<< jira-cli setup <<<"

def read_profile(path: Path) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""

def build_block(
    base_url: str,
    email: str,
    token: str,
    alias_path: str,
    gh_token: str = "",
    watsonx_api_key: str = "",
    watsonx_project_id: str = "",
    watsonx_url: str = "",
) -> str:
    lines = [
        f"{_BLOCK_START}\n",
        f"export JIRA_BASE_URL=\"{base_url}\"\n",
        f"export JIRA_EMAIL=\"{email}\"\n",
        f"export JIRA_API_TOKEN=\"{token}\"\n",
    ]
    if gh_token:
        lines.append(f"export GITHUB_TOKEN=\"{gh_token}\"\n")
    if watsonx_api_key:
        lines.append(f"export WATSONX_API_KEY=\"{watsonx_api_key}\"\n")
    if watsonx_project_id:
        lines.append(f"export WATSONX_PROJECT_ID=\"{watsonx_project_id}\"\n")
    if watsonx_url:
        lines.append(f"export WATSONX_URL=\"{watsonx_url}\"\n")
    lines.append(f"alias ticket=\"python3 {alias_path}\"\n")
    lines.append(f"{_BLOCK_END}\n")
    return "".join(lines)

def update_profile(
    path: Path,
    base_url: str,
    email: str,
    token: str,
    alias_path: str,
    gh_token: str = "",
    watsonx_api_key: str = "",
    watsonx_project_id: str = "",
    watsonx_url: str = "",
) -> bool:
    """
    Insert or replace the managed block in the shell profile.
    Returns True if the file was modified, False if unchanged.
    """
    content   = read_profile(path)
    new_block = build_block(
        base_url, email, token, alias_path, gh_token,
        watsonx_api_key, watsonx_project_id, watsonx_url,
    )

    # Replace existing block if present
    pattern = re.compile(
        rf"{re.escape(_BLOCK_START)}.*?{re.escape(_BLOCK_END)}\n?",
        re.DOTALL,
    )
    if pattern.search(content):
        new_content = pattern.sub(new_block, content)
    else:
        # Append with a leading blank line for readability
        sep         = "\n" if content and not content.endswith("\n\n") else ""
        new_content = content + sep + new_block

    if new_content == content:
        return False  # nothing changed

    path.write_text(new_content, encoding="utf-8")
    return True

# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║       Jira CLI — Setup Script        ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
    print()
    print("  This script will set up the required environment variables")
    print("  and the " + cyan("ticket") + " alias in your shell profile.")
    print()

    profile_path = detect_profile()

    # ── Step 1: Confirm profile path ─────────────────────────────────────────
    divider()
    print(bold("  Step 1 of 7 — Shell profile"))
    divider()
    print(f"  Detected profile: {cyan(str(profile_path))}\n")

    raw = prompt("Path to shell profile", default=str(profile_path))
    profile_path = Path(raw).expanduser()
    print(green(f"\n  ✓ Will write to: {profile_path}\n"))

    # ── Step 2: JIRA_BASE_URL ─────────────────────────────────────────────────
    print()
    divider()
    print(bold("  Step 2 of 7 — Jira base URL"))
    divider()
    print("  The root URL of your Atlassian Cloud instance.")
    print(muted("  Example: https://yourcompany.atlassian.net\n"))

    current_url = os.environ.get("JIRA_BASE_URL", "")
    while True:
        base_url = prompt("JIRA_BASE_URL", default=current_url).rstrip("/")
        if base_url.startswith("http"):
            print(green(f"\n  ✓ Base URL: {base_url}\n"))
            break
        print(red("  ✗ URL must start with http:// or https://"))

    # ── Step 3: JIRA_EMAIL ────────────────────────────────────────────────────
    print()
    divider()
    print(bold("  Step 3 of 7 — Atlassian account email"))
    divider()
    print("  The email address you use to log in to Atlassian.\n")

    current_email = os.environ.get("JIRA_EMAIL", "")
    while True:
        email = prompt("JIRA_EMAIL", default=current_email)
        if "@" in email:
            print(green(f"\n  ✓ Email: {email}\n"))
            break
        print(red("  ✗ Please enter a valid email address."))

    # ── Step 4: JIRA_API_TOKEN ────────────────────────────────────────────────
    print()
    divider()
    print(bold("  Step 4 of 7 — Jira API token"))
    divider()
    print("  Generate a token at: " + cyan("https://id.atlassian.com") + " → Security → API tokens")
    print(muted("  The token will be stored in your shell profile — keep it private.\n"))

    current_token = os.environ.get("JIRA_API_TOKEN", "")
    token = prompt("JIRA_API_TOKEN", default=current_token, secret=True)
    if not token:
        print(red("\n  ✗ API token cannot be empty."))
        sys.exit(1)
    print(green(f"\n  ✓ Token accepted ({mask(token)})\n"))

    # ── Step 5: GITHUB_TOKEN (optional) ──────────────────────────────────────
    print()
    divider()
    print(bold("  Step 5 of 7 — GitHub Enterprise token") + muted("  (optional)"))
    divider()
    print("  Required for " + cyan("ticket git-convert") + " and " + cyan("ticket bulk-git-convert") + ".")
    print("  Generate a token at: " + cyan("https://github.ibm.com/settings/tokens"))
    print(muted("  Press Enter to skip if you don't use those commands.\n"))

    current_gh_token = os.environ.get("GITHUB_TOKEN", "")
    gh_token = prompt("GITHUB_TOKEN", default=current_gh_token, secret=True)
    if gh_token:
        print(green(f"\n  ✓ GitHub token accepted ({mask(gh_token)})\n"))
    else:
        print(muted("\n  Skipped — GITHUB_TOKEN will not be set.\n"))

    # ── Step 6: watsonx.ai credentials (optional) ────────────────────────────
    print()
    divider()
    print(bold("  Step 6 of 7 — watsonx.ai credentials") + muted("  (optional)"))
    divider()
    print("  Enables AI-assisted sync (" + cyan("ticket sync") + ") and smarter cross-linking.")
    print("  Get an API key at: " + cyan("https://cloud.ibm.com/iam/apikeys"))
    print("  Find your project ID in your watsonx.ai project settings.")
    print(muted("  Press Enter to skip — the tool works without these.\n"))

    current_wx_key = os.environ.get("WATSONX_API_KEY", "")
    watsonx_api_key = prompt("WATSONX_API_KEY", default=current_wx_key, secret=True)
    if watsonx_api_key:
        print(green(f"\n  ✓ watsonx.ai API key accepted ({mask(watsonx_api_key)})\n"))
    else:
        print(muted("\n  Skipped — WATSONX_API_KEY will not be set.\n"))

    watsonx_project_id = ""
    watsonx_url        = ""
    if watsonx_api_key:
        current_wx_proj = os.environ.get("WATSONX_PROJECT_ID", "")
        watsonx_project_id = prompt("WATSONX_PROJECT_ID", default=current_wx_proj)
        if watsonx_project_id:
            print(green(f"\n  ✓ watsonx.ai project ID: {watsonx_project_id}\n"))
        else:
            print(muted("\n  Skipped — WATSONX_PROJECT_ID will not be set.\n"))

        current_wx_url = os.environ.get("WATSONX_URL", "")
        watsonx_url = prompt(
            "WATSONX_URL",
            default=current_wx_url or "https://us-south.ml.cloud.ibm.com",
        )
        print(green(f"\n  ✓ watsonx.ai URL: {watsonx_url}\n"))

    # ── Step 7: ticket alias path ─────────────────────────────────────────────
    print()
    divider()
    print(bold("  Step 7 of 7 — ticket alias"))
    divider()

    script_path = Path(__file__).parent.resolve() / "jira.py"
    print("  The alias points to the jira.py script in this directory.")
    print(f"  Detected path: {cyan(str(script_path))}\n")

    raw_alias  = prompt("Path to jira.py", default=str(script_path))
    alias_path = str(Path(raw_alias).expanduser().resolve())
    print(green(f"\n  ✓ Alias: ticket → python3 {alias_path}\n"))

    # ── Preview ───────────────────────────────────────────────────────────────
    print()
    divider()
    print(bold("  Preview — block to be written to shell profile"))
    divider()
    block   = build_block(
        base_url, email, token, alias_path, gh_token,
        watsonx_api_key, watsonx_project_id, watsonx_url,
    )
    secrets = [s for s in (token, gh_token, watsonx_api_key) if s]
    for line in block.splitlines():
        display = line
        for s in secrets:
            display = display.replace(s, mask(s))
        print(green(f"  + {display}"))
    print()
    print(muted(f"  File: {profile_path}"))

    if not confirm(f"Write this block to {profile_path.name}?"):
        print(yellow("\n  ⚠ Aborted. No changes were written."))
        sys.exit(0)

    # ── Write ─────────────────────────────────────────────────────────────────
    modified = update_profile(
        profile_path, base_url, email, token, alias_path, gh_token,
        watsonx_api_key, watsonx_project_id, watsonx_url,
    )

    print()
    divider()
    if modified:
        print(bold(green("  ✓ Shell profile updated successfully.")))
    else:
        print(bold(yellow("  ⚠ No changes needed — profile already up to date.")))
    divider()
    print()
    print("  To activate immediately, run:")
    print(f"    {cyan(f'source {profile_path}')}")
    print()
    print("  Then use:")
    print(f"    {cyan('ticket view')}        look up or browse issues")
    print(f"    {cyan('ticket update')}      edit fields / add a comment")
    print(f"    {cyan('ticket create')}      create a new issue")
    print(f"    {cyan('ticket git-convert')} import a GHE issue as Jira")
    print(f"    {cyan('ticket sync')}        sync a linked Jira↔GHE pair")
    print()


if __name__ == "__main__":
    main()
