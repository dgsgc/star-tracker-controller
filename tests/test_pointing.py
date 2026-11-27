"""Tests for push-to (rig.pointing) and shooting a mosaic panel through the rig app, in simulation.

Run:  cd pi && python3 -m unittest -v tests.test_pointing
"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from rig import app as rigapp
from rig.plans import PlanStore
from rig.pointing import PointingSession, angle_gap, camera_angle, offsets, on_target_deg
from rig.sequencer import Settings

SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "planner-sample.asiairplan").read_text())


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class OffsetTests(unittest.TestCase):
    def test_directions(self):
        r = offsets(80.0, 10.0, 90.0, 5.0)                 # panel is east and south
        self.assertAlmostEqual(r["ra_deg"], 10.0)
        self.assertAlmostEqual(r["dec_deg"], -5.0)
        self.assertIn("east", r["advice"][0])
        self.assertIn("0h 40m", r["advice"][0])
        self.assertIn("south", r["advice"][1])
        self.assertFalse(r["on_target"])

    def test_ra_wraps_the_short_way(self):
        r = offsets(355.0, 0.0, 5.0, 0.0)
        self.assertAlmostEqual(r["ra_deg"], 10.0)
        r = offsets(5.0, 0.0, 355.0, 0.0)
        self.assertAlmostEqual(r["ra_deg"], -10.0)
        self.assertIn("west", r["advice"][0])

    def test_on_target(self):
        tol = on_target_deg(25.1)                           # 60D + 50 mm
        self.assertAlmostEqual(tol, 1.0, places=1)
        r = offsets(100.0, 40.0, 100.5, 40.3, tol)
        self.assertTrue(r["on_target"])
        self.assertEqual(r["advice"][1], "DEC: on target")
        # near the pole a big RA difference is a small distance on the sky
        r = offsets(10.0, 88.5, 30.0, 88.5, tol)
        self.assertTrue(r["on_target"])
        self.assertEqual(r["advice"][0], "RA: on target")


class AngleTests(unittest.TestCase):
    def test_camera_angle_and_gap(self):
        self.assertAlmostEqual(camera_angle(-90.0), 90.0)
        self.assertAlmostEqual(camera_angle(90.0), 270.0)
        self.assertAlmostEqual(angle_gap(90.0, 270.0), 0.0)       # a 180 deg flip covers the same sky
        self.assertAlmostEqual(angle_gap(85.0, 92.0), 7.0)
        self.assertAlmostEqual(angle_gap(0.0, 90.0), 90.0)        # landscape vs portrait
        self.assertAlmostEqual(angle_gap(355.0, 3.0), 8.0)


class SessionTests(unittest.TestCase):
    def test_simulated_push_to_reaches_the_panel(self):
        logs = []
        ps = PointingSession(None, Settings(), logs.append, sim=True)
        self.assertEqual(ps.command("update"), "Choose a panel first (Go to)")
        self.assertIsNone(ps.command("goto", {"plan_id": "x", "index": 0, "name": "P1", "ra": 300.0, "dec": 40.0}))
        self.assertTrue(wait_for(lambda: ps.state == "pointed"))
        first = ps.result["sep_deg"]
        self.assertFalse(ps.result["on_target"])
        for _ in range(6):
            if ps.result["on_target"]:
                break
            ps.command("update")
            time.sleep(0.1)
            self.assertTrue(wait_for(lambda: ps.state == "pointed"))
        self.assertTrue(ps.result["on_target"])
        self.assertLess(ps.result["sep_deg"], first)

    def test_warns_when_the_camera_is_turned(self):
        ps = PointingSession(None, Settings(), lambda m: None, sim=True)
        t = {"plan_id": "x", "index": 0, "name": "P1", "ra": 300.0, "dec": 40.0, "angle": 90.0}
        ps.command("goto", t)
        self.assertTrue(wait_for(lambda: ps.state == "pointed"))
        self.assertEqual(ps.result["camera_angle"], 90.0)
        self.assertIsNone(ps.result["angle_warning"])
        ps.sim_ptr.roll = 0.0                                      # camera turned to portrait
        ps.command("update")
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: ps.state == "pointed"))
        self.assertIn("turned 90°", ps.result["angle_warning"])
        self.assertIn("turned 90°", ps.message)

    def test_refused_while_camera_busy(self):
        ps = PointingSession(None, Settings(), lambda m: None, sim=True, is_busy=lambda: True)
        self.assertIn("in use", ps.command("goto", {"plan_id": "x", "index": 0, "name": "P", "ra": 1, "dec": 1}))


class ShootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)
        self.rig.plans = PlanStore(Path(self.tmp.name) / "plans.json")

    def tearDown(self):
        self.rig.seq.request_stop()
        wait_for(lambda: not self.rig.seq.busy, 5)
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def test_shoot_uses_the_plan_exposure_and_records_frames(self):
        data = json.loads(json.dumps(SAMPLE))
        data["plans"] = data["plans"][:1]
        data["plans"][0]["exposures"] = [{"type": "Light", "exposure": 1, "gain": None, "count": 2, "bin": 1}]
        self.rig.receive_plan(data)
        self.assertIsNone(self.rig.set_settings({"gap_s": 0, "settle_s": 0}))
        self.assertEqual(self.rig.point({"c": "shoot", "index": 9}), "No such panel")
        self.assertIsNone(self.rig.point({"c": "shoot", "index": 1}))
        self.assertEqual(self.rig.settings.sub_s, 1)
        self.assertEqual(self.rig.settings.num_subs, 2)
        self.assertTrue(wait_for(lambda: not self.rig.seq.busy and self.rig.seq.frames_done == 2))
        panel = self.rig.plans.get()["panels"][1]
        self.assertEqual(panel["frames"], 2)
        self.assertTrue(panel["done"])
        self.assertEqual(self.rig.plans.get()["panels"][0]["frames"], 0)
        self.assertIn("already has its 2 frames", self.rig.point({"c": "shoot", "index": 1}))

    def test_shutdown_only_when_idle(self):
        calls = []
        self.assertIsNone(self.rig.set_settings({"sub_s": 2, "num_subs": 1}))
        self.assertIsNone(self.rig.command("start"))
        self.assertTrue(wait_for(lambda: self.rig.seq.busy, 2))
        self.assertEqual(self.rig.shutdown(power_off=lambda: calls.append(1)), "Stop the run first")
        self.assertTrue(wait_for(lambda: not self.rig.seq.busy))
        self.rig.sim = False                               # take the real path, with a pretend power-off
        self.assertIsNone(self.rig.shutdown(power_off=lambda: calls.append(1)))
        self.assertTrue(wait_for(lambda: calls == [1], 5))
        self.rig.sim = True

    def test_goto_needs_a_plan_and_a_panel(self):
        self.assertIn("No plan", self.rig.point({"c": "goto", "index": 0}))
        self.rig.receive_plan(SAMPLE)
        self.assertEqual(self.rig.point({"c": "goto"}), "No panel chosen")
        self.assertIsNone(self.rig.point({"c": "goto", "index": 0}))
        self.assertTrue(wait_for(lambda: self.rig.pointing.state == "pointed"))
        self.assertEqual(self.rig.status()["pointing"]["target"]["name"], self.rig.plans.get()["panels"][0]["name"])


if __name__ == "__main__":
    unittest.main()
