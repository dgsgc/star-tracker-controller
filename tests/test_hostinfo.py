"""Tests for rig.hostinfo: setting the clock from the phone, and reading the field WiFi settings.

Run:  cd pi && python3 -m unittest -v tests.test_hostinfo
"""
import tempfile
import unittest
from pathlib import Path

from rig import hostinfo

NOW = 1_795_000_000.0     # Nov 2026


class ClockTests(unittest.TestCase):
    def run_set(self, phone_s, synced=False, fail=False):
        calls = []

        def set_clock(t):
            if fail:
                raise PermissionError("Operation not permitted")
            calls.append(t)
        r = hostinfo.set_from_phone(phone_s * 1000, synced=lambda: synced, now=lambda: NOW, set_clock=set_clock)
        return r, calls

    def test_sets_a_clock_that_is_out_and_not_synced(self):
        r, calls = self.run_set(NOW + 3 * 3600)          # field boot: Pi 3 h behind
        self.assertTrue(r["changed"])
        self.assertEqual(r["offset_s"], 10800.0)
        self.assertEqual(calls, [NOW + 3 * 3600])

    def test_leaves_internet_time_alone(self):
        r, calls = self.run_set(NOW + 60, synced=True)
        self.assertFalse(r["changed"])
        self.assertEqual(calls, [])

    def test_small_differences_are_ignored(self):
        r, calls = self.run_set(NOW + 1.5)
        self.assertFalse(r["changed"])
        self.assertEqual(r["reason"], "already right")
        self.assertEqual(calls, [])

    def test_nonsense_and_failures(self):
        r, calls = self.run_set(0)
        self.assertEqual(r["reason"], "bad time")
        r, _ = self.run_set(NOW + 100, fail=True)
        self.assertFalse(r["changed"])
        self.assertIn("couldn't set the clock", r["reason"])


class HotspotConfTests(unittest.TestCase):
    def test_reads_name_and_password(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "hotspot.conf"
            p.write_text("HOTSPOT_SSID=TrackerPilot-AB12\nHOTSPOT_PSK='abc23def45gh'\n")
            self.assertEqual(hostinfo.hotspot_conf(p), {"ssid": "TrackerPilot-AB12", "password": "abc23def45gh"})
            self.assertEqual(hostinfo.hotspot_conf(Path(d) / "missing"), {"ssid": None, "password": None})


if __name__ == "__main__":
    unittest.main()
