"""Finding the tracker on USB by itself, and running the camera only when there isn't one.

Run:  python3 -m unittest -v tests.test_find_tracker
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from rig import app as rigapp
from rig.swmount import FakeStarAdventurer, MountLink


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Port(FakeStarAdventurer):
    """A pretend Star Adventurer on a serial port, remembering everything it was sent."""
    def __init__(self, sent, **kw):
        super().__init__(**{"version": (3, 130), "mount_code": 0x07, "counts_per_rev": 12492146,
                            "timer_freq": 62338, "high_speed_ratio": 32, "tracking": True, **kw})
        self.sent, self.closed = sent, False

    def exchange(self, line):
        self.sent.append(line)
        return super().exchange(line)

    def close(self):
        self.closed = True


class Silent:
    """A USB serial adapter that isn't a tracker."""
    closed = False

    def exchange(self, line):
        return ""

    def close(self):
        self.closed = True


class LookTests(unittest.TestCase):
    def setUp(self):
        self.now, self.ports, self.logs, self.sent, self.opened = 100.0, {}, [], [], []
        self.link = MountLink(sim=False, log=self.logs.append, clock=lambda: self.now)
        self.link._ports = lambda: sorted(self.ports)
        self.link._open = self._open

    def _open(self, path):
        self.opened.append(path)
        return self.ports[path]()

    def test_nothing_plugged_in(self):
        self.assertFalse(self.link.look())
        self.assertFalse(self.link.present())
        self.assertEqual(self.logs, [])

    def test_found_read_only_and_only_asked_once(self):
        self.ports["/dev/ttyUSB0"] = lambda: Port(self.sent)
        self.assertTrue(self.link.look())
        self.assertEqual(self.link.tracker(), {"found": True, "name": "Star Adventurer", "tested": True, "advanced": True})
        self.assertTrue(self.sent)
        self.assertTrue(all(x[1] in "eabg" for x in self.sent), self.sent)     # questions only: nothing moves or is set
        for _ in range(5):
            self.assertFalse(self.link.look())
        self.assertEqual(len(self.opened), 1)

    def test_other_sky_watcher_models_say_not_tested(self):
        self.ports["/dev/ttyUSB0"] = lambda: Port(self.sent, mount_code=0x0C, timer_freq=3480)
        self.link.look()
        t = self.link.tracker()
        self.assertEqual((t["found"], t["tested"], t["advanced"]), (True, False, False))
        self.assertIn("not tested yet", self.logs[-1])

    def test_something_else_is_left_alone_and_asked_less_and_less(self):
        self.ports["/dev/ttyUSB0"] = Silent
        for _ in range(600):                 # half an hour, looking every 3 s
            self.link.look()
            self.now += 3
        self.assertFalse(self.link.present())
        self.assertLess(len(self.opened), 70)
        self.assertEqual(len(self.logs), 1)

    def test_a_tracker_that_answers_late_is_found(self):
        self.ports["/dev/ttyUSB0"] = Silent
        self.link.look()
        self.ports["/dev/ttyUSB0"] = lambda: Port(self.sent)
        self.assertFalse(self.link.look())   # not yet time to ask again
        self.now += 6
        self.assertTrue(self.link.look())

    def test_found_behind_another_adapter(self):
        self.ports = {"/dev/ttyUSB0": Silent, "/dev/ttyUSB1": lambda: Port(self.sent)}
        self.assertTrue(self.link.look())
        self.assertEqual(self.link.port, "/dev/ttyUSB1")
        self.assertIsNotNone(self.link.position_deg())
        self.assertEqual(self.opened[-1], "/dev/ttyUSB1")

    def test_unplugged_and_plugged_in_again(self):
        self.ports["/dev/ttyUSB0"] = lambda: Port(self.sent)
        self.link.look()
        self.link.position_deg()
        self.ports = {}
        self.assertTrue(self.link.look())
        self.assertFalse(self.link.present())
        self.assertIsNone(self.link.mount)
        self.ports["/dev/ttyUSB1"] = lambda: Port(self.sent)
        self.assertTrue(self.link.look())
        self.assertTrue(self.link.present())


    def test_switched_off_with_the_lead_still_in(self):
        """The port can stay when the dial is turned off: silence means it's gone, and it's found again later."""
        port = Port(self.sent)
        self.ports["/dev/ttyUSB0"] = lambda: port
        self.link.look()
        self.link.position_deg()
        port.mute = True
        self.assertIsNone(self.link.position_deg())
        self.assertTrue(self.link.look())
        self.assertFalse(self.link.present())
        self.assertIn("gone", self.logs[-1])
        port.mute = False
        self.now += 31
        self.assertTrue(self.link.look())
        self.assertTrue(self.link.present())

    def test_a_silent_dither_is_noticed(self):
        port = Port(self.sent)
        self.ports["/dev/ttyUSB0"] = lambda: port
        self.link.look()
        self.link.position_deg()
        port.mute = True
        with self.assertRaises(Exception):
            self.link.dither(2.0, 0.5)
        self.assertTrue(self.link.look())
        self.assertFalse(self.link.present())

    def test_one_failed_command_doesnt_lose_the_tracker(self):
        self.ports["/dev/ttyUSB0"] = lambda: Port(self.sent)
        self.link.look()
        n = len(self.logs)
        self.link._drop()
        self.assertFalse(self.link.look())
        self.assertTrue(self.link.present())
        self.assertEqual(len(self.logs), n)


