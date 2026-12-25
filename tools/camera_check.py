#!/usr/bin/env python3
"""Camera check: does your camera work with Star Tracker Controller? About two minutes, indoors, lens cap on.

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
import io
import os
import platform
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

results = []          # (name, status, detail)


def check(name, status, detail=""):
    results.append((name, status, detail))
    print(f"  {status:<4}  {name}{': ' + detail if detail else ''}", flush=True)


def report(model, versions, verdict=None):
    worst = "FAIL" if any(s == "FAIL" for _, s, _ in results) else "PASS"
    outcome = verdict or ("works" if worst == "PASS" else "problems found")
    print("\n----- paste from here into an issue -----")
    print(f"Camera check: {model or 'camera not found'}  ->  {outcome}")
    print(f"System: {versions}")
    for name, status, detail in results:
        print(f"- {status} {name}{': ' + detail if detail else ''}")
    print("----- to here -----")
    return 0 if worst == "PASS" and not verdict else 1


SURVEY = ("bulb", "shutterspeed", "shutterspeed2", "exposuretime", "autoexposuremode", "expprogram",
          "exposureprogram", "capturetarget", "eosremoterelease", "manualfocusdrive", "manualfocus", "iso",
          "imageformat", "imagequality", "batterylevel", "viewfinder", "liveviewsize")


def survey(gp):
    """Read-only look at any camera's controls. Returns (model, firmware, manufacturer, {name: (value, choices)})."""
    cam = gp.Camera()
    cam.init()
    try:
        summary = str(cam.get_summary())
        def line(key):
            return next((ln.split(":", 1)[1].strip() for ln in summary.splitlines()
                         if ln.strip().startswith(key + ":")), None)
        cfg = cam.get_config()
        found = {}
        for name in SURVEY:
            try:
                w = cfg.get_child_by_name(name)
            except gp.GPhoto2Error:
                continue
            choices = []
            if w.get_type() in (gp.GP_WIDGET_RADIO, gp.GP_WIDGET_MENU):
                choices = [w.get_choice(i) for i in range(w.count_choices())]
            try:
                value = w.get_value()
            except gp.GPhoto2Error:
                value = None
            found[name] = (value, choices)
        return line("Model"), line("Version"), line("Manufacturer"), found
    finally:
        cam.exit()


def other_make(model, maker, found):
    """Report for a camera that isn't driven like a Canon EOS: what it offers for Bulb over USB."""
    if "eosremoterelease" not in found:
        print("  This isn't a Canon EOS with the EOS remote release, so Star Tracker Controller uses its driver for other makes, which is not tested yet.")
    print("  Reading its controls (no exposure, nothing changed):")
    bulb_speeds = {k: [c for c in ch if "bulb" in str(c).lower() or str(c).lower() in ("b", "time")]
                   for k, (_, ch) in found.items() if k in ("shutterspeed", "shutterspeed2", "exposuretime")}
    canon = "eosremoterelease" in found
    has_toggle = "bulb" in found or canon
    how = "Canon EOS remote release ('eosremoterelease')" if canon else "the 'bulb' control"
    if has_toggle:
        check("Bulb control over USB", "PASS", f"{how}: the camera library can open and close the shutter")
    else:
        check("Bulb control over USB", "FAIL", "no 'bulb' or EOS remote release: this body probably can't do Bulb "
              "over USB")
    speeds = {k: v for k, v in bulb_speeds.items() if v}
    check("Bulb as a shutter speed", "PASS" if speeds else "SKIP",
          "; ".join(f"{k}: {', '.join(map(str, v))}" for k, v in speeds.items()) or "none listed")
    for name in ("autoexposuremode", "expprogram", "exposureprogram", "capturetarget", "manualfocusdrive",
                 "manualfocus", "iso", "imageformat", "imagequality", "viewfinder"):
        if name in found:
            value, choices = found[name]
            more = f" (choices: {', '.join(map(str, choices[:12]))}{', ...' if len(choices) > 12 else ''})" if choices else ""
            check(f"control '{name}'", "INFO", f"now {value}{more}")
    verdict = ("Canon EOS: run the check without --survey for the full test" if canon else
               "looks possible: Bulb is offered over USB. Run it again with --try-bulb"
               if has_toggle else "Bulb over USB not offered")
    if not canon and has_toggle and "--try-bulb" not in sys.argv:
        print("\n  To test a real exposure, run the check again with --try-bulb (one 2 s frame on the card).")
    print(f"\n  Verdict: {verdict}")
    return verdict


