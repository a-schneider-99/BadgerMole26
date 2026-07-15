#!/usr/bin/env python3
"""
search_docs.py — Interactively search product documentation files.

Usage:
    python scripts/search_docs.py            # prompts for everything
    ./scripts/search_docs.py                 # same, if executable

The script will prompt you for:
  1. Product   — a specific doc file, or "all" to search across every product
  2. Section   — which section to search in (or "all sections")
  3. Query     — what you are looking for (plain language)

Matching strategy:
  - First pass : keyword match  (all query words present in a block, case-insensitive)
  - Second pass: fuzzy fallback (difflib ratio >= 0.45 on any word pair)

When multiple matches are found the user is asked to pick one to view in full.
"""

import re
import sys
import difflib
from pathlib import Path

# ── Configuration ─────────────────────────────────────────────────────────────

DOCS_DIR = Path(__file__).parent.parent / "docs"

# Section menu: (display label, H2 header pattern)
SECTIONS = [
    ("All sections",                 None),
    ("Overview",                     r"^## Overview"),
    ("Environment Setup",            r"^## Environment Setup"),
    ("Command Line Arguments / CLI", r"^## Command Line Arguments"),
    ("Access Permissions & Roles",   r"^## Access Permissions"),
    ("Troubleshooting",              r"^## Troubleshooting"),
    ("Glossary",                     r"^## Glossary"),
    ("Document Maintenance",         r"^## Document Maintenance"),
]

FUZZY_THRESHOLD = 0.65   # minimum difflib ratio to count as a fuzzy hit
FUZZY_WORD_MIN  = 4      # only fuzzy-match words longer than this many chars

# ── ANSI helpers ──────────────────────────────────────────────────────────────

