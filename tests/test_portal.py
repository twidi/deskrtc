import pytest

from deskrtc.portal import PortalError, load_token, reason_for_code, save_token


def test_a_missing_token_returns_an_empty_string(tmp_path):
    assert load_token(tmp_path / "nonexistent") == ""


def test_an_unreadable_token_returns_an_empty_string(tmp_path):
    folder = tmp_path / "a-folder"
    folder.mkdir()
    # Reading a folder raises IsADirectoryError: the file must be ignored.
    assert load_token(folder) == ""


def test_round_trip_of_the_token(tmp_path):
    path = tmp_path / "deep" / "restore_token"
    save_token(path, "abc-123")
    assert load_token(path) == "abc-123"


def test_the_token_is_saved_in_0600(tmp_path):
    path = tmp_path / "restore_token"
    save_token(path, "secret")
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_spaces_ignored(tmp_path):
    path = tmp_path / "restore_token"
    path.write_text("  abc-123\n")
    assert load_token(path) == "abc-123"


def test_translation_of_the_response_codes():
    assert reason_for_code(1) == "permission-denied"
    assert reason_for_code(2) == "portal-error"


def test_portalerror_carries_a_reason():
    with pytest.raises(PortalError) as info:
        raise PortalError("portal-timeout")
    assert info.value.reason == "portal-timeout"


# --- The sequence of the combined session ------------------------------------
#
# The portal is not reachable in the tests: we substitute a fake bus for it,
# which records every message. What these tests protect is the ORDER and the
# OPTIONS, measured on the real portal by `.local/probes/probe_remote_desktop.py` on
# 2026-09-11. A regression on `persist_mode` would bring a dialog back on
# every connection, and nobody would be in front of the PC to answer it.

import asyncio
import contextlib
import dataclasses
import os

from dbus_fast import MessageType, Variant

from deskrtc import portal as portal_module
from deskrtc.auth import hash_password
from deskrtc.config import Config

# `Config` requires a well-formed digest. These tests check no password; the
# digest is computed only once, scrypt costs ~90 ms.
DIGEST = hash_password("test-password")


def _config(token_path):
    """Minimal configuration, built without going through `from_env`.

    `from_env` resolves the STUN by DNS and reads the routing table. These
    tests only talk to the portal: they must not depend on the network.
    """
    return Config(
        host="127.0.0.1", port=8080, max_height=1080, max_fps=15,
        bitrate=4000, encoder="x264", qp=20, repeat_ms=250, portal_timeout=60.0,
        turn_timeout=5.0, ice_fail_delay=0.2, token_path=token_path,
        token_path_screen=token_path.parent / "restore_token_screen",
        stun_host="s", stun_port=3478, stun_ip="1.2.3.4",
        cf_turn_key_id="", cf_turn_api_token="", default_ipv4="192.0.2.10",
        password_hash=DIGEST, session_hours=8.0, wake_screen=True,
        allow_input=True)


class FakeMessage:
    """What `MessageBus.call` returns: a successful method return."""

    def __init__(self, body, unix_fds=()):
        self.message_type = MessageType.METHOD_RETURN
        self.body = body
        self.unix_fds = list(unix_fds)


