"""Single-password authentication: scrypt digest and signed token.

Pure functions, no aiohttp: `signaling.py` sets the cookie, this module only
says whether a password is good and whether a token is valid.

The configuration **never** holds the password, only its scrypt digest,
produced by `python -m deskrtc hash-password`.

The signing secret is drawn at random on start and is never persisted.
Intended consequence: restarting the server revokes every session.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time

log = logging.getLogger(__name__)

# A token is "<integer unix expiry>.<HMAC-SHA256 in hexadecimal>".
COOKIE_NAME = "deskrtc_session"

# Bound on the number of digits of the expiry. A unix date holds 10 of them;
# 20 leaves all the useful margin. Without this bound, `int()` would raise
# beyond 4300 digits (CPython conversion limit), on a value that comes
# entirely from the client.
MAX_EXPIRY_DIGITS = 20

# Minimum password length, enforced by `hash-password`. The configuration sees
# only a digest: it can no longer check it.
MIN_PASSWORD_LENGTH = 10

# Digest: "scrypt$<log2 n>$<r>$<p>$<base64 salt>$<base64 digest>".
DIGEST_PREFIX = "scrypt"
DEFAULT_LOG2_N = 15
DEFAULT_R = 8
DEFAULT_P = 1
SALT_LENGTH = 16
KEY_LENGTH = 32

# Bounds of the cost parameters. They are read from the digest, so that we can
# raise them later without invalidating the digests already in place.
# Widening these bounds invalidates no digest: only narrowing them would.
# Every corner of the bounds is checked by a test, because an announced but
# impossible bound would lock the server silently.
#
# `r >= 2`: scrypt requires `n < 2**(16*r)`, so `r = 1` would cap `log2 n` at
# 15. The most expensive corner, (16, 8, 2): 64 MiB and 345 ms on the target
# machine, against 90 ms for the default (15, 8, 1).
LOG2_N_BOUNDS = (10, 16)
R_BOUNDS = (2, 8)
P_BOUNDS = (1, 2)

# Ceiling of `maxmem`. CPython refuses anything beyond `INT_MAX`, and a
# computed value can exceed it.
MAXMEM_CEILING = 2 ** 31 - 1

# The salt has no imposed length, but it stays bounded: the digest comes from
# a configuration file, not from the code.
SALT_BOUNDS = (8, 64)


def hash_password(password: str) -> str:
    """scrypt digest of a password, with a salt drawn at random."""
    salt = secrets.token_bytes(SALT_LENGTH)
    key = _scrypt(password, salt, DEFAULT_LOG2_N, DEFAULT_R, DEFAULT_P)
    return "$".join((DIGEST_PREFIX, str(DEFAULT_LOG2_N), str(DEFAULT_R),
                     str(DEFAULT_P), _to_base64(salt), _to_base64(key)))


def digest_valid(digest) -> bool:
    """Is the digest well formed? A shape check, no computation.

    Used on start, on `DESKRTC_PASSWORD_HASH`: a faulty `.env` must stop the
    server at once, not on the first connection attempt.
    """
    return _parse(digest) is not None


def verify_digest(digest, candidate) -> bool:
    """Does the candidate match the digest?

    The salt and the cost parameters come from the digest. Any anomaly returns
    `False`: this function never raises.
    """
    if not isinstance(candidate, str):
        return False
    parsed = _parse(digest)
    if parsed is None:
        return False
    log2_n, r, p, salt, expected = parsed
    try:
        obtained = _scrypt(candidate, salt, log2_n, r, p)
    except (ValueError, MemoryError, OverflowError) as exc:
        # Parameters within the bounds but refused by OpenSSL, or memory
        # unavailable: refuse, never crash. Without this log, nobody could
        # connect any more and nothing would say so. Neither the candidate nor
        # the digest appears in it.
        log.error("unusable scrypt digest: %s", type(exc).__name__)
        return False
    return hmac.compare_digest(expected, obtained)


def _to_base64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _scrypt(password: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
    n = 2 ** log2_n
    # Explicit `maxmem`: without it, OpenSSL caps at 32 MiB and refuses the
    # default parameters (n = 2**15, r = 8), which ask for exactly 32 MiB for
    # the main array alone. OpenSSL counts `128*r*(n+2)` for that array plus
    # `128*r*p` for the blocks: the exact sum is enough, with no margin. The
    # ceiling avoids exceeding `INT_MAX`, which CPython refuses.
    maxmem = min(128 * r * (n + p + 2), MAXMEM_CEILING)
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          dklen=KEY_LENGTH, maxmem=maxmem)


def _parse(digest):
    """Returns `(log2_n, r, p, salt, key)`, or `None` if the digest is broken."""
    if not isinstance(digest, str):
        return None
    parts = digest.split("$")
    if len(parts) != 6 or parts[0] != DIGEST_PREFIX:
        return None

    costs = []
    for text, (low, high) in zip(parts[1:4],
                                 (LOG2_N_BOUNDS, R_BOUNDS, P_BOUNDS)):
        # `isascii` on top of `isdigit`: `isdigit` accepts Arabic and
        # Devanagari digits, which `int` converts without complaining.
        if not text.isascii() or not text.isdigit() or len(text) > 3:
            return None
        value = int(text)
        if not low <= value <= high:
            return None
        costs.append(value)

    try:
        # `validate=True`: without it, `b64decode` silently ignores illegal
        # characters, and two different digests would decode to the same key.
        salt = base64.b64decode(parts[4], validate=True)
        key = base64.b64decode(parts[5], validate=True)
    except ValueError:
        # `binascii.Error` inherits from `ValueError`.
        return None
    if not SALT_BOUNDS[0] <= len(salt) <= SALT_BOUNDS[1] or len(key) != KEY_LENGTH:
        return None
    return (*costs, salt, key)


class Authentication:
    """Checks the password, issues and validates the session tokens.

    `clock` and `secret` are injectable for the tests: without an injectable
    clock an expired token would be untestable, without an injectable secret
    two instances could never recognise each other.
    """

    def __init__(self, digest: str, duration_s: float,
                 clock=time.time, secret: bytes | None = None) -> None:
        # The scrypt digest, never the password: it does not enter this
        # process, except for the time of one check.
        self._digest = digest
        self.duration_s = float(duration_s)
        self._clock = clock
        self._secret = secrets.token_bytes(32) if secret is None else secret

    def verify_password(self, candidate) -> bool:
        """Is the candidate the right password?

        The scrypt computation runs on the candidate, and the comparison on
        two 32-byte keys: neither the length nor the content of the expected
        password shows through in the response time.
        """
        return verify_digest(self._digest, candidate)

    def issue_token(self) -> str:
        """Token for a client that has just given the right password."""
        expiry = int(self._clock() + self.duration_s)
        return f"{expiry}.{self._signature(expiry)}"

    def token_valid(self, token: str | None) -> bool:
        """Is the token well formed, correctly signed and still valid?

        Any anomaly returns `False`. This function never raises: it is called
        on a value that comes entirely from the client.
        """
        if not isinstance(token, str):
            return False
        expiry_txt, separator, signature = token.partition(".")
        if not separator:
            return False
        # `isdigit` and not `int()`: `int` accepts spaces, a sign and the `_`
        # separators. Two spellings of the same number would then give two
        # distinct tokens for a single signature. `isdigit` also accepts
        # non-ASCII digits (Arabic, Devanagari), hence `isascii`.
        if not expiry_txt.isascii() or not expiry_txt.isdigit():
            return False
        # `isdigit` does not bound the length: beyond 4300 digits, `int()`
        # raises `ValueError`.
        if len(expiry_txt) > MAX_EXPIRY_DIGITS:
            return False
        # aiohttp decodes the headers in `surrogateescape`: a non-ASCII byte
        # in the cookie arrives as `\udcXX`, which `.encode("utf-8")` refuses.
        # A legitimate signature is hexadecimal.
        if not signature.isascii():
            return False
        expiry = int(expiry_txt)
        # Comparison on bytes: `compare_digest` refuses a non-ASCII string.
        # Different lengths return `False`, without raising.
        if not hmac.compare_digest(self._signature(expiry).encode("ascii"),
                                   signature.encode("ascii")):
            return False
        return expiry > self._clock()

    def _signature(self, expiry: int) -> str:
        return hmac.new(self._secret, str(expiry).encode("ascii"),
                        hashlib.sha256).hexdigest()