def colour(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"

def bold(text: str)   -> str: return colour(text, "1")
def green(text: str)  -> str: return colour(text, "32")
def yellow(text: str) -> str: return colour(text, "33")
def red(text: str)    -> str: return colour(text, "31")
def cyan(text: str)   -> str: return colour(text, "36")
def muted(text: str)  -> str: return colour(text, "90")
def magenta(text: str)-> str: return colour(text, "35")

def divider() -> None:
    print(muted("─" * 60))

def prompt(label: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    value = input(f"  {bold('▶')} {label}{hint}: ").strip()
    return value if value else default

# ── Product discovery ─────────────────────────────────────────────────────────

def discover_products() -> dict[str, Path]:
    if not DOCS_DIR.exists():
        print(red(f"\n  ✗ docs/ directory not found at: {DOCS_DIR}"))
        sys.exit(1)
    return {f.stem: f for f in sorted(DOCS_DIR.glob("*.md"))}


def select_product(products: dict[str, Path]) -> list[tuple[str, Path]]:
    """
    Show a numbered menu including an 'All products' option.
    Returns a list of (name, path) tuples to search.
    """
    print()
    divider()
    print(bold("  Step 1 of 3 — Select a product"))
    divider()
    print(f"  Available products in {cyan('docs/')}:\n")

    keys = list(products.keys())
    print(f"    {bold('0')}.  All products")
    for i, name in enumerate(keys, start=1):
        print(f"    {bold(str(i))}.  {name}")

    print()
    while True:
        raw = prompt("Enter number")
        if raw == "0":
            print(green(f"\n  ✓ Searching all products\n"))
            return list(products.items())
        if raw.isdigit() and 1 <= int(raw) <= len(keys):
            chosen = keys[int(raw) - 1]
            print(green(f"\n  ✓ Selected: {chosen}\n"))
            return [(chosen, products[chosen])]
        print(red(f"  ✗ Please enter a number between 0 and {len(keys)}."))


# ── Section selection ─────────────────────────────────────────────────────────

def select_section() -> tuple[str, str | None]:
    """
    Returns (label, header_pattern_or_None).
    None pattern means 'search all sections'.
    """
    print()
    divider()
    print(bold("  Step 2 of 3 — Select a section"))
    divider()
    print("  Narrow the search to a specific section, or search everywhere:\n")

    for i, (label, _) in enumerate(SECTIONS):
        print(f"    {bold(str(i))}.  {label}")

    print()
    while True:
        raw = prompt("Enter number")
        if raw.isdigit() and 0 <= int(raw) < len(SECTIONS):
            choice = SECTIONS[int(raw)]
            print(green(f"\n  ✓ Section: {choice[0]}\n"))
            return choice  # (label, pattern | None)
        print(red(f"  ✗ Please enter a number between 0 and {len(SECTIONS) - 1}."))


# ── Query input ───────────────────────────────────────────────────────────────

def collect_query(section_label: str) -> str:
    print()
    divider()
    print(bold("  Step 3 of 3 — Enter your search query"))
    divider()
    print(f"  Section scope : {cyan(section_label)}")
    print("  Tip: plain language works — e.g. 'how to reset password' or '--verbose flag'\n")

    query = prompt("What are you looking for?")
    if not query:
        print(red("\n  ✗ Query cannot be empty. Aborting."))
        sys.exit(1)
    return query


# ── Document parsing into blocks ──────────────────────────────────────────────

def parse_blocks(text: str, header_pattern: str | None) -> list[dict]:
    """
    Split a document into searchable blocks. Each block is a dict:
      {
        "product"  : str,          # doc file stem
        "section"  : str,          # H2 heading text
        "subsection": str | None,  # H3 heading text (if any)
        "lines"    : list[str],    # raw lines in this block
        "text"     : str,          # joined plain text (lowercased) for matching
      }

    If header_pattern is given, only blocks within the matching H2 are returned.
    """
    lines = text.splitlines()
    blocks: list[dict] = []

    current_h2 = "Preamble"
    current_h3 = None
    current_lines: list[str] = []
    in_target_section = header_pattern is None  # if no filter, always collect

    def flush():
        nonlocal current_lines
        joined = " ".join(l.strip() for l in current_lines if l.strip())
        if joined:
            blocks.append({
                "section"   : current_h2,
                "subsection": current_h3,
                "lines"     : list(current_lines),
                "text"      : joined.lower(),
            })
        current_lines = []

    for line in lines:
        # H2 boundary
        if re.match(r"^## ", line):
            flush()
            current_h2 = line.lstrip("#").strip()
            current_h3 = None
            in_target_section = (
                header_pattern is None or
                bool(re.match(header_pattern, line))
            )
            continue

        # H3 boundary
        if re.match(r"^### ", line):
            flush()
            current_h3 = line.lstrip("#").strip()
            continue

        if in_target_section:
            current_lines.append(line)

    flush()
    return blocks


# ── Matching ──────────────────────────────────────────────────────────────────

def keyword_match(block_text: str, query_words: list[str]) -> bool:
    """True if every query word appears somewhere in the block text."""
    return all(word in block_text for word in query_words)


def fuzzy_match(block_text: str, query_words: list[str]) -> float:
    """
    Returns the best fuzzy ratio between any (query_word, block_word) pair.
    Both the query word and the block word must exceed FUZZY_WORD_MIN characters
    to avoid spurious matches on short common words.
    """
    block_words = [w for w in re.findall(r"\w+", block_text) if len(w) >= FUZZY_WORD_MIN]
    best = 0.0
    for qw in query_words:
        if len(qw) < FUZZY_WORD_MIN:
            continue
        for bw in block_words:
            ratio = difflib.SequenceMatcher(None, qw, bw).ratio()
            if ratio > best:
                best = ratio
    return best


def search_blocks(
    blocks: list[dict],
    query: str,
) -> tuple[list[dict], str]:
    """
    Search blocks. Returns (matches, match_type) where match_type is
    'keyword', 'fuzzy', or 'none'.
    """
    query_words = [w.lower() for w in re.findall(r"\w+", query) if len(w) > 1]

    # Pass 1 — keyword
    keyword_hits = [b for b in blocks if keyword_match(b["text"], query_words)]
    if keyword_hits:
        return keyword_hits, "keyword"

    # Pass 2 — fuzzy fallback
    scored = []
    for b in blocks:
        score = fuzzy_match(b["text"], query_words)
        if score >= FUZZY_THRESHOLD:
            scored.append((score, b))
    scored.sort(key=lambda x: x[0], reverse=True)

    if scored:
        return [b for _, b in scored], "fuzzy"

    return [], "none"


# ── Result display ────────────────────────────────────────────────────────────

def format_block(match: dict, product: str, highlight_words: list[str]) -> str:
    """Render a match block with section breadcrumb and highlighted keywords."""
    breadcrumb = f"{cyan(product)}  ›  {bold(match['section'])}"
    if match["subsection"]:
        breadcrumb += f"  ›  {match['subsection']}"

    # Highlight matching words in the content lines
    rendered_lines = []
    for line in match["lines"]:
        out = line
        for word in highlight_words:
            out = re.sub(
                rf"(?i)({re.escape(word)})",
                lambda m: yellow(m.group(1)),
                out,
            )
        stripped = out.rstrip()
        if stripped:
            rendered_lines.append(f"    {stripped}")

    content = "\n".join(rendered_lines) if rendered_lines else muted("    (empty block)")
    return f"\n  {breadcrumb}\n\n{content}\n"


def show_match_summary(matches: list[dict], products_searched: list[str], match_type: str) -> None:
    """Print a compact numbered list of matches for the user to pick from."""
    tag = green("keyword") if match_type == "keyword" else yellow("fuzzy")
    scope = ", ".join(products_searched)
    print()
    divider()
    print(bold(f"  {len(matches)} match{'es' if len(matches) != 1 else ''} found")
          + f"  {muted('·')}  {tag} match  {muted('·')}  searched: {cyan(scope)}")
    divider()
    print()
    for i, m in enumerate(matches, start=1):
        sub = f"  ›  {m['subsection']}" if m["subsection"] else ""
        product_tag = muted(f"[{m.get('product', '?')}]  ")
        print(f"    {bold(str(i))}.  {product_tag}{m['section']}{sub}")
    print()


def pick_match(matches: list[dict]) -> dict:
    """Prompt the user to select one match by number. Returns the chosen block."""
    if len(matches) == 1:
        return matches[0]

    while True:
        raw = prompt(f"Select a result to view (1–{len(matches)}), or 0 to view all")
        if raw == "0":
            return None  # caller will print all
        if raw.isdigit() and 1 <= int(raw) <= len(matches):
            return matches[int(raw) - 1]
        print(red(f"  ✗ Please enter a number between 0 and {len(matches)}."))


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print()
    print(bold(cyan("  ╔══════════════════════════════════════╗")))
    print(bold(cyan("  ║     Documentation Search Script      ║")))
    print(bold(cyan("  ╚══════════════════════════════════════╝")))

    # ── 1. Discover & select product(s) ──────────────────────────────────────
    products = discover_products()
    if not products:
        print(red(f"\n  ✗ No .md files found in {DOCS_DIR}. Nothing to search."))
        sys.exit(1)

    selected = select_product(products)          # list of (name, path)

    # ── 2. Section scope ──────────────────────────────────────────────────────
    section_label, header_pattern = select_section()

    # ── 3. Query ──────────────────────────────────────────────────────────────
    query = collect_query(section_label)
    query_words = [w.lower() for w in re.findall(r"\w+", query) if len(w) > 1]

    # ── 4. Parse all selected docs into blocks ────────────────────────────────
    all_blocks: list[dict] = []
    for product_name, doc_path in selected:
        text = doc_path.read_text(encoding="utf-8")
        doc_blocks = parse_blocks(text, header_pattern)
        for b in doc_blocks:
            b["product"] = product_name          # tag each block with its source
        all_blocks.extend(doc_blocks)

    # ── 5. Search ─────────────────────────────────────────────────────────────
    print()
    print(muted("  Searching…"))
    matches, match_type = search_blocks(all_blocks, query)

    products_searched = [name for name, _ in selected]

    # ── 6. No results ─────────────────────────────────────────────────────────
    if not matches:
        print()
        divider()
        print(bold(red("  ✗ No matching information found.")))
        divider()
        print(f"\n  Query   : {cyan(query)}")
        print(f"  Section : {cyan(section_label)}")
        print(f"  Product : {cyan(', '.join(products_searched))}")
        print()
        print("  Suggestions:")
        print("    • Try broader keywords (e.g. 'auth' instead of 'authentication failure')")
        print("    • Search a different section or all sections")
        print("    • Add information with: " + cyan("python scripts/update_docs.py"))
        print()
        sys.exit(0)

    # ── 7. Show summary & let user pick ───────────────────────────────────────
    show_match_summary(matches, products_searched, match_type)

    if match_type == "fuzzy":
        print(yellow("  ⚠  No exact keyword matches found — showing closest fuzzy results.\n"))

    chosen = pick_match(matches)

    # ── 8. Render result(s) ───────────────────────────────────────────────────
    print()
    divider()
    print(bold("  Result"))
    divider()

    to_display = matches if chosen is None else [chosen]
    for match in to_display:
        print(format_block(match, match.get("product", "?"), query_words))
        divider()

    print()


if __name__ == "__main__":
    main()
