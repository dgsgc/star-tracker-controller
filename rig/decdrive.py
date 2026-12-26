"""Which DEC drive the rig has.

The rig talks to DEC through one small interface, whatever moves it:
    move(steps) -> steps actually made (blocking), stop(), set_inhibit(on), close(),
    position, moving, backlash_steps, max_steps

  - NoDec:   no DEC motor. Dithers are RA-only; the filter test is off.
  - DecMotor (rig/decmotor.py): a stepper on the DEC slow-motion.

DRIVES lists the names used in Settings.dec_drive.
"""
from __future__ import annotations

DRIVES = ("none", "stepper")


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


def make_dec(drive: str, backend, backlash_steps: int = 0):
    if drive == "stepper":
        from .decmotor import DecMotor
        return DecMotor(backend, backlash_steps=backlash_steps)
    return NoDec()
