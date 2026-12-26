"""Star Adventurer RA over its mini-USB serial port, in Sky-Watcher's motor-controller protocol.

For a Sky-Watcher Star Adventurer on the rig's USB, found by itself (MountLink.look); without one the rig runs the
camera only. Used on one mount for one night on the sky (Dec 2026).
What it needs (docs/star-adventurer-usb.md):
  - Stopping and starting tracking and RA dithers work on the Standard firmware with the switch on N.
  - Moves both ways (Go to, the polar-alignment turn, Park) need Sky-Watcher's Advanced firmware (3.130, flashed
    with their MCFirmwareLoader) and the N/TIMELAPSE/S switch in the middle, where the mount's own tracking is off.
    Range of Rotation must stay at 360. The rig tells the firmware apart by its timer (Advanced: about 62,000 Hz,
    Standard: 3,480 Hz) and refuses moves on the Standard one.

Protocol (from INDI's indi-eqmod skywatcher.cpp/.h, read 15 Dec 2026):
  - command ':' + letter + axis ('1' = RA) + data + CR; reply '=' + uppercase hex + CR, or '!' + error code + CR
  - 24-bit values are 6 hex characters, low byte first ("563412" = 0x123456); g (high-speed ratio) is 2 characters
  - e  version: 3 bytes; motor board version = bytes 0-1 (e.g. 03 0B = 3.11), mount code = byte 2 (0x0A = Star Adventurer)
  - a  counts per 360°, b timer frequency, g high-speed ratio, j position (0x800000 at power-up), f status
  - G  motion mode, 2 digits: mode ('1' slew low speed, '3' slew high speed, '2' goto low, '0' goto high),
       direction ('0' forward, '1' backward). Which way "forward" turns the RA axis is found on the bench.
  - I  step period (timer ticks per count), J start, K stop (decelerates), L instant stop
  - status f: digit 1 bit 0 = slew (else goto), bit 1 = backward, bit 2 = high speed; digit 2 bit 0 = running;
    digit 3 bit 0 = initialised. Decoded here as hex digits (INDI tests the ASCII character, wrong for A-F).
Step period for a rate of r × sidereal: period = timer_freq × sidereal day (s) / counts per rev / r.

Safety: anything that moves the mount needs allow_moves=True. Every move is read back (status and position) and
raises MountError if the mount didn't do what was asked.
"""
from __future__ import annotations

import os
import select
import time
from dataclasses import dataclass

SIDEREAL_DAY_S = 86164.098903691
SIDEREAL_ARCSEC_S = 15.041067179
HOME_COUNTS = 0x800000
MIN_PERIOD = 6                  # INDI's minimum step period in high-speed mode
MIN_LOW_PERIOD = 2              # shortest period used in normal mode (12× on the Star Adventurer)
HIGH_SPEED_ABOVE = 128.0        # INDI switches to high-speed mode above 128× sidereal
ADVANCED_TIMER_ABOVE = 10000    # timer frequency: Advanced firmware 62,338 Hz, Standard 3,480 Hz (bench, 16 Dec 2026)


class MountError(Exception):
    pass


class MovesNotAllowed(MountError):
    pass


# ---------------------------------------------------------------- encoding

def enc24(n: int) -> str:
    n &= 0xFFFFFF
    return f"{n & 0xFF:02X}{(n >> 8) & 0xFF:02X}{(n >> 16) & 0xFF:02X}"


def dec24(s: str) -> int:
    if len(s) != 6:
        raise MountError(f"expected 6 hex characters, got {s!r}")
    return int(s[0:2], 16) | (int(s[2:4], 16) << 8) | (int(s[4:6], 16) << 16)


@dataclass
class Status:
    slew: bool          # True: slew/tracking mode; False: goto mode
    backward: bool
    high_speed: bool
    running: bool
    initialised: bool

    @classmethod
    def parse(cls, s: str) -> "Status":
        if len(s) < 3:
            raise MountError(f"short status reply {s!r}")
        d1, d2, d3 = (int(c, 16) for c in s[:3])
        return cls(bool(d1 & 1), bool(d1 & 2), bool(d1 & 4), bool(d2 & 1), bool(d3 & 1))


@dataclass
class Info:
    version: str        # e.g. "3.11"
    mount_code: int     # 0x0A = Star Adventurer
    counts_per_rev: int
    timer_freq: int
    high_speed_ratio: int

    @property
    def arcsec_per_count(self) -> float:
        return 1296000.0 / self.counts_per_rev


# ---------------------------------------------------------------- transport

class SerialPort:
    """Raw serial port with the standard library only (Linux and macOS)."""

    def __init__(self, path: str, baud: int = 115200, timeout: float = 0.5):
        import termios
        speeds = {9600: termios.B9600, 19200: termios.B19200, 38400: termios.B38400,
                  115200: getattr(termios, "B115200", 115200)}
        self.timeout = timeout
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = attrs[1] = attrs[3] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[4] = attrs[5] = speeds[baud]
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        self._termios = termios

    def exchange(self, line: str) -> str:
        self._termios.tcflush(self.fd, self._termios.TCIOFLUSH)
        os.write(self.fd, line.encode("ascii"))
        buf = b""
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            r, _, _ = select.select([self.fd], [], [], 0.02)
            if r:
                buf += os.read(self.fd, 64)
                if buf.endswith(b"\r"):
                    return buf.decode("ascii", "replace")
        raise TimeoutError(f"no reply to {line.strip()!r}" + (f" (got {buf!r})" if buf else ""))

    def close(self):
        os.close(self.fd)


