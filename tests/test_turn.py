import asyncio
import pathlib

from deskrtc.auth import hash_password
from deskrtc.config import Config
from deskrtc.turn import IceConfig, build_turn_uris, get_ice_config

# scrypt digest of a test password. `Config` requires a well-formed digest;
# these tests never check a password.
DIGEST = hash_password("test-password")


CLOUDFLARE_RESPONSE = {
    "iceServers": [
        {"urls": ["stun:stun.cloudflare.com:3478"]},
        {
            "urls": [
                "turn:turn.cloudflare.com:3478?transport=udp",
                "turn:turn.cloudflare.com:3478?transport=tcp",
                "turns:turn.cloudflare.com:5349?transport=tcp",
                "turn:turn.cloudflare.com:80?transport=tcp",
                "turns:turn.cloudflare.com:443?transport=tcp",
            ],
            "username": "g0f9" + "a" * 60,
            "credential": "204f" + "b" * 60,
        },
    ]
}


def conf(**overrides):
    base = dict(
        host="127.0.0.1", port=8080, max_height=1080, max_fps=15,
        bitrate=4000, encoder="x264", qp=30, repeat_ms=250, portal_timeout=60.0,
        turn_timeout=5.0, ice_fail_delay=10.0, token_path=pathlib.Path("/tmp/tk"),
        token_path_screen=pathlib.Path("/tmp/tk-screen"),
        stun_host="stun.cloudflare.com", stun_port=3478, stun_ip="162.159.207.0",
        cf_turn_key_id="key", cf_turn_api_token="token", default_ipv4="192.0.2.10",
        password_hash=DIGEST, session_hours=8.0, wake_screen=True,
        allow_input=True,
    )
    base.update(overrides)
    return Config(**base)


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def json(self):
        return self._payload

    async def text(self):
        return str(self._payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    def __init__(self, status=201, payload=None, exception=None):
        self.status, self.payload, self.exception = status, payload, exception
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exception is not None:
            raise self.exception
        return FakeResponse(self.status, self.payload)


def test_turn_uris_built_in_the_right_order():
    uris = build_turn_uris("user", "secret")
    assert uris == [
        "turn://user:secret@turn.cloudflare.com:3478",
        "turn://user:secret@turn.cloudflare.com:3478?transport=tcp",
        "turn://user:secret@turn.cloudflare.com:80?transport=tcp",
    ]


def test_no_turns_uri_because_tls_does_not_work_on_the_server_side():
    # Spec 4.13: libnice produces no relay candidate in TURN-over-TLS.
    assert not any(u.startswith("turns://") for u in build_turn_uris("u", "c"))


def test_credentials_percent_encoded():
    uris = build_turn_uris("a:b", "c@d/e")
    assert "a%3Ab" in uris[0]
    assert "c%40d%2Fe" in uris[0]


async def test_nominal_case():
    session = FakeSession(201, CLOUDFLARE_RESPONSE)
    ice = await get_ice_config(conf(), session)
    assert isinstance(ice, IceConfig)
    assert ice.stun_uri == "stun://162.159.207.0:3478"
    assert len(ice.turn_uris) == 3
    assert ice.turn_uris[0].startswith("turn://g0f9")
    # The browser receives the Cloudflare list as it is, turns:443 included.
    assert ice.browser_servers == CLOUDFLARE_RESPONSE["iceServers"]


async def test_explicit_user_agent_otherwise_cloudflare_answers_403():
    session = FakeSession(201, CLOUDFLARE_RESPONSE)
    await get_ice_config(conf(), session)
    _, kwargs = session.calls[0]
    assert kwargs["headers"]["User-Agent"]
    assert kwargs["headers"]["Authorization"] == "Bearer token"


async def test_without_credentials_stun_only():
    ice = await get_ice_config(conf(cf_turn_key_id="", cf_turn_api_token=""), FakeSession())
    assert ice.turn_uris == []
    assert ice.browser_servers == [{"urls": ["stun:stun.cloudflare.com:3478"]}]


async def test_an_http_error_falls_back_on_stun_only():
    ice = await get_ice_config(conf(), FakeSession(500, {"error": "boom"}))
    assert ice.turn_uris == []
    assert ice.browser_servers == [{"urls": ["stun:stun.cloudflare.com:3478"]}]


async def test_an_exceeded_timeout_falls_back_on_stun_only():
    session = FakeSession(exception=asyncio.TimeoutError())
    ice = await get_ice_config(conf(), session)
    assert ice.turn_uris == []


async def test_a_response_without_credentials_falls_back_on_stun_only():
    session = FakeSession(201, {"iceServers": [{"urls": ["stun:x:1"]}]})
    ice = await get_ice_config(conf(), session)
    assert ice.turn_uris == []
