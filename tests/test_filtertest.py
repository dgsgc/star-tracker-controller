"""Tests for the filter test run: DEC moves out in steps, frames at each, back to the start.

Run:  cd pi && python3 -m unittest -v tests.test_filtertest
"""
import csv
import tempfile
import threading
import time
import unittest
from pathlib import Path

from rig.camera import Exposure
from rig.filtertest import FilterTest
from rig.sequencer import Settings


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeDec:
    def __init__(self, max_steps=40000, fail_after=None):
        self.max_steps = max_steps
        self.position = 0
        self.moves = []
        self.inhibit = False
        self.inhibit_during_expose = []
        self._stop = threading.Event()
        self.fail_after = fail_after      # make the Nth move fall short

    def move(self, n):
        if self.inhibit or abs(n) > self.max_steps:
            return 0
        self._stop.clear()
        self.moves.append(n)
        got = int(n / 2) * 2               # full-step drive: two half-steps at a time, like the real motor
        if self.fail_after is not None and len(self.moves) > self.fail_after:
            got = n // 2
        self.position += got
        return got

    def stop(self):
        self._stop.set()

    def set_inhibit(self, on):
        self.inhibit = on


class FakeCamera:
    def __init__(self, dec, fail_on=None):
        self.dec, self.n, self.fail_on = dec, 0, fail_on
        self.positions = []
        self.block_on = None              # exposure number that waits for `cancel` (a long exposure)
        self.waiting = threading.Event()

    def expose(self, seconds, cancel=None, keep_live_view=False):
        self.dec.inhibit_during_expose.append(self.dec.inhibit)
        if self.block_on == self.n + 1:
            self.waiting.set()
            cancel.wait(5)
        self.n += 1
        self.positions.append(self.dec.position)
        e = Exposure(requested_s=seconds)
        if self.fail_on == self.n:
            e.error = "camera reported no new JPEG"
            return e
        e.files = [("/d", f"IMG_{self.n:04d}.CR2"), ("/d", f"IMG_{self.n:04d}.JPG")]
        e.ok = True
        return e


