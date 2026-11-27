# Hardware

![A complete rig: tracker, camera, Pi, power and phone](setup.svg)

Everything runs from the Pi; there are no buttons or lights. Pin numbers are the Pi's physical header pins;
GPIO numbers are BCM.

## Easiest: the ST-4 board
A Pi Zero-sized board that plugs onto the Pi's 40-pin header and takes a normal ST-4 lead: the optocoupler circuit
below, with nothing to wire. Order it from JLCPCB with the files in [hardware/st4-board](../hardware/st4-board/):
about £13 for 5 boards with the small parts fitted (you solder three connectors), or with everything fitted for more.
**The first boards are being made and tested now**; until then, the hand-built lead below is the proven route.

If you use the board, skip the optocouplers, resistors and box in the parts list below; you still need an ST-4 lead
with a plug on both ends (6P6C, straight-through).

## Parts
| Part | Notes | About |
|---|---|---|
| Raspberry Pi Zero 2 W | or a Pi 3, 4 or 5 | £15–60 |
| microSD card, 16 GB or more | | £5 |
| 5 V supply, 2.5 A | USB power bank, or a 12 V to 5 V converter if you run everything from 12 V | £5–15 |
| PC817 optocouplers | **2** for RA only, **4** with DEC on ST-4 | £1 |
| 330 Ω resistors | one per optocoupler | – |
| ST-4 lead (6P6C / RJ12, all six wires) | cut one end off, or use a socket | £3 |
| USB lead to the camera | micro-USB (OTG) on a Zero; USB-A on a Pi 3/4/5 | £3–5 |
| Small box, wire, heatshrink | keep the optos' legs insulated | – |

Optional DEC stepper (trackers with a manual DEC axis): a 28BYJ-48 5 V motor on a ULN2003 board, a GT2 belt and
pulleys on the DEC slow-motion, and a bracket you make to suit your mount.

## ST-4 through optocouplers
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

**Check before connecting:** ST-4 pin numbering differs between drawings and cables.
Once wired, **Settings › Test ST-4 outputs** switches each guide line on for 2 s: the meter between that pin and
common should drop to near 0 V. With the mount on and the lead plugged in, a meter should read about 3–5 V between each guide
line and common. If a dither moves the stars the wrong way, swap that axis's two wires.

## No-solder build (untested)
The same circuit from two ready-made boards and jumper wires: a **4-channel PC817 optocoupler module** (about £3–5)
and an **RJ12 6P6C breakout** with screw terminals (about £3–5), plus female-to-female jumpers.

![No-solder build: Pi to a 4-channel opto module to an RJ12 breakout](nosolder.svg)

- **Buy a "high-level trigger" module** (a high input switches it on). A low-level-trigger module would hold the guide
  lines on while the Pi is idle, so the mount would drift.
- Pi pins 11, 13 (and 15, 29 for DEC on ST-4) and a ground to the module's IN1–IN4 and GND. OUT1–OUT4 to the
  breakout's ST-4 pins 3, 6 (4, 5), and the module's output ground (G2) to pin 2, common. Leave V1 / V2 unconnected.
- **Check it works at 3.3 V:** many of these modules are made for 5 V inputs. With the mount on and a meter between a
  guide pin and common on the breakout, press that line's button in **Settings › Test ST-4 outputs**: the reading
  should drop from about 3–5 V to near 0 V for 2 s. If it doesn't, that module won't work from a Pi.
- Breakout terminal labels vary: find the pins with the meter, as above.

No module has been confirmed yet. If one works for you, please say which (a link or a photo) in an issue, so it can be
listed here.

## DEC stepper (optional)
| ULN2003 | Pi pin (GPIO) |
|---|---|
| IN1 | 16 (GPIO23) |
| IN2 | 18 (GPIO24) |
| IN3 | 22 (GPIO25) |
| IN4 | 32 (GPIO12) |
| + / − | 5 V from the Pi's supply (pin 2) / ground (pin 25) |

The coils are switched off between moves, so the motor doesn't warm or vibrate the rig while exposing. Measure the
scale (arcseconds per step) and the backlash with `tools/dec_calibrate.py`, then enter them in Settings.

## Before each night
![Checklist for the camera and the tracker](checklist.svg)

## Camera
- Canon EOS with a USB port, mode dial on **B**, lens switch on **MF**.
- Turn off the camera's auto power-off, and use a mains or 12 V dummy battery for long nights.
- Long-exposure noise reduction is the camera's own setting; leave it off unless you want its extra dark frames.

## Power
A power bank or a 5 V converter for the Pi is enough. If the Pi resets when the stepper moves, its supply sags:
use a stronger supply, shorter thicker wires, or a capacitor (470 µF) across 5 V and ground near the Pi.
