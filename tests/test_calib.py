"""Flats and darks: their own runs, with the mount and the settings for the lights left alone."""
import os
import tempfile
import time
import unittest
from unittest import mock

_d = tempfile.mkdtemp()
os.environ.setdefault("RIG_DATA", _d)
for k in ("SETTINGS", "PLANS", "HOME", "FOCUS_LOG", "FILTER_TEST_LOG"):
    os.environ.setdefault("RIG_" + k, os.path.join(_d, k.lower()))

from rig import app  # noqa: E402


def wait(cond, s=20):
    end = time.monotonic() + s
    while not cond() and time.monotonic() < end:
        time.sleep(0.05)
    return cond()


class Base(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(app, "save_settings", lambda s: None),
                  mock.patch.object(app, "load_settings", lambda: app.Settings())):
            p.start()
            self.addCleanup(p.stop)
        self.rig = app.Rig(sim=True, tracker=True)
        self.assertIsNone(self.rig.set_settings({"sub_s": 1, "num_subs": 1, "gap_s": 0, "dither_every": 1}))

    def finish(self):
        self.assertTrue(wait(lambda: not self.rig.seq.busy))
        self.rig.seq._thread.join(5)


class CalibTests(Base):
    def test_darks_leave_a_parked_mount_and_the_settings_alone(self):
        self.rig.mount.stop_tracking()
        self.assertTrue(wait(lambda: not self.rig.mount.busy))
        before = app.asdict(self.rig.settings)
        with mock.patch.object(self.rig.mount, "ensure_tracking") as track, \
                mock.patch.object(self.rig, "check_first_frame") as first, \
                mock.patch.object(self.rig, "_measure_frame") as measure, \
                mock.patch.object(self.rig.pointing, "command") as point:
            self.rig.settings.park_at_end = True
            self.assertIsNone(self.rig.calibrate({"kind": "darks", "count": 2}))
            self.assertEqual(self.rig.status()["calib"], "Darks")
            self.finish()
            for m in (track, first, measure, point):
                m.assert_not_called()
        self.assertEqual((self.rig.seq.state, self.rig.seq.frames_done, self.rig.seq.dithers), ("Done", 2, 0))
        self.rig.settings.park_at_end = False
        self.assertEqual(app.asdict(self.rig.settings), before)

    def test_capped_darks_arent_stopped_by_the_first_frame_check(self):
        self.rig.focus.sim_lens.stars = 0
        self.assertTrue(self.rig.settings.first_frame_check)
        self.assertIsNone(self.rig.calibrate({"kind": "darks", "count": 3}))
        self.finish()
        self.assertEqual((self.rig.seq.state, self.rig.seq.frames_done), ("Done", 3))

    def test_flats_have_their_own_length_and_the_next_run_its_own(self):
        self.assertIsNone(self.rig.calibrate({"kind": "flats", "seconds": 1.5, "count": 1}))
        self.assertEqual(self.rig.seq.s.sub_s, 1.5)
        self.finish()
        self.assertIsNone(self.rig.command("start"))
        self.assertIs(self.rig.seq.s, self.rig.settings)
        self.assertIsNone(self.rig.status()["calib"])
        self.finish()

    def test_bad_numbers(self):
        self.assertIn("Choose", self.rig.calibrate({"kind": "bias"}))
        self.assertIn("numbers", self.rig.calibrate({"kind": "darks", "count": "x"}))
        self.assertIn("Frames", self.rig.calibrate({"kind": "darks", "count": -3}))
        self.assertIn("Seconds", self.rig.calibrate({"kind": "flats", "seconds": 1e9}))
        self.assertFalse(self.rig.seq.busy)

    def test_settings_changes_are_numbered(self):
        n = self.rig.status()["settings_rev"]
        self.rig.set_settings({"gap_s": 1})
        self.assertEqual(self.rig.status()["settings_rev"], n + 1)


if __name__ == "__main__":
    unittest.main()
