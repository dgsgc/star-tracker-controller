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
The motor runs at GOTO_STEP_DELAY_S per step: 2 ms, about 13.5 deg a minute (bench, 16 Dec 2026: 4, 3, 2.5, 2 and
1.75 ms all came back to a mark over 2 deg out and back; 1.5 ms stalled going out, with the belt tightened too and
with a 2 -> 1.5 ms ramp, so 2 ms leaves a third in hand).

From home (31 Dec 2026): home points at the pole, where a 1 deg move can swing the solved RA by over 100 deg or cross
the pole and hardly change the solved DEC. Both checks were fooled on the sky: RA was reversed and set off the wrong
way. So near the pole (POLE_DEC) RA waits, DEC goes out to POLE_OUT_DEC first, and directions are judged only from there.

Automatic RA (Settings: "RA by motor in Go to", off by default; 16 Dec 2026): with the Star Adventurer on the
rig's USB (Advanced firmware, switch in the middle) the mount turns RA too, at goto_ra_rate × sidereal (72× =
18° a minute), then tracks at 1× again. Same pattern as DEC: the first move of a session is at most PROBE_DEG
and is checked against the next solve (which way the motor's "forward" goes on the sky depends on the
hemisphere; north: west); a wrong way reverses it once, twice hands RA back to you; an RA that barely moved
(clutch loose) hands RA back to you; moves bigger than goto_ra_max_deg are left to you. RA and DEC move at the
same time, so a Go to takes as long as the slower axis (DEC, at about 13.5° a minute, against RA's 18°).

RA play: Go to always leaves the RA gears pressed the way they track. Before its first frame it turns RA forward by
goto_ra_takeup_deg unless the last move already did that; a backward move goes that much too far and comes forward
again (rig.swmount.MountLink.move_ra). So tracking bites at once and the first sub doesn't trail.

Steady stars: after a fast RA move the camera can coast ahead of the gears, and then it stands still for a minute or
two until the motor has caught up. So after RA has moved, Go to takes short frames until two gaps in a row show no
drift, and only then says it's there.

Home and wind-up (16 Dec 2026): with a rig.home.Home, no motor move may end more than HOME_RANGE_DEG from home
on either axis (cables: half a turn of slack each way is usual). If the short way round in RA would
pass it, RA goes the long way round. Park drives both axes back to home together (end of the night: nothing
left wound up); Set home makes the present position home. With motors on, Go to refuses targets lower than
goto_min_alt_deg right now.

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
MAX_MOVES = 4                   # per Go to / Update: a move, then small corrections
MAX_DEC_MOVES = MAX_MOVES
POLE_DEC = 80.0                 # nearer the pole than this a solve's RA (and which side of the pole it's on) says nothing
POLE_OUT_DEC = 78.0             # so from there Dec goes out to about here first, on its own
PROBE_DEG = 1.0                 # first move of a session, until its direction has been checked
GOTO_STEP_DELAY_S = 0.002       # per motor step during Go to (dithers use the motor's slower default)
HALF_STEPS_PER_S = 935          # measured at 2 ms per step on 16 Dec 2026 (8,324 half-steps in 8.9 s)
SIM_SPEEDUP = 30                # simulated moves run this much faster than the real motor
SIDEREAL_DEG_S = 360.0 / 86164.0905
SETTLE_GAP_S = 8.0              # between the test frames that check the mount has started carrying the camera
SETTLE_DRIFT = 2.0              # arcsec a second in RA: less than this is tracking (not tracking at all is 15)
SETTLE_MAX_S = 300.0            # give up waiting after this and carry on
HOME_RANGE_DEG = 180.0          # neither axis goes further than this from home (cables)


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
        self.ra_sign = 1           # +1: the mount's forward turns the camera west (northern hemisphere)
        self.ra_gain = 0.99        # 0 = RA clutch loose

    def move_towards(self, ra, dec, fraction=0.6, dec_too=True, ra_too=True):
        d_ra = ((ra - self.ra + 540.0) % 360.0) - 180.0
        if ra_too:
            self.ra = (self.ra + d_ra * fraction) % 360.0
        if dec_too:
            self.dec += (dec - self.dec) * fraction

    def motor(self, deg):
        self.dec += deg * self.dec_sign * self.dec_gain
        if self.dec > 90.0:                              # over the pole and down the other side
            self.dec, self.ra = 180.0 - self.dec, (self.ra + 180.0) % 360.0
            self.dec_sign = -self.dec_sign
        self.dec = max(-90.0, self.dec)

    def ra_motor(self, deg):
        """The mount turned RA deg degrees forward (+) or backward (-)."""
        self.ra = (self.ra - deg * self.ra_sign * self.ra_gain) % 360.0


class PointingSession:
    def __init__(self, camera, settings, log, sim: bool, solver=None, is_busy=lambda: False,
                 fov_width_deg=lambda: 25.0, dec=None, ra=None, home=None):
        self.camera, self.s, self.log, self.sim, self.solver = camera, settings, log, sim, solver
        self.dec = dec                  # the DEC motor (None: push-to only)
        self.dec_sign = 1               # -1 once a move showed + steps going south (other side of the mount)
        self.dec_checked = False        # a move's direction has been confirmed by a solve this session
        self._pending = None            # (DEC before, degrees asked) of the last move, checked by the next solve
        self.dec_manual = False         # automatic DEC gave up for this panel: turn it by hand
        self._flips = 0                 # wrong-way reversals for this panel
        self.ra = ra                    # the mount's USB link (rig.swmount.MountLink); None: RA by hand
        # +1: the mount's forward turns the camera west (RA goes down), as in the northern hemisphere
        self.ra_sign = -1 if float(getattr(settings, "site_lat", 0) or 0) < 0 else 1
        self.ra_checked = False
        self._ra_pending = None         # (RA before, sky degrees asked) of the last RA move
        self.ra_manual = False
        self._ra_flips = 0
        self._ra_note = None
        self._ra_moved = False          # RA was turned in this Go to: wait for steady stars before saying it's there
        self.home = home                # rig.home.Home (None: no wind-up guard)
        self.sim_ra_home = 0.0          # simulation: RA motor degrees from home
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
        self._move_ends = 0.0        # when the motors should be done, for the time left on the page

    def _time_left(self) -> str:
        """Added to the message during a long move, so the page counts down."""
        left = self._move_ends - time.monotonic()
        if self.state != "moving" or left < 5:
            return ""
        return f" {left / 60:.0f} min to go." if left >= 90 else f" {left:.0f} s to go."

    @property
    def active(self) -> bool:
        return self.state in ("capturing", "moving", "live")

    @property
    def auto_dec(self) -> bool:
        return (self.dec is not None and getattr(self.s, "dec_drive", "stepper") == "stepper"
                and bool(getattr(self.s, "goto_dec_motor", False))
                and bool(self.s.dec_arcsec_per_step) and not self.dec_manual)

    @property
    def auto_ra(self) -> bool:
        if self.ra is None or not bool(getattr(self.s, "goto_ra_motor", False)) or self.ra_manual:
            return False
        return self.sim or self.ra.present()

    def _both_hint(self) -> str:
        if self.auto_ra and self.auto_dec:
            return "The motors move RA and Dec."
        if self.auto_ra:
            return "The mount turns RA; turn Dec by hand, lock it, then press Check again."
        if self.auto_dec:
            return "Turn RA, lock it, then press Check again: the motor does Dec."
        return "Move, lock, then press Check again."

    def _measure(self):
        """Where the camera points: (ra, dec) or None (message set)."""
        if self.sim:
            time.sleep(1.0)
            if self.frames:                                  # you moved it since the last frame
                self.sim_ptr.move_towards(self.target["ra"], self.target["dec"], dec_too=not self.auto_dec,
                                            ra_too=not self.auto_ra)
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
        ra_note = self._check_ra(pos[0])
        if ra_note and self.ra_manual:
            self._ra_note = ra_note                     # keep saying why while Dec carries on
        elif self.ra_manual and self._ra_note:
            ra_note = self._ra_note
        notes = [n for n in (ra_note, self._check_move(pos[1])) if n]
        note = " ".join(notes) if notes else None
        t = self.target
        self.result = offsets(pos[0], pos[1], t["ra"], t["dec"], on_target_deg(self.fov_width_deg()))
        self.result.update(self._angle_check(t.get("angle")))
        if self.result["on_target"]:
            self.message = f"On {t['name']} ({self.result['sep_deg']:.1f}° off). Lock RA and Dec, then Shoot."
        else:
            self.message = f"{self.result['sep_deg']:.1f}° from {t['name']}. {self._both_hint()}"
        if note:
            self.message = note + " " + self.message
        if self.result.get("angle_warning"):
            self.message += " " + self.result["angle_warning"]
            self.log(f"Pointing: {self.result['angle_warning']}")
        self.log(f"Pointing: {self.result['sep_deg']:.1f}° from {t['name']} "
                 f"(RA {self.result['ra_deg']:+.1f}°, Dec {self.result['dec_deg']:+.1f}°)")
        return True

    def _at_pole(self) -> bool:
        return abs((self.solve or {}).get("dec") or 0.0) > POLE_DEC

    def _check_move(self, dec_now: float) -> str | None:
        """Compare the last DEC move with what the solve shows. Returns a note for the message, if any."""
        if not self._pending:
            return None
        before, asked, ra_before = self._pending
        self._pending = None
        got = dec_now - before
        if abs(before) > POLE_DEC or abs(dec_now) > POLE_DEC:
            # The DEC difference can't be trusted across the pole; how far the camera went on the sky can.
            went = separation(ra_before, before, (self.solve or {}).get("ra", ra_before), dec_now)
            if went >= abs(asked) / 3:
                if abs(dec_now) <= POLE_DEC:
                    self.dec_checked = True     # it came out of the pole, so more of the same goes on outwards
                return None
            got = math.copysign(went, asked)    # it hardly moved: said below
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

    def _check_ra(self, ra_now: float) -> str | None:
        """Compare the last RA move with what the solve shows (as _check_move does for DEC)."""
        if not self._ra_pending:
            return None
        before, asked, dec_before = self._ra_pending
        self._ra_pending = None
        if abs(dec_before) > POLE_DEC or self._at_pole():
            return None                         # RA readings by the pole say nothing about the move
        got = ((ra_now - before + 540.0) % 360.0) - 180.0
        if got * asked < 0 and abs(got) > 0.5 * abs(asked):
            self._ra_flips += 1
            if self._ra_flips > 1:
                self.ra_manual = True
                msg = "RA went the wrong way twice: something isn't right. Turn RA by hand for this panel."
                self.log(f"Pointing: {msg} (asked {asked:+.2f}°, moved {got:+.2f}°)")
                return msg
            self.ra_sign = -self.ra_sign
            self.ra_checked = False
            msg = "RA went the wrong way (southern hemisphere?): reversed, the next move corrects it."
            self.log(f"Pointing: {msg} (asked {asked:+.2f}°, moved {got:+.2f}°)")
            return msg
        if abs(got) < abs(asked) / 3:
            self.ra_manual = True
            msg = (f"RA moved only {abs(got):.1f}° of {abs(asked):.1f}°: check the RA clutch is tight. "
                   f"Turn RA by hand for this panel.")
            self.log(f"Pointing: {msg}")
            return msg
        self.ra_checked = True
        return None

    def _ra_from_home(self) -> float | None:
        if self.sim:
            return self.sim_ra_home
        if self.ra is None:
            return None
        pos = self.ra.position_deg()
        return self.home.ra_deg(pos) if self.home is not None else pos

    def _dec_from_home(self) -> float | None:
        return self.home.dec_deg() if self.home is not None else None

    def _takeup(self) -> float:
        return max(0.0, float(getattr(self.s, "goto_ra_takeup_deg", 0.0)))

    def _take_up_play(self):
        """Before the first frame: close the RA play in the tracking direction, if the last move didn't."""
        if self.sim or not self.auto_ra or not self._takeup() or self._stop.is_set():
            return
        now = self._ra_from_home()
        if now is not None and now + self._takeup() > HOME_RANGE_DEG:
            return
        self.message = "Taking up the play in RA"
        try:
            got = self.ra.take_up_play(self._takeup(), rate=float(getattr(self.s, "goto_ra_rate", 72.0)),
                                       abort=self._stop.is_set)
            if got:
                self._ra_moved = True
                self.log(f"Pointing: RA play taken up ({got:+.2f}° forward)")
        except Exception as e:
            self.ra_manual = True
            self.log(f"Pointing: couldn't take up the RA play ({e}): turn RA by hand for this panel")

    def _ra_wanted(self) -> float | None:
        """Sky degrees of RA to move now (+ east, higher RA), or None."""
        if not self.auto_ra or not self.result or self._stop.is_set():
            return None
        d = self.result["ra_deg"]
        cos_dec = math.cos(self.target["dec"] * D2R)
        if abs(d) * cos_dec <= 0.5 * on_target_deg(self.fov_width_deg()):
            return None
        if self._at_pole() and abs(self.target["dec"]) <= POLE_DEC:
            if not self.auto_dec:
                self.message += " Turn Dec away from the pole by hand first, then press Check again: RA waits for that."
            return None
        limit = float(getattr(self.s, "goto_ra_max_deg", 360.0))
        now = self._ra_from_home()
        choices = [d, d - math.copysign(360.0, d)]           # the short way round, then the long way
        ok = [c for c in choices if abs(c) <= limit
              and (now is None or abs(now - c * self.ra_sign) <= HOME_RANGE_DEG)]
        if not ok:
            if abs(d) > limit:
                self.message += (f" RA is {abs(d):.0f}° away, more than the mount's {limit:g}° limit (Settings): "
                                 f"turn RA by hand this time.")
            else:
                self.message += (f" RA can't get there without going more than {HOME_RANGE_DEG:.0f}° from home "
                                 f"(cables): press Park, then Go to again.")
            return None
        d = ok[0]
        if d != choices[0]:
            self.log(f"Pointing: RA goes the long way round ({d:+.1f}°) to stay within {HOME_RANGE_DEG:.0f}° of home")
        if not self.ra_checked and not self._at_pole():
            d = max(-PROBE_DEG, min(PROBE_DEG, d))
        return d

    def _ra_move(self, deg: float) -> bool:
        """Turn RA so the camera moves deg sky degrees (+ east). Returns False if stopped or it failed."""
        before = (self.solve or {}).get("ra")
        motor = -deg * self.ra_sign                   # + forward (west, north) on the mount
        rate = float(getattr(self.s, "goto_ra_rate", 72.0))
        takeup = self._takeup()
        if motor < 0 and takeup:
            now = self._ra_from_home()
            if now is not None and now + motor - takeup < -HOME_RANGE_DEG:
                takeup = 0.0                          # going further would pass the cable limit
        extra = f", then {takeup:g}° too far and back to take up the play" if motor < 0 and takeup else ""
        self.log(f"Pointing: RA motor {deg:+.2f}° ({'forward' if motor > 0 else 'backward'} {abs(motor):.2f}° "
                 f"at {rate:g}×{extra})")
        if self.sim:
            end = time.monotonic() + abs(motor) / (rate * SIDEREAL_DEG_S) / SIM_SPEEDUP
            while time.monotonic() < end and not self._stop.is_set():
                time.sleep(0.05)
            if self._stop.is_set():
                return False
            self.sim_ptr.ra_motor(motor)
            self.sim_ra_home += motor
        else:
            self._ra_moved = True
            try:
                self.ra.move_ra(motor, rate=rate, abort=self._stop.is_set, takeup_deg=takeup)
            except Exception as e:
                self.ra_manual = True
                self.message = f"The RA move failed ({e}). Turn RA by hand for this panel."
                self.log(f"Pointing: {self.message}")
                return False
            if self._stop.is_set():
                return False
        if before is not None:
            self._ra_pending = (before, deg, self.solve.get("dec", 0.0))
        return True

    def _moves(self, d_dec, d_ra) -> bool:
        """Move DEC and RA together (either may be None). True if the moves were made."""
        left = [abs(d_ra) / (float(getattr(self.s, "goto_ra_rate", 72.0)) * SIDEREAL_DEG_S)] if d_ra is not None else []
        if d_dec is not None:
            left.append(abs(half_steps_for(d_dec, self.s.dec_arcsec_per_step)) / HALF_STEPS_PER_S)
        self._move_ends = time.monotonic() + max(left, default=0.0)
        self.state = "moving"
        parts = []
        if d_ra is not None:
            rate = float(getattr(self.s, "goto_ra_rate", 72.0))
            secs = abs(d_ra) / (rate * SIDEREAL_DEG_S)
            parts.append(f"RA {abs(d_ra):.1f}° {'east' if d_ra > 0 else 'west'} ({secs:.0f} s)")
        ra_ok = [True]
        th = None
        if d_ra is not None:
            th = threading.Thread(target=lambda: ra_ok.__setitem__(0, self._ra_move(d_ra)), daemon=True)
            th.start()
        dec_ok = True
        if d_dec is not None:
            dec_ok = self._dec_move(d_dec, also=parts)
        else:
            self.message = "Mount: " + ", ".join(parts) + "."
        if th is not None:
            th.join()
        return dec_ok and ra_ok[0] and not self._stop.is_set()

    def _dec_wanted(self) -> float | None:
        """Degrees of DEC to move now (+ north), or None when there's nothing for the motor to do."""
        if not self.auto_dec or not self.result or self._stop.is_set():
            return None
        d = self.result["dec_deg"]
        if abs(d) <= 0.5 * on_target_deg(self.fov_width_deg()):
            return None
        limit = float(getattr(self.s, "goto_dec_max_deg", 180.0))
        if abs(d) > limit:
            self.message += (f" Dec is {abs(d):.0f}° away, more than the motor's {limit:g}° limit (Settings): "
                             f"turn Dec by hand this time.")
            return None
        now = self._dec_from_home()
        if now is not None and abs(now + d * self.dec_sign) > HOME_RANGE_DEG:
            self.message += (f" Dec can't get there without going more than {HOME_RANGE_DEG:.0f}° from home "
                             f"(cables): press Park, then Go to again.")
            return None
        cur = float((self.solve or {}).get("dec") or 0.0)
        if self._at_pole() and abs(self.target["dec"]) <= POLE_DEC:
            out = abs(cur) - POLE_OUT_DEC
            return max(d, -out) if cur > 0 else min(d, out)     # out of the pole first; RA waits (_ra_wanted)
        if not self.dec_checked and not self._at_pole():
            d = max(-PROBE_DEG, min(PROBE_DEG, d))
        return d

    def _dec_move(self, deg: float, also=()) -> bool:
        """Drive DEC `deg` degrees (+ north). Returns False if stopped or refused."""
        before = (self.solve or {}).get("dec")
        way = "north" if deg > 0 else "south"
        hs = half_steps_for(deg * self.dec_sign, self.s.dec_arcsec_per_step)
        secs = abs(hs) / HALF_STEPS_PER_S
        self.state = "moving"
        dec_txt = (f"Dec {abs(deg):.1f}° {way}"
                   f"{f' (about {secs / 60:.0f} min)' if secs >= 90 else f' ({secs:.0f} s)'}")
        if also:
            self.message = "Moving: " + ", ".join([dec_txt, *also]) + "."
        else:
            self.message = f"Dec motor: {dec_txt[4:]}. Turn RA meanwhile if it needs it."
        self.log(f"Pointing: Dec motor {deg:+.2f}° ({hs:+d} half-steps)")
        if self.sim:
            end = time.monotonic() + secs / SIM_SPEEDUP
            while time.monotonic() < end and not self._stop.is_set():
                time.sleep(0.05)
            made = 0 if self._stop.is_set() else hs
            if made:
                self.sim_ptr.motor(deg * self.dec_sign)     # what the steps do on the pretend mount
                if self.home is not None:
                    self.home.dec_moved(self.home.dec_pos + made)
        else:
            made = move_chunked(self.dec, hs, GOTO_STEP_DELAY_S)
        if made != hs:
            self.message = ("Dec move stopped part way." if self._stop.is_set()
                            else "The Dec motor refused the move (the camera may be exposing).")
            self.log(f"Pointing: {self.message} ({made:+d} of {hs:+d} half-steps)")
            return False
        if before is not None:
            self._pending = (before, deg, self.solve.get("ra", 0.0))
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
        if c in ("park", "sethome"):
            if self.active:
                return "Busy: wait for the current move or frame"
            if c == "sethome":
                return self._set_home()
            self._stop.clear()
            self._run(self._park)
            return None
        if self.is_busy():
            return "The camera is in use (a run, polar alignment or focusing): stop it first"
        if self.active:
            return "Busy: wait for the current frame"
        if c == "goto":
            if not target:
                return "No panel chosen"
            low = self._too_low(target)
            if low:
                return low
            self.target, self.result, self.solve, self.frames = target, None, None, 0
            self.dec_manual, self._pending, self._flips = False, None, 0
            self.ra_manual, self._ra_pending, self._ra_flips, self._ra_note = False, None, 0, None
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

    def _too_low(self, target) -> str | None:
        """With motors on: refuse a target below goto_min_alt_deg now (it would slew into the ground or hedge)."""
        if not (self.auto_ra or self.auto_dec):
            return None
        lat, lon = float(getattr(self.s, "site_lat", 0) or 0), float(getattr(self.s, "site_lon", 0) or 0)
        if lat == 0 and lon == 0:
            return None
        from datetime import datetime, timezone
        from . import polar
        v = polar.pointing_from_solve(target["ra"], target["dec"], datetime.now(timezone.utc), polar.Site(lat, lon))
        alt = math.degrees(polar.alt_az(v)[0])
        lim = float(getattr(self.s, "goto_min_alt_deg", 15.0))
        if alt < lim:
            return (f"{target['name']} is {alt:.0f}° up just now, below the {lim:g}° limit (Settings): "
                    f"wait for it to rise, or pick another")
        return None

    def _set_home(self) -> str | None:
        if self.active:
            return "Busy: wait for the current move"
        if self.sim:
            self.sim_ra_home = 0.0
        if self.home is not None:
            pos = None if self.sim or self.ra is None else self.ra.position_deg()
            self.home.set_here(pos)
        self.message = "Home set here: Park comes back to this position"
        self.log("Pointing: home set here")
        return None

    def _park(self):
        """Drive RA and DEC back to home together, and leave the mount stopped."""
        self.state = "moving"
        ra_now = self._ra_from_home() if (self.ra is not None) else None
        dec_now = self._dec_from_home()
        self.message = (f"Parking: RA {-(ra_now or 0):+.1f}°, Dec {-(dec_now or 0):+.1f}° back to home. "
                        f"Keep clear of the camera.")
        self.log(f"Pointing: park (RA {ra_now if ra_now is None else round(ra_now, 2)}°, "
                 f"Dec {dec_now if dec_now is None else round(dec_now, 2)}° from home)")
        errors = []

        def ra_back():
            if ra_now is None or abs(ra_now) < 0.05:
                return
            if self.sim:
                self.sim_ra_home = 0.0
                return
            try:
                self.ra.move_ra(-ra_now, rate=float(getattr(self.s, "goto_ra_rate", 72.0)),
                                abort=self._stop.is_set, track_after=False)
            except Exception as e:
                errors.append(f"RA: {e}")

        th = threading.Thread(target=ra_back, daemon=True)
        th.start()
        try:
            if (self.home is not None and self.dec is not None and self.home.dec_half_steps
                    and getattr(self.s, "dec_drive", "stepper") == "stepper"):
                hs = -self.home.dec_half_steps
                made = hs if self.sim else move_chunked(self.dec, hs, GOTO_STEP_DELAY_S)
                if self.sim:
                    self.home.dec_moved(self.home.dec_pos + hs)
                if made != hs:
                    errors.append(f"Dec stopped part way ({made:+d} of {hs:+d} half-steps)")
        finally:
            th.join()
            if self.ra is not None and not self.sim:
                note = self.ra.ensure_stopped()        # tracking off, even if RA was already home
                if note and "Couldn't" in note:
                    errors.append(note)
            self.state = "pointed" if self.result else "idle"
        if errors:
            self.message = "Park didn't finish: " + "; ".join(errors)
        elif self._stop.is_set():
            self.message = "Park stopped part way"
        else:
            self.message = "Parked at home (tracking off)"
        self.log(f"Pointing: {self.message}")

    def _run(self, fn):
        self._thread = threading.Thread(target=fn, daemon=True)
        self._thread.start()

    def _once(self):
        try:
            self.state = "capturing"
            self._take_up_play()
            if self._stop.is_set():
                return
            self.message = f"Taking a frame for {self.target['name']}"
            if not self._frame():
                return
            moves = MAX_MOVES
            if self._at_pole() and abs(self.target["dec"]) <= POLE_DEC:
                moves += 2                      # getting out of the pole comes first
                self.log("Pointing: at the pole: Dec goes out first, then RA")
            for _ in range(moves):
                d, r = self._dec_wanted(), self._ra_wanted()
                if (d is None and r is None) or not self._moves(d, r):
                    break
                self.state = "capturing"
                self.message = f"Checking: taking a frame for {self.target['name']}"
                if not self._frame():
                    break
            if self._ra_moved and self.result and self.result["on_target"] and not self._stop.is_set():
                self._settle()
        finally:
            self.state = "pointed" if self.result else "idle"

    def _settle(self) -> bool:
        """After an RA move: short frames until the stars hold still. True once they do."""
        name, start, last, steady, failed = self.target["name"], time.monotonic(), None, 0, 0
        self.state = "capturing"
        while not self._stop.is_set():
            waited = time.monotonic() - start
            if waited > SETTLE_MAX_S:
                self.log(f"Pointing: the stars were still drifting after {waited:.0f} s: carrying on. "
                         "Check that the mount is tracking and the RA clutch is tight")
                self.message = f"On {name}, but the stars are still drifting: check the RA clutch."
                return False
            self.message = f"On {name}. Waiting for the stars to hold still ({waited:.0f} s)"
            t, said = time.monotonic(), self.message
            pos = self._measure()
            if pos is None:
                failed += 1
                if failed >= 3:
                    self.log("Pointing: couldn't check that the stars hold still (no plate solve): carrying on")
                    return False
                self.message = said
                last, steady = None, 0
            else:
                failed = 0
                if last is not None:
                    drift = (((pos[0] - last[1] + 540.0) % 360.0) - 180.0) * 3600.0 / max(0.1, t - last[0])
                    self.log(f"Pointing: stars drifting {abs(drift):.1f}\" a second in RA")
                    steady = steady + 1 if abs(drift) <= SETTLE_DRIFT else 0
                last = (t, pos[0])
                if steady >= 2:
                    self._ra_moved = False
                    tg = self.target
                    self.result = offsets(pos[0], pos[1], tg["ra"], tg["dec"], on_target_deg(self.fov_width_deg()))
                    self.result.update(self._angle_check(tg.get("angle")))
                    self.message = f"On {name} ({self.result['sep_deg']:.1f}° off), stars steady."
                    self.log(f"Pointing: stars steady {time.monotonic() - start:.0f} s after the move, "
                             f"{self.result['sep_deg']:.1f}° from {name}")
                    return True
            self._stop.wait(max(0.0, SETTLE_GAP_S - (time.monotonic() - t)))
        return False

    def _live(self):
        self.message = "Live: move the camera; the numbers update after each frame"
        try:
            while not self._stop.is_set():
                self.state = "live"
                if not self._frame():
                    time.sleep(1.0)
                    continue
                d, r = self._dec_wanted(), self._ra_wanted()
                if d is not None or r is not None:
                    self._moves(d, r)
        finally:
            self.state = "pointed" if self.result else "idle"

    def status(self) -> dict:
        return {"state": self.state, "target": self.target, "result": self.result, "solve": self.solve,
                "message": self.message + self._time_left(), "frames": self.frames, "auto_dec": self.auto_dec,
                "auto_ra": self.auto_ra,
                "dec_from_home": None if self.home is None else round(self.home.dec_deg(), 1)}
