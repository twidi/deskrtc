import pathlib
import socket
import subprocess

import pytest

from deskrtc.auth import hash_password
from deskrtc.config import Config, ConfigError


def fake_resolver(host, port, family, socktype):
    return [(family, socktype, 17, "", ("162.159.207.0", port))]


def fake_route(cmd, **kwargs):
    assert cmd == ["ip", "route", "get", "1.1.1.1"]
    return subprocess.CompletedProcess(
        cmd, 0,
        stdout="1.1.1.1 via 192.0.2.1 dev wlan0 src 192.0.2.10 uid 1000 \n    cache\n",
        stderr="")


# The digest is mandatory: without it, no `from_env` returns a configuration.
# Every call that does not test it provides it. Hashed only once: scrypt costs
# about 90 ms.
PASSWORD = "password-ok"
DIGEST = hash_password(PASSWORD)


def full_env(env=None):
    full = {"DESKRTC_PASSWORD_HASH": DIGEST}
    full.update(env or {})
    return full


def build(env=None):
    return Config.from_env(full_env(env), resolver=fake_resolver,
                           route_runner=fake_route)


def test_defaults():
    c = build()
    assert c.host == "127.0.0.1"
    assert c.port == 8080
    assert c.max_height == 1080
    assert c.max_fps == 15
    assert c.bitrate == 4000
    assert c.encoder == "x264"
    assert c.qp == 20
    assert c.repeat_ms == 250
    assert c.portal_timeout == 60.0
    assert c.turn_timeout == 5.0
    assert c.ice_fail_delay == 10.0
    assert c.stun_host == "stun.cloudflare.com"
    assert c.stun_port == 3478
    assert c.cf_turn_key_id == ""
    assert c.cf_turn_api_token == ""
    assert c.session_hours == 8.0


def test_stun_resolved_into_an_ip_address():
    # Rule of spec 4.5: webrtcbin ignores STUN host names.
    seen = []

    def resolver(host, port, family, socktype):
        seen.append((host, port))
        return [(family, socktype, 17, "", ("162.159.207.0", port))]

    c = Config.from_env(full_env(), resolver=resolver, route_runner=fake_route)
    assert seen == [("stun.cloudflare.com", 3478)]
    assert c.stun_ip == "162.159.207.0"


def test_ipv4_of_the_default_interface():
    assert build().default_ipv4 == "192.0.2.10"


def test_override_by_the_environment():
    c = build({"DESKRTC_PORT": "9000", "DESKRTC_MAX_FPS": "30",
               "DESKRTC_ENCODER": "va", "DESKRTC_STUN": "stun.example.net:1234"})
    assert c.port == 9000
    assert c.max_fps == 30
    assert c.encoder == "va"
    assert c.stun_host == "stun.example.net"
    assert c.stun_port == 1234


def test_max_fps_zero_disables_the_ceiling():
    assert build({"DESKRTC_MAX_FPS": "0"}).max_fps == 0


def test_negative_max_fps_refused():
    with pytest.raises(ConfigError, match="DESKRTC_MAX_FPS"):
        build({"DESKRTC_MAX_FPS": "-15"})


def test_the_ceiling_of_the_height_is_read_and_bounded():
    # **A ceiling, not a size** (30). Zero and one have no meaning for a
    # frame: H.264 needs even dimensions, so two is the smallest there is.
    # Left unbounded, a `0` would reach `encoded_size` and fail far from
    # here, on a pipeline nobody could read.
    assert build({"DESKRTC_MAX_HEIGHT": "720"}).max_height == 720
    for refused in ("0", "1", "-1080"):
        with pytest.raises(ConfigError, match="DESKRTC_MAX_HEIGHT"):
            build({"DESKRTC_MAX_HEIGHT": refused})


def test_repeat_ms_zero_disables_the_repeat():
    assert build({"DESKRTC_REPEAT_MS": "0"}).repeat_ms == 0


def test_negative_repeat_ms_refused():
    with pytest.raises(ConfigError, match="DESKRTC_REPEAT_MS"):
        build({"DESKRTC_REPEAT_MS": "-1"})


@pytest.mark.parametrize("value", ["0", "-5"])
def test_bitrate_under_one_refused(value):
    # The bucket of the sender divides by it (4.17): a ceiling of zero would
    # fail in a GStreamer thread, long after the start.
    with pytest.raises(ConfigError, match="DESKRTC_BITRATE"):
        build({"DESKRTC_BITRATE": value})


def test_unknown_encoder_refused():
    with pytest.raises(ConfigError, match="DESKRTC_ENCODER"):
        build({"DESKRTC_ENCODER": "vp9"})


