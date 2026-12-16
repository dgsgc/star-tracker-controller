"""Where the axes are from home, kept across rig restarts, so Go to can't wind the cables up and Park can undo
every move, so nothing is left wound up at the end of the night (16 Dec 2026).

Home is where the night starts, usually the traditional one: counterweight down, camera at the pole. Set it with
"Set home here"; switching the mount on also makes its RA position home (its count starts at zero).
  - DEC: every DEC motor move (Go to, dithers, filter tests) is added up from home and saved after each move.
  - RA: the mount's own count (rig.swmount), plus the shift the driver adds to it; the shift and the RA home are
    saved, so a rig restart with the mount left on keeps them. A mount that was switched off and on starts again
    from where it is.
Go to refuses moves that would end more than limit_deg (180) from home on either axis.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path


class Home:
    def __init__(self, path: Path | None, arcsec_per_step=lambda: 0.0, log=print):
        self.path = Path(path) if path else None
        self.arcsec_per_step = arcsec_per_step
        self.log = log
        self._lock = threading.Lock()
        self.dec_base = 0            # DEC half-steps from home when the motor's own count was zero
        self.dec_pos = 0             # the motor's own count (half-steps since the rig started)
        self.ra_home_deg = 0.0       # mount position (from power-on, shift removed) that is home
        self.ra_shift = None         # the driver's count shift, for a rig restart with the mount left on
        if self.path and self.path.exists():
            try:
                d = json.loads(self.path.read_text())
                self.dec_base = int(d.get("dec_half_steps", 0))
                self.ra_home_deg = float(d.get("ra_home_deg", 0.0))
                self.ra_shift = d.get("ra_count_shift")
            except Exception as e:
                self.log(f"Home: couldn't read {self.path} ({e}); home is where things are now")

    # ---- DEC
    def dec_moved(self, motor_position: int):
        """DecMotor.on_moved: the motor's count after a move."""
        self.dec_pos = motor_position
        self.save()

    @property
    def dec_half_steps(self) -> int:
        return self.dec_base + self.dec_pos

    def dec_deg(self) -> float:
        return self.dec_half_steps * float(self.arcsec_per_step() or 0.0) / 3600.0

    # ---- RA
    def ra_deg(self, mount_position_deg: float | None) -> float | None:
        return None if mount_position_deg is None else mount_position_deg - self.ra_home_deg

    def mount_fresh(self):
        """The mount was switched on since home was saved: its count restarted at zero, here."""
        self.ra_home_deg, self.ra_shift = 0.0, 0
        self.save()

    def shift_changed(self, shift: int):
        if shift != self.ra_shift:
            self.ra_shift = shift
            self.save()

    # ---- both
    def set_here(self, mount_position_deg: float | None):
        self.dec_base = -self.dec_pos
        if mount_position_deg is not None:
            self.ra_home_deg = mount_position_deg
        self.save()

    def save(self):
        if not self.path:
            return
        with self._lock:
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"dec_half_steps": self.dec_half_steps, "ra_home_deg": self.ra_home_deg,
                                           "ra_count_shift": self.ra_shift}))
                tmp.replace(self.path)
            except Exception as e:
                self.log(f"Home: couldn't save ({e})")