def try_bulb(gp, seconds=2.0):
    """One Bulb exposure through libgphoto2's 'bulb' control (Nikon, Sony, Olympus/OM, Panasonic, Pentax,
    Fujifilm). Never deletes anything. Returns a short verdict."""
    print(f"\n  Trying a {seconds:g} s exposure with the 'bulb' control (it goes on the card)...", flush=True)
    cam = gp.Camera()
    cam.init()
    files, opened, closed = [], None, None

    def drain(ms):
        end = time.monotonic() + ms / 1000 + 0.5        # some makes send other events without end
        etype, data = cam.wait_for_event(ms)
        while etype != gp.GP_EVENT_TIMEOUT and time.monotonic() < end:
            if etype == gp.GP_EVENT_FILE_ADDED:
                files.append((data.folder, data.name))
            etype, data = cam.wait_for_event(1)

    def set_value(name, value):
        cfg = cam.get_config()
        w = cfg.get_child_by_name(name)
        w.set_value(value)
        cam.set_config(cfg)

    try:
        cfg = cam.get_config()
        # Save to the card where the camera lets us choose (Nikon, Sony and others default to their own memory).
        try:
            w = cfg.get_child_by_name("capturetarget")
            choices = [w.get_choice(i) for i in range(w.count_choices())]
            card = next((c for c in choices if "card" in str(c).lower()), None)
            if card and w.get_value() != card:
                set_value("capturetarget", card)
                check("save to the card (capturetarget)", "INFO", f"set to {card}")
        except gp.GPhoto2Error:
            pass
        # Olympus/OM and others need the shutter speed on Bulb with the dial on M.
        try:
            w = cfg.get_child_by_name("shutterspeed")
            choices = [w.get_choice(i) for i in range(w.count_choices())]
            bulb = next((c for c in choices if str(c).lower() == "bulb"), None)
            if bulb and w.get_value() != bulb:
                set_value("shutterspeed", bulb)
                check("shutter speed set to Bulb", "INFO", str(bulb))
        except gp.GPhoto2Error:
            pass
        drain(50)
        files.clear()
        try:
            set_value("bulb", 1)
            opened = time.monotonic()
        except gp.GPhoto2Error as e:
            check("Bulb start over USB", "FAIL", f"{e} (dial on M or B? autofocus off?)")
            return "Bulb start refused"
        try:
            while time.monotonic() - opened < seconds:
                drain(100)
        finally:
            try:
                set_value("bulb", 0)
            except gp.GPhoto2Error as e:
                check("Bulb end over USB", "FAIL", f"{e}: switch the camera off and on to close the shutter")
            closed = time.monotonic()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not any(n.lower().endswith((".jpg", ".jpeg")) for _, n in files):
            drain(200)
        drain(1000)
        held = closed - opened
        names = [n for _, n in files]
        if not files:
            check("Bulb exposure over USB", "FAIL", f"shutter held {held:.1f} s but the camera reported no new files")
            return "Bulb started and ended, but no files were reported"
        check("Bulb exposure over USB", "PASS" if abs(held - seconds) < 1.0 else "FAIL",
              f"held {held:.1f} s, files {', '.join(names)}")
        jpegs = [(f, n) for f, n in files if n.lower().endswith((".jpg", ".jpeg"))]
        raw = any(not n.lower().endswith((".jpg", ".jpeg")) for n in names)
        check("RAW and JPEG both saved", "PASS" if (raw and jpegs) else "FAIL",
              "" if (raw and jpegs) else "set the image quality to RAW + JPEG and try again")
        on_card = all(f.startswith("/store_") for f, _ in files)
        check("files on the memory card", "PASS" if on_card else "INFO", ", ".join(sorted({f for f, _ in files}))
              + ("" if on_card else " (the camera's own memory: the rig saves these on the Pi)"))
        if jpegs:
            from PIL import Image
            t = time.monotonic()
            data = bytes(cam.file_get(*jpegs[-1], gp.GP_FILE_TYPE_NORMAL).get_data_and_size())
            dt = time.monotonic() - t
            w, h = Image.open(io.BytesIO(data)).size
            check("JPEG copied to the Pi (for plate solving)", "PASS",
                  f"{w} x {h}, {len(data) // 1024} KB in {dt:.1f} s")
        ok = all(s != "FAIL" for _, s, _ in results)
        return ("Bulb over USB works" if ok
                else "Bulb over USB partly works (see the FAIL lines)")
    finally:
        cam.exit()


