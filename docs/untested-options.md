# Untested options

Everything here is written and should work, but **nobody has reported trying it on a tracker**. It's kept apart from the main
guides so that those only show what has worked. If you try one, please
[say how it goes](https://github.com/dgsgc/star-tracker-controller/issues), good or bad.

For the original Star Adventurer you need none of this: follow the [full guide](star-adventurer.md). For other trackers, start with
the [ST-4 guide](hardware.md), which has the parts list and the checks to make before connecting.

## Dec over ST-4
For mounts that guide Dec as well, such as the Star Adventurer GTi. It needs four optocouplers: wire the DEC+ and DEC− lines in the
[pin table](hardware.md#soldered-optocouplers) as well as RA, and set **Settings → Tracker → DEC drive** to **ST-4
port**. It has only been run in the simulator. Trackers that guide only RA (Star Adventurer 2i, SkyGuider Pro) keep **None**.

## A Dec motor on another tracker
For a tracker with a manual Dec axis: a 28BYJ-48 5V motor on a ULN2003 board, a GT2 belt and pulleys on the Dec slow-motion
and a bracket you make to suit your mount. This has only been done on the original Star Adventurer, where it's proven:
[its guide](star-adventurer.md#2-fit-the-dec-motor) shows how. In **Settings → Tracker**, set **DEC drive** to **Stepper motor**.

| ULN2003 | Pi pin (GPIO) |
|---|---|
| IN1 | 16 (GPIO23) |
| IN2 | 18 (GPIO24) |
| IN3 | 22 (GPIO25) |
| IN4 | 32 (GPIO12) |
| + / − | 5V from the Pi's supply (pin 2) / ground (pin 25) |

The coils are switched off between moves, so the motor doesn't warm or vibrate the rig while exposing. Measure the
scale (arcseconds per step) and the backlash with `tools/dec_calibrate.py`, then enter them in Settings → Tracker.

## The ST-4 board (a design only)
A Pi Zero-size board with the [soldered optocoupler circuit](hardware.md#soldered-optocouplers), which plugs onto the header and takes an ST-4 lead. The design
and JLCPCB order files are in [hardware/st4-board](../hardware/st4-board/); the first boards haven't been made yet.
