# Star Tracker Controller

**Run a star tracker from your phone, with no laptop at the mount.** A Raspberry Pi takes the pictures, dithers
between them, plate-solves for polar alignment and points you at each panel of a mosaic. Free and open source (MIT licence).

**[Project page](https://astroimagingtools.com/star-tracker-controller/)** (screenshots and an overview)

## What you need

- **A tracker with an ST-4 guide port,** such as the Sky-Watcher Star Adventurer 2i or GTi or the iOptron SkyGuider
  Pro.
- **A Canon EOS camera** with B on the mode dial, or Bulb in M ([which cameras](#cameras)). Tested on the EOS 60D.
- **A Raspberry Pi Zero 2 WH** (or a Pi 3, 4 or 5) and a few parts to connect it to the ST-4 port: a plug-on relay
  board with no soldering, or optocouplers ([parts and wiring](docs/hardware.md)).

Not affiliated with Sky-Watcher, iOptron or Canon; their names only say what it works with.

## Install

[![A complete rig](docs/setup.svg)](docs/hardware.md)

0. **Build the hardware:** [parts list and wiring](docs/hardware.md). No soldering with a plug-on relay board
   ([diagram](docs/nosolder.svg), being tested), or soldered optocouplers ([diagram](docs/wiring.svg)).
1. Put **Raspberry Pi OS Lite (64-bit)** on a card with Raspberry Pi Imager. In its settings, set a hostname
   (for example `tracker`), your user, your home Wi-Fi and SSH.
2. Start the Pi on your home Wi-Fi, SSH in and run:
   ```sh
   curl -fsSL https://raw.githubusercontent.com/dgsgc/star-tracker-controller/main/install.sh | sh
   ```
3. On your phone open `http://<hostname>.local` (for example http://tracker.local).
4. The page starts with **three short steps**: your latitude and longitude; the lens and camera (focal length, pixel
   size and the full image width in pixels); and the tracker (ST-4 outputs, DEC drive and guide rate). Change them
   later in **Settings**. They stay on the Pi in `~/star-tracker-controller-data`.
5. Camera: mode dial on **B** (or **M** if it has no B), lens switch on **MF**, USB lead from the Pi's data port. Run the
   [camera check](#cameras) once.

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
  the camera points and tells you how far to turn RA and Dec, then shoots the panel's frames. With a Dec stepper,
  the motor can drive Dec to the panel itself while you turn RA, checking each move with a plate solve
  (Settings → Tracker → DEC by motor in Go to). Used on stars on one rig in December 2026.
- **Original Star Adventurer over USB (optional, off by default, one night on the sky so far):** with Sky-Watcher's Advanced
  firmware and the mount's mini-USB on the Pi, the rig turns RA itself: Go to with RA and Dec by motor, the
  polar-alignment turn, Park back to home, a guard against winding up the cables, and a whole mosaic plan in one
  go (which also needs the Dec stepper). See [Star Adventurer over USB](docs/star-adventurer-usb.md). Other trackers use ST-4 as before.
- **Camera settings** from the phone: ISO for imaging and for alignment frames, aperture, format, white balance.
- **Focus** (Canon with a focus-by-wire STM lens): autofocus on stars, manual moves and a star-size watch during
  runs that warns or refocuses when the stars grow. Autofocus ignores hot pixels and noise, and says when its
  frames are too short to show real stars.
- **First-frame check:** the first frame of a run is plate solved and its star size compared with the last
  autofocus, so a run that's out of focus (say after fitting a filter) stops at once instead of wasting the night.
- **Latest frame and copying:** the home screen shows each frame as it's taken, and `tools/fetch_frames.py` copies a
  night's frames to your computer without stopping the rig.
- **Flats, flat darks and darks:** set the lengths once and start each set from the phone, with dithering off.
- **Field Wi-Fi:** away from home Wi-Fi the Pi makes its own network; its name and password are on the page
  (Settings → Wi-Fi and clock). A watchdog brings that network up if the Wi-Fi is lost during the night, and restarts
  the Pi's Wi-Fi chip if it crashes. The watchdog is new, and hasn't yet had a real failure to deal with.
- **Clock from the phone**, so plate solving works at remote sites (the Pi has no clock battery).
- **Watched by [Astro Rig Monitor](https://github.com/dgsgc/astro-rig-monitor)**: its tracker view reads the
  status page at `http://<pi>.local/status`.

## Cameras
Canon EOS bodies from about 2008 on with **B on the mode dial** (50D–90D, 7D, 5D Mark II on, 6D and mirrorless
with B, such as the R5, R6 and R7) should work over USB. They share the controls Star Tracker Controller uses: the EOS
remote release for Bulb, the mode dial reading, saving to the card and, with an STM lens, the focus drive.

- **Bulb in M instead of B on the dial** (most Rebel / xxxD / xxxxD bodies such as the 600D and 700D, the 77D,
  the M series and some R bodies): put the dial on **M** and Star Tracker Controller sets the shutter speed to Bulb itself.
  New and not yet tested on such a body: camera reports especially welcome.
- **Older EOS** (350D/400D era) don't have the same remote release.
- **Nikon, Sony, Olympus/OM, Panasonic and Pentax:** libgphoto2 offers Bulb over USB on many bodies, each in its
  own way, so each make needs its own camera module. Fujifilm needs more. Details:
  [docs/cameras.md](docs/cameras.md).

**Check your camera** in about two minutes, indoors with the lens cap on:
```sh
sudo systemctl stop star-tracker-controller
~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py
sudo systemctl start star-tracker-controller
```
On a Canon EOS it takes one 2-second exposure, reads the settings, nudges the focus and prints PASS or FAIL for
each. Other makes get a
read-only check that shows whether the body offers Bulb over USB; if it does, run it again with **`--try-bulb`**
to take one real 2-second exposure through the camera library and check the files:
```sh
~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py --try-bulb
```
A camera module for a make gets written once a `--try-bulb` report shows it works. Please post the report with the
[Camera report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=camera-report.yml) form, whether it
passes or not.

### Tested cameras
| Camera | Result | Notes |
|---|---|---|
| Canon EOS 60D | Works | Bulb, settings, card, JPEG to the Pi, focus with the EF 50 mm f/1.8 STM. Firmware 1.1.0 |

Works: everything passed. Partly: imaging works, something else doesn't (focus, a setting). Doesn't: no Bulb over
USB.

## Dec dithering
Settings → Tracker → **DEC drive**:

| DEC drive | For | Dithers |
|---|---|---|
| None (default) | trackers that guide only RA (Star Adventurer 2i, SkyGuider Pro) | RA only |
| ST-4 port | mounts that guide Dec too (Star Adventurer GTi) | RA and Dec; two more optocouplers. Not yet tried on a real mount |
| Stepper motor | trackers with a manual Dec axis, with a small motor and belt on its slow-motion | RA and Dec; also runs the narrowband Filter test |

## Copying frames to your computer
Frames stay on the camera's card. To copy a night's frames without stopping the rig, run this on your computer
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
Longer lenses aren't supported yet.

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
First public release, built from a working personal rig (Star Adventurer, EOS 60D, Dec stepper). The camera check
has been run on the 60D. The ST-4 Dec drive and the installer are new in this release and have been tested in
simulation only so far: reports from other mounts and cameras are very welcome (open an issue). The
[Star Adventurer over USB](docs/star-adventurer-usb.md) features and Dec by motor have been used under the stars on that
personal rig in December 2026 (USB for one night). This public version shares their code but hasn't itself been out
under the stars. The RA play take-up and the Wi-Fi watchdog are newer and haven't been proven in use.

## Support

It's free. If it helps your imaging, you can [buy me a coffee](https://buymeacoffee.com/ggkl5sddcp).

## Licence
MIT. cedar-solve is Apache 2.0 and is installed separately by the installer. The wide-field database in `data/`
was built from the Hipparcos catalogue: ESA, 1997, *The Hipparcos and Tycho Catalogues*, ESA SP-1200.
