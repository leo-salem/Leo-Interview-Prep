from __future__ import annotations

import markdown as md

_EXTENSIONS = ["fenced_code", "tables", "nl2br", "sane_lists"]


def render(text: str | None) -> str:
    """Render markdown to HTML. Safe for the local-only context (single user)."""
    if not text:
        return ""
    return md.markdown(text, extensions=_EXTENSIONS, output_format="html5")
