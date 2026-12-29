# Cameras: what works, and what could

| | Makes |
|---|---|
| **Supported** | Canon EOS DSLRs with B on the mode dial, from about 2008 on; Pentax K DSLRs |
| **Supported: run the camera check first** | Canon EOS with Bulb in M, Canon EOS mirrorless, Nikon, Sony, Olympus / OM System, Panasonic |
| **Not supported** | Fujifilm, and bodies without Bulb over USB |

Star Tracker Controller needs three things from a camera over USB: **Bulb** (open the shutter, hold it for any time, close
it), **save to the card** and a **JPEG** it can copy to the Pi for plate solving. Focus control is a bonus.

The lists on this page are from reading [libgphoto2](https://github.com/gphoto/libgphoto2)'s source (`camlibs/ptp2/config.c`,
`camlibs/ptp2/library.c`) and [pktriggercord](https://github.com/asalamon74/pktriggercord), not from using each body.
Run the [camera check](../README.md#cameras) to find out for sure; it reports exactly what your body offers.

## How each make does Bulb over USB
| Make | Control | How it works | Bodies (from the library's code) |
|---|---|---|---|
| **Canon EOS** | `eosremoterelease` | press and release the shutter remotely; the camera must be in Bulb | EOS DSLRs and mirrorless from about 2008 on |
| **Nikon** | `bulb` | the library switches to M, sets the shutter speed to Bulb, starts and ends the capture | bodies that offer Nikon's “terminate capture” command: the `bulb` control appears only on those |
| **Sony** | `bulb` | half-press, then a “shoot” request; release ends it | bodies with Sony's PC Remote control set (roughly 2017 on: a7 III era, a6400 and later). Older Sonys (NEX, a7/a7 II era) don't show it |
| **Olympus / OM System** | `bulb` | Bulb start and Bulb end commands; dial on M, shutter speed set to Bulb | OM-D bodies with tethering (E-M1 II and later, E-M5 III, OM-1) |
| **Panasonic** | `bulb` | Bulb start and stop commands; dial on M or B | Lumix bodies with tethering (GH5/G9 era and later). Support was added recently, so it needs a recent libgphoto2 |
| **Fujifilm** | `bulb` | **focuses first**, then starts the exposure; it reports a failure when autofocus fails | X bodies with tethering (X-T2 era on). The autofocus step is a problem on stars with manual lenses |
| **Pentax** | not libgphoto2: the program `pktriggercord-cli` | dial on B; newer bodies run on their own Bulb timer, older ones are held open over USB | the bodies pktriggercord supports, except those under [Not supported](#groups) |

## Groups
**Supported**
- **Canon EOS DSLRs** from about 2008 on with **B on the mode dial**.
- **Pentax K DSLRs** that [pktriggercord supports](https://github.com/asalamon74/pktriggercord), after
  [installing it](testing-pentax.md). The exceptions are under Not supported.

**Supported: run the [camera check](../README.md#cameras) first** (no extra hardware; the rig picks the right driver when you plug the camera in)
- **Canon EOS with Bulb as a shutter speed in M** instead of B on the dial (most entry-level DSLRs). Put the dial on M; the rig sets
  the Bulb shutter speed itself.
- **Canon EOS mirrorless**, with B on the dial or Bulb in M.
- **Nikon, Sony, Olympus / OM System and Panasonic** bodies that offer `bulb`. Panasonic also needs a recent libgphoto2: the
  version on the Pi may not offer it.

**Not supported**
- Fujifilm: the library's Bulb starts with an autofocus step that fails without a focusable target or with manual
  lenses. It would need a change in libgphoto2, or a cable release.
- Pentax KP, K-3 II, K-3 III and 645Z: they need their Bulb timer set, and `pktriggercord-cli` can't set it on them.

## What's different from a Canon EOS
- **You focus by hand,** then press **Measure**. The rig still watches the star sizes and tells you if they grow.
- **Set the camera up first:** dial on M (Nikon, Sony, Olympus, Panasonic) or B (Pentax), manual focus, and noise reduction off.
- **Aperture** changes from the page only if the lens allows it over USB. Otherwise set it on the camera or lens.
- **Newer Pentax bodies with their own Bulb timer:** the shortest exposure is 10 seconds and the longest 20 minutes, so alignment frames
  take 10 seconds as well. **Stop** waits for the current frame to finish, as the camera is timing it by itself.
- **Pentax:** each photo takes about 19 seconds to reach the Pi (24 MP RAW, Pi 4), so longer exposures waste less of the night.

### Photos kept on the Pi
Pentax hands each photo over USB and never writes it to its own card, and Sony does the same on some settings. The rig
saves those RAWs on the Pi, as `FRAME_0001` and so on, in `~/star-tracker-controller-data/frames`. Copy them with
[`fetch_frames.py`](../README.md#copying-frames-to-your-computer) as usual, then delete them from the Pi yourself: nothing is
deleted for you. A 24 MP Pentax RAW is roughly 25 to 40 MB, so 200 frames need up to about 8 GB: use a 32 GB card or larger. The rig won't
start a frame with less than 1 GB free.

**Can't do Bulb over USB** (a cable release on the camera's remote socket, driven by the Pi, would still work; not
built yet)
- Nikon entry bodies without the “terminate capture” command. The camera check shows whether `bulb` is offered:
  if not, it's in this group. The D3000, D3100 and D5000 are the likeliest.
- Older Sonys without PC Remote control.
- Older Canon EOS (350D/400D era) without the EOS remote release.

## Reports
Each camera report (the camera check's output in an issue) settles one body, pass or fail. For makes other than Canon, the
check's **Try real exposures** (`--try-bulb` over SSH) takes one exposure with the library's plain `bulb` control and two the way the rig does it.
