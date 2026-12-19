import pytest

from deskrtc.bucket import Bucket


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
