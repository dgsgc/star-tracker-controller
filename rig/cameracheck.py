"""Does this camera work with the rig? The checks behind Settings → Check my camera and tools/camera_check.py.

One check at a time: run() fills `results` and `outcome`, and calls `on_line` after each line if it's set. The report is
made to be posted in public, so it holds no serial number, owner name or path on the Pi.
"""
from __future__ import annotations

import io
import os
import platform
import re
import shutil
import threading
import time


results = []          # (name, status, detail)
outcome = {}          # model, text (the report to post), can_try (another make that offers Bulb), tried, ok
on_line = None
expected = []         # the checks this kind of camera gets, in order, so the page can list them before they're done

_LIBRARY = ["camera library (gphoto2)", "connect over USB"]
CANON = _LIBRARY + ["remote shutter (eosremoterelease)", "saves to the memory card", "mode dial reads B", "reads settings",
                    "settings the page can change", "Bulb exposure over USB", "RAW and JPEG both saved",
                    "JPEG copied to the Pi (for plate solving)", "focus from the page"]
OTHER = _LIBRARY + ["Bulb control over USB", "Bulb as a shutter speed"]
OTHER_TRY = OTHER + ["Bulb exposure over USB", "RAW and JPEG both saved", "files on the memory card",
                     "JPEG copied to the Pi (for plate solving)", "the rig's own exposure (2 s)", "RAW kept",
                     "picture for plate solving", "the rig's own exposure (10 s)"]
PENTAX = ["connect over USB", "mode dial reads B"]
PENTAX_TRY = PENTAX + ["the rig's own exposure (10 s)", "RAW kept", "picture for plate solving",
                       "the rig's own exposure (30 s)", "answers after the exposures"]


def clean(text) -> str:
    """Leave out this Pi's folders (they hold the user's name)."""
    return re.sub(r"(?<![\w/])/(?:home|root|Users|tmp|var|private)(?:/[^\s,;:'\"()]+)*/?", "(on the Pi)", str(text))


def check(name, status, detail=""):
    detail = clean(detail)
    results.append((name, status, detail))
    print(f"  {status:<4}  {name}{': ' + detail if detail else ''}", flush=True)
    if on_line:
        on_line()


def report(model, versions, verdict=None):
    failed = any(s == "FAIL" for _, s, _ in results)
    lines = [f"Camera check: {model or 'camera not found'}  ->  {verdict or ('problems found' if failed else 'works')}",
             f"System: {versions}"]
    lines += [f"- {status} {name}{': ' + detail if detail else ''}" for name, status, detail in results]
    outcome.update(model=model or "", text=clean("\n".join(lines)),
                   ok=not failed and (not verdict or verdict.startswith("works")))
    print("\n----- paste from here into an issue -----\n" + outcome["text"] + "\n----- to here -----")
    return 0 if outcome["ok"] else 1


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


def other_make(model, maker, found, trying=False):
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
    if not canon and has_toggle and not trying:
        outcome["can_try"] = True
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
    check("RAW kept", "PASS" if raws else "INFO", ", ".join(n for _, n in raws) or
          "only a JPEG was reported: look on the camera's card for the RAW")
    from PIL import Image
    im = Image.open(io.BytesIO(cam.download(*exp.jpeg)))
    im.load()
    check("picture for plate solving", "PASS" if im.size[0] >= 1000 else "FAIL", f"{im.size[0]} x {im.size[1]}")
    return True


def pentax_check(versions, trying=False):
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
    if not trying:
        outcome["can_try"] = True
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


def run(survey_only=False, trying=False):
    """The whole check. survey_only: read the controls, no exposure. trying: makes other than Canon take real exposures."""
    results.clear()
    outcome.clear()
    outcome.update(model="", text="", can_try=False, tried=trying, ok=False)
    model = None
    versions = f"Python {platform.python_version()}, {platform.machine()}"
    from rig.othercams import pentax_plugged_in
    expected[:] = OTHER_TRY if trying else CANON         # until the camera says what it is
    if pentax_plugged_in():
        expected[:] = PENTAX_TRY if trying else PENTAX
        return pentax_check(versions, trying)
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
    if "eosremoterelease" not in found or survey_only:
        expected[:] = OTHER_TRY if trying else OTHER
        check("connect over USB", "PASS")
        verdict = other_make(model, maker, found, trying)
        if trying:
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


# ---------------------------------------------------------------- on the phone page

