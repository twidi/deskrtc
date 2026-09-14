import asyncio
import logging

from dbus_fast import MessageType

from deskrtc.screen import (APPLICATION, DEFAULT_REASON, SleepInhibitor,
                            WAKE_COMMAND, wake_environment, wake_screen)


# --- fake subprocess ---

class FakeProcess:
    def __init__(self, code=0, output=b"", slow=False):
        self.returncode = code
        self.killed = False
        self._output = output
        self._slow = slow

    async def communicate(self):
        if self._slow:
            await asyncio.sleep(30)
        return self._output, b""

    def kill(self):
        self.killed = True

    async def wait(self):
        return self.returncode


class FakeLauncher:
    def __init__(self, process=None, exception=None):
        self.process = process if process is not None else FakeProcess()
        self.exception = exception
        self.args = None
        self.kwargs = None

    async def __call__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        if self.exception is not None:
            raise self.exception
        return self.process


# --- fake DBus bus ---

class FakeResponse:
    def __init__(self, body=(), message_type=MessageType.METHOD_RETURN,
                 error_name=None):
        self.body = list(body)
        self.message_type = message_type
        self.error_name = error_name


class FakeBus:
    def __init__(self, responses=None, exception=None):
        self.responses = list(responses or [])
        self.exception = exception
        self.calls = []
        self.disconnected = False

    async def call(self, message):
        self.calls.append(message)
        if self.exception is not None:
            raise self.exception
        if self.responses:
            return self.responses.pop(0)
        return FakeResponse([1130])

    def disconnect(self):
        self.disconnected = True


class BusFactory:
    def __init__(self, bus=None, exception=None):
        self.bus = bus if bus is not None else FakeBus()
        self.exception = exception
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        if self.exception is not None:
            raise self.exception
        return self.bus


def members(bus):
    return [m.member for m in bus.calls]


# --- environment of the wake ---

def test_the_environment_completes_the_missing_variables(monkeypatch):
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    env = wake_environment()
    assert env["QT_QPA_PLATFORM"] == "wayland"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"


def test_the_environment_keeps_the_existing_variables(monkeypatch):
    # The systemd service can receive another Wayland display. The completion
    # must never overwrite what the session provides.
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland-egl")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-3")
    env = wake_environment()
    assert env["QT_QPA_PLATFORM"] == "wayland-egl"
    assert env["WAYLAND_DISPLAY"] == "wayland-3"


def test_the_environment_does_not_modify_os_environ(monkeypatch):
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    wake_environment()
    import os
    assert "QT_QPA_PLATFORM" not in os.environ


# --- waking the screen ---

async def test_successful_wake(caplog):
    launcher = FakeLauncher(FakeProcess(code=0))
    with caplog.at_level(logging.INFO, logger="deskrtc.screen"):
        assert await wake_screen(launcher=launcher) is True
    assert launcher.args == WAKE_COMMAND
    assert launcher.kwargs["env"]["QT_QPA_PLATFORM"] == "wayland"
    assert "screen woken" in caplog.text


async def test_wake_with_a_non_zero_code(caplog):
    launcher = FakeLauncher(FakeProcess(code=1, output="unknown screen\n".encode()))
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await wake_screen(launcher=launcher) is False
    assert "cannot wake the screen" in caplog.text


async def test_missing_command(caplog):
    launcher = FakeLauncher(exception=FileNotFoundError("kscreen-doctor"))
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await wake_screen(launcher=launcher) is False
    assert "cannot wake the screen" in caplog.text


async def test_wake_timeout_exceeded(caplog):
    process = FakeProcess(slow=True)
    launcher = FakeLauncher(process)
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await wake_screen(launcher=launcher, timeout=0.05) is False
    assert "cannot wake the screen" in caplog.text
    # Without `kill`, the process would stay behind the session.
    assert process.killed


async def test_the_wake_leaves_no_task():
    launcher = FakeLauncher(FakeProcess(slow=True))
    await wake_screen(launcher=launcher, timeout=0.05)
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


