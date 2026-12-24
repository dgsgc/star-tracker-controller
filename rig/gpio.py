"""GPIO backends.

LgpioBackend drives the Pi's pins through lgpio. FakeBackend records every write with a timestamp
so tests can check the safety rules (nothing switched during an exposure, everything off at exit).
"""
from __future__ import annotations

import glob
import re
import threading
import time

# The names of the chip behind the 40-pin header: Zero to 3 (bcm28xx), 4 (bcm2711) and 5 (rp1).
HEADER_CHIP = re.compile(r"^pinctrl-(bcm28\d\d|bcm2711|rp1)$")


def chip_numbers() -> list[int]:
    """The GPIO chips this Pi has, lowest first."""
    return sorted(int(m.group(1)) for p in glob.glob("/dev/gpiochip*") if (m := re.search(r"gpiochip(\d+)$", p)))


def open_header_chip(lg, chips=None) -> int:
    """Open the chip behind the 40-pin header and return its handle.

    It's number 0 on most Pis, but number 4 on a Pi 5 with an older system, where 0 is a chip inside the board.
    So it's found by name, and nothing is switched on a chip that isn't the header's.
    """
    seen = []
    for n in chip_numbers() if chips is None else chips:
        try:
            h = lg.gpiochip_open(n)
        except Exception as e:  # noqa: BLE001  (lgpio.error; a chip this user can't open)
            seen.append(f"{n}: {e}")
            continue
        try:
            label = lg.gpio_get_chip_info(h)[3]
        except Exception as e:  # noqa: BLE001
            label = f"unreadable ({e})"
        if isinstance(label, bytes):
            label = label.decode(errors="replace")
        label = label.strip("\0 ")
        if HEADER_CHIP.match(label):
            return h
        lg.gpiochip_close(h)
        seen.append(f"{n}: {label}")
    raise RuntimeError("Can't find the Pi's 40-pin header. GPIO chips seen: " + ("; ".join(seen) or "none"))


class LgpioBackend:
    def __init__(self):
        import lgpio  # only on the Pi
        self._lg = lgpio
        self._h = open_header_chip(lgpio)
        self._claimed: set[int] = set()

    def claim_output(self, pin: int):
        # Claimed low. The Pi's own pull-down also holds the pin low whenever it isn't driven.
        self._lg.gpio_claim_output(self._h, pin, 0, self._lg.SET_PULL_DOWN)
        self._claimed.add(pin)

    def write(self, pin: int, level: int):
        self._lg.gpio_write(self._h, pin, 1 if level else 0)

    def close(self):
        for pin in self._claimed:
            try:
                self._lg.gpio_write(self._h, pin, 0)
            except Exception:
                pass
        self._lg.gpiochip_close(self._h)


class FakeBackend:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.levels: dict[int, int] = {}
        self.log: list[tuple[float, int, int]] = []  # (time, pin, level)
        self._lock = threading.Lock()

    def claim_output(self, pin: int):
        with self._lock:
            self.levels[pin] = 0
            self.log.append((self.clock(), pin, 0))

    def write(self, pin: int, level: int):
        with self._lock:
            if pin not in self.levels:
                raise RuntimeError(f"pin {pin} written before being claimed")
            self.levels[pin] = 1 if level else 0
            self.log.append((self.clock(), pin, self.levels[pin]))

    def close(self):
        with self._lock:
            for pin in self.levels:
                self.levels[pin] = 0
                self.log.append((self.clock(), pin, 0))

    def high_intervals(self, pin: int):
        """List of (start, end) times the pin was high; an open interval ends at None."""
        out, start = [], None
        for t, p, lvl in self.log:
            if p != pin:
                continue
            if lvl and start is None:
                start = t
            elif not lvl and start is not None:
                out.append((start, t))
                start = None
        if start is not None:
            out.append((start, None))
        return out
