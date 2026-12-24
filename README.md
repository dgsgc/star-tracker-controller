# Star Tracker Controller

**Run a star tracker from your phone, with no laptop at the mount.** A Raspberry Pi takes the pictures, dithers
between them, plate-solves for polar alignment and points you at each panel of a mosaic, or goes there itself on an original Star
Adventurer with a Dec motor. Free and open source (MIT licence).

**[Project page](https://astroimagingtools.com/star-tracker-controller/)** (screenshots and an overview)

## What's proven, and what needs testing

**Proven under the stars, on the author's rig:** the original Sky-Watcher Star Adventurer (mini-USB port and an N /
TIMELAPSE / S switch) with a Canon EOS 60D, a 50 mm lens and a Raspberry Pi Zero 2 W. This public version shares that
rig's code but hasn't been out under the stars itself.
**[Build it with the full guide](docs/star-adventurer.md)**

**Help us test everything else.** It's written and should work, but nobody has reported trying it:

| If you have | What it should do | How to help |
|---|---|---|
| **Another tracker with an ST-4 guide port,** such as the Star Adventurer 2i or GTi or the iOptron SkyGuider Pro | Dithering, polar alignment and push-to mosaics; you turn RA by hand | Follow the [ST-4 guide](docs/hardware.md) (no soldering needed), then [say how it went](https://github.com/dgsgc/star-tracker-controller/issues) |
| **Another Canon EOS** with B on the mode dial, or Bulb in M | Everything the 60D does; autofocus needs an STM lens | Run the two-minute [camera check](#cameras) and send the report |
| **A Nikon, Sony, Olympus/OM System, Panasonic or Pentax** (possible but untested) | Imaging runs, dithering and plate solving; you focus by hand | Written from the camera libraries' source, **never tried on a camera**. Run the [camera check](#cameras) with `--try-bulb` ([Pentax steps](docs/testing-pentax.md)) |
| **A Raspberry Pi 3, 4 or 5** | The same as the Zero 2 W, with [more power needed](docs/hardware.md#which-raspberry-pi) | [Install it](#install) and tell us |

Dec over ST-4 and a Dec motor on other
trackers are in [Untested options](docs/untested-options.md).

You need a camera, a Raspberry Pi (the **Zero 2 WH** is the one that's been used; [how the others differ](docs/hardware.md#which-raspberry-pi)) and the parts in the guide for your tracker.

Not affiliated with Sky-Watcher, iOptron or Canon; their names only say what it works with.

## Install

0. **Build the hardware:** the [full Star Adventurer guide](docs/star-adventurer.md) for the original model, or the
   [ST-4 guide](docs/hardware.md) for any other tracker (untested).
1. Put **Raspberry Pi OS Lite (64-bit)** on a card with Raspberry Pi Imager. In its settings, set a hostname
   (for example `tracker`), your user, your **home Wi-Fi** and SSH. The Wi-Fi is set here, on the computer, so your
   phone stays on its own Wi-Fi and never has to change networks.
2. Start the Pi on your home Wi-Fi, SSH in and run:
   ```sh
   curl -fsSL https://raw.githubusercontent.com/dgsgc/star-tracker-controller/main/install.sh | sh
   ```
3. On your phone, on that same Wi-Fi, open `http://<hostname>.local` (for example http://tracker.local).
4. The page starts with **three short steps**: your latitude and longitude; the lens and camera (focal length, pixel
   size and the full image width in pixels); and the tracker (ST-4 outputs, DEC drive and guide rate). Change them
   later in **Settings**. They stay on the Pi in `~/star-tracker-controller-data`.
5. Camera: mode dial on **B** (or **M** if it has no B), lens switch on **MF**, USB lead from the Pi's data port. Run the
   [camera check](#cameras) once.

**Using it somewhere else?** While you're still at home, add that place's Wi-Fi under **Settings → Wi-Fi and clock → Add a
network**. It's saved even when it isn't in range. With no known network nearby, the Pi makes its own as a backup.

**To update,** run the installer again: it keeps your settings. A [checklist for each night](docs/checklist.svg) is
handy to print.

## First night
The home screen lists the night's steps, and its main button is always the next one.

1. **Polar align:** follow the steps. A 50 mm lens and 2-second frames at ISO 1600–3200 work well.
2. **Focus:** **Autofocus** with a Canon STM lens. With any other lens, focus on a bright star and press **Focused by
   hand**.
3. **Open the plan** and work through its panels, or press **Shoot without a plan** and set the sub length, number of
   subs and dither.
4. **Flats and darks** at the end, before the focus or the camera moves.

**Stop** stays in reach while something is running. Everything occasional is under **Settings**, with a red
**Night view**.

## What it does
- **Imaging runs:** Bulb exposures of any length, a set number of frames, gaps for the camera to write, a start
  delay. Files stay on the camera's card; nothing is ever deleted.
- **Dithering:** a bounded random pattern, through ST-4 guide pulses. Nothing moves while the shutter is open.
  **Check RA with the camera** (Settings) tests both RA lines on stars, measures their speed and sets the RA
  direction itself if the leads are swapped.
- **Polar alignment:** plate-solved, from two frames with a turn of RA between them, then live updates while you
  turn the mount's adjusters.
- **Mosaics and push-to:** plan in the [Astro Target Planner](https://astroimagingtools.com/astro-target-planner/) and
  press **Send**: a page from the rig opens in a new tab; press **Save plan**. For each panel the rig solves where
  the camera points and tells you how far to turn RA and Dec, then shoots the panel's frames.
- **Full Go to, once the Dec motor is fitted:** on the original Star Adventurer connected by USB, with a small stepper
  motor on Dec, pick a panel and press **Go to**. The rig turns both axes, plate-solves and corrects until it's on
  target. On 22 December 2026 it went from 46.9° away to 0.2° in about 6 minutes. **Shoot the whole plan** then goes
  round every panel by itself (not yet proven from start to finish). On other trackers the Dec motor does Dec and you
  turn RA by hand. The [full guide](docs/star-adventurer.md) shows how to build it.
- **Original Star Adventurer over USB (optional, off by default, one night on the sky so far):** with Sky-Watcher's Advanced
  firmware and the mount's mini-USB on the Pi, the rig turns RA itself, for Go to and the
  polar-alignment turn. It adds Park back to home, a guard against winding up the cables, and a whole mosaic plan in one
  go (which also needs the Dec stepper). See [Star Adventurer over USB](docs/star-adventurer-usb.md). Other trackers use ST-4 as before.
- **Camera settings** from the phone: ISO for imaging and for alignment frames, aperture, format, white balance.
- **Focus** (Canon EOS with a focus-by-wire STM lens; other makes by hand): autofocus on stars, manual moves and a star-size watch during
  runs that warns or refocuses when the stars grow. Autofocus ignores hot pixels and noise, and says when its
  frames are too short to show real stars.
- **First-frame check:** the first frame of a run is plate solved and its star size compared with the last
  autofocus, so a run that's out of focus (say after fitting a filter) stops at once instead of wasting the night.
- **Latest frame and copying:** the home screen shows each frame as it's taken, and `tools/fetch_frames.py` copies a
  night's frames to your computer without stopping the rig.
- **Flats, flat darks and darks:** set the lengths once and start each set from the phone, with dithering off.
- **Wi-Fi at home and away:** save more networks, such as a garden or a field one, from the page (Settings → Wi-Fi and
  clock → Add a network); passwords stay on the Pi. New: tried on one Pi Zero 2 W, with a phone hotspot. With no known network in range
  the Pi makes its own; its name and password are on the same page. A watchdog brings that network up if the Wi-Fi is lost during the night, and restarts
  the Pi's Wi-Fi chip if it crashes. The watchdog is new, and hasn't yet had a real failure to deal with.
- **Clock from the phone**, so plate solving works at remote sites (the Pi has no clock battery).
- **Watched by [Astro Rig Monitor](https://github.com/dgsgc/astro-rig-monitor)**: its tracker view reads the
  status page at `http://<pi>.local/status`.

## Cameras
**The EOS 60D is the only camera tested so far.** Other Canon EOS bodies from about 2008 on with **B on the mode dial**
(50D–90D, 7D, 5D Mark II on, 6D and mirrorless with B, such as the R5, R6 and R7) should work over USB: please help us test. They share the controls Star Tracker Controller uses: the EOS
remote release for Bulb, the mode dial reading, saving to the card and, with an STM lens, the focus drive.

- **Bulb in M instead of B on the dial** (most Rebel / xxxD / xxxxD bodies such as the 600D and 700D, the 77D,
  the M series and some R bodies): put the dial on **M** and Star Tracker Controller sets the shutter speed to Bulb itself.
  New and not yet tested on such a body: camera reports especially welcome.
- **Older EOS** (350D/400D era) don't have the same remote release.
- **Nikon, Sony, Olympus/OM System, Panasonic and Pentax: possible but untested.** The code is there, but nobody has run it on
  a real camera, so expect problems and please don't rely on it for a night out. You focus by hand. Which bodies, and what's
  different: [docs/cameras.md](docs/cameras.md). Pentax needs [one extra program](docs/testing-pentax.md).
- **Fujifilm isn't supported.** Its Bulb over USB autofocuses first, which fails on stars.

**Check your camera** in about two minutes, indoors with the lens cap on:
```sh
sudo systemctl stop star-tracker-controller
~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py
sudo systemctl start star-tracker-controller
```
On a Canon EOS it takes one 2-second exposure, reads the settings, nudges the focus and prints PASS or FAIL for
each. Other makes get a
read-only check that shows whether the body offers Bulb over USB; if it does, run it again with **`--try-bulb`**
to take three short real exposures, the last two exactly as a run would, and check the files:
```sh
~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py --try-bulb
```
Please post the report with the
[Camera report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=camera-report.yml) form, whether it
passes or not.

### Tested cameras
| Camera | Result | Notes |
|---|---|---|
| Canon EOS 60D | Works | Bulb, settings, card, JPEG to the Pi, focus with the EF 50 mm f/1.8 STM. Firmware 1.1.0 |

Works: everything passed. Partly: imaging works, something else doesn't (focus, a setting). Doesn't: no Bulb over
USB.

## Dec dithering
It dithers in RA by default. With the [Dec motor](docs/star-adventurer.md#2-fit-the-dec-motor) on the original Star Adventurer it
dithers in Dec too. Dec over ST-4 (Star Adventurer GTi) and a motor on another tracker are
[untested options](docs/untested-options.md).

## Copying frames to your computer
Frames stay on the camera's card (Pentax, and some Sony settings: [on the Pi](docs/cameras.md#photos-kept-on-the-pi)). To copy a night's frames without stopping the rig, run this on your computer
(Python 3, nothing to install), on the same network as the rig:
```
python3 tools/fetch_frames.py "M42 2026-11-29" --host tracker.local --from IMG_0800 --to IMG_0920
```
It skips files it already has, so you can run it again after a break, and never deletes anything from the card.
`--raw-only` skips the JPEGs; `--list` only lists. The camera's USB is slow (about 14 seconds for a 60D RAW), so copy
after the run, or only a few files during one: each waits for the gap between frames and makes it longer.
The phone page also shows the latest frame.

## Plate solving
[cedar-solve](https://github.com/smroid/cedar-solve) (tetra3) on the camera's small JPEG, about 1.5 seconds per frame on a
Pi Zero 2 W. Databases cover fields of about 9–55° wide: roughly 24–85 mm lenses on APS-C, 35–135 mm on full frame.
Longer lenses aren't supported yet. Only a 50 mm lens on APS-C has been
used under the stars; the rest of the range has been checked with made-up star fields, where 24 mm on APS-C solved 7 in 10.

## For developers

### Try it without hardware
```sh
python3 -m venv venv && venv/bin/pip install numpy scipy pillow
venv/bin/python -m rig.app --sim --port 8080
```
Then open http://localhost:8080. A fake camera, mount and stars; nothing moves.

### Tests
```sh
venv/bin/python -m unittest discover -s tests -t .
```
About 245 tests with fake hardware. They take several minutes in one go.

## Status
In development: no numbered release yet (see [Versions](CHANGELOG.md)). Built from a working personal rig (Star Adventurer, EOS 60D, Dec stepper). The camera check
has been run on the 60D.

**ST-4:** RA dithering with soldered optocouplers worked on that rig's original Star Adventurer in November 2026,
including 39 dithers in one night's run. The rig has since moved to USB and no longer uses ST-4, so the author can't test
it further. The no-solder relay board makes the same connection but hasn't been tried on a tracker yet, and no other tracker has been tried. If you use ST-4, please
[say how it went](https://github.com/dgsgc/star-tracker-controller/issues), good or bad.

The ST-4 Dec drive has been tested in simulation only, and the installer hasn't been run on a real Pi yet: reports from other mounts and cameras are very welcome (open an issue). The
[Star Adventurer over USB](docs/star-adventurer-usb.md) features and Dec by motor have been used under the stars on that
personal rig in December 2026 (USB for one night). This public version shares their code but hasn't itself been out
under the stars. The RA play take-up and the Wi-Fi watchdog are newer and haven't been proven in use.

## Support

It's free. If it helps your imaging, you can [buy me a coffee](https://buymeacoffee.com/ggkl5sddcp).

## Licence
MIT. cedar-solve is Apache 2.0 and is installed separately by the installer. The wide-field database in `data/`
was built from the Hipparcos catalogue: ESA, 1997, *The Hipparcos and Tycho Catalogues*, ESA SP-1200.
