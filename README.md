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

## Inhalt

| Pfad | Was es ist |
|---|---|
| `chat.cmd` | Startet den Chat: Server + Browser auf `http://127.0.0.1:8765/` |
| `hexapod.cmd` | Startet pi direkt im Terminal (ohne Oberfläche), mit Hexapod-Skill und Tools |
| `ui/server.py` | Chat-Backend (Python-Standardbibliothek): HTTP-API, SSE, startet `pi --mode rpc`, Roboter-Bridge |
| `ui/index.html` | Chat-Oberfläche (pi-Logo inline, kein Build) |
| `ui/style.css` | Design, Layout, Animationen |
| `ui/responsive.css` | Handy/Tablet: Sidebar als Drawer unter 860 px |
| `ui/app.js` | Chat-Logik: SSE, Sessions, Modell/Thinking, Slash-Menü, Aktivitäts-Anzeige |
| `ui/markdown.js` | Sicherer Markdown-Renderer (Code, fett, Listen, Links) |
| `skill/SKILL.md` | Anleitung für den Agenten (Tools, Regeln) – wird mit der ersten Nachricht geladen |
| `skill/host.txt` | IP des Roboter-Pi (eine Zeile) |
| `skill/scripts/hexapod.py` | CLI: schickt Befehle per TCP an den Roboter (Bridge oder direkt) |
| `extension/hexapod.ts` | pi-Extension: registriert die 24 Tools `hexapod_*` |
| `robot_daemon.py` | Läuft auf dem **Roboter-Pi**: ersetzt `main.py`, nimmt jederzeit neue Verbindungen an, Fotos beliebig oft |

## Voraussetzungen

