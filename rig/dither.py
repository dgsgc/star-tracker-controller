"""Bounded random 2D dither planner (pure logic, no hardware).

Port of the ESP32 guider's Dither.h, extended from RA-only to RA + DEC.

The planner tracks the current offset from "home" (where the panel or run started) in pixels,
as (ra_px, dec_px). Each dither picks a random target inside a circle of radius max_px that is at
least min_step_px away from the current offset, then moves by the difference:
  - RA by a timed move at the guide rate (RA+ increases ra_px, RA- decreases it), capped at max_pulse_ms
  - DEC by stepper steps (positive steps increase dec_px when dec_arcsec_per_step > 0;
    a negative value flips the sign)
That keeps the offset bounded and the directions mixed instead of walking off.

With dec_arcsec_per_step == 0 the DEC axis is off and it behaves like the original 1D planner.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


def arcsec_per_pixel(pixel_um: float, focal_mm: float) -> float:
    return 206.265 * pixel_um / focal_mm if focal_mm > 0 else 0.0


@dataclass
class Plan:
    valid: bool = False          # False = nothing to do (bad settings or a zero move)
    ra_plus: bool = True         # True = RA+, False = RA-
    pulse_ms: int = 0            # 0 = no RA pulse
    dec_steps: int = 0           # signed motor half-steps; 0 = no DEC move
    target_px: tuple = (0.0, 0.0)
    moved_px: tuple = (0.0, 0.0)  # what the pulse and steps will actually move (after clamping/rounding)
    clamped: bool = False        # RA pulse was cut to max_pulse_ms


@dataclass
class Rates:
    arcsec_per_px: float          # image scale
    ra_plus: float                # arcsec per second of RA+ pulse
    ra_minus: float               # arcsec per second of RA- pulse
    dec_arcsec_per_step: float = 0.0  # 0 = DEC disabled; sign = which way + steps move dec_px
    max_pulse_ms: int = 30000
    min_pulse_ms: int = 20        # shorter pulses are skipped (the mount may ignore them)


class DitherPlanner:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.offset = (0.0, 0.0)

    def reset(self):
        self.offset = (0.0, 0.0)

    def _pick_target(self, max_px: float, min_step_px: float, two_d: bool):
        ox, oy = self.offset
        if not two_d:
            # Original 1D rule: targets in [-max, ox-min] or [ox+min, +max].
            lo1, hi1 = -max_px, ox - min_step_px
            lo2, hi2 = ox + min_step_px, max_px
            len1, len2 = max(hi1 - lo1, 0.0), max(hi2 - lo2, 0.0)
            if len1 + len2 <= 0:
                return (-max_px if ox > 0 else max_px, oy)
            u = self.rng.random() * (len1 + len2)
            return (lo1 + u if u < len1 else lo2 + (u - len1), oy)

        # 2D: uniform in the disc, rejecting points closer than min_step to the current offset.
        for _ in range(500):
            r = max_px * math.sqrt(self.rng.random())
            a = self.rng.random() * 2 * math.pi
            tx, ty = r * math.cos(a), r * math.sin(a)
            if math.hypot(tx - ox, ty - oy) >= min_step_px:
                return (tx, ty)
        # Can't meet the min step inside the disc: jump to the opposite edge.
        d = math.hypot(ox, oy)
        if d == 0:
            return (max_px, 0.0)
        return (-ox / d * max_px, -oy / d * max_px)

    def plan(self, max_px: float, min_step_px: float, rates: Rates) -> Plan:
        p = Plan()
        if max_px <= 0 or rates.arcsec_per_px <= 0 or rates.ra_plus <= 0 or rates.ra_minus <= 0:
            return p
        min_step_px = max(min_step_px, 0.0)
        two_d = rates.dec_arcsec_per_step != 0
        tx, ty = self._pick_target(max_px, min_step_px, two_d)
        dx, dy = tx - self.offset[0], ty - self.offset[1]

        # RA pulse
        moved_x = 0.0
        if dx != 0:
            p.ra_plus = dx > 0
            rate = rates.ra_plus if p.ra_plus else rates.ra_minus
            ms = round(abs(dx) * rates.arcsec_per_px / rate * 1000.0)
            if ms > rates.max_pulse_ms:
                ms, p.clamped = rates.max_pulse_ms, True
            if ms < rates.min_pulse_ms:
                ms = 0
            p.pulse_ms = int(ms)
            moved = (ms / 1000.0) * rate / rates.arcsec_per_px
            moved_x = moved if p.ra_plus else -moved

        # DEC steps
        moved_y = 0.0
        if two_d and dy != 0:
            steps = round(dy * rates.arcsec_per_px / rates.dec_arcsec_per_step)
            p.dec_steps = int(steps)
            moved_y = steps * rates.dec_arcsec_per_step / rates.arcsec_per_px

        if p.pulse_ms == 0 and p.dec_steps == 0:
            return p
        p.valid = True
        p.target_px = (tx, ty)
        p.moved_px = (moved_x, moved_y)
        return p

    def apply(self, p: Plan, ra_done: bool = True, dec_steps_done: int | None = None):
        """Call once the moves have been made. ra_done=False if the RA pulse was refused;
        dec_steps_done = the half-steps the motor actually made (None = as planned)."""
        if not p.valid:
            return
        ox, oy = self.offset
        dy = p.moved_px[1]
        if dec_steps_done is not None and p.dec_steps:
            dy *= dec_steps_done / p.dec_steps
        self.offset = (ox + (p.moved_px[0] if ra_done else 0.0), oy + dy)
