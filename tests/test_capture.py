import asyncio
import gc
import pathlib
import threading
import time

import gi
import pytest

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

from deskrtc.auth import hash_password
from deskrtc.config import Config  # noqa: E402
from deskrtc import capture  # noqa: E402
from deskrtc.capture import CaptureError, VideoSender, encoder_stage  # noqa: E402
from deskrtc.bucket import Bucket  # noqa: E402
from deskrtc.turn import IceConfig  # noqa: E402

# scrypt digest of a test password. `Config` requires a well-formed digest;
# these tests never check a password.
DIGEST = hash_password("test-password")


ICE = IceConfig(stun_uri="stun://162.159.207.0:3478", turn_uris=[], browser_servers=[])


def conf(**overrides):
    base = dict(
        host="127.0.0.1", port=8080, max_height=360, max_fps=15,
        bitrate=1000, encoder="x264", qp=30, repeat_ms=250, portal_timeout=60.0,
        turn_timeout=5.0, ice_fail_delay=10.0, token_path=pathlib.Path("/tmp/tk"),
        token_path_screen=pathlib.Path("/tmp/tk-screen"),
        stun_host="stun.cloudflare.com", stun_port=3478, stun_ip="162.159.207.0",
        cf_turn_key_id="", cf_turn_api_token="", default_ipv4="192.0.2.10",
        password_hash=DIGEST, session_hours=8.0, wake_screen=True,
        allow_input=True,
    )
    base.update(overrides)
    return Config(**base)


def test_encoder_stage_x264_constant_quality_without_a_vbv():
    # Under the PipeWire caps, x264 believes it receives 60 frames/s and its
    # VBV refills per frame, not per second: every large change came out
    # starved (spec 4.17). The ceiling is now a bucket in Python, which skips
    # frames instead of blurring them.
    text = encoder_stage(conf(qp=20))
    assert "pass=qual" in text
    assert "quantizer=20" in text
    assert "vbv-buf-capacity=0" in text
    # No `bitrate=` at all: without `pass=qual` it would drive a CBR, and
    # with it x264 ignores it once the VBV is off.
    assert "bitrate=" not in text


def without_backpressure(sender):
    """Inserts a leaky queue in front of `webrtcbin`, before `start()`.

    `webrtcbin` blocks its pad as long as the WebRTC connection is not
    established. Without a peer, it never is: a single frame reaches the
    encoder, then everything freezes and the repeat becomes invisible. The
    leaky queue absorbs that blocking. The tested bridge itself is not
    modified.
    """
    original = sender._description
    sender._description = lambda: original().replace(
        "! webrtcbin",
        "! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 "
        "max-size-time=0 ! webrtcbin")