class FakeBus:
    """Simulated session bus, with the Request/Response cycle of the portal."""

    #: Instances of the current test, closed by the fixture below.
    instances = []

    def __init__(self):
        self.unique_name = ":1.42"
        self.calls = []
        self._handler = None
        self.disconnected = False
        #: `True` makes the `Notify*` methods answer an ERROR.
        self.notify_fails = False
        #: Response code of the portal, per member. Absent = 0 (success).
        self.codes = {}
        #: Members for which the portal NEVER emits its `Response`.
        self.silent = set()
        #: Members whose method call fails instead of returning a handle.
        self.refused = set()
        # A REAL descriptor: `close()` calls `os.close` on it. An invented
        # integer would close a descriptor of pytest.
        self.fd = os.open(os.devnull, os.O_RDONLY)
        FakeBus.instances.append(self)
        self.start_result = {
            # What the real portal answers since the request asks for
            # `DEVICE_ALL`: Plasma grants exactly the mask it was given.
            "devices": Variant("u", 7),
            "restore_token": Variant("s", "brand-new-token"),
            "streams": Variant("a(ua{sv})",
                               [(53, {"size": Variant("(ii)", (1920, 1080))})]),
        }

    def add_message_handler(self, handler):
        self._handler = handler

    def disconnect(self):
        self.disconnected = True

    async def call(self, message):
        self.calls.append(message)
        if message.member == "AddMatch":
            return FakeMessage([])
        if message.member == "OpenPipeWireRemote":
            return FakeMessage([0], unix_fds=[self.fd])
        if message.member == "Close":
            return FakeMessage([])
        if message.member.startswith("Notify"):
            # The `Notify*` methods answer directly, without a Request.
            if self.notify_fails:
                error = FakeMessage([])
                error.message_type = MessageType.ERROR
                return error
            return FakeMessage([])

        # The methods with a Request: return the handle, then emit the
        # Response the way the portal does, asynchronously.
        token = message.body[-1]["handle_token"].value
        path = f"/org/freedesktop/portal/desktop/request/1_42/{token}"
        if message.member in self.refused:
            error = FakeMessage([])
            error.message_type = MessageType.ERROR
            return error
        values = {}
        if message.member == "CreateSession":
            values = {"session_handle": Variant("s", "/session/1")}
        elif message.member == "Start":
            values = dict(self.start_result)
        if message.member not in self.silent:
            self._respond(path, values, self.codes.get(message.member, 0))
        return FakeMessage([path])

    def _respond(self, path, values, code=0):
        signal = FakeMessage([code, values])
        signal.message_type = MessageType.SIGNAL
        signal.interface = "org.freedesktop.portal.Request"
        signal.member = "Response"
        signal.path = path
        # The real portal answers after the method returns. `call_soon`
        # reproduces that shift: the future is only resolved on the next turn.
        asyncio.get_running_loop().call_soon(self._handler, signal)


@pytest.fixture(autouse=True)
def _no_fd_leak():
    """Closes the descriptors of the fake buses that the test did not close.

    A `FakeBus` opens a descriptor to return it to `OpenPipeWireRemote`. Only
    the tests that call `portal.close()` close it again. Without this fixture,
    every test would leave one behind it, and the limit of the process would
    end up biting the day these tests are parametrised.

    `disconnected` says whether the portal went through `close()`, which
    closes the descriptor just before disconnecting. Closing it again behind
    it would risk closing a descriptor that has already been reassigned to
    somebody else.
    """
    FakeBus.instances.clear()
    yield
    for bus in FakeBus.instances:
        if not bus.disconnected:
            with contextlib.suppress(OSError):
                os.close(bus.fd)
    FakeBus.instances.clear()


def _connection(bus):
    """Replaces `_connect`: no session bus is opened."""
    async def connect(self):
        self._bus = bus
        bus.add_message_handler(self._on_signal)
    return connect


def _portal(tmp_path, monkeypatch, bus=None):
    bus = bus or FakeBus()
    monkeypatch.setattr(portal_module.ScreenCastPortal, "_connect",
                        _connection(bus))
    portal = portal_module.ScreenCastPortal(_config(tmp_path / "restore_token"))
    return portal, bus


def _sequence(bus):
    return [(m.interface, m.member) for m in bus.calls
            if m.member not in ("AddMatch",)]


async def test_sequence_of_the_combined_session(tmp_path, monkeypatch):
    portal, bus = _portal(tmp_path, monkeypatch)
    stream = await portal.open_screencast()

    assert _sequence(bus) == [
        ("org.freedesktop.portal.RemoteDesktop", "CreateSession"),
        ("org.freedesktop.portal.RemoteDesktop", "SelectDevices"),
        ("org.freedesktop.portal.ScreenCast", "SelectSources"),
        ("org.freedesktop.portal.RemoteDesktop", "Start"),
        ("org.freedesktop.portal.ScreenCast", "OpenPipeWireRemote"),
    ]
    assert stream == portal_module.ScreenCastStream(
        fd=bus.fd, node_id=53, width=1920, height=1080)


# --- `DESKRTC_INPUT=0`: ScreenCast-ONLY session ------------------------------
#
# The flag does not only filter the messages: it removes the pointer from what
# we ASK the portal for. Otherwise KDE would durably grant the control of the
# input devices to an installation that does not use them.


