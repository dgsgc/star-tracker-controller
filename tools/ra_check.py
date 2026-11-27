#!/usr/bin/env python3
"""Check the RA optos and ST-4 lines with the camera, indoors or by day: no meter or stars needed.

With tracking on, the mount turns RA at the sidereal rate, so a room scene drifts slowly across the frame.
A guide pulse changes that rate for its length: RA+ to about 1.5x (more drift), RA- to about 0.5x (less).
Sequence, each interval T seconds:
    frame 0, wait T (no pulse), frame 1          -> drift from tracking alone
    pulse RA+ for T, frame 2                     -> drift + RA+ effect
    pulse RA- for T, frame 3                     -> drift + RA- effect
Each opto works if its effect is about guide_rate x 15.04"/s x T in size; RA+ should point the same way
as the tracking drift and RA- the opposite way (if not, the RA+ and RA- leads are swapped).

Needs: mount on, tracking, ST-4 lead plugged in; camera on the Pi's USB, lens cap off, focused on a
detailed scene. Stop the rig page first (it owns the camera and the GPIO):  sudo systemctl stop rig

Usage:  python3 ra_check.py [T_S=30] [EXPOSURE_S=0.3] [FOCAL_MM=50] [GUIDE_RATE=0.5]
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rig.camera import Camera  # noqa: E402
from rig.gpio import LgpioBackend  # noqa: E402
from rig.measure import image_shift  # noqa: E402
from rig.st4 import St4  # noqa: E402

SIDEREAL = 15.04


def main():
    t = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    expo = float(sys.argv[2]) if len(sys.argv) > 2 else 0.3
    focal = float(sys.argv[3]) if len(sys.argv) > 3 else 50.0
    rate = float(sys.argv[4]) if len(sys.argv) > 4 else 0.5
    arcsec_per_px = 206.265 * (4.3 * 5184 / 1920) / focal   # S2 JPEG pixels
    expect_px = rate * SIDEREAL * t / arcsec_per_px

    cam = Camera()
    cam.connect()
    backend = LgpioBackend()
    st4 = St4(backend)
    frames = []

    def frame(label):
        exp = cam.expose(expo)
        if not exp.ok:
            raise SystemExit(f"exposure failed: {exp.error}")
        frames.append(cam.download(*exp.jpeg))
        print(f"  {label}: {exp.jpeg[1]}", flush=True)

    try:
        print(f"Intervals of {t:g} s; exposures {expo:g} s; expect about {expect_px:.1f} px per pulse", flush=True)
        frame("frame 0")
        time.sleep(t)
        frame("frame 1 (tracking only)")
        for plus, name in ((True, "RA+"), (False, "RA-")):
            r = st4.pulse(plus, int(t * 1000))
            if getattr(r, "name", r) != "OK":
                raise SystemExit(f"{name} pulse refused: {r}")
            st4.wait(timeout=t + 5)
            frame(f"frame after {name}")
    finally:
        st4.close()
        backend.close()
        cam.close()

    (dx0, dy0, q0), (dx1, dy1, q1), (dx2, dy2, q2) = [image_shift(frames[i], frames[i + 1]) for i in range(3)]
    print(f"\n  tracking only: dx {dx0:+7.2f}  dy {dy0:+7.2f} px  (match {q0:.0f})")
    print(f"  with RA+     : dx {dx1:+7.2f}  dy {dy1:+7.2f} px  (match {q1:.0f})")
    print(f"  with RA-     : dx {dx2:+7.2f}  dy {dy2:+7.2f} px  (match {q2:.0f})")
    if min(q0, q1, q2) < 8:
        print("WARNING: weak match; check focus, exposure and that the scene has detail")
    drift = math.hypot(dx0, dy0)
    for name, (dx, dy) in (("RA+", (dx1 - dx0, dy1 - dy0)), ("RA-", (dx2 - dx0, dy2 - dy0))):
        size = math.hypot(dx, dy)
        along = (dx * dx0 + dy * dy0) / drift if drift > 0.5 else float("nan")
        way = "with" if along > 0 else "against"
        # Relative to the tracking drift (= 1x sidereal), so a close scene's parallax cancels out.
        rel = size / drift if drift > 0.5 else float("nan")
        right_way = (along > 0) == (name == "RA+")
        ok = right_way and 0.15 < rel < 1.0
        print(f"{name}: moved {size:.1f} px = {rel:.2f}x the tracking drift (about {rel:.2f}x sidereal), "
              f"{way} it -> {'works' if ok else 'CHECK'}")
    print(f"Expected: RA+ with the drift, RA- against it, each about {rate:g}x the tracking drift "
          f"(about {expect_px:.0f} px for distant scenes; more for close ones).")
    print("Keep the camera pointing well away from the polar axis, or RA mostly rotates the picture.")


if __name__ == "__main__":
    main()
