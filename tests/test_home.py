"""Home, wind-up guards, Park and the horizon guard (rig.home, rig.pointing), and the mount count fitting each move.

Run:  cd pi && python3 -m unittest -v tests.test_home
"""
import tempfile
import time
import unittest
from pathlib import Path

from rig.home import Home
from rig.pointing import PointingSession
from rig.sequencer import Settings
from tests.test_goto_dec import FakeMotor, PANEL, wait_for
from tests.test_goto_ra import FakeLink


class HomeFileTest(unittest.TestCase):
    def test_dec_and_ra_home_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "home.json"
            h = Home(p, arcsec_per_step=lambda: 0.865)
            h.dec_moved(4162)                           # about +1°
            h.set_here(10.0)                            # home here
            self.assertEqual(h.dec_half_steps, 0)
            h.dec_moved(4162 + 8324)                    # +2° from home
            h.shift_changed(1234)
            h2 = Home(p, arcsec_per_step=lambda: 0.865)  # the rig restarts: the motor's own count is 0 again
            self.assertAlmostEqual(h2.dec_deg(), 2.0, places=2)
            self.assertEqual(h2.ra_deg(25.0), 15.0)
            self.assertEqual(h2.ra_shift, 1234)
            h2.mount_fresh()                            # the mount was switched off and on
            self.assertEqual(h2.ra_deg(3.0), 3.0)
            self.assertEqual(h2.ra_shift, 0)


def session(**kw):
    s = Settings(dec_arcsec_per_step=0.865, goto_ra_motor=True, dec_drive="stepper", **kw)
    logs = []
    home = Home(None, arcsec_per_step=lambda: 0.865)
    ps = PointingSession(None, s, logs.append, sim=True, dec=FakeMotor(), ra=FakeLink(), home=home)
    return ps, logs, home


def goto(ps, panel=PANEL):
    assert ps.command("goto", dict(panel)) is None
    time.sleep(0.1)
    assert wait_for(lambda: not ps.active, 60), ps.status()


class GuardTest(unittest.TestCase):
    def test_ra_goes_the_long_way_round_rather_than_wind_up(self):
        ps, logs, _ = session(goto_ra_max_deg=360.0)    # the default (30°) leaves big RA moves to you
        ps.sim_ra_home = -170.0                         # already wound 170° backward
        goto(ps)
        self.assertTrue(any("long way round" in m for m in logs))
        self.assertLessEqual(abs(ps.sim_ra_home), 180.0)

    def test_dec_wont_wind_past_180(self):
        ps, logs, home = session()
        home.dec_moved(int(179.5 * 3600 / 0.865))
        goto(ps)
        self.assertFalse(any("Dec motor" in m for m in logs))
        self.assertIn("more than 180° from home", ps.message)

    def test_park_undoes_every_move(self):
        ps, logs, home = session()
        goto(ps)
        self.assertNotEqual(home.dec_half_steps, 0)
        self.assertNotEqual(ps.sim_ra_home, 0.0)
        self.assertIsNone(ps.command("park"))
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active, 30))
        self.assertEqual(home.dec_half_steps, 0)
        self.assertEqual(ps.sim_ra_home, 0.0)
        self.assertIn("Parked", ps.message)

    def test_set_home(self):
        ps, _, home = session()
        goto(ps)
        self.assertIsNone(ps.command("sethome"))
        self.assertEqual(home.dec_half_steps, 0)
        self.assertEqual(ps.sim_ra_home, 0.0)

    def test_targets_below_the_horizon_are_refused(self):
        ps, _, _ = session(site_lat=52.5, site_lon=-1.9)
        err = ps.command("goto", {"plan_id": "x", "index": 0, "name": "Deep south", "ra": 100.0, "dec": -80.0})
        self.assertIn("below the 15° limit", err)
        self.assertFalse(ps.active)

    def test_horizon_guard_only_with_motors(self):
        s = Settings(site_lat=52.5, site_lon=-1.9, goto_dec_motor=False)
        ps = PointingSession(None, s, lambda m: None, sim=True)
        self.assertIsNone(ps._too_low({"name": "x", "ra": 100.0, "dec": -80.0}))


