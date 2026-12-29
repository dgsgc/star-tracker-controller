#!/bin/sh
# Star Tracker Controller installer for Raspberry Pi OS (Lite, 64-bit, Bookworm or later) on a Pi Zero 2 W, 3, 4 or 5.
#
#   curl -fsSL https://raw.githubusercontent.com/dgsgc/star-tracker-controller/main/install.sh | sh
#
# Run it as your normal user (not root), with the Pi on the internet. Running it again updates the code and keeps
# your settings. What it does:
#   - installs the system packages (camera library, GPIO, numpy/scipy, hotspot support) and the plate solver
#   - puts the code in ~/star-tracker-controller and your settings, plans and logs in ~/star-tracker-controller-data
#   - makes the field Wi-Fi name and a random password, kept only on the Pi (/etc/star-tracker-controller/hotspot.conf)
#   - watches the Wi-Fi: restarts a crashed Wi-Fi chip, and starts the field Wi-Fi if the network is lost
#   - keeps the system logs across restarts (capped at 50 MB), so problems in the field can be looked into later
#   - lets the page change the Wi-Fi and shut the Pi down without your password (/etc/sudoers.d/star-tracker-controller)
#   - starts Star Tracker Controller at power-on: open http://<this Pi's name>.local on your phone
set -eu

REPO=${TP_REPO:-https://github.com/dgsgc/star-tracker-controller.git}
BRANCH=${TP_BRANCH:-main}
APP="$HOME/star-tracker-controller"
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
mkdir -p "$HOME/star-tracker-controller-data"

echo "== Field Wi-Fi"
if [ ! -f /etc/star-tracker-controller/hotspot.conf ]; then
  sudo mkdir -p /etc/star-tracker-controller
  SUFFIX=$(tr -dc 'A-Z0-9' </dev/urandom | head -c 4)
  PSK=$(tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' </dev/urandom | head -c 12)
  printf 'HOTSPOT_SSID=StarTracker-%s\nHOTSPOT_PSK=%s\n' "$SUFFIX" "$PSK" | sudo tee /etc/star-tracker-controller/hotspot.conf >/dev/null
  sudo chown "root:$ME" /etc/star-tracker-controller/hotspot.conf
  sudo chmod 640 /etc/star-tracker-controller/hotspot.conf
fi

echo "== Permission for the page's Wi-Fi and Shut down buttons"
# New Raspberry Pi OS cards ask for a password for sudo, which the page can't type. Only these jobs are allowed, and
# the Wi-Fi one runs a copy that only root can change (the one in $APP could be edited by anything you run).
sudo install -d -m 755 -o root -g root /usr/local/lib/star-tracker-controller
sudo install -m 644 -o root -g root "$APP/rig/wifi.py" /usr/local/lib/star-tracker-controller/wifi.py
RULES=$(mktemp)
sed "s#__USER__#$ME#g" "$APP/system/sudoers" > "$RULES"
if sudo visudo -cqf "$RULES"; then
  sudo install -m 440 -o root -g root "$RULES" /etc/sudoers.d/star-tracker-controller
else
  echo "Couldn't set that permission: the page's Wi-Fi and Shut down buttons may not work. Everything else will."
fi
rm -f "$RULES"

echo "== Start at power-on"
sudo usermod -aG gpio,plugdev,dialout "$ME" 2>/dev/null || true
for unit in star-tracker-controller star-tracker-controller-hotspot star-tracker-controller-led-off star-tracker-controller-wifi-watchdog; do
  sed -e "s#__USER__#$ME#g" -e "s#__APP__#$APP#g" "$APP/system/$unit.service" \
    | sudo tee "/etc/systemd/system/$unit.service" >/dev/null
done
# Keep the logs across restarts (Raspberry Pi OS keeps them in memory only), capped at 50 MB, so a crash or a
# dropped connection in the field can be looked into afterwards with journalctl.
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=persistent\nSystemMaxUse=50M\n' | sudo tee /etc/systemd/journald.conf.d/50-star-tracker-persistent.conf >/dev/null
sudo systemctl restart systemd-journald
sudo systemctl daemon-reload
sudo systemctl enable -q --now star-tracker-controller-led-off.service
sudo systemctl enable -q star-tracker-controller-hotspot.service
sudo systemctl enable -q star-tracker-controller-wifi-watchdog.service
sudo systemctl restart star-tracker-controller-wifi-watchdog.service
sudo systemctl enable -q star-tracker-controller.service
sudo systemctl restart star-tracker-controller.service
sleep 3
if systemctl is-active -q star-tracker-controller.service; then
  . /etc/star-tracker-controller/hotspot.conf 2>/dev/null || true
  echo
  echo "Star Tracker Controller is running. On your phone open:  http://$(hostname).local"
  echo "Away from home Wi-Fi it makes its own network: ${HOTSPOT_SSID:-see the page}  (password on the page, Settings → Wi-Fi and clock)"
  echo "The page starts with three short steps: your site, your lens and camera, and your tracker."
else
  echo "Star Tracker Controller didn't start. See:  journalctl -u star-tracker-controller -n 40"
  exit 1
fi
