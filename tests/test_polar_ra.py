"""Polar alignment with the RA turn by motor (rig.polar_session), in simulation and with a fake link.

Run:  cd pi && python3 -m unittest -v tests.test_polar_ra
"""
import time
import unittest

from rig.polar_session import PolarSession
from rig.sequencer import Settings
from tests.test_goto_dec import wait_for


class FakeLink:
    def __init__(self, fail=None, running=True):
        self.moves, self.fail, self.running, self.stops = [], fail, running, 0

    def present(self):
        return True

    def ensure_stopped(self):
        if self.running:
            self.running = False
            self.stops += 1
            return "Mount was tracking: stopped it for polar alignment"
        return None

    def move_ra(self, degrees, rate=60.0, abort=None, track_after=True):
        if self.fail:
            raise RuntimeError(self.fail)
        self.moves.append((degrees, rate, track_after))
        return degrees


def settings(**kw):
    return Settings(site_lat=52.5, site_lon=-1.9, **kw)


class PolarRaTests(unittest.TestCase):
    def test_start_does_both_points_by_itself(self):
        logs = []
        ps = PolarSession(None, settings(pa_ra_motor=True), logs.append, sim=True, ra=FakeLink())
        self.assertTrue(ps.auto_ra)
        self.assertIsNone(ps.command("start"))
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 30))
        self.assertEqual(ps.state, "fitted")
        self.assertEqual(len(ps.points), 2)
        self.assertGreater(ps.spread, 15)
        self.assertTrue(any("turning RA +20°" in m for m in logs))
        self.assertTrue(ps.status()["auto_ra"])

    def test_off_keeps_the_hand_turn(self):
        ps = PolarSession(None, settings(), lambda m: None, sim=True, ra=FakeLink())
        self.assertFalse(ps.auto_ra)
        ps.command("start")
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 30))
        self.assertEqual(len(ps.points), 1)
        self.assertIn("turn RA by hand", ps.message)

    def test_real_link_stops_tracking_and_turns_without_tracking_after(self):
        link = FakeLink()
        ps = PolarSession(None, settings(pa_ra_motor=True, pa_ra_turn_deg=-50, goto_ra_rate=40),
                          lambda m: None, sim=False, ra=link)
        ps._capture = lambda: None                    # no camera here: just the mount's part
        ps._start()
        self.assertEqual(link.stops, 1)
        ps._add_point = lambda att=None: None
        ps._turn_then_point()
        self.assertEqual(link.moves, [(-50.0, 40.0, False)])

    def test_a_failed_turn_falls_back_to_the_hand(self):
        ps = PolarSession(None, settings(pa_ra_motor=True), lambda m: None, sim=False,
                          ra=FakeLink(fail="no mount on USB"))
        ps.points = [None]
        ps._turn_then_point()
        self.assertTrue(ps.ra_by_hand)
        self.assertFalse(ps.auto_ra)
        self.assertEqual(ps.state, "waiting")
        self.assertIn("turn RA by hand", ps.message)

    def test_small_turns_are_raised_to_10_degrees(self):
        ps = PolarSession(None, settings(pa_ra_motor=True, pa_ra_turn_deg=-3), lambda m: None, sim=True,
                          ra=FakeLink())
        self.assertEqual(ps._turn_deg(), -10.0)


class OverlapTest(unittest.TestCase):
    def test_frame_1_is_solved_while_the_mount_turns(self):
        from rig.polar_session import SimSky
        events = []
        ps = PolarSession(None, settings(pa_ra_motor=True), lambda m: None, sim=False, ra=None)
        sky = SimSky(ps.site())

        class Link(FakeLink):
            def move_ra(self, degrees, rate=60.0, abort=None, track_after=True):
                events.append("turn start")
                time.sleep(0.6)
                sky.turn_ra(-degrees)
                events.append("turn end")
                return degrees

        ps.ra = Link()

        def solve(shot):
            ps.last_solve = {"file": "f.jpg"}
            events.append("solve")
            time.sleep(0.2)
            return sky.attitude()

        ps._capture = lambda: (b"", None, "f.jpg")
        ps._solve_att = solve
        ps._start()
        self.assertEqual(events[:3], ["turn start", "solve", "turn end"])   # solve 1 during the turn
        self.assertEqual(len(ps.points), 2)
        self.assertEqual(ps.state, "fitted")
        self.assertGreater(ps.spread, 15)

    def test_no_solve_on_frame_1_stops_the_turn(self):
        ps = PolarSession(None, settings(pa_ra_motor=True), lambda m: None, sim=False, ra=None)
        aborted = []

        class Link(FakeLink):
            def move_ra(self, degrees, rate=60.0, abort=None, track_after=True):
                end = time.monotonic() + 5
                while time.monotonic() < end and not abort():
                    time.sleep(0.02)
                aborted.append(abort())
                return 0.0

        ps.ra = Link()
        ps._capture = lambda: (b"", None, "f.jpg")

        def no_solve(shot):
            ps.message = "No plate solve"
            return None

        ps._solve_att = no_solve
        t = time.monotonic()
        ps._start()
        self.assertLess(time.monotonic() - t, 2)
        self.assertEqual(aborted, [True])
        self.assertEqual(ps.state, "idle")
        self.assertIn("No plate solve", ps.message)


class MountLinkPolarTest(unittest.TestCase):
    def test_move_without_tracking_after_and_stop(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        self.assertIn("stopped it", link.ensure_stopped())   # the simulated mount tracks from power-on
        self.assertIsNone(link.ensure_stopped())
        link.move_ra(0.3, rate=60.0, track_after=False)
        self.assertFalse(link.mount.status().running)


if __name__ == "__main__":
    unittest.main()
