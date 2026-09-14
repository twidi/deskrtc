import asyncio
import json
import logging
import pathlib
import re
import time

import pytest
from aiohttp import WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from deskrtc.auth import (COOKIE_NAME, Authentication, hash_password)
from deskrtc.config import Config
from deskrtc.signaling import (DIGEST_LENGTH, create_app,
                               keep_candidate, public_name, web_digests,
                               web_version)

LOCAL_IPV4 = "192.0.2.10"
PASSWORD = "a-test-password"
# Hashed only once: scrypt costs about 90 ms per call.
DIGEST = hash_password(PASSWORD)
SECRET = b"\x01" * 32
DURATION_S = 3600.0


def conf(**overrides):
    base = dict(
        host="127.0.0.1", port=8080, max_height=1080, max_fps=15,
        bitrate=4000, encoder="x264", qp=30, repeat_ms=250, portal_timeout=60.0,
        turn_timeout=5.0, ice_fail_delay=10.0, token_path=pathlib.Path("/tmp/tk"),
        token_path_screen=pathlib.Path("/tmp/tk-screen"),
        stun_host="stun.cloudflare.com", stun_port=3478, stun_ip="162.159.207.0",
        cf_turn_key_id="", cf_turn_api_token="", default_ipv4=LOCAL_IPV4,
        password_hash=DIGEST, session_hours=1.0, wake_screen=True,
        allow_input=True,
    )
    base.update(overrides)
    return Config(**base)


class Clock:
    """Fake clock, to expire a cookie without waiting."""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def auth(**overrides):
    """Deterministic authentication: secret and clock pinned."""
    base = dict(digest=DIGEST, duration_s=DURATION_S, secret=SECRET)
    base.update(overrides)
    return Authentication(**base)


def build_app(session_factory=None, authentication=None, config=None):
    return create_app(config or conf(),
                      session_factory=session_factory or (lambda: _SilentSession()),
                      auth=authentication or auth())


_WEB = pathlib.Path(__file__).resolve().parents[1] / "src" / "deskrtc" / "web"


def _module_sources():
    """The source of every served module, keyed by file name."""
    from deskrtc.signaling import WEB_MODULES
    return {name: (_WEB / name).read_text(encoding="utf-8")
            for name in WEB_MODULES}


def _module_routes():
    """The paths of the served modules, read from the code rather than written.

    Three tests walked a frozen list. `mouse.js` was added to it without any
    of them noticing, and the next one would have done the same.
    """
    from deskrtc.signaling import WEB_MODULES
    return ["/" + name for name in WEB_MODULES]


async def log_in(client, expected=303):
    """Goes through the login form, and keeps the cookie in the jar.

    `allow_redirects=False`: following the 303 would open the page, so a
    capture session, which most of the tests do not want.
    """
    response = await client.post("/login", data={"password": PASSWORD},
                                 allow_redirects=False)
    assert response.status == expected
    return response


async def raw_request(client, raw: bytes) -> bytes:
    """Sends an HTTP request byte by byte, outside the aiohttp client.

    Used for the headers that the client refuses to produce: a cookie that
    holds a non-ASCII byte, for example.
    """
    reader, writer = await asyncio.open_connection(client.host, client.port)
    try:
        writer.write(raw)
        await writer.drain()
        return await asyncio.wait_for(reader.read(), timeout=5)
    finally:
        writer.close()
        await writer.wait_closed()


def cand(ip, typ="host"):
    return f"candidate:1 1 UDP 2015363327 {ip} 38521 typ {typ}"


async def _wait_for(predicate, timeout=2.0):
    """Waits for a condition to become true.

    Closing a WebSocket requires a network handshake (the client
    acknowledges the `close` frame before the server returns): the code that
    follows cannot assume that a later server event (here, the start of the
    next session) has already happened just because a client-side `receive()`
    has returned.
    """
    loop = asyncio.get_running_loop()
    start = loop.time()
    while not predicate():
        if loop.time() - start > timeout:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.01)


async def _wait_until_stable(get_value, quiet=0.4, timeout=3.0):
    """Waits for a value to stop changing for `quiet` seconds.

    Used when we cannot predict in advance the number of expected events (an
    intermediate session can be replaced before it has even started). `quiet`
    must be strictly greater than any deliberate pause of the observed code
    (here, the simulated cleanup of 0.3 s of
    `_WaitingSessionSlowCleanup`), otherwise we would wrongly conclude that
    nothing more will happen during that pause.
    """
    loop = asyncio.get_running_loop()
    start = loop.time()
    previous = get_value()
    while True:
        await asyncio.sleep(quiet)
        current = get_value()
        if current == previous:
            return current
        previous = current
        if loop.time() - start > timeout:
            raise AssertionError("the condition never became stable")


