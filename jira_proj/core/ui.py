"""core/ui.py — ANSI colour helpers and shared terminal-prompt utilities."""


# ── ANSI colour helpers ────────────────────────────────────────────────────────

def colour(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"

def bold(text: str)   -> str: return colour(text, "1")
def green(text: str)  -> str: return colour(text, "32")
def yellow(text: str) -> str: return colour(text, "33")
def red(text: str)    -> str: return colour(text, "31")
def cyan(text: str)   -> str: return colour(text, "36")
def muted(text: str)  -> str: return colour(text, "90")


# ── Terminal helpers ───────────────────────────────────────────────────────────

def divider() -> None:
    print(muted("─" * 60))


def prompt(label: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    value = input(f"  {bold('▶')} {label}{hint}: ").strip()
    return value if value else default


def confirm(question: str) -> bool:
    ans = input(f"\n  {bold('?')} {question} [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def prompt_multiline(label: str) -> str:
    """Prompt for multi-line input; blank line finishes entry."""
    print(f"  {bold('▶')} {label} (blank line to finish):")
    lines = []
    while True:
        line = input("    ")
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)


def print_banner(title: str) -> None:
    """Print a standard bordered banner heading."""
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan(f"  ║  {title:<36}║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))
