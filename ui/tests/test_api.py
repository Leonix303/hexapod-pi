#!/usr/bin/env python3
"""Integration test for the local pi chat HTTP API (Python 3 stdlib only)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent.parent
BASE = "http://127.0.0.1:8765"

results: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    results.append((name, bool(condition), detail))
    status = "PASS" if condition else "FAIL"
    print(f"{status}: {name}" + (f" -- {detail}" if detail and not condition else ""), flush=True)


def request(path: str, method: str = "GET", payload=None, timeout: float = 15.0):
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    elif method == "POST":
        data = b""
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def health_ok() -> bool:
    try:
        status, body = request("/api/health", timeout=1.5)
        return status == 200 and json.loads(body).get("ok") is True
    except (OSError, ValueError, urllib.error.URLError):
        return False


def kill_pi_children() -> None:
    """Kill leftover pi/node processes spawned by the server."""
    ps = r"""
$procs = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object {
  $_.CommandLine -match 'pi-coding-agent|pi-launcher'
}
foreach ($p in $procs) {
  Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}
"""
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=25,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def cleanup(proc: subprocess.Popen | None) -> None:
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if proc.poll() is None:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
            try:
                proc.wait(timeout=4)
            except (OSError, subprocess.TimeoutExpired):
                pass
    kill_pi_children()
    time.sleep(0.4)


def main() -> int:
    proc = None
    try:
        proc = subprocess.Popen(
            [sys.executable, "ui/server.py"],
            cwd=str(PROJECT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        deadline = time.monotonic() + 20.0
        ready = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            if health_ok():
                ready = True
                break
            time.sleep(0.25)
        check("server /api/health ready within 20 s", ready,
              f"exit={proc.poll() if proc else 'n/a'}")

        if ready:
            # All checks below send no Authorization token.
            status, body = request("/")
            check("GET / -> 200 and contains composerHint",
                  status == 200 and b"composerHint" in body, f"status={status}")

            for path in (
                "/api/health", "/api/state", "/api/sessions",
                "/api/models", "/api/commands",
                "/style.css", "/responsive.css", "/app.js", "/markdown.js",
            ):
                status, _ = request(path)
                check(f"GET {path} -> 200 without token", status == 200, f"status={status}")

            try:
                with urllib.request.urlopen(BASE + "/api/events", timeout=10) as sse:
                    first_status = sse.status
                    first_event = None
                    for _ in range(20):
                        line = sse.readline().decode("utf-8", "replace")
                        if not line:
                            break
                        line = line.strip()
                        if line.startswith("data: "):
                            first_event = json.loads(line[6:])
                            break
                check("GET /api/events -> 200 and first SSE event is ready",
                      first_status == 200 and isinstance(first_event, dict)
                      and first_event.get("type") == "ready",
                      f"status={first_status}, event={first_event!r}")
            except (OSError, ValueError) as exc:
                check("GET /api/events -> 200 and first SSE event is ready", False, repr(exc))

            status, body = request("/api/state")
            previous = None
            if status == 200:
                try:
                    previous = json.loads(body).get("state", {}).get("thinkingLevel")
                except ValueError:
                    pass

            status, body = request("/api/thinking", "POST", {"level": "low"})
            check("POST /api/thinking {\"level\":\"low\"} -> 200",
                  status == 200, f"status={status}, body={body[:200]!r}")

            status, body = request("/api/state")
            current = None
            if status == 200:
                try:
                    current = json.loads(body).get("state", {}).get("thinkingLevel")
                except ValueError:
                    pass
            check("GET /api/state shows thinkingLevel == 'low'", current == "low",
                  f"thinkingLevel={current!r}")

            if previous and previous != "low":
                status, _ = request("/api/thinking", "POST", {"level": previous})
                check(f"restore previous thinkingLevel '{previous}'", status == 200,
                      f"status={status}")

            status, _ = request("/api/send", "POST", {"text": ""})
            check("POST /api/send {\"text\":\"\"} -> 400", status == 400, f"status={status}")

            status, _ = request("/api/nope")
            check("GET /api/nope -> 404", status == 404, f"status={status}")

    finally:
        cleanup(proc)
        check("no /api/health reachable after cleanup", not health_ok())

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nRESULT: {passed} passed, {failed} failed (total {len(results)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
