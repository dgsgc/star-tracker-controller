# ST-4 board (v0.1, not tested yet)

A small board that sits on the Raspberry Pi's 40-pin header and gives a ready-made ST-4 socket: plug a normal 6-wire
ST-4 lead from the tracker straight in. No soldering of wires, and no plug-orientation trap.

![The board from above](images/top.png)

- Pi Zero size (65 × 30 mm, same four M2.5 mounting holes), fits any Pi with a 40-pin header.
- Four optocoupler channels, the same circuit as [docs/wiring.svg](../../docs/wiring.svg): RA+ (Pi pin 11), RA−
  (13), DEC+ (15), DEC− (29), each through 330 Ω into a PC817-type optocoupler. The mount side is fully isolated from
  the Pi; all four emitters go to ST-4 common (pin 2).
- RJ12 socket wired to the standard ST-4 pins: RA+ 3, DEC+ 4, DEC− 5, RA− 6, common 2, pin 1 unused. Use a
  **straight-through** 6-wire ST-4 lead (the kind supplied with guide cameras).
- Optional 6-pin header for the DEC stepper's ULN2003 board: IN1–IN4 (Pi pins 16, 18, 22, 32), 5 V and ground.

**Not tested yet: designed, but never built.** KiCad's design-rule check passes (0 errors, 0 unconnected), and every
connection was checked against the wiring diagram by script. Order a few prototypes and test one with a meter
(Settings › Test ST-4 outputs) before ordering more.

## Ordering (PCBWay, JLCPCB or similar)
Files in [fab/](fab/):

| File | What it is |
|---|---|
| `st4-board-gerbers.zip` | Gerbers and drill files: 2 layers, 65 × 30 mm, 1.6 mm FR-4, any colour |
| `st4-board-bom.csv` | Parts list with example manufacturer part numbers |
| `st4-board-cpl.csv` | Placement file for assembly (the 2×20 socket J1 is on the **bottom**) |

Suggested options: 2 layers, 1.6 mm, HASL lead-free, 1 oz copper, minimum track/space 0.2 mm, minimum hole 0.3 mm.
For assembly, the four optocouplers and resistors are surface-mount on the top; the RJ12 socket and headers are
through-hole and can be fitted by the assembler or soldered at home (6 + 40 + 6 joints, plus the jack's 2 pegs).

Check with the assembler that their optocoupler matches the footprint (the PC817 pin order). Placement rotations
sometimes need correcting in the assembler's preview.

The RJ12 jack is the Ckmtw R-RJ11R06P-A801 (LCSC C189747), which JLCPCB stocks. Its footprint is in
[footprints/](footprints/st4-board.pretty/), taken from the LCSC footprint: pins 1.02 mm apart in two staggered rows
2.54 mm apart, and two 2.4 mm peg holes 12.0 mm apart. Many cheap 6P6C right-angle jacks use this layout; check the
drawing before buying a different one.

### JLCPCB assembly
[fab/jlcpcb/](fab/jlcpcb/) has two sets of BOM and placement files in JLCPCB's format:

| Files | What JLCPCB fits | Assembly option |
|---|---|---|
| `st4-board-bom-jlcpcb-full.csv`, `st4-board-cpl-jlcpcb-full.csv` | Everything: no soldering at home | **Standard** |
| `st4-board-bom-jlcpcb.csv`, `st4-board-cpl-jlcpcb.csv` | Only the surface-mount parts; you solder J1, J2, J3 | Economic (cheaper) |

| Part | LCSC | JLCPCB class |
|---|---|---|
| U1–U4 LTV-817S-TA1-C (Lite-On) | C109227 | Basic |
| R1–R4 330 Ω 1% 0805 (UNI-ROYAL 0805W8F3300T5E) | C17630 | Basic |
| J1 2×20 female socket, 8.5 mm (fitted on the bottom) | C2977589 | Extended |
| J2 RJ12 6P6C jack (Ckmtw R-RJ11R06P-A801) | C189747 | Extended |
| J3 1×6 pin header | C37208 | Extended |

1. On jlcpcb.com upload `st4-board-gerbers.zip`, then turn on **PCB Assembly** and pick the option from the table.
2. Upload the matching BOM and placement files.
3. **Check every part in the placement preview.** The positions and rotations were worked out from JLCPCB's own
   footprints for these parts, but check them before paying:
   - each optocoupler's pin-1 dot at its top-right corner, on the pad wired straight to the resistor above it;
   - the RJ12 opening facing the right-hand board edge (JLCPCB's 3D model shows the front about 4 mm past the edge);
   - the 2×20 socket on the **underside**, over the double row of holes along the top edge.
   The resistors have no polarity.
4. Check the parts are in stock. Stock and prices change daily.

Things that tripped up the first quote:
- **Economic** needs **Assembly Side: Top Side** and a surface finish of HASL, lead-free HASL or ENIG (not OSP).
- **Standard** with everything fitted needs **Assembly Side: Both Sides**, because the Pi socket is on the underside.

Prices seen on 27 Nov 2026, before shipping and VAT:

| Order | Price |
|---|---|
| 5 boards, Economic (optocouplers and resistors fitted; you solder the connectors) | £12.57 |
| 5 boards, Standard, everything fitted | £73.85 (about £58 of it is one-off setup, jig and stencil fees) |
| 50 boards, Standard, everything fitted | £154 |

For an Economic order, buy the three connectors from LCSC (C2977589, C189747, C37208) and solder them at home: all
large through-hole joints.

## Fitting
- The 2×20 socket goes on the underside, so the board sits on the Pi like a HAT. Use M2.5 standoffs of about 11 mm
  between the boards (socket height plus the Pi's header).
- The RJ12 opening faces the board's right-hand edge (the Pi Zero's camera-connector end).

## Files
- `st4-board.kicad_pcb`: the KiCad 10 board.
- `footprints/`: the RJ12 jack's footprint (not in KiCad's library). The pictures show the jack as pads only.
- `scripts/`: how it was generated (`build.py` places parts, `route.py` routes, `finish.py` adds fills and text,
  `check.py` checks every connection and writes the JLCPCB placement file from JLCPCB's own part origins). There's no KiCad schematic yet; the circuit
  is the one in the wiring diagram.
