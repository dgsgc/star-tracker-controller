"""Draws the diagrams in docs/ (wiring, setup, checklist, nosolder, star-adventurer).  Run:  python3 tools/draw_diagrams.py docs"""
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


# ---------------------------------------------------------------- wiring
def wiring():
    s = Svg(1120, 940, "Star Tracker Controller wiring: Pi to ST-4 through optocouplers")
    s.text(40, 46, "Wiring: Raspberry Pi to the mount's ST-4 port", 24, weight=700)
    s.text(40, 72, "Pin numbers are the Pi's physical header pins; GPIO numbers (BCM) in brackets. "
                   "Build one opto channel per guide line.", 14, MUT)

    # Pi header, pin 1 top left (the corner with the square pad / near the SD card on most Pis)
    hx, hy, step = 40, 100, 25
    s.rect(hx, hy, 300, 20 * step + 56)
    s.text(hx + 16, hy + 26, "Pi 40-pin header", 15, weight=700)
    labels = {2: ("5 V → stepper +", MUT), 9: ("GND (RA+)", MUT), 11: ("RA+  GPIO17", BLUE), 13: ("RA−  GPIO27", BLUE),
              14: ("GND (RA−)", MUT), 15: ("DEC+  GPIO22", TEXT), 16: ("IN1  GPIO23", MUT), 18: ("IN2  GPIO24", MUT),
              20: ("GND (DEC+)", MUT), 22: ("IN3  GPIO25", MUT), 25: ("GND → stepper −", MUT),
              29: ("DEC−  GPIO5", TEXT), 30: ("GND (DEC−)", MUT), 32: ("IN4  GPIO12", MUT)}
    cx1, cx2 = hx + 140, hx + 162
    s.rect(cx1 - 11, hy + 40, 44, 20 * step + 4, fill="#0b0e12", rx=4)
    for i in range(20):
        y = hy + 52 + i * step
        for pin, cx in ((2 * i + 1, cx1), (2 * i + 2, cx2)):
            used = pin in labels
            col = labels[pin][1] if used else "#3a414b"
            if pin == 1:
                s.add(f'<rect x="{cx - 6}" y="{y - 6}" width="12" height="12" fill="none" stroke="{MUT}" stroke-width="1.5"/>')
            s.circle(cx, y, 5, fill=col if used else "#3a414b")
            if used:
                lab = f"{pin}  {labels[pin][0]}" if pin % 2 else f"{labels[pin][0]}  {pin}"
                if pin % 2:
                    s.text(cx - 14, y + 4, f"{labels[pin][0]}  ·  {pin}", 11, col, anchor="end")
                else:
                    s.text(cx + 14, y + 4, f"{pin}  ·  {labels[pin][0]}", 11, col)
    s.text(cx1 - 14, hy + 52 + 4, "pin 1 (square pad)", 11, MUT, anchor="end")
    s.text(hx + 16, hy + 20 * step + 46, "Odd pins on the left, even on the right.", 11, MUT)

    # Opto channels
    chans = [("RA+", 11, 17, 9, 3, 4, BLUE, False), ("RA−", 13, 27, 14, 6, 1, BLUE, False),
             ("DEC+", 15, 22, 20, 4, 3, TEXT, True), ("DEC−", 29, 5, 30, 5, 2, TEXT, True)]
    ox, cw, ch = 370, 440, 116
    bus_x = ox + cw - 24
    for k, (name, pin, gpio, gnd, std, contact, col, optional) in enumerate(chans):
        y = 100 + k * (ch + 14)
        s.rect(ox, y, cw, ch, dash="6 5" if optional else None)
        s.text(ox + 16, y + 24, name, 16, col, weight=700)
        if optional:
            s.text(ox + 16 + 52, y + 24, "optional: DEC drive “ST-4 port”", 12, MUT)
        # input: pin -> resistor -> opto pin 1
        s.text(ox + 16, y + 52, f"Pi pin {pin}", 12, col)
        s.text(ox + 16, y + 66, f"(GPIO{gpio})", 11, MUT)
        s.line([(ox + 82, y + 56), (ox + 104, y + 56)], col)
        s.rect(ox + 104, y + 47, 50, 18, fill=BG, stroke=MUT, rx=3)
        s.text(ox + 129, y + 60, "330 Ω", 10, TEXT, anchor="middle")
        px, py = ox + 196, y + 40
        s.line([(ox + 154, y + 56), (px, y + 56)], col)
        # PC817 body: pins 1 (anode) top left, 2 (cathode) bottom left, 3 (emitter) bottom right, 4 (collector) top right
        s.rect(px, py, 74, 58, fill="#20252d", stroke=MUT, rx=4)
        s.circle(px + 20, py + 12, 3.5, fill=TEXT)
        s.text(px + 37, py + 33, "PC817", 12, TEXT, 700, "middle")
        for lbl, xx, yy, anc in (("1", px + 5, py + 16, "start"), ("2", px + 4, py + 52, "start"),
                                 ("4", px + 70, py + 16, "end"), ("3", px + 70, py + 52, "end")):
            s.text(xx, yy, lbl, 10, MUT, anchor=anc)
        # pin 2 -> Pi ground
        s.line([(px, y + 88), (ox + 154, y + 88)], MUT)
        s.text(ox + 16, y + 92, f"Pi GND pin {gnd}", 12, MUT)
        s.line([(ox + 110, y + 88), (ox + 154, y + 88)], MUT)
        # pin 4 -> ST-4 line
        s.line([(px + 74, y + 56), (bus_x - 40, y + 56)], col)
        s.text(px + 84, y + 50, f"→ ST-4 pin {std}", 12, col)
        s.text(px + 84, y + 72, f"(plug contact {contact})", 10, MUT)
        # pin 3 -> common bus
        s.line([(px + 74, y + 88), (bus_x, y + 88)], MUT)
        s.circle(bus_x, y + 88, 3.5, fill=MUT)
    s.line([(bus_x, 100 + 88), (bus_x, 100 + 3 * (ch + 14) + 88)], MUT, 2.5)
    s.line([(bus_x, 100 + 3 * (ch + 14) + 88), (bus_x, 100 + 4 * (ch + 14) + 6)], MUT, 2.5)
    s.text(bus_x, 100 + 4 * (ch + 14) + 24, "common: all opto pin 3s → ST-4 pin 2 (contact 5)", 12, TEXT,
           anchor="end")

    # ST-4 plug face
    jx, jy = 840, 100
    s.rect(jx, jy, 250, 540)
    s.text(jx + 16, jy + 26, "ST-4 plug (RJ12, 6 wires)", 15, weight=700)
    s.text(jx + 16, jy + 46, "Gold contacts facing you, clip at", 12, MUT)
    s.text(jx + 16, jy + 61, "the back, tip up, cable down.", 12, MUT)
    bx, by, bw, bh = jx + 30, jy + 82, 190, 110
    s.rect(bx, by, bw, bh, fill="#d9dde3", stroke=MUT, rx=6)
    s.rect(bx + 70, by + bh - 4, 50, 22, fill="#c9ced6", stroke=MUT, rx=3)       # cable entry
    s.text(bx + bw / 2, by + bh + 32, "cable", 11, MUT, anchor="middle")
    pins = [(1, 6, "RA−", BLUE), (2, 5, "DEC−", TEXT), (3, 4, "DEC+", TEXT), (4, 3, "RA+", BLUE),
            (5, 2, "common", TEXT), (6, 1, "—", MUT)]
    for i, (contact, std, sig, col) in enumerate(pins):
        x = bx + 22 + i * 29
        s.rect(x - 6, by + 8, 12, 34, fill=GOLD, stroke="#9c7a22", rx=1.5, sw=1)
        s.text(x, by + 60, str(contact), 13, "#1a1d22", 700, "middle")
    ty = by + bh + 60
    s.text(jx + 16, ty, "Contact", 11, MUT, 700)
    s.text(jx + 82, ty, "ST-4 pin", 11, MUT, 700)
    s.text(jx + 150, ty, "Line", 11, MUT, 700)
    for i, (contact, std, sig, col) in enumerate(pins):
        yy = ty + 20 + i * 19
        s.text(jx + 30, yy, str(contact), 13, col, anchor="middle")
        s.text(jx + 104, yy, str(std), 13, col, anchor="middle")
        s.text(jx + 150, yy, sig + (" (unused)" if std == 1 else ""), 13, col)
    s.text(bx + bw / 2, by + 78, "contacts 1–6, left to right", 10, "#3a414b", anchor="middle")
    wy = ty + 145
    for i, l in enumerate(["Any way you hold it:", "the unused pin 1 and common (pin 2)",
                           "sit together at one end; RA− (pin 6)", "is at the other end.",
                           "Seen from the other side, or tip down,", "left and right swap. Don't go by wire",
                           "colours: flat leads reverse them."]):
        s.text(jx + 16, wy + i * 17, l, 12, WARN, 700 if i == 0 else 400)

    # Stepper panel
    sy = 670
    s.rect(40, sy, 520, 240, dash="6 5")
    s.text(56, sy + 28, "Optional DEC stepper (DEC drive “Stepper motor”)", 15, weight=700)
    s.text(56, sy + 48, "For trackers with a manual DEC axis: 28BYJ-48 motor on a ULN2003 board.", 12, MUT)
    ux, uy = 300, sy + 66
    s.rect(ux, uy, 140, 150, fill="#1d3b2a", stroke="#3f6b52", rx=6)
    s.text(ux + 70, uy + 22, "ULN2003", 13, TEXT, 700, "middle")
    rows = [("IN1", "Pi pin 16 (GPIO23)"), ("IN2", "Pi pin 18 (GPIO24)"), ("IN3", "Pi pin 22 (GPIO25)"),
            ("IN4", "Pi pin 32 (GPIO12)"), ("+", "Pi pin 2 (5 V)"), ("−", "Pi pin 25 (GND)")]
    for i, (pin, src) in enumerate(rows):
        y = uy + 44 + i * 18
        s.circle(ux + 8, y - 4, 3, fill=GOLD)
        s.text(ux + 18, y, pin, 11, TEXT)
        s.line([(ux - 10, y - 4), (ux + 8, y - 4)], MUT, 1.5)
        s.text(ux - 16, y, src, 11, MUT, anchor="end")
    s.rect(ux + 150, uy + 40, 88, 70, fill="#20252d", stroke=MUT, rx=35)
    s.text(ux + 194, uy + 72, "28BYJ-48", 11, TEXT, anchor="middle")
    s.text(ux + 194, uy + 87, "5 V", 10, MUT, anchor="middle")
    s.line([(ux + 140, uy + 75), (ux + 150, uy + 75)], MUT, 3)
    s.text(ux + 194, uy + 130, "keyed 5-pin plug", 10, MUT, anchor="middle")

    # Checks
    s.rect(580, sy, 510, 240)
    s.text(596, sy + 28, "Before you plug in", 15, weight=700)
    checks = ["Each PC817 the right way round: the dot marks pin 1.",
              "Every leg insulated (heatshrink); nothing touching.",
              "Mount on, lead plugged in, Pi NOT connected: a meter",
              "   reads about 3–5 V between each guide line and common.",
              "Software keeps every output low at start and after pulses.",
              "At night, Settings → Check RA with the camera",
              "   finds a dead or swapped line and fixes the direction.",
              "Pinouts differ between drawings: trust your meter."]
    for i, c in enumerate(checks):
        y = sy + 56 + i * 22
        if not c.startswith("   "):
            s.circle(600, y - 4, 3, fill=BLUE)
        s.text(612, y, c.strip(), 13, TEXT)
    s.save("wiring.svg")


