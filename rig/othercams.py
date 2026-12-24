"""Cameras other than Canon EOS. WRITTEN, NOT TRIED on a real camera (Dec 2026): from reading the source of
libgphoto2 2.5.31 and pktriggercord, and tested against pretend cameras only. Please send a camera report.

AutoCamera picks the right driver when the camera connects, and passes everything on to it:
  - Camera (camera.py)   Canon EOS with the EOS remote release. Unchanged.
  - BulbCamera           Nikon, Sony, Olympus/OM System, Panasonic (and anything else libgphoto2 gives a "bulb"
                         control): the library's own Bulb, with each make's names for the settings.
  - PentaxCamera         Pentax K bodies, through the command-line tool pktriggercord-cli
                         (tools/install_pentax.sh builds it).

Why Pentax doesn't use libgphoto2: its "bulb" control only sends the old "press and hold" commands. The K-70, KP,
K-1 and later need the camera's own Bulb timer set first, which libgphoto2 doesn't do and pktriggercord does
(old_bulb_mode is false for them in pslr_model.c).

What differs from a Canon EOS:
  - Focus is by hand: none of these drivers moves the lens here.
  - Some cameras hand photos over in their own memory and never write them to the card (Pentax always, Sony on
    some settings). Those RAWs are saved on the Pi instead (PiFrames) and copied with tools/fetch_frames.py.
"""
from __future__ import annotations

import io
import re
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

from .camera import Camera, CameraError, Exposure

UNTRIED = ("This make is written but not tried on a real camera yet: please send a camera report "
           "(Star Tracker Controller on GitHub, Issues)")
JPEG_EXT = (".jpg", ".jpeg")
RAW_EXT = (".nef", ".nrw", ".arw", ".orf", ".ori", ".rw2", ".raf", ".pef", ".dng", ".cr2", ".cr3")
SOLVE_WIDTH = 1920          # the plate solver is tuned to small JPEGs, and a 24 MP one is heavy for a Pi Zero 2 W


def is_jpeg(name: str) -> bool:
    return name.lower().endswith(JPEG_EXT)


# ---------------------------------------------------------------- a JPEG from inside a RAW

def embedded_jpeg(raw: bytes) -> bytes | None:
    """The largest ordinary JPEG preview inside a TIFF-based RAW (DNG, PEF, NEF, ARW, ORF...), or None.
    Walks the file's own directory, so the RAW picture itself (often lossless JPEG data) isn't mistaken for it."""
    if len(raw) < 8 or raw[:2] not in (b"II", b"MM"):
        return None
    e = "<" if raw[:2] == b"II" else ">"
    size = {1: 1, 2: 1, 3: 2, 4: 4, 7: 1, 13: 4}
    best = b""
    todo, seen = [struct.unpack_from(e + "I", raw, 4)[0]], set()

    def values(kind, count, at):
        n = size.get(kind, 0) * count
        if not n or n > len(raw):
            return []
        pos = at if n <= 4 else struct.unpack_from(e + "I", raw, at)[0]
        if pos + n > len(raw):
            return []
        code = {1: "B", 2: "B", 3: "H", 4: "I", 7: "B", 13: "I"}[kind]
        return list(struct.unpack_from(f"{e}{count}{code}", raw, pos))

    while todo and len(seen) < 64:
        at = todo.pop()
        if at in seen or at < 8 or at + 2 > len(raw):
            continue
        seen.add(at)
        n = struct.unpack_from(e + "H", raw, at)[0]
        if at + 2 + 12 * n > len(raw):
            continue
        tags = {}
        for i in range(n):
            p = at + 2 + 12 * i
            tag, kind, count = struct.unpack_from(e + "HHI", raw, p)
            if tag in (0x0111, 0x0117, 0x014A, 0x0201, 0x0202, 0x8769):
                tags[tag] = values(kind, count, p + 8)
        end = at + 2 + 12 * n
        if end + 4 <= len(raw):
            todo.append(struct.unpack_from(e + "I", raw, end)[0])      # the next directory
        todo += tags.get(0x014A, []) + tags.get(0x8769, [])            # and the ones inside this one
        spots = []
        if tags.get(0x0201) and tags.get(0x0202):
            spots.append((tags[0x0201][0], tags[0x0202][0]))
        if len(tags.get(0x0111, [])) == 1 and tags.get(0x0117):
            spots.append((tags[0x0111][0], tags[0x0117][0]))
        for start, length in spots:
            data = raw[start:start + length]
            if len(data) > len(best) and _is_plain_jpeg(data):
                best = data
    return bytes(best) or None


