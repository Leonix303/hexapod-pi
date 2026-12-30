# hexapod-pi

Steuert den Freenove Big Hexapod (Raspberry Pi) ueber den Pi-Agent.

## Start

Chat-Oberflaeche (empfohlen):

    D:\hexapod-pi\chat.cmd

Terminal-Variante:

    D:\hexapod-pi\hexapod.cmd

Oder direkt mit Auftrag:

    D:\hexapod-pi\hexapod.cmd "geh eine Sekunde vorwaerts"

Beide Starter laden Skill (`/skill:hexapod`) und Extension (`hexapod.ts`), damit der Agent weiss, wie der Roboter funktioniert und welche Tools er hat.

## Chat-Bedienung

- **Start:** Der Chat startet ruhig, der Agent bleibt still, bis du die erste Nachricht schickst. Erst dann wird der Hexapod-Skill mitgeladen.
- **Im Netz:** Der Server lauscht auf `0.0.0.0:8765`; im Konsolenfenster steht die Adresse `http://<PC-IP>:8765/` (z. B. `http://172.20.25.90:8765/`). Handy/Tablet im selben WLAN koennen sie oeffnen. Falls nicht erreichbar: Windows-Firewall fuer Python erlauben. Achtung: wer im Netz ist, kann den Chat (und damit den Agenten) bedienen.
- **Handy/Tablet:** unter 860 px Breite wird die Sidebar zum ausklappbaren Drawer (Button oben links), Touch-Ziele sind groesser.
- **Sessions:** links in der Sidebar stehen alle alten Sessions (Titel + Datum). Klick wechselt die Session, "Neuer Chat" startet eine neue.
- **Modell / Thinking:** zwei Auswahlfelder unten links in der Sidebar.
- **Befehle:** `/` ins Eingabefeld tippen zeigt die Liste:
  `/new`, `/sessions`, `/model <name>`, `/think <level>`, `/stop` und alles, was Pi selbst kennt (z. B. `/skill:hexapod`).
- **Roboter-Verbindung:** Der Chat haelt EINE Verbindung zum Freenove-Server (Bridge auf 127.0.0.1:5052), weil der Freenove-Server pro Start nur einen Client annimmt. `hexapod.py` redet automatisch mit der Bridge, solange der Chat laeuft.

## Dateien

| Datei | Was sie macht |
|---|---|
| `chat.cmd` | Startet den Chat: Server + Browser auf http://127.0.0.1:8765/ |
| `hexapod.cmd` | Startet Pi direkt im Terminal (ohne Oberflaeche) |
| `ui\server.py` | Chat-Backend: startet `pi --mode rpc`, API + SSE auf 0.0.0.0:8765 (lokal + LAN) |
| `ui\index.html` | Chat-Markup (pi-Logo inline, kein Build, keine Fremdpakete) |
| `ui\style.css` | Design, Layout, Animationen (Sidebar einklappbar + in der Breite ziehbar) |
| `ui\responsive.css` | Handy/Tablet: Sidebar als Drawer unter 860 px, Touch-Ziele, Safe-Areas |
| `ui\app.js` | Chat-Logik: SSE, Sessions, Modell/Thinking, Slash-Menue, Aktivitaets-Anzeige, Drawer |
| `ui\markdown.js` | Markdown-Renderer fuer Antworten (Code, fett, Listen, Links, sicher escaped) |
| `skill\SKILL.md` | Anleitung fuer den Agenten (Tools, Regeln), wird beim Start geladen |
| `skill\host.txt` | IP des Roboter-Pi (eine Zeile, nur die IP) |
| `skill\scripts\hexapod.py` | CLI: schickt Befehle per TCP an den Freenove-Server (Port 5002) |
| `extension\hexapod.ts` | Pi-Extension: registriert die Tools `hexapod_forward`, `hexapod_photo`, ... |
| `README.md` | diese Datei |

Beim Benutzen entstehen automatisch:
- `skill\state.json` - gespeichertes Tempo (fuer `hexapod_faster` / `hexapod_slower`)
- `photos\hexapod_*.jpg` - Bilder von `hexapod_photo`

## Voraussetzungen

- Auf dem Roboter-Pi laeuft der Freenove-Server (Befehl Port 5002, Video Port 8002).
- IP des Pi steht in `skill\host.txt`.
- Python 3 auf dem PC (fuer `hexapod.py` und `ui\server.py`).

## Direkt testen (ohne Agent)

    python D:\hexapod-pi\skill\scripts\hexapod.py status
    python D:\hexapod-pi\skill\scripts\hexapod.py walk forward --seconds 1
    python D:\hexapod-pi\skill\scripts\hexapod.py speed up
