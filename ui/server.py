#!/usr/bin/env python3
"""Local chat backend for the hexapod pi agent (standard library only).

Serves ui/index.html, a small JSON API and an SSE event stream on
127.0.0.1:8765 and owns one long-lived `pi --mode rpc` child process.
"""
from __future__ import annotations

import atexit
import collections
import json
import os
import queue
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_DIR = Path(__file__).resolve().parent.parent
INDEX_HTML = PROJECT_DIR / "ui" / "index.html"
STATIC_FILES = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/responsive.css": ("responsive.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/markdown.js": ("markdown.js", "application/javascript; charset=utf-8"),
}
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stt  # noqa: E402  (local speech-to-text via whisper.cpp)

SKILL_DIR = PROJECT_DIR / "skill"
EXTENSION_FILE = PROJECT_DIR / "extension" / "hexapod.ts"
HEXAPOD_SCRIPT = PROJECT_DIR / "skill" / "scripts" / "hexapod.py"

HOST = "0.0.0.0"
PORT = 8765
HTTPS_PORT = int(os.environ.get("HEXAPOD_HTTPS_PORT") or 8443)
CERT_DIR = PROJECT_DIR / "ui" / "certs"
PI_FALLBACK = r"D:\pi\agent\bin\pi.cmd"
AGENT_DIR_FALLBACK = r"D:\pi\agent"
AGENT_DIR = Path(os.environ.get("PI_CODING_AGENT_DIR") or AGENT_DIR_FALLBACK)
SESSIONS_DIR = AGENT_DIR / "sessions"
SYSTEM_PROMPT = "Antworte dem Nutzer immer auf Deutsch."
BOOTSTRAP_PROMPT = "/skill:hexapod"

# Curated slash commands offered by the chat menu. Builtins are handled in the
# browser; "rpc" and "skill" commands are executed here via POST /api/command.
CHAT_COMMANDS = [
    {"name": "new", "desc": "Neue Session oeffnen", "kind": "builtin", "takesArg": False},
    {"name": "sessions", "desc": "Sessions anzeigen", "kind": "builtin", "takesArg": False},
    {"name": "model", "desc": "Modell waehlen", "kind": "builtin", "takesArg": False},
    {"name": "think", "desc": "Denkstufe waehlen", "kind": "builtin", "takesArg": False},
    {"name": "stop", "desc": "Antwort stoppen", "kind": "builtin", "takesArg": False},
    {"name": "help", "desc": "Hilfe anzeigen", "kind": "builtin", "takesArg": False},
    {"name": "compact", "desc": "Kontext komprimieren", "kind": "rpc", "takesArg": False},
    {"name": "stats", "desc": "Session-Statistik", "kind": "rpc", "takesArg": False},
    {"name": "clear", "desc": "Session zuruecksetzen", "kind": "rpc", "takesArg": False},
    {"name": "export_html", "desc": "Session als HTML exportieren", "kind": "rpc", "takesArg": False},
    {"name": "bash", "desc": "Shell-Befehl ausfuehren", "kind": "rpc", "takesArg": True},
    {"name": "skill:hexapod", "desc": "Hexapod-Skill laden", "kind": "skill", "takesArg": True},
]

PING_INTERVAL = 15.0
MAX_BODY = 1 << 20
MAX_AUDIO_BODY = 20 << 20  # 20 MB WAV fuer /api/stt
MAX_TOOL_RESULT = 8000
RESTART_ATTEMPTS = 5
RESTART_DELAY = 2.0

DIALOG_METHODS = {"select", "confirm", "input", "editor"}

# Freenove's server accepts only ONE connection per run (after the client
# disconnects its accept thread is gone). So the chat keeps one persistent
# connection and hexapod.py talks to this local bridge instead.
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 5052
ROBOT_HOST_FILE = SKILL_DIR / "host.txt"


def robot_target() -> tuple[str, int]:
    """Robot IP/port: env vars, else skill/host.txt, else 127.0.0.1:5002."""
    host = os.environ.get("HEXAPOD_HOST") or ""
    try:
        port = int(os.environ.get("HEXAPOD_PORT") or 5002)
    except ValueError:
        port = 5002
    if not host:
        try:
            for line in ROBOT_HOST_FILE.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    host = line
                    break
        except OSError:
            pass
    return host or "127.0.0.1", port


