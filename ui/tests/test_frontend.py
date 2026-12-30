#!/usr/bin/env python3
"""Static checks for the local pi chat UI (Python 3 stdlib only)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

UI = Path(__file__).resolve().parent.parent
INDEX = UI / "index.html"
APP_JS = UI / "app.js"
MARKDOWN_JS = UI / "markdown.js"
SERVER_PY = UI / "server.py"
CSS_FILES = [UI / "style.css", UI / "responsive.css"]

REQUIRED_IDS = [
    "app", "sidebar", "sidebarToggle", "sidebarOpen", "newChat", "sessions",
    "status", "statusText", "resizer", "sidebarBackdrop",
    "scroll", "messages", "empty", "slash", "composer", "input", "sendBtn",
    "logo-template", "slashBtn", "composerHint",
    "topStats", "modelBtn", "modelMenu", "effortBtn", "effortPanel",
    "effortTitle", "effortCount", "effortFill", "effortTicks", "effortRange",
    "micBtn",
]
FORBIDDEN_IDS = ("model", "think")

ICON_BUTTON_IDS = [
    "newChat", "sidebarToggle", "sidebarOpen", "slashBtn",
    "modelBtn", "effortBtn", "sendBtn", "micBtn",
]
TEXT_GLYPHS = ("+", "\u00ab", "\u00bb")
VOICE_TOKENS = ("activity-dots",)
PI_LOGO_COLORS = ("#F09082", "#4D9ABF", "#F1BE58")
PI_LOGO_VIEWBOX = "0 0 800 800"
PI_LOGO_PATHS = (
    "M165.29 165.29H517.36V400H400V282.65H165.29Z",
    "M165.29 282.65H282.65V400H400V517.36H282.65V634.72H165.29Z",
    "M517.36 400H634.72V634.72H517.36Z",
)
LEGACY_SELECTOR_RE = re.compile(r"(?<![\w-])#(?:model|think)(?![\w-])")

EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\uFE0F"
    "]"
)

results: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    results.append((name, bool(condition), detail))
    status = "PASS" if condition else "FAIL"
    print(f"{status}: {name}" + (f" -- {detail}" if detail and not condition else ""))


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_html_ids(html: str) -> None:
    ids = re.findall(r'\bid\s*=\s*"([^"]+)"', html)
    counts: dict[str, int] = {}
    for item in ids:
        counts[item] = counts.get(item, 0) + 1

    check("index.html has no duplicate ids", len(ids) == len(counts),
          f"duplicates: {[k for k, v in counts.items() if v > 1]}")
    for required in REQUIRED_IDS:
        check(f"id #{required} exactly once", counts.get(required, 0) == 1,
              f"found {counts.get(required, 0)}")
    for forbidden in FORBIDDEN_IDS:
        check(f"id #{forbidden} is absent", counts.get(forbidden, 0) == 0,
              f"found {counts.get(forbidden, 0)}")


def test_html_composer_and_sidebar(html: str) -> None:
    composer = re.search(r'<form[^>]*\bid="composer"[^>]*>(.*?)</form>', html, re.S)
    body = composer.group(1) if composer else ""
    for marker in (
        'id="slashBtn"', 'id="composerHint"', 'class="send-arrow"',
        'class="stop-square"', 'id="modelBtn"', 'id="modelMenu"',
        'id="effortBtn"', 'id="effortPanel"', 'id="effortTitle"',
        'id="effortCount"', 'id="effortFill"', 'id="effortTicks"',
        'id="effortRange"',
    ):
        check(f"composer contains {marker}", marker in body)

    send = re.search(r'<button[^>]*\bid="sendBtn"[^>]*>(.*?)</button>', html, re.S)
    send_text = re.sub(r"<[^>]+>", "", send.group(1)).strip() if send else ""
    check("#sendBtn has no hardcoded text 'Senden'", send is not None and "Senden" not in send_text,
          f"text={send_text!r}")

    check("#effortRange is a range input",
          re.search(r'<input\b[^>]*\bid="effortRange"[^>]*\btype="range"[^>]*>', html) is not None
          or re.search(r'<input\b[^>]*\btype="range"[^>]*\bid="effortRange"[^>]*>', html) is not None)
    check("#topStats is in main with class top-stats",
          re.search(r'<div[^>]*\bclass="top-stats"[^>]*\bid="topStats"[^>]*>', html) is not None
          or re.search(r'<div[^>]*\bid="topStats"[^>]*\bclass="top-stats"[^>]*>', html) is not None)
    check("index.html has no #model/#think refs", LEGACY_SELECTOR_RE.search(html) is None)


def button_inner(html: str, button_id: str) -> str | None:
    match = re.search(
        r'<button\b[^>]*\bid="' + re.escape(button_id) + r'"[^>]*>(.*?)</button>',
        html, re.S,
    )
    return match.group(1) if match else None


def test_html_icons(html: str) -> None:
    for button_id in ICON_BUTTON_IDS:
        inner = button_inner(html, button_id)
        check(f"#{button_id} contains inline <svg>", inner is not None and "<svg" in inner)
        glyphs = [g for g in TEXT_GLYPHS if g in re.sub(r"<[^>]+>", "", inner or "")]
        check(f"#{button_id} has no text glyph icon", not glyphs, f"glyphs={glyphs}")

    all_glyphs = []
    for match in re.finditer(r"<button\b[^>]*>(.*?)</button>", html, re.S):
        text = re.sub(r"<[^>]+>", "", match.group(1))
        for glyph in TEXT_GLYPHS:
            if glyph in text:
                all_glyphs.append(glyph)
    check("index.html buttons have no '+', '«', '»' glyphs", not all_glyphs,
          f"glyphs={all_glyphs}")


def test_pi_logo(html: str) -> None:
    head = re.search(r'<div class="sidebar-head">(.*?)</div>', html, re.S)
    empty_mark = re.search(r'<div class="empty-mark"[^>]*>(.*?)</div>', html, re.S)
    template = re.search(r'<template id="logo-template">(.*?)</template>', html, re.S)
    blocks = [
        (".sidebar-head", head.group(1) if head else ""),
        (".empty-mark", empty_mark.group(1) if empty_mark else ""),
        ("#logo-template", template.group(1) if template else ""),
    ]
    path_sets = []
    for label, block in blocks:
        svg = re.search(r'<svg\b[^>]*class="pi-logo"[^>]*>.*?</svg>', block, re.S)
        logo = svg.group(0) if svg else ""
        path_sets.append(tuple(re.findall(r'<path\b[^>]*>', logo)))
        check(f"{label} pi logo viewBox is {PI_LOGO_VIEWBOX}",
              f'viewBox="{PI_LOGO_VIEWBOX}"' in logo)
        for color in PI_LOGO_COLORS:
            check(f"{label} pi logo keeps {color}", color in logo)
        for path in PI_LOGO_PATHS:
            check(f"{label} pi logo keeps path {path[:20]}...", f'd="{path}"' in logo)
        check(f"{label} pi logo has 3 paths", len(re.findall(r"<path\b", logo)) == 3)
    check("all pi logo SVG paths identical",
          bool(path_sets[0]) and all(p == path_sets[0] for p in path_sets))


def test_css(html: str, app_js: str) -> None:
    for path in CSS_FILES:
        name = path.name
        css = strip_comments(path.read_text(encoding="utf-8"))
        balance = 0
        ok = True
        for ch in css:
            if ch == "{":
                balance += 1
            elif ch == "}":
                balance -= 1
                if balance < 0:
                    ok = False
                    break
        check(f"{name} balanced braces", ok and balance == 0, f"final depth={balance}")

        lower = css.lower()
        for token in ("box-shadow", "text-shadow", "blur(", "http://", "https://", "url(", ".activity-dots"):
            check(f"{name} has no {token!r}", token not in lower)
        check(f"{name} has no emoji", EMOJI_RE.search(css) is None,
              repr(EMOJI_RE.findall(css)))

        gradients = []
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selector, body = match.group(1), match.group(2)
            if "gradient(" in body.lower() and ".activity-text" not in selector:
                gradients.append(selector.strip()[-80:])
        check(f"{name} no gradients outside .activity-text", not gradients,
              f"offending selectors: {gradients}")
    style = strip_comments(CSS_FILES[0].read_text(encoding="utf-8"))
    check("style.css has .activity-text shimmer linear-gradient",
          "linear-gradient" in style.lower())

    for label, selector in ((".top-stats", r"\.top-stats"),
                            (".effort-fill", r"\.effort-fill"),
                            ("#effortRange", r"#effortRange")):
        blocks = re.findall(selector + r"\s*\{([^{}]*)\}", style)
        check(f"style.css styles {label} with declarations",
              any(b.strip() for b in blocks), f"blocks={len(blocks)}")
    check("style.css uses blue #2f7cf6", "#2f7cf6" in style.lower())

    for path in CSS_FILES:
        css = path.read_text(encoding="utf-8")
        check(f"{path.name} has no #model/#think refs", LEGACY_SELECTOR_RE.search(css) is None)

    for label, text in (("index.html", html), ("app.js", app_js),
                        ("style.css", CSS_FILES[0].read_text(encoding="utf-8")),
                        ("responsive.css", CSS_FILES[1].read_text(encoding="utf-8"))):
        check(f"{label} has no emoji", EMOJI_RE.search(text) is None,
              repr(EMOJI_RE.findall(text)))
    for label, text in (("index.html", html), ("app.js", app_js)):
        check(f"{label} has no external URLs", "http://" not in text and "https://" not in text)
        found = [t for t in VOICE_TOKENS if t in text.lower()]
        check(f"{label} has no voice leftovers", not found, f"found={found}")


def test_app_js(app_js: str, html: str, server_py: str) -> None:
    check("app.js references pi.reasoning.effort", "pi.reasoning.effort" in app_js)
    check("app.js references /api/command", "/api/command" in app_js)
    check("app.js POSTs /api/thinking",
          re.search(r'postJson\(\s*["\']/api/thinking["\']', app_js) is not None)
    check("app.js has no #model/#think refs", LEGACY_SELECTOR_RE.search(app_js) is None)
    check("app.js has no leftover 'activity-dots'", "activity-dots" not in app_js.lower())
    check("app.js has mic button logic", "micBtn" in app_js and "encodeWav16k" in app_js)
    check("app.js POSTs to /api/stt", '"/api/stt"' in app_js)
    check("app.js checks /api/stt/status", "/api/stt/status" in app_js)
    check("server.py has /api/stt route", '"/api/stt"' in server_py)
    check("server.py has /api/stt/status route", "/api/stt/status" in server_py)
    check("style.css styles .mic-btn.recording", ".mic-btn.recording" in open(
        r"D://hexapod-pi//ui//style.css", encoding="utf-8").read())

    slash = re.search(r"async function runSlash\s*\([^)]*\)\s*\{(.*?)\n  \}", app_js, re.S)
    slash_body = slash.group(1) if slash else ""
    check("runSlash function found", bool(slash))
    check("runSlash has no /api/send", "/api/send" not in slash_body)
    check("runSlash POSTs /api/command", "/api/command" in slash_body)

    icon_vars = ("sendBtn", "sidebarToggle", "sidebarOpen", "slashBtnEl",
                 "slashBtn", "newChatBtn", "modelBtn", "effortBtn", "micBtn")
    assignments = re.findall(
        r"\b(" + "|".join(icon_vars) + r")\.textContent\s*=", app_js
    )
    check("app.js sets no textContent on icon buttons", not assignments,
          f"assignments={assignments}")

    html_ids = set(re.findall(r'\bid\s*=\s*"([^"]+)"', html))
    referenced = set(re.findall(r'getElementById\(\s*["\']([^"\']+)["\']\s*\)', app_js))
    check("app.js getElementById targets exist in index.html",
          referenced <= html_ids, f"missing: {sorted(referenced - html_ids)}")
    check("app.js getElementById has at least one target", len(referenced) > 0)

    urls = sorted(set(re.findall(r'["\'](/api/[A-Za-z0-9_./-]+)["\']', app_js)))
    get_section = server_py.split("def do_GET(self)", 1)[-1].split("def _serve_index", 1)[0]
    post_section = server_py.split("def do_POST(self)", 1)[-1].split("class ChatServer", 1)[0]
    routes_text = get_section + post_section
    for url in urls:
        check(f"server.py has route for {url}",
              re.search(r'path\s*==\s*["\']' + re.escape(url) + r'["\']', routes_text) is not None)
    check("app.js references /api/ URLs", len(urls) > 0)
    check("server.py has route for /api/command",
          re.search(r'path\s*==\s*["\']/api/command["\']', post_section) is not None)


def test_syntax() -> None:
    for js in (APP_JS, MARKDOWN_JS):
        proc = subprocess.run(["node", "--check", str(js)],
                              capture_output=True, text=True)
        check(f"node --check {js.name}", proc.returncode == 0, proc.stderr.strip()[:300])

    env = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="pycompile_") as cache_dir:
        env["PYTHONPYCACHEPREFIX"] = cache_dir
        proc = subprocess.run([sys.executable, "-m", "py_compile", str(SERVER_PY)],
                              capture_output=True, text=True, env=env)
    check("python -m py_compile server.py", proc.returncode == 0, proc.stderr.strip()[:300])


def main() -> int:
    html = INDEX.read_text(encoding="utf-8")
    app_js = APP_JS.read_text(encoding="utf-8")
    server_py = SERVER_PY.read_text(encoding="utf-8")

    test_html_ids(html)
    test_html_composer_and_sidebar(html)
    test_html_icons(html)
    test_pi_logo(html)
    test_css(html, app_js)
    test_app_js(app_js, html, server_py)
    test_syntax()

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nRESULT: {passed} passed, {failed} failed (total {len(results)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