# ---------------------------------------------------------------- the mount

class StarAdventurer:
    """RA axis of a Sky-Watcher Star Adventurer (axis 1)."""

    def __init__(self, port, allow_moves: bool = False, axis: str = "1", retries: int = 3,
                 clock=time.monotonic, sleep=time.sleep):
        self.port = port
        self.lost = False             # the last command got no answer at all
        self.allow_moves = allow_moves
        self.axis = axis
        self.retries = retries
        self.clock = clock
        self.sleep = sleep
        self.info: Info | None = None
        self.count_shift = 0       # counts added to the mount's own count by keep_count_high(); position() hides it

    # -- low level
    def ask(self, letter: str, data: str = "") -> str:
        line = f":{letter}{self.axis}{data}\r"
        last = None
        for _ in range(self.retries):
            try:
                reply = self.port.exchange(line).strip()
            except TimeoutError as e:
                last = e
                continue
            if reply.startswith("="):
                payload = reply[1:]
                if payload and not all(c in "0123456789ABCDEF" for c in payload):
                    raise MountError(f"{line.strip()}: bad reply {reply!r}")
                return payload
            if reply.startswith("!"):
                raise MountError(f"{line.strip()}: mount refused (error {reply[1:] or '?'})")
            last = MountError(f"{line.strip()}: unexpected reply {reply!r}")
        self.lost = isinstance(last, TimeoutError)     # silent, not just refusing: look() asks again
        raise MountError(str(last))

    # -- read-only
    def read_info(self) -> Info:
        e = self.ask("e")
        if len(e) != 6:
            raise MountError(f"version reply {e!r} isn't 6 hex characters")
        b0, b1, b2 = int(e[0:2], 16), int(e[2:4], 16), int(e[4:6], 16)
        g = self.ask("g")
        self.info = Info(version=f"{b0}.{b1:02d}", mount_code=b2,
                         counts_per_rev=dec24(self.ask("a")), timer_freq=dec24(self.ask("b")),
                         high_speed_ratio=int(g[:2], 16) if g else 1)
        if self.info.counts_per_rev <= 0 or self.info.timer_freq <= 0:
            raise MountError(f"nonsense mount figures {self.info}")
        return self.info

    def status(self) -> Status:
        return Status.parse(self.ask("f"))

    def position(self) -> int:
        """Counts from the power-up position (positive = forward), unchanged by keep_count_high()."""
        return self.raw_position() - self.count_shift

    def raw_position(self) -> int:
        """The mount's own count, from its zero (power-up, or the last switch or button change on the mount)."""
        return dec24(self.ask("j")) - HOME_COUNTS

    count_floor_deg = 10.0         # keep the mount's own count at least this far above its zero before reversing
    count_lift_deg = 90.0          # ... by setting it to this
    count_ceiling_deg = 230.0      # the count is 24-bit from HOME_COUNTS: about ±241° at 34,700 counts a degree
    max_single_move_deg = 200.0    # longer moves are split (MountLink.move_ra)

    def keep_count_high(self) -> bool:
        """The Star Adventurer won't run backward below its own count zero (bench, 16 Dec 2026: every reverse
        turned or stopped just under zero, wherever it started; zero is wherever it was switched on or the switch
        or buttons were last used). So before a backward move, if the count is low, stop and set it to
        count_lift_deg with E. position() stays continuous (the shift is remembered). Returns True if it set it."""
        self._check_moves()
        per_deg = self._info().counts_per_rev / 360.0
        if self.raw_position() >= self.count_floor_deg * per_deg:
            return False
        return self._set_count(self.count_lift_deg)

    def fit_count(self, degrees: float) -> bool:
        """Before a move of degrees (+ forward): make the whole move fit between count_floor_deg (the mount
        won't reverse below its zero) and count_ceiling_deg (the 24-bit count's end), setting the count with E
        if needed; position() stays continuous. Returns True if it set it."""
        self._check_moves()
        if abs(degrees) > self.max_single_move_deg:
            raise MountError(f"a single move of {degrees:+.0f}° is too long for the mount's count: split it")
        per_deg = self._info().counts_per_rev / 360.0
        raw = self.raw_position() / per_deg
        lo, hi = self.count_floor_deg, self.count_ceiling_deg
        if lo <= min(raw, raw + degrees) and max(raw, raw + degrees) <= hi:
            return False
        return self._set_count((lo + hi) / 2 - degrees / 2)     # centre the move: room for the next ones

    def _set_count(self, deg: float) -> bool:
        per_deg = self._info().counts_per_rev / 360.0
        self.stop()
        before = self.raw_position()
        new = round(deg * per_deg)
        self.ask("E", enc24(HOME_COUNTS + new))
        after = self.raw_position()
        if abs(after - new) > per_deg * 0.01:
            raise MountError(f"setting the mount's count didn't take (asked {new}, reads {after})")
        self.count_shift += after - before
        return True

    def position_deg(self) -> float:
        return self.position() * 360.0 / self._info().counts_per_rev

    def _info(self) -> Info:
        return self.info or self.read_info()

    def period_for(self, rate: float) -> tuple[int, bool]:
        """Step period and high-speed flag for rate × sidereal."""
        info = self._info()
        r = abs(rate)
        if r <= 0:
            raise ValueError("rate must be above zero")
        base = info.timer_freq * SIDEREAL_DAY_S / info.counts_per_rev
        # Normal (low-speed) mode wherever the period stays at 2 or more: on the bench (15 Dec 2026) the Star
        # Adventurer's 1× period is 24 and low speed ran 12× (period 2) exactly, while high-speed mode overshot
        # (asked 12×, it reached ~60×). High-speed mode only above 128× (as INDI) or below a period of 2.
        high = r > HIGH_SPEED_ABOVE or base / r < MIN_LOW_PERIOD
        if high:
            r /= info.high_speed_ratio
            return max(int(round(base / r)), MIN_PERIOD), True
        return max(int(round(base / r)), MIN_LOW_PERIOD), False

    # -- moves
    def _check_moves(self):
        if not self.allow_moves:
            raise MovesNotAllowed("moves are switched off (allow_moves=False)")

    def stop(self, timeout: float = 10.0) -> Status:
        """Stop, then wait until the position has stopped changing and a little more (bench, 15 Dec 2026: a start
        sent just after the mount reports 'stopped' was often dropped a few seconds later)."""
        self._check_moves()
        self.ask("K")
        end = self.clock() + timeout
        while True:
            st = self.status()
            if not st.running:
                break
            if self.clock() > end:
                self.ask("L")
                st = self.status()
                if st.running:
                    raise MountError("the mount didn't stop (K, then L)")
                break
            self.sleep(0.1)
        last = self.position()
        while self.clock() < end:
            self.sleep(0.25)
            p = self.position()
            if p == last:
                break
            last = p
        self.sleep(self.settle_s)
        return st

    settle_s = 3.0                 # wait after a stop before the next start (bench, 15 Dec 2026)
    start_check_s = 3.0            # how long after a start to check the motor is still running and moving

    def _start(self, period: int, high: bool, backward: bool):
        self.ask("G", ("3" if high else "1") + ("1" if backward else "0"))
        self.ask("I", enc24(period))
        self.ask("J")

    def track(self, rate: float = 1.0, backward: bool = False, check_s: float = 0.0, tries: int = 8) -> Status:
        """Turn RA at rate × sidereal. backward flips the direction ('1' in G).
        Checks start_check_s later that the motor is still running and moving the right way, and starts again if
        the mount dropped it (it sometimes does just after a stop or a change of direction).
        check_s > 0: then also measure the speed for that long."""
        self._check_moves()
        if backward:
            self.keep_count_high()
        st = self.status()
        if st.running:
            if st.backward == backward and st.slew and not st.high_speed:
                period, high = self.period_for(rate)
                if not high:                          # same direction, normal mode: change the speed on the fly
                    self.ask("I", enc24(period))
                    if check_s > 0:
                        self.check_rate(rate, backward, check_s)
                    return self.status()
            self.stop()
        period, high = self.period_for(rate)
        for attempt in range(tries):
            p0 = self.position()
            self._start(period, high, backward)
            self.sleep(self.start_check_s)
            st = self.status()
            moved = self.position() - p0
            if st.running and st.backward == backward and ((moved < 0) if backward else (moved > 0)):
                break
            if attempt == tries - 1:
                raise MountError(f"asked to track {'backward' if backward else 'forward'} at {rate}×; "
                                 f"after {tries} starts status says {st}, moved {moved} counts")
            self.stop()     # always a full stop (K) before trying again: without it, retries were dropped too
        if check_s > 0:
            self.check_rate(rate, backward, check_s)
        return st

    def check_rate(self, rate: float, backward: bool, seconds: float, tolerance: float = 0.2) -> float:
        """Measure the speed from two position reads; return it in × sidereal (signed: + forward)."""
        info = self._info()
        p0, t0 = self.position(), self.clock()
        self.sleep(seconds)
        p1, t1 = self.position(), self.clock()
        counts_per_s = (p1 - p0) / (t1 - t0)
        measured = counts_per_s * info.arcsec_per_count / SIDEREAL_ARCSEC_S
        want = -rate if backward else rate
        if abs(measured - want) > tolerance * abs(rate):
            raise MountError(f"asked for {want:+.2f}× sidereal, measured {measured:+.2f}×")
        return measured

    def offset_by(self, arcsec: float, guide_rate: float = 0.5, abort=None, timeout: float | None = None) -> float:
        """Dither in RA while tracking: run at (1 + guide_rate)× (arcsec > 0, ahead of the sky) or (1 - guide_rate)×
        (arcsec < 0), reading the position until the offset from plain 1× tracking is reached, then back to 1×.
        Never stops or reverses the motor (no dropped starts). Needs the mount tracking forward at 1× (dial on N or
        track()). abort(): checked while moving; ends the dither early (still back at 1×).
        Returns the offset actually made, in arcsec."""
        self._check_moves()
        info = self._info()
        if not 0 < guide_rate < 1:
            raise ValueError("guide rate must be between 0 and 1")
        st = self.status()
        if not st.running or st.backward or st.high_speed:
            raise MountError(f"the mount isn't tracking forward ({st}); not dithering over USB")
        p1x, _ = self.period_for(1.0)
        base_cps = info.timer_freq / p1x                  # counts per second at the 1× tracking period
        target = arcsec / info.arcsec_per_count
        if abs(target) < 1:
            return 0.0
        rate = 1.0 + guide_rate if target > 0 else 1.0 - guide_rate
        if timeout is None:
            timeout = abs(arcsec) / (guide_rate * SIDEREAL_ARCSEC_S) * 1.5 + 5
        p0, t0 = self.position(), self.clock()
        self.ask("I", enc24(self.period_for(rate)[0]))
        try:
            while True:
                rel = (self.position() - p0) - base_cps * (self.clock() - t0)
                left = abs(target) - (rel if target > 0 else -rel)
                if left <= 0 or (abort and abort()):
                    break
                if self.clock() - t0 > timeout:
                    raise MountError(f"dither of {arcsec:+.1f}\" timed out at {rel * info.arcsec_per_count:+.1f}\"")
                left_s = left / (guide_rate * base_cps)
                self.sleep(min(0.25, max(0.01, left_s / 2)))
        finally:
            self.ask("I", enc24(p1x))                     # always back to 1×, even after an error
        st = self.status()
        if not st.running or st.backward:
            raise MountError(f"after the dither the mount isn't tracking forward ({st})")
        return rel * info.arcsec_per_count

    direction_settle_s = 2.0       # wait after changing direction with G before starting (bench, 16 Dec 2026)
    fast_poll_s = 0.05             # how often fast_by reads the position while moving
    fast_restart_s = 0.3           # after a (re)start, before checking whether it's still running

    def max_low_rate(self) -> float:
        """The fastest rate (× sidereal) in normal (low-speed) mode: 12× on the Standard firmware's 3,480 Hz timer,
        about 215× on the Advanced firmware's 62,338 Hz timer."""
        info = self._info()
        return info.timer_freq * SIDEREAL_DAY_S / info.counts_per_rev / MIN_LOW_PERIOD

    def fast_by(self, degrees: float, rate: float = 72.0, lead_deg: float = 0.05, max_starts: int = 15,
                timeout: float | None = None, abort=None) -> int:
        """Turn RA by degrees (+ forward) at rate × sidereal in normal slew mode (capped at max_low_rate(); above 12×
        needs the Advanced firmware, which follows the rate up to 72× and tops out at ~74× whatever is asked), stopping it ourselves on the position count. Leaves the mount stopped;
        returns the counts moved.

        Bench, 16 Dec 2026 (Advanced firmware 3.130, switch in the middle so the mount's own tracking is off):
        - Backward runs only above the mount's own count zero, and the 24-bit count ends near ±241°: fit_count()
          first sets the count so the whole move fits (moves up to max_single_move_deg).
        - The first starts after a change of direction are dropped while the gear's play is taken up (4-6 starts
          of about 0.01-0.05°, then it runs); each time it stops by itself we start it again the same way.
        - If the count goes the wrong way (the firmware forcing its own direction, as on N or with the Standard
          firmware), the mount is stopped at once.
        - The mount's go-to mode ignores its target and the high-speed slew mode ran at 1×, so neither is used."""
        self._check_moves()
        info = self._info()
        per_deg = info.counts_per_rev / 360.0
        target_counts = round(degrees * per_deg)
        if abs(target_counts) < 1:
            return 0
        back = target_counts < 0
        sgn = -1 if back else 1
        rate = min(rate, self.max_low_rate())
        period, high = self.period_for(rate)
        lead = round(lead_deg * per_deg)
        wrong_tol = round(0.05 * per_deg)
        overshoot = round(0.3 * per_deg)
        self.fit_count(degrees)
        start = self.position()
        target = start + target_counts
        deg_s = rate * SIDEREAL_ARCSEC_S / 3600.0
        if timeout is None:
            timeout = abs(degrees) / deg_s * 1.5 + 20 + max_starts * self.fast_restart_s
        end = self.clock() + timeout
        self.stop()
        self.ask("G", ("3" if high else "1") + ("1" if back else "0"))
        self.sleep(self.direction_settle_s)
        if self.status().backward != back:
            raise MountError(f"the mount didn't take the {'backward' if back else 'forward'} direction")
        self.ask("I", enc24(period))
        starts = 0
        try:
            while True:
                p = self.position()
                if (target - p) * sgn <= lead or (abort and abort()):
                    break
                if (p - target) * sgn > overshoot:
                    raise MountError(f"fast move of {degrees:+.2f}° overshot")
                if (p - start) * sgn < -wrong_tol:
                    raise MountError(f"fast move of {degrees:+.2f}° went the wrong way "
                                     f"({(p - start) / per_deg:+.2f}°): is the switch in the middle?")
                if self.clock() > end:
                    raise MountError(f"fast move of {degrees:+.2f}° timed out at {(p - start) / per_deg:+.2f}°")
                if not self.status().running:            # never started, or stopped by itself: start again
                    if starts >= max_starts:
                        raise MountError(f"fast move of {degrees:+.2f}° gave up after {starts} starts "
                                         f"at {(p - start) / per_deg:+.2f}°")
                    self.ask("J")
                    starts += 1
                    self.sleep(self.fast_restart_s)
                    continue
                self.sleep(self.fast_poll_s)
        finally:
            self.stop()
        return self.position() - start

    def slew_by(self, degrees: float, rate: float = 12.0, timeout: float | None = None,
                resume_rate: float | None = 1.0, resume_backward: bool = False) -> int:
        """Turn RA by degrees (+ forward) at rate × sidereal, stopping on the position count, then resume tracking
        (or stay stopped if resume_rate is None). Returns the counts actually moved."""
        self._check_moves()
        info = self._info()
        target_counts = round(degrees * info.counts_per_rev / 360.0)
        start = self.position()
        target = start + target_counts
        backward = target_counts < 0
        if target_counts == 0:
            return 0
        deg_per_s = rate * SIDEREAL_ARCSEC_S / 3600.0
        if timeout is None:
            timeout = abs(degrees) / deg_per_s * 1.5 + 10
        self.track(rate, backward=backward)
        end = self.clock() + timeout
        arrived = False
        try:
            while True:
                pos = self.position()
                if (pos >= target) if not backward else (pos <= target):
                    arrived = True
                    break
                if self.clock() > end:
                    raise MountError(f"slew of {degrees:+.2f}° timed out at {self.position() - start} counts")
                left_s = abs(target - pos) * info.arcsec_per_count / (rate * SIDEREAL_ARCSEC_S)
                self.sleep(min(0.5, max(0.02, left_s / 2)))
        finally:
            if not (arrived and resume_rate is not None and resume_backward == backward):
                self.stop()
        if resume_rate is not None:
            self.track(resume_rate, backward=resume_backward)   # same direction: changes speed without stopping
        return self.position() - start


