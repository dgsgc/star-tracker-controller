import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rig import savefile


class SaveFile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "settings.json"

    def test_saves_and_leaves_no_spare_file(self):
        savefile.save_text(self.path, "one")
        savefile.save_text(self.path, "two ′")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "two ′")
        self.assertEqual(os.listdir(self.path.parent), ["settings.json"])

    def test_on_the_card_before_the_swap_and_again_after(self):
        order = []
        sync, swap = os.fsync, os.replace
        with mock.patch.object(savefile.os, "fsync", side_effect=lambda fd: (order.append("sync"), sync(fd))), \
             mock.patch.object(savefile.os, "replace", side_effect=lambda a, b: (order.append("swap"), swap(a, b))):
            savefile.save_text(self.path, "x")
        self.assertEqual(order, ["sync", "swap", "sync"])

    def test_a_failed_write_keeps_the_old_file(self):
        savefile.save_text(self.path, "old")
        with mock.patch.object(savefile.os, "fsync", side_effect=OSError("card full")):
            with self.assertRaises(OSError):
                savefile.save_text(self.path, "new")
        self.assertEqual(self.path.read_text(), "old")

    def test_settings_plans_and_home_all_use_it(self):
        from rig import app, home, plans
        for m in (app, home, plans):
            self.assertIs(m.save_text, savefile.save_text)


if __name__ == "__main__":
    unittest.main()
