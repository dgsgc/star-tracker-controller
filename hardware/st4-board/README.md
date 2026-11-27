# ST-4 board (v0.1, untested)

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

**Status: designed, not yet built or tested.** KiCad's design-rule check passes (0 errors, 0 unconnected), and every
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
through-hole and can be fitted by the assembler or soldered at home (6 + 40 + 6 joints).

Check with the assembler that their optocoupler and RJ12 parts match the footprints (the PC817 pin order and the
Amphenol 54601 jack outline). Placement rotations sometimes need correcting in the assembler's preview.

## Fitting
- The 2×20 socket goes on the underside, so the board sits on the Pi like a HAT. Use M2.5 standoffs of about 11 mm
  between the boards (socket height plus the Pi's header).
- The RJ12 opening faces the board's right-hand edge (the Pi Zero's camera-connector end).

## Files
- `st4-board.kicad_pcb`: the KiCad 10 board.
- `scripts/`: how it was generated (place parts, route, finish and check). There's no KiCad schematic yet; the circuit
  is the one in the wiring diagram.
