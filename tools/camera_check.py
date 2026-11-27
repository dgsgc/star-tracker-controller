#!/usr/bin/env python3
"""Camera check: does your camera work with Tracker Pilot? About two minutes, indoors, lens cap on.

Before:  camera on, mode dial on B, lens switch on MF, USB lead in the Pi's data port, then
         sudo systemctl stop tracker-pilot          (Tracker Pilot itself must let go of the camera)
Run:     ~/tracker-pilot/venv/bin/python ~/tracker-pilot/tools/camera_check.py
After:   sudo systemctl start tracker-pilot

It takes one 2 s Bulb exposure (saved to the card; nothing is ever deleted) and, if the camera has live view,
nudges the focus one small step each way. Every check prints PASS, FAIL or SKIP, and the report at the end is ready
to paste into a GitHub issue, so others know which cameras work.
"""
import io
import os
import platform
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

results = []          # (name, status, detail)


def check(name, status, detail=""):
    results.append((name, status, detail))
    print(f"  {status:<4}  {name}{': ' + detail if detail else ''}", flush=True)


def report(model, versions):
    worst = "FAIL" if any(s == "FAIL" for _, s, _ in results) else "PASS"
    print("\n----- paste from here into an issue -----")
    print(f"Camera check: {model or 'camera not found'}  ->  {'works' if worst == 'PASS' else 'problems found'}")
    print(f"System: {versions}")
    for name, status, detail in results:
        print(f"- {status} {name}{': ' + detail if detail else ''}")
    print("----- to here -----")
    return 0 if worst == "PASS" else 1


def main():
    model = None
    versions = f"Python {platform.python_version()}, {platform.machine()}"
    try:
        r = subprocess.run(["systemctl", "is-active", "tracker-pilot"], capture_output=True, text=True)
        if r.stdout.strip() == "active":
            print("Tracker Pilot is running and holds the camera. First run:\n  sudo systemctl stop tracker-pilot\n"
                  "then this check again, and afterwards:\n  sudo systemctl start tracker-pilot")
            return 2
    except FileNotFoundError:
        pass

    print("Camera check\n")
    try:
        import gphoto2 as gp
        versions += f", libgphoto2 {gp.gp_library_version(gp.GP_VERSION_SHORT)[0]}, python-gphoto2 {gp.__version__}"
        check("camera library (gphoto2)", "PASS")
    except Exception as e:
        check("camera library (gphoto2)", "FAIL", f"{e}: run the installer again")
        return report(model, versions)

    from rig.camera import Camera, CameraError, config_warnings
    cam = Camera()

    # ---- connection and the remote release ----
    try:
        cam.connect()
        check("connect over USB", "PASS")
    except CameraError as e:
        msg = str(e)
        if "release" in msg:
            check("connect over USB", "PASS")
            check("remote shutter (eosremoterelease)", "FAIL",
                  f"{msg}. Bulb over USB needs a Canon EOS with the EOS remote release")
        else:
            check("connect over USB", "FAIL", f"{msg}. Is it on, on the Pi's data port, and not asleep?")
        return report(model, versions)
    except Exception as e:
        check("connect over USB", "FAIL", str(e))
        return report(model, versions)

    try:
        summary = str(cam._cam.get_summary())
        model = next((ln.split(":", 1)[1].strip() for ln in summary.splitlines() if ln.startswith("Model:")), None)
        firmware = next((ln.split(":", 1)[1].strip() for ln in summary.splitlines()
                         if ln.lower().startswith("device version:")), None)
        if firmware:
            versions += f", camera firmware {firmware}"
    except Exception:
        pass
    print(f"  Camera: {model or 'unknown model'}")
    check("remote shutter (eosremoterelease)", "PASS", f"press {cam._press!r}, release {' + '.join(cam._release)}")

    try:
        target = cam.get("capturetarget")
        check("saves to the memory card", "PASS" if "card" in str(target).lower() else "FAIL", str(target))
    except Exception as e:
        check("saves to the memory card", "FAIL", str(e))

    # ---- settings the rig reads and sets ----
    values = {}
    for key, label in (("autoexposuremode", "mode dial"), ("iso", "ISO"), ("aperture", "aperture"),
                       ("imageformat", "image format"), ("drivemode", "drive mode"), ("batterylevel", "battery"),
                       ("availableshots", "shots left"), ("lensname", "lens")):
        try:
            values[key] = cam.get(key)
        except Exception:
            values[key] = None
    mode = values["autoexposuremode"]
    if mode is None:
        check("mode dial reads B", "FAIL", "the camera doesn't report its mode dial (autoexposuremode)")
    elif mode == "Bulb":
        check("mode dial reads B", "PASS")
    else:
        check("mode dial reads B", "FAIL", f"it reads {mode}: turn the dial to B and run the check again "
              "(cameras with no B on the dial aren't supported yet)")
    read = [f"{k} {v}" for k, v in values.items() if v not in (None, "") and k != "autoexposuremode"]
    missing = [k for k in ("iso", "imageformat", "batterylevel") if values.get(k) in (None, "")]
    check("reads settings", "FAIL" if missing else "PASS",
          ("; ".join(read) or "nothing") + (f" (missing: {', '.join(missing)})" if missing else ""))
    try:
        d = cam.describe()
        can_set = [k for k, w in d["settable"].items() if not w["readonly"]]
        check("settings the page can change", "PASS" if "iso" in can_set else "FAIL", ", ".join(can_set) or "none")
    except Exception as e:
        check("settings the page can change", "FAIL", str(e))
    for w in config_warnings(values):
        check("camera set up for the rig", "FAIL", w)

    # ---- one Bulb exposure ----
    if mode == "Bulb":
        print("  Taking a 2 s exposure (it goes on the card)...", flush=True)
        try:
            exp = cam.expose(2.0)
            held = (exp.closed - exp.opened) if exp.closed else 0
            names = [n for _, n in exp.files]
            if exp.ok:
                check("Bulb exposure over USB", "PASS", f"held {held:.1f} s, files {', '.join(names)}")
                raw = any(not n.lower().endswith((".jpg", ".jpeg")) for n in names)
                check("RAW and JPEG both saved", "PASS" if raw else "FAIL",
                      "" if raw else "only a JPEG: set the image format to RAW + JPEG")
                t = time.monotonic()
                data = cam.download(*exp.jpeg)
                dt = time.monotonic() - t
                from PIL import Image
                w, h = Image.open(io.BytesIO(data)).size
                check("JPEG copied to the Pi (for plate solving)", "PASS",
                      f"{w} x {h}, {len(data) // 1024} KB in {dt:.1f} s")
            else:
                check("Bulb exposure over USB", "FAIL", exp.error or "no new files")
        except Exception as e:
            check("Bulb exposure over USB", "FAIL", str(e))
    else:
        check("Bulb exposure over USB", "SKIP", "mode dial not on B")

    # ---- focus (Canon live view + a focus-by-wire lens) ----
    try:
        cam._widget("manualfocusdrive")
        has_drive = True
    except Exception:
        has_drive = False
    if not has_drive:
        check("focus from the page", "SKIP", "the camera has no remote focus drive (manualfocusdrive)")
    else:
        print("  Watch the front of the lens: it should move a little out and back...", flush=True)
        try:
            cam.focus_move("Near", 2, 2)
            cam.focus_move("Far", 2, 2)
            check("focus from the page", "PASS",
                  "commands accepted (only a focus-by-wire STM lens on MF moves; say in the issue if yours moved)")
        except Exception as e:
            check("focus from the page", "FAIL", str(e))

    cam.close()
    return report(model, versions)


if __name__ == "__main__":
    sys.exit(main())
