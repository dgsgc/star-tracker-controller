"""DEC drive choice: none or the stepper. Standard library only."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from rig.decdrive import NoDec, make_dec  # noqa: E402
from rig.decmotor import DecMotor  # noqa: E402
from rig.gpio import FakeBackend  # noqa: E402
from rig.sequencer import Settings  # noqa: E402


class DecDriveTests(unittest.TestCase):
    def test_make(self):
        b = FakeBackend()
        self.assertIsInstance(make_dec("none", b), NoDec)
        self.assertIsInstance(make_dec("stepper", b), DecMotor)
        self.assertIsInstance(make_dec("anything else", b), NoDec)

    def test_no_dec_never_moves(self):
        d = NoDec()
        self.assertEqual(d.move(500), 0)
        self.assertFalse(d.moving)

    def test_dither_scale_follows_the_drive(self):
        self.assertEqual(Settings(dec_drive="none", dec_arcsec_per_step=0.8).dec_step_arcsec(), 0.0)
        self.assertEqual(Settings(dec_drive="stepper", dec_arcsec_per_step=0.8).dec_step_arcsec(), 0.8)

    def test_field_of_view_from_the_sensor(self):
        s = Settings(focal_mm=50, pixel_um=4.3, sensor_width_px=5184)
        self.assertAlmostEqual(s.fov_width_deg(), 25.1, delta=0.1)
        s = Settings(focal_mm=50, pixel_um=5.94, sensor_width_px=6000)   # a full-frame body
        self.assertAlmostEqual(s.fov_width_deg(), 39.2, delta=0.2)


if __name__ == "__main__":
    unittest.main()
