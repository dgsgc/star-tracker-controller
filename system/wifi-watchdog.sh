#!/bin/sh
# WiFi watchdog. Runs all the time as root (star-tracker-controller-wifi-watchdog.service), checking every 30 s:
#   1. The WiFi chip has crashed (wlan0 gone): reload its driver, and if that isn't enough, reset the chip's
#      SDIO link. Seen once on a Pi Zero 2 W (Dec 2026): the chip's firmware halted mid-session
#      ("brcmf_fw_crashed") and it needed a power cycle; the run carried on but the phone page was lost.
#      This part hasn't met a real crash since, so it's untested. On a Pi 4 or 5 a reset may not be enough, as
#      it may not cut the chip's power; then only a power cycle brings the WiFi back.
#   2. The chip is fine but no network for over 90 s (out of range of the home WiFi): start the rig's own
#      hotspot (stc-hotspot, made by hotspot.sh), so a phone can still reach the page.
#   3. On the hotspot with no phone joined: every 10 minutes, drop it for up to 60 s to see whether a known
#      WiFi is back (NetworkManager joins it by itself); if not, the hotspot comes back.
# Runs and plans carry on without WiFi; this only keeps the page reachable. Logs to the journal
# (journalctl -t stc-wifi).
set -u
log() { logger -t stc-wifi "$*"; echo "$*"; }

SYS=${SYS:-/sys}                              # changed only by the tests
MMC_HOST=                                     # the WiFi chip's SDIO host and its driver, which differ by Pi model:
MMC_DRV=                                      # learnt by find_host while the WiFi works
STARTUP_S=${STARTUP_S:-150}                   # leave the first minutes to hotspot.sh at boot
CHECK_S=30
NO_NET_S=90
RETRY_HOTSPOT_S=600

wlan_present() { [ -e "$SYS/class/net/wlan0" ]; }

find_host() {   # from wlan0, go up to the SDIO host it hangs on (never the SD card's: that's a different host)
  d=$(readlink -f "$SYS/class/net/wlan0/device" 2>/dev/null) || return 1
  case "$d" in */mmc_host/*) ;; *) return 1 ;; esac      # a USB WiFi stick has none
  d=${d%%/mmc_host/*}
  [ -e "$d/driver/unbind" ] || return 1
  MMC_HOST=${d##*/}
  MMC_DRV=$(readlink -f "$d/driver")
}
wlan_state() { nmcli -t -f DEVICE,STATE dev 2>/dev/null | sed -n 's/^wlan0://p'; }
wlan_conn() { nmcli -t -f GENERAL.CONNECTION dev show wlan0 2>/dev/null | cut -d: -f2-; }
hotspot_clients() { ip neigh show dev wlan0 2>/dev/null | grep -c -E 'REACHABLE|DELAY|PROBE'; }   # phones seen lately (iw isn't installed)

wait_wlan() {   # up to $1 seconds for wlan0 to appear
  i=0
  while [ "$i" -lt "$1" ]; do wlan_present && return 0; sleep 2; i=$((i + 2)); done
  return 1
}

revive_chip() {
  log "WiFi chip missing: reloading its driver"
  modprobe -r brcmfmac_wcc 2>/dev/null; modprobe -r brcmfmac 2>/dev/null; sleep 2
  modprobe brcmfmac
  wait_wlan 20 && { log "WiFi chip back after the driver reload"; return 0; }
  if [ -n "$MMC_HOST" ] && [ -e "$MMC_DRV/bind" ]; then
    log "still missing: resetting the chip's SDIO link ($MMC_HOST)"
    modprobe -r brcmfmac_wcc 2>/dev/null; modprobe -r brcmfmac 2>/dev/null
    echo "$MMC_HOST" > "$MMC_DRV/unbind" 2>/dev/null; sleep 3
    echo "$MMC_HOST" > "$MMC_DRV/bind" 2>/dev/null; sleep 3
    modprobe brcmfmac
    wait_wlan 30 && { log "WiFi chip back after the SDIO reset"; return 0; }
  fi
  log "WiFi chip still missing: only a power cycle will bring it back (the rig keeps running)"
  return 1
}

sleep "$STARTUP_S"
no_net=0; on_hotspot_s=0; failed_revives=0; seen=0
while true; do
  wlan_present && { seen=1; find_host; }
  [ "$seen" -eq 1 ] || { sleep "$CHECK_S"; continue; }    # a Pi with its Wi-Fi off or not fitted: leave it alone
  if ! wlan_present; then
    if [ "$failed_revives" -lt 3 ]; then
      revive_chip && failed_revives=0 || failed_revives=$((failed_revives + 1))
    fi
    no_net=0; on_hotspot_s=0
    sleep "$CHECK_S"; continue
  fi
  failed_revives=0
  state=$(wlan_state); conn=$(wlan_conn)
  if [ "$state" = "connected" ] && [ "$conn" = "stc-hotspot" ]; then
    no_net=0; on_hotspot_s=$((on_hotspot_s + CHECK_S))
    if [ "$on_hotspot_s" -ge "$RETRY_HOTSPOT_S" ] && [ "$(hotspot_clients)" -eq 0 ]; then
      log "hotspot idle: checking whether a known WiFi is back"
      nmcli con down stc-hotspot >/dev/null 2>&1
      i=0
      while [ "$i" -lt 60 ]; do
        [ "$(wlan_state)" = "connected" ] && break
        sleep 3; i=$((i + 3))
      done
      if [ "$(wlan_state)" = "connected" ]; then
        log "joined $(wlan_conn)"
      else
        log "no known WiFi: hotspot back on"; nmcli con up stc-hotspot >/dev/null 2>&1
      fi
      on_hotspot_s=0
    fi
  elif [ "$state" = "connected" ]; then
    no_net=0; on_hotspot_s=0
  else
    no_net=$((no_net + CHECK_S)); on_hotspot_s=0
    if [ "$no_net" -ge "$NO_NET_S" ]; then
      log "no WiFi for ${no_net} s: starting the hotspot"
      nmcli con up stc-hotspot >/dev/null 2>&1 || log "hotspot didn't start"
      no_net=0
    fi
  fi
  sleep "$CHECK_S"
done
