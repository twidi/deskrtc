"""The bitrate ceiling of the x264 stream: a leaky bucket in bytes (spec 4.17).

**Why it exists.** PipeWire hands over `framerate=0/1, max-framerate=60/1`,
and with `max-framerate` in its caps `x264enc` encodes at a constant 60
frames/s and ignores the timestamps in its rate control. Its own VBV then
refills by one sixtieth of the ceiling per frame, whatever time separates two
frames: on a screen that changes once a second, every large change came out
starved, the text doubled and smeared. The VBV of x264 is therefore off, and
the ceiling lives here.

**What it measures.** Not a model of x264: the size of every buffer that
really leaves the encoder. `capture.py` spends it from a probe on the src pad
of the encoder, and skips a real frame while the level is below zero — fewer
frames, never blurred ones.

**Pure computation.** No GStreamer, no lock: the caller holds its own. The
clock is a parameter, as in `make_throttle`, so the tests drive it by hand.
"""
from __future__ import annotations

import time

#: Capacity of the bucket, in seconds of the ceiling. The same 1 s that
#: `vbv-buf-capacity=1000` gave x264 until 4.17: a calm screen keeps enough
#: credit for one large change to leave at once.
CAPACITY_SECONDS = 1.0


class Bucket:
    """Refills at `kbps` in monotonic time, up to one second of it.

    The level may go below zero: the size of a frame is known only once it is
    encoded, so the bucket takes the debt and the next frames wait for it.
    """

    def __init__(self, kbps: int, clock=time.monotonic):
        if kbps < 1:
            raise ValueError(f"the ceiling must be at least 1 kbit/s, got {kbps}")
        self._rate = kbps * 1000 / 8
        self.capacity = int(self._rate * CAPACITY_SECONDS)
        self._clock = clock
        self._level = float(self.capacity)
        self._last = clock()

    def set_rate(self, kbps: int) -> None:
        """Changes the ceiling live (quality slider, 2).

        The time already elapsed is paid at the OLD rate first: it was spent
        under that ceiling. Then the new rate and its capacity of one second;
        a level above the new capacity is clamped, a debt is kept as it is —
        those bytes are already on the wire.
        """
        if kbps < 1:
            raise ValueError(f"the ceiling must be at least 1 kbit/s, got {kbps}")
        self._refill()
        self._rate = kbps * 1000 / 8
        self.capacity = int(self._rate * CAPACITY_SECONDS)
        self._level = min(self._level, self.capacity)

    def _refill(self) -> None:
        now = self._clock()
        self._level = min(self.capacity, self._level + (now - self._last) * self._rate)
        self._last = now

    def level(self) -> float:
        """Bytes available now. Negative while in debt."""
        self._refill()
        return self._level

    def spend(self, size: int) -> None:
        """Takes the size of one encoded buffer, in bytes."""
        self._refill()
        self._level -= size

    def seconds_to_zero(self) -> float:
        """Time until the debt is paid; 0.0 when the level is not negative."""
        self._refill()
        return 0.0 if self._level >= 0 else -self._level / self._rate
