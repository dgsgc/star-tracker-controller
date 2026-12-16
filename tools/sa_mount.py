#!/usr/bin/env python3
"""Bench tool: talk to the Star Adventurer's motor controller over its mini-USB serial port.

Runs on the Mac or the Pi (standard library only). Read-only unless --move is given.

  python3 tools/sa_mount.py ports                       list likely serial ports
  python3 tools/sa_mount.py probe [--port P] [--baud B]  read version, counts, timer, position, status (no moves)
  python3 tools/sa_mount.py status [--port P]           status and position
  python3 tools/sa_mount.py watch SECONDS [--port P]    measure the RA speed from the position (no moves)
  python3 tools/sa_mount.py stop --move                 stop the motor
  python3 tools/sa_mount.py track RATE [--backward] --move   track at RATE × sidereal (1 = stars), then measure it
  python3 tools/sa_mount.py slew DEGREES [--rate 12] --move  turn RA by DEGREES (+ forward), then track at 1×
  python3 tools/sa_mount.py fast DEGREES --move               turn RA by DEGREES at --rate (72× on the Advanced firmware, its top is ~74×; max 12× on Standard), then stop

Bench order: probe at 115200, then 9600 if nothing answers. Only after a clean probe: stop, track 1, watch.
Leave the mount's dial on the star symbol, nothing on the head that can catch.
"""
from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rig.swmount import MountError, SerialPort, StarAdventurer  # noqa: E402

PATTERNS = ["/dev/cu.usbserial*", "/dev/cu.PL2303*", "/dev/cu.usbmodem*", "/dev/ttyUSB*", "/dev/ttyACM*"]


def ports() -> list[str]:
    found = []
    for p in PATTERNS:
        found += sorted(glob.glob(p))
    return found


def pick_port(arg: str | None) -> str:
    if arg:
        return arg
    found = [p for p in ports() if "usbserial" in p or "PL2303" in p or "ttyUSB" in p] or ports()
    if not found:
        sys.exit("No serial port found. Is the mount plugged in and switched on? (try: ports)")
    if len(found) > 1:
        print(f"Several ports {found}; using {found[0]} (choose with --port)")
    return found[0]


def open_mount(a, allow_moves=False) -> StarAdventurer:
    port = SerialPort(pick_port(a.port), baud=a.baud)
    return StarAdventurer(port, allow_moves=allow_moves)


def show_status(m: StarAdventurer):
    st = m.status()
    print(f"  status: {'running' if st.running else 'stopped'}, {'backward' if st.backward else 'forward'}, "
          f"{'slew/track' if st.slew else 'goto'} mode, {'high' if st.high_speed else 'low'} speed, "
          f"{'initialised' if st.initialised else 'not initialised'}")
    print(f"  position: {m.position():+d} counts ({m.position_deg():+.4f}°) from the power-up position")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["ports", "probe", "status", "watch", "stop", "track", "slew", "fast"])
    ap.add_argument("value", nargs="?", type=float)
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--backward", action="store_true")
    ap.add_argument("--rate", type=float, default=12.0)
    ap.add_argument("--move", action="store_true", help="allow commands that move the mount")
    a = ap.parse_args()

    if a.command == "ports":
        print("\n".join(ports()) or "none")
        return
    moving = a.command in ("stop", "track", "slew", "fast")
    if moving and not a.move:
        sys.exit(f"'{a.command}' moves the mount: add --move to confirm.")
    m = open_mount(a, allow_moves=moving)
    try:
        info = m.read_info()
        print(f"Motor controller {info.version}, mount code 0x{info.mount_code:02X}"
              f"{' (Star Adventurer)' if info.mount_code == 0x0A else ''}")
        if a.command == "probe":
            print(f"  counts per rev {info.counts_per_rev} ({info.arcsec_per_count:.3f}″ per count), "
                  f"timer {info.timer_freq} Hz, high-speed ratio {info.high_speed_ratio}")
            p1, _ = m.period_for(1.0)
            print(f"  sidereal step period would be {p1}")
            show_status(m)
        elif a.command == "status":
            show_status(m)
        elif a.command == "watch":
            secs = a.value or 30
            st = m.status()
            measured = m.check_rate(1.0, False, secs, tolerance=1e9)
            print(f"  over {secs:.0f} s: {measured:+.3f}× sidereal ({'running' if st.running else 'stopped'})")
        elif a.command == "stop":
            m.stop()
            show_status(m)
        elif a.command == "track":
            rate = a.value or 1.0
            m.track(rate, backward=a.backward)
            measured = m.check_rate(rate, a.backward, 20)
            print(f"  tracking: measured {measured:+.3f}× sidereal")
            show_status(m)
        elif a.command == "slew":
            if a.value is None:
                sys.exit("slew needs DEGREES")
            moved = m.slew_by(a.value, rate=a.rate)
            print(f"  moved {moved * 360.0 / info.counts_per_rev:+.3f}°, now tracking at 1×")
            show_status(m)
        elif a.command == "fast":
            if a.value is None:
                sys.exit("fast needs DEGREES")
            m.ask("F")
            rate = a.rate if a.rate != 12.0 else 72.0
            moved = m.fast_by(a.value, rate=rate)
            print(f"  moved {moved * 360.0 / info.counts_per_rev:+.3f}° at {min(rate, m.max_low_rate()):.0f}×, now stopped"
                  f" (mount's own count {m.raw_position() * 360.0 / info.counts_per_rev:+.2f}°)")
            show_status(m)
    except MountError as e:
        sys.exit(f"Mount: {e}")
    finally:
        m.port.close()


if __name__ == "__main__":
    main()