# ---------------------------------------------------------------- setup
def setup():
    s = Svg(1120, 640, "Star Tracker Controller: a complete rig")
    s.text(40, 46, "A complete rig", 24, weight=700)
    s.text(40, 72, "Everything at the mount runs from the Pi; you control it from your phone.", 14, MUT)

    def box(x, y, w, h, title, lines, accent=TEXT):
        s.rect(x, y, w, h)
        s.text(x + 16, y + 28, title, 16, accent, 700)
        for i, l in enumerate(lines):
            s.text(x + 16, y + 52 + i * 18, l, 12, MUT)

    box(60, 120, 300, 170, "Tracker", ["Star Adventurer 2i/GTi, SkyGuider Pro…", "ST-4 (guide) port", "tracking on, polar aligned",
                                        "guide rate = the app's setting"])
    box(60, 360, 300, 150, "Camera", ["Canon EOS, on the tracker", "dial on B (or M), lens on MF", "USB port"])
    box(520, 230, 260, 180, "Raspberry Pi", ["Zero 2 W, 3, 4 or 5", "relay board for ST-4", "Star Tracker Controller",
                                              "page at http://<name>.local"], BLUE)
    box(520, 500, 260, 100, "Power", ["USB power bank, or", "12 V → 5 V converter (2.5 A)"])
    box(860, 120, 220, 150, "Phone", ["any browser", "home Wi-Fi, or the Pi's own", "network StarTracker-XXXX",
                                       "(away from home)"])
    box(860, 360, 220, 130, "Optional", ["DEC stepper on the", "tracker's DEC axis", "(ULN2003 + 28BYJ-48)"])

    # connections
    s.line([(360, 200), (440, 200), (440, 290), (520, 290)], BLUE, 3)
    s.text(372, 190, "ST-4 lead (RJ12)", 12, BLUE)
    s.line([(360, 440), (440, 440), (440, 360), (520, 360)], TEXT, 3)
    s.text(372, 462, "USB to the Pi's data port", 12, TEXT)
    s.text(372, 478, "(OTG lead on a Zero)", 11, MUT)
    s.line([(650, 500), (650, 410)], WARN, 3)
    s.text(660, 462, "5 V", 12, WARN)
    s.line([(780, 290), (820, 290), (820, 195), (860, 195)], MUT, 2.5, "7 6")
    s.text(790, 280, "Wi-Fi", 12, MUT)
    s.line([(780, 370), (820, 370), (820, 425), (860, 425)], MUT, 2.5, "3 5")
    s.text(784, 362, "6 wires", 11, MUT)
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
                          "Its guide rate matches Settings → Tracker", "ST-4 lead plugged in",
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


