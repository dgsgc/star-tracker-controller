"""DEC drives other than the stepper motor (rig/decmotor.py).

The rig talks to DEC through one small interface, whatever moves it:
    move(steps) -> steps actually made (blocking), stop(), set_inhibit(on), close(),
    position, moving, backlash_steps, max_steps

  - NoDec:   the mount has no DEC drive (Star Adventurer 2i, SkyGuider Pro and most trackers).
             Dithers are RA-only; the filter test is off.
  - St4Dec:  DEC through the mount's ST-4 port (mounts that guide in DEC, such as the Star Adventurer GTi).
             One "step" is one millisecond of guide pulse, so dithering plans in milliseconds.
  - DecMotor (rig/decmotor.py): a stepper on the DEC slow-motion, for mounts with a manual DEC axis.

DRIVES lists the names used in Settings.dec_drive.
"""
from __future__ import annotations

import time

from .st4 import St4

DRIVES = ("none", "st4", "stepper")

# ST-4 DEC pins (BCM): DEC+ (north) GPIO22 (header 15), DEC- (south) GPIO5 (header 29)
DEC_PLUS_PIN, DEC_MINUS_PIN = 22, 5


class NoDec:
    position = 0
    moving = False
    backlash_steps = 0
    max_steps = 0

    def move(self, steps: int) -> int:
        return 0

    def stop(self):
        pass

    def set_inhibit(self, on: bool):
        pass

    def close(self):
        pass


class St4Dec:
    """DEC guide pulses on the ST-4 port. move(+n) pulses DEC+ (north) for n ms; move(-n) DEC- for n ms.
    Blocks until the pulse ends, like the stepper. Same safety rules as RA: refused while the shutter is open,
    refused (not shortened) if longer than max_pulse_ms."""

    def __init__(self, backend, plus: int = DEC_PLUS_PIN, minus: int = DEC_MINUS_PIN, max_pulse_ms: int = 30000,
                 clock=time.monotonic, sleep=time.sleep):
        self._st4 = St4(backend, ra_plus=plus, ra_minus=minus, max_pulse_ms=max_pulse_ms, clock=clock)
        self.max_steps = max_pulse_ms
        self.backlash_steps = 0
        self.position = 0
        self._sleep = sleep

    @property
    def moving(self) -> bool:
        return self._st4.pulsing

    def move(self, steps: int) -> int:
        if steps == 0:
            return 0
        r = self._st4.pulse(steps > 0, abs(int(steps)))
        if getattr(r, "name", r) != "OK":
            return 0
        self._st4.wait(timeout=abs(steps) / 1000.0 + 5.0)
        self.position += int(steps)
        return int(steps)

    def stop(self):
        self._st4.stop()

    def set_inhibit(self, on: bool):
        self._st4.set_inhibit(on)

    def close(self):
        self._st4.close()


def make_dec(drive: str, backend, backlash_steps: int = 0):
    if drive == "stepper":
        from .decmotor import DecMotor
        return DecMotor(backend, backlash_steps=backlash_steps)
    if drive == "st4":
        return St4Dec(backend)
    return NoDec()
