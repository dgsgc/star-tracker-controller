"""Cameras other than Canon EOS, against pretend ones: a pretend libgphoto2 for Nikon, Sony and Olympus, and a
pretend pktriggercord-cli program for Pentax. No real camera has been tried."""
import functools
import io
import os
import stat
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from rig import othercams as oc
from rig.camera import CameraError


@functools.lru_cache
def jpeg(w=600, h=400):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (w, h), (10, 12, 20)).save(out, "JPEG")
    return out.getvalue()


def dng(preview: bytes, order="<", pad=0) -> bytes:
    """A tiny TIFF laid out like a camera's DNG: a small thumbnail first, then the lossless RAW and the preview in
    their own directories."""
    lossless = b"\xff\xd8\xff\xc3\x00\x0b\x0e\x00\x10\x00\x10\x01\x01\x11\x00" + b"\x00" * (len(preview) + 5000)
    thumb = jpeg(16, 16)
    head = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, 8)
    subs_at = 8 + 2 + 12 * 3 + 4
    raw_ifd = subs_at + 8
    pre_ifd = raw_ifd + 2 + 12 * 2 + 4
    data = pre_ifd + 2 + 12 * 2 + 4
    t_at, r_at = data, data + len(thumb)
    p_at = r_at + len(lossless)

    def ifd(rows):
        return (struct.pack(order + "H", len(rows)) + b"".join(struct.pack(order + "HHII", *r) for r in rows)
                + struct.pack(order + "I", 0))
    return (head + ifd([(0x014A, 4, 2, subs_at), (0x0201, 4, 1, t_at), (0x0202, 4, 1, len(thumb))])
            + struct.pack(order + "II", raw_ifd, pre_ifd)
            + ifd([(0x0111, 4, 1, r_at), (0x0117, 4, 1, len(lossless))])
            + ifd([(0x0111, 4, 1, p_at), (0x0117, 4, 1, len(preview))])
            + thumb + lossless + preview + b"\x00" * pad)


class EmbeddedJpegTests(unittest.TestCase):
    def test_takes_the_preview_not_the_thumbnail_or_the_raw(self):
        p = jpeg()
        for order in "<>":
            self.assertEqual(oc.embedded_jpeg(dng(p, order)), p)

    def test_nonsense_is_refused_not_crashed_on(self):
        good = dng(jpeg())
        for bad in (b"", b"II", b"hello world, not a raw", b"II*\x00" + b"\xff" * 400, good[:60], good[:300]):
            oc.embedded_jpeg(bad)                       # must not raise
        self.assertIsNone(oc.embedded_jpeg(b"II*\x00" + b"\xff" * 400))

    def test_shrink(self):
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(oc.shrink(jpeg(6000, 4000)))).size, (1920, 1280))
        small = jpeg(1920, 1280)
        self.assertIs(oc.shrink(small), small)


class NamesTests(unittest.TestCase):
    def test_f_numbers(self):
        for text, want in (("f/2.8", "2.8"), ("F4.0", "4"), ("5,6", "5.6"), ("11", "11"), ("auto", None)):
            self.assertEqual(oc.f_number(text), want)

    def test_raw_plus_jpeg_names(self):
        for yes in ("NEF+Fine", "RAW+JPEG (Std)", "RAW & JPEG", "RAW + JPEG Fine", "NEF+Basic*"):
            self.assertTrue(oc.is_raw_plus_jpeg(yes), yes)
        for no in ("NEF (Raw)", "RAW", "JPEG Fine", "RAW+HEIF (Fine)", "RAW & HEIF", "Extra Fine"):
            self.assertFalse(oc.is_raw_plus_jpeg(no), no)
        self.assertEqual(oc.pick_raw_plus_jpeg(["NEF+Basic", "NEF+Fine*", "NEF+Fine", "RAW"]), "NEF+Fine")
        self.assertIsNone(oc.pick_raw_plus_jpeg(["RAW", "JPEG"]))


class Widget:
    def __init__(self, value, choices=None, readonly=False):
        self.value, self.choices, self.readonly = value, choices, readonly

    def get_value(self):
        return self.value

    def set_value(self, v):
        self.value = v

    def count_choices(self):
        return len(self.choices or [])

    def get_choice(self, i):
        return self.choices[i]

    def get_type(self):
        return 1 if self.choices else 0

    def get_readonly(self):
        return self.readonly


