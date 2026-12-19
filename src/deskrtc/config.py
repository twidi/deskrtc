"""Reading and validation of the configuration, from the environment."""
from __future__ import annotations

import dataclasses
import math
import os
import pathlib
import re
import socket
import subprocess
from collections.abc import Mapping

from .auth import digest_valid

#: Token of the COMBINED screen + input session.
#:
#: `_v3` since the request went from the pointer alone to `DEVICE_ALL`
#: (`portal.py`). A token only restores a request with the SAME device mask,
#: so the `_v2` file could no longer serve. It is left on the disk on purpose:
#: a version of the code from before this change still starts without a dialog.
DEFAULT_TOKEN_PATH = "~/.local/state/deskrtc/restore_token_v3"
#: Token of the ScreenCast-ONLY session, used when `DESKRTC_INPUT=0`.
#: This is the file from before the mouse mode: it stays valid, so turning
#: injection off costs no new dialog.
DEFAULT_TOKEN_PATH_SCREEN = "~/.local/state/deskrtc/restore_token"
ENCODERS = ("x264", "va")

# Spellings accepted for a yes/no setting. `oui` and `non` stay as they are:
# they are values the user already has in his `.env`, and dropping them would
# change the behaviour.
BOOLEANS = {"1": True, "true": True, "oui": True,
            "0": False, "false": False, "non": False}

# The password never enters the configuration: `.env` holds only its digest,
# produced by this command.
DIGEST_HINT = ("run `python -m deskrtc hash-password` and paste the line "
               "into .env")


class ConfigError(Exception):
    """Invalid configuration. The process must stop."""


@dataclasses.dataclass(frozen=True)
class Config:
    host: str
    port: int
    max_height: int
    max_fps: int
    bitrate: int
    encoder: str
    qp: int
    repeat_ms: int
    portal_timeout: float
    turn_timeout: float
    ice_fail_delay: float
    token_path: pathlib.Path
    token_path_screen: pathlib.Path
    stun_host: str
    stun_port: int
    stun_ip: str
    cf_turn_key_id: str
    # `repr=False`: `repr(config)` can land in a traceback or a debug log.
    # Neither the password nor the API token must appear there.
    cf_turn_api_token: str = dataclasses.field(repr=False)
    default_ipv4: str
    password_hash: str = dataclasses.field(repr=False)
    session_hours: float
    wake_screen: bool
    allow_input: bool

    @property
    def stun_uri(self) -> str:
        """STUN URI for webrtcbin. Literal IP address, see spec 4.5."""
        return f"stun://{self.stun_ip}:{self.stun_port}"

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        resolver=socket.getaddrinfo,
        route_runner=subprocess.run,
    ) -> "Config":
        env = os.environ if env is None else env

        def integer(name: str, default: int) -> int:
            raw = env.get(name, "")
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc

        def boolean(name: str, default: bool) -> bool:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            value = BOOLEANS.get(raw.lower())
            if value is None:
                raise ConfigError(
                    f"{name} must be 0/1, true/false or oui/non, got {raw!r}")
            return value

        def floating(name: str, default: float) -> float:
            raw = env.get(name, "")
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError as exc:
                raise ConfigError(f"{name} must be a number, got {raw!r}") from exc

        # The digest first: without it nothing else matters, and the message
        # must be the first one the user sees. The minimum password length is
        # enforced by `hash-password`: the configuration now sees only the
        # digest.
        password_hash = env.get("DESKRTC_PASSWORD_HASH", "")
        if not password_hash:
            raise ConfigError(
                f"DESKRTC_PASSWORD_HASH is mandatory: {DIGEST_HINT}")
        if not digest_valid(password_hash):
            # The message never quotes the value it received: it goes into the
            # service log.
            raise ConfigError(
                f"DESKRTC_PASSWORD_HASH is malformed: {DIGEST_HINT}")

        session_hours = floating("DESKRTC_SESSION_HOURS", 8.0)
        # `isfinite`: `float()` accepts `nan` and `inf`, and `nan <= 0` is
        # false. Both would therefore pass the validation, and then make
        # `int()` raise inside `issue_token` on every successful connection.
        if not math.isfinite(session_hours) or session_hours <= 0:
            raise ConfigError(
                f"DESKRTC_SESSION_HOURS must be a finite and strictly "
                f"positive number, got {session_hours}")

        # **A ceiling, not a size** (30). The stream keeps the shape of the
        # screen the portal gave, and only comes down when it is taller than
        # this. A screen under it is sent as it is: scaling UP costs pixels to
        # encode and returns no detail at all.
        max_height = integer("DESKRTC_MAX_HEIGHT", 1080)
        if max_height < 2:
            raise ConfigError(
                f"DESKRTC_MAX_HEIGHT must be at least 2, got {max_height}")

        max_fps = integer("DESKRTC_MAX_FPS", 15)
        if max_fps < 0:
            raise ConfigError(f"DESKRTC_MAX_FPS must be positive or zero, got {max_fps}")

        encoder = env.get("DESKRTC_ENCODER") or "x264"
        if encoder not in ENCODERS:
            raise ConfigError(
                f"DESKRTC_ENCODER must be {' or '.join(ENCODERS)}, got {encoder!r}")

        qp = integer("DESKRTC_QP", 20)
        if not 0 <= qp <= 51:
            raise ConfigError(f"DESKRTC_QP must be between 0 and 51, got {qp}")

        repeat_ms = integer("DESKRTC_REPEAT_MS", 250)
        if repeat_ms < 0:
            raise ConfigError(
                f"DESKRTC_REPEAT_MS must be positive or zero, got {repeat_ms}")

        # The average ceiling of the bucket of the sender (4.17), which divides
        # by it.
        bitrate = integer("DESKRTC_BITRATE", 4000)
        if bitrate < 1:
            raise ConfigError(f"DESKRTC_BITRATE must be at least 1, got {bitrate}")

        stun = env.get("DESKRTC_STUN") or "stun.cloudflare.com:3478"
        stun_host, _, port_txt = stun.partition(":")
        try:
            stun_port = int(port_txt) if port_txt else 3478
        except ValueError as exc:
            raise ConfigError(f"DESKRTC_STUN: unreadable port in {stun!r}") from exc
        try:
            addresses = resolver(stun_host, stun_port, socket.AF_INET, socket.SOCK_DGRAM)
        except OSError as exc:
            raise ConfigError(f"DESKRTC_STUN: cannot resolve {stun_host!r}") from exc
        if not addresses:
            # `getaddrinfo` can return an empty list without raising. Without
            # this test, the startup would die on a bare `IndexError`.
            raise ConfigError(f"DESKRTC_STUN: no IPv4 address for {stun_host!r}")
        stun_ip = addresses[0][4][0]

        token_path = pathlib.Path(
            env.get("DESKRTC_TOKEN_PATH") or DEFAULT_TOKEN_PATH).expanduser()

        return cls(
            host=env.get("DESKRTC_HOST") or "127.0.0.1",
            port=integer("DESKRTC_PORT", 8080),
            max_height=max_height,
            max_fps=max_fps,
            bitrate=bitrate,
            encoder=encoder,
            qp=qp,
            repeat_ms=repeat_ms,
            portal_timeout=floating("DESKRTC_PORTAL_TIMEOUT", 60.0),
            turn_timeout=floating("DESKRTC_TURN_TIMEOUT", 5.0),
            ice_fail_delay=floating("DESKRTC_ICE_FAIL_DELAY", 10.0),
            token_path=token_path,
            token_path_screen=screen_token_path(env, token_path),
            stun_host=stun_host,
            stun_port=stun_port,
            stun_ip=stun_ip,
            cf_turn_key_id=env.get("CF_TURN_KEY_ID", ""),
            cf_turn_api_token=env.get("CF_TURN_API_TOKEN", ""),
            default_ipv4=_default_ipv4(route_runner),
            password_hash=password_hash,
            session_hours=session_hours,
            wake_screen=boolean("DESKRTC_WAKE_SCREEN", True),
            allow_input=boolean("DESKRTC_INPUT", True),
        )


