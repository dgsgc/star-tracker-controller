"""Tests for Star Adventurer RA control over serial (rig/swmount.py), against the simulated motor controller.

Run:  cd pi && python3 -m unittest -v tests.test_swmount
"""
import unittest

from rig.swmount import (FakeStarAdventurer, HOME_COUNTS, MountError, MovesNotAllowed, SIDEREAL_ARCSEC_S,
                         StarAdventurer, Status, dec24, enc24)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def make(allow_moves=True, **fake_kw):
    c = Clock()
    fake = FakeStarAdventurer(clock=c, **fake_kw)
    return StarAdventurer(fake, allow_moves=allow_moves, clock=c, sleep=c.sleep), fake, c


class EncodingTest(unittest.TestCase):
    def test_low_byte_first(self):
        self.assertEqual(enc24(0x123456), "563412")
        self.assertEqual(dec24("563412"), 0x123456)
        self.assertEqual(dec24(enc24(HOME_COUNTS)), HOME_COUNTS)

    def test_status_hex_digits(self):
        st = Status.parse("B11")   # B = 1011: slew, backward, not high speed (bit 2 clear), plus bit 3
        self.assertTrue(st.slew and st.backward and st.running and st.initialised)
        self.assertFalse(st.high_speed)
        st = Status.parse("400")
        self.assertTrue(st.high_speed)
        self.assertFalse(st.slew or st.running or st.initialised)


class ReadOnlyTest(unittest.TestCase):
    def test_info(self):
        m, fake, _ = make(allow_moves=False)
        info = m.read_info()
        self.assertEqual(info.version, "3.11")
        self.assertEqual(info.mount_code, 0x0A)
        self.assertEqual(info.counts_per_rev, 2592000)
        self.assertAlmostEqual(info.arcsec_per_count, 0.5)
        self.assertEqual(m.position(), 0)
        self.assertFalse(m.status().running)

    def test_moves_refused_when_not_allowed(self):
        m, fake, _ = make(allow_moves=False)
        for call in (m.stop, lambda: m.track(1.0), lambda: m.slew_by(1.0)):
            with self.assertRaises(MovesNotAllowed):
                call()
        self.assertFalse(any(cmd[1] in "GIJKL" for cmd in fake.log))

    def test_error_reply(self):
        m, _, _ = make(refuse={"a"})
        with self.assertRaises(MountError):
            m.read_info()

    def test_silent_port(self):
        m, _, _ = make(mute=True)
        with self.assertRaises(MountError):
            m.read_info()


class MoveTest(unittest.TestCase):
    def test_sidereal_period(self):
        m, _, _ = make()
        period, high = m.period_for(1.0)
        self.assertFalse(high)
        self.assertEqual(period, round(64935 * 86164.098903691 / 2592000))

    def test_track_forward_and_backward(self):
        m, fake, c = make()
        m.track(1.0, check_s=60)
        self.assertAlmostEqual(m.check_rate(1.0, False, 60), 1.0, delta=0.05)
        m.track(0.5, backward=True)
        self.assertAlmostEqual(m.check_rate(0.5, True, 60), -0.5, delta=0.05)
        self.assertIn(":K1", fake.log)          # stopped before changing direction

    def test_stop(self):
        m, fake, c = make()
        m.track(1.0)
        st = m.stop()
        self.assertFalse(st.running)
        p = m.position()
        c.sleep(600)
        self.assertEqual(m.position(), p)        # no drift once stopped

    def test_start_not_obeyed_is_caught(self):
        m, _, _ = make(ignore_start=True)
        with self.assertRaises(MountError):
            m.track(1.0)

    def test_wrong_speed_is_caught(self):
        m, fake, _ = make()
        m.track(1.0)
        fake.period *= 2                          # the mount runs at half speed
        with self.assertRaises(MountError):
            m.check_rate(1.0, False, 60)

    def test_slew_by_then_resume(self):
        m, fake, c = make()
        m.track(1.0)
        moved = m.slew_by(13.5, rate=12.0)
        deg = moved * 360.0 / 2592000
        self.assertAlmostEqual(deg, 13.5, delta=0.05)
        st = m.status()
        self.assertTrue(st.running and not st.backward)
        self.assertAlmostEqual(m.check_rate(1.0, False, 30), 1.0, delta=0.05)

    def test_slew_back(self):
        m, _, _ = make()
        moved = m.slew_by(-5.0, rate=12.0, resume_rate=None)
        self.assertAlmostEqual(moved * 360.0 / 2592000, -5.0, delta=0.05)
        self.assertFalse(m.status().running)

    def test_slew_time_at_12x(self):
        m, _, c = make()
        t0 = c()
        m.slew_by(13.5, rate=12.0, resume_rate=None)
        minutes = (c() - t0) / 60
        expect = 13.5 * 3600 / (12 * SIDEREAL_ARCSEC_S) / 60     # about 4.5 min
        self.assertAlmostEqual(minutes, expect, delta=0.3)


