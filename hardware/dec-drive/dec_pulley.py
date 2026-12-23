"""GT2 pulley for the Star Adventurer DEC slow-motion shaft (20T by default; any tooth count).

Fits the 6 mm shaft that sticks out 10 mm from the black DEC block, and a 6 mm wide GT2 belt.
The flat (4.8 mm across) is only a section of the shaft, not all the way to the end, so the bore
is round by default and an M3 grub screw presses on the flat. Set GRUB_Z so the screw lines up with it.
The hub goes towards the black DEC block.

Run:  python dec_pulley.py [TEETH ...]   e.g.  python dec_pulley.py 40 60 80
      (needs: pip install manifold3d numpy)
Output: dec_pulley_gt2_<TEETH>t_6mm.stl next to this file, plus the motor-to-DEC shaft spacing
for a 200 mm closed GT2 belt with the motor's 20T pulley.

Printing: 20T hub side down. Larger pulleys print upside down (far flange on the bed), so the
only overhang is the 2 mm rim of the hub-side flange.

Tooth profile: the standard GT2 2 mm profile used by the widely shared parametric pulley
(droftarts), with the usual 0.2 mm extra tooth width so printed teeth don't pinch the belt.
"""
import math
import os
import struct

import numpy as np
from manifold3d import CrossSection, Manifold

# ---------------- Parameters (mm) ----------------
TEETH = 20
PITCH = 2.0
PITCH_LINE_OFFSET = 0.254          # GT2
BELT_WIDTH = 6.0
TOOTH_SECTION = BELT_WIDTH + 1.0   # toothed height, belt plus clearance
FLANGE_T = 1.0                     # each flange
FLANGE_EXTRA_R = 2.0               # flange radius beyond the tooth tips
HUB_H = 5.0                        # hub height (towards the DEC block)
HUB_D = 18.0                       # 18 leaves ~2 mm of wall outside the nut slot (the nut pushes outwards)
BORE_D = 6.0 + 0.3                 # 6 mm shaft plus print clearance
D_BORE = False                     # True only if the flat runs right to the shaft end
FLAT_ACROSS = 4.8 + 0.1            # D flat: distance from the flat to the far side of the shaft, plus clearance
# Grub screw. NUT_TRAP = True: an M3 hex nut slides into a slot from the hub face and the grub screw
# runs in the nut (a steel thread; the printed thread in the first PLA pulley chewed out, 19 Nov 2026).
NUT_TRAP = True
NUT_AF = 5.5 + 0.3                 # M3 nut across flats, plus print clearance
NUT_T = 2.4 + 0.4                  # M3 nut thickness, plus clearance
GRUB_HOLE_D = 3.4 if NUT_TRAP else 2.6   # clearance for the screw through the nut slot, or self-tapping
# Grub screw centre, measured from the hub face (the face towards the block). The flat runs from
# 2 mm to 8 mm out from the block face (measured 17 Nov 2026). Fitted with a 1 mm gap to the block,
# the screw lands at GRUB_Z + 1 mm: inside the flat with room either side.
GRUB_Z = 2.9 if NUT_TRAP else 3.5
EXTRA_TOOTH_WIDTH = 0.2
SEGMENTS = 180

GT2_2MM = [  # tooth cavity outline; +y points to the pulley centre
    (0.747183, -0.5), (0.747183, 0), (0.647876, 0.037218), (0.598311, 0.130528),
    (0.578556, 0.238423), (0.547158, 0.343077), (0.504649, 0.443762), (0.451556, 0.53975),
    (0.358229, 0.636924), (0.2484, 0.707276), (0.127259, 0.750044), (0, 0.76447),
    (-0.127259, 0.750044), (-0.2484, 0.707276), (-0.358229, 0.636924), (-0.451556, 0.53975),
    (-0.504797, 0.443762), (-0.547291, 0.343077), (-0.578605, 0.238423), (-0.598311, 0.130528),
    (-0.648009, 0.037218), (-0.747183, 0), (-0.747183, -0.5),
]
TOOTH_WIDTH = 1.494


