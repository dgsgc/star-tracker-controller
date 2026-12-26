"""Draws the diagrams in docs/ (setup, checklist, star-adventurer).  Run:  python3 tools/draw_diagrams.py docs"""
import sys
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(sys.argv[1])
BG, CARD, LINE, TEXT, MUT, BLUE = "#0f1216", "#171b21", "#2a3038", "#e6e9ee", "#a9b2bf", "#5b8ff0"
GOLD, WARN = "#d4a944", "#e0a050"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.parts = w, h, []
        self.title = title

    def add(self, s):
        self.parts.append(s)

    def rect(self, x, y, w, h, fill=CARD, stroke=LINE, rx=12, sw=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def line(self, pts, color=MUT, sw=2, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{sw}" '
                 f'stroke-linecap="round" stroke-linejoin="round"{d}/>')

    def circle(self, x, y, r, fill=MUT, stroke="none", sw=1.5):
        self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(self, x, y, s, size=14, color=TEXT, weight=400, anchor="start", italic=False):
        st = ' font-style="italic"' if italic else ""
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" '
                 f'text-anchor="{anchor}"{st}>{escape(s)}</text>')

    def save(self, name):
        body = "\n".join(self.parts)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
               f'height="{self.h}" font-family="{FONT}">\n<title>{escape(self.title)}</title>\n'
               f'<rect width="100%" height="100%" fill="{BG}"/>\n{body}\n</svg>\n')
        (OUT / name).write_text(svg)


# ---------------------------------------------------------------- setup
def setup():
    """Camera only, for any tracker: docs/hardware.md."""
    s = Svg(1120, 520, "Star Tracker Controller: camera only, with any star tracker")
    s.text(40, 46, "Camera only: any star tracker, one USB lead", 24, weight=700)
    s.text(40, 72, "The tracker follows the stars by itself, as usual. Nothing connects it to the Pi.", 14, MUT)

    def box(x, y, w, h, title, lines, accent=TEXT):
        s.rect(x, y, w, h)
        s.text(x + 16, y + 28, title, 16, accent, 700)
        for i, l in enumerate(lines):
            s.text(x + 16, y + 52 + i * 18, l, 12, MUT)

    box(60, 120, 300, 130, "Camera", ["on the tracker", "dial on B (or M), lens on MF", "USB port"])
    box(60, 340, 300, 120, "Your star tracker", ["tracking on, polar aligned", "you turn it by hand"])
    box(480, 120, 260, 130, "Raspberry Pi", ["Zero 2 W, 3, 4 or 5", "Star Tracker Controller",
                                              "page at http://<name>.local"], BLUE)
    box(480, 340, 260, 100, "Power", ["USB power bank, or", "12 V → 5 V converter (2.5 A)"])
    box(860, 120, 220, 130, "Phone", ["any browser", "home Wi-Fi, or the Pi's own", "network StarTracker-XXXX"])

    s.line([(360, 185), (480, 185)], BLUE, 3)
    s.text(420, 176, "USB lead", 12, BLUE, anchor="middle")
    s.text(420, 204, "(OTG on a Zero)", 11, MUT, anchor="middle")
    s.line([(210, 250), (210, 340)], MUT, 2.5, "3 5")
    s.text(222, 300, "carries the camera", 12, MUT)
    s.line([(610, 340), (610, 250)], WARN, 3)
    s.text(620, 300, "5 V", 12, WARN)
    s.line([(740, 185), (860, 185)], MUT, 2.5, "7 6")
    s.text(800, 176, "Wi-Fi", 12, MUT, anchor="middle")
    s.save("setup.svg")


# ---------------------------------------------------------------- checklist
def checklist():
    s = Svg(1120, 470, "Star Tracker Controller: camera and tracker checklist")
    s.text(40, 46, "Before each night", 24, weight=700)
    s.text(40, 72, "A minute of checks saves a night of trailed or missing frames.", 14, MUT)
    cards = [("Camera", ["Mode dial on B (or M if it has no B)", "Lens switch on MF", "Auto power-off: off",
                         "RAW + JPEG, drive mode Single", "Dummy battery or charged spares for long nights",
                         "USB lead in the Pi's data port"]),
             ("Tracker", ["Polar aligned first (on the home screen)", "Tracking on, at sidereal rate",
                          "Battery charged, or its supply plugged in",
                          "On USB? Settings → Tracker shows it as found",
                          "Balanced; cables free to turn in RA and DEC", "Site latitude and longitude set"])]
    for k, (title, items) in enumerate(cards):
        x = 40 + k * 540
        s.rect(x, 100, 500, 340)
        s.text(x + 20, 136, title, 18, BLUE if k == 0 else TEXT, 700)
        for i, it in enumerate(items):
            y = 178 + i * 44
            s.rect(x + 22, y - 17, 22, 22, fill=BG, stroke=MUT, rx=5, sw=2)
            s.line([(x + 27, y - 6), (x + 32, y), (x + 40, y - 12)], BLUE, 2.5)
            s.text(x + 58, y, it, 15, TEXT)
    s.save("checklist.svg")