class FastMoveTest(unittest.TestCase):
    """fast_by and backward moves: normal slew mode, stopped by us on the count, count kept above the mount's zero
    (Advanced firmware 3.130, bench 16 Dec 2026)."""
    CPR = 12492146

    def mk(self, timer=62338, **kw):
        return make(version=(3, 0x82), mount_code=0x07, counts_per_rev=self.CPR, timer_freq=timer,
                    high_speed_ratio=32, **kw)

    def deg(self, counts):
        return counts * 360.0 / self.CPR

    def test_forward_and_back_at_60x(self):
        m, fake, c = self.mk()
        t0 = c()
        self.assertAlmostEqual(self.deg(m.fast_by(5.0)), 5.0, delta=0.06)
        self.assertLess(c() - t0, 5.0 / 0.25 + 10)              # 0.25°/s at 60× plus the settles
        self.assertAlmostEqual(self.deg(m.fast_by(-5.0)), -5.0, delta=0.06)
        self.assertFalse(m.status().running)
        self.assertIn(":G110", fake.log)
        self.assertIn(":G111", fake.log)
        self.assertAlmostEqual(self.deg(m.position()), 0.0, delta=0.12)

    def test_backward_from_power_up_lifts_the_count(self):
        m, fake, _ = self.mk()                                  # the real mount won't go below its zero
        moved = self.deg(m.fast_by(-3.0))
        self.assertAlmostEqual(moved, -3.0, delta=0.06)
        self.assertTrue(any(x.startswith(":E1") for x in fake.log))
        self.assertAlmostEqual(self.deg(m.position()), -3.0, delta=0.06)       # position() stays continuous
        self.assertGreater(self.deg(m.raw_position()), 80)                      # the mount's own count is high

    def test_without_the_lift_the_mount_stops_at_zero(self):
        m, fake, _ = self.mk()
        m.count_floor_deg = -1e9                                # never lift
        with self.assertRaises(MountError):
            m.fast_by(-3.0, max_starts=3)
        self.assertGreater(self.deg(m.position()), -0.1)

    def test_count_not_lifted_when_already_high(self):
        m, fake, _ = self.mk()
        m.fast_by(20.0)
        fake.log.clear()
        m.fast_by(-2.0)
        self.assertFalse(any(x.startswith(":E1") for x in fake.log))

    def test_dropped_starts_are_restarted_same_way(self):
        m, fake, _ = self.mk(drop_starts=4)
        moved = self.deg(m.fast_by(-2.0))
        self.assertAlmostEqual(moved, -2.0, delta=0.06)
        self.assertEqual(sum(1 for x in fake.log if x == ":J1"), 5)

    def test_direction_not_taken_raises(self):
        m, fake, _ = self.mk(ignore_direction=100)
        with self.assertRaises(MountError):
            m.fast_by(-1.0)
        self.assertFalse(m.status().running)

    def test_rate_capped_on_standard_firmware(self):
        m, _, _ = self.mk(timer=3480)
        self.assertAlmostEqual(m.max_low_rate(), 12.0, delta=0.1)
        self.assertAlmostEqual(self.mk()[0].max_low_rate(), 215, delta=2)

    def test_abort(self):
        m, fake, c = self.mk()
        t_stop = c() + 8
        moved = self.deg(m.fast_by(10.0, abort=lambda: c() > t_stop))
        self.assertLess(moved, 5.0)
        self.assertFalse(m.status().running)

    def test_backward_tracking_lifts_the_count(self):
        m, fake, _ = self.mk()
        m.track(1.0, backward=True)
        self.assertTrue(m.status().running and m.status().backward)
        self.assertTrue(any(x.startswith(":E1") for x in fake.log))

    def test_refused_when_moves_not_allowed(self):
        m, _, _ = self.mk(allow_moves=False)
        with self.assertRaises(Exception):
            m.fast_by(1.0)