def _is_plain_jpeg(data: bytes) -> bool:
    """True for an ordinary (viewable) JPEG, False for the lossless kind RAW pictures are packed with."""
    if data[:2] != b"\xff\xd8":
        return False
    p = 2
    while p + 4 <= len(data) and data[p] == 0xFF:
        marker = data[p + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            return True
        if marker in (0xC3, 0xDA):
            return False
        p += 2 + struct.unpack_from(">H", data, p + 2)[0]
    return False


def shrink(jpeg: bytes, width: int = SOLVE_WIDTH) -> bytes:
    """A smaller copy for plate solving. Anything already small enough comes back untouched."""
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg))
    if im.size[0] <= width * 1.3:
        return jpeg
    h = round(im.size[1] * width / im.size[0])
    im.draft("RGB", (width, h))             # the JPEG decoder does most of the shrinking, using little memory
    out = io.BytesIO()
    im.convert("RGB").resize((width, h)).save(out, "JPEG", quality=92)
    return out.getvalue()


# ---------------------------------------------------------------- photos kept on the Pi

class PiFrames:
    """RAWs from cameras that don't write them to their card. Numbered FRAME_0001 on, never overwritten or
    deleted here. Shown to tools/fetch_frames.py next to the card's own files."""
    FOLDER = "/pi_frames"
    MIN_FREE = 1_000_000_000        # leave the Pi 1 GB: a full card would stop the whole rig

    def __init__(self, path: Path):
        self.path = Path(path)

    def next_stem(self) -> str:
        used = [int(m.group(1)) for p in (self.path.iterdir() if self.path.is_dir() else [])
                if (m := re.match(r"FRAME_(\d+)", p.name))]
        return f"FRAME_{max(used, default=0) + 1:04d}"

    def room_problem(self) -> str | None:
        self.path.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.path).free < self.MIN_FREE:
            return ("The Pi's memory card is nearly full, and this camera's photos are saved there. Copy them to a "
                    f"computer (tools/fetch_frames.py), then delete them from {self.path}")
        return None

    def save(self, name: str, data: bytes) -> tuple:
        self.path.mkdir(parents=True, exist_ok=True)
        part = self.path / (name + ".part")
        part.write_bytes(data)
        part.rename(self.path / name)
        return self.FOLDER, name

    def list(self) -> list:
        if not self.path.is_dir():
            return []
        return [(self.FOLDER, p.name) for p in sorted(self.path.iterdir())
                if p.suffix.lower() in RAW_EXT + JPEG_EXT]

    def read(self, name: str) -> bytes:
        """A saved file. A JPEG that was never saved is taken from inside its RAW."""
        p = self.path / Path(name).name
        if p.is_file():
            return p.read_bytes()
        if is_jpeg(name):
            for raw in self.path.glob(Path(name).stem + ".*"):
                if raw.suffix.lower() in RAW_EXT:
                    data = embedded_jpeg(raw.read_bytes())
                    if data:
                        return data
        raise CameraError(f"no file {name} on the Pi")


# ---------------------------------------------------------------- shared by the other makes

def f_number(text) -> str | None:
    """'f/2.8', 'F2.8', '2,8', '4.0' -> '2.8', '2.8', '2.8', '4'."""
    m = re.fullmatch(r"\s*[fF]?/?\s*(\d+(?:[.,]\d+)?)\s*", str(text))
    return f"{float(m.group(1).replace(',', '.')):g}" if m else None


def is_raw_plus_jpeg(choice) -> bool:
    """Is this image quality RAW + JPEG? Names from libgphoto2: 'NEF+Fine', 'RAW+JPEG (Std)', 'RAW & JPEG'..."""
    c = str(choice).lower()
    raw = "raw" in c or "nef" in c or "orf" in c
    return raw and "heif" not in c and any(w in c for w in ("jpeg", "jpg", "fine", "normal", "basic", "std"))


