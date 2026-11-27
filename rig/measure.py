"""Measure what each dither really did, from the camera's JPEG previews.

  find_stars(image)            star positions, brightness and size in one frame
  measure_shift(a, b)          shift between two frames (pixels), by matching their stars
  Calibrator                   turns (planned move, measured shift) pairs into calibration:
                               RA+ / RA- rates (arcsec per second of pulse), DEC arcsec per motor
                               step (with sign), and the camera's angle relative to RA

Pure numpy/scipy; no hardware. Works on the S2 JPEG (1920 x 1280) in a fraction of a second.

Notes:
  - The shift between two frames also contains any tracking drift (polar error, periodic error) over
    the time between them. For calibration use moves much larger than the drift, or subtract a drift
    measured between frames with no dither.
  - Image axes: x to the right, y down, as in the JPEG.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage


@dataclass
class Star:
    x: float
    y: float
    flux: float
    fwhm: float      # pixels, from second moments


@dataclass
class Frame:
    stars: list
    background: float
    noise: float

    @property
    def median_fwhm(self) -> float:
        return float(np.median([s.fwhm for s in self.stars])) if self.stars else float("nan")


@dataclass
class Shift:
    dx: float = 0.0
    dy: float = 0.0
    matches: int = 0
    rms: float = float("nan")    # residual after the fit, pixels
    ok: bool = False
    note: str = ""


def to_gray(img) -> np.ndarray:
    """PIL image, bytes of a JPEG, or numpy array -> float32 2D array."""
    if isinstance(img, (bytes, bytearray)):
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(img))
    a = np.asarray(img, dtype=np.float32)
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    return a


def find_stars(img, max_stars: int = 80, sigma: float = 5.0, min_pixels: int = 3) -> Frame:
    a = to_gray(img)
    # Background: a coarse median map, so a gradient (moon, light pollution) doesn't fool the threshold.
    # (Blocky 8x8 upscaling is plenty for a smooth background and ~30x faster than interpolating on the Pi.)
    small = a[::8, ::8]
    bg = ndimage.median_filter(small, size=9)
    bg = np.repeat(np.repeat(bg, 8, axis=0), 8, axis=1)[: a.shape[0], : a.shape[1]]
    d = a - bg
    # Robust noise estimate from the median absolute deviation.
    noise = float(1.4826 * np.median(np.abs(d[::4, ::4] - np.median(d[::4, ::4])))) or 1.0
    # Single hot pixels and specks are dropped by min_pixels below.
    mask = d > sigma * noise
    labels, n = ndimage.label(mask)
    if n == 0:
        return Frame([], float(np.median(bg)), noise)
    idx = np.arange(1, n + 1)
    sizes = ndimage.sum_labels(mask, labels, idx)
    flux = ndimage.sum_labels(d, labels, idx)
    keep = idx[(sizes >= min_pixels) & (flux > 0)]
    # Brightest first; ignore huge blobs (satellite trails, hot regions) by capping size.
    keep = [k for k in keep if sizes[k - 1] < 400]
    keep.sort(key=lambda k: -flux[k - 1])
    stars = []
    objs = ndimage.find_objects(labels)
    for k in keep[:max_stars]:
        sl = objs[k - 1]
        y0, x0 = sl[0].start, sl[1].start
        # grow the box a little so the wings count
        ys = slice(max(y0 - 2, 0), min(sl[0].stop + 2, a.shape[0]))
        xs = slice(max(x0 - 2, 0), min(sl[1].stop + 2, a.shape[1]))
        sub = np.clip(d[ys, xs], 0, None)
        tot = sub.sum()
        if tot <= 0:
            continue
        yy, xx = np.mgrid[ys, xs]
        cx, cy = (xx * sub).sum() / tot, (yy * sub).sum() / tot
        var = (((xx - cx) ** 2 + (yy - cy) ** 2) * sub).sum() / tot / 2.0
        stars.append(Star(float(cx), float(cy), float(tot), float(2.3548 * math.sqrt(max(var, 1e-6)))))
    return Frame(stars, float(np.median(bg)), noise)


def measure_shift(a: Frame, b: Frame, max_shift: float = 150.0, tol: float = 2.0, use: int = 40) -> Shift:
    """Translation from frame a to frame b (b = a + shift), by voting on star-pair offsets."""
    pa = np.array([(s.x, s.y) for s in a.stars[:use]])
    pb = np.array([(s.x, s.y) for s in b.stars[:use]])
    if len(pa) < 3 or len(pb) < 3:
        return Shift(note="too few stars (cloud, focus or exposure?)")
    diffs = (pb[None, :, :] - pa[:, None, :]).reshape(-1, 2)
    diffs = diffs[np.hypot(diffs[:, 0], diffs[:, 1]) <= max_shift]
    if len(diffs) == 0:
        return Shift(note="no consistent shift within range")
    # Coarse vote on a 2-pixel grid, then take the densest cell.
    cells = np.round(diffs / tol).astype(int)
    uniq, counts = np.unique(cells, axis=0, return_counts=True)
    best = uniq[np.argmax(counts)] * tol
    near = diffs[np.hypot(*(diffs - best).T) <= 1.5 * tol]
    guess = near.mean(axis=0)
    # Pair each star with its nearest neighbour after the guessed shift, then least squares.
    from scipy.spatial import cKDTree
    tree = cKDTree(pb)
    dist, j = tree.query(pa + guess, distance_upper_bound=tol)
    good = np.isfinite(dist)
    if good.sum() < 3:
        return Shift(note="stars don't match between frames")
    d = pb[j[good]] - pa[good]
    shift = d.mean(axis=0)
    rms = float(np.sqrt(((d - shift) ** 2).sum(axis=1).mean()))
    return Shift(float(shift[0]), float(shift[1]), int(good.sum()), rms, True)


def image_shift(img_a, img_b, downsample: int = 2):
    """Shift between two photos of the same scene (b = a moved by (dx, dy) pixels), by phase correlation.

    For daytime or indoor frames, where there are no stars to match. Works on the whole image texture;
    returns (dx, dy, quality) in full-resolution pixels. quality is the correlation peak height relative
    to the mean: above ~10 is a confident match.
    """
    a = to_gray(img_a)[::downsample, ::downsample]
    b = to_gray(img_b)[::downsample, ::downsample]
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    a, b = a[:h, :w] - a[:h, :w].mean(), b[:h, :w] - b[:h, :w].mean()
    win = np.outer(np.hanning(h), np.hanning(w))
    fa, fb = np.fft.rfft2(a * win), np.fft.rfft2(b * win)
    cross = fb * np.conj(fa)
    cross /= np.abs(cross) + 1e-9
    r = np.fft.irfft2(cross, s=(h, w))
    py, px = np.unravel_index(np.argmax(r), r.shape)
    quality = float(r[py, px] / (np.abs(r).mean() + 1e-12))

    def refine(c_m, c_0, c_p):
        den = c_m - 2 * c_0 + c_p
        return 0.0 if den == 0 else 0.5 * (c_m - c_p) / den

    dy = py + refine(r[(py - 1) % h, px], r[py, px], r[(py + 1) % h, px])
    dx = px + refine(r[py, (px - 1) % w], r[py, px], r[py, (px + 1) % w])
    if dy > h / 2:
        dy -= h
    if dx > w / 2:
        dx -= w
    return float(dx * downsample), float(dy * downsample), quality


@dataclass
class Calibrator:
    """Collects measured moves and fits the calibration.

    RA moves: record_ra(plus, pulse_ms, shift). DEC moves: record_dec(steps, shift).
    The camera angle (direction of RA+ in the image) is fitted from the RA moves; DEC is taken
    perpendicular to it, with its sign coming from the measurements.
    """
    arcsec_per_px: float
    ra: list = field(default_factory=list)    # (plus, ms, dx, dy)
    dec: list = field(default_factory=list)   # (steps, dx, dy)

    def record_ra(self, plus: bool, pulse_ms: int, s: Shift):
        if s.ok and pulse_ms > 0:
            self.ra.append((plus, pulse_ms, s.dx, s.dy))

    def record_dec(self, steps: int, s: Shift):
        if s.ok and steps:
            self.dec.append((steps, s.dx, s.dy))

    def ra_angle_deg(self) -> float | None:
        """Direction RA+ moves the stars in the image, degrees from +x towards +y."""
        if not self.ra:
            return None
        vx = sum((dx if p else -dx) for p, ms, dx, dy in self.ra)
        vy = sum((dy if p else -dy) for p, ms, dx, dy in self.ra)
        return math.degrees(math.atan2(vy, vx))

    def ra_rates(self):
        """(RA+ rate, RA- rate) in arcsec per second of pulse; None where there's no data."""
        ang = self.ra_angle_deg()
        if ang is None:
            return None, None
        ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        out = []
        for want in (True, False):
            px = sum(abs(dx * ux + dy * uy) for p, ms, dx, dy in self.ra if p == want)
            secs = sum(ms / 1000 for p, ms, dx, dy in self.ra if p == want)
            out.append(px * self.arcsec_per_px / secs if secs else None)
        return tuple(out)

    def dec_arcsec_per_step(self):
        """Signed arcsec per motor half-step, measured along the axis perpendicular to RA.
        Positive means + steps move the stars towards +90 degrees from RA+ in the image."""
        ang = self.ra_angle_deg()
        if ang is None or not self.dec:
            return None
        nx, ny = -math.sin(math.radians(ang)), math.cos(math.radians(ang))
        num = sum(st * (dx * nx + dy * ny) for st, dx, dy in self.dec)
        den = sum(st * st for st, dx, dy in self.dec)
        return num / den * self.arcsec_per_px if den else None
