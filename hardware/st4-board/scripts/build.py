"""Step 1 (KiCad python): board outline, footprints, nets. Writes base.kicad_pcb and pads.json."""
import json, math, os, sys
import pcbnew
from pcbnew import VECTOR2I, FromMM, ToMM

OUT = sys.argv[1]
FP = os.environ.get("KICAD_FOOTPRINTS", "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
W, H, R = 65.0, 30.0, 3.0          # Pi Zero outline, corner radius
HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)]

board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.SetCopperLayerCount(2)

def P(x, y):
    return VECTOR2I(FromMM(x), FromMM(y))

def edge_line(a, b):
    s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(P(*a)); s.SetEnd(P(*b)); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(FromMM(0.1)); board.Add(s)

def edge_arc(c, start, angle):
    s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_ARC)
    s.SetCenter(P(*c)); s.SetStart(P(*start)); s.SetArcAngleAndEnd(pcbnew.EDA_ANGLE(angle, pcbnew.DEGREES_T))
    s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(FromMM(0.1)); board.Add(s)

edge_line((R, 0), (W - R, 0)); edge_line((W, R), (W, H - R)); edge_line((W - R, H), (R, H)); edge_line((0, H - R), (0, R))
edge_arc((W - R, R), (W - R, 0), 90); edge_arc((W - R, H - R), (W, H - R), 90)
edge_arc((R, H - R), (R, H), 90); edge_arc((R, R), (0, R), 90)

nets = {}
def net(name):
    if name not in nets:
        n = pcbnew.NETINFO_ITEM(board, name); board.Add(n); nets[name] = n
    return nets[name]

def place(lib, name, ref, value, x, y, rot=0.0, back=False):
    m = pcbnew.FootprintLoad(f"{FP}/{lib}.pretty", name)
    m.SetReference(ref); m.SetValue(value)
    board.Add(m)
    if back:
        m.Flip(m.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM if hasattr(pcbnew, "FLIP_DIRECTION_TOP_BOTTOM") else False)
    m.SetOrientationDegrees(rot)
    m.SetPosition(P(x, y))
    return m

def pads(m):
    return {p.GetNumber(): (round(ToMM(p.GetPosition().x), 3), round(ToMM(p.GetPosition().y), 3)) for p in m.Pads()}

# ---- J1: Pi header socket, mounted underneath, pads matching the Pi's pins seen from above
def hdr_xy(n):
    k = (n + 1) // 2
    return (8.37 + (k - 1) * 2.54, 4.77 if n % 2 else 2.23)

J1 = None
for back in (True, False):
    for rot in (0, 90, 180, 270):
        if J1 is not None:
            break
        m = place("Connector_PinSocket_2.54mm", "PinSocket_2x20_P2.54mm_Vertical", "J1", "Pi header", 0, 0, rot, back)
        p = pads(m)
        dx = hdr_xy(1)[0] - p["1"][0]; dy = hdr_xy(1)[1] - p["1"][1]
        m.SetPosition(P(ToMM(m.GetPosition().x) + dx, ToMM(m.GetPosition().y) + dy))
        p = pads(m)
        if all(abs(p[str(n)][0] - hdr_xy(n)[0]) < 0.01 and abs(p[str(n)][1] - hdr_xy(n)[1]) < 0.01 for n in range(1, 41)):
            J1 = m
            print(f"J1 placed: back={back} rot={rot}")
        else:
            board.Remove(m)
assert J1 is not None, "no orientation of the socket matches the Pi header"

# ---- optocouplers: inputs (1 anode, 2 cathode) on top, outputs (4 collector, 3 emitter) below
CH = [("U1", "R1", "RA+", 11, 3), ("U2", "R2", "RA-", 13, 6), ("U3", "R3", "DEC+", 15, 4), ("U4", "R4", "DEC-", 29, 5)]
OX = [14.5, 23.5, 32.5, 41.5]
for (u, r, sig, hp, st4), cx in zip(CH, OX):
    m = None
    for rot in (0, 90, 180, 270):
        m = place("Package_DIP", "SMDIP-4_W9.53mm", u, "LTV-817S (PC817, SMD)", cx, 16.0, rot)
        p = pads(m)
        if p["1"][1] < 16 and p["2"][1] < 16 and p["1"][0] > p["2"][0]:
            break
        board.Remove(m)
    p = pads(m)
    m.FindPadByNumber("1").SetNet(net(f"/{sig}_IN"))
    m.FindPadByNumber("2").SetNet(net("GND"))
    m.FindPadByNumber("4").SetNet(net(f"/ST4_{sig}"))
    m.FindPadByNumber("3").SetNet(net("/ST4_COMMON"))
    rm = place("Resistor_SMD", "R_0805_2012Metric", r, "330R", p["1"][0], 8.2, 90)
    rp = pads(rm)
    top, bot = sorted(rp, key=lambda k: rp[k][1])
    rm.FindPadByNumber(top).SetNet(net(f"/{sig}_GPIO"))
    rm.FindPadByNumber(bot).SetNet(net(f"/{sig}_IN"))
    J1.FindPadByNumber(str(hp)).SetNet(net(f"/{sig}_GPIO"))

