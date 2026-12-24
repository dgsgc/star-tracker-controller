# Versions

**No numbered release yet.** Until the first one, the installer gives you the latest code.

## How versions are numbered
`major.minor.patch`, for example 0.9.1:

- **patch** (0.9.0 → 0.9.1): fixes only. Safe to update before a night out.
- **minor** (0.9.1 → 0.10.0): something new, or a setting that has moved. Try it at home first.
- **major** (0.x → 1.0.0): 1.0.0 is the first version that has been proven, as below. After that, a new major number means your
  build or settings need changing.

**0.9.0** will be the first numbered release, once the installer has worked on a clean Pi.

**1.0.0** needs all of these:
1. The installer has worked on a clean Pi, following only the guide.
2. This public version has been used under the stars.
3. **Shoot the whole plan** has run from start to finish.

Each release lists what changed, what was tested and on what, and what is still untested.

## Not released yet
- Star Adventurer over USB: Go to, polar alignment with RA by motor, Park and whole plans.
- A new phone page, with **Add a network** (tried on one Pi Zero 2 W).
- RA play take-up and the Wi-Fi watchdog (neither proven in use).
- **Nikon, Sony, Olympus/OM System, Panasonic and Pentax cameras: possible but untested.** Written, never tried on a real one. Focus is by hand. Tested against
  pretend cameras only: [which bodies, and how to help](docs/cameras.md).
- **Dithers only when stars are seen.** If two dithers in a row move nothing in the picture (lens cap on, cloud), dithering
  pauses and is tried again every fifth time. Tested on real Canon 60D frames, not yet during a night.
- **Steady memory over a long night.** The program could slowly fill a 512 MB Pi. Tested by replaying a night's frames on
  Linux, not yet on a Pi.
- **Pi 3, 4 and 5: still untested, with two gaps closed.** The 40-pin header is now found by name, as some older Pi 5 systems
  number it differently, and the Wi-Fi watchdog finds the Wi-Fi chip's link on any model. Tested against pretend boards only.
  The guide says [how the models differ](docs/hardware.md#which-raspberry-pi) in power and USB.
- A full guide for the original Star Adventurer. Untested options moved to their own page.
