"""Copy frames off the camera's card through the rig, while the rig keeps running. Run it on your computer
(Mac, Windows or Linux, Python 3.8+), on the same network as the rig.

    python3 tools/fetch_frames.py "M42 2026-11-29" --host tracker.local --from IMG_0800 --to IMG_0920
    python3 tools/fetch_frames.py DEST --host tracker.local --list      (just show what's on the card)

  --from / --to   first and last frame number to copy (IMG_0800 or 800); leave out to copy everything not yet in DEST
  --raw-only      skip the JPEGs
  --host          the rig's address: its hostname plus .local, or 10.42.0.1 on its own Wi-Fi

Files already in DEST are skipped, so it can be run again after a break. Nothing is ever deleted from the card.
During a run each file waits for the gap between frames and makes that gap a few seconds longer; it's quickest
after the run (a 60D RAW takes about 14 s). Canon numbers restart at IMG_0001 in a new folder after 9999: copy across that in two goes.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

TIMEOUT_S = 900        # a request can wait for a long sub to finish before the copy starts


def number(name: str) -> int | None:
    m = re.search(r"(\d+)", Path(name).stem)
    return int(m.group(1)) if m else None


def get(host: str, path: str) -> bytes:
    with urllib.request.urlopen(f"http://{host}{path}", timeout=TIMEOUT_S) as r:
        return r.read()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dest", type=Path)
    ap.add_argument("--host", required=True, help="e.g. tracker.local")
    ap.add_argument("--from", dest="first", help="first frame (IMG_0800 or 800)")
    ap.add_argument("--to", dest="last", help="last frame")
    ap.add_argument("--raw-only", action="store_true")
    ap.add_argument("--list", action="store_true", help="only list the card")
    a = ap.parse_args(argv)

    try:
        files = json.loads(get(a.host, "/files"))["files"]
    except Exception as e:
        sys.exit(f"Couldn't list the card through {a.host}: {e}")
    lo = number(a.first) if a.first else None
    hi = number(a.last) if a.last else None
    pick = []
    for f in files:
        n = number(f["name"])
        if lo is not None and (n is None or n < lo):
            continue
        if hi is not None and (n is None or n > hi):
            continue
        if a.raw_only and f["name"].lower().endswith((".jpg", ".jpeg")):
            continue
        pick.append(f)
    if a.list:
        for f in pick:
            print(f"{f['folder']}/{f['name']}")
        print(f"{len(pick)} files")
        return

    a.dest.mkdir(parents=True, exist_ok=True)
    todo = [f for f in pick if not ((a.dest / f["name"]).exists() and (a.dest / f["name"]).stat().st_size > 0)]
    print(f"{len(pick)} files picked, {len(pick) - len(todo)} already in {a.dest}, {len(todo)} to copy")
    total, t0 = 0, time.monotonic()
    for i, f in enumerate(todo, 1):
        q = urllib.parse.urlencode({"folder": f["folder"], "name": f["name"]})
        t = time.monotonic()
        try:
            data = get(a.host, f"/file?{q}")
        except Exception as e:
            sys.exit(f"Stopped at {f['name']}: {e}  (run again to carry on)")
        part = a.dest / (f["name"] + ".part")
        part.write_bytes(data)
        part.rename(a.dest / f["name"])
        total += len(data)
        dt = time.monotonic() - t
        print(f"[{i}/{len(todo)}] {f['name']}  {len(data) / 1e6:.1f} MB  {dt:.1f} s")
    if todo:
        dt = time.monotonic() - t0
        print(f"Done: {total / 1e6:.0f} MB in {dt / 60:.1f} min ({total / 1e6 / max(dt, 0.01):.1f} MB/s)")


if __name__ == "__main__":
    main()
