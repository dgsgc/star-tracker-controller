"""Automatic DEC in Go to: the DEC motor drives DEC to the panel while you turn RA (rig.pointing), in simulation.

Run:  cd pi && python3 -m unittest -v tests.test_goto_dec
"""
import time
import unittest

from rig import pointing
from rig.decmotor import DecMotor, half_steps_for, move_chunked
from rig.pointing import PointingSession
from rig.sequencer import Settings

PANEL = {"plan_id": "x", "index": 0, "name": "P1", "ra": 300.0, "dec": 40.0}


def wait_for(cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class FakeMotor:
    max_steps = 40000

    def __init__(self):
        self.moves = []
        self.stopped = False

    def move(self, half_steps, delay_s=None):
        self.moves.append((half_steps, delay_s))
        return half_steps

    def stop(self):
        self.stopped = True


class FakeBackend:
    def claim_output(self, pin):
        pass

    def write(self, pin, level):
        pass


def session(**settings):
    settings.setdefault("dec_drive", "stepper")
    s = Settings(dec_arcsec_per_step=0.865, **settings)
    logs = []
    ps = PointingSession(None, s, logs.append, sim=True, dec=FakeMotor())
    return ps, logs


def goto(ps):
    assert ps.command("goto", dict(PANEL)) is None
    time.sleep(0.1)
    assert wait_for(lambda: not ps.active), ps.status()


class AutoDecTests(unittest.TestCase):
    def test_motor_brings_dec_onto_the_panel_after_a_short_first_move(self):
        ps, logs = session()
        self.assertTrue(ps.auto_dec)
        goto(ps)
        self.assertLessEqual(abs(ps.result["dec_deg"]), 0.5)          # DEC done; RA is still yours
        self.assertEqual(ps.result["advice"][1], "DEC: on target")
        self.assertIn("RA: turn", ps.result["advice"][0])
        moves = [m for m in logs if "Dec motor" in m]
        self.assertGreaterEqual(len(moves), 2)
        self.assertIn("+1.00°", moves[0])                             # the first move is the short check
        self.assertTrue(ps.dec_checked)
        self.assertIn("Turn RA", ps.message)
        # the next panel needs no short check: one move
        ps.sim_ptr = None
        n = len(logs)
        goto(ps)
        self.assertIn("+7.00°", [m for m in logs[n:] if "Dec motor" in m][0])

    def test_then_turning_ra_reaches_the_panel(self):
        ps, _ = session()
        goto(ps)
        for _ in range(8):
            if ps.result["on_target"]:
                break
            ps.command("update")
            time.sleep(0.1)
            self.assertTrue(wait_for(lambda: not ps.active))
        self.assertTrue(ps.result["on_target"])

    def test_wrong_way_is_reversed(self):
        ps, logs = session()
        ps.command("goto", dict(PANEL))
        ps.sim_ptr.dec_sign = -1                     # camera on the other side of the mount
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active))
        self.assertEqual(ps.dec_sign, -1)
        self.assertTrue(any("wrong way" in m for m in logs))
        self.assertLessEqual(abs(ps.result["dec_deg"]), 0.5)

    def test_wrong_way_twice_hands_dec_back_to_you(self):
        ps, logs = session()
        ps.command("goto", dict(PANEL))
        sp = ps.sim_ptr                              # a fault: DEC only ever goes south, whichever way it's driven
        sp.motor = lambda deg: setattr(sp, "dec", sp.dec - abs(deg) * 0.98)
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active))
        self.assertTrue(ps.dec_manual)
        self.assertIn("wrong way twice", ps.message)
        moves = [m for m in logs if "Dec motor" in m]
        self.assertEqual(len(moves), 2)
        self.assertTrue(all("1.00°" in m for m in moves))   # both short: the moves never grew

    def test_slipping_dec_hands_dec_back_to_you(self):
        ps, _ = session()
        ps.command("goto", dict(PANEL))
        ps.sim_ptr.dec_gain = 0.0                    # lock loose: the motor turns, DEC doesn't
        time.sleep(0.1)
        self.assertTrue(wait_for(lambda: not ps.active))
        self.assertTrue(ps.dec_manual)
        self.assertFalse(ps.auto_dec)
        self.assertIn("Turn Dec by hand", ps.message)
        self.assertIn("DEC: turn", ps.result["advice"][1])
        # a new panel tries the motor again
        ps.command("goto", dict(PANEL))
        self.assertTrue(ps.auto_dec)
        wait_for(lambda: not ps.active)

    def test_big_moves_are_left_to_you(self):
        ps, logs = session(goto_dec_max_deg=3.0)
        goto(ps)
        self.assertIn("more than the motor's 3° limit", ps.message)
        self.assertFalse(any("Dec motor" in m for m in logs))

    def test_off_when_switched_off_or_not_calibrated(self):
        ps, logs = session(goto_dec_motor=False)
        self.assertFalse(ps.auto_dec)
        goto(ps)
        self.assertFalse(any("Dec motor" in m for m in logs))
        self.assertIn("Move, lock", ps.message)
        ps2 = PointingSession(None, Settings(), lambda m: None, sim=True, dec=FakeMotor())
        self.assertFalse(ps2.auto_dec)                # dec_arcsec_per_step 0
        self.assertFalse(PointingSession(None, Settings(dec_arcsec_per_step=0.865, dec_drive="stepper"), lambda m: None,
                                         sim=True).auto_dec)           # no motor
        for drive in ("none", "st4"):                                 # only a stepper does Go to moves
            self.assertFalse(PointingSession(None, Settings(dec_arcsec_per_step=0.865, dec_drive=drive),
                                             lambda m: None, sim=True, dec=FakeMotor()).auto_dec)

    def test_stop_during_a_move(self):
        old = pointing.SIM_SPEEDUP
        pointing.SIM_SPEEDUP = 1                     # real-time: the first move takes ~10 s
        try:
            ps, logs = session()
            ps.command("goto", dict(PANEL))
            self.assertTrue(wait_for(lambda: ps.state == "moving", 10))
            self.assertIsNone(ps.command("stop"))
            self.assertTrue(ps.dec.stopped)
            self.assertTrue(wait_for(lambda: not ps.active, 5))
            self.assertEqual(ps.state, "pointed")
            self.assertIn("stopped part way", ps.message)
        finally:
            pointing.SIM_SPEEDUP = old


