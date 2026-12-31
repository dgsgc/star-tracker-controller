# Versions

The newest release is **0.11.1**. The installer gives you the latest code.

## How versions are numbered
`major.minor.patch`, for example 0.9.1:

- **patch** (0.9.0 → 0.9.1): fixes only. Safe to update before a night out.
- **minor** (0.9.1 → 0.10.0): something new, or a setting that has moved. Try it at home first.
- **major** (0.x → 1.0.0): 1.0.0 is the first version that meets the list below. After that, a new major number means your
  build or settings need changing.

**1.0.0** needs both of these:
1. This public version has been used under the stars.
2. **Shoot the whole plan** has run from start to finish.

Each release lists what changed.

## 0.11.1 (31 December 2026)
**Update if you use Go to with RA by motor.**
- **Fixed: the first Go to from home could turn RA the wrong way,** a long way round. Home points at the pole, where a small move can change the solved RA by more than
  100°, so the check of the first small move was misled. Now Dec moves away from the pole first, RA waits until it has, and directions are only judged from there. If you move Dec
  by hand, the page asks you to turn it away from the pole first.
- **A long move counts down** on the page.

This works on the author's own Star Adventurer: from home it went to a target and landed 0.3° away. This public version has the same Go to code, and is not tested yet on a mount.

To update, run the installer again. It keeps your settings.

## 0.11.0 (29 December 2026)
- **A new layout for tablets.** What the rig is doing and its buttons share one box, beside the picture sideways or below it upright, with the
  night's steps underneath. Phones keep the same page.
- **Polar alignment** on a tablet has a target that shows where your mount points compared with the pole, and which step you're on.
- **Focus** on a tablet has the move buttons and star sizes on the same screen.
- **Settings** on a tablet opens each page beside the list.

## 0.10.0 (29 December 2026)
- **Check my camera** is on the phone page (Settings): each check gets a tick or a cross, with what to do about it, and a report you can copy.
  All the checks are listed from the start and ticked as they're done. No SSH needed.
- **Darks after the last run:** set how many in Flats and darks, and the page offers darks that match your lights once they're done.
- **A new run is no longer stopped by the one before.** The check of a run's first frame takes a few seconds. If that run had ended and
  another had begun, or a set of darks, its late answer could stop the new one.

## 0.9.0 (29 December 2026)
The first numbered release.

- **Camera only:** use the rig with any star tracker, with just one USB lead to the camera. No dithering, and you turn the tracker by hand.
  [Guide](docs/hardware.md).
- **The tracker is found by itself.** With an original Star Adventurer on USB you get full control; with nothing there, camera only. If a
  tracker goes missing, the page says so.
- **ST-4 is gone:** the relay board, the soldered build, their settings and checks. A tracker is now controlled over USB or not at all. If you
  built one, the last version with ST-4 is still in this project's history.
- **Shut down and the Wi-Fi buttons on new Raspberry Pi OS cards:** since April 2026 new cards want a password for these, so the buttons
  failed, and Shut down said it was safe to unplug when the Pi was still on. The installer now gives the page permission for just those jobs. Run it again to get the fix.
- **No streaks after a Go to:** after a fast move the tracker's gears take a minute or two to catch up. Go to now takes short photos until the
  stars hold still, then starts the run.
- **Polar alignment and Go to cope with buildings:** roofs and walls in the photo are left out before solving.
- **Autofocus with a narrowband filter:** switch on **Narrowband filter** in Settings → Camera and set a longer exposure there. Autofocus then
  measures the stars' red light over most of the frame.
- **Shut down says when it's safe to unplug.** Settings, plans and the home position are written to the card straight away, so a power cut
  leaves either the old file or the new one, never half of one.
- **A clearer polar alignment screen:** the total error in large figures with arrows for the bolts, the time left while RA turns, and
  **Try again** and **Check again** buttons.
- **Flats and darks leave the mount alone.** They used to start tracking again after Park. With **Check the first frame** on, a set of darks was
  stopped because a capped photo has no stars. They no longer change your number of frames either.
- A setting changed on one phone shows on the others straight away.
- The log says when a photo's stars are streaks.
- The Lens page shows the longest lens that plate solving supports with your camera.
- Star Adventurer over USB: Go to, polar alignment with RA by motor, Park and whole plans.
- A new phone page, with **Add a network**.
- RA play take-up and the Wi-Fi watchdog.
- **Pentax K DSLRs are supported,** with one extra program. Focus is by hand.
- **Nikon, Sony, Olympus/OM System and Panasonic cameras.** Focus is by hand:
  [which bodies, and how to help](docs/cameras.md).
- **Dithers only when stars are seen.** If two dithers in a row move nothing in the picture (lens cap on, cloud), dithering
  pauses and checks with one dither every fifth time.
- **Steady memory over a long night.** The program could slowly fill a 512 MB Pi.
- **Pi 3, 4 and 5 are supported.** The 40-pin header is now found by name, as some older Pi 5 systems
  number it differently, and the Wi-Fi watchdog finds the Wi-Fi chip's link on any model.
  The guide says [how the models differ](docs/hardware.md#which-raspberry-pi) in power and USB.
- A full guide for the original Star Adventurer.
