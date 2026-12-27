"""Focus from the page: drive the lens with the camera's focus motor and measure the stars after each move.

The EF 50 mm f/1.8 STM is focus-by-wire, and the 60D drives it over USB in live view with the lens switch on MF
(tested indoors 21 Nov 2026). The focus ring is tiny and sits under the dew strap, so this replaces it.

  move     Near/Far, size 1 (fine), 2 (medium) or 3 (coarse), then a frame to measure
  measure  one frame: median star size (FWHM, arcsec) of up to 80 stars, and a crop of one star
  home     to the infinity end (coarse Far moves until the lens stops); positions count from there. Best focus
           is NOT at the stop: about 36 fine steps in at f/4 (22 Nov 2026)
  auto     home, map the hot pixels (one frame well out of focus), home, medium steps in until the stars grow
           again, then fine steps through the best, a curve fitted to the fine steps, then home again and step
           straight to the best (always arriving from the same direction). During the sweeps a star counts only
           if it was also in the frame before (noise specks are random), and a medium sweep whose sizes hardly
           change is refused (hot pixels and noise read the same at every focus: 29 Nov 2026). The final star
           size is kept as the reference the first frame of a run is checked against.
  stop     stops after the current move or frame

Frames use the alignment ISO, the imaging aperture (focus where you'll shoot) and the alignment exposure,
saved as a full-size JPEG only (the camera's format is put back afterwards), shot from live view so the mirror
stays up (no mirror shake in a 2 s frame). Live view goes off when focusing ends. The star size comes from the
grey (luminance) of the JPEG, mostly green. In focus (22 Nov 2026, RAW, f/4) blue matches green and red is
about 20 % larger (near infrared through the modified camera).
"""
from __future__ import annotations

import base64
import io
import math
import threading
import time

import numpy as np

STEP_FINE = {1: 1, 2: 10, 3: 55}    # rough step sizes in fine steps (indoor test, 21 Nov 2026)
HOME_FULL = 30                      # coarse Far moves that reach the infinity end from anywhere in the lens's travel
HOME_MARGIN = 3                     # ... or, when the lens hasn't been touched since a full trip, what's needed + 3
# 22 Nov 2026: 9 coarse moves fell short after the ring had been turned by hand. The lens stopped part way, which
# happened to be sharp, and later trips pushed it on to the real stop, about 36 fine steps past best focus.
MEDIUM_MAX = 16                     # medium steps searched in from the infinity end
FINE_MAX = 26                       # fine steps searched through the best medium step
FINE_STEP = 2                       # ... measured every 2nd fine step: the curve is flat over ~10 fine steps near the
                                    # best (60D, 50 mm STM), so single steps only added frames (~2 min of a 7-8 min focus)
FOCUS_FORMAT = "Large Fine JPEG"
NARROWBAND_KEEP = 0.9               # share of the frame measured with a narrowband filter
NARROWBAND_MIN_STARS = 12
LIVE_VIEW_MAX_S = 10.0              # focus frames this long or longer are taken mirror down (see _take_frame)
REFOCUS_SPAN = 16                   # quick refocus: fine steps searched either side of the current focus
REFOCUS_STEP = 2                    # ... in pairs of fine steps (17 frames)
MIN_STARS = 20                      # fewer stars than this and a focus frame isn't trusted (23 Nov 2026: in twilight a
                                    # 19-star frame read 45" at the end stop, mostly hot pixels, and sent auto focus the wrong way)
MIN_GAIN = 0.03                     # keep a new focus only if its stars are at least 3 % smaller
# 30 Nov 2026: on the 29 Nov frames the measurement counted hot pixels and JPEG noise specks as "80 stars" of
# 44-51", the same size as stars in focus, even with the lens cap on. Three defences:
MATCH_PX = 3.0                      # a star must sit within this of a point (full-resolution JPEG pixels)
HOT_MAP_COARSE = 3                  # 1. hot pixels: a frame this many coarse moves in from the infinity end (~165
HOT_MAX_FWHM_PX = 6.0               #    fine steps) blurs real stars away; small "stars" still there are hot pixels
                                    # 2. noise specks: during a sweep a star counts only if it was also in the
                                    #    frame before (stars stay put while tracking; specks are random)
