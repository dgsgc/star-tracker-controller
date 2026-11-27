"""Unit tests for the rig software. Fake hardware only: nothing moves.

Run (Mac or Pi):  cd pi && python3 -m unittest -v tests.test_rig
"""
import math
import random
import threading
import time
import unittest

from rig.decmotor import DecMotor
from rig.dither import DitherPlanner, Rates, arcsec_per_pixel
from rig.gpio import FakeBackend
from rig.sequencer import Sequencer, Settings, State
from rig.st4 import Result, St4

SCALE_50MM = arcsec_per_pixel(4.3, 50.0)   # 17.7"/px
RA_RATE = 0.5 * 15.04                      # 7.52"/s


# ---------------------------------------------------------------- dither planner
class DitherTests(unittest.TestCase):
    def rates(self, dec=0.0, max_ms=30000):
        return Rates(SCALE_50MM, RA_RATE, RA_RATE, dec_arcsec_per_step=dec, max_pulse_ms=max_ms)

    def test_1d_bounded_and_min_step(self):
        p = DitherPlanner(random.Random(1))
        r = self.rates()
        for _ in range(20000):
            before = p.offset[0]
            plan = p.plan(5.0, 2.0, r)
            self.assertTrue(plan.valid)
            self.assertEqual(plan.dec_steps, 0)
            p.apply(plan)
            self.assertLessEqual(abs(p.offset[0]), 5.0 + 0.01)
            if not plan.clamped:
                self.assertGreaterEqual(abs(p.offset[0] - before), 2.0 - 0.01)
            self.assertEqual(p.offset[1], 0.0)

    def test_2d_bounded_and_min_step(self):
        p = DitherPlanner(random.Random(2))
        r = self.rates(dec=0.5)  # 0.5"/step: fine DEC resolution
        for _ in range(20000):
            before = p.offset
            plan = p.plan(5.0, 2.0, r)
            p.apply(plan)
            self.assertLessEqual(math.hypot(*p.offset), 5.0 + 0.1)
            if not plan.clamped:
                self.assertGreaterEqual(math.dist(p.offset, before), 2.0 - 0.1)

    def test_2d_uses_both_directions(self):
        p = DitherPlanner(random.Random(3))
        r = self.rates(dec=0.5)
        signs = set()
        for _ in range(200):
            plan = p.plan(5.0, 2.0, r)
            p.apply(plan)
            signs.add((plan.ra_plus, plan.dec_steps > 0))
        self.assertEqual(len(signs), 4)

    def test_pulse_capped_and_flagged(self):
        p = DitherPlanner(random.Random(4))
        r = self.rates(max_ms=1000)  # 1 s cap: about 0.4 px at 50 mm
        plan = p.plan(20.0, 10.0, r)
        self.assertTrue(plan.clamped)
        self.assertEqual(plan.pulse_ms, 1000)
        self.assertAlmostEqual(abs(plan.moved_px[0]), 1.0 * RA_RATE / SCALE_50MM, places=3)

    def test_bad_settings_give_no_plan(self):
        p = DitherPlanner(random.Random(5))
        self.assertFalse(p.plan(0, 1, self.rates()).valid)
        self.assertFalse(p.plan(5, 1, Rates(0, RA_RATE, RA_RATE)).valid)
        self.assertFalse(p.plan(5, 1, Rates(SCALE_50MM, 0, RA_RATE)).valid)

    def test_apply_counts_dec_steps_actually_made(self):
        p = DitherPlanner(random.Random(8))
        plan = p.plan(5, 2, self.rates(dec=0.5))
        self.assertNotEqual(plan.dec_steps, 0)
        p.apply(plan, dec_steps_done=plan.dec_steps - 1)   # e.g. full-step drive rounds an odd count
        expected = (plan.dec_steps - 1) * 0.5 / SCALE_50MM
        self.assertAlmostEqual(p.offset[1], expected, places=6)
        p2 = DitherPlanner(random.Random(8))
        plan2 = p2.plan(5, 2, self.rates(dec=0.5))
        p2.apply(plan2, dec_steps_done=0)                    # refused move: DEC offset unchanged
        self.assertEqual(p2.offset[1], 0.0)

    def test_negative_dec_scale_flips_steps(self):
        a = DitherPlanner(random.Random(6)).plan(5, 2, self.rates(dec=0.5))
        b = DitherPlanner(random.Random(6)).plan(5, 2, self.rates(dec=-0.5))
        self.assertEqual(a.dec_steps, -b.dec_steps)


