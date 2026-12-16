"""Check RA with the camera: the analysis, and the whole check in simulation."""
import tempfile
import time
import unittest
from pathlib import Path

from rig import app as rigapp
from rig.racheck import SIDEREAL, analyse, ra_change_arcsec


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class AnalyseTests(unittest.TestCase):
    # 30 s at 0.5x sidereal = 225.6"; at 10"/px that's 22.6 px
    def test_both_lines_work_and_rates_are_measured(self):
        r = analyse((20.0, 10.0), (-20.0, -10.0), 10.0, 30, 0.5)
        self.assertTrue(r["lines"]["RA+"]["works"])
        self.assertAlmostEqual(r["lines"]["RA-"]["rate"], 223.6 / 30, places=1)
        self.assertEqual(r["angle_deg"], 180)
        self.assertEqual(r["problems"], [])
        self.assertEqual(r["direction"], "unknown")       # no solves

    def test_a_dead_line_is_named(self):
        r = analyse((20.0, 10.0), (0.5, 0.2), 10.0, 30, 0.5)
        self.assertFalse(r["lines"]["RA-"]["works"])
        self.assertIn("RA- moved the stars only", r["problems"][0])

    def test_moves_that_are_not_opposite_are_flagged(self):
        r = analyse((22.0, 0.0), (0.0, 22.0), 10.0, 30, 0.5)
        self.assertIn("DEC pin", r["problems"][0])

    def test_direction_from_the_solves(self):
        move = 0.5 * SIDEREAL * 30
        self.assertEqual(analyse((22, 0), (-22, 0), 10, 30, 0.5, (-move, 0), (move, 0))["direction"], "normal")
        self.assertEqual(analyse((22, 0), (-22, 0), 10, 30, 0.5, (move, 0), (-move, 0))["direction"], "reversed")
        self.assertEqual(analyse((22, 0), (-22, 0), 10, 30, 0.5, (5, 0), (-5, 0))["direction"], "unknown")
        r = analyse((22, 0), (-22, 0), 10, 30, 0.5, (0, move), (0, -move))
        self.assertIn("DEC pins", r["problems"][0])

    def test_ra_change_wraps_and_scales_with_dec(self):
        east, north = ra_change_arcsec(359.99, 60.0, 0.01, 60.0)
        self.assertAlmostEqual(east, 0.02 * 3600 * 0.5, places=3)
        self.assertAlmostEqual(north, 0.0)


class SimCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)
        self.rig.racheck.pulse_s = 0.2
        self.rig.racheck.sim_mount.__init__()

    def tearDown(self):
        self.rig.racheck.command("stop")
        wait_for(lambda: not self.rig.racheck.active, 5)
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def run_check(self):
        rc = self.rig.racheck
        self.assertIsNone(rc.command("start"))
        self.assertTrue(rc.active)
        self.assertTrue(wait_for(lambda: not rc.active, 15))
        return rc.result

    def test_normal_wiring_passes_and_rates_can_be_saved(self):
        r = self.run_check()
        self.assertEqual(r["direction"], "normal")
        self.assertIsNone(r["changed"])
        self.assertIn("goes west", self.rig.racheck.message)
        self.assertIsNone(self.rig.racheck.command("use_rates"))
        self.assertGreater(self.rig.settings.ra_plus_cal, 0)
        self.assertEqual(rigapp.load_settings().ra_minus_cal, self.rig.settings.ra_minus_cal)

    def test_swapped_leads_set_reversed_and_then_pass(self):
        self.rig.racheck.sim_mount.swapped = True
        r = self.run_check()
        self.assertEqual(r["changed"], "reversed")
        self.assertEqual(self.rig.settings.ra_direction, "reversed")
        self.assertEqual(rigapp.load_settings().ra_direction, "reversed")
        self.assertIs(self.rig.seq.st4.st4, self.rig.st4)   # the sequencer dithers through RaGuide
        r = self.run_check()                                  # with the setting reversed it's right now
        self.assertEqual(r["direction"], "normal")
        self.assertEqual(self.rig.settings.ra_direction, "reversed")

    def test_refused_while_busy_and_blocks_a_run(self):
        self.assertIn("Run the check first", self.rig.racheck.command("use_rates"))
        self.rig.racheck.pulse_s = 2.0
        self.assertIsNone(self.rig.racheck.command("start"))
        self.assertIn("RA check", self.rig.command("start"))
        self.assertIn("Already", self.rig.racheck.command("start"))
        self.assertIn("RA check", self.rig.st4_test("RA+"))
        self.assertIsNone(self.rig.racheck.command("stop"))
        self.assertTrue(wait_for(lambda: not self.rig.racheck.active, 5))
        self.assertEqual(self.rig.racheck.message, "Check stopped")


if __name__ == "__main__":
    unittest.main()