# ---------------------------------------------------------------- simulated mount

class FakeStarAdventurer:
    """A simulated motor controller that answers like the real one, for tests and the simulator."""

    def __init__(self, clock=time.monotonic, version=(3, 11), mount_code=0x0A, counts_per_rev=2592000,
                 timer_freq=64935, high_speed_ratio=16, refuse: set[str] | None = None, mute=False,
                 ignore_start=False, drop_starts=0, tracking=False, goto_deg_s=0.3, ignore_direction=0,
                 floor=True):
        self.clock = clock
        self.version = version
        self.mount_code = mount_code
        self.cpr = counts_per_rev
        self.timer = timer_freq
        self.hsr = high_speed_ratio
        self.refuse = refuse or set()
        self.mute = mute
        self.ignore_start = ignore_start
        self.drop_starts = drop_starts     # the next N starts stop by themselves 1 s later (as on the bench)
        self.drop_at = None
        self.floor = floor                     # stop a backward move just under the count zero (bench, 16 Dec)
        self.goto_deg_s = goto_deg_s           # go-to mode speed; it runs until stopped and ignores H (bench, 16 Dec)
        self.ignore_direction = ignore_direction   # the next N G commands keep the old direction
        self.pos = float(HOME_COUNTS)
        self.t = clock()
        self.mode, self.backward, self.period, self.running = "1", False, 0, False
        if tracking:            # as with the dial on N: tracking forward at 1× from power-on
            self.period, self.running = int(round(timer_freq * SIDEREAL_DAY_S / counts_per_rev)), True
        self.log: list[str] = []

    def _advance(self):
        now = self.clock()
        goto = self.mode in "02"
        if self.running and (self.period > 0 or goto):
            until = min(now, self.drop_at) if self.drop_at is not None else now
            if goto:
                rate = self.goto_deg_s * self.cpr / 360.0
            else:
                rate = self.timer / self.period * (self.hsr if self.mode in "30" else 1)
            self.pos += (-rate if self.backward else rate) * max(0.0, until - self.t)
            if self.drop_at is not None and now >= self.drop_at:
                self.running, self.drop_at = False, None
            if self.floor and self.backward and self.pos < HOME_COUNTS - 1000:
                self.pos, self.running = float(HOME_COUNTS - 1000), False
        self.t = now

    def exchange(self, line: str) -> str:
        self.log.append(line.strip())
        if self.mute:
            raise TimeoutError("no reply")
        if not (line.startswith(":") and line.endswith("\r") and len(line) >= 4):
            return "!0\r"
        letter, axis, data = line[1], line[2], line[3:-1]
        if letter in self.refuse or axis not in "12":
            return "!0\r"
        self._advance()
        if letter == "e":
            return "=" + f"{self.version[0]:02X}{self.version[1]:02X}{self.mount_code:02X}" + "\r"
        if letter == "a":
            return "=" + enc24(self.cpr) + "\r"
        if letter == "b":
            return "=" + enc24(self.timer) + "\r"
        if letter == "g":
            return f"={self.hsr:02X}\r"
        if letter == "j":
            return "=" + enc24(int(self.pos)) + "\r"
        if letter == "f":
            d1 = (1 if self.mode in "13" else 0) | (2 if self.backward else 0) | (4 if self.mode in "30" else 0)
            return f"={d1:X}{1 if self.running else 0}1\r"
        if letter == "G":
            if self.running or len(data) != 2:
                return "!2\r"
            self.mode = data[0]
            if self.ignore_direction > 0:
                self.ignore_direction -= 1
            else:
                self.backward = data[1] == "1"
            return "=\r"
        if letter == "I":
            self.period = dec24(data)
            return "=\r"
        if letter == "J":
            if not self.ignore_start:
                self.running = True
                if self.drop_starts > 0:
                    self.drop_starts -= 1
                    self.drop_at = self.clock() + 1.0
            return "=\r"
        if letter in "KL":
            self.running = False
            return "=\r"
        if letter == "E":
            if self.running:
                return "!2\r"
            self.pos = float(dec24(data))
            return "=\r"
        if letter in "FOPHM":
            return "=\r"
        return "!0\r"


