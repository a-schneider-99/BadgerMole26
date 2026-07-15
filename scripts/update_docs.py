#!/usr/bin/env python3
"""
update_docs.py — Interactively add new entries to product documentation files.

Usage:
    python scripts/update_docs.py
    # or, if executable:
    ./scripts/update_docs.py

The script will prompt you for:
  1. Product   — which doc file to update (detected from docs/)
  2. Section   — which section of that doc to add information to
  3. Information — the content to insert
"""

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# ── Configuration ────────────────────────────────────────────────────────────

DOCS_DIR = Path(__file__).parent.parent / "docs"

# Maps each numbered menu choice → (display label, H2 header pattern, append style)
# append style: "table_row" | "numbered_entry" | "bullet"
SECTIONS = [
    ("Overview",                    r"^## Overview",                             "bullet"),
    ("Environment Setup",           r"^## Environment Setup",                    "numbered_entry"),
    ("Command Line Arguments / CLI",r"^## Command Line Arguments",               "table_row"),
    ("Access Permissions & Roles",  r"^## Access Permissions",                   "table_row"),
    ("Troubleshooting",             r"^## Troubleshooting",                      "numbered_entry"),
    ("Glossary",                    r"^## Glossary",                             "table_row"),
    ("Document Maintenance",        r"^## Document Maintenance",                  "bullet"),
]

# ── Helpers ───────────────────────────────────────────────────────────────────

def colour(text: str, code: str) -> str:
    """Wrap text in an ANSI colour code (ignored on Windows without ANSI support)."""
    return f"\033[{code}m{text}\033[0m"

def bold(text: str) -> str:
    return colour(text, "1")

def green(text: str) -> str:
    return colour(text, "32")

def yellow(text: str) -> str:
    return colour(text, "33")

def red(text: str) -> str:
    return colour(text, "31")

def cyan(text: str) -> str:
    return colour(text, "36")

def divider() -> None:
    print(colour("─" * 60, "90"))

def prompt(label: str, default: str = "") -> str:
    """Show a styled prompt and return stripped input."""
    hint = f" [{default}]" if default else ""
    value = input(f"  {bold('▶')} {label}{hint}: ").strip()
    return value if value else default

# ── Step 1: Discover available products ──────────────────────────────────────

def discover_products() -> dict[str, Path]:
    """Return a dict of {display_name: Path} for every .md file in DOCS_DIR."""
    if not DOCS_DIR.exists():
        print(red(f"\n✗ docs/ directory not found at: {DOCS_DIR}"))
        sys.exit(1)

    products = {}
    for f in sorted(DOCS_DIR.glob("*.md")):
        display = f.stem  # e.g. "data-integration"
        products[display] = f
    return products

def select_product(products: dict[str, Path]) -> tuple[str, Path]:
    """Show a numbered product menu and return (name, path)."""
    print()
    divider()
    print(bold("  Step 1 of 3 — Select a product"))
    divider()
    print(f"  Available products in {cyan('docs/')}:\n")

    keys = list(products.keys())
    for i, name in enumerate(keys, start=1):
        print(f"    {bold(str(i))}.  {name}")

    print()
    while True:
        raw = prompt("Enter number")
        if raw.isdigit() and 1 <= int(raw) <= len(keys):
            chosen = keys[int(raw) - 1]
            print(green(f"\n  ✓ Selected: {chosen}\n"))
            return chosen, products[chosen]
        print(red(f"  ✗ Please enter a number between 1 and {len(keys)}."))

# ── Step 2: Select section ────────────────────────────────────────────────────

def select_section() -> tuple[str, str, str]:
    """Show numbered section menu. Returns (label, header_pattern, style)."""
    print()
    divider()
    print(bold("  Step 2 of 3 — Select a section"))
    divider()
    print("  Which section should the new information be added to?\n")

    for i, (label, _, _) in enumerate(SECTIONS, start=1):
        print(f"    {bold(str(i))}.  {label}")

    print()
    while True:
        raw = prompt("Enter number")
        if raw.isdigit() and 1 <= int(raw) <= len(SECTIONS):
            choice = SECTIONS[int(raw) - 1]
            print(green(f"\n  ✓ Section: {choice[0]}\n"))
            return choice  # (label, pattern, style)
        print(red(f"  ✗ Please enter a number between 1 and {len(SECTIONS)}."))