def frames_folder():
    from pathlib import Path
    return Path(os.environ.get("RIG_DATA", os.path.expanduser("~/star-tracker-controller-data"))) / "frames"


def rig_exposure(cam, seconds, label="the rig's own exposure"):
    """One exposure through the rig's driver for this make, with everything a run needs from it."""
    t = time.monotonic()
    exp = cam.expose(seconds)
    took = time.monotonic() - t
    names = ", ".join(n for _, n in exp.files) or "no files"
    if not exp.ok:
        check(f"{label} ({seconds:g} s)", "FAIL", f"{exp.error or 'failed'} [{names}]")
        return False
    check(f"{label} ({seconds:g} s)", "PASS", f"{names}; {took:.0f} s in all, so {took - seconds:.0f} s besides the "
          "exposure")
    raws = [f for f in exp.files if not f[1].lower().endswith((".jpg", ".jpeg"))]
    check("RAW kept", "PASS" if raws else "INFO", ", ".join(f"{f}/{n}" for f, n in raws) or
          "only a JPEG was reported: look on the camera's card for the RAW")
    from PIL import Image
    im = Image.open(io.BytesIO(cam.download(*exp.jpeg)))
    im.load()
    check("picture for plate solving", "PASS" if im.size[0] >= 1000 else "FAIL", f"{im.size[0]} x {im.size[1]}")
    return True


def pentax_check(versions):
    """Pentax K bodies, through the rig's own driver."""
    from rig.camera import CameraError
    from rig.othercams import PentaxCamera, PiFrames
    cam = PentaxCamera(PiFrames(frames_folder()))
    try:
        cam.connect()
    except CameraError as e:
        check("connect over USB", "FAIL", str(e))
        return report("Pentax", versions)
    model = f"Pentax {cam.model}"
    check("connect over USB", "PASS", model)
    d = cam.describe()
    for v in list(d["info"].values()) + list(d["settable"].values()):
        check(v["label"], "INFO", str(v["value"]))
    for key in ("current aperture", "image format", "raw format", "drive mode", "shake reduction", "buffer mask"):
        if key in cam._seen:
            check(key, "INFO", cam._seen[key])
    if d["info"]["autoexposuremode"]["value"] != "B":
        check("mode dial reads B", "FAIL", f"it reads {d['info']['autoexposuremode']['value']}: turn it to B and "
              "run the check again")
        return report(model, versions)
    check("mode dial reads B", "PASS")
    if "--try-bulb" not in sys.argv:
        print("\n  To take two real exposures, run the check again with --try-bulb.")
        return report(model, versions, "answers over USB; exposures not tried")
    cam.ensure("iso", "800")
    print("  Taking a 10 s and a 30 s exposure (saved on the Pi)...", flush=True)
    good = rig_exposure(cam, 10) and rig_exposure(cam, 30)
    s = cam.status()
    check("answers after the exposures", "PASS", f"ISO {cam._seen.get('current iso')}, battery {s['batterylevel']}")
    return report(model, versions, None if good else "exposures don't work yet (see the FAIL lines)")


