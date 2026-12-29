"""The latest frame on the page and copying files off the card (tools/fetch_frames.py), in simulation."""
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path

from rig import app as rigapp
from tools import fetch_frames


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._settings_path = rigapp.SETTINGS_PATH
        rigapp.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        self.rig = rigapp.Rig(sim=True)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), rigapp.make_handler(self.rig))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.rig.seq.request_stop()
        wait_for(lambda: not self.rig.seq.busy, 5)
        rigapp.SETTINGS_PATH = self._settings_path
        self.tmp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(f"http://{self.host}{path}", timeout=10) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def run_frames(self, n):
        self.assertIsNone(self.rig.set_settings({"sub_s": 1, "num_subs": n, "dither_every": 0}))
        self.assertIsNone(self.rig.command("start"))
        self.assertTrue(wait_for(lambda: self.rig.seq.busy, 2))
        self.assertTrue(wait_for(lambda: not self.rig.seq.busy))
        self.assertEqual((self.rig.seq.state, self.rig.seq.frames_done), ("Done", n), self.rig.status()["log"])

    def test_latest_frame_is_kept_and_served(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/latest.jpg")
        self.assertEqual(e.exception.code, 404)
        self.run_frames(2)
        self.assertTrue(wait_for(lambda: self.rig.latest and self.rig.latest[0] == "IMG_0002.JPG"))
        self.assertEqual(self.rig.status()["latest"]["file"], "IMG_0002.JPG")
        code, ctype, data = self.get("/latest.jpg?f=IMG_0002.JPG")
        self.assertEqual((code, ctype), (200, "image/jpeg"))
        self.assertEqual(data[:2], b"\xff\xd8")

    def test_card_listing_and_one_file(self):
        self.run_frames(2)
        files = json.loads(self.get("/files")[2])["files"]
        self.assertEqual([f["name"] for f in files], ["IMG_0001.CR2", "IMG_0001.JPG", "IMG_0002.CR2", "IMG_0002.JPG"])
        code, _, data = self.get("/file?folder=/sim&name=IMG_0002.CR2")
        self.assertEqual(data, b"sim raw IMG_0002.CR2\n")
        for bad in ("/file?folder=/sim&name=../x", "/file?folder=/../etc&name=x", "/file?folder=/sim&name=NOPE.CR2"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.get(bad)
            self.assertIn(e.exception.code, (500, 503))

    def test_fetch_tool_copies_a_range_and_skips_what_it_has(self):
        self.run_frames(3)
        dest = Path(self.tmp.name) / "night"
        with redirect_stdout(io.StringIO()):
            fetch_frames.main([str(dest), "--host", self.host, "--from", "IMG_0002", "--to", "3", "--raw-only"])
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["IMG_0002.CR2", "IMG_0003.CR2"])
        out = io.StringIO()
        with redirect_stdout(out):
            fetch_frames.main([str(dest), "--host", self.host])
        self.assertIn("2 already", out.getvalue())
        self.assertEqual(len(list(dest.iterdir())), 6)
        self.assertFalse(list(dest.glob("*.part")))


if __name__ == "__main__":
    unittest.main()