# ── Step 3: Collect information ───────────────────────────────────────────────

def collect_information(section_label: str, style: str) -> str:
    """Prompt the user for the new content. Returns the raw information string."""
    print()
    divider()
    print(bold("  Step 3 of 3 — Enter the new information"))
    divider()
    print(f"  Section  : {cyan(section_label)}")
    print(f"  Style    : {cyan(style.replace('_', ' '))}")
    print()

    if style == "table_row":
        print("  A new row will be added to the table in this section.")
        print("  For table sections the format differs per section — enter the")
        print("  full row content when prompted (columns separated by  |  are")
        print("  formatted automatically).\n")
    elif style == "numbered_entry":
        print("  A new numbered item will be appended to this section.\n")
    else:
        print("  A new bullet point will be appended to this section.\n")

    info = prompt("Information to add")
    if not info:
        print(red("\n  ✗ Information cannot be empty. Aborting."))
        sys.exit(1)
    return info

# ── Insertion logic ───────────────────────────────────────────────────────────

def find_section_bounds(lines: list[str], header_pattern: str) -> tuple[int, int]:
    """
    Return (section_start, next_section_start) line indices.
    section_start  = index of the matching ## header line
    next_section_start = index of the next ## header (or EOF)
    """
    section_start = None
    for i, line in enumerate(lines):
        if section_start is None:
            if re.match(header_pattern, line):
                section_start = i
        else:
            # A new H2 or a horizontal rule that starts a new section
            if re.match(r"^## ", line):
                return section_start, i

    if section_start is None:
        return -1, -1  # section not found

    return section_start, len(lines)


def count_existing_numbered_items(lines: list[str], start: int, end: int) -> int:
    """Count how many top-level numbered list items exist in a slice."""
    count = 0
    for line in lines[start:end]:
        if re.match(r"^\d+\.", line.strip()):
            count += 1
    return count


def build_new_entry(info: str, style: str, existing_count: int, section_label: str) -> list[str]:
    """
    Return a list of lines to insert based on the style.
    """
    ts = datetime.now().strftime("%Y-%m-%d")

    if style == "table_row":
        # Different table schemas per section — we do a best-effort two-column fallback.
        # For CLI section: Flag | Short | Type | Default | Description
        # For Permissions : Role | Who | What
        # For Glossary    : Term | Definition
        # For Maintenance : Field | Value
        # The user is expected to supply pipe-delimited content or a plain entry.
        if "|" in info:
            # User supplied raw pipe-delimited row — wrap in table markdown
            row = f"| {info.strip().strip('|').strip()} |"
        else:
            # Fallback: single-value row padded to two columns
            row = f"| {info} | _(added {ts})_ |"
        return [row + "\n"]

    elif style == "numbered_entry":
        next_num = existing_count + 1
        return [f"\n{next_num}. {info}\n"]

    else:  # bullet
        return [f"\n- {info}\n"]


def insert_into_section(
    lines: list[str],
    header_pattern: str,
    style: str,
    info: str,
    section_label: str,
) -> list[str]:
    """
    Find the correct insertion point and return the updated lines list.
    Inserts just before the trailing '---' separator of the section (if present),
    or just before the next ## header.
    """
    start, end = find_section_bounds(lines, header_pattern)

    if start == -1:
        print(red(f"\n  ✗ Could not locate section '{section_label}' in the document."))
        sys.exit(1)

    # Find last non-blank line before the section boundary
    insert_at = end  # default: right before next section
    for i in range(end - 1, start, -1):
        stripped = lines[i].strip()
        if stripped == "---":
            insert_at = i  # insert before the trailing divider
            break
        if stripped:  # last meaningful content line
            insert_at = i + 1
            break

    # Count existing numbered items if needed
    existing = count_existing_numbered_items(lines, start, end) if style == "numbered_entry" else 0

    new_lines = build_new_entry(info, style, existing, section_label)

    return lines[:insert_at] + new_lines + lines[insert_at:]


