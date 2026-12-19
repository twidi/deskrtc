import asyncio
import gc
import pathlib

import pytest

from deskrtc.capture import CaptureError
from deskrtc.auth import hash_password
from deskrtc import keys as keys_module
from deskrtc.config import Config
from deskrtc.portal import PortalError, ScreenCastStream
from deskrtc.session import Session
from deskrtc.turn import IceConfig

# scrypt digest of a test password. `Config` requires a well-formed digest;
# these tests never check a password.
DIGEST = hash_password("test-password")


ICE = IceConfig(stun_uri="stun://1.2.3.4:3478", turn_uris=["turn://u:c@h:3478"],
                browser_servers=[{"urls": ["stun:h:3478"]}])


def conf(**overrides):
    base = dict(
        host="127.0.0.1", port=8080, max_height=1080, max_fps=15,
        bitrate=4000, encoder="x264", qp=30, repeat_ms=250, portal_timeout=60.0,
        turn_timeout=5.0, ice_fail_delay=0.2, token_path=pathlib.Path("/tmp/tk"),
        token_path_screen=pathlib.Path("/tmp/tk-screen"),
        stun_host="s", stun_port=3478, stun_ip="1.2.3.4",
        cf_turn_key_id="", cf_turn_api_token="", default_ipv4="192.0.2.10",
        password_hash=DIGEST, session_hours=8.0, wake_screen=True,
        allow_input=True)
    base.update(overrides)
    return Config(**base)


class FakeWs:
    def __init__(self, incoming=(), keep_open=False):
        self.closed = False
        self.sent = []
        self._incoming = list(incoming)
        self._closed_event = asyncio.Event()
        self._keep_open = keep_open

    async def send_json(self, msg):
        self.sent.append(msg)

    async def close(self):
        self.closed = True
        self._closed_event.set()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._incoming:
            return self._incoming.pop(0)
        if self._keep_open:
            # A real WebSocket only runs out at the close. Without this,
            # Session.run() would return before the test could act.
            await self._closed_event.wait()
        raise StopAsyncIteration

    def types(self):
        return [m["type"] for m in self.sent]


class FakeMessage:
    def __init__(self, payload):
        from aiohttp import WSMsgType
        self.type = WSMsgType.TEXT
        self._payload = payload

    def json(self):
        return self._payload


class FakePortal:
    #: Size of the screen the portal hands over. A test changes it to check
    #: the video follows it (30).
    stream_size = (1920, 1080)

    def __init__(self, config, exception=None, trace=None):
        self.exception = exception
        self.closed = False
        # `trace` records the order of the steps: the wake and the inhibition
        # must precede the capture, and the release must precede the close.
        self.trace = [] if trace is None else trace

    async def open_screencast(self):
        self.trace.append("portal")
        if self.exception:
            raise self.exception
        return ScreenCastStream(fd=7, node_id=42,
                                width=FakePortal.stream_size[0],
                                height=FakePortal.stream_size[1])

    async def close(self):
        self.closed = True
        self.trace.append("portal.close")


class FakeWake:
    """Replaces `screen.wake_screen`. Launches no subprocess."""

    def __init__(self, trace=None, result=True):
        self.trace = [] if trace is None else trace
        self.result = result
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        self.trace.append("wake")
        return self.result


class FakeInhibitor:
    """Replaces `screen.SleepInhibitor`. Opens no DBus bus."""

    instances = []

    def __init__(self, trace=None, result=True):
        self.trace = [] if trace is None else trace
        self.result = result
        self.reasons = []
        self.releases = 0
        FakeInhibitor.instances.append(self)

    async def inhibit(self, reason="DeskRTC session active"):
        self.reasons.append(reason)
        self.trace.append("inhibit")
        return self.result

    async def release(self):
        self.releases += 1
        self.trace.append("release")


class FakeSender:
    instances = []
    #: Shared with the portal, the inhibitor and the injector when the test
    #: gives one: the order of the teardown is what several tests read.
    trace = None

    def __init__(self, config, ice, fd=None, node_id=None, source="pipewiresrc",
                 size=None):
        # The size the session computed from the stream and the ceiling (30):
        # a test reads it to check the pipeline is told the same thing as the
        # injector.
        self.size = size
        self.stopped = False
        self.answer = None
        self.candidates = []
        self.start_failure = None
        self.on_ice_candidate = self.on_state_change = self.on_error = None
        # Every profile applied live, as `(kbps, fps)`.
        self.profiles = []
        FakeSender.instances.append(self)

    async def start(self):
        if self.start_failure:
            raise self.start_failure

    async def create_offer(self):
        return "v=0\r\na=sendonly\r\n"

    async def set_answer(self, sdp):
        self.answer = sdp

    async def add_ice(self, candidate, mline):
        self.candidates.append((candidate, mline))

    def apply_profile(self, kbps, fps):
        self.profiles.append((kbps, fps))

    async def stop(self):
        self.stopped = True
        if FakeSender.trace is not None:
            FakeSender.trace.append("sender.stop")


