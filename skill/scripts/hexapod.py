#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hexapod.py - steuert den Freenove Big Hexapod (Raspberry Pi) per TCP.

Der Freenove-Server (Code/Server/main.py) muss auf dem Pi laufen und auf
Port 5002 lauschen. Dieses Skript braucht nur die Python-Standardbibliothek.

IP des Roboters, in dieser Reihenfolge:
  1. --host <ip>
  2. Umgebungsvariable HEXAPOD_HOST
  3. Datei host.txt im Skill-Ordner (eine Zeile, nur die IP)
  4. Standard: 127.0.0.1
"""

import argparse
import json
import os
import socket
import sys
import time
from types import SimpleNamespace

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(SKILL_DIR, "state.json")
PHOTO_DIR = os.path.join(os.path.dirname(SKILL_DIR), "photos")

STOP_CMD = "CMD_MOVE#1#0#0#5#0"   # x=0, y=0 -> Roboter bleibt stehen
MAX_SECONDS = 10.0
VIDEO_PORT = 8002
SPEED_MIN, SPEED_MAX, SPEED_DEFAULT = 2, 10, 5

# Wie im offiziellen Freenove-Client: vorwaerts = +y, rechts = +x
WALK_VECTORS = {
    "forward": (0, 25),
    "back": (0, -25),
    "left": (-25, 0),
    "right": (25, 0),
}
TURN_ANGLE = 45


class HexapodError(RuntimeError):
    pass


def clamp(value, low, high):
    return max(low, min(high, value))


def read_host_file():
    path = os.path.join(SKILL_DIR, "host.txt")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    return line
    except OSError:
        pass
    return None


def default_host():
    return os.environ.get("HEXAPOD_HOST") or read_host_file() or "127.0.0.1"


def default_port():
    return int(os.environ.get("HEXAPOD_PORT", "5002"))


def load_speed():
    """Tempo, das sich der Agent mit speed up/down merkt."""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return clamp(int(json.load(f).get("speed", SPEED_DEFAULT)), SPEED_MIN, SPEED_MAX)
    except (OSError, ValueError, TypeError, AttributeError):
        return SPEED_DEFAULT


def save_speed(speed):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"speed": speed}, f)
    except OSError:
        pass


class Hexapod:
    """Duenner TCP-Client fuer das Kommando-Protokoll des Freenove-Servers."""

    def __init__(self, host, port, timeout=1.5):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = None
        self._buf = b""

    def connect(self, attempts=3, delay=0.15):
        last_error = None
        for _ in range(attempts):
            try:
                self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
                self.sock.settimeout(self.timeout)
                break
            except OSError as exc:
                self.sock = None
                last_error = exc
                time.sleep(delay)
        else:
            raise HexapodError(
                "Keine Verbindung zu %s:%d (%s). Laeuft der Freenove-Server auf dem Pi "
                "und stimmt die IP in host.txt?" % (self.host, self.port, last_error)
            )
        if os.environ.get("HEXAPOD_BRIDGE") == "1":
            # Der Chat-Server haelt die Roboter-Verbindung; er begruesst uns mit OK oder ERR.
            greeting = self.read_line(5.0)
            if greeting is None:
                self.close()
                raise HexapodError("Keine Antwort vom Roboter-Bridge.")
            if greeting.startswith("ERR"):
                self.close()
                raise HexapodError(greeting[3:].strip())
        return self

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def send(self, line):
        self.sock.sendall((line.rstrip("\n") + "\n").encode("utf-8"))

    def read_line(self, timeout=1.5):
        """Liest eine Zeile. Gibt None zurueck, wenn nichts kommt."""
        deadline = time.monotonic() + timeout
        while b"\n" not in self._buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self.sock.settimeout(remaining)
            try:
                chunk = self.sock.recv(1024)
            except socket.timeout:
                return None
            finally:
                if self.sock is not None:
                    self.sock.settimeout(self.timeout)
            if not chunk:
                raise HexapodError("Der Roboter hat die Verbindung getrennt.")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", "replace").strip()

    def request(self, line, prefix, timeout=2.0):
        """Sendet einen Befehl und wartet auf eine Antwort, die mit prefix beginnt."""
        self.send(line)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            reply = self.read_line(remaining)
            if reply is None:
                return None
            if reply.startswith(prefix):
                return reply


# ---------------------------------------------------------------- Befehle

def cmd_status(robot, args):
    lines = []
    reply = robot.request("CMD_POWER", "CMD_POWER")
    if reply:
        lines.append("battery: %s V" % " / ".join(reply.split("#")[1:]))
    else:
        lines.append("battery: keine Antwort")
    reply = robot.request("CMD_SONIC", "CMD_SONIC")
    if reply:
        lines.append("distance: %s cm" % reply.split("#")[1])
    else:
        lines.append("distance: keine Antwort")
    return "OK: verbunden mit %s:%d | %s" % (robot.host, robot.port, " | ".join(lines))


def _speed(args):
    """--speed vom Aufruf, sonst das gespeicherte Tempo."""
    return load_speed() if args.speed is None else args.speed


def _run_move(robot, x, y, angle, speed, gait, seconds):
    x = clamp(int(round(x)), -35, 35)
    y = clamp(int(round(y)), -35, 35)
    angle = clamp(int(round(angle)), -60, 60)
    speed = clamp(int(round(speed)), SPEED_MIN, SPEED_MAX)
    gait = 1 if int(gait) == 1 else 2
    seconds = clamp(float(seconds), 0.1, MAX_SECONDS)

    if x == 0 and y == 0 and angle == 0:
        robot.send(STOP_CMD)
        return "OK: gestoppt (keine Bewegung angegeben)."

    robot.send("CMD_MOVE#%d#%d#%d#%d#%d" % (gait, x, y, speed, angle))
    try:
        time.sleep(seconds)
    finally:
        robot.send(STOP_CMD)
        time.sleep(0.05)
    return ("OK: %.1fs bewegt (x=%d, y=%d, angle=%d, speed=%d, gait=%d), danach gestoppt."
            % (seconds, x, y, angle, speed, gait))


def cmd_walk(robot, args):
    x, y = WALK_VECTORS[args.direction]
    return _run_move(robot, x, y, 0, _speed(args), args.gait, args.seconds)


def cmd_turn(robot, args):
    angle = TURN_ANGLE if args.direction == "right" else -TURN_ANGLE
    return _run_move(robot, 0, 0, angle, _speed(args), args.gait, args.seconds)


def cmd_move(robot, args):
    return _run_move(robot, args.x, args.y, args.angle, _speed(args), args.gait, args.seconds)


def cmd_stop(robot, args):
    robot.send(STOP_CMD)
    return "OK: Stop-Befehl gesendet."


def cmd_speed(robot, args):
    current = load_speed()
    if args.change == "up":
        current = clamp(current + 1, SPEED_MIN, SPEED_MAX)
    elif args.change == "down":
        current = clamp(current - 1, SPEED_MIN, SPEED_MAX)
    elif args.change == "set":
        if args.value is None:
            raise HexapodError("speed set braucht einen Wert (2..10).")
        current = clamp(int(round(args.value)), SPEED_MIN, SPEED_MAX)
    save_speed(current)
    return "OK: Tempo %d (2=langsam, 10=schnell)." % current


def cmd_pose(robot, args):
    x = clamp(int(round(args.x)), -40, 40)
    y = clamp(int(round(args.y)), -40, 40)
    z = clamp(int(round(args.z)), -20, 20)
    robot.send("CMD_POSITION#%d#%d#%d" % (x, y, z))
    return "OK: Pose gesetzt (x=%d, y=%d, z=%d)." % (x, y, z)


def cmd_attitude(robot, args):
    roll = clamp(int(round(args.roll)), -15, 15)
    pitch = clamp(int(round(args.pitch)), -15, 15)
    yaw = clamp(int(round(args.yaw)), -15, 15)
    robot.send("CMD_ATTITUDE#%d#%d#%d" % (roll, pitch, yaw))
    return "OK: Haltung gesetzt (roll=%d, pitch=%d, yaw=%d)." % (roll, pitch, yaw)


def cmd_balance(robot, args):
    seconds = clamp(float(args.seconds), 1.0, MAX_SECONDS)
    robot.send("CMD_BALANCE#1")
    try:
        # Der Roboter braucht ~3 s zum Kalibrieren, bevor die Regelung laeuft.
        time.sleep(3.3 + seconds)
    finally:
        robot.send(STOP_CMD)
        time.sleep(0.05)
    return "OK: Balance-Modus %.1fs aktiv, danach gestoppt." % seconds


def cmd_buzzer(robot, args):
    robot.send("CMD_BUZZER#%d" % (1 if args.state == "on" else 0))
    return "OK: Buzzer %s." % args.state


def cmd_led(robot, args):
    r = clamp(int(round(args.r)), 0, 255)
    g = clamp(int(round(args.g)), 0, 255)
    b = clamp(int(round(args.b)), 0, 255)
    robot.send("CMD_LED#%d#%d#%d" % (r, g, b))
    return "OK: LED-Farbe (%d, %d, %d)." % (r, g, b)


def cmd_led_mode(robot, args):
    mode = clamp(int(round(args.mode)), 0, 5)
    robot.send("CMD_LED_MOD#%d" % mode)
    return "OK: LED-Modus %d." % mode


def cmd_servo(robot, args):
    servo_id = clamp(int(round(args.id)), 0, 31)
    angle = clamp(int(round(args.angle)), 0, 180)
    robot.send("CMD_HEAD#%d#%d" % (servo_id, angle))
    return "OK: Servo %d auf %d Grad." % (servo_id, angle)


def cmd_camera(robot, args):
    x = clamp(int(round(args.x)), 50, 180)
    y = clamp(int(round(args.y)), 0, 180)
    robot.send("CMD_CAMERA#%d#%d" % (x, y))
    return "OK: Kamera-Kopf (x=%d, y=%d)." % (x, y)


def cmd_power(robot, args):
    robot.send("CMD_SERVOPOWER#%d" % (1 if args.state == "on" else 0))
    if args.state == "on":
        return "OK: Servos an (Roboter steht unter Spannung)."
    return "OK: Servos aus (Roboter ist schlaff und sackt zusammen)."


def video_host(robot):
    """IP fuer den Video-Stream (Port 8002): im Chat zeigt robot.host auf die
    lokale Bridge (127.0.0.1), der Video-Stream laeuft aber auf dem Roboter-Pi."""
    override = os.environ.get("HEXAPOD_VIDEO_HOST")
    if override:
        return override
    if os.environ.get("HEXAPOD_BRIDGE") == "1":
        real = read_host_file()
        if real:
            return real
    return robot.host


def cmd_photo(robot, args):
    """Holt einen Frame vom Video-Stream (Port 8002) und speichert ihn als JPG."""
    os.makedirs(PHOTO_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(PHOTO_DIR, "hexapod_%s_%03d.jpg" % (stamp, int(time.time() * 1000) % 1000))
    host = video_host(robot)
    try:
        sock = socket.create_connection((host, VIDEO_PORT), timeout=5)
    except OSError as exc:
        raise HexapodError("Kein Video-Stream auf %s:%d (%s). Laeuft die Kamera?"
                           % (host, VIDEO_PORT, exc))
    sock.settimeout(5)
    try:
        header = b""
        while len(header) < 4:
            chunk = sock.recv(4 - len(header))
            if not chunk:
                raise HexapodError("Video-Stream liefert keine Daten.")
            header += chunk
        length = int.from_bytes(header, "little")
        if length <= 0 or length > 5000000:
            raise HexapodError("Unerwartete Bildgroesse: %d Bytes." % length)
        data = b""
        while len(data) < length:
            chunk = sock.recv(min(65536, length - len(data)))
            if not chunk:
                raise HexapodError("Video-Stream bricht ab.")
            data += chunk
    except OSError as exc:
        raise HexapodError("Video-Stream-Fehler: %s" % exc)
    finally:
        sock.close()
    if not data.startswith(b"\xff\xd8"):
        raise HexapodError("Empfangene Daten sind kein JPEG.")
    with open(path, "wb") as f:
        f.write(data)
    return "OK: Bild gespeichert: %s (%d Bytes)." % (path, len(data))


def cmd_sequence(robot, args):
    """Mehrere Schritte in EINEM Aufruf: z.B. 3s vor, 2s zurueck, LED blau, Stop."""
    try:
        steps = json.loads(args.steps)
    except ValueError as exc:
        raise HexapodError("steps ist kein gueltiges JSON: %s" % exc)
    if not isinstance(steps, list) or not steps:
        raise HexapodError("steps muss eine nicht-leere Liste sein.")

    # Gesamtdauer abschaetzen: nicht laenger als das CLI-Limit (150 s)
    total = 0.0
    for step in steps:
        if isinstance(step, dict):
            action = str(step.get("action") or "").strip().lower()
            try:
                secs = float(step.get("seconds", 2.0 if action not in ("wait", "balance") else (1.0 if action == "wait" else 5.0)))
            except (TypeError, ValueError):
                secs = 2.0
            if action == "balance":
                total += secs + 3.3
            elif action in ("forward", "backward", "left", "right", "turn_left", "turn_right", "move", "wait"):
                total += secs
    if total > 150.0:
        raise HexapodError("Sequenz zu lang (%.0f s, max 150 s) - bitte aufteilen." % total)

    lines = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise HexapodError("Schritt %d ist kein Objekt." % index)
        action = str(step.get("action") or "").strip().lower()
        ns = SimpleNamespace(
            direction=step.get("direction"),
            seconds=step.get("seconds", 2.0),
            speed=step.get("speed"),
            gait=step.get("gait", 1),
            x=step.get("x", 0),
            y=step.get("y", 0),
            z=step.get("z", 0),
            angle=step.get("angle", 0),
            roll=step.get("roll", 0),
            pitch=step.get("pitch", 0),
            yaw=step.get("yaw", 0),
            r=step.get("r", 0),
            g=step.get("g", 0),
            b=step.get("b", 0),
            mode=step.get("mode", 1),
            id=step.get("id", 0),
            state=step.get("state") or ("on" if step.get("on") else "off"),
            value=step.get("value"),
            change=None,
        )
        try:
            if action in ("forward", "backward", "left", "right"):
                ns.direction = "back" if action == "backward" else action
                text = cmd_walk(robot, ns)
            elif action in ("turn_left", "turn_right"):
                ns.direction = "left" if action == "turn_left" else "right"
                text = cmd_turn(robot, ns)
            elif action == "move":
                text = cmd_move(robot, ns)
            elif action == "stop":
                text = cmd_stop(robot, ns)
            elif action == "wait":
                seconds = clamp(float(step.get("seconds", 1.0)), 0.0, MAX_SECONDS)
                time.sleep(seconds)
                text = "OK: %.1fs gewartet." % seconds
            elif action == "led":
                text = cmd_led(robot, ns)
            elif action == "led_mode":
                text = cmd_led_mode(robot, ns)
            elif action == "buzzer":
                text = cmd_buzzer(robot, ns)
            elif action == "pose":
                text = cmd_pose(robot, ns)
            elif action == "attitude":
                text = cmd_attitude(robot, ns)
            elif action == "balance":
                ns.seconds = step.get("seconds", 5.0)
                text = cmd_balance(robot, ns)
            elif action == "camera":
                text = cmd_camera(robot, ns)
            elif action == "servo":
                text = cmd_servo(robot, ns)
            elif action == "power":
                text = cmd_power(robot, ns)
            elif action == "photo":
                text = cmd_photo(robot, ns)
            elif action == "distance":
                text = _single_reply(robot, "CMD_SONIC", "CMD_SONIC", "distance", "cm")
            elif action == "battery":
                text = _single_reply(robot, "CMD_POWER", "CMD_POWER", "battery", "V")
            elif action in ("faster", "slower", "speed"):
                ns.change = {"faster": "up", "slower": "down", "speed": "set"}[action]
                text = cmd_speed(robot, ns)
            else:
                raise HexapodError("unbekannte Aktion '%s'" % action)
        except HexapodError as exc:
            raise HexapodError("Schritt %d (%s): %s" % (index, action, exc))
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise HexapodError("Schritt %d (%s): ungueltige Werte (%s)" % (index, action, exc))
        lines.append("%d. %s: %s" % (index, action, text))
    return "OK: %d Schritte ausgefuehrt:\n%s" % (len(steps), "\n".join(lines))


def _single_reply(robot, line, prefix, label, unit):
    reply = robot.request(line, prefix)
    if not reply:
        raise HexapodError("keine Antwort auf %s" % line)
    return "OK: %s %s %s" % (label, " / ".join(reply.split("#")[1:]), unit)


# ---------------------------------------------------------------- CLI

def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--host", default=argparse.SUPPRESS,
                        help="IP des Pi (Standard: host.txt oder $HEXAPOD_HOST)")
    common.add_argument("--port", type=int, default=argparse.SUPPRESS,
                        help="TCP-Port des Freenove-Servers (Standard: 5002)")

    parser = argparse.ArgumentParser(
        prog="hexapod",
        description="Freenove Big Hexapod per TCP steuern.",
        parents=[common],
    )
    parser.set_defaults(host=default_host(), port=default_port())
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="BEFEHL")

    def add(name, func, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text, description=help_text)
        p.set_defaults(func=func)
        return p

    add("status", cmd_status, "Verbindung pruefen, Batterie und Ultraschall-Distanz abfragen")

    p = add("walk", cmd_walk, "Laufen: forward/back/left/right")
    p.add_argument("direction", choices=sorted(WALK_VECTORS))
    p.add_argument("--seconds", type=float, default=2.0, help="Dauer in Sekunden (Standard 2.0, max 10)")
    p.add_argument("--speed", type=float, default=None, help="Tempo 2..10 (Standard: gespeichertes Tempo)")
    p.add_argument("--gait", type=int, choices=[1, 2], default=1,
                   help="1 = Tripod (schnell, Standard), 2 = Welle (langsam, vorsichtig)")

    p = add("turn", cmd_turn, "Auf der Stelle drehen: left/right")
    p.add_argument("direction", choices=["left", "right"])
    p.add_argument("--seconds", type=float, default=2.0, help="Dauer in Sekunden (Standard 2.0, max 10)")
    p.add_argument("--speed", type=float, default=None, help="Tempo 2..10 (Standard: gespeichertes Tempo)")
    p.add_argument("--gait", type=int, choices=[1, 2], default=1, help="1 = Tripod, 2 = Welle")

    p = add("move", cmd_move, "Frei bewegen: x/y in -35..35, angle in -60..60")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p.add_argument("--angle", type=float, default=0, help="Drehung in Grad (-60..60)")
    p.add_argument("--seconds", type=float, default=2.0, help="Dauer in Sekunden (Standard 2.0, max 10)")
    p.add_argument("--speed", type=float, default=None, help="Tempo 2..10 (Standard: gespeichertes Tempo)")
    p.add_argument("--gait", type=int, choices=[1, 2], default=1, help="1 = Tripod, 2 = Welle")

    add("stop", cmd_stop, "Sofort stehen bleiben")

    p = add("speed", cmd_speed, "Tempo aendern: up, down oder set N (2..10); ohne Angabe: aktuelles Tempo")
    p.add_argument("change", nargs="?", choices=["up", "down", "set"], default=None)
    p.add_argument("value", nargs="?", type=float, default=None)

    p = add("balance", cmd_balance, "IMU-Balance-Modus (haelt sich selbst im Gleichgewicht)")
    p.add_argument("--seconds", type=float, default=5.0, help="Dauer in Sekunden (Standard 5, max 10)")

    p = add("pose", cmd_pose, "Koerperposition verschieben: x/y -40..40, z -20..20")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p.add_argument("z", type=float)

    p = add("attitude", cmd_attitude, "Koerperhaltung neigen: roll/pitch/yaw -15..15 Grad")
    p.add_argument("roll", type=float)
    p.add_argument("pitch", type=float)
    p.add_argument("yaw", type=float)

    add("distance", lambda r, a: _single_reply(r, "CMD_SONIC", "CMD_SONIC", "distance", "cm"),
        "Ultraschall-Distanz in cm messen")
    add("battery", lambda r, a: _single_reply(r, "CMD_POWER", "CMD_POWER", "battery", "V"),
        "Batterie-Spannung abfragen")

    p = add("buzzer", cmd_buzzer, "Buzzer an/aus")
    p.add_argument("state", choices=["on", "off"])

    p = add("led", cmd_led, "LED-Farbe setzen (0..255)")
    p.add_argument("r", type=float)
    p.add_argument("g", type=float)
    p.add_argument("b", type=float)

    p = add("led-mode", cmd_led_mode, "LED-Modus: 0 aus, 1 Farbe, 2 wipe, 3 chase, 4 rainbow, 5 rainbow-cycle")
    p.add_argument("mode", type=int)

    p = add("servo", cmd_servo, "Einzelnen Servo setzen (id 0..31, Winkel 0..180)")
    p.add_argument("id", type=int)
    p.add_argument("angle", type=float)

    p = add("camera", cmd_camera, "Kamera-Kopf schwenken (x 50..180, y 0..180)")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)

    p = add("power", cmd_power, "Servo-Strom an/aus (aus = Roboter wird schlaff)")
    p.add_argument("state", choices=["on", "off"])

    add("photo", cmd_photo, "Bild von der Kamera holen (Video-Stream Port 8002) und als JPG speichern")

    p = add("sequence", cmd_sequence, "Mehrere Schritte nacheinander in einem Aufruf (JSON-Liste)")
    p.add_argument("steps", help='JSON-Liste, z.B. \'[{"action":"forward","seconds":2},{"action":"led","r":0,"g":0,"b":255}]\'')

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.cmd == "speed":
        print(args.func(None, args))
        return 0

    robot = Hexapod(args.host, args.port)
    try:
        robot.connect()
        message = args.func(robot, args)
    except HexapodError as exc:
        print("FEHLER: %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        try:
            robot.send(STOP_CMD)
        except Exception:
            pass
        print("Abgebrochen - Stop-Befehl gesendet.", file=sys.stderr)
        return 130
    finally:
        robot.close()

    print(message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