class BenchQuirksTest(unittest.TestCase):
    """What the real mount did on the bench (15 Dec 2026)."""

    def test_dropped_start_is_retried(self):
        m, fake, _ = make(drop_starts=1)
        m.track(1.0, backward=True)
        self.assertTrue(m.status().running)
        self.assertEqual(sum(1 for c in fake.log if c == ":J1"), 2)

    def test_gives_up_after_eight_drops(self):
        m, _, _ = make(drop_starts=10)
        with self.assertRaises(MountError):
            m.track(1.0)

    def test_speed_change_without_stopping(self):
        m, fake, _ = make()
        m.track(1.0)
        n_k = fake.log.count(":K1")
        m.track(0.5)
        self.assertEqual(fake.log.count(":K1"), n_k)
        self.assertAlmostEqual(m.check_rate(0.5, False, 60), 0.5, delta=0.05)

    def test_slew_forward_resumes_without_stopping(self):
        m, fake, _ = make()
        m.track(1.0)
        n_k = fake.log.count(":K1")
        m.slew_by(2.0, rate=12.0)
        self.assertEqual(fake.log.count(":K1"), n_k)
        self.assertTrue(m.status().running)

    def test_twelve_x_is_normal_mode_on_the_star_adventurer(self):
        c = Clock()
        fake = FakeStarAdventurer(clock=c, version=(3, 6), mount_code=0x07, counts_per_rev=12492146,
                                  timer_freq=3480, high_speed_ratio=32)
        m = StarAdventurer(fake, allow_moves=True, clock=c, sleep=c.sleep)
        self.assertEqual(m.period_for(1.0), (24, False))
        self.assertEqual(m.period_for(12.0), (2, False))
        self.assertEqual(m.period_for(0.5), (48, False))