class FakeInjector:
    """Replaces `inject.Injector`. Calls no portal."""

    instances = []

    def __init__(self, portal, node_id, stream, page, *, active=True,
                 trace=None):
        self.portal = portal
        self.node_id = node_id
        self.stream = tuple(stream)
        self.page = tuple(page)
        self.active = active
        self.moves = []
        self.buttons = []
        self.scrolls = []
        self.texts = []
        self.chords = []
        self.released = 0
        # Shared with the portal and the inhibitor: the order of the cleanups
        # is what the tests of the teardown read.
        self.trace = [] if trace is None else trace
        FakeInjector.instances.append(self)

    async def move(self, x, y):
        self.moves.append((x, y))

    async def button(self, name, press, x, y):
        self.buttons.append((name, press, x, y))

    async def scroll(self, dx, dy, x, y):
        self.scrolls.append((dx, dy, x, y))

    async def release_all(self):
        self.released += 1
        self.trace.append("release_all")

    #: What `type_text` and `chord` answer, `(sent, dropped, reason)`. A CLASS
    #: attribute: the instance is built inside `run()`, so a test cannot reach
    #: it before the message arrives.
    answer = (0, 0, None)

    async def type_text(self, text):
        self.texts.append(text)
        return FakeInjector.answer

    async def chord(self, mod_codes, key_code):
        self.chords.append((list(mod_codes), key_code))
        return FakeInjector.answer


class FakeClipboard:
    """Replaces `clipboard.Clipboard`. Touches no bus (28)."""

    instances = []
    answer = ("uptime -p", None)

    def __init__(self):
        self.reads = 0
        self.closed = 0
        FakeClipboard.instances.append(self)

    async def read(self):
        self.reads += 1
        return FakeClipboard.answer

    async def close(self):
        self.closed += 1


def session(config=None, portal_exc=None, ice=ICE, trace=None,
            wake_ok=True, inhibition_ok=True):
    FakeInjector.answer = (0, 0, None)
    FakePortal.stream_size = (1920, 1080)
    FakeSender.trace = trace
    FakeSender.instances.clear()
    FakeInhibitor.instances.clear()
    FakeInjector.instances.clear()
    FakeClipboard.instances.clear()
    FakeClipboard.answer = ("uptime -p", None)
    trace = [] if trace is None else trace
    return Session(
        config or conf(),
        portal_factory=lambda c: FakePortal(c, portal_exc, trace),
        sender_factory=FakeSender,
        ice_getter=lambda c: _async_returns(ice),
        wake=FakeWake(trace, wake_ok),
        inhibitor_factory=lambda: FakeInhibitor(trace, inhibition_ok),
        injector_factory=lambda *a, **k: FakeInjector(*a, **k, trace=trace),
        clipboard_factory=FakeClipboard,
    )


async def _async_returns(value):
    return value


async def test_nominal_run():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0 answer"})])
    await session().run(ws)
    assert ws.types()[:2] == ["ice-servers", "offer"]
    assert ws.sent[0]["servers"] == ICE.browser_servers
    assert FakeSender.instances[0].answer == "v=0 answer"
    assert FakeSender.instances[0].stopped


async def test_an_incoming_candidate_is_passed_to_capture():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "ice", "candidate": "candidate:1 …", "mline": 0}),
    ])
    await session().run(ws)
    assert FakeSender.instances[0].candidates == [("candidate:1 …", 0)]


async def test_a_pointer_message_is_passed_to_the_injector():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "pointer", "x": 640.5, "y": 360.25}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].moves == [(640.5, 360.25)]


async def test_a_pointer_message_without_coordinates_is_passed_as_it_is():
    # `session.py` checks nothing: `inject.Injector` is the one that
    # validates, and its tests cover the case. A double check would diverge
    # one day.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "pointer"}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].moves == [(None, None)]


async def test_a_scroll_message_is_passed_to_the_injector():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "scroll", "dx": -12.5, "dy": 48.0,
                     "x": 512.4, "y": 300.1}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].scrolls == [(-12.5, 48.0, 512.4, 300.1)]


async def test_a_scroll_message_goes_as_it_is():
    # `inject.Injector` validates, bounds and caps. A double check here would
    # diverge one day, and it is the same choice as for a `pointer`.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "scroll"}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].scrolls == [(None, None, None, None)]


async def test_a_button_message_is_passed_to_the_injector():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "button", "button": "right", "press": True,
                     "x": 10.5, "y": 20.5}),
        FakeMessage({"type": "button", "button": "right", "press": False,
                     "x": 10.5, "y": 20.5}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].buttons == [
        ("right", True, 10.5, 20.5), ("right", False, 10.5, 20.5)]