def try_rig_driver(gp):
    """After try_bulb: the same camera through the driver a run uses."""
    from rig.othercams import AutoCamera
    cam = AutoCamera(frames_folder(), gp=gp)
    cam.connect()
    try:
        cam.ensure("imageformat", "RAW + JPEG")
        d = cam.describe()
        check("settings the rig can change", "INFO", ", ".join(k for k, v in d["settable"].items() if not v["readonly"]))
        for w in d["warnings"][:-1]:
            check("camera set up for the rig", "INFO", w)
        return rig_exposure(cam, 2) and rig_exposure(cam, 10)
    finally:
        cam.close()


def main():
    model = None
    versions = f"Python {platform.python_version()}, {platform.machine()}"
    try:
        r = subprocess.run(["systemctl", "is-active", "star-tracker-controller"], capture_output=True, text=True)
        if r.stdout.strip() == "active":
            print("Star Tracker Controller is running and holds the camera. First run:\n  sudo systemctl stop star-tracker-controller\n"
                  "then this check again, and afterwards:\n  sudo systemctl start star-tracker-controller")
            return 2
    except FileNotFoundError:
        pass

    print("Camera check\n")
    from rig.othercams import pentax_plugged_in
    if pentax_plugged_in():
        return pentax_check(versions)
    if shutil.which("pktriggercord-cli"):
        check("Pentax", "INFO", "none found. If yours is plugged in: switch it on, set its USB connection to MSC, then "
              "unplug it and plug it in again")
    try:
        import gphoto2 as gp
        versions += f", libgphoto2 {gp.gp_library_version(gp.GP_VERSION_SHORT)[0]}, python-gphoto2 {gp.__version__}"
        check("camera library (gphoto2)", "PASS")
    except Exception as e:
        check("camera library (gphoto2)", "FAIL", f"{e}: run the installer again")
        return report(model, versions)

    from rig.camera import Camera, CameraError, bulb_in_m, config_warnings
    try:
        model, firmware, maker, found = survey(gp)
    except Exception as e:
        check("connect over USB", "FAIL", f"{e}. Is it on, on the Pi's data port, and not asleep?")
        return report(model, versions)
    if firmware:
        versions += f", camera firmware {firmware}"
    print(f"  Camera: {model or 'unknown model'}" + (f" ({maker})" if maker else ""))
    if "eosremoterelease" not in found or "--survey" in sys.argv:
        check("connect over USB", "PASS")
        verdict = other_make(model, maker, found)
        if "--try-bulb" in sys.argv:
            if "eosremoterelease" in found:
                print("\n  --try-bulb is for makes other than Canon: run the check without it for the full test.")
            elif "bulb" in found:
                try:
                    verdict = try_bulb(gp)
                    if try_rig_driver(gp):
                        verdict = "works with the rig's driver for other makes"
                except Exception as e:
                    check("Bulb exposure over USB", "FAIL", str(e))
                    verdict = "Bulb test failed with an error"
            else:
                print("\n  --try-bulb skipped: the camera offers no 'bulb' control.")
        return report(model, versions, verdict)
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
    elif mode in ("Manual", "M") and bulb_in_m(found.get("shutterspeed", (None, []))[1]):
        check("mode dial reads B", "PASS", "dial on M with Bulb as a shutter speed: the rig sets it itself")
        mode = "Bulb"
    elif mode in ("Manual", "M"):
        check("mode dial reads B", "FAIL", "it reads M, and this camera has no Bulb shutter speed in M: turn the "
              "dial to B and run the check again")
    else:
        check("mode dial reads B", "FAIL", f"it reads {mode}: turn the dial to B (or M on cameras with no B on "
              "the dial) and run the check again")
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
    for w in config_warnings(values, bulb_in_m(found.get("shutterspeed", (None, []))[1])):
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
                if "large" in str(values.get("imageformat", "")).lower():
                    print(f"  Tip: enter {w} as 'Sensor width (pixels)' in Settings (the full-size JPEG's width)")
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
