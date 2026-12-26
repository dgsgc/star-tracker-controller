"""Dither only when stars are seen (24 Dec 2026), on points measured in real Canon 60D frames."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rig import app as rigapp                                        # noqa: E402
from rig import memory                                               # noqa: E402
from rig.dithercheck import MIN_MOVED, DitherCheck, moved_together   # noqa: E402

FRAMES = json.loads((ROOT / "tests/fixtures/dither_points.json").read_text())


def feed(check, frames, every=1, step=8.0, start=0):
    """Frames measured with a dither before every `every`-th one, going back and forth by `step` sensor pixels."""
    for i, f in enumerate(frames):
        side = ((start + i) // every) % 2
        check.frame(f["points"], f["level"], (step * side, 0.0))


class RealFramesTest(unittest.TestCase):
    def test_stars_move_together_after_a_real_dither(self):
        s = FRAMES["stars"]                      # IMG_1200-1209, dithered before 1202, 1205 and 1208
        for i in range(1, len(s)):
            n = moved_together(s[i - 1]["points"], s[i]["points"], 30)
            if i in (2, 5, 8):                   # between dithers a few may move too, as the sky drifts
                self.assertGreaterEqual(n, 2 * MIN_MOVED, i)

    def test_nothing_moves_with_the_cap_on(self):
        for name in ("cap_300s", "cap_60s", "cap_1s"):
            f = FRAMES[name]
            for a, b in zip(f, f[1:]):
                self.assertLess(moved_together(a["points"], b["points"], 50), MIN_MOVED, name)

    def test_cap_on_pauses_after_two_dithers(self):
        for name in ("cap_300s", "cap_60s", "cap_1s"):
            c = DitherCheck()
            feed(c, FRAMES[name][:2])
            self.assertTrue(c.wanted(), name)
            feed(c, FRAMES[name][2:3])
            self.assertFalse(c.wanted(), name)

    def test_real_run_never_pauses(self):
        c = DitherCheck()
        pos = 0.0
        for i, f in enumerate(FRAMES["stars"]):
            pos += 8.0 if i in (2, 5, 8) else 0.0
            c.frame(f["points"], f["level"], (pos, 0.0))
            self.assertTrue(c.wanted())
            self.assertEqual(c.misses, 0)

    def test_paused_tries_again_and_picks_up_when_stars_return(self):
        lines = []
        c = DitherCheck(lines.append)
        feed(c, FRAMES["cap_300s"][:3])
        self.assertEqual([c.wanted() for _ in range(10)], [False] * 4 + [True] + [False] * 4 + [True])
        s = FRAMES["stars"]
        c.frame(s[1]["points"], s[1]["level"], (0.0, 0.0))
        c.frame(s[2]["points"], s[2]["level"], (0.0, 6.0))
        self.assertTrue(c.wanted())
        self.assertIn("Stars are back", lines[-1])

    def test_keeps_dithering_when_it_cant_tell(self):
        bright = [{"points": [[100 * i, 50]] * 3, "level": 228.0} for i in range(6)]    # moonlit: 0-9 points
        c = DitherCheck()
        feed(c, bright)
        self.assertTrue(c.wanted())
        c = DitherCheck()
        feed(c, FRAMES["cap_300s"], step=2.0)                                           # moves too small to see
        self.assertTrue(c.wanted())
        c = DitherCheck()
        for i, f in enumerate(FRAMES["cap_300s"]):                                      # a shrunken picture
            c.frame(f["points"], f["level"], (8.0 * (i % 2), 0.0), scale=3.2)
        self.assertTrue(c.wanted())

    def test_one_dither_the_mount_missed_is_forgiven(self):
        s, c = FRAMES["stars"], DitherCheck()
        c.frame(s[3]["points"], s[3]["level"], (0.0, 0.0))
        c.frame(s[4]["points"], s[4]["level"], (8.0, 0.0))        # nothing moved
        self.assertEqual((c.misses, c.wanted()), (1, True))
        c.frame(s[5]["points"], s[5]["level"], (0.0, 0.0))        # this one did
        self.assertEqual(c.misses, 0)

    def test_huge_dithers_stay_cheap(self):
        f = FRAMES["stars"]
        t = time.monotonic()
        moved_together(f[1]["points"], f[2]["points"], 500)
        self.assertLess(time.monotonic() - t, 1.0)


class WholeRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True, tracker=True)

    def tearDown(self):
        self.rig.seq.request_stop()
        self._wait(lambda: not self.rig.seq.busy, 20)
        rigapp.SETTINGS_PATH = self._path
        self.tmp.cleanup()

    def _wait(self, cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def _run(self, stars, frames=8):
        rig = self.rig
        rig.focus.sim_lens.stars = stars
        self.assertIsNone(rig.set_settings({"sub_s": 1, "num_subs": frames, "gap_s": 0.2, "dither_every": 1,
                                            "settle_s": 0, "refocus_pct": 0, "first_frame_check": False,
                                            "max_dither_px": 4, "min_step_px": 4, "guide_rate": 0.9}))      # quick dithers
        self.assertIsNone(rig.command("start"))
        self.assertTrue(self._wait(lambda: not rig.seq.busy, 90))
        self.assertEqual((rig.seq.state, rig.seq.frames_done), ("Done", frames))
        return [l for l in rig.log.lines if "Dither skipped: no stars" in l]

    def test_cap_on_run_stops_dithering(self):
        skipped = self._run(stars=0)
        self.assertGreaterEqual(len(skipped), 3)
        self.assertLessEqual(self.rig.seq.dithers, 4)              # of the 7 that were due

    def test_run_with_stars_makes_every_dither(self):
        self.assertEqual(self._run(stars=60, frames=6), [])
        self.assertEqual(self.rig.seq.dithers, 5)


class MemoryTest(unittest.TestCase):
    def test_calls_are_safe_everywhere(self):
        on_linux = sys.platform.startswith("linux")
        self.assertIn(memory.give_back(), (True, False) if on_linux else (False,))
        self.assertIn(memory.limit_pools(), (True, False) if on_linux else (False,))


if __name__ == "__main__":
    unittest.main()
