"""Are there stars to dither for? Decided from the dithers themselves.

A capped or clouded-out frame can't be told from a real one by counting "stars": hot pixels and noise fill the
star finder's list of 80 with the lens cap on (real 60D darks, Nov-Dec 2026). But a dither shifts the picture on
the sensor, so real stars move, all by the same amount, while hot pixels stay exactly where they were.
Measured on real frames (centre of the JPEG): after each dither of the 12 Dec Rosette run 5-16 points had moved
together; between capped frames (about 120 pairs) never more than 2.

So the points found in the frames either side of a dither are compared. After two dithers in a row with nothing
moving, dithering pauses, with one more try every fifth time so it picks up again when cloud clears. When a pair
can't be judged (few points under a bright sky, a move too small to see), dithering carries on: a wasted dither
costs a few seconds, a missing one can cost the night's stack.
"""
from __future__ import annotations

import threading

import numpy as np

SAME_PX = 1.5           # a point this close to one in the frame before hasn't moved
MIN_SHIFT_PX = 3.0      # dithers smaller than this (in the measured picture's pixels) aren't judged
MIN_MOVED = 4           # this many points moving together = stars
MIN_POINTS = 20         # fewer points than this in either frame: not judged, unless the picture is black
BLACK_LEVEL = 2.0       # median brightness (0-255) of a frame with nothing in it
MISSES_TO_PAUSE = 2     # dithers in a row without moving stars (one could be the mount not moving)
RETRY_EVERY = 5         # while paused, let every fifth due dither through


def moved_together(before, after, reach_px: float) -> int:
    """How many points of `after` sit at one common shift (SAME_PX to reach_px long) from points of `before`,
    leaving out the points that didn't move."""
    a = np.asarray(before, float).reshape(-1, 2)
    b = np.asarray(after, float).reshape(-1, 2)
    if not len(a) or not len(b):
        return 0
    d = b[:, None] - a[None]
    r = np.hypot(d[..., 0], d[..., 1])
    a_new, b_new = r.min(axis=0) > SAME_PX, r.min(axis=1) > SAME_PX
    keep = (r > SAME_PX) & (r <= reach_px) & a_new[None, :] & b_new[:, None]
    v = d[keep]
    if not len(v):
        return 0
    n = int(np.ceil(reach_px)) + 2                       # votes on a 1 px grid, counted over 3 x 3 px
    votes = np.zeros((2 * n + 1, 2 * n + 1), int)
    np.add.at(votes, tuple((np.rint(v).astype(int) + n).T), 1)
    p = np.pad(votes, 1)
    box = sum(p[1 + i:p.shape[0] - 1 + i, 1 + j:p.shape[1] - 1 + j] for i in (-1, 0, 1) for j in (-1, 0, 1))
    return int(box.max())


class DitherCheck:
    def __init__(self, log=lambda s: None):
        self.log = log
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        """At the start of a run."""
        with self._lock:
            self._before = None         # (points, level, offset) of the last measured frame
            self.misses = 0
            self.skipped = 0
            self.paused = False

    def frame(self, points, level: float, offset, scale: float = 1.0):
        """A run frame was measured. points: (y, x) of everything the star finder found; level: the picture's
        median brightness; offset: the dither offset it was shot at, in sensor pixels; scale: sensor pixels per
        picture pixel."""
        with self._lock:
            before, self._before = self._before, (points, level, offset)
            if before is None:
                return
            step = float(np.hypot(offset[0] - before[2][0], offset[1] - before[2][1])) / scale
            if step < MIN_SHIFT_PX:
                return                                   # no dither between the two, or too small to see
            if moved_together(before[0], points, 2 * step + 10) >= MIN_MOVED:
                if self.paused:
                    self.log("Stars are back: dithering again")
                self.paused, self.misses, self.skipped = False, 0, 0
                return
            enough = min(len(before[0]), len(points)) >= MIN_POINTS
            black = max(before[1], level) <= BLACK_LEVEL
            if not enough and not black:
                return
            self.misses += 1
            if self.misses >= MISSES_TO_PAUSE and not self.paused:
                self.paused, self.skipped = True, 0
                self.log("No stars moved with the last dithers (cap on, or cloud?): pausing dithering")

    def wanted(self) -> bool:
        """Asked when a dither is due."""
        with self._lock:
            if not self.paused:
                return True
            self.skipped += 1
            if self.skipped >= RETRY_EVERY:
                self.skipped = 0
                return True
            return False