def test_srflx_and_relay_are_kept():
    c = conf()
    assert keep_candidate(cand("203.0.113.9", "srflx"), c)
    assert keep_candidate(cand("162.159.207.9", "relay"), c)


def test_a_global_ipv6_is_kept():
    assert keep_candidate(cand("2a01:e0a:b28:9000:60a2:90f0:705:cc84"), conf())


def test_a_link_local_ipv6_is_rejected():
    assert not keep_candidate(cand("fe80::3893:23d:4f49:4021"), conf())


def test_a_unique_local_ipv6_is_rejected():
    assert not keep_candidate(cand("fd12:3456::1"), conf())


def test_the_ipv4_of_the_default_interface_is_kept():
    assert keep_candidate(cand(LOCAL_IPV4), conf())


def test_the_docker_bridges_are_rejected():
    for ip in ("172.17.0.1", "172.19.0.1", "172.20.0.1", "172.21.0.1"):
        assert not keep_candidate(cand(ip), conf())


def test_another_private_ipv4_is_rejected():
    assert not keep_candidate(cand("10.8.0.1"), conf())


def test_the_empty_string_is_rejected():
    assert not keep_candidate("", conf())
    assert not keep_candidate("   ", conf())


def test_a_malformed_line_is_rejected():
    assert not keep_candidate("candidate:1 1 UDP", conf())


def test_without_a_default_ipv4_no_private_ipv4_passes():
    c = conf(default_ipv4="")
    assert not keep_candidate(cand(LOCAL_IPV4), c)
    assert keep_candidate(cand("203.0.113.9", "srflx"), c)


async def test_the_page_is_served():
    app = build_app()
    async with TestClient(TestServer(app)) as client:
        await log_in(client)
        response = await client.get("/")
        assert response.status == 200
        assert "text/html" in response.headers["Content-Type"]
        # After a logout, the "back" button must not bring the page out of
        # the cache of the browser.
        assert response.headers["Cache-Control"] == "no-store"
        assert (await client.get("/app.js")).status == 200


class _SilentSession:
    async def run(self, ws):
        await asyncio.sleep(3600)


class _WaitingSession:
    """Session that waits forever, and logs its life cycle.

    `log` is a shared list: it serves to check the order of the events
    between several sessions (the old one must be cancelled before the new
    one starts).
    """

    def __init__(self, name, log):
        self.name = name
        self.log = log

    async def run(self, ws):
        self.log.append(("started", self.name))
        try:
            await asyncio.Event().wait()
        finally:
            self.log.append(("cancelled", self.name))


async def test_the_second_client_replaces_the_first():
    log = []
    names = iter("ABCDEFGH")

    def factory():
        return _WaitingSession(next(names), log)

    app = build_app(factory)
    async with TestClient(TestServer(app)) as client:
        await log_in(client)
        a = await client.ws_connect("/ws")
        await asyncio.sleep(0.1)
        b = await client.ws_connect("/ws")

        message = await asyncio.wait_for(a.receive_json(), timeout=2)
        assert message == {"type": "error", "reason": "replaced"}
        closing = await asyncio.wait_for(a.receive(), timeout=2)
        assert closing.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING)

        # The old session (A) must be cancelled before the new one (B)
        # starts: the PipeWire fd and the webrtcbin of A must be released
        # before the new ones are opened. The closing handshake (aiohttp)
        # takes one extra network round trip after our `receive()`: we wait
        # for the start of B.
        await _wait_for(lambda: ("started", "B") in log)
        assert log.index(("cancelled", "A")) < log.index(("started", "B"))

        # B stays open: no message must arrive, the socket must not be
        # closed.
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(b.receive_json(), timeout=0.2)
        assert not b.closed

        await a.close()
        await b.close()


async def test_the_lock_is_released_after_a_disconnection():
    app = build_app()
    async with TestClient(TestServer(app)) as client:
        await log_in(client)
        first = await client.ws_connect("/ws")
        await asyncio.sleep(0.1)
        await first.close()
        await asyncio.sleep(0.2)
        second = await client.ws_connect("/ws")
        # No lock any more: no message must arrive, the socket stays open.
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(second.receive_json(), timeout=0.2)
        assert not second.closed
        await second.close()