async def test_a_button_without_a_boolean_state_is_ignored(caplog):
    """Strictly a boolean: guessing would risk a button that stays down.

    The name and the coordinates, on the other hand, go as they are:
    `inject.Injector` holds the only translation table and the only
    validation. A double check would diverge one day.
    """
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "button", "button": "left", "press": 1,
                     "x": 1.0, "y": 1.0}),
        FakeMessage({"type": "button", "button": "left", "press": "true",
                     "x": 1.0, "y": 1.0}),
        FakeMessage({"type": "button", "button": "left", "x": 1.0, "y": 1.0}),
    ])
    with caplog.at_level("WARNING"):
        await session().run(ws)
    assert FakeInjector.instances[0].buttons == []
    assert "button without a press state" in caplog.text


async def test_a_button_message_goes_as_it_is_apart_from_its_state():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "button", "press": True}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].buttons == [(None, True, None, None)]


async def test_the_end_of_the_session_releases_the_buttons_first():
    """The guard against a desktop left with a button down.

    FIRST of the cleanups: the error message is bounded, `sender.stop()`
    waits up to 8 s for the ICE gathering, and the closing of the portal
    follows.
    """
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(trace=trace).run(ws)
    assert FakeInjector.instances[0].released == 1
    order = [step for step in trace
             if step in ("release_all", "sender.stop", "release",
                         "portal.close")]
    assert order == ["release_all", "sender.stop", "release", "portal.close"]


async def test_a_portal_that_fails_still_runs_the_whole_teardown():
    """`injector` is only assigned after `open_screencast()`.

    Read without being pre-initialised, it would raise `UnboundLocalError`
    in the `finally` and take the release of the inhibitor and the closing of
    the portal down with it.
    """
    trace = []
    ws = FakeWs()
    await session(portal_exc=PortalError("permission-denied"),
                  trace=trace).run(ws)
    assert FakeInjector.instances == [], "no injector was ever built"
    assert [s for s in trace
            if s in ("release", "portal.close")] == ["release", "portal.close"]
    assert ws.types()[-1] == "error"


async def test_the_injector_receives_both_coordinate_spaces():
    # The stream carries the real resolution of the desktop; the page measures
    # in the video resized by `capture.py`. Mixing the two up would make a
    # part of the desktop unreachable.
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(conf(allow_input=False, max_height=720)).run(ws)
    injector = FakeInjector.instances[0]
    assert injector.node_id == 42
    assert injector.stream == (1920, 1080)
    assert injector.page == (1280, 720)
    assert injector.active is False


async def test_an_outgoing_candidate_is_filtered():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    sender = FakeSender.instances[0]
    sender.on_ice_candidate(0, "candidate:1 1 UDP 1 172.19.0.1 1 typ host")
    sender.on_ice_candidate(0, "candidate:2 1 UDP 1 192.0.2.10 1 typ host")
    await asyncio.sleep(0.05)
    await ws.close()
    await asyncio.wait_for(task, timeout=2)
    ices = [m for m in ws.sent if m["type"] == "ice"]
    assert len(ices) == 1
    assert "192.0.2.10" in ices[0]["candidate"]


async def test_the_offer_is_sent_before_any_candidate():
    # The ICE gathering starts INSIDE create_offer, at
    # set-local-description. The fake sender must therefore emit its candidate
    # DURING create_offer, otherwise the test tests nothing: _offer_sent would
    # already be true.
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)

    class SenderThatGathersEarly(FakeSender):
        async def create_offer(self):
            self.on_ice_candidate(0, "candidate:2 1 UDP 1 192.0.2.10 1 typ host")
            await asyncio.sleep(0.05)
            return "v=0\r\na=sendonly\r\n"

    FakeSender.instances.clear()
    s = Session(conf(), portal_factory=lambda c: FakePortal(c),
                sender_factory=SenderThatGathersEarly,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.2)
    await ws.close()
    await asyncio.wait_for(task, timeout=2)
    types = ws.types()
    assert "ice" in types, types
    assert types.index("offer") < types.index("ice"), types


async def test_a_refusal_of_the_portal():
    ws = FakeWs()
    await session(portal_exc=PortalError("permission-denied")).run(ws)
    assert {"type": "error", "reason": "permission-denied"} in ws.sent


async def test_an_exceeded_portal_timeout():
    ws = FakeWs()
    await session(portal_exc=PortalError("portal-timeout")).run(ws)
    assert {"type": "error", "reason": "portal-timeout"} in ws.sent


async def test_no_stream_returned():
    ws = FakeWs()
    await session(portal_exc=PortalError("no-stream")).run(ws)
    assert {"type": "error", "reason": "no-stream"} in ws.sent


