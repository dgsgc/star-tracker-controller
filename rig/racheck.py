"""Check RA with the camera: are both RA guide lines working, how fast do they move the mount, and which way is
RA+ really wired?

At night, on stars, with tracking on. It takes a frame, pulses RA+ for PULSE_S, takes a frame, pulses RA- for
PULSE_S, takes a third frame:
  - each line works if the stars moved at least 40 % of what the guide rate predicts;
  - the two moves should point opposite ways along one line (anything else: a lead on the wrong pin);
  - the measured speed of each ("/s) can be saved as RA+ / RA- measured, in place of the nominal guide rate;
  - plate solves of the frames show which way the camera went: ST-4 RA+ is west, so the solved RA should drop
    after RA+ and rise after RA-. If it's the other way round the RA leads are swapped, and the check sets
    Settings > RA direction to Reversed by itself (or back to Normal).

Swapped RA leads don't spoil dithering (the random pattern is just mirrored), but they do mislabel the two lines,
so the measured rates and anything that relies on RA+ meaning west would be wrong.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

SIDEREAL = 15.04             # arcsec per second
PULSE_S = 30.0               # each guide pulse (the ST-4 limit is 30 s)
SETTLE_S = 2.0               # after a pulse, before the next frame
WORKS = 0.4                  # a line works if it moved at least this share of the expected distance
DIRECTION = 0.3              # solved move needed to call the direction, as a share of the expected distance


@dataclass
class Frame:
    stars: object = None     # measure.Frame (star list), or None in simulation
    solve: object = None     # solver.Solution, or None
    file: str = ""


def ra_change_arcsec(ra1, dec1, ra2, dec2) -> tuple:
    """(east, north) arcsec from solve 1 to solve 2: RA change scaled by cos(dec), positive east."""
    d_ra = (ra2 - ra1 + 180.0) % 360.0 - 180.0
    return d_ra * 3600.0 * math.cos(math.radians((dec1 + dec2) / 2)), (dec2 - dec1) * 3600.0


def analyse(plus_px, minus_px, scale, pulse_s, guide_rate, plus_sky=None, minus_sky=None) -> dict:
    """plus_px / minus_px: (dx, dy) star shift in JPEG pixels for the RA+ and RA- pulses; scale: arcsec per JPEG
    pixel; plus_sky / minus_sky: (east, north) arcsec from the solves, or None. Returns the findings."""
    expected = guide_rate * SIDEREAL * pulse_s
    out = {"expected_arcsec": round(expected), "lines": {}, "problems": [], "direction": "unknown"}
    vecs = {}
    for name, px in (("RA+", plus_px), ("RA-", minus_px)):
        if px is None:
            out["lines"][name] = {"works": None}
            out["problems"].append(f"{name}: couldn't measure the stars (cloud, focus or exposure?)")
            continue
        arcsec = math.hypot(*px) * scale
        vecs[name] = px
        works = arcsec >= WORKS * expected
        out["lines"][name] = {"works": works, "arcsec": round(arcsec), "rate": round(arcsec / pulse_s, 2)}
        if not works:
            out["problems"].append(f"{name} moved the stars only {arcsec:.0f}\" of the {expected:.0f}\" expected: "
                                   "check that line's wiring (Test ST-4 outputs and a meter)")
    if len(vecs) == 2 and all(out["lines"][n]["works"] for n in vecs):
        (ax, ay), (bx, by) = vecs["RA+"], vecs["RA-"]
        cos = (ax * bx + ay * by) / (math.hypot(ax, ay) * math.hypot(bx, by))
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        out["angle_deg"] = round(angle)
        if angle < 150:
            out["problems"].append(f"RA+ and RA- moved the stars {angle:.0f}° apart instead of opposite ways: "
                                   "one of them may be on a DEC pin")
    if plus_sky and minus_sky:
        # RA+ is west (the solved RA drops), RA- east: average the two so drift partly cancels.
        west = (minus_sky[0] - plus_sky[0]) / 2
        north = (abs(plus_sky[1]) + abs(minus_sky[1])) / 2
        out["solved_west_arcsec"] = round(west)
        if north > 2 * abs(west) and north > DIRECTION * expected:
            out["problems"].append("The solves show the camera moving in DEC, not RA: the RA leads may be on "
                                   "the DEC pins")
        elif west > DIRECTION * expected:
            out["direction"] = "normal"
        elif west < -DIRECTION * expected:
            out["direction"] = "reversed"
    return out


class SimMount:
    """Stands in for the mount and sky in simulation: RA moves at the guide rate, along an angle in the image."""
    def __init__(self, swapped=False, angle_deg=30.0, ra=325.5, dec=57.5):
        self.swapped, self.angle, self.ra, self.dec = swapped, math.radians(angle_deg), ra, dec
        self.x = self.y = 0.0

    def pulse(self, ra_plus: bool, seconds: float, guide_rate: float, scale: float, reversed_setting: bool):
        west = ra_plus != (self.swapped != reversed_setting)
        arcsec = guide_rate * SIDEREAL * seconds * (1 if west else -1)
        self.ra -= arcsec / 3600.0 / math.cos(math.radians(self.dec))
        self.x += arcsec / scale * math.cos(self.angle)
        self.y += arcsec / scale * math.sin(self.angle)


class RaCheck:
    def __init__(self, camera, get_st4, settings, log, sim: bool, solver=None, is_busy=lambda: False,
                 before_frame=None, set_settings=None, sleep=time.sleep):
        self.camera, self.get_st4, self.s, self.log, self.sim, self.solver = camera, get_st4, settings, log, sim, solver
        self.is_busy = is_busy
        self.before_frame = before_frame or (lambda: None)
        self.set_settings = set_settings or (lambda d: None)
        self.sleep = sleep
        self.pulse_s = PULSE_S
        self.state = "idle"          # idle | exposing | pulsing
        self.message = ""
        self.result = None
        self.sim_mount = SimMount()
        self._stop = threading.Event()
        self._thread = None

    @property
    def active(self) -> bool:
        return self.state != "idle"

    def status(self) -> dict:
        return {"state": self.state, "message": self.message, "result": self.result}

    def command(self, c: str) -> str | None:
        if c == "stop":
            self._stop.set()
            return None
        if c == "use_rates":
            r = self.result or {}
            lines = r.get("lines", {})
            if not all((lines.get(n) or {}).get("works") for n in ("RA+", "RA-")):
                return "Run the check first: both lines need to have worked"
            return self.set_settings({"ra_plus_cal": lines["RA+"]["rate"], "ra_minus_cal": lines["RA-"]["rate"]})
        if c != "start":
            return f"Unknown command {c!r}"
        if self.active:
            return "Already checking"
        if self.is_busy():
            return "The camera is in use (a run, alignment, focus or test): stop it first"
        if not self.sim and not self.camera.connected:
            return "Camera not connected: switch it on and check the USB cable"
        self._stop.clear()
        self.result, self.state, self.message = None, "exposing", "Taking the first frame"
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return None

    # ---------- the steps ----------
    def _run(self):
        try:
            a = self._frame("first")
            b = self._pulse_and_frame(True, a) if a else None
            c = self._pulse_and_frame(False, b) if b else None
            if self._stop.is_set():
                self.message = "Check stopped"
                self.log("RA check: stopped")
                return
            if a and b and c:
                self._finish(a, b, c)
        except Exception as e:
            self.message = f"Check failed: {e}"
            self.log(f"RA check: {self.message}")
        finally:
            try:
                self.get_st4().stop()
            except Exception:
                pass
            self.state = "idle"

    def _pulse_and_frame(self, plus: bool, prev):
        if self._stop.is_set():
            return None
        name = "RA+" if plus else "RA-"
        self.state, self.message = "pulsing", f"{name} for {self.pulse_s:.0f} s"
        if self.sim:
            self.sim_mount.pulse(plus, self.pulse_s, self.s.guide_rate, self._scale(),
                                 self.s.ra_direction == "reversed")
            self._wait(self.pulse_s)
        else:
            st4 = self.get_st4()
            r = st4.pulse(plus, int(self.pulse_s * 1000))
            if getattr(r, "name", r) != "OK":
                raise RuntimeError(f"{name} pulse refused ({getattr(r, 'name', r)})")
            st4.wait(timeout=self.pulse_s + 5)
        self._wait(SETTLE_S)
        return self._frame("after " + name)

    def _wait(self, seconds):
        end = time.monotonic() + seconds
        while not self._stop.is_set() and time.monotonic() < end:
            self.sleep(min(0.1, max(0.0, end - time.monotonic())))

    def _scale(self) -> float:
        """Arcsec per pixel of the small JPEG the frames are measured on (1920 px wide)."""
        full = 206.265 * self.s.pixel_um / self.s.focal_mm
        return full * self.s.sensor_width_px / 1920

    def _frame(self, which) -> Frame | None:
        if self._stop.is_set():
            return None
        self.state, self.message = "exposing", f"Taking the {which} frame"
        if self.sim:
            self._wait(0.5)
            m = self.sim_mount
            return Frame(stars=(m.x, m.y), solve=(m.ra, m.dec), file="sim")
        from .measure import find_stars, to_gray
        self.before_frame()
        exp = self.camera.expose(self.s.pa_exposure_s, cancel=self._stop)
        if not exp.ok:
            raise RuntimeError(f"exposure failed: {exp.error}")
        jpeg = self.camera.download(*exp.jpeg)
        gray = to_gray(jpeg)
        stars = find_stars(gray)
        solve = None
        if self.solver is not None:
            try:
                sol = self.solver.solve(jpeg, self.s.focal_mm, self.s.sensor_width_mm())
                if sol is not None:
                    solve = (sol.ra_deg, sol.dec_deg)
            except Exception as e:
                self.log(f"RA check: plate solve failed ({e})")
        return Frame(stars=stars, solve=solve, file=exp.jpeg[1])

    def _shift(self, a: Frame, b: Frame):
        if self.sim:
            return (b.stars[0] - a.stars[0], b.stars[1] - a.stars[1])
        from .measure import measure_shift
        s = measure_shift(a.stars, b.stars)
        return (s.dx, s.dy) if s.ok else None

    def _finish(self, a, b, c):
        sky = lambda p, q: ra_change_arcsec(*p.solve, *q.solve) if p.solve and q.solve else None
        r = analyse(self._shift(a, b), self._shift(b, c), self._scale(), self.pulse_s, self.s.guide_rate,
                    sky(a, b), sky(b, c))
        r["files"] = [f.file for f in (a, b, c)]
        r["changed"] = None
        if r["direction"] == "reversed":
            new = "normal" if self.s.ra_direction == "reversed" else "reversed"
            err = self.set_settings({"ra_direction": new})
            r["changed"] = new if err is None else None
            if err:
                r["problems"].append(f"Couldn't change RA direction: {err}")
        self.result = r
        lines = r["lines"]
        if r["problems"]:
            self.message = r["problems"][0]
        else:
            rates = f"RA+ {lines['RA+']['rate']}\"/s, RA- {lines['RA-']['rate']}\"/s"
            if r["changed"]:
                self.message = (f"Both lines work ({rates}). RA+ was going east, so RA direction is now "
                                f"{r['changed'].capitalize()}.")
            elif r["direction"] == "normal":
                self.message = f"Both lines work ({rates}) and RA+ goes west, as it should."
            else:
                self.message = f"Both lines work ({rates}). No plate solve, so the direction is unknown."
        self.log(f"RA check: {self.message}")
