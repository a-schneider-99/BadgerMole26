"""core/adf.py — Atlassian Document Format (ADF) conversion helpers."""


def text_to_adf(text: str) -> dict:
    """Convert a plain-text string (may contain newlines) to minimal ADF."""
    paragraphs = []
    for para in text.split("\n"):
        para = para.strip()
        content = [{"type": "text", "text": para}] if para else []
        paragraphs.append({"type": "paragraph", "content": content})
    return {"version": 1, "type": "doc", "content": paragraphs}


def adf_to_text(node: dict | None, depth: int = 0) -> str:
    """Recursively extract plain text from an ADF node."""
    if not node or not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("text", "")
    parts = [adf_to_text(child, depth + 1) for child in node.get("content", [])]
    sep = "\n" if node.get("type") in ("paragraph", "heading", "listItem") else ""
    return sep.join(parts)