async def test_the_portal_closes_even_if_the_capture_fails():
    ws = FakeWs()
    portals = []

    def make_portal(c):
        p = FakePortal(c)
        portals.append(p)
        return p

    class BrokenSender(FakeSender):
        async def start(self):
            raise CaptureError("encoder not found")

    s = Session(conf(), portal_factory=make_portal,
                sender_factory=BrokenSender, ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    await s.run(ws)
    assert portals[0].closed
    assert any(m["type"] == "error" for m in ws.sent)


async def test_a_stream_error_stops_the_session():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_error("stream-ended")
    await asyncio.wait_for(task, timeout=2)
    assert {"type": "error", "reason": "stream-ended"} in ws.sent
    assert FakeSender.instances[0].stopped


async def test_the_failed_state_stops_after_the_delay():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_state_change("failed")
    # ice_fail_delay is 0.2 s in conf(). The session must finish ON ITS OWN,
    # without the test closing the WebSocket: that is what makes the test
    # non-empty.
    await asyncio.wait_for(task, timeout=2)
    assert FakeSender.instances[0].stopped
    assert {"type": "error", "reason": "connection-failed"} in ws.sent


async def test_the_disconnected_state_also_stops():
    # Spec 8 requires `failed` OR `disconnected`.
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_state_change("disconnected")
    await asyncio.wait_for(task, timeout=2)
    assert FakeSender.instances[0].stopped


async def test_a_return_to_connected_cancels_the_deferred_stop():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_state_change("disconnected")
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_state_change("connected")
    await asyncio.sleep(0.4)
    assert not FakeSender.instances[0].stopped
    await ws.close()
    await asyncio.wait_for(task, timeout=2)


async def test_the_connected_state_does_not_close():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_state_change("connected")
    await asyncio.sleep(0.4)
    assert not FakeSender.instances[0].stopped
    await ws.close()
    await asyncio.wait_for(task, timeout=2)


async def test_no_task_and_no_callback_outlives_the_session():
    # The callbacks marshalled by GStreamer can arrive AFTER stop().
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    s = session()
    await s.run(ws)
    sender = FakeSender.instances[0]
    before = len(asyncio.all_tasks())
    # Late callbacks: they must trigger nothing.
    sender.on_state_change("failed")
    sender.on_error("stream-ended")
    sender.on_ice_candidate(0, "candidate:2 1 UDP 1 192.0.2.10 1 typ host")
    await asyncio.sleep(0.05)
    assert len(asyncio.all_tasks()) == before
    assert s._failure_task is None
    assert not s._tasks
    # Local assertions: they depend on no external task.
    assert not s._done.is_set()
    assert s._end_reason is None


async def test_no_send_in_flight_outlives_the_session():
    # A candidate can be in the middle of being sent when the session
    # finishes. `signaling.py` closes the WebSocket right after: the task
    # would then raise ConnectionResetError, which nobody retrieves.
    class SlowWs(FakeWs):
        async def send_json(self, msg):
            if msg["type"] == "ice":
                await asyncio.sleep(0.3)
                if self.closed:
                    raise ConnectionResetError("transport closed")
            self.sent.append(msg)

    ws = SlowWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_ice_candidate(
        0, "candidate:2 1 UDP 1 192.0.2.10 1 typ host")
    await asyncio.sleep(0.02)          # the send has left, it is not finished
    await ws.close()
    await asyncio.wait_for(task, timeout=2)
    assert not s._tasks, s._tasks
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_an_unknown_message_is_ignored():
    ws = FakeWs([
        FakeMessage({"type": "thing"}),
        FakeMessage({"type": "answer", "sdp": "v=0"}),
    ])
    await session().run(ws)
    assert FakeSender.instances[0].answer == "v=0"


async def test_a_capture_error_leaves_no_task():
    # If `_read` raises, the task that waits for `_done` must be cancelled
    # too: otherwise asyncio logs `Task was destroyed but it is pending`.
    class RefusingSender(FakeSender):
        async def set_answer(self, sdp):
            raise CaptureError("unreadable SDP answer")

    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "not an SDP"})],
                keep_open=True)
    FakeSender.instances.clear()
    s = Session(conf(), portal_factory=lambda c: FakePortal(c),
                sender_factory=RefusingSender,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    await s.run(ws)
    assert {"type": "error", "reason": "capture-failed"} in ws.sent
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_the_portal_closes_even_if_the_stop_is_cancelled():
    # aiohttp re-cancels the handlers after `shutdown_timeout`, and `stop()`
    # waits up to 8 s for the end of the ICE gathering. The second
    # cancellation therefore lands inside `stop()`: the portal must close
    # anyway.
    portals = []

    def make_portal(c):
        p = FakePortal(c)
        portals.append(p)
        return p

    class SlowSender(FakeSender):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.stop_started = asyncio.Event()

        async def stop(self):
            self.stopped = True
            self.stop_started.set()
            await asyncio.sleep(5)

    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    FakeSender.instances.clear()
    s = Session(conf(), portal_factory=make_portal, sender_factory=SlowSender,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.wait_for(FakeSender.instances[0].stop_started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert portals[0].closed
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_the_buttons_open_even_if_the_session_is_cancelled():
    """The guard called the essential one must survive a cancellation.

    aiohttp re-cancels the handlers after `shutdown_timeout`, and a `SIGTERM`
    while a finger holds a drag lands right there. Without
    `_despite_cancellation`, the release would be interrupted and the desktop
    would keep the button down.
    """
    started = asyncio.Event()
    released = asyncio.Event()

    class SlowInjector(FakeInjector):
        async def release_all(self):
            started.set()
            # TWO cancellations are needed to prove the shield. The first one
            # is already consumed when the teardown begins, so it does not
            # touch this await; the second one lands right inside it, exactly
            # like the one aiohttp sends after `shutdown_timeout`.
            await asyncio.sleep(0.05)
            self.released += 1
            released.set()

    FakeInjector.instances.clear()
    FakeSender.instances.clear()
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    s = Session(conf(), portal_factory=lambda c: FakePortal(c),
                sender_factory=FakeSender,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor,
                injector_factory=SlowInjector)
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert released.is_set(), "the release was carried to its end"
    assert FakeInjector.instances[0].released == 1


async def test_a_malformed_message_is_ignored():
    # The client is not trusted: none of these messages must interrupt the
    # session.
    ws = FakeWs([
        FakeMessage({"type": "answer"}),             # sdp missing
        FakeMessage([1, 2, 3]),                      # not an object
        FakeMessage({"type": "ice", "mline": 0}),    # candidate missing
        FakeMessage({"type": "ice", "candidate": 42}),  # non-textual candidate
        FakeMessage({"type": "answer", "sdp": "v=0 good"}),
    ])
    await session().run(ws)
    sender = FakeSender.instances[0]
    assert sender.answer == "v=0 good"
    assert sender.candidates == []
    assert [m for m in ws.sent if m["type"] == "error"] == []


async def test_a_non_integer_mline_is_ignored():
    # The client is not trusted. `mline` goes straight into
    # `add-ice-candidate`, which expects an integer: a string or a boolean
    # would make the thread of capture.py raise.
    ws = FakeWs([
        FakeMessage({"type": "ice", "candidate": "candidate:1 …", "mline": "0"}),
        FakeMessage({"type": "ice", "candidate": "candidate:2 …", "mline": True}),
        FakeMessage({"type": "ice", "candidate": "candidate:3 …", "mline": 1.0}),
        FakeMessage({"type": "ice", "candidate": "candidate:4 …", "mline": 0}),
        FakeMessage({"type": "ice", "candidate": "candidate:5 …"}),
    ])
    await session().run(ws)
    assert FakeSender.instances[0].candidates == [
        ("candidate:4 …", 0), ("candidate:5 …", 0)]


async def test_the_error_is_sent_before_the_stop_of_the_sender():
    # `stop()` can last 8 s (waiting for the ICE gathering) and the closing of
    # the portal follows. The client must know the reason BEFORE that wait:
    # otherwise the WebSocket can die in the meantime, and it sees nothing.
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)

    class SenderThatRecordsOrder(FakeSender):
        async def stop(self):
            self.stopped = True
            self.sent_at_stop = list(ws.sent)

    FakeSender.instances.clear()
    s = Session(conf(), portal_factory=lambda c: FakePortal(c),
                sender_factory=SenderThatRecordsOrder,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_error("stream-ended")
    await asyncio.wait_for(task, timeout=2)
    sender = FakeSender.instances[0]
    assert {"type": "error", "reason": "stream-ended"} in sender.sent_at_stop


async def test_a_failing_candidate_send_leaves_no_exception(caplog):
    # Without consuming the exception, asyncio logs "Task exception was never
    # retrieved" when the task is destroyed.
    class BrokenWs(FakeWs):
        async def send_json(self, msg):
            if msg["type"] == "ice":
                raise ConnectionResetError("transport closed")
            self.sent.append(msg)

    ws = BrokenWs([FakeMessage({"type": "answer", "sdp": "v=0"})],
                  keep_open=True)
    s = session()
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    with caplog.at_level("DEBUG"):
        FakeSender.instances[0].on_ice_candidate(
            0, "candidate:2 1 UDP 1 192.0.2.10 1 typ host")
        await asyncio.sleep(0.05)
        gc.collect()
        await asyncio.sleep(0.05)
    ours = [r for r in caplog.records if r.name == "deskrtc.session"]
    assert any("ConnectionResetError" in r.getMessage() for r in ours), ours
    # asyncio logs "Task exception was never retrieved" when a task whose
    # exception nobody read is destroyed.
    asyncio_records = [r for r in caplog.records if r.name == "asyncio"]
    assert not asyncio_records, [r.getMessage() for r in asyncio_records]
    assert not s._tasks, s._tasks
    await ws.close()
    await asyncio.wait_for(task, timeout=2)


async def test_a_blocked_error_send_does_not_delay_the_cleanup(monkeypatch):
    # On a socket that is dead at the network level, `send_json` can wait
    # forever. This message is best effort: the pipeline and the portal must be
    # released whatever happens.
    monkeypatch.setattr("deskrtc.session.ERROR_SEND_TIMEOUT", 0.1)
    portals = []

    def make_portal(c):
        p = FakePortal(c)
        portals.append(p)
        return p

    class HangingWs(FakeWs):
        async def send_json(self, msg):
            if msg.get("type") == "error":
                await asyncio.sleep(30)
            self.sent.append(msg)

    ws = HangingWs([FakeMessage({"type": "answer", "sdp": "v=0"})],
                   keep_open=True)
    FakeSender.instances.clear()
    s = Session(conf(), portal_factory=make_portal, sender_factory=FakeSender,
                ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(), inhibitor_factory=FakeInhibitor)
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    FakeSender.instances[0].on_error("stream-ended")
    await asyncio.wait_for(task, timeout=2)
    assert FakeSender.instances[0].stopped
    assert portals[0].closed
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


# --- waking the screen and inhibiting the sleep (Task 17) ---

async def test_wake_then_inhibition_before_the_capture():
    # Screen off = KWin composes black. The wake must precede the opening of
    # the portal, so any captured frame.
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(trace=trace).run(ws)
    assert trace[:3] == ["wake", "inhibit", "portal"], trace
    assert FakeInhibitor.instances[0].reasons == ["DeskRTC session active"]


async def test_the_inhibition_is_released_before_the_closing_of_the_portal():
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(trace=trace).run(ws)
    assert trace[-2:] == ["release", "portal.close"], trace
    assert FakeInhibitor.instances[0].releases == 1


async def test_the_inhibition_is_released_even_if_the_capture_fails():
    trace = []
    ws = FakeWs()

    class BrokenSender(FakeSender):
        async def start(self):
            raise CaptureError("encoder not found")

    FakeSender.instances.clear()
    FakeInhibitor.instances.clear()
    s = Session(conf(), portal_factory=lambda c: FakePortal(c, None, trace),
                sender_factory=BrokenSender, ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(trace), inhibitor_factory=lambda: FakeInhibitor(trace))
    await s.run(ws)
    assert FakeInhibitor.instances[0].releases == 1
    assert trace[-2:] == ["release", "portal.close"], trace


async def test_the_inhibition_is_released_even_if_the_portal_refuses():
    # The portal raises BEFORE returning a stream: the inhibition is already
    # set.
    trace = []
    ws = FakeWs()
    await session(trace=trace, portal_exc=PortalError("permission-denied")).run(ws)
    assert FakeInhibitor.instances[0].releases == 1


async def test_the_inhibition_is_released_even_if_the_session_is_cancelled():
    # aiohttp re-cancels the handlers after `shutdown_timeout`. Without
    # protection, the inhibition would outlive the session and the screen
    # would never go back to sleep.
    trace = []

    class SlowSender(FakeSender):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.stop_started = asyncio.Event()

        async def stop(self):
            self.stopped = True
            self.stop_started.set()
            await asyncio.sleep(5)

    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})], keep_open=True)
    FakeSender.instances.clear()
    FakeInhibitor.instances.clear()
    s = Session(conf(), portal_factory=lambda c: FakePortal(c, None, trace),
                sender_factory=SlowSender, ice_getter=lambda c: _async_returns(ICE),
                wake=FakeWake(trace), inhibitor_factory=lambda: FakeInhibitor(trace))
    task = asyncio.create_task(s.run(ws))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.wait_for(FakeSender.instances[0].stop_started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert FakeInhibitor.instances[0].releases == 1
    assert trace[-2:] == ["release", "portal.close"], trace
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_a_disabled_wake_neither_wakes_nor_inhibits():
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(config=conf(wake_screen=False), trace=trace).run(ws)
    # `release_all` is part of the teardown since the buttons exist: it
    # leaves first, and it leaves even when no button was ever pressed.
    assert trace == ["portal", "release_all", "sender.stop",
                     "portal.close"], trace
    assert FakeInhibitor.instances == []


async def test_a_failing_wake_does_not_prevent_the_session():
    # A screen that does not turn back on must never refuse a session.
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(trace=trace, wake_ok=False).run(ws)
    assert ws.types()[:2] == ["ice-servers", "offer"]
    assert trace[:3] == ["wake", "inhibit", "portal"], trace


async def test_a_failing_inhibition_does_not_prevent_the_session():
    trace = []
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session(trace=trace, inhibition_ok=False).run(ws)
    assert ws.types()[:2] == ["ice-servers", "offer"]
    # The release is attempted anyway: the inhibitor alone knows whether it
    # has a cookie.
    assert FakeInhibitor.instances[0].releases == 1


# --- The keyboard: two messages in, one answer out (24.9) --------------------

def _typed(ws):
    """The `typed` answers, in order."""
    return [m for m in ws.sent if m.get("type") == "typed"]


async def test_a_text_goes_to_the_injector_and_is_answered():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": "sudo reboot"}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].texts == ["sudo reboot"]
    assert _typed(ws) == [{"type": "typed", "kind": "text", "sent": 0,
                           "dropped": 0, "reason": None}]


async def test_a_text_over_the_cap_is_refused_without_reaching_the_injector():
    # The cap is about the MESSAGE, so it is checked here. Half a command is
    # worse than no command: the text is refused whole, never truncated.
    long = "x" * (keys_module.MAX_TEXT + 1)
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": long}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].texts == []
    assert _typed(ws) == [{"type": "typed", "kind": "text", "sent": 0,
                           "dropped": len(long), "reason": "too-long"}]


async def test_a_text_at_the_cap_goes_through():
    exact = "x" * keys_module.MAX_TEXT
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": exact}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].texts == [exact]


async def test_a_text_that_is_not_a_string_gets_no_answer_at_all(caplog):
    # A broken message, like a `button` without a boolean. A client that
    # cannot form a message will not read an answer either.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": 42}),
        FakeMessage({"type": "text"}),
    ])
    with caplog.at_level("WARNING"):
        await session().run(ws)
    assert FakeInjector.instances[0].texts == []
    assert _typed(ws) == []
    assert "text without a string" in caplog.text


