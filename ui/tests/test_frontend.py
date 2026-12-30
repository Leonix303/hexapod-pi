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
    "model", "think", "status", "statusText", "resizer", "sidebarBackdrop",
    "scroll", "messages", "empty", "slash", "composer", "input", "sendBtn",
    "logo-template", "slashBtn", "composerHint",
]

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


def test_html_composer_and_sidebar(html: str) -> None:
    composer = re.search(r'<form[^>]*\bid="composer"[^>]*>(.*?)</form>', html, re.S)
    body = composer.group(1) if composer else ""
    for marker in ('id="slashBtn"', 'id="composerHint"', 'class="send-arrow"', 'class="stop-square"'):
        check(f"composer contains {marker}", marker in body)

    send = re.search(r'<button[^>]*\bid="sendBtn"[^>]*>(.*?)</button>', html, re.S)
    send_text = re.sub(r"<[^>]+>", "", send.group(1)).strip() if send else ""
    check("#sendBtn has no hardcoded text 'Senden'", send is not None and "Senden" not in send_text,
          f"text={send_text!r}")

    label = re.search(r'<label[^>]*\bfor="think"[^>]*>(.*?)</label>', html, re.S)
    label_text = re.sub(r"<[^>]+>", " ", label.group(1)).strip() if label else ""
    check("sidebar has REASONING label near #think", "REASONING" in label_text.upper(),
          f"label={label_text!r}")


def test_css() -> None:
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

        gradients = 0
        bad_gradients = []
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selector, body = match.group(1), match.group(2)
            if "linear-gradient" in body.lower():
                gradients += 1
                if ".activity-text" not in selector:
                    bad_gradients.append(selector.strip()[-80:])
        check(f"{name} linear-gradient only in .activity-text", not bad_gradients,
              f"offending selectors: {bad_gradients}")
    check("style.css has .activity-text shimmer linear-gradient",
          "linear-gradient" in strip_comments(CSS_FILES[0].read_text(encoding="utf-8")).lower())


def test_app_js(app_js: str, html: str, server_py: str) -> None:
    check("app.js references pi.reasoning.effort", "pi.reasoning.effort" in app_js)
    check("app.js POSTs /api/thinking",
          re.search(r'postJson\(\s*["\']/api/thinking["\']', app_js) is not None)
    for token in ("micBtn", "activity-dots", "getUserMedia"):
        check(f"app.js has no leftover {token!r}", token.lower() not in app_js.lower())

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
    test_css()
    test_app_js(app_js, html, server_py)
    test_syntax()

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nRESULT: {passed} passed, {failed} failed (total {len(results)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