async def test_three_clients_in_a_burst(caplog):
    # Three connections without waiting between them: depending on the speed
    # at which each one is handled, an intermediate session can be replaced
    # before it has even started (`factory()` is then never called for it).
    # The names of `_WaitingSession` therefore do not necessarily match the
    # order of the connections: what matters is that, at the end, only one
    # session remains in progress.
    log = []
    names = iter("ABCDEFGH")

    def factory():
        return _WaitingSession(next(names), log)

    def sessions_still_active():
        started = [name for event, name in log if event == "started"]
        cancelled = {name for event, name in log if event == "cancelled"}
        return [name for name in started if name not in cancelled]

    app = build_app(factory)
    with caplog.at_level(logging.ERROR):
        async with TestClient(TestServer(app)) as client:
            await log_in(client)
            a = await client.ws_connect("/ws")
            b = await client.ws_connect("/ws")
            c = await client.ws_connect("/ws")

            for replaced_client in (a, b):
                message = await asyncio.wait_for(replaced_client.receive_json(), timeout=2)
                assert message == {"type": "error", "reason": "replaced"}
                # The WebSocket closing handshake requires the client to read
                # the `close` frame of the server (and to answer it): without
                # this `receive()`, `ws.close()` would stay blocked on the
                # server side until the closing timeout.
                closing = await asyncio.wait_for(replaced_client.receive(), timeout=2)
                assert closing.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING)

            # A single session runs at the end, attached to C, which stays
            # open and silent.
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(c.receive_json(), timeout=0.2)
            assert not c.closed

            await _wait_for(lambda: len(sessions_still_active()) == 1)

            # Every replaced task has indeed finished: their WebSocket is
            # closed.
            assert a.closed
            assert b.closed

            await a.close()
            await b.close()
            await c.close()

    assert not [rec for rec in caplog.records if rec.levelno >= logging.ERROR]


class _WaitingSessionSlowCleanup:
    """Session that waits forever, with a cleanup that takes time.

    The slow cleanup (0.3 s, like `sender.stop()` / the closing of the portal
    in `session.py`) opens a real window during which an even more recent
    task can cancel the one that is already waiting for the end of another
    (replacements in a burst, regression C1 of the review). With an instant
    cleanup, that window is zero and the bug can never be observed.
    """

    def __init__(self, name, log):
        self.name = name
        self.log = log

    async def run(self, ws):
        self.log.append(("started", self.name))
        try:
            await asyncio.Event().wait()
        finally:
            # If this task is cancelled a second time during this delay (bug:
            # `asyncio.gather` re-cancels the task it waits for when the wait
            # itself is cancelled), the following line never runs.
            await asyncio.sleep(0.3)
            self.log.append(("cleaned", self.name))


async def test_three_clients_in_a_burst_cleanup_not_interrupted(caplog):
    # Reproduces C1: a slow cleanup leaves a real window during which C
    # cancels B while B is still waiting for the end of A. With
    # `asyncio.gather` (bug), the cancellation of B propagates to A a second
    # time and interrupts its cleanup before it has finished. With
    # `asyncio.wait` (fix), the cleanup of every replaced session goes to the
    # end, whatever happens to its replacements.
    log = []
    names = iter("ABCDEFGH")

    def factory():
        return _WaitingSessionSlowCleanup(next(names), log)

    def started():
        return [name for event, name in log if event == "started"]

    def cleaned():
        return {name for event, name in log if event == "cleaned"}

    app = build_app(factory)
    with caplog.at_level(logging.ERROR):
        async with TestClient(TestServer(app)) as client:
            await log_in(client)
            a = await client.ws_connect("/ws")
            b = await client.ws_connect("/ws")
            c = await client.ws_connect("/ws")

            for replaced_client in (a, b):
                message = await asyncio.wait_for(replaced_client.receive_json(), timeout=2)
                assert message == {"type": "error", "reason": "replaced"}
                closing = await asyncio.wait_for(replaced_client.receive(), timeout=2)
                assert closing.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING)

            # C survives, stays open and silent.
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(c.receive_json(), timeout=0.2)
            assert not c.closed

            final_log = await _wait_until_stable(lambda: list(log))

            started_names = started()
            assert started_names, "no session started"
            survivor = started_names[-1]
            replaced = started_names[:-1]

            # Every replaced session has finished its cleanup to the end: none
            # was interrupted by a cascading cancellation.
            assert cleaned() == set(replaced)

            # The cleanup of every replaced session is indeed finished before
            # the surviving session starts (the PipeWire fd and the webrtcbin
            # of a replaced session must be released before the new ones are
            # opened, spec 8).
            survivor_start_index = final_log.index(("started", survivor))
            for name in replaced:
                assert final_log.index(("cleaned", name)) < survivor_start_index

            await a.close()
            await b.close()
            await c.close()

    assert not [rec for rec in caplog.records if rec.levelno >= logging.ERROR]


# --- Authentication ---------------------------------------------------------


async def test_everything_that_is_served_forbids_the_cache():
    """No file must end up in an intermediate cache.

    Observed on 2026-09-11: the Cloudflare edge cache had kept `/app.js`,
    served before the authentication existed, and returned it as 200 with
    `cf-cache-status: HIT` without ever reaching the server. The middleware
    could do nothing about it: the request did not reach it.
    """
    async with TestClient(TestServer(build_app())) as client:
        assert (await client.get("/login")).headers["Cache-Control"] == "no-store"
        await log_in(client)
        for path in ("/", "/app.js", "/zoom.js", "/panel.js", "/mouse.js"):
            response = await client.get(path)
            assert response.status == 200, path
            assert response.headers["Cache-Control"] == "no-store", path


