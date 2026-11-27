#!/usr/bin/env python3
"""Daytime/indoor probe of driving the lens focus from the Pi (no stars needed).

Checks whether the camera moves an STM (focus-by-wire) lens with gphoto2's `manualfocusdrive`, how big
each step size is, and whether the steps repeat. It measures sharpness from live view frames (variance of
the Laplacian of a centre crop), so point the camera at a detailed scene with the lens switch on AF.

Stop the rig first (it owns the camera):  sudo systemctl stop rig
Usage:  python3 focus_probe.py info          -> config choices that matter for focusing
        python3 focus_probe.py sweep [N=8]   -> N big steps far, then N back near, sharpness after each
        python3 focus_probe.py step DIR SIZE [COUNT=1]   e.g. step Far 1 5
"""
import io
import sys
import time

import gphoto2 as gp
import numpy as np
from PIL import Image

CONFIGS = ("manualfocusdrive", "viewfinder", "eosviewfinder", "focusmode", "eosremoterelease",
           "autoexposuremode", "lensname", "afmethod", "continuousaf", "drivemode")


def find(cfg, name):
    try:
        return cfg.get_child_by_name(name)
    except gp.GPhoto2Error:
        return None


def choices(w):
    try:
        return [w.get_choice(i) for i in range(w.count_choices())]
    except gp.GPhoto2Error:
        return None


class Cam:
    def __init__(self):
        self.cam = gp.Camera()
        self.cam.init()

    def set(self, name, value):
        cfg = self.cam.get_config()
        w = find(cfg, name)
        if w is None:
            raise SystemExit(f"camera has no {name}")
        w.set_value(value)
        self.cam.set_config(cfg)

    def preview(self):
        f = self.cam.capture_preview()
        data = bytes(memoryview(f.get_data_and_size()))
        return Image.open(io.BytesIO(data)).convert("L")

    def sharpness(self, frames=2):
        vals = []
        for _ in range(frames):
            g = np.asarray(self.preview(), dtype=float)
            h, w = g.shape
            c = g[h // 4:3 * h // 4, w // 4:3 * w // 4]
            lap = c[1:-1, 1:-1] * 4 - c[:-2, 1:-1] - c[2:, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]
            vals.append(lap.var())
        return float(np.median(vals)), g.shape

    def drive(self, direction, size):
        self.set("manualfocusdrive", f"{direction} {size}")
        time.sleep(0.4)
        try:
            self.set("manualfocusdrive", "None")
        except Exception:
            pass
        time.sleep(0.4)

    def liveview(self, on):
        for name in ("viewfinder", "eosviewfinder"):
            cfg = self.cam.get_config()
            w = find(cfg, name)
            if w is not None:
                w.set_value(1 if on else 0)
                self.cam.set_config(cfg)
                return name
        return None

    def close(self):
        try:
            self.liveview(False)
        finally:
            self.cam.exit()


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "info"
    c = Cam()
    try:
        if what == "info":
            cfg = c.cam.get_config()
            for n in CONFIGS:
                w = find(cfg, n)
                if w is None:
                    print(f"{n}: (none)")
                    continue
                try:
                    v = w.get_value()
                except gp.GPhoto2Error:
                    v = "?"
                print(f"{n}: {v}   choices={choices(w)}")
            return
        print("live view via:", c.liveview(True))
        time.sleep(1.5)
        s0, shape = c.sharpness()
        print(f"preview {shape[1]}x{shape[0]}; start sharpness {s0:.1f}")
        if what == "sweep":
            n = int(sys.argv[2]) if len(sys.argv) > 2 else 8
            for direction in ("Far", "Near"):
                for i in range(n):
                    c.drive(direction, 3)
                    s, _ = c.sharpness()
                    print(f"{direction} 3 #{i + 1}: {s:.1f}", flush=True)
            s1, _ = c.sharpness()
            print(f"back at start: {s1:.1f} (was {s0:.1f})")
        elif what == "step":
            direction, size = sys.argv[2], sys.argv[3]
            count = int(sys.argv[4]) if len(sys.argv) > 4 else 1
            for i in range(count):
                c.drive(direction, size)
                s, _ = c.sharpness()
                print(f"{direction} {size} #{i + 1}: {s:.1f}", flush=True)
    finally:
        c.close()


if __name__ == "__main__":
    main()
