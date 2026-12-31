"""Automatic RA in Go to: the mount turns RA over USB (rig.pointing), in simulation and with a fake link.

Run:  cd pi && python3 -m unittest -v tests.test_goto_ra
"""
import time
import unittest

from rig.pointing import PointingSession
from rig.sequencer import Settings
from rig.swmount import FakeStarAdventurer, MountLink, StarAdventurer
from tests.test_goto_dec import FakeMotor, PANEL, wait_for


class FakeLink:
    """Stands in for rig.swmount.MountLink."""

    def __init__(self, fail=None):
        self.moves = []
        self.takeups = []
        self.fail = fail

    def present(self):
        return True

    def position_deg(self):
        return 0.0

    def move_ra(self, degrees, rate=60.0, abort=None, takeup_deg=0.0):
        if self.fail:
            raise RuntimeError(self.fail)
        self.takeups.append(takeup_deg)
        self.moves.append((round(degrees, 3), rate))
        return degrees


def session(dec=True, **settings):
    s = Settings(dec_arcsec_per_step=0.865, goto_ra_motor=True, dec_drive="stepper", **settings)
    logs = []
    ps = PointingSession(None, s, logs.append, sim=True, dec=FakeMotor() if dec else None, ra=FakeLink())
    return ps, logs


def goto(ps):
    assert ps.command("goto", dict(PANEL)) is None
    time.sleep(0.1)
    assert wait_for(lambda: not ps.active, 60), ps.status()


class AutoRaTests(unittest.TestCase):
    def test_both_motors_reach_the_panel_in_one_go_to(self):
        ps, logs = session()
        self.assertTrue(ps.auto_ra and ps.auto_dec)
        goto(ps)
        self.assertTrue(ps.result["on_target"], ps.status())
        ra_moves = [m for m in logs if "RA motor" in m]
        self.assertIn("+1.00°", ra_moves[0])                  # short first move, east
        self.assertIn("backward", ra_moves[0])                # east is backward in the north
        self.assertTrue(ps.ra_checked)
        self.assertTrue(ps.status()["auto_ra"])
        # the next panel: no short check
        ps.sim_ptr = None
        n = len(logs)
        goto(ps)
        self.assertIn("+18.00°", [m for m in logs[n:] if "RA motor" in m][0])

    def test_ra_only_leaves_dec_to_you(self):
        ps, _ = session(dec=False)
        self.assertTrue(ps.auto_ra)
        self.assertFalse(ps.auto_dec)
        goto(ps)
        self.assertEqual(ps.result["advice"][0], "RA: on target")
        self.assertIn("DEC: turn", ps.result["advice"][1])
        self.assertIn("turn Dec by hand", ps.message)

    def test_wrong_way_is_reversed(self):
        ps, logs = session()
        ps.command("goto", dict(PANEL))
        ps.sim_ptr.ra_sign = -1                               # southern hemisphere
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 60))
        self.assertEqual(ps.ra_sign, -1)
        self.assertTrue(any("RA went the wrong way" in m for m in logs))
        self.assertTrue(ps.result["on_target"] or abs(ps.result["ra_deg"]) < 1.5, ps.status())

    def test_southern_site_starts_the_other_way(self):
        ps = PointingSession(None, Settings(goto_ra_motor=True, site_lat=-33.9), lambda m: None, sim=True,
                             ra=FakeLink())
        self.assertEqual(ps.ra_sign, -1)

    def test_wrong_way_twice_hands_ra_back(self):
        ps, logs = session()
        ps.command("goto", dict(PANEL))
        sp = ps.sim_ptr                                       # a fault: RA only ever goes west
        sp.ra_motor = lambda deg: setattr(sp, "ra", (sp.ra - abs(deg)) % 360)
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 60))
        self.assertTrue(ps.ra_manual)
        self.assertFalse(ps.auto_ra)
        moves = [m for m in logs if "RA motor" in m]
        self.assertEqual(len(moves), 2)
        self.assertTrue(all("1.00°" in m for m in moves))

    def test_loose_clutch_hands_ra_back(self):
        ps, _ = session()
        ps.command("goto", dict(PANEL))
        ps.sim_ptr.ra_gain = 0.0
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 60))
        self.assertTrue(ps.ra_manual)
        self.assertIn("RA clutch", ps.message)
        ps.command("goto", dict(PANEL))                      # a new panel tries again
        self.assertTrue(ps.auto_ra)
        wait_for(lambda: not ps.active, 60)

    def test_big_ra_moves_are_left_to_you(self):
        ps, logs = session(goto_ra_max_deg=5.0)
        goto(ps)
        self.assertFalse(any("RA motor" in m for m in logs))
        self.assertIn("more than the mount's 5° limit", ps.message)

    def test_off_by_default_and_needs_a_link(self):
        s = Settings(dec_arcsec_per_step=0.865)
        self.assertFalse(PointingSession(None, s, lambda m: None, sim=True, ra=FakeLink()).auto_ra)
        s.goto_ra_motor = True
        self.assertFalse(PointingSession(None, s, lambda m: None, sim=True).auto_ra)

    def test_real_link_gets_the_mount_direction_and_rate(self):
        link = FakeLink()
        ps = PointingSession(None, Settings(goto_ra_motor=True, goto_ra_rate=40.0), lambda m: None, sim=False,
                             ra=link)
        ps.solve = {"ra": 10.0}
        self.assertTrue(ps._ra_move(2.0))                    # 2° east = backward in the north
        self.assertTrue(ps._ra_move(-3.0))
        self.assertEqual(link.moves, [(-2.0, 40.0), (3.0, 40.0)])
        self.assertEqual(ps._ra_pending, (10.0, -3.0, 0.0))
        self.assertEqual(link.takeups, [0.5, 0.5])

    def test_a_failed_move_hands_ra_back(self):
        ps = PointingSession(None, Settings(goto_ra_motor=True), lambda m: None, sim=False,
                             ra=FakeLink(fail="no mount on USB"))
        ps.solve = {"ra": 10.0}
        self.assertFalse(ps._ra_move(2.0))
        self.assertTrue(ps.ra_manual)
        self.assertIn("Turn RA by hand", ps.message)