# --- Freshness of the scripts -----------------------------------------------


def test_web_digests_follows_the_content(tmp_path):
    """Changing one byte changes the digest of THAT file, and the version."""
    (tmp_path / "app.js").write_text("one", encoding="utf-8")
    (tmp_path / "zoom.js").write_text("two", encoding="utf-8")
    first = web_digests(tmp_path)
    assert set(first) == {"app.js", "zoom.js"}, "a missing file is omitted"
    assert all(len(v) == DIGEST_LENGTH for v in first.values())
    assert all(re.fullmatch(r"[0-9a-f]{8}", v) for v in first.values())

    (tmp_path / "app.js").write_text("one bis", encoding="utf-8")
    second = web_digests(tmp_path)
    assert second["app.js"] != first["app.js"]
    assert second["zoom.js"] == first["zoom.js"]
    assert web_version(second) != web_version(first)


def test_web_digests_is_stable(tmp_path):
    (tmp_path / "app.js").write_text("one", encoding="utf-8")
    assert web_digests(tmp_path) == web_digests(tmp_path)
    assert web_version(web_digests(tmp_path)) == web_version(
        web_digests(tmp_path))


def test_two_files_that_swap_their_content_change_the_version(tmp_path):
    """The name enters the computation, not only the set of the digests."""
    (tmp_path / "app.js").write_text("A", encoding="utf-8")
    (tmp_path / "zoom.js").write_text("B", encoding="utf-8")
    before = web_version(web_digests(tmp_path))
    (tmp_path / "app.js").write_text("B", encoding="utf-8")
    (tmp_path / "zoom.js").write_text("A", encoding="utf-8")
    assert web_version(web_digests(tmp_path)) != before


def test_web_digests_on_an_empty_folder(tmp_path):
    assert web_digests(tmp_path) == {}
    # No exception: a version without a file is still a string.
    assert re.fullmatch(r"[0-9a-f]{8}", web_version({}))


async def test_the_page_carries_the_digests_of_the_scripts():
    digests = web_digests()
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        body = await (await client.get("/")).text()

    assert "{{" not in body, "a template marker was not substituted"
    assert f'src="app.js?v={digests["app.js"]}"' in body
    assert f'"./zoom.js": "./zoom.js?v={digests["zoom.js"]}"' in body
    assert f'"./panel.js": "./panel.js?v={digests["panel.js"]}"' in body
    assert '<script type="importmap">' in body
    assert (f'<meta name="deskrtc-version" content="{web_version(digests)}">'
            in body)
    # The import map must precede the first module, otherwise it is ignored
    # and the `import` statements leave without a digest.
    assert body.index('type="importmap"') < body.index('type="module"')


async def test_the_keys_of_the_map_match_the_imports_of_the_modules():
    """An import map key is compared character by character.

    Renaming an `import` without touching `index.html` would leave the map
    without effect, silently: the module would be loaded without a digest, so
    potentially from a cache.

    The two sides are read from the files, and no longer from a frozen list.
    That list had to be edited by hand at every new module, and it said
    nothing about the map itself.
    """
    raw = (_WEB / "index.html").read_text(encoding="utf-8")
    block = re.search(r'<script type="importmap">(.*?)</script>', raw, re.S)
    assert block is not None, "the page must carry an import map"
    keys = set(json.loads(block.group(1))["imports"])

    specifiers = set()
    for source in _module_sources().values():
        # `from "…"` and not `^import .* from "…";`: an `import` can span
        # several lines, and `re.MULTILINE` does not see it. The one of
        # `mouse.js` spans six of them, and it escaped this test.
        specifiers |= set(re.findall(r'from\s+"([^"]+)"', source))

    # `app.js` is absent from both sides: the page loads it with a `src`, and
    # no module imports it.
    assert specifiers == keys


async def test_the_version_changes_when_a_file_changes(tmp_path, monkeypatch):
    """No restart: the page follows the file on the disk."""
    import deskrtc.signaling as signaling
    # `DIGEST_FILES`, not a hand-written list: adding a module otherwise left
    # a `{{v:…}}` unsubstituted, without anybody noticing.
    for name in signaling.DIGEST_FILES:
        (tmp_path / name).write_bytes((signaling.WEB_ROOT / name).read_bytes())
    monkeypatch.setattr(signaling, "WEB_ROOT", tmp_path)

    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        before = await (await client.get("/")).text()
        (tmp_path / "app.js").write_text("// modified\n", encoding="utf-8")
        after = await (await client.get("/")).text()

    assert before != after
    assert re.search(r'src="app\.js\?v=([0-9a-f]{8})"', before).group(1) \
        != re.search(r'src="app\.js\?v=([0-9a-f]{8})"', after).group(1)


