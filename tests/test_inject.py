"""Policy of the pointer injection: clamping, validation, rate."""
import asyncio
import math
import time

import pytest

from deskrtc import inject as inject_module
from deskrtc.inject import (AXIS_SIGN_X, AXIS_SIGN_Y, BUTTONS,
                            PIXELS_PER_AXIS_UNIT, Injector)
from deskrtc.portal import PortalError


class FakePortal:
    """Counts the `Notify*` calls and allows simulating a failure."""

    def __init__(self, fails=False):
        self.calls = []
        #: `True` raises a `PortalError`; an exception raises that one.
        self.fails = fails

    async def notify_input(self, member, signature, arguments):
        self.calls.append((member, signature, arguments))
        if self.fails is True:
            raise PortalError("input-failed")
        if self.fails:
            raise self.fails


class Clock:
    """Controlled time, to test the rate ceiling without sleeping."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _injector(portal=None, stream=(1920, 1080), page=None, **overrides):
    """Test injector. By default, the two spaces coincide."""
    return Injector(portal or FakePortal(), node_id=53, stream=stream,
                    page=page or stream, **overrides)


async def test_a_move_goes_into_the_right_call():
    portal = FakePortal()
    await _injector(portal).move(100.5, 200.25)
    assert portal.calls == [
        ("NotifyPointerMotionAbsolute", "udd", [53, 100.5, 200.25])]


async def test_the_coordinates_are_clamped_to_the_image():
    # The rightmost pixel of an image of 1920 carries the abscissa 1919.
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.move(-40.0, -1.0)
    await injector.move(99999.0, 99999.0)
    assert [a[2][1:] for a in portal.calls] == [[0.0, 0.0], [1919.0, 1079.0]]


async def test_a_page_of_zero_size_warns_and_does_not_convert(caplog):
    # `DESKRTC_WIDTH=0` is accepted by the configuration: nothing bounds these
    # two variables. The stream is then known, the page is not, and the
    # conversion becomes impossible. The only signal is this warning.
    portal = FakePortal()
    with caplog.at_level("WARNING"):
        injector = _injector(portal, stream=(1920, 1080), page=(0, 0))
    assert "page size unknown" in caplog.text
    await injector.move(500.0, 500.0)
    assert portal.calls[0][2][1:] == [500.0, 500.0], "no conversion"


async def test_an_unknown_size_does_not_convert():
    # The portal did not announce `size`: no conversion possible, and no
    # screen bound. The plausible values pass as they are.
    portal = FakePortal()
    await _injector(portal, stream=(0, 0)).move(5000.0, -5000.0)
    assert portal.calls[0][2][1:] == [5000.0, -5000.0]


# --- Conversion between the space of the page and the one of the stream -----
#
# `capture.py` inserts a `videoscale`: the page measures in a video of
# `DESKRTC_WIDTH` × `DESKRTC_HEIGHT`, the portal expects the desktop pixels.
# Without the conversion, a part of the desktop becomes unreachable.


async def test_the_same_space_changes_nothing():
    portal = FakePortal()
    await _injector(portal, stream=(1920, 1080), page=(1920, 1080)).move(640.0, 360.0)
    assert portal.calls[0][2][1:] == [640.0, 360.0]


async def test_a_desktop_larger_than_the_received_video():
    # Desktop 2560×1440, video scaled down to 1920×1080. Same aspect ratio, so
    # no black bar: a simple factor of 0.75.
    portal = FakePortal()
    injector = _injector(portal, stream=(2560, 1440), page=(1920, 1080),
                         max_rate=0.0)
    await injector.move(960.0, 540.0)     # the middle of the received video
    assert portal.calls[0][2][1:] == [1280.0, 720.0]   # the middle of the desktop

    await injector.move(1919.0, 1079.0)   # the reachable bottom-right corner
    x, y = portal.calls[1][2][1:]
    assert round(x) == 2559 and round(y) == 1439, (x, y)


async def test_a_desktop_smaller_than_the_received_video():
    portal = FakePortal()
    injector = _injector(portal, stream=(1280, 720), page=(1920, 1080))
    await injector.move(960.0, 540.0)
    assert portal.calls[0][2][1:] == [640.0, 360.0]


async def test_the_black_bars_are_removed():
    # A 16/10 desktop scaled down to a 16/9 video: `videoscale` keeps the
    # ratio and adds black bars on the LEFT and on the RIGHT (`add-borders`
    # is `true`). Without removing the margin, everything would be shifted to
    # the right.
    portal = FakePortal()
    injector = _injector(portal, stream=(1920, 1200), page=(1920, 1080),
                         max_rate=0.0)
    # factor = min(1920/1920, 1080/1200) = 0.9; margin = (1920 - 1728)/2 = 96
    await injector.move(96.0, 0.0)          # the LEFT edge of the desktop
    assert portal.calls[0][2][1] == 0.0

    await injector.move(960.0, 540.0)       # the middle
    assert portal.calls[1][2][1:] == [960.0, 600.0]


async def test_a_point_in_the_black_bar_is_clamped():
    # The pointer is in the letterbox: there is no desktop under it. The
    # cursor sticks to the edge, it does not leave.
    portal = FakePortal()
    injector = _injector(portal, stream=(1920, 1200), page=(1920, 1080))
    await injector.move(10.0, 540.0)
    assert portal.calls[0][2][1] == 0.0


@pytest.mark.parametrize("x, y", [
    (math.nan, 10.0),
    (10.0, math.inf),
    (-math.inf, 10.0),
    ("100", 10.0),
    (None, None),
    (True, 10.0),          # `bool` is an `int`, but not a coordinate
    ([1, 2], 10.0),
])
async def test_invalid_coordinates_ignored(x, y):
    portal = FakePortal()
    await _injector(portal).move(x, y)
    assert portal.calls == []


async def test_the_integers_become_floats():
    # The D-Bus signature is "udd": dbus_fast expects `double`. A Python `int`
    # goes through, but we do not rely on that tolerance.
    portal = FakePortal()
    await _injector(portal).move(10, 20)
    values = portal.calls[0][2][1:]
    assert values == [10.0, 20.0]
    assert [type(v) for v in values] == [float, float]


async def test_a_hostile_client_stays_capped():
    # A hundred thousand instant messages. The bucket lets sixty through, and
    # not one more: the session bus must not be flooded.
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, clock=clock)
    for _ in range(100000):
        await injector.move(1.0, 1.0)
    assert len(portal.calls) == 60


async def test_the_inactive_mode_injects_nothing():
    portal = FakePortal()
    await _injector(portal, active=False).move(10.0, 20.0)
    assert portal.calls == []


# --- Rate ceiling: a token bucket, not a minimum interval -------------------


async def test_a_short_burst_passes_entirely():
    # TCP coalesces: moves emitted 8 ms apart can arrive together after a
    # tunnel over a mobile network. A minimum interval would throw some away;
    # the bucket absorbs them. Losing the LAST one of a gesture would leave
    # the cursor next to the target, with nothing to catch it up.
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, clock=clock, max_burst=60.0)
    for i in range(60):
        await injector.move(float(i), 0.0)   # all at the same instant
    assert len(portal.calls) == 60


async def test_the_long_rate_is_capped():
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, max_rate=100.0, max_burst=10.0,
                         clock=clock)
    # The bucket drains first, then the rate alone decides.
    for i in range(1000):
        await injector.move(float(i), 0.0)
    assert len(portal.calls) == 10, "the bucket, and nothing more"

    clock.t += 1.0
    for i in range(1000):
        await injector.move(float(i), 0.0)
    # One second has passed: 100 tokens restored, but the bucket only holds
    # 10 of them.
    assert len(portal.calls) == 20


async def test_the_bucket_fills_up_with_time():
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, max_rate=100.0, max_burst=1.0,
                         clock=clock)
    await injector.move(1.0, 1.0)
    await injector.move(2.0, 2.0)          # too early
    clock.t += 0.01                        # one hundredth: one more token
    await injector.move(3.0, 3.0)
    assert [a[2][1] for a in portal.calls] == [1.0, 3.0]


async def test_a_clock_that_goes_backwards_creates_no_tokens():
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, max_rate=100.0, max_burst=1.0,
                         clock=clock)
    await injector.move(1.0, 1.0)
    clock.t -= 10.0
    await injector.move(2.0, 2.0)
    assert len(portal.calls) == 1


async def test_a_rate_of_zero_disables_the_ceiling():
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    for i in range(5):
        await injector.move(float(i), 0.0)
    assert len(portal.calls) == 5


async def test_a_refused_coordinate_consumes_no_token():
    # Otherwise a client that sends `NaN` would drain the bucket, and the real
    # moves would no longer pass.
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, max_rate=100.0, max_burst=1.0,
                         clock=clock)
    await injector.move(math.nan, 1.0)
    await injector.move(1.0, 1.0)
    assert len(portal.calls) == 1


@pytest.mark.parametrize("hertz", [60, 120, 144, 240, 360])
async def test_the_default_settings_hold_the_fast_screens(hertz):
    # The page sends at most one move per frame. NONE must fall: it never
    # resends a position it believes sent, so the last move of a gesture,
    # lost, would leave the cursor next to the target. Ten seconds of
    # continuous movement, at every frequency.
    #
    # At the EXACT frequency of the ceiling, the bucket stops filling up and
    # the count becomes exact to the token. That is why the ceiling must stay
    # above the real screens, with margin.
    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, clock=clock)
    frames = hertz * 10
    for i in range(frames):
        await injector.move(float(i % 1000), 0.0)
        clock.t += 1 / hertz
    assert len(portal.calls) == frames


async def test_beyond_the_ceiling_the_bucket_ends_up_biting():
    # The counterpart: at 960 messages per second, the ceiling does its job.
    # That is a client that invents messages, not a screen.
    #
    # The assertion is TIGHT, to ±5. A simple `< 9600` would let `MAX_RATE`
    # double without anything falling, and this ceiling is the only safety
    # rail between the WebSocket and the D-Bus bus.
    from deskrtc.inject import MAX_BURST, MAX_RATE

    portal = FakePortal()
    clock = Clock()
    injector = _injector(portal, clock=clock)
    for i in range(9600):
        await injector.move(float(i % 1000), 0.0)
        clock.t += 1 / 960
    # The bucket full at the start, then the refill during the ten seconds.
    expected = MAX_BURST + MAX_RATE * 10.0
    assert abs(len(portal.calls) - expected) <= 5, (
        len(portal.calls), expected)


async def test_the_absolute_bound_stays_within_screen_reach():
    # It only serves when the size of the stream is unknown. Too large, it
    # bounds nothing any more; too small, it would cut a real screen short.
    from deskrtc.inject import ABSOLUTE_BOUND

    assert 8192 <= ABSOLUTE_BOUND <= 1_000_000


async def test_an_injection_that_drags_on_is_cut(monkeypatch):
    # The BEHAVIOUR: the call is indeed cut, and the breaker takes over. The
    # VALUE of `INJECT_TIMEOUT` is held by the test below — here it is
    # reduced, otherwise the test would last two and a half seconds.
    class SlowPortal:
        def __init__(self):
            self.calls = 0

        async def notify_input(self, member, signature, arguments):
            self.calls += 1
            await asyncio.sleep(3600)

    monkeypatch.setattr(inject_module, "INJECT_TIMEOUT", 0.01)
    portal = SlowPortal()
    injector = Injector(portal, node_id=53, stream=(1920, 1080), page=(1920, 1080),
                        max_rate=0.0)
    start = time.monotonic()
    for _ in range(20):
        await injector.move(1.0, 1.0)
    duration = time.monotonic() - start

    # Five attempts cut by the timeout, then the breaker. The real timeout is
    # patched so that the test does not last two and a half seconds.
    assert portal.calls == 5, portal.calls
    assert duration < 1.0, duration


async def test_a_rejection_is_logged_only_once(caplog):
    # A modified page can send `null` in a loop. The log of the PC must not
    # fill up for that.
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    with caplog.at_level("WARNING"):
        for _ in range(10):
            await injector.move(None, None)
    assert caplog.text.count("invalid pointer coordinates") == 1


async def test_a_giant_integer_is_refused_without_raising():
    # `math.isfinite(10 ** 400)` raises `OverflowError`: the integer is finite
    # in the mathematical sense, but not convertible into a `double`. Without
    # the catch, a single JSON message stopped the video.
    portal = FakePortal()
    await _injector(portal).move(10 ** 400, 0.0)
    assert portal.calls == []


async def test_any_exception_does_not_propagate():
    # A cut D-Bus bus, or a value that dbus_fast refuses to marshal. Without
    # this net, the exception would go through `session.py` and stop the
    # video — whereas a lost move has no consequence.
    portal = FakePortal(fails=OverflowError("too big"))
    injector = _injector(portal, max_rate=0.0)
    await injector.move(1.0, 1.0)
    await injector.move(2.0, 2.0)
    assert len(portal.calls) == 2


async def test_the_cancellation_always_propagates():
    # End of session: the read task is cancelled. The cancellation must go
    # through, otherwise it would be swallowed and the session would not stop.
    portal = FakePortal(fails=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await _injector(portal).move(1.0, 1.0)


async def test_a_portal_failure_does_not_propagate():
    # A lost move has no consequence. Bringing the video session down for that
    # would have one.
    portal = FakePortal(fails=True)
    injector = _injector(portal, max_rate=0.0)
    await injector.move(1.0, 1.0)
    await injector.move(2.0, 2.0)
    assert len(portal.calls) == 2


async def test_the_inject_timeout_stays_short():
    # It bounds the time during which the read loop of the WebSocket stays
    # blocked, `answer` and `ice` included, and it is paid FIVE times before
    # the breaker opens. A call to the portal is counted in milliseconds; one
    # second would already be enormous.
    from deskrtc.inject import INJECT_TIMEOUT, MAX_FAILURES

    assert 0.05 <= INJECT_TIMEOUT <= 1.0
    assert MAX_FAILURES * INJECT_TIMEOUT <= 3.0


async def test_the_breaker_cuts_after_consecutive_failures():
    # `INJECT_TIMEOUT` bounds ONE call, not their sequence. A frozen portal
    # would cost `MAX_FAILURES × INJECT_TIMEOUT` of blocked read loop per
    # cycle, and the cycle would repeat endlessly without the breaker.
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    for _ in range(50):
        await injector.move(1.0, 1.0)
    assert len(portal.calls) == 5, "five attempts, then cooldown"


async def test_the_breaker_closes_again_on_its_own():
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    for _ in range(50):
        await injector.move(1.0, 1.0)
    assert len(portal.calls) == 5

    clock.t += 10.0
    portal.fails = False
    await injector.move(2.0, 2.0)
    assert len(portal.calls) == 6, "the portal back to itself is picked up"

    # A success resets the counter to zero: the next failure starts from five.
    portal.fails = True
    for _ in range(50):
        await injector.move(3.0, 3.0)
    assert len(portal.calls) == 11


async def test_an_isolated_success_does_not_let_the_breaker_arm():
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    for _ in range(4):
        await injector.move(1.0, 1.0)
    portal.fails = False
    await injector.move(2.0, 2.0)       # success: counter at zero
    portal.fails = True
    for _ in range(4):
        await injector.move(3.0, 3.0)
    assert len(portal.calls) == 9, "no cooldown: never five in a row"


async def test_the_cooldown_doubles_on_every_reopening():
    # A constant cooldown keeps a fixed duty cycle: the breaker closes again,
    # spends `MAX_FAILURES × INJECT_TIMEOUT` again blocking the reading of the
    # WebSocket, then reopens. Indefinitely. By doubling, the cost falls to
    # almost nothing in a minute.
    from deskrtc.inject import COOLDOWN_AFTER_FAILURES, MAX_COOLDOWN

    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    cooldowns = []
    expected = []
    following = COOLDOWN_AFTER_FAILURES
    for _ in range(12):
        for _ in range(10):
            await injector.move(1.0, 1.0)
        cooldowns.append(round(injector._cooldown_until - clock.t, 6))
        clock.t += cooldowns[-1] + 0.001    # just after the deadline
        expected.append(following)
        following = min(MAX_COOLDOWN, following * 2)

    assert cooldowns == expected, "doubling, then ceiling"
    assert cooldowns[:4] == [10.0, 20.0, 40.0, 80.0]
    assert cooldowns[-1] == MAX_COOLDOWN, "capped, never infinite"


async def test_a_success_resets_the_cooldown_to_its_starting_value():
    from deskrtc.inject import COOLDOWN_AFTER_FAILURES

    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    for _ in range(2):
        for _ in range(10):
            await injector.move(1.0, 1.0)
        clock.t += 1000.0
    assert injector._next_cooldown > COOLDOWN_AFTER_FAILURES

    portal.fails = False
    await injector.move(1.0, 1.0)
    assert injector._next_cooldown == COOLDOWN_AFTER_FAILURES


async def test_an_unknown_size_still_clamps():
    # "The compositor clamps on its side" is likely, not measured. A hostile
    # client can send 1e308; we do not hand it to the portal.
    from deskrtc.inject import ABSOLUTE_BOUND

    portal = FakePortal()
    injector = _injector(portal, stream=(0, 0), max_rate=0.0)
    await injector.move(1e308, -1e308)
    assert portal.calls[0][2][1:] == [ABSOLUTE_BOUND, -ABSOLUTE_BOUND]


async def test_the_cooldown_does_not_repeat_within_the_minute(caplog):
    # The breaker closes again and reopens as long as the portal is dead.
    # Every reopening would write a line, indefinitely.
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    with caplog.at_level("WARNING"):
        for _ in range(5):
            for _ in range(10):
                await injector.move(1.0, 1.0)
            clock.t += 11.0                    # 55 s: below LOG_INTERVAL
    # The cooldown doubles, so every eleven seconds is not enough to reopen on
    # every round: two reopenings, that is three series of five.
    assert len(portal.calls) > 10, "the breaker does close again"
    assert caplog.text.count("in cooldown") == 1


async def test_a_failure_that_comes_back_later_speaks_again(caplog):
    # A brief failure at the start of the session used up the single line. A
    # permanent failure four hours later then said nothing any more, and the
    # only symptom was a frozen cursor.
    from deskrtc.inject import LOG_INTERVAL

    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    with caplog.at_level("WARNING"):
        await injector.move(1.0, 1.0)
        assert caplog.text.count("cannot inject the pointer") == 1

        clock.t += LOG_INTERVAL + 1
        await injector.move(2.0, 2.0)
    assert caplog.text.count("cannot inject the pointer") == 2


async def test_a_blinking_portal_does_not_flood_the_log(caplog):
    # The breaker requires five CONSECUTIVE failures: one success out of two
    # never arms it. A flag rearmed on every success then wrote one line per
    # failure — measured 1000 lines for 1000 alternations.
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    with caplog.at_level("WARNING"):
        for _ in range(1000):
            portal.fails = True
            await injector.move(1.0, 1.0)
            portal.fails = False
            await injector.move(2.0, 2.0)
            clock.t += 0.01                    # ten seconds in total
    assert caplog.text.count("cannot inject the pointer") == 1


async def test_a_cooldown_that_comes_back_later_speaks_again(caplog):
    portal = FakePortal(fails=True)
    clock = Clock()
    injector = _injector(portal, max_rate=0.0, clock=clock)
    with caplog.at_level("WARNING"):
        for _ in range(10):
            await injector.move(1.0, 1.0)
        assert caplog.text.count("in cooldown") == 1

        clock.t += 1000.0                      # well beyond LOG_INTERVAL
        portal.fails = False
        await injector.move(2.0, 2.0)
        portal.fails = True
        for _ in range(10):
            await injector.move(3.0, 3.0)
    assert caplog.text.count("in cooldown") == 2


async def test_a_failure_is_logged_only_once(caplog):
    # At 60 moves per second, a closed portal would fill the log.
    portal = FakePortal(fails=True)
    injector = _injector(portal, max_rate=0.0)
    with caplog.at_level("WARNING"):
        for _ in range(10):
            await injector.move(1.0, 1.0)
    assert caplog.text.count("cannot inject the pointer") == 1


# --- The buttons ------------------------------------------------------------
#
# A press can be dropped, a release never: a dropped press costs a click that
# did not happen, and the user repeats it. A dropped release costs a desktop
# where everything becomes a selection, in front of nobody.

LEFT, RIGHT, MIDDLE = BUTTONS["left"], BUTTONS["right"], BUTTONS["middle"]


async def test_a_press_moves_the_pointer_then_closes_the_button():
    # In ONE go, and in this order: the position of a click must be the one
    # of the click, not the one of the move that came before.
    portal = FakePortal()
    await _injector(portal).button("left", True, 100.0, 200.0)
    assert portal.calls == [
        ("NotifyPointerMotionAbsolute", "udd", [53, 100.0, 200.0]),
        ("NotifyPointerButton", "iu", [LEFT, 1])]


async def test_a_release_carries_its_own_position_too():
    portal = FakePortal()
    injector = _injector(portal)
    await injector.button("left", True, 100.0, 200.0)
    portal.calls.clear()
    await injector.button("left", False, 300.0, 400.0)
    assert portal.calls == [
        ("NotifyPointerMotionAbsolute", "udd", [53, 300.0, 400.0]),
        ("NotifyPointerButton", "iu", [LEFT, 0])]


async def test_the_three_buttons_carry_the_codes_of_the_kernel():
    # `linux/input-event-codes.h`: BTN_LEFT 0x110, BTN_RIGHT 0x111,
    # BTN_MIDDLE 0x112.
    assert (LEFT, RIGHT, MIDDLE) == (0x110, 0x111, 0x112)
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    for name in ("left", "right", "middle"):
        await injector.button(name, True, 10.0, 10.0)
    assert [c[2] for c in portal.calls if c[0] == "NotifyPointerButton"] == [
        [LEFT, 1], [RIGHT, 1], [MIDDLE, 1]]


async def test_a_name_that_is_not_one_of_the_three_is_refused(caplog):
    """The wire carries a name, never a code.

    An integer taken as it comes would let an authenticated but hostile
    client press ANY code of the evdev space on a real desktop.
    """
    portal = FakePortal()
    injector = _injector(portal)
    with caplog.at_level("WARNING"):
        for name in ("LEFT", "btn_left", "", None, 0x110, True, ["left"]):
            await injector.button(name, True, 10.0, 10.0)
    assert portal.calls == []
    assert "unknown button" in caplog.text


async def test_coordinates_that_are_not_usable_refuse_the_button():
    portal = FakePortal()
    injector = _injector(portal)
    for x, y in [(math.nan, 10.0), (10.0, math.inf), ("10", 10.0),
                 (10 ** 400, 10.0)]:
        await injector.button("left", True, x, y)
    assert portal.calls == []


async def test_the_coordinates_of_a_button_are_converted_and_clamped():
    # Same two spaces as `move`: the page measures in the scaled video.
    portal = FakePortal()
    injector = _injector(portal, stream=(1920, 1200), page=(1920, 1080))
    await injector.button("left", True, 99999.0, 99999.0)
    assert portal.calls[0][2][1:] == [1919.0, 1199.0]


async def test_the_injection_switched_off_refuses_the_buttons():
    portal = FakePortal()
    await _injector(portal, active=False).button("left", True, 10.0, 10.0)
    assert portal.calls == []


# --- A press can be dropped -------------------------------------------------

async def test_a_press_consumes_a_token_and_is_dropped_when_empty(caplog):
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, max_rate=10.0, max_burst=2.0, clock=clock)
    with caplog.at_level("WARNING"):
        for _ in range(5):
            await injector.button("left", True, 10.0, 10.0)
    # Two tokens, so two presses, and the bucket does not fill up: the clock
    # does not move.
    assert len([c for c in portal.calls if c[0] == "NotifyPointerButton"]) == 2
    assert "press dropped" in caplog.text


async def test_a_press_is_dropped_during_a_cooldown():
    clock = Clock()
    portal = FakePortal(fails=True)
    injector = _injector(portal, clock=clock, max_rate=0.0)
    for _ in range(inject_module.MAX_FAILURES):
        await injector.move(10.0, 10.0)
    portal.calls.clear()
    portal.fails = False
    await injector.button("left", True, 10.0, 10.0)
    assert portal.calls == [], "the breaker is open"


async def test_a_press_that_fails_to_move_does_not_close_the_button():
    # The click would land on the widget of before.
    portal = FakePortal(fails=True)
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    assert [c[0] for c in portal.calls] == ["NotifyPointerMotionAbsolute"]


# --- A release is never dropped ---------------------------------------------

async def test_a_release_goes_through_the_cooldown():
    """The dangerous path, and the reason this test exists.

    Five failures open the breaker for 10 s, and it doubles up to 120 s. A
    press that went through, followed by a portal that blinks, would hold the
    button down for two minutes on a portal that has already come back.
    """
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, clock=clock, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)

    portal.fails = True
    for _ in range(inject_module.MAX_FAILURES):
        await injector.move(10.0, 10.0)
    portal.fails = False
    portal.calls.clear()

    await injector.button("left", False, 20.0, 20.0)
    assert portal.calls == [
        ("NotifyPointerMotionAbsolute", "udd", [53, 20.0, 20.0]),
        ("NotifyPointerButton", "iu", [LEFT, 0])], "and its motion too"


async def test_a_failed_release_does_not_lengthen_the_cooldown():
    """A release steps around the breaker, so it must not feed it either.

    Measured before the fix: five failed moves opened the cooldown for 10 s,
    then the two calls of the release re-armed the deadline and doubled the
    backoff twice — 40 s of cooldown instead of 10, and 80 s for the next
    one. Three failed releases opened the breaker on their own, which no
    press ever did: `move` consumes a token and honours the cooldown.
    """
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, clock=clock, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)

    portal.fails = True
    for _ in range(inject_module.MAX_FAILURES):
        await injector.move(10.0, 10.0)
    opened_until = injector._cooldown_until
    next_cooldown = injector._next_cooldown
    failures = injector._failures

    await injector.button("left", False, 20.0, 20.0)
    assert injector._cooldown_until == opened_until, "the deadline stays"
    assert injector._next_cooldown == next_cooldown, "and the backoff too"
    assert injector._failures == failures


async def test_a_failed_release_never_opens_the_breaker_by_itself():
    clock = Clock()
    portal = FakePortal(fails=True)
    injector = _injector(portal, clock=clock, max_rate=0.0)
    # The presses fail too, but they are the ones allowed to count: we build
    # the pressed set with a portal that answers, then break it.
    portal.fails = False
    for name in ("left", "right", "middle"):
        await injector.button(name, True, 10.0, 10.0)
    portal.fails = True

    for name in ("left", "right", "middle"):
        await injector.button(name, False, 10.0, 10.0)
    assert injector._cooldown_until is None
    assert injector._failures == 0


async def test_release_all_does_not_feed_the_breaker_either():
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, clock=clock, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    portal.fails = True
    await injector.release_all()
    assert injector._cooldown_until is None
    assert injector._failures == 0


async def test_a_release_that_succeeds_still_clears_the_tally():
    """A success is real evidence that the portal answers.

    Only the FAILURE of a release is kept out of the tally.
    """
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, clock=clock, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    portal.fails = True
    for _ in range(inject_module.MAX_FAILURES - 1):
        await injector.move(10.0, 10.0)
    assert injector._failures == inject_module.MAX_FAILURES - 1

    portal.fails = False
    await injector.button("left", False, 10.0, 10.0)
    assert injector._failures == 0


async def test_a_release_goes_through_an_empty_bucket():
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, max_rate=10.0, max_burst=1.0, clock=clock)
    await injector.button("left", True, 10.0, 10.0)   # takes the only token
    portal.calls.clear()
    await injector.button("left", False, 10.0, 10.0)
    assert [c[0] for c in portal.calls] == [
        "NotifyPointerMotionAbsolute", "NotifyPointerButton"]


async def test_a_release_leaves_even_if_its_motion_fails():
    """The opposite choice from the press: the button must open.

    A drag that ends in the letterbox, or a portal that blinks exactly there:
    the position may be wrong, a button left down is worse.
    """
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)

    calls = []

    async def motion_fails(member, signature, arguments):
        calls.append((member, signature, arguments))
        if member == "NotifyPointerMotionAbsolute":
            raise PortalError("input-failed")

    portal.notify_input = motion_fails
    await injector.button("left", False, 10.0, 10.0)
    assert [c[0] for c in calls] == [
        "NotifyPointerMotionAbsolute", "NotifyPointerButton"]


async def test_a_release_for_a_button_that_was_not_pressed_is_dropped():
    """The gate that bounds the exemption.

    Without it, a client that floods `press: false` blocks the serial read
    loop at `INJECT_TIMEOUT` per message, around the breaker that exists for
    that exact cost.
    """
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", False, 10.0, 10.0)
    assert portal.calls == []


async def test_the_second_release_of_the_same_press_is_dropped():
    # One press, one exempt release: the exemption is bounded by the presses,
    # and a press consumes a token.
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    await injector.button("left", False, 10.0, 10.0)
    portal.calls.clear()
    await injector.button("left", False, 10.0, 10.0)
    assert portal.calls == []


# --- The release of the end of session --------------------------------------

async def test_release_all_opens_what_is_believed_down():
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    await injector.button("right", True, 10.0, 10.0)
    await injector.button("middle", True, 10.0, 10.0)
    await injector.button("right", False, 10.0, 10.0)
    portal.calls.clear()

    await injector.release_all()
    assert portal.calls == [("NotifyPointerButton", "iu", [LEFT, 0]),
                            ("NotifyPointerButton", "iu", [MIDDLE, 0])]


async def test_release_all_says_nothing_when_nothing_is_down():
    portal = FakePortal()
    await _injector(portal).release_all()
    assert portal.calls == []


async def test_release_all_is_idempotent():
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    await injector.release_all()
    portal.calls.clear()
    await injector.release_all()
    assert portal.calls == []


async def test_release_all_goes_through_the_cooldown_and_the_bucket():
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, max_rate=10.0, max_burst=1.0, clock=clock)
    await injector.button("left", True, 10.0, 10.0)   # the only token

    portal.fails = True
    for _ in range(inject_module.MAX_FAILURES):
        await injector.move(10.0, 10.0)
    portal.fails = False
    portal.calls.clear()

    await injector.release_all()
    assert portal.calls == [("NotifyPointerButton", "iu", [LEFT, 0])]


async def test_release_all_never_raises(caplog):
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    portal.fails = RuntimeError("bus gone")
    with caplog.at_level("WARNING"):
        await injector.release_all()   # must not raise
    # Its own cause, and not the one of the moves: the rate limit of the log
    # is per cause, so a release that fails must not silence a move that
    # fails, nor the other way round.
    assert "cannot release the button, it stays down" in caplog.text


async def test_a_press_that_times_out_is_still_remembered():
    """`wait_for` cancels the WAIT, not the message already on the bus.

    Recorded after the success, that button would be physically down and
    absent from the set, so invisible to the release of the end of session.
    """
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)

    async def too_slow(member, signature, arguments):
        portal.calls.append((member, signature, arguments))
        if member == "NotifyPointerButton":
            await asyncio.sleep(inject_module.INJECT_TIMEOUT * 4)

    portal.notify_input = too_slow
    await injector.button("left", True, 10.0, 10.0)

    portal.notify_input = FakePortal.notify_input.__get__(portal)
    portal.calls.clear()
    await injector.release_all()
    assert portal.calls == [("NotifyPointerButton", "iu", [LEFT, 0])]


async def test_a_button_never_raises():
    portal = FakePortal(fails=RuntimeError("bus gone"))
    await _injector(portal).button("left", True, 10.0, 10.0)


async def test_a_cancellation_of_a_button_propagates():
    # Same contract as `move`: the end of the session must be able to
    # interrupt a send in progress.
    class Cancels:
        async def notify_input(self, member, signature, arguments):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _injector(Cancels()).button("left", True, 10.0, 10.0)


# --- The scroll -------------------------------------------------------------
#
# The unit and the two signs were MEASURED on 2026-09-12 with
# `.local/probes/probe_pointer_axis.py`, reading the `wheel` event inside Chrome.
# These tests pin the measurement, one sign each: it reads like a typo and it
# is not.


def _axis(portal):
    """The axis of the last `NotifyPointerAxis` call."""
    return [c[2] for c in portal.calls if c[0] == "NotifyPointerAxis"][-1]


async def test_a_scroll_moves_the_pointer_then_sends_the_axis():
    # In ONE go, and in this order: the wheel goes to the surface under the
    # pointer, so the position must be right before the axis leaves.
    portal = FakePortal()
    await _injector(portal).scroll(0.0, 120.0, 100.0, 200.0)
    assert [c[0] for c in portal.calls] == ["NotifyPointerMotionAbsolute",
                                            "NotifyPointerAxis"]
    assert portal.calls[0][2] == [53, 100.0, 200.0]


async def test_the_unit_of_the_axis_is_twelve_pixels_of_content():
    """Measured: `dy=1` gives `deltaY=-12` in the client, `dy=10` gives -120.

    So a travel of 120 pixels of content is ten axis units, which is exactly
    one notch of a wheel.
    """
    portal = FakePortal()
    await _injector(portal).scroll(0.0, 120.0, 10.0, 10.0)
    assert PIXELS_PER_AXIS_UNIT == 12.0
    assert _axis(portal) == [0.0, 10.0]


async def test_the_vertical_is_not_inverted():
    # A travel of the content that goes DOWN is positive, in the convention
    # of a screen, and it leaves as it is: the portal inverts the vertical on
    # its way to `wl_pointer`, so the two inversions cancel.
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.scroll(0.0, 120.0, 10.0, 10.0)
    assert _axis(portal)[1] > 0
    await injector.scroll(0.0, -120.0, 10.0, 10.0)
    assert _axis(portal)[1] < 0
    assert AXIS_SIGN_Y == 1.0


async def test_the_horizontal_IS_inverted():
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.scroll(120.0, 0.0, 10.0, 10.0)
    assert _axis(portal)[0] < 0
    await injector.scroll(-120.0, 0.0, 10.0, 10.0)
    assert _axis(portal)[0] > 0
    assert AXIS_SIGN_X == -1.0


async def test_a_travel_is_converted_WITHOUT_the_margin():
    """A delta is not a point.

    On a 1920×1200 desktop scaled to 1920×1080, `factor` is 0.9 and the
    margin is 96 px. A point needs that margin removed before dividing; a
    travel must only be divided, or every scroll would carry a constant
    offset of 106 px.
    """
    portal = FakePortal()
    injector = _injector(portal, stream=(1920, 1200), page=(1920, 1080),
                         max_rate=0.0)
    await injector.scroll(0.0, 90.0, 10.0, 10.0)
    # 90 / 0.9 = 100 pixels of the stream, so 100 / 12 axis units.
    assert _axis(portal)[1] == pytest.approx(100.0 / 12.0)

    # The HORIZONTAL is the one that proves it here: this geometry puts the
    # bands on the sides, so `margin_x` is 96 and `margin_y` is zero. A
    # travel that had the margin removed would come out as (90 − 96) / 0.9,
    # so −6.7 instead of 100 — the wrong size AND the wrong direction.
    await injector.scroll(90.0, 0.0, 10.0, 10.0)
    assert _axis(portal)[0] == pytest.approx(-100.0 / 12.0)


async def test_a_scroll_is_bounded_symmetrically():
    """`_clamp` must never touch a delta: it would zero every negative one.

    The bound is `±size` when the size is known, so a hostile client cannot
    ask the compositor for a scroll of `1e300`, and a legitimate scroll up
    keeps its sign.
    """
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.scroll(0.0, 1e300, 10.0, 10.0)
    assert _axis(portal)[1] == pytest.approx(1080.0 / 12.0)
    await injector.scroll(0.0, -1e300, 10.0, 10.0)
    assert _axis(portal)[1] == pytest.approx(-1080.0 / 12.0)
    await injector.scroll(-1e300, 0.0, 10.0, 10.0)
    # The horizontal is bounded to the width, and inverted.
    assert _axis(portal)[0] == pytest.approx(1920.0 / 12.0)


async def test_a_scroll_stays_symmetric_when_the_size_is_unknown():
    """The second branch of the bound is not decoration.

    `portal._stream_size` returns `(0, 0)` when the portal announces no
    usable size. A bound written `±size` alone would turn every scroll into
    exactly zero in that mode, silently, while the pointer kept working.
    """
    portal = FakePortal()
    injector = _injector(portal, stream=(0, 0), page=(1920, 1080),
                         max_rate=0.0)
    await injector.scroll(0.0, -500.0, 10.0, 10.0)
    assert _axis(portal)[1] == pytest.approx(-500.0 / 12.0)


async def test_coordinates_or_travels_that_are_not_usable_refuse_the_scroll():
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    for arguments in [(math.nan, 1.0, 1.0, 1.0), (1.0, math.inf, 1.0, 1.0),
                      (1.0, 1.0, "1", 1.0), (1.0, 1.0, 1.0, 10 ** 400),
                      (True, 1.0, 1.0, 1.0)]:
        await injector.scroll(*arguments)
    assert portal.calls == []


async def test_a_scroll_is_dropped_by_an_empty_bucket():
    # Droppable, like a move and unlike a release: a lost scroll costs a few
    # pixels of travel, and the page repairs what IT refused to send.
    clock = Clock()
    portal = FakePortal()
    injector = _injector(portal, max_rate=10.0, max_burst=2.0, clock=clock)
    for _ in range(5):
        await injector.scroll(0.0, 10.0, 10.0, 10.0)
    assert len([c for c in portal.calls if c[0] == "NotifyPointerAxis"]) == 2


async def test_a_scroll_is_dropped_during_a_cooldown():
    clock = Clock()
    portal = FakePortal(fails=True)
    injector = _injector(portal, clock=clock, max_rate=0.0)
    for _ in range(inject_module.MAX_FAILURES):
        await injector.move(10.0, 10.0)
    portal.fails = False
    portal.calls.clear()
    await injector.scroll(0.0, 10.0, 10.0, 10.0)
    assert portal.calls == [], "the breaker is open"


async def test_a_scroll_whose_motion_fails_sends_no_axis():
    # The scroll would land on the widget of before.
    portal = FakePortal(fails=True)
    await _injector(portal, max_rate=0.0).scroll(0.0, 10.0, 10.0, 10.0)
    assert [c[0] for c in portal.calls] == ["NotifyPointerMotionAbsolute"]


async def test_the_injection_switched_off_refuses_the_scroll():
    portal = FakePortal()
    await _injector(portal, active=False).scroll(0.0, 10.0, 10.0, 10.0)
    assert portal.calls == []


async def test_a_scroll_never_raises():
    portal = FakePortal(fails=RuntimeError("bus gone"))
    await _injector(portal).scroll(0.0, 10.0, 10.0, 10.0)


async def test_a_cancellation_of_a_scroll_propagates():
    class Cancels:
        async def notify_input(self, member, signature, arguments):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _injector(Cancels()).scroll(0.0, 10.0, 10.0, 10.0)


# --- The keyboard: text by keysym, chords by keycode (24) --------------------

def _keysyms(portal):
    """`[(keysym, state), ...]` of the keysym calls, in order."""
    return [(a[2][0], a[2][1]) for a in portal.calls
            if a[0] == "NotifyKeyboardKeysym"]


def _codes(portal):
    """`[(evdev, state), ...]` of the keycode calls, in order."""
    return [(a[2][0], a[2][1]) for a in portal.calls
            if a[0] == "NotifyKeyboardKeycode"]


async def test_a_text_sends_one_press_and_one_release_per_keysym():
    # A key left down would not lose a character, it would fill the field
    # with it: a held key repeats every 40 ms (24.1).
    portal = FakePortal()
    sent, dropped, reason = await _injector(portal).type_text("ab")
    assert (sent, dropped, reason) == (2, 0, None)
    assert _keysyms(portal) == [(0x61, 1), (0x61, 0), (0x62, 1), (0x62, 0)]


async def test_a_dead_key_pair_goes_as_two_taps_and_not_nested():
    # `dead_grave` down and up, THEN `a` down and up. The nested shape — the
    # dead key held while the base is tapped — was never measured.
    portal = FakePortal()
    sent, dropped, reason = await _injector(portal).type_text("à")
    assert (sent, dropped, reason) == (1, 0, None)
    assert _keysyms(portal) == [(0xFE50, 1), (0xFE50, 0), (0x61, 1), (0x61, 0)]


async def test_a_character_no_rule_carries_is_counted_and_sends_nothing():
    portal = FakePortal()
    sent, dropped, reason = await _injector(portal).type_text("a\U0001F600b")
    assert (sent, dropped, reason) == (2, 1, None)
    assert len(_keysyms(portal)) == 4


async def test_a_newline_is_return():
    portal = FakePortal()
    await _injector(portal).type_text("\n")
    assert _keysyms(portal) == [(0xFF0D, 1), (0xFF0D, 0)]


async def test_a_text_costs_one_token_whatever_its_length():
    # A paste is one gesture of the user. Metering it per character would cut
    # a word in half, and a dead key from its base.
    portal = FakePortal()
    injector = _injector(portal, max_rate=1.0, max_burst=1.0)
    first = await injector.type_text("hello world")
    second = await injector.type_text("again")
    assert first[0] == 11
    assert second == (0, 5, "too-fast")


async def test_an_inactive_injector_says_so_instead_of_lying():
    # `DESKRTC_INPUT=0` returns at once and counts no failure. Without a
    # reason of its own, a text that injected nothing would be reported as a
    # complete success.
    portal = FakePortal()
    sent, dropped, reason = await _injector(portal, active=False).type_text("ab")
    assert (sent, dropped, reason) == (0, 2, "off")
    assert portal.calls == []


async def test_a_base_that_fails_closes_the_composition_with_a_space():
    # The dead key is in, so the client is composing and would swallow the
    # next thing typed. A space completes `<dead_X> <space>` and lands one
    # visible character.
    class Flaky(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            # The base of the pair, `a` pressed, is the third call.
            if len([c for c in self.calls if c[0] == "NotifyKeyboardKeysym"]) == 3:
                raise PortalError("input-failed")

    portal = Flaky()
    sent, dropped, reason = await _injector(portal).type_text("à")
    assert (sent, dropped) == (0, 1)
    assert _keysyms(portal) == [(0xFE50, 1), (0xFE50, 0), (0x61, 1), (0x61, 0),
                                (0x20, 1), (0x20, 0)]


async def test_a_text_whose_presses_fail_keeps_nothing_down():
    # The presses are refused, the releases go through. Nothing is held, so
    # the teardown finds nothing — and, unlike a chord, the text goes on.
    class NoPress(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments[1] == 1:
                raise PortalError("input-failed")

    portal = NoPress()
    injector = _injector(portal)
    sent, dropped, _ = await injector.type_text("abc")
    assert (sent, dropped) == (0, 3)
    portal.calls.clear()
    await injector.release_all()
    assert portal.calls == []


async def test_the_breaker_stops_a_text_at_a_unit_boundary():
    # Five failures in a row open it. What is left is counted, and the reason
    # says the PC refused.
    portal = FakePortal(fails=True)
    injector = _injector(portal, max_rate=0.0)
    sent, dropped, reason = await injector.type_text("abcdefgh")
    assert sent == 0
    assert dropped == 8
    assert reason == "unavailable"
    # It stopped: it did not try all eight.
    assert len(_keysyms(portal)) < 16


# --- Chords ------------------------------------------------------------------

async def test_a_chord_presses_then_releases_in_reverse():
    portal = FakePortal()
    sent, dropped, reason = await _injector(portal).chord([29], 46)
    assert (sent, dropped, reason) == (1, 0, None)
    assert _codes(portal) == [(29, 1), (46, 1), (46, 0), (29, 0)]


async def test_a_chord_with_no_modifier_is_a_bare_key():
    portal = FakePortal()
    await _injector(portal).chord([], 1)
    assert _codes(portal) == [(1, 1), (1, 0)]


async def test_a_failed_press_stops_the_chord_and_releases_what_is_down():
    # A `ctrl` that failed and a `z` that went through sends a bare `z` into
    # the document the user was undoing. The first refusal ends it.
    class Flaky(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments == [29, 1]:
                raise PortalError("input-failed")

    portal = Flaky()
    sent, dropped, reason = await _injector(portal).chord([29], 44)
    assert (sent, dropped) == (0, 1)
    # 44 was never pressed, and 29 is released although its press failed: it
    # is in the record, and the portal may well have carried it out.
    assert _codes(portal) == [(29, 1), (29, 0)]


async def test_a_chord_keeps_nothing_down_after_a_failure():
    class Flaky(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments == [46, 1]:
                raise PortalError("input-failed")

    portal = Flaky()
    injector = _injector(portal)
    await injector.chord([29, 42], 46)
    portal.calls.clear()
    await injector.release_all()
    assert portal.calls == []


async def test_a_chord_costs_one_token_not_one_per_key():
    portal = FakePortal()
    injector = _injector(portal, max_rate=1.0, max_burst=1.0)
    assert (await injector.chord([29, 42, 56, 125], 46))[0] == 1
    assert await injector.chord([], 1) == (0, 1, "too-fast")


async def test_an_inactive_injector_refuses_a_chord_too():
    portal = FakePortal()
    assert await _injector(portal, active=False).chord([29], 46) == (0, 1, "off")
    assert portal.calls == []


# --- The record, and what the teardown finds ---------------------------------

async def test_release_all_opens_a_key_left_down_by_a_cancellation():
    # The failure this whole record exists to close. `_read` handles a message
    # inline and `_loop` cancels it, so a `SIGTERM` between a press and its
    # release leaves a key down — and a held key repeats every 40 ms.
    portal = FakePortal()
    injector = _injector(portal)
    injector._keysyms.add(0x61)
    injector._codes.add(29)
    await injector.release_all()
    assert _keysyms(portal) == [(0x61, 0)]
    assert _codes(portal) == [(29, 0)]


async def test_the_two_records_never_confuse_a_keysym_with_a_code():
    # 97 is `a` as a keysym and `KEY_RIGHTCTRL` as an evdev code. One set of
    # integers would release the wrong one and leave the other down.
    portal = FakePortal()
    injector = _injector(portal)
    injector._keysyms.add(97)
    injector._codes.add(97)
    await injector.release_all()
    assert _keysyms(portal) == [(97, 0)]
    assert _codes(portal) == [(97, 0)]


async def test_release_all_still_opens_the_mouse_buttons():
    portal = FakePortal()
    injector = _injector(portal)
    injector._pressed.add(BUTTONS["left"])
    injector._keysyms.add(0x61)
    await injector.release_all()
    assert [a[0] for a in portal.calls] == ["NotifyPointerButton",
                                            "NotifyKeyboardKeysym"]


async def test_a_key_pressed_then_cancelled_stays_in_the_record():
    # THE failure the record exists to close. `_read` handles a message inline
    # and `_loop` cancels it, so a `SIGTERM` can land between the press and the
    # release. A key recorded only on success would be down, invisible, and
    # repeating every 40 ms.
    class Cut(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            raise asyncio.CancelledError

    portal = Cut()
    injector = _injector(portal)
    with pytest.raises(asyncio.CancelledError):
        await injector.type_text("a")
    assert injector._keysyms == {0x61}


async def test_a_release_that_fails_leaves_the_key_in_the_record():
    # Forgetting before the release went through would reopen the same hole.
    class NoRelease(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments[1] == 0:
                raise PortalError("input-failed")

    portal = NoRelease()
    injector = _injector(portal)
    await injector.type_text("a")
    assert injector._keysyms == {0x61}
    portal.calls.clear()
    portal.fails = False
    await injector.release_all()
    assert _keysyms(portal) == [(0x61, 0)]


async def test_a_chord_whose_release_fails_leaves_the_code_in_the_record():
    class NoRelease(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments[1] == 0:
                raise PortalError("input-failed")

    injector = _injector(NoRelease())
    await injector.chord([29], 46)
    assert injector._codes == {29, 46}


async def test_a_long_text_really_sends_every_character_on_one_token():
    # The token is taken once, before the loop. A token per unit would send
    # nothing past the burst while still counting the characters as sent.
    # `max_rate=0.0` would switch the ceiling OFF, which proves nothing. One
    # token per second and a burst of one: the text takes it, and there is
    # none left for anything inside the loop.
    portal = FakePortal()
    injector = _injector(portal, max_rate=1.0, max_burst=1.0)
    sent, dropped, reason = await injector.type_text("abcdefghij")
    assert (sent, dropped, reason) == (10, 0, None)
    assert len(_keysyms(portal)) == 20


async def test_a_dead_key_whose_release_fails_still_gets_its_base():
    # The defect the first version had. `_tap` reported one boolean for two
    # questions, so a failed RELEASE of the dead key looked like "it never
    # arrived": the base was skipped, the composition stayed open, and the
    # next character of the text went into it and was eaten.
    class NoDeadRelease(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments == [0xFE50, 0]:
                raise PortalError("input-failed")

    portal = NoDeadRelease()
    injector = _injector(portal)
    await injector.type_text("àb")
    sent = _keysyms(portal)
    # The base of the pair went out, so the composition closed on it...
    assert (0x61, 1) in sent
    # ...and no space was added, because the base did arrive.
    assert (0x20, 1) not in sent
    # The `b` follows, outside any composition.
    assert sent[-2:] == [(0x62, 1), (0x62, 0)]
    # The dead key is left down as far as anybody knows, so the teardown
    # will open it.
    assert injector._keysyms == {0xFE50}


async def test_a_dead_key_that_never_arrives_closes_nothing():
    # Nothing was opened, so there is nothing to close: sending a space would
    # drop a character the user never asked for.
    class NoDeadPress(FakePortal):
        async def notify_input(self, member, signature, arguments):
            self.calls.append((member, signature, arguments))
            if arguments == [0xFE50, 1]:
                raise PortalError("input-failed")

    portal = NoDeadPress()
    sent, dropped, _ = await _injector(portal).type_text("à")
    assert (sent, dropped) == (0, 1)
    assert (0x20, 1) not in _keysyms(portal)
    assert (0x61, 1) not in _keysyms(portal)


async def test_a_key_left_down_is_not_reported_as_a_mouse_button(caplog):
    """**What stays down is named**, and the two have their own throttle.

    A key left down repeats every 40 ms (24.1); a mouse button left down
    turns the desktop into a selection tool (21.6). One sentence said
    "button" for both, and one `_log_once` cause was shared — so a mouse
    release that failed in the last minute silenced the key line completely,
    on the very path 24.9 exists to report.
    """
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    portal.fails = RuntimeError("bus gone")
    with caplog.at_level("WARNING"):
        await injector.type_text("a")
    assert "cannot release the key, it stays down" in caplog.text
    assert "button" not in caplog.text


async def test_a_failed_mouse_release_does_not_silence_a_failed_key(caplog):
    portal = FakePortal()
    injector = _injector(portal, max_rate=0.0)
    await injector.button("left", True, 10.0, 10.0)
    portal.fails = RuntimeError("bus gone")
    with caplog.at_level("WARNING"):
        # The mouse first: it takes the deadline of its own cause.
        await injector.button("left", False, 10.0, 10.0)
        caplog.clear()
        # Then the key, within the same minute. It must still be heard.
        await injector.type_text("a")
    assert "cannot release the key, it stays down" in caplog.text
