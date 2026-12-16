"""DEC slow-motion motor: 28BYJ-48 on a ULN2003 board, driven through a GT2 belt.

Rules:
  - coils off when created, after every move, on stop and on close (no heat, no vibration while exposing)
  - inhibit (set while the shutter is open) refuses moves and stops a running one
  - backlash: every move finishes in the same direction (approach_dir). A move the other way goes
    past the target by backlash_steps + margin and comes back, so the gears end loaded the same way.
  - moves larger than max_steps are refused
Full-step drive (two coils on) by default: the bench test on 18 Nov 2026 showed half-step lacks torque.

Pins (BCM): IN1 GPIO23 (header 16), IN2 GPIO24 (18), IN3 GPIO25 (22), IN4 GPIO12 (32).
Step counts are in half-steps (about 4,076 per motor turn) in both modes.
"""
from __future__ import annotations

import threading
import time

HALF_STEP = (
    (1, 0, 0, 0), (1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0),
    (0, 0, 1, 0), (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1),
)
HALF_STEPS_PER_TURN = 4076


class DecMotor:
    def __init__(self, backend, pins=(23, 24, 25, 12), full_step: bool = True, step_delay_s: float = 0.008,
                 backlash_steps: int = 0, backlash_margin: int = 150, approach_dir: int = 1,
                 max_steps: int = 40000, sleep=time.sleep):
        self._b = backend
        self.pins = pins
        self.full_step = full_step
        self.step_delay_s = step_delay_s
        self.backlash_steps = backlash_steps
        self.backlash_margin = backlash_margin
        self.approach_dir = 1 if approach_dir >= 0 else -1
        self.max_steps = max_steps
        self._sleep = sleep
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._inhibit = False
        self._phase = 1 if full_step else 0   # odd phases have two coils on
        self.position = 0                     # half-steps commanded since start (not counting backlash)
        self.moving = False
        self.on_moved = None                  # called with position after each move (rig.home keeps DEC from home)
        for p in pins:
            backend.claim_output(p)
        self._coils_off()

    def _coils_off(self):
        for p in self.pins:
            self._b.write(p, 0)

    def _drive(self, half_steps: int) -> int:
        """Raw move, ignoring backlash. Returns half-steps actually made."""
        stride = 2 if self.full_step else 1
        direction = 1 if half_steps >= 0 else -1
        done = 0
        for _ in range(abs(half_steps) // stride):
            if self._stop.is_set():
                break
            self._phase = (self._phase + direction * stride) % 8
            for p, level in zip(self.pins, HALF_STEP[self._phase]):
                self._b.write(p, level)
            done += stride
            self._sleep(self.step_delay_s)
        return done * direction

    def move(self, half_steps: int, delay_s: float | None = None) -> int:
        """Blocking move with backlash handling. Returns the net half-steps moved (0 if refused).
        delay_s: time per step for this move only (Go to uses a faster one than dithers)."""
        if half_steps == 0:
            return 0
        if abs(half_steps) > self.max_steps or self._inhibit:
            return 0
        with self._lock:
            self._stop.clear()
            self.moving = True
            normal = self.step_delay_s
            if delay_s:
                self.step_delay_s = delay_s
            try:
                if (1 if half_steps > 0 else -1) == self.approach_dir or self.backlash_steps == 0:
                    moved = self._drive(half_steps)
                else:
                    extra = (self.backlash_steps + self.backlash_margin) * self.approach_dir
                    a = self._drive(half_steps - extra)       # overshoot the wrong way
                    b = self._drive(extra) if not self._stop.is_set() else 0  # come back in approach_dir
                    moved = a + b
            finally:
                self.step_delay_s = normal
                self._coils_off()
                self.moving = False
            self.position += moved
            if self.on_moved and moved:
                try:
                    self.on_moved(self.position)
                except Exception:
                    pass
            return moved

    def stop(self):
        self._stop.set()

    def set_inhibit(self, on: bool):
        self._inhibit = on
        if on:
            self._stop.set()

    def close(self):
        self._stop.set()
        with self._lock:
            self._coils_off()


def half_steps_for(deg: float, arcsec_per_step: float) -> int:
    """DEC half-steps for a move of `deg` degrees, signed so positive degrees go the way positive
    calibration says (arcsec_per_step < 0 flips it). An even count: in full-step drive the motor moves two
    half-steps at a time, so an odd count would always come up one short (24 Nov 2026, found in simulation)."""
    a = arcsec_per_step
    return int(round(deg * 3600 / abs(a) / 2)) * 2 * (1 if a > 0 else -1)


def move_chunked(motor, half_steps: int, delay_s: float | None = None) -> int:
    """Move in chunks the motor accepts (max_steps each). Returns the half-steps actually made; stops early
    if a chunk comes up short (Stop, inhibit)."""
    made = 0
    limit = max(2, int(getattr(motor, "max_steps", 40000)) // 2 * 2)
    left = half_steps
    while left:
        chunk = max(-limit, min(limit, left))
        got = motor.move(chunk, delay_s) if delay_s else motor.move(chunk)
        made += got
        if got != chunk:
            break
        left -= chunk
    return made