def _portal_without_input(tmp_path, monkeypatch, bus=None):
    bus = bus or FakeBus()
    monkeypatch.setattr(portal_module.ScreenCastPortal, "_connect",
                        _connection(bus))
    config = dataclasses.replace(_config(tmp_path / "restore_token"),
                                 allow_input=False,
                                 token_path_screen=tmp_path / "screen")
    return portal_module.ScreenCastPortal(config), bus


async def test_without_input_no_device_request(tmp_path, monkeypatch):
    portal, bus = _portal_without_input(tmp_path, monkeypatch)
    await portal.open_screencast()

    members = [m.member for m in bus.calls]
    assert "SelectDevices" not in members
    assert _sequence(bus) == [
        ("org.freedesktop.portal.ScreenCast", "CreateSession"),
        ("org.freedesktop.portal.ScreenCast", "SelectSources"),
        ("org.freedesktop.portal.ScreenCast", "Start"),
        ("org.freedesktop.portal.ScreenCast", "OpenPipeWireRemote"),
    ]


async def test_without_input_the_persistence_comes_back_on_selectsources(
        tmp_path, monkeypatch):
    # The ban "Remote desktop sessions cannot persist" only holds for a
    # RemoteDesktop session. Without the pointer, `SelectSources` is the one
    # that must carry the persistence, otherwise a dialog on every connection.
    portal, bus = _portal_without_input(tmp_path, monkeypatch)
    await portal.open_screencast()

    options = next(m.body[1] for m in bus.calls if m.member == "SelectSources")
    assert options["persist_mode"].value == portal_module.PERSIST_UNTIL_REVOKED


async def test_without_input_the_token_of_the_screen_is_used(tmp_path, monkeypatch):
    # The file from before the mouse mode. It stays valid: turning injection
    # off costs no new dialog.
    portal_module.save_token(tmp_path / "screen", "screen-token")
    portal, bus = _portal_without_input(tmp_path, monkeypatch)
    await portal.open_screencast()

    options = next(m.body[1] for m in bus.calls if m.member == "SelectSources")
    assert options["restore_token"].value == "screen-token"
    assert (tmp_path / "screen").read_text() == "brand-new-token"
    assert not (tmp_path / "restore_token").exists(), "the other token is not touched"


async def test_without_input_zero_devices_does_not_warn(tmp_path, monkeypatch, caplog):
    # No device was asked for: granting none is normal.
    bus = FakeBus()
    bus.start_result["devices"] = Variant("u", 0)
    portal, _ = _portal_without_input(tmp_path, monkeypatch, bus)
    with caplog.at_level("WARNING"):
        await portal.open_screencast()
    assert "no input device" not in caplog.text


async def test_selectdevices_asks_for_every_device_and_the_persistence(
        tmp_path, monkeypatch):
    # **The mask is asked for ONCE, and it is complete.** The token only
    # restores a request with an IDENTICAL mask, so a mask that grows later
    # costs an authorisation dialog on the screen of a PC that nobody stands
    # in front of. The keyboard and the touchscreen are therefore asked for
    # before the code that uses them exists.
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()

    options = next(m.body[1] for m in bus.calls if m.member == "SelectDevices")
    assert options["types"].value == portal_module.DEVICE_ALL
    assert options["types"].value == 7, "keyboard | pointer | touchscreen"
    assert options["persist_mode"].value == portal_module.PERSIST_UNTIL_REVOKED


@pytest.mark.parametrize("mask, expected", [
    (0, "none"),
    (1, "keyboard"),
    (2, "pointer"),
    (4, "touchscreen"),
    (3, "keyboard+pointer"),
    (7, "keyboard+pointer+touchscreen"),
])
def test_device_names_reads_the_mask_bit_by_bit(mask, expected):
    assert portal_module.device_names(mask) == expected


async def test_a_partial_grant_warns_about_the_dialog_coming_back(
        tmp_path, monkeypatch, caplog):
    # The pointer is there, so the mouse mode works and the old warning stays
    # silent. But the token about to be saved carries a mask SMALLER than the
    # one asked for, so the portal will refuse to restore it at every start.
    # Nobody watches the screen of the PC: this has to be in the log.
    bus = FakeBus()
    bus.start_result["devices"] = Variant("u", portal_module.DEVICE_POINTER)
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with caplog.at_level("WARNING"):
        await portal.open_screencast()
    assert "no input device" not in caplog.text
    assert "granted pointer instead of keyboard+pointer+touchscreen" in caplog.text
    assert "at every start" in caplog.text