def screen_token_path(env, token_path: pathlib.Path) -> pathlib.Path:
    """Path of the token of the ScreenCast-only session.

    The two paths must be DISTINCT. A `.env` written before the mouse mode can
    carry `DESKRTC_TOKEN_PATH=~/.local/state/deskrtc/restore_token` — the old
    default —, and the two settings would then point at the same file. The
    token of the combined session would overwrite the one of the screen-only
    session, and going back to `DESKRTC_INPUT=0` would present a RemoteDesktop
    token to a ScreenCast session: a dialog would appear on a PC that nobody
    stands in front of.
    """
    path = pathlib.Path(
        env.get("DESKRTC_TOKEN_PATH_SCREEN") or DEFAULT_TOKEN_PATH_SCREEN
    ).expanduser()
    if _same_file(path, token_path):
        raise ConfigError(
            "DESKRTC_TOKEN_PATH and DESKRTC_TOKEN_PATH_SCREEN point at the "
            f"same file ({path}): each mode has its own authorisation, so its "
            "own token. Give them different names.")
    return path


def _same_file(a: pathlib.Path, b: pathlib.Path) -> bool:
    """Do two paths point at the same file?

    `resolve()` and not `==`: `a/../a/tk`, `./tk` and a folder reached through
    a symbolic link give different strings for the same file. The literal
    comparison would let these three cases through, and the token of the
    combined session would overwrite the one of the screen-only session.

    `resolve()` accepts a missing file — that is the normal case on the first
    start. It can raise on a link loop; we then fall back on the literal
    comparison rather than prevent the start.
    """
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def _default_ipv4(runner) -> str:
    """IPv4 address of the interface that carries the default route.

    Used to filter the ICE candidates, see spec 4.6. An empty string is
    acceptable: the filter will then reject every private IPv4 address.
    """
    try:
        output = runner(["ip", "route", "get", "1.1.1.1"],
                        capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    found = re.search(r"\bsrc\s+(\S+)", output)
    return found.group(1) if found else ""
