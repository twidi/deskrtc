"""Pointer injection into the desktop, through the RemoteDesktop portal.

This module does not speak D-Bus: it receives a portal object and calls its
`notify_input` method. All it holds is the **policy** — space conversion,
clamping, validation, rate ceiling, master switch. That is what makes it
testable without a session bus.

**Two coordinate spaces, and they are not the same one.**

The page measures its coordinates in the video it RECEIVES: `videoWidth` ×
`videoHeight`, that is `DESKRTC_WIDTH` × `DESKRTC_HEIGHT`, because
`capture.py` inserts a `videoscale`. The portal, for its part, expects the
coordinates that `size` announces on the stream.

On a 1920×1080 desktop with the default settings, the two coincide, and
nothing shows. On a 2560×1440 desktop, aiming at the middle would send 960
instead of 1280: the right quarter of the desktop would become unreachable.
The conversion is therefore mandatory.

**It depends on a setting of `capture.py`.** The `videoscale` there carries
`pixel-aspect-ratio=1/1`, which makes real black bars appear when the aspect
ratios differ. Without that setting, `videoscale` changes the PAR instead of
adding bars (measured), and the computation below would be wrong. The two
hold together.

A remark on the scale: it does not matter whether `size` is the resolution of
the PipeWire buffers or a smaller logical size (HiDPI screen). Both describe
the SAME screen, so the same aspect ratio, and it is the ratio that decides
the geometry of the bars. The result comes out in the space of `size`, which
is the one the portal expects.

**Known limit.** The size of the stream is read once, when the session opens.
Changing the desktop resolution DURING a session would falsify the conversion
and the clamping, with nothing to signal it: `capture.py` pins the output to
`DESKRTC_WIDTH` × `DESKRTC_HEIGHT`, so the page sees no change. The page then
has to be reloaded. The case has not been measured, and it does not happen
during ordinary troubleshooting.

The client is not trusted. It is authenticated (signed cookie, spec 12), but
a buggy browser or a modified page can send anything. Nothing that arrives
here must be able to leave the desktop, loop, or bring the video session down.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time

from . import keys

log = logging.getLogger(__name__)

#: Moves accepted per second, in steady state.
#:
#: The ceiling ONLY serves to bound a broken or hostile client. The page sends
#: at most one per frame, so at most the refresh rate of the screen: 60 Hz on
#: an ordinary phone, 120 Hz on a recent one, 240 Hz and beyond on a gaming
#: desktop screen. It must stay **above** all of that, with margin: at the
#: exact frequency of the ceiling, the bucket stops filling up and the last
#: move of a gesture can be lost.
#:
#: 480 leaves a factor of two against the fastest screen we have seen, and
#: costs nothing: the ceiling only bites on a client that invents messages,
#: and that one is bounded by the bucket anyway.
MAX_RATE = 480.0

#: Moves that a burst can exceed the ceiling by, before it bites.
#:
#: A token bucket, not a minimum interval. The difference matters: the ceiling
#: measures the ARRIVAL time, and TCP coalesces. Two moves emitted 8 ms apart
#: can arrive 2 ms apart after a tunnel over a mobile network. A minimum
#: interval would throw one away — and if it were the last one of a gesture,
#: it would be lost for good: the page never resends a position it believes
#: sent, so the cursor would stay next to the target. The bucket absorbs the
#: burst and only caps the duration.
MAX_BURST = 60.0

#: Seconds granted to ONE injection.
#:
#: `session.py` reads the WebSocket serially: a D-Bus call that does not come
#: back would freeze the reading of the `answer` and the `ice`. A call to the
#: portal is counted in milliseconds, so half a second is already very
#: generous — and that is so much less read loop blocked when the portal stops
#: answering at all.
INJECT_TIMEOUT = 0.5

#: Consecutive failures after which the injection goes into cooldown.
#:
#: The timeout above bounds ONE call, not their sequence. A portal that stops
#: answering would cost `INJECT_TIMEOUT` per message, serially in the read
#: loop: the page sends up to sixty per second.
MAX_FAILURES = 5

#: Seconds of the FIRST cooldown, after the breaker opens.
COOLDOWN_AFTER_FAILURES = 10.0

#: Ceiling of the cooldown, which doubles on every reopening.
#:
#: A constant cooldown is not enough. The breaker closes again at the
#: deadline, spends `MAX_FAILURES × INJECT_TIMEOUT` again blocking the
#: reading, then reopens: the duty cycle stays fixed, indefinitely. By
#: doubling, the cost falls to almost nothing in a minute, while still picking
#: up a portal that has come back to itself without reloading the page.
MAX_COOLDOWN = 120.0

#: Seconds between two log lines of the SAME cause.
#:
#: A simple "already said" flag is not enough, in either direction. Set for
#: good, it silenced a permanent failure that happened after a brief one.
#: Rearmed on every success, it let a BLINKING portal write one line per
#: failure — the breaker never arms, since it requires five consecutive
#: failures. Measured: 1000 lines for 1000 success/failure alternations.
#:
#: Time settles both: a failure that lasts speaks only once a minute, and a
#: failure that comes back long after speaks again.
LOG_INTERVAL = 60.0

#: Button codes of `linux/input-event-codes.h`, by name.
#:
#: **A name on the wire, never a code.** This table is the only translation,
#: and every other word is refused. The WebSocket is open to a client that is
#: authenticated but not trusted (see the note at the top of this module): an
#: integer taken as it comes would let it press ANY code of the evdev space —
#: a tablet button, `BTN_TOUCH`, a joystick axis — on a real desktop.
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}

#: Pixels of content that ONE unit of `NotifyPointerAxis` moves.
#:
#: **Measured on 2026-09-12** with `.local/probes/probe_pointer_axis.py`, reading the
#: `wheel` event inside Chrome: `dy=1` gives `deltaY=-12`, `dy=10` gives
#: `-120` — exactly one notch of a wheel — and `dy=1000` gives `-12000`.
#: Linear from 0.5 to 1000, with no threshold, no acceleration and no cap.
#:
#: The factor belongs to the COMPOSITOR, not to the browser: KWin converts the
#: value of the portal into `wl_pointer.axis`, whose unit the Wayland protocol
#: defines as surface-local pixels, so every Wayland client sees the same
#: thing. It lives here, with the other properties of the portal, and not in
#: the page: a browser carrying a constant of KWin would be a browser to
#: correct the day the compositor changes.
PIXELS_PER_AXIS_UNIT = 12.0

#: Sign to apply to each axis, measured on both signs of both axes.
#:
#: The portal inverts the VERTICAL on its way to `wl_pointer` and not the
#: horizontal: `dy=100` arrives as `deltaY=-1200` in the client, while
#: `dx=100` arrives as `deltaX=+1200`. So a travel of the content that goes
#: down — positive, in the convention of a screen — is sent as it is, and a
#: travel that goes right is sent negated.
#:
#: That asymmetry reads like a typo and it is not. It is measured, and the
#: tests pin one sign each.
AXIS_SIGN_X = -1.0
AXIS_SIGN_Y = 1.0

#: Fallback bound, when the size of the stream is unknown.
#:
#: Far beyond any screen, far below `1e308`. It only serves not to hand any
#: `double` at all to the compositor.
ABSOLUTE_BOUND = 65536.0


class Injector:
    """Moves the desktop cursor, from the coordinates of the page.

    @param portal    object carrying `notify_input(member, signature, args)`
    @param node_id   identifier of the PipeWire stream, destination space
    @param stream    `(width, height)` of the stream, `(0, 0)` if the portal
                     does not announce it
    @param page      `(width, height)` of the video received by the page,
                     that is the space of the expected coordinates
    @param active    `False` ignores everything, see `DESKRTC_INPUT`
    """

    def __init__(self, portal, node_id: int, stream, page, *,
                 active: bool = True, max_rate: float = MAX_RATE,
                 max_burst: float = MAX_BURST, clock=time.monotonic):
        self._portal = portal
        self._node_id = node_id
        self._width, self._height = stream
        self._active = active
        self._rate = max_rate
        self._burst = max_burst
        self._clock = clock
        self._tokens = max_burst
        self._last = clock()
        #: Instant of the last log line, per cause. At the refresh rate of the
        #: screen, a closed portal or a broken client would fill the log of
        #: the PC in a few seconds.
        self._last_logged = {}
        #: Breaker: consecutive failures, instant of resumption, and duration
        #: of the next cooldown, which doubles as long as the failure lasts.
        self._failures = 0
        self._cooldown_until = None
        self._next_cooldown = COOLDOWN_AFTER_FAILURES
        self._factor, self._margin_x, self._margin_y = self._fit(page)
        #: Codes of the buttons we believe are DOWN on the desktop. The last
        #: guard against a desktop where everything becomes a selection, in
        #: front of nobody: `release_all` reads it at the end of the session.
        self._pressed = set()
        #: Keysyms and evdev codes believed to be down, kept APART.
        #:
        #: The two spaces overlap and a single set of integers could not tell
        #: them apart: 97 is `a` as a keysym and `KEY_RIGHTCTRL` as a code, 46
        #: is a full stop and `KEY_C`, 32 is a space and `KEY_D`. An `a`
        #: released as evdev 97 would open the right Control and leave the `a`
        #: down, repeating every 40 ms — exactly what `release_all` exists to
        #: stop (24.9).
        self._keysyms = set()
        self._codes = set()

    def _fit(self, page):
        """Factor and margins of the `videoscale` the page sees, or `(0, 0, 0)`.

        With `pixel-aspect-ratio=1/1` in the caps (see `capture.py`),
        `videoscale` keeps the aspect ratio and pads with black bars. The
        desktop therefore occupies a CENTRED rectangle in the received image.
        Finding the desktop pixel back requires removing the margin BEFORE
        dividing.

        On a 1920×1200 desktop scaled down to 1920×1080, `factor = 0.9` and
        `margin_x = 96`. Dividing without removing the margin would shift the
        cursor by 106.67 px, everywhere and by the same amount.

        Factor of zero when a size is missing: we do not convert at random.
        """
        page_w, page_h = page
        if min(self._width, self._height, page_w, page_h) <= 0:
            if self._width > 0 or self._height > 0:
                log.warning("page size unknown: the pointer coordinates "
                            "will not be converted")
            return 0.0, 0.0, 0.0
        factor = min(page_w / self._width, page_h / self._height)
        return (factor,
                (page_w - factor * self._width) / 2,
                (page_h - factor * self._height) / 2)

    def _to_stream(self, x: float, y: float) -> tuple[float, float]:
        """Coordinates of the page → coordinates of the PipeWire stream."""
        if self._factor <= 0:
            return float(x), float(y)
        return ((x - self._margin_x) / self._factor,
                (y - self._margin_y) / self._factor)

    def _clamp(self, value: float, size: int) -> float:
        """Clamps a coordinate to the image.

        `size - 1`: the rightmost pixel of an image of 1920 carries the
        abscissa 1919.

        Unknown size (0): the portal did not announce `size`, we cannot clamp
        to the screen. We still clamp to `ABSOLUTE_BOUND`. "The compositor
        clamps on its side" is likely, but it is not measured, and a hostile
        client can send `1e308`.
        """
        if size <= 0:
            return min(ABSOLUTE_BOUND, max(-ABSOLUTE_BOUND, value))
        return min(float(size - 1), max(0.0, value))

    def _usable(self, value) -> bool:
        # `bool` is an `int` in Python. This is not a coordinate.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            return math.isfinite(value)
        except OverflowError:
            # A JSON integer of 400 digits. It is finite in the mathematical
            # sense, but not convertible into a `double`: `isfinite` raises.
            # No screen has that width.
            return False

    def _take_token(self) -> bool:
        """Consumes a token from the bucket, or says there are none left.

        Rate of zero or negative: no ceiling. That is what the tests need, and
        it avoids the division by zero.
        """
        if self._rate <= 0:
            return True
        now = self._clock()
        # `max(0, …)`: a clock that goes backwards must not create tokens, nor
        # remove any. `time.monotonic` does not go backwards, but the clock is
        # a parameter.
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
        if self._tokens < 1.0:
            return False
        self._tokens -= 1.0
        return True

    def _in_cooldown(self) -> bool:
        """Is the breaker open?

        It closes again on its own at the deadline: the next call will retry,
        and a single success resets the counter to zero.
        """
        if self._cooldown_until is None:
            return False
        if self._clock() < self._cooldown_until:
            return True
        self._cooldown_until = None
        self._failures = 0
        return False

    def _log_once(self, cause: str, message: str, *arguments) -> None:
        """One line per cause, at most one per `LOG_INTERVAL`.

        Time, and not a flag: see the note of `LOG_INTERVAL`.
        """
        last = self._last_logged.get(cause)
        now = self._clock()
        if last is not None and now - last < LOG_INTERVAL:
            return
        self._last_logged[cause] = now
        log.warning(message, *arguments)

    def _on_success(self) -> None:
        """The portal answered: the breaker starts again from zero."""
        self._failures = 0
        self._next_cooldown = COOLDOWN_AFTER_FAILURES

    def _on_failure(self, exc) -> None:
        """Books a failure, and opens the breaker after `MAX_FAILURES`."""
        self._log_once("failure", "cannot inject the pointer: %r", exc)
        self._failures += 1
        if self._failures >= MAX_FAILURES:
            self._cooldown_until = self._clock() + self._next_cooldown
            self._next_cooldown = min(MAX_COOLDOWN, self._next_cooldown * 2)
            # Without a bound, the breaker would write a line on every
            # reopening: 10 s, 20 s, 40 s, 80 s, then every 120 s. An
            # eight-hour session would count about 240 of them. That is
            # already too much for a log that gets read.
            self._log_once("cooldown",
                           "pointer injection in cooldown, %.0f s then "
                           "double each time", COOLDOWN_AFTER_FAILURES)

    async def _call(self, member: str, signature: str, arguments,
                    *, counts: bool = True, held: str = "button") -> bool:
        """One call to the portal, bounded. `True` on success.

        Never raises, except `asyncio.CancelledError`.

        `counts=False` keeps a FAILURE out of the tally of the breaker. Only
        the release uses it, and it has to: a release steps around the
        cooldown, so its failures would re-arm the deadline and DOUBLE the
        next one — measured, a 10 s cooldown became 40 s, and three failed
        releases opened the breaker on their own, which no press ever did.
        The mouse mode would then be dead for a minute on a portal that came
        back in one second.

        A SUCCESS always counts, whatever the flag: it is real evidence that
        the portal answers.

        `held` names **what stays down** when a release fails, and it is not
        cosmetic. A key left down REPEATS every 40 ms (24.1), a mouse button
        left down turns the desktop into a selection tool (21.6), and the log
        is the only account of either (17). One sentence for both said
        "button" for a key, and the throttle they shared meant a mouse
        failure in the last minute **silenced the key line completely**.
        """
        try:
            await asyncio.wait_for(
                self._portal.notify_input(member, signature, arguments),
                timeout=INJECT_TIMEOUT)
            self._on_success()
            return True
        except Exception as exc:
            # `PortalError`, but not only: a cut D-Bus bus raises something
            # else, and a frozen portal gives `TimeoutError`. `CancelledError`
            # inherits from `BaseException`, so it goes through this block and
            # propagates, as it should.
            if counts:
                self._on_failure(exc)
            else:
                # A cause of its own per kind of release: `_log_once` keeps
                # one deadline per cause, so a mouse line and a key line no
                # longer take each other's place.
                self._log_once(f"failure-release-{held}",
                               "cannot release the %s, it stays down: %r",
                               held, exc)
            return False

    async def _motion(self, x, y, *, counts: bool = True) -> bool:
        """Places the cursor, with no policy at all. `True` on success."""
        # `_to_stream` and `_clamp` are here, so INSIDE the `try` of `_call`
        # for everything they can raise. `_usable` already filters everything
        # that is not a finite float, but the promise "never raises" must be
        # wider than the guard that holds it.
        try:
            xf, yf = self._to_stream(x, y)
            point = [self._node_id, float(self._clamp(xf, self._width)),
                     float(self._clamp(yf, self._height))]
        except Exception as exc:
            self._on_failure(exc)
            return False
        return await self._call("NotifyPointerMotionAbsolute", "udd", point,
                                counts=counts)

    async def move(self, x, y) -> None:
        """Places the cursor at (x, y), coordinates of the PAGE.

        Never raises, except `asyncio.CancelledError`: the end of the session
        must be able to interrupt a send in progress. Everything else is
        logged and thrown away — a lost move has no consequence, the next one
        carries the up-to-date position, whereas stopping the video would have
        one.
        """
        if not self._active:
            return
        if not self._usable(x) or not self._usable(y):
            self._log_once("rejected",
                           "invalid pointer coordinates, ignored")
            return
        # The cooldown BEFORE the token: during a cooldown nothing leaves, so
        # nothing must be counted off. Without measurable consequence at the
        # rate of the page, but the reverse order has no reason to be.
        if self._in_cooldown():
            return
        if not self._take_token():
            return

        await self._motion(x, y)

    async def button(self, name, press: bool, x, y) -> None:
        """Closes or opens a button, at (x, y), coordinates of the PAGE.

        Never raises, except `asyncio.CancelledError`, like `move`.

        **A press can be dropped, a release cannot.** A dropped press costs a
        click that did not happen, and the user repeats it. A dropped release
        costs a desktop where everything becomes a selection, in front of
        nobody. So a press goes through the breaker and the bucket, while a
        release steps around both — and its motion with it, otherwise the
        button would open at the position that was last injected, seconds
        earlier, and a drag would drop its object somewhere else.

        **A release is honoured only once per press.** The code leaves the set
        before the calls, so the second release of the same press is refused.
        Without that gate the exemption would have no ceiling: `session.py`
        reads the socket serially, so a client that floods `press: false`
        would block the reading of the `answer` and the `ice` at
        `INJECT_TIMEOUT` per message, around the very breaker that exists for
        that cost. The price of the gate is that a release which fails is not
        retried; the page can open the button again with a new press.
        """
        if not self._active:
            return
        code = BUTTONS.get(name) if isinstance(name, str) else None
        if code is None:
            self._log_once("button-name", "unknown button %r, ignored", name)
            return
        if not self._usable(x) or not self._usable(y):
            self._log_once("rejected", "invalid pointer coordinates, ignored")
            return

        if not press:
            if code not in self._pressed:
                return
            self._pressed.discard(code)
            # The motion is best effort: a wrong position is better than a
            # button that stays down.
            #
            # `counts=False` on both: a release steps around the cooldown, so
            # counting its failures would lengthen that very cooldown.
            await self._motion(x, y, counts=False)
            await self._call("NotifyPointerButton", "iu", [code, 0],
                             counts=False)
            return

        if self._in_cooldown():
            return
        if not self._take_token():
            self._log_once("press-dropped",
                           "button press dropped, rate ceiling reached")
            return
        # Motion THEN button, in one go. A dropped motion would land the
        # click on the widget of before, which on a real desktop means
        # clicking the wrong thing.
        if not await self._motion(x, y):
            return
        # Remembered BEFORE the call: `wait_for` cancels the wait, not the
        # message already on the bus. A press that times out may well have
        # been executed, and a button recorded after the success would be
        # physically down and invisible to `release_all`.
        self._pressed.add(code)
        await self._call("NotifyPointerButton", "iu", [code, 1])

    def _delta_to_stream(self, dx: float, dy: float) -> tuple[float, float]:
        """Travel of the page → travel of the stream. **No margin.**

        The letterbox offsets the POSITION of a point, never the length of a
        travel: `_to_stream` removes that margin before dividing, and doing
        the same to a displacement would be a pure error. Only the factor
        applies here.

        Factor of zero — a size that the portal did not announce — leaves the
        travel as it is, like `_to_stream` does for a point.
        """
        if self._factor <= 0:
            return float(dx), float(dy)
        return dx / self._factor, dy / self._factor

    def _bound_delta(self, value: float, size: int) -> float:
        """Bounds a travel, SYMMETRICALLY.

        `_clamp` must never be used here: it returns
        `min(size - 1, max(0.0, value))`, so it would turn every negative
        travel into zero and scrolling up would do nothing at all, in
        silence.

        The two branches of `_clamp` are kept, though, and the second one is
        not decoration: the portal does not always announce a size, and a
        bound written `±size` alone would turn every scroll into exactly zero
        in that mode — while the pointer kept working, because it has its own
        branch.
        """
        limit = float(size) if size > 0 else ABSOLUTE_BOUND
        return min(limit, max(-limit, value))

    async def scroll(self, dx, dy, x, y) -> None:
        """Scrolls at (x, y), by a travel of the CONTENT in page pixels.

        Never raises, except `asyncio.CancelledError`, like `move`.

        **A scroll is droppable, like a move and unlike a release.** It goes
        through the token bucket and honours the cooldown of the breaker: a
        lost scroll costs a few pixels of travel, where a lost release costs
        a desktop to repair by hand (21.6). The page carries its own
        accumulator for what IT refused to send; what a cooldown refuses is
        lost, and that is visible — during a cooldown the pointer does not
        move either.

        The position travels on every message and is re-injected before the
        axis, like a button: the cursor does not move for the whole gesture,
        so repeating it costs nothing and a motion dropped by the cap changes
        nothing.
        """
        if not self._active:
            return
        if not all(self._usable(v) for v in (dx, dy, x, y)):
            self._log_once("rejected", "invalid scroll, ignored")
            return
        if self._in_cooldown():
            return
        if not self._take_token():
            return
        if not await self._motion(x, y):
            return
        try:
            sx, sy = self._delta_to_stream(dx, dy)
            axis = [AXIS_SIGN_X * self._bound_delta(sx, self._width)
                    / PIXELS_PER_AXIS_UNIT,
                    AXIS_SIGN_Y * self._bound_delta(sy, self._height)
                    / PIXELS_PER_AXIS_UNIT]
        except Exception as exc:
            self._on_failure(exc)
            return
        await self._call("NotifyPointerAxis", "dd", axis)

    async def _tap(self, keysym: int) -> tuple[bool, bool]:
        """One keysym down and up. Returns `(pressed, released)`.

        **The two facts are separate on purpose.** A press that went through
        and a release that did not is not the same thing as a key that never
        arrived: the first opened a composition on the client and left the key
        down, the second did nothing at all. `_unit` has to tell them apart.

        Recorded BEFORE the press, like a button (21.6): `wait_for` cancels
        the wait, not the message already on the bus, so a press that timed
        out may well have been carried out. A keysym recorded on success only
        would stay down, invisible, and **repeat** every 40 ms.

        The release always leaves, and it steps around the bucket and the
        cooldown like any release. Its failures do not count against the
        breaker, for the reason `_call` explains.
        """
        self._keysyms.add(keysym)
        pressed = await self._call("NotifyKeyboardKeysym", "iu", [keysym, 1])
        released = await self._call("NotifyKeyboardKeysym", "iu", [keysym, 0],
                                    counts=False, held="key")
        # **Forgotten only once the release went through.** Forgetting before
        # would reopen the very hole the record closes: a cancellation between
        # the two calls, or a release that fails, would leave a key down that
        # `release_all` no longer knows about — and a key left down repeats.
        if released:
            self._keysyms.discard(keysym)
        return pressed, released

    async def _unit(self, unit) -> bool:
        """One unit of `keys.py`: a keysym, or a dead key and its base.

        **A unit is never left half sent.** A dead key without its base leaves
        the client composing, and the client then swallows whatever the user
        types next. So a base that never arrived is followed by a space, which
        closes `<dead_X> <space>` and drops one visible character in the field
        (24.4).

        What decides is **the press of the base**, not the whole tap. A dead
        key whose RELEASE failed is a key left down — the record and
        `release_all` answer that — but its composition is open all the same,
        and the base still has to close it. Reading one boolean for both
        questions sent the next character of the text straight into an open
        composition, which ate it.
        """
        pressed, released = await self._tap(unit[0])
        if not pressed:
            # Nothing arrived, so nothing is open and nothing to close.
            return False
        if len(unit) == 1:
            return released
        base_pressed, base_released = await self._tap(unit[1])
        if not base_pressed:
            for closing in keys.closing_unit(unit) or ():
                await self._tap(closing)
            return False
        return released and base_released

    async def type_text(self, text: str) -> tuple[int, int, str | None]:
        """Types a text. Returns `(sent, dropped, reason)`.

        `sent + dropped` is always the length of the text, and `reason` is
        what lets the page tell the silences apart (24.9). The checks run in
        the order the design fixes: `off`, then `too-fast`, then the
        injection. `too-long` belongs to `session.py`, which owns the message.

        **One token for the whole text**, not one per keysym: a paste is one
        gesture of the user, and metering it per character would cut a word in
        half and a dead key from its base.

        Never raises, except `asyncio.CancelledError`.
        """
        if not self._active:
            return 0, len(text), "off"
        if not self._take_token():
            return 0, len(text), "too-fast"
        if self._in_cooldown():
            return 0, len(text), "unavailable"

        units, dropped = keys.units_for_text(text)
        sent = 0
        for index, unit in enumerate(units):
            # The breaker is tested BEFORE each unit, never inside one: a text
            # stops at a unit boundary or not at all.
            if self._in_cooldown():
                return sent, dropped + len(units) - index, "unavailable"
            if await self._unit(unit):
                sent += 1
            else:
                dropped += 1
        return sent, dropped, None

    async def chord(self, mod_codes, key_code) -> tuple[int, int, str | None]:
        """Presses a chord of evdev codes. Returns `(sent, dropped, reason)`.

        A chord counts in chords: `(1, 0)` when every call went through,
        `(0, 1)` otherwise. The caller has already validated the names
        through `keys.chord_codes`.

        **A failed press stops the chord at once**, where a failed call only
        loses its unit in a text. The difference is not a taste: a `ctrl` that
        failed and a `z` that went through sends a bare `z` into the document
        the user was undoing, and the same holds for `Ctrl`+`w` and
        `Ctrl`+`a`.

        The releases live in a `finally`, they go in reverse, and they only go
        for a code the record says is down. Without that gate the exemption
        would have no ceiling — the same reason `button` gives.

        Never raises, except `asyncio.CancelledError`.
        """
        if not self._active:
            return 0, 1, "off"
        if not self._take_token():
            return 0, 1, "too-fast"
        if self._in_cooldown():
            return 0, 1, "unavailable"

        order = list(mod_codes) + [key_code]
        whole = True
        try:
            for code in order:
                self._codes.add(code)
                if not await self._call("NotifyKeyboardKeycode", "iu",
                                        [code, 1]):
                    whole = False
                    break
        finally:
            for code in reversed(order):
                if code not in self._codes:
                    continue
                if await self._call("NotifyKeyboardKeycode", "iu",
                                    [code, 0], counts=False, held="key"):
                    self._codes.discard(code)
                else:
                    # Still down as far as anybody knows, so still in the
                    # record: the teardown will try again (24.9).
                    whole = False
        return (1, 0, None) if whole else (0, 1, None)

    async def release_all(self) -> None:
        """Opens every button and every key believed to be down. Never raises.

        Called at the end of the session, FIRST in the teardown and under
        `_despite_cancellation` (see `session.py`): a plain `await` there
        would wait the eight seconds of the ICE gathering with the button
        down, and a `SIGTERM` while a finger holds a drag would cancel it.

        It steps around the breaker and the bucket, like any release. Sorted,
        so that a test reads a stable order.
        """
        for code in sorted(self._pressed):
            await self._call("NotifyPointerButton", "iu", [code, 0],
                             counts=False)
        self._pressed.clear()
        # The keyboard, in its own two sets and with its own two calls (24.9).
        for keysym in sorted(self._keysyms):
            await self._call("NotifyKeyboardKeysym", "iu", [keysym, 0],
                             counts=False, held="key")
        self._keysyms.clear()
        for code in sorted(self._codes):
            await self._call("NotifyKeyboardKeycode", "iu", [code, 0],
                             counts=False, held="key")
        self._codes.clear()
