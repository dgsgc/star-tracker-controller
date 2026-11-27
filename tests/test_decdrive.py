"""DEC drive choice: none, ST-4 guide pulses, or the stepper. Standard library only."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from rig.decdrive import NoDec, St4Dec, make_dec, DEC_PLUS_PIN, DEC_MINUS_PIN  # noqa: E402
from rig.decmotor import DecMotor  # noqa: E402
from rig.gpio import FakeBackend  # noqa: E402
from rig.sequencer import Settings, SIDEREAL_ARCSEC_PER_S  # noqa: E402


class DecDriveTests(unittest.TestCase):
    def test_make(self):
        b = FakeBackend()
        self.assertIsInstance(make_dec("none", b), NoDec)
        self.assertIsInstance(make_dec("st4", b), St4Dec)
        self.assertIsInstance(make_dec("stepper", b), DecMotor)
        self.assertIsInstance(make_dec("anything else", b), NoDec)

    def test_no_dec_never_moves(self):
        d = NoDec()
        self.assertEqual(d.move(500), 0)
        self.assertFalse(d.moving)

    def test_st4_dec_pulses_the_right_pin_for_the_right_time(self):
        b = FakeBackend()
        d = St4Dec(b)
        self.assertEqual(d.move(30), 30)
        self.assertEqual(d.move(-20), -20)
        self.assertEqual(d.position, 10)
        highs = [(t, p) for t, p, lv in b.log if lv == 1]
        self.assertEqual([p for _, p in highs], [DEC_PLUS_PIN, DEC_MINUS_PIN])
        self.assertEqual(b.levels.get(DEC_PLUS_PIN), 0)
        self.assertEqual(b.levels.get(DEC_MINUS_PIN), 0)
        up = next(t for t, p, lv in b.log if p == DEC_PLUS_PIN and lv == 1)
        down = next(t for t, p, lv in b.log if p == DEC_PLUS_PIN and lv == 0 and t > up)
        self.assertAlmostEqual(down - up, 0.030, delta=0.02)

    def test_st4_dec_refused_while_inhibited_or_too_long(self):
        d = St4Dec(FakeBackend(), max_pulse_ms=1000)
        d.set_inhibit(True)
        self.assertEqual(d.move(10), 0)
        d.set_inhibit(False)
        self.assertEqual(d.move(5000), 0)
        self.assertEqual(d.position, 0)

    def test_dither_scale_follows_the_drive(self):
        self.assertEqual(Settings(dec_drive="none", dec_arcsec_per_step=0.8).dec_step_arcsec(), 0.0)
        self.assertEqual(Settings(dec_drive="stepper", dec_arcsec_per_step=0.8).dec_step_arcsec(), 0.8)
        self.assertAlmostEqual(Settings(dec_drive="st4", guide_rate=0.5).dec_step_arcsec(),
                               0.5 * SIDEREAL_ARCSEC_PER_S / 1000)
        self.assertAlmostEqual(Settings(dec_drive="st4", dec_plus_cal=6.0).dec_step_arcsec(), 0.006)

    def test_field_of_view_from_the_sensor(self):
        s = Settings(focal_mm=50, pixel_um=4.3, sensor_width_px=5184)
        self.assertAlmostEqual(s.fov_width_deg(), 25.1, delta=0.1)
        s = Settings(focal_mm=50, pixel_um=5.94, sensor_width_px=6000)   # a full-frame body
        self.assertAlmostEqual(s.fov_width_deg(), 39.2, delta=0.2)


if __name__ == "__main__":
    unittest.main()