- **Windows-PC** mit Python 3 und [pi](https://pi.dev) (`pi --version` muss gehen), Modell in pi konfiguriert (z. B. über `/login` oder Provider in den Settings)
- **Roboter-Pi**: Freenove-Software (`Code/Server`) installiert, Kamera optional
- PC und Pi im selben Netz; IP des Pi steht in `skill/host.txt`

## Start

```bat
D:\hexapod-pi\chat.cmd
```

- Öffnet den Browser auf `http://127.0.0.1:8765/` und zeigt im Konsolenfenster zusätzlich die Netzwerk-Adresse (`http://<PC-IP>:8765/`) – damit geht der Chat auch vom Handy/Tablet im selben WLAN. Ohne Token; jeder im selben Netz kann den Chat und damit den Roboter bedienen.
- Der Chat startet **ruhig**: Der Agent legt erst los, wenn du die erste Nachricht schickst. Erst dann wird der Hexapod-Skill mitgeladen.
- **Roboter:** Auf dem Pi muss der Roboter-Server laufen – am besten `robot_daemon.py` (siehe unten, Autostart per `install_pi_service.sh`), alternativ das Original `sudo python main.py`.

Terminal-Variante ohne Oberfläche:

```bat
hexapod.cmd
hexapod.cmd "geh eine Sekunde vorwärts"
```

## Chat bedienen

- **Sessions:** links in der Sidebar (Titel, Datum, Nachrichtenzahl). Klick wechselt die Session inklusive Verlauf, „Neuer Chat" startet eine neue.
- **Modell / Reasoning:** Auswahl-Menüs direkt im Composer (links neben dem Senden-Pfeil). Reasoning-Effort ist ein Schieberegler im Popover und wird im Browser gespeichert (`pi.reasoning.effort`).
- **Spracheingabe:** Mikrofon-Button links neben dem Senden-Pfeil. Aufnahme läuft lokal auf dem PC über **Cohere Transcribe 2.0 Nano** (GGUF, audio.cpp) – der erkannte Text landet im Eingabefeld und wird direkt abgeschickt.
- **Stats:** oben rechts im Chat (Tokens / Kosten / Kontext), Klick aktualisiert.
- **Befehle:** `/` ins Eingabefeld tippen zeigt das Menü:
  `/new`, `/sessions`, `/model <name>`, `/think <level>`, `/stop` – plus alles, was pi selbst kennt (z. B. `/skill:hexapod`).
- **Sidebar:** einklappbar (Button « / »), Breite per Ziehen der Kante (160–380 px, Doppelklick = Standard). Auf Handy/Tablet wird sie zum Drawer.
- **Aktivitäts-Zeile** im Chat: pi-Logo + Shimmer-Text, z. B. `Denkt nach 4 s`, `hexapod_forward läuft… 2 s`, `bash fertig`.
- **Tool-Zeilen:** Klick auf eine Zeile zeigt das Ergebnis.
- **Antworten:** Markdown wird gerendert (Codeblöcke, `inline code`, **fett**, Listen, Links).

## Spracheingabe (STT)

- **Lokal auf dem PC:** `ui/stt.py` startet beim Chat-Start automatisch `audiocpp_server.exe` (aus Unsloth: `~/.unsloth/audio.cpp/`) auf `127.0.0.1:5058` und schickt die Aufnahme an das Cohere-Modell.
- **Modell:** `stt/models/cohere-transcribe-2.0-nano-q8_0.gguf` (ca. 544 MB, Download: `https://huggingface.co/audio-cpp/audio.cpp-gguf` → `Cohere-Transcribe-2-GGUF/cohere-transcribe-2.0-nano-q8_0.gguf`).
- **Aufnahme:** Browser nimmt 16-kHz-Mono-WAV auf und schickt es an `POST /api/stt`; `GET /api/stt/status` meldet, ob Modell + Server bereit sind. Max. 60 s pro Aufnahme.
- **Im WLAN (Handy/Tablet):** Mikrofon im Browser geht nur über HTTPS. Der Server startet deshalb zusätzlich `https://<PC-IP>:8443/` (selbstsigniertes Zertifikat in `ui/certs/`, einmalig beim ersten Start erzeugt). Beim ersten Öffnen im Browser „Erweitert → Weiter" bestätigen.
- **Konfiguration:** `HEXAPOD_AUDIOCPP_BIN`, `HEXAPOD_STT_MODEL`, `HEXAPOD_STT_PORT` (Standard 5058), `HEXAPOD_STT_LANG` (Standard `de`), `HEXAPOD_STT_THREADS`, `HEXAPOD_HTTPS_PORT` (Standard 8443), `HEXAPOD_NO_HTTPS=1` schaltet HTTPS ab.

## Roboter-Tools

Alle Tools rufen `skill/scripts/hexapod.py` auf. `seconds` ist optional (Standard 2 s, max 10 s; `balance` 5 s, `wait` 1 s), das Tempo merkt sich `hexapod_faster` / `hexapod_slower` in `skill/state.json` (2–10, Standard 5).

| Tool | Wirkung |
|---|---|
| `hexapod_status` | Verbindung prüfen, Batterie und Ultraschall-Distanz |
| `hexapod_forward` / `hexapod_backward` | vorwärts / rückwärts laufen, stoppt automatisch |
| `hexapod_left` / `hexapod_right` | seitlich links / rechts |
| `hexapod_turn_left` / `hexapod_turn_right` | auf der Stelle drehen |
| `hexapod_move(x, y, angle?)` | frei: x −35..35 (rechts +), y −35..35 (vorwärts +), angle −60..60 |
| `hexapod_stop` | sofort stehen bleiben |
| `hexapod_faster` / `hexapod_slower` | Tempo um eine Stufe ändern |
| `hexapod_distance` / `hexapod_battery` | Ultraschall (cm) / Spannung (V) |
| `hexapod_led(r,g,b)` / `hexapod_led_mode(mode)` | LED-Farbe / Effekt (0 aus, 1 Farbe, 2 wipe, 3 chase, 4 rainbow, 5 rainbow-cycle) |
| `hexapod_buzzer(on)` | Buzzer |
| `hexapod_pose(x,y,z)` / `hexapod_attitude(roll,pitch,yaw)` | Körper verschieben / neigen |
| `hexapod_balance(seconds)` | IMU-Balance-Modus |
| `hexapod_camera(x,y)` | Kamera-Kopf schwenken (x 50..180, y 0..180) |
| `hexapod_photo` | Bild vom Video-Stream holen → `photos/hexapod_*.jpg` |
| `hexapod_servo(id, angle)` | einzelner Servo (0..31, 0..180) |
| `hexapod_power(on)` | Servo-Strom (aus = Roboter wird schlaff) |
| `hexapod_sequence(steps=[...])` | mehrere Aktionen in **einem** Aufruf, z. B. `[{"action":"forward","seconds":3},{"action":"led","r":0,"g":0,"b":255},{"action":"stop"}]` – deutlich schneller als viele Einzel-Tools |

Aktionen für `hexapod_sequence`: `forward`, `backward`, `left`, `right`, `turn_left`, `turn_right`, `move`, `stop`, `wait`, `led`, `led_mode`, `buzzer`, `pose`, `attitude`, `balance`, `camera`, `servo`, `power`, `photo`, `distance`, `battery`, `faster`, `slower`, `speed`.

## Auf dem Pi: `robot_daemon.py`

Statt des Freenove-`main.py` (das nach dem ersten Client tot ist) kann auf dem Pi der Daemon laufen:

```bash
sudo python3 robot_daemon.py
# falls der Freenove-Ordner woanders liegt:
sudo python3 robot_daemon.py --freenove ~/Downloads/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi-master/Code/Server
```

- gleiches Protokoll: Befehle auf Port **5002**, Video auf Port **8002** (jedes Mal ein frisches JPEG)
- akzeptiert neue Verbindungen jederzeit → kein Neustart mehr nötig, wenn der Chat schließt
- **nicht** gleichzeitig `main.py` laufen lassen (gleiche Ports)
- braucht die Freenove-`Code/Server`-Dateien (werden automatisch in `~/Downloads/Freenove/...` gesucht, sonst `--freenove <pfad>` angeben). Die Freenove-Dateien sind **nicht** im Repo (eigene Lizenz) – falls nicht vorhanden: https://github.com/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi holen

### Autostart + wenig Ressourcen

```bash
bash install_pi_service.sh
```

Installiert `robot_daemon.py` als systemd-Service `hexapod-daemon`: startet beim Booten, wird bei Absturz nach 2 s neu gestartet (`Restart=always`), läuft mit `Nice=-5` (etwas Vorrang). Logs: `journalctl -u hexapod-daemon -f`.

Im Daemon eingebaut, damit er dauerhaft leicht läuft:
- Der Control-Loop schläft im Leerlauf (das Freenove-Original dreht mit **100 % CPU**); Fehler werden geloggt statt den Thread zu töten.
- Die Kamera streamt nur während eines Fotos und wird danach gestoppt (kein Dauer-Encoding).
- Watchdog startet den Control-Thread neu, falls er doch mal stirbt.

## Verbindung zum Roboter (wichtig)

- Der Freenove-Server nimmt pro Start **nur einen Client** an. Sobald der Client trennt, ist Port 5002 tot, bis `main.py` neu startet.
- Deshalb hält der Chat eine **dauerhafte Verbindung** (Bridge `RobotLink` auf `127.0.0.1:5052`) und `hexapod.py` redet mit der Bridge. Deshalb meldet `hexapod_status` im Chat `verbunden mit 127.0.0.1:5052` – das ist richtig so.
- Fehler wie `Keine Verbindung zu 172.20.22.100:5002 (connection refused)` heißen: **Freenove-Server auf dem Pi läuft nicht** → auf dem Pi `sudo python main.py` neu starten.
- Der Roboter entspannt die Servos nach 10 s ohne Befehl.
- `hexapod_photo` nutzt den Video-Stream auf Port **8002** (IP aus `host.txt`). Mit `robot_daemon.py` gibt es beliebig viele Fotos; nur beim alten `main.py` gilt: ein Foto pro Server-Start.
- Fährt der Roboter in die falsche Richtung: Vorwärts = +y, rechts = +x (wie im offiziellen Freenove-Client) – notfalls in `hexapod.py` bei `WALK_VECTORS` / `TURN_ANGLE` anpassen.

## Konfiguration

| Wo | Was |
|---|---|
| `skill/host.txt` | IP des Roboter-Pi (eine Zeile, nur die IP) |
| `skill/state.json` | gespeichertes Tempo (wird automatisch angelegt) |
| `HEXAPOD_HOST` / `HEXAPOD_PORT` | überschreiben Host/Port für `hexapod.py` |
| `HEXAPOD_SCRIPT` | Pfad zu `hexapod.py` für die Extension (setzt `chat.cmd` / `hexapod.cmd`) |
| `HEXAPOD_BRIDGE=1` | sagt `hexapod.py`, dass es mit der lokalen Bridge redet |
| `HEXAPOD_STT_MODEL` / `HEXAPOD_AUDIOCPP_BIN` | überschreiben Cohere-Modell / audio.cpp-Server |
| `HEXAPOD_STT_LANG` / `HEXAPOD_STT_PORT` | Sprache (Standard `de`) / Port (Standard 5058) |

## Direkt testen (ohne Agent)

```bat
python skill\scripts\hexapod.py status
python skill\scripts\hexapod.py walk forward --seconds 1
python skill\scripts\hexapod.py sequence "[{\"action\":\"forward\",\"seconds\":2},{\"action\":\"led\",\"r\":0,\"g\":0,\"b\":255}]"
python skill\scripts\hexapod.py speed up
```

## Troubleshooting

| Problem | Ursache / Lösung |
|---|---|
| `connection refused` auf `172.20.22.100:5002` | Freenove-Server auf dem Pi läuft nicht → `sudo python main.py` neu starten |
| `connection refused` auf `172.20.22.100:8002` | Video-Stream schon verbraucht (nur beim alten `main.py`: 1 Foto pro Start) oder Kamera-Thread abgestürzt → `robot_daemon.py` nutzen bzw. neu starten |
| „pi beendet" im Chat | pi-Prozess neu gestartet; wenn es bleibt: `chat.cmd` neu starten |
| Chat vom Handy nicht erreichbar | Windows-Firewall für Python erlauben; im selben WLAN sein |
| Port 8765 belegt | läuft schon ein Chat? Fenster schließen oder anderen Port nehmen |
| Mikrofon-Button im LAN ohne Funktion | HTTPS-Adresse aus dem Server-Fenster nutzen (`https://<PC-IP>:8443/`), Zertifikat-Hinweis bestätigen |
| `STT nicht bereit` | `stt/models/*.gguf` fehlt oder `audiocpp_server.exe` nicht unter `~/.unsloth/audio.cpp/` |
