"""The solver leaves out buildings (rig.solver.on_sky).

Run:  python3 -m unittest -v tests.test_solver_sky
"""
import unittest

import numpy as np

try:
    from PIL import Image
    import scipy  # noqa: F401
    from rig.solver import not_sky, on_sky
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "needs Pillow and SciPy")
class SkyOnly(unittest.TestCase):
    def picture(self, roof):
        a = np.random.default_rng(1).normal(70, 6, (1280, 1920))
        a[600:605, 900:905] = 250                                    # a bright star
        if roof:
            a[1000:, :700] = np.random.default_rng(2).normal(140, 30, (280, 700))
        return Image.fromarray(a.clip(0, 255).astype(np.uint8))

    def test_plain_sky_keeps_every_spot(self):
        c = np.array([[602.0, 902.0], [1200.0, 100.0]])
        self.assertFalse(not_sky(self.picture(False)).any())
        self.assertEqual(len(on_sky(c, self.picture(False))), 2)

    def test_a_roof_is_left_out_and_the_star_kept(self):
        c = np.array([[1200.0, 100.0], [602.0, 902.0], [1010.0, 690.0], [100.0, 1900.0]])
        self.assertEqual(on_sky(c, self.picture(True)).tolist(), [[602.0, 902.0], [100.0, 1900.0]])