def test_qp_out_of_bounds_refused():
    with pytest.raises(ConfigError, match="DESKRTC_QP"):
        build({"DESKRTC_QP": "60"})


def test_the_token_path_is_absolute():
    # `_v2`: the combined portal session (screen + pointer) is NOT covered by
    # the token of a screen-only session. A distinct name keeps the old token
    # intact, and allows going back without asking for the authorisation
    # again.
    c = build()
    assert c.token_path == pathlib.Path.home() / ".local/state/deskrtc/restore_token_v3"
    assert c.token_path.is_absolute()


def test_unreadable_stun_port_refused():
    with pytest.raises(ConfigError, match="DESKRTC_STUN"):
        build({"DESKRTC_STUN": "host:abc"})


def test_a_failing_stun_resolution_raises_a_clear_error():
    def broken_resolver(*a, **k):
        raise socket.gaierror("unknown name")

    with pytest.raises(ConfigError, match="DESKRTC_STUN"):
        Config.from_env(full_env(), resolver=broken_resolver, route_runner=fake_route)


def test_a_stun_resolution_without_result_raises_a_clear_error():
    # `getaddrinfo` can return an empty list without raising: without this
    # test, `from_env` would die on a bare `IndexError` at startup.
    def empty_resolver(*a, **k):
        return []

    with pytest.raises(ConfigError, match="no IPv4 address"):
        Config.from_env(full_env(), resolver=empty_resolver, route_runner=fake_route)