async def test_the_version_parameter_does_not_change_the_route():
    """`?v=…` is ignored by the routing: that is the point of the device."""
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        for path in _module_routes():
            response = await client.get(path + "?v=deadbeef")
            assert response.status == 200, path
            assert response.headers["Cache-Control"] == "no-store", path


async def test_the_login_form_carries_no_marker():
    """`login.html` has neither script nor digest: it must not change."""
    async with TestClient(TestServer(build_app())) as client:
        body = await (await client.get("/login")).text()
    assert "{{" not in body
    assert "?v=" not in body


async def test_the_javascript_modules_are_served():
    """`app.js` imports the other modules: without a route, 404.

    The MIME type matters as much as the code: an ES module served as
    `text/plain` is refused by the browser, before any execution.
    """
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        for path in _module_routes():
            response = await client.get(path)
            assert response.status == 200, path
            assert "javascript" in response.headers["Content-Type"], path
            assert response.headers["Cache-Control"] == "no-store", path


async def test_every_module_imported_by_the_page_has_its_route():
    # Safety rail of the family above. Comparing `_module_routes()` with
    # `WEB_MODULES` would be tautological: both come from the same constant.
    # The real question is elsewhere — a module that the page IMPORTS but that
    # `signaling.py` does not serve gives a dead page, without a useful
    # message.
    #
    # Every served module is read, and not only `app.js`: a module can import
    # another one. `settings.js` imports `momentum.js`, which `app.js` reached
    # through no `import` of its own at first.
    imports = set()
    for name, source in _module_sources().items():
        imports |= {s.lstrip("./")
                    for s in re.findall(r'from\s+"([^"]+)"', source)}
    served = {c.lstrip("/") for c in _module_routes()}
    assert imports, "the page must import at least one module"
    assert imports <= served, imports - served
    assert "app.js" in served, "the page itself must be served"


# --- Redirection to HTTPS ---------------------------------------------------
#
# The `TestClient` sends `Host: 127.0.0.1:<port>`, a raw IP address: every
# other test of this file therefore sees no redirect at all, and keeps its
# exact meaning. The tests below send a name by hand.

PUBLIC_HOST = "desk.example.com"


@pytest.mark.parametrize("host", [
    "desk.example.com", "DESK.EXAMPLE.COM", "example.com", "a.b.c.example.com",
])
def test_a_name_of_the_public_dns_deserves_https(host):
    assert public_name(host) is True


@pytest.mark.parametrize("host", [
    "localhost", "localhost:8080", "LocalHost", "deskrtc.localhost",
    "desktop", "x", "desktop:8080",
    "127.0.0.1", "127.0.0.1:8080", "192.0.2.10:8080", "10.0.0.1",
    "[::1]", "[::1]:8080", "[fe80::1%eth0]:8080", "::1",
    "desktop.local", "desktop.local:8080", "DESKTOP.LOCAL",
    " desktop.local ", "",
])
def test_a_host_without_a_possible_certificate_stays_in_http(host):
    """No authority issues a certificate for these: a redirect leads nowhere.

    A single label — `localhost`, the short name of a machine on the local
    network — an mDNS name in `.local`, and a raw IP address. The port is part
    of the `Host` header and must not change the answer.
    """
    assert public_name(host) is False


async def test_http_on_a_public_name_redirects_to_https():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get("/", headers={"Host": PUBLIC_HOST},
                                    allow_redirects=False)
    assert response.status == 301
    assert response.headers["Location"] == f"https://{PUBLIC_HOST}/"


async def test_the_redirection_keeps_the_path_and_the_query():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get("/login?next=/&x=1",
                                    headers={"Host": PUBLIC_HOST},
                                    allow_redirects=False)
    assert response.status == 301
    assert response.headers["Location"] \
        == f"https://{PUBLIC_HOST}/login?next=/&x=1"


async def test_the_redirection_comes_before_the_authentication():
    """Otherwise a module answers 401 and the browser never learns anything.

    The redirection must also come before the login page, which is exactly
    the page where the password is typed.
    """
    async with TestClient(TestServer(build_app())) as client:
        for path in ("/app.js", "/login", "/ws"):
            response = await client.get(path, headers={"Host": PUBLIC_HOST},
                                        allow_redirects=False)
            assert response.status == 301, path


