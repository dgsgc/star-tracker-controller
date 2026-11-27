"""Step 2: a small two-layer grid router (A*, 45-degree moves, vias). Reads pads.json, writes routes.json."""
import heapq, json, math, sys
import numpy as np
from scipy import ndimage

D = sys.argv[1]
G = 0.1                       # grid (mm)
TRACK, CLEAR, VIA_D = 0.3, 0.35, 0.6
data = json.load(open(f"{D}/pads.json"))
W, H = data["W"], data["H"]
NX, NY = int(W / G) + 1, int(H / G) + 1
ys, xs = np.mgrid[0:NY, 0:NX] * G

def disk(r):
    n = int(math.ceil(r / G))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * G
    return (xx ** 2 + yy ** 2) <= r * r + 1e-9

def rect_mask(x0, y0, x1, y1):
    return (xs >= x0) & (xs <= x1) & (ys >= y0) & (ys <= y1)

LAYERS = ("F", "B")
# copper[(layer)] -> int array of net ids (0 = empty), drawn at true size
net_ids = {"": 0}
def nid(n):
    if n not in net_ids:
        net_ids[n] = len(net_ids)
    return net_ids[n]

copper = {L: np.zeros((NY, NX), np.int16) for L in LAYERS}
hard = np.zeros((NY, NX), bool)          # blocked for everyone on both layers
pad_cells = {}                            # net -> list of (layer, mask)

for p in data["pads"]:
    m = rect_mask(p["x0"], p["y0"], p["x1"], p["y1"])
    layers = LAYERS if p["tht"] else (p["layer"],)
    if p["ref"].startswith("H") or (p["tht"] and not p["net"] and p["ref"] == "J2" and p["num"] == ""):
        # mounting holes (with room for screw heads) and the jack's plastic pegs
        r = 2.6 if p["ref"].startswith("H") else (p["x1"] - p["x0"]) / 2 + 0.3
        hard |= ((xs - p["x"]) ** 2 + (ys - p["y"]) ** 2) <= r * r
        continue
    k = nid(p["net"] or f"nc:{p['ref']}.{p['num']}")
    for L in layers:
        copper[L][m] = k
    if p["net"]:
        # connect at the pad centre (safe for round, oval and square pads alike)
        sm = ((xs - p["x"]) ** 2 + (ys - p["y"]) ** 2) <= 0.3 ** 2
        # The Pi joins its own ground pins; the ground fill reaches the others, so route to just one.
        if p["net"] == "GND" and p["ref"] == "J1" and p["num"] != "25":
            continue
        pad_cells.setdefault(p["net"], []).append((p["ref"] + "." + p["num"], layers, sm))

edge = 0.5 + TRACK / 2
hard |= (xs < edge) | (xs > W - edge) | (ys < edge) | (ys > H - edge)

routes = {"tracks": [], "vias": []}
K_TRACK = disk(TRACK / 2)

def draw_track(L, pts, k):
    m = np.zeros((NY, NX), bool)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(int(math.hypot(x1 - x0, y1 - y0) / (G / 2)), 1)
        for t in np.linspace(0, 1, n + 1):
            m[int(round((y0 + (y1 - y0) * t) / G)), int(round((x0 + (x1 - x0) * t) / G))] = True
    m = ndimage.binary_dilation(m, K_TRACK)
    copper[L][m & (copper[L] == 0)] = k

def blocked_for(k, r):
    out = {}
    for L in LAYERS:
        foreign = (copper[L] != 0) & (copper[L] != k)
        out[L] = ndimage.binary_dilation(foreign, disk(r)) | hard
    return out

