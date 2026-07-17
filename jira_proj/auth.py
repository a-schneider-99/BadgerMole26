"""jira_proj/auth.py — Compatibility shim. Use jira_proj.core.auth instead."""
from jira_proj.core.auth import (  # noqa: F401
    detect_shell_profile,
    load_env,
    load_github_token_from_profile,
    save_github_token_to_profile,
)
