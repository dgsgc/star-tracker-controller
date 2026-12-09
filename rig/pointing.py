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

Automatic DEC (Settings: "DEC by motor in Go to", on by default once DEC is calibrated): after each solve
the DEC motor drives DEC to the panel's DEC while you turn RA by hand (DEC lock stays locked), then another
frame checks it; up to MAX_DEC_MOVES moves per Go to / Update. Every move is checked against the next solve:
  - DEC went the wrong way (the camera is on the other side of the mount, e.g. after a meridian flip):
    the direction is reversed for the rest of the session and the next (short) move checks it again; a
    second wrong way on the same panel hands DEC back to you, so a fault can't make the moves grow;
  - DEC moved less than a third of what was asked (lock loose, belt off, motor stalled): automatic DEC stops
    for this panel and the advice says to turn DEC by hand.
Until a move has been checked in this session, the first move is at most PROBE_DEG, so a wrong direction
costs seconds rather than minutes. Moves bigger than goto_dec_max_deg are left to you (cables, tripod legs).
The motor runs at GOTO_STEP_DELAY_S per step (as in the 29 Nov 2026 star test: about 5.7 deg a minute).

Simulation: a pretend mount starts well off the panel, and each frame it closes most of the gap, as if
you'd moved it, so the flow can be tried by day. With automatic DEC you only "move" RA; the pretend
motor moves DEC.
"""
from __future__ import annotations

import math
import threading
import time

from .decmotor import half_steps_for, move_chunked

D2R = math.pi / 180
ANGLE_TOLERANCE_DEG = 10.0
MAX_DEC_MOVES = 4               # per Go to / Update: a move, then small corrections
PROBE_DEG = 1.0                 # first move of a session, until its direction has been checked
GOTO_STEP_DELAY_S = 0.004       # per motor step during Go to (dithers use the motor's slower default)
HALF_STEPS_PER_S = 393          # measured at 4 ms per step on 29 Nov 2026 (27,933 half-steps in 71 s)
SIM_SPEEDUP = 30                # simulated moves run this much faster than the real motor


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
        self.dec_sign = 1          # -1: the motor's "north" goes south (camera on the other side)
        self.dec_gain = 0.98       # the pretend motor comes up 2% short; 0 = clutch slipping

    def move_towards(self, ra, dec, fraction=0.6, dec_too=True):
        d_ra = ((ra - self.ra + 540.0) % 360.0) - 180.0
        self.ra = (self.ra + d_ra * fraction) % 360.0
        if dec_too:
            self.dec += (dec - self.dec) * fraction

    def motor(self, deg):
        self.dec = max(-90.0, min(90.0, self.dec + deg * self.dec_sign * self.dec_gain))


class PointingSession:
    def __init__(self, camera, settings, log, sim: bool, solver=None, is_busy=lambda: False,
                 fov_width_deg=lambda: 25.0, dec=None):
        self.camera, self.s, self.log, self.sim, self.solver = camera, settings, log, sim, solver
        self.dec = dec                  # the DEC motor (None: push-to only)
        self.dec_sign = 1               # -1 once a move showed + steps going south (other side of the mount)
        self.dec_checked = False        # a move's direction has been confirmed by a solve this session
        self._pending = None            # (DEC before, degrees asked) of the last move, checked by the next solve
        self.dec_manual = False         # automatic DEC gave up for this panel: turn it by hand
        self._flips = 0                 # wrong-way reversals for this panel
        self.is_busy = is_busy
        self.fov_width_deg = fov_width_deg
        self.before_frame = None        # e.g. switch the camera to the alignment ISO
        self._stop = threading.Event()
        self._thread = None
        self.sim_ptr = None
        self.state = "idle"          # idle | capturing | moving | live | pointed
        self.target = None           # {plan_id, index, name, ra, dec}
        self.result = None
        self.solve = None
        self.message = ""
        self.frames = 0

    @property
    def active(self) -> bool:
        return self.state in ("capturing", "moving", "live")

    @property
    def auto_dec(self) -> bool:
        return (self.dec is not None and getattr(self.s, "dec_drive", "stepper") == "stepper"
                and bool(getattr(self.s, "goto_dec_motor", False))
                and bool(self.s.dec_arcsec_per_step) and not self.dec_manual)

    def _measure(self):
        """Where the camera points: (ra, dec) or None (message set)."""
        if self.sim:
            time.sleep(1.0)
            if self.frames:                                  # you moved it since the last frame
                self.sim_ptr.move_towards(self.target["ra"], self.target["dec"], dec_too=not self.auto_dec)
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
        note = self._check_move(pos[1])
        t = self.target
        self.result = offsets(pos[0], pos[1], t["ra"], t["dec"], on_target_deg(self.fov_width_deg()))
        self.result.update(self._angle_check(t.get("angle")))
        if self.result["on_target"]:
            self.message = f"On {t['name']} ({self.result['sep_deg']:.1f}° off). Lock RA and Dec, then Shoot."
        elif self.auto_dec:
            self.message = (f"{self.result['sep_deg']:.1f}° from {t['name']}. Turn RA, lock it, then press Update: "
                            f"the motor does Dec.")
        else:
            self.message = f"{self.result['sep_deg']:.1f}° from {t['name']}. Move, lock, then press Update."
        if note:
            self.message = note + " " + self.message
        if self.result.get("angle_warning"):
            self.message += " " + self.result["angle_warning"]
            self.log(f"Pointing: {self.result['angle_warning']}")
        self.log(f"Pointing: {self.result['sep_deg']:.1f}° from {t['name']} "
                 f"(RA {self.result['ra_deg']:+.1f}°, Dec {self.result['dec_deg']:+.1f}°)")
        return True

    def _check_move(self, dec_now: float) -> str | None:
        """Compare the last DEC move with what the solve shows. Returns a note for the message, if any."""
        if not self._pending:
            return None
        before, asked = self._pending
        self._pending = None
        got = dec_now - before
        if got * asked < 0 and abs(got) > 0.5 * abs(asked):
            self._flips += 1
            if self._flips > 1:
                self.dec_manual = True
                msg = ("Dec went the wrong way twice: something isn't right (check the Dec lock and belt). "
                       "Turn Dec by hand for this panel.")
                self.log(f"Pointing: {msg} (asked {asked:+.2f}°, moved {got:+.2f}°)")
                return msg
            self.dec_sign = -self.dec_sign
            self.dec_checked = False            # the next move is a short one again, to confirm
            msg = ("Dec went the wrong way (the camera is on the other side of the mount, such as after a meridian "
                   "flip): reversed, the next move corrects it.")
            self.log(f"Pointing: {msg} (asked {asked:+.2f}°, moved {got:+.2f}°)")
            return msg
        if abs(got) < abs(asked) / 3:
            self.dec_manual = True
            msg = (f"Dec moved only {abs(got):.1f}° of {abs(asked):.1f}°: check the Dec lock is locked and the "
                   f"belt is on. Turn Dec by hand for this panel.")
            self.log(f"Pointing: {msg}")
            return msg
        self.dec_checked = True
        return None

    def _dec_wanted(self) -> float | None:
        """Degrees of DEC to move now (+ north), or None when there's nothing for the motor to do."""
        if not self.auto_dec or not self.result or self._stop.is_set():
            return None
        d = self.result["dec_deg"]
        if abs(d) <= 0.5 * on_target_deg(self.fov_width_deg()):
            return None
        limit = float(getattr(self.s, "goto_dec_max_deg", 45.0))
        if abs(d) > limit:
            self.message += (f" Dec is {abs(d):.0f}° away, more than the motor's {limit:g}° limit (Settings): "
                             f"turn Dec by hand this time.")
            return None
        if not self.dec_checked:
            d = max(-PROBE_DEG, min(PROBE_DEG, d))
        return d

    def _dec_move(self, deg: float) -> bool:
        """Drive DEC `deg` degrees (+ north). Returns False if stopped or refused."""
        before = (self.solve or {}).get("dec")
        way = "north" if deg > 0 else "south"
        hs = half_steps_for(deg * self.dec_sign, self.s.dec_arcsec_per_step)
        secs = abs(hs) / HALF_STEPS_PER_S
        self.state = "moving"
        self.message = (f"Dec motor: {abs(deg):.1f}° {way}"
                        f"{f' (about {secs / 60:.0f} min)' if secs >= 90 else f' ({secs:.0f} s)'}. "
                        f"Turn RA meanwhile if it needs it.")
        self.log(f"Pointing: Dec motor {deg:+.2f}° ({hs:+d} half-steps)")
        if self.sim:
            end = time.monotonic() + secs / SIM_SPEEDUP
            while time.monotonic() < end and not self._stop.is_set():
                time.sleep(0.05)
            made = 0 if self._stop.is_set() else hs
            if made:
                self.sim_ptr.motor(deg * self.dec_sign)     # what the steps do on the pretend mount
        else:
            made = move_chunked(self.dec, hs, GOTO_STEP_DELAY_S)
        if made != hs:
            self.message = ("Dec move stopped part way." if self._stop.is_set()
                            else "The Dec motor refused the move (the camera may be exposing).")
            self.log(f"Pointing: {self.message} ({made:+d} of {hs:+d} half-steps)")
            return False
        if before is not None:
            self._pending = (before, deg)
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
            if self.dec is not None:
                self.dec.stop()
            return None
        if self.is_busy():
            return "The camera is in use (a run, polar alignment or focusing): stop it first"
        if self.active:
            return "Busy: wait for the current frame"
        if c == "goto":
            if not target:
                return "No panel chosen"
            self.target, self.result, self.solve, self.frames = target, None, None, 0
            self.dec_manual, self._pending, self._flips = False, None, 0
            self._stop.clear()
            if self.sim:
                self.sim_ptr = SimPointer(target["ra"], target["dec"], target.get("angle"))
            self._run(self._once)
        elif c == "update":
            if not self.target:
                return "Choose a panel first (Go to)"
            self._stop.clear()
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
        try:
            self.state = "capturing"
            self.message = f"Taking a frame for {self.target['name']}"
            if not self._frame():
                return
            for _ in range(MAX_DEC_MOVES):
                d = self._dec_wanted()
                if d is None or not self._dec_move(d) or self._stop.is_set():
                    break
                self.state = "capturing"
                self.message = f"Checking DEC: taking a frame for {self.target['name']}"
                if not self._frame():
                    break
        finally:
            self.state = "pointed" if self.result else "idle"

    def _live(self):
        self.message = "Live: move the camera; the numbers update after each frame"
        try:
            while not self._stop.is_set():
                self.state = "live"
                if not self._frame():
                    time.sleep(1.0)
                    continue
                d = self._dec_wanted()
                if d is not None:
                    self._dec_move(d)
        finally:
            self.state = "pointed" if self.result else "idle"

    def status(self) -> dict:
        return {"state": self.state, "target": self.target, "result": self.result, "solve": self.solve,
                "message": self.message, "frames": self.frames, "auto_dec": self.auto_dec}
