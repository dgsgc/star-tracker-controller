#!/bin/sh
# Tracker Pilot installer for Raspberry Pi OS (Lite, 64-bit, Bookworm or later) on a Pi Zero 2 W, 3, 4 or 5.
#
#   curl -fsSL https://raw.githubusercontent.com/dgsgc/tracker-pilot/main/install.sh | sh
#
# Run it as your normal user (not root), with the Pi on the internet. Running it again updates the code and keeps
# your settings. What it does:
#   - installs the system packages (camera library, GPIO, numpy/scipy, hotspot support) and the plate solver
#   - puts the code in ~/tracker-pilot and your settings, plans and logs in ~/tracker-pilot-data
#   - makes the field WiFi name and a random password, kept only on the Pi (/etc/tracker-pilot/hotspot.conf)
#   - starts Tracker Pilot at power-on: open http://<this Pi's name>.local on your phone
set -eu

REPO=${TP_REPO:-https://github.com/dgsgc/tracker-pilot.git}
BRANCH=${TP_BRANCH:-main}
APP="$HOME/tracker-pilot"
ME=$(id -un)

[ "$(id -u)" -ne 0 ] || { echo "Run this as your normal user, not with sudo: it asks for sudo itself."; exit 1; }
command -v apt-get >/dev/null || { echo "This needs Raspberry Pi OS (Debian)."; exit 1; }

echo "== System packages"
sudo apt-get update -qq
sudo apt-get install -y -qq git python3-venv python3-numpy python3-scipy python3-pil python3-gphoto2 \
  python3-lgpio dnsmasq-base network-manager >/dev/null

echo "== Code in $APP"
if [ -d "$APP/.git" ]; then
  git -C "$APP" pull --ff-only -q
else
  git clone -q --depth 1 -b "$BRANCH" "$REPO" "$APP"
fi

echo "== Python environment and plate solver"
[ -x "$APP/venv/bin/python" ] || python3 -m venv --system-site-packages "$APP/venv"
# cedar-solve 0.5.1 pins old versions of numpy and scipy; it works with the system's newer ones (rig/solver.py
# restores the few old numpy names it uses), so it's installed without its pins.
"$APP/venv/bin/pip" install -q --no-deps cedar-solve==0.5.1
mkdir -p "$HOME/tracker-pilot-data"

echo "== Field WiFi"
if [ ! -f /etc/tracker-pilot/hotspot.conf ]; then
  sudo mkdir -p /etc/tracker-pilot
  SUFFIX=$(tr -dc 'A-Z0-9' </dev/urandom | head -c 4)
  PSK=$(tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' </dev/urandom | head -c 12)
  printf 'HOTSPOT_SSID=TrackerPilot-%s\nHOTSPOT_PSK=%s\n' "$SUFFIX" "$PSK" | sudo tee /etc/tracker-pilot/hotspot.conf >/dev/null
  sudo chown "root:$ME" /etc/tracker-pilot/hotspot.conf
  sudo chmod 640 /etc/tracker-pilot/hotspot.conf
fi

echo "== Start at power-on"
sudo usermod -aG gpio,plugdev "$ME" 2>/dev/null || true
for unit in tracker-pilot tracker-pilot-hotspot tracker-pilot-led-off; do
  sed -e "s#__USER__#$ME#g" -e "s#__APP__#$APP#g" "$APP/system/$unit.service" \
    | sudo tee "/etc/systemd/system/$unit.service" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable -q --now tracker-pilot-led-off.service
sudo systemctl enable -q tracker-pilot-hotspot.service
sudo systemctl enable -q tracker-pilot.service
sudo systemctl restart tracker-pilot.service
sleep 3
if systemctl is-active -q tracker-pilot.service; then
  . /etc/tracker-pilot/hotspot.conf 2>/dev/null || true
  echo
  echo "Tracker Pilot is running. On your phone open:  http://$(hostname).local"
  echo "Away from home WiFi it makes its own network: ${HOTSPOT_SSID:-see the page}  (password on the page, Settings > Field WiFi)"
  echo "First: Settings > Optics & mount (focal length, pixel size, sensor width, guide rate, DEC drive) and Site."
else
  echo "Tracker Pilot didn't start. See:  journalctl -u tracker-pilot -n 40"
  exit 1
fi
