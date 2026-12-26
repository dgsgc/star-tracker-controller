# Star Adventurer over USB: settings and behaviour

**Building one?** Start with the [full Star Adventurer guide](star-adventurer.md). This page explains each setting and how
the rig behaves.

For owners of the **original Sky-Watcher Star Adventurer** (the first model, with the N / TIMELAPSE / S switch
and a mini-USB port). With its mini-USB on the Pi, the rig can turn RA itself: Go to with RA and Dec by motor,
the polar-alignment turn, Park, and a whole mosaic plan in one go. The rig finds the mount by itself; every other tracker runs
[camera only](hardware.md).

> **RA by motor is off until you turn it on.** Use it by day first, with nothing on
> the head that can catch, and keep a hand near the power switch. Reports are very welcome (open an issue).
>
> **What works** (figures from 22 December 2026: original Star Adventurer, EOS 60D, 50 mm lens, Dec stepper):
> - **Polar alignment** with the 20° RA turn by motor: 23.1′ from the pole, then 1.9′ after turning the bolts live.
> - **Go to** with RA and Dec by motor: from 46.9° away to 0.2° in about 6 minutes.
> - **Dithers over USB** and **Park**.
> - **Shoot the whole plan** shoots a panel and stops safely when cloud blocks a plate solve.
>
> **Not tested yet under the stars:** a whole plan from start to finish, the RA play take-up, the wind-up and lowest-target
> guards, and this public version itself, which shares the author's rig's code.

The Star Adventurer 2i, GTi and Mini are not tested yet. The rig asks what's there without moving anything. If one of them answers, the
page shows it as found and not tested yet: go carefully, by day.

## What you need

- **A USB hub** on the Pi's data port, for the camera and the mount (a powered hub is safer; an unpowered one
  works on a Pi Zero 2 W). Link the mount's
  mini-USB to the hub with a **data** lead. A 5 V-only power lead won't work.
- **Sky-Watcher's Advanced firmware 3.130** on the mount, for moves in both directions. Flash it with Sky-Watcher's
  **Motor Controller Firmware Loader** (MCFirmwareLoader, Windows) from their website. Turn the dial to the star
  symbol so the mount is on (with it off the USB chip still shows a COM port, but the loader can't connect). Turn
  auto-detect off and pick the port. Sky-Watcher says you can switch freely between the Standard and Advanced
  firmware, so you can flash the Standard one back the same way.
- **The switch in the middle (TIMELAPSE)** and the dial on the star. In this position the Advanced firmware
  doesn't track by itself, so nothing fights the rig. The rig starts tracking (1×) when a run starts.
- **Range of Rotation left at 360** (the Advanced firmware's default). At 000 ("rotate in one direction without
  stop") the mount ran the way of its last real move, whatever it was asked. To put it right, do a **factory
  reset**: dial on the star, hold both arrow buttons for 5 seconds (the backlight blinks; turn the dial off and on
  again to stop the blinking).

On the **Standard firmware** the rig can still stop and start tracking and dither RA over USB (switch on N),
but it refuses RA moves. On that firmware the N/S switch decides the direction, and moves against it stall or
run the wrong way.

## Settings

Settings → **Tracker**, once the mount is found. There's no master switch: with nothing on USB the rig runs the camera only. It asks each
USB serial port what it is, and leaves alone anything that doesn't answer as a tracker.

| Setting | Default | What it does |
|---|---|---|
| RA by motor in Go to | off | Go to turns RA over USB while the Dec stepper (if you have one) turns Dec, then solves and corrects, up to 4 rounds |
| Largest RA move | 30° | Bigger moves are left to you. Up to 360° lets Go to go the long way round to keep within 180° of home |
| RA speed in Go to | 72× | 72× sidereal is 18° a minute. The mount follows the rate up to 72× and tops out at about 74× whatever is asked |
| RA play take-up | 0.5° | Takes up the play in the RA gears, so tracking bites at once after a Go to (see below). 0 turns it off |
| Lowest Go to target | 15° | With motors on, Go to refuses targets lower than this right now |
| RA by motor in polar alignment | off | **Start** takes frame 1, turns RA, takes frame 2 and shows the error: only the bolts are left to you |
| Polar alignment RA turn | 20° | About 70 s at 72×. Use 30° for 135 mm or longer. Negative turns backward (away from a tripod leg) |
| Park when done | off | After a single run, or a plan's last panel, RA and Dec go back to home and tracking stops |
| Stop tracking when a run ends | off | Stops the mount's tracking when a run finishes all its frames |

**Tracking: Track** and **Stop**, on the same screen, work any time except during a run.

**For big Go tos,** raise **Largest RA move** (30° to start with) and **Largest Dec move**
(45°). Until you do, anything bigger is left to you to turn by hand.

## How it behaves

- **Dithers** read the mount's own position before and after, so each one is measured. They start by themselves when the mount is
  found; set how often in Settings → Dither.
- **Unplugged or switched off:** the page says **Tracker not found**. A run under way carries on without dithers, and the log says so.
- **Home** is where the night starts, usually counterweight down and camera at the pole (where polar alignment
  leaves the rig). The rig adds up every RA and Dec move from home and saves it, so a rig restart keeps it.
  Switching the mount off and on makes its present RA position home again. **Set home here**
  (Settings → Home and park) marks the present position.
- **Wind-up guard:** Go to won't take either axis more than 180° from home. If the short way round in RA would, it
  goes the long way round, if Largest RA move allows it. During a run, if tracking takes RA within 3° of the limit,
  the run ends and the rig parks.
- **Park** (Settings → Home and park) drives RA and Dec back to home together and leaves tracking off.
- **Shoot the whole plan** (the Plan screen) goes to each unfinished panel of the plan in turn (Go to, then one
  more check if needed), shoots its frames, then goes to the next. Panels too low just now are skipped. It needs RA by
  motor in Go to and a Dec stepper (Dec by motor in Go to).
- **RA play take-up:** the RA gears have a little play. After a backward move, tracking has to close it before the
  camera moves with the sky, and the first sub can trail. So a backward move in Go to goes 0.5° too far and comes forward
  again, and Go to turns RA forward by the same amount before its first frame unless the last move already did.
- **Safety as with the Dec motor:** the first RA move of a session is at most 1° and is checked by the next plate
  solve. If it went the wrong way (southern hemisphere), the direction is reversed. If it goes wrong twice, or RA
  barely moved (clutch loose), or a USB move fails, RA goes back to you for that panel and the reason is shown.

## Things the mount does

- **It won't run backward below its own count zero.** The count restarts at zero at power-on and whenever the
  switch or buttons are used. The rig sets the count before each move so the whole move fits, so the position
  stays continuous. Don't touch the mount's switch or buttons during a run.
- **The first starts after a change of direction are dropped** while the gear's play is taken up. The rig
  restarts it until it runs, so a reversal can take up to about half a minute longer than a move the same way.
- **The arrow backlights blink** while a program talks to the mount over USB. That's the link, not low power.

## Bench tool

`tools/sa_mount.py` talks to the mount directly (Mac or Pi, standard library only). `ports`, `probe`, `status`
and `watch SECONDS` are read-only; `stop`, `track RATE`, `slew DEGREES` and `fast DEGREES` need `--move`.
Start with `probe`: it shows the firmware version and the timer (Advanced: about 62,000 Hz; Standard: 3,480 Hz).
