#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""robot_daemon.py - Roboter-Server fuer den Raspberry Pi.

Ersetzt den Freenove-Server (main.py) durch eine Version, die
- neue Verbindungen jederzeit annimmt (Freenove nimmt nur EINEN Client pro Start an)
- dasselbe Text-Protokoll auf Port 5002 spricht (CMD_MOVE#..., CMD_LED#..., ...)
- die Kamera auf Port 8002 als einzelne JPEG-Frames ausliefert, so oft man will

Auf dem Pi starten (statt `sudo python main.py`):
    sudo python3 robot_daemon.py
    sudo python3 robot_daemon.py --freenove ~/Downloads/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import struct
import sys
import threading
import time
import traceback
from pathlib import Path

try:
    import pwd
except ImportError:
    pwd = None

DEFAULT_FREENOVE_PATHS = [
    "Downloads/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
    "Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
    "Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
    "Downloads/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
    "hexapod/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
    "hexapod-pi/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server",
]
NEEDED = ("server.py", "control.py", "camera.py", "command.py")


def log(msg: str) -> None:
    print("[robot] %s" % msg, flush=True)


def home_dirs() -> list[Path]:
    """Auch unter sudo das Home des echten Nutzers beruecksichtigen."""
    homes: list[Path] = []
    for candidate in (Path.home(),):
        if candidate.is_dir() and candidate not in homes:
            homes.append(candidate)
    sudo_user = os.environ.get("SUDO_USER")
    if sudo_user and pwd is not None:
        try:
            real_home = Path(pwd.getpwnam(sudo_user).pw_dir).resolve()
            if real_home.is_dir() and real_home not in homes:
                homes.insert(0, real_home)
        except KeyError:
            pass
    return homes


def find_freenove_dir(explicit: str | None) -> Path:
    homes = home_dirs()
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(os.path.expanduser(explicit)).resolve())
    env = os.environ.get("HEXAPOD_FREENOVE")
    if env:
        candidates.append(Path(os.path.expanduser(env)).resolve())
    # mitgelieferte Kopie im Repo (freenove/Code/Server)
    candidates.append(Path(__file__).resolve().parent / "freenove" / "Code" / "Server")
    for home in homes:
        for pattern in DEFAULT_FREENOVE_PATHS:
            candidates.append((home / pattern).resolve())
    for path in candidates:
        if all((path / name).is_file() for name in NEEDED):
            return path
    # Fallback: Downloads (und Homes) nach Code/Server durchsuchen
    roots: list[Path] = []
    for home in homes:
        for root in (home / "Downloads", home):
            if root.is_dir() and root not in roots:
                roots.append(root)
    for root in roots:
        for control in root.rglob("control.py"):
            path = control.parent
            if all((path / name).is_file() for name in NEEDED):
                return path.resolve()
    raise SystemExit(
        "Freenove-Ordner (Code/Server) nicht gefunden. Bitte angeben:\n"
        "  sudo python3 robot_daemon.py --freenove /pfad/zu/Code/Server\n"
        "Gesucht von: " + ", ".join(str(h) for h in homes)
    )


def install_patched_led(fv_led) -> None:
    """Ersetzt Led.process_light_command: Animationen (Modi 2-5) laufen mit
    Stop-Event weiter, statt per stop_thread() hart gekillt zu werden."""

    def process_light_command(self, data):
        old_mode = self.led_mode
        if len(data) < 4:
            self.led_mode = data[1]
        else:
            for i in range(3):
                self.received_color[i] = int(data[i + 1])
        ev = getattr(self, "_stop_event", None)

        def stop() -> bool:
            return bool(ev and ev.is_set())

        def wait(seconds: float) -> bool:
            if ev is not None:
                return ev.wait(seconds)
            time.sleep(seconds)
            return False

        if self.led_mode == "0":
            self.color_wipe([0, 0, 0])
            self.led_mode = old_mode
        elif self.led_mode == "1":
            self.led_index(0x7f, self.received_color[0], self.received_color[1], self.received_color[2])
        elif self.led_mode == "2":
            while not stop():
                for color in ([255, 0, 0], [0, 255, 0], [0, 0, 255]):
                    for i in range(self.strip.get_led_count()):
                        if stop():
                            return
                        self.strip.set_led_rgb_data(i, color)
                        self.strip.show()
                        if wait(0.05):
                            return
        elif self.led_mode == "3":
            count = self.strip.get_led_count()
            while not stop():
                for i in range(count):
                    for q in range(3):
                        self.strip.set_led_rgb_data((i + q * 4) % count, self.received_color)
                    self.strip.show()
                    if wait(0.05):
                        return
                    for q in range(3):
                        self.strip.set_led_rgb_data((i + q * 4) % count, [0, 0, 0])
        elif self.led_mode == "4":
            count = self.strip.get_led_count()
            while not stop():
                for j in range(256):
                    for i in range(count):
                        self.strip.set_led_rgb_data(i, self.wheel((i + j) & 255))
                    self.strip.show()
                    if wait(0.02):
                        return
        elif self.led_mode == "5":
            count = self.strip.get_led_count()
            while not stop():
                for j in range(256):
                    for i in range(count):
                        self.strip.set_led_rgb_data(i, self.wheel((int(i * 256 / count) + j) & 255))
                    self.strip.show()
                    if wait(0.02):
                        return

    fv_led.Led.process_light_command = process_light_command