PLAIN = {
    "camera library (gphoto2)": "Camera software on the Pi",
    "connect over USB": "Answers over USB",
    "remote shutter (eosremoterelease)": "Shutter over USB",
    "saves to the memory card": "Saves to its memory card",
    "mode dial reads B": "Mode dial",
    "reads settings": "Settings can be read",
    "settings the page can change": "Settings can be changed",
    "camera set up for the rig": "Camera set up for the rig",
    "Bulb exposure over USB": "2-second exposure",
    "Bulb start over USB": "Start a long exposure",
    "Bulb end over USB": "End a long exposure",
    "RAW and JPEG both saved": "RAW and JPEG both saved",
    "files on the memory card": "Files on the memory card",
    "JPEG copied to the Pi (for plate solving)": "Picture copied to the Pi",
    "focus from the page": "Focus by motor",
    "Bulb control over USB": "Offers long exposures over USB",
    "Bulb as a shutter speed": "Bulb as a shutter speed",
    "RAW kept": "RAW kept",
    "picture for plate solving": "Picture good for plate solving",
    "answers after the exposures": "Still answers afterwards",
}
# With a cross on one of these, the rig can't take pictures with it
NEEDED = ("camera library", "connect", "remote shutter", "mode dial", "Bulb", "the rig's own exposure", "Pentax")


def plain(name) -> str:
    if name.startswith("the rig's own exposure"):
        return "Exposure as in a run " + name[name.index("("):]
    return PLAIN.get(name, name)


def verdict() -> tuple:
    """(headline, sentence, tone) once a check has finished."""
    fails = [n for n, s, _ in results if s == "FAIL"]
    if any(n.startswith(NEEDED) for n in fails):
        return "Doesn’t work yet", "What to do is next to each cross. Then run the check again.", "bad"
    if fails:
        return "Partly works", "It takes pictures. What to do is next to each cross.", "warn"
    if outcome.get("can_try") and not outcome.get("tried"):
        return "Looks possible", "It offers long exposures over USB. Now try real ones.", ""
    if outcome.get("ok"):
        return "Your camera works", "Everything the rig needs passed.", "ok"
    return "Not finished", "Run the check again.", "warn"


class CheckSession:
    """Runs the check for the page. The rig's own connection to the camera is let go meanwhile (release)."""

    def __init__(self, release, is_busy=lambda: False, log=lambda s: None, sim=False):
        self.release, self.is_busy, self.log, self.sim = release, is_busy, log, sim
        self.active = False
        self.done = False
        self._lock = threading.Lock()

    def command(self, c: str) -> str | None:
        if c not in ("start", "try"):
            return f"Unknown command {c}"
        with self._lock:
            if self.active:
                return "The camera check is already running"
            if self.is_busy():
                return "The camera is in use: stop that first"
            if c == "try" and not outcome.get("can_try") and not outcome.get("tried"):
                return "Press Start the check first"
            self.active, self.done = True, False
            results.clear()
            expected[:] = OTHER_TRY if c == "try" else CANON
        threading.Thread(target=self._go, args=(c == "try",), daemon=True).start()
        return None

    def _go(self, trying):
        self.log("Camera check started")
        try:
            self.release()
            (sim_run if self.sim else run)(trying=trying)
        except Exception as e:
            check("Bulb exposure over USB", "FAIL", f"the check stopped: {e}")
            report(outcome.get("model"), "check stopped by an error")
        finally:
            self.done, self.active = True, False
            self.log(f"Camera check: {verdict()[0]}")

    def status(self) -> dict:
        marks = {"PASS": "y", "FAIL": "x", "SKIP": "-"}
        st = {"active": self.active, "done": self.done,
              "lines": [{"mark": marks[s], "text": plain(n), "more": d[:1].upper() + d[1:] if s != "PASS" else ""}
                        for n, s, d in list(results) if s in marks]}
        if self.active:                     # what's still to come, the first of them being done now
            seen = {n for n, _, _ in list(results)}
            todo = [n for n in list(expected) if n not in seen]
            st["lines"] += [{"mark": "wait" if i else "now", "text": plain(n), "more": ""} for i, n in enumerate(todo)]
        if self.done:
            h, p, tone = verdict()
            st.update(headline=h, sentence=p, tone=tone, report=outcome.get("text", ""),
                      can_try=bool(outcome.get("can_try")) and not outcome.get("tried"))
        return st


def sim_run(survey_only=False, trying=False, pause=0.5):
    """The simulation's camera: every line passes, so the screen can be seen."""
    results.clear()
    expected[:] = CANON
    outcome.clear()
    outcome.update(model="", text="", can_try=False, tried=trying, ok=False)
    for name, status, detail in (
            ("camera library (gphoto2)", "PASS", ""), ("connect over USB", "PASS", ""),
            ("remote shutter (eosremoterelease)", "PASS", ""), ("saves to the memory card", "PASS", "Memory card"),
            ("mode dial reads B", "PASS", ""), ("reads settings", "PASS", ""),
            ("settings the page can change", "PASS", "iso, aperture"), ("Bulb exposure over USB", "PASS", "held 2.0 s"),
            ("RAW and JPEG both saved", "PASS", ""), ("JPEG copied to the Pi (for plate solving)", "PASS", ""),
            ("focus from the page", "SKIP", "the camera has no remote focus drive: focus by hand")):
        time.sleep(pause)
        check(name, status, detail)
    return report("Simulated camera", "simulation")
