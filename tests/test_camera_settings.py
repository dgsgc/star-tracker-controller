"""Tests for camera settings from the page: warnings, changing settings, and ISO switching, in simulation.

Run:  cd pi && python3 -m unittest -v tests.test_camera_settings
"""
import tempfile
import time
import unittest
from pathlib import Path

from rig import app as rigapp
from rig.camera import bulb_in_m, config_warnings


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

    def test_m_is_fine_on_cameras_with_bulb_in_m(self):
        good = {"imageformat": "RAW + Large Fine JPEG", "drivemode": "Single"}
        self.assertEqual(config_warnings({**good, "autoexposuremode": "Manual"}, bulb_choice=True), [])
        self.assertIn("no Bulb in M", config_warnings({**good, "autoexposuremode": "Manual"})[0])
        self.assertIn("turn it to B", config_warnings({**good, "autoexposuremode": "AV"}, bulb_choice=True)[0])
        self.assertTrue(bulb_in_m(["30", "bulb"]))
        self.assertFalse(bulb_in_m(["30", "1/4000"]))
        self.assertFalse(bulb_in_m(None))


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


class St4TestTests(unittest.TestCase):
    """Settings → Test ST-4 outputs, in simulation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)

    def tearDown(self):
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def test_ra_lines_switch_for_two_seconds(self):
        self.rig.ST4_TEST_MS = 200
        self.assertIsNone(self.rig.st4_test("RA+"))
        self.assertTrue(self.rig.st4.pulsing)
        self.assertIn("already", self.rig.st4_test("RA-"))       # one at a time
        self.assertTrue(wait_for(lambda: not self.rig.st4.pulsing, 2))
        self.assertIsNone(self.rig.st4_test("RA-"))

    def test_dec_lines_need_the_st4_drive(self):
        self.assertIn("ST-4 port", self.rig.st4_test("DEC+"))
        self.assertIsNone(self.rig.set_settings({"dec_drive": "st4"}))
        self.rig.ST4_TEST_MS = 200
        self.assertIsNone(self.rig.st4_test("DEC-"))
        self.assertTrue(self.rig.dec.moving)
        self.assertIn("RA+, RA-", self.rig.st4_test("north"))

    def test_refused_during_a_run(self):
        from unittest import mock
        with mock.patch.object(type(self.rig.seq), "busy", new_callable=mock.PropertyMock, return_value=True):
            self.assertIn("Not during", self.rig.st4_test("RA+"))

    def _pulse_pin(self, line):
        """Which pin went high for a test pulse on line."""
        b = self.rig.backend
        start = len(b.log)
        self.rig.ST4_TEST_MS = 50
        self.assertIsNone(self.rig.st4_test(line))
        self.assertTrue(wait_for(lambda: not self.rig.st4.pulsing, 2))
        return {p for t, p, lvl in b.log[start:] if lvl}

    def test_default_pins_are_the_optos(self):
        self.assertEqual(self._pulse_pin("RA+"), {17})
        self.assertEqual(self._pulse_pin("RA-"), {27})

    def test_zero_relay_board_uses_gpio22_and_5(self):
        self.assertIsNone(self.rig.set_settings({"st4_outputs": "zero_relay"}))
        self.assertEqual(self._pulse_pin("RA+"), {22})
        self.assertEqual(self._pulse_pin("RA-"), {5})
        self.assertIs(self.rig.seq.st4.st4, self.rig.st4)   # the sequencer dithers through RaGuide
        self.assertEqual(rigapp.load_settings().st4_outputs, "zero_relay")

    def test_reversed_swaps_ra(self):
        self.assertIsNone(self.rig.set_settings({"ra_direction": "reversed"}))
        self.assertEqual(self._pulse_pin("RA+"), {27})
        self.assertEqual(self._pulse_pin("RA-"), {17})

    def test_relay_board_has_no_dec(self):
        self.assertIn("no DEC", self.rig.set_settings({"st4_outputs": "zero_relay", "dec_drive": "st4"}))
        self.assertIsNone(self.rig.set_settings({"dec_drive": "st4"}))
        self.assertIn("no DEC", self.rig.set_settings({"st4_outputs": "zero_relay"}))
        # switching board and drive together works, and the DEC pins are free for the relay board's RA
        self.assertIsNone(self.rig.set_settings({"st4_outputs": "zero_relay", "dec_drive": "stepper"}))
        self.assertEqual(self._pulse_pin("RA+"), {22})

    def test_bad_values_refused(self):
        self.assertIn("ST-4 outputs", self.rig.set_settings({"st4_outputs": "gpio"}))
        self.assertIn("RA direction", self.rig.set_settings({"ra_direction": "backwards"}))


class FakeWidget:
    def __init__(self, value, choices=()):
        self.value, self.choices = value, list(choices)

    def get_value(self):
        return self.value

    def set_value(self, v):
        self.value = v

    def count_choices(self):
        return len(self.choices)

    def get_choice(self, i):
        return self.choices[i]


class BulbInMTests(unittest.TestCase):
    """The camera's M-mode Bulb step, with a fake gphoto2 camera."""

    def make(self, mode, speeds, speed):
        import types
        from rig.camera import Camera
        cam = Camera.__new__(Camera)
        gp = types.SimpleNamespace(GPhoto2Error=KeyError)
        cam.gp = gp
        self.widgets = {"autoexposuremode": FakeWidget(mode), "shutterspeed": FakeWidget(speed, speeds)}
        self.applied = 0
        cam._widget = lambda name: (None, self.widgets[name])

        def apply(cfg):
            self.applied += 1
        cam._apply = apply
        return cam

    def test_sets_bulb_when_offered(self):
        cam = self.make("Manual", ["30", "bulb", "1/4000"], "1/125")
        self.assertIsNone(cam._bulb_shutter_speed())
        self.assertEqual(self.widgets["shutterspeed"].value, "bulb")
        self.assertEqual(self.applied, 1)
        self.assertIsNone(cam._bulb_shutter_speed())       # already Bulb: nothing sent again
        self.assertEqual(self.applied, 1)

    def test_refuses_when_m_has_no_bulb(self):
        cam = self.make("Manual", ["30", "1/8000"], "1/8000")
        self.assertIn("turn it to B", cam._bulb_shutter_speed())
        self.assertEqual(self.applied, 0)
