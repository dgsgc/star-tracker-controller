"""Tests for rig.plans, using a real send file from the ASIAIR mosaic planner (tests/fixtures).

If the planner's send file format changes, these fail first.
Run:  cd pi && python3 -m unittest -v tests.test_plans
"""
import json
import tempfile
import unittest
from pathlib import Path

from rig.plans import PlanError, PlanStore, parse_send_file

SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "planner-sample.asiairplan").read_text())


class ParseTests(unittest.TestCase):
    def test_reads_the_planners_send_file(self):
        plans, warnings = parse_send_file(SAMPLE)
        self.assertEqual([p["name"] for p in plans], ["Sender test K", "Sender test L"])
        k = plans[0]
        self.assertEqual([x["name"] for x in k["panels"]], ["IC 1396_1-1", "IC 1396_1-2", "IC 1396_2-1", "IC 1396_2-2"])
        self.assertAlmostEqual(k["panels"][0]["ra"], 325.4706178168412)
        self.assertAlmostEqual(k["panels"][0]["dec"], 57.53834525012712)
        self.assertEqual(k["exposure"], {"exposure": 300.0, "count": 10})      # the first Light line
        self.assertTrue(any("other line(s) ignored" in w for w in warnings))

    def test_camera_angle_plan_first_then_rig(self):
        plans, _ = parse_send_file(SAMPLE)
        self.assertEqual([p["angle"] for p in plans], [90.0, 45.5])
        older = json.loads(json.dumps(SAMPLE))
        for p in older["plans"]:
            p.pop("angle")
        self.assertEqual([p["angle"] for p in parse_send_file(older)[0]], [90.0, 90.0])   # rig.angle
        older["rig"].pop("angle")
        self.assertEqual([p["angle"] for p in parse_send_file(older)[0]], [None, None])   # older planners

    def test_rejects_other_formats_and_versions(self):
        with self.assertRaises(PlanError):
            parse_send_file({"format": "something-else", "version": 1, "plans": []})
        with self.assertRaises(PlanError):
            parse_send_file({**SAMPLE, "version": 2})
        with self.assertRaises(PlanError):
            parse_send_file({**SAMPLE, "plans": []})
        bad = json.loads(json.dumps(SAMPLE))
        bad["plans"][0]["targets"][0]["dec"] = 123
        with self.assertRaises(PlanError):
            parse_send_file(bad)

    def test_warns_when_the_plan_was_for_another_lens(self):
        data = {**SAMPLE, "rig": {"name": "Refractor", "focalLength": 714, "fov": {"width": 0.9, "height": 0.9}}}
        _, warnings = parse_send_file(data, rig_fov_width_deg=25.1)
        self.assertTrue(any("deg wide field" in w for w in warnings))
        data["rig"]["fov"] = {"width": 25.0, "height": 16.8}
        _, warnings = parse_send_file(data, rig_fov_width_deg=25.1)
        self.assertFalse(any("deg wide field" in w for w in warnings))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "plans.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_progress_and_reload(self):
        s = PlanStore(self.path)
        plans, _ = parse_send_file(SAMPLE)
        s.add(plans)
        k = next(p for p in s.plans if p["name"] == "Sender test K")
        s.select(k["id"])
        s.record(k["id"], 1, 10, done=True)
        again = PlanStore(self.path)                       # survives a restart
        self.assertEqual(again.get()["name"], "Sender test K")
        self.assertTrue(again.get()["panels"][1]["done"])
        self.assertEqual(again.get()["panels"][1]["frames"], 10)

    def test_resending_keeps_progress_for_unchanged_panels(self):
        s = PlanStore(self.path)
        s.add(parse_send_file(SAMPLE)[0])
        k = next(p for p in s.plans if p["name"] == "Sender test K")
        s.record(k["id"], 0, 4, done=False)
        s.add(parse_send_file(SAMPLE)[0])                  # sent again from the planner
        k2 = next(p for p in s.plans if p["name"] == "Sender test K")
        self.assertEqual(k2["id"], k["id"])
        self.assertEqual(k2["panels"][0]["frames"], 4)
        self.assertEqual(len(s.plans), 2)

    def test_delete(self):
        s = PlanStore(self.path)
        s.add(parse_send_file(SAMPLE)[0])
        for p in list(s.plans):
            s.delete(p["id"])
        self.assertEqual(s.plans, [])
        self.assertIsNone(s.get())


if __name__ == "__main__":
    unittest.main()