class CountFitTest(unittest.TestCase):
    def mk(self):
        from tests.test_swmount import make
        m, _, _ = make(version=(3, 0x82), mount_code=0x07, counts_per_rev=12492146, timer_freq=62338,
                    high_speed_ratio=32)
        return m

    def test_a_long_forward_move_from_a_high_count_recentres_it(self):
        from rig.swmount import HOME_COUNTS, enc24
        m = self.mk()
        per = 12492146 / 360
        m.read_info()
        m.ask("E", enc24(HOME_COUNTS + round(200 * per)))     # count near the top
        before = m.position()
        self.assertTrue(m.fit_count(50.0))
        raw = m.raw_position() / per
        self.assertAlmostEqual(raw, 120 - 25, delta=0.1)    # centred: 95° .. 145°
        self.assertEqual(m.position(), before)               # position() is continuous

    def test_moves_that_fit_leave_the_count_alone(self):
        from rig.swmount import HOME_COUNTS, enc24
        m = self.mk()
        m.read_info()
        m.ask("E", enc24(HOME_COUNTS + round(100 * 12492146 / 360)))
        self.assertFalse(m.fit_count(-50.0))
        self.assertFalse(m.fit_count(100.0))

    def test_too_long_for_one_move(self):
        from rig.swmount import MountError
        m = self.mk()
        m.read_info()
        with self.assertRaises(MountError):
            m.fit_count(250.0)


if __name__ == "__main__":
    unittest.main()


class ParkAtEndTest(unittest.TestCase):
    def rig(self, d):
        from unittest import mock
        from rig import app as rigapp
        p = mock.patch.object(rigapp, "SETTINGS_PATH", Path(d) / "s.json")
        p.start()
        self.addCleanup(p.stop)
        (Path(d) / "s.json").write_text('{"mount_usb": true, "dec_drive": "stepper"}')   # Star Adventurer on USB, DEC stepper
        r = rigapp.Rig(sim=True)
        r.settings.park_at_end = True
        logs = []
        r.log = logs.append
        return r, logs

    def test_parks_after_a_single_run(self):
        from rig.sequencer import State
        with tempfile.TemporaryDirectory() as d:
            r, logs = self.rig(d)
            r.pointing.sim_ra_home = 25.0
            r._run_finished(State.DONE)
            time.sleep(0.1)
            self.assertTrue(wait_for(lambda: not r.pointing.active, 20))
            self.assertIn("Parked", r.pointing.message)
            self.assertEqual(r.pointing.sim_ra_home, 0.0)
            self.assertTrue(any("parking" in m for m in logs))

    def test_not_while_a_plan_has_panels_left(self):
        from rig.sequencer import State
        with tempfile.TemporaryDirectory() as d:
            r, logs = self.rig(d)
            r._panels_left = lambda: 2
            r._run_finished(State.DONE)
            self.assertFalse(r.pointing.active)
            self.assertTrue(any("2 more panels" in m for m in logs))

    def test_not_when_stopped_by_hand(self):
        from rig.sequencer import State
        with tempfile.TemporaryDirectory() as d:
            r, logs = self.rig(d)
            r._run_finished(State.STOPPED)
            self.assertFalse(r.pointing.active)
            self.assertFalse(any("park" in m.lower() for m in logs))

    def test_park_refused_during_a_run(self):
        with tempfile.TemporaryDirectory() as d:
            r, _ = self.rig(d)
            from unittest import mock
            with mock.patch.object(type(r.seq), "busy", new_callable=mock.PropertyMock, return_value=True):
                self.assertIn("A run is going", r.point({"c": "park"}))


