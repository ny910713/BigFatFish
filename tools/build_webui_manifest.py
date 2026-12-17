"""Merge generated window pages with the special WebView2 pages into manifest.json."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

SPECIAL = [
    ("wechat-reply-panel", "wechat-reply-panel.html", 900, 480),
    ("wechat-reply-group", "wechat-reply-group.html", 900, 480),
    ("context-menu", "context-menu.html", 404, 474),
    ("context-menu-action", "context-menu-action.html", 404, 474),
    ("context-menu-game", "context-menu-game.html", 404, 474),
    ("context-menu-meme", "context-menu-meme.html", 404, 474),
    ("pet-bubble", "pet-bubble.html", 340, 120),
    ("pet-bubble-three", "pet-bubble-three.html", 340, 145),
    ("desktop", "desktop.html", 1440, 900),
    ("pet-menu", "pet-menu.html", 404, 474),
    ("chat-live", "chat-live.html", 470, 734),
    ("wechat-live", "wechat-live.html", 900, 480),
    ("wechat-group-live", "wechat-group-live.html", 900, 480),
    ("wechat-picker", "wechat-picker.html", 560, 400),
    ("pet-bubble-live", "pet-bubble-live.html", 340, 170),
    ("tray-live", "tray-live.html", 44, 44),
    ("game-rps-live", "game-rps-live.html", 520, 540),
    ("game-dice-live", "game-dice-live.html", 520, 560),
    ("game-number-live", "game-number-live.html", 470, 420),
    ("game-mines-live", "game-mines-live.html", 540, 720),
    ("game-sudoku-live", "game-sudoku-live.html", 600, 820),
    ("game-ttt-live", "game-ttt-live.html", 600, 820),
    ("status", "status.html", 960, 740),
    ("settings", "settings.html", 960, 740),
]


def main() -> int:
    path = WEBUI / "manifest.json"
    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        current = []
    by_id = {str(e.get("id")): e for e in current if isinstance(e, dict)}
    for page_id, filename, width, height in SPECIAL:
        if (WEBUI / filename).is_file():
            by_id[page_id] = {
                "id": page_id, "file": filename, "source": filename,
                "width": width, "height": height, "kind": "special",
            }
    entries = sorted(by_id.values(), key=lambda e: str(e.get("id", "")))
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print("manifest entries:", len(entries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
