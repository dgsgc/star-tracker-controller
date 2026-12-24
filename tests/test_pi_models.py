"""The parts that differ between Pi models, against pretend boards: which GPIO chip is the header's, and which link the
Wi-Fi chip hangs on."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rig.gpio import open_header_chip  # noqa: E402

BRCM = "gpio-brcmstb@107d508500"


class FakeLg:
    def __init__(self, labels, locked=()):
        self.labels, self.locked, self.open = labels, locked, set()

    def gpiochip_open(self, n):
        if n in self.locked:
            raise RuntimeError("no permission")
        self.open.add(n)
        return n

    def gpio_get_chip_info(self, h):
        return [0, 54, f"gpiochip{h}", self.labels[h]]

    def gpiochip_close(self, h):
        self.open.discard(h)


class HeaderChip(unittest.TestCase):
    def check(self, labels, want):
        lg = FakeLg(labels)
        self.assertEqual(open_header_chip(lg, sorted(labels)), want)
        self.assertEqual(lg.open, {want})          # the others are closed again

    def test_zero_and_3(self):
        self.check({0: "pinctrl-bcm2835", 1: "raspberrypi-exp-gpio"}, 0)

    def test_pi_4(self):
        self.check({0: "pinctrl-bcm2711", 1: "raspberrypi-exp-gpio"}, 0)

    def test_pi_5_new_system(self):
        self.check({0: "pinctrl-rp1", 10: BRCM}, 0)

    def test_pi_5_older_system(self):
        self.check({0: BRCM, 1: BRCM, 2: BRCM, 3: BRCM, 4: "pinctrl-rp1"}, 4)

    def test_name_as_bytes(self):
        self.check({0: BRCM.encode(), 4: b"pinctrl-rp1\0\0"}, 4)

    def test_never_uses_another_chip(self):
        lg = FakeLg({0: BRCM, 4: "pinctrl-rp1"}, locked=(4,))
        with self.assertRaisesRegex(RuntimeError, "40-pin header.*no permission"):
            open_header_chip(lg, [0, 4])
        self.assertEqual(lg.open, set())


class WifiHost(unittest.TestCase):
    def find(self, device, driver):
        """Run the watchdog's own find_host on a pretend /sys; returns 'host|driver folder name'."""
        text = (ROOT / "system" / "wifi-watchdog.sh").read_text()
        func = text[text.index("find_host() {"):]
        func = func[:func.index("\n}\n") + 3]
        with tempfile.TemporaryDirectory() as t:
            sys_ = Path(t).resolve() / "sys"
            dev = sys_ / "devices" / device
            dev.mkdir(parents=True)
            drv = sys_ / "bus/platform/drivers" / driver
            drv.mkdir(parents=True)
            (drv / "unbind").touch()
            host = Path(str(dev).split("/mmc_host/")[0])
            (host / "driver").symlink_to(drv)
            net = sys_ / "class/net/wlan0"
            net.mkdir(parents=True)
            (net / "device").symlink_to(dev)
            out = subprocess.run(["sh", "-uc", 'MMC_HOST=; MMC_DRV=\n' + func + 'find_host; echo "$MMC_HOST|${MMC_DRV##*/}"'],
                                 env={**os.environ, "SYS": str(sys_)}, capture_output=True, text=True)
            self.assertEqual(out.stderr, "")
            return out.stdout.strip()

    def test_zero_2_and_3(self):
        self.assertEqual(self.find("platform/soc/3f300000.mmcnr/mmc_host/mmc1/mmc1:0001/mmc1:0001:1", "mmc-bcm2835"),
                         "3f300000.mmcnr|mmc-bcm2835")

    def test_pi_4(self):
        self.assertEqual(self.find("platform/soc/fe300000.mmcnr/mmc_host/mmc1/mmc1:0001/mmc1:0001:1", "mmc-bcm2835"),
                         "fe300000.mmcnr|mmc-bcm2835")

    def test_pi_5(self):
        self.assertEqual(self.find("platform/axi/1001100000.mmc/mmc_host/mmc1/mmc1:0001/mmc1:0001:1", "sdhci-brcmstb"),
                         "1001100000.mmc|sdhci-brcmstb")

    def test_usb_stick_has_no_host(self):
        self.assertEqual(self.find("platform/soc/3f980000.usb/usb1/1-1/1-1:1.0", "dwc2"), "|")


if __name__ == "__main__":
    unittest.main()
