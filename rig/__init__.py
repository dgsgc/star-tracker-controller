"""Star Tracker Controller: a Raspberry Pi controller for star trackers with an ST-4 port.

Modules:
  dither     bounded random 2D dither planner (pure logic)
  gpio       GPIO backends: lgpio on the Pi, a recording fake for tests
  st4        RA guide pulses through the optos, with its safety rules
  decdrive   the DEC drive choice: none (RA-only dithers), ST-4 DEC pulses, or the stepper
  decmotor   optional DEC stepper (28BYJ-48 on ULN2003) with backlash handling and coils-off
  camera     Canon EOS over USB (python-gphoto2): Bulb exposures, JPEG previews, never deletes
  sequencer  the imaging run: expose, close guard, dither, settle, gap
"""
