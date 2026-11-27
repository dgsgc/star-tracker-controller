"""Tests for focusing: the star-size measurement and auto focus on the simulated lens.

Run:  cd pi && python3 -m unittest -v tests.test_focus
"""
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from rig import app as rigapp
from rig import focus
from rig.focus import FocusSession, SimLens, star_size


def wait_for(cond, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def star_field(fwhm_px, n=60, size=(600, 900), seed=1):
    rng = np.random.default_rng(seed)
    img = np.full(size, 30.0) + rng.normal(0, 2.0, size)
    yy, xx = np.mgrid[0:size[0], 0:size[1]]
    s = fwhm_px / 2.3548
    for _ in range(n):
        y, x = rng.uniform(20, size[0] - 20), rng.uniform(20, size[1] - 20)
        a = rng.uniform(40, 180)
        box = (slice(int(y) - 15, int(y) + 16), slice(int(x) - 15, int(x) + 16))
        img[box] += a * np.exp(-((yy[box] - y) ** 2 + (xx[box] - x) ** 2) / (2 * s * s))
    return np.clip(img, 0, 255).astype(np.uint8)


class StarSizeTests(unittest.TestCase):
    def test_measures_known_sizes(self):
        for fwhm in (2.5, 4.0, 7.0):
            px, n, _ = star_size(star_field(fwhm))
            self.assertGreater(n, 30)
            self.assertAlmostEqual(px, fwhm, delta=0.15 * fwhm)

    def test_sharper_reads_smaller(self):
        self.assertLess(star_size(star_field(3.0))[0], star_size(star_field(4.0))[0])

    def test_no_stars(self):
        self.assertIsNone(star_size(np.full((300, 300), 30, np.uint8)))


class FitTests(unittest.TestCase):
    def test_parabola_vertex(self):
        fine = {j: 3 + 0.05 * (j - 7.4) ** 2 for j in range(15)}
        self.assertEqual(FocusSession._fit(fine, 7), 7)
        fine = {j: 3 + 0.05 * (j - 8.6) ** 2 for j in range(15)}
        self.assertEqual(FocusSession._fit(fine, 8), 9)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)

    def tearDown(self):
        self.rig.focus.command("stop")
        wait_for(lambda: not self.rig.focus.active, 10)
        self.rig.seq.request_stop()
        wait_for(lambda: not self.rig.seq.busy, 5)
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def test_auto_finds_best_focus(self):
        f = self.rig.focus
        f._measure_delay = 0
        self.assertIsNone(f.command("auto"))
        self.assertTrue(wait_for(lambda: not f.active, 60))
        self.assertLessEqual(abs(f.sim_lens.pos - SimLens.BEST), 2, f.message)
        self.assertEqual(f.position, f.sim_lens.pos)
        self.assertIn("Focused", f.message)

    def test_moves_track_position_after_home(self):
        f = self.rig.focus
        self.assertIsNone(f.command("home"))
        self.assertTrue(wait_for(lambda: not f.active))
        self.assertEqual(f.position, 0)
        self.assertIsNone(f.command("move", "Near", 2))
        self.assertTrue(wait_for(lambda: not f.active))
        self.assertEqual(f.position, 10)
        self.assertIsNotNone(f.last["arcsec"])
        self.assertIn("Move needs", f.command("move", "Up", 2))

    def test_refused_while_camera_busy(self):
        self.assertIsNone(self.rig.set_settings({"sub_s": 2, "num_subs": 1, "dither_every": 0}))
        self.assertIsNone(self.rig.command("start"))
        self.assertTrue(wait_for(lambda: self.rig.seq.busy, 2))
        self.assertIn("in use", self.rig.focus.command("auto"))

    def test_run_refused_while_focusing(self):
        f = self.rig.focus
        self.assertIsNone(f.command("auto"))
        self.assertIn("Focusing", self.rig.command("start"))
        self.assertIn("focusing", self.rig.polar.command("start"))
        f.command("stop")
        self.assertTrue(wait_for(lambda: not f.active, 10))


    def test_run_watches_star_size_and_warns_on_drift(self):
        rig = self.rig
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": 8, "gap_s": 0, "dither_every": 0, "refocus_pct": 0}))
        rig.focus.sim_lens.pos = SimLens.BEST
        self.assertIsNone(rig.command("start"))
        self.assertEqual(rig.camera.cfg["imageformat"], "RAW + Large Fine JPEG")   # large JPEG for runs
        self.assertTrue(wait_for(lambda: len(rig.frame_focus["history"]) >= 4, 30))
        self.assertIsNotNone(rig.frame_focus["baseline"])
        rig.focus.sim_lens.best = SimLens.BEST + 40          # focus drifts mid-run
        self.assertTrue(wait_for(lambda: not rig.seq.busy, 30))
        self.assertTrue(wait_for(lambda: (rig.frame_focus["change_pct"] or 0) > 15, 5))
        self.assertTrue(any("focus may have drifted" in line for line in rig.log.lines))
        rig.polar.before_frame()                              # alignment frames go back to the small JPEG
        self.assertEqual(rig.camera.cfg["imageformat"], "RAW + Smaller JPEG")
        self.assertIsNone(rig.command("start"))               # a new run starts a new comparison
        self.assertIsNone(rig.frame_focus["baseline"])


    def _run_with_drift(self, drift, stars=60, frames=14, autofocus=True):
        rig = self.rig
        if autofocus:
            self.assertIsNone(rig.focus.command("auto"))
            self.assertTrue(wait_for(lambda: not rig.focus.active, 60))
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": frames, "gap_s": 0, "dither_every": 0}))
        self.assertIsNone(rig.command("start"))
        self.assertTrue(wait_for(lambda: len(rig.frame_focus["history"]) >= 4, 30))
        rig.focus.sim_lens.best = SimLens.BEST + drift         # the night cools: best focus moves
        rig.focus.sim_lens.stars = stars
        self.assertTrue(wait_for(lambda: not rig.seq.busy, 120))

    def test_refocuses_by_itself_when_stars_grow(self):
        self._run_with_drift(14)
        self.assertTrue(any(l.split(" ", 1)[1].startswith("Refocus: moved") for l in self.rig.log.lines),
                        list(self.rig.log.lines)[-8:])
        self.assertLessEqual(abs(self.rig.focus.sim_lens.pos - (SimLens.BEST + 14)), 3)
        self.assertEqual(self.rig.frame_focus["refocused"], 1)
        self.assertEqual(self.rig.camera.cfg["imageformat"], "RAW + Large Fine JPEG")   # imaging settings back
        self.assertEqual(self.rig.camera.cfg["iso"], self.rig.settings.image_iso)

    def test_no_refocus_when_stars_vanish(self):
        self._run_with_drift(14, stars=20)                      # cloud: stars bigger AND most of them gone
        self.assertTrue(any("cloud?" in l for l in self.rig.log.lines))
        self.assertEqual(self.rig.frame_focus["refocused"], 0)

    def test_frames_with_few_stars_are_not_used(self):
        rig = self.rig
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": 6, "gap_s": 0, "dither_every": 0, "refocus_pct": 0}))
        rig.focus.sim_lens.pos = SimLens.BEST
        rig.focus.sim_lens.stars = rigapp.Rig.MIN_FRAME_STARS - 1     # thick cloud: a handful of stars
        self.assertIsNone(rig.command("start"))
        self.assertTrue(wait_for(lambda: not rig.seq.busy, 30))
        self.assertTrue(wait_for(lambda: rig.frame_focus["skipped"] >= 4, 5))
        self.assertEqual(rig.frame_focus["history"], [])
        self.assertIsNone(rig.frame_focus["baseline"])
        self.assertFalse(rig.frame_focus["last"]["usable"])

    def test_full_home_when_position_unknown(self):
        f = self.rig.focus
        f.sim_lens.pos = 1200                                      # turned well in by hand
        self.assertIsNone(f.command("home"))
        self.assertTrue(wait_for(lambda: not f.active))
        self.assertEqual(f.sim_lens.pos, 0)

    def test_true_false_settings_are_saved(self):
        self.assertIsNone(self.rig.set_settings({"image_live_view": False}))
        self.assertFalse(self.rig.settings.image_live_view)
        self.assertIsNone(self.rig.set_settings({"image_live_view": True}))
        self.assertTrue(self.rig.settings.image_live_view)
        self.assertIn("true or false", self.rig.set_settings({"image_live_view": "no"}))

    def test_auto_focus_ignores_frames_with_few_stars(self):
        f = self.rig.focus
        f.sim_lens.stars = focus.MIN_STARS - 1                   # twilight: a handful of stars (and hot pixels)
        self.assertIsNone(f.command("auto"))
        self.assertTrue(wait_for(lambda: not f.active, 60))
        self.assertIn("Too few stars", f.message)
        self.assertEqual(f.history, [])
        self.assertFalse(f.last["usable"])

    def test_refocus_off_only_warns(self):
        self.assertIsNone(self.rig.set_settings({"refocus_pct": 0}))
        self._run_with_drift(14)
        self.assertTrue(any("focus may have drifted" in l for l in self.rig.log.lines))
        self.assertEqual(self.rig.frame_focus["refocused"], 0)

    def test_quick_refocus_keeps_good_focus(self):
        f = self.rig.focus
        self.assertIsNone(f.command("auto"))
        self.assertTrue(wait_for(lambda: not f.active, 60))
        pair, pos = f.focus_pair, f.sim_lens.pos
        changed, msg = f.quick_refocus()
        self.assertFalse(changed, msg)
        self.assertEqual((f.focus_pair, f.sim_lens.pos), (pair, pos))     # back exactly where it was

    def test_quick_refocus_without_known_focus_runs_auto(self):
        f = self.rig.focus
        changed, msg = f.quick_refocus()
        self.assertIn("full auto focus", msg)
        self.assertLessEqual(abs(f.sim_lens.pos - SimLens.BEST), 2)


if __name__ == "__main__":
    unittest.main()
