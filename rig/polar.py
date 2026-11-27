"""Three-point polar alignment (pure maths, numpy only).

How it's used:
  1. Tracking off. Point the camera anywhere at least ~30 deg up (Dec 0-60 is best).
  2. Solve a frame (point 1). Turn RA by hand 20-30 deg, lock, solve (point 2). Again (point 3).
  3. fit_axis() finds where the mount's RA axis points; error() says how far it is from the true pole.
  4. Live: keep solving while turning the alt/az bolts. track() updates the axis from how far the
     camera's view has moved, and error() reports what's left.

Frames:
  - Plate solves give RA/Dec in the catalogue frame (J2000 / ICRS). They are precessed to the date, turned
    into the local horizon frame (alt/az) with the time and site, then refraction is added: the camera
    physically points slightly above the true direction of the stars it sees.
  - All fitting happens in the horizon frame, which is fixed to the ground: tracking must be off.
Accuracy: precession by the IAU 1976 formulae; nutation and aberration (under 1 arcmin) are ignored,
well inside the 5 arcmin aim.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np

D2R = math.pi / 180.0


# ---------------------------------------------------------------- time and coordinates
def julian_date(t: datetime) -> float:
    t = t.astimezone(timezone.utc)
    y, m = t.year, t.month
    d = t.day + (t.hour + (t.minute + (t.second + t.microsecond / 1e6) / 60) / 60) / 24
    if m <= 2:
        y, m = y - 1, m + 12
    a = y // 100
    b = 2 - a + a // 4
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + b - 1524.5


def lst_rad(t: datetime, lon_deg: float) -> float:
    """Local sidereal time (radians). Longitude east positive."""
    jd = julian_date(t)
    tc = (jd - 2451545.0) / 36525.0
    gmst = 280.46061837 + 360.98564736629 * (jd - 2451545.0) + 0.000387933 * tc * tc - tc ** 3 / 38710000.0
    return ((gmst + lon_deg) % 360.0) * D2R


def precession_matrix(t: datetime) -> np.ndarray:
    """J2000 -> mean equator and equinox of date (IAU 1976)."""
    tc = (julian_date(t) - 2451545.0) / 36525.0
    zeta = (2306.2181 * tc + 0.30188 * tc ** 2 + 0.017998 * tc ** 3) / 3600 * D2R
    z = (2306.2181 * tc + 1.09468 * tc ** 2 + 0.018203 * tc ** 3) / 3600 * D2R
    theta = (2004.3109 * tc - 0.42665 * tc ** 2 - 0.041833 * tc ** 3) / 3600 * D2R

    def rz(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])

    def ry(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])

    return rz(z) @ ry(theta) @ rz(zeta)


def radec_to_vec(ra_rad, dec_rad):
    return np.array([math.cos(dec_rad) * math.cos(ra_rad), math.cos(dec_rad) * math.sin(ra_rad), math.sin(dec_rad)])


def vec_to_radec(v):
    v = v / np.linalg.norm(v)
    return math.atan2(v[1], v[0]) % (2 * math.pi), math.asin(max(-1.0, min(1.0, v[2])))


def equ_to_horizon_matrix(lst: float, lat: float) -> np.ndarray:
    """Equatorial-of-date unit vector -> horizon unit vector (x = north, y = east, z = zenith)."""
    # Hour-angle frame: x towards the meridian on the equator, y towards east... built by rotating RA by LST.
    c, s = math.cos(lst), math.sin(lst)
    to_ha = np.array([[c, s, 0], [s, -c, 0], [0, 0, 1]])        # (HA, Dec) with HA west positive, left-handed fixed below
    # Horizon: north = (sin(lat) * x... ) using the standard transform
    sl, cl = math.sin(lat), math.cos(lat)
    to_hor = np.array([[-sl, 0, cl], [0, -1, 0], [cl, 0, sl]])
    return to_hor @ to_ha


def alt_az(vh):
    """Horizon vector -> (alt, az) radians, az from north through east."""
    vh = vh / np.linalg.norm(vh)
    return math.asin(max(-1.0, min(1.0, vh[2]))), math.atan2(vh[1], vh[0]) % (2 * math.pi)


def from_alt_az(alt, az):
    return np.array([math.cos(alt) * math.cos(az), math.cos(alt) * math.sin(az), math.sin(alt)])


def refraction_rad(true_alt: float) -> float:
    """Saemundsson: how far refraction lifts a star (true altitude in, radians out)."""
    h = true_alt / D2R
    if h < -1:
        return 0.0
    return (1.02 / math.tan((h + 10.3 / (h + 5.11)) * D2R)) / 60.0 * D2R


@dataclass
class Site:
    lat_deg: float
    lon_deg: float      # east positive (UK: negative)


def pointing_from_solve(ra_j2000_deg: float, dec_j2000_deg: float, t: datetime, site: Site) -> np.ndarray:
    """Where the camera physically points, in the horizon frame, from a plate solve."""
    v = precession_matrix(t) @ radec_to_vec(ra_j2000_deg * D2R, dec_j2000_deg * D2R)
    vh = equ_to_horizon_matrix(lst_rad(t, site.lon_deg), site.lat_deg * D2R) @ v
    alt, az = alt_az(vh)
    return from_alt_az(alt + refraction_rad(alt), az)


def true_pole(site: Site) -> np.ndarray:
    """The celestial pole of date in the horizon frame (north, at altitude = latitude)."""
    return from_alt_az(site.lat_deg * D2R, 0.0)


# ---------------------------------------------------------------- fitting
def fit_axis(pointings: list) -> np.ndarray:
    """RA axis direction from 3+ camera pointings taken at different RA angles (horizon frame).
    The pointings lie on a circle around the axis: the axis is the normal of their plane."""
    p = np.array(pointings, dtype=float)
    if len(p) < 3:
        raise ValueError("need at least three pointings")
    c = p.mean(axis=0)
    _, s, vt = np.linalg.svd(p - c)
    n = vt[-1]
    if n[2] < 0:            # the axis that points above the horizon (northern sky)
        n = -n
    return n / np.linalg.norm(n)


MIN_TURN_DEG = 10.0   # below this, solve noise swamps the rotation and the axis is meaningless


def fit_axis_attitudes(atts: list) -> tuple:
    """RA axis from two or more full camera orientations (plate solves with roll), the way ASIAIR and
    SharpCap do it: turning RA rotates the camera about the RA axis, so the rotation between any two
    orientations has the RA axis as its own axis. The angle turned doesn't need to be known.

    Returns (axis, largest_turn_deg). Pairs are weighted by sin^2 of their turn: bigger turns count more.
    """
    if len(atts) < 2:
        raise ValueError("need at least two orientations")
    acc = np.zeros(3)
    biggest = 0.0
    for i in range(len(atts)):
        for j in range(i + 1, len(atts)):
            r = atts[j] @ atts[i].T
            v = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])   # = 2 sin(angle) * axis
            s = np.linalg.norm(v) / 2
            c = (np.trace(r) - 1) / 2
            ang = math.atan2(s, c)
            biggest = max(biggest, math.degrees(ang))
            if s < 1e-9:
                continue
            axis = v / (2 * s)
            if axis[2] < 0:
                axis = -axis
            acc += axis * s * s
    n = np.linalg.norm(acc)
    if n == 0 or biggest < MIN_TURN_DEG:
        raise ValueError("RA wasn't turned between the frames")
    return acc / n, biggest


def spread_deg(pointings: list, axis: np.ndarray) -> float:
    """How far RA was turned across the points (degrees around the axis). Bigger = more accurate."""
    ref = None
    angles = []
    for p in pointings:
        q = p - axis * (p @ axis)
        q = q / np.linalg.norm(q)
        if ref is None:
            ref = q
            angles.append(0.0)
        else:
            angles.append(math.degrees(math.atan2(np.cross(ref, q) @ axis, ref @ q)))
    return max(angles) - min(angles)


@dataclass
class AxisError:
    alt_arcmin: float   # + = the axis is too high: lower the altitude
    az_arcmin: float    # + = the axis points east of the pole: move it west
    total_arcmin: float

    def advice(self) -> tuple:
        alt = (f"Altitude: lower by {abs(self.alt_arcmin):.1f}'" if self.alt_arcmin > 0
               else f"Altitude: raise by {abs(self.alt_arcmin):.1f}'")
        az = (f"Azimuth: move west by {abs(self.az_arcmin):.1f}'" if self.az_arcmin > 0
              else f"Azimuth: move east by {abs(self.az_arcmin):.1f}'")
        return alt, az


def error(axis: np.ndarray, site: Site) -> AxisError:
    a_alt, a_az = alt_az(axis)
    p_alt, p_az = alt_az(true_pole(site))
    d_az = (a_az - p_az + math.pi) % (2 * math.pi) - math.pi
    alt_e = (a_alt - p_alt) / D2R * 60
    az_e = d_az * math.cos(p_alt) / D2R * 60        # as an angle on the sky
    tot = math.degrees(math.acos(max(-1.0, min(1.0, axis @ true_pole(site))))) * 60
    return AxisError(alt_e, az_e, tot)


def attitude_from_solve(ra_j2000_deg: float, dec_j2000_deg: float, roll_deg: float, t: datetime,
                        site: Site) -> np.ndarray:
    """The camera's full orientation in the horizon frame from a plate solve (centre and roll).

    Columns: boresight, image 'up', and their cross product. Any fixed roll convention works, as long
    as every solve uses the same one: only the change between two attitudes is used.
    """
    b = radec_to_vec(ra_j2000_deg * D2R, dec_j2000_deg * D2R)
    pole = np.array([0.0, 0.0, 1.0])
    north = pole - b * (b @ pole)
    north /= np.linalg.norm(north)
    r = roll_deg * D2R
    up = math.cos(r) * north + math.sin(r) * np.cross(b, north)
    q = math.cos(D2R) * b + math.sin(D2R) * up             # a point 1 degree 'up' in the image
    bh = pointing_from_solve(*[x / D2R for x in vec_to_radec(b)], t, site)
    qh = pointing_from_solve(*[x / D2R for x in vec_to_radec(q)], t, site)
    uh = qh - bh * (bh @ qh)
    uh /= np.linalg.norm(uh)
    return np.column_stack([bh, uh, np.cross(bh, uh)])


def track_attitude(axis: np.ndarray, att_before: np.ndarray, att_after: np.ndarray) -> np.ndarray:
    """Update the axis after the alt/az bolts were turned, from the camera's full orientation before and
    after (plate solves with roll). The bolts rotate the whole mount, camera included, so the same
    rotation applies to the RA axis. Exact from any camera position."""
    r = att_after @ att_before.T
    new = r @ axis
    return new / np.linalg.norm(new)


def track(axis: np.ndarray, p_before: np.ndarray, p_after: np.ndarray) -> np.ndarray:
    """Fallback when only the centre is known (no roll): fit an azimuth and an altitude rotation to how the
    camera's pointing moved. Can confuse altitude and azimuth when the camera points near east or west;
    use track_attitude whenever the solve gives the roll.
    """
    zen = np.array([0.0, 0.0, 1.0])
    east = np.array([0.0, 1.0, 0.0])
    a = np.column_stack([np.cross(zen, p_before), np.cross(east, p_before)])
    (d_az, d_alt), *_ = np.linalg.lstsq(a, p_after - p_before, rcond=None)

    def rot(k, ang):
        k = k / np.linalg.norm(k)
        kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        return np.eye(3) + math.sin(ang) * kx + (1 - math.cos(ang)) * kx @ kx

    new = rot(zen, d_az) @ rot(east, d_alt) @ axis
    return new / np.linalg.norm(new)