def nosolder():
    s = Svg(1120, 860, "Star Tracker Controller: no-solder build with a relay board")
    s.text(40, 46, "No-solder build: Pi → relay board → RJ12 socket → ST-4 lead", 24, weight=700)
    s.text(40, 72, "Nothing to solder, no breadboard. Not tested yet: check it with a meter first.", 14, WARN)

    # Pi with the relay board on top
    px, py = 40, 110
    s.rect(px, py + 250, 360, 70, fill="#16301f", stroke="#2f6b45")
    s.text(px + 180, py + 292, "Raspberry Pi Zero 2 WH (with header)", 14, TEXT, 700, "middle")
    s.rect(px + 40, py + 214, 280, 36, fill="#20252d", stroke=MUT, rx=4)
    s.text(px + 180, py + 237, "40-pin socket pushes onto the Pi's header", 11, MUT, anchor="middle")
    s.rect(px, py, 360, 214, fill="#1b2a44", stroke="#3b5a8f")
    s.text(px + 16, py + 28, "Zero Relay board (SB Components)", 15, TEXT, 700)
    s.text(px + 16, py + 46, "stacking header: all 40 pins stand above the board", 11, MUT)
    for i, (name, gpio) in enumerate([("Relay 1", "GPIO22, pin 15"), ("Relay 2", "GPIO5, pin 29")]):
        y = py + 74 + i * 64
        s.rect(px + 16, y, 120, 48, fill="#20252d", stroke=MUT, rx=4)
        s.text(px + 76, y + 22, name, 13, TEXT, 700, "middle")
        s.text(px + 76, y + 38, gpio, 10, MUT, anchor="middle")
        for k, t in enumerate(["NO", "COM", "NC"]):
            ty = y + 8 + k * 16
            s.circle(px + 360, ty - 4, 5, fill=GOLD if t != "NC" else LINE)
            s.text(px + 346, ty, t, 11, TEXT if t != "NC" else MUT, anchor="end")
    s.text(px + 16, py + 202, "leave its small jumpers on", 11, MUT)

    # RJ12 socket breakout
    bx, by = 760, 110
    s.rect(bx, by, 320, 214)
    s.text(bx + 160, by + 28, "RJ12 6P6C socket breakout", 15, TEXT, 700, "middle")
    s.text(bx + 160, by + 46, "screw terminals; labels vary. Pins 1, 4, 5 unused", 11, MUT, anchor="middle")
    r1no, r1com = py + 78, py + 94          # relay terminal dots (NO, COM) for relay 1 and relay 2
    r2no, r2com = py + 142, py + 158
    term = [("RA+", "ST-4 pin 3", BLUE, r1no), ("RA−", "ST-4 pin 6", BLUE, r2no),
            ("common", "ST-4 pin 2", TEXT, r2com + 32)]
    ty = {}
    for sig, pin, col, y in term:
        ty[sig] = y
        s.circle(bx, y, 6, fill=GOLD)
        s.text(bx + 16, y + 4, sig, 14, col, 700)
        s.text(bx + 110, y + 4, pin, 13, MUT)

    # wires: relay 1 NO -> RA+, relay 2 NO -> RA-, both COMs -> common
    x0 = px + 366
    s.line([(x0, r1no), (bx - 6, r1no)], BLUE, 2.5)
    s.line([(x0, r2no), (bx - 6, r2no)], BLUE, 2.5)
    s.line([(x0, r1com), (600, r1com), (600, ty["common"]), (bx - 6, ty["common"])], TEXT, 2.5)
    s.line([(x0, r2com), (600, r2com)], TEXT, 2.5)
    s.circle(600, r2com, 4.5, fill=TEXT)
    s.text(600, py + 300, "3 short wires, screw terminals at both ends", 12, MUT, anchor="middle")

    # lead to the mount
    s.line([(bx + 160, by + 214), (bx + 160, by + 270)], GOLD, 4)
    s.rect(bx + 40, by + 270, 240, 50, fill="#2a2416", stroke=GOLD)
    s.text(bx + 160, by + 292, "any ST-4 lead to the mount", 13, TEXT, 700, "middle")
    s.text(bx + 160, by + 309, "6P6C, straight-through", 11, MUT, anchor="middle")

    s.text(40, 460, "DEC stepper (optional): its six jumper wires go on the pins on top of the relay board, "
                    "at the same pin numbers as on the Pi.", 13, MUT)

    # steps
    s.rect(40, 480, 1040, 350)
    s.text(60, 510, "Build and test (about 15 minutes)", 16, weight=700)
    steps = [
        ("1", "Push the relay board onto the Pi so it sits over the Pi. Its relays use GPIO22 and GPIO5."),
        ("2", "Wire relay 1 NO to RA+, relay 2 NO to RA−, and both COMs to common on the breakout. Leave NC empty."),
        ("3", "Settings → Tracker → ST-4 outputs: “Zero Relay board”."),
        ("4", "Plug an ST-4 lead from the breakout to the mount: 6P6C with all six wires, straight-through."),
        ("", "A 4-wire phone lead (6P4C) looks the same but has no RA− (pin 6)."),
        ("5", "Mount on: a meter reads about 3–5 V between RA+ and common, and RA− and common."),
        ("", "Settings → Test ST-4 outputs: the relay clicks and that line drops to near 0 V for 2 s."),
        ("6", "At night: Settings → Check RA with the camera. It sets RA direction itself if RA+ and RA− are swapped."),
    ]
    y = 514
    for n, t in steps:
        y += 38 if n else 22
        if n:
            s.circle(72, y - 5, 11, fill=BLUE)
            s.text(72, y, n, 12, "#0b0e12", 700, "middle")
        s.text(96, y, t, 14, TEXT if n else MUT)
    s.save("nosolder.svg")


def star_adventurer():
    """The original Star Adventurer over USB with the Dec stepper: docs/star-adventurer.md."""
    s = Svg(1120, 760, "Star Tracker Controller: the original Star Adventurer over USB with a Dec motor")
    s.text(40, 46, "Original Star Adventurer: RA over USB, Dec by motor", 24, weight=700)
    s.text(40, 72, "The build used under the stars. With a Pi Zero 2 WH, every lead pushes on. No ST-4 lead.", 14, MUT)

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


wiring()
setup()
checklist()
nosolder()
star_adventurer()
print("drawn")
