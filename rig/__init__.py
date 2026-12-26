"""Star Tracker Controller: a Raspberry Pi controller for a camera on a star tracker, and for the tracker itself if it
answers on USB.

Modules:
  dither     bounded random 2D dither planner (pure logic)
  gpio       GPIO backends: lgpio on the Pi, a recording fake for tests
  swmount    the tracker's USB: finds it, dithers RA, Go to and Park (Sky-Watcher's motor-controller commands)
  decdrive   the DEC drive choice: none (RA-only dithers) or the stepper
  decmotor   optional DEC stepper (28BYJ-48 on ULN2003) with backlash handling and coils-off
  camera     Canon EOS over USB (python-gphoto2): Bulb exposures, JPEG previews, never deletes
  sequencer  the imaging run: expose, close guard, dither, settle, gap
"""