def pulley(TEETH=TEETH):
    od = 2 * (TEETH * PITCH / (2 * math.pi) - PITCH_LINE_OFFSET)
    width_scale = (TOOTH_WIDTH + EXTRA_TOOTH_WIDTH) / TOOTH_WIDTH
    dist = math.sqrt((od / 2) ** 2 - ((TOOTH_WIDTH + EXTRA_TOOTH_WIDTH) / 2) ** 2)

    tooth = CrossSection([GT2_2MM]).scale((width_scale, 1.0)).translate((0, -dist))
    ring = CrossSection.circle(od / 2, SEGMENTS)
    for i in range(TEETH):
        ring = ring - tooth.rotate(i * 360.0 / TEETH)

    flange_r = od / 2 + FLANGE_EXTRA_R
    z = 0.0
    body = Manifold.cylinder(HUB_H, HUB_D / 2, HUB_D / 2, SEGMENTS)
    z += HUB_H
    body += Manifold.cylinder(FLANGE_T, flange_r, flange_r, SEGMENTS).translate((0, 0, z))
    z += FLANGE_T
    body += ring.extrude(TOOTH_SECTION).translate((0, 0, z))
    z += TOOTH_SECTION
    body += Manifold.cylinder(FLANGE_T, flange_r, flange_r, SEGMENTS).translate((0, 0, z))
    z += FLANGE_T
    total = z

    # Bore: round by default; D-shaped (circle cut by the flat at +y) if D_BORE
    r = BORE_D / 2
    bore = CrossSection.circle(r, SEGMENTS)
    if D_BORE:
        flat_y = FLAT_ACROSS - r          # flat sits this far from the centre
        half_plane = CrossSection.square((BORE_D + 2, BORE_D + 2)).translate((-(BORE_D + 2) / 2, flat_y - (BORE_D + 2)))
        bore = bore ^ half_plane
    body -= bore.extrude(total + 2).translate((0, 0, -1))

    # Grub screw hole along +y, aimed at the flat
    grub = Manifold.cylinder(HUB_D, GRUB_HOLE_D / 2, GRUB_HOLE_D / 2, 48).rotate((-90, 0, 0))
    body -= grub.translate((0, 0, GRUB_Z))

    if NUT_TRAP:
        # Slot for the nut, between the bore and the hub's outside, open at the hub face (z = 0)
        # so the nut drops in before the pulley goes on the shaft. Nut corners point up and down.
        y0 = BORE_D / 2 + 1.0
        slot_top = GRUB_Z + NUT_AF / 2 / math.cos(math.pi / 6) + 0.2
        slot = Manifold.cube((NUT_AF, NUT_T, slot_top + 1)).translate((-NUT_AF / 2, y0, -1))
        body -= slot
    return body, od, flange_r, total


def belt_centres(belt_mm, z_small, z_big):
    """Centre distance for a closed GT2 belt of belt_mm around two pulleys."""
    d1, d2 = z_small * PITCH / math.pi, z_big * PITCH / math.pi
    b = belt_mm - math.pi * (d1 + d2) / 2
    return (b + math.sqrt(b * b - 2 * (d2 - d1) ** 2)) / 4


def write_stl(manifold, path, label=b"DEC pulley GT2"):
    mesh = manifold.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    with open(path, "wb") as f:
        f.write(label[:80].ljust(80, b" "))
        f.write(struct.pack("<I", len(t)))
        for a, b, c in t:
            p0, p1, p2 = v[a], v[b], v[c]
            n = np.cross(p1 - p0, p2 - p0)
            n = n / (np.linalg.norm(n) or 1.0)
            f.write(struct.pack("<12fH", *n, *p0, *p1, *p2, 0))
    return len(t)


if __name__ == "__main__":
    import sys
    for teeth in [int(a) for a in sys.argv[1:]] or [TEETH]:
        body, od, flange_r, total = pulley(teeth)
        name = f"dec_pulley_gt2_{teeth}t_6mm{'D' if D_BORE else ''}.stl"
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        tris = write_stl(body, out, f"DEC pulley GT2 {teeth}T 6mm bore".encode())
        print(f"{teeth}T: tooth tip diameter {od:.2f} mm, flange diameter {2 * flange_r:.2f} mm, "
              f"height {total:.1f} mm, ratio {teeth / 20:.0f}:1 with the motor's 20T")
        print(f"     200 mm belt -> motor shaft {belt_centres(200, 20, teeth):.1f} mm from the DEC shaft")
        print(f"     volume {body.volume():.0f} mm^3, genus {body.genus()}, status {body.status()}, triangles {tris}")
        print("     wrote", out)
