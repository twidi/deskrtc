"""Entry point: subcommands, `DESKRTC_LOG`, port already taken.

`main()` reads a real `.env` file: every test replaces `_load_local_env` by an
empty function. No test starts a server.

`main([])` and not `main()`: without an explicit argument, the function would
read `sys.argv`, so the options of pytest.
"""
import logging
import types

import pytest

from deskrtc import __main__ as entry_point
from deskrtc.auth import verify_digest
from deskrtc.config import ConfigError


FAKE_CONFIG = types.SimpleNamespace(
    host="127.0.0.1", port=8080, encoder="x264", max_fps=15, bitrate=4000,
    stun_ip="1.2.3.4", cf_turn_key_id="key")


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.setattr(entry_point, "_load_local_env", lambda: None)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.delenv("DESKRTC_LOG", raising=False)


def _simulated_config(monkeypatch, error=None):
    def from_env():
        if error:
            raise error
        return FAKE_CONFIG

    monkeypatch.setattr(entry_point, "Config",
                        types.SimpleNamespace(from_env=from_env))
    monkeypatch.setattr(entry_point, "create_app", lambda config: "application")


def test_an_invalid_log_level_is_refused(monkeypatch):
    # `basicConfig` would raise a bare `ValueError` on an unknown value.
    monkeypatch.setenv("DESKRTC_LOG", "CHATTY")
    _simulated_config(monkeypatch)
    calls = []
    monkeypatch.setattr(entry_point.web, "run_app",
                        lambda *a, **k: calls.append(a))
    assert entry_point.main([]) == 1
    assert calls == []


def test_the_log_level_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("DESKRTC_LOG", "debug")
    _simulated_config(monkeypatch)
    calls = []
    monkeypatch.setattr(entry_point.web, "run_app",
                        lambda *a, **k: calls.append(k))
    assert entry_point.main([]) == 0
    assert len(calls) == 1


def test_a_port_already_taken_returns_an_error_code(monkeypatch):
    # `web.run_app` raises `OSError` if the port is busy. Without a guard, the
    # raw Python traceback goes back to the user.
    _simulated_config(monkeypatch)

    def failing_run_app(*a, **k):
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(entry_point.web, "run_app", failing_run_app)
    assert entry_point.main([]) == 1


def test_an_invalid_configuration_returns_an_error_code(monkeypatch):
    _simulated_config(monkeypatch, error=ConfigError("DESKRTC_PORT unreadable"))
    monkeypatch.setattr(entry_point.web, "run_app",
                        lambda *a, **k: pytest.fail("the server must not start"))
    assert entry_point.main([]) == 1



def test_the_startup_line_names_the_default_profile(monkeypatch, caplog):
    # The phone may change both ceilings at every connection: the line says
    # which profile a session STARTS on, not a ceiling (quality slider, 3).
    _simulated_config(monkeypatch)
    monkeypatch.setattr(entry_point.web, "run_app", lambda *a, **k: None)
    with caplog.at_level(logging.INFO):
        entry_point.main([])
    line = next(r.getMessage() for r in caplog.records
                if r.getMessage().startswith("listening on"))
    assert "default profile 4000 kbit/s, 15 fps" in line
    assert "ceiling" not in line

# --- hash-password subcommand -----------------------------------------------


def simulated_inputs(monkeypatch, *values):
    """Replaces `getpass` and returns the list of the displayed prompts."""
    prompts = []
    sequence = iter(values)

    def fake_getpass(prompt):
        prompts.append(prompt)
        return next(sequence)

    monkeypatch.setattr(entry_point.getpass, "getpass", fake_getpass)
    return prompts


def test_hash_password_prints_one_single_line(monkeypatch, capsys):
    prompts = simulated_inputs(monkeypatch, "a-password", "a-password")
    assert entry_point.main(["hash-password"]) == 0
    output = capsys.readouterr()
    assert output.err == ""
    lines = output.out.splitlines()
    assert len(lines) == 1
    key, _, digest = lines[0].partition("=")
    assert key == "DESKRTC_PASSWORD_HASH"
    assert verify_digest(digest, "a-password")
    assert not verify_digest(digest, "a-passwor")
    assert prompts == ["Password: ", "Confirmation: "]


def test_hash_password_refuses_fewer_than_ten_characters(monkeypatch, capsys):
    simulated_inputs(monkeypatch, "short", "short")
    assert entry_point.main(["hash-password"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "10" in output.err


def test_hash_password_accepts_ten_characters(monkeypatch, capsys):
    simulated_inputs(monkeypatch, "a" * 10, "a" * 10)
    assert entry_point.main(["hash-password"]) == 0
    assert capsys.readouterr().out.startswith("DESKRTC_PASSWORD_HASH=scrypt$")


def test_hash_password_refuses_two_different_entries(monkeypatch, capsys):
    simulated_inputs(monkeypatch, "a-password", "another-password")
    assert entry_point.main(["hash-password"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.strip() != ""


def test_hash_password_reads_neither_env_nor_configuration(monkeypatch, capsys):
    # The command must work on a machine without `.env`: it is the one that
    # serves to fill it.
    monkeypatch.setattr(entry_point, "_load_local_env",
                        lambda: pytest.fail("`.env` must not be read"))
    monkeypatch.setattr(entry_point, "Config", types.SimpleNamespace(
        from_env=lambda: pytest.fail("the configuration must not be read")))
    simulated_inputs(monkeypatch, "a-password", "a-password")
    assert entry_point.main(["hash-password"]) == 0
    assert capsys.readouterr().out.startswith("DESKRTC_PASSWORD_HASH=")


def test_an_unknown_argument_returns_a_usage(monkeypatch, capsys):
    monkeypatch.setattr(entry_point.web, "run_app",
                        lambda *a, **k: pytest.fail("the server must not start"))
    assert entry_point.main(["hash-passwd"]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "usage" in output.err.lower()


def test_hash_password_accepts_no_extra_argument(monkeypatch, capsys):
    simulated_inputs(monkeypatch)
    assert entry_point.main(["hash-password", "too-many"]) == 2
    assert "usage" in capsys.readouterr().err.lower()