def test_an_unreadable_default_route_gives_an_empty_string():
    def silent_route(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    c = Config.from_env(full_env(), resolver=fake_resolver,
                        route_runner=silent_route)
    assert c.default_ipv4 == ""


def test_missing_digest_refused():
    with pytest.raises(ConfigError, match="DESKRTC_PASSWORD_HASH is mandatory"):
        Config.from_env({}, resolver=fake_resolver, route_runner=fake_route)


def test_empty_digest_refused():
    with pytest.raises(ConfigError, match="DESKRTC_PASSWORD_HASH is mandatory"):
        Config.from_env({"DESKRTC_PASSWORD_HASH": ""}, resolver=fake_resolver,
                        route_runner=fake_route)


def test_the_message_points_to_the_command():
    with pytest.raises(ConfigError) as info:
        Config.from_env({}, resolver=fake_resolver, route_runner=fake_route)
    assert "python -m deskrtc hash-password" in str(info.value)


def test_digest_accepted():
    assert build().password_hash == DIGEST


def test_malformed_digest_refused():
    for value in (PASSWORD, "scrypt$15$8$1", DIGEST[:-4],
                  "scrypt$25$8$1$c2Vs$" + DIGEST.split("$")[5]):
        with pytest.raises(ConfigError) as info:
            Config.from_env({"DESKRTC_PASSWORD_HASH": value},
                            resolver=fake_resolver, route_runner=fake_route)
        assert "malformed" in str(info.value)
        assert "python -m deskrtc hash-password" in str(info.value)


def test_the_old_cleartext_variable_is_ignored():
    # `DESKRTC_PASSWORD` no longer exists: an unmigrated `.env` must fail
    # clearly, not start a server without a password.
    with pytest.raises(ConfigError, match="DESKRTC_PASSWORD_HASH is mandatory"):
        Config.from_env({"DESKRTC_PASSWORD": PASSWORD},
                        resolver=fake_resolver, route_runner=fake_route)


def test_session_hours_overridden():
    assert build({"DESKRTC_SESSION_HOURS": "0.5"}).session_hours == 0.5


def test_session_hours_of_zero_refused():
    with pytest.raises(ConfigError, match="DESKRTC_SESSION_HOURS"):
        build({"DESKRTC_SESSION_HOURS": "0"})


def test_negative_session_hours_refused():
    with pytest.raises(ConfigError, match="DESKRTC_SESSION_HOURS"):
        build({"DESKRTC_SESSION_HOURS": "-1"})


def test_unreadable_session_hours_refused():
    with pytest.raises(ConfigError, match="DESKRTC_SESSION_HOURS"):
        build({"DESKRTC_SESSION_HOURS": "eight"})


def test_repr_shows_neither_the_password_nor_the_turn_token():
    # `repr(config)` can land in a traceback or a debug log.
    c = build({"CF_TURN_API_TOKEN": "secret-turn-token"})
    text = repr(c)
    assert PASSWORD not in text
    assert DIGEST not in text
    assert "secret-turn-token" not in text
    assert "password" not in text
    assert "cf_turn_api_token" not in text
    # The rest of the configuration stays readable.
    assert "cf_turn_key_id" in text


def test_non_finite_session_hours_refused():
    # `float("nan")` and `float("inf")` pass `float()` and the `<= 0` test.
    # Without a guard, every successful connection would then raise inside
    # `issue_token`: `int(nan)` returns `ValueError`, `int(inf)` returns
    # `OverflowError`, so a 500 on every good password.
    for value in ("nan", "inf", "-inf", "Infinity"):
        with pytest.raises(ConfigError, match="DESKRTC_SESSION_HOURS"):
            build({"DESKRTC_SESSION_HOURS": value})


def test_wake_screen_active_by_default():
    # Screen off = black stream. The wake is therefore active without setting
    # anything.
    assert build().wake_screen is True


def test_wake_screen_disabled():
    assert build({"DESKRTC_WAKE_SCREEN": "0"}).wake_screen is False


def test_wake_screen_accepts_several_spellings():
    trues = ("1", "true", "TRUE", "True", "oui", "OUI")
    falses = ("0", "false", "FALSE", "False", "non", "NON")
    for value in trues:
        assert build({"DESKRTC_WAKE_SCREEN": value}).wake_screen is True, value
    for value in falses:
        assert build({"DESKRTC_WAKE_SCREEN": value}).wake_screen is False, value


def test_wake_screen_spaces_ignored():
    assert build({"DESKRTC_WAKE_SCREEN": " 0 "}).wake_screen is False


def test_empty_wake_screen_takes_the_default():
    assert build({"DESKRTC_WAKE_SCREEN": ""}).wake_screen is True


def test_unreadable_wake_screen_refused():
    for value in ("2", "yes", "maybe", "-1"):
        with pytest.raises(ConfigError, match="DESKRTC_WAKE_SCREEN"):
            build({"DESKRTC_WAKE_SCREEN": value})


def test_input_active_by_default():
    assert build().allow_input is True


def test_input_disabled():
    # Master switch of the mouse mode, on the PC side. At `0`, the portal is
    # not even asked for the control of the input devices.
    assert build({"DESKRTC_INPUT": "0"}).allow_input is False


def test_the_two_token_paths_are_distinct():
    # Each mode has its own authorisation, so its own token. Mixing them up
    # would present a token of a ScreenCast session to a RemoteDesktop
    # session.
    c = build()
    assert c.token_path.name == "restore_token_v3"
    assert c.token_path_screen.name == "restore_token"
    assert c.token_path != c.token_path_screen
    assert c.token_path_screen.is_absolute()


def test_two_identical_token_paths_are_refused():
    # A `.env` written before the mouse mode can carry the old default. The
    # two settings would then point at the same file, and the token of the
    # combined session would overwrite the one of the screen-only session.
    with pytest.raises(ConfigError, match="the same file"):
        build({"DESKRTC_TOKEN_PATH": "~/.local/state/deskrtc/restore_token"})


def test_an_explicit_and_distinct_screen_path_is_accepted():
    c = build({"DESKRTC_TOKEN_PATH": "/tmp/a", "DESKRTC_TOKEN_PATH_SCREEN": "/tmp/b"})
    assert (str(c.token_path), str(c.token_path_screen)) == ("/tmp/a", "/tmp/b")


def test_the_guard_sees_through_the_path_detours(tmp_path):
    # `a/../a/tk` and `a/tk` are the same file. A literal comparison would let
    # it through, and the combined token would overwrite the one of the screen.
    (tmp_path / "a").mkdir()
    with pytest.raises(ConfigError, match="the same file"):
        build({"DESKRTC_TOKEN_PATH": str(tmp_path / "a" / "tk"),
               "DESKRTC_TOKEN_PATH_SCREEN": str(tmp_path / "a" / ".." / "a" / "tk")})


def test_the_guard_sees_through_a_symbolic_link(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    with pytest.raises(ConfigError, match="the same file"):
        build({"DESKRTC_TOKEN_PATH": str(tmp_path / "real" / "tk"),
               "DESKRTC_TOKEN_PATH_SCREEN": str(tmp_path / "link" / "tk")})


def test_the_guard_keeps_the_path_as_it_was_given(tmp_path):
    # We compare the RESOLVED paths, but we save the ones we received:
    # resolving silently would change what the user wrote.
    (tmp_path / "link").symlink_to(tmp_path)
    c = build({"DESKRTC_TOKEN_PATH": str(tmp_path / "one"),
               "DESKRTC_TOKEN_PATH_SCREEN": str(tmp_path / "link" / "two")})
    assert str(c.token_path_screen) == str(tmp_path / "link" / "two")


def test_unreadable_input_refused():
    with pytest.raises(ConfigError, match="DESKRTC_INPUT"):
        build({"DESKRTC_INPUT": "maybe"})
