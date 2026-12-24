# Hardware: the ST-4 route

**Have the original Star Adventurer** (mini-USB port and an N / TIMELAPSE / S switch)? Follow the
[full Star Adventurer guide](star-adventurer.md) instead: it needs no ST-4 wiring and has been used under the stars.

**Help us test this one.** This page is for every other tracker with an ST-4 port. The wiring below worked on one mount, the
author's original Star Adventurer, in November 2026. Nobody has reported trying any other tracker. Please
[say how it goes](https://github.com/dgsgc/star-tracker-controller/issues), good or bad.

![A complete rig: tracker, camera, Pi, power and phone](setup.svg)

Everything runs from the Pi; there are no buttons or lights. Pin numbers are the Pi's physical header pins;
GPIO numbers are BCM.

## Parts
| Part | Notes | About |
|---|---|---|
| Raspberry Pi Zero 2 WH | the “H” has the 40-pin header fitted; a Pi 3, 4 or 5 should work too (untested) | £15–60 |
| microSD card, 16 GB or more | | £5 |
| 5V supply, 2.5A | USB power bank, or a 12V to 5V converter if you run everything from 12V | £5–15 |
| USB lead to the camera | micro-USB (OTG) on a Zero; USB-A on a Pi 3/4/5 | £3–5 |
| ST-4 lead (6P6C / RJ12, all six wires, straight-through) | many trackers and guide cameras come with one | £3 |
| ST-4 outputs | the soldered optocoupler lead below | £1–5 |

**Don't want to solder, or want Dec too?** A plug-in relay board, Dec over ST-4 and a Dec motor are in
[Untested options](untested-options.md). None of them has been tried on a tracker by this route.

## Soldered: ST-4 through optocouplers
Used on the author's original Star Adventurer in November 2026: both RA lines moved it at about its guide rate, and
RA dithers worked in a night's run. That rig now uses USB instead.

You need **2** PC817 optocouplers for RA only (**4** with Dec on ST-4), a 330 Ω resistor for each, heatshrink or a
small box to keep the legs insulated and an ST-4 lead with one end cut off (or a socket breakout).
In Settings → Tracker, leave **ST-4 outputs** on **Optocouplers**.

![Wiring: Pi header pins through 330 Ω resistors and PC817 optocouplers to the ST-4 plug](wiring.svg)

Each guide line is pulled to the mount's common through one optocoupler, so the Pi and the mount share nothing
electrically. Build one channel per line:

```
Pi GPIO ──330 Ω──▶ PC817 pin 1 (anode)        PC817 pin 4 (collector) ──▶ ST-4 guide line (RA+, RA−, …)
Pi GND  ─────────▶ PC817 pin 2 (cathode)      PC817 pin 3 (emitter)   ──▶ ST-4 common (pin 2)
```

| Line | Pi pin (GPIO) | Pi ground | ST-4 pin (standard) |
|---|---|---|---|
| RA+ | 11 (GPIO17) | 9 | 3 |
| RA− | 13 (GPIO27) | 14 | 6 |
| DEC+ (ST-4 DEC drive only) | 15 (GPIO22) | 20 | 4 |
| DEC− (ST-4 DEC drive only) | 29 (GPIO5) | 30 | 5 |
| Common | – | – | 2 (all emitters) |

The dot or notch on the PC817 marks pin 1. The software holds every output low with the Pi's own pull-downs, at
start, after every pulse and when it stops.

**Finding the pins on the plug:** whichever way you hold it, the unused pin 1 and common (pin 2) sit together at one
end and RA− (pin 6) at the other. Plug contacts counted left to right run opposite to the standard pin numbers, and
the view from the other side is mirrored; don't go by wire colours either, as flat leads reverse them.

<a id="check-before-connecting"></a>**Check before connecting** (any build): ST-4 pin numbering differs between drawings,
cables and breakout labels. Once wired, **Settings → Test ST-4 outputs** switches each guide line on for 2 seconds: the meter between that pin and
common should drop to near 0V. With the mount on and the lead plugged in, a meter should read about 3–5V between each guide
line and common. Then, at night, **Settings → Check RA with the camera** confirms both RA lines move the stars and sets
**RA direction** itself if the RA leads are swapped. (Swapped leads don't spoil dithering, which just mirrors, but they
mislabel the two lines.)

## Before each night
![Checklist for the camera and the tracker](checklist.svg)

## Camera
- Canon EOS with a USB port, mode dial on **B**, lens switch on **MF**.
- Turn off the camera's auto power-off, and use a mains or 12V dummy battery for long nights.
- Long-exposure noise reduction is the camera's own setting; leave it off unless you want its extra dark frames.

## Power
A power bank or a 5V converter for the Pi is enough. If the Pi resets when the stepper moves, its supply sags:
use a stronger supply, shorter thicker wires or a capacitor (470 µF) across 5V and ground near the Pi.