async def test_the_complete_grant_says_nothing(tmp_path, monkeypatch, caplog):
    # The normal case. An empty log is the expected answer.
    portal, _ = _portal(tmp_path, monkeypatch)
    with caplog.at_level("WARNING"):
        await portal.open_screencast()
    assert caplog.text == ""


async def test_without_input_a_partial_grant_says_nothing(
        tmp_path, monkeypatch, caplog):
    # `DESKRTC_INPUT=0` asks for no device at all. Being granted none is the
    # normal answer, not a partial grant.
    bus = FakeBus()
    bus.start_result["devices"] = Variant("u", 0)
    portal, _ = _portal_without_input(tmp_path, monkeypatch, bus)
    with caplog.at_level("WARNING"):
        await portal.open_screencast()
    assert "at every start" not in caplog.text


async def test_selectsources_never_asks_for_the_persistence(
        tmp_path, monkeypatch):
    # The portal answers "Remote desktop sessions cannot persist" and the
    # whole session fails. Verified on the real portal on 2026-09-11.
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()

    options = next(m.body[1] for m in bus.calls if m.member == "SelectSources")
    assert "persist_mode" not in options
    assert "restore_token" not in options


async def test_start_waits_longer_than_the_other_calls(
        tmp_path, monkeypatch):
    """`Start` is the only call that waits for a human, and it waits for TWO
    windows: the choice of the screen, then "Remote Control". Expiring is
    expensive — no token is saved, and everything has to be done again.
    """
    timeouts = []
    real_wait_for = portal_module.asyncio.wait_for

    async def spy(awaited, timeout):
        timeouts.append(timeout)
        return await real_wait_for(awaited, timeout)

    monkeypatch.setattr(portal_module.asyncio, "wait_for", spy)
    portal, _ = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()

    # CreateSession, SelectDevices, SelectSources, Start: the last one alone
    # goes out of the ordinary budget.
    assert timeouts[:3] == [60.0, 60.0, 60.0]
    assert timeouts[3] == portal_module.AUTHORISATION_TIMEOUT
    assert portal_module.AUTHORISATION_TIMEOUT > 60.0


async def test_a_high_portal_timeout_wins_over_the_default(
        tmp_path, monkeypatch):
    # `DESKRTC_PORTAL_TIMEOUT` can go above, never below: the budget of the
    # dialog is a floor.
    timeouts = []
    real_wait_for = portal_module.asyncio.wait_for

    async def spy(awaited, timeout):
        timeouts.append(timeout)
        return await real_wait_for(awaited, timeout)

    monkeypatch.setattr(portal_module.asyncio, "wait_for", spy)
    bus = FakeBus()
    monkeypatch.setattr(portal_module.ScreenCastPortal, "_connect",
                        _connection(bus))
    config = _config(tmp_path / "restore_token")
    config = dataclasses.replace(config, portal_timeout=300.0)
    await portal_module.ScreenCastPortal(config).open_screencast()
    assert timeouts[3] == 300.0


async def test_the_saved_token_goes_into_selectdevices(
        tmp_path, monkeypatch):
    portal_module.save_token(tmp_path / "restore_token", "old-token")
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()

    options = next(m.body[1] for m in bus.calls if m.member == "SelectDevices")
    assert options["restore_token"].value == "old-token"


async def test_the_new_token_replaces_the_old_one(tmp_path, monkeypatch):
    portal, _ = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    assert (tmp_path / "restore_token").read_text() == "brand-new-token"


async def test_stream_without_an_announced_size(tmp_path, monkeypatch):
    bus = FakeBus()
    bus.start_result["streams"] = Variant("a(ua{sv})", [(53, {})])
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    stream = await portal.open_screencast()
    assert (stream.width, stream.height) == (0, 0)


async def test_a_stream_of_zero_size_treated_as_missing(tmp_path, monkeypatch):
    bus = FakeBus()
    bus.start_result["streams"] = Variant(
        "a(ua{sv})", [(53, {"size": Variant("(ii)", (0, 1080))})])
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    stream = await portal.open_screencast()
    assert (stream.width, stream.height) == (0, 0)


