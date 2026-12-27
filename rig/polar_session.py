"""Polar alignment session: the steps behind the phone page's Polar alignment card.

  start  -> takes and solves frame 1 (with the RA turn by motor: then turns RA and takes frame 2 itself)
  next   -> (after the user turns RA 45-90 deg by hand and locks it; the angle needn't be known; or, with
            "RA by motor in polar alignment" and the mount on USB, the mount turns RA itself first) takes
            and solves another frame; from 2 frames on, finds the RA axis from how the camera rotated
            and shows the error. Further points are optional and averaged in.
  update -> takes one frame and refreshes the error (the user turns a bolt, then presses Update)
  live   -> keeps taking and solving frames automatically while the user turns the bolts
  stop   -> ends live mode or the session

Real mode: the camera takes a short Bulb frame, the JPEG preview is plate-solved.
Simulation: a pretend mount with a known polar error stands in for camera + solver, and turning the
'bolts' in live mode is simulated by slowly correcting it, so the whole flow can be tried by day.
"""
from __future__ import annotations

import math
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np

from . import polar


class SimSky:
    """A pretend mount: true polar error 35' high and 20' west; camera 45 deg from the axis."""

    def __init__(self, site):
        self.site = site
        pole = polar.true_pole(site)
        p_alt, p_az = polar.alt_az(pole)
        self.axis = polar.from_alt_az(p_alt + 35 / 60 * polar.D2R, p_az + 20 / 60 * polar.D2R / math.cos(p_alt))
        perp = np.cross(self.axis, [0.0, 0.0, 1.0])
        perp /= np.linalg.norm(perp)
        b = _rot(perp, 45 * polar.D2R) @ self.axis
        side = np.cross(b, [0.0, 0.0, 1.0])
        side /= np.linalg.norm(side)
        self.att = np.column_stack([b, np.cross(side, b), side])

    def turn_ra(self, deg=70.0):
        self.att = _rot(self.axis, deg * polar.D2R) @ self.att

    def adjust_towards_pole(self, fraction=0.25):
        """Pretend the user turned the bolts part of the way."""
        pole = polar.true_pole(self.site)
        k = np.cross(self.axis, pole)
        ang = math.asin(min(1.0, np.linalg.norm(k))) * fraction
        if ang > 0:
            r = _rot(k, ang)
            self.axis = r @ self.axis
            self.att = r @ self.att

    def attitude(self):
        return self.att.copy()


def _rot(k, ang):
    k = np.asarray(k, dtype=float)
    k = k / np.linalg.norm(k)
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(ang) * kx + (1 - math.cos(ang)) * kx @ kx


