#!/usr/bin/env python3
"""Bench test for the DEC motor: 28BYJ-48 on a ULN2003 board.

Wiring (BCM / header pin): IN1 GPIO23 (16), IN2 GPIO24 (18), IN3 GPIO25 (22), IN4 GPIO12 (32).
Half-step drive; about 4,076 half-steps per motor output turn.

Usage:  python3 motor_test.py STEPS [DELAY_MS] [half|full]
  STEPS     half-steps to move; negative = the other direction
  DELAY_MS  time per drive step (default 3 ms). Below about 1.5 ms the motor may stall.
  half|full half = half-step drive (default, smoother); full = two coils always on (more torque).
            In full mode each drive step moves two half-steps.

The coils are always switched off at the end, even on Ctrl-C or an error.
"""
import os
import sys
import time

import lgpio

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rig.gpio import open_header_chip  # noqa: E402

PINS = (23, 24, 25, 12)  # IN1..IN4
HALF_STEP = (
    (1, 0, 0, 0), (1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0),
    (0, 0, 1, 0), (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1),
)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    steps = int(sys.argv[1])
    delay = (float(sys.argv[2]) if len(sys.argv) > 2 else 3.0) / 1000.0
    full = len(sys.argv) > 3 and sys.argv[3] == "full"
    if delay < 0.0012:
        print("Delay too short; use 1.2 ms or more.")
        return 1

    h = open_header_chip(lgpio)
    try:
        for p in PINS:
            lgpio.gpio_claim_output(h, p, 0)
        direction = 1 if steps >= 0 else -1
        stride = 2 if full else 1
        phase = 1 if full else 0  # odd phases have two coils on
        t0 = time.monotonic()
        for _ in range(abs(steps) // stride):
            phase = (phase + direction * stride) % 8
            for p, level in zip(PINS, HALF_STEP[phase]):
                lgpio.gpio_write(h, p, level)
            time.sleep(delay)
        dt = time.monotonic() - t0
        print(f"moved {steps} half-steps ({steps / 4076:+.3f} motor turns) in {dt:.1f} s")
    finally:
        for p in PINS:
            lgpio.gpio_write(h, p, 0)  # coils off
        lgpio.gpiochip_close(h)
    return 0


if __name__ == "__main__":
    sys.exit(main())