# --- Error paths of `_call` --------------------------------------------------


@pytest.mark.parametrize("member, interface", [
    ("CreateSession", "RemoteDesktop"),
    ("SelectDevices", "RemoteDesktop"),
    ("SelectSources", "ScreenCast"),
    ("Start", "RemoteDesktop"),
])
async def test_a_refusal_of_the_portal_stops_the_sequence(
        tmp_path, monkeypatch, member, interface):
    # Code 1 = permission-denied. The message goes to the phone as it is:
    # "Authorisation refused on the PC". Every step must propagate it.
    bus = FakeBus()
    bus.codes[member] = 1
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with pytest.raises(PortalError) as info:
        await portal.open_screencast()
    assert info.value.reason == "permission-denied"


@pytest.mark.parametrize("member", ["CreateSession", "SelectDevices",
                                    "SelectSources", "Start"])
async def test_an_unknown_code_becomes_portal_error(tmp_path, monkeypatch, member):
    bus = FakeBus()
    bus.codes[member] = 42
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with pytest.raises(PortalError) as info:
        await portal.open_screencast()
    assert info.value.reason == "portal-error"


async def test_a_silent_portal_times_out(tmp_path, monkeypatch):
    # The portal accepts the call but never emits its `Response`. The message
    # displayed on the phone is not the same as for an error: "The PC did not
    # answer the authorisation request".
    bus = FakeBus()
    bus.silent.add("SelectDevices")
    monkeypatch.setattr(portal_module.ScreenCastPortal, "_connect",
                        _connection(bus))
    config = dataclasses.replace(_config(tmp_path / "restore_token"),
                                 portal_timeout=0.01)
    portal = portal_module.ScreenCastPortal(config)
    with pytest.raises(PortalError) as info:
        await portal.open_screencast()
    assert info.value.reason == "portal-timeout"


async def test_a_refused_method_call_becomes_portal_error(
        tmp_path, monkeypatch):
    # The portal does not even return a handle: the bus answers an ERROR.
    bus = FakeBus()
    bus.refused.add("SelectSources")
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with pytest.raises(PortalError) as info:
        await portal.open_screencast()
    assert info.value.reason == "portal-error"


async def test_a_cancelled_wait_leaves_nothing_behind(tmp_path, monkeypatch):
    # End of session while a dialog is being awaited. Without the `finally`,
    # the entry stayed in `_pending` until the end of the process.
    # The portal is silent FROM the first call: no `Response` is scheduled. On
    # a call that has already answered, the signal handler would remove the
    # entry by itself, and the test would pass without proving anything.
    bus = FakeBus()
    bus.silent.add("CreateSession")
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    task = asyncio.create_task(portal.open_screencast())
    # Wait for the pending entry to EXIST. Cancelling too early would fall
    # between two calls, where `_pending` is empty anyway: the test would pass
    # without proving anything.
    for _ in range(100):
        await asyncio.sleep(0)
        if portal._pending:
            break
    assert portal._pending, "the pending entry must be set before the cancellation"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert portal._pending == {}


async def test_no_stream_raises_no_stream(tmp_path, monkeypatch):
    bus = FakeBus()
    bus.start_result["streams"] = Variant("a(ua{sv})", [])
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with pytest.raises(PortalError) as info:
        await portal.open_screencast()
    assert info.value.reason == "no-stream"


async def test_a_refused_pointer_leaves_the_capture_working(
        tmp_path, monkeypatch, caplog):
    # `devices = 0`: the screen is shared, the input is not. We want a trace,
    # not a failure: the capture stays useful without the mouse mode.
    bus = FakeBus()
    bus.start_result["devices"] = Variant("u", 0)
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with caplog.at_level("WARNING"):
        stream = await portal.open_screencast()
    assert stream.node_id == 53
    assert "no input device" in caplog.text


async def test_the_keyboard_alone_warns_like_a_refusal(tmp_path, monkeypatch,
                                                       caplog):
    # `devices` is a bit MASK: KEYBOARD=1, POINTER=2, TOUCHSCREEN=4. Tested as
    # a boolean, `devices = 1` would pass without a word, and every injection
    # would then fail without anything explaining why.
    bus = FakeBus()
    bus.start_result["devices"] = Variant("u", 1)
    portal, _ = _portal(tmp_path, monkeypatch, bus)
    with caplog.at_level("WARNING"):
        await portal.open_screencast()
    assert "no input device" in caplog.text