async def test_a_password_sent_in_http_is_not_even_examined():
    """The form answers 303 when it accepts, 401 when it refuses.

    A 301 says that neither happened: the password went nowhere near scrypt,
    and no cookie was signed.
    """
    async with TestClient(TestServer(build_app())) as client:
        response = await client.post("/login", data={"password": PASSWORD},
                                     headers={"Host": PUBLIC_HOST},
                                     allow_redirects=False)
    assert response.status == 301
    assert COOKIE_NAME not in response.cookies


async def test_the_header_of_the_tunnel_stops_the_redirection():
    """`X-Forwarded-Proto: https` is the only truth behind the tunnel.

    Without this test, the redirection would loop for ever: Cloudflare
    terminates the TLS and speaks in clear to 127.0.0.1, so `request.scheme`
    always says `http`.
    """
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get("/", headers={"Host": PUBLIC_HOST,
                                                  "X-Forwarded-Proto": "https"},
                                     allow_redirects=False)
    # Not authenticated: the page redirects to the login form, as before.
    assert response.status == 303
    assert response.headers["Location"] == "/login"


async def test_a_local_host_is_served_in_http():
    """Development goes through `localhost:8080`, and it must keep working."""
    async with TestClient(TestServer(build_app())) as client:
        for host in ("localhost:8080", "192.0.2.10:8080"):
            response = await client.get("/login", headers={"Host": host},
                                        allow_redirects=False)
            assert response.status == 200, host


async def test_the_page_carries_a_logout_button():
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        body = await (await client.get("/")).text()
        assert 'action="/logout"' in body
        assert "Log out" in body


