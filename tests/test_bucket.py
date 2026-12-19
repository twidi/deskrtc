import pytest

from deskrtc.bucket import Bucket


class Clock:
    """Fake clock, monotonic, advanced by hand."""

    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def test_the_capacity_is_one_second_of_the_ceiling():
    assert Bucket(4000, clock=lambda: 0.0).capacity == 500_000
    assert Bucket(1, clock=lambda: 0.0).capacity == 125


def test_it_starts_full():
    assert Bucket(4000, clock=lambda: 0.0).level() == 500_000


def test_a_spend_can_go_below_zero():
    # The size of a frame is known only once it is encoded: the bucket must
    # accept the debt, and the next frames wait for it to be paid.
    b = Bucket(4000, clock=lambda: 0.0)
    b.spend(600_000)
    assert b.level() == -100_000


def test_the_refill_follows_the_clock_and_stops_at_the_capacity():
    now = [0.0]
    b = Bucket(4000, clock=lambda: now[0])
    b.spend(600_000)
    now[0] = 0.1
    assert b.level() == pytest.approx(-50_000)
    now[0] = 10.0
    assert b.level() == 500_000
    # A clock that does not move refills nothing.
    b.spend(500_000)
    assert b.level() == 0


def test_seconds_to_zero():
    now = [0.0]
    b = Bucket(4000, clock=lambda: now[0])
    assert b.seconds_to_zero() == 0.0
    b.spend(600_000)
    assert b.seconds_to_zero() == pytest.approx(0.2)
    now[0] = 0.1
    assert b.seconds_to_zero() == pytest.approx(0.1)


def test_a_ceiling_under_one_is_refused():
    with pytest.raises(ValueError):
        Bucket(0)


# --- A rate changed live (quality slider, 2) ---------------------------------


def test_set_rate_refills_at_the_old_rate_first():
    clock = Clock()
    bucket = Bucket(8, clock=clock)          # 1000 B/s, capacity 1000
    bucket.spend(1000)
    clock.advance(0.5)
    bucket.set_rate(16)                      # 2000 B/s, capacity 2000
    assert bucket.capacity == 2000
    assert bucket.level() == 500


def test_set_rate_clamps_the_level_to_the_new_capacity():
    clock = Clock()
    bucket = Bucket(16, clock=clock)         # full at 2000
    bucket.set_rate(8)
    assert bucket.level() == 1000


def test_set_rate_keeps_a_debt():
    clock = Clock()
    bucket = Bucket(8, clock=clock)
    bucket.spend(3000)                       # level -2000
    bucket.set_rate(16)
    assert bucket.level() == -2000
    assert bucket.seconds_to_zero() == 1.0


def test_the_new_rate_refills():
    clock = Clock()
    bucket = Bucket(8, clock=clock)
    bucket.spend(1000)
    bucket.set_rate(16)
    clock.advance(0.5)
    assert bucket.level() == 1000


def test_set_rate_refuses_under_one():
    with pytest.raises(ValueError):
        Bucket(8).set_rate(0)
