#!/usr/bin/env bash
# install_pi_service.sh - installiert robot_daemon.py als systemd-Service (Autostart + Neustart bei Absturz)
# Auf dem Pi ausfuehren:  bash install_pi_service.sh
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x /usr/bin/python3 ]; then
  PY=/usr/bin/python3
else
  PY="$(command -v python3 || true)"
fi
if [ -z "$PY" ]; then
  echo "python3 nicht gefunden" >&2
  exit 1
fi
SERVICE="/etc/systemd/system/hexapod-daemon.service"

if [ ! -f "$DIR/robot_daemon.py" ]; then
  echo "robot_daemon.py nicht in $DIR gefunden" >&2
  exit 1
fi

echo "Installiere Service fuer $DIR ..."
sudo tee "$SERVICE" >/dev/null <<EOF
[Unit]
Description=Hexapod robot daemon (Freenove server replacement)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory=$DIR
ExecStart="$PY" "$DIR/robot_daemon.py"
Restart=always
RestartSec=2
Nice=-5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now hexapod-daemon.service
sleep 1
sudo systemctl --no-pager --lines=5 status hexapod-daemon.service || true
echo
echo "Fertig. Logs ansehen:  journalctl -u hexapod-daemon -f"
echo "Stoppen:               sudo systemctl stop hexapod-daemon"
echo "Deinstallieren:        sudo systemctl disable --now hexapod-daemon && sudo rm $SERVICE"
