"""Canon EOS cameras over USB, through python-gphoto2. Developed and tested on an EOS 60D; other EOS bodies use
the same controls, and the names that differ between bodies and gphoto2 versions are picked from the camera's own
choice lists.

What the tests on the 60D taught, built in here:
  - Bulb needs the mode dial on B; it can't be set over USB. Bodies with no B on the dial (most Rebels, the 77D,
    the M series, some R bodies) have Bulb as a shutter speed in M instead: with the dial on M, the rig sets the
    shutter speed to "bulb" itself before each exposure.
  - Command names differ between gphoto2 versions ("Press Full MF" on the Mac's 2.5.32, only "Press Full"
    on the Pi's 2.5.28), so names are picked from the camera's own choice list.
  - On the 60D "Release Full" alone did not close the shutter; "Release Half" does. We send both.
  - The capture target resets to internal RAM on each connection: set it to the memory card every time.
  - Files stay on the card. This module never deletes anything.
  - The JPEG (S2, 1920 x 1280) downloads in well under a second. RAWs are copied only when a computer asks for one
    (tools/fetch_frames.py), between frames: about 14 s for a 19.5 MB 60D RAW (1.3 MB/s over the camera's USB).
  - Focus (21 Nov 2026): `manualfocusdrive` (Near/Far 1-3) drives the EF 50 mm STM's focus-by-wire motor in live
    view, with the lens switch on MF (so the camera never autofocuses by itself). Live view is turned off again
    before an imaging exposure. Step 3 is about 5-6 x step 2; step 2 about 10 x step 1. Focus holds through power-off.
  - Bulb from live view works over USB (22 Nov 2026): the mirror stays up (a quiet click instead of the clack), so
    focus frames have no mirror shake, and live view keeps running afterwards. Imaging subs still turn live view
    off (it warms the sensor).
  - Tested on the 60D on 19 Nov 2026: 2 s and 30 s exposures recorded exactly (the ~1 s shortfall seen earlier came
    from starting the gphoto2 command-line tool, not the camera), so bulb_lead_s stays 0.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class Exposure:
    requested_s: float
    opened: float = 0.0          # monotonic time the press was sent
    closed: float = 0.0          # monotonic time the release was sent
    files: list = field(default_factory=list)   # [(folder, name)], RAW and JPEG
    ok: bool = False
    error: str = ""

    @property
    def jpeg(self):
        # The newest JPEG: an older one can still be queued from before (21 Nov 2026: the rig solved the
        # previous frame every time because it took the first JPEG reported).
        for folder, name in reversed(self.files):
            if name.lower().endswith((".jpg", ".jpeg")):
                return folder, name
        return None


class CameraError(RuntimeError):
    pass


# Settings the phone page can change, if the camera offers them (gphoto2 names; the 60D's EOS driver has
# these). The mode dial (B) and the lens's AF/MF switch are physical and can only be read.
SETTABLE = {
    "iso": "ISO",
    "aperture": "Aperture",
    "whitebalance": "White balance",
    "colortemperature": "Colour temperature",
    "imageformat": "Image format",
    "picturestyle": "Picture style",
    "drivemode": "Drive mode",
    "colorspace": "Colour space",
}
# Read-only facts shown on the page (with warnings when something would stop the rig working).
INFO = {
    "autoexposuremode": "Mode dial",
    "focusmode": "Focus mode",
    "lensname": "Lens",
    "batterylevel": "Battery",
    "availableshots": "Shots left",
    "shuttercounter": "Shutter count",
}


MANUAL_MODES = ("Manual", "M")


def bulb_in_m(shutter_choices) -> bool:
    """True if the camera offers Bulb as a shutter speed (so M works where there's no B on the dial)."""
    return any(str(c).lower() == "bulb" for c in (shutter_choices or []))


def config_warnings(values: dict, bulb_choice: bool = False) -> list:
    """Things set on the camera that would stop the rig working, in plain words.
    bulb_choice: the camera offers Bulb as a shutter speed, so M is fine as well as B."""
    w = []
    mode = values.get("autoexposuremode")
    if mode in MANUAL_MODES and not bulb_choice:
        w.append(f"Mode dial is on {mode}, and this camera has no Bulb in M: turn it to B")
    elif mode and mode != "Bulb" and mode not in MANUAL_MODES:
        w.append(f"Mode dial is on {mode}: turn it to B (or to M on cameras with no B on the dial)")
    fmt = values.get("imageformat")
    if fmt and not (fmt.lower().startswith("raw") and "jpeg" in fmt.lower()):
        w.append(f"Image format is {fmt}: the rig needs RAW + a JPEG (it picks the JPEG size itself)")
    drive = values.get("drivemode")
    if drive and "single" not in drive.lower():
        w.append(f"Drive mode is {drive}: set it to Single (a self-timer or burst upsets the timing)")
    return w


class Camera:
    FILE_WAIT_S = 30.0   # longest wait for the camera to report the new files after release

    def __init__(self, bulb_lead_s: float = 0.0):
        import gphoto2 as gp  # only on the Pi
        self.gp = gp
        self.bulb_lead_s = bulb_lead_s
        self._cam = None
        self._lock = threading.Lock()
        self._press = self._release = None
        self._lv = False             # live view on (only while driving the focus)

    # ---------- connection ----------
    def connect(self, cam=None):
        """cam: a camera that's already open (AutoCamera opens it to see what it is)."""
        gp = self.gp
        with self._lock:
            if cam is None:
                cam = gp.Camera()
                try:
                    cam.init()
                except gp.GPhoto2Error as e:
                    raise CameraError(f"camera not found or busy: {e}") from e
            self._cam = cam
            self._pick_release_names()
            self._set_choice("capturetarget", lambda c: "card" in c.lower())

    def close(self):
        with self._lock:
            if self._cam is not None:
                try:
                    self._live_view_off()
                except Exception:
                    pass
                try:
                    self._cam.exit()
                finally:
                    self._cam = None

    @property
    def connected(self) -> bool:
        return self._cam is not None

    # ---------- config helpers ----------
    def _widget(self, name):
        cfg = self._cam.get_config()
        return cfg, cfg.get_child_by_name(name)

    def _choices(self, name):
        _, w = self._widget(name)
        return [w.get_choice(i) for i in range(w.count_choices())]

    def _set_choice(self, name, pick):
        cfg, w = self._widget(name)
        for i in range(w.count_choices()):
            c = w.get_choice(i)
            if pick(c):
                w.set_value(c)
                self._apply(cfg)
                return c
        raise CameraError(f"no suitable choice for {name}")

    def _set(self, name, value):
        cfg, w = self._widget(name)
        w.set_value(value)
        self._apply(cfg)

    def _apply(self, cfg):
        # The 60D sometimes answers "I/O in progress" (-110, camera busy) while it's still writing a file or
        # changing live view: 23 Nov 2026 it stopped an auto focus mid-sweep. Wait and try again.
        for attempt in range(6):
            try:
                self._cam.set_config(cfg)
                return
            except self.gp.GPhoto2Error as e:
                if e.code != self.gp.GP_ERROR_CAMERA_BUSY or attempt == 5:
                    raise
                time.sleep(0.5)

    def get(self, name):
        with self._lock:
            _, w = self._widget(name)
            return w.get_value()

    def describe(self) -> dict:
        """Current camera settings for the page: {settable: {name: {label, value, choices, readonly}},
        info: {name: {label, value}}, warnings: [..]}. Only what this camera offers is included."""
        gp = self.gp
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            cfg = self._cam.get_config()
            settable, info, values = {}, {}, {}
            for name, label in {**SETTABLE, **INFO}.items():
                try:
                    w = cfg.get_child_by_name(name)
                except gp.GPhoto2Error:
                    continue
                value = w.get_value()
                values[name] = value
                if name in SETTABLE:
                    choices = []
                    if w.get_type() in (gp.GP_WIDGET_RADIO, gp.GP_WIDGET_MENU):
                        choices = [w.get_choice(i) for i in range(w.count_choices())]
                    settable[name] = {"label": label, "value": value, "choices": choices,
                                      "readonly": bool(w.get_readonly()) or not choices}
                else:
                    info[name] = {"label": label, "value": value}
            try:
                ss = cfg.get_child_by_name("shutterspeed")
                bulb_choice = bulb_in_m([ss.get_choice(i) for i in range(ss.count_choices())])
            except gp.GPhoto2Error:
                bulb_choice = False
        return {"settable": settable, "info": info, "warnings": config_warnings(values, bulb_choice)}

    def set_setting(self, name: str, value: str) -> str:
        """Change one of SETTABLE to one of the camera's own choices. Returns the value now set."""
        if name not in SETTABLE:
            raise CameraError(f"{name} can't be set from the page")
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            cfg, w = self._widget(name)
            choices = [w.get_choice(i) for i in range(w.count_choices())]
            if value not in choices:
                raise CameraError(f"{SETTABLE[name]} can't be {value} (the camera offers: {', '.join(choices)})")
            if w.get_value() != value:
                w.set_value(value)
                self._apply(cfg)
            return value

    def ensure(self, name: str, value: str | None):
        """Set a setting only if it differs (used to switch ISO between imaging and alignment frames)."""
        if value:
            self.set_setting(name, value)

    def _pick_release_names(self):
        choices = self._choices("eosremoterelease")
        self._press = "Press Full MF" if "Press Full MF" in choices else "Press Full"
        self._release = [c for c in ("Release Full", "Release Half") if c in choices]
        if self._press not in choices or not self._release:
            raise CameraError(f"unexpected release choices: {choices}")

    def status(self) -> dict:
        out = {}
        for key in ("batterylevel", "availableshots", "iso", "imageformat", "autoexposuremode"):
            try:
                out[key] = self.get(key)
            except Exception:
                out[key] = None
        return out

    # ---------- focus ----------
    def focus_move(self, direction: str, size: int, count: int = 1, cancel: threading.Event | None = None):
        """Drive the lens focus: direction "Near" or "Far", size 1 (fine), 2 or 3 (coarse), `count` times.
        Needs an STM / focus-by-wire lens; works with the lens switch on MF on the 60D."""
        if direction not in ("Near", "Far") or size not in (1, 2, 3):
            raise CameraError("focus move must be Near/Far and size 1-3")
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            # Always (re)assert live view: on the 60D a bulb exposure can drop it (22 Nov 2026, the rear screen
            # went off), and the camera silently ignores focus moves outside live view.
            # Setting viewfinder alone did not move the lens on 22 Nov 2026; the probe tool, which also grabs a
            # preview frame, did. A preview frame is what really starts live view on the 60D.
            self._set("viewfinder", 1)
            self._lv = True
            time.sleep(1.0)
            try:
                self._cam.capture_preview()
            except Exception:
                pass
            time.sleep(0.3)
            for _ in range(count):
                if cancel is not None and cancel.is_set():
                    break
                self._set("manualfocusdrive", f"{direction} {size}")
                time.sleep(0.4 if size < 3 else 0.7)
                self._set("manualfocusdrive", "None")
                time.sleep(0.3)

    def live_view(self, on: bool):
        """Turn live view on (for focusing: moves and mirror-free frames) or off."""
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            if on and not self._lv:
                self._set("viewfinder", 1)
                self._lv = True
                time.sleep(1.0)
            elif not on:
                self._live_view_off()

    def _live_view_off(self):
        if self._lv:
            try:
                self._set("viewfinder", 0)
            finally:
                self._lv = False
            time.sleep(0.5)

    # ---------- exposure ----------
    def expose(self, seconds: float, cancel: threading.Event | None = None, keep_live_view: bool = False) -> Exposure:
        """Bulb exposure. Blocks until the shutter is closed and the camera reports the new files.
        Set `cancel` to end the exposure early (it still closes the shutter properly)."""
        gp = self.gp
        exp = Exposure(requested_s=seconds)
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            if not keep_live_view:
                self._live_view_off()          # mirror down, live view off (it warms the sensor)
            else:
                # Exposure from live view (focus frames; runs only if image_live_view is on). 22 Nov 2026 runs
                # switched to live view when mirror-down frames looked out of focus, but that was the homing
                # falling short; 23 Nov mirror-down frames were as sharp, so runs are mirror down again.
                # Re-assert live view here: a bulb exposure can drop it.
                self._set("viewfinder", 1)
                self._lv = True
                try:
                    self._cam.capture_preview()
                except Exception:
                    pass
                time.sleep(0.5)
            mode = self._widget("autoexposuremode")[1].get_value()
            if mode in MANUAL_MODES:
                err = self._bulb_shutter_speed()
                if err:
                    exp.error = err
                    return exp
            elif mode != "Bulb":
                exp.error = f"mode dial is on {mode}, not B (or M on cameras with no B on the dial)"
                return exp
            self._drain_events(Exposure(requested_s=0), 50)   # drop file events left from earlier shots
            self._set("eosremoterelease", self._press)
            exp.opened = time.monotonic()
            try:
                hold = max(0.0, seconds + self.bulb_lead_s)
                while time.monotonic() - exp.opened < hold:
                    if cancel is not None and cancel.is_set():
                        break
                    self._drain_events(exp, 100)
            finally:
                for name in self._release:          # always close the shutter, even on an error
                    try:
                        self._set("eosremoterelease", name)
                    except gp.GPhoto2Error:
                        pass
                exp.closed = time.monotonic()
            deadline = time.monotonic() + self.FILE_WAIT_S
            while time.monotonic() < deadline and exp.jpeg is None:
                self._drain_events(exp, 200)
            # Give the RAW a moment too if only the JPEG has arrived (order varies).
            if len(exp.files) < 2:
                self._drain_events(exp, 1000)
            exp.ok = exp.jpeg is not None
            if not exp.ok:
                exp.error = "camera reported no new JPEG after the exposure"
            return exp

    def _bulb_shutter_speed(self) -> str | None:
        """Dial on M: set the shutter speed to Bulb (caller holds the lock). Returns an error, or None."""
        try:
            cfg, w = self._widget("shutterspeed")
        except self.gp.GPhoto2Error:
            return "mode dial is on M and the camera has no shutter speed setting: turn it to B"
        choices = [w.get_choice(i) for i in range(w.count_choices())]
        pick = next((c for c in choices if str(c).lower() == "bulb"), None)
        if pick is None:
            return "mode dial is on M but this camera has no Bulb shutter speed there: turn it to B"
        if w.get_value() != pick:
            w.set_value(pick)
            self._apply(cfg)
        return None

    def _drain_events(self, exp: Exposure, timeout_ms: int):
        gp = self.gp
        etype, data = self._cam.wait_for_event(timeout_ms)
        while etype != gp.GP_EVENT_TIMEOUT:
            if etype == gp.GP_EVENT_FILE_ADDED:
                exp.files.append((data.folder, data.name))
            etype, data = self._cam.wait_for_event(1)

    def list_files(self, top: str = "/") -> list:
        """Every file on the card, [(folder, name)] in the camera's order. Read-only. Waits for the camera
        between frames, like any other camera call."""
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            out = []

            def walk(folder):
                for name, _ in self._cam.folder_list_files(folder):
                    out.append((folder, name))
                for sub, _ in self._cam.folder_list_folders(folder):
                    walk(folder.rstrip("/") + "/" + sub)
            walk(top)
            return out

    def download(self, folder: str, name: str) -> bytes:
        """Copy one file off the card (the JPEG after each frame, or a RAW for a computer). Never deletes."""
        gp = self.gp
        with self._lock:
            if self._cam is None:
                raise CameraError("not connected")
            f = self._cam.file_get(folder, name, gp.GP_FILE_TYPE_NORMAL)
            return bytes(memoryview(f.get_data_and_size()))
