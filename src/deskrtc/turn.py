"""Cloudflare TURN credentials, and formatting for the two consumers.

The server and the browser need two different shapes of the same information:
webrtcbin wants `turn://user:pass@host:port` URIs, the browser wants the W3C
`iceServers` structure. A single network call produces both.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import urllib.parse

import aiohttp

from .config import Config

log = logging.getLogger(__name__)

CLOUDFLARE_URL_TEMPLATE = (
    "https://rtc.live.cloudflare.com/v1/turn/keys/{key_id}/credentials/generate-ice-servers")
USER_AGENT = "deskrtc/0.1"
TTL_SECONDS = 3600
TURN_HOST = "turn.cloudflare.com"


@dataclasses.dataclass(frozen=True)
class IceConfig:
    stun_uri: str
    turn_uris: list[str]
    browser_servers: list[dict]


def build_turn_uris(username: str, credential: str) -> list[str]:
    """TURN URIs for webrtcbin, in order of preference.

    No `turns://`: spec 4.13 measures zero relay candidate in TURN-over-TLS on
    the server side. The host name is kept, because webrtcbin resolves it
    correctly, unlike the STUN case of spec 4.5.
    """
    u = urllib.parse.quote(username, safe="")
    c = urllib.parse.quote(credential, safe="")
    return [
        f"turn://{u}:{c}@{TURN_HOST}:3478",
        f"turn://{u}:{c}@{TURN_HOST}:3478?transport=tcp",
        f"turn://{u}:{c}@{TURN_HOST}:80?transport=tcp",
    ]


def _stun_only(config: Config) -> IceConfig:
    return IceConfig(
        stun_uri=config.stun_uri,
        turn_uris=[],
        browser_servers=[{"urls": [f"stun:{config.stun_host}:{config.stun_port}"]}],
    )


async def get_ice_config(config: Config,
                         session: aiohttp.ClientSession | None = None) -> IceConfig:
    """Obtains temporary TURN credentials. Falls back on STUN only if needed."""
    if not config.cf_turn_key_id or not config.cf_turn_api_token:
        log.warning("CF_TURN_KEY_ID or CF_TURN_API_TOKEN missing: STUN only, "
                    "the connection will fail if NAT traversal fails")
        return _stun_only(config)

    owned = session is None
    session = session or aiohttp.ClientSession()
    try:
        response = session.post(
            CLOUDFLARE_URL_TEMPLATE.format(key_id=config.cf_turn_key_id),
            json={"ttl": TTL_SECONDS},
            headers={
                "Authorization": f"Bearer {config.cf_turn_api_token}",
                "Content-Type": "application/json",
                # Cloudflare answers 403 to the default User-Agent, see spec 4.13.
                "User-Agent": USER_AGENT,
            },
            timeout=aiohttp.ClientTimeout(total=config.turn_timeout),
        )
        async with response as r:
            if r.status >= 400:
                log.warning("Cloudflare TURN API: HTTP %s, falling back on STUN only", r.status)
                return _stun_only(config)
            payload = await r.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        log.warning("Cloudflare TURN API unreachable (%s), falling back on STUN only", exc)
        return _stun_only(config)
    finally:
        if owned:
            await session.close()

    servers = payload.get("iceServers") or []
    if isinstance(servers, dict):
        servers = [servers]
    with_credentials = next(
        (s for s in servers if s.get("username") and s.get("credential")), None)
    if with_credentials is None:
        log.warning("Cloudflare response without credentials, falling back on STUN only")
        return _stun_only(config)

    return IceConfig(
        stun_uri=config.stun_uri,
        turn_uris=build_turn_uris(with_credentials["username"],
                                  with_credentials["credential"]),
        # The browser receives the full list, turns://443 included: a relay on
        # a single side is enough to establish the connection (spec 4.13).
        browser_servers=servers,
    )
