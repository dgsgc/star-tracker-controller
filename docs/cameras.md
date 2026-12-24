# Cameras: what works, and what could

**Today it can only shoot with Canon EOS cameras,** and only the EOS 60D has been tested. Every other make on this page is one
that *could* work: the camera library offers Bulb for it, but this software doesn't have the code to use it yet.

Star Tracker Controller needs three things from a camera over USB: **Bulb** (open the shutter, hold it for any time, close
it), **save to the card** and a **JPEG** it can copy to the Pi for plate solving. Focus control is a bonus.

This page is from reading [libgphoto2](https://github.com/gphoto/libgphoto2)'s source (`camlibs/ptp2/config.c`,
`camlibs/ptp2/library.c`, `camlibs/pentax/`), not from testing each body. **Only the EOS 60D has been tested.**
Run the [camera check](../README.md#cameras) to find out for sure; it reports exactly what your body offers.

## How each make does Bulb over USB in libgphoto2
| Make | Control | How it works | Bodies (from the library's code) |
|---|---|---|---|
| **Canon EOS** | `eosremoterelease` | press and release the shutter remotely; the camera must be in Bulb | EOS DSLRs and mirrorless from about 2008 on. **Supported now** |
| **Nikon** | `bulb` | the library switches to M, sets the shutter speed to Bulb, starts and ends the capture | bodies that offer Nikon's “terminate capture” command: the `bulb` control appears only on those |
| **Sony** | `bulb` | half-press, then a “shoot” request; release ends it | bodies with Sony's PC Remote control set (roughly 2017 on: a7 III era, a6400 and later). Older Sonys (NEX, a7/a7 II era) don't show it |
| **Olympus / OM System** | `bulb` | Bulb start and Bulb end commands; dial on M, shutter speed set to Bulb | OM-D bodies with tethering (E-M1 II and later, E-M5 III, OM-1) |
| **Panasonic** | `bulb` | Bulb start and stop commands; dial on M or B | Lumix bodies with tethering (GH5/G9 era and later). Support was added recently, so it needs a recent libgphoto2 |
| **Fujifilm** | `bulb` | **focuses first**, then starts the exposure; it reports a failure when autofocus fails | X bodies with tethering (X-T2 era on). The autofocus step is a problem on stars with manual lenses |
| **Pentax** | `bulb` (pentax driver) | dial on B, then Bulb on and off | K10D, K20D, K-5, K-5 II, K-30, K-01, K-3, K-3 II, K-3 III, K-1, K-1 II, K-70, KP |

## Groups
**Supported now**
- Canon EOS with **B on the mode dial** (only the 60D is tested): 50D, 60D, 70D, 80D, 90D, 7D, 7D Mark II, 5D Mark II/III/IV, 6D,
  6D Mark II, 1D X series and mirrorless with B on the dial (for example R5, R6, R6 Mark II, R7).
- Canon EOS with **Bulb as a shutter speed in M** instead of B on the dial: the Rebel / xxxD / xxxxD line (500D,
  550D, 600D, 650D, 700D, 750D, 760D, 800D, 850D, 100D, 200D, 250D, 1100D–4000D), 77D and mirrorless such as the M
  series and R bodies without B on the dial. Put the dial on M; the rig sets the Bulb shutter speed itself. Not yet
  tested on one of these bodies.

**Could work, but not yet: needs its own camera code** (no extra hardware)
- Nikon bodies that offer `bulb`.
- Sony bodies that offer `bulb`.
- Olympus / OM System and Panasonic bodies that offer `bulb`.

**Needs more than that**
- Pentax K bodies in the list above: the library's Pentax driver copies each photo out of the camera's own memory over USB,
  then clears it, so photos may never reach the card. The rig would have to save every RAW on the Pi. The driver also has no
  focus control. (From reading the driver; not tried on a camera.)
- Fujifilm: the library's Bulb starts with an autofocus step that fails without a focusable target or with manual
  lenses. It would need a change in libgphoto2, or a cable release.
- Any body where `bulb` exists but files land only in the camera's memory, or the JPEG can't be copied.

**Can't do Bulb over USB** (a cable release on the camera's remote socket, driven by the Pi, would still work; not
built yet)
- Nikon entry bodies without the “terminate capture” command. The camera check shows whether `bulb` is offered:
  if not, it's in this group. The D3000, D3100 and D5000 are the likeliest.
- Older Sonys without PC Remote control.
- Older Canon EOS (350D/400D era) without the EOS remote release.

## Reports
Each camera report (the camera check's output in an issue) settles one body. For makes other than Canon, the check
with `--try-bulb` takes one real exposure through the camera library's `bulb` control, after setting the camera to
save to its card and, where offered, the shutter speed to Bulb; a passing report there means a camera module for
that make is worth writing. They're collected in the README's
[Tested cameras](../README.md#tested-cameras) table.
