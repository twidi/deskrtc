"""GStreamer pipeline and WebRTC transport.

`make_throttle` caps the frame rate, `VideoSender` carries the pipeline and
its `webrtcbin`. This module knows neither HTTP nor WebSocket: it does not
import `signaling`.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstWebRTC", "1.0")
gi.require_version("GstSdp", "1.0")
from gi.repository import Gst, GstSdp, GstWebRTC  # noqa: E402

from .bucket import Bucket  # noqa: E402

log = logging.getLogger(__name__)
Gst.init(None)


class CaptureError(Exception):
    """The pipeline cannot start, or has stopped abnormally."""


class Throttle:
    """Pad probe that caps the frame rate at `max_fps` frames per second.

    PipeWire delivers at a variable rate and `videorate` is unusable on this
    source (spec 4.11). The capping therefore happens here, before
    `videoconvert` and before the encoder.

    `clock` must be **monotonic**. `time.time()` does not fit: a backwards NTP
    adjustment would block the stream until the clock catches up with the old
    deadline.

    `max_fps` at 0 lets everything through.

    **The ceiling changes live** (`set_max_fps`, quality slider 2). The probe
    keeps the SLOT of the last kept frame, not a deadline: the deadline is
    always that slot plus the CURRENT period, so a change takes effect at the
    next frame, and the rules of 4.12 hold across it — no burst, no catch-up.
    The probe runs on the source thread and the change comes from the asyncio
    loop: both go through the lock of the throttle.
    """

    def __init__(self, max_fps: int, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._max_fps = max_fps
        self._period = 1.0 / max_fps if max_fps else 0.0
        self._slot = None

    @property
    def max_fps(self) -> int:
        return self._max_fps

    def set_max_fps(self, max_fps: int) -> None:
        with self._lock:
            self._max_fps = max_fps
            self._period = 1.0 / max_fps if max_fps else 0.0

    def __call__(self, pad, info):
        now = self._clock()
        with self._lock:
            if self._period and self._slot is not None:
                deadline = self._slot + self._period
                if now < deadline:
                    return Gst.PadProbeReturn.DROP
                # After a dead time, we start again from now. Keeping the
                # deadline as the slot would let the next frame through one
                # period too early: a catch-up.
                self._slot = deadline if deadline + self._period > now else now
            else:
                # On start, and without a ceiling: the slot is now. The next
                # frame waits one whole period — no burst of one frame.
                self._slot = now
        return Gst.PadProbeReturn.OK


def make_throttle(max_fps: int, clock=time.monotonic) -> Throttle:
    """The throttle of 4.12, adjustable live. See `Throttle`."""
    return Throttle(max_fps, clock)


X264_STAGE = ("x264enc tune=zerolatency speed-preset=veryfast pass=qual "
              "quantizer={qp} vbv-buf-capacity=0 key-int-max=60")
VA_STAGE = "vah264lpenc qpi={qp} qpp={qp} key-int-max=60"


def encoder_stage(config) -> str:
    """Describes the encoder stage of the pipeline, according to `config.encoder`.

    Screen policy (spec 4.1, 4.17): constant quality, no CBR, and no VBV.
    CBR starved the keyframe and made the text unreadable for 10 to 15 s. The
    VBV starved every large change: under the PipeWire caps x264 believes it
    receives 60 frames/s, and refilled it per frame, not per second.
    `DESKRTC_BITRATE` is enforced by the bucket of `VideoSender`, which skips
    frames instead of blurring them. `vbv-buf-capacity=0` turns the VBV off;
    x264 then ignores the `bitrate` property, so the stage does not set it.
    """
    if config.encoder == "x264":
        return X264_STAGE.format(qp=config.qp)
    return VA_STAGE.format(qp=config.qp)


def encoded_size(width: int, height: int, max_height: int) -> tuple[int, int]:
    """The size the pipeline really encodes, from the screen and the ceiling.

    **A ceiling, not a size** (30). The frame keeps the shape of the screen
    the portal handed over, so a desktop that is not 16:9 no longer travels
    inside black bars: on a 3440x1440 screen with a ceiling of 1080, the old
    fixed frame carried 1920x804 of desktop and encoded the rest as black;
    this returns 2580x1080, a third more horizontal detail and no black at
    all.

    **It never scales up.** A 1366x768 screen is sent as it is: enlarging it
    costs pixels to encode and returns no detail, because there is none to
    return.

    Both sides are rounded DOWN to an even number, which H.264 requires and
    which keeps the result under the ceiling. The ratio then moves by less
    than a pixel, and `inject.py` measures what it really got rather than
    trusting the arithmetic.
    """
    if width <= 0 or height <= 0:
        raise CaptureError(f"stream size not usable: {width}x{height}")
    if height <= max_height:
        kept_width, kept_height = width, height
    else:
        kept_height = max_height
        kept_width = round(width * max_height / height)
    return (max(2, kept_width - kept_width % 2),
            max(2, kept_height - kept_height % 2))


class VideoSender:
    """One GStreamer pipeline and its `webrtcbin`.

    Knows neither HTTP nor WebSocket. The `on_*` callbacks are called in the
    asyncio loop of the caller.
    """

    def __init__(self, config, ice, fd=None, node_id=None, source="pipewiresrc",
                 size=None):
        if source == "pipewiresrc" and (fd is None or node_id is None):
            raise CaptureError("source pipewiresrc: fd and node_id are mandatory")
        # **The size comes from the portal, not from the configuration** (30).
        # `session.py` computes it from the screen the user really picked;
        # the fallback is the ceiling in a 16:9 frame, which is only ever
        # used by a test that builds a sender without a stream.
        self._size = size or (round(config.max_height * 16 / 9) // 2 * 2,
                              config.max_height)
        self._config = config
        self._ice = ice
        self._fd = fd
        self._node_id = node_id
        self._source = source
        self._encoder_name = "x264enc" if config.encoder == "x264" else "vah264lpenc"
        self._loop = None
        self._pipeline = None
        self._bus = None
        self._bus_fd = None
        self._webrtc = None
        self._stopped = False
        self._gathering_started = False
        # Future of the offer in progress. `stop()` waits for it before
        # deciding whether it must wait for the end of the gathering:
        # otherwise it would read `_gathering_started` before
        # `_create_offer_blocking` sets it, and would cut the pipeline during
        # `set-local-description` (spec 4.14).
        self._offer = None
        # Futures of the threads in progress for the answer and the
        # candidates. `stop()` waits for them: see `_track`.
        self._in_flight = set()
        # Every live GObject reference is kept here: otherwise SIGSEGV, spec 4.4.
        self._refs = []
        # appsink → appsrc bridge, repeat frame (spec 4.16).
        self._input = None
        self._relay = None
        self._caps_set = False
        # `_last_frame` is written by a GStreamer thread and read by the
        # asyncio loop: both go through this lock.
        self._lock = threading.Lock()
        self._last_frame = None
        # The buffer belongs to its sample. We keep the sample alive as long
        # as we keep the buffer, spec 4.4.
        self._last_sample = None
        self._repeat_handle = None
        # The bitrate ceiling, with x264 only (spec 4.17). `vah264lpenc` runs
        # at a constant quantizer and ignores `DESKRTC_BITRATE`.
        self._bucket = Bucket(config.bitrate) if config.encoder == "x264" else None
        # A real frame that arrived while the bucket was in debt. Kept with its
        # sample, like `_last_frame`, and under the same lock.
        self._pending_sample = None
        self._pending_frame = None
        # Lives in the asyncio loop only: the `appsink` thread never touches it.
        self._catch_up_handle = None
        # Built here, installed by `start()`: `apply_profile` changes THIS one
        # live, and the session may call it before the first frame.
        self._throttle = make_throttle(config.max_fps)
        # Number of repeat frames pushed. Read by the tests.
        self.repeats = 0
        # Real frames skipped in debt, and pending frames pushed later. Read by
        # the tests.
        self.skipped = 0
        self.caught_up = 0
        self.on_ice_candidate = None
        self.on_state_change = None
        self.on_error = None

    # --- construction ---

    def _description(self):
        c = self._config
        width, height = self._size
        if self._source == "pipewiresrc":
            source = (f"pipewiresrc fd={self._fd} path={self._node_id} "
                      "do-timestamp=true name=src ! video/x-raw")
        else:
            source = ("videotestsrc is-live=true pattern=ball name=src "
                      "! video/x-raw,format=BGRA,framerate=60/1")
        stage = encoder_stage(c)
        # Two branches in ONE single pipeline. The first ends on `input`, the
        # second starts from `relay`. The bridge between the two is in Python:
        # it re-emits the last frame after a silence (spec 4.16).
        #
        # `async=false` on `input` is mandatory: the source is live, it only
        # produces in PLAYING, and a sink waiting for a preroll would leave
        # the pipeline in PAUSED. `webrtcbin` handles its own asynchronous
        # state changes itself.
        #
        # `max-buffers=1 leaky-type=downstream` on `relay`: `webrtcbin` blocks
        # its pad as long as the connection is not established. Before the
        # bridge, that back-pressure went back up to the source. `input`
        # (`drop=true`) breaks it, so `relay` would stack up without limit:
        # 15 frames/s of NV12 1080p, that is 47 MB/s. We only keep the most
        # recent one; `downstream` throws the old ones away (verified).
        return (
            f"{source} "
            # `pixel-aspect-ratio=1/1` is NOT decorative. Without it,
            # `videoscale` keeps the aspect ratio by changing the PAR: a
            # 1920×1200 desktop scaled down to 1920×1080 comes out in PAR
            # 9/10, without any black bar (measured with `gst-launch-1.0 -v`).
            # The image is then squashed, the PAR travels all the way to the
            # SDP, and above all the page can no longer know where a desktop
            # pixel falls.
            #
            # With the PAR pinned, `add-borders` (true by default) does its
            # job: the image keeps its proportions and the rest is black.
            # Measured on one line of the same case: x=0..95 black, x=96..1823
            # image, x=1824..1919 black. `inject.py` removes exactly this
            # margin to find the desktop pixel back.
            f"! videoscale ! video/x-raw,width={width},height={height},"
            "pixel-aspect-ratio=1/1 "
            "! videoconvert n-threads=4 ! video/x-raw,format=NV12 "
            "! appsink name=input max-buffers=1 drop=true sync=false "
            "async=false emit-signals=true "
            "appsrc name=relay format=time is-live=true do-timestamp=true "
            "max-buffers=1 leaky-type=downstream "
            f"! {stage} "
            "! video/x-h264,profile=constrained-baseline "
            "! h264parse "
            "! rtph264pay config-interval=-1 aggregate-mode=zero-latency pt=96 "
            "! application/x-rtp,media=video,encoding-name=H264,payload=96 "
            "! webrtcbin name=wb latency=0")

    async def start(self):
        self._loop = asyncio.get_running_loop()
        if Gst.ElementFactory.find(self._encoder_name) is None:
            raise CaptureError(f"encoder element not found: {self._encoder_name}")
        try:
            self._pipeline = Gst.parse_launch(self._description())
        except Exception as exc:
            raise CaptureError(f"cannot build the pipeline: {exc}") from exc

        self._webrtc = self._pipeline.get_by_name("wb")
        # Literal IP address mandatory for STUN, spec 4.5.
        self._webrtc.set_property("stun-server", self._ice.stun_uri)
        for uri in self._ice.turn_uris:
            if not self._webrtc.emit("add-turn-server", uri):
                log.warning("TURN server refused by webrtcbin: %s", uri.split("@")[-1])

        ready = asyncio.Event()
        self._webrtc.connect("on-negotiation-needed",
                             lambda _e: self._to_loop(ready.set))
        self._webrtc.connect("on-ice-candidate", self._on_candidate)
        self._webrtc.connect("notify::connection-state", self._on_state)

        # References kept in an attribute: otherwise SIGSEGV, spec 4.4.
        self._input = self._pipeline.get_by_name("input")
        self._relay = self._pipeline.get_by_name("relay")
        self._input.connect("new-sample", self._on_sample)
        if self._bucket is not None:
            # The peer of the src pad of `relay` IS the sink pad of the
            # encoder: nothing sits between them. Every buffer that leaves the
            # encoder goes on the wire, real frame or copy alike.
            encoder = self._relay.get_static_pad("src").get_peer().get_parent_element()
            encoded = encoder.get_static_pad("src")
            encoded.add_probe(Gst.PadProbeType.BUFFER, self._count_encoded)
            self._refs.extend([encoder, encoded])
        # End of stream: the user stops the sharing from the KDE applet. It is
        # the `appsink` that sees it, not the bus: it CONSUMES the EOS event,
        # sets its `eos` property and emits this signal, without posting a
        # message. The pipeline only posts an EOS when ALL its sinks have
        # received one, and the `appsink` → `appsrc` bridge propagates nothing
        # towards `webrtcbin`, the second sink. Measured on a real pipeline.
        self._input.connect("eos", lambda _sink: self._signal_error("stream-ended"))

        source = self._pipeline.get_by_name("src")
        source.get_static_pad("src").add_probe(
            Gst.PadProbeType.BUFFER, self._throttle)

        # **The bus is read by the asyncio loop, through its file
        # descriptor.** `add_signal_watch` attaches a source to the default
        # GLib main context, and without a GLib.MainLoop (spec 4.3) nobody
        # iterates it: the signals NEVER leave (spec 4.15). A Python sync
        # handler did deliver, but PyGObject leaked one reference per
        # message to the element that posted it: the pipeline was never
        # finalised, libnice never closed its sockets, and the process died
        # of `Too many open files` after some twenty sessions. A message
        # POPPED from Python is released normally — measured, the pipeline
        # goes back to one reference.
        self._bus = self._pipeline.get_bus()
        self._bus_fd = self._bus.get_pollfd().fd
        self._loop.add_reader(self._bus_fd, self._drain_bus)

        if self._pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            await self.stop()
            raise CaptureError("the pipeline refused to go to PLAYING")

        try:
            await asyncio.wait_for(ready.wait(), timeout=15)
        except asyncio.TimeoutError as exc:
            await self.stop()
            raise CaptureError("webrtcbin never asked for a negotiation") from exc

        # One-way stream, spec 4.7.
        transceiver = self._webrtc.emit("get-transceiver", 0)
        if transceiver is None:
            await self.stop()
            raise CaptureError("webrtcbin exposes no transceiver")
        self._refs.append(transceiver)
        transceiver.set_property(
            "direction", GstWebRTC.WebRTCRTPTransceiverDirection.SENDONLY)

    # --- signalling ---

    async def create_offer(self):
        # Without this guard, `stop()` could cut the pipeline while the thread
        # is inside `set-local-description`: that is exactly the order that
        # makes the process abort (spec 4.14).
        if self._stopped or self._webrtc is None:
            raise CaptureError("create_offer after stop()")
        self._offer = self._loop.run_in_executor(None, self._create_offer_blocking)
        # `shield`: if the caller is cancelled, the thread stays inside
        # `set-local-description`. The future must stay alive so that `stop()`
        # can wait for it.
        return await asyncio.shield(self._offer)

    def _create_offer_blocking(self):
        promise = Gst.Promise.new()
        self._webrtc.emit("create-offer", None, promise)
        promise.wait()
        response = promise.get_reply()
        # These three references must stay alive until the SDP text is copied,
        # otherwise SIGSEGV. Spec 4.4.
        self._refs += [promise, response]
        offer = response.get_value("offer")
        self._refs.append(offer)
        text = offer.sdp.as_text()
        applied = Gst.Promise.new()
        self._webrtc.emit("set-local-description", offer, applied)
        applied.interrupt()
        # This is where libnice starts gathering. `stop()` must from now on
        # wait for the end of that gathering, see `_wait_for_gathering`.
        self._gathering_started = True
        return text

    async def set_answer(self, sdp):
        # An answer can arrive after the stop: we ignore it silently.
        if self._stopped or self._webrtc is None:
            return
        await self._track(
            self._loop.run_in_executor(None, self._apply_answer_blocking, sdp))

    def _apply_answer_blocking(self, sdp):
        # Local reference: `stop()` can set `self._webrtc` to None while this
        # thread works.
        webrtc = self._webrtc
        if webrtc is None:
            return
        ok, message = GstSdp.SDPMessage.new_from_text(sdp)
        if ok != GstSdp.SDPResult.OK:
            raise CaptureError("unreadable SDP answer")
        description = GstWebRTC.WebRTCSessionDescription.new(
            GstWebRTC.WebRTCSDPType.ANSWER, message)
        self._refs.append(description)
        promise = Gst.Promise.new()
        webrtc.emit("set-remote-description", description, promise)
        promise.interrupt()

    async def add_ice(self, candidate, mline):
        # A candidate can arrive after the stop: we ignore it silently.
        if self._stopped or self._webrtc is None:
            return
        webrtc = self._webrtc
        await self._track(self._loop.run_in_executor(
            None, lambda: webrtc.emit("add-ice-candidate", mline, candidate)))

    async def _track(self, future):
        """Keeps a thread future, and protects it from the cancellation.

        Cancelling the coroutine that waits does not stop the thread: it stays
        inside `set-remote-description` or `add-ice-candidate`. `stop()` would
        then cut the pipeline while that thread works, the exact order that
        makes the process abort (spec 4.14). `stop()` therefore waits for
        `_in_flight`, and `shield` keeps the future alive even if the caller
        gives up.
        """
        self._in_flight.add(future)
        future.add_done_callback(self._in_flight.discard)
        await asyncio.shield(future)

    # --- GStreamer callbacks, called from the GStreamer threads ---

    def _to_loop(self, function, *args):
        if self._loop is not None and not self._loop.is_closed():
            # We marshal `_run`, never the callback of the caller: the
            # reference would be frozen at queuing time, and `stop()` could no
            # longer cancel it.
            self._loop.call_soon_threadsafe(self._run, function, *args)

    def _run(self, function, *args):
        # Called in the asyncio loop. A callback queued before `stop()`
        # arrives after it: it must return at once, otherwise it writes into a
        # WebSocket that `stop()` has just closed.
        if self._stopped or function is None:
            return
        function(*args)

    def _on_sample(self, sink):
        """A real frame comes out of the capture. Called by a GStreamer thread.

        It crosses the bridge towards the encoder, and resets the repeat timer
        to zero (spec 4.16). With x264, while the bucket is in debt, it does
        NOT cross: it becomes the pending frame, which replaces an older one,
        and the asyncio loop pushes it once the debt is paid (spec 4.17).
        Fewer frames, never blurred ones.
        """
        if self._stopped or self._relay is None:
            return Gst.FlowReturn.OK
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        if not self._caps_set:
            # The caps come from the FIRST sample: `relay` cannot guess them,
            # and without them the encoder refuses the buffer.
            self._relay.set_property("caps", sample.get_caps())
            self._caps_set = True
        with self._lock:
            pushed = self._bucket is None or self._bucket.level() >= 0
            if pushed:
                self._last_sample = sample
                self._last_frame = sample.get_buffer()
                self._push(self._last_frame)
                self._pending_sample = self._pending_frame = None
            else:
                self._pending_sample = sample
                self._pending_frame = sample.get_buffer()
                self.skipped += 1
        if self._bucket is not None:
            self._to_loop(self._sync_catch_up)
        if pushed and self._config.repeat_ms:
            self._to_loop(self._arm_repeat)
        return Gst.FlowReturn.OK

    def _count_encoded(self, _pad, info):
        """Spends every encoded buffer from the bucket. Called by the encoder thread."""
        with self._lock:
            self._bucket.spend(info.get_buffer().get_size())
        return Gst.PadProbeReturn.OK

    def _sync_catch_up(self):
        """Arms or cancels the catch-up timer. Called in the asyncio loop.

        The `appsink` thread only hands the decision over: the loop reads the
        pending frame itself. A flag read on that thread could be stale by the
        time a cancel runs, and leave a pending frame without a timer on a
        frozen screen — the repeat would not save it, since it copies the last
        PUSHED frame.
        """
        with self._lock:
            pending = self._pending_frame is not None
            delay = self._bucket.seconds_to_zero()
        if pending and self._catch_up_handle is None:
            self._catch_up_handle = self._loop.call_later(delay, self._catch_up)
        elif not pending and self._catch_up_handle is not None:
            self._catch_up_handle.cancel()
            self._catch_up_handle = None

    def _catch_up(self):
        """Pushes the pending frame once the debt is paid. Called in the asyncio loop.

        A pending frame is never lost: the phone always ends on the latest
        state of the screen (spec 4.17). The pushed frame restarts the repeat
        timer, like a real one: the decoder needs one more frame to show it.
        """
        self._catch_up_handle = None
        if self._stopped or self._relay is None:
            return
        with self._lock:
            if self._pending_frame is None:
                return
            if self._bucket.level() < 0:
                # A copy or a keyframe spent more meanwhile: wait again.
                self._catch_up_handle = self._loop.call_later(
                    self._bucket.seconds_to_zero(), self._catch_up)
                return
            self._last_sample, self._last_frame = self._pending_sample, self._pending_frame
            self._pending_sample = self._pending_frame = None
            self._push(self._last_frame)
        self.caught_up += 1
        if self._config.repeat_ms:
            self._arm_repeat()

    def apply_profile(self, kbps: int | None, fps: int) -> None:
        """Changes both ceilings live. Called in the asyncio loop.

        No restart of the pipeline, no new negotiation: the throttle and the
        bucket are read by the GStreamer threads at every frame. `kbps` is
        ignored without a bucket (`va`, which has no bitrate ceiling).

        **The catch-up timer follows the new rate** (quality slider, 2). It
        was armed for the debt at the OLD rate, and nothing else re-arms an
        armed timer: `_sync_catch_up` only arms one when none is, and a frozen
        screen brings no frame anyway. Without this, raising the quality while
        a pending frame waits kept the old delay — 3.34 s instead of 0.46 s.
        """
        self._throttle.set_max_fps(fps)
        if self._bucket is None:
            return
        with self._lock:
            self._bucket.set_rate(kbps)
            delay = self._bucket.seconds_to_zero()
        if self._catch_up_handle is not None:
            self._catch_up_handle.cancel()
            self._catch_up_handle = self._loop.call_later(delay, self._catch_up)

    def _push(self, buffer):
        """Pushes a copy of the buffer towards `relay`. The lock is already held.

        The timestamps are reset to zero: `do-timestamp=true` timestamps at
        push time. Without that, the repeat frame would carry the time of the
        original frame, and the encoder would reject it.
        """
        copy = buffer.copy()
        copy.pts = copy.dts = copy.duration = Gst.CLOCK_TIME_NONE
        self._relay.emit("push-buffer", copy)

    def _arm_repeat(self):
        """Resets the timer to zero. Called in the asyncio loop."""
        if self._repeat_handle is not None:
            self._repeat_handle.cancel()
        self._repeat_handle = self._loop.call_later(
            self._config.repeat_ms / 1000, self._repeat)

    def _repeat(self):
        """Re-emits the last PUSHED frame. Called in the asyncio loop.

        ONE single time per silence: we do not rearm the timer. The decoder of
        the phone then displays the frame that was stuck, and a frozen screen
        costs nothing any more (spec 4.16). A skipped frame does not restart
        the timer, since it reaches no decoder; a caught-up frame does (4.17).
        """
        self._repeat_handle = None
        if self._stopped or self._relay is None:
            return
        with self._lock:
            if self._last_frame is None:
                return
            self._push(self._last_frame)
        self.repeats += 1

    def _on_candidate(self, _element, mline, candidate):
        if self.on_ice_candidate:
            self._to_loop(self.on_ice_candidate, mline, candidate)

    def _on_state(self, element, _pspec):
        state = element.get_property("connection-state").value_nick
        if state == "connected" and self._config.repeat_ms:
            # The connection has just been established. During the handshake,
            # `webrtcbin` blocked its pad and `relay` (leaky) kept only the
            # last frame; the single repeat of that silence has already been
            # fired. Without this rearming, the screen would stay frozen until
            # the next gesture of the user (spec 4.16).
            self._to_loop(self._arm_repeat)
        if self.on_state_change:
            self._to_loop(self.on_state_change, state)

    def _drain_bus(self):
        """Reads what the bus holds. Called by the asyncio loop.

        `pop_filtered` DISCARDS every message of another type on its way, so
        the queue is empty when it returns `None`: a message left there would
        hold a reference to its element until the pipeline is finalised, and
        the pipeline would then never be.
        """
        if self._bus is None:
            return
        wanted = Gst.MessageType.ERROR | Gst.MessageType.EOS
        while (message := self._bus.pop_filtered(wanted)) is not None:
            # `message.type` is a flag type: it has no `value_nick` attribute.
            if message.type is Gst.MessageType.ERROR:
                error, details = message.parse_error()
                log.error("GStreamer error: %s (%s)", error.message, details)
                self._signal_error("pipeline-error")
            elif message.type is Gst.MessageType.EOS:
                # Safety net only. In practice this message never arrives:
                # the real source of `stream-ended` is the `eos` signal of the
                # `appsink`, connected in `start()`. The pipeline only posts
                # an EOS when ALL its sinks have received one, and the
                # `appsink` → `appsrc` bridge propagates none towards
                # `webrtcbin`.
                self._signal_error("stream-ended")

    def _signal_error(self, reason):
        if self.on_error:
            self._to_loop(self.on_error, reason)

    # --- stop ---

    async def _wait_for_gathering(self, timeout=8.0):
        """Waits for `ice-gathering-state == complete`.

        Putting the pipeline into NULL while libnice is still gathering makes
        the process ABORT, inside `nice_candidate_free`. Measured in spec
        4.14: 5 crashes out of 10 without this wait, 0 out of 10 with it.
        """
        if self._webrtc is None or not self._gathering_started:
            # `set-local-description` never happened: libnice has started
            # nothing, so there is nothing to wait for. Without this test,
            # `stop()` would burn its 8 seconds of guard on every error path
            # before `create_offer`.
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            state = self._webrtc.get_property("ice-gathering-state")
            if state.value_nick == "complete":
                return
            await asyncio.sleep(0.1)
        log.warning("ICE gathering not finished after %.0f s, stopping anyway", timeout)

    async def stop(self):
        if self._stopped:
            return
        self._stopped = True
        # Before any `await`: a timer left armed would push a frame into an
        # already cut pipeline.
        if self._repeat_handle is not None:
            self._repeat_handle.cancel()
            self._repeat_handle = None
        if self._catch_up_handle is not None:
            self._catch_up_handle.cancel()
            self._catch_up_handle = None
        self.on_ice_candidate = self.on_state_change = self.on_error = None
        if self._offer is not None:
            # Lets `_create_offer_blocking` finish. Cutting the pipeline
            # during `set-local-description` is the order that makes the
            # process abort (spec 4.14), and `_gathering_started` would not be
            # set yet at the moment of deciding whether to wait for the
            # gathering.
            await asyncio.gather(self._offer, return_exceptions=True)
            self._offer = None
        if self._in_flight:
            # These threads may be inside webrtcbin. Cutting the pipeline now
            # would make the process abort (spec 4.14).
            await asyncio.gather(*self._in_flight, return_exceptions=True)
            self._in_flight.clear()
        if self._pipeline is not None:
            if self._bus_fd is not None:
                self._loop.remove_reader(self._bus_fd)
                self._bus_fd = None
            await self._wait_for_gathering()
            self._pipeline.set_state(Gst.State.NULL)
            # What the bus received since the reader went away — the change
            # to NULL posts its own — holds references to the elements.
            # Flushing drops it, and the bus refuses whatever comes after.
            if self._bus is not None:
                self._bus.set_flushing(True)
                self._bus = None
            self._pipeline = None
        self._webrtc = None
        self._input = self._relay = None
        # After `NULL`, the GStreamer threads are stopped: nobody touches
        # these references any more.
        with self._lock:
            self._last_frame = self._last_sample = None
            self._pending_frame = self._pending_sample = None
        self._refs.clear()