FLAT_RATIO = 1.25                   # 3. a medium sweep with no clear minimum whose sizes all lie within 25 % is
                                    #    refused: real stars grow away from focus, hot pixels don't
REF_TOLERANCE = 1.5                 # first frame of a run: stars this many times the last focus result = out of focus


def star_list(gray: np.ndarray, max_stars: int = 80, gamma: float = 1.0, exclude=None, require=None,
              tol: float = MATCH_PX):
    """The brighter unsaturated stars in a greyscale image (numpy uint8, 0-255).

    exclude: (y, x) points to ignore (a hot-pixel map); require: (y, x) points a star must be near (the stars of
    the frame before), or None. Returns (stars, seen): stars a list of (fwhm_px, y, x) that pass both, seen an
    array of (y, x) of every star fitted that isn't excluded (whether or not it passed `require`), for the next
    frame to be matched against."""
    from scipy import ndimage
    from scipy.optimize import curve_fit

    exclude = None if exclude is None or len(exclude) == 0 else np.asarray(exclude, float)
    if require is not None:
        require = np.asarray(require, float).reshape(-1, 2)

    def close(pts, y, x):
        return pts is not None and len(pts) > 0 and float(np.min(np.hypot(pts[:, 0] - y, pts[:, 1] - x))) <= tol

    H, W = gray.shape
    h2, w2 = H // 2, W // 2
    small = gray[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).mean(axis=(1, 3), dtype=np.float32)
    sm = ndimage.gaussian_filter(small, 1.0)
    del small
    bgs = ndimage.median_filter(sm[::4, ::4], size=9)
    sm -= np.repeat(np.repeat(bgs, 4, axis=0), 4, axis=1)[:h2, :w2]
    noise = 1.4826 * float(np.median(np.abs(sm[::2, ::2] - np.median(sm[::2, ::2])))) or 1.0
    peaks = (sm == ndimage.maximum_filter(sm, 9)) & (sm > 8 * noise)
    ys, xs = np.nonzero(peaks)
    if len(ys) == 0:
        return [], np.zeros((0, 2))
    order = np.argsort(-sm[ys, xs])
    del sm, peaks
    r = 12
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]

    def gauss(c, a, y0, x0, s, b):
        return (a * np.exp(-((c[0] - y0) ** 2 + (c[1] - x0) ** 2) / (2 * s * s)) + b).ravel()

    stars, seen = [], []
    for i in order[:max_stars * 3]:
        y, x = int(ys[i]) * 2 + 1, int(xs[i]) * 2 + 1
        if y < r + 2 or x < r + 2 or y >= H - r - 2 or x >= W - r - 2:
            continue
        patch = gray[y - 2:y + 3, x - 2:x + 3]                 # the brightest full-resolution pixel nearby
        dy, dx = np.unravel_index(int(np.argmax(patch)), patch.shape)
        y, x = y + dy - 2, x + dx - 2
        if close(exclude, y, x):
            continue
        raw = gray[y - r:y + r + 1, x - r:x + r + 1]
        if raw.max() >= 250:            # saturated: its core is clipped, so it looks bigger than it is
            continue
        sub = raw.astype(np.float64)
        if gamma != 1.0:
            sub = 255.0 * (sub / 255.0) ** gamma
        b0 = float(np.median(sub))
        try:
            p, _ = curve_fit(gauss, (yy, xx), sub.ravel(), p0=(float(sub.max()) - b0, 0, 0, 2.0, b0), maxfev=2000)
        except Exception:
            continue
        s = abs(p[3])
        if p[0] <= 0 or not 0.6 < s < r or abs(p[1]) > 4 or abs(p[2]) > 4:   # 0.6: hot pixels are smaller
            continue
        seen.append((y, x))
        if require is not None and not close(require, y, x):
            continue
        stars.append((2.3548 * s, y, x))
        if len(stars) >= max_stars:
            break
    return stars, np.array(seen, float).reshape(-1, 2)


