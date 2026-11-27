#!/usr/bin/env python3
"""Measure the DEC motor's backlash and scale with the camera, indoors or by day.

Turning DEC rotates the camera, which shifts the picture of a room the same way it shifts stars.
Sequence (half-steps, no backlash compensation):
    +STEP (take up slack), frame 0
    +STEP, frame 1      same direction: full move        -> scale
    -STEP, frame 2      reversal: loses the backlash     -> backlash
    -STEP, frame 3      same direction: full move        -> scale
    +STEP, frame 4      reversal again                   -> backlash
Needs: camera on the Pi's USB port, mode dial on B, lens cap OFF, pointed at a detailed scene a few
metres away, focused. Indoors: ISO 100, about f/8, EXPOSURE 1 s. Stop the rig page first (it owns the camera).

Usage:  python3 dec_calibrate.py [STEP_HALF_STEPS=1000] [EXPOSURE_S=1] [FOCAL_MM=50] [BACKLASH=0]
  With BACKLASH set, the motor compensates (every move ends in the + direction), so a good value
  makes the reversal moves come out the same size as the forward ones: a check of the setting.
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rig.camera import Camera  # noqa: E402
from rig.decmotor import DecMotor  # noqa: E402
from rig.gpio import LgpioBackend  # noqa: E402
from rig.measure import image_shift  # noqa: E402


def main():
    step = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    expo = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    focal = float(sys.argv[3]) if len(sys.argv) > 3 else 50.0
    backlash = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    step -= step % 2  # full-step drive moves in pairs of half-steps
    arcsec_per_px = 206.265 * (4.3 * 5184 / 1920) / focal   # S2 JPEG pixels

    cam = Camera()
    cam.connect()
    backend = LgpioBackend()
    dec = DecMotor(backend, backlash_steps=backlash, backlash_margin=150)   # full-step, 8 ms
    frames = []

    def frame(label):
        exp = cam.expose(expo)
        if not exp.ok:
            raise SystemExit(f"exposure failed: {exp.error}")
        frames.append(cam.download(*exp.jpeg))
        print(f"  {label}: {exp.jpeg[1]}")

    try:
        print(f"Moves of {step} half-steps; exposures {expo:g} s")
        for move, label in ((+step, "take up slack, frame 0"), (+step, "frame 1"), (-step, "frame 2"),
                            (-step, "frame 3"), (+step, "frame 4")):
            dec.move(move)
            time.sleep(1.0)   # let it settle
            frame(label)
    finally:
        dec.close()
        backend.close()
        cam.close()

    shifts = [image_shift(frames[i], frames[i + 1]) for i in range(4)]
    for i, (dx, dy, q) in enumerate(shifts):
        print(f"  shift {i}->{i + 1}: dx {dx:+7.2f}  dy {dy:+7.2f}  px  (match quality {q:.0f})")
    if min(q for *_, q in shifts) < 8:
        print("WARNING: weak match in at least one pair; check focus, exposure and that the scene has detail")

    # Direction of travel for + steps, from the full same-direction moves (1->... uses frame0->1 and 2->3).
    ux, uy = shifts[0][0] - shifts[2][0], shifts[0][1] - shifts[2][1]
    n = math.hypot(ux, uy)
    ux, uy = ux / n, uy / n
    along = [dx * ux + dy * uy for dx, dy, _ in shifts]
    px_per_step = (abs(along[0]) + abs(along[2])) / (2 * step)
    lost = [step - abs(along[1]) / px_per_step, step - abs(along[3]) / px_per_step]
    measured = sum(lost) / 2
    print(f"\nScale: {px_per_step * 1000:.3f} px per 1000 half-steps = "
          f"{px_per_step * arcsec_per_px:.4f} arcsec per half-step at {focal:g} mm")
    print(f"       one DEC knob turn (3 motor turns) = {px_per_step * 12228 * arcsec_per_px / 3600:.2f} deg")
    if backlash:
        print(f"With compensation of {backlash}: reversal moves lost {lost[0]:.0f} and {lost[1]:.0f} half-steps "
              f"(near 0 = the setting is right)")
    else:
        print(f"Backlash: {lost[0]:.0f} half-steps (+ to -), {lost[1]:.0f} (- to +); use about {measured:.0f}")


if __name__ == "__main__":
    main()