async def test_a_chord_is_translated_into_evdev_codes_and_answered():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "chord", "mods": ["ctrl"], "key": "c"}),
    ])
    await session().run(ws)
    # 29 is `KEY_LEFTCTRL`, 46 is `KEY_C`.
    assert FakeInjector.instances[0].chords == [([29], 46)]
    assert _typed(ws)[0]["kind"] == "chord"


async def test_a_chord_without_modifiers_is_a_bare_key():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "chord", "key": "escape"}),
    ])
    await session().run(ws)
    assert FakeInjector.instances[0].chords == [([], 1)]


async def test_a_chord_with_unknown_names_gets_no_answer_at_all(caplog):
    # Upper case, a modifier as the key, an unknown modifier: all broken.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "chord", "mods": [], "key": "C"}),
        FakeMessage({"type": "chord", "mods": [], "key": "shift"}),
        FakeMessage({"type": "chord", "mods": ["hyper"], "key": "a"}),
        FakeMessage({"type": "chord", "mods": "ctrl", "key": "a"}),
    ])
    with caplog.at_level("WARNING"):
        await session().run(ws)
    assert FakeInjector.instances[0].chords == []
    assert _typed(ws) == []
    assert "chord with unknown names" in caplog.text


async def test_the_answer_carries_what_the_injector_reported():
    # The session reports, it does not decide: the count and the reason come
    # from the injector, unchanged.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": "abc"}),
    ])
    made = session()
    FakeInjector.answer = (2, 1, "unavailable")
    await made.run(ws)
    assert _typed(ws) == [{"type": "typed", "kind": "text", "sent": 2,
                           "dropped": 1, "reason": "unavailable"}]


