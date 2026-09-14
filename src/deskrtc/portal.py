"""Combined RemoteDesktop + ScreenCast session of the XDG portal.

A **single** session carries the screen capture and the pointer injection.
The portal is the one that authorises it: `RemoteDesktop.CreateSession`, then
`SelectDevices` for the input devices, `ScreenCast.SelectSources` for the
screen, then `RemoteDesktop.Start`.

Two things checked in real conditions (probe of 2026-09-11,
`.local/probes/probe_remote_desktop.py`, KDE Plasma 6.6.5, xdg-desktop-portal
1.21.1):

- **`persist_mode` is forbidden on `SelectSources`** when the session is a
  RemoteDesktop session. The portal answers "Remote desktop sessions cannot
  persist". `SelectDevices` is the one that carries the persistence, and it
  covers the whole session, screen included.
- With a saved `restore_token`, the second run asks nothing any more:
  `Start` answers in 0.01 s instead of 9.05 s, with no dialog at all. The
  probe read `devices = 2`, the mask of that day; the one asked for today is
  `DEVICE_ALL`, and the constant says why it must never move again.

The coordinates passed to `NotifyPointerMotionAbsolute` live in the space that
the stream announces through `size`: the probe measured `size = (1920, 1080)`,
and KWin placed the cursor exactly at the requested points. On this machine,
that space is also the one of the desktop pixels. On a scaled screen, `size`
could be a logical size smaller than the PipeWire buffers; that case has not
been measured, and `inject.py` explains why its conversion does not depend
on it.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import os
import pathlib
import secrets

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from .config import Config

log = logging.getLogger(__name__)

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
REMOTE = "org.freedesktop.portal.RemoteDesktop"
SESSION = "org.freedesktop.portal.Session"

SOURCE_MONITOR = 1
CURSOR_EMBEDDED = 2

#: Devices of `RemoteDesktop.SelectDevices`. A bit MASK, not an enum.
DEVICE_KEYBOARD = 1
DEVICE_POINTER = 2
DEVICE_TOUCHSCREEN = 4

#: **Everything, asked for once and for all.**
#:
#: The mask is part of what the `restore_token` remembers. Asking for one
#: device more than the token carries makes the portal REFUSE to restore the
#: session — `xdg-desktop-portal-kde` says it in as many words, "Not restoring
#: session as requested devices don't match" — and the authorisation dialog
#: then comes back on the screen of a PC that nobody stands in front of. That
#: case is the whole point of the project, so **the mask must never change
#: again**: each change costs one dialog, and the user has to be there.
#:
#: Asking for more than the code uses today costs nothing visible. The dialog
#: of Plasma 6.6 prints one single line, "Control input devices", whatever the
#: mask. And the device that KWin creates for the portal already declares
#: itself keyboard, pointer AND touch, whatever was asked for
#: (`fakeinputdevice.cpp`): the mask changes what the portal LETS THROUGH, not
#: what appears on the PC.
#:
#: The filter is real, and it lives in the FRONT-END of the portal, not in the
#: KDE backend: `remote-desktop.c` refuses `NotifyKeyboardKeysym` with "Session
#: is not allowed to call NotifyKeyboard methods" when the bit is missing.
DEVICE_ALL = DEVICE_KEYBOARD | DEVICE_POINTER | DEVICE_TOUCHSCREEN

#: Name of each bit, for the log and nothing else.
DEVICE_NAMES = ((DEVICE_KEYBOARD, "keyboard"),
                (DEVICE_POINTER, "pointer"),
                (DEVICE_TOUCHSCREEN, "touchscreen"))

PERSIST_UNTIL_REVOKED = 2

#: Seconds granted to `Start`, independently of `DESKRTC_PORTAL_TIMEOUT`.
#:
#: This is the only call that waits for a human, and it waits for TWO of them:
#: the choice of the screen, then the "Remote Control" window that asks for
#: the control of the input devices. The default of 60 s is enough for one
#: window, not for two when you also have to find and tick the memorisation
#: box. Expiring here is expensive: no token is saved, and everything has to
#: be done again. The probe had already raised its own timeout to 120 s.
AUTHORISATION_TIMEOUT = 120.0

REASONS = {1: "permission-denied", 2: "portal-error"}


def device_names(mask: int) -> str:
    """`3` becomes `"keyboard+pointer"`, `0` becomes `"none"`."""
    names = [name for bit, name in DEVICE_NAMES if mask & bit]
    return "+".join(names) if names else "none"


def reason_for_code(code: int) -> str:
    return REASONS.get(code, "portal-error")


class PortalError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclasses.dataclass(frozen=True)
class ScreenCastStream:
    fd: int
    node_id: int
    #: Size of the stream in pixels, as the portal announces it. `(0, 0)` when
    #: it does not announce it: this is the coordinate space of
    #: `NotifyPointerMotionAbsolute`, and `inject.py` uses it to clamp.
    width: int = 0
    height: int = 0


def load_token(path: pathlib.Path) -> str:
    """Restore token, or an empty string if missing or unreadable."""
    try:
        return pathlib.Path(path).read_text().strip()
    except OSError:
        return ""


def save_token(path: pathlib.Path, token: str) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create the file in 0600 BEFORE writing: `write_text` then `chmod` would
    # leave a short window to the umask permissions.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(token)
    path.chmod(0o600)


def _unwrap(values: dict) -> dict:
    return {k: (v.value if isinstance(v, Variant) else v) for k, v in values.items()}


def _stream_size(properties: dict) -> tuple[int, int]:
    """`size` of the stream, or `(0, 0)` if the portal does not announce it."""
    size = _unwrap(properties).get("size")
    try:
        width, height = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        width, height = 0, 0
    if width <= 0 or height <= 0:
        # Missing or zero, same consequence: neither conversion nor clamping.
        # Both therefore deserve the same trace, otherwise half of the cases
        # would be silent.
        log.warning("the portal does not announce a usable stream size "
                    "(%r): the pointer coordinates will be neither "
                    "converted nor clamped", size)
        return 0, 0
    return width, height


class ScreenCastPortal:
    """Combined portal session: one captured screen, one injectable pointer."""

    def __init__(self, config: Config):
        self._config = config
        self._bus = None
        self._session = None
        self._fd = None
        self._pending = {}

    async def _connect(self):
        try:
            self._bus = await MessageBus(
                bus_type=BusType.SESSION, negotiate_unix_fd=True).connect()
        except Exception as exc:
            raise PortalError("portal-unavailable") from exc
        self._bus.add_message_handler(self._on_signal)

    def _on_signal(self, message):
        if (message.message_type is MessageType.SIGNAL
                and message.interface == "org.freedesktop.portal.Request"
                and message.member == "Response"):
            future = self._pending.pop(message.path, None)
            if future is not None and not future.done():
                future.set_result(tuple(message.body))

    async def _call(self, interface, member, signature, body, timeout=None):
        """Calls a portal method and waits for its Response signal.

        `timeout` replaces `DESKRTC_PORTAL_TIMEOUT` when the call waits for a
        human rather than for a service.
        """
        token = "deskrtc" + secrets.token_hex(8)
        sender = self._bus.unique_name[1:].replace(".", "_")
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        future = asyncio.get_running_loop().create_future()
        self._pending[path] = future
        await self._bus.call(Message(
            destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus", member="AddMatch", signature="s",
            body=["type='signal',interface='org.freedesktop.portal.Request',"
                  f"member='Response',path='{path}'"]))
        body[-1]["handle_token"] = Variant("s", token)
        response = await self._bus.call(Message(
            destination=PORTAL, path=PATH, interface=interface,
            member=member, signature=signature, body=body))
        if response.message_type is not MessageType.METHOD_RETURN:
            self._pending.pop(path, None)
            raise PortalError("portal-error")
        try:
            return await asyncio.wait_for(
                future, timeout if timeout is not None else self._config.portal_timeout)
        except asyncio.TimeoutError as exc:
            raise PortalError("portal-timeout") from exc
        finally:
            # `finally`, and not only on the timeout: a cancellation — end of
            # session while a dialog is being awaited — left an orphan entry
            # in `_pending`, held until the end of the process. The `AddMatch`
            # rule, for its part, disappears at the `disconnect()` of
            # `close()`.
            self._pending.pop(path, None)

    @property
    def _with_input(self) -> bool:
        """`DESKRTC_INPUT=0` removes the input devices from the REQUEST, not
        only from the accepted messages.

        Without this, the portal would durably grant the control of the input
        devices to an installation that does not use them. A switch that
        leaves the rights in place is not a switch.

        The session then becomes a ScreenCast-only session again, the one from
        before the mouse mode, with ITS token: turning injection off costs no
        new dialog, and turning it back on costs a single one.
        """
        return self._config.allow_input

    @property
    def _token_path(self) -> pathlib.Path:
        return (self._config.token_path if self._with_input
                else self._config.token_path_screen)

    async def open_screencast(self) -> ScreenCastStream:
        await self._connect()

        interface = REMOTE if self._with_input else SCREENCAST
        code, values = await self._call(interface, "CreateSession", "a{sv}", [
            {"session_handle_token": Variant("s", "deskrtc" + secrets.token_hex(8))}])
        if code != 0:
            raise PortalError(reason_for_code(code))
        self._session = _unwrap(values)["session_handle"]

        old = load_token(self._token_path)

        if self._with_input:
            # --- The input devices. THIS step carries the persistence.
            options = {
                "types": Variant("u", DEVICE_ALL),
                "persist_mode": Variant("u", PERSIST_UNTIL_REVOKED),
            }
            if old:
                options["restore_token"] = Variant("s", old)
            code, _ = await self._call(REMOTE, "SelectDevices", "oa{sv}",
                                       [self._session, options])
            if code != 0:
                raise PortalError(reason_for_code(code))

        # --- The screen. With the pointer, **without `persist_mode` nor
        # `restore_token`**: the portal refuses them on a RemoteDesktop
        # session, and the restoration comes from `SelectDevices`. Without the
        # pointer, it is the opposite: this step carries everything.
        options = {
            "types": Variant("u", SOURCE_MONITOR),
            "multiple": Variant("b", False),
            "cursor_mode": Variant("u", CURSOR_EMBEDDED),
        }
        if not self._with_input:
            options["persist_mode"] = Variant("u", PERSIST_UNTIL_REVOKED)
            if old:
                options["restore_token"] = Variant("s", old)
        code, _ = await self._call(SCREENCAST, "SelectSources", "oa{sv}",
                                   [self._session, options])
        if code != 0:
            raise PortalError(reason_for_code(code))

        # --- `Start` of the interface that carries the session: RemoteDesktop
        # when the pointer is part of it, ScreenCast otherwise.
        code, values = await self._call(
            interface, "Start", "osa{sv}", [self._session, "", {}],
            timeout=max(self._config.portal_timeout, AUTHORISATION_TIMEOUT))
        if code != 0:
            raise PortalError(reason_for_code(code))
        result = _unwrap(values)

        granted = result.get("devices", 0)
        if self._with_input and not granted & DEVICE_POINTER:
            # The screen is shared but the pointer was refused. `devices` is a
            # bit MASK, not a boolean: a portal that granted the keyboard
            # alone would return 1, which is non-zero, and the test would pass
            # without saying anything. The capture still works, so we carry
            # on: a video without a mouse is better than nothing.
            #
            # The warning goes into the log of the PC, and nobody is in front
            # of the PC — that is the whole point of the project. From the
            # phone, the mouse mode will therefore stay without effect and
            # without explanation. The day this happens, we will have to tell
            # the page; for now, this case has never been observed.
            log.warning("the portal granted no input device: "
                        "the mouse mode will not work")

        if self._with_input and granted != DEVICE_ALL:
            # A PARTIAL grant is worse than a refusal, because it is silent.
            # The token saved just below then carries a mask smaller than the
            # one we ask for, the restoration is refused at EVERY start, and a
            # dialog appears on a screen that nobody watches. Plasma 6.6 grants
            # exactly what is asked for — `SelectDevices` stores the request as
            # it is and `Start` returns it unchanged — so this has never been
            # observed here; another portal could behave otherwise.
            log.warning("the portal granted %s instead of %s: the "
                        "authorisation will be asked for again at every start",
                        device_names(granted), device_names(DEVICE_ALL))

        new = result.get("restore_token", "")
        if new:
            save_token(self._token_path, new)
        else:
            log.warning("the portal returned no restore_token: "
                        "the authorisation will be asked again on the next connection")

        streams = result.get("streams") or []
        if not streams:
            raise PortalError("no-stream")
        node_id = streams[0][0]
        width, height = _stream_size(streams[0][1] or {})

        response = await self._bus.call(Message(
            destination=PORTAL, path=PATH, interface=SCREENCAST,
            member="OpenPipeWireRemote", signature="oa{sv}", body=[self._session, {}]))
        if response.message_type is not MessageType.METHOD_RETURN:
            raise PortalError("portal-error")
        # In the low-level API, body[0] is an INDEX into unix_fds, not a descriptor.
        self._fd = response.unix_fds[response.body[0]]
        return ScreenCastStream(fd=self._fd, node_id=node_id,
                                width=width, height=height)

    async def notify_input(self, member: str, signature: str,
                           arguments: list) -> None:
        """Calls a `Notify*` method of RemoteDesktop on this session.

        `signature` and `arguments` describe the parameters AFTER the
        `(session, options)` pair, which this method adds itself. Example:
        `notify_input("NotifyPointerMotionAbsolute", "udd", [42, 10.0, 20.0])`.

        No `Request` here: the `Notify*` methods answer directly.
        """
        if self._bus is None or self._session is None:
            raise PortalError("portal-closed")
        response = await self._bus.call(Message(
            destination=PORTAL, path=PATH, interface=REMOTE, member=member,
            signature="oa{sv}" + signature,
            body=[self._session, {}, *arguments]))
        if response.message_type is not MessageType.METHOD_RETURN:
            raise PortalError("input-failed")

    async def close(self) -> None:
        if self._bus is None:
            return
        if self._session is not None:
            try:
                await self._bus.call(Message(
                    destination=PORTAL, path=self._session,
                    interface=SESSION, member="Close"))
            except Exception as exc:
                log.warning("closing the portal session: %s", exc)
            self._session = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        self._bus.disconnect()
        self._bus = None