async def test_the_page_without_a_cookie_redirects_to_the_form():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get("/", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/login"


async def test_the_javascript_modules_without_a_cookie_are_refused():
    async with TestClient(TestServer(build_app())) as client:
        for path in _module_routes():
            response = await client.get(path, allow_redirects=False)
            assert response.status == 401, path


async def test_an_unknown_path_without_a_cookie_is_refused():
    # The middleware runs before the routing: an unauthenticated visitor
    # cannot enumerate the served paths.
    async with TestClient(TestServer(build_app())) as client:
        assert (await client.get("/secret", allow_redirects=False)).status == 401


async def test_the_websocket_without_a_cookie_is_refused_before_the_session():
    built = []

    def factory():
        built.append(1)
        return _SilentSession()

    async with TestClient(TestServer(build_app(factory))) as client:
        with pytest.raises(WSServerHandshakeError) as info:
            await client.ws_connect("/ws")
        assert info.value.status == 401
    # Refused BEFORE `ws.prepare`: no session was built, so no portal and no
    # pipeline was opened.
    assert built == []


async def test_the_login_form_is_public():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get("/login")
        assert response.status == 200
        assert "text/html" in response.headers["Content-Type"]
        assert response.headers["Cache-Control"] == "no-store"
        body = await response.text()
        assert 'name="password"' in body
        assert "Log in" in body


async def test_the_form_when_already_logged_in_sends_back_to_the_page():
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        response = await client.get("/login", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/"


async def test_the_right_password_sets_the_cookie():
    async with TestClient(TestServer(build_app())) as client:
        response = await log_in(client)
        assert response.headers["Location"] == "/"
        header = response.headers["Set-Cookie"]
        assert header.startswith(COOKIE_NAME + "=")
        assert "HttpOnly" in header
        assert "SameSite=Strict" in header
        assert "Path=/" in header
        assert f"Max-Age={int(DURATION_S)}" in header
        assert auth().token_valid(client.session.cookie_jar.filter_cookies(
            client.make_url("/"))[COOKIE_NAME].value)


async def test_the_cookie_is_secure_only_behind_https():
    async with TestClient(TestServer(build_app())) as client:
        plain = await client.post("/login", data={"password": PASSWORD},
                                  allow_redirects=False)
        assert "Secure" not in plain.headers["Set-Cookie"]

        # The Cloudflare tunnel terminates the TLS: the request arrives in
        # clear on 127.0.0.1, only this header says that it comes from HTTPS.
        encrypted = await client.post("/login", data={"password": PASSWORD},
                                      headers={"X-Forwarded-Proto": "https"},
                                      allow_redirects=False)
        assert "Secure" in encrypted.headers["Set-Cookie"]


async def test_after_the_login_everything_is_reachable():
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        assert (await client.get("/")).status == 200
        assert (await client.get("/app.js")).status == 200
        ws = await client.ws_connect("/ws")
        assert not ws.closed
        await ws.close()


async def test_a_wrong_password_is_refused_and_slowed_down(caplog):
    loop = asyncio.get_running_loop()
    async with TestClient(TestServer(build_app())) as client:
        with caplog.at_level(logging.WARNING):
            start = loop.time()
            response = await client.post("/login", data={"password": "bad-password"},
                                         allow_redirects=False)
            elapsed = loop.time() - start
        assert response.status == 401
        assert "Password refused." in await response.text()
        assert "Set-Cookie" not in response.headers
        # Brute-force brake: one second per failed attempt, serialised.
        assert elapsed >= 1.0
    messages = [rec.getMessage() for rec in caplog.records]
    assert any("password refused" in m for m in messages)
    assert not any("bad-password" in m for m in messages)


async def test_the_logged_ip_is_bounded(caplog):
    # `CF-Connecting-IP` comes from the client: without a bound, it writes what
    # it wants, as long as it wants, into the log of the service.
    async with TestClient(TestServer(build_app())) as client:
        with caplog.at_level(logging.WARNING):
            await client.post("/login", data={"password": "bad-password"},
                              headers={"CF-Connecting-IP": "A" * 500},
                              allow_redirects=False)
    message = [r.getMessage() for r in caplog.records
               if "password refused" in r.getMessage()][0]
    assert "A" * 45 in message
    assert "A" * 46 not in message


async def test_a_missing_field_treated_as_a_wrong_password():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.post("/login", data={"other": "x"},
                                     allow_redirects=False)
        assert response.status == 401
        assert "Set-Cookie" not in response.headers


async def test_an_unreadable_body_treated_as_a_wrong_password():
    # A body that is not a form must not produce a 500.
    async with TestClient(TestServer(build_app())) as client:
        response = await client.post(
            "/login", data=b"\xff\xfe not a form",
            headers={"Content-Type": "multipart/form-data; boundary=x"},
            allow_redirects=False)
        assert response.status == 401


async def test_no_log_holds_the_password_nor_the_token(caplog):
    async with TestClient(TestServer(build_app())) as client:
        with caplog.at_level(logging.DEBUG):
            response = await log_in(client)
        token = response.cookies[COOKIE_NAME].value
        texts = [rec.getMessage() for rec in caplog.records]
        assert not any(PASSWORD in t for t in texts)
        assert not any(token in t for t in texts)


async def test_the_logout_erases_the_cookie():
    async with TestClient(TestServer(build_app())) as client:
        await log_in(client)
        response = await client.post("/logout", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/login"
        header = response.headers["Set-Cookie"]
        assert "Max-Age=0" in header
        assert "HttpOnly" in header
        # The jar applies the erasure: the page asks for the login again.
        following = await client.get("/", allow_redirects=False)
        assert following.status == 303
        assert following.headers["Location"] == "/login"


async def test_the_logout_without_a_cookie_stays_possible():
    # `POST /logout` is public: an expired or forged cookie must still be
    # erasable, without showing a raw 401 to the user. `SameSite=Strict`
    # covers the CSRF, and the worst effect would still be a logout.
    async with TestClient(TestServer(build_app())) as client:
        response = await client.post("/logout", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/login"
        assert "Max-Age=0" in response.headers["Set-Cookie"]


async def test_head_of_the_form_is_public():
    async with TestClient(TestServer(build_app())) as client:
        assert (await client.head("/login", allow_redirects=False)).status == 200


async def test_the_failed_attempts_do_not_freeze_the_loop():
    """The scrypt computation must not run on the event loop.

    It lasts about 90 ms. On the loop, every failed attempt would freeze the
    current WebSocket for that long: heartbeat, ICE, frames. It therefore goes
    into a thread, and the lock serialises the attempts.
    """
    async with TestClient(TestServer(build_app())) as client:
        start = time.monotonic()
        attempts = [asyncio.create_task(
            client.post("/login", data={"password": "bad-password"},
                        allow_redirects=False)) for _ in range(5)]
        # No pause: the GET must pass while the five computations still have
        # to be done. With a pause, they would already be finished and the
        # test would no longer measure anything (450 ms measured without the
        # fix, 1 ms with it).
        before = time.monotonic()
        response = await client.get("/login")
        latency = time.monotonic() - before
        assert response.status == 200

        for attempt in await asyncio.gather(*attempts):
            assert attempt.status == 401
        total = time.monotonic() - start

    # The loop stays available during the five computations and the five
    # waits: a concurrent request passes at once.
    assert latency < 0.3, latency
    # The attempts stay serialised: one second each, at the minimum.
    assert total >= 5.0, total


async def test_head_without_a_cookie_redirects_like_get():
    async with TestClient(TestServer(build_app())) as client:
        response = await client.head("/", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/login"


async def test_a_cookie_with_a_giant_expiry_does_not_crash(caplog):
    # 4400 digits: beyond the conversion limit of CPython. The server must
    # refuse, not return a 500 with its traceback.
    async with TestClient(TestServer(build_app())) as client:
        with caplog.at_level(logging.ERROR):
            client.session.cookie_jar.update_cookies(
                {COOKIE_NAME: "9" * 4400 + ".abcd"}, client.make_url("/"))
            assert (await client.get("/", allow_redirects=False)).status == 303
            assert (await client.get("/app.js", allow_redirects=False)).status == 401
    assert not [rec for rec in caplog.records if rec.levelno >= logging.ERROR]


async def test_a_cookie_with_a_non_ascii_signature_does_not_crash(caplog):
    # Raw socket: the aiohttp client cannot send a 0xff byte in a header, and
    # that is precisely the case the server must take. aiohttp decodes it in
    # `surrogateescape`, so as `\udcff`.
    async with TestClient(TestServer(build_app())) as client:
        with caplog.at_level(logging.ERROR):
            response = await raw_request(
                client,
                b"GET / HTTP/1.1\r\nHost: x\r\nCookie: " + COOKIE_NAME.encode()
                + b"=12." + b"\xff" * 64 + b"\r\nConnection: close\r\n\r\n")
        assert response.startswith(b"HTTP/1.1 303"), response[:80]
    assert not [rec for rec in caplog.records if rec.levelno >= logging.ERROR]


async def test_an_expired_cookie_sends_back_to_the_form():
    clock = Clock()
    authentication = auth(clock=clock)
    async with TestClient(TestServer(build_app(
            authentication=authentication))) as client:
        await log_in(client)
        assert (await client.get("/", allow_redirects=False)).status == 200

        clock.advance(DURATION_S + 1)
        response = await client.get("/", allow_redirects=False)
        assert response.status == 303
        assert response.headers["Location"] == "/login"


async def test_a_cookie_of_another_secret_is_refused():
    # Simulates a restart of the server: the secret changes, the cookie of the
    # browser becomes unusable.
    old = auth(secret=b"\x09" * 32)
    async with TestClient(TestServer(build_app())) as client:
        client.session.cookie_jar.update_cookies(
            {COOKIE_NAME: old.issue_token()}, client.make_url("/"))
        assert (await client.get("/", allow_redirects=False)).status == 303
        assert (await client.get("/app.js", allow_redirects=False)).status == 401


async def test_the_websocket_with_a_forged_cookie_is_refused():
    async with TestClient(TestServer(build_app())) as client:
        client.session.cookie_jar.update_cookies(
            {COOKIE_NAME: "9999999999.0" * 1}, client.make_url("/"))
        with pytest.raises(WSServerHandshakeError) as info:
            await client.ws_connect("/ws")
        assert info.value.status == 401


async def test_the_default_auth_is_built_from_the_configuration():
    # Without `auth=`, `create_app` takes the password and the duration of the
    # configuration: `session_hours=1.0` gives a cookie of one hour.
    app = create_app(conf(), session_factory=lambda: _SilentSession())
    async with TestClient(TestServer(app)) as client:
        response = await client.post("/login", data={"password": PASSWORD},
                                     allow_redirects=False)
        assert response.status == 303
        assert "Max-Age=3600" in response.headers["Set-Cookie"]
        assert (await client.get("/")).status == 200


async def test_every_module_on_the_disk_is_served():
    # The other direction of the rail above, and the coupling AGENTS.md
    # section 4 names FIRST: a module written and never added to
    # `WEB_MODULES` is a file nobody serves. The page then fails at the
    # import, with a 404 that says nothing about the cause — and it fails
    # only once something imports it, which can be days later.
    from deskrtc.signaling import WEB_MODULES
    folder = (pathlib.Path(__file__).resolve().parent.parent
              / "src" / "deskrtc" / "web")
    on_disk = {path.name for path in folder.glob("*.js")}
    assert on_disk == set(WEB_MODULES), on_disk ^ set(WEB_MODULES)


def test_every_element_hidden_in_the_markup_has_its_display_rule():
    # `[hidden] { display: none }` of the browser is a NORMAL declaration of
    # the USER AGENT. Any author rule that sets a `display` beats it, whatever
    # the specificity — so an element given `display: flex` and then `hidden`
    # is simply not hidden.
    #
    # Measured in Chrome: without the rule, `#keyboard-pane` and
    # `#keyboard-pad` were drawn at every page load, at the top of the video,
    # over `#zone`, eating every touch there. `panel.js` set `hidden`
    # faithfully and the JavaScript harness checked the property, which was
    # true; only the browser disagreed.
    #
    # This is the rail. Every id that carries `hidden` in the markup must
    # carry the rule too.
    page = (pathlib.Path(__file__).resolve().parent.parent
            / "src" / "deskrtc" / "web" / "index.html").read_text()
    hidden = set(re.findall(r'id="([\w-]+)"[^>]*?\shidden[\s>]', page))
    assert hidden, "no hidden element found: the pattern stopped matching"
    missing = [name for name in sorted(hidden)
               if not re.search(rf"#{name}\[hidden\]\s*\{{[^}}]*display:\s*none",
                                page)]
    assert not missing, f"hidden without a display rule: {missing}"