# --- inhibition of the sleep ---

async def test_inhibit_stores_the_cookie():
    bus = FakeBus([FakeResponse([4242])])
    factory = BusFactory(bus)
    inhibitor = SleepInhibitor(bus_factory=factory)
    assert await inhibitor.inhibit() is True
    assert members(bus) == ["Inhibit"]
    assert bus.calls[0].body == [APPLICATION, DEFAULT_REASON]
    assert inhibitor.cookie == 4242


async def test_inhibit_passes_the_reason_on():
    bus = FakeBus([FakeResponse([7])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit("trial")
    assert bus.calls[0].body == [APPLICATION, "trial"]


async def test_inhibiting_twice_calls_only_once():
    bus = FakeBus([FakeResponse([7])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit()
    await inhibitor.inhibit()
    assert members(bus) == ["Inhibit"]


async def test_release_uninhibits_with_the_right_cookie():
    bus = FakeBus([FakeResponse([4242]), FakeResponse([])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit()
    await inhibitor.release()
    assert members(bus) == ["Inhibit", "UnInhibit"]
    assert bus.calls[1].body == [4242]
    assert bus.disconnected
    assert inhibitor.cookie is None


async def test_releasing_twice_calls_only_once():
    bus = FakeBus([FakeResponse([4242]), FakeResponse([])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit()
    await inhibitor.release()
    await inhibitor.release()
    assert members(bus) == ["Inhibit", "UnInhibit"]


async def test_releasing_without_inhibiting_does_nothing():
    factory = BusFactory()
    inhibitor = SleepInhibitor(bus_factory=factory)
    await inhibitor.release()
    assert factory.calls == 0
    assert factory.bus.calls == []


async def test_an_unreachable_bus_swallows_the_error(caplog):
    factory = BusFactory(exception=OSError("bus missing"))
    inhibitor = SleepInhibitor(bus_factory=factory)
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await inhibitor.inhibit() is False
    assert "cannot inhibit the sleep" in caplog.text
    assert inhibitor.cookie is None
    # And the release that follows stays silent.
    await inhibitor.release()


async def test_an_error_response_is_swallowed(caplog):
    bus = FakeBus([FakeResponse([], MessageType.ERROR,
                                "org.freedesktop.DBus.Error.ServiceUnknown")])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await inhibitor.inhibit() is False
    assert "cannot inhibit the sleep" in caplog.text
    assert inhibitor.cookie is None
    # The bus opened for nothing is closed again: otherwise the socket would
    # leak.
    assert bus.disconnected


async def test_an_error_during_the_call_is_swallowed(caplog):
    bus = FakeBus(exception=OSError("bus cut"))
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await inhibitor.inhibit() is False
    assert bus.disconnected


async def test_an_error_at_the_release_is_swallowed(caplog):
    bus = FakeBus([FakeResponse([4242])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit()
    bus.exception = OSError("bus cut")
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        await inhibitor.release()
    assert "cannot release the inhibition" in caplog.text
    # The bus closes anyway, and the state is clean.
    assert bus.disconnected
    assert inhibitor.cookie is None


async def test_a_failing_bus_close_is_swallowed():
    class BrokenBus(FakeBus):
        def disconnect(self):
            raise OSError("already closed")

    bus = BrokenBus([FakeResponse([4242]), FakeResponse([])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    await inhibitor.inhibit()
    await inhibitor.release()
    assert inhibitor.cookie is None


async def test_a_response_without_a_cookie_is_swallowed(caplog):
    # An empty body would make `IndexError` raise when reading the cookie.
    bus = FakeBus([FakeResponse([])])
    inhibitor = SleepInhibitor(bus_factory=BusFactory(bus))
    with caplog.at_level(logging.WARNING, logger="deskrtc.screen"):
        assert await inhibitor.inhibit() is False
    assert inhibitor.cookie is None