class FilterTestTests(unittest.TestCase):
    def make(self, **kw):
        self.dec = FakeDec(**{k: v for k, v in kw.items() if k in ("max_steps", "fail_after")})
        self.cam = FakeCamera(self.dec, fail_on=kw.get("fail_on"))
        self.s = Settings(dec_drive="stepper", dec_arcsec_per_step=kw.get("scale", 0.865))
        self.lines = []
        self.tmp = Path(tempfile.mkdtemp()) / "ft.csv"
        self.ft = FilterTest(self.cam, self.dec, self.s, self.lines.append, sim=True, log_path=self.tmp,
                             sleep=lambda s: None, is_busy=kw.get("is_busy", lambda: False))
        return self.ft

    def run_to_end(self, body):
        self.assertIsNone(self.ft.command("start", body))
        self.assertTrue(wait_for(lambda: not self.ft.active))

    def test_full_test_steps_out_and_back(self):
        self.make()
        self.run_to_end({"exposure": 1, "frames": 2, "offsets": [0, 4, 8, 12]})
        per4 = round(4 * 3600 / 0.865 / 2) * 2
        # frames at 0, 4, 8, 12 degrees and the centre again
        per8 = round(8 * 3600 / 0.865 / 2) * 2
        self.assertEqual(self.cam.positions, [0, 0, per4, per4, per8, per8, round(12 * 3600 / 0.865 / 2) * 2,
                                              round(12 * 3600 / 0.865 / 2) * 2, 0, 0])
        self.assertEqual(self.dec.position, 0)
        self.assertEqual(self.ft.done, 10)
        self.assertTrue(self.ft.message.startswith("Done: 10 frames"))
        self.assertTrue(all(self.dec.inhibit_during_expose))      # DEC inhibited during every exposure
        self.assertFalse(self.dec.inhibit)
        with open(self.tmp) as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 10)
        self.assertEqual([r["offset_deg"] for r in rows[::2]], ["0.0", "4.0", "8.0", "12.0", "0.0"])
        self.assertEqual(rows[-1]["centre_again"], "yes")
        self.assertEqual(rows[0]["file"], "IMG_0001.CR2")

    def test_big_moves_are_split_for_the_motor(self):
        self.make(max_steps=9999)        # odd limit: chunks must still be even
        self.run_to_end({"exposure": 1, "frames": 1, "offsets": [0, 12]})
        self.assertTrue(all(abs(m) <= 9999 and m % 2 == 0 for m in self.dec.moves))
        self.assertEqual(self.dec.position, 0)
        self.assertEqual(self.cam.positions[1], round(12 * 3600 / 0.865 / 2) * 2)

    def test_negative_calibration_moves_the_other_way(self):
        self.make(scale=-0.865)
        self.run_to_end({"exposure": 1, "frames": 1, "offsets": [0, 4]})
        self.assertEqual(self.cam.positions[1], -round(4 * 3600 / 0.865 / 2) * 2)
        self.assertEqual(self.dec.position, 0)

    def test_half_degree_with_full_steps(self):
        self.make()
        self.run_to_end({"exposure": 1, "frames": 1, "offsets": [0, 0.5, 1]})
        self.assertTrue(self.ft.message.startswith("Done: 4 frames"), self.ft.message)
        self.assertEqual(self.dec.position, 0)

    def test_refusals(self):
        self.make()
        self.assertIn("calibrated", FilterTest(self.cam, self.dec, Settings(dec_drive="stepper"), print, True)
                      .command("start", {}))
        for drive in ("none", "st4"):
            self.assertIn("stepper", FilterTest(self.cam, self.dec, Settings(dec_drive=drive, dec_arcsec_per_step=1),
                                                print, True).command("start", {}))
        self.assertIn("start at 0", self.ft.command("start", {"offsets": [4, 8]}))
        self.assertIn("go up", self.ft.command("start", {"offsets": [0, 8, 4]}))
        self.assertIn("at most", self.ft.command("start", {"offsets": [0, 20]}))
        self.assertIn("Exposure", self.ft.command("start", {"exposure": 0}))
        self.assertIn("numbers", self.ft.command("start", {"offsets": ["x"]}))
        self.make(is_busy=lambda: True)
        self.assertIn("in use", self.ft.command("start", {}))
        self.assertEqual(self.dec.moves, [])

    def test_stop_mid_exposure_returns_to_start(self):
        self.make()
        self.cam.block_on = 4                  # second frame at the 4° position
        self.assertIsNone(self.ft.command("start", {"exposure": 1, "frames": 2, "offsets": [0, 4, 8]}))
        self.assertTrue(self.cam.waiting.wait(5))
        self.assertNotEqual(self.dec.position, 0)
        self.ft.command("stop")
        self.assertTrue(wait_for(lambda: not self.ft.active))
        self.assertEqual(self.dec.position, 0)
        self.assertEqual(self.ft.done, 3)       # the cut-short frame isn't counted
        self.assertIn("Stopped after 3 frames", self.ft.message)
        self.assertIn("back where it started", self.ft.message)

    def test_first_frame_problem_stops_and_returns(self):
        self.make()
        seen = []
        self.ft.check_first = lambda exp: seen.append(exp.jpeg[1]) or "the first frame's stars are 210\", 4.8× the last focus"
        self.run_to_end({"exposure": 1, "frames": 2, "offsets": [0, 4]})
        self.assertEqual(seen, ["IMG_0001.JPG"])
        self.assertEqual(self.ft.done, 1)
        self.assertEqual(self.dec.position, 0)
        self.assertIn("4.8× the last focus", self.ft.message)
        self.assertIn("Dec is back", self.ft.message)

    def test_first_frame_check_passes(self):
        self.make()
        self.ft.check_first = lambda exp: None
        self.run_to_end({"exposure": 1, "frames": 1, "offsets": [0, 4]})
        self.assertEqual(self.ft.done, 3)

    def test_failed_exposure_stops_and_returns(self):
        self.make(fail_on=3)
        self.run_to_end({"exposure": 1, "frames": 2, "offsets": [0, 4, 8]})
        self.assertEqual(self.ft.done, 2)
        self.assertEqual(self.dec.position, 0)
        self.assertIn("Exposure failed", self.ft.message)
        self.assertIn("back where it started", self.ft.message)

    def test_short_move_stops_and_says_so(self):
        self.make(fail_after=1)            # the second move (4° to 8°) falls short; the return too
        self.run_to_end({"exposure": 1, "frames": 1, "offsets": [0, 4, 8]})
        self.assertIn("did NOT get back", self.ft.message)
        self.assertEqual(self.ft.done, 2)


if __name__ == "__main__":
    unittest.main()
