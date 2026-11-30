"""The /plan/add page the online planner opens, /plan/check, and refusing POSTs from other websites."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from rig import app as rigapp
from rig.plans import PlanStore

SAMPLE = (Path(__file__).parent / "fixtures" / "planner-sample.asiairplan").read_bytes()


class PlanAddTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)
        self.rig.plans = PlanStore(Path(self.tmp.name) / "plans.json")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), rigapp.make_handler(self.rig))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def post(self, path, body=SAMPLE, origin=None):
        req = urllib.request.Request(f"http://{self.host}{path}", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        if origin:
            req.add_header("Origin", origin)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page_is_served_with_strict_headers(self):
        with urllib.request.urlopen(f"http://{self.host}/plan/add", timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertIn(b"Save plan", r.read())
            csp = r.headers["Content-Security-Policy"]
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertIn("default-src 'none'", csp)
            self.assertNotIn("unsafe-inline", csp)
            self.assertEqual(r.headers["X-Frame-Options"], "DENY")

    def test_check_says_what_would_be_stored_and_stores_nothing(self):
        code, body = self.post("/plan/check")
        self.assertEqual(code, 200)
        r = json.loads(body)
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["plans"]), 2)
        self.assertTrue(all(p["panels"] > 0 and not p["stored"] for p in r["plans"]))
        self.assertEqual(self.rig.plans.plans, [])
        self.assertEqual(self.post("/plan", origin=f"http://{self.host}")[0], 200)   # same origin: the page
        r = json.loads(self.post("/plan/check")[1])
        self.assertTrue(all(p["stored"] for p in r["plans"]))

    def test_saving_twice_stores_once(self):
        self.post("/plan")
        self.post("/plan")
        self.assertEqual(len(self.rig.plans.plans), 2)        # the sample holds two plans

    def test_check_reports_a_bad_file(self):
        code, body = self.post("/plan/check", b'{"format": "something else"}')
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])

    def test_posts_from_other_websites_are_refused(self):
        for path in ("/plan", "/plan/check", "/cmd"):
            code, _ = self.post(path, origin="https://example.com")
            self.assertEqual(code, 403, path)
        self.assertEqual(self.post("/plan", origin="null")[0], 403)
        self.assertEqual(self.rig.plans.plans, [])

    def test_no_origin_and_localhost_planner_still_work(self):
        self.assertEqual(self.post("/plan")[0], 200)                                 # scripts, the Mac app
        self.assertEqual(self.post("/plan", origin="http://localhost:8000")[0], 200)  # planner on localhost


if __name__ == "__main__":
    unittest.main()