class RobotLink(threading.Thread):
    """Keeps ONE TCP connection to the Freenove server and shares it with
    short-lived local clients (each hexapod.py call opens a new one)."""

    def __init__(self, host: str, port: int, listen_port: int = BRIDGE_PORT) -> None:
        super().__init__(daemon=True, name="robot-link")
        self.robot_host = host
        self.robot_port = port
        self.listen_port = listen_port
        self.ready = threading.Event()
        self._robot: socket.socket | None = None
        self._robot_lock = threading.Lock()
        self._client: socket.socket | None = None
        self._client_lock = threading.Lock()
        self._client_gate = threading.Lock()
        self._server: socket.socket | None = None

    def _ensure_robot(self) -> socket.socket:
        with self._robot_lock:
            if self._robot is not None:
                return self._robot
            sock = socket.create_connection((self.robot_host, self.robot_port), timeout=3.0)
            sock.settimeout(None)
            self._robot = sock
            threading.Thread(target=self._pump_robot, args=(sock,), daemon=True).start()
            log(f"robot connected {self.robot_host}:{self.robot_port}")
            return sock

    def _drop_robot(self, sock: socket.socket) -> None:
        with self._robot_lock:
            if self._robot is sock:
                self._robot = None
        try:
            sock.close()
        except OSError:
            pass
        log("robot connection closed")

    def _pump_robot(self, sock: socket.socket) -> None:
        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                with self._client_lock:
                    client = self._client
                if client is not None:
                    try:
                        client.sendall(data)
                    except OSError:
                        pass
        except OSError:
            pass
        self._drop_robot(sock)

    def run(self) -> None:
        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind((BRIDGE_HOST, self.listen_port))
            server.listen(8)
        except OSError as exc:
            log(f"robot bridge port {self.listen_port} not available: {exc}")
            server.close()
            return
        self._server = server
        self.ready.set()
        log(f"robot bridge {BRIDGE_HOST}:{self.listen_port} -> {self.robot_host}:{self.robot_port}")
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                break
            threading.Thread(target=self._serve_client, args=(client,), daemon=True).start()

    def _serve_client(self, client: socket.socket) -> None:
        with self._client_gate:
            self._serve_client_locked(client)

    def _serve_client_locked(self, client: socket.socket) -> None:
        try:
            try:
                robot = self._ensure_robot()
            except OSError as exc:
                client.sendall(("ERR Keine Verbindung zu %s:%d (%s)\n"
                                % (self.robot_host, self.robot_port, exc)).encode("utf-8"))
                return
            with self._client_lock:
                self._client = client
            client.sendall(b"OK\n")
            while True:
                data = client.recv(4096)
                if not data:
                    break
                try:
                    robot.sendall(data)
                except OSError:
                    self._drop_robot(robot)
                    break
        except OSError:
            pass
        finally:
            with self._client_lock:
                if self._client is client:
                    self._client = None
            try:
                client.close()
            except OSError:
                pass


def log(msg: str) -> None:
    try:
        sys.stderr.write(f"[server] {msg}\n")
        sys.stderr.flush()
    except Exception:
        pass


