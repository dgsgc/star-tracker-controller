# Untested options

Everything here is written and should work, but **nobody has reported trying it on a tracker**. It's kept apart from the main
guides so that those only show what has worked. If you try one, please
[say how it goes](https://github.com/dgsgc/star-tracker-controller/issues), good or bad.

For the original Star Adventurer you need none of this: follow the [full guide](star-adventurer.md). For other trackers, start with
the [ST-4 guide](hardware.md), which has the parts list and the checks to make before connecting.

## A relay board: no soldering
![No-solder build: Pi, relay board, RJ12 socket breakout and an ST-4 lead](nosolder.svg)

A relay is a switch worked by a small coil: when the Pi switches a relay on, it connects a guide line to the mount's
common, just like pressing a direction button on a hand controller. The mount and the Pi share nothing electrically,
and it switches fully whatever the Pi's voltage. **Nobody has tested this
build yet, as far as we know: it follows the board's published pins and the ST-4 standard. Go through
[Check before connecting](hardware.md#check-before-connecting) with a meter before you plug it into a tracker, and please report how
it goes. The [soldered lead](hardware.md#soldered-st-4-through-optocouplers) has worked on one tracker.**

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
5. Check the lines as in [Check before connecting](hardware.md#check-before-connecting): the relay clicks and the line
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

## Dec over ST-4
For mounts that guide Dec as well, such as the Star Adventurer GTi. It needs four optocouplers: wire the DEC+ and DEC− lines in the
[pin table](hardware.md#soldered-st-4-through-optocouplers) as well as RA, and set **Settings → Tracker → DEC drive** to **ST-4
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
A Pi Zero-size board with the optocoupler circuit above, which plugs onto the header and takes an ST-4 lead. The design
and JLCPCB order files are in [hardware/st4-board](../hardware/st4-board/); the first boards haven't been made yet.