async def test_a_text_is_answered_even_when_everything_was_dropped():
    # `typed` answers every well-formed text. A silence would leave the page
    # showing the answer to the send before.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "text", "text": "ab"}),
    ])
    made = session()
    FakeInjector.answer = (0, 2, "off")
    await made.run(ws)
    assert _typed(ws)[0]["reason"] == "off"


async def test_a_refused_chord_never_writes_the_payload_into_the_log():
    # The only place in this loop that interpolated client data. A `mods` of
    # two megabytes wrote a line of two megabytes, this path takes no token,
    # and it never reaches the `_log_once` of `inject.py`: nothing bounded the
    # rate, and a loop at socket speed filled the disk of the PC.
    junk = "z" * 100_000
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "chord", "mods": [junk], "key": junk}),
    ])
    with caplog_at_warning() as records:
        await session().run(ws)
    assert records, "the refusal must still say something"
    for record in records:
        assert junk not in record.getMessage()
        assert len(record.getMessage()) < 200


import contextlib as _contextlib
import logging as _logging


@_contextlib.contextmanager
def caplog_at_warning():
    """Collects the WARNING records, without pytest's fixture.

    The tests below are `async def` and take their arguments from fixtures;
    one more would not read any better than this.
    """
    records = []

    class Catcher(_logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = Catcher(level=_logging.WARNING)
    root = _logging.getLogger()
    root.addHandler(handler)
    try:
        yield records
    finally:
        root.removeHandler(handler)


# --- The clipboard of the PC (28) --------------------------------------------

def _clipboard(ws):
    return [m for m in ws.sent if m["type"] == "clipboard"]


async def test_the_clipboard_is_read_and_answered():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "clipboard"}),
    ])
    await session().run(ws)
    assert FakeClipboard.instances[0].reads == 1
    assert _clipboard(ws) == [{"type": "clipboard", "text": "uptime -p",
                               "reason": None}]


