"""Plate solving with cedar-solve (tetra3), choosing the database by focal length.

  built-in database:          10-30 deg fields  (about 50-85 mm on an APS-C camera)
  data/wide_28_55.npz:        28-55 deg fields  (about 24-35 mm on APS-C)
The field of view comes from the lens and the sensor's width (Settings: focal length, pixel size, sensor width);
the JPEG is assumed to show the whole sensor width, whatever its size.
Longer lenses (135 mm+) would need a Tycho-based database; solve() returns None for them.
"""
from __future__ import annotations

import io
import threading
import math
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# cedar-solve 0.5.1 was written for numpy 1.x; restore the old names it uses.
for _old, _new in (("math", math), ("product", np.prod), ("cumproduct", np.cumprod),
                   ("alltrue", np.all), ("sometrue", np.any), ("float_", np.float64)):
    if not hasattr(np, _old):
        setattr(np, _old, _new)

WIDE_DB = Path(__file__).resolve().parent.parent / "data" / "wide_28_55.npz"
DEFAULT_SENSOR_MM = 22.3        # APS-C


@dataclass
class Solution:
    ra_deg: float
    dec_deg: float
    roll_deg: float
    fov_deg: float
    matches: int
    seconds: float


def fov_deg(focal_mm: float, sensor_mm: float = DEFAULT_SENSOR_MM) -> float:
    return math.degrees(2 * math.atan(sensor_mm / 2 / focal_mm))


def not_sky(img, block: int = 32):
    """Which blocks of the picture aren't plain sky (True): a roof, a wall, a lit window, an aerial. Their edges
    look like bright stars to the solver and crowd out the real ones (26 Dec 2026: a roof corner took 32 of the
    40 brightest spots). A block stands out by its brightness or its texture; single blocks (a bright star) are
    left alone, and the edge of what's found is widened by two blocks."""
    from scipy import ndimage
    w, h = img.size
    rows, cols = h // block, w // block
    a = np.asarray(img).astype(np.float32)[:rows * block, :cols * block]
    b = a.reshape(rows, block, cols, block).swapaxes(1, 2).reshape(rows, cols, -1)
    lo, mid, hi = np.percentile(b, (16, 50, 84), axis=2)

    def odd(v):
        m = np.median(v)
        return np.abs(v - m) > max(6 * 1.4826 * float(np.median(np.abs(v - m))), 0.12 * float(m), 1.0)

    bad = odd(mid) | odd(hi - lo)
    labels, n = ndimage.label(bad, np.ones((3, 3)))
    if not n:
        return bad
    sizes = ndimage.sum(bad, labels, range(1, n + 1))
    keep = np.isin(labels, [i + 1 for i, s in enumerate(sizes) if s >= 3])
    return ndimage.binary_dilation(keep, np.ones((3, 3)), iterations=2) if keep.any() else keep


def on_sky(cents, img, block: int = 32):
    """The spots (row, column) that are on plain sky, brightest first as given."""
    mask = not_sky(img, block)
    if not len(cents) or not mask.any():
        return cents
    r = np.minimum(cents[:, 0].astype(int) // block, mask.shape[0] - 1)
    c = np.minimum(cents[:, 1].astype(int) // block, mask.shape[1] - 1)
    return cents[~mask[r, c]]


class Solver:
    def __init__(self):
        self._dbs = {}
        self._lock = threading.Lock()

    def preload(self, focal_mm: float, sensor_mm: float = DEFAULT_SENSOR_MM):
        """Load the solver and the database for this lens now (at power-on), so the first solve of the
        night isn't slowed by it. Runs in the background; a solve that comes first just waits for it."""
        t0 = time.monotonic()
        db = self._db(fov_deg(focal_mm, sensor_mm))
        return None if db is None else time.monotonic() - t0

    def _db(self, fov: float):
        with self._lock:
            return self._db_locked(fov)

    def _db_locked(self, fov: float):
        import tetra3
        if fov > 29.0:
            key = "wide"
            if key not in self._dbs:
                self._dbs[key] = tetra3.Tetra3(str(WIDE_DB))
        elif fov >= 9.0:
            key = "default"
            if key not in self._dbs:
                self._dbs[key] = tetra3.Tetra3()
        else:
            return None
        return self._dbs[key]

    def solve(self, jpeg: bytes, focal_mm: float, sensor_mm: float = DEFAULT_SENSOR_MM) -> Solution | None:
        from PIL import Image
        import tetra3
        t0 = time.monotonic()
        img = Image.open(io.BytesIO(jpeg)).convert("L")
        fov = fov_deg(focal_mm, sensor_mm)
        t3 = self._db(fov)
        if t3 is None:
            return None
        every = np.asarray(tetra3.get_centroids_from_image(img, max_returned=300))
        sky = on_sky(every, img)
        sol = {}
        for cents in ([sky] if len(sky) == len(every) else [sky, every]):   # without any building, then with everything
            if len(cents) >= 4:
                sol = t3.solve_from_centroids(cents[:40], (img.size[1], img.size[0]), fov_estimate=fov,
                                              fov_max_error=fov * 0.1)
                if sol.get("RA") is not None:
                    break
        if sol.get("RA") is None:
            return None
        return Solution(sol["RA"], sol["Dec"], sol["Roll"], sol["FOV"], sol.get("Matches", 0),
                        time.monotonic() - t0)
