"""Wi-Fi networks saved on the Pi: list them, look for nearby ones, add one and remove one, from the phone page.

Raspberry Pi Imager sets up one network (home). This adds others, such as a garden or a field network, while
still at home: a network is saved whether or not it's in range, and NetworkManager joins it when it is. Saving
never drops the connection the Pi is on.

Passwords: kept only in NetworkManager's own files on the Pi (readable by root only). They are never sent back
to the page, never logged, and never put on a command line, where sudo's log and `ps` would show them.

Changing the Pi's networks needs root, so the app runs this same file with sudo (as it does to shut down):
    sudo -n python3 -I wifi.py add      with {"ssid": ..., "password": ...} on stdin
    sudo -n python3 -I wifi.py remove   with {"id": <the network's uuid>} on stdin
    sudo -n python3 -I wifi.py scan
New Raspberry Pi OS cards want a password for sudo, so install.sh allows just these (system/sudoers), on a copy of this
file that only root can change (ROOT_COPY). Without the copy, as before the installer made one, it runs this file.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

HOTSPOTS = ("stc-hotspot", "rig-hotspot")      # the Pi's own field network: never listed, changed or removed
ROOT_COPY = Path("/usr/local/lib/star-tracker-controller/wifi.py")
NM_DIR = Path("/etc/NetworkManager/system-connections")


class WifiError(Exception):
    """Something to tell the user, in plain words."""


# ---------------- checks and formats ----------------
def check(ssid, password):
    """Refuse what no Wi-Fi network can have. Returns the pair unchanged."""
    if not isinstance(ssid, str) or not isinstance(password, str):
        raise WifiError("Type the network's name and password")
    if not ssid.strip():
        raise WifiError("Type the network's name")
    try:
        size = len(ssid.encode())
    except UnicodeEncodeError:
        raise WifiError("That name has a character it can't use") from None
    if size > 32:
        raise WifiError("That name is too long: Wi-Fi names have at most 32 characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise WifiError("That name has a character it can't use")
    if password and not re.fullmatch(r"[ -~]{8,63}|[0-9A-Fa-f]{64}", password):
        raise WifiError("Wi-Fi passwords have 8 to 63 plain characters. Check it and try again")
    return ssid, password


def _escape(s: str) -> str:
    """A value for a NetworkManager key file: backslashes doubled, spaces at the start kept."""
    s = s.replace("\\", "\\\\")
    n = len(s) - len(s.lstrip(" "))
    return "\\s" * n + s[n:]


def keyfile(ssid: str, password: str, uid: str) -> str:
    out = ["[connection]", f"id={_escape(ssid)}", f"uuid={uid}", "type=wifi", "autoconnect=true", "",
           "[wifi]", "mode=infrastructure", "ssid=" + "".join(f"{b};" for b in ssid.encode()), ""]
    if password:
        out += ["[wifi-security]", "key-mgmt=wpa-psk", f"psk={_escape(password)}", ""]
    return "\n".join(out + ["[ipv4]", "method=auto", "", "[ipv6]", "method=auto", ""])


def split_terse(line: str) -> list:
    """One line of `nmcli -t`: fields split at ':', with '\\:' and '\\\\' undone."""
    out, cur, i = [], "", 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if line[i] == ":":
            out.append(cur)
            cur = ""
        else:
            cur += line[i]
        i += 1
    return out + [cur]


def parse_scan(text: str) -> list:
    """[{'ssid', 'signal', 'secure'}], strongest first, one row per name; company log-in networks left out."""
    best = {}
    for line in text.splitlines():
        f = split_terse(line)
        if len(f) < 3 or not f[0].strip() or "802.1X" in f[2]:
            continue
        signal = int(f[1]) if f[1].isdigit() else 0
        if f[0] not in best or signal > best[f[0]]["signal"]:
            best[f[0]] = {"ssid": f[0], "signal": signal, "secure": bool(f[2].strip(" -"))}
    return sorted(best.values(), key=lambda n: -n["signal"])


def _nmcli(*args, timeout=10.0) -> str:
    r = subprocess.run(("nmcli",) + args, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise WifiError("The Pi's Wi-Fi didn't answer. Try again in a moment")
    return r.stdout.rstrip("\n")


def saved(nmcli=_nmcli) -> list:
    """[{'id', 'ssid', 'current'}]: the networks the Pi will join, without its own hotspot."""
    out = []
    for line in nmcli("-t", "-f", "UUID,TYPE,ACTIVE,NAME", "con", "show").splitlines():
        f = split_terse(line)
        if len(f) < 4 or f[1] != "802-11-wireless" or f[3] in HOTSPOTS:
            continue
        ssid = split_terse(nmcli("-t", "-g", "802-11-wireless.ssid", "con", "show", f[0]))
        out.append({"id": f[0], "ssid": ":".join(ssid) or f[3], "current": f[2] == "yes"})
    return sorted(out, key=lambda n: (not n["current"], n["ssid"].lower()))


# ---------------- as root ----------------
def root_add(ssid, password, nmcli=_nmcli, folder=NM_DIR):
    check(ssid, password)
    old = [n for n in saved(nmcli) if n["ssid"] == ssid]
    if any(n["current"] for n in old):
        raise WifiError("The rig is on that network now, so it's already saved")
    uid = str(uuid.uuid4())
    path = Path(folder) / f"phone-{uid}.nmconnection"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # NetworkManager ignores looser files
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(keyfile(ssid, password, uid))
        f.flush()
        os.fsync(f.fileno())                                             # the Pi may be unplugged soon after
    try:
        nmcli("con", "load", str(path))
        if not any(n["id"] == uid for n in saved(nmcli)):                # `load` reports a bad file only as text
            raise WifiError("The Pi wouldn't take that network, so it isn't saved")
    except Exception:
        path.unlink(missing_ok=True)
        try:
            nmcli("con", "reload")
        except Exception:
            pass
        raise
    for n in old:                                                        # same name again: the new password wins
        nmcli("con", "delete", "uuid", n["id"])


def root_remove(uid, nmcli=_nmcli):
    n = next((n for n in saved(nmcli) if n["id"] == uid), None)
    if n is None:
        raise WifiError("That network isn't saved any more")
    if n["current"]:
        raise WifiError("The rig is on that network now, so it can't be removed from here")
    nmcli("con", "delete", "uuid", uid)


def root_scan(nmcli=_nmcli) -> list:
    active = nmcli("-t", "-f", "NAME", "con", "show", "--active").splitlines()
    if any(h in active for h in HOTSPOTS):
        raise WifiError("The rig can't look for networks while it's running its own. Type the name instead")
    near = parse_scan(nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes", timeout=20))
    here = {n["ssid"] for n in saved(nmcli) if n["current"]}
    return [n for n in near if n["ssid"] not in here]                    # not the one it's on: nothing to add


# ---------------- what the app uses ----------------
class Wifi:
    def _root(self, what, data=None):
        script = ROOT_COPY if ROOT_COPY.exists() else Path(__file__).resolve()
        try:
            r = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-I", str(script), what],
                               input=json.dumps(data or {}), capture_output=True, text=True, timeout=40)
            if r.returncode and "password" in r.stderr:
                raise WifiError("The Pi wants a password for this. Run the installer again to fix it")
            out = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise WifiError("The Pi couldn't change its Wi-Fi settings") from None
        if out.get("error"):
            raise WifiError(out["error"])
        return out.get("result")

    def saved(self):
        try:
            return saved()
        except (OSError, subprocess.SubprocessError):
            raise WifiError("The Pi's Wi-Fi didn't answer. Try again in a moment") from None

    def scan(self):
        return self._root("scan")

    def add(self, ssid, password):
        check(ssid, password)
        self._root("add", {"ssid": ssid, "password": password})

    def remove(self, uid):
        self._root("remove", {"id": uid})


class SimWifi:
    """For the simulator: made-up networks, kept in memory. Nothing on this computer is touched."""
    def __init__(self):
        self.nets = [{"id": "sim-home", "ssid": "Home Wi-Fi", "current": True}]
        self.n = 0

    def saved(self):
        return [dict(n) for n in self.nets]

    def scan(self):
        return [{"ssid": "Garden", "signal": 64, "secure": True},
                {"ssid": "Campsite free", "signal": 21, "secure": False}]

    def add(self, ssid, password):
        check(ssid, password)
        if any(n["ssid"] == ssid and n["current"] for n in self.nets):
            raise WifiError("The rig is on that network now, so it's already saved")
        self.n += 1
        self.nets = [n for n in self.nets if n["ssid"] != ssid] + [{"id": f"sim-{self.n}", "ssid": ssid, "current": False}]

    def remove(self, uid):
        n = next((n for n in self.nets if n["id"] == uid), None)
        if n is None:
            raise WifiError("That network isn't saved any more")
        if n["current"]:
            raise WifiError("The rig is on that network now, so it can't be removed from here")
        self.nets.remove(n)


def main(what, stdin=sys.stdin) -> dict:
    try:
        d = json.loads(stdin.read() or "{}")
        if what == "add":
            return {"result": root_add(d.get("ssid"), d.get("password", ""))}
        if what == "remove":
            return {"result": root_remove(d.get("id"))}
        if what == "scan":
            return {"result": root_scan()}
        return {"error": "Unknown command"}
    except WifiError as e:
        return {"error": str(e)}
    except Exception as e:                      # the kind of error only: its text could hold what was typed
        return {"error": f"The Pi couldn't change its Wi-Fi settings ({type(e).__name__})"}


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1] if len(sys.argv) > 1 else "")))