# ---------------------------------------------------------------- the rig's link to the mount

class MountLink:
    """The rig's serial link to the tracker, if one answers on USB. look() finds it: it asks each USB serial port
    "what are you?" (read-only) and only uses one that answers as a Sky-Watcher motor controller. Anything else, or
    nothing, means the rig runs the camera only. Commands run in the background (a change of direction can take half a
    minute: the first starts after a reversal are dropped while the gear's play is taken up) and report to the log."""

    PORTS = ("/dev/ttyUSB*",)
    NAMES = {0x07: "Star Adventurer", 0x0A: "Star Adventurer"}
    TESTED_CODES = (0x07,)                 # the original Star Adventurer this was built on; the rest are not tested yet
    ASK_AGAIN_S = (0, 5, 5, 10, 20, 30)    # a port that doesn't answer is asked again, less and less often

    def __init__(self, sim: bool, log=print, clock=time.monotonic):
        import threading
        self.sim = sim
        self.sim_plugged = sim        # simulation: is the pretend tracker plugged in?
        self.log = log
        self.clock = clock
        self._lock = threading.Lock()
        self._threading = threading
        self.mount: StarAdventurer | None = None
        self.port = None              # the USB port the tracker answered on
        self.found = None             # {"name", "tested", "advanced"} once it has answered
        self._recheck = False         # a command failed: is the tracker still answering?
        self._asked: dict = {}        # port -> (times asked, when to ask again)
        self.busy = False
        self.text = "not connected yet"
        self.home = None              # rig.home.Home: keeps the driver's count shift across rig restarts
        self.play_taken_up = False    # the last RA move ended forward, far enough to close the gears' play

    # ---- finding the tracker ----
    def _ports(self) -> list:
        import glob
        return sorted(p for pat in self.PORTS for p in glob.glob(pat))

    def _open(self, path):
        return SerialPort(path)

    def _describe(self, m: StarAdventurer) -> dict:
        code = m._info().mount_code
        tested = code in self.TESTED_CODES
        return {"name": self.NAMES.get(code, f"Sky-Watcher tracker (code {code:02X})"),
                "tested": tested, "advanced": self.advanced(m)}

    def look(self) -> bool:
        """Has a tracker been plugged in, or gone? Called every few seconds. True if that changed."""
        if self.sim:
            return False
        if not self._lock.acquire(blocking=False):
            return False                       # a command is running: the tracker is clearly there
        try:
            ports = self._ports()
            self._asked = {p: v for p, v in self._asked.items() if p in ports}
            before = self.found
            if before:
                if self.port in ports and not self._recheck and not (self.mount and self.mount.lost):
                    return False
                self._drop()                   # its lead is out, or it stopped answering (the port can stay with the dial off)
                self.found = self.port = None
                self._asked = {}
            self._recheck = False
            for p in ports:
                times, when = self._asked.get(p, (0, 0.0))
                if times and self.clock() < when:
                    continue
                self._asked[p] = (times + 1, self.clock() + self.ASK_AGAIN_S[min(times + 1, len(self.ASK_AGAIN_S) - 1)])
                port = None
                try:
                    port = self._open(p)
                    m = StarAdventurer(port, allow_moves=False)
                    m.read_info()
                    self.found, self.port = self._describe(m), p
                except Exception as e:
                    if times == 0 and not before:
                        self.log(f"Something is on {p}, but it didn't answer as a tracker ({e})")
                    continue
                finally:
                    if port is not None:
                        try:
                            port.close()
                        except Exception:
                            pass
                self._asked = {}
                if self.found == before:
                    return False               # still there: a single command had failed
                self.log(f"Tracker found on USB: {self.found['name']}, "
                         f"{'Advanced' if self.found['advanced'] else 'Standard'} firmware"
                         + ("" if self.found["tested"] else ". This model is not tested yet"))
                return True
            if before:
                self.text = "not connected"
                self.log("Tracker gone from USB (unplugged or switched off): running the camera only")
            return bool(before)
        finally:
            self._lock.release()

    def _connect(self) -> StarAdventurer:
        if not self.present():
            raise MountError("no tracker found on USB")
        if self.mount:
            return self.mount
        if self.sim:
            m = StarAdventurer(FakeStarAdventurer(version=(3, 130), mount_code=0x07, counts_per_rev=12492146,
                                                  timer_freq=62338, high_speed_ratio=32, tracking=True),
                               allow_moves=True)
            m.settle_s, m.start_check_s = 0.2, 0.3        # the simulated mount needs no settling
        else:
            m = StarAdventurer(self._open(self.port), allow_moves=True)
        info = m.read_info()
        fresh = not m.status().initialised or m.raw_position() == 0
        m.ask("F")                    # initialise the motor controller, as INDI does
        if fresh:
            self.play_taken_up = False
        if self.home is not None:
            if fresh or self.home.ra_shift is None:
                self.home.mount_fresh()       # switched on since: its count restarted here
            else:
                m.count_shift = int(self.home.ra_shift)
        self.mount = m
        self.text = "connected, " + ("tracking" if m.status().running else "stopped")
        self.log(f"Mount on USB: motor controller {info.version}, {info.arcsec_per_count:.3f}″ per count, "
                 f"{'Advanced' if self.advanced(m) else 'Standard'} firmware")
        return m

    @staticmethod
    def advanced(m: StarAdventurer) -> bool:
        """Sky-Watcher's Advanced firmware (moves both ways with the switch in the middle)? Told by its timer."""
        return m._info().timer_freq > ADVANCED_TIMER_ABOVE

    def _drop(self):
        if self.mount and not self.sim:
            try:
                self.mount.port.close()
            except Exception:
                pass
        self.mount = None
        self._recheck = True

    def _run(self, label: str, fn) -> str | None:
        if self.busy:
            return "The mount is still busy with the last command"
        self.busy = True

        def work():
            with self._lock:
                try:
                    m = self._connect()
                    self.text = fn(m)
                    self.log(f"Mount: {self.text}")
                except Exception as e:      # a lost USB link, a refused command: report it, reconnect next time
                    self._drop()
                    self.text = f"{label} failed: {e}"
                    self.log(f"Mount: {self.text}")
                finally:
                    self._remember()
                    self.busy = False
        self._threading.Thread(target=work, daemon=True).start()
        return None

    def stop_tracking(self) -> str | None:
        def fn(m):
            m.stop()
            return f"tracking stopped (RA at {m.position_deg():+.2f}° from power-on)"
        return self._run("Stop", fn)

    def track(self, rate: float = 1.0) -> str | None:
        def fn(m):
            m.track(rate)
            return f"tracking at {rate:g}× sidereal"
        return self._run("Track", fn)

    def ensure_tracking(self) -> tuple[str | None, str | None]:
        """Before a run (blocking): if a mount is on USB and isn't tracking forward at 1×, start it.
        With the Advanced firmware and the switch in the middle the mount doesn't track by itself (bench, 16 Dec
        2026); with the switch on N it does, and then this changes nothing. Returns (message for the log, error).
        No tracker on USB: (None, None), the rig runs the camera only."""
        if not self.present():
            return None, None
        if self.busy:
            return None, "the mount is still busy with the last command"
        with self._lock:
            try:
                m = self._connect()
                st = m.status()
                if st.running and st.slew and not st.backward and not st.high_speed:
                    p1x, _ = m.period_for(1.0)
                    m.ask("I", enc24(p1x))           # make sure it's exactly 1× (no change if it already is)
                    self.text = "tracking at 1× sidereal"
                    return None, None
                m.track(1.0)
                self.text = "tracking at 1× sidereal"
                self._remember()
                return "Mount wasn't tracking: started it at 1× over USB", None
            except Exception as e:
                self._drop()
                self.text = f"Track failed: {e}"
                return None, f"the mount on USB isn't tracking and couldn't be started ({e})"

    def _remember(self):
        if self.home is not None and self.mount is not None:
            self.home.shift_changed(self.mount.count_shift)

    def position_deg(self) -> float | None:
        """RA from where the mount was switched on (degrees, + forward), or None without a mount on USB."""
        if not self.present():
            return None
        with self._lock:
            try:
                return self._connect().position_deg()
            except Exception:
                self._drop()
                return None

    def ensure_stopped(self) -> str | None:
        """Stop the mount if it's on USB and moving (blocking; for polar alignment, which needs it still).
        Returns a message for the log if it was stopped. Errors are logged, not raised: the alignment can
        still go ahead (the user may have the switch in the middle anyway)."""
        if not self.present():
            return None
        with self._lock:
            try:
                m = self._connect()
                if not m.status().running:
                    self.text = "stopped"
                    return None
                m.stop()
                self.text = f"tracking stopped (RA at {m.position_deg():+.2f}° from power-on)"
                return "Mount was tracking: stopped it for polar alignment (Start on a run turns it back on)"
            except Exception as e:
                self._drop()
                return f"Couldn't check the mount on USB ({e}): make sure it isn't tracking"

    def move_ra(self, degrees: float, rate: float = 72.0, abort=None, track_after: bool = True,
                takeup_deg: float = 0.0) -> float:
        """Turn the RA axis by degrees (+ forward, the way it tracks) at rate × sidereal, then track at 1× again
        (blocking; for Go to), or stay stopped with track_after=False (polar alignment). Returns the degrees
        moved. Raises MountError if there's no mount or it fails; it still tries to leave the mount tracking
        (or stopped).

        takeup_deg: a backward move goes this much further, then comes forward again to the same place, so the
        gears end up pressed the way they track. Without it, tracking has to close the RA play first and the stars
        trail meanwhile (about 0.18° lost after moves on the mount this was built on)."""
        with self._lock:
            m = None
            try:
                m = self._connect()
                if not self.advanced(m):
                    m = None
                    raise MountError(f"RA moves need Sky-Watcher's Advanced firmware and the switch in the middle "
                                     f"(this mount has {self.mount.info.version}, the Standard firmware)")
                per_count = 360.0 / m._info().counts_per_rev
                takeup = max(0.0, takeup_deg) if degrees < 0 else 0.0
                if degrees < 0:
                    self.play_taken_up = False
                goal = degrees - takeup
                moved, left = 0, goal
                while abs(left) > 1e-6 and not (abort and abort()):
                    part = max(-180.0, min(180.0, left))
                    moved += m.fast_by(part, rate=rate, abort=abort)
                    left = goal - moved * per_count
                    if abs(left) < 0.2:              # fast_by stops a little short on purpose
                        break
                turned = moved * per_count           # forward: how far the gears have been pressed that way
                if takeup and not (abort and abort()):
                    back = moved
                    moved += m.fast_by(degrees - moved * per_count, rate=rate, abort=abort)
                    turned = (moved - back) * per_count
                if turned >= 0.8 * (takeup_deg or 3.0):   # 0.8: fast_by stops up to 0.05° short
                    self.play_taken_up = True
                if track_after:
                    m.track(1.0)
                deg = moved * 360.0 / m._info().counts_per_rev
                self.text = f"RA moved {deg:+.2f}°, " + ("tracking at 1× sidereal" if track_after else "stopped")
                self._remember()
                return deg
            except Exception as e:
                if m is not None:
                    try:
                        m.track(1.0) if track_after else m.stop()
                    except Exception:
                        self._drop()
                if isinstance(e, MountError):
                    self.text = f"RA move failed: {e}"
                    raise
                self._drop()
                self.text = f"RA move failed: {e}"
                raise MountError(str(e)) from e

    def take_up_play(self, degrees: float, rate: float = 72.0, abort=None) -> float:
        """Before a Go to's first frame: unless the last move already left the gears pressed forward, turn RA
        forward by degrees to close the play, then track. Returns the degrees moved (0: nothing to do)."""
        if degrees <= 0 or self.play_taken_up:
            return 0.0
        return self.move_ra(degrees, rate=rate, abort=abort, takeup_deg=degrees)

    def dither(self, arcsec: float, guide_rate: float, abort=None) -> float:
        """A dither offset over USB (blocking). Raises MountError if there's no mount or it fails."""
        with self._lock:
            try:
                m = self._connect()
                r = m.offset_by(arcsec, guide_rate, abort=abort)
                self._remember()
                return r
            except MountError:
                raise
            except Exception as e:          # a lost USB link: reconnect next time
                self._drop()
                raise MountError(str(e)) from e

    def present(self) -> bool:
        """Is there a tracker on USB? Doesn't open the port: look() has already heard it answer."""
        return self.sim_plugged if self.sim else self.found is not None

    def tracker(self) -> dict:
        """For the page: what was found."""
        if self.sim:
            f = {"name": "Star Adventurer", "tested": True, "advanced": True} if self.sim_plugged else None
        else:
            f = self.found
        return {"found": bool(f), **(f or {"name": "", "tested": False, "advanced": False})}

    def status(self) -> dict:
        return {"busy": self.busy, "text": self.text}


