"""Polar alignment session: the steps behind the phone page's Polar alignment card.

  start  -> takes and solves frame 1
  next   -> (after the user turns RA 45-90 deg by hand and locks it; the angle needn't be known) takes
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
    def __init__(self, camera, settings, log, sim: bool, solver=None, is_busy=lambda: False):
        self.camera, self.s, self.log, self.sim = camera, settings, log, sim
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
        self.last_solve = None
        self.live_count = 0
        self.ref_att = None      # camera orientation at the last good frame, for tracking the bolts

    @property
    def active(self) -> bool:
        return self.state in ("capturing", "live")

    def site(self):
        return polar.Site(self.s.site_lat, self.s.site_lon)

    # ---------------- one measurement ----------------
    def _measure(self):
        """Returns the camera attitude in the horizon frame, or None (message set)."""
        if self.sim:
            time.sleep(1.0)
            self.last_solve = {"ra": None, "dec": None, "matches": 0, "seconds": 1.0}
            return self.sim_sky.attitude()
        if self.before_frame:
            try:
                self.before_frame()
            except Exception as e:
                self.message = f"Couldn't set the camera for alignment: {e}"
                return None
        exp = self.camera.expose(self.s.pa_exposure_s)
        t_mid = datetime.now(timezone.utc) - timedelta(seconds=self.s.pa_exposure_s / 2)
        if not exp.ok:
            self.message = exp.error or "Exposure failed"
            return None
        jpeg = self.camera.download(*exp.jpeg)
        sol = self.solver.solve(jpeg, self.s.focal_mm, self.s.sensor_width_mm())
        if sol is None:
            self.message = ("No plate solve: check the lens cap is off, focus, cloud, and try a longer "
                            "exposure or higher ISO")
            return None
        self.last_solve = {"ra": round(sol.ra_deg, 3), "dec": round(sol.dec_deg, 3),
                           "matches": sol.matches, "seconds": round(sol.seconds, 1), "file": exp.jpeg[1]}
        return polar.attitude_from_solve(sol.ra_deg, sol.dec_deg, sol.roll_deg, t_mid, self.site())

    # ---------------- commands ----------------
    def command(self, c: str) -> str | None:
        if c in ("start", "next", "live", "update") and self.is_busy():
            return "The camera is in use (a run, pointing or focusing): stop it first"
        if c in ("start", "next", "live", "update") and self.s.site_lat == 0 and self.s.site_lon == 0:
            return "Set your site's latitude and longitude in Settings first"
        if c == "stop":
            self._stop.set()
            if self.state == "live":
                self.state = "fitted"
                self.message = "Live adjustment stopped"
            elif not self.active:
                self.reset()
            return None
        if self.active:
            return "Busy: wait for the current frame"
        if c == "start":
            self.reset()
            if self.sim:
                self.sim_sky = SimSky(self.site())
            self._run(self._add_point)
        elif c == "next":
            if not self.points:
                return "Press Start first"
            if self.sim:
                self.sim_sky.turn_ra(70.0)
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

    def _add_point(self):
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
        self.message = "Updated. Turn a bolt, then press Update again."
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

    def status(self) -> dict:
        e = self.err
        return {
            "state": self.state, "points": len(self.points), "spread_deg": round(self.spread, 1),
            "message": self.message, "last_solve": self.last_solve, "live_frames": self.live_count,
            "error": None if e is None else {
                "alt_arcmin": round(e.alt_arcmin, 1), "az_arcmin": round(e.az_arcmin, 1),
                "total_arcmin": round(e.total_arcmin, 1), "advice": list(e.advice())},
            "site_set": not (self.s.site_lat == 0 and self.s.site_lon == 0),
        }
