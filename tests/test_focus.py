"""Tests for focusing: the star-size measurement and auto focus on the simulated lens.

Run:  cd pi && python3 -m unittest -v tests.test_focus
"""
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from rig import app as rigapp
from rig import focus
from rig.focus import FocusSession, SimLens, jpeg_centre_grey, star_list, star_size
from rig.sequencer import Settings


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


def add_blobs(img, points, fwhm=2.6, amp=120.0):
    """Small sharp blobs (hot pixels or noise specks after the camera's JPEG) at given (y, x)."""
    out = img.astype(float)
    yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    s = fwhm / 2.3548
    for y, x in points:
        box = (slice(int(y) - 8, int(y) + 9), slice(int(x) - 8, int(x) + 9))
        out[box] += amp * np.exp(-((yy[box] - y) ** 2 + (xx[box] - x) ** 2) / (2 * s * s))
    return np.clip(out, 0, 255).astype(np.uint8)


def random_points(n, size=(600, 900), seed=7):
    rng = np.random.default_rng(seed)
    return [(rng.uniform(25, size[0] - 25), rng.uniform(25, size[1] - 25)) for _ in range(n)]


class FalseStarTests(unittest.TestCase):
    """29 Nov 2026: hot pixels and JPEG noise specks passed for stars of focused size."""

    def test_hot_pixel_map_removes_them(self):
        hot = random_points(40, seed=3)
        img = add_blobs(np.full((600, 900), 30, np.uint8), hot)
        stars, _ = star_list(img, max_stars=200)
        self.assertGreater(len(stars), 30)                         # without the map they pass for stars
        stars, _ = star_list(img, max_stars=200, exclude=np.array(hot))
        self.assertEqual(stars, [])

    def test_stars_must_repeat_during_a_sweep(self):
        base = star_field(3.0, n=40, seed=5)
        a = add_blobs(base, random_points(60, seed=11))            # same stars, different noise specks
        b = add_blobs(base, random_points(60, seed=12))
        _, seen_a = star_list(a, max_stars=200)
        all_b, _ = star_list(b, max_stars=200)
        kept, _ = star_list(b, max_stars=200, require=seen_a)
        self.assertGreater(len(all_b), 60)
        self.assertLessEqual(len(kept), 42)
        self.assertGreater(len(kept), 30)
        empty, seen = star_list(b, max_stars=200, require=np.zeros((0, 2)))   # first frame of a sweep
        self.assertEqual(empty, [])
        self.assertGreater(len(seen), 60)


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

    def test_auto_sets_the_reference_and_maps_hot_pixels(self):
        f = self.rig.focus
        self.assertIsNone(f.command("auto"))
        self.assertTrue(wait_for(lambda: not f.active, 60))
        self.assertIsNotNone(f.reference)
        self.assertAlmostEqual(f.reference["arcsec"], f.best["arcsec"], delta=0.2 * f.best["arcsec"])
        self.assertIsNotNone(f.hot_map)

    def test_auto_refuses_a_flat_curve(self):
        f = self.rig.focus
        f.sim_lens.fwhm_px = lambda rng: 2.6 * (1 + rng.normal(0, 0.02))   # hot pixels: the same at every focus
        self.assertIsNone(f.command("auto"))
        self.assertTrue(wait_for(lambda: not f.active, 60))
        self.assertIn("hardly changed", f.message)
        self.assertIsNone(f.focus_pair)
        self.assertIsNone(f.reference)

    def _first_frame_run(self, frames=4, **settings):
        rig = self.rig
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": frames, "gap_s": 0, "dither_every": 0,
                                            "refocus_pct": 0, **settings}))
        self.assertIsNone(rig.command("start"))
        self.assertTrue(wait_for(lambda: not rig.seq.busy, 30))

    def test_first_frame_out_of_focus_stops_the_run(self):
        rig = self.rig
        self.assertIsNone(rig.focus.command("auto"))
        self.assertTrue(wait_for(lambda: not rig.focus.active, 60))
        rig.focus.sim_lens.pos += 60                       # the filter went on and knocked the focus
        self._first_frame_run()
        self.assertEqual(rig.seq.state, "Stopped")
        self.assertIn("first frame's stars", rig.seq.error)
        self.assertLessEqual(rig.seq.frames_done, 2)

    def test_first_frame_without_a_star_pattern_stops_the_run(self):
        self.rig.focus.sim_lens.stars = 5                  # blurred away: no plate solve
        self._first_frame_run()
        self.assertIn("no star pattern", self.rig.seq.error)
        self.assertLessEqual(self.rig.seq.frames_done, 2)

    def test_first_frame_check_passes_in_focus_and_can_be_turned_off(self):
        rig = self.rig
        self.assertIsNone(rig.focus.command("auto"))
        self.assertTrue(wait_for(lambda: not rig.focus.active, 60))
        self._first_frame_run()
        self.assertEqual((rig.seq.state, rig.seq.frames_done, rig.seq.error), ("Done", 4, ""))
        self.assertTrue(any("First frame check" in l for l in rig.log.lines))
        rig.focus.sim_lens.pos += 60
        self._first_frame_run(first_frame_check=False)
        self.assertEqual((rig.seq.state, rig.seq.frames_done), ("Done", 4))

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
        self.rig.focus._rng = np.random.default_rng(24)         # the same measurement noise every time: with
        # fresh noise about 1 run in 16 landed 4 steps off (test_refocus_lands_close_whatever_the_noise covers it)
        self._run_with_drift(14)
        self.assertTrue(any(l.split(" ", 1)[1].startswith("Refocus: moved") for l in self.rig.log.lines),
                        list(self.rig.log.lines)[-8:])
        self.assertLessEqual(abs(self.rig.focus.sim_lens.pos - (SimLens.BEST + 14)), 3)
        self.assertEqual(self.rig.frame_focus["refocused"], 1)
        self.assertEqual(self.rig.camera.cfg["imageformat"], "RAW + Large Fine JPEG")   # imaging settings back
        self.assertEqual(self.rig.camera.cfg["iso"], self.rig.settings.image_iso)

    def test_refocus_lands_close_whatever_the_noise(self):
        f = self.rig.focus
        off = []
        with mock.patch.object(focus.time, "sleep"):
            for seed in range(200):
                f._rng = np.random.default_rng(seed)
                f._auto()
                f.sim_lens.best = SimLens.BEST + 14
                changed, msg = f.quick_refocus()
                self.assertTrue(changed, (seed, msg))
                off.append(abs(f.sim_lens.pos - f.sim_lens.best))
                f.sim_lens.best = SimLens.BEST
        self.assertLessEqual(np.mean(off), 1.6)
        self.assertGreaterEqual(np.mean(np.array(off) <= 3), 0.94)
        self.assertLessEqual(max(off), 5)                       # 5 steps off grows the stars by about 3 %

    def test_no_refocus_when_stars_vanish(self):
        self._run_with_drift(14, stars=20)                      # cloud: stars bigger AND most of them gone
        self.assertTrue(any("cloud?" in l for l in self.rig.log.lines))
        self.assertEqual(self.rig.frame_focus["refocused"], 0)

    def test_frames_with_few_stars_are_not_used(self):
        rig = self.rig
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": 6, "gap_s": 0, "dither_every": 0, "refocus_pct": 0,
                                            "first_frame_check": False}))   # the check would stop this run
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
        self.assertIn("full autofocus", msg)
        self.assertLessEqual(abs(f.sim_lens.pos - SimLens.BEST), 2)