def install_patched_monitor(fv_control, cmd) -> None:
    """Ersetzt Control.condition_monitor durch eine Version, die
    - im Leerlauf schlaeft (das Original dreht mit 100 % CPU)
    - Fehler abfaengt und loggt, statt den Thread zu toeten."""

    def condition_monitor(self):
        while True:
            self._last_tick = time.time()
            try:
                if (time.time() - self.timeout) > 10 and self.timeout != 0 and self.command_queue[0] == "":
                    self.timeout = time.time()
                    self.relax(True)
                    self.status_flag = 0x00
                if cmd.CMD_POSITION in self.command_queue and len(self.command_queue) == 4:
                    if self.status_flag != 0x01:
                        self.relax(False)
                    x = self.restrict_value(int(self.command_queue[1]), -40, 40)
                    y = self.restrict_value(int(self.command_queue[2]), -40, 40)
                    z = self.restrict_value(int(self.command_queue[3]), -20, 20)
                    self.move_position(x, y, z)
                    self.status_flag = 0x01
                    self.command_queue = ["", "", "", "", "", ""]
                elif cmd.CMD_ATTITUDE in self.command_queue and len(self.command_queue) == 4:
                    if self.status_flag != 0x02:
                        self.relax(False)
                    roll = self.restrict_value(int(self.command_queue[1]), -15, 15)
                    pitch = self.restrict_value(int(self.command_queue[2]), -15, 15)
                    yaw = self.restrict_value(int(self.command_queue[3]), -15, 15)
                    points = self.calculate_posture_balance(roll, pitch, yaw)
                    self.transform_coordinates(points)
                    self.set_leg_angles()
                    self.status_flag = 0x02
                    self.command_queue = ["", "", "", "", "", ""]
                elif cmd.CMD_MOVE in self.command_queue and len(self.command_queue) == 6:
                    if (self.command_queue[2] == "0" and self.command_queue[3] == "0"
                            and self.command_queue[5] == "0"):
                        self.run_gait(self.command_queue)
                        self.command_queue = ["", "", "", "", "", ""]
                    else:
                        if self.status_flag != 0x03:
                            self.relax(False)
                        self.run_gait(self.command_queue)
                        self.status_flag = 0x03
                elif cmd.CMD_BALANCE in self.command_queue and len(self.command_queue) == 2:
                    if self.command_queue[1] == "1":
                        self.command_queue = ["", "", "", "", "", ""]
                        if self.status_flag != 0x04:
                            self.relax(False)
                        self.status_flag = 0x04
                        self.imu6050()
                elif cmd.CMD_CALIBRATION in self.command_queue:
                    self.timeout = 0
                    self.calibrate()
                    self.set_leg_angles()
                    if len(self.command_queue) >= 2:
                        legs = {"one": 0, "two": 1, "three": 2, "four": 3, "five": 4, "six": 5}
                        if self.command_queue[1] in legs and len(self.command_queue) >= 5:
                            idx = legs[self.command_queue[1]]
                            self.calibration_leg_positions[idx][0] = int(self.command_queue[2])
                            self.calibration_leg_positions[idx][1] = int(self.command_queue[3])
                            self.calibration_leg_positions[idx][2] = int(self.command_queue[4])
                            self.calibrate()
                            self.set_leg_angles()
                        elif self.command_queue[1] == "save":
                            self.save_to_txt(self.calibration_leg_positions, "point")
                    self.command_queue = ["", "", "", "", "", ""]
                else:
                    time.sleep(0.004)
            except Exception:
                log("Control-Fehler:\n" + traceback.format_exc())
                self.command_queue = ["", "", "", "", "", ""]
                time.sleep(0.2)

    fv_control.Control.condition_monitor = condition_monitor


