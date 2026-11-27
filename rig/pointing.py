"""Push-to: point the camera at a mosaic panel by hand, with plate solves telling you how far to go.

Trackers have no go-to, so for each panel:
  goto   -> picks the panel and takes + solves a frame
  update -> one more frame after you've moved (loosen the RA clutch / DEC lock, move, lock)
  live   -> keeps solving while you move
  stop   -> ends live mode
The solve gives where the camera points (J2000, the same frame as the planner's panel centres), and
offsets() turns the difference into "turn RA x deg east/west" and "turn DEC y deg north/south". RA is
given as the angle to turn the RA axis (which is the RA difference itself, whatever the Dec).

Camera angle: if the plan says which way the camera should be turned (the planner's angle, ASIAIR
convention: the frame's top points to position angle 180 - angle), each solve's roll is compared with it.
The solver's roll is the angle of north counter-clockwise from the image's up, so the camera's angle in the
same convention is roll + 180. More than ANGLE_TOLERANCE_DEG out (ignoring a 180 deg flip, which covers the
same sky) gives a warning, because the panels may not overlap as planned.

Simulation: a pretend mount starts well off the panel, and each frame it closes most of the gap, as if
you'd moved it, so the flow can be tried by day.
"""
from __future__ import annotations

import math
import threading
import time

D2R = math.pi / 180
ANGLE_TOLERANCE_DEG = 10.0


def camera_angle(roll_deg: float) -> float:
    """The camera's angle as the planner and ASIAIR give it, from the solver's roll."""
    return (roll_deg + 180.0) % 360.0


def angle_gap(a: float, b: float) -> float:
    """How far apart two camera angles are, ignoring a 180 deg flip: 0..90."""
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def separation(ra1, dec1, ra2, dec2) -> float:
    d1, d2, da = dec1 * D2R, dec2 * D2R, (ra2 - ra1) * D2R
    a = math.sin((d2 - d1) / 2) ** 2 + math.cos(d1) * math.cos(d2) * math.sin(da / 2) ** 2
    return 2 * math.asin(min(1.0, math.sqrt(a))) / D2R


def on_target_deg(fov_width_deg: float) -> float:
    """How close counts as 'on the panel': 4% of the field (1 deg at 50 mm), at least 0.25 deg.
    Mosaic overlap is far bigger than this, so the panels still join."""
    return max(0.25, 0.04 * fov_width_deg)


def offsets(cur_ra, cur_dec, tgt_ra, tgt_dec, tolerance_deg=1.0) -> dict:
    """What to move to get from where the camera points to the panel centre."""
    d_ra = ((tgt_ra - cur_ra + 540.0) % 360.0) - 180.0      # + = panel is east (higher RA)
    d_dec = tgt_dec - cur_dec                               # + = panel is north
    sep = separation(cur_ra, cur_dec, tgt_ra, tgt_dec)
    on = sep <= tolerance_deg
    ra_h = abs(d_ra) / 15.0
    ra_txt = (f"RA: turn {abs(d_ra):.1f}° {'east' if d_ra > 0 else 'west'} "
              f"({int(ra_h)}h {round(ra_h % 1 * 60):02d}m)")
    dec_txt = f"DEC: turn {abs(d_dec):.1f}° {'north' if d_dec > 0 else 'south'}"
    small = 0.5 * tolerance_deg
    advice = [ra_txt if not on and abs(d_ra) * math.cos(tgt_dec * D2R) > small else "RA: on target",
              dec_txt if not on and abs(d_dec) > small else "DEC: on target"]
    return {"ra_deg": round(d_ra, 2), "dec_deg": round(d_dec, 2), "sep_deg": round(sep, 2),
            "on_target": on, "advice": advice}


class SimPointer:
    """A pretend mount pointing 18 deg west and 7 deg south of the panel; each frame it closes 60% of
    the gap (you moving it), so it lands on the panel in a few frames."""

    def __init__(self, ra, dec, angle=None):
        self.ra, self.dec = (ra - 18.0) % 360.0, max(-89.0, dec - 7.0)
        self.roll = ((angle if angle is not None else 90.0) - 180.0) % 360.0   # camera as the plan has it

    def move_towards(self, ra, dec, fraction=0.6):
        d_ra = ((ra - self.ra + 540.0) % 360.0) - 180.0
        self.ra = (self.ra + d_ra * fraction) % 360.0
        self.dec += (dec - self.dec) * fraction


