"""Tests for rig.polar: coordinate checks against known values, then simulated mounts with known errors.

Run:  cd pi && python3 -m unittest -v tests.test_polar      (needs numpy)
"""
import math
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from rig.polar import (D2R, Site, alt_az, attitude_from_solve, equ_to_horizon_matrix, error, fit_axis,
                       fit_axis_attitudes,
                       from_alt_az, lst_rad, pointing_from_solve, precession_matrix, radec_to_vec,
                       refraction_rad, spread_deg, track, track_attitude, true_pole, vec_to_radec)

SITE = Site(lat_deg=52.5, lon_deg=-1.9)          # roughly the English Midlands
T0 = datetime(2026, 11, 19, 22, 0, 0, tzinfo=timezone.utc)


def rot(k, ang):
    k = k / np.linalg.norm(k)
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(ang) * kx + (1 - math.cos(ang)) * kx @ kx


def solve_from_pointing(p_h, t, site):
    """Inverse of pointing_from_solve: what a plate solve would report for a physical pointing."""
    alt, az = alt_az(p_h)
    true_alt = alt - refraction_rad(alt)
    true_alt = alt - refraction_rad(true_alt)           # one refinement is plenty
    vh = from_alt_az(true_alt, az)
    m = equ_to_horizon_matrix(lst_rad(t, site.lon_deg), site.lat_deg * D2R)
    v_date = np.linalg.solve(m, vh)
    v_j2000 = precession_matrix(t).T @ v_date
    ra, dec = vec_to_radec(v_j2000)
    return ra / D2R, dec / D2R


def solve_from_attitude(att, t, site):
    """What a plate solve would report (ra, dec, roll) for a physical camera attitude."""
    bh, uh = att[:, 0], att[:, 1]
    qh = math.cos(D2R) * bh + math.sin(D2R) * uh
    ra_b, dec_b = solve_from_pointing(bh, t, site)
    ra_q, dec_q = solve_from_pointing(qh, t, site)
    b = radec_to_vec(ra_b * D2R, dec_b * D2R)
    q = radec_to_vec(ra_q * D2R, dec_q * D2R)
    up = q - b * (b @ q)
    up /= np.linalg.norm(up)
    pole = np.array([0.0, 0.0, 1.0])
    north = pole - b * (b @ pole)
    north /= np.linalg.norm(north)
    roll = math.atan2(np.cross(north, up) @ b, north @ up)
    return ra_b, dec_b, roll / D2R


class CoordinateTests(unittest.TestCase):
    def test_gmst_at_j2000(self):
        t = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        self.assertAlmostEqual(lst_rad(t, 0.0) / D2R, 280.46061837, places=4)

    def test_polaris_precessed_to_2026(self):
        ra0 = (2 + 31 / 60 + 49.09 / 3600) * 15 * D2R     # Polaris, J2000
        dec0 = (89 + 15 / 60 + 50.8 / 3600) * D2R
        ra, dec = vec_to_radec(precession_matrix(T0) @ radec_to_vec(ra0, dec0))
        # Integrating the precession rates (dDec = n cos(RA), dRA = m + n sin(RA) tan(Dec)) over 26.9 years
        # by hand gives Dec about +89 deg 22.3' and RA about 3h 06-07m.
        self.assertAlmostEqual(dec / D2R, 89 + 22.3 / 60, delta=1.5 / 60)
        self.assertAlmostEqual(ra / D2R / 15, 3 + 6.5 / 60, delta=3 / 60)

    def test_pole_and_horizon(self):
        # A star at Dec +90 of date sits at altitude = latitude, due north.
        m = equ_to_horizon_matrix(lst_rad(T0, SITE.lon_deg), SITE.lat_deg * D2R)
        alt, az = alt_az(m @ np.array([0.0, 0.0, 1.0]))
        self.assertAlmostEqual(alt / D2R, SITE.lat_deg, places=6)
        self.assertAlmostEqual(math.cos(az), 1.0, places=6)

    def test_round_trip(self):
        p = from_alt_az(40 * D2R, 120 * D2R)
        ra, dec = solve_from_pointing(p, T0, SITE)
        back = pointing_from_solve(ra, dec, T0, SITE)
        self.assertLess(math.degrees(math.acos(min(1, p @ back))) * 3600, 1.0)   # under 1 arcsec


