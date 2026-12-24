# Full guide: the original Star Adventurer

This is the build that has been used under the stars. It turns the first Sky-Watcher Star Adventurer into a mount that
goes to its targets by itself: the Pi drives RA through the mount's own USB port and Dec through a small motor you add.
You run it all from your phone.

**Is yours the right one?** It has a mode dial, an **N / TIMELAPSE / S** switch and a **mini-USB** port. The Star
Adventurer 2i, GTi and Mini are different and haven't been tried with this guide. For those, see
[Hardware: the ST-4 route](hardware.md), which needs testers.

![The Star Adventurer build: Pi, USB hub, camera, mount, driver board and Dec motor](star-adventurer.svg)

**On this page:** [What has been proven](#what-has-been-proven) · [1. Parts](#1-parts) ·
[2. Dec motor](#2-fit-the-dec-motor) · [3. Wiring](#3-wire-it-up) · [4. Mount firmware](#4-prepare-the-mount) ·
[5. Software](#5-install-the-software) · [6. Daytime tests](#6-test-it-by-day) · [7. Measure Dec](#7-measure-the-dec-motor) ·
[8. Settings](#8-settings) · [9. First night](#9-first-night) · [If something goes wrong](#if-something-goes-wrong)

## What has been proven
All on one rig, the author's own: original Star Adventurer, Canon EOS 60D and 50 mm lens.

| What | Result |
|---|---|
| Polar alignment, RA turned by motor | 23.1′ from the pole, then 1.9′ after turning the bolts (22 December 2026) |
| Go to, both axes by motor | from 46.9° away to 0.2° in about 6 minutes (same night) |
| RA dithers over USB, and Park | worked (same night) |
| Dec motor on stars | repeatable to about 0.2% over moves of 1° and 7° (November 2026) |

**Not proven yet:**
- **Shoot the whole plan** from start to finish. It shot its first panel, then stopped safely when cloud came over.
- This public version under the stars. It shares that rig's code but hasn't been out itself.
- The installer on a real Pi, the RA play take-up, and the cable wind-up and lowest-target guards on a real night.

## 1. Parts

| Part | Notes |
|---|---|
| Original Star Adventurer with its Dec bracket and counterweight | the bracket with the slow-motion knob |
| Canon EOS camera and lens | see [which cameras](../README.md#cameras); about 24–85 mm on APS-C or 35–135 mm on full frame |
| Raspberry Pi Zero 2 **WH** and a microSD card, 16 GB or more | the H means the 40-pin header is fitted, so the motor's wires push on. A Pi 3, 4 or 5 should work too, but is untested: [how they differ](hardware.md#which-raspberry-pi). The first Pi Zero and Zero W won't do: they can't run the 64-bit system this needs |
| 5 V supply, 2.5 A or more | a Pi 4 or 5 [needs more](hardware.md#which-raspberry-pi). It runs the Pi and the Dec motor, and the mount too if the hub has no supply of its own |
| USB hub for the camera and the mount | not needed on a Pi 3, 4 or 5, which have full-size ports. Simplest on a Zero: a **USB hub HAT**, a small board that fits on the Pi and gives it full-size USB ports. Any make will do if it says it's for the **Zero 2 W**; some made for the first Zero don't fit. The author's rig uses one. An ordinary hub works too, with an OTG adapter on a Zero |
| **Data** lead, hub to mini-USB, for the mount | a charge-only lead won't work |
| USB lead for the camera | |
| 28BYJ-48 motor, **5 V** version, with a ULN2003 driver board | usually sold as a pair |
| 6 female-to-female jumper wires | |
| GT2 pulley, 20 teeth, 5 mm bore, for a 6 mm belt | goes on the motor |
| Closed GT2 belt, 200 mm long, 6 mm wide | |
| Printed 60-tooth pulley | print [dec_pulley_gt2_60t_6mm.stl](../hardware/dec-drive/dec_pulley_gt2_60t_6mm.stl) in **PETG** |
| M3 nut and M3 grub screw, about 8 mm | they hold the printed pulley on |
| Motor mount and camera riser | you make these to suit your rig: [sizes below](#the-motor-mount-and-the-riser) |
| A Windows PC, once | to change the mount's firmware |

With a **WH** Pi and an ordinary hub there is nothing to solder. **With a hub HAT, check first that the motor's wires can still
reach the Pi's pins:** some HATs cover them. The author's rig has its motor wires soldered to a Pi with no header, so its HAT
isn't in the way; the pins are the same.

**Without the Dec motor** you can still use the rest: the rig turns RA by itself and tells you how far to turn Dec.

## 2. Fit the Dec motor

The motor turns the Dec **slow-motion shaft** through a belt. That shaft comes out of the black Dec block on the side
**opposite the rubber knob**. It is 6 mm across, sticks out about 10 mm and has a flat on it. The knob turns without end
stops, so the motor never runs out of travel.

### The pulley
1. Print the 60-tooth pulley in PETG, **upside down**: the big flange on the bed and the hub on top. A pulley printed in PLA
   with the screw cut straight into the plastic wore out within a day, which is why this one holds a metal nut.
2. Slide the **M3 nut** into the slot in the hub and start the grub screw through it.
3. Push the pulley on with the **hub towards the black block**, leaving a gap of about 1 mm.
4. Turn it until the screw faces the **flat** on the shaft, then tighten.

**Why 60 teeth?** With the 20-tooth pulley on the motor it gives 3:1. At 1:1 the motor stalled. At 3:1 it moved the camera
smoothly with RA upright and turned 90°. There are 40-tooth and 80-tooth versions in
[hardware/dec-drive](../hardware/dec-drive/) if your camera needs less room or your motor needs more force, but
only the 60 has been used on a finished rig.

### The motor mount and the riser
There's no ready-made file for these two parts yet, so make your own to these sizes:

- **Distance between the motor shaft and the Dec shaft:** 58.6 mm with the 60-tooth pulley and the 200 mm belt
  (69.7 mm for 40 teeth, 46.0 mm for 80).
- **Slots, not round holes,** so the motor can slide a few millimetres to set the belt tension.
- **Motor shaft parallel to the Dec shaft,** with the middle of the belt about 10.5 mm out from the face of the block.
- **Fix it to the black block or the green dovetail bar.** Neither turns with Dec.
- **Riser:** the camera swings over the end of the Dec shaft, and the 60-tooth pulley is 42 mm across. Raise the camera
  until it clears the pulley and the motor through a **full turn** of Dec. Check by hand with the Dec clutch loose.

### Belt tension
Fit the 20-tooth pulley to the motor and put the belt on. Set the tension with care, because this motor has little force to
spare: **too tight and it stalls, too loose and the belt skips a tooth**. The belt should be just taut. The tests in
[step 6](#6-test-it-by-day) show whether it's right.

From now on the slow-motion knob is hard to turn by hand. Use the **Dec clutch** for big moves by hand, and keep it **locked**
whenever the motor is moving Dec.

## 3. Wire it up

Unplug the Pi first.

**USB.** Join the hub or HAT to the Pi's **data** port (on a Zero, the one marked USB, not PWR IN). Plug the camera and the mount's
mini-USB into the hub. If a HAT has a power light, cover it.

**Dec motor.** Plug the motor into the ULN2003 board, then join the board to the Pi:

| ULN2003 board | Pi pin | GPIO |
|---|---|---|
| IN1 | 16 | 23 |
| IN2 | 18 | 24 |
| IN3 | 22 | 25 |
| IN4 | 32 | 12 |
| + (5 V) | 2 | |
| − (ground) | 25 | |

Keep the small power jumper on the ULN2003 board fitted. Cover the board's four lights with tape: they flash with every step.

**Power.** Feed the Pi from the 5 V supply. If it restarts when the motor moves, see [Power](hardware.md#power).

**Cables.** Leave enough slack for the camera and mount to turn, and keep the leads away from the belt.

**No ST-4 lead is needed.** The Pi does everything through the mount's USB.

## 4. Prepare the mount

The mount needs Sky-Watcher's own **Advanced firmware** (3.130) so that the Pi can turn RA both ways. You do this once.
Sky-Watcher says you can switch between the Standard and Advanced firmware freely.

1. On Sky-Watcher's website, find the **Motor Controller Firmware Loader** and the Star Adventurer **Advanced** firmware.
   Download the **Standard** firmware too, so you can go back.
2. Join the mount to the Windows PC with the mini-USB data lead.
3. Turn the mount's dial to the **star**. If it's off, the PC still shows a COM port but the loader can't connect.
4. In the loader, turn **auto-detect off**, choose the mount's COM port, pick the Advanced file and update. Don't unplug
   anything until it finishes.
5. Leave **Range of Rotation** at **360**, the default. At 000 the mount can run the wrong way.

If you're not sure what the mount is set to, reset it: with the dial on the star, hold **both arrow buttons for 5 seconds**.
The lights blink; turn the dial off and on again.

**From now on:** dial on the **star**, switch in the **middle** (TIMELAPSE). The mount then sits still until the Pi tells it to
track. Don't touch its switch or buttons during a run.

## 5. Install the software

1. Put Raspberry Pi OS Lite on the card and run the installer, as in [Install](../README.md#install). You type your home
   Wi-Fi in on the computer, so your phone doesn't have to change networks.
2. On your phone, on that same Wi-Fi, open the address it prints and go through the three first steps. For **Your tracker**, set **DEC drive** to
   **Stepper motor** and leave **ST-4 outputs** as it is: nothing is connected to them.
3. Shooting somewhere else? Add that Wi-Fi now, under **Settings → Wi-Fi and clock → Add a network**. Without one, the Pi
   makes its own network as a backup.

## 6. Test it by day

Take the lens cap off only if you need it, keep the Sun well away from the lens, and make sure nothing on the mount can catch.
Keep a hand near the power.

SSH in to the Pi and stop the page first, because it holds the camera, the motor and the mount:

```sh
sudo systemctl stop star-tracker-controller
cd ~/star-tracker-controller
```

**The mount answers** (nothing moves):

```sh
venv/bin/python tools/sa_mount.py probe
```

You should see the firmware version and a **timer** of about 62,000 Hz. A timer of 3,480 Hz means it still has the Standard
firmware.

**RA turns both ways,** 5° forward and 5° back:

```sh
venv/bin/python tools/sa_mount.py fast 5 --move
```
```sh
venv/bin/python tools/sa_mount.py fast -5 --move
```

The way back can hesitate for up to half a minute while the gears take up their play. That's normal.

**The Dec motor turns,** with the Dec clutch locked and the camera on. This is about a quarter of a turn of the motor each way:

```sh
venv/bin/python tools/motor_test.py 1000 8 full
```
```sh
venv/bin/python tools/motor_test.py -1000 8 full
```

Then try a full turn of the Dec knob each way, which is `12228` instead of `1000`. The second number is the time per step, so
smaller is faster: dithers use `8`, and Go to uses `2`. Work down through `8`, `4` and `2`. A pencil mark across the Dec
joint shows whether it comes back to the same place. If it hums, stalls or skips, adjust the belt and check that the camera
is balanced.

## 7. Measure the Dec motor

The rig needs two numbers: how far one motor step moves the camera, and how much slack there is when Dec changes
direction. The camera can measure both indoors.

1. Lock the Dec clutch. Point the camera at something detailed a few metres away, focus on it, and set the dial to **B**. ISO 100 and about f/8
   suit an ordinary room.
2. With the page still stopped, run this. The numbers are the steps per move, the exposure in seconds and your focal length:

   ```sh
   venv/bin/python tools/dec_calibrate.py 1000 1 50
   ```
3. Write down the **arcsec per half-step** and the **backlash**.
4. Start the page again:

   ```sh
   sudo systemctl start star-tracker-controller
   ```

The tool assumes a camera like the 60D (4.3 µm pixels, 5184 pixels wide). For another camera the backlash is still right, but
multiply the arcsec figure by *your pixel size × your image width ÷ 22,291*.

**Expect roughly this:** the author's rig measured 0.95″ indoors and **0.865″** on stars, so the indoor figure was 10% high.
Its backlash was about 600 steps indoors and 345 on stars. The rig corrects itself by plate solving, so the indoor
numbers are good enough to start with.

## 8. Settings

Everything here is on the phone, under **Settings**. The last column is what the author's rig uses.

**Tracker**

| Setting | Start with | Author's rig |
|---|---|---|
| DEC drive | Stepper motor | Stepper motor |
| Dec per motor step | your figure from step 7 | 0.865″ |
| Dec backlash | your figure from step 7 | 400 steps |
| DEC by motor in Go to | on | on |
| Largest Dec move | 45° | 180° |
| Lowest Go to target | 15° | 15° |

**Star Adventurer over USB**

| Setting | Start with | Author's rig |
|---|---|---|
| Star Adventurer on USB | on | on |
| RA by motor in Go to | on | on |
| Largest RA move | 30° | 360° |
| RA speed | 72× | 72× |
| RA play take-up | 0.5° | 0.5° (new, not yet proven) |
| RA by motor in polar alignment | on | on |
| Polar alignment RA turn | 20° | 20° |
| Dither RA over the mount's USB | on | on |

**Home and park:** turn on **Park when the night's runs end** once you trust the rig's moves.

**Before you raise the two “largest move” limits,** loosen the clutches and turn both axes by hand, 180° each way from home.
Watch the cables, the tripod legs and the lens. Raise the limits only if everything clears. The rig never goes more than 180°
from home on either axis, but it can't see a tripod leg.

[Star Adventurer over USB](star-adventurer-usb.md) explains every setting and how the rig behaves.

## 9. First night

1. **Set up.** Level the tripod and point the mount roughly north. Counterweight **down**, camera pointing at the **pole**: this
   is **home**. Lock both clutches. Dial on the star, switch in the middle.
2. **Camera.** Mode dial on **B**, lens on **MF**, lens cap off.
3. **Switch on** and open the page on your phone. Opening it also sets the Pi's clock. In **Settings → Home and park**, press
   **Set home here**.
4. **Polar align** from here, with the camera still at the pole. Press **Start**. The rig takes a frame, turns RA 20°, takes
   another and shows how far out you are. Press **Live**, turn the bolts until both numbers are small, then press **Done**.
   If something hides the sky around the pole, turn Dec by hand to a clear patch at least 30° up. Afterwards, put the mount
   back to home and press **Set home here** again, because the rig can't count a turn made by hand.
5. **Focus.** Use **Autofocus** with a Canon STM lens, or focus on a bright star and press **Focused by hand**.
6. **Load a plan.** Make it in the [Astro Target Planner](https://astroimagingtools.com/astro-target-planner/), press
   **Send**, then **Save plan** on the page that opens.
7. **Go to the first panel.** Open it and press **Go to**. Stay with the rig for the first one. Its first move on each axis is
   small, and it plate-solves after that to check it went the right way. Then it makes the big move, solves again and
   corrects. **Stop** is always on the screen.
8. **Shoot the panel** and look at the first few frames. If the stars in the first one are trailed in RA, raise
    **RA play take-up** to 1°.
9. **Shoot the whole plan** once single panels work. It's the least proven part, so check on it now and then.
10. **At the end,** take your flats and darks before you move anything. Then press **Park**, which takes both axes home and
    stops tracking.

## If something goes wrong

| What you see | What to try |
|---|---|
| The mount isn't found | Use a data lead, not a charge-only one. Dial on the star. Try the lead straight into the Pi to rule out the hub |
| The arrow lights blink | Normal: a program is talking to the mount |
| RA runs the wrong way or won't reverse | Check the timer in step 6 (Advanced firmware), the switch in the middle, and Range of Rotation at 360 |
| RA hands back to you during a Go to | The page says why. Usually the RA clutch was loose |
| The Dec motor hums but doesn't turn | Belt too tight, or the camera out of balance |
| Dec lands short or skips | Belt too loose, Dec clutch loose, or the pulley's grub screw off the flat |
| The Pi restarts when something moves | A weak supply: see [Power](hardware.md#power), or use a powered hub |
| Plate solving fails | Check the focus, the focal length in **Settings → Lens**, and for cloud |

Something else, or it worked? Please [tell us](https://github.com/dgsgc/star-tracker-controller/issues). A second
Star Adventurer would be the best test this project could have.

*Not affiliated with Sky-Watcher or Canon. Changing firmware and adding motors is at your own risk.*
