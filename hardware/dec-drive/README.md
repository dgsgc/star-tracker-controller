# Dec motor pulleys

Printed GT2 pulleys for the slow-motion shaft of the original Star Adventurer's Dec bracket (6 mm shaft with a flat, about
10 mm long). For a 6 mm wide belt. The full build is in [the Star Adventurer guide](../../docs/star-adventurer.md#2-fit-the-dec-motor).

| File | With the motor's 20 teeth | Motor shaft to Dec shaft, 200 mm belt | Across the flanges | Used? |
|---|---|---|---|---|
| `dec_pulley_gt2_40t_6mm.stl` | 2:1 | 69.7 mm | 29.0 mm | no |
| `dec_pulley_gt2_60t_6mm.stl` | 3:1 | 58.6 mm | 41.7 mm | **yes, on the author's rig** |
| `dec_pulley_gt2_80t_6mm.stl` | 4:1 | 46.0 mm | 54.4 mm | no |

Print them in PETG, big flange on the bed and hub on top. An M3 nut slides into the hub and an M3 grub screw runs through it
onto the flat.

`dec_pulley.py` makes them, for any number of teeth: `pip install manifold3d numpy`, then `python dec_pulley.py 60`.