class PointingSession:
    def __init__(self, camera, settings, log, sim: bool, solver=None, is_busy=lambda: False,
                 fov_width_deg=lambda: 25.0):
        self.camera, self.s, self.log, self.sim, self.solver = camera, settings, log, sim, solver
        self.is_busy = is_busy
        self.fov_width_deg = fov_width_deg
        self.before_frame = None        # e.g. switch the camera to the alignment ISO
        self._stop = threading.Event()
        self._thread = None
        self.sim_ptr = None
        self.state = "idle"          # idle | capturing | live | pointed
        self.target = None           # {plan_id, index, name, ra, dec}
        self.result = None
        self.solve = None
        self.message = ""
        self.frames = 0

    @property
    def active(self) -> bool:
        return self.state in ("capturing", "live")

    def _measure(self):
        """Where the camera points: (ra, dec) or None (message set)."""
        if self.sim:
            time.sleep(1.0)
            if self.frames:                                  # you moved it since the last frame
                self.sim_ptr.move_towards(self.target["ra"], self.target["dec"])
            self.solve = {"ra": round(self.sim_ptr.ra, 3), "dec": round(self.sim_ptr.dec, 3),
                          "roll": round(self.sim_ptr.roll, 1), "matches": 0, "seconds": 1.0}
            return self.sim_ptr.ra, self.sim_ptr.dec
        if self.before_frame:
            try:
                self.before_frame()
            except Exception as e:
                self.message = f"Couldn't set the camera for pointing: {e}"
                return None
        exp = self.camera.expose(self.s.pa_exposure_s)
        if not exp.ok:
            self.message = exp.error or "Exposure failed"
            return None
        sol = self.solver.solve(self.camera.download(*exp.jpeg), self.s.focal_mm,
                                 self.s.sensor_width_mm())
        if sol is None:
            self.message = ("No plate solve: check the lens cap, focus and cloud, and point 20°+ above the "
                            "horizon; or try a longer alignment exposure")
            return None
        self.solve = {"ra": round(sol.ra_deg, 3), "dec": round(sol.dec_deg, 3), "roll": round(sol.roll_deg, 1),
                      "matches": sol.matches, "seconds": round(sol.seconds, 1)}
        return sol.ra_deg, sol.dec_deg

    def _frame(self) -> bool:
        pos = self._measure()
        if pos is None:
            self.log(f"Pointing: {self.message}")
            return False
        self.frames += 1
        t = self.target
        self.result = offsets(pos[0], pos[1], t["ra"], t["dec"], on_target_deg(self.fov_width_deg()))
        self.result.update(self._angle_check(t.get("angle")))
        if self.result["on_target"]:
            self.message = f"On {t['name']} ({self.result['sep_deg']:.1f}° off). Lock RA and DEC, then Shoot."
        else:
            self.message = f"{self.result['sep_deg']:.1f}° from {t['name']}. Move, lock, then press Update."
        if self.result.get("angle_warning"):
            self.message += " " + self.result["angle_warning"]
            self.log(f"Pointing: {self.result['angle_warning']}")
        self.log(f"Pointing: {self.result['sep_deg']:.1f}° from {t['name']} "
                 f"(RA {self.result['ra_deg']:+.1f}°, DEC {self.result['dec_deg']:+.1f}°)")
        return True

    def _angle_check(self, plan_angle) -> dict:
        roll = (self.solve or {}).get("roll")
        if roll is None:
            return {"camera_angle": None, "plan_angle": plan_angle, "angle_warning": None}
        cam = camera_angle(roll)
        warn = None
        if plan_angle is not None and angle_gap(cam, plan_angle) > ANGLE_TOLERANCE_DEG:
            warn = (f"The camera is turned {angle_gap(cam, plan_angle):.0f}° from the plan (camera {cam:.0f}°, "
                    f"plan {plan_angle:.0f}°), so the panels may not overlap: check it's level on the bracket.")
        return {"camera_angle": round(cam, 1), "plan_angle": plan_angle, "angle_warning": warn}

    def command(self, c: str, target: dict | None = None) -> str | None:
        if c == "stop":
            self._stop.set()
            if self.state == "live":
                self.state = "pointed" if self.result else "idle"
            return None
        if self.is_busy():
            return "The camera is in use (a run, polar alignment or focusing): stop it first"
        if self.active:
            return "Busy: wait for the current frame"
        if c == "goto":
            if not target:
                return "No panel chosen"
            self.target, self.result, self.solve, self.frames = target, None, None, 0
            if self.sim:
                self.sim_ptr = SimPointer(target["ra"], target["dec"], target.get("angle"))
            self._run(self._once)
        elif c == "update":
            if not self.target:
                return "Choose a panel first (Go to)"
            self._run(self._once)
        elif c == "live":
            if not self.target:
                return "Choose a panel first (Go to)"
            self._stop.clear()
            self._run(self._live)
        else:
            return f"Unknown command {c}"
        return None

    def _run(self, fn):
        self._thread = threading.Thread(target=fn, daemon=True)
        self._thread.start()

    def _once(self):
        self.state = "capturing"
        self.message = f"Taking a frame for {self.target['name']}"
        self._frame()
        self.state = "pointed" if self.result else "idle"

    def _live(self):
        self.state = "live"
        self.message = "Live: move the camera; the numbers update after each frame"
        while not self._stop.is_set():
            if not self._frame():
                time.sleep(1.0)
        self.state = "pointed" if self.result else "idle"

    def status(self) -> dict:
        return {"state": self.state, "target": self.target, "result": self.result, "solve": self.solve,
                "message": self.message, "frames": self.frames}
