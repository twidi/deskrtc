"""HTTP server, signalling WebSocket, and ICE candidate filtering.

Knows nothing of GStreamer. Talks only to `session.py` and to the WebSocket.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import logging
import pathlib

from aiohttp import web

from .auth import COOKIE_NAME, Authentication
from .config import Config

log = logging.getLogger(__name__)

WEB_ROOT = pathlib.Path(__file__).parent / "web"

# The only routes served without a valid cookie. Everything else, including an
# unknown path, answers before having been routed.
# `POST /logout` is public: an expired or forged cookie must still be
# erasable. The route only erases and redirects, and `SameSite=Strict` covers
# the CSRF.
PUBLIC_ROUTES = frozenset({("GET", "/login"), ("HEAD", "/login"),
                           ("POST", "/login"), ("POST", "/logout")})

# Marker replaced in `login.html` by the message to display.
MESSAGE_MARKER = "<!--message-->"

# `no-store` on EVERYTHING the server serves. Two reasons, in this order: the
# Cloudflare edge cache had kept `/app.js` cached before the authentication
# existed, and then returned it as 200 without ever reaching the middleware
# (observed on 2026-09-11); and after a logout, the "back" button must not
# bring the page out again.
NO_CACHE = "no-store"


def public_name(host: str) -> bool:
    """Can this host carry a certificate, so deserve a redirect to HTTPS?

    `host` is the `Host` header of the request, port included.

    Three families answer no, because no authority issues a certificate for
    them and a redirect would lead to a dead page: a name of a single label —
    `localhost`, `desktop` — an mDNS name in `.local`, and a raw IP address.
    Everything else is a name of the public DNS, where HTTPS is the only
    reasonable answer.
    """
    name = host.strip().lower().partition(":")[0]
    # The dot is what makes a name public. A single label covers `localhost`,
    # the short name of a machine on the local network, and every form of
    # IPv6: `[::1]:8080` loses everything after its first colon and leaves
    # `[`, a bare `::1` leaves nothing at all.
    if "." not in name:
        return False
    if name.endswith((".localhost", ".local")):
        return False
    # An IPv4 carries nothing but digits and dots.
    return not name.replace(".", "").isdigit()


def serve_web_file(name: str) -> web.FileResponse:
    """Serves a file from `web/`, always without cache.

    Go through this function, never through `web.FileResponse` directly: a
    static route added later would forget the header. The `Content-Type` comes
    from the suffix, deduced by `FileResponse`: `.js` gives `text/javascript`,
    which an ES module `import` requires.
    """
    return web.FileResponse(WEB_ROOT / name,
                            headers={"Cache-Control": NO_CACHE})


# The modules served to the page. `app.js` imports all the others: a missing
# ES module breaks the whole page, without a useful message. Adding them here
# is enough to create the route, protected by the middleware like everything
# else.
WEB_MODULES = ("app.js", "zoom.js", "panel.js", "mouse.js",
               "settings.js", "momentum.js", "clicks.js", "scroll.js",
               "keyboard.js")

# Files whose digest enters the displayed version. Both HTML pages are part of
# it: changing a button without touching the JavaScript must still change the
# number the user reads.
DIGEST_FILES = WEB_MODULES + ("index.html", "login.html")

# Length of the displayed digests. 8 hexadecimal digits = 32 bits: enough to
# tell two successive versions apart, not enough to resist an attack — that is
# not the role of this field.
DIGEST_LENGTH = 8


def web_digests(root: pathlib.Path | None = None) -> dict[str, str]:
    """Truncated SHA-256 digest of each served file, by name.

    `root` is resolved at CALL time, not at definition time: a default value
    of `= WEB_ROOT` would freeze the folder at import time, and would make the
    function impossible to override.

    Recomputed on EVERY request to `/`: only a few files of a few kilobytes,
    already in the page cache of the kernel. The price is negligible, and it buys
    the property that matters: editing a file is enough, without restarting the
    server and without flushing a single cache.

    A missing file is simply omitted: that would be a broken repository, and a
    `KeyError` in the middle of a request would help nobody.
    """
    folder = WEB_ROOT if root is None else root
    digests = {}
    for name in DIGEST_FILES:
        try:
            raw = (folder / name).read_bytes()
        except OSError:
            continue
        digests[name] = hashlib.sha256(raw).hexdigest()[:DIGEST_LENGTH]
    return digests


def web_version(digests: dict[str, str]) -> str:
    """Combined version: the digest of the digests.

    The names are sorted, and each one is glued to its digest: two files that
    swapped their content would give two different versions.
    """
    joined = "".join(f"{name}:{digests[name]};" for name in sorted(digests))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:DIGEST_LENGTH]


def _file_handler(name: str):
    """Builds the handler of a static file.

    A factory, not a lambda written inside the loop: the closure would capture
    the loop variable there, and the module routes would serve the last name.
    """
    async def handler(_request):
        return serve_web_file(name)

    return handler


# Brute-force brake: every failed attempt holds for one second, and the lock
# queues them. 3600 attempts per hour at best.
FAILURE_DELAY_S = 1.0

# Length of an IPv6 with a zone identifier. Bound of what goes to the log from
# a header provided by the client.
MAX_IP_LENGTH = 45


def keep_candidate(cand: str, config: Config) -> bool:
    """Does the candidate deserve to be sent to the browser?

    The machine produces 33 `host` candidates, among them Docker bridges and
    link-local addresses (spec 4.6). Sending them all lengthens the connection
    without bringing anything.
    """
    if not cand or not cand.strip():
        return False
    if " typ srflx" in cand or " typ relay" in cand:
        return True
    parts = cand.split()
    if len(parts) < 8:
        return False
    try:
        address = ipaddress.ip_address(parts[4])
    except ValueError:
        return False
    if address.version == 6:
        return address.is_global
    return bool(config.default_ipv4) and parts[4] == config.default_ipv4


async def send(ws, msg: dict) -> None:
    if not ws.closed:
        await ws.send_json(msg)


async def send_error(ws, reason: str) -> None:
    log.warning("error sent to the client: %s", reason)
    await send(ws, {"type": "error", "reason": reason})


def _default_factory(config: Config):
    # Lazy import: session.py imports signaling.py.
    from .session import Session
    return lambda: Session(config)


def create_app(config: Config, session_factory=None, auth=None) -> web.Application:
    factory = session_factory or _default_factory(config)
    authentication = auth or Authentication(
        config.password_hash, config.session_hours * 3600)
    # One single attempt handled at a time: without this lock, a thousand
    # parallel requests would sleep one second together, and the brake would
    # brake nothing any more. It also covers the scrypt computation, so that
    # an unauthenticated client cannot launch a thousand of them in parallel.
    attempt_lock = asyncio.Lock()

    def https(request) -> bool:
        """Does the request come from HTTPS?

        The Cloudflare tunnel terminates the TLS and speaks in clear to
        127.0.0.1: `request.scheme` is then `http`. Only
        `X-Forwarded-Proto` tells the truth. The header comes from the tunnel,
        not from the browser.
        """
        return (request.headers.get("X-Forwarded-Proto") == "https"
                or request.scheme == "https")

    def login_page(message: str = "", status: int = 200) -> web.Response:
        # Re-read on every request, like `index.html`: the digest of
        # `login.html` enters the displayed version, and it is computed on the
        # disk. A template kept in memory would make that version lie after a
        # modification. The file is two kilobytes and comes out of the page
        # cache of the kernel; the brake of one second per failed attempt
        # costs a thousand times more.
        template = (WEB_ROOT / "login.html").read_text(encoding="utf-8")
        return web.Response(
            text=template.replace(MESSAGE_MARKER, message),
            content_type="text/html", charset="utf-8", status=status,
            headers={"Cache-Control": NO_CACHE})

    @web.middleware
    async def require_a_session(request, handler):
        # HTTP on a name of the public DNS: the browser comes back in HTTPS
        # before anything else happens. FIRST in the middleware, before the
        # public routes: `/login` is one of them, and it is exactly the page
        # where the password is typed.
        #
        # 301 and not 302: the browser remembers, and stops asking in clear.
        # A `POST` becomes a `GET` on the way, so a password sent in HTTP is
        # never examined — which is the wanted answer, not a loss.
        #
        # It is also the ONLY answer of this server without `no-store`: here
        # the memory is exactly what we want, and the answer holds no content
        # of its own.
        #
        # The redirection is a convenience, not a protection: the request in
        # clear has already left. The cookie, itself, carries `Secure`, so the
        # browser never sends it in HTTP. The real fix is upstream, in the
        # "Always Use HTTPS" rule of the Cloudflare zone.
        if not https(request) and public_name(request.host):
            raise web.HTTPMovedPermanently(
                f"https://{request.host}{request.rel_url}")
        if (request.method, request.path) in PUBLIC_ROUTES:
            return await handler(request)
        if authentication.token_valid(request.cookies.get(COOKIE_NAME)):
            return await handler(request)
        # The page is asked for by hand: we redirect to it. Everything else is
        # called by code (`app.js`, the WebSocket, the logout form): a
        # redirect there would be unreadable. The WebSocket is thus refused
        # BEFORE `ws.prepare`, so before any session.
        # `raise`, not `return`: aiohttp 3.14 deprecates returning an
        # `HTTPException` object. `HEAD` follows `GET`: aiohttp serves both
        # with the same handler, the answer must be the same.
        if request.method in ("GET", "HEAD") and request.path == "/":
            raise web.HTTPSeeOther("/login")
        return web.Response(status=401, text="Authentication required.\n",
                            content_type="text/plain", charset="utf-8")

    app = web.Application(middlewares=[require_a_session])
    # Reference to the current session (task + WebSocket). An application key
    # would trigger DeprecationWarning and NotAppKeyWarning on aiohttp 3.14:
    # modifying the state of a started Application is discouraged.
    active_task = None
    active_ws = None

    def index_page() -> web.Response:
        """`index.html` with the digests substituted.

        Served as a template, no longer as a static file: the URLs of the
        scripts carry the digest of their content. A browser, a proxy or the
        Cloudflare edge cache that kept `/app.js` can no longer serve a stale
        version — the requested URL is no longer the same. `no-store` stays
        there: it protects the page itself, the one that carries the digests.
        """
        digests = web_digests()
        text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        for name, digest in digests.items():
            text = text.replace("{{v:" + name + "}}", digest)
        text = text.replace("{{version}}", web_version(digests))
        return web.Response(text=text, content_type="text/html",
                            charset="utf-8",
                            headers={"Cache-Control": NO_CACHE})

    async def index(_request):
        return index_page()

    async def login_get(request):
        if authentication.token_valid(request.cookies.get(COOKIE_NAME)):
            raise web.HTTPSeeOther("/")
        return login_page()

    async def login_post(request):
        try:
            data = await request.post()
            candidate = data.get("password")
        except Exception:
            # Unreadable body (truncated multipart, unexpected encoding): same
            # treatment as a wrong password, and above all not a 500.
            candidate = None

        # The lock first, then the computation in a thread: scrypt lasts about
        # 90 ms and releases the GIL, but on the event loop it would freeze the
        # current WebSocket for that long (heartbeat, ICE, frames). A good
        # password releases the lock at once; a bad one keeps it during the
        # wait, so the attempts stay serialised, one at a time.
        async with attempt_lock:
            ok = await asyncio.to_thread(
                authentication.verify_password, candidate)
            if not ok:
                await asyncio.sleep(FAILURE_DELAY_S)

        if ok:
            response = web.HTTPSeeOther("/")
            response.set_cookie(
                COOKIE_NAME, authentication.issue_token(),
                max_age=int(authentication.duration_s), path="/",
                httponly=True, samesite="Strict", secure=https(request))
            raise response
        # `CF-Connecting-IP` first: behind the tunnel, `request.remote` is
        # always 127.0.0.1. The candidate password is never logged. The header
        # comes from the client: we truncate it to the length of an IPv6 with
        # a zone, otherwise an attacker writes what he wants, as long as he
        # wants, into the log of the service.
        ip = (request.headers.get("CF-Connecting-IP") or request.remote or "?")
        log.warning("password refused from %s", ip[:MAX_IP_LENGTH])
        return login_page("Password refused.", status=401)

    async def logout(request):
        response = web.HTTPSeeOther("/login")
        response.set_cookie(COOKIE_NAME, "", max_age=0, path="/",
                            httponly=True, samesite="Strict",
                            secure=https(request))
        raise response

    async def websocket(request):
        nonlocal active_task, active_ws
        # `timeout` bounds the closing handshake (`ws.close()`, further down):
        # without it, closing the socket of a client that is dead at the
        # network level (the exact case of this task: Wi-Fi cut without the
        # heartbeat having detected it yet) would block for up to 10 s, the
        # default value of aiohttp — the `heartbeat` does not bound this delay.
        ws = web.WebSocketResponse(heartbeat=20, timeout=2.0)
        await ws.prepare(request)

        # The last opening wins: a session that is already active is
        # replaced, never refused. Capture of the old reference and takeover
        # by the new one, without any `await` between the two: a third client
        # arriving during the cancellation must never see a "no active
        # session" state (it would then replace nobody, and two sessions would
        # run at the same time).
        old_task, old_ws = active_task, active_ws
        active_task, active_ws = asyncio.current_task(), ws

        # Everything, including the replacement of the old session, is inside
        # this protected block: a fourth connection can cancel THIS task while
        # it is itself waiting for the end of an older one (two replacements
        # in a burst). Without this single `try`/`finally`, that nested
        # cancellation would leave without closing our own WebSocket.
        try:
            if old_task is not None:
                log.info("new client: the old session is replaced")
                # Best effort, bounded: on a socket that is dead at the
                # network level, `send_json` can wait indefinitely for the
                # send buffer to drain (`_drain_helper`), which would prevent
                # the `.cancel()` below from ever being reached.
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(send_error(old_ws, "replaced"), timeout=1)
                old_task.cancel()
                # `asyncio.wait`, not `gather`: if an even more recent task
                # cancels us during this wait (replacements in a burst),
                # `gather` would re-cancel `old_task` a second time,
                # interrupting its cleanup in the middle (`sender.stop()` /
                # `ws.close()` of session.py). `wait` never touches the tasks
                # it waits for: only OUR wait is interrupted. Same pattern as
                # `_despite_cancellation` of session.py.
                try:
                    await asyncio.wait([old_task])
                except asyncio.CancelledError:
                    with contextlib.suppress(asyncio.CancelledError):
                        await asyncio.wait([old_task])
                    raise

            await factory().run(ws)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("session interrupted by an unexpected error")
            await send_error(ws, "internal-error")
        finally:
            # A replacing task may have taken the place in the meantime: do
            # not erase its reference.
            if active_task is asyncio.current_task():
                active_task = None
                active_ws = None
            if not ws.closed:
                await ws.close()
        return ws

    app.router.add_get("/", index)
    for name in WEB_MODULES:
        app.router.add_get("/" + name, _file_handler(name))
    app.router.add_get("/ws", websocket)
    app.router.add_get("/login", login_get)
    app.router.add_post("/login", login_post)
    app.router.add_post("/logout", logout)
    return app
