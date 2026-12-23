# Hardware: the ST-4 route

**Have the original Star Adventurer** (mini-USB port and an N / TIMELAPSE / S switch)? Follow the
[full Star Adventurer guide](star-adventurer.md) instead: it needs no ST-4 wiring and has been used under the stars.

This page is for every other tracker with an ST-4 port. It should work, but most of it is untested, as each part says.

![A complete rig: tracker, camera, Pi, power and phone](setup.svg)

Everything runs from the Pi; there are no buttons or lights. Pin numbers are the Pi's physical header pins;
GPIO numbers are BCM.

## Parts
| Part | Notes | About |
|---|---|---|
| Raspberry Pi Zero 2 WH | the “H” has the 40-pin header fitted; a Pi 3, 4 or 5 also works | £15–60 |
| microSD card, 16 GB or more | | £5 |
| 5V supply, 2.5A | USB power bank, or a 12V to 5V converter if you run everything from 12V | £5–15 |
| USB lead to the camera | micro-USB (OTG) on a Zero; USB-A on a Pi 3/4/5 | £3–5 |
| ST-4 lead (6P6C / RJ12, all six wires, straight-through) | many trackers and guide cameras come with one | £3 |
| ST-4 outputs | the relay board below (no soldering), or the soldered optocoupler lead | £1–15 |

Optional Dec stepper (trackers with a manual Dec axis): a 28BYJ-48 5V motor on a ULN2003 board, a GT2 belt and
pulleys on the Dec slow-motion and a bracket you make to suit your mount. The
[Star Adventurer guide](star-adventurer.md#2-fit-the-dec-motor) shows one that works.

## Easiest: a relay board, no soldering (not tested yet)
![No-solder build: Pi, relay board, RJ12 socket breakout and an ST-4 lead](nosolder.svg)

A relay is a switch worked by a small coil: when the Pi switches a relay on, it connects a guide line to the mount's
common, just like pressing a direction button on a hand controller. The mount and the Pi share nothing electrically,
and it switches fully whatever the Pi's voltage. **Nobody has tested this
build yet, as far as we know: it follows the board's published pins and the ST-4 standard. Go through
[Check before connecting](#check-before-connecting) with a meter before you plug it into a tracker, and please report how
it goes. The soldered lead below has worked on one tracker.**

| Part | Notes | About |
|---|---|---|
| SB Components **Zero Relay** (2 channels) | a Pi Zero-size board with the 40-pin stacking header fitted; check the listing says assembled | £10–15 |
| RJ12 6P6C **socket** breakout with screw terminals | the ST-4 lead plugs into it, so nothing gets cut | £3–5 |
| 3 short wires | any hookup wire; screw terminals at both ends | – |

1. Push the relay board onto the Pi's header so it sits over the Pi. Leave its small jumpers on: they connect
   relay 1 to GPIO22 (pin 15) and relay 2 to GPIO5 (pin 29).
2. Wire **relay 1 NO** to the breakout's **RA+** (ST-4 pin 3), **relay 2 NO** to **RA−** (pin 6) and **both COMs**
   to **common** (pin 2). Leave NC empty.
3. In **Settings → Tracker → ST-4 outputs**, choose **Zero Relay board**.
4. Plug an ST-4 lead from the breakout to the mount. It must be **6P6C** (all six contacts wired) and
   **straight-through**: a 4-wire phone lead (6P4C) looks the same but has no pin 6, which is RA−.
5. Check the lines as in [Check before connecting](#check-before-connecting) below: the relay clicks and the line
   drops to near 0V.
6. At night, on stars: **Settings → Check RA with the camera**. It checks that both lines move the stars, measures
   how fast and sets **RA direction** to **Reversed** itself if RA+ and RA− are swapped; no rewiring.

**Dec stepper:** the stacking header brings all 40 pins out on top of the relay board, at the same positions as on
the Pi, so the motor's jumper wires go there (pins 2, 16, 18, 22, 25, 32). The relays don't use any of the motor's
pins. The Zero Relay has two relays, so it does RA only; for Dec on the ST-4 port use the optocoupler build.

**Why not a ready-made optocoupler module?** The common 4-channel PC817 modules have 3 kΩ input resistors made for
5V and up. Tested from 3.1V (28 Nov 2026), one switched only weakly, which may not pull a guide line low on every
mount. Ordinary “5V relay modules” are often switched on by a *low* input, so they'd hold the guide lines on while
the Pi is idle. The relay board above has neither problem.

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

## The ST-4 board (a design only)
A Pi Zero-size board with the optocoupler circuit above, which plugs onto the header and takes an ST-4 lead. The design
and JLCPCB order files are in [hardware/st4-board](../hardware/st4-board/); the first boards haven't been made yet.

## Dec stepper (optional)
| ULN2003 | Pi pin (GPIO) |
|---|---|
| IN1 | 16 (GPIO23) |
| IN2 | 18 (GPIO24) |
| IN3 | 22 (GPIO25) |
| IN4 | 32 (GPIO12) |
| + / − | 5V from the Pi's supply (pin 2) / ground (pin 25) |

The coils are switched off between moves, so the motor doesn't warm or vibrate the rig while exposing. Measure the
scale (arcseconds per step) and the backlash with `tools/dec_calibrate.py`, then enter them in Settings → Tracker.

## Before each night
![Checklist for the camera and the tracker](checklist.svg)

## Camera
- Canon EOS with a USB port, mode dial on **B**, lens switch on **MF**.
- Turn off the camera's auto power-off, and use a mains or 12V dummy battery for long nights.
- Long-exposure noise reduction is the camera's own setting; leave it off unless you want its extra dark frames.

## Power
A power bank or a 5V converter for the Pi is enough. If the Pi resets when the stepper moves, its supply sags:
use a stronger supply, shorter thicker wires or a capacitor (470 µF) across 5V and ground near the Pi.