class MountLinkMoveRaTest(unittest.TestCase):
    def test_move_then_tracks_at_1x(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        deg = link.move_ra(-0.3, rate=60.0)
        self.assertAlmostEqual(deg, -0.3, delta=0.06)
        st = link.mount.status()
        self.assertTrue(st.running and not st.backward)
        self.assertIn("tracking at 1×", link.text)


class PlayMount(FakeStarAdventurer):
    """A simulated mount with play between the motor and the RA axis: `axis` is what the camera sees."""

    def __init__(self, play_deg=0.3, **kw):
        super().__init__(version=(3, 130), counts_per_rev=12492146, timer_freq=62338, **kw)
        self.play = play_deg * self.cpr / 360.0
        self.axis = self.pos                       # last pressed backward: all the play still to close

    def _advance(self):
        super()._advance()
        self.axis = min(max(self.axis, self.pos - self.play), self.pos)

    def exchange(self, line):
        before = self.pos
        r = super().exchange(line)
        if line[1] == "E":                         # the count is relabelled; nothing turns
            self.axis += self.pos - before
        return r

    def slack_deg(self):
        """What tracking still has to close before the camera moves."""
        self._advance()
        return (self.axis - (self.pos - self.play)) * 360.0 / self.cpr


class RaPlayTest(unittest.TestCase):
    """Go to leaves the RA gears pressed the way they track (play of 0.3°, take-up of 0.5°)."""

    def link(self):
        t = [0.0]
        fake = PlayMount(clock=lambda: t[0])
        link = MountLink(sim=True, log=lambda m: None)
        m = StarAdventurer(fake, allow_moves=True, clock=lambda: t[0],
                           sleep=lambda s: t.__setitem__(0, t[0] + s))
        m.read_info()
        link.mount = m
        return link, fake

    def test_backward_move_without_take_up_leaves_play(self):
        link, fake = self.link()
        link.move_ra(-2.0)
        self.assertGreater(fake.slack_deg(), 0.2)
        self.assertFalse(link.play_taken_up)

    def test_backward_move_with_take_up_ends_pressed_forward(self):
        link, fake = self.link()
        link.take_up_play(0.5)
        self.assertAlmostEqual(fake.slack_deg(), 0.0, places=3)
        a0, p0 = fake.axis, fake.pos
        got = link.move_ra(-2.0, takeup_deg=0.5)
        self.assertAlmostEqual(got, -2.0, delta=0.08)
        self.assertAlmostEqual(fake.slack_deg(), 0.0, places=3)
        self.assertAlmostEqual(fake.axis - a0, fake.pos - p0, delta=2)     # the camera went as far as the motor
        self.assertTrue(link.play_taken_up)
        st = link.mount.status()
        self.assertTrue(st.running and not st.backward)

    def test_take_up_only_when_needed(self):
        link, fake = self.link()
        self.assertAlmostEqual(link.take_up_play(0.5), 0.5, delta=0.06)
        self.assertEqual(link.take_up_play(0.5), 0.0)
        link.move_ra(-1.0, track_after=False)                 # e.g. Park
        self.assertAlmostEqual(link.take_up_play(0.5), 0.5, delta=0.06)

    def test_stop_part_way_doesnt_come_forward(self):
        link, fake = self.link()
        n = [0]

        def abort():
            n[0] += 1
            return n[0] > 5
        self.assertLess(link.move_ra(-20.0, abort=abort, takeup_deg=0.5), 0)
        self.assertFalse(link.play_taken_up)

    def test_go_to_takes_it_up_before_the_first_frame(self):
        link, fake = self.link()
        s = Settings(goto_ra_motor=True, goto_ra_takeup_deg=0.5)
        ps = PointingSession(None, s, lambda m: None, sim=False, ra=link)
        ps.target = dict(PANEL)
        ps._frame = lambda: self.assertAlmostEqual(fake.slack_deg(), 0.0, places=3) or False
        ps._once()
        self.assertTrue(link.play_taken_up)

    def test_no_extra_past_the_wind_up_limit(self):
        link = FakeLink()
        ps = PointingSession(None, Settings(goto_ra_motor=True), lambda m: None, sim=False, ra=link)
        ps._ra_from_home = lambda: -169.8                     # 10° back is within 180°, 10.5° isn't
        self.assertTrue(ps._ra_move(10.0))
        self.assertTrue(ps._ra_move(9.0))
        self.assertEqual(link.takeups, [0.0, 0.5])


class FromHomeTests(unittest.TestCase):
    """31 Dec 2026, on the sky: the first Go to from home (at the pole) reversed RA and lost Dec."""

    def from_pole(self, ps, ra, dec, **ptr):
        self.assertIsNone(ps.command("goto", dict(PANEL)))
        ps.sim_ptr.ra, ps.sim_ptr.dec = ra, dec
        for k, v in ptr.items():
            setattr(ps.sim_ptr, k, v)
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 90), ps.status())

    def test_reaches_the_panel_from_beside_the_pole(self):
        for ra, dec in ((PANEL["ra"] + 118, 89.4), (PANEL["ra"] - 77, 89.3), (PANEL["ra"] + 170, 89.9)):
            with self.subTest(ra=ra, dec=dec):
                ps, logs = session(goto_dec_max_deg=180.0, goto_ra_max_deg=360.0)
                self.from_pole(ps, ra % 360, dec)
                self.assertTrue(ps.result["on_target"], (ps.status(), logs))
                self.assertFalse(any("wrong way" in m or "moved only" in m for m in logs), logs)
                self.assertEqual(ps.ra_sign, 1)
                self.assertTrue(ps.ra_checked and ps.dec_checked)
                motors = [m for m in logs if "motor" in m]
                self.assertIn("Dec motor", motors[0])           # Dec out first, on its own
                first_ra = next(i for i, m in enumerate(motors) if "RA motor" in m)
                self.assertGreaterEqual(first_ra, 1)

    def test_starting_the_far_side_of_the_pole(self):
        ps, logs = session(goto_dec_max_deg=180.0, goto_ra_max_deg=360.0)
        self.from_pole(ps, (PANEL["ra"] + 60) % 360, 85.0, dec_sign=-1)   # "south" first goes over the pole
        self.assertTrue(ps.result["on_target"], (ps.status(), logs))
        self.assertFalse(ps.dec_manual or ps.ra_manual)

    def test_a_dead_dec_motor_at_the_pole_is_still_noticed(self):
        ps, logs = session(goto_dec_max_deg=180.0, goto_ra_max_deg=360.0)
        self.from_pole(ps, 100.0, 89.4, dec_gain=0.0)
        self.assertTrue(ps.dec_manual)
        self.assertTrue(any("Dec moved only" in m for m in logs), logs)
        self.assertFalse(any("RA motor" in m for m in logs), logs)        # RA never set off on a pole reading

    def test_southern_ra_is_still_noticed_from_the_pole(self):
        ps, logs = session(goto_dec_max_deg=180.0, goto_ra_max_deg=360.0)
        self.from_pole(ps, 100.0, 89.4, ra_sign=-1)
        self.assertEqual(ps.ra_sign, -1)
        self.assertTrue(any("RA went the wrong way" in m for m in logs), logs)

    def test_the_page_counts_down(self):
        ps, _ = session(goto_dec_max_deg=180.0, goto_ra_max_deg=360.0)
        ps.state, ps.message, ps._move_ends = "moving", "Mount: RA 117.4° east (390 s).", time.monotonic() + 40
        self.assertRegex(ps.status()["message"], r"(39|40) s to go\.$")
        ps.state = "pointed"
        self.assertNotIn("to go", ps.status()["message"])


if __name__ == "__main__":
    unittest.main()