class PretendGp:
    """Enough of python-gphoto2 for one camera."""
    GP_WIDGET_RADIO, GP_WIDGET_MENU = 1, 2
    GP_EVENT_UNKNOWN, GP_EVENT_TIMEOUT, GP_EVENT_FILE_ADDED = 0, 1, 2
    GP_FILE_TYPE_NORMAL = 1
    GP_ERROR_CAMERA_BUSY, GP_ERROR_NOT_SUPPORTED = -110, -6

    class GPhoto2Error(Exception):
        def __init__(self, text="", code=-1):
            super().__init__(text)
            self.code = code

    def __init__(self, model, widgets, folder="/store_00010001/DCIM/100X", ext="NEF", order="RJ", single=True,
                 chatty=False, close_fails=0, open_fails=False, jpeg_size=(600, 400), files=True):
        gp = self
        self.widgets = {"bulb": Widget(2), **widgets}
        self.events, self.bulb_log, self.exits, self.shots = [], [], 0, 0

        def bulb(v):
            if v == 1 and open_fails:
                gp.bulb_log.append(("refused", time.monotonic()))
                raise gp.GPhoto2Error("I/O problem")
            if v == 0 and close_fails and sum(k == "close failed" for k, _ in gp.bulb_log) < close_fails:
                gp.bulb_log.append(("close failed", time.monotonic()))
                raise gp.GPhoto2Error("busy")
            gp.bulb_log.append((v, time.monotonic()))
            if v == 0 and files and any(k == 1 for k, _ in gp.bulb_log):
                gp.shots += 1
                names = {"R": f"DSC_{gp.shots:04d}.{ext}", "J": f"DSC_{gp.shots:04d}.JPG"}
                gp.events += [names[k] for k in order]

        class Config:
            def get_child_by_name(self, name):
                if name not in gp.widgets:
                    raise gp.GPhoto2Error(name)
                return gp.widgets[name]

        class Handle:
            def init(self):
                pass

            def exit(self):
                gp.exits += 1

            def get_abilities(self):
                return types.SimpleNamespace(model=model)

            def get_config(self):
                return Config()

            def set_config(self, cfg):
                v = gp.widgets["bulb"].value
                if v != 2:
                    gp.widgets["bulb"].value = 2
                    bulb(v)

            def get_single_config(self, name):
                if not single:
                    raise gp.GPhoto2Error("no", gp.GP_ERROR_NOT_SUPPORTED)
                return Widget(gp.widgets[name].value)

            def set_single_config(self, name, w):
                bulb(w.value)

            def wait_for_event(self, ms):
                if gp.events:
                    return gp.GP_EVENT_FILE_ADDED, types.SimpleNamespace(folder=folder, name=gp.events.pop(0))
                if chatty:                       # a stream of other events that never stops
                    return gp.GP_EVENT_UNKNOWN, None
                time.sleep(ms / 1000)
                return gp.GP_EVENT_TIMEOUT, None

            def file_get(self, folder, name, kind):
                data = jpeg(*jpeg_size) if name.endswith("JPG") else dng(jpeg())
                return types.SimpleNamespace(get_data_and_size=lambda: data)

            def folder_list_files(self, folder):
                return [("DSC_0001.NEF", None)] if folder == "/" else []

            def folder_list_folders(self, folder):
                return []

        self.Camera = Handle


def nikon(**kw):
    return PretendGp("Nikon DSC D7500", {
        "capturetarget": Widget("Internal RAM", ["Internal RAM", "Memory card"]),
        "iso": Widget("100", ["100", "800", "1600", "3200"]),
        "f-number": Widget("f/5.6", ["f/2.8", "f/4", "f/5.6"]),
        "imagequality": Widget("JPEG Fine", ["JPEG Fine", "NEF (Raw)", "NEF+Basic", "NEF+Fine"]),
        "expprogram": Widget("M", ["M", "P", "A", "S"], True),
        "focusmode": Widget("Manual", ["Manual", "AF-S"], True),
        "shutterspeed": Widget("1/125", ["1/125", "30", "Bulb"]),
        "batterylevel": Widget("80%")}, **kw)


