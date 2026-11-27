#!/usr/bin/env python3
"""Plate-solve benchmark on synthetic frames (no camera needed).

Builds realistic star fields for the 60D's S2 JPEG (1920 x 1280) from the solver's own star
catalogue, at random places in the sky, then times:
  1. star detection on the image (tetra3.get_centroids_from_image)
  2. the solve itself (tetra3.solve_from_centroids)
and checks the answer against the true pointing.

Usage:  python3 solve_bench.py [FOCAL_MM] [TRIALS] [DATABASE.npz]   (default 50 mm, 10 trials, built-in database)
"""
import math
import os
import sys
import time

import numpy as np
from PIL import Image

# cedar-solve 0.5.1 was written for numpy 1.x; Raspberry Pi OS ships numpy 2. Restore the old names it uses.
for _old, _new in (("math", math), ("product", np.prod), ("cumproduct", np.cumprod),
                   ("alltrue", np.all), ("sometrue", np.any), ("float_", np.float64)):
    if not hasattr(np, _old):
        setattr(np, _old, _new)

import tetra3  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rig.measure import find_stars  # noqa: E402  (the rig's own star finder; DETECT=rig to use it)

W, H = 1920, 1280                     # 60D small JPEG (S2)
PIXEL_MM = 0.0043 * 5184 / 1920       # 4.3 um sensor pixels, binned down to the S2 size
MAG_LIMIT = float(os.environ.get("MAG", 6.5))  # faintest star rendered: ~6.5 for 1-2 s at 50 mm; longer lenses reach fainter
SEEING_PX = 1.2                       # star blur (sigma) in S2 pixels
NOISE = 6.0                           # background noise, 8-bit counts


def render(t3, ra0, dec0, roll, focal_mm, rng):
    """Return (8-bit image, true star count) for a camera pointing at ra0/dec0 (radians)."""
    f_px = focal_mm / PIXEL_MM
    b = np.array([math.cos(dec0) * math.cos(ra0), math.cos(dec0) * math.sin(ra0), math.sin(dec0)])
    east = np.array([-math.sin(ra0), math.cos(ra0), 0.0])
    north = np.cross(b, east)
    c, s = math.cos(roll), math.sin(roll)
    ax, ay = c * east + s * north, -s * east + c * north

    stars = t3.star_table  # columns: ra, dec, x, y, z, mag
    v = stars[:, 2:5]
    mag = stars[:, 5]
    vb = v @ b
    keep = (vb > math.cos(math.radians(40))) & (mag < MAG_LIMIT)
    v, mag, vb = v[keep], mag[keep], vb[keep]
    x = W / 2 + f_px * (v @ ax) / vb
    y = H / 2 - f_px * (v @ ay) / vb
    inside = (x > 3) & (x < W - 3) & (y > 3) & (y < H - 3)
    x, y, mag = x[inside], y[inside], mag[inside]

    img = rng.normal(20.0, NOISE, (H, W))
    yy, xx = np.mgrid[-6:7, -6:7]
    for xi, yi, m in zip(x, y, mag):
        # Same f-number: aperture area, and so star brightness, grows with focal length squared.
        flux = 4000.0 * (focal_mm / 50.0) ** 2 * 10 ** (-0.4 * (m - 2.0))
        cx, cy = int(round(xi)), int(round(yi))
        psf = np.exp(-(((xx + cx - xi) ** 2 + (yy + cy - yi) ** 2) / (2 * SEEING_PX ** 2)))
        psf *= flux / psf.sum()
        y0, y1 = max(cy - 6, 0), min(cy + 7, H)
        x0, x1 = max(cx - 6, 0), min(cx + 7, W)
        img[y0:y1, x0:x1] += psf[y0 - (cy - 6):y1 - (cy - 6), x0 - (cx - 6):x1 - (cx - 6)]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)), len(x)


def angle_deg(ra1, dec1, ra2, dec2):
    a = (math.sin(dec1) * math.sin(dec2) + math.cos(dec1) * math.cos(dec2) * math.cos(ra1 - ra2))
    return math.degrees(math.acos(max(-1.0, min(1.0, a))))


def main():
    focal = float(sys.argv[1]) if len(sys.argv) > 1 else 50.0
    trials = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    fov = math.degrees(2 * math.atan(W * PIXEL_MM / 2 / focal))
    print(f"{focal:.0f} mm: S2 frame {W}x{H}, field {fov:.1f} deg wide, {3600 * fov / W:.0f} arcsec/px")

    t3 = tetra3.Tetra3(sys.argv[3]) if len(sys.argv) > 3 else tetra3.Tetra3()
    rng = np.random.default_rng(1)
    ok = 0
    t_det, t_sol = [], []
    for i in range(trials):
        ra0 = rng.uniform(0, 2 * math.pi)
        dec0 = math.asin(rng.uniform(-0.3, 1.0))   # mostly northern sky
        roll = rng.uniform(0, 2 * math.pi)
        img, n_true = render(t3, ra0, dec0, roll, focal, rng)

        t = time.time()
        if os.environ.get("DETECT") == "rig":
            fr = find_stars(np.asarray(img), max_stars=40)
            cents = np.array([(s.y, s.x) for s in fr.stars])
        else:
            cents = tetra3.get_centroids_from_image(img, max_returned=40)
        t_det.append(time.time() - t)
        t = time.time()
        sol = t3.solve_from_centroids(cents, (H, W), fov_estimate=fov, fov_max_error=fov * 0.1)
        t_sol.append(time.time() - t)

        if sol.get("RA") is not None:
            err = angle_deg(math.radians(sol["RA"]), math.radians(sol["Dec"]), ra0, dec0) * 3600
            ok += err < 120
            res = f"solved, error {err:.0f}\", {sol.get('Matches')} matches"
        else:
            res = "no solution"
        print(f"  trial {i + 1:2d}: Dec {math.degrees(dec0):+5.1f}, {n_true:3d} stars, "
              f"{len(cents):2d} detected, detect {t_det[-1]:.2f} s, solve {t_sol[-1]:.2f} s: {res}")

    print(f"solved {ok}/{trials}; median detect {np.median(t_det):.2f} s, "
          f"median solve {np.median(t_sol):.2f} s, worst total {max(a + b for a, b in zip(t_det, t_sol)):.2f} s")


if __name__ == "__main__":
    main()
