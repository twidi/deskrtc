"""One client connection, from start to finish.

The only caller of `turn.py`, `portal.py` and `capture.py`. Guarantees the
cleanup on every path, including the error paths of spec 8.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging

from aiohttp import WSMsgType

from . import keys
from .capture import CaptureError, VideoSender, encoded_size
from .clipboard import Clipboard
from .config import Config
from .inject import Injector
from .portal import PortalError, ScreenCastPortal
from .quality import profiles
from .screen import SleepInhibitor, wake_screen
from .signaling import keep_candidate, send, send_error
from .turn import get_ice_config

log = logging.getLogger(__name__)

DEAD_STATES = ("failed", "disconnected", "closed")

# Seconds granted to the last error message. On a socket that is dead at the
# network level, `send_json` can wait forever for the send buffer to drain:
# the cleanup that follows must never depend on this message.
ERROR_SEND_TIMEOUT = 2.0


async def _despite_cancellation(coro) -> None:
    """Carries `coro` to the end, even if the calling task is cancelled.

    `shield` alone is not enough: the inner task might never have started. We
    therefore wait for it a second time before propagating the cancellation.
    """
    task = asyncio.ensure_future(coro)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.wait([task])
        raise


class Session:
    def __init__(self, config: Config, portal_factory=ScreenCastPortal,
                 sender_factory=VideoSender, ice_getter=get_ice_config,
                 wake=wake_screen, inhibitor_factory=SleepInhibitor,
                 injector_factory=Injector,
                 clipboard_factory=Clipboard):
        self._config = config
        self._injector_factory = injector_factory
        self._clipboard_factory = clipboard_factory
        # Built at the first press, and not before: a session where nobody
        # asks for the clipboard never opens a second bus connection (28).
        self._clipboard = None
        self._portal_factory = portal_factory
        self._sender_factory = sender_factory
        self._ice_getter = ice_getter
        self._wake = wake
        self._inhibitor_factory = inhibitor_factory
        self._done = asyncio.Event()
        self._end_reason = None
        self._failure_task = None
        self._finished = False
        self._offer_sent = False
        self._pending_candidates = []
        # The profiles of the Quality slider (quality slider, 1). Every
        # session starts on the default one: a new client replaces the
        # session, and the page then sends its remembered choice.
        self._profiles, self._current = profiles(config)
        self._by_id = {p.id: p for p in self._profiles}
        # Strong references: asyncio keeps none, and the garbage collector can
        # cancel a task that is running.
        self._tasks = set()

    async def run(self, ws) -> None:
        portal = None
        sender = None
        inhibitor = None
        # Pre-initialised like the three above, and for the same reason: the
        # cleanup below reads it on every path of failure. It is only assigned
        # after `open_screencast()`, so a `PortalError` would otherwise raise
        # `UnboundLocalError` in the `finally` — and take the release of the
        # inhibitor and the closing of the portal down with it.
        injector = None
        try:
            ice = await self._ice_getter(self._config)
            await send(ws, {"type": "ice-servers", "servers": ice.browser_servers})

            if self._config.wake_screen:
                # BEFORE the portal: screen off, KWin composes black, and the
                # very first frame would leave black. `screen.py` never
                # raises: a screen that refuses to turn back on must not
                # prevent the session.
                await self._wake()
                inhibitor = self._inhibitor_factory()
                await inhibitor.inhibit()

            portal = self._portal_factory(self._config)
            stream = await portal.open_screencast()
            # **The size of the video follows the screen** (30), under the
            # ceiling of `DESKRTC_MAX_HEIGHT`. Computed once, here, and given
            # to BOTH: the pipeline encodes it, and the injector converts
            # against it. Two answers to the same question would be two
            # answers to disagree about, and the pointer would land beside
            # what the user aimed at.
            size = encoded_size(stream.width, stream.height,
                                self._config.max_height)
            log.info("stream %dx%d encoded as %dx%d",
                     stream.width, stream.height, *size)
            # Two spaces: the stream carries the real resolution of the
            # desktop, the page measures in the video resized by `capture.py`.
            # `inject.py` converts; here we only give it both.
            injector = self._injector_factory(
                portal, stream.node_id,
                (stream.width, stream.height),
                size,
                active=self._config.allow_input)

            sender = self._sender_factory(
                self._config, ice, fd=stream.fd, node_id=stream.node_id,
                size=size)
            sender.on_ice_candidate = lambda mline, cand: self._outgoing(ws, mline, cand)
            sender.on_state_change = self._state_change
            sender.on_error = self._error
            await sender.start()
            # The journal says what runs: the default now, every change later.
            log.info("quality: %s", self._current.describe())

            sdp = await sender.create_offer()
            await send(ws, {"type": "offer", "sdp": sdp})
            # The offer must leave BEFORE any candidate. The ICE gathering
            # starts as soon as `set-local-description` runs, inside
            # `create_offer`, and the browser rejects `addIceCandidate` as
            # long as it has no remote description.
            self._offer_sent = True
            for mline, candidate in self._pending_candidates:
                self._emit(ws, mline, candidate)
            self._pending_candidates.clear()
            # AFTER the offer: the page builds its slider from this, and the
            # offer is what the page waits for first.
            await send(ws, self._quality_message())

            await self._loop(ws, sender, injector)

        except PortalError as exc:
            await send_error(ws, exc.reason)
        except CaptureError as exc:
            log.error("cannot capture: %s", exc)
            await send_error(ws, "capture-failed")
        finally:
            # No callback must act any more: GStreamer may have marshalled
            # some before `stop()`, and they arrive after this point.
            self._finished = True
            if self._tasks:
                for task in self._tasks:
                    task.cancel()
                await asyncio.gather(*self._tasks, return_exceptions=True)
                self._tasks.clear()
            if self._failure_task is not None:
                self._failure_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._failure_task
            try:
                # FIRST of the cleanups, and protected like the others. A
                # button left down turns the desktop into a selection tool,
                # in front of nobody. Everything that follows waits: the
                # error message is bounded, `sender.stop()` takes up to 8 s,
                # and a `SIGTERM` in the middle of a drag would cancel a
                # plain `await` here.
                if injector is not None:
                    await _despite_cancellation(injector.release_all())
            finally:
                try:
                    if self._end_reason:
                        # BEFORE `sender.stop()`: the stop waits up to 8 s for
                        # the end of the ICE gathering, and the closing of the
                        # portal follows. The client must know the reason at
                        # once, otherwise the WebSocket can die before. After
                        # the cancellation of the in-flight sends, however:
                        # two concurrent writes would interleave their frames.
                        # Bounded and protected: this message is best effort,
                        # the cleanup below must never depend on it.
                        with contextlib.suppress(Exception):
                            await asyncio.wait_for(
                                send_error(ws, self._end_reason),
                                timeout=ERROR_SEND_TIMEOUT)
                finally:
                    try:
                        if sender is not None:
                            await sender.stop()
                    finally:
                        # Nested and protected, like the closing of the
                        # portal: the send above and `stop()` can raise or be
                        # cancelled (the stop waits up to 8 s for the end of
                        # the ICE gathering, and aiohttp re-cancels the
                        # handlers after `shutdown_timeout`). Without this,
                        # the inhibition would outlive the session, and the
                        # screen would never go back to sleep.
                        try:
                            if inhibitor is not None:
                                # BEFORE the closing of the portal: the latter
                                # can take time, and the inhibition must fall
                                # first.
                                await _despite_cancellation(
                                    inhibitor.release())
                        finally:
                            if portal is not None:
                                # Without this protection, the ScreenCast
                                # session and its fd would leak.
                                await _despite_cancellation(portal.close())
            if self._clipboard is not None:
                # Its bus connection outlives nothing: the next session opens
                # its own (28).
                await _despite_cancellation(self._clipboard.close())
            log.info("session finished")

    async def _loop(self, ws, sender, injector) -> None:
        """Reads the WebSocket until it closes, or until an internal stop."""
        read = asyncio.create_task(self._read(ws, sender, injector))
        wait_done = asyncio.create_task(self._done.wait())
        try:
            await asyncio.wait({read, wait_done},
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            # We cancel BOTH before waiting: otherwise, an exception raised by
            # `read` would propagate before the cancellation of `wait_done`,
            # which would outlive the session.
            for task in (read, wait_done):
                task.cancel()
            for result in await asyncio.gather(read, wait_done,
                                               return_exceptions=True):
                if (isinstance(result, BaseException)
                        and not isinstance(result, asyncio.CancelledError)):
                    raise result

    async def _read(self, ws, sender, injector) -> None:
        async for message in ws:
            if getattr(message, "type", WSMsgType.TEXT) is not WSMsgType.TEXT:
                continue
            try:
                payload = message.json()
            except ValueError:
                log.warning("unreadable WebSocket message, ignored")
                continue
            # The client is not trusted: anything that is not an object, or
            # that misses a field, is ignored.
            if not isinstance(payload, dict):
                log.warning("invalid WebSocket message, ignored")
                continue
            kind = payload.get("type")
            if kind == "answer":
                sdp = payload.get("sdp")
                if not isinstance(sdp, str):
                    log.warning("answer without SDP, ignored")
                    continue
                await sender.set_answer(sdp)
            elif kind == "ice":
                candidate = payload.get("candidate")
                if not isinstance(candidate, str):
                    log.warning("ICE candidate without text, ignored")
                    continue
                mline = payload.get("mline", 0)
                # `mline` goes as it is into `add-ice-candidate`, which expects
                # an integer. `bool` is an `int` in Python, but not a media
                # line index: it is refused too.
                if not isinstance(mline, int) or isinstance(mline, bool):
                    log.warning("ICE candidate with a non-integer mline, ignored")
                    continue
                await sender.add_ice(candidate, mline)
            elif kind == "pointer":
                # `injector.move` validates, clamps and caps: the content of
                # `payload` goes as it is, without a double check.
                await injector.move(payload.get("x"), payload.get("y"))
            elif kind == "scroll":
                # `injector.scroll` validates, bounds and caps: the content
                # of `payload` goes as it is, like a `pointer`.
                await injector.scroll(payload.get("dx"), payload.get("dy"),
                                      payload.get("x"), payload.get("y"))
            elif kind == "button":
                # `press` is read STRICTLY: anything that is not a boolean is
                # a broken client, and guessing would risk a button that
                # stays down on the desktop. The name, the coordinates and
                # the rate are checked by `injector.button`, which holds the
                # only translation table of the codes.
                press = payload.get("press")
                if not isinstance(press, bool):
                    log.warning("button without a press state, ignored")
                    continue
                await injector.button(payload.get("button"), press,
                                      payload.get("x"), payload.get("y"))
            elif kind == "text":
                # `too-long` is checked HERE and not in the injector: it is
                # about the message, not about the keyboard. The order of the
                # checks is fixed (24.9), so the page always reads the same
                # sentence for the same trouble.
                text = payload.get("text")
                if not isinstance(text, str):
                    log.warning("text without a string, ignored")
                    continue
                if len(text) > keys.MAX_TEXT:
                    await self._typed(ws, "text", 0, len(text), "too-long")
                    continue
                sent, dropped, reason = await injector.type_text(text)
                await self._typed(ws, "text", sent, dropped, reason)
            elif kind == "clipboard":
                # **One direction** (28). The page asks, the PC answers. The
                # way back needs no message: a text pasted into the box and
                # sent is already the clipboard of the phone going the other
                # way.
                if self._clipboard is None:
                    self._clipboard = self._clipboard_factory()
                text, reason = await self._clipboard.read()
                await send(ws, {"type": "clipboard", "text": text,
                                "reason": reason})
            elif kind == "chord":
                # The names are validated here, by the same table the injector
                # would use. A message that does not pass is BROKEN, so it
                # gets no answer at all: a client that cannot form a message
                # will not read one either, and the page never sends one.
                codes = keys.chord_codes(payload.get("mods"),
                                         payload.get("key"))
                if codes is None:
                    # **A constant sentence, like every other refusal here.**
                    # Interpolating the payload was the only place in this
                    # loop that put client data in a log record: a `mods` of
                    # two megabytes wrote a line of two megabytes, and this
                    # path takes no token and never reaches the `_log_once`
                    # of `inject.py`, so nothing bounded the rate. A loop at
                    # socket speed filled the disk of the PC.
                    log.warning("chord with unknown names, ignored")
                    continue
                sent, dropped, reason = await injector.chord(*codes)
                await self._typed(ws, "chord", sent, dropped, reason)
            elif kind == "quality":
                # Only an id of the list of this server is ever applied. The
                # type is checked BEFORE the lookup: a list or an object is
                # unhashable, and the lookup would raise and end the session.
                # A constant sentence, like every other refusal here.
                wanted = payload.get("profile")
                profile = (self._by_id.get(wanted)
                           if isinstance(wanted, str) else None)
                if profile is None:
                    log.warning("quality with an unknown profile, ignored")
                    continue
                if profile != self._current:
                    sender.apply_profile(profile.kbps, profile.fps)
                    self._current = profile
                    log.info("quality: %s", profile.describe())
                # Answered even when nothing changed: the page always paints
                # what the server applies.
                await send(ws, self._quality_message())
            else:
                log.debug("message ignored: %r", kind)

    def _quality_message(self) -> dict:
        """The profiles of this server, and the one it applies (quality slider, 3)."""
        return {"type": "quality",
                "profiles": [p.as_json() for p in self._profiles],
                "current": self._current.id}

    async def _typed(self, ws, kind: str, sent: int, dropped: int,
                     reason: str | None) -> None:
        """Answers a `text` or a `chord`. The only answer to an input message.

        `kind` says which was answered. The page could pair them by order —
        the socket keeps it and this loop is serial — but a field costs one
        word and a guess costs a whole class of bug (24.9).
        """
        await send(ws, {"type": "typed", "kind": kind, "sent": sent,
                        "dropped": dropped, "reason": reason})

    # --- callbacks from capture.py, already marshalled into this loop ---

    def _outgoing(self, ws, mline, candidate) -> None:
        if self._finished or not keep_candidate(candidate, self._config):
            return
        if not self._offer_sent:
            self._pending_candidates.append((mline, candidate))
            return
        self._emit(ws, mline, candidate)

    def _emit(self, ws, mline, candidate) -> None:
        task = asyncio.create_task(
            send(ws, {"type": "ice", "candidate": candidate, "mline": mline}))
        self._tasks.add(task)
        task.add_done_callback(self._send_done)

    def _send_done(self, task) -> None:
        """Removes the finished task, and READS its exception.

        `signaling.py` closes the WebSocket right after the session: a send in
        flight can end on `ConnectionResetError`. Without this read, asyncio
        logs "Task exception was never retrieved" when the task is destroyed.
        This exception has no consequence: the session is already finishing.
        """
        self._tasks.discard(task)
        if task.cancelled():
            return
        exception = task.exception()
        if exception is not None:
            log.debug("ICE candidate send abandoned: %r", exception)

    def _state_change(self, state: str) -> None:
        if self._finished:
            return
        log.info("connection state: %s", state)
        if state in DEAD_STATES:
            if self._failure_task is None:
                self._failure_task = asyncio.create_task(self._stop_after_delay())
        elif self._failure_task is not None:
            # The connection is back: we cancel the deferred stop.
            self._failure_task.cancel()
            self._failure_task = None

    async def _stop_after_delay(self) -> None:
        await asyncio.sleep(self._config.ice_fail_delay)
        log.warning("connection lost, stopping the session")
        self._end_reason = "connection-failed"
        self._done.set()

    def _error(self, reason: str) -> None:
        if self._finished:
            return
        self._end_reason = reason
        self._done.set()
