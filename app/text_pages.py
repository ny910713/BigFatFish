"""Text-only helpers shared by the WebView2 chat page.

These helpers used to live in the legacy Tk chat module.  Keeping them here
lets the application ship without that window code while the WebView2 chat
continues to paginate long summaries the same way.
"""
from __future__ import annotations

import re

SUMMARY_PAGE_CHARS = 600


def split_summary_pages(text: str, limit: int = SUMMARY_PAGE_CHARS) -> list[str]:
    """Split a long summary into readable pages without dropping content."""
    text = str(text or "").strip()
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[。！？!?；;])|\n+", text)
    pages: list[str] = []
    current = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if current and len(current) + len(part) + 1 > limit:
            pages.append(current)
            current = ""
        if len(part) <= limit:
            current = part if not current else current + "\n" + part
            continue
        if current:
            pages.append(current)
            current = ""
        while len(part) > limit:
            pages.append(part[:limit])
            part = part[limit:]
        current = part
    if current:
        pages.append(current)
    return pages or [text]
