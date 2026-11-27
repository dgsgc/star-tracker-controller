"""The Pi's clock and WiFi, for remote sites.

Clock: the Pi Zero has no clock battery. At home it gets the time from the internet; in a field it boots with
the last saved time, which can be hours out, and polar alignment needs the time to within seconds. So the
phone page sends the phone's time when it opens, and the rig sets its clock from it, but only when the clock
hasn't been synced from the internet (an internet sync is always better than a phone).

WiFi: which network the Pi is on (home, or its own field hotspot made by system/hotspot.sh), and the
hotspot's name and password from /etc/star-tracker-controller/hotspot.conf, so the page can show them.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

HOTSPOT_CONF = Path("/etc/star-tracker-controller/hotspot.conf")
MAX_GAP_S = 2.0


def _run(*cmd, timeout=3.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def ntp_synced() -> bool:
    return _run("timedatectl", "show", "-p", "NTPSynchronized", "--value") == "yes"


def _set_clock(t: float):
    time.clock_settime(time.CLOCK_REALTIME, t)     # needs CAP_SYS_TIME (rig.service grants it)


def set_from_phone(phone_ms: float, synced=ntp_synced, now=time.time, set_clock=_set_clock) -> dict:
    """Set the clock from the phone's time if it isn't internet-synced and is more than 2 s out."""
    phone = float(phone_ms) / 1000.0
    if not 1.7e9 < phone < 4.1e9:                   # 2023..2099: ignore nonsense
        return {"changed": False, "reason": "bad time"}
    offset = phone - now()
    if synced():
        return {"changed": False, "reason": "synced from the internet", "offset_s": round(offset, 1)}
    if abs(offset) <= MAX_GAP_S:
        return {"changed": False, "reason": "already right", "offset_s": round(offset, 1)}
    try:
        set_clock(phone)
    except Exception as e:
        return {"changed": False, "reason": f"couldn't set the clock: {e}", "offset_s": round(offset, 1)}
    return {"changed": True, "offset_s": round(offset, 1)}


def hotspot_conf(path: Path = HOTSPOT_CONF) -> dict:
    out = {}
    try:
        for line in path.read_text().splitlines():
            k, _, v = line.partition("=")
            if k in ("HOTSPOT_SSID", "HOTSPOT_PSK"):
                out[k] = v.strip().strip("'\"")
    except OSError:
        pass
    return {"ssid": out.get("HOTSPOT_SSID"), "password": out.get("HOTSPOT_PSK")}


_net_cache = {"t": 0.0, "v": None}


def network() -> dict:
    """{'connection': name or None, 'hotspot': bool, 'address': ip}, cached for 15 s."""
    if _net_cache["v"] is not None and time.monotonic() - _net_cache["t"] < 15:
        return _net_cache["v"]
    conn = _run("nmcli", "-t", "-g", "GENERAL.CONNECTION", "dev", "show", "wlan0") or None
    addr = _run("nmcli", "-t", "-g", "IP4.ADDRESS", "dev", "show", "wlan0").split("/")[0] or None
    v = {"connection": conn, "hotspot": conn == "stc-hotspot", "address": addr}
    _net_cache.update(t=time.monotonic(), v=v)
    return v