async def wait_for(condition, timeout=5.0):
    """Waits for a condition, without ever looping forever."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition never reached"
        await asyncio.sleep(0.02)


def mute_the_source(sender):
    """Freezes the screen: the source stays live, but emits no more frames.

    We do not use `num-buffers`: it sends an EOS, which the real source never
    does. A frozen screen is a live source that goes quiet.
    """
    pad = sender._pipeline.get_by_name("src").get_static_pad("src")
    pad.add_probe(Gst.PadProbeType.BUFFER, lambda _pad, _info: Gst.PadProbeReturn.DROP)


def count_on_the_encoder_pad(sender, seen):
    """Counts the buffers that enter the encoder.

    The peer pad of the src pad of `relay` IS the sink pad of the encoder:
    nothing sits between `appsrc` and the encoder stage.
    """
    pad = sender._relay.get_static_pad("src").get_peer()
    pad.add_probe(
        Gst.PadProbeType.BUFFER,
        lambda _pad, _info: (seen.append(time.monotonic()), Gst.PadProbeReturn.OK)[1])


class FakeBucket:
    """Stands in for `Bucket`: the test sets the level and the delay by hand."""

    def __init__(self, value=1.0, delay=0.05):
        self.value, self.delay, self.spent = value, delay, []
        self.rates = []

    def level(self):
        return self.value

    def spend(self, size):
        self.spent.append(size)

    def seconds_to_zero(self):
        return 0.0 if self.value >= 0 else self.delay

    def set_rate(self, kbps):
        self.rates.append(kbps)


def test_description_relays_the_frames_through_an_appsink_appsrc_bridge():
    # Spec 4.16: the decoder of the phone only displays frame N when frame
    # N+1 arrives. The bridge allows re-emitting the last frame.
    text = VideoSender(conf(), ICE, source="videotestsrc")._description()
    assert ("appsink name=input max-buffers=1 drop=true sync=false async=false "
            "emit-signals=true") in text
    assert "appsrc name=relay format=time is-live=true do-timestamp=true" in text
    # Bridge AFTER `videoconvert`: the repeat re-encodes NV12 that is already
    # converted, 0.18 core instead of 0.28 before `videoscale` (measures 4.16).
    assert text.index("videoconvert") < text.index("appsink")
    assert text.index("appsrc") < text.index("x264enc")


def test_the_pixel_aspect_ratio_is_pinned_to_one():
    """Without `pixel-aspect-ratio=1/1`, `videoscale` puts NO black bar.

    Measured with `gst-launch-1.0 -v`, 1920×1200 desktop scaled down to
    1920×1080: without the PAR, the output carries
    `pixel-aspect-ratio=(fraction)9/10` and the image is squashed. With the
    PAR, it is `1/1`, and one line of the image gives x=0..95 black,
    x=96..1823 image, x=1824..1919 black.

    `inject.py` removes exactly this margin to convert a point of the page
    into a desktop pixel. Removing this PAR would not shift the cursor by a
    fixed amount: `videoscale` would squash the image instead of bordering it,
    `inject.py` would remove a margin that does not exist, and the error would
    vary linearly from −106.67 px on the left to +106.67 px on the right, zero
    at the centre. Nothing would signal it.
    """
    text = VideoSender(conf(), ICE, source="videotestsrc")._description()
    # No `size` was given, so the sender falls back on the ceiling in a 16:9
    # frame (30): 360 high is 640 wide.
    assert "width=640,height=360,pixel-aspect-ratio=1/1" in text
    assert text.index("videoscale") < text.index("pixel-aspect-ratio")


def test_relay_keeps_only_the_last_frame():
    # `webrtcbin` blocks its pad as long as the connection is not established.
    # `input` (`drop=true`) breaks the back-pressure towards the source:
    # without a ceiling, `relay` would stack up 47 MB/s of NV12 1080p.
    text = VideoSender(conf(), ICE, source="videotestsrc")._description()
    assert "max-buffers=1 leaky-type=downstream" in text


async def test_one_single_repeat_frame_per_silence():
    sender = VideoSender(conf(repeat_ms=500), ICE, source="videotestsrc")
    without_backpressure(sender)
    await sender.start()
    try:
        seen = []
        count_on_the_encoder_pad(sender, seen)
        # Without a real frame, the timer is not armed.
        await wait_for(lambda: bool(seen))
        mute_the_source(sender)
        # 0.2 s: the frames still in flight arrive, the repeat is not due.
        await asyncio.sleep(0.2)
        assert sender.repeats == 0
        mark = len(seen)
        # 1.2 s: well beyond the 0.5 s of the timer.
        await asyncio.sleep(1.2)
        assert len(seen) - mark == 1, f"{len(seen) - mark} frames instead of one"
        assert sender.repeats == 1
        # At `bitrate=1000` the bucket never runs dry on `videotestsrc`: no
        # skip, or this test would pass or fail for the wrong reason.
        assert sender.skipped == 0
    finally:
        await sender.stop()


async def test_repeat_ms_zero_re_emits_nothing():
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    without_backpressure(sender)
    await sender.start()
    try:
        seen = []
        count_on_the_encoder_pad(sender, seen)
        await wait_for(lambda: bool(seen))
        mute_the_source(sender)
        await asyncio.sleep(0.2)
        mark = len(seen)
        await asyncio.sleep(1.2)
        assert len(seen) - mark == 0, f"{len(seen) - mark} repeat frames"
        assert sender.repeats == 0
        assert sender._repeat_handle is None
    finally:
        await sender.stop()


async def test_stop_cancels_the_repeat_timer():
    sender = VideoSender(conf(repeat_ms=500), ICE, source="videotestsrc")
    await sender.start()
    await wait_for(lambda: sender._repeat_handle is not None)
    await sender.stop()
    assert sender._repeat_handle is None
    # Beyond the deadline: the repeat does not leave after `stop()`.
    await asyncio.sleep(0.8)
    assert sender.repeats == 0


def test_the_va_sender_has_no_bucket():
    # `vah264lpenc` runs at a constant quantizer and ignores
    # `DESKRTC_BITRATE`: it keeps today's behaviour, no skip (4.17).
    assert VideoSender(conf(encoder="va"), ICE, source="videotestsrc")._bucket is None
    assert VideoSender(conf(), ICE, source="videotestsrc")._bucket.capacity == 125_000


async def test_the_bucket_counts_every_encoded_buffer():
    class Recording(Bucket):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.sizes = []

        def spend(self, size):
            self.sizes.append(size)
            super().spend(size)

    sender = VideoSender(conf(), ICE, source="videotestsrc")
    sender._bucket = Recording(1000)
    without_backpressure(sender)
    await sender.start()
    try:
        await wait_for(lambda: len(sender._bucket.sizes) >= 3)
        assert all(size > 0 for size in sender._bucket.sizes)
        assert sender.skipped == 0
    finally:
        await sender.stop()


async def test_a_frame_in_debt_is_skipped_then_caught_up():
    # The last frame of a motion arrives in debt, then the screen freezes:
    # the phone must still end on that frame (4.17).
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    bucket = sender._bucket = FakeBucket()
    without_backpressure(sender)
    await sender.start()
    try:
        seen = []
        count_on_the_encoder_pad(sender, seen)
        await wait_for(lambda: bool(seen))
        bucket.value = -1
        await wait_for(lambda: sender.skipped >= 3)
        mark = len(seen)
        await asyncio.sleep(0.3)
        assert len(seen) == mark, "a frame in debt reached the encoder"
        assert sender._catch_up_handle is not None
        mute_the_source(sender)
        await asyncio.sleep(0.2)
        mark = len(seen)
        bucket.value = 1
        await wait_for(lambda: sender.caught_up == 1)
        await asyncio.sleep(0.5)
        assert len(seen) - mark == 1
        assert sender._pending_frame is None
        assert sender._catch_up_handle is None
    finally:
        await sender.stop()


async def test_a_caught_up_frame_gets_its_repeat():
    # The decoder of the phone shows frame N only when N+1 arrives (4.16):
    # a caught-up frame needs its copy like any pushed frame.
    sender = VideoSender(conf(repeat_ms=200), ICE, source="videotestsrc")
    bucket = sender._bucket = FakeBucket()
    without_backpressure(sender)
    await sender.start()
    try:
        await wait_for(lambda: sender._repeat_handle is not None)
        bucket.value = -1
        await wait_for(lambda: sender.skipped >= 3)
        mute_the_source(sender)
        await asyncio.sleep(0.5)
        r = sender.repeats
        bucket.value = 1
        await wait_for(lambda: sender.caught_up == 1)
        await wait_for(lambda: sender.repeats == r + 1)
        # A frozen screen gets nothing more.
        await asyncio.sleep(0.5)
        assert sender.repeats == r + 1
        assert sender.caught_up == 1
    finally:
        await sender.stop()


async def test_a_real_frame_in_credit_drops_the_pending_frame():
    # A newer frame pushed in credit makes the pending one stale: it must
    # never be pushed after it.
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    bucket = sender._bucket = FakeBucket(delay=10.0)
    without_backpressure(sender)
    await sender.start()
    try:
        seen = []
        count_on_the_encoder_pad(sender, seen)
        await wait_for(lambda: bool(seen))
        bucket.value = -1
        await wait_for(lambda: sender._catch_up_handle is not None)
        bucket.value = 1
        await wait_for(lambda: sender._catch_up_handle is None)
        assert sender._pending_frame is None
        assert sender.caught_up == 0
    finally:
        await sender.stop()


async def test_stop_cancels_the_catch_up():
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    bucket = sender._bucket = FakeBucket()
    await sender.start()
    # In debt only after `start()`: with no frame at all, `webrtcbin` never
    # asks for a negotiation and `start()` fails.
    bucket.value = -1
    await wait_for(lambda: sender._catch_up_handle is not None)
    await sender.stop()
    assert sender._catch_up_handle is None
    assert sender._pending_frame is None
    await asyncio.sleep(0.3)
    assert sender.caught_up == 0



# --- A profile applied live (quality slider, 2) ------------------------------


async def test_a_rate_change_re_arms_the_catch_up():
    # From 1/10 to 12/30 with a 543 kB frame in debt, the pending frame must
    # leave after ~0.36 s, not after the 4.3 s armed at the old rate: nothing
    # else re-arms an armed timer, and a frozen screen brings no frame.
    sender = VideoSender(conf(bitrate=1000), ICE, source="videotestsrc")
    loop = asyncio.get_running_loop()
    sender._loop = loop
    sender._bucket = Bucket(1000)
    sender._bucket.spend(sender._bucket.capacity + 543_000)
    sender._pending_frame = object()
    sender._sync_catch_up()
    old = sender._catch_up_handle
    assert old.when() - loop.time() > 4.0
    sender.apply_profile(12000, 30)
    assert old.cancelled()
    assert sender._catch_up_handle.when() - loop.time() < 0.5
    sender._catch_up_handle.cancel()


async def test_a_rate_change_without_a_pending_frame_arms_nothing():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    sender._loop = asyncio.get_running_loop()
    sender.apply_profile(8000, 30)
    assert sender._catch_up_handle is None
    assert sender._bucket.capacity == 1_000_000
    assert sender._throttle.max_fps == 30


def test_the_va_sender_applies_the_frame_rate_only():
    sender = VideoSender(conf(encoder="va"), ICE, source="videotestsrc")
    sender.apply_profile(None, 30)
    assert sender._throttle.max_fps == 30
    assert sender._bucket is None


async def test_a_live_profile_caps_the_running_pipeline():
    # videotestsrc gives 60 frames/s: the throttle that `start()` installs
    # must be the one `apply_profile` changes.
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    without_backpressure(sender)
    await sender.start()
    try:
        sender.apply_profile(1000, 5)
        seen = []
        count_on_the_encoder_pad(sender, seen)
        await asyncio.sleep(0.2)
        mark = len(seen)
        await asyncio.sleep(1.0)
        assert len(seen) - mark <= 7
    finally:
        await sender.stop()

async def test_complete_offer_with_videotestsrc():
    candidates = []
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    sender.on_ice_candidate = lambda mline, cand: candidates.append(cand)
    await sender.start()
    try:
        sdp = await sender.create_offer()
        # One-way stream, spec 4.7.
        assert "a=sendonly" in sdp
        # Constrained Baseline profile. The LEVEL varies with the resolution
        # and the frame rate, so we only test the prefix (spec 4.8).
        assert "profile-level-id=42c0" in sdp
        assert "H264/90000" in sdp
        await asyncio.sleep(6)
        assert any(c for c in candidates if c), "no ICE candidate"
    finally:
        await sender.stop()


async def test_the_stop_is_idempotent():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    await sender.stop()
    await sender.stop()


async def test_the_va_encoder_builds():
    sender = VideoSender(conf(encoder="va"), ICE, source="videotestsrc")
    await sender.start()
    try:
        sdp = await sender.create_offer()
        assert "profile-level-id=42c0" in sdp
    finally:
        await sender.stop()


async def test_a_missing_encoder_raises_captureerror():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    sender._encoder_name = "encoder-that-does-not-exist"
    with pytest.raises(CaptureError):
        await sender.start()


async def test_the_pipewiresrc_source_requires_fd_and_node_id():
    with pytest.raises(CaptureError, match="fd"):
        VideoSender(conf(), ICE, source="pipewiresrc")


async def test_a_bus_error_comes_back_through_on_error():
    # Proves that the reader on the bus descriptor does deliver, where
    # add_signal_watch delivered nothing without a GLib.MainLoop (spec 4.15).
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    reasons = []
    sender.on_error = reasons.append
    await sender.start()
    try:
        # Posts a synthetic error on the bus, the way an element would.
        message = Gst.Message.new_error(
            sender._pipeline, GLib.Error("simulated failure"), "test detail")
        assert sender._pipeline.get_bus().post(message)
        await asyncio.sleep(0.5)
        assert reasons == ["pipeline-error"], reasons
    finally:
        await sender.stop()


def open_sockets():
    """Sockets this process holds, read from `/proc/self/fd`."""
    count = 0
    for entry in pathlib.Path("/proc/self/fd").iterdir():
        try:
            count += entry.readlink().as_posix().startswith("socket:")
        except OSError:
            pass  # the descriptor of the listing itself, already closed
    return count


async def one_session():
    """One sender, from its start to its stop, with an offer and a gathering."""
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    await sender.create_offer()
    opened = open_sockets()
    await sender.stop()
    del sender
    gc.collect()
    return opened


async def settled_sockets(quiet=0.5):
    """The socket count once it has not moved for `quiet` seconds.

    libnice closes the sockets of a finalised agent on its own threads,
    AFTER `stop()` and `gc.collect()` have returned: up to 0.13 s later,
    measured over a hundred sessions. Reading at once counts them.
    """
    loop = asyncio.get_running_loop()
    count, since = open_sockets(), loop.time()
    while loop.time() - since < quiet:
        await asyncio.sleep(0.05)
        now = open_sockets()
        if now != count:
            count, since = now, loop.time()
    return count


async def test_a_stopped_sender_gives_back_every_socket():
    # libnice closes its sockets when its agent is FINALISED, not when the
    # pipeline reaches NULL. A Python sync handler on the bus leaked one
    # reference per message to the element that posted it, so the pipeline
    # was never finalised: about forty sockets per session stayed open, and
    # the service died of `Too many open files` after some twenty sessions.
    #
    # The first session keeps three sockets for the life of the process,
    # and only the first one does: something global of the ICE stack.
    # Measured over thirty sessions. Hence a warm-up, then two sessions.
    # A leak never comes back down, so waiting for the count to settle
    # hides none.
    await one_session()
    before = await settled_sockets()
    for _ in range(2):
        opened = await one_session()
        assert opened > before, "the agent opened nothing: proves nothing"
    assert await settled_sockets() == before


async def test_a_callback_marshalled_before_stop_does_not_leave_after():
    # A GStreamer thread queues a callback, then the asyncio loop runs
    # `stop()`. The queued callback must no longer leave: in Task 7 it would
    # write into a WebSocket that `stop()` has just closed.
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    calls = []
    sender._to_loop(calls.append, "candidate")
    await sender.stop()
    await asyncio.sleep(0)
    assert calls == []


async def test_add_ice_after_stop_does_nothing():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    await sender.stop()
    # Without a guard: AttributeError on `None` inside the thread.
    await sender.add_ice("candidate:1 1 UDP 2013266431 192.0.2.1 4242 typ host", 0)


async def test_set_answer_after_stop_does_nothing():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    await sender.stop()
    # The SDP is deliberately unreadable: the guard must return before even
    # attempting the parsing.
    await sender.set_answer("this is not an SDP")


async def test_create_offer_after_stop_raises_captureerror():
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    await sender.stop()
    with pytest.raises(CaptureError):
        await sender.create_offer()


async def test_stop_waits_for_a_cancelled_thread():
    # Cancelling the coroutine that waits does not stop the thread: it stays
    # inside webrtcbin. `stop()` must wait for it before cutting the pipeline,
    # otherwise the process aborts (spec 4.14).
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    await sender.start()
    started = threading.Event()
    finished = []

    class SlowLoop:
        """asyncio loop whose `run_in_executor` launches a slow job."""

        def __init__(self, real):
            self._real = real

        def __getattr__(self, name):
            return getattr(self._real, name)

        def run_in_executor(self, executor, _function, *_args):
            def work():
                started.set()
                time.sleep(0.5)
                finished.append("finished")
            return self._real.run_in_executor(executor, work)

    real_loop = sender._loop
    sender._loop = SlowLoop(real_loop)
    try:
        task = asyncio.create_task(
            sender.add_ice("candidate:1 1 UDP 1 192.0.2.1 1 typ host", 0))
        while not started.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # The thread, for its part, is still working.
        assert finished == []
    finally:
        sender._loop = real_loop
    await sender.stop()
    assert finished == ["finished"]


async def test_the_end_of_stream_comes_back_through_the_eos_signal_of_the_appsink():
    # The EOS NEVER arrives on the bus: `appsink` consumes the event, sets its
    # `eos` property and emits its own signal. `webrtcbin` is a second sink,
    # and the appsink -> appsrc bridge does not propagate the EOS: the
    # pipeline therefore posts no EOS message. The real source is the signal
    # of the appsink.
    sender = VideoSender(conf(), ICE, source="videotestsrc")
    reasons = []
    sender.on_error = reasons.append
    await sender.start()
    try:
        source = sender._pipeline.get_by_name("src")
        assert source.get_static_pad("src").push_event(Gst.Event.new_eos())
        await wait_for(lambda: bool(reasons), timeout=1.0)
        assert reasons == ["stream-ended"], reasons
    finally:
        await sender.stop()


class FakeEnum:
    """Imitates the enumeration that `get_property("connection-state")` returns."""

    def __init__(self, nick):
        self.value_nick = nick


class FakeWebrtc:
    """Imitates `webrtcbin` for `_on_state`, without touching the real element."""

    def __init__(self, nick):
        self._nick = nick

    def get_property(self, _name):
        return FakeEnum(self._nick)


async def test_connected_rearms_the_repeat():
    # During the handshake, `webrtcbin` blocks its pad and `relay` (leaky)
    # keeps only the last frame. The single repeat of the silence has already
    # been fired: without a rearming at `connected`, the frame would stay
    # frozen until the next gesture.
    sender = VideoSender(conf(repeat_ms=200), ICE, source="videotestsrc")
    await sender.start()
    try:
        await wait_for(lambda: sender._repeat_handle is not None)
        mute_the_source(sender)
        # The single repeat of the silence leaves, then nothing more.
        await wait_for(lambda: sender.repeats == 1)
        await asyncio.sleep(0.5)
        assert sender.repeats == 1
        # Same path as the code: the `notify::connection-state` signal.
        sender._on_state(FakeWebrtc("connected"), None)
        await wait_for(lambda: sender.repeats == 2)
    finally:
        await sender.stop()


async def test_connected_rearms_nothing_if_the_repeat_is_disabled():
    sender = VideoSender(conf(repeat_ms=0), ICE, source="videotestsrc")
    await sender.start()
    try:
        sender._on_state(FakeWebrtc("connected"), None)
        await asyncio.sleep(0.3)
        assert sender._repeat_handle is None
        assert sender.repeats == 0
    finally:
        await sender.stop()


# --- The size follows the screen (30) ----------------------------------------

def test_a_screen_under_the_ceiling_is_sent_as_it_is():
    # **It never scales up.** Enlarging costs pixels to encode and returns no
    # detail, because there is none to return.
    assert capture.encoded_size(1366, 768, 1080) == (1366, 768)
    assert capture.encoded_size(1920, 1080, 1080) == (1920, 1080)


def test_a_taller_screen_comes_down_and_keeps_its_shape():
    # 3440x1440 was the case that made this rule: the old fixed 16:9 frame
    # carried 1920x804 of desktop and encoded the rest as black. A third more
    # horizontal detail, and no black at all.
    assert capture.encoded_size(3440, 1440, 1080) == (2580, 1080)
    assert capture.encoded_size(3840, 2160, 1080) == (1920, 1080)
    assert capture.encoded_size(1920, 1200, 1080) == (1728, 1080)


def test_both_sides_are_even_and_under_the_ceiling():
    # H.264 requires even dimensions, and rounding DOWN is what keeps the
    # result under the ceiling instead of one pixel over it.
    for width, height in ((1365, 767), (3441, 1441), (999, 999)):
        w, h = capture.encoded_size(width, height, 1080)
        assert w % 2 == 0 and h % 2 == 0, (width, height, w, h)
        assert h <= 1080


def test_a_screen_smaller_than_two_pixels_is_refused():
    # `0` is what a portal answers when it has no size to give. Encoding a
    # frame of zero would fail far from here, with an unreadable message.
    for width, height in ((0, 1080), (1920, 0), (-1, 10)):
        with pytest.raises(capture.CaptureError):
            capture.encoded_size(width, height, 1080)


def test_the_ceiling_is_respected_down_to_the_smallest():
    # The width follows the ratio, it is not capped with it: 16:9 at a height
    # of two is four wide. The floor of two is on each side separately,
    # because H.264 has no zero.
    assert capture.encoded_size(1920, 1080, 2) == (4, 2)
    assert capture.encoded_size(2, 1080, 2) == (2, 2)