# ---------------------------------------------------------------- ST-4 driver (real timers, short pulses)
class St4Tests(unittest.TestCase):
    def setUp(self):
        self.b = FakeBackend()
        self.st4 = St4(self.b, max_pulse_ms=2000)

    def tearDown(self):
        self.st4.close()

    def test_starts_low(self):
        self.assertEqual(self.b.levels, {17: 0, 27: 0})

    def test_pulse_ends_on_its_own(self):
        self.assertEqual(self.st4.pulse(True, 60), Result.OK)
        self.assertEqual(self.b.levels[17], 1)
        self.assertEqual(self.b.levels[27], 0)
        self.assertTrue(self.st4.wait(1.0))
        self.assertEqual(self.b.levels[17], 0)
        (start, end), = self.b.high_intervals(17)
        self.assertAlmostEqual(end - start, 0.060, delta=0.03)

    def test_refusals(self):
        self.assertEqual(self.st4.pulse(True, 0), Result.ERR_ZERO)
        self.assertEqual(self.st4.pulse(True, 2001), Result.ERR_TOO_LONG)
        self.assertEqual(self.st4.pulse(False, 200), Result.OK)
        self.assertEqual(self.st4.pulse(True, 200), Result.ERR_BUSY)
        self.assertEqual(self.b.levels[17], 0)

    def test_inhibit_stops_and_refuses(self):
        self.st4.pulse(True, 1000)
        self.st4.set_inhibit(True)
        self.assertEqual(self.b.levels[17], 0)
        self.assertFalse(self.st4.pulsing)
        self.assertEqual(self.st4.pulse(True, 100), Result.ERR_INHIBITED)
        self.st4.set_inhibit(False)
        self.assertEqual(self.st4.pulse(True, 50), Result.OK)

    def test_close_leaves_everything_low(self):
        self.st4.pulse(False, 1000)
        self.st4.close()
        self.assertEqual(self.b.levels, {17: 0, 27: 0})
        self.assertEqual(self.st4.pulse(True, 100), Result.ERR_CLOSED)


# ---------------------------------------------------------------- DEC motor
class DecMotorTests(unittest.TestCase):
    def make(self, **kw):
        self.b = FakeBackend()
        return DecMotor(self.b, sleep=lambda s: None, **kw)

    def coils_off(self):
        return all(v == 0 for v in self.b.levels.values())

    def test_move_and_coils_off(self):
        m = self.make()
        self.assertTrue(self.coils_off())
        self.assertEqual(m.move(400), 400)
        self.assertTrue(self.coils_off())
        self.assertEqual(m.position, 400)

    def test_full_step_keeps_two_coils_on(self):
        m = self.make(full_step=True)
        seen = []
        orig = self.b.write

        def spy(pin, level):
            orig(pin, level)
            if pin == m.pins[-1]:
                seen.append(sum(self.b.levels[p] for p in m.pins))
        self.b.write = spy
        m.move(40)
        self.assertTrue(all(n == 2 for n in seen[:-1]))  # last sample is the coils-off write

    def test_backlash_overshoot_ends_in_approach_direction(self):
        m = self.make(backlash_steps=30, backlash_margin=20, approach_dir=1, full_step=False)
        moves = []
        real = m._drive
        m._drive = lambda n: (moves.append(n), real(n))[1]
        self.assertEqual(m.move(-100), -100)
        self.assertEqual(moves, [-150, 50])      # past the target, then back the approach way
        moves.clear()
        self.assertEqual(m.move(100), 100)
        self.assertEqual(moves, [100])           # approach direction: straight there

    def test_inhibit_and_limits(self):
        m = self.make(max_steps=1000)
        m.set_inhibit(True)
        self.assertEqual(m.move(100), 0)
        m.set_inhibit(False)
        self.assertEqual(m.move(1001), 0)
        self.assertEqual(m.move(100), 100)


# ---------------------------------------------------------------- sequencer with fakes and a fake clock
class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.0)


class FakeExposure:
    def __init__(self, req, opened, closed, ok=True, error=""):
        self.requested_s, self.opened, self.closed, self.ok, self.error = req, opened, closed, ok, error
        self.files = [("/DCIM", "IMG_0001.CR2"), ("/DCIM", "IMG_0001.JPG")] if ok else []


class FakeCamera:
    def __init__(self, clock, fail_on=None):
        self.clock, self.fail_on = clock, fail_on
        self.exposures = []   # (open, close)

    def expose(self, seconds, cancel=None, keep_live_view=False):
        t0 = self.clock()
        n = len(self.exposures) + 1
        end = t0 + seconds
        while self.clock.t < end:
            if cancel is not None and cancel.is_set():
                break
            self.clock.sleep(min(0.5, end - self.clock.t))
        self.exposures.append((t0, self.clock()))
        return FakeExposure(seconds, t0, self.clock(), ok=n != self.fail_on, error="no file")