for n in (9, 25, 39):            # inner-row ground pins; the Pi joins all its ground pins itself
    J1.FindPadByNumber(str(n)).SetNet(net("GND"))
J1.FindPadByNumber("2").SetNet(net("+5V"))   # pin 4 is the same 5 V inside the Pi
for n, s in ((16, "IN1"), (18, "IN2"), (22, "IN3"), (32, "IN4")):
    J1.FindPadByNumber(str(n)).SetNet(net(f"/STEP_{s}"))

# ---- J2: RJ12 socket, opening at the right edge
# Ckmtw R-RJ11R06P-A801 (LCSC C189747, stocked by JLCPCB). Our own footprint: opening at local +y, front of the
# body 10.7 mm from pin 1, pins centred 2.55 mm to pin 1's -x side. Rotating 90 degrees points the opening at +x.
HERE = os.path.dirname(os.path.abspath(__file__))
J2 = pcbnew.FootprintLoad(os.path.join(HERE, "..", "footprints", "st4-board.pretty"), "RJ12_Ckmtw_R-RJ11R06P-A801_Horizontal")
J2.SetReference("J2"); J2.SetValue("ST-4 (RJ12 6P6C)")
board.Add(J2)
J2.SetOrientationDegrees(90)
J2.SetPosition(P(W + 0.5 - 10.7, 15.6 - 2.55))   # front of the jack 0.5 mm past the board edge, centred at y 15.6
p = pads(J2)
assert p["6"][0] > p["1"][0] and abs(p["1"][1] + 5.1 - p["6"][1]) < 0.01, p   # opening really points +x
for n, nm in ((1, None), (2, "/ST4_COMMON"), (3, "/ST4_RA+"), (4, "/ST4_DEC+"), (5, "/ST4_DEC-"), (6, "/ST4_RA-")):
    if nm:
        J2.FindPadByNumber(str(n)).SetNet(net(nm))

# ---- J3: DEC stepper header (IN1-IN4, 5V, GND) along the left edge
J3 = place("Connector_PinHeader_2.54mm", "PinHeader_1x06_P2.54mm_Vertical", "J3", "DEC stepper", 7.8, 9.0, 0)
for n, nm in ((1, "/STEP_IN1"), (2, "/STEP_IN2"), (3, "/STEP_IN3"), (4, "/STEP_IN4"), (5, "+5V"), (6, "GND")):
    J3.FindPadByNumber(str(n)).SetNet(net(nm))

# ---- mounting holes
for i, (x, y) in enumerate(HOLES):
    h = place("MountingHole", "MountingHole_2.7mm_M2.5", f"H{i + 1}", "M2.5", x, y)
    h.Reference().SetVisible(False)

pcbnew.SaveBoard(f"{OUT}/base.kicad_pcb", board)

# ---- pad geometry for the router
out = []
for m in board.GetFootprints():
    for p in m.Pads():
        bbx = p.GetBoundingBox()
        out.append({"ref": m.GetReference(), "num": p.GetNumber(), "net": p.GetNetname(),
                    "x": ToMM(p.GetPosition().x), "y": ToMM(p.GetPosition().y),
                    "x0": ToMM(bbx.GetLeft()), "y0": ToMM(bbx.GetTop()), "x1": ToMM(bbx.GetRight()), "y1": ToMM(bbx.GetBottom()),
                    "tht": p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH),
                    "layer": "B" if (p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and m.IsFlipped()) else "F"})
bodies = []
for m in board.GetFootprints():
    bb = m.GetBoundingBox(False)
    bodies.append({"ref": m.GetReference(), "x0": ToMM(bb.GetLeft()), "y0": ToMM(bb.GetTop()),
                   "x1": ToMM(bb.GetRight()), "y1": ToMM(bb.GetBottom())})
json.dump({"pads": out, "bodies": bodies, "holes": HOLES, "W": W, "H": H}, open(f"{OUT}/pads.json", "w"), indent=1)
print("pads", len(out))
for m in board.GetFootprints():
    bb = m.GetBoundingBox(False)
    print(m.GetReference(), round(ToMM(bb.GetLeft()), 2), round(ToMM(bb.GetTop()), 2), round(ToMM(bb.GetRight()), 2), round(ToMM(bb.GetBottom()), 2), "back" if m.IsFlipped() else "")
print("J2 pads", {k: v for k, v in pads(J2).items() if k})
print("U1 pads", pads(board.FindFootprintByReference("U1")))
