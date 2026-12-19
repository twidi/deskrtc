import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

from deskrtc.capture import make_throttle  # noqa: E402

KEPT = Gst.PadProbeReturn.OK
DROPPED = Gst.PadProbeReturn.DROP


class Clock:
    """Fake clock, monotonic, advanced by hand."""

    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def simulate(max_fps, source_rate, duration, clock=None):
    """Returns the number of frames kept for a regular source."""
    c = clock or Clock()
    probe = make_throttle(max_fps, clock=c)
    step = 1.0 / source_rate
    kept = 0
    for _ in range(int(source_rate * duration)):
        if probe(None, None) is KEPT:
            kept += 1
        c.advance(step)
    return kept


def test_the_ceiling_is_respected_exactly():
    # 60 fps on the input, ceiling 15 -> 15 per second.
    assert simulate(15, 60, 10) == 150


def test_no_burst_on_start():
    c = Clock()
    probe = make_throttle(15, clock=c)
    assert probe(None, None) is KEPT
    c.advance(1.0 / 60)         # well before the deadline
    assert probe(None, None) is DROPPED


def test_a_source_slower_than_the_ceiling_stays_intact():
    for rate in (2, 5, 10):
        assert simulate(15, rate, 10) == rate * 10


def test_a_source_equal_to_the_ceiling_stays_intact():
    assert simulate(15, 15, 10) == 150


def test_no_catch_up_after_a_dead_time():
    c = Clock()
    probe = make_throttle(15, clock=c)
    probe(None, None)           # first frame
    c.advance(60.0)             # one minute with nothing
    assert probe(None, None) is KEPT
    c.advance(0.001)
    # No accumulated credit: the next one is dropped.
    assert probe(None, None) is DROPPED


def test_max_fps_zero_is_a_pass_through():
    probe = make_throttle(0)
    assert all(probe(None, None) is KEPT for _ in range(100))


def test_no_drift_over_an_hour():
    kept = simulate(15, 60, 3600)
    assert kept == 54000


def test_precision_kept_at_long_uptime():
    # 115 days of simulated monotonic.
    assert simulate(15, 60, 600, clock=Clock(start=1e7)) == 9000


def test_two_instances_are_independent():
    c = Clock()
    a = make_throttle(15, clock=c)
    b = make_throttle(15, clock=c)
    assert a(None, None) is KEPT
    assert b(None, None) is KEPT


# --- A ceiling changed live (quality slider, 2) ------------------------------


def ticks(clock, rate, seconds):
    """Yields `rate * seconds` times, advancing the clock by `1/rate` after each."""
    for _ in range(int(rate * seconds)):
        yield
        clock.advance(1.0 / rate)


def test_a_higher_ceiling_has_no_burst():
    c = Clock()
    probe = make_throttle(15, clock=c)
    assert probe(None, None) is KEPT
    probe.set_max_fps(30)
    c.advance(1 / 60)
    assert probe(None, None) is DROPPED
    c.advance(1 / 60)
    assert probe(None, None) is KEPT


def test_a_change_holds_the_new_rate():
    c = Clock()
    probe = make_throttle(30, clock=c)
    kept = sum(probe(None, None) is KEPT for _ in ticks(c, 60, 10))
    probe.set_max_fps(10)
    kept_after = sum(probe(None, None) is KEPT for _ in ticks(c, 60, 10))
    assert (kept, kept_after) == (300, 100)


def test_a_change_to_zero_lets_everything_through():
    c = Clock()
    probe = make_throttle(15, clock=c)
    probe(None, None)
    probe.set_max_fps(0)
    assert all(probe(None, None) is KEPT for _ in ticks(c, 60, 1))
    assert probe.max_fps == 0


def test_a_change_from_zero_has_no_burst():
    c = Clock()
    probe = make_throttle(0, clock=c)
    assert probe(None, None) is KEPT
    probe.set_max_fps(15)
    c.advance(1 / 60)
    assert probe(None, None) is DROPPED


def test_no_catch_up_after_a_dead_time_after_a_change():
    c = Clock()
    probe = make_throttle(15, clock=c)
    probe(None, None)
    probe.set_max_fps(30)
    c.advance(60.0)
    assert probe(None, None) is KEPT
    c.advance(0.001)
    assert probe(None, None) is DROPPED