class RecordingSt4:
    """Records pulses on the fake clock; a pulse 'lasts' until wait() advances the clock."""
    max_pulse_ms = 30000

    def __init__(self, clock):
        self.clock, self.inhibited, self.pulses, self._pending = clock, False, [], 0.0

    def set_inhibit(self, on):
        self.inhibited = on

    def pulse(self, plus, ms):
        if self.inhibited:
            return Result.ERR_INHIBITED
        self.pulses.append((self.clock(), plus, ms))
        self._pending = ms / 1000.0
        return Result.OK

    def wait(self, timeout=None):
        self.clock.sleep(self._pending)
        self._pending = 0.0
        return True

    def stop(self):
        pass


class RecordingDec:
    def __init__(self, clock):
        self.clock, self.inhibited, self.moves = clock, False, []

    def set_inhibit(self, on):
        self.inhibited = on

    def move(self, steps):
        if self.inhibited:
            return 0
        self.moves.append((self.clock(), steps))
        return steps

    def stop(self):
        pass


class SequencerTests(unittest.TestCase):
    def make(self, **settings):
        self.clock = FakeClock()
        self.cam = FakeCamera(self.clock, fail_on=settings.pop("fail_on", None))
        self.st4 = RecordingSt4(self.clock)
        self.dec = RecordingDec(self.clock)
        s = Settings(**{"sub_s": 30, "num_subs": 4, "gap_s": 3, "settle_s": 5, "dec_drive": "stepper", "dec_arcsec_per_step": 0.5,
                        "dither_every": 1, **settings})
        return Sequencer(self.cam, self.st4, self.dec, s, DitherPlanner(random.Random(7)),
                         clock=self.clock, sleep=self.clock.sleep)

    def assert_nothing_moves_while_exposing(self, seq):
        guard = seq.s.close_guard_s
        moves = [t for t, *_ in self.st4.pulses] + [t for t, _ in self.dec.moves]
        for t in moves:
            for opened, closed in self.cam.exposures:
                self.assertFalse(opened - 1e-9 <= t < closed + guard - 1e-9,
                                 f"move at {t:.2f} during exposure {opened:.2f}-{closed:.2f} (+guard)")

    def test_full_run(self):
        seq = self.make()
        self.assertEqual(seq.run(), State.DONE)
        self.assertEqual(len(self.cam.exposures), 4)
        self.assertEqual(seq.dithers, 3)                       # none after the last frame
        self.assertEqual(len(self.st4.pulses) + 0, sum(1 for t, p, ms in self.st4.pulses))
        self.assert_nothing_moves_while_exposing(seq)
        self.assertFalse(self.st4.inhibited)
        self.assertFalse(self.dec.inhibited)

    def test_gap_counted_from_shutter_close(self):
        seq = self.make(dither_every=0, gap_s=4)
        seq.run()
        for (o1, c1), (o2, c2) in zip(self.cam.exposures, self.cam.exposures[1:]):
            self.assertGreaterEqual(o2 - c1, 4 - 1e-9)

    def test_dither_every_n(self):
        seq = self.make(num_subs=7, dither_every=3)
        seq.run()
        self.assertEqual(seq.dithers, 2)                       # after frames 3 and 6, not after 7

    def test_failed_exposure_stops_run_safely(self):
        seq = self.make(fail_on=2)
        self.assertEqual(seq.run(), State.ERROR)
        self.assertEqual(seq.frames_done, 1)
        self.assertFalse(self.st4.inhibited)
        self.assertIn("no file", seq.error)

    def test_stop_during_exposure(self):
        seq = self.make(sub_s=100)
        orig = self.cam.expose

        def expose_then_stop(seconds, cancel=None, keep_live_view=False):
            seq.request_stop()                                  # stop arrives mid-exposure
            return orig(seconds, cancel)
        self.cam.expose = expose_then_stop
        self.assertEqual(seq.run(), State.STOPPED)
        (opened, closed), = self.cam.exposures
        self.assertLess(closed - opened, 1.0)                   # shutter closed early
        self.assertEqual(self.st4.pulses, [])

    def test_pause_waits_between_frames(self):
        seq = self.make(num_subs=3)
        orig = self.cam.expose
        calls = {"n": 0}

        def expose(seconds, cancel=None, keep_live_view=False):
            calls["n"] += 1
            if calls["n"] == 1:
                seq.request_pause()
                threading.Timer(0, lambda: None).start()
            r = orig(seconds, cancel)
            return r
        self.cam.expose = expose
        # resume after the clock has run on a while in PAUSED
        real_sleep = self.clock.sleep

        def sleep(s):
            real_sleep(s)
            if seq.state == State.PAUSED and self.clock.t > 500:
                seq.resume()
        seq.sleep = sleep
        self.assertEqual(seq.run(), State.DONE)
        (o1, c1), (o2, c2), _ = self.cam.exposures
        self.assertGreater(o2, 500)                              # second frame waited for resume


if __name__ == "__main__":
    unittest.main()