class AlignmentTests(unittest.TestCase):
    def simulate(self, alt_err_arcmin, az_err_arcmin, turns_deg=(0, 25, 50), noise_arcsec=0.0,
                 start_dec_from_axis=45.0, seed=1):
        rng = np.random.default_rng(seed)
        pole = true_pole(SITE)
        p_alt, p_az = alt_az(pole)
        axis = from_alt_az(p_alt + alt_err_arcmin / 60 * D2R,
                           p_az + az_err_arcmin / 60 * D2R / math.cos(p_alt))
        # camera pointing: tilted away from the axis, towards the south-east
        perp = np.cross(axis, [0.0, 0.0, 1.0])
        perp /= np.linalg.norm(perp)
        p0 = rot(perp, start_dec_from_axis * D2R) @ axis
        pts, t = [], T0
        for i, turn in enumerate(turns_deg):
            p = rot(axis, turn * D2R) @ p0
            ra, dec = solve_from_pointing(p, t, SITE)
            ra += rng.normal(0, noise_arcsec) / 3600 / max(math.cos(dec * D2R), 0.2)
            dec += rng.normal(0, noise_arcsec) / 3600
            pts.append(pointing_from_solve(ra, dec, t, SITE))
            t += timedelta(minutes=1)
        return axis, pts, t

    def test_recovers_known_errors(self):
        for alt_e, az_e in ((30, -20), (-45, 60), (5, 5), (-120, -90)):
            truth, pts, _ = self.simulate(alt_e, az_e)
            e = error(fit_axis(pts), SITE)
            self.assertAlmostEqual(e.alt_arcmin, alt_e, delta=0.2, msg=(alt_e, az_e))
            self.assertAlmostEqual(e.az_arcmin, az_e, delta=0.2, msg=(alt_e, az_e))

    def test_with_solve_noise(self):
        # Measured sensitivity: 30" of solve noise gives a median error of ~1.7' with a 90 deg turn
        # (3.5' at 60 deg, 30' at 20 deg). Check the median over many trials at 90 deg.
        errs = []
        for seed in range(30):
            _, pts, _ = self.simulate(40, -25, turns_deg=(0, 45, 90), noise_arcsec=30, seed=seed)
            e = error(fit_axis(pts), SITE)
            errs.append(math.hypot(e.alt_arcmin - 40, e.az_arcmin + 25))
        self.assertLess(float(np.median(errs)), 3.0)

    def test_more_points_reduce_noise(self):
        def median_err(turns):
            errs = []
            for seed in range(30):
                _, pts, _ = self.simulate(40, -25, turns_deg=turns, noise_arcsec=30, seed=seed)
                e = error(fit_axis(pts), SITE)
                errs.append(math.hypot(e.alt_arcmin - 40, e.az_arcmin + 25))
            return float(np.median(errs))
        self.assertLess(median_err((0, 15, 30, 45, 60, 75, 90)), median_err((0, 45, 90)))

    def test_spread_is_reported(self):
        _, pts, _ = self.simulate(40, -25, turns_deg=(0, 5, 10))
        self.assertAlmostEqual(spread_deg(pts, fit_axis(pts)), 10, delta=0.1)

    def test_advice_wording(self):
        alt, az = error(fit_axis(self.simulate(30, -20)[1]), SITE).advice()
        self.assertTrue(alt.startswith("Altitude: lower"))
        self.assertTrue(az.startswith("Azimuth: move east"))

    def test_live_tracking_follows_the_bolts(self):
        """Uses the full camera orientation (centre + roll), which is exact from any camera position."""
        truth, pts, t = self.simulate(40, -25)
        est = fit_axis(pts)
        zen, east = np.array([0, 0, 1.0]), np.array([0, 1.0, 0])
        mount = truth.copy()
        p = pts[-1]
        side = np.cross(p, zen)
        side /= np.linalg.norm(side)
        att_true = np.column_stack([p, np.cross(side, p), side])      # camera turned some arbitrary way
        att_seen = attitude_from_solve(*solve_from_attitude(att_true, t, SITE), t, SITE)
        # Azimuth bolt 15' and altitude bolt -30', in a few goes, like a person would
        for d_az, d_alt in ((10 / 60, 0.0), (0.0, -20 / 60), (5 / 60, -10 / 60)):
            r = rot(zen, d_az * D2R) @ rot(east, d_alt * D2R)
            mount = r @ mount
            att_true = r @ att_true
            att_new = attitude_from_solve(*solve_from_attitude(att_true, t, SITE), t, SITE)
            est = track_attitude(est, att_seen, att_new)
            att_seen = att_new
        e_est, e_true = error(est, SITE), error(mount, SITE)
        self.assertAlmostEqual(e_est.alt_arcmin, e_true.alt_arcmin, delta=0.05)
        self.assertAlmostEqual(e_est.az_arcmin, e_true.az_arcmin, delta=0.05)

    def simulate_attitudes(self, alt_err, az_err, turns_deg, roll_noise_arcsec=0.0, pos_noise_arcsec=0.0, seed=2):
        rng = np.random.default_rng(seed)
        pole = true_pole(SITE)
        p_alt, p_az = alt_az(pole)
        axis = from_alt_az(p_alt + alt_err / 60 * D2R, p_az + az_err / 60 * D2R / math.cos(p_alt))
        perp = np.cross(axis, [0.0, 0.0, 1.0])
        perp /= np.linalg.norm(perp)
        b = rot(perp, 45 * D2R) @ axis
        side = np.cross(b, [0.0, 0.0, 1.0])
        side /= np.linalg.norm(side)
        att0 = np.column_stack([b, np.cross(side, b), side])
        atts = []
        for turn in turns_deg:
            ra, dec, roll = solve_from_attitude(rot(axis, turn * D2R) @ att0, T0, SITE)
            ra += rng.normal(0, pos_noise_arcsec) / 3600 / math.cos(dec * D2R)
            dec += rng.normal(0, pos_noise_arcsec) / 3600
            roll += rng.normal(0, roll_noise_arcsec) / 3600
            atts.append(attitude_from_solve(ra, dec, roll, T0, SITE))
        return atts

    def test_two_frames_any_turn_recovers_error(self):
        for turn in (45, 63, 90, 117):              # the angle isn't known to the software
            atts = self.simulate_attitudes(30, -20, (0, turn))
            axis, measured_turn = fit_axis_attitudes(atts)
            e = error(axis, SITE)
            self.assertAlmostEqual(e.alt_arcmin, 30, delta=0.1)
            self.assertAlmostEqual(e.az_arcmin, -20, delta=0.1)
            self.assertAlmostEqual(measured_turn, turn, delta=0.1)

    def test_two_frames_with_solve_noise(self):
        # 30" position noise and 60" roll noise per solve (a wide-field solve's roll is less exact)
        errs = []
        for seed in range(30):
            atts = self.simulate_attitudes(40, -25, (0, 75), roll_noise_arcsec=60, pos_noise_arcsec=30, seed=seed)
            e = error(fit_axis_attitudes(atts)[0], SITE)
            errs.append(math.hypot(e.alt_arcmin - 40, e.az_arcmin + 25))
        self.assertLess(float(np.median(errs)), 3.0)

    def test_no_turn_is_refused(self):
        atts = self.simulate_attitudes(30, -20, (0, 0))
        with self.assertRaises(ValueError):
            fit_axis_attitudes(atts)

    def test_tiny_turn_is_refused(self):
        # 21 Nov 2026 on the rig: RA hadn't really moved (0.1 deg) and the fit gave a nonsense 5 deg error
        atts = self.simulate_attitudes(30, -20, (0, 0.1), roll_noise_arcsec=60, pos_noise_arcsec=30)
        with self.assertRaises(ValueError):
            fit_axis_attitudes(atts)

    def test_live_tracking_without_roll_is_approximate(self):
        """The centre-only fallback: right to within a few percent of the move."""
        truth, pts, t = self.simulate(40, -25)
        est = fit_axis(pts)
        zen, east = np.array([0, 0, 1.0]), np.array([0, 1.0, 0])
        r = rot(zen, 10 / 60 * D2R) @ rot(east, -30 / 60 * D2R)
        new = track(est, pts[-1], r @ pts[-1])
        e_est, e_true = error(new, SITE), error(r @ truth, SITE)
        self.assertAlmostEqual(e_est.alt_arcmin, e_true.alt_arcmin, delta=2.0)
        self.assertAlmostEqual(e_est.az_arcmin, e_true.az_arcmin, delta=2.0)


if __name__ == "__main__":
    unittest.main()
