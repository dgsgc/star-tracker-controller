"""The camera check's --try-bulb exposure, with a fake gphoto2 camera. Needs Pillow."""
import io
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rig import cameracheck as camera_check  # noqa: E402

TIMEOUT, FILE_ADDED = 0, 2


def tiny_jpeg(w=120, h=80):
    from PIL import Image
    b = io.BytesIO()
    Image.new("L", (w, h)).save(b, "JPEG")
    return b.getvalue()


class Widget:
    def __init__(self, value, choices=()):
        self.value, self.choices = value, list(choices)

    def get_value(self):
        return self.value

    def set_value(self, v):
        self.value = v

    def count_choices(self):
        return len(self.choices)

    def get_choice(self, i):
        return self.choices[i]


class FakeGp:
    GP_EVENT_TIMEOUT, GP_EVENT_FILE_ADDED, GP_FILE_TYPE_NORMAL = TIMEOUT, FILE_ADDED, 1

    class GPhoto2Error(Exception):
        pass

    def __init__(self, folder="/store_00010001/DCIM/100NIKON", refuse=False, with_target=True):
        gp = self
        self.widgets = {"bulb": Widget(0), "shutterspeed": Widget("1/125", ["30", "Bulb", "1/125"])}
        if with_target:
            self.widgets["capturetarget"] = Widget("Internal RAM", ["Internal RAM", "Memory card"])
        self.log, self.events = [], []

        class Config:
            def get_child_by_name(self, name):
                if name not in gp.widgets:
                    raise gp.GPhoto2Error(name)
                return gp.widgets[name]

        class Camera:
            def init(self):
                pass

            def exit(self):
                pass

            def get_config(self):
                return Config()

            def set_config(self, cfg):
                v = gp.widgets["bulb"].value
                gp.log.append(("bulb", v))
                if v == 1 and refuse:
                    raise gp.GPhoto2Error("refused")
                if v == 0 and gp.log.count(("bulb", 1)):
                    gp.events += [(FILE_ADDED, types.SimpleNamespace(folder=folder, name="DSC_0001.NEF")),
                                  (FILE_ADDED, types.SimpleNamespace(folder=folder, name="DSC_0001.JPG"))]

            def wait_for_event(self, ms):
                return gp.events.pop(0) if gp.events else (TIMEOUT, None)

            def file_get(self, folder, name, kind):
                data = tiny_jpeg()
                return types.SimpleNamespace(get_data_and_size=lambda: data)

        self.Camera = Camera


class TryBulbTests(unittest.TestCase):
    def setUp(self):
        camera_check.results.clear()

    def statuses(self):
        return {name: status for name, status, _ in camera_check.results}

    def test_good_camera(self):
        gp = FakeGp()
        verdict = camera_check.try_bulb(gp, seconds=0.3)
        self.assertIn("works", verdict)
        st = self.statuses()
        self.assertEqual(st["Bulb exposure over USB"], "PASS")
        self.assertEqual(st["RAW and JPEG both saved"], "PASS")
        self.assertEqual(st["files on the memory card"], "PASS")
        self.assertEqual(st["JPEG copied to the Pi (for plate solving)"], "PASS")
        self.assertEqual(gp.widgets["capturetarget"].value, "Memory card")
        self.assertEqual(gp.widgets["shutterspeed"].value, "Bulb")
        self.assertEqual([v for _, v in gp.log if _ == "bulb"][-2:], [1, 0])

    def test_files_in_camera_memory_are_flagged(self):
        camera_check.try_bulb(FakeGp(folder="/", with_target=False), seconds=0.2)
        self.assertEqual(self.statuses()["files on the memory card"], "INFO")

    def test_refused_start(self):
        verdict = camera_check.try_bulb(FakeGp(refuse=True), seconds=0.2)
        self.assertIn("refused", verdict)
        self.assertEqual(self.statuses()["Bulb start over USB"], "FAIL")


if __name__ == "__main__":
    unittest.main()