def star_adventurer():
    """The original Star Adventurer over USB with the Dec stepper: docs/star-adventurer.md."""
    s = Svg(1120, 760, "Star Tracker Controller: the original Star Adventurer over USB with a Dec motor")
    s.text(40, 46, "Original Star Adventurer: RA over USB, Dec by motor", 24, weight=700)
    s.text(40, 72, "The build used under the stars. With a Pi Zero 2 WH, every lead pushes on.", 14, MUT)

    def box(x, y, w, h, title, lines, accent=TEXT):
        s.rect(x, y, w, h)
        s.text(x + 16, y + 28, title, 16, accent, 700)
        for i, l in enumerate(lines):
            s.text(x + 16, y + 52 + i * 18, l, 12, MUT)

    box(40, 110, 280, 150, "Star Adventurer (first model)", ["mini-USB port", "Advanced firmware 3.130", "dial on the star",
                                                             "switch in the middle (TIMELAPSE)"])
    box(40, 300, 280, 110, "Camera", ["Canon EOS, USB port", "dial on B, lens on MF"])
    box(420, 200, 190, 120, "USB hub", ["powered is safer"])
    box(720, 110, 360, 210, "Raspberry Pi Zero 2 WH", ["Star Tracker Controller", "page at http://<name>.local",
                                                       "hub on the data port (USB), not PWR IN"], BLUE)
    box(420, 110, 190, 66, "Phone", ["any browser, by Wi-Fi"])
    box(720, 360, 170, 88, "5 V supply", ["2.5 A or more"])

    # USB
    s.line([(320, 185), (370, 185), (370, 240), (420, 240)], BLUE, 3)
    s.text(330, 176, "data lead", 12, BLUE)
    s.line([(320, 355), (370, 355), (370, 290), (420, 290)], TEXT, 3)
    s.text(330, 374, "USB", 12)
    s.line([(610, 260), (720, 260)], BLUE, 3)
    s.text(634, 250, "USB (OTG)", 12, BLUE)
    s.line([(610, 143), (720, 143)], MUT, 2.5, "7 6")
    s.text(646, 134, "Wi-Fi", 12, MUT)
    s.line([(805, 360), (805, 320)], WARN, 3)
    s.text(814, 345, "5 V", 12, WARN)

    # driver board: one row per wire
    s.rect(720, 480, 360, 236)
    s.text(736, 508, "ULN2003 driver board", 16, TEXT, 700)
    rows = [("IN1", "pin 16", "GPIO23", BLUE), ("IN2", "pin 18", "GPIO24", BLUE), ("IN3", "pin 22", "GPIO25", BLUE),
            ("IN4", "pin 32", "GPIO12", BLUE), ("+ 5 V", "pin 2", "", WARN), ("− ground", "pin 25", "", MUT)]
    s.text(736, 534, "Board", 11, MUT)
    s.text(850, 534, "Pi header", 11, MUT)
    for i, (a, b, c, col) in enumerate(rows):
        y = 556 + i * 22
        s.text(736, y, a, 13, TEXT, 700)
        s.text(850, y, b, 13, col, 700)
        s.text(920, y, c, 12, MUT)
    s.text(736, 700, "Leave its jumper on; cover its four lights.", 12, MUT)
    s.line([(980, 320), (980, 480)], BLUE, 3)
    s.text(990, 405, "6 wires", 12, BLUE)

    # motor, belt and pulleys
    s.rect(40, 480, 570, 236)
    s.text(56, 508, "Dec drive", 16, TEXT, 700)
    my, mx, dx = 608, 470, 250
    s.line([(mx, my - 17), (dx, my - 50)], GOLD, 4)
    s.line([(mx, my + 17), (dx, my + 50)], GOLD, 4)
    s.circle(dx, my, 50, fill="#20252d", stroke=GOLD, sw=3)
    s.circle(mx, my, 17, fill="#20252d", stroke=GOLD, sw=3)
    s.circle(dx, my, 7, fill=MUT)
    s.circle(mx, my, 5, fill=MUT)
    s.line([(dx, my), (mx, my)], MUT, 1.5, "4 4")
    s.text((dx + mx) / 2 + 14, my - 8, "58.6 mm", 13, TEXT, 700, "middle")
    s.text(56, 580, "60 teeth, printed,", 12, MUT)
    s.text(56, 597, "on the 6 mm Dec", 12, MUT)
    s.text(56, 614, "slow-motion shaft", 12, MUT)
    s.text(mx, my + 46, "28BYJ-48 motor,", 12, MUT, anchor="middle")
    s.text(mx, my + 63, "20-tooth pulley", 12, MUT, anchor="middle")
    s.text(56, 698, "GT2 belt, closed, 200 mm long, 6 mm wide. 3 motor turns = 1 turn of the shaft.", 12, MUT)
    s.line([(720, 560), (660, 560), (660, my), (mx + 18, my)], TEXT, 3)
    s.text(622, 550, "motor plug", 12, TEXT)
    s.save("star-adventurer.svg")


setup()
checklist()
star_adventurer()
print("drawn")