def star_size(gray: np.ndarray, max_stars: int = 80, gamma: float = 1.0, exclude=None, require=None):
    """Median FWHM (pixels) of the brighter unsaturated stars in a greyscale image (numpy uint8, 0-255),
    the star count, and (y, x) of a typical star for the crop. None if no stars are found.
    exclude / require: as for star_list.

    Memory matters on the Pi Zero (about 200 MB free beside the rig): stars are found on a half-size copy and
    only small full-resolution patches around them are fitted (22 Nov 2026: a full-size float pipeline on an
    18 MP frame got the rig killed for running out of memory).
    gamma: undo a brightness curve first (1 = measure as is). The rig measures the camera's JPEG as it is:
    the curve makes stars read wider than in the RAW, but the smallest reading is still the best focus, and undoing
    it lets single hot pixels pass for sharp stars."""
    stars, _ = star_list(gray, max_stars, gamma, exclude, require)
    return typical_star(stars)


def trail_px(gray: np.ndarray, half: int = 600) -> float | None:
    """How long the bright stars near the middle are, in pixels, when most are clearly streaks; else None."""
    from scipy import ndimage
    h, w = gray.shape
    a = gray[max(0, h // 2 - half):h // 2 + half, max(0, w // 2 - half):w // 2 + half].astype(np.float32)
    a -= ndimage.gaussian_filter(a, 12)
    labels, n = ndimage.label(a > 8 * 1.4826 * max(0.5, float(np.median(np.abs(a)))), np.ones((3, 3)))
    shapes = []
    for i, box in enumerate(ndimage.find_objects(labels), 1):
        y, x = np.nonzero(labels[box] == i)
        if not 6 <= len(y) <= 400:
            continue                                     # hot pixels and noise; the very brightest stars
        spread = np.linalg.eigvalsh(np.cov(np.vstack([x, y])) + np.eye(2) / 12)
        shapes.append((len(y), 3.46 * math.sqrt(spread[1]), math.sqrt(spread[1] / spread[0])))
    if len(shapes) < 15:
        return None
    top = np.array(sorted(shapes, reverse=True)[:80])
    length, ratio = np.median(top[:, 1]), np.median(top[:, 2])
    return round(float(length), 1) if ratio > 1.8 and length > 6 else None


def typical_star(stars: list):
    """star_size's answer from star_list's stars."""
    if not stars:
        return None
    sizes = np.array([s[0] for s in stars])
    med = float(np.median(sizes))
    k = int(np.argmin(np.abs(sizes - med)))
    return med, len(stars), (stars[k][1], stars[k][2])


def centre_box(w: int, h: int, keep: float) -> tuple:
    """(left, top) of the centre crop jpeg_centre_grey keeps, in full-image pixels."""
    return int(w * (1 - keep) / 2), int(h * (1 - keep) / 2)


def to_crop(points, w: int, h: int, keep: float):
    """Full-image (y, x) points -> coordinates in the centre crop (None stays None)."""
    if points is None:
        return None
    mx, my = centre_box(w, h, keep)
    return np.asarray(points, float).reshape(-1, 2) - (my, mx)


def jpeg_centre_grey(data: bytes, keep: float = 0.5, red: bool = False) -> np.ndarray:
    """The centre of a JPEG as greyscale uint8, decoded straight to grey (a third of the memory of colour).
    keep: the fraction of the width and height kept.
    red: the red channel instead of grey, for a hydrogen-alpha (narrowband) filter: through one, grey is mostly
    green and finds few stars."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if red:
        im.load()                       # cropped before the channel is taken: 60 MB less at the peak
    else:
        im.draft("L", im.size)
        im = im.convert("L")
    w, h = im.size
    mx, my = centre_box(w, h, keep)
    im = im.crop((mx, my, w - mx, h - my))
    return np.asarray(im.convert("RGB").getchannel("R") if red else im)


def star_crop_png(gray: np.ndarray, yx, half: int = 20, zoom: int = 4) -> str:
    """A small enlarged crop around one star, as a data: URL (greyscale PNG)."""
    from PIL import Image
    y, x = yx
    sub = gray[max(0, y - half):y + half + 1, max(0, x - half):x + half + 1].astype(np.float32)
    lo, hi = float(np.percentile(sub, 20)), float(sub.max())
    sub = np.clip((sub - lo) / max(hi - lo, 1.0), 0, 1) ** 0.6 * 255
    im = Image.fromarray(sub.astype(np.uint8)).resize((sub.shape[1] * zoom, sub.shape[0] * zoom), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class SimLens:
    """A pretend lens: position in fine steps from the infinity end; best focus at `best` (moves as it cools)."""
    BEST = 37

    def __init__(self):
        self.pos = 300
        self.best = self.BEST
        self.stars = 60                 # stars measured in a run frame (a test drops it to fake cloud)

    def move(self, direction, size, count):
        for _ in range(count):
            self.pos = max(0, self.pos + (STEP_FINE[size] if direction == "Near" else -STEP_FINE[size]))

    def points(self, offset):
        """What the star finder would list in a run frame at this dither offset: hot pixels, which stay put, and
        stars, which move with the dither."""
        rng = np.random.default_rng(1)
        hot, sky = rng.uniform(100, 1900, (50, 2)), rng.uniform(100, 1900, (30, 2))
        return hot if self.stars < MIN_STARS else np.vstack([hot, sky + offset])

    def fwhm_px(self, rng):
        return math.hypot(3.4, 0.16 * (self.pos - self.best)) * (1 + rng.normal(0, 0.02))


class FocusSession:
    def __init__(self, camera, settings, log, sim: bool, is_busy=lambda: False):
        self.camera, self.s, self.log, self.sim, self.is_busy = camera, settings, log, sim, is_busy
        self.state = "idle"             # idle | moving | measuring | auto
        self.message = ""
        self.position = None            # fine steps from the infinity end, once homed
        self.history = []               # recent star sizes (arcsec), newest last
        self.best = None                # {"arcsec", "position"}
        self.last = None                # {"arcsec", "stars", "file"}
        self.crop = None
        self.focus_pair = None          # (medium, fine) steps in from the infinity end that auto focus chose
        self.hot_map = None             # (y, x) of hot pixels in the full image, from the last auto focus
        self.reference = None           # {"arcsec", "aperture"}: the star size auto focus or a refocus ended on
        self._in_sweep = False          # during a sweep a star must also be in the frame before (noise specks aren't)
        self._prev_seen = None
        self._stop = threading.Event()
        self._thread = None
        self._rng = np.random.default_rng()
        self.sim_lens = SimLens() if sim else None

    @property
    def active(self) -> bool:
        return self.state != "idle"

    def arcsec_per_px(self) -> float:
        return 206.265 * self.s.pixel_um / self.s.focal_mm

    # ---------------- commands ----------------
    def command(self, c: str, direction=None, size=None, count=1) -> str | None:
        if c == "stop":
            self._stop.set()
            return None
        if c in ("move", "measure", "home", "auto") and self.is_busy():
            return "The camera is in use (a run, polar alignment or pointing): stop it first"
        if self.active:
            return "Busy: wait for the current move or frame"
        if c in ("move", "home", "auto") and not self.sim and not getattr(self.camera, "can_focus", True):
            return "The rig can't move the focus on this make of camera: focus by hand, then press Measure"
        if c == "move":
            try:
                size, count = int(size), max(1, min(20, int(count or 1)))
            except (TypeError, ValueError):
                return "Move needs a size of 1, 2 or 3"
            if direction not in ("Near", "Far") or size not in STEP_FINE:
                return "Move needs Near or Far and a size of 1, 2 or 3"
            self._run("moving", lambda: self._move_and_measure(direction, size, count))
        elif c == "measure":
            self._run("measuring", self._measure_once)
        elif c == "home":
            self._run("moving", self._home_only)
        elif c == "auto":
            self._run("auto", self._auto)
        else:
            return f"Unknown command {c}"
        return None

    def _run(self, state, fn):
        self._stop.clear()
        self.state = state

        def go():
            try:
                fn()
            except Exception as e:
                self.message = f"Focus stopped: {e}"
                self.log(f"Focus: {self.message}")
            finally:
                self._end_sweep()
                self._live_view_off()
                self.state = "idle"
        self._thread = threading.Thread(target=go, daemon=True)
        self._thread.start()

    # ---------------- moving ----------------
    def _move(self, direction, size, count=1):
        if self.sim:
            for _ in range(count):
                if self._stop.is_set():
                    break
                self.sim_lens.move(direction, size, 1)
                time.sleep(0.05)
        else:
            self.camera.focus_move(direction, size, count, cancel=self._stop)
        if self.position is not None:
            self.position = max(0, self.position + (1 if direction == "Near" else -1) * STEP_FINE[size] * count)

    def _home(self, full: bool = False):
        """To the infinity end stop. A full trip (HOME_FULL coarse moves) when asked or when the position is
        unknown; otherwise, inside one auto focus or refocus where nothing else moves the lens, just enough."""
        self.message = "Going to the infinity end"     # callers set their own message after the trip
        if full or self.position is None:
            n = HOME_FULL
        else:
            n = min(HOME_FULL, math.ceil(self.position / STEP_FINE[3]) + HOME_MARGIN)
        self._move("Far", 3, n)
        self.position = 0

    def _home_only(self):
        self.focus_pair = None
        self._home(full=True)
        self.message = "At the infinity end. Autofocus, or move Near to find focus"
        self.log("Focus: at the infinity end")

    def _move_and_measure(self, direction, size, count):
        self.focus_pair = None          # moved by hand: the auto-focus position no longer describes it
        self.message = f"Moving {direction.lower()} ({count} × {('fine', 'medium', 'coarse')[size - 1]})"
        self._move(direction, size, count)
        if not self._stop.is_set():
            self._measure_once()

    # ---------------- measuring ----------------
    def _measure(self):
        """One frame: star size in arcsec, or None (message set)."""
        if self.sim:
            time.sleep(0.2)
            px = self.sim_lens.fwhm_px(self._rng)
            n = self.sim_lens.stars
            self.last = {"arcsec": round(px * self.arcsec_per_px(), 1), "stars": n, "file": "sim", "usable": n >= MIN_STARS}
            if n < MIN_STARS:
                self.message = f"Only {n} stars: too few to judge focus (twilight, cloud, or use longer focus frames)"
                return None
            self._record(self.last["arcsec"])
            self._clear_stale()
            return self.last["arcsec"]
        data, name = self._take_frame()
        if data is None:
            return None
        from PIL import Image
        w, h = Image.open(io.BytesIO(data)).size
        g = jpeg_centre_grey(data, keep=self._keep(), red=self.s.narrowband_red)
        del data
        excl = to_crop(self.hot_map, w, h, self._keep())
        req = None
        if self._in_sweep:
            req = self._prev_seen if self._prev_seen is not None else np.zeros((0, 2))
        stars, seen = star_list(g, exclude=excl, require=req)
        first_of_sweep = self._in_sweep and self._prev_seen is None
        if self._in_sweep:
            self._prev_seen = seen
        if not stars:
            if first_of_sweep:
                self.message = "First frame: its stars are the reference for the next one"
            elif len(seen):
                self.message = "No star repeated from the frame before: noise, not stars (use longer focus frames)"
            else:
                self.message = "No stars measured: check the lens cap, cloud, and that it's not far out of focus"
            self.last = {"arcsec": None, "stars": 0, "file": name, "usable": False}
            return None
        sizes = np.array([st[0] for st in stars])
        px, n = float(np.median(sizes)), len(stars)
        k = int(np.argmin(np.abs(sizes - px)))
        self.last = {"arcsec": round(px * self.arcsec_per_px(), 1), "stars": n, "file": name, "usable": n >= self._min_stars()}
        try:
            self.crop = star_crop_png(g, (stars[k][1], stars[k][2]))
        except Exception:
            self.crop = None
        if n < self._min_stars():
            self.message = f"Only {n} stars: too few to judge focus (twilight, cloud, or use longer focus frames)"
            return None
        self._record(self.last["arcsec"])
        self._clear_stale()
        return self.last["arcsec"]

    def _clear_stale(self):
        """A good frame after a poor one: the poor frame's message no longer holds."""
        if self.message.startswith(("Only ", "No star", "First frame")):
            self.message = f"Stars {self.last['arcsec']:.0f}\" from {self.last['stars']} stars"

    def _keep(self) -> float:
        """The share of the frame's width and height autofocus measures: most of it with a narrowband filter, which
        shows about a quarter of the stars."""
        return NARROWBAND_KEEP if self.s.narrowband_red else 0.5

    def _min_stars(self) -> int:
        """Stars a focus frame needs."""
        return NARROWBAND_MIN_STARS if self.s.narrowband_red else MIN_STARS

    def _take_frame(self):
        """One focus frame from live view: (JPEG bytes, file name), or (None, None) with the message set."""
        cam = self.camera
        old_format = cam.get("imageformat")
        try:
            cam.ensure("iso", self.s.pa_iso)
            cam.ensure("aperture", self.s.image_aperture)
            cam.ensure("imageformat", FOCUS_FORMAT)
            # Short frames come from live view: the mirror is already up, so no mirror shake. Long ones (10 s and over)
            # are taken mirror down: long live-view frames through a narrowband filter had a large glare and few
            # stars, and mirror shake doesn't matter in them. Focus moves turn live view back on by themselves.
            lv = self.s.pa_exposure_s < LIVE_VIEW_MAX_S
            if lv:
                cam.live_view(True)
            exp = cam.expose(self.s.pa_exposure_s, cancel=self._stop, keep_live_view=lv)
        finally:
            try:
                cam.ensure("imageformat", old_format)
            except Exception as e:
                self.log(f"Focus: couldn't put the image format back ({e}): check Settings → Camera")
        if not exp.ok:
            self.message = exp.error or "Exposure failed"
            return None, None
        return cam.download(*exp.jpeg), exp.jpeg[1]

    def _map_hot_pixels(self):
        """With the lens well out of focus real stars smear into faint discs, but hot pixels stay sharp: note
        where they are, so later frames ignore them. Leaves the lens there (the caller goes home after)."""
        self.message = "Mapping hot pixels (lens well out of focus)"
        self._move("Near", 3, HOT_MAP_COARSE)
        if self._stop.is_set():
            return
        if self.sim:
            self.hot_map = np.zeros((0, 2))
            return
        data, _ = self._take_frame()
        if data is None:
            return
        from PIL import Image
        w, h = Image.open(io.BytesIO(data)).size
        g = jpeg_centre_grey(data, keep=self._keep(), red=self.s.narrowband_red)
        del data
        stars, _ = star_list(g, max_stars=400)
        mx, my = centre_box(w, h, self._keep())
        self.hot_map = np.array([(y + my, x + mx) for f, y, x in stars if f < HOT_MAX_FWHM_PX], float).reshape(-1, 2)
        self.log(f"Focus: {len(self.hot_map)} hot pixels mapped")

    def _start_sweep(self):
        self._in_sweep, self._prev_seen = True, None

    def _end_sweep(self):
        self._in_sweep, self._prev_seen = False, None

    def _record(self, arcsec):
        self.history = (self.history + [arcsec])[-40:]
        if self.best is None or arcsec < self.best["arcsec"]:
            self.best = {"arcsec": arcsec, "position": self.position}

    def _measure_once(self):
        self.state = "measuring" if self.state != "auto" else self.state
        v = self._measure()
        if v is not None:
            self.message = f"Star size {v:.0f}\" from {self.last['stars']} stars"

    # ---------------- auto ----------------
    def _auto(self):
        self.best = None
        self.history = []
        self.log("Focus: autofocus started")
        self._home(full=True)
        if self._stop.is_set():
            return self._stopped()
        self._map_hot_pixels()
        if self._stop.is_set():
            return self._stopped()
        self._home()
        if self._stop.is_set():
            return self._stopped()
        self._start_sweep()
        # 1. medium steps in from the infinity end until the stars clearly grow again
        self.message = "Searching in medium steps"
        sizes = {0: self._measure()}
        k = best_k = 0
        rising = 0
        while k < MEDIUM_MAX and not self._stop.is_set():
            self._move("Near", 2)
            k += 1
            sizes[k] = self._measure()
            b = sizes[best_k]
            if sizes[k] is not None and (b is None or sizes[k] < b):
                best_k, rising = k, 0
            elif b is not None and (sizes[k] is None or sizes[k] > b * 1.15):
                rising += 1
                if rising >= 2:
                    break
        if self._stop.is_set():
            return self._stopped()
        if all(v is None for v in sizes.values()):
            self.message = (f"Too few stars at every focus (under {self._min_stars()}): use longer focus frames "
                            "(Settings → Camera → alignment exposure), or wait until it's darker or clearer"
                            if (self.last or {}).get("stars") else
                            "No stars found at any focus: check the lens cap and cloud, or use longer focus frames")
            self.log(f"Focus: {self.message}")
            return
        valid = [v for v in sizes.values() if v is not None]
        if rising < 2 and len(valid) >= 4 and max(valid) < FLAT_RATIO * min(valid):
            # 29 Nov 2026: hot pixels and noise read 44-48" at every focus and auto focus picked one of them
            self.message = (f"Star size hardly changed across the focus range ({min(valid):.0f}–{max(valid):.0f}\"): "
                            "these are probably hot pixels or noise, not stars. Use longer focus frames "
                            "(Settings → Camera → alignment exposure) and try again")
            self.log(f"Focus: {self.message}")
            return
        # 2. fine steps from one medium step before the best, through it
        start = max(0, best_k - 1)
        self._home()
        self.message = "Fine steps through the best"      # after the trip home, which sets its own message
        self._move("Near", 2, start)
        fine = {0: self._measure()}
        j = best_j = 0
        rising = 0
        while j < FINE_MAX and not self._stop.is_set():
            self._move("Near", 1, FINE_STEP)
            j += FINE_STEP
            fine[j] = self._measure()
            b = fine[best_j]
            if fine[j] is not None and (b is None or fine[j] < b):
                best_j, rising = j, 0
            elif b is not None and (fine[j] is None or fine[j] > b * 1.08):
                rising += 1
                if rising >= 2 and j - best_j >= 4:       # two frames clearly worse, 4+ fine steps past the best
                    break
        if self._stop.is_set():
            return self._stopped()
        target = self._fit(fine, best_j)
        # 3. home and step straight to the best, always arriving in the same direction
        self._home()
        self.message = "Going to the best focus"
        self._move("Near", 2, start)
        self._move("Near", 1, target)
        self.focus_pair = (start, target)
        final = self._measure()
        if final is not None:
            self.reference = {"arcsec": final, "aperture": self.s.image_aperture}
        self.message = (f"Focused: stars {final:.0f}\" (best seen {self.best['arcsec']:.0f}\")" if final is not None
                        else "Focused, but the last frame couldn't be measured")
        self.log(f"Focus: {self.message}, {self.position} fine steps from the infinity end")

    def quick_refocus(self) -> tuple:
        """During a run, between frames: search either side of the current focus and settle on the smallest
        stars. Every position is reached from the infinity end stop moving Near only: tested 22 Nov 2026, that
        repeats to about one fine step, while going out and back by counting does not (Far and Near steps differ).
        Keeps the old focus unless the new one is clearly better. Returns (changed, message). Blocks (3-4 min).
        Without a known focus (set by hand, or never auto-focused) it runs a full auto focus instead."""
        self._stop.clear()
        self.state = "auto"
        try:
            if self.focus_pair is None:
                self._auto()
                return True, "no known focus position, so a full autofocus: " + self.message
            m, f = self.focus_pair
            span = REFOCUS_SPAN
            back = 0 if f >= span else min(m, math.ceil((span - f) / STEP_FINE[2]))
            mb, fb = m - back, max(0, f + back * STEP_FINE[2] - span)
            self.history, self.best = [], None
            self._home(full=True)
            self._start_sweep()
            self.message = "Refocusing: searching around the current focus"
            self._move("Near", 2, mb)
            self._move("Near", 1, fb)
            vals = {}
            for j in range(2 * span // REFOCUS_STEP + 1):
                if self._stop.is_set():
                    break
                if j:
                    self._move("Near", 1, REFOCUS_STEP)
                vals[j] = self._measure()
            j_old = (f + back * STEP_FINE[2] - fb) / REFOCUS_STEP           # where the old focus sat in the sweep
            good = {j: v for j, v in vals.items() if v is not None}
            near_old = [v for j, v in good.items() if abs(j - j_old) <= 1]
            new_pair, why = None, None
            if self._stop.is_set():
                why = "stopped"
            elif len(good) < 5 or not near_old:
                why = "too few frames measured (cloud?)"
            else:
                best_j = min(good, key=good.get)
                target = self._fit(good, best_j)
                gain = 1 - good[best_j] / min(near_old)
                if gain < MIN_GAIN:
                    why = f"no better focus found (best {gain * 100:+.0f}%)"
                else:
                    new_pair = (mb, fb + target * REFOCUS_STEP)
                    if target in (0, max(vals)):
                        why = "best at the edge of the search: partly refocused"
            pair = new_pair or (m, f)
            self._home()
            self.message = "Refocus: going to the best focus"
            self._move("Near", 2, pair[0])
            self._move("Near", 1, pair[1])
            self.focus_pair = pair
            final = self._measure() if not self._stop.is_set() else None
            if final is not None:
                self.reference = {"arcsec": final, "aperture": self.s.image_aperture}
            if new_pair is None:
                msg = f"kept the focus: {why}"
            else:
                d = (pair[1] + pair[0] * STEP_FINE[2]) - (f + m * STEP_FINE[2])
                msg = (f"moved about {abs(d)} fine steps {'closer' if d > 0 else 'further'}"
                       + (f", stars {final:.0f}\"" if final else "") + (f" ({why})" if why else ""))
            self.message = "Refocus: " + msg
            return new_pair is not None, msg
        finally:
            self._end_sweep()
            self._live_view_off()
            self.state = "idle"

    @staticmethod
    def _fit(fine: dict, best_j: int) -> int:
        """Best fine step from a parabola through the points near the minimum (falls back to the smallest)."""
        pts = [(j, v) for j, v in fine.items() if v is not None]
        if len(pts) < 4:
            return best_j
        vmin = min(v for _, v in pts)
        near = [(j, v) for j, v in pts if v <= vmin * 1.5]
        if len(near) < 3:
            return best_j
        a, b, _ = np.polyfit([j for j, _ in near], [v for _, v in near], 2)
        if a <= 0:
            return best_j
        vertex = -b / (2 * a)
        lo, hi = min(j for j, _ in near), max(j for j, _ in near)
        return int(round(vertex)) if lo <= vertex <= hi else best_j

    def _live_view_off(self):
        if not self.sim:
            try:
                self.camera.live_view(False)
            except Exception:
                pass

    def _stopped(self):
        self.message = "Focus stopped"
        self.log("Focus: stopped")

    def status(self) -> dict:
        return {"state": self.state, "message": self.message, "position": self.position,
                "history": self.history, "best": self.best, "last": self.last, "crop": self.crop}