class PolarSession:
    def __init__(self, camera, settings, log, sim: bool, solver=None, is_busy=lambda: False, ra=None):
        self.camera, self.s, self.log, self.sim = camera, settings, log, sim
        self.ra = ra                    # the mount's USB link (rig.swmount.MountLink); None: RA by hand
        self.solver = solver
        self.is_busy = is_busy
        self.before_frame = None        # e.g. switch the camera to the alignment ISO
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.sim_sky = None
        self.reset()

    def reset(self):
        self.state = "idle"
        self.points, self.atts = [], []
        self.axis = None
        self.err = None
        self.spread = 0.0
        self.message = ""
        self.problem = ""        # a headline for the page when the last photo or turn failed ("" = nothing wrong)
        self.last_solve = None
        self.live_count = 0
        self.ref_att = None      # camera orientation at the last good frame, for tracking the bolts
        self._turn_from = None   # (when the RA turn started, how long it should take in seconds)
        self.ra_by_hand = False  # the motor turn failed this session: back to turning RA by hand

    @property
    def active(self) -> bool:
        return self.state in ("capturing", "turning", "live")

    @property
    def can_retry(self) -> bool:
        """The photo after a turn failed: it can be taken again as it is (page: Try again)."""
        return (self.state == "waiting" and bool(self.points)
                and self.problem in ("Couldn't find the stars", "The photo failed"))

    @property
    def auto_ra(self) -> bool:
        if self.ra is None or not bool(getattr(self.s, "pa_ra_motor", False)) or self.ra_by_hand:
            return False
        return self.sim or self.ra.present()

    def _turn_deg(self) -> float:
        d = float(getattr(self.s, "pa_ra_turn_deg", 45.0) or 45.0)
        return math.copysign(max(10.0, abs(d)), d)

    def _turn_secs(self) -> float:
        return abs(self._turn_deg()) / (float(getattr(self.s, "goto_ra_rate", 72.0)) * 360.0 / 86164.0905)

    def _turn_text(self) -> str:
        d = self._turn_deg()
        secs = self._turn_secs()
        return f"{abs(d):.0f}° {'forward' if d > 0 else 'backward'} (about {secs / 60:.0f} min)"

    def site(self):
        return polar.Site(self.s.site_lat, self.s.site_lon)

    # ---------------- one measurement ----------------
    def _measure(self):
        """Returns the camera attitude in the horizon frame, or None (message set)."""
        if self.sim:
            time.sleep(1.0)
            self.last_solve = {"ra": None, "dec": None, "matches": 0, "seconds": 1.0}
            return self.sim_sky.attitude()
        shot = self._capture()
        return None if shot is None else self._solve_att(shot)

    def _capture(self):
        """Take a frame: (jpeg, mid-exposure time, file name), or None (message set)."""
        if self.before_frame:
            try:
                self.before_frame()
            except Exception as e:
                self.message = f"Couldn't set the camera for alignment: {e}"
                self.problem = "The photo failed"
                return None
        exp = self.camera.expose(self.s.pa_exposure_s)
        t_mid = datetime.now(timezone.utc) - timedelta(seconds=self.s.pa_exposure_s / 2)
        if not exp.ok:
            self.message = exp.error or "Exposure failed"
            self.problem = "The photo failed"
            return None
        return self.camera.download(*exp.jpeg), t_mid, exp.jpeg[1]

    def _solve_att(self, shot):
        """Plate-solve a captured frame: the camera attitude, or None (message set)."""
        jpeg, t_mid, name = shot
        sol = self.solver.solve(jpeg, self.s.focal_mm, self.s.sensor_width_mm())
        if sol is None:
            self.message = ("The photo couldn't be matched to the sky. Check for cloud, a building in the way, "
                            "the focus and the lens cap.")
            self.problem = "Couldn't find the stars"
            return None
        self.problem = ""
        self.last_solve = {"ra": round(sol.ra_deg, 3), "dec": round(sol.dec_deg, 3),
                           "matches": sol.matches, "seconds": round(sol.seconds, 1), "file": name}
        return polar.attitude_from_solve(sol.ra_deg, sol.dec_deg, sol.roll_deg, t_mid, self.site())

    # ---------------- commands ----------------
    def command(self, c: str) -> str | None:
        if c in ("start", "next", "retry", "live", "update") and self.is_busy():
            return "The camera is in use (a run, pointing or focusing): stop it first"
        if c in ("start", "next", "retry", "live", "update") and self.s.site_lat == 0 and self.s.site_lon == 0:
            return "Set your site's latitude and longitude in Settings first"
        if c == "stop":
            self._stop.set()
            if self.state == "live":
                self.state = "fitted"
                self.message = "Live adjustment stopped"
            elif self.state == "turning":
                pass                                # the turn stops at once and says so
            elif not self.active and not (self._thread is not None and self._thread.is_alive()):
                self.reset()
            return None
        if self.active or (self._thread is not None and self._thread.is_alive()):
            return "Busy: wait for the current frame"       # Done in Live: its last photo may still be coming in
        self.problem = ""
        if c == "start":
            self.reset()
            self._stop.clear()
            if self.sim:
                self.sim_sky = SimSky(self.site())
            self._run(self._start)
        elif c == "next":
            if not self.points:
                return "Press Start first"
            self._stop.clear()
            if self.auto_ra:
                self._run(self._turn_then_point)
            else:
                if self.sim:
                    self.sim_sky.turn_ra(70.0)
                self._run(self._add_point)
        elif c == "retry":                       # the last photo again, without another turn
            if not self.points:
                return "Press Start first"
            self._stop.clear()
            self._run(self._add_point)
        elif c == "update":
            if self.axis is None:
                return "Need two points first"
            self._run(self._update)
        elif c == "live":
            if self.axis is None:
                return "Need two points first"
            self._stop.clear()
            self._run(self._live)
        else:
            return f"Unknown command {c}"
        return None

    def _run(self, fn):
        self._thread = threading.Thread(target=fn, daemon=True)
        self._thread.start()

    def _start(self):
        if self.ra is not None and not self.sim:
            self.state = "capturing"
            self.message = "Checking the mount isn't tracking"
            note = self.ra.ensure_stopped()
            if note:
                self.log(f"Polar: {note}")
        if self.auto_ra and not self.sim:
            self._first_point_while_turning()
            return
        self._add_point()
        if len(self.points) == 1 and self.auto_ra and not self._stop.is_set():
            self._turn_then_point()             # hands off: point 1, the turn, point 2 in one go

    def _first_point_while_turning(self):
        """Point 1, the turn and point 2 in one go, solving frame 1 while the mount turns (saves the solve)."""
        self.state = "capturing"
        self.message = "Taking point 1"
        shot = self._capture()
        if shot is None:
            self.state = "idle"
            self.log(f"Polar: {self.message}")
            return
        result = {}
        turner = threading.Thread(target=lambda: result.update(self._turn()), daemon=True)
        turner.start()
        att = self._solve_att(shot)
        if att is None:                                      # no point 1: stop the turn, nothing to measure
            msg = self.message + " RA wasn't turned any further."
            self._stop.set()
            turner.join()
            self.state, self.message = "idle", msg
            self.log(f"Polar: {msg}")
            return
        self._add_point(att)
        self.state = "turning"
        self.message = f"Point 1 done. The mount is turning RA {self._turn_text()}. Keep clear of the camera."
        turner.join()
        if self._after_turn(result):
            self._add_point()

    def _turn(self) -> dict:
        """Turn RA (blocking). {"error": text} if it failed."""
        d = self._turn_deg()
        self._turn_from = (time.monotonic(), 1.0 if self.sim else self._turn_secs() + 4.0)   # 4 s to start and stop
        self.state = "turning"
        self.message = f"The mount is turning RA {self._turn_text()}. Keep clear of the camera."
        self.log(f"Polar: turning RA {d:+.0f}°")
        try:
            if self.sim:
                end = time.monotonic() + 1.0
                while time.monotonic() < end and not self._stop.is_set():
                    time.sleep(0.05)
                if not self._stop.is_set():
                    self.sim_sky.turn_ra(-d)
            else:
                rate = float(getattr(self.s, "goto_ra_rate", 72.0))
                got = self.ra.move_ra(d, rate=rate, abort=self._stop.is_set, track_after=False)
                self.log(f"Polar: RA turned {got:+.1f}°")
        except Exception as e:
            return {"error": str(e)}
        return {}

    def _after_turn(self, result: dict) -> bool:
        """After a turn: True to take the next point; False (message set) if it failed or was stopped."""
        if result.get("error"):
            self.ra_by_hand = True
            self.state = "fitted" if self.axis is not None else "waiting"
            self.message = (f"The RA turn failed ({result['error']}). Loosen the RA clutch, turn RA by hand 45-90°, "
                            f"lock it, then press Next point.")
            self.problem = "RA didn't turn"
            self.log(f"Polar: {self.message}")
            return False
        if self._stop.is_set():
            self.state = "fitted" if self.axis is not None else "waiting"
            self.message = "RA turn stopped. Press Next point to turn again."
            self.log("Polar: RA turn stopped")
            return False
        return True

    def _turn_then_point(self):
        if self._after_turn(self._turn()):
            self._add_point()

    def _add_point(self, att=None):
        if att is None:
            self.state = "capturing"
            self.message = f"Taking point {len(self.points) + 1}"
            att = self._measure()
        if att is None:
            self.state = "fitted" if self.axis is not None else ("waiting" if self.points else "idle")
            self.log(f"Polar: {self.message}")
            return
        self.points.append(att[:, 0])
        self.atts.append(att)
        self.ref_att = att
        n = len(self.points)
        if n >= 2:
            # Two frames are enough (ASIAIR/SharpCap style): the rotation between the camera's orientations
            # has the RA axis as its axis. More points are averaged in.
            try:
                self.axis, self.spread = polar.fit_axis_attitudes(self.atts)
            except ValueError:
                self.points.pop()
                self.atts.pop()
                self.state = "waiting"
                self.message = ("RA didn't turn between the frames (the sky barely rotated): loosen the RA clutch, "
                                "turn RA 45-90 deg, lock it, press Next point")
                self.problem = "RA didn't turn"
                self.log(f"Polar: {self.message}")
                return
            self.err = polar.error(self.axis, self.site())
            self.state = "fitted"
            if self.spread < 40:
                self.message = (f"RA turned only {self.spread:.0f} deg: for a better result turn it further and press "
                                f"Next point again, or press Live and turn the bolts.")
            else:
                self.message = f"RA turned {self.spread:.0f} deg. Press Live, then turn the bolts until both read near zero."
            self.log(f"Polar: axis {self.err.total_arcmin:.1f}' from the pole "
                     f"(alt {self.err.alt_arcmin:+.1f}', az {self.err.az_arcmin:+.1f}'), RA turned {self.spread:.0f} deg ({self.last_solve.get('file', '')})")
        else:
            self.state = "waiting"
            if self.auto_ra:
                self.message = (f"Point 1 done. Press Next point: the mount turns RA {self._turn_text()}, "
                                f"then takes point 2.")
            else:
                self.message = ("Point 1 done. Loosen the RA clutch, turn RA by hand 45-90 deg (no need to be exact), "
                                "lock it, then press Next point.")
            self.log(f"Polar: point 1 solved ({self.last_solve.get('file', '')})")

    def _update(self):
        """One frame on request: after turning a bolt, press Update to see what's left."""
        prev = self.state
        self.state = "capturing"
        self.message = "Taking a frame"
        if self.sim:
            self.sim_sky.adjust_towards_pole(0.4)
        att = self._measure()
        self.state = "fitted" if prev != "idle" else prev
        if att is None:
            self.log(f"Polar: {self.message}")
            return
        self.axis = polar.track_attitude(self.axis, self.ref_att, att)
        self.ref_att = att
        self.err = polar.error(self.axis, self.site())
        self.live_count += 1
        self.message = "Updated. Turn a bolt, then measure again, or press Live."
        self.log(f"Polar: {self.err.total_arcmin:.1f}' from the pole "
                 f"(alt {self.err.alt_arcmin:+.1f}', az {self.err.az_arcmin:+.1f}')")

    def _live(self):
        self.state = "live"
        self.message = "Live: turn the altitude and azimuth bolts; the numbers update after each frame"
        self.log("Polar: live adjustment started")
        while not self._stop.is_set():
            if self.sim:
                self.sim_sky.adjust_towards_pole(0.25)
            att = self._measure()
            if self._stop.is_set():
                break
            if att is None:
                time.sleep(1.0)
                continue
            self.axis = polar.track_attitude(self.axis, self.ref_att, att)
            self.ref_att = att
            self.err = polar.error(self.axis, self.site())
            self.live_count += 1
        self.state = "fitted"
        if self.err is not None:
            self.log(f"Polar: finished {self.err.total_arcmin:.1f}' from the pole")

    def _turn_status(self):
        """How far the RA turn should be by now, for the page: {"pct", "left_s"}, or None when it isn't turning."""
        if self.state != "turning" or not self._turn_from:
            return None
        gone, whole = time.monotonic() - self._turn_from[0], self._turn_from[1]
        return {"pct": round(min(98.0, 100.0 * gone / whole)), "left_s": max(0, round(whole - gone))}

    def status(self) -> dict:
        e = self.err
        return {
            "state": self.state, "points": len(self.points), "spread_deg": round(self.spread, 1),
            "message": self.message, "problem": self.problem, "can_retry": self.can_retry, "turn": self._turn_status(), "last_solve": self.last_solve, "live_frames": self.live_count,
            "error": None if e is None else {
                "alt_arcmin": round(e.alt_arcmin, 1), "az_arcmin": round(e.az_arcmin, 1),
                "total_arcmin": round(e.total_arcmin, 1), "advice": list(e.advice())},
            "site_set": not (self.s.site_lat == 0 and self.s.site_lon == 0),
            "auto_ra": self.auto_ra,
        }
