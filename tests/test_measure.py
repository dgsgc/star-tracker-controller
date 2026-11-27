"""Tests for rig.measure on synthetic star fields (numpy + scipy needed).

Run:  cd pi && python3 -m unittest -v tests.test_measure
"""
import math
import time
import unittest

import numpy as np

from rig.measure import Calibrator, Shift, find_stars, measure_shift

W, H = 1920, 1280


def field(rng, n=120):
    """Random stars: x, y, flux (a few bright, many faint)."""
    x = rng.uniform(20, W - 20, n)
    y = rng.uniform(20, H - 20, n)
    flux = 400 * 10 ** (-0.4 * rng.uniform(0, 4, n)) * 40
    return x, y, flux


def render(x, y, flux, rng, sigma_px=1.2, noise=5.0, gradient=0.0):
    img = rng.normal(30.0, noise, (H, W)) + gradient * np.linspace(0, 1, W)[None, :]
    r = int(math.ceil(4 * sigma_px))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    for xi, yi, f in zip(x, y, flux):
        cx, cy = int(round(xi)), int(round(yi))
        if not (r <= cx < W - r and r <= cy < H - r):
            continue
        psf = np.exp(-(((xx + cx - xi) ** 2 + (yy + cy - yi) ** 2) / (2 * sigma_px ** 2)))
        img[cy - r:cy + r + 1, cx - r:cx + r + 1] += psf * f / psf.sum()
    return np.clip(img, 0, 255)


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(11)

    def test_finds_stars_and_size(self):
        x, y, f = field(self.rng)
        fr = find_stars(render(x, y, f, self.rng, sigma_px=1.2))
        self.assertGreater(len(fr.stars), 30)
        self.assertAlmostEqual(fr.median_fwhm, 2.3548 * 1.2, delta=0.6)
        blurred = find_stars(render(x, y, f, self.rng, sigma_px=2.2))
        self.assertGreater(blurred.median_fwhm, fr.median_fwhm + 1.0)   # focus drift shows up

    def test_subpixel_shift(self):
        x, y, f = field(self.rng)
        a = find_stars(render(x, y, f, self.rng))
        for dx, dy in ((3.37, -1.81), (-42.6, 17.2), (0.4, 0.0), (110.0, -60.5)):
            b = find_stars(render(x + dx, y + dy, f, self.rng))
            s = measure_shift(a, b)
            self.assertTrue(s.ok, s.note)
            self.assertAlmostEqual(s.dx, dx, delta=0.1)
            self.assertAlmostEqual(s.dy, dy, delta=0.1)
            self.assertGreater(s.matches, 15)

    def test_partial_overlap_and_gradient(self):
        x, y, f = field(self.rng)
        a = find_stars(render(x, y, f, self.rng))
        keep = self.rng.random(len(x)) > 0.3          # some stars lost (thin cloud), plus a sky gradient
        b = find_stars(render(x[keep] + 5.5, y[keep] - 2.25, f[keep], self.rng, gradient=60))
        s = measure_shift(a, b)
        self.assertTrue(s.ok, s.note)
        self.assertAlmostEqual(s.dx, 5.5, delta=0.15)
        self.assertAlmostEqual(s.dy, -2.25, delta=0.15)

    def test_cloud_reports_failure(self):
        x, y, f = field(self.rng)
        a = find_stars(render(x, y, f, self.rng))
        b = find_stars(render(x[:2], y[:2], f[:2] * 0.05, self.rng))   # nearly everything gone
        s = measure_shift(a, b)
        self.assertFalse(s.ok)
        self.assertTrue(s.note)

    def test_speed(self):
        x, y, f = field(self.rng)
        img_a = render(x, y, f, self.rng)
        img_b = render(x + 4, y, f, self.rng)      # drawing the test frames isn't timed
        t = time.time()
        measure_shift(find_stars(img_a), find_stars(img_b))
        elapsed = time.time() - t
        print(f"\n    measuring two 1920x1280 frames took {elapsed:.2f} s")
        self.assertLess(elapsed, 5.0)


class ImageShiftTests(unittest.TestCase):
    def test_scene_shift_subpixel(self):
        from scipy import ndimage
        from rig.measure import image_shift
        rng = np.random.default_rng(21)
        scene = ndimage.gaussian_filter(rng.normal(0, 1, (1280, 1920)), 3) * 40 + 120   # room-like texture
        for dx, dy in ((6.4, -2.6), (-31.0, 12.5), (0.8, 0.4)):
            moved = ndimage.shift(scene, (dy, dx), order=3, mode="nearest") + rng.normal(0, 2, scene.shape)
            mx, my, q = image_shift(scene, moved)
            self.assertAlmostEqual(mx, dx, delta=0.25)
            self.assertAlmostEqual(my, dy, delta=0.25)
            self.assertGreater(q, 10)


class CalibratorTests(unittest.TestCase):
    def test_recovers_rates_angle_and_dec(self):
        scale = 17.74
        angle = math.radians(30)                     # camera turned 30 degrees on the sky
        ra_plus, ra_minus, dec_step = 7.52, 7.10, -0.40
        cal = Calibrator(scale)
        rng = np.random.default_rng(3)
        ux, uy = math.cos(angle), math.sin(angle)
        nx, ny = -math.sin(angle), math.cos(angle)
        for _ in range(6):
            ms = int(rng.uniform(3000, 15000))
            for plus, rate in ((True, ra_plus), (False, ra_minus)):
                px = rate * ms / 1000 / scale * (1 if plus else -1)
                cal.record_ra(plus, ms, Shift(px * ux + rng.normal(0, .05), px * uy + rng.normal(0, .05), 30, .1, True))
            steps = int(rng.uniform(-300, 300))
            px = steps * dec_step / scale
            cal.record_dec(steps, Shift(px * nx + rng.normal(0, .05), px * ny + rng.normal(0, .05), 30, .1, True))
        self.assertAlmostEqual(cal.ra_angle_deg(), 30.0, delta=0.5)
        rp, rm = cal.ra_rates()
        self.assertAlmostEqual(rp, ra_plus, delta=0.1)
        self.assertAlmostEqual(rm, ra_minus, delta=0.1)
        self.assertAlmostEqual(cal.dec_arcsec_per_step(), dec_step, delta=0.02)

    def test_ignores_failed_measurements(self):
        cal = Calibrator(17.7)
        cal.record_ra(True, 5000, Shift(note="cloud"))
        self.assertIsNone(cal.ra_angle_deg())


if __name__ == "__main__":
    unittest.main()
