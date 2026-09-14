"""Reads the clipboard of the PC, and nothing else (28).

**One direction only.** The page can already put its own clipboard into the
text area and send it (24.7), so the way back needs no code at all. What was
missing is the other one: a command, an error, a URL copied on the PC and
wanted on the phone.

**Klipper, through D-Bus.** The alternatives were measured on the target
machine and none of them is there: `wl-paste`, `xclip` and `xsel` are not
installed, and the `Clipboard` interface of the XDG portal hangs off
`ConnectToEIS`, which section 24.2 refused for the keyboard — the same session
cannot then use `NotifyKeyboardKeysym`. Klipper is a part of Plasma, it is
already running in this session, and `dbus_fast` is already a dependency.

So this is **KDE-specific**, deliberately, like the keyboard tables are
specific to one layout (24.3). A machine without Klipper gets a clear refusal
and nothing worse.
"""
from __future__ import annotations

import asyncio
import logging
import time

from dbus_fast import BusType, Message, MessageType
from dbus_fast.aio import MessageBus

log = logging.getLogger("deskrtc.clipboard")

#: Bus name, path and interface of Klipper.
SERVICE = "org.kde.klipper"
PATH = "/klipper"
INTERFACE = "org.kde.klipper.klipper"
MEMBER = "getClipboardContents"

#: Longest clipboard the page is given, in characters.
#:
#: A clipboard holds whatever was copied into it, and that can be a whole
#: file. Sixteen times the cap of a `text` message (24.7) is generous for
#: anything a hand copied, and small enough that the socket never blocks on
#: one answer.
MAX_CLIPBOARD = 64 * 1024

#: Shortest interval between two reads, in seconds.
#:
#: **This is the only client message that does real work with no token
#: bucket**, and every other one has had one since 21: `pointer`, `scroll`,
#: `button`, `text` and `chord` all take one. A hostile client that is
#: authenticated — which is the threat model of AGENTS.md section 2 — would
#: otherwise open one D-Bus round trip per message, at socket speed.
#:
#: Half a second is far under a hand pressing a button and far over what a
#: loop can spend.
MIN_INTERVAL = 0.5

#: How long a refusal is written down at most once, in seconds.
#:
#: The same rule as `inject.py`, and for the same reason: a failure that
#: repeats is one fact, not ten thousand lines. The counter of what it hid
#: goes with the next line.
LOG_INTERVAL = 60.0

#: How long Klipper is given to answer, in seconds.
#:
#: It answers in a millisecond when it answers at all. This bound is for the
#: case where it does not: a call that never returns would hold the read loop
#: of the session, and with it the pointer and the keyboard.
TIMEOUT = 2.0


class Clipboard:
    """The clipboard of the PC, read on demand.

    The bus connection is opened at the first read and kept: opening one costs
    a round trip, and the page asks for this from a button that a hand can
    press twice in a second.
    """

    def __init__(self, bus_factory=None, clock=None) -> None:
        self._bus_factory = bus_factory or self._connect
        self._clock = clock or time.monotonic
        self._bus = None
        # One read at a time. Two buttons pressed together would otherwise
        # open two bus connections and leak one.
        self._lock = asyncio.Lock()
        self._last_read = None
        self._last_log = {}
        self._hidden = {}

    @staticmethod
    async def _connect():
        return await MessageBus(bus_type=BusType.SESSION).connect()

    def _log_once(self, cause: str, message: str, *args) -> None:
        """One line per cause and per minute, with what it hid.

        Copied from `inject.py`, deliberately: a path fed by the client
        cannot write a line per message.
        """
        now = self._clock()
        last = self._last_log.get(cause)
        if last is not None and now - last < LOG_INTERVAL:
            self._hidden[cause] = self._hidden.get(cause, 0) + 1
            return
        self._last_log[cause] = now
        hidden = self._hidden.pop(cause, 0)
        if hidden:
            log.warning(message + " (%d more since the last line)",
                        *args, hidden)
        else:
            log.warning(message, *args)

    async def _drop_bus(self) -> None:
        """Closes the connection for good, and forgets it.

        **`self._bus = None` alone is a leak**, and a leak on the one path a
        client can drive: `dbus_fast` registers a reader on the event loop,
        and that closure holds the bus. Nothing collects it — there is no
        `__del__` in that library — so the socket and its file descriptor
        stay until the process ends. Measured: two hundred failed reads left
        two hundred live connections and four hundred descriptors.
        """
        bus, self._bus = self._bus, None
        if bus is None:
            return
        try:
            bus.disconnect()
        except Exception as exc:
            log.debug("bus not disconnected: %s", exc)

    async def read(self) -> tuple[str, str | None]:
        """The clipboard, or `("", reason)` when there is none to give.

        The reasons, and each one is a different sentence on the page (28):

        - `too-fast` — under `MIN_INTERVAL` since the last one;
        - `unavailable` — no Klipper, no session bus, or it did not answer;
        - `too-long` — over `MAX_CLIPBOARD`. **Nothing is sent**, rather than
          a silent half: a truncated command pasted into a terminal is worse
          than no command at all;
        - `empty` — Klipper answered, with nothing in it.
        """
        async with self._lock:
            now = self._clock()
            if (self._last_read is not None
                    and now - self._last_read < MIN_INTERVAL):
                self._log_once("too-fast", "clipboard asked for too fast")
                return "", "too-fast"
            self._last_read = now
            try:
                text = await asyncio.wait_for(self._call(), TIMEOUT)
            except asyncio.TimeoutError:
                # The bus is not at fault, but the call that is still on it
                # is: a fresh one for the next press.
                await self._drop_bus()
                self._log_once("timeout",
                               "klipper did not answer in %.1f s", TIMEOUT)
                return "", "unavailable"
            except Exception as exc:
                # The bus may have gone with a restart of Plasma. Close it —
                # dropping the reference alone LEAKS it — so that the next
                # press opens a fresh one.
                await self._drop_bus()
                self._log_once("unavailable", "clipboard unavailable: %s", exc)
                return "", "unavailable"
        if not text:
            return "", "empty"
        if len(text) > MAX_CLIPBOARD:
            self._log_once("too-long",
                           "clipboard of %d characters refused", len(text))
            return "", "too-long"
        # **The length, never the content.** A clipboard holds passwords.
        # `debug` and not `info`: the page keeps its own line (28), and this
        # path is fed by the client.
        log.debug("clipboard read: %d characters", len(text))
        return text, None

    async def _call(self) -> str:
        if self._bus is None:
            self._bus = await self._bus_factory()
        reply = await self._bus.call(Message(
            destination=SERVICE, path=PATH, interface=INTERFACE,
            member=MEMBER))
        if reply is None or reply.message_type is MessageType.ERROR:
            raise RuntimeError(getattr(reply, "error_name", "no reply"))
        body = reply.body
        if not body or not isinstance(body[0], str):
            raise RuntimeError("klipper answered no string")
        return body[0]

    async def close(self) -> None:
        """Drops the bus connection. Called when the session ends."""
        await self._drop_bus()
