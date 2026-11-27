"""RA guide pulses on the ST-4 port, through the two PC817C optos.

Same rules as the ESP32 lib/st4 driver:
  - all outputs low when created and when closed
  - pulses are non-blocking and always end on their own (a timer switches them off)
  - a pulse longer than max_pulse_ms is refused, not shortened
  - a pulse on an axis that is already pulsing is refused, not queued
  - inhibit (set while the shutter is open) stops any pulse and refuses new ones
This driver is one axis (RA). DEC on the ST-4 port, for mounts that guide in DEC, uses a second one on other
pins (rig/decdrive.py).

Pins (BCM): RA+ GPIO17 (header 11), RA- GPIO27 (header 13).
"""
from __future__ import annotations

import enum
import threading
import time


class Result(enum.Enum):
    OK = "ok"
    ERR_ZERO = "zero length"
    ERR_TOO_LONG = "longer than the maximum"
    ERR_INHIBITED = "inhibited (shutter open)"
    ERR_BUSY = "already pulsing"
    ERR_CLOSED = "driver closed"


class St4:
    def __init__(self, backend, ra_plus: int = 17, ra_minus: int = 27, max_pulse_ms: int = 30000,
                 clock=time.monotonic):
        self._b = backend
        self.pins = {True: ra_plus, False: ra_minus}
        self.max_pulse_ms = max_pulse_ms
        self.clock = clock
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._active: bool | None = None   # True = RA+, False = RA-, None = idle
        self._ends_at = 0.0
        self._inhibit = False
        self._closed = False
        for pin in self.pins.values():
            backend.claim_output(pin)
            backend.write(pin, 0)

    # ---- state ----
    @property
    def pulsing(self) -> bool:
        return self._active is not None

    @property
    def inhibited(self) -> bool:
        return self._inhibit

    def remaining_ms(self) -> int:
        with self._lock:
            if self._active is None:
                return 0
            return max(0, int((self._ends_at - self.clock()) * 1000))

    # ---- control ----
    def pulse(self, ra_plus: bool, ms: int) -> Result:
        with self._lock:
            if self._closed:
                return Result.ERR_CLOSED
            if ms <= 0:
                return Result.ERR_ZERO
            if ms > self.max_pulse_ms:
                return Result.ERR_TOO_LONG
            if self._inhibit:
                return Result.ERR_INHIBITED
            if self._active is not None:
                return Result.ERR_BUSY
            self._active = ra_plus
            self._ends_at = self.clock() + ms / 1000.0
            self._b.write(self.pins[ra_plus], 1)
            self._timer = threading.Timer(ms / 1000.0, self._end)
            self._timer.daemon = True
            self._timer.start()
            return Result.OK

    def _end(self):
        with self._lock:
            self._all_off()

    def _all_off(self):
        # caller holds the lock
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for pin in self.pins.values():
            self._b.write(pin, 0)
        self._active = None

    def stop(self):
        with self._lock:
            self._all_off()

    def set_inhibit(self, on: bool):
        with self._lock:
            self._inhibit = on
            if on:
                self._all_off()

    def wait(self, timeout: float | None = None) -> bool:
        """Block until no pulse is running. Returns False on timeout."""
        end = None if timeout is None else self.clock() + timeout
        while self.pulsing:
            if end is not None and self.clock() > end:
                return False
            time.sleep(0.005)
        return True

    def close(self):
        with self._lock:
            self._all_off()
            self._closed = True
