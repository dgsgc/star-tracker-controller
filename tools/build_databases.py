#!/usr/bin/env python3
"""Build extra plate-solving databases for the wider lenses (run on the Mac; copy the .npz to the Pi).

cedar-solve's built-in database covers 10-30 degree fields: the 50 mm (25 deg) and 70-85 mm.
The 24 mm (about 50 deg wide on the S2 preview) and 35 mm (35 deg) need a wide database.
Needs the Hipparcos catalogue hip_main.dat in the tetra3 package folder.

Usage:  python build_databases.py OUT_DIR
"""
import math
import sys
import time
from pathlib import Path

import numpy as np

for _old, _new in (("math", math), ("product", np.prod), ("cumproduct", np.cumprod),
                   ("alltrue", np.all), ("sometrue", np.any), ("float_", np.float64)):
    if not hasattr(np, _old):
        setattr(np, _old, _new)

import tetra3  # noqa: E402

DATABASES = {
    # name: (min_fov, max_fov, star_max_magnitude) in degrees across the image width
    "wide_28_55": (28.0, 55.0, 6.5),
}

if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    out.mkdir(parents=True, exist_ok=True)
    for name, (lo, hi, mag) in DATABASES.items():
        t = time.time()
        t3 = tetra3.Tetra3(load_database=None)
        t3.generate_database(max_fov=hi, min_fov=lo, star_max_magnitude=mag,
                             star_catalog="hip_main", save_as=str(out / name))
        print(f"{name}: {lo}-{hi} deg, stars to mag {mag}, built in {time.time() - t:.0f} s")
