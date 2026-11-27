#!/usr/bin/env python3
"""Real-camera test for rig.camera (Canon EOS on the Pi's USB port, mode dial on B).

Usage:  python3 camera_test.py [SECONDS ...]     (default: 2 30)
For each length: one Bulb exposure (saved to the card), then the JPEG alone is downloaded and checked.
Never deletes anything.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rig.camera import Camera  # noqa: E402


def exif_exposure(jpeg: bytes):
    try:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(jpeg))
        exif = img.getexif()
        sub = exif.get_ifd(0x8769)  # Exif IFD
        return img.size, sub.get(0x829A)  # ExposureTime
    except Exception as e:
        return None, f"? ({e})"


def main():
    lengths = [float(a) for a in sys.argv[1:]] or [2.0, 30.0]
    cam = Camera()
    t = time.monotonic()
    cam.connect()
    print(f"connected in {time.monotonic() - t:.1f} s; press = {cam._press!r}, release = {cam._release}")
    print("status:", cam.status())
    for secs in lengths:
        exp = cam.expose(secs)
        held = exp.closed - exp.opened if exp.closed else 0
        print(f"\n{secs:g} s exposure: ok={exp.ok} held {held:.2f} s, files {exp.files} {exp.error}")
        if exp.ok:
            folder, name = exp.jpeg
            t = time.monotonic()
            data = cam.download(folder, name)
            dt = time.monotonic() - t
            size, exposure = exif_exposure(data)
            print(f"  JPEG {name}: {len(data) / 1024:.0f} KB in {dt:.2f} s, {size}, camera says exposure {exposure} s")
    cam.close()


if __name__ == "__main__":
    main()
