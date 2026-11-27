"""Step 3 (KiCad python): tracks, vias, ground fill, silkscreen; saves the finished board."""
import json, sys
import pcbnew
from pcbnew import VECTOR2I, FromMM

D, OUTPCB = sys.argv[1], sys.argv[2]
board = pcbnew.LoadBoard(f"{D}/base.kicad_pcb")
routes = json.load(open(f"{D}/routes.json"))
ds = board.GetDesignSettings()
ds.m_TrackMinWidth = FromMM(0.2); ds.m_MinClearance = FromMM(0.2)
ds.m_ViasMinSize = FromMM(0.5); ds.m_MinThroughDrill = FromMM(0.3)

def P(x, y):
    return VECTOR2I(FromMM(x), FromMM(y))

LAY = {"F": pcbnew.F_Cu, "B": pcbnew.B_Cu}
for t in routes["tracks"]:
    net = board.FindNet(t["net"])
    for a, b in zip(t["pts"], t["pts"][1:]):
        tr = pcbnew.PCB_TRACK(board)
        tr.SetStart(P(*a)); tr.SetEnd(P(*b)); tr.SetWidth(FromMM(0.3))
        tr.SetLayer(LAY[t["layer"]]); tr.SetNet(net); board.Add(tr)
for v in routes["vias"]:
    via = pcbnew.PCB_VIA(board)
    via.SetPosition(P(v["x"], v["y"])); via.SetWidth(FromMM(0.6)); via.SetDrill(FromMM(0.3))
    via.SetNet(board.FindNet(v["net"])); board.Add(via)

# Ground fill on the bottom layer
W, H = 65.0, 30.0
for layer in (pcbnew.B_Cu, pcbnew.F_Cu):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer); z.SetNet(board.FindNet("GND"))
    z.SetLocalClearance(FromMM(0.3)); z.SetMinThickness(FromMM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    ol = z.Outline(); ol.NewOutline()
    for x, y in ((0.3, 0.3), (W - 0.3, 0.3), (W - 0.3, H - 0.3), (0.3, H - 0.3)):
        ol.Append(FromMM(x), FromMM(y))
    board.Add(z)
pcbnew.ZONE_FILLER(board).Fill(board.Zones())

# Stitching vias wherever both ground fills are solid, so the pieces join up
import math
zones = {zz.GetLayer(): zz for zz in board.Zones()}
pad_xy = [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)) for m in board.GetFootprints() for p in m.Pads()]
def solid(x, y, r=0.75):
    if any((x - px) ** 2 + (y - py) ** 2 < 2.2 ** 2 for px, py in pad_xy):
        return False
    for L, zz in zones.items():
        polys = zz.GetFilledPolysList(L)
        for a in range(0, 360, 45):
            px, py = x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))
            if not polys.Contains(P(px, py)):
                return False
        if not polys.Contains(P(x, y)):
            return False
    return True
n = 0
y = 1.5
while y < H - 1.0:
    x = 1.5
    while x < W - 1.0:
        if solid(x, y):
            via = pcbnew.PCB_VIA(board)
            via.SetPosition(P(x, y)); via.SetWidth(FromMM(0.6)); via.SetDrill(FromMM(0.3))
            via.SetNet(board.FindNet("GND")); board.Add(via); n += 1
        x += 5.0
    y += 5.0
print("stitching vias", n)
pcbnew.ZONE_FILLER(board).Fill(board.Zones())

def text(s, x, y, size=1.0, layer=pcbnew.F_SilkS, rot=0, bold=False, justify=0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s); t.SetPosition(P(x, y)); t.SetLayer(layer)
    t.SetTextSize(VECTOR2I(FromMM(size), FromMM(size))); t.SetTextThickness(FromMM(size * (0.2 if bold else 0.15)))
    if rot:
        t.SetTextAngleDegrees(rot)
    if justify:
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT if justify < 0 else pcbnew.GR_TEXT_H_ALIGN_RIGHT)
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)

# Front labels
text("Star Tracker Controller", 30.0, 25.2, 1.2, bold=True)
text("ST-4 board v0.1", 30.0, 27.3, 0.9)
for sig, x in (("RA+", 15.0), ("RA-", 24.0), ("DEC+", 33.0), ("DEC-", 42.0)):
    text(sig, x, 23.0, 0.8)
text("ST-4", 56.0, 24.4, 1.0, bold=True)
text("DEC", 10.4, 7.2, 0.8, justify=-1)
for i, s in enumerate(("IN1", "IN2", "IN3", "IN4", "5V", "GND")):
    text(s, 9.6, 9.0 + i * 2.54, 0.8, justify=-1)
# Back labels
text("Pi side: plug onto the Pi's 40-pin header", 32.5, 9.5, 0.8, pcbnew.B_SilkS)
text("github.com/dgsgc/star-tracker-controller", 32.5, 12.0, 0.8, pcbnew.B_SilkS)

pcbnew.SaveBoard(OUTPCB, board)
print("saved", OUTPCB)
