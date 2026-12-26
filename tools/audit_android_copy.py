#!/usr/bin/env python3
"""Fail-closed audit for duplicated user-visible Android copy.

This runs automatically after build_android_assets.py generates assets/www and
again against the final APK archive inside android_packager.py.  It is a
release gate, not an optional style check: a repeated sentence/cycle in a
visible HTML node or in a JavaScript UI string aborts the build.

It deliberately does not flag every repeated short label on a page (buttons or
list rows may legitimately say 保存/删除 several times).  It detects accidental
copy-paste/append damage: an adjacent sentence or a repeated cycle within the
same visible text unit, plus an exact canonical check for the model-download
intro that regressed in v2.1.3.
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WWW = ROOT / "android" / "app" / "src" / "main" / "assets" / "www"

MODEL_DOWNLOAD_INTRO = (
    "手机端只列适合本地运行的轻量模型（文案 4 个 / 视觉 2 个），更大的模型请在 PC 端下载。"
    "安卓本地聊天使用文案模型，拍照、图片和图文分析使用视觉主模型与 mmproj。"
)
MIN_CYCLE_CHARS = 8
MAX_PERIOD = 24


class CopyAuditError(RuntimeError):
    pass


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", value)


def _unit_key(value: str) -> str:
    return _compact(re.sub(r"[，,、；;：:。！？!?…～~]+$", "", value))


def _units(text: str, pattern: str) -> list[str]:
    return [part.strip() for part in re.findall(pattern, text) if part.strip()]


def _cycle_in_units(parts: list[str], where: str) -> list[str]:
    problems: list[str] = []
    i = 0
    while i < len(parts):
        found = False
        remain = len(parts) - i
        for period in range(1, min(MAX_PERIOD, remain // 2) + 1):
            cycle = "".join(_compact(x) for x in parts[i:i + period])
            if len(cycle) < MIN_CYCLE_CHARS:
                continue
            if _unit_key(parts[i]) != _unit_key(parts[i + period]):
                continue
            run = period + 1
            while (i + run < len(parts)
                   and _unit_key(parts[i + run]) == _unit_key(parts[i + (run % period)])):
                run += 1
            if run >= period * 2:
                excerpt = "".join(parts[i:i + run])
                problems.append(f"{where}: {run // period} repeated cycles of period {period}: {excerpt[:150]}")
                i += run
                found = True
                break
        if not found:
            i += 1
    return problems


def repeated_copy_problems(value: str) -> list[str]:
    """Return accidental adjacent sentence/clause/phrase cycles in one copy unit."""
    text = re.sub(r"\s+", " ", value or "").strip()
    if len(_compact(text)) < MIN_CYCLE_CHARS * 2:
        return []
    problems: list[str] = []
    # Sentence/paragraph-level cycles (the model-download and vision-parse bug).
    sentences = _units(
        text,
        r"[^。！？!?；;\n]+[。！？!?；;]+[”’」』）)]*|[^。！？!?；;\n]+$",
    )
    problems.extend(_cycle_in_units(sentences, "sentence cycle"))
    # Clauses repeated with commas/colons/顿号 instead of sentence punctuation.
    clauses = _units(
        text,
        r"[^，,、；;：:。！？!?…\n]+[，,、；;：:。！？!?…]+[”’」』）)]*|[^，,、；;：:。！？!?…\n]+$",
    )
    if not problems:
        problems.extend(_cycle_in_units(clauses, "clause cycle"))
    # No punctuation at all: a whole tightly-compact phrase emitted repeatedly.
    tight = _compact(text)
    if not problems and len(tight) >= MIN_CYCLE_CHARS * 2:
        for period in range(1, len(tight) // 2 + 1):
            if len(tight) % period:
                continue
            if tight != tight[:period] * (len(tight) // period):
                continue
            if period >= MIN_CYCLE_CHARS:
                problems.append(
                    f"whole-text phrase cycle: {len(tight) // period} copies of period {period}: {text[:150]}"
                )
            break
    return problems


class _VisibleHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden_depth = 0
        self.text_nodes: list[tuple[str, str]] = []
        self.attributes: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "svg", "template"}:
            self.hidden_depth += 1
        for name, value in attrs:
            if name in {"placeholder", "aria-label", "title"} and value and value.strip():
                self.attributes.append((tag, name, value))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag in {"script", "style", "svg", "template"}:
            self.hidden_depth = max(0, self.hidden_depth - 1)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "svg", "template"}:
            self.hidden_depth = max(0, self.hidden_depth - 1)

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth and data.strip():
            self.text_nodes.append(("text", data.strip()))


def _string_literals(source: str):
    """Yield JavaScript string/template literal bodies, skipping interpolation."""
    i = 0
    n = len(source)
    while i < n:
        quote = source[i]
        if quote not in "'\"`":
            i += 1
            continue
        i += 1
        buf: list[str] = []
        while i < n:
            c = source[i]
            if c == "\\":
                if i + 1 < n:
                    buf.append(source[i + 1])
                    i += 2
                    continue
            if c == quote:
                i += 1
                break
            if quote == "`" and source.startswith("${", i):
                j = i + 2
                depth = 1
                while j < n and depth:
                    if source[j] == "\\":
                        j += 2
                        continue
                    if source[j] == "{":
                        depth += 1
                    elif source[j] == "}":
                        depth -= 1
                    j += 1
                buf.append(" ")
                i = j
                continue
            buf.append(c)
            i += 1
        yield "".join(buf)


def _has_cjk(value: str) -> bool:
    return re.search(r"[\u3400-\u9fff]", value) is not None


def audit_sources(html_files: dict[str, str], js_files: dict[str, str]) -> tuple[int, list[str]]:
    failures: list[str] = []
    checked = 0
    for name, html in sorted(html_files.items()):
        parser = _VisibleHTML()
        parser.feed(html)
        for index, (_, text) in enumerate(parser.text_nodes, 1):
            checked += 1
            failures.extend(f"{name} visible text #{index} {p}" for p in repeated_copy_problems(text))
        for tag, attr, value in parser.attributes:
            checked += 1
            failures.extend(f"{name} <{tag} {attr}> {p}" for p in repeated_copy_problems(value))
        # Inline scripts are game logic and sometimes contain visible copy.
        for index, body in enumerate(re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.I | re.S), 1):
            for literal in _string_literals(body):
                if (len(literal) < 30 or "<" in literal or "=>" in literal or "function" in literal
                        or not _has_cjk(literal)):
                    continue
                checked += 1
                failures.extend(f"{name} inline script #{index} literal {p}" for p in repeated_copy_problems(literal))
    for name, source in sorted(js_files.items()):
        for literal in _string_literals(source):
            if (len(literal) < 30 or "<" in literal or "=>" in literal or "function" in literal
                    or not _has_cjk(literal)):
                continue
            checked += 1
            failures.extend(f"{name} JS literal {p}" for p in repeated_copy_problems(literal))
    # Exact content contract for the page that the v2.1.3 screenshot reported.
    model_page = html_files.get("m-model-download.html")
    if model_page is not None:
        parser = _VisibleHTML()
        parser.feed(model_page)
        actual = next((text for _, text in parser.text_nodes if text.startswith("手机端只列适合本地运行")), "")
        if _compact(actual) != _compact(MODEL_DOWNLOAD_INTRO):
            failures.append(
                "m-model-download.html model-download intro must contain the canonical copy exactly once"
            )
    return checked, failures


def _read_sources_from_archive(archive: zipfile.ZipFile) -> tuple[dict[str, str], dict[str, str]]:
    html_files: dict[str, str] = {}
    js_files: dict[str, str] = {}
    for name in archive.namelist():
        if name.startswith("assets/www/") and name.lower().endswith(".html"):
            html_files[name.removeprefix("assets/www/")] = archive.read(name).decode("utf-8")
        elif name.startswith("assets/www/") and name.lower().endswith(".js"):
            js_files[name.removeprefix("assets/www/")] = archive.read(name).decode("utf-8")
    return html_files, js_files


def audit_apk_archive(archive: zipfile.ZipFile) -> tuple[int, list[str]]:
    html_files, js_files = _read_sources_from_archive(archive)
    if not html_files:
        return 0, ["APK has no readable assets/www HTML pages"]
    return audit_sources(html_files, js_files)


def audit_directory(directory: Path) -> tuple[int, list[str]]:
    html_files = {p.name: p.read_text(encoding="utf-8") for p in directory.glob("*.html")}
    js_files = {p.name: p.read_text(encoding="utf-8") for p in directory.glob("*.js")}
    return audit_sources(html_files, js_files)


def _self_test() -> int:
    bad_model = "开头说明。" + "安卓本地聊天使用文案模型，拍照、图片和图文分析使用视觉主模型与 mmproj。" * 4
    bad_vision = "哦？是动画里的角色吗？～\n" * 3
    bad_clause = "鱼鱼想和老大一起看动画，鱼鱼想和老大一起看动画，鱼鱼想和老大一起看动画。"
    benign = "哈哈，好的！这张图里是蓝色头发的卡通角色，正在看窗外。"
    cases = [(bad_model, True), (bad_vision, True), (bad_clause, True), (benign, False)]
    for text, expected in cases:
        actual = bool(repeated_copy_problems(text))
        if actual != expected:
            print(f"FAIL copy audit self-test expected={expected}: {text[:70]}", file=sys.stderr)
            return 1
    print(f"PASS Android copy audit self-test ({len(cases)} cases incl. model/vision/clause repetition and benign prose)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit duplicate user-visible copy in Android WebView assets")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--www", type=Path, default=WWW)
    parser.add_argument("--apk", type=Path)
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    try:
        if args.apk:
            with zipfile.ZipFile(args.apk) as archive:
                checked, failures = audit_apk_archive(archive)
            scope = str(args.apk)
        else:
            checked, failures = audit_directory(args.www)
            scope = str(args.www)
    except (OSError, UnicodeError, zipfile.BadZipFile) as exc:
        print(f"Android copy audit failed to read {args.www}: {exc}", file=sys.stderr)
        return 1
    if failures:
        print(f"Android copy audit FAILED: {len(failures)} duplicated/contract problem(s) in {scope}", file=sys.stderr)
        for item in failures[:30]:
            print("  - " + item, file=sys.stderr)
        return 1
    print(f"Android copy audit PASS: {checked} visible text/attribute/JS-string units, 0 repeated-copy defects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