async def test_a_refusal_carries_its_reason_and_no_text():
    FakeClipboard.answer = ("", "too-long")
    s = session()
    FakeClipboard.answer = ("", "too-long")
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "clipboard"}),
    ])
    await s.run(ws)
    assert _clipboard(ws) == [{"type": "clipboard", "text": "",
                               "reason": "too-long"}]


async def test_no_clipboard_is_built_when_nobody_asks():
    # A session where the button is never pressed opens no second bus
    # connection at all.
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session().run(ws)
    assert FakeClipboard.instances == []


async def test_one_clipboard_serves_the_whole_session():
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "clipboard"}),
        FakeMessage({"type": "clipboard"}),
    ])
    await session().run(ws)
    assert len(FakeClipboard.instances) == 1
    assert FakeClipboard.instances[0].reads == 2


async def test_the_clipboard_is_closed_with_the_session():
    # Its bus connection outlives nothing: the next session opens its own.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "clipboard"}),
    ])
    await session().run(ws)
    assert FakeClipboard.instances[0].closed == 1


# --- The video follows the screen (30) ---------------------------------------

async def test_the_pipeline_and_the_injector_are_told_the_same_size():
    # **The delicate part of 30.** The size is computed ONCE and handed to
    # both: the pipeline encodes it, the injector converts against it. Two
    # answers to the same question would be two answers to disagree about,
    # and the pointer would land beside what the user aimed at.
    FakePortal.stream_size = (3440, 1440)
    s = session()
    FakePortal.stream_size = (3440, 1440)
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await s.run(ws)
    assert FakeSender.instances[0].size == (2580, 1080)
    injector = FakeInjector.instances[0]
    assert injector.stream == (3440, 1440)
    assert injector.page == (2580, 1080)


