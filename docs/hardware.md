# Camera only: any star tracker

**For any tracker the rig can't control.** Your tracker follows the stars by itself, as usual, and you turn it by hand. The Pi runs
the camera: one USB lead, and nothing to solder or connect to the tracker.

**Have the original Star Adventurer** (mini-USB port and an N / TIMELAPSE / S switch)? The rig can control it as well: follow the
[full Star Adventurer guide](star-adventurer.md) instead.

![Camera only: camera, Pi, power, phone and any star tracker](setup.svg)

## What you get
| | Camera only | Full control (original Star Adventurer) |
|---|---|---|
| Timed exposures and runs from your phone | ✓ | ✓ |
| Autofocus, and a warning when the stars grow | ✓ | ✓ |
| Polar alignment by plate solving | ✓ you turn RA | ✓ the rig turns RA |
| Finding your target, and mosaics from a plan | ✓ it says how far to turn | ✓ it goes there |
| Flats, darks and each frame on your phone | ✓ | ✓ |
| Dithering | – | ✓ |
| Park, and a whole plan in one go | – | ✓ with the [Dec motor](star-adventurer.md#2-fit-the-dec-motor) |

Autofocus needs a Canon EOS with an STM lens; focus others by hand. If you use camera only,
please [say how it goes](https://github.com/dgsgc/star-tracker-controller/issues), good or bad.

**No dithering** means fixed patterns from the sensor can show as faint streaks in the stack. Darks and flats help. Moving the camera a
little by hand once or twice in the night helps too: stop the run, turn RA slightly, start again.

## The longest lens
Polar alignment and finding targets need a wide enough view to recognise the stars:

| Camera | Longest lens |
|---|---|
| APS-C (such as the Canon 60D) | about 85 mm |
| Full frame | about 135 mm |

**Settings → Lens** shows the figure for your camera. With a longer lens you can still take pictures and focus, but polar alignment
and finding targets may not work.

## Parts
| Part | Notes | About |
|---|---|---|
| Raspberry Pi Zero 2 W | or a Pi 3, 4 or 5: [how they differ](#which-raspberry-pi) | £15–60 |
| microSD card, 16 GB or more | | £5 |
| 5V supply, 2.5A for a Zero 2 or Pi 3 | a Pi 4 or 5 [needs more](#which-raspberry-pi). USB power bank, or a 12V to 5V converter if you run everything from 12V | £5–15 |
| USB lead to the camera | micro-USB (OTG) on a Zero; USB-A on a Pi 3/4/5 | £3–5 |

No USB hub and no pin header are needed. Get the **WH** version, with the header fitted, if you may add a Dec motor later.

## Set it up
1. [Install the software](../README.md#install).
2. Plug the camera into the Pi's **data** port (on a Zero, the one marked USB, not PWR IN).
3. Open the page on your phone and go through the three first steps. **Your tracker** should say **Camera only**.
4. Run the [camera check](../README.md#cameras) once.

## Will the rig find my tracker?
There's nothing to choose. The rig asks whatever is on its USB ports what it is, without moving anything. If a tracker answers, you get
full control; if not, it runs the camera only.

| Tracker | Over USB |
|---|---|
| Sky-Watcher Star Adventurer (the original) | Works |
| Star Adventurer 2i and Mini | If yours is found, the page says so: go carefully, by day |
| iOptron SkyGuider Pro | Not yet: it uses different commands |
| Any other | Camera only |

If a tracker was found before and then isn't, the page says **Tracker not found**, so you don't lose dithering without noticing. Check its
lead and that it's switched on, or press **Carry on without it**.

## Which Raspberry Pi
**The Zero 2 WH is the one to choose:** it's small, uses the least power and is the one in the author's rig. **A Pi 3, 4
or 5 is supported too:** same software, same 40-pin header. The case is up to you.

| | Zero 2 W | Pi 3B | Pi 4 | Pi 5 |
|---|---|---|---|---|
| Supply Raspberry Pi recommends, at 5 V | 2 A | 2.5 A | 3 A | 5 A |
| The board alone, in use | 0.35 A | 0.4 A | 0.6 A | 0.8 A |
| Most its USB ports give, in total | whatever the supply can spare | 1.2 A | 1.2 A | 1.6 A, or **0.6 A** unless the supply gives 5 A at 5 V |
| USB for the camera and mount | one micro-USB data port: needs an adapter, and a hub for two leads | full-size ports, no hub | full-size ports, no hub | full-size ports, no hub |

The current figures are [Raspberry Pi's own](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#typical-power-requirements).

- **Batteries:** the board alone draws nearly twice as much on a Pi 4 as on a Zero 2 W, and over twice as much on a Pi 5. A
  power bank lasts that much less.
- **Pi 5:** most power banks don't give 5 A at 5 V, so expect the 0.6 A USB limit. It matters if the tracker is powered from
  the Pi's USB: give the tracker its own supply, or use a hub with one. A Dec motor on the header isn't part of that limit.

## Before each night
![Checklist for the camera and the tracker](checklist.svg)

## Camera
- Mode dial on **B** (or **M** if it has no B), lens switch on **MF**. [Which cameras](../README.md#cameras).
- Turn off the camera's auto power-off, and use a mains or 12V dummy battery for long nights.
- Long-exposure noise reduction is the camera's own setting; leave it off unless you want its extra dark frames.

## Power
A power bank or a 5V converter for the Pi is enough. With a [Dec motor](star-adventurer.md#2-fit-the-dec-motor), if the Pi resets when it moves, the supply sags:
use a stronger supply, shorter thicker wires or a capacitor (470 µF) across 5V and ground near the Pi.

If the Pi is slow to appear, or keeps restarting as it starts up, try another USB power lead first. A poor one can let the voltage dip
when the Wi-Fi comes on.
