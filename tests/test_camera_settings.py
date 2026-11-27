"""Tests for camera settings from the page: warnings, changing settings, and ISO switching, in simulation.

Run:  cd pi && python3 -m unittest -v tests.test_camera_settings
"""
import tempfile
import time
import unittest
from pathlib import Path

from rig import app as rigapp
from rig.camera import config_warnings


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class WarningTests(unittest.TestCase):
    def test_good_setup_has_no_warnings(self):
        self.assertEqual(config_warnings({"autoexposuremode": "Bulb", "imageformat": "RAW + Smaller JPEG",
                                          "drivemode": "Single"}), [])
        self.assertEqual(config_warnings({"autoexposuremode": "Bulb", "imageformat": "RAW + Large Fine JPEG",
                                          "drivemode": "Single"}), [])

    def test_each_problem_is_named(self):
        w = config_warnings({"autoexposuremode": "Manual", "imageformat": "Large Fine JPEG",
                             "drivemode": "Timer 2 sec"})
        self.assertEqual(len(w), 3)
        self.assertIn("turn it to B", w[0])
        self.assertIn("RAW + a JPEG", w[1])
        self.assertIn("Single", w[2])


class RigCameraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)

    def tearDown(self):
        self.rig.seq.request_stop()
        wait_for(lambda: not self.rig.seq.busy, 5)
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def test_describe_and_change_a_setting(self):
        c = self.rig.camera_settings()
        self.assertTrue(c["connected"])
        self.assertIn("aperture", c["settable"])
        self.assertIsNone(self.rig.set_camera("aperture", "4"))
        self.assertEqual(self.rig.camera_settings()["settable"]["aperture"]["value"], "4")
        self.assertIn("can't be", self.rig.set_camera("aperture", "99"))
        self.assertIn("can't be set", self.rig.set_camera("shutterspeed", "1/100"))

    def test_iso_preferences_are_checked_and_used(self):
        self.assertIn("no ISO", self.rig.set_settings({"image_iso": "12345"}))
        self.assertIsNone(self.rig.set_settings({"image_iso": "800", "pa_iso": "3200",
                                                 "sub_s": 1, "num_subs": 1, "dither_every": 0}))
        self.assertIsNone(self.rig.command("start"))               # a run sets the imaging ISO
        self.assertEqual(self.rig.camera.cfg["iso"], "800")
        self.assertTrue(wait_for(lambda: not self.rig.seq.busy))
        self.rig.polar.before_frame()                              # alignment frames use their own ISO
        self.assertEqual(self.rig.camera.cfg["iso"], "3200")
        self.assertIsNone(self.rig.set_settings({"pa_iso": ""}))   # "" = leave the camera's own
        self.assertEqual(self.rig.settings.pa_iso, "")

    def test_aperture_preferences_are_checked_and_used(self):
        self.assertIn("f/99", self.rig.set_settings({"pa_aperture": "99"}))
        self.assertIsNone(self.rig.set_settings({"image_aperture": "4", "pa_aperture": "2",
                                                 "sub_s": 1, "num_subs": 1, "dither_every": 0}))
        self.rig.polar.before_frame()                              # alignment frames open up
        self.assertEqual(self.rig.camera.cfg["aperture"], "2")
        self.rig.pointing.before_frame()
        self.assertEqual(self.rig.camera.cfg["aperture"], "2")
        self.assertIsNone(self.rig.command("start"))               # a run goes back to the imaging aperture
        self.assertEqual(self.rig.camera.cfg["aperture"], "4")
        self.assertTrue(wait_for(lambda: not self.rig.seq.busy))
        self.assertEqual(self.rig.camera_settings()["iso_prefs"]["pa_aperture"], "2")

    def test_refused_while_the_camera_is_in_use(self):
        self.assertIsNone(self.rig.set_settings({"sub_s": 2, "num_subs": 1, "dither_every": 0}))
        self.assertIsNone(self.rig.command("start"))
        self.assertTrue(wait_for(lambda: self.rig.seq.busy, 2))
        self.assertIn("during a run", self.rig.set_camera("aperture", "4"))


if __name__ == "__main__":
    unittest.main()
