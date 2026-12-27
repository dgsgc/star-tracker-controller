"""Go to waits for steady stars after an RA move, and streaked frames are noticed.

Run:  python3 -m unittest -v tests.test_settle
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from rig import pointing
from rig.pointing import PointingSession

try:
    import scipy  # noqa: F401
    from rig.focus import trail_px
except ImportError:
    trail_px = None


class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


class Settle(unittest.TestCase):
    def session(self, slack_s, fail=()):
        clock, log = Clock(), []
        s = PointingSession(None, SimpleNamespace(), log.append, sim=False)
        s.target = {"name": "Capella", "ra": 359.99, "dec": 46.0}
        s.solve, s._ra_moved, count = {"roll": 0.0}, True, [0]

        def measure():
            count[0] += 1
            ra = 359.99 + min(clock.t - 1000.0, slack_s) * 15.04 / 3600      # crosses 0h
            clock.t += 5.0
            return None if count[0] in fail else (ra % 360.0, 46.0)
        s._measure = measure
        s._stop = SimpleNamespace(is_set=lambda: False, wait=lambda x: setattr(clock, "t", clock.t + x))
        with mock.patch.object(pointing, "time", clock):
            ok = s._settle()
        return s, ok, clock.t - 1000.0, log

    def test_waits_until_the_gears_have_caught_up(self):
        s, ok, took, log = self.session(100)
        self.assertTrue(ok)
        self.assertGreater(took, 112)
        self.assertLess(took, 140)
        self.assertIn("stars steady", log[-1])

    def test_quick_when_already_tracking(self):
        self.assertLess(self.session(0)[2], 25)

    def test_gives_up_when_it_never_tracks(self):
        s, ok, took, log = self.session(9999)
        self.assertFalse(ok)
        self.assertLess(took, pointing.SETTLE_MAX_S + 20)
        self.assertIn("still drifting", log[-1])

    def test_one_failed_frame_is_forgiven_three_are_not(self):
        self.assertTrue(self.session(20, fail=(2,))[1])
        self.assertFalse(self.session(20, fail=(2, 3, 4))[1])


@unittest.skipIf(trail_px is None, "needs SciPy")
class Trails(unittest.TestCase):
    def frame(self, length):
        rng = np.random.default_rng(3)
        a = rng.normal(60, 2, (1300, 1300))
        for y, x in rng.integers(80, 1200, (60, 2)):
            for d in range(length):
                a[y + d:y + d + 3, x:x + 3] = 200
        return a.clip(0, 255).astype(np.uint8)

    def test_streaks_are_measured_and_round_stars_pass(self):
        self.assertAlmostEqual(trail_px(self.frame(18)), 20, delta=2)
        self.assertIsNone(trail_px(self.frame(1)))