class NarrowbandFocus(unittest.TestCase):
    """A hydrogen-alpha filter puts the star light in red; grey (mostly green) dilutes it."""

    class Cam:
        def __init__(self, data):
            self.data, self.calls = data, []

        def get(self, name):
            return "RAW"

        def ensure(self, name, value):
            pass

        def live_view(self, on):
            self.calls.append(("live_view", on))

        def expose(self, seconds, cancel=None, keep_live_view=False):
            self.calls.append(("expose", seconds, keep_live_view))
            return type("Exp", (), {"ok": True, "jpeg": ("/", "IMG_1.JPG"), "raw": None})()

        def download(self, folder, name):
            return self.data

    @staticmethod
    def frame(stars, seed=1):
        """A JPEG of a dark sky with red stars all over it."""
        rng = np.random.default_rng(seed)
        a = np.zeros((1200, 1800, 3), np.float32) + rng.normal(12, 1.5, (1200, 1800, 3))
        yy, xx = np.mgrid[-8:9, -8:9]
        blob = 180 * np.exp(-(yy ** 2 + xx ** 2) / (2 * 1.6 ** 2))
        done = []
        while len(done) < stars:
            y, x = rng.integers(80, 1120), rng.integers(110, 1690)
            if all(abs(y - b) + abs(x - c) > 60 for b, c in done):
                done.append((y, x))
                a[y - 8:y + 9, x - 8:x + 9, 0] += blob
        buf = io.BytesIO()
        Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(buf, "JPEG", quality=95)
        return buf.getvalue()

    def session(self, stars, **settings):
        s = Settings(**settings)
        return FocusSession(self.Cam(self.frame(stars)), s, log=lambda *a: None, sim=False)

    def test_red_keeps_the_red_signal(self):
        data = self.frame(30)
        grey, red = jpeg_centre_grey(data), jpeg_centre_grey(data, red=True)
        self.assertEqual(grey.shape, red.shape)
        self.assertGreater(int(red.max()), 2 * int(grey.max()))

    def test_few_red_stars_are_enough_with_the_switch_on(self):
        f = self.session(18, narrowband_red=True, pa_exposure_s=10)
        self.assertIsNotNone(f._measure())
        self.assertTrue(f.last["usable"])
        self.assertGreaterEqual(f.last["stars"], 12)
        off = self.session(18, narrowband_red=False, pa_exposure_s=10)
        self.assertIsNone(off._measure())

    def test_long_frames_are_taken_mirror_down(self):
        f = self.session(18, pa_exposure_s=10)
        f._take_frame()
        self.assertEqual(f.camera.calls, [("expose", 10, False)])
        f = self.session(18, pa_exposure_s=2)
        f._take_frame()
        self.assertEqual(f.camera.calls, [("live_view", True), ("expose", 2, True)])


if __name__ == "__main__":
    unittest.main()