async def test_a_small_screen_is_not_enlarged_on_the_way():
    FakePortal.stream_size = (1366, 768)
    s = session()
    FakePortal.stream_size = (1366, 768)
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await s.run(ws)
    assert FakeSender.instances[0].size == (1366, 768)
    assert FakeInjector.instances[0].page == (1366, 768)


async def test_the_ceiling_of_the_configuration_is_the_one_applied():
    FakePortal.stream_size = (1920, 1080)
    s = session(conf(max_height=720))
    FakePortal.stream_size = (1920, 1080)
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await s.run(ws)
    assert FakeSender.instances[0].size == (1280, 720)


# --- Quality profiles (quality slider, 3) ------------------------------------


def _quality(ws):
    return [m for m in ws.sent if m["type"] == "quality"]


def _quality_lines(caplog):
    return [r.getMessage() for r in caplog.records
            if r.getMessage().startswith("quality: ")]


async def test_the_profiles_are_announced_after_the_offer():
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    await session().run(ws)
    assert ws.types()[:3] == ["ice-servers", "offer", "quality"]
    message = _quality(ws)[0]
    assert len(message["profiles"]) == 7
    assert message["current"] == "4000/15"
    assert message["profiles"][3] == {"id": "4000/15", "kbps": 4000, "fps": 15}


async def test_the_default_profile_is_logged_at_start(caplog):
    ws = FakeWs([FakeMessage({"type": "answer", "sdp": "v=0"})])
    with caplog.at_level("INFO"):
        await session().run(ws)
    assert _quality_lines(caplog) == ["quality: 4000 kbit/s, 15 fps"]


async def test_a_known_profile_is_applied_logged_and_announced(caplog):
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "quality", "profile": "8000/30"}),
    ])
    with caplog.at_level("INFO"):
        await session().run(ws)
    assert FakeSender.instances[-1].profiles == [(8000, 30)]
    assert [m["current"] for m in _quality(ws)] == ["4000/15", "8000/30"]
    assert _quality_lines(caplog)[-1] == "quality: 8000 kbit/s, 30 fps"


async def test_the_current_profile_is_announced_but_not_applied_again(caplog):
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "quality", "profile": "4000/15"}),
    ])
    with caplog.at_level("INFO"):
        await session().run(ws)
    assert FakeSender.instances[-1].profiles == []
    assert [m["current"] for m in _quality(ws)] == ["4000/15", "4000/15"]
    assert _quality_lines(caplog) == ["quality: 4000 kbit/s, 15 fps"]


@pytest.mark.parametrize("bad", [
    {"profile": "99/99"},
    {"profile": 8000},
    {"profile": None},
    {"profile": ["8000/30"]},
    {"profile": {"id": "8000/30"}},
    {},
])
async def test_a_bad_profile_is_ignored(bad, caplog):
    # A list or an object is unhashable: looked up as it is, it would raise
    # and end the session. The refusal is a constant sentence (the chord
    # lesson): no client data in the log.
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "quality", **bad}),
        FakeMessage({"type": "quality", "profile": "8000/30"}),
    ])
    with caplog.at_level("WARNING"):
        await session().run(ws)
    assert FakeSender.instances[-1].profiles == [(8000, 30)]
    assert [m["current"] for m in _quality(ws)] == ["4000/15", "8000/30"]
    warnings = [r.getMessage() for r in caplog.records
                if r.levelname == "WARNING"]
    assert warnings == ["quality with an unknown profile, ignored"]


async def test_va_announces_frame_rates_only(caplog):
    ws = FakeWs([
        FakeMessage({"type": "answer", "sdp": "v=0"}),
        FakeMessage({"type": "quality", "profile": "30"}),
    ])
    with caplog.at_level("INFO"):
        await session(conf(encoder="va")).run(ws)
    first = _quality(ws)[0]
    assert [p["id"] for p in first["profiles"]] == ["10", "15", "20", "30"]
    assert first["current"] == "15"
    assert all(p["kbps"] is None for p in first["profiles"])
    assert FakeSender.instances[-1].profiles == [(None, 30)]
    assert _quality_lines(caplog) == ["quality: 15 fps", "quality: 30 fps"]
