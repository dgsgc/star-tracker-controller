# Cameras: what works, and what could

| | Makes |
|---|---|
| **Works** | Canon EOS 60D |
| **Should work, not tested yet** | Other Canon EOS from about 2008 on |
| **Possible, not tested yet:** written from the libraries' code only | Nikon, Sony, Olympus / OM System, Panasonic, Pentax |
| **Not supported** | Fujifilm, and bodies without Bulb over USB |

Star Tracker Controller needs three things from a camera over USB: **Bulb** (open the shutter, hold it for any time, close
it), **save to the card** and a **JPEG** it can copy to the Pi for plate solving. Focus control is a bonus.

The lists on this page are from reading [libgphoto2](https://github.com/gphoto/libgphoto2)'s source (`camlibs/ptp2/config.c`,
`camlibs/ptp2/library.c`) and [pktriggercord](https://github.com/asalamon74/pktriggercord), not from using each body. **The EOS 60D works; every other body is not tested yet.**
Run the [camera check](../README.md#cameras) to find out for sure; it reports exactly what your body offers.

## How each make does Bulb over USB
| Make | Control | How it works | Bodies (from the library's code) |
|---|---|---|---|
| **Canon EOS** | `eosremoterelease` | press and release the shutter remotely; the camera must be in Bulb | EOS DSLRs and mirrorless from about 2008 on. **The 60D works** |
| **Nikon** | `bulb` | the library switches to M, sets the shutter speed to Bulb, starts and ends the capture | bodies that offer Nikon's “terminate capture” command: the `bulb` control appears only on those |
| **Sony** | `bulb` | half-press, then a “shoot” request; release ends it | bodies with Sony's PC Remote control set (roughly 2017 on: a7 III era, a6400 and later). Older Sonys (NEX, a7/a7 II era) don't show it |
| **Olympus / OM System** | `bulb` | Bulb start and Bulb end commands; dial on M, shutter speed set to Bulb | OM-D bodies with tethering (E-M1 II and later, E-M5 III, OM-1) |
| **Panasonic** | `bulb` | Bulb start and stop commands; dial on M or B | Lumix bodies with tethering (GH5/G9 era and later). Support was added recently, so it needs a recent libgphoto2 |
| **Fujifilm** | `bulb` | **focuses first**, then starts the exposure; it reports a failure when autofocus fails | X bodies with tethering (X-T2 era on). The autofocus step is a problem on stars with manual lenses |
| **Pentax** | not libgphoto2: the program `pktriggercord-cli` | dial on B; the K-70, K-1 and K-1 II run on their own Bulb timer, older bodies are held open over USB | K-70, K-1, K-1 II, and older K bodies such as the K-5, K-30, K-50 and K-3 |

## Groups
**Supported now**
- Canon EOS with **B on the mode dial** (the 60D works; the others are not tested yet): 50D, 60D, 70D, 80D, 90D, 7D, 7D Mark II, 5D Mark II/III/IV, 6D,
  6D Mark II, 1D X series and mirrorless with B on the dial (for example R5, R6, R6 Mark II, R7).
- Canon EOS with **Bulb as a shutter speed in M** instead of B on the dial: the Rebel / xxxD / xxxxD line (500D,
  550D, 600D, 650D, 700D, 750D, 760D, 800D, 850D, 100D, 200D, 250D, 1100D–4000D), 77D and mirrorless such as the M
  series and R bodies without B on the dial. Put the dial on M; the rig sets the Bulb shutter speed itself. Not yet
  tested on one of these bodies.

**Possible, not tested yet** (no extra hardware; the rig picks the right driver when you plug the camera in)
- Nikon, Sony, Olympus / OM System and Panasonic bodies that offer `bulb`. Panasonic also needs a recent libgphoto2: the
  version on the Pi may not offer it.
- Pentax K-70, K-1, K-1 II and older K bodies, after [installing one extra program](testing-pentax.md).

**Not supported**
- Fujifilm: the library's Bulb starts with an autofocus step that fails without a focusable target or with manual
  lenses. It would need a change in libgphoto2, or a cable release.
- Pentax KP, K-3 II, K-3 III and 645Z: they need their Bulb timer set, and `pktriggercord-cli` can't set it on them.

## What's different from a Canon EOS
- **You focus by hand,** then press **Measure**. The rig still watches the star sizes and tells you if they grow.
- **Set the camera up first:** dial on M (Nikon, Sony, Olympus, Panasonic) or B (Pentax), manual focus, and noise reduction off.
- **Aperture** changes from the page only if the lens allows it over USB. Otherwise set it on the camera or lens.
- **Pentax K-70, K-1 and K-1 II:** the shortest exposure is 10 seconds and the longest 20 minutes, so alignment frames
  take 10 seconds as well. **Stop** waits for the current frame to finish, as the camera is timing it by itself.

### Photos kept on the Pi
Pentax hands each photo over USB and never writes it to its own card, and Sony does the same on some settings. The rig
saves those RAWs on the Pi, as `FRAME_0001` and so on, in `~/star-tracker-controller-data/frames`. Copy them with
[`fetch_frames.py`](../README.md#copying-frames-to-your-computer) as usual, then delete them from the Pi yourself: nothing is
deleted for you. A K-70 RAW is roughly 25 to 40 MB, so 200 frames need up to about 8 GB: use a 32 GB card or larger. The rig won't
start a frame with less than 1 GB free.

**Can't do Bulb over USB** (a cable release on the camera's remote socket, driven by the Pi, would still work; not
built yet)
- Nikon entry bodies without the “terminate capture” command. The camera check shows whether `bulb` is offered:
  if not, it's in this group. The D3000, D3100 and D5000 are the likeliest.
- Older Sonys without PC Remote control.
- Older Canon EOS (350D/400D era) without the EOS remote release.

## Reports
Each camera report (the camera check's output in an issue) settles one body, pass or fail. For makes other than Canon, the
check with `--try-bulb` takes one exposure with the library's plain `bulb` control and two the way the rig does it.
They're collected in the README's
[Cameras that work](../README.md#cameras-that-work) table.
