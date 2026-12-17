"""Small helpers shared by the WebView2 page generators."""
from __future__ import annotations


def strip_mobile_media(css: str) -> str:
    """Drop max-width media blocks so a small WebView still uses desktop layout.

    The design drafts are 1440x900 desktop pages whose CSS contains mobile
    breakpoints.  A WebView window for a 470px chat page would otherwise match
    those breakpoints and render a different (mobile) layout.
    """
    out: list[str] = []
    pos = 0
    length = len(css)
    while pos < length:
        index = css.find("@media", pos)
        if index < 0:
            out.append(css[pos:])
            break
        brace = css.find("{", index)
        if brace < 0:
            out.append(css[pos:])
            break
        header = css[index:brace]
        depth = 1
        cursor = brace + 1
        while cursor < length and depth > 0:
            ch = css[cursor]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            cursor += 1
        if "max-width" in header.lower():
            out.append(css[pos:index])
        else:
            out.append(css[pos:cursor])
        pos = cursor
    return "".join(out)