def astar(k, sources, targets):
    """sources/targets: dict layer -> bool mask. Returns list of (layer, iy, ix)."""
    blk = blocked_for(k, TRACK / 2 + CLEAR)
    vblk = blocked_for(k, VIA_D / 2 + CLEAR)
    tgt_pts = [(L, *np.argwhere(targets[L]).mean(0)) for L in LAYERS if targets[L].any()]
    def h(iy, ix):
        return min(math.hypot(iy - ty, ix - tx) for _, ty, tx in tgt_pts)
    openh, came, cost = [], {}, {}
    for L in LAYERS:
        for iy, ix in np.argwhere(sources[L]):
            s = (L, int(iy), int(ix)); cost[s] = 0; came[s] = None
            heapq.heappush(openh, (h(iy, ix), 0, s))
    moves = [(0, 1, 1), (1, 0, 1), (0, -1, 1), (-1, 0, 1), (1, 1, 1.42), (1, -1, 1.42), (-1, 1, 1.42), (-1, -1, 1.42)]
    seen = 0
    while openh:
        f, g, s = heapq.heappop(openh)
        if g > cost.get(s, 1e18):
            continue
        L, iy, ix = s
        if targets[L][iy, ix]:
            path = []
            while s is not None:
                path.append(s); s = came[s]
            return path[::-1]
        seen += 1
        if seen > 400000:
            return None
        nb = []
        for dy, dx, c in moves:
            y2, x2 = iy + dy, ix + dx
            if 0 <= y2 < NY and 0 <= x2 < NX and (not blk[L][y2, x2] or targets[L][y2, x2] or sources[L][y2, x2]):
                # prefer straight runs: small penalty for turning is applied via direction-free cost (kept simple)
                nb.append(((L, y2, x2), c))
        L2 = "B" if L == "F" else "F"
        if not vblk["F"][iy, ix] and not vblk["B"][iy, ix]:
            nb.append(((L2, iy, ix), 25))
        for s2, c in nb:
            g2 = g + c
            if g2 < cost.get(s2, 1e18):
                cost[s2] = g2; came[s2] = s
                heapq.heappush(openh, (g2 + h(s2[1], s2[2]), g2, s2))
    return None

def simplify(path):
    """Split the path into per-layer polylines and via points, dropping collinear points."""
    segs, vias, cur = [], [], [path[0]]
    for a, b in zip(path, path[1:]):
        if a[0] != b[0]:
            segs.append(cur); vias.append((b[1], b[2])); cur = [b]
        else:
            cur.append(b)
    segs.append(cur)
    out = []
    for s in segs:
        L = s[0][0]
        pts = [(p[2] * G, p[1] * G) for p in s]
        keep = [pts[0]]
        for i in range(1, len(pts) - 1):
            (x0, y0), (x1, y1), (x2, y2) = keep[-1], pts[i], pts[i + 1]
            if abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)) > 1e-9:
                keep.append(pts[i])
        keep.append(pts[-1])
        if len(keep) >= 2 and keep[0] != keep[-1]:
            out.append((L, keep))
    return out, [(x * G, y * G) for y, x in vias]

ORDER = sys.argv[2].split(",") if len(sys.argv) > 2 else None
nets = [n for n in pad_cells if len(pad_cells[n]) > 1]
def span(n):
    pts = [np.argwhere(m).mean(0) for _, _, m in pad_cells[n]]
    return sum(math.hypot(*(a - pts[0])) for a in pts)
nets.sort(key=lambda n: (n == "GND", span(n)))
if ORDER:
    nets = [n for n in ORDER if n in nets] + [n for n in nets if n not in ORDER]
failed = []
for n in nets:
    k = net_ids[n]
    pads = pad_cells[n]
    tree = {L: np.zeros((NY, NX), bool) for L in LAYERS}
    _, layers, m = pads[0]
    for L in layers:
        tree[L] |= m
    for name, layers, m in pads[1:]:
        tgt = {L: (m if L in layers else np.zeros_like(m)) for L in LAYERS}
        if any((tree[L] & tgt[L]).any() for L in LAYERS):
            continue
        path = astar(k, tree, tgt)
        if path is None:
            failed.append(f"{n} -> {name}"); continue
        segs, vias = simplify(path)
        for L, pts in segs:
            draw_track(L, pts, k)
            routes["tracks"].append({"net": n, "layer": L, "pts": pts})
            # the new track joins the tree
            tm = np.zeros((NY, NX), bool)
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                nn = max(int(math.hypot(x1 - x0, y1 - y0) / (G / 2)), 1)
                for t in np.linspace(0, 1, nn + 1):
                    tm[int(round((y0 + (y1 - y0) * t) / G)), int(round((x0 + (x1 - x0) * t) / G))] = True
            tree[L] |= tm
        for (x, y) in vias:
            vm = ndimage.binary_dilation(np.pad(np.zeros((1, 1), bool), 0), disk(0))  # placeholder
            d = ((xs - x) ** 2 + (ys - y) ** 2) <= (VIA_D / 2) ** 2
            for L in LAYERS:
                copper[L][d & (copper[L] == 0)] = k
                tree[L] |= d
            routes["vias"].append({"net": n, "x": x, "y": y})
        for L in layers:
            tree[L] |= m
json.dump(routes, open(f"{D}/routes.json", "w"), indent=1)
print("routed", len(nets) - len({f.split(' ->')[0] for f in failed}), "of", len(nets), "nets;",
      len(routes["tracks"]), "tracks,", len(routes["vias"]), "vias")
print("FAILED:", failed if failed else "none")