class RealMotorPathTests(unittest.TestCase):
    """Not simulated: the motor gets the right steps, in chunks, at the Go to speed."""

    def test_steps_direction_and_speed(self):
        m = FakeMotor()
        ps = PointingSession(None, Settings(dec_arcsec_per_step=0.865, dec_drive="stepper"), lambda x: None,
                             sim=False, dec=m)
        ps.solve = {"dec": 30.0}
        self.assertTrue(ps._dec_move(2.0))
        self.assertEqual(m.moves, [(half_steps_for(2.0, 0.865), pointing.GOTO_STEP_DELAY_S)])
        self.assertEqual(ps._pending, (30.0, 2.0))
        m.moves.clear()
        ps.dec_sign = -1
        ps._dec_move(15.0)                           # 62,428 half-steps: two chunks, southwards in steps
        self.assertEqual(len(m.moves), 2)
        self.assertEqual(sum(x for x, _ in m.moves), -half_steps_for(15.0, 0.865))
        self.assertTrue(all(x < 0 and abs(x) <= 40000 for x, _ in m.moves))

    def test_decmotor_speed_is_for_that_move_only(self):
        d = DecMotor(FakeBackend(), sleep=lambda s: None)
        seen = []
        d._sleep = lambda s: seen.append(s)
        d.move(4, 0.004)
        d.move(4)
        self.assertEqual(seen, [0.004, 0.004, 0.008, 0.008])
        self.assertEqual(d.step_delay_s, 0.008)
        self.assertEqual(move_chunked(d, 10), 10)


if __name__ == "__main__":
    unittest.main()