def pick_raw_plus_jpeg(choices) -> str | None:
    both = [c for c in choices if is_raw_plus_jpeg(c)]
    plain = [c for c in both if "fine" in str(c).lower() and "x.fine" not in str(c).lower() and "*" not in str(c)]
    return (plain or both or [None])[0]


class ByHandFocus:
    can_focus = False

    def focus_move(self, direction, size, count=1, cancel=None):
        raise CameraError("the rig can't move the focus on this make of camera: focus by hand, then press Measure")

    def live_view(self, on: bool):
        pass                                 # focus frames are ordinary frames here


class BulbCamera(ByHandFocus, Camera):
    """Any camera that libgphoto2 gives a 'bulb' control: Nikon, Sony, Olympus/OM System, Panasonic..."""
    # the rig's name for a setting -> the names libgphoto2 uses for it on different makes, best first
    NAMES = {
        "iso": ("iso",),
        "aperture": ("aperture", "f-number"),
        "imageformat": ("imageformat", "imagequality"),
        "autoexposuremode": ("autoexposuremode", "expprogram", "exposureprogram"),
        "focusmode": ("focusmode",),
        "whitebalance": ("whitebalance",),
        "drivemode": ("capturemode", "drivemode"),
        "lensname": ("lensname",),
        "batterylevel": ("batterylevel",),
        "availableshots": ("availableshots",),
        "shuttercounter": ("shuttercounter",),
    }
    SETTABLE = {"iso": "ISO", "aperture": "Aperture", "imageformat": "Image format", "whitebalance": "White balance",
                "drivemode": "Drive mode"}
    INFO = {"autoexposuremode": "Mode dial", "focusmode": "Focus mode", "lensname": "Lens",
            "batterylevel": "Battery", "availableshots": "Shots left", "shuttercounter": "Shutter count"}
    BULB_MODES = ("m", "manual", "b", "bulb")

    def __init__(self, frames: PiFrames, make: str = "", bulb_lead_s: float = 0.0):
        super().__init__(bulb_lead_s)
        self.frames, self.make = frames, make
        self._small = False                 # the last format asked for was the small JPEG (for plate solving)

    # ---------- connection ----------
    def attach(self, cam):
        """Take over a camera that AutoCamera has already opened."""
        with self._lock:
            self._cam = cam
            try:
                cfg = cam.get_config()
                w = self._find(cfg, ("capturetarget",))
                if w is not None:
                    pick = self._card_choice(self._list(w))
                    if pick and w.get_value() != pick:
                        w.set_value(pick)
                        self._apply(cfg)
            except self.gp.GPhoto2Error:
                pass                         # it can still work: photos in the camera's memory are saved on the Pi

    @staticmethod
    def _card_choice(choices):
        """Save to the card. Sony's 'card+sdram' first: with 'card' alone it may not say a photo has arrived."""
        low = {str(c).lower(): c for c in choices}
        return low.get("card+sdram") or next((c for k, c in low.items() if "card" in k), None)

    # ---------- settings ----------
    def _find(self, cfg, names):
        for n in names:
            try:
                return cfg.get_child_by_name(n)
            except self.gp.GPhoto2Error:
                continue
        return None

    def _list(self, w):
        gp = self.gp
        if w.get_type() not in (gp.GP_WIDGET_RADIO, gp.GP_WIDGET_MENU):
            return []
        return [w.get_choice(i) for i in range(w.count_choices())]

    @staticmethod
    def _plain(name, value):
        """The value as the rig's settings write it: f-numbers as '2.8'."""
        return (f_number(value) or str(value)) if name == "aperture" and value is not None else value

    def _need(self):
        if self._cam is None:
            raise CameraError("not connected")

    def get(self, name):
        with self._lock:
            self._need()
            w = self._find(self._cam.get_config(), self.NAMES.get(name, (name,)))
            if w is None:
                raise CameraError(f"this camera has no {name} setting")
            return self._plain(name, w.get_value())

    def status(self) -> dict:
        out = dict.fromkeys(("batterylevel", "availableshots", "iso", "imageformat", "autoexposuremode"))
        with self._lock:
            self._need()
            cfg = self._cam.get_config()     # once: on some makes reading the settings takes a second or more
            for key in out:
                w = self._find(cfg, self.NAMES[key])
                if w is not None:
                    out[key] = w.get_value()
        out["model"] = self.make or None
        return out

    def describe(self) -> dict:
        with self._lock:
            self._need()
            cfg = self._cam.get_config()
            settable, info, values = {}, {}, {}
            for name, label in {**self.SETTABLE, **self.INFO}.items():
                w = self._find(cfg, self.NAMES[name])
                if w is None:
                    continue
                value = values[name] = self._plain(name, w.get_value())
                if name in self.SETTABLE:
                    choices = [self._plain(name, c) for c in self._list(w)]
                    settable[name] = {"label": label, "value": value, "choices": choices,
                                      "readonly": bool(w.get_readonly()) or not choices}
                else:
                    info[name] = {"label": label, "value": value}
        return {"settable": settable, "info": info, "warnings": self.warnings(values)}

    def warnings(self, values: dict) -> list:
        w = []
        mode = values.get("autoexposuremode")
        if mode and str(mode).lower() not in self.BULB_MODES:
            w.append(f"Mode dial is on {mode}: turn it to M (or to B if it has one)")
        fmt = values.get("imageformat")
        if fmt and not is_raw_plus_jpeg(fmt):
            w.append(f"Image format is {fmt}: the rig needs RAW + JPEG")
        focus = values.get("focusmode")
        if focus and not any(k in str(focus).lower() for k in ("manual", "mf")):
            w.append(f"Focus mode is {focus}: switch the camera or lens to manual focus, or it may refuse to shoot")
        return w + [UNTRIED]

    def set_setting(self, name: str, value: str) -> str:
        if name not in self.SETTABLE:
            raise CameraError(f"{name} can't be set from the page")
        with self._lock:
            self._need()
            cfg = self._cam.get_config()
            w = self._find(cfg, self.NAMES[name])
            if w is None:
                raise CameraError(f"this camera has no {self.SETTABLE[name].lower()} setting over USB")
            choices = self._list(w)
            pick = next((c for c in choices if str(c) == str(value) or self._plain(name, c) == str(value)), None)
            if pick is None:
                raise CameraError(f"{self.SETTABLE[name]} can't be {value} "
                                  f"(the camera offers: {', '.join(str(self._plain(name, c)) for c in choices)})")
            if w.get_value() != pick:
                w.set_value(pick)
                self._apply(cfg)
            return value

    def ensure(self, name: str, value: str | None):
        """As Camera.ensure, but the rig's image formats are Canon's names: any of them means RAW + JPEG here. A
        lens with no aperture control over USB is left as it is (set it on the camera or the lens)."""
        if not value:
            return
        if name == "imageformat":
            self._small = "smaller" in str(value).lower()
            with self._lock:
                self._need()
                cfg = self._cam.get_config()
                w = self._find(cfg, self.NAMES[name])
                if w is None or is_raw_plus_jpeg(w.get_value()):
                    return
                pick = pick_raw_plus_jpeg(self._list(w))
                if pick:
                    w.set_value(pick)
                    self._apply(cfg)
            return
        if name == "aperture":
            with self._lock:
                self._need()
                w = self._find(self._cam.get_config(), self.NAMES[name])
                if w is None or w.get_readonly() or not self._list(w):
                    return
        self.set_setting(name, value)

    # ---------- exposure ----------
    def _switch(self, name, value):
        """Set one control without reading them all, where the library can: it keeps the shutter timing tight."""
        gp = self.gp
        try:
            w = self._cam.get_single_config(name)
            w.set_value(value)
            self._cam.set_single_config(name, w)
        except (AttributeError, gp.GPhoto2Error) as e:
            if isinstance(e, gp.GPhoto2Error) and getattr(e, "code", None) != gp.GP_ERROR_NOT_SUPPORTED:
                raise
            cfg = self._cam.get_config()
            w = cfg.get_child_by_name(name)
            w.set_value(value)
            self._cam.set_config(cfg)

    def _listen(self, exp, seconds):
        """Collect new files for up to this long. These makes send many other events, so watch the clock."""
        gp = self.gp
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            kind, data = self._cam.wait_for_event(max(1, min(100, int(left * 1000))))
            if kind == gp.GP_EVENT_FILE_ADDED:
                exp.files.append((data.folder, data.name))

    def _shutter_to_bulb(self):
        cfg = self._cam.get_config()
        w = self._find(cfg, ("shutterspeed", "exposuretime", "shutterspeed2"))
        if w is None:
            return
        pick = next((c for c in self._list(w) if str(c).lower() == "bulb"), None)
        if pick and w.get_value() != pick:
            w.set_value(pick)
            self._apply(cfg)

    def expose(self, seconds: float, cancel: threading.Event | None = None, keep_live_view: bool = False) -> Exposure:
        gp = self.gp
        exp = Exposure(requested_s=seconds)
        with self._lock:
            self._need()
            exp.error = self.frames.room_problem() or ""
            if exp.error:
                return exp
            self._shutter_to_bulb()
            self._listen(Exposure(requested_s=0), 0.05)      # drop events left from earlier shots
            try:
                self._switch("bulb", 1)
            except gp.GPhoto2Error as e:
                # it may have opened all the same: make sure it's closed before saying so
                try:
                    self._switch("bulb", 0)
                except gp.GPhoto2Error:
                    pass
                exp.error = (f"the camera wouldn't start a Bulb exposure ({e}): mode dial on M or B, manual focus, "
                             "and lens on")
                return exp
            exp.opened = time.monotonic()
            closed = False
            try:
                hold = max(0.0, seconds + self.bulb_lead_s)
                while (left := hold - (time.monotonic() - exp.opened)) > 0:
                    if cancel is not None and cancel.is_set():
                        break
                    self._listen(exp, min(0.1, left))
            finally:
                for _ in range(5):                            # always close the shutter, even on an error
                    try:
                        self._switch("bulb", 0)
                        closed = True
                        break
                    except gp.GPhoto2Error:
                        time.sleep(0.3)
                exp.closed = time.monotonic()
            if not closed:
                exp.error = "the camera didn't answer when told to close the shutter: switch it off and on"
                return exp
            deadline = time.monotonic() + self.FILE_WAIT_S
            while time.monotonic() < deadline and exp.jpeg is None:
                self._listen(exp, 0.2)
            if len(exp.files) < 2:
                self._listen(exp, 1.5)                        # the RAW can come after the JPEG
            self._keep_on_pi(exp)
            exp.ok = exp.jpeg is not None
            if not exp.ok:
                exp.error = ("the camera reported no JPEG after the exposure: set the image quality to RAW + JPEG"
                             if exp.files else "the camera reported no new photo after the exposure")
            return exp

    def _keep_on_pi(self, exp):
        """Photos outside a card folder (/store_...) are only in the camera's memory. Save their RAW and JPEG now, as
        the camera forgets them. With 'card+sdram' the RAW is on the card too, so only the JPEG is needed."""
        gp = self.gp
        loose = [f for f in exp.files if not f[0].startswith("/store_")]
        if not loose:
            return
        try:
            w = self._find(self._cam.get_config(), ("capturetarget",))
            on_card = w is not None and str(w.get_value()).lower() == "card+sdram"
        except gp.GPhoto2Error:
            on_card = False
        stem, kept = self.frames.next_stem(), []
        for folder, name in exp.files:
            if folder.startswith("/store_"):
                kept.append((folder, name))
                continue
            if on_card and not is_jpeg(name):
                continue
            data = self._cam.file_get(folder, name, gp.GP_FILE_TYPE_NORMAL).get_data_and_size()
            if on_card:
                self._last = (name, bytes(memoryview(data)))
                kept.append(("/camera_memory", name))
            else:
                kept.append(self.frames.save(stem + Path(name).suffix.lower(), bytes(memoryview(data))))
        exp.files[:] = kept

    # ---------- files ----------
    def list_files(self, top: str = "/") -> list:
        try:
            card = super().list_files(top)
        except self.gp.GPhoto2Error:
            card = []                         # some makes don't show their card while being controlled
        return card + self.frames.list()

    def download(self, folder: str, name: str) -> bytes:
        if folder == PiFrames.FOLDER:
            data = self.frames.read(name)
        elif folder == "/camera_memory":
            if getattr(self, "_last", ("",))[0] != name:
                raise CameraError(f"{name} is no longer in the camera's memory")
            data = self._last[1]
        else:
            data = super().download(folder, name)
        return shrink(data) if self._small and is_jpeg(name) else data


