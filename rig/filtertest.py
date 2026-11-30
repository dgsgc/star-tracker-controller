"""Filter test: how a narrowband filter's signal falls off across the frame (band shift).

You centre a bright emission nebula; the rig then steps DEC so the nebula moves from the centre towards
the edge of the frame (set the camera so DEC runs along the frame's long side), taking a few frames at each position, then
comes back and shoots the centre again (to see whether the sky changed meanwhile). The frames are
measured afterwards on a computer: nebula against nearby stars at each position, after flat correction.
Needs the DEC stepper (a DEC move of several degrees by ST-4 guide pulses would take far too long).

Safety: the DEC motor is inhibited while the shutter is open; Stop ends the exposure (shutter closed
properly) and still returns DEC to where the test started.
"""
from __future__ import annotations

import csv
import math
import threading
import time
from datetime import datetime
from pathlib import Path

MAX_OFFSET_DEG = 14.0      # half the frame's long side is 12.5°: further puts the target outside it
SETTLE_S = 5.0             # after each DEC move, before the next exposure


def default_offsets():
    return [0.0, 4.0, 8.0, 12.0]


class FilterTest:
    def __init__(self, camera, dec, settings, log, sim: bool, is_busy=lambda: False, prepare_camera=None,
                 log_path: Path | None = None, sleep=time.sleep, check_first=None):
        self.camera, self.dec, self.s, self.log, self.sim = camera, dec, settings, log, sim
        self.is_busy = is_busy
        self.prepare_camera = prepare_camera or (lambda: None)
        self.log_path = log_path
        self.sleep = sleep
        self.check_first = check_first     # called with the first frame's Exposure: a problem message stops the test
        self.state = "idle"        # idle | moving | settling | exposing | returning
        self.message = ""
        self.plan = None           # {"offsets", "frames", "exposure"}
        self.position = None       # index into the positions being shot (the last one is the centre again)
        self.frame = 0             # frames done at the current position
        self.done = 0
        self.total = 0
        self.offset_deg = 0.0      # where DEC is now, from the start (degrees)
        self.files = []            # [{"pos", "offset", "file"}]
        self.test_id = None
        self._steps_out = 0        # half-steps moved away from the start, to undo
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread = None

    @property
    def active(self) -> bool:
        return self.state != "idle"

    def status(self) -> dict:
        return {"state": self.state, "message": self.message, "plan": self.plan, "position": self.position,
                "frame": self.frame, "done": self.done, "total": self.total,
                "offset_deg": round(self.offset_deg, 2), "files": self.files[-12:], "test_id": self.test_id}

    # ---------------- commands ----------------
    def command(self, c: str, body: dict | None = None) -> str | None:
        body = body or {}
        if c == "stop":
            if self.active:
                self._stop.set()
                self._cancel.set()
                if self.state == "moving":
                    self.dec.stop()             # an outward move stops; the move back always runs
                self.message = "Stopping: closing the shutter, then DEC goes back to where it started"
            return None
        if c != "start":
            return f"Unknown command {c}"
        if self.active:
            return "The filter test is already running"
        if self.is_busy():
            return "The camera is in use (a run, polar alignment, pointing or focus): stop it first"
        if getattr(self.s, "dec_drive", "stepper") != "stepper":
            return "The filter test needs a DEC stepper motor (DEC drive in Settings)"
        if not self.s.dec_arcsec_per_step:
            return "The DEC motor isn't calibrated (DEC arcsec per step is 0 in Settings)"
        try:
            exposure = float(body.get("exposure", 120))
            frames = int(body.get("frames", 3))
            offsets = [float(x) for x in body.get("offsets", default_offsets())]
        except (TypeError, ValueError):
            return "Exposure, frames and positions must be numbers"
        if not 1 <= exposure <= 600:
            return "Exposure must be 1–600 s"
        if not 1 <= frames <= 20:
            return "Frames per position must be 1–20"
        if not offsets or offsets[0] != 0 or any(b <= a for a, b in zip(offsets, offsets[1:])):
            return "Positions must start at 0 and go up"
        if offsets[-1] > MAX_OFFSET_DEG:
            return f"The furthest position can be at most {MAX_OFFSET_DEG:g}°"
        try:
            self.prepare_camera()
        except Exception as e:
            return f"Couldn't set up the camera: {e}"
        self.plan = {"offsets": offsets, "frames": frames, "exposure": exposure}
        self.total = (len(offsets) + 1) * frames
        self.done, self.frame, self.position, self.files = 0, 0, 0, []
        self.offset_deg, self._steps_out = 0.0, 0
        self.test_id = datetime.now().strftime("%Y-%m-%d %H:%M")
        self._stop.clear()
        self._cancel.clear()
        self.state = "moving"
        self.message = "Starting"
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        mins = (self.total * (exposure + 3) + offsets[-1] * 2 * 3600 * 0.008 / 2 / abs(self.s.dec_arcsec_per_step)) / 60
        self.log(f"Filter test started: positions {', '.join(f'{o:g}°' for o in offsets)} and the centre again, "
                 f"{frames} × {exposure:g} s each ({'under a minute' if mins < 1 else f'about {mins:.0f} min'})")
        return None

    # ---------------- the test ----------------
    def half_steps_for(self, deg: float) -> int:
        """DEC half-steps for a move of `deg` degrees, signed so positive degrees go the way positive
        calibration says (dec_arcsec_per_step < 0 flips it)."""
        a = self.s.dec_arcsec_per_step
        # An even count: in full-step drive the motor moves two half-steps at a time, so an odd count
        # would always come up one short (24 Nov 2026, found in simulation).
        return int(round(deg * 3600 / abs(a) / 2)) * 2 * (1 if a > 0 else -1)

    def _move(self, half_steps: int) -> int:
        """Move in chunks the motor accepts. Returns the half-steps actually made."""
        made = 0
        limit = max(2, int(getattr(self.dec, "max_steps", 40000)) // 2 * 2)
        left = half_steps
        while left:
            chunk = max(-limit, min(limit, left))
            got = self.dec.move(chunk)
            made += got
            if got != chunk:
                break
            left -= chunk
        return made

    def _offset_now(self) -> float:
        return self._steps_out * self.s.dec_arcsec_per_step / 3600

    def _fail(self, msg):
        self.message = msg
        self.log(f"Filter test: {msg}")
        self._failed = msg
        self._stop.set()

    def _run(self):
        offsets, frames, exposure = self.plan["offsets"], self.plan["frames"], self.plan["exposure"]
        positions = offsets + [0.0]
        last = len(positions) - 1
        self._failed = ""
        try:
            for i, off in enumerate(positions):
                if self._stop.is_set():
                    break
                self.position, self.frame = i, 0
                if i == last:
                    if not self._return_to_start():
                        self._fail("DEC didn't get back to the start: the last centre frames weren't taken")
                        break
                elif i:
                    want = self.half_steps_for(off) - self._steps_out
                    self.state = "moving"
                    self.message = f"Moving DEC to {off:g}° from the start"
                    made = self._move(want)
                    self._steps_out += made
                    self.offset_deg = self._offset_now()
                    if made != want:
                        if not self._stop.is_set():
                            self._fail(f"DEC move fell short ({made} of {want} half-steps)")
                        break
                    self.state = "settling"
                    self.message = f"At {off:g}°: letting the mount settle"
                    self.sleep(SETTLE_S)
                label = "centre again" if i == last else f"{off:g}°"
                for n in range(frames):
                    if self._stop.is_set():
                        break
                    self.state = "exposing"
                    self.message = f"Position {label}: frame {n + 1} of {frames}"
                    exp = self._expose(exposure)
                    if self._stop.is_set() and not self._failed:
                        break                      # stopped mid-exposure: don't count the cut-short frame
                    if not exp.ok:
                        self._fail(f"Exposure failed: {exp.error or 'no file'}")
                        break
                    raw = next((f[1] for f in exp.files if not f[1].lower().endswith((".jpg", ".jpeg"))), "")
                    name = raw or (exp.jpeg[1] if exp.jpeg else "?")
                    self.frame, self.done = n + 1, self.done + 1
                    rec = {"pos": i, "offset": round(off, 2), "file": name, "again": i == last}
                    self.files.append(rec)
                    self._record(rec, exposure)
                    if self.done == 1 and self.check_first:
                        self.message = "Checking the first frame (plate solve and star size)"
                        problem = self.check_first(exp)
                        if problem:
                            self._fail(problem)
                            break
        except Exception as e:
            self._fail(f"stopped by an error: {e}")
        finally:
            nf = f"{self.done} frame{'' if self.done == 1 else 's'}"
            back = True
            try:
                back = self._return_to_start()
            except Exception as e:
                self.log(f"Filter test: return move failed: {e}")
                back = False
            if not back:
                self.message = (f"DEC did NOT get back to the start ({self._offset_now():+.2f}°): "
                                f"move it back by hand. {nf} taken")
            elif self._failed:
                self.message = f"{self._failed}. {nf} taken; DEC is back where it started"
            elif self._stop.is_set():
                self.message = f"Stopped after {nf}. DEC is back where it started"
            else:
                self.message = f"Done: {nf}. DEC is back where it started"
            self.log(f"Filter test: {self.message}")
            self.state = "idle"

    def _return_to_start(self) -> bool:
        if not self._steps_out:
            return True
        self.state = "returning"
        self.message = "Moving DEC back to where the test started"
        self.dec.set_inhibit(False)
        made = self._move(-self._steps_out)       # the motor clears its own stop flag when a move begins
        self._steps_out += made
        self.offset_deg = self._offset_now()
        return self._steps_out == 0

    def _expose(self, seconds):
        self.dec.set_inhibit(True)
        try:
            return self.camera.expose(seconds, cancel=self._cancel)
        finally:
            self.dec.set_inhibit(False)
            if not self._stop.is_set():
                self._cancel.clear()

    def _record(self, rec, exposure):
        if not self.log_path:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.log_path.exists()
            with open(self.log_path, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["test", "time", "position", "offset_deg", "centre_again", "file", "exposure_s"])
                w.writerow([self.test_id, datetime.now().strftime("%H:%M:%S"), rec["pos"], rec["offset"],
                            "yes" if rec["again"] else "", rec["file"], f"{exposure:g}"])
        except OSError as e:
            self.log(f"Filter test: couldn't write {self.log_path} ({e})")
