"""Tests for rig.wifi: saving Wi-Fi networks from the phone page. No real network settings are touched."""
import configparser
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from rig import app as rigapp
from rig import wifi
from rig.wifi import WifiError


class FakeNm:
    """Enough of nmcli to save, list and delete networks."""
    def __init__(self, take=True):
        self.cons = {"u-home": ["Home:net", "yes", "preconfigured"], "u-hot": ["StarTracker-AB12", "no", "stc-hotspot"]}
        self.calls, self.take = [], take

    def __call__(self, *a, timeout=0):
        self.calls.append(a)
        if a[-2:] == ("con", "show"):
            return "\n".join(f"{u}:802-11-wireless:{c[1]}:{c[2]}" for u, c in self.cons.items()) + "\nu-eth:802-3-ethernet:no:Wired"
        if "802-11-wireless.ssid" in a:
            return self.cons[a[-1]][0].replace("\\", "\\\\").replace(":", "\\:")
        if a[:2] == ("con", "load") and self.take:
            t = Path(a[2]).read_text()
            uid = t.split("uuid=")[1].split("\n")[0]
            raw = t.split("ssid=")[1].split("\n")[0]
            self.cons[uid] = [bytes(int(b) for b in raw.split(";") if b).decode(), "no", "x"]
        if a[:3] == ("con", "delete", "uuid"):
            del self.cons[a[3]]
        return ""


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_check_refuses_what_wifi_cant_have(self):
        for ssid, pw in [("", "longenough"), ("  ", "longenough"), ("x" * 33, "longenough"), ("é" * 17, "longenough"),
                         ("a\nb", "longenough"), ("Net", "short"), ("Net", "x" * 65), ("Net", "tab\there1"),
                         ("Net", "g" * 64), (None, "longenough"), ("Net", None), ("Net", "new\nline123"),
                         ("\ud800", "longenough")]:
            with self.assertRaises(WifiError, msg=repr((ssid, pw))):
                wifi.check(ssid, pw)
        for ssid, pw in [("Net", ""), ("Net", "a" * 64), ("Café ☆", "12345678"), ("Net", "x" * 63)]:
            wifi.check(ssid, pw)

    def test_saves_a_file_only_root_can_read_and_keeps_odd_characters(self):
        nm = FakeNm()
        wifi.root_add("Garden; \\ ☆", "  pa\\ss=#;12", nm, self.dir)
        f = next(self.dir.iterdir())
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        cp = configparser.RawConfigParser(delimiters=("=",), comment_prefixes=("#",))
        cp.read_string(f.read_text())
        self.assertEqual(bytes(int(b) for b in cp["wifi"]["ssid"].split(";") if b).decode(), "Garden; \\ ☆")
        self.assertEqual(cp["wifi-security"]["psk"], "\\s\\spa\\\\ss=#;12")
        self.assertIn("Garden; \\ ☆", [n["ssid"] for n in wifi.saved(nm)])

    def test_the_password_is_never_on_a_command_line(self):
        nm = FakeNm()
        wifi.root_add("Garden", "secret-password", nm, self.dir)
        self.assertNotIn("secret-password", repr(nm.calls))
        with mock.patch.object(wifi.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout='{"result": null}', stderr="")
            wifi.Wifi().add("Garden", "secret-password")
        self.assertNotIn("secret-password", repr(run.call_args.args))
        self.assertIn("secret-password", run.call_args.kwargs["input"])

    def test_an_open_network_has_no_security_section(self):
        self.assertNotIn("wifi-security", wifi.keyfile("Campsite", "", "u"))

    def test_same_name_again_replaces_the_password(self):
        nm = FakeNm()
        wifi.root_add("Garden", "password-one", nm, self.dir)
        wifi.root_add("Garden", "password-two", nm, self.dir)
        self.assertEqual([n["ssid"] for n in wifi.saved(nm)].count("Garden"), 1)

    def test_the_network_in_use_is_left_alone(self):
        nm = FakeNm()
        with self.assertRaises(WifiError):
            wifi.root_add("Home:net", "password-new", nm, self.dir)
        with self.assertRaises(WifiError):
            wifi.root_remove("u-home", nm)
        self.assertIn("u-home", nm.cons)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_refused_network_leaves_nothing_behind(self):
        nm = FakeNm(take=False)
        with self.assertRaises(WifiError):
            wifi.root_add("Garden", "password-one", nm, self.dir)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_hotspot_is_hidden_and_cant_be_removed(self):
        nm = FakeNm()
        self.assertEqual(wifi.saved(nm), [{"id": "u-home", "ssid": "Home:net", "current": True}])
        with self.assertRaises(WifiError):
            wifi.root_remove("u-hot", nm)

    def test_scan(self):
        text = "Garden:40:WPA2\nGarden:71:WPA2\n:90:WPA2\nOffice:80:WPA2 802.1X\nA\\:B:30:\n"
        self.assertEqual(wifi.parse_scan(text), [{"ssid": "Garden", "signal": 71, "secure": True},
                                                 {"ssid": "A:B", "signal": 30, "secure": False}])
        with self.assertRaises(WifiError):
            wifi.root_scan(lambda *a, **k: "stc-hotspot")

    def test_scan_leaves_out_the_network_in_use(self):
        nm = FakeNm()

        def nmcli(*a, timeout=0):
            if "list" in a:
                return "Home\\:net:80:WPA2\nGarden:40:WPA2"
            return "preconfigured" if "--active" in a else nm(*a)
        self.assertEqual([n["ssid"] for n in wifi.root_scan(nmcli)], ["Garden"])

    def test_errors_never_repeat_what_was_typed(self):
        with mock.patch.object(wifi, "root_add", side_effect=RuntimeError("secret-password")):
            out = wifi.main("add", io.StringIO('{"ssid": "G", "password": "secret-password"}'))
        self.assertNotIn("secret-password", json.dumps(out))


class PageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(rigapp, "SETTINGS_PATH", Path(self.tmp.name) / "settings.json")
        p.start()
        self.addCleanup(p.stop)
        self.rig = rigapp.Rig(sim=True)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), rigapp.make_handler(self.rig))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.host = f"127.0.0.1:{self.srv.server_address[1]}"

    def call(self, body=None, origin=None):
        req = urllib.request.Request(f"http://{self.host}/wifi", method="GET" if body is None else "POST",
                                     data=None if body is None else json.dumps(body).encode())
        if origin:
            req.add_header("Origin", origin)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_add_list_and_remove(self):
        code, r = self.call({"c": "add", "ssid": "Garden", "password": "secret-password"})
        self.assertEqual(code, 200)
        self.assertNotIn("secret-password", json.dumps(r))
        self.assertEqual([n["ssid"] for n in self.call()[1]["saved"]], ["Home Wi-Fi", "Garden"])
        self.assertNotIn("secret-password", json.dumps(self.rig.status()))
        code, r = self.call({"c": "remove", "id": next(n["id"] for n in r["saved"] if n["ssid"] == "Garden")})
        self.assertEqual([n["ssid"] for n in r["saved"]], ["Home Wi-Fi"])
        self.assertEqual(len(self.call({"c": "scan"})[1]["networks"]), 2)

    def test_refusals(self):
        self.assertEqual(self.call({"c": "add", "ssid": "Garden", "password": "short"})[0], 400)
        self.assertEqual(self.call({"c": "nonsense"})[0], 400)
        self.assertEqual(self.call({"c": "add", "ssid": "G", "password": "longenough"}, "http://evil.example")[0], 403)
        self.assertEqual(len(self.rig.wifi.saved()), 1)


class Permission(unittest.TestCase):
    """New Raspberry Pi OS cards want a password for sudo: install.sh allows just what the page runs."""
    RULES = (Path(__file__).parent.parent / "system" / "sudoers").read_text()

    def allowed(self):
        return {line.split("NOPASSWD: ")[1] for line in self.RULES.splitlines() if line.startswith("__USER__")}

    def test_the_rules_match_exactly_what_the_page_runs(self):
        ran = []
        ok = mock.Mock(returncode=0, stdout='{"result": null}', stderr="")
        with tempfile.NamedTemporaryFile() as f, mock.patch.object(wifi.subprocess, "run", return_value=ok) as run:
            with mock.patch.object(wifi, "ROOT_COPY", Path(f.name)):
                w = wifi.Wifi()
                w.scan(), w.add("Garden", "longenough"), w.remove("u")
            for c in run.call_args_list:
                self.assertEqual(c.args[0][:2], ["sudo", "-n"])
                ran.append(" ".join(c.args[0][2:]).replace(f.name, str(wifi.ROOT_COPY)))
        ran.append(" ".join(rigapp.Rig.POWER_OFF))
        self.assertEqual(set(ran), self.allowed())

    def test_nothing_wider_is_allowed(self):
        for rule in self.allowed():
            self.assertNotIn("*", rule)
            self.assertNotIn("/home", rule)

    def test_without_the_copy_it_runs_its_own_file(self):
        ok = mock.Mock(returncode=0, stdout='{"result": []}', stderr="")
        with mock.patch.object(wifi, "ROOT_COPY", Path("/nonexistent/wifi.py")), \
                mock.patch.object(wifi.subprocess, "run", return_value=ok) as run:
            wifi.Wifi().scan()
        self.assertEqual(run.call_args.args[0][4], str(Path(wifi.__file__).resolve()))

    def test_a_password_question_says_what_to_do(self):
        no = mock.Mock(returncode=1, stdout="", stderr="sudo: a password is required\n")
        with mock.patch.object(wifi.subprocess, "run", return_value=no):
            with self.assertRaisesRegex(WifiError, "Run the installer again"):
                wifi.Wifi().scan()

    def test_shut_down_says_so_instead_of_doing_nothing(self):
        rig = mock.Mock(sim=False, POWER_OFF=rigapp.Rig.POWER_OFF)
        rig.seq.busy = rig.polar.active = rig.pointing.active = rig.focus.active = rig.check.active = rig.ftest.active = False
        rig._may_power_off = lambda: rigapp.Rig._may_power_off(rig)
        with mock.patch.object(rigapp.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                mock.patch.object(rigapp.threading, "Thread") as thread:
            self.assertIn("Run the installer again", rigapp.Rig.shutdown(rig))
            thread.assert_not_called()
            rigapp.Rig._power_off(rig)                       # and if it's only refused at the last moment
        self.assertIn("did NOT shut down", rig.log.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
