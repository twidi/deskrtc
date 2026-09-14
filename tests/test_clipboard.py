"""The clipboard of the PC, read through Klipper (28).

No D-Bus here: the bus is a fake, and what these tests pin is everything
around the call — the caps, the reasons, the one connection kept between two
presses, and the rule that the CONTENT never reaches a log record.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

from deskrtc import clipboard
from deskrtc.clipboard import MAX_CLIPBOARD, Clipboard

pytestmark = pytest.mark.asyncio


class FakeReply:
    def __init__(self, body, error=None):
        from dbus_fast import MessageType
        self.body = body
        self.message_type = (MessageType.ERROR if error
                             else MessageType.METHOD_RETURN)
        self.error_name = error


class FakeBus:
    """Answers `call()` with whatever the test put in it."""

    def __init__(self, answers=None):
        self.answers = list(answers or [])
        self.calls = []
        self.disconnected = 0

    async def call(self, message):
        self.calls.append(message)
        answer = self.answers.pop(0) if self.answers else FakeReply([""])
        if isinstance(answer, Exception):
            raise answer
        return answer

    def disconnect(self):
        self.disconnected += 1


class Tick:
    """A clock the test owns.

    It moves a whole second every time it is read, so an ordinary sequence of
    reads never meets `MIN_INTERVAL`. `freeze()` stops it, which is how the
    rate limit is tested on purpose rather than by accident.
    """

    def __init__(self):
        self.now = 1000.0
        self.moving = True

    def __call__(self):
        if self.moving:
            self.now += 1.0
        return self.now

    def freeze(self):
        self.moving = False


def board(answers=None, buses=None, clock=None):
    """A `Clipboard` whose bus is a fake, and the list of buses it opened."""
    opened = []

    async def factory():
        # **It yields**, like a real connection does. Without that, two reads
        # started together would never interleave here and the lock they need
        # would look useless.
        await asyncio.sleep(0)
        bus = (buses.pop(0) if buses else FakeBus(answers))
        opened.append(bus)
        return bus

    board = Clipboard(bus_factory=factory, clock=clock or Tick())
    return board, opened


async def test_it_reads_what_klipper_answers():
    board_, opened = board([FakeReply(["uptime -p"])])
    assert await board_.read() == ("uptime -p", None)
    # The right service, path, interface and member, or it reads something
    # else entirely.
    message = opened[0].calls[0]
    assert message.destination == clipboard.SERVICE
    assert message.path == clipboard.PATH
    assert message.interface == clipboard.INTERFACE
    assert message.member == clipboard.MEMBER


async def test_an_empty_clipboard_says_so():
    # Not an error, and not an empty success either: the page has a sentence
    # of its own for it, because "nothing happened" is what a user reads when
    # a button does nothing.
    board_, _ = board([FakeReply([""])])
    assert await board_.read() == ("", "empty")


async def test_a_clipboard_over_the_cap_sends_nothing():
    # **Nothing, and not a truncated half.** A command cut in the middle and
    # pasted into a terminal is worse than no command at all.
    board_, _ = board([FakeReply(["x" * (MAX_CLIPBOARD + 1)])])
    assert await board_.read() == ("", "too-long")
    # The cap is on the length, not on the count of bytes: one under passes.
    board_, _ = board([FakeReply(["y" * MAX_CLIPBOARD])])
    text, reason = await board_.read()
    assert reason is None and len(text) == MAX_CLIPBOARD


async def test_an_error_from_klipper_is_unavailable():
    board_, _ = board([FakeReply([], error="org.freedesktop.DBus.Error.NoReply")])
    assert await board_.read() == ("", "unavailable")


async def test_no_bus_at_all_is_unavailable():
    async def factory():
        raise OSError("no session bus")

    board_ = Clipboard(bus_factory=factory, clock=Tick())
    assert await board_.read() == ("", "unavailable")


async def test_an_answer_that_is_not_a_string_is_unavailable():
    board_, _ = board([FakeReply([42])])
    assert await board_.read() == ("", "unavailable")


async def test_a_klipper_that_never_answers_does_not_hold_the_session(
        monkeypatch):
    # The read loop of the session is serial: a call that never returns would
    # take the pointer and the keyboard down with it.
    monkeypatch.setattr(clipboard, "TIMEOUT", 0.01)

    class Silent(FakeBus):
        async def call(self, message):
            await asyncio.sleep(10)

    board_, _ = board(buses=[Silent()])
    assert await board_.read() == ("", "unavailable")


async def test_the_bus_is_opened_once_and_kept():
    # Opening one costs a round trip, and this is a button a hand can press
    # twice in a second.
    board_, opened = board([FakeReply(["a"]), FakeReply(["b"])])
    assert await board_.read() == ("a", None)
    assert await board_.read() == ("b", None)
    assert len(opened) == 1


async def test_a_failed_read_drops_the_bus():
    # Plasma restarts and the connection goes with it. Keeping a dead bus
    # would turn one failure into every failure that follows.
    first = FakeBus([RuntimeError("gone")])
    second = FakeBus([FakeReply(["back"])])
    board_, opened = board(buses=[first, second])
    assert await board_.read() == ("", "unavailable")
    assert await board_.read() == ("back", None)
    assert len(opened) == 2


async def test_two_presses_at_once_open_one_bus():
    started = asyncio.Event()
    release = asyncio.Event()

    class Slow(FakeBus):
        async def call(self, message):
            started.set()
            await release.wait()
            return FakeReply(["done"])

    board_, opened = board(buses=[Slow(), FakeBus([FakeReply(["done"])])])
    first = asyncio.create_task(board_.read())
    second = asyncio.create_task(board_.read())
    await started.wait()
    release.set()
    assert await first == ("done", None)
    assert await second == ("done", None)
    assert len(opened) == 1


async def test_the_content_never_reaches_a_log_record(caplog):
    # **A clipboard holds passwords.** The length is the only thing worth
    # writing down, and it is the only thing that must be.
    secret = "hunter2-and-the-rest-of-the-secret"
    board_, _ = board([FakeReply([secret])])
    with caplog.at_level(logging.DEBUG, logger="deskrtc.clipboard"):
        await board_.read()
    written = "\n".join(record.getMessage() for record in caplog.records)
    assert secret not in written
    assert str(len(secret)) in written


async def test_closing_without_a_bus_breaks_nothing():
    board_, opened = board()
    await board_.close()
    assert opened == []


async def test_closing_drops_the_connection():
    board_, opened = board([FakeReply(["a"])])
    await board_.read()
    await board_.close()
    assert opened[0].disconnected == 1
    # And a second close is not an error either.
    await board_.close()
    assert opened[0].disconnected == 1


# --- The rate limit, and the connection that must really close ---------------

async def test_a_second_read_too_soon_is_refused():
    # **The only client message that does real work with no token bucket**,
    # until this. Every other one has had one since 21, and an authenticated
    # hostile client would otherwise drive one D-Bus round trip per message,
    # at socket speed.
    clock = Tick()
    board_, opened = board([FakeReply(["a"]), FakeReply(["b"])], clock=clock)
    assert await board_.read() == ("a", None)
    clock.freeze()
    assert await board_.read() == ("", "too-fast")
    # And nothing reached the bus for it.
    assert len(opened[0].calls) == 1


async def test_the_interval_lets_a_hand_through():
    clock = Tick()
    board_, _ = board([FakeReply(["a"]), FakeReply(["b"])], clock=clock)
    assert await board_.read() == ("a", None)
    clock.now += clipboard.MIN_INTERVAL
    assert await board_.read() == ("b", None)


async def test_a_failed_read_really_closes_the_connection():
    # **`self._bus = None` alone is a leak**, and a leak on the one path a
    # client can drive: `dbus_fast` registers a reader on the event loop, and
    # that closure holds the bus. Nothing collects it. The old test never
    # read its own `disconnected` counter, so it could not tell the leaking
    # code from the correct one.
    first = FakeBus([RuntimeError("gone")])
    second = FakeBus([FakeReply(["back"])])
    board_, opened = board(buses=[first, second])
    assert await board_.read() == ("", "unavailable")
    assert first.disconnected == 1, "the connection was dropped, not closed"
    assert await board_.read() == ("back", None)
    assert len(opened) == 2


async def test_a_timeout_closes_the_connection_too(monkeypatch):
    # The call is still on that bus when the wait gives up. A fresh one for
    # the next press, and the old one really closed.
    monkeypatch.setattr(clipboard, "TIMEOUT", 0.01)

    class Silent(FakeBus):
        async def call(self, message):
            await asyncio.sleep(10)

    silent = Silent()
    board_, _ = board(buses=[silent, FakeBus([FakeReply(["ok"])])])
    assert await board_.read() == ("", "unavailable")
    assert silent.disconnected == 1


async def test_a_failure_that_repeats_writes_one_line_a_minute(caplog):
    # A path fed by the client cannot write a line per message. The same rule
    # as `inject.py`, and the count of what was hidden goes with the next
    # line.
    clock = Tick()
    # Five: four inside the minute, and the fifth after it, which is the one
    # that has to say what the other three were.
    buses = [FakeBus([RuntimeError("gone")]) for _ in range(5)]
    board_, _ = board(buses=buses, clock=clock)
    with caplog.at_level(logging.WARNING, logger="deskrtc.clipboard"):
        for _ in range(4):
            await board_.read()
    lines = [r.getMessage() for r in caplog.records
             if "unavailable" in r.getMessage()]
    assert len(lines) == 1, lines
    # And the next one, a minute later, says what it hid.
    clock.now += clipboard.LOG_INTERVAL
    with caplog.at_level(logging.WARNING, logger="deskrtc.clipboard"):
        await board_.read()
    assert any("3 more since the last line" in r.getMessage()
               for r in caplog.records)
