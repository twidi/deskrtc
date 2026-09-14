"""Waking the screen of the PC, and inhibiting its sleep.

Screen off (DPMS off), KWin composes black: the stream leaves black. A session
therefore turns the screen back on before the capture, then prevents the
screen from going back to sleep for as long as it lasts (user decision of
2026-09-11).

**No function of this module raises.** A screen that refuses to turn back on
must never prevent a session: every failure goes to the log, and the caller
receives `False` or nothing.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os

from dbus_fast import BusType, Message, MessageType
from dbus_fast.aio import MessageBus

log = logging.getLogger(__name__)

WAKE_COMMAND = ("kscreen-doctor", "--dpms", "on")

# `kscreen-doctor` is a Qt application. Without `QT_QPA_PLATFORM=wayland`, Qt
# tries xcb, finds no display and the process aborts (measured on
# 2026-09-11: code -6). `systemctl --user show-environment` does provide
# `WAYLAND_DISPLAY`, but not `QT_QPA_PLATFORM`: both are completed here, and
# only if they are missing.
QT_ENVIRONMENT = {"QT_QPA_PLATFORM": "wayland", "WAYLAND_DISPLAY": "wayland-0"}

# Seconds granted to `kscreen-doctor`. It answers in less than 0.1 s; this
# timeout only covers a stuck command.
WAKE_TIMEOUT = 5.0

# Seconds granted to reaping a process that has just received SIGKILL.
REAP_TIMEOUT = 1.0

SCREENSAVER = "org.freedesktop.ScreenSaver"
SCREENSAVER_PATH = "/ScreenSaver"
APPLICATION = "DeskRTC"
DEFAULT_REASON = "DeskRTC session active"

# Seconds granted to the answer of the sleep manager. Without a bound, a
# silent DBus service would block the opening or the closing of the session.
DBUS_TIMEOUT = 5.0


class _ResponseRefused(Exception):
    """The sleep manager answered something other than a cookie."""


def wake_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    """Copy of the environment, completed for Qt on Wayland.

    A variable that is already present is never replaced: the session knows
    better than we do which display it runs on.
    """
    full = dict(os.environ if env is None else env)
    for name, value in QT_ENVIRONMENT.items():
        if not full.get(name):
            full[name] = value
    return full


async def wake_screen(launcher=asyncio.create_subprocess_exec,
                      timeout: float = WAKE_TIMEOUT) -> bool:
    """Turns the screen of the PC back on. Returns `True` on success.

    Never raises. A missing command, a non-zero return code or an exceeded
    timeout return `False`, with a warning to the log.
    """
    try:
        process = await launcher(
            *WAKE_COMMAND,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=wake_environment())
    except Exception as exc:
        log.warning("cannot wake the screen: %s", exc)
        return False

    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.CancelledError:
        # The session is cancelled. We do not leave the command behind us, but
        # we do not wait for it either: the cancellation must leave again at
        # once.
        with contextlib.suppress(Exception):
            process.kill()
        raise
    except asyncio.TimeoutError:
        log.warning("cannot wake the screen: %s did not answer in %s s",
                    WAKE_COMMAND[0], timeout)
        await _kill(process)
        return False
    except Exception as exc:
        log.warning("cannot wake the screen: %s", exc)
        await _kill(process)
        return False

    if process.returncode != 0:
        log.warning("cannot wake the screen: %s returns the code %s%s",
                    WAKE_COMMAND[0], process.returncode,
                    _summary(output))
        return False
    log.info("screen woken")
    return True


def _summary(output) -> str:
    """First line of the output of the command, for the log.

    Itself without exception: this module lets none escape, not even from the
    construction of a warning message.
    """
    try:
        if not output:
            return ""
        lines = output.decode("utf-8", "replace").strip().splitlines()
        return f" ({lines[0]})" if lines else ""
    except Exception:
        return ""


async def _kill(process) -> None:
    """Kills the process and reaps it, without ever raising.

    Without this, a stuck command would outlive the session, and asyncio would
    log the destruction of a transport that is still alive. The reaping is
    bounded: the process has just received SIGKILL.
    """
    with contextlib.suppress(Exception):
        process.kill()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(process.wait(), REAP_TIMEOUT)


async def _open_bus():
    return await MessageBus(bus_type=BusType.SESSION).connect()


class SleepInhibitor:
    """Prevents the screen from going back to sleep during a session.

    `inhibit()` and `release()` are **idempotent** and never raise. The bus
    factory is injectable: the tests open no real bus.
    """

    def __init__(self, bus_factory=_open_bus):
        self._bus_factory = bus_factory
        self._bus = None
        self._cookie = None

    @property
    def cookie(self):
        """Cookie returned by `Inhibit`, or `None` if nothing is inhibited."""
        return self._cookie

    async def inhibit(self, reason: str = DEFAULT_REASON) -> bool:
        """Asks for the inhibition of the sleep. Returns `True` on success."""
        if self._cookie is not None:
            return True
        try:
            if self._bus is None:
                self._bus = await self._bus_factory()
            response = await asyncio.wait_for(self._bus.call(Message(
                destination=SCREENSAVER, path=SCREENSAVER_PATH,
                interface=SCREENSAVER, member="Inhibit", signature="ss",
                body=[APPLICATION, reason])), DBUS_TIMEOUT)
            if response.message_type is not MessageType.METHOD_RETURN:
                raise _ResponseRefused(response.error_name or "unexpected response")
            self._cookie = response.body[0]
        except Exception as exc:
            log.warning("cannot inhibit the sleep: %s", exc)
            # The bus opened for nothing is closed again at once: otherwise
            # its socket would live until the end of the process.
            self._close_bus()
            return False
        log.info("sleep inhibited")
        return True

    async def release(self) -> None:
        """Releases the inhibition and closes the bus. No effect if nothing is inhibited."""
        if self._bus is None:
            return
        bus, self._bus = self._bus, None
        cookie, self._cookie = self._cookie, None
        if cookie is not None:
            try:
                response = await asyncio.wait_for(bus.call(Message(
                    destination=SCREENSAVER, path=SCREENSAVER_PATH,
                    interface=SCREENSAVER, member="UnInhibit", signature="u",
                    body=[cookie])), DBUS_TIMEOUT)
                if response.message_type is not MessageType.METHOD_RETURN:
                    log.warning("release of the inhibition refused: %s",
                                response.error_name or response.message_type)
                else:
                    log.info("sleep restored")
            except Exception as exc:
                log.warning("cannot release the inhibition: %s", exc)
        self._close_bus(bus)

    def _close_bus(self, bus=None) -> None:
        if bus is None:
            bus, self._bus = self._bus, None
        if bus is None:
            return
        try:
            bus.disconnect()
        except Exception as exc:
            log.warning("cannot close the sleep bus: %s", exc)
