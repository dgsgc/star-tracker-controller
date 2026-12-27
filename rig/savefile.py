"""Save a small file so a power cut leaves either the old one or the new one, never half of one.

The new copy is written beside the old one, forced onto the SD card, then swapped in. Without the fsync the Pi can
hold it in memory for a few seconds, and pulling the plug in that time loses the change.
"""
from __future__ import annotations

import os
from pathlib import Path


def save_text(path: Path, text: str):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY)      # the swap itself lives in the folder, so that goes to the card too
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