async def test_the_granted_pointer_does_not_warn(tmp_path, monkeypatch, caplog):
    # POINTER alone, or POINTER with others: the mouse mode works. A mask
    # short of `DEVICE_ALL` warns about something else, tested on its own.
    for granted in (2, 3, 6, 7):
        caplog.clear()
        bus = FakeBus()
        bus.start_result["devices"] = Variant("u", granted)
        portal, _ = _portal(tmp_path, monkeypatch, bus)
        with caplog.at_level("WARNING"):
            await portal.open_screencast()
        assert "no input device" not in caplog.text, granted


async def test_notify_input_prefixes_session_and_options(
        tmp_path, monkeypatch):
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    await portal.notify_input("NotifyPointerMotionAbsolute", "udd",
                              [53, 10.5, 20.5])

    message = bus.calls[-1]
    assert message.interface == "org.freedesktop.portal.RemoteDesktop"
    assert message.member == "NotifyPointerMotionAbsolute"
    assert message.signature == "oa{sv}udd"
    assert message.body == ["/session/1", {}, 53, 10.5, 20.5]


async def test_notify_input_before_any_opening(tmp_path, monkeypatch):
    portal, _ = _portal(tmp_path, monkeypatch)
    with pytest.raises(PortalError) as info:
        await portal.notify_input("NotifyPointerMotionAbsolute", "udd",
                                  [53, 1.0, 2.0])
    assert info.value.reason == "portal-closed"


async def test_notify_input_after_close(tmp_path, monkeypatch):
    # The real case: a move in flight arrives after the end of the session. It
    # must not talk to a disconnected bus.
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    await portal.close()
    before = len(bus.calls)
    with pytest.raises(PortalError) as info:
        await portal.notify_input("NotifyPointerMotionAbsolute", "udd",
                                  [53, 1.0, 2.0])
    assert info.value.reason == "portal-closed"
    assert len(bus.calls) == before, "no message leaves after close()"


async def test_notify_input_refused_by_the_portal(tmp_path, monkeypatch):
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    bus.notify_fails = True
    with pytest.raises(PortalError) as info:
        await portal.notify_input("NotifyPointerMotionAbsolute", "udd",
                                  [53, 1.0, 2.0])
    assert info.value.reason == "input-failed"


async def test_close_closes_the_session_and_the_bus(tmp_path, monkeypatch):
    portal, bus = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    await portal.close()
    assert ("org.freedesktop.portal.Session", "Close") in [
        (m.interface, m.member) for m in bus.calls]
    assert bus.disconnected is True


async def test_close_closes_the_pipewire_descriptor(tmp_path, monkeypatch):
    """The descriptor comes from the portal. Without a close, every session
    would leak one, and the server would end up unable to open any more.

    A pipe rather than an `os.fstat` on the integer: after an `os.close`, the
    kernel can reassign the SAME integer to the next opening of the process,
    and the test would pass or fail at random. The read end, for its part,
    says without ambiguity whether the write end is closed: it returns EOF.
    """
    read_end, write_end = os.pipe()
    os.set_blocking(read_end, False)
    bus = FakeBus()
    os.close(bus.fd)          # the default descriptor is not used here
    bus.fd = write_end
    try:
        portal, _ = _portal(tmp_path, monkeypatch, bus)
        stream = await portal.open_screencast()
        assert stream.fd == write_end
        with pytest.raises(BlockingIOError):
            os.read(read_end, 1)       # write end open: nothing to read
        await portal.close()
        assert os.read(read_end, 1) == b"", "the write end must be closed"
    finally:
        os.close(read_end)


async def test_closing_twice_does_not_raise(tmp_path, monkeypatch):
    # `session.py` closes inside a `finally` that can run after a first stop.
    # A second `os.close` on the same integer would close a descriptor that
    # now belongs to somebody else.
    portal, _ = _portal(tmp_path, monkeypatch)
    await portal.open_screencast()
    await portal.close()
    await portal.close()