# ── Preview & confirm ─────────────────────────────────────────────────────────

def show_preview(doc_path: Path, original: list[str], updated: list[str]) -> None:
    """Print a compact diff of added lines."""
    print()
    divider()
    print(bold("  Preview — lines to be added"))
    divider()

    added = [l for l in updated if l not in original]
    for line in added:
        stripped = line.rstrip()
        if stripped:
            print(green(f"  + {stripped}"))

    print(f"\n  File: {cyan(str(doc_path.relative_to(Path.cwd())))}")


def confirm(question: str) -> bool:
    ans = input(f"\n  {bold('?')} {question} [y/N]: ").strip().lower()
    return ans in ("y", "yes")


# ── Git operations ────────────────────────────────────────────────────────────

def run_git(*args: str) -> subprocess.CompletedProcess:
    """Run a git command, returning the CompletedProcess."""
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
    )
    return result


def git_commit_and_push(doc_path: Path, product: str, section: str) -> None:
    """Stage the changed file, commit, and optionally push."""
    rel = str(doc_path.relative_to(Path(__file__).parent.parent))
    commit_msg = f"docs({product}): update {section} section [{datetime.now().strftime('%Y-%m-%d')}]"

    print()
    divider()
    print(bold("  Git — commit & push"))
    divider()

    # Stage
    stage = run_git("add", rel)
    if stage.returncode != 0:
        print(red(f"\n  ✗ git add failed:\n{stage.stderr}"))
        sys.exit(1)
    print(green(f"  ✓ Staged: {rel}"))

    # Commit
    commit = run_git("commit", "-m", commit_msg)
    if commit.returncode != 0:
        print(red(f"\n  ✗ git commit failed:\n{commit.stderr}"))
        sys.exit(1)
    print(green(f"  ✓ Committed: \"{commit_msg}\""))

    # Confirm push
    if not confirm("Push to remote (main)?"):
        print(yellow("\n  ⚠ Skipped push. Your commit is saved locally — run `git push` when ready."))
        return

    push = run_git("push", "origin", "main")
    if push.returncode != 0:
        print(red(f"\n  ✗ git push failed:\n{push.stderr}"))
        print(yellow("  Your commit is saved locally. Resolve the issue above and push manually."))
        sys.exit(1)

    print(green("  ✓ Pushed to origin/main successfully."))


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║     Documentation Update Script      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    # ── 1. Product ────────────────────────────────────────────────────────────
    products = discover_products()

    if not products:
        print(red(f"\n  ✗ No .md files found in {DOCS_DIR}. Nothing to update."))
        sys.exit(1)

    product_name, doc_path = select_product(products)

    # ── 2. Section ────────────────────────────────────────────────────────────
    section_label, header_pattern, style = select_section()

    # ── 3. Information ────────────────────────────────────────────────────────
    info = collect_information(section_label, style)

    # ── Read current doc ──────────────────────────────────────────────────────
    original_lines = doc_path.read_text(encoding="utf-8").splitlines(keepends=True)

    # ── Insert ────────────────────────────────────────────────────────────────
    updated_lines = insert_into_section(
        list(original_lines),
        header_pattern,
        style,
        info,
        section_label,
    )

    # ── Preview ───────────────────────────────────────────────────────────────
    show_preview(doc_path, original_lines, updated_lines)

    if not confirm("Write these changes to the file?"):
        print(yellow("\n  ⚠ Aborted. No changes were written."))
        sys.exit(0)

    # ── Write ─────────────────────────────────────────────────────────────────
    doc_path.write_text("".join(updated_lines), encoding="utf-8")
    print(green(f"\n  ✓ File updated: {doc_path.relative_to(Path.cwd())}"))

    # ── Git ───────────────────────────────────────────────────────────────────
    if not confirm("Commit and push this change via git?"):
        print(yellow("\n  ⚠ Skipped git. File is saved locally — commit manually when ready."))
        sys.exit(0)

    git_commit_and_push(doc_path, product_name, section_label)

    print()
    divider()
    print(bold(green("  ✓ Done! Documentation updated successfully.")))
    divider()
    print()


if __name__ == "__main__":
    main()