def _content_text(content) -> str:
    """Join all text blocks of a pi content value into one string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return ""


def _ui_message(msg) -> dict | None:
    """Turn one pi AgentMessage into a small UI message (or None to skip it)."""
    if not isinstance(msg, dict):
        return None
    role = msg.get("role")
    if role == "user":
        text = _content_text(msg.get("content")).strip()
        return {"role": "user", "text": text} if text else None
    if role == "assistant":
        text = _content_text(msg.get("content")).strip()
        return {"role": "assistant", "text": text} if text else None
    if role == "toolResult":
        text = _content_text(msg.get("content")).strip()
        if len(text) > MAX_TOOL_RESULT:
            text = text[:MAX_TOOL_RESULT] + "..."
        return {
            "role": "tool",
            "name": str(msg.get("toolName") or "tool"),
            "ok": not bool(msg.get("isError")),
            "result": text,
        }
    return None


def _user_text(msg) -> str:
    """User message text; for expanded /skill: prompts only the request part."""
    text = _content_text(msg.get("content")).strip()
    if text.startswith("<skill name="):
        end = text.find("</skill>")
        text = text[end + len("</skill>"):].strip() if end >= 0 else ""
    return text


def lan_ip() -> str:
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.settimeout(0.5)
        probe.connect(("8.8.8.8", 80))
        ip = probe.getsockname()[0]
        probe.close()
        return "" if ip.startswith("127.") else ip
    except OSError:
        return ""


def _same_path(a, b) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


class Subscriber:
    __slots__ = ("queue", "alive")

    def __init__(self) -> None:
        self.queue: "queue.Queue" = queue.Queue(maxsize=10000)
        self.alive = True


class PiProcess:
    """Owns the pi RPC child process and maps its records to UI events."""

    def __init__(self, use_bridge: bool = False) -> None:
        self.use_bridge = use_bridge
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict]] = {}
        self._subs_lock = threading.Lock()
        self._subscribers: set[Subscriber] = set()
        self._counter = 0
        self._generation = 0
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=12)
        self.proc: subprocess.Popen | None = None
        self.busy = False
        self.stopping = False
        self._ready = threading.Event()  # set once pi is ready for prompts
        self._skill_sent = False         # skill is loaded together with the first user message

    # ------------------------------------------------------------ state
    def is_running(self) -> bool:
        with self._lock:
            return self.proc is not None and self.proc.poll() is None

    def is_busy(self) -> bool:
        with self._lock:
            return self.busy

    # ------------------------------------------------------------ subscribers
    def subscribe(self) -> Subscriber:
        sub = Subscriber()
        with self._subs_lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        sub.alive = False
        with self._subs_lock:
            self._subscribers.discard(sub)

    @staticmethod
    def _push(sub: Subscriber, event) -> None:
        try:
            sub.queue.put_nowait(event)
            return
        except queue.Full:
            pass
        # Slow client: drop the oldest event to make room, keep the newest.
        try:
            sub.queue.get_nowait()
        except queue.Empty:
            pass
        try:
            sub.queue.put_nowait(event)
        except queue.Full:
            pass

    def broadcast(self, event: dict) -> None:
        with self._subs_lock:
            subs = list(self._subscribers)
        for sub in subs:
            if sub.alive:
                self._push(sub, event)

    def _close_subscribers(self) -> None:
        with self._subs_lock:
            subs = list(self._subscribers)
            self._subscribers.clear()
        for sub in subs:
            sub.alive = False
            self._push(sub, None)

    # ------------------------------------------------------------ process lifecycle
    def _build_command(self) -> list[str]:
        pi = shutil.which("pi") or PI_FALLBACK
        args = [
            "--mode", "rpc",
            "--skill", str(SKILL_DIR),
            "-e", str(EXTENSION_FILE),
            "--append-system-prompt", SYSTEM_PROMPT,
        ]
        if os.name == "nt" and pi.lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", pi, *args]
        return [pi, *args]

    def start(self) -> bool:
        with self._lock:
            if self.stopping:
                return False
            cmd = self._build_command()
            env = os.environ.copy()
            env["HEXAPOD_SCRIPT"] = str(HEXAPOD_SCRIPT)
            env.setdefault("PI_CODING_AGENT_DIR", AGENT_DIR_FALLBACK)
            if self.use_bridge:
                env["HEXAPOD_HOST"] = BRIDGE_HOST
                env["HEXAPOD_PORT"] = str(BRIDGE_PORT)
                env["HEXAPOD_BRIDGE"] = "1"
                env["HEXAPOD_VIDEO_HOST"] = robot_target()[0]
            # Sandbox shims (e.g. WorkBuddy safe-delete) break pi's own lock files.
            env.pop("NODE_OPTIONS", None)
            for key in [k for k in env if k.startswith("CODEBUDDY_SAFE_DELETE")]:
                env.pop(key, None)
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(PROJECT_DIR),
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                log(f"pi start failed: {exc}")
                return False
            self.proc = proc
            self.busy = False
            self._skill_sent = False
            self._ready.clear()
            self._generation += 1
            gen = self._generation
            self._stderr_tail.clear()
            threading.Thread(
                target=self._stdout_loop, args=(proc, gen), daemon=True, name="pi-stdout"
            ).start()
            threading.Thread(
                target=self._stderr_loop, args=(proc, gen), daemon=True, name="pi-stderr"
            ).start()
        log(f"pi started (pid {proc.pid})")
        # Nothing is sent here: the agent stays idle until the user writes the
        # first message (the skill is loaded together with that message).
        self._write({"id": f"boot-state-{gen}", "type": "get_state"})
        self._ready.set()
        return True

    def _prompt_request(self, rid: str, text: str, timeout: float, streaming_behavior: str | None = None) -> dict | None:
        ev = threading.Event()
        holder: dict = {}
        with self._pending_lock:
            self._pending[rid] = (ev, holder)
        cmd: dict = {"id": rid, "type": "prompt", "message": text}
        if streaming_behavior:
            cmd["streamingBehavior"] = streaming_behavior
        if not self._write(cmd):
            with self._pending_lock:
                self._pending.pop(rid, None)
            return None
        if not ev.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            log(f"pi prompt ({rid}) timed out")
            return None
        return holder.get("rec")

    def stop(self) -> None:
        with self._lock:
            self.stopping = True
            proc = self.proc
        self._close_subscribers()
        if proc is None:
            return
        # Orderly shutdown: closing stdin lets pi dispose its runtime and exit.
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=4.0)
        except subprocess.TimeoutExpired:
            log("pi did not exit in time, killing process tree")
            if os.name == "nt":
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                    )
                except Exception:
                    pass
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=3.0)
            except Exception:
                pass
        with self._lock:
            self.proc = None
        log("pi stopped")

    def _stdout_loop(self, proc: subprocess.Popen, gen: int) -> None:
        stream = proc.stdout
        try:
            while True:
                raw = stream.readline()  # binary readline splits on LF only
                if not raw:
                    break
                if raw.endswith(b"\n"):
                    raw = raw[:-1]
                if raw.endswith(b"\r"):
                    raw = raw[:-1]
                if not raw.strip():
                    continue
                try:
                    rec = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    log(f"pi stdout: non-JSON line ignored ({raw[:80]!r})")
                    continue
                if not isinstance(rec, dict):
                    continue
                try:
                    self._handle_record(rec)
                except Exception as exc:  # never let one record kill the reader
                    log(f"record handling error: {exc!r}")
        except (OSError, ValueError) as exc:
            log(f"pi stdout reader stopped: {exc!r}")
        code = None
        try:
            code = proc.wait(timeout=5)
        except Exception:
            pass
        self._on_exit(proc, gen, code)

    def _stderr_loop(self, proc: subprocess.Popen, gen: int) -> None:
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._stderr_tail.append(line)
                    log(f"[pi] {line[:300]}")
        except (OSError, ValueError):
            pass

    def _on_exit(self, proc: subprocess.Popen, gen: int, code) -> None:
        with self._lock:
            if self.proc is not proc:
                return
            self.proc = None
            was_busy = self.busy
            self.busy = False
            stopping = self.stopping
        self._fail_pending()
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        if stopping:
            log(f"pi stopped (exit code {code})")
            return
        log(f"pi exited unexpectedly (code {code})")
        if was_busy:
            self.broadcast({"type": "busy", "busy": False})
        self.broadcast({"type": "error", "message": "pi beendet"})
        for attempt in range(1, RESTART_ATTEMPTS + 1):
            if self.stopping:
                return
            time.sleep(RESTART_DELAY)
            if self.stopping:
                return
            if self.start():
                log(f"pi restarted (attempt {attempt})")
                return
        self.broadcast({"type": "error", "message": "pi konnte nicht neu gestartet werden"})

    def _fail_pending(self) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for ev, _holder in items:
            ev.set()

    # ------------------------------------------------------------ stdin
    def _write(self, obj: dict) -> bool:
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        with self._lock:
            proc = self.proc
        if proc is None or proc.stdin is None:
            return False
        with self._write_lock:
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
                return True
            except (OSError, ValueError) as exc:
                log(f"pi stdin write failed: {exc!r}")
                return False

    def request(self, cmd: dict, timeout: float = 15.0) -> dict | None:
        """Send a command with an id and wait for its response record."""
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                return None
            self._counter += 1
            rid = f"c{self._counter}"
        ev = threading.Event()
        holder: dict = {}
        with self._pending_lock:
            self._pending[rid] = (ev, holder)
        if not self._write({"id": rid, **cmd}):
            with self._pending_lock:
                self._pending.pop(rid, None)
            return None
        if not ev.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            log(f"pi command {cmd.get('type')} timed out")
            return None
        return holder.get("rec")

    # ------------------------------------------------------------ record mapping
    def _handle_record(self, rec: dict) -> None:
        rtype = rec.get("type")

        if rtype == "response":
            rid = rec.get("id")
            if isinstance(rid, str) and rid.startswith("boot-state"):
                if rec.get("success"):
                    log("pi get_state ok")
                else:
                    log(f"pi get_state failed: {rec.get('error')}")
            waiter = None
            if isinstance(rid, str):
                with self._pending_lock:
                    waiter = self._pending.pop(rid, None)
            if waiter is not None:
                ev, holder = waiter
                holder["rec"] = rec
                ev.set()
            return

        if rtype == "message_update":
            ev = rec.get("assistantMessageEvent")
            if isinstance(ev, dict) and ev.get("type") == "text_delta":
                delta = ev.get("delta")
                if isinstance(delta, str) and delta:
                    self.broadcast({"type": "assistant_delta", "text": delta})
            return

        if rtype == "message_end":
            msg = rec.get("message")
            if isinstance(msg, dict) and msg.get("role") == "assistant":
                text = _content_text(msg.get("content")).strip()
                if text:
                    self.broadcast({"type": "assistant_message", "text": text})
                if msg.get("stopReason") == "error":
                    self.broadcast(
                        {
                            "type": "error",
                            "message": str(msg.get("errorMessage") or "Fehler beim Modellaufruf"),
                        }
                    )
            return

        if rtype == "agent_start":
            with self._lock:
                self.busy = True
            self.broadcast({"type": "busy", "busy": True})
            return

        if rtype == "agent_settled":
            with self._lock:
                self.busy = False
            self.broadcast({"type": "busy", "busy": False})
            return

        if rtype == "tool_execution_start":
            args = rec.get("args")
            self.broadcast(
                {
                    "type": "tool_start",
                    "name": str(rec.get("toolName") or ""),
                    "args": args if isinstance(args, dict) else {},
                }
            )
            return

        if rtype == "tool_execution_end":
            name = str(rec.get("toolName") or "")
            result = rec.get("result")
            ok = not bool(rec.get("isError"))
            if isinstance(result, dict):
                details = result.get("details")
                if isinstance(details, dict) and details.get("ok") is False:
                    ok = False  # hexapod extension reports CLI failure here
                text = _content_text(result.get("content"))
            elif isinstance(result, str):
                text = result
            elif result is None:
                text = ""
            else:
                text = json.dumps(result, ensure_ascii=False)
            text = text.strip()
            if len(text) > MAX_TOOL_RESULT:
                text = text[:MAX_TOOL_RESULT] + "..."
            self.broadcast({"type": "tool_end", "name": name, "ok": ok, "result": text})
            return

        if rtype == "extension_error":
            self.broadcast(
                {"type": "error", "message": f"Extension-Fehler: {rec.get('error') or 'unbekannt'}"}
            )
            return

        if rtype == "auto_retry_end":
            if not rec.get("success"):
                self.broadcast(
                    {"type": "error", "message": str(rec.get("finalError") or "Wiederholung fehlgeschlagen")}
                )
            return

        if rtype == "compaction_end":
            if rec.get("errorMessage"):
                self.broadcast(
                    {"type": "error", "message": f"Kompaktierung fehlgeschlagen: {rec.get('errorMessage')}"}
                )
            return

        if rtype == "extension_ui_request":
            # Fire-and-forget methods (notify, setStatus, ...) are ignored; dialogs
            # would block pi forever, so cancel them.
            if rec.get("method") in DIALOG_METHODS and rec.get("id"):
                self._write({"type": "extension_ui_response", "id": rec["id"], "cancelled": True})
            return

        # turn_start, turn_end, message_start, agent_end, queue_update, ... are ignored.

    # ------------------------------------------------------------ API operations
    def _mark_skill_sent(self, message: str) -> None:
        if message.startswith("/skill:"):
            self._skill_sent = True

    def send_prompt(self, text: str) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        if not self._ready.wait(timeout=10.0):
            if not self.is_running():
                return 503, {"ok": False, "error": "pi laeuft nicht"}
            return 503, {"ok": False, "error": "pi startet noch"}
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        # The skill is loaded together with the first real user message, so the
        # agent stays idle at server start. "/skill:hexapod <text>" expands to
        # the skill instructions plus <text> as the actual request.
        message = text
        if text.startswith("/skill:"):
            # pi expands "/skill:<name> <text>" natively; never wrap with the bootstrap.
            self._skill_sent = True
        elif not self._skill_sent and not text.startswith("/"):
            message = f"{BOOTSTRAP_PROMPT} {text}"
        cmd: dict = {"type": "prompt", "message": message}
        if self.is_busy():
            cmd["streamingBehavior"] = "followUp"  # pi queues it until the run settles
        rec = self.request(cmd, timeout=10.0)
        if rec is None:
            if not self.is_running():
                return 503, {"ok": False, "error": "pi laeuft nicht"}
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            # Race: the agent may have started streaming between our busy check and
            # pi reading the prompt. Queue as followUp and retry once.
            cmd["streamingBehavior"] = "followUp"
            rec2 = self.request(cmd, timeout=10.0)
            if rec2 is not None and rec2.get("success"):
                self._mark_skill_sent(message)
                return 200, {"ok": True}
            if rec2 is None and not self.is_running():
                return 503, {"ok": False, "error": "pi laeuft nicht"}
            err = str((rec2 or rec).get("error") or "prompt abgelehnt")
            log(f"prompt rejected: {err}")
            return 502, {"ok": False, "error": err}
        self._mark_skill_sent(message)
        return 200, {"ok": True}

    def abort(self) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        rec = self.request({"type": "abort"}, timeout=15.0)
        if rec is None:
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 502, {"ok": False, "error": str(rec.get("error") or "Stopp abgelehnt")}
        with self._lock:
            still_busy = self.busy
            if still_busy:
                self.busy = False
        if still_busy:
            self.broadcast({"type": "busy", "busy": False})
        return 200, {"ok": True}

    # ------------------------------------------------------------ sessions / model / state
    def _parse_history(self, messages) -> list[dict]:
        """UI messages of a session; everything before the first real user message
        (the /skill:hexapod bootstrap turn) is dropped."""
        out: list[dict] = []
        started = False
        for msg in messages or []:
            if not isinstance(msg, dict):
                continue
            if msg.get("role") == "user":
                text = _user_text(msg)
                if not text:
                    continue
                started = True
                out.append({"role": "user", "text": text})
                continue
            if not started:
                continue
            ui = _ui_message(msg)
            if ui is not None:
                out.append(ui)
        return out

    def history(self):
        if not self.is_running():
            return None
        rec = self.request({"type": "get_messages"}, timeout=15.0)
        if rec is None or not rec.get("success"):
            return None
        data = rec.get("data") or {}
        return self._parse_history(data.get("messages"))

    def state_summary(self) -> dict:
        summary = {"model": None, "thinkingLevel": None, "sessionName": "", "sessionId": "", "sessionFile": ""}
        if not self.is_running():
            return summary
        rec = self.request({"type": "get_state"}, timeout=15.0)
        data = (rec or {}).get("data") if rec and rec.get("success") else None
        if not isinstance(data, dict):
            return summary
        model = data.get("model")
        if isinstance(model, dict):
            summary["model"] = {
                "provider": model.get("provider") or "",
                "id": model.get("id") or "",
                "name": model.get("name") or model.get("id") or "",
            }
        summary["thinkingLevel"] = data.get("thinkingLevel")
        summary["sessionName"] = data.get("sessionName") or ""
        summary["sessionId"] = data.get("sessionId") or ""
        summary["sessionFile"] = data.get("sessionFile") or ""
        return summary

    def _broadcast_state(self) -> None:
        event = {"type": "state"}
        event.update(self.state_summary())
        self.broadcast(event)

    def _broadcast_history(self) -> None:
        messages = self.history()
        if messages is not None:
            self.broadcast({"type": "history", "messages": messages})

    def list_sessions(self) -> list[dict]:
        items: list[dict] = []
        if not SESSIONS_DIR.exists():
            return items
        for path in SESSIONS_DIR.rglob("*.jsonl"):
            try:
                stat = path.stat()
                with path.open(encoding="utf-8", errors="replace") as f:
                    header = json.loads(f.readline())
                    if not isinstance(header, dict) or header.get("type") != "session":
                        continue
                    if not _same_path(header.get("cwd") or "", PROJECT_DIR):
                        continue
                    title = ""
                    count = 0
                    for line in f:
                        try:
                            rec = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(rec, dict) or rec.get("type") != "message":
                            continue
                        msg = rec.get("message")
                        if not isinstance(msg, dict):
                            continue
                        if msg.get("role") == "user":
                            text = _user_text(msg)
                        else:
                            text = _content_text(msg.get("content")).strip()
                        if msg.get("role") == "user" and text:
                            count += 1
                            if not title:
                                title = text.replace("\n", " ")[:80]
                        elif msg.get("role") == "assistant" and text:
                            count += 1
            except (OSError, ValueError, AttributeError, TypeError):
                continue
            items.append({
                "id": header.get("id") or path.stem,
                "path": str(path),
                "title": title or "(neue Session)",
                "updated": stat.st_mtime,
                "messages": count,
            })
        items.sort(key=lambda item: item["updated"], reverse=True)
        return items

    def switch_session(self, path: str) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        try:
            target = Path(path).resolve()
        except (OSError, ValueError):
            return 400, {"ok": False, "error": "ungueltiger Pfad"}
        sessions_root = SESSIONS_DIR.resolve()
        if target.suffix.lower() != ".jsonl" or not target.is_file() or sessions_root not in target.parents:
            return 400, {"ok": False, "error": "Session nicht gefunden"}
        rec = self.request({"type": "switch_session", "sessionPath": str(target)}, timeout=20.0)
        if rec is None:
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 400, {"ok": False, "error": str(rec.get("error") or "Wechsel abgelehnt")}
        data = rec.get("data") or {}
        if data.get("cancelled"):
            return 409, {"ok": False, "error": "Wechsel abgebrochen"}
        self._skill_sent = any(m.get("role") == "user" for m in self.history())
        self._broadcast_history()
        self._broadcast_state()
        return 200, {"ok": True}

    def new_session(self) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        rec = self.request({"type": "new_session"}, timeout=20.0)
        if rec is None:
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 400, {"ok": False, "error": str(rec.get("error") or "neue Session abgelehnt")}
        data = rec.get("data") or {}
        if data.get("cancelled"):
            return 409, {"ok": False, "error": "abgebrochen"}
        self._skill_sent = False
        self._broadcast_history()
        self._broadcast_state()
        return 200, {"ok": True}

    def models(self) -> list[dict]:
        if not self.is_running():
            return []
        rec = self.request({"type": "get_available_models"}, timeout=15.0)
        data = (rec or {}).get("data") if rec and rec.get("success") else None
        models = data.get("models") if isinstance(data, dict) else None
        out = []
        for model in models or []:
            if isinstance(model, dict):
                out.append({
                    "provider": model.get("provider") or "",
                    "id": model.get("id") or "",
                    "name": model.get("name") or model.get("id") or "",
                    "reasoning": bool(model.get("reasoning")),
                })
        return out

    def set_model(self, provider: str, model_id: str) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        rec = self.request({"type": "set_model", "provider": provider, "modelId": model_id}, timeout=15.0)
        if rec is None:
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 400, {"ok": False, "error": str(rec.get("error") or "Modellwechsel abgelehnt")}
        self._broadcast_state()
        return 200, {"ok": True}

    def thinking_levels(self) -> list[str]:
        if not self.is_running():
            return []
        rec = self.request({"type": "get_available_thinking_levels"}, timeout=15.0)
        data = (rec or {}).get("data") if rec and rec.get("success") else None
        levels = data.get("levels") if isinstance(data, dict) else None
        return [str(level) for level in (levels or [])]

    def set_thinking_level(self, level: str) -> tuple[int, dict]:
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        allowed = self.thinking_levels()
        if allowed and level not in allowed:
            return 400, {"ok": False, "error": "Level nicht erlaubt (moeglich: %s)" % ", ".join(allowed)}
        rec = self.request({"type": "set_thinking_level", "level": level}, timeout=15.0)
        if rec is None:
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 400, {"ok": False, "error": str(rec.get("error") or "Level abgelehnt")}
        self._broadcast_state()
        return 200, {"ok": True}

    def commands(self) -> list[dict]:
        if not self.is_running():
            return []
        rec = self.request({"type": "get_commands"}, timeout=15.0)
        data = (rec or {}).get("data") if rec and rec.get("success") else None
        commands = data.get("commands") if isinstance(data, dict) else None
        out = []
        for command in commands or []:
            if isinstance(command, dict) and command.get("name"):
                out.append({
                    "name": str(command.get("name")),
                    "description": str(command.get("description") or ""),
                    "source": str(command.get("source") or ""),
                })
        return out

    @staticmethod
    def _format_stats(data: dict) -> str:
        parts: list[str] = []
        tokens = data.get("tokens")
        if isinstance(tokens, dict):
            total = tokens.get("total")
            if total is None:
                nums = [v for v in tokens.values() if isinstance(v, (int, float))]
                total = sum(nums) if nums else None
            if total is not None:
                parts.append(f"Tokens: {total}")
        elif isinstance(tokens, (int, float)):
            parts.append(f"Tokens: {tokens}")
        cost = data.get("cost")
        if isinstance(cost, (int, float)):
            parts.append(("Kosten: $%.4f" % cost).rstrip("0").rstrip("."))
        usage = data.get("contextUsage")
        if isinstance(usage, dict) and usage.get("percent") is not None:
            parts.append(f"Kontext: {usage['percent']}%")
        if parts:
            return " | ".join(parts)
        return json.dumps(data, ensure_ascii=False)[:300]

    def run_command(self, name: str, arg: str = "") -> tuple[int, dict]:
        """Execute a chat slash command that cannot go through /api/send."""
        if not self.is_running():
            return 503, {"ok": False, "error": "pi laeuft nicht"}
        name = str(name or "").strip().lstrip("/")
        arg = str(arg or "").strip()
        if name.startswith("skill:"):
            message = ("/" + name + (" " + arg if arg else "")).strip()
            status, obj = self.send_prompt(message)
            if status != 200:
                return status, obj
            return 200, {"ok": True, "message": "Skill geladen."}
        if name == "bash" and not arg:
            return 400, {"ok": False, "error": "Befehl fehlt"}
        if name == "compact":
            cmd: dict = {"type": "compact"}
            if arg:
                cmd["customInstructions"] = arg
        elif name == "stats":
            cmd = {"type": "get_session_stats"}
        elif name == "clear":
            cmd = {"type": "new_session"}
        elif name == "export_html":
            cmd = {"type": "export_html"}
            if arg:
                cmd["outputPath"] = arg
        elif name == "bash":
            cmd = {"type": "bash", "command": arg}
        else:
            return 400, {"ok": False, "error": "Unbekannter Befehl: /" + name}
        timeout = 90.0 if name in ("compact", "bash") else 30.0
        rec = self.request(cmd, timeout=timeout)
        if rec is None:
            if not self.is_running():
                return 503, {"ok": False, "error": "pi laeuft nicht"}
            return 503, {"ok": False, "error": "keine Antwort von pi"}
        if not rec.get("success"):
            return 502, {"ok": False, "error": str(rec.get("error") or "Befehl abgelehnt")}
        data = rec.get("data")
        if not isinstance(data, dict):
            data = {}
        if name == "compact":
            self._broadcast_history()
            self._broadcast_state()
            return 200, {"ok": True, "message": "Kontext komprimiert."}
        if name == "stats":
            return 200, {"ok": True, "message": self._format_stats(data)}
        if name == "clear":
            with self._lock:
                self._skill_sent = False
            self._broadcast_history()
            self._broadcast_state()
            return 200, {"ok": True, "message": "Neue Session gestartet."}
        if name == "export_html":
            path = data.get("path") or data.get("outputPath") or arg
            return 200, {
                "ok": True,
                "message": "HTML exportiert: " + str(path) if path else "HTML exportiert.",
            }
        output = data.get("output")
        output = str(output).strip() if output is not None else ""
        if not output and len(data) > 1:
            output = json.dumps(data, ensure_ascii=False).strip()
        exit_code = data.get("exitCode")
        if exit_code not in (None, 0):
            output = (f"Exit {exit_code}\n{output}").strip()
        if len(output) > 1200:
            output = output[-1200:]
        return 200, {"ok": True, "message": output or "(keine Ausgabe)"}


class ChatHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "HexapodChat/1.0"
    pi: PiProcess  # assigned in main()

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # ------------------------------------------------------------ helpers
    def _send_bytes(self, status: int, ctype: str, body: bytes, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except OSError:
            pass

    def _send_json(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def _drain_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if 0 < length <= MAX_BODY:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._send_json(400, {"ok": False, "error": "ungueltiger Body"})
            return None
        try:
            raw = self.rfile.read(length)
        except OSError:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"ok": False, "error": "JSON erwartet"})
            return None

    # ------------------------------------------------------------ GET
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            self._serve_index()
        elif path == "/api/health":
            pi_state = "running" if self.pi.is_running() else "stopped"
            self._send_json(200, {"ok": True, "pi": pi_state})
        elif path == "/api/stt/status":
            ok, info = stt.ready()
            self._send_json(200, {"ok": True, "ready": ok, "info": info})
        elif path == "/api/events":
            self._serve_events()
        elif path in STATIC_FILES:
            self._serve_static(path)
        elif path == "/api/sessions":
            current = self.pi.state_summary().get("sessionFile") or ""
            sessions = self.pi.list_sessions()
            for item in sessions:
                item["current"] = bool(current) and _same_path(item["path"], current)
            self._send_json(200, {"ok": True, "sessions": sessions})
        elif path == "/api/models":
            self._send_json(200, {"ok": True, "models": self.pi.models()})
        elif path == "/api/state":
            self._send_json(200, {
                "ok": True,
                "state": self.pi.state_summary(),
                "thinkingLevels": self.pi.thinking_levels(),
            })
        elif path == "/api/commands":
            self._send_json(200, {
                "ok": True,
                "commands": self.pi.commands(),
                "chatCommands": CHAT_COMMANDS,
            })
        else:
            self._send_json(404, {"ok": False, "error": "not found"})

    def _handle_stt(self) -> None:
        """Roh-WAV (16 kHz mono PCM) entgegennehmen und lokal mit whisper.cpp transkribieren."""
        ok, info = stt.ready()
        if not ok:
            self._drain_body()
            self._send_json(503, {"ok": False, "error": "STT nicht bereit: " + info})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "Audio fehlt"})
            return
        if length > MAX_AUDIO_BODY:
            self._drain_body()
            self._send_json(413, {"ok": False, "error": "Audio zu gross (max 20 MB)"})
            return
        try:
            data = self.rfile.read(length)
        except OSError:
            return
        if not data:
            self._send_json(400, {"ok": False, "error": "Audio fehlt"})
            return
        fd, tmp_path = tempfile.mkstemp(prefix="hexapod_stt_", suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            text = stt.transcribe(tmp_path)
        except Exception as exc:  # noqa: BLE001 - Fehler als JSON zurueckgeben
            self._send_json(500, {"ok": False, "error": str(exc)[:400]})
            return
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        self._send_json(200, {"ok": True, "text": text})

    def _serve_index(self) -> None:
        try:
            data = INDEX_HTML.read_bytes()
        except OSError:
            self._send_bytes(404, "text/plain; charset=utf-8", b"ui/index.html not found\n")
            return
        self._send_bytes(200, "text/html; charset=utf-8", data)

    def _serve_static(self, path: str) -> None:
        name, ctype = STATIC_FILES[path]
        try:
            data = (PROJECT_DIR / "ui" / name).read_bytes()
        except OSError:
            self._send_bytes(404, "text/plain; charset=utf-8", b"not found\n")
            return
        self._send_bytes(200, ctype, data)

    def _serve_events(self) -> None:
        pi = self.pi
        sub = pi.subscribe()
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self._sse_write({"type": "ready"})
            self._sse_write({"type": "busy", "busy": pi.is_busy()})
            messages = pi.history()
            if messages is not None:
                self._sse_write({"type": "history", "messages": messages})
            state = {"type": "state"}
            state.update(pi.state_summary())
            self._sse_write(state)
            while sub.alive:
                try:
                    event = sub.queue.get(timeout=PING_INTERVAL)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if event is None:
                    break
                self._sse_write(event)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError, ValueError):
            pass
        finally:
            pi.unsubscribe(sub)

    def _sse_write(self, event: dict) -> None:
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
        self.wfile.write(b"data: " + payload.encode("utf-8") + b"\n\n")
        self.wfile.flush()

    # ------------------------------------------------------------ POST
    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/send":
            payload = self._read_json()
            if payload is None:
                return
            text = payload.get("text") if isinstance(payload, dict) else None
            if not isinstance(text, str) or not text.strip():
                self._send_json(400, {"ok": False, "error": "text fehlt"})
                return
            status, obj = self.pi.send_prompt(text.strip())
            self._send_json(status, obj)
        elif path == "/api/command":
            payload = self._read_json()
            if payload is None:
                return
            name = payload.get("name") if isinstance(payload, dict) else None
            arg = payload.get("arg", "") if isinstance(payload, dict) else ""
            if not isinstance(name, str) or not name.strip():
                self._send_json(400, {"ok": False, "error": "name fehlt"})
                return
            if not isinstance(arg, str):
                self._send_json(400, {"ok": False, "error": "arg muss Text sein"})
                return
            status, obj = self.pi.run_command(name.strip(), arg.strip())
            self._send_json(status, obj)
        elif path == "/api/stt":
            self._handle_stt()
        elif path == "/api/abort":
            self._drain_body()
            status, obj = self.pi.abort()
            self._send_json(status, obj)
        elif path == "/api/session/new":
            self._drain_body()
            status, obj = self.pi.new_session()
            self._send_json(status, obj)
        elif path == "/api/session/switch":
            payload = self._read_json()
            if payload is None:
                return
            session_path = payload.get("path") if isinstance(payload, dict) else None
            if not isinstance(session_path, str) or not session_path:
                self._send_json(400, {"ok": False, "error": "path fehlt"})
                return
            status, obj = self.pi.switch_session(session_path)
            self._send_json(status, obj)
        elif path == "/api/model":
            payload = self._read_json()
            if payload is None:
                return
            provider = payload.get("provider") if isinstance(payload, dict) else None
            model_id = payload.get("modelId") if isinstance(payload, dict) else None
            if not isinstance(provider, str) or not isinstance(model_id, str) or not provider or not model_id:
                self._send_json(400, {"ok": False, "error": "provider und modelId fehlen"})
                return
            status, obj = self.pi.set_model(provider, model_id)
            self._send_json(status, obj)
        elif path == "/api/thinking":
            payload = self._read_json()
            if payload is None:
                return
            level = payload.get("level") if isinstance(payload, dict) else None
            if not isinstance(level, str) or not level:
                self._send_json(400, {"ok": False, "error": "level fehlt"})
                return
            status, obj = self.pi.set_thinking_level(level)
            self._send_json(status, obj)
        else:
            self._drain_body()
            self._send_json(404, {"ok": False, "error": "not found"})

class ChatServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would allow a second server to bind the same port.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, ssl.SSLError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def ensure_cert(lan: str) -> tuple[Path, Path] | None:
    """Erzeugt (einmalig) ein selbstsigniertes Zertifikat fuer HTTPS im LAN.

    Mikrofon-Aufnahmen im Browser brauchen HTTPS (oder localhost); deshalb
    laeuft zusaetzlich ein HTTPS-Listener. Ohne openssl -> None.
    """
    cert = CERT_DIR / "cert.pem"
    key = CERT_DIR / "key.pem"
    if cert.is_file() and key.is_file():
        return cert, key
    openssl = shutil.which("openssl")
    if not openssl:
        return None
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    san = "DNS:localhost,IP:127.0.0.1"
    if lan:
        san += ",IP:" + lan
    cmd = [
        openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(key), "-out", str(cert),
        "-days", "825", "-subj", "/CN=hexapod-pi",
        "-addext", "subjectAltName=" + san,
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"Zertifikat konnte nicht erstellt werden: {exc}")
        return None
    return cert, key


def start_https(handler) -> tuple[ChatServer, threading.Thread] | None:
    lan = lan_ip()
    pair = ensure_cert(lan)
    if pair is None:
        log("HTTPS nicht verfuegbar (openssl fehlt) - Mikrofon im LAN braucht HTTPS")
        return None
    cert, key = pair
    try:
        server = ChatServer((HOST, HTTPS_PORT), handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    except (OSError, ssl.SSLError) as exc:
        log(f"HTTPS-Listener auf {HTTPS_PORT} nicht moeglich: {exc}")
        return None
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True, name="https")
    thread.start()
    log(f"im Netz (HTTPS, Mikro): https://{lan or 'localhost'}:{HTTPS_PORT}/")
    return server, thread


def main() -> int:
    try:
        sys.stderr.reconfigure(errors="replace")
    except Exception:
        pass

    link = RobotLink(*robot_target())
    link.start()
    link.ready.wait(2.0)

    pi = PiProcess(use_bridge=link.ready.is_set())
    ChatHandler.pi = pi
    try:
        server = ChatServer((HOST, PORT), ChatHandler)
    except OSError as exc:
        log(f"cannot bind {HOST}:{PORT}: {exc}")
        return 1
    atexit.register(pi.stop)

    stop_requested = threading.Event()

    def _on_signal(signum, frame):
        if stop_requested.is_set():
            return
        stop_requested.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    log(f"lokal:   http://127.0.0.1:{PORT}/")
    lan = lan_ip()
    if lan:
        log(f"im Netz: http://{lan}:{PORT}/")
    https_pair = None if os.environ.get("HEXAPOD_NO_HTTPS") == "1" else start_https(ChatHandler)
    stt.warmup()
    pi.start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        log("shutting down")
        server.server_close()
        if https_pair is not None:
            try:
                https_pair[0].shutdown()
                https_pair[0].server_close()
            except OSError:
                pass
        pi.stop()
        stt.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
