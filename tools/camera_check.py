#!/usr/bin/env python3
"""Camera check: does your camera work with Star Tracker Controller? About two minutes, indoors, lens cap on.

The same check is on the phone page: Settings → Check my camera. This is for doing it over SSH.

Before:  camera on, mode dial on B, lens switch on MF, USB lead in the Pi's data port, then
         sudo systemctl stop star-tracker-controller          (Star Tracker Controller itself must let go of the camera)
Run:     ~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py
After:   sudo systemctl start star-tracker-controller
Add --survey to only read the camera's controls (no exposure), as it does for makes other than Canon.
Add --try-bulb (makes other than Canon) to also take real exposures: one through libgphoto2's own Bulb control, then
one the way the rig does it. This is what shows whether that make works. It may switch the camera to save to its
memory card, and Nikon bodies switch themselves to M with the shutter speed on Bulb.
Pentax: needs tools/install_pentax.sh run first, and the camera's USB connection set to MSC. With --try-bulb it takes
one 10 s and one 30 s exposure; their RAWs are saved on the Pi.

Canon EOS: it takes one 2 s Bulb exposure (saved to the card; nothing is ever deleted) and, if the camera has live
view, nudges the focus one small step each way.
Other makes: it only reads the camera's controls (no exposure, nothing changed) and reports whether it offers Bulb
over USB, which is what's needed to add support for that make. Every check prints PASS, FAIL or SKIP, and the report at the end is ready
to paste into a GitHub issue, so others know which cameras work.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from rig import cameracheck  # noqa: E402


def main():
    try:
        r = subprocess.run(["systemctl", "is-active", "star-tracker-controller"], capture_output=True, text=True)
        if r.stdout.strip() == "active":
            print("Star Tracker Controller is running and holds the camera. First run:\n  sudo systemctl stop star-tracker-controller\n"
                  "then this check again, and afterwards:\n  sudo systemctl start star-tracker-controller")
            return 2
    except FileNotFoundError:
        pass
    print("Camera check\n")
    return cameracheck.run(survey_only="--survey" in sys.argv, trying="--try-bulb" in sys.argv)


if __name__ == "__main__":
    sys.exit(main())
