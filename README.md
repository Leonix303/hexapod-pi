# hexapod-pi

Steuert den **Freenove Big Hexapod** (Raspberry Pi) über den **pi**-Coding-Agenten – im Browser-Chat, auf Deutsch, mit Markdown, Sessions, Modellwechsel und 24 Roboter-Tools.

```
Browser (Chat)  ──HTTP/SSE──▶  ui/server.py (Port 8765)
                                   │
                                   ├─ pi --mode rpc  (Agent, Tools, Sessions)
                                   │      │
                                   │      └─ extension/hexapod.ts  →  skill/scripts/hexapod.py
                                   │                                        │
                                   └─ RobotLink (Bridge 127.0.0.1:5052) ◀───┘
                                            │
                                            ▼
                               Freenove-Server auf dem Roboter-Pi (172.20.22.100:5002)
```

## Voraussetzungen

- Windows-PC mit Python 3 und [pi](https://pi.dev)
- Roboter-Pi mit Freenove-Software (`Code/Server`)
- PC und Pi im selben Netz; IP des Pi steht in `skill/host.txt`

## Start

```bat
chat.cmd
```

Öffnet den Chat auf `http://127.0.0.1:8765/`. Im Konsolenfenster steht zusätzlich die Netzwerk-Adresse (`http://<PC-IP>:8765/`) – damit geht der Chat auch vom Handy/Tablet im selben WLAN.

Auf dem Pi muss der Roboter-Server laufen – am besten `robot_daemon.py` (siehe unten), alternativ das Original `sudo python main.py`.

Terminal-Variante ohne Oberfläche:

```bat
hexapod.cmd "geh eine Sekunde vorwärts"
```

## Roboter-Tools

Alle Tools rufen `skill/scripts/hexapod.py` auf. `seconds` ist optional (Standard 2 s, max 10 s), das Tempo merkt sich der Agent in `skill/state.json` (2–10, Standard 5).

| Tool | Wirkung |
|---|---|
| `hexapod_status` | Verbindung prüfen, Batterie und Ultraschall-Distanz |
| `hexapod_forward` / `hexapod_backward` | vorwärts / rückwärts laufen |
| `hexapod_left` / `hexapod_right` | seitlich links / rechts |
| `hexapod_turn_left` / `hexapod_turn_right` | auf der Stelle drehen |
| `hexapod_move(x, y, angle?)` | frei bewegen: x −35..35, y −35..35, angle −60..60 |
| `hexapod_stop` | sofort stehen bleiben |
| `hexapod_faster` / `hexapod_slower` | Tempo um eine Stufe ändern |
| `hexapod_distance` / `hexapod_battery` | Ultraschall (cm) / Spannung (V) |
| `hexapod_led(r,g,b)` / `hexapod_led_mode(mode)` | LED-Farbe / Effekt (0–5) |
| `hexapod_buzzer(on)` | Buzzer |
| `hexapod_pose(x,y,z)` / `hexapod_attitude(roll,pitch,yaw)` | Körper verschieben / neigen |
| `hexapod_balance(seconds)` | IMU-Balance-Modus |
| `hexapod_camera(x,y)` | Kamera-Kopf schwenken |
| `hexapod_photo` | Bild vom Video-Stream holen → `photos/` |
| `hexapod_servo(id, angle)` | einzelner Servo (0..31, 0..180) |
| `hexapod_power(on)` | Servo-Strom |
| `hexapod_sequence(steps)` | mehrere Aktionen in einem Aufruf |

## Auf dem Pi: `robot_daemon.py`

Das Freenove-`main.py` ist nach dem ersten Client tot. Der Daemon läuft weiter und nimmt jederzeit neue Verbindungen an:

```bash
sudo python3 robot_daemon.py
```

- gleiche Ports wie das Original: Befehle **5002**, Video **8002**
- nicht gleichzeitig `main.py` laufen lassen
- braucht die Freenove-`Code/Server`-Dateien ([Freenove-Repo](https://github.com/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi))

Autostart beim Booten:

```bash
bash install_pi_service.sh
```

Installiert den Daemon als systemd-Service `hexapod-daemon` (Autostart, Neustart bei Absturz). Logs: `journalctl -u hexapod-daemon -f`.

## Konfiguration

| Wo | Was |
|---|---|
| `skill/host.txt` | IP des Roboter-Pi |
| `HEXAPOD_HOST` / `HEXAPOD_PORT` | überschreiben Host/Port |
| `HEXAPOD_BRIDGE=1` | mit der lokalen Bridge statt direkt reden |

## Troubleshooting

| Problem | Lösung |
|---|---|
| `connection refused` auf Port 5002 | Freenove-Server auf dem Pi läuft nicht → `robot_daemon.py` starten |
| Chat vom Handy nicht erreichbar | Windows-Firewall für Python erlauben; im selben WLAN sein |
| Roboter fährt falsch herum | Vorwärts = +y, rechts = +x – notfalls in `hexapod.py` bei `WALK_VECTORS` anpassen |
