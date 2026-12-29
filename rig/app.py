"""Rig web app: the phone page plus a small JSON API, on Python's built-in HTTP server.

Run on the Pi:   ~/star-tracker-controller/venv/bin/python -m rig.app  (real camera, tracker and DEC motor)
Simulation:      python3 -m rig.app --sim [--tracker] [--port 8080]      (fakes only; nothing moves; works on the Mac)

Endpoints:
  GET  /           the page
  GET  /status     JSON status (polled every second by the page)
  GET  /settings   JSON settings
  POST /settings   JSON settings (refused while a run is going)
  POST /cmd        {"c": "start" | "pause" | "resume" | "stop" | "shutdown" | "mount_stop" | "mount_track"}
                   (shutdown: powers the Pi off when idle; mount_*: the tracker over USB, not during a run)
  POST /polar      {"c": "start" | "next" | "update" | "live" | "stop"}   (polar alignment)
  POST /focus      {"c": "move", "dir": "Near"|"Far", "size": 1|2|3, "count": n} | {"c": "measure" | "home" | "auto" | "stop"}
                   (drives the STM lens's focus motor; measures star sizes)
  POST /plan       a send file from the Astro Target Planner (format asiair-plan-sender v1); stored only.
                   Allowed from the planner opened on localhost (CORS), as well as from this page.
  GET  /plan/add#p=<base64url send file>&id=<id>   a page that shows the plan and saves it with POST /plan.
                   The planner opens it in a new tab (an https page can't post to the rig itself); the plan stays
                   in the fragment, so it never reaches the server until Save. Tells the planner tab when saved.
  POST /plan/check the same send file: validates it and says what would be stored, storing nothing
  Every POST from another website's page is refused (Origin header not this rig or localhost); scripts and
  tools that send no Origin are fine.
  POST /time       {"ms": phone time}: sets the Pi's clock from the phone when it has no internet time
  GET  /camera     the camera's settings the page can change (with the camera's own choices), facts, warnings
  POST /camera     {"name": ..., "value": ...}  change one (refused while the camera is in use)
  GET  /network    which WiFi the Pi is on, and the field hotspot's name and password
  GET  /wifi       {"saved": [...]}: the WiFi networks saved on the Pi (names only, never passwords)
  POST /wifi       {"c": "scan"} | {"c": "add", "ssid": ..., "password": ...} | {"c": "remove", "id": ...}
  GET  /plans      stored plans and the active one;  POST /plans {"c": "select" | "delete", "id": ...}
  POST /point      push-to a panel of the active plan: {"c": "goto", "index": n} | {"c": "update" | "live" | "stop"}
                   | {"c": "shoot", "index": n}  (sets sub length and count from the plan and starts the run;
                   each frame is recorded against the panel)
  GET  /latest.jpg the last run frame's JPEG (kept in memory; 404 until the first frame)
  GET  /files      {"files": [{"folder", "name"}]}: everything on the camera's card (read-only)
  GET  /file?folder=...&name=...   one file off the card (a RAW for a computer: tools/fetch_frames.py). Never deletes.
                   During a run it waits for the gap between frames, which it lengthens by the copy time.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import collections
import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.parse
from dataclasses import asdict, fields, replace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .cameracheck import CheckSession
from .camera import SETTABLE, CameraError, Exposure, config_warnings
from .decdrive import DRIVES, make_dec
from .filtertest import FilterTest
from .focus import REF_TOLERANCE, FocusSession, jpeg_centre_grey, star_list, star_size, to_crop, trail_px, typical_star
from . import hostinfo, memory
from .dithercheck import DitherCheck
from .gpio import FakeBackend
from .plans import PlanError, PlanStore, parse_send_file
from .pointing import PointingSession
from .polar_session import PolarSession
from .savefile import save_text
from .sequencer import Sequencer, Settings, State
from .swmount import MountLink, RaGuide
from .wifi import SimWifi, Wifi, WifiError

PAGE = (Path(__file__).parent / "page.html").read_bytes()
PLAN_ADD = (Path(__file__).parent / "plan_add.html").read_bytes()


def _csp_for(page: bytes) -> str:
    """A strict policy for a page whose only script and style are inline: allow exactly those, by hash."""
    def hashes(tag):
        found = re.findall(rb"<" + tag + rb">(.*?)</" + tag + rb">", page, re.S)
        return " ".join("'sha256-" + base64.b64encode(hashlib.sha256(x).digest()).decode() + "'" for x in found)
    return (f"default-src 'none'; script-src {hashes(b'script')}; style-src {hashes(b'style')}; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


PLAN_ADD_HEADERS = {"Content-Security-Policy": _csp_for(PLAN_ADD), "X-Frame-Options": "DENY",
                    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
from .plans import DATA_DIR
SETTINGS_PATH = Path(os.environ.get("RIG_SETTINGS", DATA_DIR / "settings.json"))
FOCUS_LOG_PATH = Path(os.environ.get("RIG_FOCUS_LOG", DATA_DIR / "star_sizes.csv"))
PI_FRAMES_PATH = Path(os.environ.get("RIG_PI_FRAMES", DATA_DIR / "frames"))   # RAWs from cameras that don't use their card
FILTER_TEST_PATH = Path(os.environ.get("RIG_FILTER_TEST_LOG", DATA_DIR / "filter_test.csv"))


class SimCamera:
    """Stands in for the 60D: 'exposes' for the requested time and reports two new files."""
    def __init__(self):
        self.n = 0
        self.files = []

    def expose(self, seconds, cancel=None, keep_live_view=False):
        exp = Exposure(requested_s=seconds, opened=time.monotonic())
        while time.monotonic() - exp.opened < seconds:
            if cancel is not None and cancel.is_set():
                break
            time.sleep(0.05)
        exp.closed = time.monotonic()
        self.n += 1
        exp.files = [("/sim", f"IMG_{self.n:04d}.CR2"), ("/sim", f"IMG_{self.n:04d}.JPG")]
        self.files += exp.files
        exp.ok = True
        return exp

    def list_files(self):
        return list(self.files)

    def download(self, folder, name):
        if (folder, name) not in self.files:
            raise CameraError(f"no file {name} on the card")
        if not name.endswith(".JPG"):
            return f"sim raw {name}\n".encode()
        try:                            # a dark frame with a few stars, so the page has something to show
            from PIL import Image, ImageDraw
            im = Image.new("RGB", (480, 320), (12, 14, 20))
            d = ImageDraw.Draw(im)
            rng = np.random.default_rng(int(name[4:8]))
            for x, y in rng.integers(0, (480, 320), (60, 2)):
                d.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(230, 230, 240))
            d.text((8, 300), f"simulation {name}", fill=(150, 150, 160))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=80)
            return buf.getvalue()
        except ImportError:
            return b""

    def status(self):
        return {"batterylevel": "sim", "availableshots": "sim", "iso": self.cfg["iso"],
                "imageformat": self.cfg["imageformat"], "autoexposuremode": "Bulb"}

    # a pretend 60D's settings, so the Camera screen can be tried in simulation
    CHOICES = {
        "iso": ["Auto", "100", "200", "400", "800", "1600", "3200", "6400"],
        "aperture": ["1.8", "2", "2.2", "2.5", "2.8", "3.2", "3.5", "4", "5.6", "8"],
        "whitebalance": ["Auto", "Daylight", "Shadow", "Cloudy", "Tungsten", "Fluorescent", "Flash", "Manual",
                         "Color Temperature"],
        "imageformat": ["Large Fine JPEG", "RAW", "RAW + Large Fine JPEG", "RAW + Smaller JPEG"],
        "picturestyle": ["Standard", "Portrait", "Landscape", "Neutral", "Faithful", "Monochrome"],
        "drivemode": ["Single", "Continuous", "Timer 10 sec", "Timer 2 sec"],
        "colorspace": ["sRGB", "AdobeRGB"],
    }
    cfg = {"iso": "1600", "aperture": "2.8", "whitebalance": "Daylight", "imageformat": "RAW + Smaller JPEG",
           "picturestyle": "Standard", "drivemode": "Single", "colorspace": "sRGB"}

    def describe(self):
        self.cfg = dict(self.cfg)
        settable = {k: {"label": SETTABLE[k], "value": v, "choices": self.CHOICES[k], "readonly": False}
                    for k, v in self.cfg.items()}
        info = {"autoexposuremode": {"label": "Mode dial", "value": "Bulb"},
                "focusmode": {"label": "Focus mode", "value": "Manual"},
                "lensname": {"label": "Lens", "value": "EF50mm f/1.8 STM (sim)"},
                "batterylevel": {"label": "Battery", "value": "sim"}}
        return {"settable": settable, "info": info,
                "warnings": config_warnings({**self.cfg, "autoexposuremode": "Bulb"})}

    def set_setting(self, name, value):
        if name not in self.CHOICES:
            raise CameraError(f"{name} can't be set from the page")
        if value not in self.CHOICES[name]:
            raise CameraError(f"{SETTABLE[name]} can't be {value}")
        self.cfg = {**self.cfg, name: value}
        return value

    def ensure(self, name, value):
        if value:
            self.set_setting(name, value)

    def close(self):
        pass


class Log:
    def __init__(self, size=60):
        self.lines = collections.deque(maxlen=size)
        self.seq = 0
        self._lock = threading.Lock()

    def __call__(self, msg):
        with self._lock:
            self.lines.append(time.strftime("%H:%M:%S ") + msg)
            self.seq += 1


def load_settings() -> Settings:
    s = Settings()
    try:
        data = json.loads(SETTINGS_PATH.read_text())
        for f in fields(Settings):
            if f.name in data:
                setattr(s, f.name, type(getattr(s, f.name))(data[f.name]))
    except FileNotFoundError:
        pass
    except Exception as e:
        print("settings file unreadable, using defaults:", e)
    return s


def save_settings(s: Settings):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    save_text(SETTINGS_PATH, json.dumps(asdict(s), indent=1))


LIMITS = {  # name: (min, max)
    "sub_s": (1, 3600), "num_subs": (1, 9999), "gap_s": (0, 600), "pre_delay_s": (0, 7200),
    "dither_every": (0, 100), "max_dither_px": (0, 100), "min_step_px": (0, 100), "settle_s": (0, 120),
    "close_guard_s": (0.2, 10), "focal_mm": (5, 2000), "pixel_um": (1, 20), "guide_rate": (0.05, 2),
    "dec_arcsec_per_step": (-100, 100),
    "dec_backlash_steps": (0, 5000), "goto_dec_max_deg": (1, 180), "goto_min_alt_deg": (0, 80),
    "goto_ra_max_deg": (1, 360), "goto_ra_rate": (2, 74), "goto_ra_takeup_deg": (0, 3), "pa_ra_turn_deg": (-120, 120), "sensor_width_px": (500, 20000),
    "site_lat": (-90, 90), "site_lon": (-180, 180), "pa_exposure_s": (0.5, 30), "refocus_pct": (0, 100),
    "darks_at_end": (0, 200),
}


class Rig:
    def __init__(self, sim: bool, tracker: bool = False):
        self.sim = sim
        self.wifi = SimWifi() if sim else Wifi()
        self.log = Log()
        if sim:
            self.backend = FakeBackend()
            self.camera = SimCamera()
        else:
            from .gpio import LgpioBackend
            from .othercams import AutoCamera
            self.backend = LgpioBackend()
            self.camera = AutoCamera(PI_FRAMES_PATH)
            try:
                self.camera.connect()
                self.log(f"Camera connected: {self.camera.name}")
            except Exception as e:
                self.log("Camera not found yet: switch it on (mode dial on B, or M if it has no B); it connects by itself")
                self._note_camera_problem(e)
        self.settings = load_settings()
        self.settings_rev = 0         # goes up with each change, so other phones' pages read them again
        if self.settings.dec_drive not in DRIVES:
            self.settings.dec_drive = "none"
        self.dec = make_dec(self.settings.dec_drive, self.backend, self.settings.dec_backlash_steps)
        from .home import Home
        self.home = Home(None if sim else SETTINGS_PATH.parent / "home.json",
                         arcsec_per_step=lambda: self.settings.dec_arcsec_per_step, log=self.log)
        self._hook_dec_home()
        self.mount = MountLink(sim, self.log)
        self.mount.sim_plugged = sim and tracker
        if sim and tracker:
            self.settings.tracker_seen = True
        self.mount.home = self.home
        self.ra = RaGuide(self.mount, settings=lambda: self.settings, log=self.log)
        self.seq = Sequencer(self.camera, self.ra, self.dec, self.settings, log=self.log)
        self.seq.can_dither = self.mount.present
        solver = None
        if not sim:
            from .solver import Solver
            solver = Solver()
            threading.Thread(target=self._preload_solver, args=(solver,), daemon=True).start()
        self.solver = solver
        self.polar = PolarSession(self.camera, self.settings, self.log, sim, solver=solver, ra=self.mount,
                                  is_busy=lambda: self.seq.busy or self.pointing.active or self.focus.active
                                  or self.ftest.active or self.check.active)
        self.pointing = PointingSession(self.camera, self.settings, self.log, sim, solver=solver,
                                        is_busy=lambda: self.seq.busy or self.polar.active or self.focus.active
                                        or self.ftest.active or self.check.active,
                                        fov_width_deg=self.fov_width_deg, dec=self.dec, ra=self.mount,
                                        home=self.home)
        self.focus = FocusSession(self.camera, self.settings, self.log, sim,
                                  is_busy=lambda: self.seq.busy or self.polar.active or self.pointing.active
                                  or self.ftest.active or self.check.active)
        self.ftest = FilterTest(self.camera, self.dec, self.settings, self.log, sim,
                                is_busy=lambda: self.seq.busy or self.polar.active or self.pointing.active
                                or self.focus.active or self.check.active, prepare_camera=self._imaging_camera, log_path=FILTER_TEST_PATH,
                                check_first=self._check_filter_test_frame)
        self._cam_lock = threading.Lock()       # the status loop, against the camera check taking the camera over
        self.check = CheckSession(self._release_camera, sim=sim, log=self.log,
                                  is_busy=lambda: self.seq.busy or self.polar.active or self.pointing.active
                                  or self.focus.active or self.ftest.active or self.plan_run["active"])
        self.polar.before_frame = self._alignment_camera
        self.pointing.before_frame = self._alignment_camera
        self.plans = PlanStore()
        self.plan_run = {"active": False, "panel": None, "message": ""}   # Run whole plan (16 Dec 2026)
        self._plan_stop = threading.Event()
        self._limit_hit = False       # tracking reached the wind-up limit: the run was stopped, park after it
        self._run_no = 0              # counts the runs: a slow check of an old run's frame mustn't stop the next one
        self.calib = None             # "flats", "flatdarks" or "darks" while (and after) such a set runs
        self.darks_due = None         # {"seconds", "count"} once the lights are done, if Darks after the last run is on
        self.shooting = None          # (plan id, panel index) the current run's frames count towards
        self.seq.on_frame = self._on_frame
        self.dither_check = DitherCheck(self.log)
        self.seq.dither_wanted = self.dither_check.wanted
        self._ff_lock = threading.Lock()
        self._measuring = threading.Lock()
        self._last_refocus = -1e9
        self.seq.between_frames = self._between_frames
        self.seq.on_finish = self._run_finished
        self._reset_frame_focus()
        self.cam_status = {}
        self.latest = None            # (file name, JPEG bytes, wall time) of the last run frame
        self._file_lock = threading.Lock()
        threading.Thread(target=self._camera_status_loop, daemon=True).start()
        if not sim:
            threading.Thread(target=self._tracker_loop, daemon=True).start()
        self.log("Simulation started: nothing is connected" if sim else "Rig started")

    def _preload_solver(self, solver):
        try:
            secs = solver.preload(self.settings.focal_mm, self.settings.sensor_width_mm())
            if secs is not None:
                self.log(f"Plate solver ready ({secs:.0f} s to load)")
        except Exception as e:
            self.log(f"Plate solver didn't load: {e}")

    def set_time(self, phone_ms) -> dict:
        if self.sim:
            return {"changed": False, "reason": "simulation"}
        r = hostinfo.set_from_phone(phone_ms)
        if r.get("changed"):
            self.log(f"Clock set from the phone (it was {abs(r['offset_s']):.0f} s "
                     f"{'slow' if r['offset_s'] > 0 else 'fast'})")
        elif r.get("reason", "").startswith("couldn't"):
            self.log(f"Clock: {r['reason']}")
        return r

    def network(self) -> dict:
        return {**({"connection": "simulation", "hotspot": False, "address": None} if self.sim
                   else hostinfo.network()), "field_wifi": hostinfo.hotspot_conf()}

    _camera_problem = ""

    def _note_camera_problem(self, e):
        """Say once why a camera that is plugged in can't be used (not when there's simply none there)."""
        if isinstance(e, CameraError) and "not found" not in str(e) and str(e) != self._camera_problem:
            self._camera_problem = str(e)
            self.log(f"Camera: {e}")

    def _release_camera(self):
        """The camera check opens the camera itself. The status loop connects it again afterwards."""
        with self._cam_lock:
            self.cam_status = {}
            if not self.sim:
                try:
                    self.camera.close()
                except Exception:
                    pass                      # it has let go of the camera all the same

    def _look_for_tracker(self):
        """Notice a tracker being plugged in or unplugged, and remember that this rig has one."""
        self.mount.look()
        if self.mount.present() and not self.settings.tracker_seen:
            self.settings.tracker_seen = True
            save_settings(self.settings)
            self.settings_rev += 1

    def _tracker_loop(self):
        while True:
            try:
                self._look_for_tracker()
            except Exception as e:
                self.log(f"Looking for a tracker: {e}")
            time.sleep(3)

    def _camera_status_loop(self):
        """Refresh the camera status between exposures, and (re)connect if the camera appears later
        or was unplugged: the Pi may boot before the camera is switched on."""
        while True:
            with self._cam_lock:
                self._refresh_camera()
            time.sleep(10)

    def _refresh_camera(self):
        if (self.seq.state not in (State.EXPOSING, State.CLOSE_GUARD) and not self.seq.busy
                and not self.polar.active and not self.pointing.active and not self.focus.active
                and not self.ftest.active and not self.check.active):
            try:
                if not self.sim and not self.camera.connected:
                    self.camera.connect()
                    self._camera_problem = ""
                    self.log(f"Camera connected: {self.camera.name}")
                self.cam_status = self.camera.status()
                if not self.sim and not any(self.cam_status.values()):
                    raise RuntimeError("camera not answering")
            except Exception as e:
                if not self.sim and not self.camera.connected:
                    self._note_camera_problem(e)
                if not self.sim and self.camera.connected:
                    self.log("Camera lost: check it's on and the USB cable")
                    try:
                        self.camera.close()
                    except Exception:
                        pass                  # it has let go of the camera all the same
                self.cam_status = {}

    def status(self) -> dict:
        st = self.seq.status()
        st.update(busy=self.seq.busy, remaining_s=self.seq.remaining_s(), camera=self.cam_status,
                  simulation=self.sim, log=list(self.log.lines), log_seq=self.log.seq,
                  ra_moving=self.ra.pulsing, dec_moving=self.dec.moving, polar=self.polar.status(),
                  plans=self.plans.summary(), pointing=self.pointing.status(), focus=self.focus.status(),
                  filter_test=self.ftest.status(), camera_check=self.check.status(), mount=self.mount.status(),
                  tracker={**self.mount.tracker(),
                           "missing": self.settings.tracker_seen and not self.mount.present()},
                  frame_focus=self.frame_focus,
                  latest=None if not self.latest else {"file": self.latest[0],
                                                       "time": time.strftime("%H:%M:%S", time.localtime(self.latest[2]))},
                  shooting=None if not self.shooting else {"plan": self.shooting[0], "index": self.shooting[1]},
                  plan_run=dict(self.plan_run), calib=self.CALIB.get(self.calib) if self.seq.busy else None,
                  darks_due=self.darks_due, settings_rev=self.settings_rev)
        st.pop("settings", None)
        return st

    def card_files(self) -> list:
        """Everything on the card, for tools/fetch_frames.py on a computer."""
        if not self.sim and not self.camera.connected:
            raise CameraError("Camera not connected: switch it on and check the USB cable")
        return [{"folder": f, "name": n} for f, n in self.camera.list_files()]

    def card_file(self, folder: str, name: str) -> bytes:
        """One file off the card, one at a time (a RAW is about 25 MB and the Pi has 512 MB). Never deletes."""
        if not re.fullmatch(r"/[\w/]*", folder or "") or ".." in folder or not re.fullmatch(r"[\w.-]+", name or ""):
            raise CameraError("bad file name")
        if not self.sim and not self.camera.connected:
            raise CameraError("Camera not connected: switch it on and check the USB cable")
        with self._file_lock:
            return self.camera.download(folder, name)

    def fov_width_deg(self) -> float:
        return self.settings.fov_width_deg()

    def receive_plan(self, data: dict) -> dict:
        """Store plans from the planner. Only stores: nothing starts."""
        plans, warnings = parse_send_file(data, self.fov_width_deg())
        self.plans.add(plans)
        names = ", ".join(f"{p['name']} ({len(p['panels'])} panel{'s' if len(p['panels']) != 1 else ''})" for p in plans)
        self.log(f"Plan received: {names}")
        for w in warnings:
            self.log(f"Plan note: {w}")
        return {"ok": True, "received": [{"name": p["name"], "panels": len(p["panels"])} for p in plans],
                "warnings": warnings}

    def check_plan(self, data: dict) -> dict:
        """What receive_plan would store, without storing it (for the /plan/add page)."""
        plans, warnings = parse_send_file(data, self.fov_width_deg())
        names = {q["name"] for q in self.plans.plans}
        return {"ok": True, "warnings": warnings,
                "plans": [{"name": p["name"], "panels": len(p["panels"]), "stored": p["name"] in names,
                           "light": (f"{p['exposure']['exposure']:g} s x {p['exposure']['count']}"
                                     if p["exposure"] else None)} for p in plans]}

    def _panels_left(self) -> int:
        """Panels of the plan being shot that still want frames (0 for a run that isn't from a plan)."""
        if not self.shooting:
            return 0
        p = self.plans.get(self.shooting[0])
        return 0 if not p else sum(1 for x in p["panels"] if not x.get("done"))

    def _run_finished(self, state):
        if self._limit_hit:
            self._limit_hit = False
            self.log("Tracking reached the wind-up limit: parking")
            err = self.pointing.command("park")
            if err:
                self.log(f"Park: {err}")
            return
        if self.calib:
            return                            # flats or darks: nothing to park or stop
        left = self._panels_left()
        if state == State.DONE and not left:
            self._offer_darks()
        if state == State.DONE and self.settings.park_at_end:
            if left:
                self.log(f"Run finished: {left} more panel{'s' if left > 1 else ''} to shoot in the plan, so not parking")
                return
            self.log("Run finished: parking (RA and Dec back to home, tracking off)")
            err = self.pointing.command("park")
            if err:
                self.log(f"Park: {err}")
                err = self.mount.stop_tracking()
                if err:
                    self.log(f"Mount: {err}")
            return
        if state == State.DONE and self.settings.mount_stop_at_end:
            self.log("Run finished: stopping the mount's tracking")
            err = self.mount.stop_tracking()
            if err:
                self.log(f"Mount: {err}")

    LIMIT_MARGIN_DEG = 3.0            # stop this far before the wind-up limit (a 5 min frame tracks 1.25°)

    def _check_wind_up(self):
        """During a run: if tracking has taken RA close to the wind-up limit from home, stop the run (it parks)."""
        if self.sim or self.home is None or not self.mount.present():
            return
        from .pointing import HOME_RANGE_DEG
        ra = self.home.ra_deg(self.mount.position_deg())
        if ra is not None and abs(ra) >= HOME_RANGE_DEG - self.LIMIT_MARGIN_DEG and not self._limit_hit:
            self._limit_hit = True
            self.log(f"RA is {ra:+.0f}° from home after tracking, near the {HOME_RANGE_DEG:.0f}° limit (cables): "
                     f"ending the run and parking")
            self._plan_stop.set()
            self.seq.request_stop()

    def _on_frame(self, exp):
        try:
            self._check_wind_up()
        except Exception as e:
            self.log(f"Wind-up check: {e}")
        try:
            self._watch_focus(exp)
        except Exception as e:
            self.log(f"Star size: couldn't copy the frame ({e})")
        if not self.shooting:
            return
        pid, idx = self.shooting
        p = self.plans.get(pid)
        if not p or idx >= len(p["panels"]):
            return
        want = (p.get("exposure") or {}).get("count") or self.settings.num_subs
        self.plans.record(pid, idx, 1, done=p["panels"][idx]["frames"] + 1 >= want)

    def _panel(self, index):
        p = self.plans.get()
        if not p:
            return None, None, "No plan: send one from the planner first"
        try:
            i = int(index)
            return p, i, None if 0 <= i < len(p["panels"]) else "No such panel"
        except (TypeError, ValueError):
            return p, None, "No panel chosen"

    def point(self, body: dict) -> str | None:
        c = str(body.get("c", ""))
        if c == "shoot":
            return self.shoot(body.get("index"))
        if c in ("park", "sethome") and (self.seq.busy or self.plan_run["active"]):
            return "A run is going: Park and Set home wait until it ends"
        if c == "runplan":
            return self.run_plan()
        if c == "stopplan":
            self._plan_stop.set()
            if self.plan_run["active"]:
                self.seq.request_stop()
                self.pointing.command("stop")
            return None
        target = None
        if c == "goto":
            p, i, err = self._panel(body.get("index"))
            if err:
                return err
            x = p["panels"][i]
            target = {"plan_id": p["id"], "index": i, "name": x["name"], "ra": x["ra"], "dec": x["dec"],
                      "angle": p.get("angle")}
        return self.pointing.command(c, target)

    # ---------------- Run whole plan ----------------
    def run_plan(self) -> str | None:
        """Go to each unfinished panel of the active plan in turn, shoot its frames, then the next; parks at the
        end if Park when the night's runs end is on. Stops on Stop, a failed run, or a panel it can't reach."""
        p = self.plans.get()
        if not p:
            return "No plan: send one from the planner first"
        if self.plan_run["active"] or self.seq.busy or self.pointing.active or self.check.active:
            return "Busy: a run, Go to or plan is already going"
        if not (self.pointing.auto_ra and self.pointing.auto_dec):
            return ("Run whole plan needs RA and DEC by motor in Go to (Settings), and the tracker on USB")
        if not any(not x.get("done") for x in p["panels"]):
            return f"Every panel of {p['name']} is done"
        self._plan_stop.clear()
        self.plan_run = {"active": True, "panel": None, "message": f"Starting {p['name']}"}
        threading.Thread(target=self._plan_loop, args=(p["id"],), daemon=True).start()
        return None

    def _plan_say(self, msg, panel=None):
        self.plan_run.update(message=msg, panel=panel)
        self.log(f"Plan: {msg}")

    def _wait(self, busy, step=0.5) -> bool:
        """Wait while busy(); False if the plan was stopped meanwhile."""
        while busy():
            if self._plan_stop.is_set():
                return False
            time.sleep(step)
        return not self._plan_stop.is_set()

    def _plan_loop(self, pid):
        skipped, done_all = [], False
        try:
            while not self._plan_stop.is_set():
                p = self.plans.get(pid)
                if not p:
                    self._plan_say("The plan was deleted: stopped")
                    return
                todo = [i for i, x in enumerate(p["panels"]) if not x.get("done") and i not in skipped]
                if not todo:
                    done_all = True
                    break
                i = todo[0]
                x = p["panels"][i]
                target = {"plan_id": pid, "index": i, "name": x["name"], "ra": x["ra"], "dec": x["dec"],
                          "angle": p.get("angle")}
                low = self.pointing._too_low(target)
                if low:
                    skipped.append(i)
                    self._plan_say(f"Skipping {x['name']}: {low}", x["name"])
                    continue
                self._plan_say(f"Go to {x['name']} ({len(todo)} panel{'s' if len(todo) > 1 else ''} left)", x["name"])
                for attempt in ("goto", "update"):
                    if attempt == "update" and self.pointing.result and self.pointing.result.get("on_target"):
                        break
                    err = self.pointing.command(attempt, target if attempt == "goto" else None)
                    if err:
                        self._plan_say(f"Go to {x['name']} refused: {err}. Plan stopped.", x["name"])
                        return
                    time.sleep(0.2)
                    if not self._wait(lambda: self.pointing.active):
                        self.pointing.command("stop")
                        self._plan_say("Plan stopped", x["name"])
                        return
                r = self.pointing.result
                if not r or not r.get("on_target"):
                    self._plan_say(f"Couldn't get onto {x['name']} ({self.pointing.message}). Plan stopped.", x["name"])
                    return
                self._plan_say(f"Shooting {x['name']}", x["name"])
                err = self.shoot(i)
                if err:
                    self._plan_say(f"Couldn't start {x['name']}: {err}. Plan stopped.", x["name"])
                    return
                time.sleep(0.5)
                if not self._wait(lambda: self.seq.busy or (self.seq._thread and self.seq._thread.is_alive()), 1.0):
                    self._plan_say("Plan stopped", x["name"])
                    return
                if self.seq.state != State.DONE:
                    self._plan_say(f"{x['name']} ended {self.seq.state.lower()}: plan stopped", x["name"])
                    return
            if done_all:
                if skipped:
                    self._plan_say(f"Plan done except {len(skipped)} panel(s) too low just now")
                    self._offer_darks()
                    if self.settings.park_at_end and not self._limit_hit:
                        self.pointing.command("park")
                else:
                    self._plan_say("Plan done")
            else:
                self._plan_say("Plan stopped")
        except Exception as e:
            self._plan_say(f"Plan stopped by an error: {e}")
        finally:
            self.plan_run["active"] = False

    def shoot(self, index) -> str | None:
        p, i, err = self._panel(index)
        if err:
            return err
        if self.seq.busy:
            return "A run is already going"
        panel = p["panels"][i]
        exp = p.get("exposure")
        if exp:
            left = exp["count"] - panel["frames"]
            if left <= 0:
                return f"{panel['name']} already has its {exp['count']} frames"
            err = self.set_settings({"sub_s": exp["exposure"], "num_subs": left})
            if err:
                return err
        err = self.command("start", shoot=(p["id"], i))
        if not err:
            self.log(f"Shooting {panel['name']}: {self.settings.num_subs} x {self.settings.sub_s:g} s")
        return err

    POWER_OFF = ["/usr/bin/systemctl", "poweroff"]

    def _may_power_off(self) -> bool:
        """Does sudo let us, without a password? (-l only asks; install.sh gives the permission.)"""
        try:
            return subprocess.run(["sudo", "-n", "-l", *self.POWER_OFF], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _power_off(self):
        """-l can say yes to a command that still needs the password, so say so if it fails here."""
        try:
            ok = subprocess.run(["sudo", "-n", *self.POWER_OFF], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if not ok:
            self.log("The Pi did NOT shut down: it wants a password. Run the installer again to fix it")

    def shutdown(self, power_off=None) -> str | None:
        """Power the Pi off cleanly (the page then says when it's safe to unplug). Refused while the camera is in use."""
        if self.seq.busy:
            return "Stop the run first"
        if self.polar.active or self.pointing.active or self.focus.active or self.ftest.active:
            return "Stop polar alignment, pointing, focusing or the filter test first"
        if self.check.active:
            return "Wait for the camera check to finish"
        if not self.sim and power_off is None:
            if not self._may_power_off():
                return "The Pi wants a password to shut down. Run the installer again to fix it"
            power_off = self._power_off
        self.log("Shutting down: keep the power on until the page says it's safe")
        if self.sim:
            return None
        def later():
            time.sleep(1.0)          # let the page get its reply first
            try:
                self.dec.close()
            except Exception:
                pass
            power_off()
        threading.Thread(target=later, daemon=True).start()
        return None

    # Camera preferences the rig applies itself: setting name -> camera setting ("" = leave the camera's own)
    PREFS = {"image_iso": "iso", "pa_iso": "iso", "image_aperture": "aperture", "pa_aperture": "aperture",
             "image_format": "imageformat", "pa_format": "imageformat"}
    FOCUS_WARN_PCT = 15      # star size growth (vs the run's first frames) that gets a warning when refocus is off
    REFOCUS_GAP_S = 20 * 60  # at most one automatic refocus in this time
    MIN_FRAME_STARS = 20     # fewer stars than this (thin cloud): logged, but not used to judge focus
    # 22 Nov 2026: a frame with 11 stars read 53" from the JPEG while its RAW measured 193".

    def _watch_focus(self, exp):
        """After each run frame: copy the JPEG (quick, in the gap between frames) and measure the star size
        in the background, to see whether focus drifts during the night."""
        if self.sim:
            data, name = None, f"sim {exp.files[-1][1] if exp.files else ''}"
            if exp.jpeg:
                jpeg = self.camera.download(*exp.jpeg)
                if jpeg:
                    self.latest = (exp.jpeg[1], jpeg, time.time())
        else:
            if not exp.jpeg:
                return
            data, name = self.camera.download(*exp.jpeg), exp.jpeg[1]
            self.latest = (name, data, time.time())      # shown on the page (Latest frame)
        if self.calib:
            return                      # no stars to measure or check
        panel = None
        if self.shooting:
            p = self.plans.get(self.shooting[0])
            if p and self.shooting[1] < len(p["panels"]):
                panel = p["panels"][self.shooting[1]]["name"]
        if not self._measuring.acquire(blocking=False):
            return                      # still measuring the last frame: skip this one (memory and CPU are tight)
        first = self.seq.frames_done == 1 and self.settings.first_frame_check
        run = self._run_no
        offset = self.seq.planner.offset        # where this frame was dithered to (the next dither comes any moment)
        def go():
            try:
                if first:
                    problem = self.check_first_frame(data)
                    if self._run_no != run:
                        return              # another run (or darks) began meanwhile: this one's frames don't matter to it
                    if problem and self.seq.busy:
                        self.seq.error = problem
                        self.log(f"Run stopped after the first frame: {problem}")
                        self.seq.request_stop()
                self._measure_frame(data, name, panel, offset)
            finally:
                memory.give_back()
                self._measuring.release()
        threading.Thread(target=go, daemon=True).start()

    def _measure_frame(self, data, name, panel, offset=(0.0, 0.0)):
        try:
            if self.sim:
                px, n = self.focus.sim_lens.fwhm_px(np.random.default_rng()), self.focus.sim_lens.stars
                scale = 1.0
                self.dither_check.frame(self.focus.sim_lens.points(offset), 5.0, offset)
            else:
                from PIL import Image
                w = Image.open(io.BytesIO(data)).size[0]
                g = jpeg_centre_grey(data, keep=0.6, red=self.settings.narrowband_red)
                del data
                stars, seen = star_list(g)
                trail = trail_px(g)
                if trail:
                    self.log(f"{name}: the stars are streaks about {trail:.0f} pixels long (tracking, a knock or a cable?)")
                level = float(np.median(g[::4, ::4]))
                del g
                res = typical_star(stars)
                scale = self.settings.sensor_width_px / w   # in full-resolution pixels, whatever the JPEG size
                self.dither_check.frame(seen, level, offset, scale)
                if res is None:
                    return
                px, n, _ = res
            arcsec = round(px * scale * self.focus.arcsec_per_px(), 1)
        except Exception as e:
            self.log(f"Star size: couldn't measure {name} ({e})")
            return
        with self._ff_lock:
            ff = self.frame_focus
            usable = n >= self.MIN_FRAME_STARS
            ff["last"] = {"arcsec": arcsec, "stars": n, "file": name, "usable": usable}
            if not usable:
                ff["skipped"] += 1
        if not usable:
            change = None
            self._log_frame(name, panel, arcsec, n, change)
            return
        with self._ff_lock:
            ff = self.frame_focus
            ff["history"] = (ff["history"] + [arcsec])[-200:]
            ff["counts"] = (ff["counts"] + [n])[-200:]
            h = ff["history"][ff["base_from"]:]
            if ff["baseline"] is None and len(h) >= 3:
                ff["baseline"] = float(np.median(h[:3]))
                ff["baseline_stars"] = float(np.median(ff["counts"][-3:]))
            if ff["baseline"] and len(h) >= 3:
                ff["change_pct"] = round((float(np.median(h[-3:])) / ff["baseline"] - 1) * 100)
                pct = self.settings.refocus_pct
                limit = pct if pct > 0 else self.FOCUS_WARN_PCT
                cloudy = float(np.median(ff["counts"][-3:])) < 0.5 * ff["baseline_stars"]
                if ff["change_pct"] > limit and not ff["warned"]:
                    ff["warned"] = True
                    if pct <= 0:
                        self.log(f"Stars are {ff['change_pct']}% larger than at the start of the run: focus may have drifted")
                    elif not getattr(self.camera, "can_focus", True):
                        self.log(f"Stars are {ff['change_pct']}% larger than at the start of the run: check the focus by hand")
                    elif cloudy:
                        self.log(f"Stars are {ff['change_pct']}% larger, but half the stars are gone (cloud?): not refocusing")
                    elif time.monotonic() - self._last_refocus < self.REFOCUS_GAP_S:
                        self.log(f"Stars are {ff['change_pct']}% larger: refocused less than 20 min ago, waiting")
                    else:
                        self._refocus_pending = True
                        self.log(f"Stars are {ff['change_pct']}% larger than at the start of the run: "
                                 "refocusing before the next frame")
                elif ff["change_pct"] < limit / 2:
                    ff["warned"] = False
            change = ff["change_pct"]
        self._log_frame(name, panel, arcsec, n, change)

    def check_first_frame(self, data) -> str | None:
        """The first frame of a run or filter test: are there real, sharp stars? A problem message, or None.

        Hot pixels and JPEG noise read as dozens of "stars" the size of focused ones (29 Nov 2026), so a size
        check alone passes a blurred frame. A plate solve needs a real star pattern, so: no solve, no go. If it
        solves, the star size is compared with the last auto focus (or refocus)."""
        ref = (self.focus.reference or {}).get("arcsec")
        try:
            if self.sim:
                lens = self.focus.sim_lens
                solved = lens.stars >= self.MIN_FRAME_STARS
                arcsec = round(lens.fwhm_px(np.random.default_rng()) * self.focus.arcsec_per_px(), 1)
            else:
                if not data:
                    return None
                from PIL import Image
                im = Image.open(io.BytesIO(data))
                w, h = im.size
                solved = None                       # no solver: skip that part
                if self.solver is not None:
                    im.draft("L", (1920, 1280))
                    small = im.convert("L")
                    if small.size[0] != 1920:
                        small = small.resize((1920, round(small.size[1] * 1920 / small.size[0])))
                    buf = io.BytesIO()
                    small.save(buf, "JPEG", quality=90)
                    del small
                    solved = self.solver.solve(buf.getvalue(), self.settings.focal_mm,
                                                self.settings.sensor_width_mm()) is not None
                del im
                g = jpeg_centre_grey(data, keep=0.6, red=self.settings.narrowband_red)
                res = star_size(g, exclude=to_crop(self.focus.hot_map, w, h, 0.6))
                del g
                arcsec = round(res[0] * (self.settings.sensor_width_px / w) * self.focus.arcsec_per_px(), 1) if res else None
        except Exception as e:
            self.log(f"First frame check: couldn't check it ({e})")
            return None
        if solved is False:
            return ("no star pattern found in the first frame (the plate solve failed): out of focus, cloud or "
                    "the lens cap? Refocus with the filter in. (Settings → Focus watch → Check the first frame turns this off)")
        if ref and arcsec and arcsec > REF_TOLERANCE * ref:
            return (f"the first frame's stars are {arcsec:.0f}\", {arcsec / ref:.1f}× the last focus ({ref:.0f}\"): "
                    "out of focus? Refocus with the filter in")
        self.log("First frame check: " + ("plate solved, " if solved else "")
                 + (f"stars {arcsec:.0f}\"" if arcsec else "star size not measured")
                 + (f" (focus {ref:.0f}\")" if ref else " (no auto focus to compare with)"))
        return None

    def _check_filter_test_frame(self, exp) -> str | None:
        if not self.settings.first_frame_check:
            return None
        data = None
        if not self.sim and exp.jpeg:
            data = self.camera.download(*exp.jpeg)
        return self.check_first_frame(data)

    def _log_frame(self, name, panel, arcsec, n, change):
        if self.sim:
            return
        try:
            new = not FOCUS_LOG_PATH.exists()
            with open(FOCUS_LOG_PATH, "a") as f:
                if new:
                    f.write("time,file,panel,star_size_arcsec,stars,change_pct\n")
                f.write(f"{datetime.now().isoformat(timespec='seconds')},{name},{panel or ''},{arcsec},{n},"
                        f"{'' if change is None else change}\n")
        except OSError:
            pass

    def _reset_frame_focus(self):
        with self._ff_lock:
            self.frame_focus = {"baseline": None, "history": [], "last": None, "change_pct": None, "warned": False,
                                "counts": [], "base_from": 0, "baseline_stars": None, "refocused": 0,
                                "skipped": 0}
        self._refocus_pending = False

    def _between_frames(self):
        """Run thread, between frames: a refocus if the star sizes asked for one."""
        if not self._refocus_pending:
            return
        self._refocus_pending = False
        self.seq.state = State.FOCUSING
        try:
            changed, msg = self.focus.quick_refocus()
            self.log(f"Refocus: {msg}")
        finally:
            self._last_refocus = time.monotonic()
            with self._ff_lock:                 # compare against the next frames from here on
                ff = self.frame_focus
                ff.update(baseline=None, change_pct=None, warned=False, base_from=len(ff["history"]),
                          refocused=ff["refocused"] + 1)
            for name, value in (("iso", self.settings.image_iso), ("aperture", self.settings.image_aperture),
                                ("imageformat", self.settings.image_format)):
                try:
                    self.camera.ensure(name, value)
                except Exception as e:
                    self.log(f"After refocus: couldn't set {name} back ({e})")

    def _imaging_camera(self):
        """Before a filter test: the imaging ISO, aperture and image format, as a run uses."""
        if not self.sim and not self.camera.connected:
            raise RuntimeError("camera not connected: switch it on and check the USB cable")
        self.camera.ensure("iso", self.settings.image_iso)
        self.camera.ensure("aperture", self.settings.image_aperture)
        self.camera.ensure("imageformat", self.settings.image_format)

    def _alignment_camera(self):
        """Before each polar alignment or pointing frame: the alignment ISO, aperture and image format."""
        self.camera.ensure("iso", self.settings.pa_iso)
        self.camera.ensure("aperture", self.settings.pa_aperture)
        self.camera.ensure("imageformat", self.settings.pa_format)

    def camera_settings(self) -> dict:
        if self.check.active:
            return {"connected": False, "error": "The camera check is using the camera"}
        if not self.sim and not self.camera.connected:
            return {"connected": False, **({"error": self._camera_problem} if self._camera_problem else {})}
        try:
            return {"connected": True, **self.camera.describe(),
                    "iso_prefs": {k: getattr(self.settings, k) for k in self.PREFS}}
        except Exception as e:
            return {"connected": False, "error": str(e)}

    def _camera_in_use(self) -> str | None:
        if self.seq.busy:
            return "Can't change camera settings during a run"
        if self.check.active:
            return "The camera check is using the camera"
        if self.polar.active or self.pointing.active or self.focus.active or self.ftest.active:
            return "Can't change camera settings while polar alignment, pointing, focusing or the filter test is using the camera"
        if not self.sim and not self.camera.connected:
            return "Camera not connected: switch it on and check the USB cable"
        return None

    def set_camera(self, name: str, value: str) -> str | None:
        err = self._camera_in_use()
        if err:
            return err
        try:
            v = self.camera.set_setting(str(name), str(value))
        except (CameraError, Exception) as e:
            return str(e)
        self.log(f"Camera: {SETTABLE.get(name, name)} set to {v}")
        return None

    def set_settings(self, data: dict) -> str | None:
        if self.seq.busy:
            return "Can't change settings during a run"
        new = Settings(**asdict(self.settings))
        fields_by_name = {f.name: f for f in fields(Settings)}
        for name, value in data.items():
            if name in self.PREFS:
                v = "" if value in (None, "") else str(value)
                if v:
                    what = self.PREFS[name]
                    try:
                        ok = v in self.camera.describe()["settable"][what]["choices"]
                    except Exception:
                        ok = True          # camera off: accept, it's checked when used
                    if not ok:
                        return f"The camera has no ISO {v}" if what == "iso" else f"The lens can't be set to f/{v}"
                setattr(new, name, v)
                continue
            if name == "dec_drive":
                if value not in DRIVES:
                    return f"DEC drive must be one of {', '.join(DRIVES)}"
                new.dec_drive = value
                continue
            if name in fields_by_name and fields_by_name[name].type in (bool, "bool"):
                # 23 Nov 2026: true/false settings (image_live_view) used to be dropped here without a word.
                if not isinstance(value, bool):
                    return f"{name}: must be true or false"
                setattr(new, name, value)
                continue
            if name not in LIMITS:
                continue
            try:
                v = float(value)
            except (TypeError, ValueError):
                return f"{name}: not a number"
            lo, hi = LIMITS[name]
            if not lo <= v <= hi:
                return f"{name} must be between {lo} and {hi}"
            setattr(new, name, int(v) if isinstance(getattr(new, name), int) else v)
        if new.min_step_px > new.max_dither_px * 2:
            return "Min step can't be more than twice the max offset"
        if self.ra.pulsing or self.dec.moving:
            return "Wait for the RA or Dec move to finish"
        drive_changed = new.dec_drive != self.settings.dec_drive
        for f in fields(Settings):
            setattr(self.settings, f.name, getattr(new, f.name))
        self.dec.backlash_steps = self.settings.dec_backlash_steps
        save_settings(self.settings)
        self.settings_rev += 1
        self.log("Settings saved")
        if drive_changed:
            self._swap_dec()
        return None

    def _hook_dec_home(self):
        """Home keeps DEC from home for the stepper. A new motor starts counting from zero."""
        from .decmotor import DecMotor
        self.home.dec_base += self.home.dec_pos
        self.home.dec_pos = 0
        if isinstance(self.dec, DecMotor):
            self.dec.on_moved = self.home.dec_moved

    def _swap_dec(self):
        """Switch the DEC drive after a settings change (nothing is running: set_settings refuses during runs)."""
        try:
            self.dec.close()
        except Exception:
            pass
        try:
            self.dec = make_dec(self.settings.dec_drive, self.backend, self.settings.dec_backlash_steps)
        except Exception as e:
            from .decdrive import NoDec
            self.dec = NoDec()
            self.log(f"DEC drive couldn't start ({e}): restart the rig to use it")
        self._hook_dec_home()
        self.seq.dec = self.dec
        self.ftest.dec = self.dec
        self.pointing.dec = self.dec
        self.log(f"DEC drive: {self.settings.dec_drive}")

    CALIB = {"flats": "Flats", "flatdarks": "Flat darks", "darks": "Darks"}

    def calibrate(self, body: dict) -> str | None:
        """A set of flats, flat darks or darks. The mount is left alone (parked stays parked), nothing is dithered or
        measured, and it doesn't count towards the plan. Darks are the same length as the lights unless told."""
        kind = str(body.get("kind", ""))
        if kind == "later":
            self.darks_due = None
            return None
        if kind not in self.CALIB:
            return "Choose flats, flat darks or darks"
        if self.plan_run["active"]:
            return "A plan is running: flats and darks wait until it ends"
        due = self.darks_due if kind == "darks" and body.get("due") else None
        try:
            seconds = float(due["seconds"] if due else body.get("seconds") or self.settings.sub_s)
            count = int(due["count"] if due else body.get("count") or 20)
        except (TypeError, ValueError):
            return "Seconds and frames must be numbers"
        for name, v in (("sub_s", seconds), ("num_subs", count)):
            lo, hi = LIMITS[name]
            if not lo <= v <= hi:
                return f"{'Seconds' if name == 'sub_s' else 'Frames'} must be between {lo} and {hi}"
        err = self.command("start", calib=(kind, seconds, count))
        if not err:
            self.log(f"{self.CALIB[kind]}: {count} x {seconds:g} s, the mount is left alone")
        return err

    def _offer_darks(self):
        """After the last lights of the night: remember the darks that match them, for the page to offer."""
        if self.settings.darks_at_end > 0:
            self.darks_due = {"seconds": self.seq.s.sub_s, "count": self.settings.darks_at_end}
            self.log(f"Darks next: {self.settings.darks_at_end} x {self.seq.s.sub_s:g} s. Put the lens cap on, then start "
                     "them from the page")

    def _mode_dial_problem(self) -> str | None:
        """The camera's mode dial is wrong for the rig (say Tv): checked first at Start, as it's the real cause
        when the ISO or aperture then can't be set."""
        if self.sim:
            return None
        try:
            w = [x for x in self.camera.describe()["warnings"] if x.startswith("Mode dial")]
        except Exception:
            return None
        return w[0] if w else None

    def command(self, c: str, shoot=None, calib=None) -> str | None:
        """calib: (kind, seconds, frames) for a set of flats or darks."""
        if c == "start":
            if self.seq.busy:
                return "A run is already going"
            if not self.sim and not self.camera.connected:
                return "Camera not connected: switch it on and check the USB cable"
            if self.polar.active:
                return "Polar alignment is using the camera: stop it first"
            if self.pointing.active:
                return "Pointing is using the camera: press Stop first"
            if self.focus.active:
                return "Focusing is using the camera: wait for it or press Stop first"
            if self.ftest.active:
                return "The filter test is running: stop it first"
            if self.check.active:
                return "The camera check is using the camera: wait for it to finish"
            err = self._mode_dial_problem()
            if err:
                return err
            try:
                self.camera.ensure("iso", self.settings.image_iso)
            except Exception as e:
                return f"Couldn't set the imaging ISO ({self.settings.image_iso}): {e}"
            try:
                self.camera.ensure("aperture", self.settings.image_aperture)
            except Exception as e:
                return f"Couldn't set the imaging aperture (f/{self.settings.image_aperture}): {e}"
            try:
                self.camera.ensure("imageformat", self.settings.image_format)
            except Exception as e:
                return f"Couldn't set the image format ({self.settings.image_format}): {e}"
            msg, err = (None, None) if calib else self.mount.ensure_tracking()
            if err:
                return f"Not started: {err}. Check the tracker is on and its switch is in the middle (or on N)"
            if msg:
                self.log(msg)
            if not calib and not self.mount.present() and self.settings.dither_every > 0:
                self.log("No tracker on USB: running the camera only, without dithers")
            self._reset_frame_focus()
            self.dither_check.reset()
            self.shooting = shoot
            self._run_no += 1
            self.calib = calib and calib[0]
            if calib:                         # its own lengths; the settings for the lights stay as they are
                self.seq.s = replace(self.settings, sub_s=calib[1], num_subs=calib[2], dither_every=0, pre_delay_s=0.0)
                if self.calib == "darks":
                    self.darks_due = None
            else:
                self.seq.s = self.settings
                self.darks_due = None
            self.seq.resume()
            self.seq.start()
        elif c == "pause":
            self.seq.request_pause()
            self.log("Pause requested: stops after this frame")
        elif c == "resume":
            self.seq.resume()
            self.log("Resumed")
        elif c == "stop":
            self._plan_stop.set()                 # Stop ends a whole-plan run too
            self.seq.request_stop()
            self.focus.command("stop")          # a refocus in the middle of the run stops too
            self.log("Stop requested")
        elif c == "shutdown":
            return self.shutdown()
        elif c in ("mount_stop", "mount_track"):
            if self.seq.busy:
                return "A run is going: the mount keeps tracking until it ends"
            if not self.mount.present():
                return "No tracker found on USB"
            return self.mount.stop_tracking() if c == "mount_stop" else self.mount.track(1.0)
        else:
            return f"Unknown command {c}"
        return None


def make_handler(rig: Rig):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _cors(self):
            """Let the mosaic planner, opened from localhost on the desktop, send plans here. Browsers block
            cross-site and private-network requests unless the device says they're allowed."""
            origin = self.headers.get("Origin", "")
            if re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                if self.headers.get("Access-Control-Request-Private-Network") == "true":
                    self.send_header("Access-Control-Allow-Private-Network", "true")

        def _cross_site(self) -> bool:
            """A POST from another website's page in a browser. Browsers always send Origin on those; scripts
            and tools usually send none. This rig's own pages and the planner on localhost are allowed."""
            origin = self.headers.get("Origin")
            if origin is None:
                return False
            if re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", origin):
                return False
            return origin != f"http://{self.headers.get('Host', '')}"

        def _send(self, code, body, ctype="application/json", headers=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self._cors()
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length", 0) or 0)
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return {}

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path == "/latest.jpg":
                if not rig.latest:
                    return self._send(404, b"No frame yet", "text/plain")
                return self._send(200, rig.latest[1], "image/jpeg")
            if path in ("/files", "/file"):
                try:
                    if path == "/files":
                        return self._send(200, {"files": rig.card_files()})
                    q = urllib.parse.parse_qs(query)
                    data = rig.card_file(q.get("folder", [""])[0], q.get("name", [""])[0])
                    return self._send(200, data, "application/octet-stream")
                except CameraError as e:
                    return self._send(503, str(e).encode(), "text/plain; charset=utf-8")
                except Exception as e:
                    return self._send(500, f"Card read failed: {e}".encode(), "text/plain; charset=utf-8")
            if path == "/plan/add":
                return self._send(200, PLAN_ADD, "text/html; charset=utf-8", PLAN_ADD_HEADERS)
            if self.path == "/plans":
                return self._send(200, rig.plans.summary())
            if self.path == "/network":
                return self._send(200, rig.network())
            if self.path == "/wifi":
                try:
                    return self._send(200, {"saved": rig.wifi.saved()})
                except WifiError as e:
                    return self._send(503, {"error": str(e)})
            if self.path == "/camera":
                return self._send(200, rig.camera_settings())
            if self.path in ("/", "/index.html"):
                self._send(200, PAGE, "text/html; charset=utf-8")
            elif self.path == "/status":
                self._send(200, rig.status())
            elif self.path == "/settings":
                self._send(200, asdict(rig.settings))
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self._cross_site():
                return self._send(403, {"ok": False, "error": "Refused: sent from another website's page"})
            if self.path in ("/plan", "/plan/check"):
                if int(self.headers.get("Content-Length", 0) or 0) > 2_000_000:
                    return self._send(413, {"ok": False, "error": "Plan file too large"})
                try:
                    if self.path == "/plan/check":
                        return self._send(200, rig.check_plan(self._body()))
                    return self._send(200, rig.receive_plan(self._body()))
                except PlanError as e:
                    return self._send(400, {"ok": False, "error": str(e)})
            if self.path == "/camera":
                b = self._body()
                err = rig.set_camera(b.get("name", ""), b.get("value", ""))
                if err:
                    return self._send(400, err.encode(), "text/plain; charset=utf-8")
                return self._send(200, rig.camera_settings())
            if self.path == "/wifi":
                b = self._body()
                try:
                    if b.get("c") == "scan":
                        return self._send(200, {"networks": rig.wifi.scan()})
                    if b.get("c") == "add":
                        rig.wifi.add(b.get("ssid"), b.get("password", ""))
                    elif b.get("c") == "remove":
                        rig.wifi.remove(b.get("id"))
                    else:
                        return self._send(400, b"Unknown command", "text/plain")
                    return self._send(200, {"saved": rig.wifi.saved()})
                except WifiError as e:
                    return self._send(400, str(e).encode(), "text/plain; charset=utf-8")
            if self.path == "/time":
                return self._send(200, rig.set_time(self._body().get("ms", 0)))
            if self.path == "/plans":
                b = self._body()
                try:
                    if b.get("c") == "select":
                        rig.plans.select(str(b.get("id")))
                    elif b.get("c") == "delete":
                        rig.plans.delete(str(b.get("id")))
                    else:
                        return self._send(400, b"Unknown command", "text/plain")
                except PlanError as e:
                    return self._send(400, str(e).encode(), "text/plain; charset=utf-8")
                return self._send(200, b"OK", "text/plain")
            if self.path == "/point":
                b = self._body()
                if not rig.sim and not rig.camera.connected and b.get("c") not in ("stop", "park", "sethome"):
                    err = "Camera not connected: switch it on and check the USB cable"
                else:
                    err = rig.point(b)
            elif self.path == "/settings":
                err = rig.set_settings(self._body())
            elif self.path == "/calib":
                err = rig.calibrate(self._body())
            elif self.path == "/cmd":
                b = self._body()
                err = rig.command(str(b.get("c", "")))
            elif self.path == "/focus":
                b = self._body()
                c = str(b.get("c", ""))
                if not rig.sim and not rig.camera.connected and c != "stop":
                    err = "Camera not connected: switch it on and check the USB cable"
                else:
                    err = rig.focus.command(c, b.get("dir"), b.get("size"), b.get("count", 1))
            elif self.path == "/cameracheck":
                err = rig.check.command(str(self._body().get("c", "")))
            elif self.path == "/filtertest":
                b = self._body()
                err = rig.ftest.command(str(b.get("c", "")), b)
            elif self.path == "/polar":
                c = str(self._body().get("c", ""))
                if not rig.sim and not rig.camera.connected and c != "stop":
                    err = "Camera not connected: switch it on and check the USB cable"
                else:
                    err = rig.polar.command(c)
            else:
                return self._send(404, {"error": "not found"})
            if err:
                self._send(400, err.encode(), "text/plain; charset=utf-8")
            else:
                self._send(200, b"OK", "text/plain")

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", action="store_true", help="fake camera and motor; nothing moves")
    ap.add_argument("--tracker", action="store_true", help="with --sim: pretend a tracker is on USB")
    ap.add_argument("--port", type=int, default=80)
    args = ap.parse_args()
    memory.limit_pools()                # before any threads start
    rig = Rig(sim=args.sim, tracker=args.tracker)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(rig))
    print(f"Rig page on port {args.port}{' (simulation)' if args.sim else ''}")
    try:
        srv.serve_forever()
    finally:
        rig.seq.request_stop()
        rig.ftest.command("stop")
        rig.dec.close()


if __name__ == "__main__":
    main()