# ---------------------------------------------------------------- Pentax

PENTAX_USB = ("25fb", "0a17")                 # Ricoh Imaging, and Pentax before it
PENTAX_TOOL = "pktriggercord-cli"


def pentax_plugged_in(root: str = "/sys/bus/usb/devices") -> bool:
    for f in Path(root).glob("*/idVendor"):
        try:
            if f.read_text().strip().lower() in PENTAX_USB:
                return True
        except OSError:
            pass
    return False


class PentaxCamera(ByHandFocus):
    """Pentax K bodies through pktriggercord-cli: one run of the tool per photo or status reading.

    The tool sets the camera's Bulb timer (or, on older bodies, holds the shutter), waits, and copies the photo out of
    the camera's memory. The photo doesn't go to the camera's own card, so every RAW is saved on the Pi. The JPEG for
    plate solving is the preview inside the RAW."""
    MODES = ("Green", "P", "Sv", "Tv", "Av", "TAv", "M", "B", "X")     # pslr.h, PSLR_GUI_EXPOSURE_MODE_*
    ISOS = ("100", "200", "400", "800", "1600", "3200", "6400", "12800")
    STOPS = ("1.4", "1.8", "2", "2.8", "3.5", "4", "4.5", "5.6", "6.7", "8", "11", "16", "22")
    # Bodies that need their Bulb timer set, not press and hold (old_bulb_mode false in pslr_model.c), and whose timer
    # the tool can set (pentax_settings.json has its address).
    TIMER_BODIES = ("K-70", "K-1", "K-1 II")
    # The same, but the tool can't set their timer: the shutter could stay open. For the K-3II it would use Astrotracer
    # instead, which moves the sensor to follow the stars and would fight the tracker.
    NO_TIMER = ("KP", "K-3II", "K-3III", "645Z")
    TIMER_MIN, TIMER_MAX = 10, 1200           # the K-70's menu offers 10 s to 20 min
    READOUT_S = 90                            # longest wait for the photo once the shutter has closed

    def __init__(self, frames: PiFrames, tool: str = PENTAX_TOOL, run=subprocess.run, popen=subprocess.Popen):
        self.frames, self.tool, self._run, self._popen = frames, tool, run, popen
        self._lock = threading.Lock()
        self._on = False
        self.model, self.iso, self.aperture = "Pentax", "", ""
        self._small = False
        self._seen = {}

    @property
    def connected(self) -> bool:
        return self._on

    def connect(self):
        if not shutil.which(self.tool):
            raise CameraError("Pentax camera found, but its control program isn't installed: run "
                              "tools/install_pentax.sh on the Pi, then unplug the camera and plug it in again")
        with self._lock:
            self._read()
            if self.model in self.NO_TIMER:
                raise CameraError(f"the Pentax {self.model} isn't supported: its control program can't set this "
                                  "body's Bulb timer")
            self._on = True

    def close(self):
        self._on = False

    def _read(self) -> dict:
        """Ask the camera for its settings. 'name : value' lines, as pslr_get_status_info prints them."""
        try:
            r = self._run([self.tool, "--status", "--timeout", "5"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CameraError(f"the Pentax didn't answer: {e}") from e
        m = re.search(r":\s*(\S.*?) Connected", r.stdout)
        found = {k.strip(): v.strip() for k, sep, v in
                 (line.partition(":") for line in r.stdout.splitlines()) if sep}
        if not m or "exposure mode" not in found:
            raise CameraError("the Pentax didn't answer: camera on, USB connection set to MSC in its menu, and "
                              "plugged in again after changing it")
        self.model = m.group(1).replace("PENTAX", "").strip() or "Pentax"
        self._seen = found
        return found

    def _mode(self, s) -> str:
        try:
            return self.MODES[int(s["exposure mode"])]
        except (KeyError, ValueError, IndexError):
            return str(s.get("exposure mode", ""))

    def _battery(self, s):
        m = re.match(r"[\d.]+V", s.get("battery", ""))
        return m.group(0) if m else None

    def status(self) -> dict:
        with self._lock:
            s = self._read()
        return {"batterylevel": self._battery(s), "availableshots": None, "iso": self.iso or s.get("current iso"),
                "imageformat": "RAW, saved on the Pi", "autoexposuremode": self._mode(s),
                "model": f"Pentax {self.model}"}

    def describe(self) -> dict:
        with self._lock:
            s = self._read()
        mode = self._mode(s)
        now_iso = self.iso or s.get("fixed iso") or s.get("current iso", "")
        now_f = self.aperture or f_number(s.get("set aperture")) or ""
        warnings = [] if mode == "B" else [f"Mode dial is on {mode}: turn it to B"]
        drive = s.get("drive mode")
        if drive and "single" not in drive.lower():
            warnings.append(f"Drive mode is {drive}: set it to Single")
        if s.get("shake reduction") == "on":
            warnings.append("Shake reduction is on: turn it off for long exposures on a tracker")
        if self.model in self.TIMER_BODIES:
            warnings.append(f"This camera's shortest timed exposure is {self.TIMER_MIN} s, so shorter frames for "
                            f"alignment and pointing also take {self.TIMER_MIN} s. Stop waits for the frame to end")
        return {"settable": {
                    "iso": {"label": "ISO", "value": now_iso, "readonly": False,
                            "choices": list(dict.fromkeys(self.ISOS + ((now_iso,) if now_iso else ())))},
                    "aperture": {"label": "Aperture", "value": now_f, "readonly": False,
                                 "choices": list(dict.fromkeys(self.STOPS + ((now_f,) if now_f else ())))}},
                "info": {"autoexposuremode": {"label": "Mode dial", "value": mode},
                         "lensname": {"label": "Lens", "value": s.get("lens")},
                         "batterylevel": {"label": "Battery", "value": self._battery(s)}},
                "warnings": warnings + [UNTRIED]}

    def get(self, name):
        return {"iso": self.iso, "aperture": self.aperture, "imageformat": "RAW + JPEG"}.get(name)

    def set_setting(self, name: str, value: str) -> str:
        """Kept here and sent with each photo: the tool sets them as it shoots."""
        if name == "iso" and re.fullmatch(r"\d+", str(value)):
            self.iso = str(value)
        elif name == "aperture" and f_number(value):
            self.aperture = f_number(value)
        else:
            raise CameraError(f"{name} can't be set to {value} on a Pentax from here")
        return value

    def ensure(self, name: str, value: str | None):
        if name == "imageformat":
            self._small = "smaller" in str(value).lower()
        elif value and name in ("iso", "aperture"):
            self.set_setting(name, value)

    def expose(self, seconds: float, cancel: threading.Event | None = None, keep_live_view: bool = False) -> Exposure:
        exp = Exposure(requested_s=seconds)
        with self._lock:
            if not self._on:
                raise CameraError("not connected")
            exp.error = self.frames.room_problem() or ""
            if exp.error:
                return exp
            timed = self.model in self.TIMER_BODIES
            secs = max(1, round(seconds))
            if timed:
                if secs > self.TIMER_MAX:
                    exp.error = f"the {self.model}'s Bulb timer stops at {self.TIMER_MAX // 60} minutes: use shorter subs"
                    return exp
                secs = max(self.TIMER_MIN, secs)
            stem = self.frames.next_stem()
            tmp = self.frames.path / f"shot_{stem}"           # the tool adds -0000.dng
            cmd = [self.tool, "--file_format", "DNG", "-t", str(secs), "-F", "1", "--timeout", "10", "-o", str(tmp)]
            if self.iso:
                cmd += ["-i", self.iso]
            if self.aperture:
                cmd += ["-a", self.aperture]
            exp.opened = time.monotonic()
            try:
                p = self._popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            except OSError as e:
                exp.error = f"couldn't start the Pentax control program: {e}"
                return exp
            # Never stopped half way, not even by Stop: the camera would carry on by itself, and its photo would turn
            # up in place of the next one.
            try:
                said, _ = p.communicate(timeout=secs + self.READOUT_S)
            except subprocess.TimeoutExpired:
                p.kill()
                said, _ = p.communicate()
                exp.error = "the Pentax took the photo but didn't hand it over: switch the camera off and on"
            exp.closed = time.monotonic()                     # nothing moves until the photo is here
            got = sorted(self.frames.path.glob(tmp.name + "*"))
            whole = [g for g in got if g.stat().st_size > 100_000]
            if not exp.error and not whole:
                last = (said or "").strip().splitlines()
                exp.error = "the Pentax gave no photo" + (f" ({last[-1][:120]})" if last else "") + ": mode dial on B?"
            if exp.error:
                for g in got:
                    if g not in whole:
                        g.unlink()                            # empty leftovers of this attempt only
                return exp
            raw = self.frames.path / (stem + whole[0].suffix.lower())
            whole[0].rename(raw)
            exp.files = [(PiFrames.FOLDER, raw.name)]
            try:
                self.frames.read(stem + ".jpg")
            except CameraError:
                exp.error = f"{raw.name} is saved on the Pi, but has no JPEG preview inside for plate solving"
                return exp
            exp.files.append((PiFrames.FOLDER, stem + ".jpg"))
            exp.ok = True
            return exp

    def list_files(self) -> list:
        return self.frames.list()

    def download(self, folder: str, name: str) -> bytes:
        data = self.frames.read(name)
        return shrink(data) if self._small and is_jpeg(name) else data


# ---------------------------------------------------------------- picks the driver

class AutoCamera:
    """The camera as the rest of the rig sees it. connect() finds out what's plugged in and picks its driver;
    everything else goes to that driver."""

    def __init__(self, frames_path: Path, gp=None, usb_root: str = "/sys/bus/usb/devices"):
        self.frames, self._gp, self._usb = PiFrames(frames_path), gp, usb_root
        self.driver = None
        self.name = ""

    @property
    def connected(self) -> bool:
        return self.driver is not None and self.driver.connected

    @property
    def can_focus(self) -> bool:
        return getattr(self.driver, "can_focus", True)

    def connect(self):
        self.driver = None
        if pentax_plugged_in(self._usb):
            cam = PentaxCamera(self.frames)
            cam.connect()
            self.driver, self.name = cam, f"Pentax {cam.model} (not tried yet: please report)"
            return
        gp = self._gp
        if gp is None:
            import gphoto2 as gp              # only on the Pi
        handle = gp.Camera()
        try:
            handle.init()
        except gp.GPhoto2Error as e:
            raise CameraError(f"camera not found or busy: {e}") from e
        try:
            cfg = handle.get_config()

            def has(name):
                try:
                    cfg.get_child_by_name(name)
                    return True
                except gp.GPhoto2Error:
                    return False
            if has("eosremoterelease"):
                cam = Camera()
                cam.connect(handle)
                self.driver, self.name = cam, "Canon EOS"
                return
            if not has("bulb"):
                raise CameraError("this camera doesn't offer Bulb over USB, so the rig can't use it")
            make = ""
            try:
                make = str(handle.get_abilities().model)
            except Exception:
                pass
            if "fuji" in make.lower():
                raise CameraError("Fujifilm isn't supported: its Bulb over USB autofocuses first, which fails on stars")
            cam = BulbCamera(self.frames, make)
            cam.attach(handle)
            self.driver, self.name = cam, f"{make or 'other make'} (not tried yet: please report)"
        except BaseException:
            if self.driver is None:
                try:
                    handle.exit()
                except Exception:
                    pass
            raise

    def close(self):
        d, self.driver = self.driver, None
        if d is not None:
            d.close()

    def __getattr__(self, name):              # only reached for names not defined above
        d = self.__dict__.get("driver")
        if name.startswith("_"):
            raise AttributeError(name)
        if d is None:
            raise CameraError("Camera not connected: switch it on and check the USB cable")
        return getattr(d, name)
