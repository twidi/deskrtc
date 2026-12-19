"""Entry point. Reads the configuration, starts the server, logs.

Two uses:

- `python -m deskrtc` starts the server;
- `python -m deskrtc hash-password` produces the `DESKRTC_PASSWORD_HASH=…`
  line to paste into `.env`. This command reads neither `.env` nor the
  configuration: it is precisely the one that serves to fill them.
"""
from __future__ import annotations

import getpass
import logging
import os
import sys

from aiohttp import web

from .auth import MIN_PASSWORD_LENGTH, hash_password
from .config import Config, ConfigError
from .quality import profiles
from .signaling import create_app, web_digests, web_version

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
USAGE = "usage: ./bin/deskrtc.py [hash-password]  (or python -m deskrtc)"


def _load_local_env() -> None:
    """Loads a .env file if it exists, without overwriting the environment."""
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[2] / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def hash_password_command() -> int:
    """Asks for a password twice, prints its scrypt digest.

    Nothing is written to the disk: the user pastes the line into `.env`
    himself. The password never goes through the command line, so neither
    through the shell history nor through the process list.
    """
    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"The password must be at least "
              f"{MIN_PASSWORD_LENGTH} characters long.", file=sys.stderr)
        return 1
    if getpass.getpass("Confirmation: ") != password:
        print("The two entries differ.", file=sys.stderr)
        return 1
    # A single line on the standard output: it pastes as it is.
    print(f"DESKRTC_PASSWORD_HASH={hash_password(password)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["hash-password"]:
        return hash_password_command()
    if args:
        print(USAGE, file=sys.stderr)
        return 2
    return serve()


def serve() -> int:
    # Load .env BEFORE basicConfig, otherwise DESKRTC_LOG from the file is ignored.
    _load_local_env()

    # Validated BEFORE `basicConfig`: an unknown value would raise a bare
    # `ValueError` there, without saying anything about the faulty variable.
    raw = os.environ.get("DESKRTC_LOG", "") or "INFO"
    level = raw.strip().upper()
    unknown = level not in LOG_LEVELS
    logging.basicConfig(
        level="INFO" if unknown else level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    log = logging.getLogger("deskrtc")
    if unknown:
        log.error("DESKRTC_LOG must be %s, got %r",
                  " or ".join(LOG_LEVELS), raw)
        return 1

    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        log.error("DBUS_SESSION_BUS_ADDRESS missing: DeskRTC must run inside "
                  "the graphical session of the user")
        return 1

    try:
        config = Config.from_env()
    except ConfigError as exc:
        log.error("invalid configuration: %s", exc)
        return 1

    # "default": the phone sends its remembered profile at every connection,
    # so the environment only gives the one a session starts on.
    log.info("listening on http://%s:%s | encoder %s | default profile %s | STUN %s",
             config.host, config.port, config.encoder,
             profiles(config)[1].describe(), config.stun_ip)
    # To compare with the "Version" line of the panel, in the browser: if the
    # two differ, a cache is serving a stale page.
    log.info("web version %s", web_version(web_digests()))
    if not config.cf_turn_key_id:
        log.warning("no TURN credentials: the connection from a mobile "
                    "network may fail")

    try:
        web.run_app(create_app(config), host=config.host, port=config.port,
                    print=None, access_log=None)
    except OSError as exc:
        # Port already taken, or non-existent listening address. Without this
        # guard, the user receives a raw Python traceback.
        log.error("cannot listen on %s:%d: %s",
                  config.host, config.port, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
