#!/bin/sh
# Field WiFi: if the Pi hasn't joined a known WiFi network within WAIT seconds of power-on, it starts its own
# network so a phone can still reach the rig page (http://<hostname>.local, or http://10.42.0.1).
# At home nothing changes: the home network is joined as usual and this script just exits.
# Runs once at boot as root (star-tracker-controller-hotspot.service). The network name and password are in
# /etc/star-tracker-controller/hotspot.conf,
# made by install.sh; they are never in the repo.
set -u
CONF=/etc/star-tracker-controller/hotspot.conf
WAIT=${WAIT:-60}
[ -r "$CONF" ] || { echo "no $CONF: run install.sh"; exit 0; }
. "$CONF"   # HOTSPOT_SSID, HOTSPOT_PSK

# (Re)create the hotspot profile so it always matches the conf. Never starts by itself.
nmcli -t -f NAME con show | grep -qx stc-hotspot && nmcli con delete stc-hotspot >/dev/null
nmcli con add type wifi ifname wlan0 con-name stc-hotspot autoconnect no ssid "$HOTSPOT_SSID" \
  802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
  ipv4.method shared ipv6.method disabled \
  wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp wifi-sec.group ccmp \
  wifi-sec.pmf disable wifi-sec.psk "$HOTSPOT_PSK" >/dev/null
# pmf disable: the Pi's WiFi chip (brcmfmac) mishandles protected management frames as a hotspot, and iPhones
# then fail to join.

i=0
while [ "$i" -lt "$WAIT" ]; do
  if nmcli -t -f DEVICE,STATE dev | grep -q '^wlan0:connected$'; then
    echo "joined $(nmcli -t -f GENERAL.CONNECTION dev show wlan0 | cut -d: -f2-); no hotspot needed"
    exit 0
  fi
  sleep 2; i=$((i + 2))
done

echo "no known WiFi after ${WAIT} s: starting the hotspot $HOTSPOT_SSID"
nmcli con up stc-hotspot