class RigTests(unittest.TestCase):
    def rig(self, tracker):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(rigapp, "SETTINGS_PATH", Path(d.name) / "s.json")
        p.start()
        self.addCleanup(p.stop)
        r = rigapp.Rig(sim=True, tracker=tracker)
        self.assertIsNone(r.set_settings({"sub_s": 1, "num_subs": 3, "gap_s": 0, "settle_s": 0, "dither_every": 1,
                                          "max_dither_px": 1, "min_step_px": 0.2, "first_frame_check": False}))
        r.seq.dither_wanted = None
        return r

    def run_it(self, r):
        self.assertIsNone(r.command("start"))
        self.assertTrue(wait_for(lambda: r.seq.frames_done == 3 and not r.seq.busy, 40))

    def test_camera_only_run_never_dithers(self):
        r = self.rig(False)
        self.run_it(r)
        self.assertEqual((r.seq.state, r.seq.dithers), ("Done", 0))
        self.assertIsNone(r.mount.mount)
        self.assertEqual([lvl for _, _, lvl in r.backend.log if lvl], [])
        self.assertTrue(any("camera only" in m for m in r.log.lines))
        self.assertIn("No tracker", r.command("mount_stop"))
        self.assertFalse(r.pointing.auto_ra)

    def test_with_a_tracker_it_dithers(self):
        r = self.rig(True)
        self.run_it(r)
        self.assertEqual(r.seq.dithers, 2)

    def test_a_missing_tracker_is_reported_until_cleared(self):
        r = self.rig(False)
        self.assertFalse(r.status()["tracker"]["missing"])      # never had one: nothing to report
        r.mount.sim_plugged = True
        r._look_for_tracker()
        self.assertTrue(rigapp.load_settings().tracker_seen)
        self.assertFalse(r.status()["tracker"]["missing"])
        r.mount.sim_plugged = False
        self.assertTrue(r.status()["tracker"]["missing"])
        self.assertIsNone(r.set_settings({"tracker_seen": False}))
        self.assertFalse(r.status()["tracker"]["missing"])

    def test_time_left_ignores_dithers_without_a_tracker(self):
        self.assertLess(self.rig(False).seq.remaining_s(), self.rig(True).seq.remaining_s())

    def test_old_settings_files_still_load(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rigapp, "SETTINGS_PATH", Path(d) / "s.json"):
            (Path(d) / "s.json").write_text('{"st4_outputs": "zero_relay", "dec_drive": "st4", "ra_plus_cal": 7.1, "focal_mm": 85}')
            r = rigapp.Rig(sim=True)
            self.assertEqual((r.settings.dec_drive, r.settings.focal_mm), ("none", 85))


if __name__ == "__main__":
    unittest.main()
