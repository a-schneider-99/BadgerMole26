"""jira_proj/ui.py — Compatibility shim. Use jira_proj.core.ui instead."""
from jira_proj.core.ui import (  # noqa: F401
    bold, colour, confirm, cyan, divider, green, muted, print_banner,
    prompt, prompt_multiline, red, yellow,
)
