#!/bin/sh
# Pentax only: builds pktriggercord-cli, the program Star Tracker Controller uses to drive Pentax K cameras.
# Raspberry Pi OS doesn't package it. Run it once on the Pi, as your normal user, with the Pi on the internet:
#   sh ~/star-tracker-controller/tools/install_pentax.sh
# It's https://github.com/asalamon74/pktriggercord (LGPL), pinned to one version. To remove it:
#   sudo rm -r /usr/local/bin/pktriggercord-cli /usr/local/share/pktriggercord /etc/udev/rules.d/95_pentax.rules
set -eu
VERSION=eb0f09cb90bffaeb48fb9c38b545e067de2a0aa3
[ "$(id -u)" -ne 0 ] || { echo "Run this as your normal user, not with sudo: it asks for sudo itself."; exit 1; }

echo "== Tools to build it"
sudo apt-get update -qq
sudo apt-get install -y -qq git gcc make libc6-dev libcap2-bin >/dev/null

echo "== Building pktriggercord (a minute or two)"
DIR=$(mktemp -d)
trap 'rm -rf "$DIR"' EXIT
git -C "$DIR" init -q
git -C "$DIR" fetch -q --depth 1 https://github.com/asalamon74/pktriggercord.git "$VERSION"
git -C "$DIR" checkout -q FETCH_HEAD
make -s -C "$DIR" cli >"$DIR/build.log" 2>&1 || { tail -20 "$DIR/build.log"; echo "The build failed: please report the lines above."; exit 1; }

echo "== Installing it"
sudo install -m 0755 "$DIR/pktriggercord-cli" /usr/local/bin/
sudo setcap cap_sys_rawio+eip /usr/local/bin/pktriggercord-cli   # without it Linux refuses the camera's own commands
sudo install -d /usr/local/share/pktriggercord
sudo install -m 0644 "$DIR/pentax_settings.json" /usr/local/share/pktriggercord/   # where the K-70 keeps its Bulb timer
sudo install -m 0644 "$DIR/pentax.rules" /etc/udev/rules.d/95_pentax.rules         # lets it reach the camera without sudo
sudo udevadm control --reload
pktriggercord-cli --version
echo "Done. Unplug the camera and plug it in again (its USB connection set to MSC)."
