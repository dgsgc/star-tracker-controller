# Versions

**No numbered release yet.** Until the first one, the installer gives you the latest code.

## How versions are numbered
`major.minor.patch`, for example 0.9.1:

- **patch** (0.9.0 → 0.9.1): fixes only. Safe to update before a night out.
- **minor** (0.9.1 → 0.10.0): something new, or a setting that has moved. Try it at home first.
- **major** (0.x → 1.0.0): 1.0.0 is the first version that meets the list below. After that, a new major number means your
  build or settings need changing.

**0.9.0** will be the first numbered release, once the installer has worked on a clean Pi.

**1.0.0** needs all of these:
1. The installer has worked on a clean Pi, following only the guide.
2. This public version has been used under the stars.
3. **Shoot the whole plan** has run from start to finish.

Each release lists what changed, and what is not tested yet.

## Not released yet
- **Camera only:** use the rig with any star tracker, with just one USB lead to the camera. No dithering, and you turn the tracker by hand.
  Not tested yet with another tracker. [Guide](docs/hardware.md).
- **The tracker is found by itself.** With an original Star Adventurer on USB you get full control; with nothing there, camera only. If a
  tracker goes missing, the page says so. Not tested yet on a real mount.
- **ST-4 is gone:** the relay board, the soldered build, their settings and checks. A tracker is now controlled over USB or not at all. If you
  built one, the last version with ST-4 is still in this project's history.
- The Lens page shows the longest lens that plate solving supports with your camera.
- Star Adventurer over USB: Go to, polar alignment with RA by motor, Park and whole plans.
- A new phone page, with **Add a network**.
- RA play take-up and the Wi-Fi watchdog (not tested yet on a real night).
- **Pentax K DSLRs are supported,** with one extra program. Focus is by hand.
- **Nikon, Sony, Olympus/OM System and Panasonic cameras: not tested yet.** Focus is by hand:
  [which bodies, and how to help](docs/cameras.md).
- **Dithers only when stars are seen.** If two dithers in a row move nothing in the picture (lens cap on, cloud), dithering
  pauses and checks with one dither every fifth time. Not tested yet during a night.
- **Steady memory over a long night.** The program could slowly fill a 512 MB Pi. Not tested yet over a
  whole night on a Pi.
- **Pi 3, 4 and 5 are supported.** The Dec motor is not tested yet on those. The 40-pin header is now found by name, as some older Pi 5 systems
  number it differently, and the Wi-Fi watchdog finds the Wi-Fi chip's link on any model.
  The guide says [how the models differ](docs/hardware.md#which-raspberry-pi) in power and USB.
- A full guide for the original Star Adventurer.