class RunWholePlanTest(unittest.TestCase):
    def rig(self, d, panels=2):
        from unittest import mock
        from rig import app as rigapp
        from rig.plans import PlanStore
        for target, value in ((rigapp, "SETTINGS_PATH"),):
            p = mock.patch.object(target, value, Path(d) / "s.json")
            p.start()
            self.addCleanup(p.stop)
        (Path(d) / "s.json").write_text('{"mount_usb": true, "dec_drive": "stepper"}')   # Star Adventurer on USB, DEC stepper
        r = rigapp.Rig(sim=True)
        r.plans = PlanStore(Path(d) / "plans.json")
        r.plans.plans = [{"id": "m1", "name": "Mosaic", "angle": None, "exposure": {"exposure": 1, "count": 2},
                          "panels": [{"name": f"P{i + 1}", "ra": 300.0 + 3 * i, "dec": 40.0, "frames": 0,
                                      "done": False} for i in range(panels)]}]
        r.plans.active = "m1"
        r.settings.dec_arcsec_per_step = 0.865
        r.settings.goto_ra_motor = True
        r.settings.gap_s, r.settings.pre_delay_s, r.settings.dither_every = 0, 0, 0
        r.settings.first_frame_check = False
        r.settings.park_at_end = True
        logs = []
        r.log = logs.append
        return r, logs

    def test_every_panel_then_park(self):
        with tempfile.TemporaryDirectory() as d:
            r, logs = self.rig(d)
            self.assertIsNone(r.point({"c": "runplan"}))
            self.assertTrue(wait_for(lambda: not r.plan_run["active"], 240), r.plan_run)
            self.assertEqual(r.plan_run["message"], "Plan done", logs[-15:])
            self.assertTrue(all(x["done"] for x in r.plans.get("m1")["panels"]))
            self.assertTrue(wait_for(lambda: not r.pointing.active, 30))
            self.assertIn("Parked", r.pointing.message)
            self.assertEqual(r.pointing.sim_ra_home, 0.0)

    def test_stop_ends_the_plan(self):
        with tempfile.TemporaryDirectory() as d:
            r, logs = self.rig(d, panels=3)
            r.point({"c": "runplan"})
            self.assertTrue(wait_for(lambda: r.seq.busy, 120))
            r.command("stop")
            self.assertTrue(wait_for(lambda: not r.plan_run["active"], 60))
            self.assertIn("stopped", r.plan_run["message"].lower())
            self.assertFalse(r.plans.get("m1")["panels"][2]["done"])

    def test_needs_the_motors(self):
        with tempfile.TemporaryDirectory() as d:
            r, _ = self.rig(d)
            r.settings.goto_ra_motor = False
            self.assertIn("RA and DEC by motor", r.point({"c": "runplan"}))


class WindUpDuringRunTest(unittest.TestCase):
    def test_tracking_near_the_limit_ends_the_run_and_parks(self):
        from unittest import mock
        from rig import app as rigapp
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rigapp, "SETTINGS_PATH", Path(d) / "s.json"):
            (Path(d) / "s.json").write_text('{"mount_usb": true, "dec_drive": "stepper"}')   # Star Adventurer on USB, DEC stepper
            r = rigapp.Rig(sim=True)
            r.sim = False                                 # run the check as on the real rig
            r.mount.present = lambda: True
            r.mount.position_deg = lambda: 178.0
            r.home.ra_home_deg = 0.0
            stopped = []
            r.seq.request_stop = lambda: stopped.append(1)
            parks = []
            r.pointing.command = lambda c, t=None: parks.append(c)
            r._check_wind_up()
            self.assertEqual(stopped, [1])
            r._run_finished(rigapp.State.STOPPED)
            self.assertEqual(parks, ["park"])
            r.mount.position_deg = lambda: 120.0
            r._check_wind_up()
            self.assertEqual(stopped, [1])                # well inside: nothing


class ModeDialAtStartTest(unittest.TestCase):
    def test_start_names_the_mode_dial_first(self):
        from unittest import mock
        from rig import app as rigapp
        msg = "Mode dial is on Tv: turn it to B (or to M on cameras with no B on the dial)"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rigapp, "SETTINGS_PATH", Path(d) / "s.json"):
            r = rigapp.Rig(sim=True)
            r.sim = False
            r.camera.connected = True
            r.camera.describe = lambda: {"warnings": [msg]}
            r.camera.ensure = mock.Mock(side_effect=AssertionError("ISO/aperture set before the dial check"))
            self.assertEqual(r.command("start"), msg)
