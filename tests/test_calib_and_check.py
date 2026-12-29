"""Flats and darks as their own runs, darks offered after the lights, and Check my camera on the page."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

_d = tempfile.mkdtemp()
os.environ.setdefault("RIG_DATA", _d)
for k in ("SETTINGS", "PLANS", "HOME", "FOCUS_LOG", "FILTER_TEST_LOG"):
    os.environ.setdefault("RIG_" + k, os.path.join(_d, k.lower()))

from rig import app, cameracheck as cc  # noqa: E402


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

    def test_a_late_answer_about_the_last_run_doesnt_stop_the_darks(self):
        """Seen on a real camera: the lights ended while their first frame was still being solved, and its "no stars"
        then stopped the darks."""
        go, asked = threading.Event(), threading.Event()
        def slow(data):
            asked.set()
            go.wait(10)
            return "no star pattern found"
        with mock.patch.object(self.rig, "check_first_frame", side_effect=slow), \
                mock.patch.object(self.rig, "_measure_frame") as measure:
            self.assertIsNone(self.rig.command("start"))
            self.assertTrue(asked.wait(10))
            self.finish()
            self.assertIsNone(self.rig.calibrate({"kind": "darks", "count": 2}))
            go.set()
            self.finish()
            measure.assert_not_called()
        self.assertEqual((self.rig.seq.state, self.rig.seq.frames_done, self.rig.seq.error), ("Done", 2, ""))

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

    def test_darks_offered_after_the_lights(self):
        self.assertIsNone(self.rig.set_settings({"darks_at_end": 2}))
        self.assertIsNone(self.rig.command("start"))
        self.finish()
        self.assertEqual(self.rig.status()["darks_due"], {"seconds": 1.0, "count": 2})
        self.assertFalse(self.rig.seq.busy)                      # offered, never started without the cap on
        self.assertIsNone(self.rig.calibrate({"kind": "flats", "seconds": 1, "count": 1}))
        self.finish()
        self.assertTrue(self.rig.darks_due)                      # flats first: still offered
        self.rig.settings.sub_s = 5.0                            # changed since: the darks still match the lights
        self.assertIsNone(self.rig.calibrate({"kind": "darks", "due": True}))
        self.assertEqual((self.rig.seq.s.sub_s, self.rig.seq.s.num_subs), (1.0, 2))
        self.finish()
        self.assertIsNone(self.rig.darks_due)

    def test_not_offered_when_off_stopped_or_skipped(self):
        self.assertIsNone(self.rig.command("start"))
        self.finish()
        self.assertIsNone(self.rig.darks_due)
        self.rig.set_settings({"darks_at_end": 2, "num_subs": 5})
        self.assertIsNone(self.rig.command("start"))
        self.rig.command("stop")
        self.finish()
        self.assertIsNone(self.rig.darks_due)
        self.rig.darks_due = {"seconds": 1, "count": 1}
        self.assertIsNone(self.rig.calibrate({"kind": "later"}))
        self.assertIsNone(self.rig.darks_due)

    def test_not_while_a_plan_has_panels_left(self):
        self.rig.set_settings({"darks_at_end": 2})
        with mock.patch.object(self.rig, "_panels_left", lambda: 1):
            self.assertIsNone(self.rig.command("start"))
            self.finish()
        self.assertIsNone(self.rig.darks_due)

    def test_settings_changes_are_numbered(self):
        n = self.rig.status()["settings_rev"]
        self.rig.set_settings({"gap_s": 1})
        self.assertEqual(self.rig.status()["settings_rev"], n + 1)


class CheckTests(Base):
    def test_runs_and_keeps_everything_else_off_the_camera(self):
        gate = app.threading.Event()
        real = cc.sim_run
        with mock.patch.object(cc, "sim_run", lambda trying: (gate.wait(10), real(pause=0))):
            self.assertIsNone(self.rig.check.command("start"))
            for refused in (self.rig.command("start"), self.rig.calibrate({"kind": "darks"}), self.rig.shutdown(),
                            self.rig.polar.command("start"), self.rig.focus.command("auto"), self.rig.run_plan(),
                            self.rig.set_camera("iso", "800"), self.rig.check.command("start")):
                self.assertTrue(refused)
            self.assertFalse(self.rig.camera_settings()["connected"])
            gate.set()
            self.assertTrue(wait(lambda: self.rig.check.done and not self.rig.check.active))
        st = self.rig.status()["camera_check"]
        self.assertEqual((st["headline"], st["tone"], st["can_try"]), ("Your camera works", "ok", False))
        self.assertIn("->  works", st["report"])
        self.assertTrue(self.rig.camera_settings()["connected"])

    def test_every_check_is_listed_from_the_start_and_ticked_as_it_goes(self):
        step, reached = threading.Event(), threading.Event()
        def part(trying):
            cc.check("camera library (gphoto2)", "PASS")
            cc.check("connect over USB", "PASS")
            reached.set()
            step.wait(10)
            for n in cc.CANON[2:]:
                cc.check(n, "PASS")
            cc.report("Canon", "x")
        with mock.patch.object(cc, "sim_run", part):
            self.assertIsNone(self.rig.check.command("start"))
            self.assertTrue(reached.wait(10))
            marks = [x["mark"] for x in self.rig.check.status()["lines"]]
            self.assertEqual(marks, ["y", "y", "now"] + ["wait"] * (len(cc.CANON) - 3))
            step.set()
            self.assertTrue(wait(lambda: self.rig.check.done and not self.rig.check.active))
        self.assertEqual([x["mark"] for x in self.rig.check.status()["lines"]], ["y"] * len(cc.CANON))

    def test_refused_during_a_run(self):
        self.assertIsNone(self.rig.command("start"))
        self.assertIn("in use", self.rig.check.command("start"))
        self.finish()

    def test_an_error_ends_it_with_a_report(self):
        def boom(trying):
            raise RuntimeError("lost /home/someone/x.py")
        with mock.patch.object(cc, "sim_run", boom):
            self.assertIsNone(self.rig.check.command("start"))
            self.assertTrue(wait(lambda: self.rig.check.done and not self.rig.check.active))
        st = self.rig.check.status()
        self.assertEqual(st["headline"], "Doesn’t work yet")
        self.assertNotIn("someone", str(st))


class VerdictTests(unittest.TestCase):
    def setUp(self):
        cc.results.clear()
        cc.outcome.clear()

    def test_headlines(self):
        cc.check("connect over USB", "PASS")
        cc.report("Canon", "x")
        self.assertEqual(cc.verdict()[0], "Your camera works")
        cc.check("saves to the memory card", "FAIL", "Internal RAM")
        cc.report("Canon", "x")
        self.assertEqual(cc.verdict()[0], "Partly works")
        cc.check("Bulb exposure over USB", "FAIL", "refused")
        self.assertEqual(cc.verdict()[0], "Doesn’t work yet")

    def test_another_make_is_offered_a_real_exposure(self):
        cc.outcome.update(tried=False, can_try=False)
        v = cc.other_make("Nikon D7200", "Nikon", {"bulb": (0, []), "shutterspeed": ("1/125", ["Bulb"])})
        cc.report("Nikon D7200", "x", v)
        self.assertEqual(cc.verdict()[0], "Looks possible")
        cc.results.clear()
        cc.outcome.update(tried=True)
        cc.check("the rig's own exposure (10 s)", "PASS")
        cc.report("Nikon D7200", "x", "works with the rig's driver for other makes")
        self.assertEqual(cc.verdict()[0], "Your camera works")

    def test_no_bulb(self):
        cc.report("X", "x", cc.other_make("X", "X", {"iso": ("100", [])}))
        self.assertEqual(cc.verdict()[0], "Doesn’t work yet")

    def test_report_leaves_out_folders_but_keeps_the_cameras(self):
        for path in ("/home/ann/star-tracker-controller-data/frames", "/Users/ann/x"):
            self.assertNotIn("ann", cc.clean(f"saved in {path}: full"))
        self.assertIn("/store_00010001/DCIM/100CANON", cc.clean("in /store_00010001/DCIM/100CANON"))


if __name__ == "__main__":
    unittest.main()