def sony(target="card+sdram", **kw):
    return PretendGp("Sony Alpha-A7 III", {
        "capturetarget": Widget("sdram", ["sdram", "card", "card+sdram"] if target else ["sdram"]),
        "iso": Widget("Auto ISO", ["Auto ISO", "800", "3200"]),
        "f-number": Widget("f/2.8", ["f/2.8", "f/4"]),
        "imagequality": Widget("RAW+JPEG (Std)", ["JPEG", "RAW+JPEG (Std)"]),
        "expprogram": Widget("M", ["M"], True),
        "focusmode": Widget("AF-S", ["Manual", "AF-S"], True)}, folder="/", ext="ARW", **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.frames = Path(self.tmp.name) / "frames"

    def connect(self, gp):
        with mock.patch.dict(sys.modules, {"gphoto2": gp}):
            cam = oc.AutoCamera(self.frames, gp=gp, usb_root=self.tmp.name)
            cam.connect()
        self.addCleanup(cam.close)
        return cam


class BulbCameraTests(Base):
    def test_nikon_exposure_goes_to_the_card(self):
        gp = nikon()
        cam = self.connect(gp)
        self.assertIsInstance(cam.driver, oc.BulbCamera)
        self.assertFalse(cam.can_focus)
        self.assertEqual(gp.widgets["capturetarget"].value, "Memory card")
        for name, value in (("iso", "800"), ("aperture", "4"), ("imageformat", "RAW + Large Fine JPEG")):
            cam.ensure(name, value)
        self.assertEqual([gp.widgets[k].value for k in ("iso", "f-number", "imagequality")], ["800", "f/4", "NEF+Fine"])
        exp = cam.expose(0.5)
        self.assertTrue(exp.ok, exp.error)
        self.assertEqual(gp.widgets["shutterspeed"].value, "Bulb")
        opened = next(t for k, t in gp.bulb_log if k == 1)
        self.assertAlmostEqual(gp.bulb_log[-1][1] - opened, 0.5, delta=0.1)
        self.assertEqual([n for _, n in exp.files], ["DSC_0001.NEF", "DSC_0001.JPG"])
        self.assertFalse(self.frames.exists() and list(self.frames.iterdir()))
        self.assertTrue(cam.download(*exp.jpeg).startswith(b"\xff\xd8"))

    def test_without_single_settings_and_with_a_talkative_camera(self):
        gp = nikon(single=False, chatty=True)
        cam = self.connect(gp)
        cam.driver.FILE_WAIT_S = 1.0
        t = time.monotonic()
        exp = cam.expose(0.4)
        self.assertTrue(exp.ok, exp.error)
        self.assertAlmostEqual(exp.closed - exp.opened, 0.4, delta=0.15)
        self.assertLess(time.monotonic() - t, 3)

    def test_jpeg_first_still_gets_the_raw(self):
        exp = self.connect(nikon(order="JR")).expose(0.1)
        self.assertEqual(len(exp.files), 2)

    def test_stop_closes_the_shutter_early(self):
        gp = nikon()
        cam = self.connect(gp)
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()
        exp = cam.expose(30, cancel=stop)
        self.assertLess(exp.closed - exp.opened, 1)
        self.assertEqual(gp.bulb_log[-1][0], 0)

    def test_closing_is_tried_again(self):
        gp = nikon(close_fails=2)
        self.assertTrue(self.connect(gp).expose(0.1).ok)
        exp = self.connect(nikon(close_fails=99)).expose(0.1)
        self.assertFalse(exp.ok)
        self.assertIn("close the shutter", exp.error)

    def test_a_refused_start_is_closed_and_explained(self):
        exp = self.connect(nikon(open_fails=True)).expose(0.1)
        self.assertFalse(exp.ok)
        self.assertIn("M or B", exp.error)

    def test_no_files(self):
        cam = self.connect(nikon(files=False))
        cam.driver.FILE_WAIT_S = 0.3
        self.assertIn("no new photo", cam.expose(0.1).error)

    def test_raw_only_says_what_to_change(self):
        cam = self.connect(nikon(order="R"))
        cam.driver.FILE_WAIT_S = 0.3
        self.assertIn("RAW + JPEG", cam.expose(0.1).error)

    def test_sony_with_card_and_memory(self):
        gp = sony()
        cam = self.connect(gp)
        self.assertEqual(gp.widgets["capturetarget"].value, "card+sdram")
        exp = cam.expose(0.1)
        self.assertTrue(exp.ok, exp.error)
        self.assertTrue(cam.download(*exp.jpeg).startswith(b"\xff\xd8"))
        self.assertEqual(cam.driver.frames.list(), [])            # the RAW is on the card, not saved twice

    def test_sony_with_memory_only_saves_on_the_pi(self):
        cam = self.connect(sony(target=None))
        for n in (1, 2):
            exp = cam.expose(0.1)
            self.assertTrue(exp.ok, exp.error)
            self.assertTrue((self.frames / f"FRAME_{n:04d}.arw").is_file())
        self.assertIn(("/pi_frames", "FRAME_0002.arw"), cam.list_files())
        self.assertGreater(len(cam.download("/pi_frames", "FRAME_0001.arw")), 5000)

    def test_small_pictures_for_the_solver_only_when_asked(self):
        from PIL import Image
        cam = self.connect(nikon(jpeg_size=(5568, 3712)))
        for fmt, width in (("RAW + Smaller JPEG", 1920), ("RAW + Large Fine JPEG", 5568)):
            cam.ensure("imageformat", fmt)
            exp = cam.expose(0.1)
            self.assertEqual(Image.open(io.BytesIO(cam.download(*exp.jpeg))).size[0], width)

    def test_settings_page(self):
        cam = self.connect(nikon())
        d = cam.describe()
        self.assertEqual(d["settable"]["aperture"]["choices"], ["2.8", "4", "5.6"])
        self.assertEqual(d["settable"]["aperture"]["value"], "5.6")
        self.assertEqual(d["info"]["autoexposuremode"]["value"], "M")
        self.assertIn("not tested yet", d["warnings"][-1])
        self.assertFalse(any(w.startswith("Mode dial") for w in d["warnings"]))
        cam.set_setting("aperture", "2.8")
        self.assertEqual(cam.get("aperture"), "2.8")
        with self.assertRaises(CameraError):
            cam.set_setting("iso", "123")
        self.assertEqual(cam.status()["batterylevel"], "80%")

    def test_wrong_dial_and_autofocus_are_pointed_out(self):
        gp = sony()
        gp.widgets["expprogram"].value = "P"
        w = self.connect(gp).describe()["warnings"]
        self.assertTrue(w[0].startswith("Mode dial is on P"))
        self.assertTrue(any("manual focus" in x for x in w))

    def test_a_lens_without_aperture_control_is_left_alone(self):
        gp = nikon()
        del gp.widgets["f-number"]
        self.connect(gp).ensure("aperture", "4")

    def test_focus_is_by_hand(self):
        with self.assertRaisesRegex(CameraError, "by hand"):
            self.connect(nikon()).focus_move("Near", 1)

    def test_full_pi_card_stops_before_the_shutter(self):
        gp = nikon()
        cam = self.connect(gp)
        with mock.patch.object(oc.shutil, "disk_usage", return_value=types.SimpleNamespace(free=10)):
            exp = cam.expose(0.1)
        self.assertIn("nearly full", exp.error)
        self.assertEqual(gp.bulb_log, [])


class AutoCameraTests(Base):
    def test_canon_gets_its_own_driver_untouched(self):
        from rig.camera import Camera
        gp = PretendGp("Canon EOS 60D", {
            "eosremoterelease": Widget("None", ["None", "Press Full", "Release Full", "Release Half"]),
            "capturetarget": Widget("Internal RAM", ["Internal RAM", "Memory card"])})
        cam = self.connect(gp)
        self.assertIs(type(cam.driver), Camera)
        self.assertTrue(cam.can_focus)
        self.assertEqual(gp.widgets["capturetarget"].value, "Memory card")

    def test_fuji_and_cameras_without_bulb_are_refused_and_let_go(self):
        fuji = PretendGp("Fuji Fujifilm X-T3", {})
        plain = PretendGp("Nikon DSC D3000", {})
        del plain.widgets["bulb"]
        for gp, words in ((fuji, "Fujifilm"), (plain, "Bulb over USB")):
            with self.assertRaisesRegex(CameraError, words):
                self.connect(gp)
            self.assertEqual(gp.exits, 1)

    def test_nothing_connected(self):
        cam = oc.AutoCamera(self.frames, gp=nikon(), usb_root=self.tmp.name)
        self.assertFalse(cam.connected)
        self.assertTrue(cam.can_focus)
        with self.assertRaisesRegex(CameraError, "not connected"):
            cam.expose(1)
        cam.close()

    def test_finds_a_pentax_by_its_usb_number(self):
        for vendor, want in (("25fb\n", True), ("04a9\n", False)):
            d = Path(self.tmp.name) / "usb" / "1-1"
            d.mkdir(parents=True, exist_ok=True)
            (d / "idVendor").write_text(vendor)
            self.assertEqual(oc.pentax_plugged_in(str(d.parent)), want)


PRETEND_TOOL = '''#!{python}
import json, os, sys, time
a = sys.argv[1:]
here = os.path.dirname(os.path.abspath(__file__))
conf = json.load(open(here + "/conf.json"))
if conf.get("silent"):
    sys.exit(255)
print("pktriggercord-cli: %s Connected..." % conf["model"])
if "--status" in a:
    for k, v in conf["status"].items():
        print("%-32s: %s" % (k, v))
    sys.exit(0)
open(here + "/calls.txt", "a").write(json.dumps(a) + "\\n")
time.sleep(conf.get("sleep", 0))
out = a[a.index("-o") + 1] + "-0000.dng"
data = b"" if conf.get("empty") else open(here + "/photo.dng", "rb").read()
open(out, "wb").write(data)
'''


class PentaxBase(Base):
    def setUp(self):
        super().setUp()
        self.dir = Path(self.tmp.name) / "bin"
        self.dir.mkdir()
        self.preview = jpeg(6000, 4000)
        (self.dir / "photo.dng").write_bytes(dng(self.preview, ">"))
        tool = self.dir / "pktriggercord-cli"
        tool.write_text(PRETEND_TOOL.replace("{python}", sys.executable))
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
        self.conf()
        self.cam = oc.PentaxCamera(oc.PiFrames(self.frames), tool=str(tool))

    def conf(self, model="K-70", mode=7, **kw):
        import json
        status = {"current iso": 400, "fixed iso": 400, "current aperture": "4.0", "set aperture": "4.0",
                  "exposure mode": mode, "drive mode": "Single", "shake reduction": "on", "lens": "smc PENTAX-DA 35mm",
                  "battery": "7.61V 7.30V 0.00V 0.00V", "image format": "RAW+", "raw format": "DNG", "buffer mask": "0"}
        (self.dir / "conf.json").write_text(json.dumps({"model": model, "status": status, **kw}))

    def calls(self):
        import json
        return [json.loads(x) for x in (self.dir / "calls.txt").read_text().splitlines()]


class PentaxTests(PentaxBase):
    def test_photo_is_saved_on_the_pi(self):
        from PIL import Image
        self.cam.connect()
        self.cam.ensure("iso", "800")
        self.cam.ensure("aperture", "2.8")
        self.cam.ensure("imageformat", "RAW + Smaller JPEG")
        exp = self.cam.expose(30)
        self.assertTrue(exp.ok, exp.error)
        self.assertEqual(exp.files, [("/pi_frames", "FRAME_0001.dng"), ("/pi_frames", "FRAME_0001.jpg")])
        c = self.calls()[0]
        self.assertEqual([c[c.index(k) + 1] for k in ("-t", "-i", "-a", "--file_format")], ["30", "800", "2.8", "DNG"])
        self.assertEqual(Image.open(io.BytesIO(self.cam.download(*exp.jpeg))).size, (1920, 1280))
        self.cam.ensure("imageformat", "RAW + Large Fine JPEG")
        self.assertEqual(self.cam.download(*exp.jpeg), self.preview)
        self.assertEqual(self.cam.expose(30).files[0][1], "FRAME_0002.dng")
        self.assertEqual(sorted(p.name for p in self.frames.iterdir()), ["FRAME_0001.dng", "FRAME_0002.dng"])
        self.assertEqual(len(self.cam.list_files()), 2)

    def test_k70_timer_limits(self):
        self.cam.connect()
        self.cam.expose(2)
        c = self.calls()[0]
        self.assertEqual(c[c.index("-t") + 1], "10")
        self.assertIn("20 minutes", self.cam.expose(1500).error)
        self.assertEqual(len(self.calls()), 1)

    def test_older_body_can_take_short_frames(self):
        self.conf(model="K-5")
        self.cam.connect()
        self.cam.expose(2)
        c = self.calls()[0]
        self.assertEqual(c[c.index("-t") + 1], "2")

    def test_bodies_whose_timer_cant_be_set_are_refused(self):
        for m in ("KP", "K-3II", "K-3III", "645Z"):
            self.conf(model=m)
            with self.assertRaisesRegex(CameraError, "isn't supported"):
                self.cam.connect()
            self.assertFalse(self.cam.connected)

    def test_stop_waits_for_the_frame(self):
        self.conf(sleep=0.6)
        self.cam.connect()
        stop = threading.Event()
        stop.set()
        t = time.monotonic()
        exp = self.cam.expose(10, cancel=stop)
        self.assertGreater(time.monotonic() - t, 0.6)
        self.assertTrue(exp.ok)
        self.assertGreaterEqual(exp.closed - exp.opened, 0.6)      # so nothing moves before the photo is here

    def test_no_photo_and_no_answer(self):
        self.cam.connect()
        self.conf(empty=True)
        exp = self.cam.expose(10)
        self.assertFalse(exp.ok)
        self.assertIn("gave no photo", exp.error)
        self.assertEqual(list(self.frames.iterdir()), [])
        self.conf(silent=True)
        with self.assertRaisesRegex(CameraError, "MSC"):
            self.cam.status()

    def test_a_photo_never_handed_over_doesnt_hang(self):
        self.cam.connect()
        self.conf(sleep=30)
        self.cam.READOUT_S = -9.5                                  # 10 s frame: gives up after half a second
        exp = self.cam.expose(10)
        self.assertIn("didn't hand it over", exp.error)

    def test_page(self):
        self.cam.connect()
        d = self.cam.describe()
        self.assertEqual(d["info"]["autoexposuremode"]["value"], "B")
        self.assertIn("4", d["settable"]["aperture"]["choices"])
        self.assertTrue(any("Shake reduction" in w for w in d["warnings"]))
        self.assertEqual(self.cam.status()["batterylevel"], "7.61V")
        self.conf(mode=6)
        self.assertTrue(self.cam.describe()["warnings"][0].startswith("Mode dial is on M"))

    def test_tool_not_installed(self):
        with self.assertRaisesRegex(CameraError, "install_pentax"):
            oc.PentaxCamera(oc.PiFrames(self.frames), tool="no-such-tool-here").connect()


class CameraCheckTests(PentaxBase):
    """tools/camera_check.py on the pretend K-70 and Nikon."""
    def run_check(self, fn, *argv):
        from tools import camera_check as cc
        cc.results.clear()
        with mock.patch.object(sys, "argv", ["camera_check.py", *argv]), \
             mock.patch.dict(os.environ, {"RIG_DATA": self.tmp.name}), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            fn(cc)
        return {n: s for n, s, _ in cc.results}, out.getvalue()

    def test_pentax_report(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.dir}:{os.environ['PATH']}"}):
            st, text = self.run_check(lambda cc: cc.pentax_check("test"), "--try-bulb")
        self.assertNotIn("FAIL", st.values(), text)
        self.assertEqual(st["the rig's own exposure (30 s)"], "PASS")
        self.assertIn("Pentax K-70  ->  works", text)

    def test_other_make_through_the_rigs_driver(self):
        gp = nikon(jpeg_size=(1920, 1280))
        with mock.patch.dict(sys.modules, {"gphoto2": gp}), mock.patch.object(oc, "pentax_plugged_in", lambda *_: False):
            st, text = self.run_check(lambda cc: cc.try_rig_driver(gp))
        self.assertNotIn("FAIL", st.values(), text)


if __name__ == "__main__":
    unittest.main()