class RobotDaemon:
    def __init__(self, freenove_dir: Path, cmd_port: int, video_port: int, host: str) -> None:
        os.chdir(freenove_dir)
        sys.path.insert(0, str(freenove_dir))
        import control as fv_control
        from command import COMMAND as cmd
        try:
            from Thread import stop_thread
        except Exception:
            stop_thread = None
        import led as fv_led
        install_patched_led(fv_led)
        install_patched_monitor(fv_control, cmd)
        import server as freenove_server
        self.cmd = cmd
        self.stop_thread = stop_thread
        self.srv = freenove_server.Server()
        self.control = self.srv.control_system
        self.host = host
        self.cmd_port = cmd_port
        self.video_port = video_port
        self.is_servo_relaxed = False
        self.led_thread = None
        self._led_lock = threading.Lock()
        self._cam_lock = threading.Lock()
        log("Freenove-Server geladen: %s" % freenove_dir)

    # ---------------------------------------------------------- commands
    def _start_led(self, parts) -> None:
        with self._led_lock:
            led = self.srv.led_controller
            old_event = getattr(led, "_stop_event", None)
            if old_event is not None:
                old_event.set()
            previous = self.led_thread
            if previous is not None and previous.is_alive():
                previous.join(timeout=1.5)
            led._stop_event = threading.Event()
            thread = threading.Thread(target=led.process_light_command, args=(parts,), daemon=True)
            self.led_thread = thread
            thread.start()

    def handle_command(self, line: str, conn: socket.socket) -> None:
        parts = line.split("#")
        if not parts or parts[0] == "":
            return
        if parts[0] == "CMD_DIAG":
            import traceback as _tb
            frame = sys._current_frames().get(self.control.condition_thread.ident)
            stack = [line.strip() for line in _tb.format_stack(frame)][-4:] if frame else []
            diag = {
                "condition_thread": self.control.condition_thread.is_alive(),
                "status_flag": hex(self.control.status_flag),
                "servo_power_state": getattr(self.control.servo_power_disable, "state", None),
                "command_queue": self.control.command_queue,
                "timeout": self.control.timeout,
                "battery": self.srv.adc_sensor.read_battery_voltage(),
                "stack": stack,
            }
            self.send_line(conn, "CMD_DIAG#" + json.dumps(diag))
            return
        cmd = self.cmd
        try:
            if cmd.CMD_BUZZER in parts:
                self.srv.buzzer_controller.set_state(parts[1] == "1")
            elif cmd.CMD_POWER in parts:
                voltage = self.srv.adc_sensor.read_battery_voltage()
                self.send_line(conn, "%s#%s#%s" % (cmd.CMD_POWER, voltage[0], voltage[1]))
            elif cmd.CMD_LED in parts or cmd.CMD_LED_MOD in parts:
                self._start_led(parts)
            elif cmd.CMD_SONIC in parts:
                dist = self.srv.ultrasonic_sensor.get_distance()
                self.send_line(conn, "%s#%s" % (cmd.CMD_SONIC, dist))
            elif cmd.CMD_HEAD in parts:
                if len(parts) == 3:
                    self.srv.servo_controller.set_servo_angle(int(parts[1]), int(parts[2]))
            elif cmd.CMD_CAMERA in parts:
                if len(parts) == 3:
                    x = self.control.restrict_value(int(parts[1]), 50, 180)
                    y = self.control.restrict_value(int(parts[2]), 0, 180)
                    self.srv.servo_controller.set_servo_angle(0, x)
                    self.srv.servo_controller.set_servo_angle(1, y)
            elif cmd.CMD_RELAX in parts:
                self.is_servo_relaxed = not self.is_servo_relaxed
                self.control.relax(self.is_servo_relaxed)
            elif cmd.CMD_SERVOPOWER in parts:
                if parts[1] == "0":
                    self.control.servo_power_disable.on()
                else:
                    self.control.servo_power_disable.off()
            else:
                self.control.command_queue = parts
                self.control.timeout = time.time()
        except Exception as exc:
            log("Befehl '%s' fehlgeschlagen: %r" % (line, exc))

    @staticmethod
    def send_line(conn: socket.socket, line: str) -> None:
        try:
            conn.sendall((line + "\n").encode("utf-8"))
        except OSError:
            pass

    # ---------------------------------------------------------- sockets
    def _serve_client(self, conn: socket.socket) -> None:
        try:
            peer = conn.getpeername()
        except OSError:
            peer = "?"
        log("Client verbunden: %s" % (peer,))
        buf = b""
        try:
            while True:
                data = conn.recv(1024)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("utf-8", "replace").strip()
                    if line:
                        self.handle_command(line, conn)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            log("Client getrennt (Server laeuft weiter)")

    def watchdog(self) -> None:
        """Startet den Control-Thread neu, falls er tot ist oder haengt (kein Heartbeat)."""
        while True:
            time.sleep(2.0)
            thread = self.control.condition_thread
            last = getattr(self.control, "_last_tick", None)
            stuck = last is not None and (time.time() - last) > 30.0
            if not thread.is_alive() or stuck:
                log("Control-Thread %s -> neu gestartet" % ("haengt" if stuck else "war tot"))
                self.control._last_tick = time.time()
                self.control.command_queue = ["", "", "", "", "", ""]
                self.control.condition_thread = threading.Thread(
                    target=self.control.condition_monitor, daemon=True, name="control-monitor"
                )
                self.control.condition_thread.start()

    def serve_commands(self) -> None:
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        while True:
            try:
                srv.bind((self.host, self.cmd_port))
                srv.listen(8)
                break
            except OSError as exc:
                log("Port %d belegt (%r) - neuer Versuch in 2 s" % (self.cmd_port, exc))
                time.sleep(2.0)
        log("Befehle: Port %d" % self.cmd_port)
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()

    # ---------------------------------------------------------- camera
    def grab_frame(self):
        cam = self.srv.camera_device
        with self._cam_lock:
            frame = None
            try:
                out = cam.streaming_output
                old = out.frame
                if not getattr(cam, "streaming", False):
                    cam.start_stream()
                deadline = time.time() + 5.0
                with out.condition:
                    while out.frame is old and time.time() < deadline:
                        out.condition.wait(timeout=max(0.05, deadline - time.time()))
                    frame = out.frame if out.frame is not old else None
            except Exception as exc:
                log("Kamera-Fehler: %r" % (exc,))
                frame = None
            finally:
                try:
                    cam.stop_stream()
                except Exception:
                    pass
                if getattr(cam, "streaming", False):
                    try:
                        cam.streaming = False
                    except Exception:
                        pass
            return frame

    def _serve_video_client(self, conn: socket.socket) -> None:
        try:
            frame = self.grab_frame()
            if frame:
                conn.sendall(struct.pack("<I", len(frame)) + frame)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def serve_video(self) -> None:
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        while True:
            try:
                srv.bind((self.host, self.video_port))
                srv.listen(8)
                break
            except OSError as exc:
                log("Video-Port %d belegt (%r) - neuer Versuch in 2 s" % (self.video_port, exc))
                time.sleep(2.0)
        log("Video:   Port %d" % self.video_port)
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=self._serve_video_client, args=(conn,), daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description="Hexapod robot daemon (Raspberry Pi)")
    parser.add_argument("--freenove", help="Pfad zum Freenove-Ordner Code/Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--cmd-port", type=int, default=5002)
    parser.add_argument("--video-port", type=int, default=8002)
    parser.add_argument("--no-video", action="store_true", help="keinen Video-Server starten")
    args = parser.parse_args()

    freenove = find_freenove_dir(args.freenove)
    daemon = RobotDaemon(freenove, args.cmd_port, args.video_port, args.host)

    if not args.no_video:
        threading.Thread(target=daemon.serve_video, daemon=True).start()
    threading.Thread(target=daemon.watchdog, daemon=True).start()
    try:
        daemon.serve_commands()
    except KeyboardInterrupt:
        log("beendet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
