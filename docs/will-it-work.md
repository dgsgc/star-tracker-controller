# Will it work with mine?

**Works** means someone has used it for real. **Not tested yet** means it should work but nobody has told us so: if that's yours, please
[tell us how it goes](#tell-us), good or bad.

## Your tracker

| Tracker | Result | What you get |
|---|---|---|
| **Sky-Watcher Star Adventurer, original** (N / TIMELAPSE / S switch, mini-USB port) | **Works** | Full control over USB: Go to, dithering, polar alignment and Park. Moving Dec by itself needs a small motor. [Guide](star-adventurer.md) |
| Star Adventurer 2i and Mini, iOptron SkyGuider Pro | Not tested yet | Camera only for now. These are next for full control |
| Any other star tracker | Not tested yet | Camera only |

**Camera only** means one USB lead to the camera and nothing connected to the tracker. The rig takes the pictures, checks focus, and helps you
polar align and find targets. You turn the tracker by hand, and there's no dithering. [Guide](hardware.md)

## Your camera

| Camera | Result | Notes |
|---|---|---|
| **Canon EOS DSLRs with B on the mode dial** (about 2008 on) | **Works** | Any exposure length, saved on the camera's card. Autofocus needs an STM lens |
| **Pentax K DSLRs** | **Works** | Needs [one extra program](testing-pentax.md). Photos are kept on the Pi. You focus by hand |
| Canon EOS DSLRs with **Bulb in M** | Not tested yet | Put the dial on M and the rig sets Bulb itself |
| Canon EOS mirrorless | Not tested yet | Bodies with B on the dial, or Bulb in M |
| Nikon, Sony, Olympus / OM System, Panasonic | Not tested yet | Only bodies that offer Bulb over USB. You focus by hand |
| Canon EOS 350D and 400D | **Won't work** | No remote release over USB |
| Pentax KP, K-3 II, K-3 III, 645Z | **Won't work** | Their Bulb timer can't be set over USB |
| Fujifilm | **Won't work** | It tries to autofocus first, which fails on stars |

Not sure? The [camera check](../README.md#cameras) takes about two minutes, indoors, with no tracker. More on each make: [cameras](cameras.md).

## Your lens

| Lens | Result |
|---|---|
| **50 mm on a crop-sensor (APS-C) camera** | **Works** |
| 35 to 85 mm on APS-C, 50 to 135 mm on full frame | Not tested yet |
| 24 mm on APS-C, 35 mm on full frame | Not tested yet. Expect some pictures not to solve |
| Longer than about 85 mm on APS-C, or 135 mm on full frame | **Too long** for polar alignment and finding targets. You can still take pictures |

**Autofocus** works with the Canon EF 50 mm f/1.8 STM. Other STM lenses: not tested yet. With any other lens, focus by hand.

## Your Raspberry Pi

| Pi | Result | Notes |
|---|---|---|
| **Zero 2 W or 2 WH** | **Works** | The one to get. The WH has its pins fitted |
| **4** | **Works** | Needs a stronger power supply. The Dec motor is not tested yet on it |
| 3 and 5 | Not tested yet | The 5 needs a stronger power supply |
| Zero or Zero W (first version) | **Won't work** | Can't run the 64-bit system |

[How they differ](hardware.md#which-raspberry-pi)

## Tell us
- **Cameras:** the [camera report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=camera-report.yml) form.
- **Trackers:** the [tracker report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=tracker-report.yml) form.

A line only changes to **Works** after a report from someone who used it.