# ---------------------------------------------------------------- dithers

class RaGuide:
    """What the sequencer dithers RA with. A pulse is an offset over USB (offset_by), measured on the tracker's own
    position. Nothing moves while the shutter is open: set_inhibit stops a move and refuses new ones."""

    max_pulse_ms = 30000                        # the planner keeps each move within this time at the guide rate

    def __init__(self, link: MountLink, settings, log=print):
        import threading
        self.link = link
        self.settings = settings                # callable -> Settings (rates, guide rate)
        self.log = log
        self._threading = threading
        self._thread = None
        self._abort = threading.Event()
        self.inhibited = False
        self.last_usb_arcsec = None
        self.last_error = ""

    @property
    def pulsing(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def pulse(self, ra_plus: bool, ms: int):
        if self.inhibited:
            return "inhibited (shutter open)"
        if self.pulsing:
            return "already moving"
        if not self.link.present():
            return "no tracker found on USB"
        s = self.settings()
        r = s.rates(self.max_pulse_ms)
        arcsec = ms / 1000.0 * (r.ra_plus if ra_plus else r.ra_minus) * (1 if ra_plus else -1)
        self._abort.clear()
        self.last_usb_arcsec, self.last_error = None, ""

        def work():
            try:
                self.last_usb_arcsec = self.link.dither(arcsec, s.guide_rate, abort=self._abort.is_set)
                self.log(f"RA dither: asked {arcsec:+.1f}\", made {self.last_usb_arcsec:+.1f}\"")
            except Exception as e:
                self.last_error = str(e)
                self.log(f"RA dither failed: {e}")
        self._thread = self._threading.Thread(target=work, daemon=True)
        self._thread.start()
        return "OK"

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread:
            self._thread.join(timeout)
        return not self.pulsing

    def stop(self):
        self._abort.set()

    def set_inhibit(self, on: bool):
        self.inhibited = on
        if on:
            self._abort.set()
