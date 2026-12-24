"""The imaging run: expose, close guard, dither, settle, gap. Port of the ESP32 StarGuider.ino state machine.

Safety rules (same as the ESP32 version):
  - the optos and the DEC motor are inhibited from just before the shutter opens until the close guard
    after the camera has reported the new files, so nothing can move during an exposure
  - no dither after the last frame
  - stop ends an open exposure early but still closes the shutter properly and waits out the guard
  - pause takes effect after the current frame
The camera, ST-4 driver, DEC motor, clock and sleep are passed in, so tests can use fakes.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import asdict, dataclass

from .dither import DitherPlanner, Rates, arcsec_per_pixel

SIDEREAL_ARCSEC_PER_S = 15.04


@dataclass
class Settings:
    sub_s: float = 120.0
    num_subs: int = 30
    gap_s: float = 3.0              # minimum time from shutter close to the next exposure
    pre_delay_s: float = 0.0
    dither_every: int = 2           # 0 = off
    max_dither_px: float = 10.0
    min_step_px: float = 4.0
    settle_s: float = 5.0
    close_guard_s: float = 0.5
    focal_mm: float = 50.0
    pixel_um: float = 4.3
    sensor_width_px: int = 5184     # the sensor's full width in pixels (with pixel_um gives the field of view)
    guide_rate: float = 0.5         # x sidereal
    ra_plus_cal: float = 0.0        # measured arcsec/s; 0 = use guide_rate
    ra_minus_cal: float = 0.0
    st4_outputs: str = "optos"      # which board switches the ST-4 lines (rig/st4.py OUTPUTS): sets the GPIO pins
    ra_direction: str = "normal"    # "reversed" swaps RA+ and RA- (instead of swapping two wires)
    dec_drive: str = "none"         # "none" (RA-only dithers), "st4" (DEC guide pulses on the ST-4 port), "stepper"
    dec_plus_cal: float = 0.0       # ST-4 DEC: measured arcsec/s; 0 = use guide_rate
    dec_arcsec_per_step: float = 0.0  # stepper: measured; 0 = DEC dithering off
    dec_backlash_steps: int = 0       # measured slack on reversal (half-steps); every DEC move ends in one direction
    site_lat: float = 0.0           # observing site, degrees (north +); 0,0 = not set
    site_lon: float = 0.0           # degrees (east of Greenwich +, west −)
    pa_exposure_s: float = 2.0      # exposure for polar alignment and pointing frames
    image_iso: str = "800"          # ISO set on the camera when a run starts ("" = leave the camera's own)
    pa_iso: str = "3200"            # ISO for polar alignment and pointing frames ("" = leave as it is)
    image_aperture: str = "4"       # f-number set when a run starts: sharper stars (21 Nov 2026 tests)
    pa_aperture: str = "2.8"        # f-number for alignment and pointing frames: more stars in a short frame
    image_format: str = "RAW + Large Fine JPEG"   # during runs: the large JPEG lets the rig watch the focus
    pa_format: str = "RAW + Smaller JPEG"         # alignment and pointing: the plate solver expects the small JPEG
    image_live_view: bool = False   # run frames from live view? Off: 23 Nov 2026 mirror-down frames were as sharp
                                    # (the 22 Nov soft frames were the homing), and live view warms the sensor
    refocus_pct: float = 15.0       # refocus during a run when stars grow this much (%) since its start; 0 = never
    first_frame_check: bool = True  # check the first frame of a run or filter test: plate solve and star size against
                                    # the last focus; stop if it fails (29 Nov 2026: 35 min of blurred subs went unnoticed)
    goto_dec_motor: bool = True     # Go to drives DEC with the motor (needs dec_arcsec_per_step); you turn RA
    goto_dec_max_deg: float = 45.0  # bigger DEC moves are left to you (cables, tripod legs); Go to also never
                                    # takes DEC more than 180° from home (rig.home)
    mount_usb: bool = False         # a Sky-Watcher Star Adventurer on the rig's USB (rig/swmount.py); off: the rig
                                    # never opens a USB-serial port, and every setting below that uses it is idle
    goto_ra_motor: bool = False     # Go to drives RA over the mount's USB too (Advanced firmware, switch in the
                                    # middle; 16 Dec 2026); off: you turn RA
    goto_ra_max_deg: float = 30.0   # bigger RA moves are left to you (cables, tripod legs); up to 360 lets Go to
                                    # go the long way round when the short way would wind RA past 180° from home
    goto_ra_rate: float = 72.0      # RA speed in Go to and the polar-alignment turn, × sidereal (72× = 18° a
                                    # minute). Followed exactly up to 72× (period 6); anything higher runs at the
                                    # mount's ceiling of ~74× (0.31°/s), low or high-speed mode (bench, 16 Dec 2026)
    goto_ra_takeup_deg: float = 0.5 # RA play: a backward move in Go to goes this much further and comes forward again,
                                    # so tracking starts with the gears already pressed. More than the play; 0 = off
    goto_min_alt_deg: float = 15.0  # with motors in Go to, targets lower than this (now) are refused
    pa_ra_motor: bool = False       # polar alignment turns RA itself between points (mount on USB, as Go to)
    pa_ra_turn_deg: float = 20.0    # how far, + forward (the way it tracks), − backward; at goto_ra_rate. 20° (~70 s)
                                    # finds the pole within ~3' (8' at worst; solver roll noise ~80", 16 Dec
                                    # 2026): fine at 50 mm; 30° for 135 mm or longer
    ra_dither_usb: bool = False     # dither RA over the mount's USB (exact, read from the mount) instead of ST-4;
                                    # falls back to ST-4 when no mount is on USB
    park_at_end: bool = False       # when a run finishes all its frames and it's a single run or a plan's last
                                    # panel left: Park (RA and DEC back to home, tracking off; 16 Dec 2026)
    mount_stop_at_end: bool = False # when a run finishes all its frames, stop the mount's tracking over USB
                                    # (needs the mount's mini-USB on the Pi; 15 Dec 2026)

    def rates(self, max_pulse_ms: int = 30000) -> Rates:
        nominal = self.guide_rate * SIDEREAL_ARCSEC_PER_S
        return Rates(
            arcsec_per_px=arcsec_per_pixel(self.pixel_um, self.focal_mm),
            ra_plus=self.ra_plus_cal or nominal,
            ra_minus=self.ra_minus_cal or nominal,
            dec_arcsec_per_step=self.dec_step_arcsec(),
            max_pulse_ms=max_pulse_ms,
        )


    def dec_step_arcsec(self) -> float:
        """Arcsec per DEC "step" for the dither planner; 0 = RA-only. On ST-4 a step is 1 ms of guide pulse."""
        if self.dec_drive == "st4":
            return (self.dec_plus_cal or self.guide_rate * SIDEREAL_ARCSEC_PER_S) / 1000.0
        if self.dec_drive == "stepper":
            return self.dec_arcsec_per_step
        return 0.0

    def sensor_width_mm(self) -> float:
        return self.pixel_um * self.sensor_width_px / 1000.0

    def fov_width_deg(self) -> float:
        return math.degrees(2 * math.atan(self.sensor_width_mm() / 2 / self.focal_mm))


class State:
    IDLE = "Idle"
    PRE_DELAY = "Waiting to start"
    EXPOSING = "Exposing"
    CLOSE_GUARD = "Shutter closing"
    DITHERING = "Dithering"
    SETTLING = "Settling"
    GAP = "Gap"
    PAUSED = "Paused"
    FOCUSING = "Refocusing"
    DONE = "Done"
    STOPPED = "Stopped"
    ERROR = "Error"


class Sequencer:
    def __init__(self, camera, st4, dec, settings: Settings, planner: DitherPlanner | None = None,
                 clock=time.monotonic, sleep=time.sleep, on_frame=None, log=None):
        self.camera, self.st4, self.dec = camera, st4, dec
        self.s = settings
        self.planner = planner or DitherPlanner()
        self.clock, self.sleep = clock, sleep
        self.on_frame = on_frame          # called with each Exposure (e.g. download + measure the JPEG)
        self.dither_wanted = None         # asked when a dither is due; False = skip it (no stars to dither for)
        self.between_frames = None        # called before each exposure after the first (e.g. a refocus); may block
        self.on_finish = None             # called with the final state when a run ends
        self._log = log or (lambda msg: None)
        self.state = State.IDLE
        self.frames_done = 0
        self.dithers = 0
        self.last_plan = None
        self.error = ""
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._cancel_exposure = threading.Event()
        self._thread: threading.Thread | None = None

    # ---------- control (safe to call from the web page thread) ----------
    def start(self):
        if self._thread and self._thread.is_alive():
            return False
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()
        return True

    def request_stop(self):
        self._stop.set()
        self._cancel_exposure.set()

    def request_pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    @property
    def busy(self) -> bool:
        return self.state not in (State.IDLE, State.DONE, State.STOPPED, State.ERROR)

    def status(self) -> dict:
        return {
            "state": self.state, "frame": self.frames_done, "total": self.s.num_subs,
            "dithers": self.dithers, "offset_px": self.planner.offset,
            "pause_requested": self._pause.is_set(), "error": self.error,
            "settings": asdict(self.s),
        }

    # ---------- the run ----------
    def log(self, msg):
        self._log(msg)

    def _wait_until(self, t_end: float) -> bool:
        """Sleep until t_end; returns False early if a stop is requested."""
        while self.clock() < t_end:
            if self._stop.is_set():
                return False
            self.sleep(min(0.1, t_end - self.clock()))
        return not self._stop.is_set()

    def _inhibit(self, on: bool):
        self.st4.set_inhibit(on)
        self.dec.set_inhibit(on)

    def run(self):
        self._stop.clear()
        self._cancel_exposure.clear()
        self.frames_done = self.dithers = 0
        self.error = ""
        self.planner.reset()
        self.log(f"Run: {self.s.num_subs} x {self.s.sub_s:g} s")
        try:
            if self.s.pre_delay_s > 0:
                self.state = State.PRE_DELAY
                if not self._wait_until(self.clock() + self.s.pre_delay_s):
                    return self._finish(State.STOPPED)

            while self.frames_done < self.s.num_subs:
                # ---- exposure ----
                self.state = State.EXPOSING
                self._inhibit(True)
                exp = self.camera.expose(self.s.sub_s, cancel=self._cancel_exposure,
                                         keep_live_view=self.s.image_live_view)
                self.state = State.CLOSE_GUARD
                guard_end = max(exp.closed, self.clock()) + self.s.close_guard_s
                self._wait_until_unconditional(guard_end)
                self._inhibit(False)
                if not exp.ok:
                    self.error = exp.error or "exposure failed"
                    self.log(f"Frame {self.frames_done + 1}: {self.error}")
                    return self._finish(State.ERROR)
                self.frames_done += 1
                self.log(f"Frame {self.frames_done}/{self.s.num_subs} done")
                if self.on_frame:
                    try:
                        self.on_frame(exp)
                    except Exception as e:  # a preview problem must not stop the run
                        self.log(f"Preview error: {e}")
                if self._stop.is_set():
                    return self._finish(State.STOPPED)

                last = self.frames_done >= self.s.num_subs
                # ---- dither ----
                if (not last and self.s.dither_every > 0 and self.frames_done % self.s.dither_every == 0):
                    if self.dither_wanted is None or self.dither_wanted():
                        self._dither()
                    else:
                        self.log("Dither skipped: no stars seen")
                    if self._stop.is_set():
                        return self._finish(State.STOPPED)
                if last:
                    break
                # ---- gap (counted from shutter close) ----
                self.state = State.GAP
                if not self._wait_until(exp.closed + self.s.gap_s):
                    return self._finish(State.STOPPED)
                # ---- anything that needs the camera between frames (a refocus) ----
                if self.between_frames:
                    try:
                        self.between_frames()
                    except Exception as e:
                        self.log(f"Between frames: {e}")
                    if self._stop.is_set():
                        return self._finish(State.STOPPED)
                # ---- pause between frames ----
                while self._pause.is_set() and not self._stop.is_set():
                    self.state = State.PAUSED
                    self.sleep(0.2)
                if self._stop.is_set():
                    return self._finish(State.STOPPED)
            return self._finish(State.DONE)
        except Exception as e:
            self.error = str(e)
            self.log(f"Run error: {e}")
            return self._finish(State.ERROR)

    def _wait_until_unconditional(self, t_end: float):
        while self.clock() < t_end:
            self.sleep(min(0.1, t_end - self.clock()))

    def _dither(self):
        self.state = State.DITHERING
        rates = self.s.rates(getattr(self.st4, "max_pulse_ms", 30000))
        plan = self.planner.plan(self.s.max_dither_px, self.s.min_step_px, rates)
        self.last_plan = plan
        if not plan.valid:
            self.log("Dither skipped (nothing to move)")
            return
        ra_ok = True
        if plan.pulse_ms:
            r = self.st4.pulse(plan.ra_plus, plan.pulse_ms)
            ra_ok = getattr(r, "name", r) == "OK"
            if not ra_ok:
                self.log(f"RA pulse refused: {r}")
        dec_moved = 0
        if plan.dec_steps:
            dec_moved = self.dec.move(plan.dec_steps)   # runs while the RA pulse is going
        self.st4.wait(timeout=plan.pulse_ms / 1000.0 * 1.5 + 10.0)
        if ra_ok and getattr(self.st4, "last_error", ""):
            ra_ok = False                               # a USB dither that failed part-way
        self.planner.apply(plan, ra_done=ra_ok, dec_steps_done=dec_moved)
        self.dithers += 1
        self.log(f"Dither {self.dithers}: RA{'+' if plan.ra_plus else '-'} {plan.pulse_ms} ms, "
                 f"DEC {plan.dec_steps:+d} {'ms' if self.s.dec_drive == 'st4' else 'steps'}"
                 f"{' (capped)' if plan.clamped else ''}; "
                 f"offset {self.planner.offset[0]:+.1f}, {self.planner.offset[1]:+.1f} px")
        self.state = State.SETTLING
        self._wait_until(self.clock() + self.s.settle_s)

    def _finish(self, state):
        self._inhibit(False)
        try:
            self.st4.stop()
            self.dec.stop()
        except Exception:
            pass
        self.state = state
        self.log(f"Run {state.lower()}")
        if self.on_finish:
            try:
                self.on_finish(state)
            except Exception as e:
                self.log(f"After the run: {e}")
        return state

    # rough estimate for the phone page
    def remaining_s(self) -> float:
        left = max(self.s.num_subs - self.frames_done, 0)
        if left == 0:
            return 0.0
        dither_s = 0.0
        if self.s.dither_every > 0:
            r = self.s.rates()
            typical_ms = min(self.s.max_dither_px * r.arcsec_per_px / max(r.ra_plus, 1e-6) * 1000, r.max_pulse_ms)
            dither_s = (typical_ms / 1000 + self.s.settle_s) * math.ceil((left - 1) / self.s.dither_every)
        return left * self.s.sub_s + max(left - 1, 0) * self.s.gap_s + dither_s