class MountLinkTest(unittest.TestCase):
    """The rig's link (simulated mount) and the run-end option."""

    def wait_idle(self, link, timeout=20):
        import time
        end = time.monotonic() + timeout
        while link.busy and time.monotonic() < end:
            time.sleep(0.05)
        self.assertFalse(link.busy)

    def test_stop_and_track(self):
        from rig.swmount import MountLink
        lines = []
        link = MountLink(sim=True, log=lines.append)
        self.assertIsNone(link.track(1.0))
        self.wait_idle(link)
        self.assertIn("tracking at 1", link.text)
        self.assertTrue(link.mount.status().running)
        self.assertIsNone(link.stop_tracking())
        self.wait_idle(link)
        self.assertIn("tracking stopped", link.text)
        self.assertFalse(link.mount.status().running)

    def test_ensure_tracking_starts_a_stopped_mount(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        link.stop_tracking()
        self.wait_idle(link)
        self.assertFalse(link.mount.status().running)
        msg, err = link.ensure_tracking()
        self.assertIsNone(err)
        self.assertIn("started it", msg)
        st = link.mount.status()
        self.assertTrue(st.running and not st.backward)

    def test_ensure_tracking_leaves_a_tracking_mount_alone(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        msg, err = link.ensure_tracking()            # the simulated mount tracks from power-on (switch on N)
        self.assertEqual((msg, err), (None, None))
        self.assertFalse(any(x == ":K1" for x in link.mount.port.log))

    def test_ensure_tracking_without_a_mount(self):
        from rig.swmount import MountLink
        link = MountLink(sim=False, log=lambda m: None)
        link.PORTS = ("/nonexistent/ttyUSB*",)
        self.assertEqual(link.ensure_tracking(), (None, None))

    def test_ensure_tracking_reports_a_mount_that_wont_start(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        link.stop_tracking()
        self.wait_idle(link)
        link.mount.port.ignore_start = True
        msg, err = link.ensure_tracking()
        self.assertIsNone(msg)
        self.assertIn("couldn't be started", err)

    def test_no_mount_on_usb(self):
        from rig.swmount import MountLink
        link = MountLink(sim=False, log=lambda m: None)
        link.PORTS = ("/nonexistent/ttyUSB*",)
        link.stop_tracking()
        self.wait_idle(link)
        self.assertIn("no mount on USB", link.text)

    def test_run_end_stops_tracking_only_when_asked(self):
        import tempfile
        from unittest import mock
        from rig import app as rigapp
        from rig.sequencer import State
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rigapp, "SETTINGS_PATH", __import__("pathlib").Path(d) / "s.json"):
            (__import__("pathlib").Path(d) / "s.json").write_text('{"mount_usb": true}')
            rig = rigapp.Rig(sim=True)
            rig.mount.track(1.0)
            self.wait_idle(rig.mount)
            rig._run_finished(State.DONE)                  # option off: keeps tracking
            self.wait_idle(rig.mount)
            self.assertTrue(rig.mount.mount.status().running)
            rig.settings.mount_stop_at_end = True
            rig._run_finished(State.STOPPED)                # stopped by hand: keeps tracking
            self.wait_idle(rig.mount)
            self.assertTrue(rig.mount.mount.status().running)
            rig._run_finished(State.DONE)
            self.wait_idle(rig.mount)
            self.assertFalse(rig.mount.mount.status().running)


def bench_mount(**kw):
    c = Clock()
    fake = FakeStarAdventurer(clock=c, version=(3, 6), mount_code=0x07, counts_per_rev=12492146, timer_freq=3480,
                              high_speed_ratio=32, **kw)
    return StarAdventurer(fake, allow_moves=True, clock=c, sleep=c.sleep), fake, c


class UsbDitherTest(unittest.TestCase):
    """RA dithers over USB: a speed change while tracking, measured on the mount's position."""

    def offset_now(self, m, fake, c, p0, t0):
        base = fake.timer / 24
        return ((fake.pos - HOME_COUNTS - p0) - base * (c() - t0)) * m.info.arcsec_per_count

    def test_ahead_and_behind(self):
        for want in (30.0, -30.0, 4.0, -120.0):
            m, fake, c = bench_mount(tracking=True)
            m.read_info()
            p0, t0 = m.position(), c()
            made = m.offset_by(want, 0.5)
            self.assertAlmostEqual(made, want, delta=0.6)
            self.assertAlmostEqual(self.offset_now(m, fake, c, p0, t0), want, delta=1.0)
            self.assertEqual(fake.period, 24)                   # back at 1×
            self.assertTrue(fake.running and not fake.backward)
            self.assertNotIn(":K1", fake.log)                   # never stops the motor
            self.assertNotIn(":J1", fake.log)

    def test_needs_tracking(self):
        m, _, _ = bench_mount()
        with self.assertRaises(MountError):
            m.offset_by(20, 0.5)

    def test_abort_goes_back_to_1x(self):
        m, fake, c = bench_mount(tracking=True)
        t_abort = c() + 1.0
        made = m.offset_by(60, 0.5, abort=lambda: c() > t_abort)
        self.assertLess(made, 20)
        self.assertEqual(fake.period, 24)

    def test_back_to_1x_after_an_error(self):
        m, fake, c = bench_mount(tracking=True)
        m.read_info()
        real = fake.exchange
        calls = {"j": 0}

        def flaky(line):
            if line.startswith(":j"):
                calls["j"] += 1
                if calls["j"] == 3:
                    return "!0\r"
            return real(line)
        fake.exchange = flaky
        m.port = fake
        with self.assertRaises(MountError):
            m.offset_by(60, 0.5)
        self.assertEqual(fake.period, 24)


class RaGuideTest(unittest.TestCase):
    """The choice between USB and ST-4 for dithers."""

    class FakeSt4:
        max_pulse_ms, inhibited, pulsing = 30000, False, False

        def __init__(self):
            self.pulses = []

        def pulse(self, ra_plus, ms):
            self.pulses.append((ra_plus, ms))
            return "OK"

        def wait(self, timeout=None):
            return True

        def stop(self):
            pass

        def set_inhibit(self, on):
            self.inhibited = on

    def guide(self, use_usb, present=True):
        from rig.sequencer import Settings
        from rig.swmount import MountLink, RaGuide
        st4 = self.FakeSt4()
        link = MountLink(sim=present, log=lambda m: None)
        if not present:
            link.PORTS = ("/nonexistent/ttyUSB*",)
        s = Settings()
        lines = []
        return RaGuide(st4, link, use_usb=lambda: use_usb, settings=lambda: s, log=lines.append), st4, link, lines

    def test_st4_when_off(self):
        g, st4, _, _ = self.guide(False)
        g.pulse(True, 500)
        self.assertEqual(st4.pulses, [(True, 500)])

    def test_st4_when_no_mount(self):
        g, st4, _, lines = self.guide(True, present=False)
        g.pulse(False, 500)
        self.assertEqual(st4.pulses, [(False, 500)])
        self.assertTrue(any("using ST-4" in l for l in lines))

    def test_usb_when_on(self):
        g, st4, link, _ = self.guide(True)
        link.mount = None
        self.assertEqual(g.pulse(True, 300), "OK")          # 300 ms at 0.5× sidereal = 2.26"
        self.assertTrue(g.wait(20))
        self.assertEqual(st4.pulses, [])
        self.assertEqual(g.last_error, "")
        self.assertAlmostEqual(g.last_usb_arcsec, 0.3 * 0.5 * SIDEREAL_ARCSEC_S, delta=0.6)

    def test_refused_while_inhibited(self):
        g, st4, _, _ = self.guide(True)
        g.set_inhibit(True)
        self.assertNotEqual(g.pulse(True, 300), "OK")


class OptInTest(unittest.TestCase):
    """Other trackers: with Star Adventurer on USB off (the default) the rig never talks to a USB-serial port."""

    def test_off_means_no_mount(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None, enabled=lambda: False)
        self.assertFalse(link.present())
        self.assertEqual(link.ensure_tracking(), (None, None))
        self.assertIsNone(link.ensure_stopped())
        self.assertIsNone(link.position_deg())
        with self.assertRaises(MountError):
            link.move_ra(1.0)
        self.assertIsNone(link.mount)

    def test_off_by_default_in_the_rig(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from rig import app as rigapp
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rigapp, "SETTINGS_PATH", Path(d) / "s.json"):
            rig = rigapp.Rig(sim=True)
            self.assertFalse(rig.settings.mount_usb)
            self.assertFalse(rig.mount.present())
            self.assertFalse(rig.pointing.auto_ra)
            self.assertIn("Star Adventurer on USB", rig.command("mount_stop"))

    def test_standard_firmware_refuses_moves(self):
        from rig.swmount import MountLink
        link = MountLink(sim=True, log=lambda m: None)
        fake = FakeStarAdventurer(version=(3, 6), mount_code=0x07, counts_per_rev=12492146, timer_freq=3480,
                                  high_speed_ratio=32, tracking=True)
        link.mount = StarAdventurer(fake, allow_moves=True)
        link.mount.read_info()
        with self.assertRaises(MountError) as e:
            link.move_ra(2.0)
        self.assertIn("Advanced firmware", str(e.exception))
        self.assertTrue(link.mount.status().running)        # left as it was: still tracking


if __name__ == "__main__":
    unittest.main()
