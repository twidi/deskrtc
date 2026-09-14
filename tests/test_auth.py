"""Tests of the authentication primitives, without aiohttp.

`Authentication` knows neither request nor cookie: it compares a password and
signs a token. The clock and the secret are injectable, otherwise an expired
token would be untestable and two instances could never recognise each other.
"""
import base64
import itertools
import logging
import re

import pytest

from deskrtc import auth as auth_module
from deskrtc.auth import (COOKIE_NAME, Authentication, digest_valid,
                          hash_password, verify_digest)

PASSWORD = "a-long-password"
SECRET = b"\x01" * 32
# Hashed only once: scrypt costs about 90 ms per call.
DIGEST = hash_password(PASSWORD)


class Clock:
    """Fake clock. `advance()` simulates the passing of time."""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def auth(**overrides):
    base = dict(digest=DIGEST, duration_s=3600.0, secret=SECRET)
    base.update(overrides)
    return Authentication(**base)


def test_name_of_the_cookie():
    assert COOKIE_NAME == "deskrtc_session"


def test_the_right_password_is_accepted():
    assert auth().verify_password(PASSWORD)


def test_a_wrong_password_is_refused():
    a = auth()
    assert not a.verify_password("a-long-passworb")
    assert not a.verify_password("a-long-password-plus")
    assert not a.verify_password("a-long")


def test_an_empty_password_is_refused():
    assert not auth().verify_password("")


def test_a_non_textual_value_is_refused():
    # `request.post()` returns a file object when the field is sent as
    # multipart: the comparison must not raise.
    assert not auth().verify_password(None)
    assert not auth().verify_password(b"a-long-password")
    assert not auth().verify_password(12)


def test_accents_compared_on_the_utf8_bytes():
    a = auth(digest=hash_password("password-ñ"))
    assert a.verify_password("password-ñ")
    assert not a.verify_password("password-n")


def test_an_issued_token_is_valid():
    a = auth()
    assert a.token_valid(a.issue_token())


def test_format_of_the_token():
    clock = Clock()
    a = auth(clock=clock)
    token = a.issue_token()
    expiry, _, signature = token.partition(".")
    assert int(expiry) == int(clock() + 3600.0)
    assert re.fullmatch("[0-9a-f]{64}", signature)


def test_an_expired_token_is_refused():
    clock = Clock()
    a = auth(clock=clock, duration_s=3600.0)
    token = a.issue_token()
    clock.advance(3599)
    assert a.token_valid(token)
    clock.advance(2)
    assert not a.token_valid(token)


def test_a_forged_signature_is_refused():
    a = auth()
    expiry, _, signature = a.issue_token().partition(".")
    other = "0" if signature[0] != "0" else "1"
    assert not a.token_valid(f"{expiry}.{other}{signature[1:]}")


def test_an_expiry_pushed_back_without_resigning_is_refused():
    # The obvious attack: keep the signature, extend the lifetime.
    clock = Clock()
    a = auth(clock=clock)
    expiry, _, signature = a.issue_token().partition(".")
    assert not a.token_valid(f"{int(expiry) + 100000}.{signature}")


def test_malformed_tokens_are_refused():
    a = auth()
    signature = a.issue_token().partition(".")[2]
    for token in ("", None, "abc", "12.zz", ".", "12.", ".abc", "12",
                  f"abc.{signature}", f"12e3.{signature}", f"-12.{signature}",
                  f" 12 .{signature}", f"+12.{signature}",
                  f"12.{signature}.12", "12.ñ" * 10):
        assert not a.token_valid(token), token


def test_a_giant_expiry_is_refused_without_raising():
    # CPython refuses to convert more than 4300 digits into an integer
    # (`sys.set_int_max_str_digits`). `isdigit()` does not bound the length:
    # without a guard, a cookie of 4400 digits would make `int()` raise, so a
    # 500 with its traceback, for an unauthenticated client.
    a = auth()
    signature = a.issue_token().partition(".")[2]
    assert not a.token_valid("9" * 4400 + "." + signature)


def test_a_non_ascii_signature_is_refused_without_raising():
    # aiohttp decodes the headers in `surrogateescape`: a 0xff byte in the
    # cookie arrives as `\udcff`, which `.encode("utf-8")` refuses to encode.
    a = auth()
    assert not a.token_valid("12." + "\udcff")
    assert not a.token_valid("12." + "\udcff" * 64)
    assert not a.token_valid("12." + "ñ" * 64)


def test_two_different_secrets_do_not_accept_each_other():
    # A restart of the server draws a new secret: every token already issued
    # becomes invalid.
    first = auth(secret=b"\x01" * 32)
    second = auth(secret=b"\x02" * 32)
    assert not second.token_valid(first.issue_token())


def test_the_same_secret_accepts():
    first = auth(secret=SECRET)
    second = auth(secret=SECRET)
    assert second.token_valid(first.issue_token())


def test_the_secret_is_drawn_at_random_by_default():
    first = Authentication(DIGEST, 3600.0)
    second = Authentication(DIGEST, 3600.0)
    assert not second.token_valid(first.issue_token())


def test_the_password_appears_neither_in_repr_nor_in_the_token():
    a = auth()
    assert PASSWORD not in repr(a)
    assert PASSWORD not in a.issue_token()
    assert PASSWORD not in str(vars(a))


def test_the_duration_is_exposed_for_the_cookie():
    assert auth(duration_s=7200.0).duration_s == 7200.0


# --- scrypt digest ----------------------------------------------------------


def custom_digest(password, log2_n=15, r=8, p=1, salt=b"\x02" * 16):
    """Builds a digest with chosen cost parameters.

    Goes through `_scrypt` of the module, so through its computation of
    `maxmem`: if that computation refuses a combination, this function raises
    instead of returning a digest that the verification would refuse
    silently.
    """
    raw = auth_module._scrypt(password, salt, log2_n, r, p)
    return "$".join(("scrypt", str(log2_n), str(r), str(p),
                     base64.b64encode(salt).decode("ascii"),
                     base64.b64encode(raw).decode("ascii")))


def test_format_of_the_digest():
    parts = DIGEST.split("$")
    assert parts[0] == "scrypt"
    assert parts[1:4] == ["15", "8", "1"]
    assert len(base64.b64decode(parts[4], validate=True)) == 16
    assert len(base64.b64decode(parts[5], validate=True)) == 32


def test_two_hashes_of_the_same_password_differ():
    # The salt is drawn on every call: two digests of the same password must
    # never be identical.
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_the_digest_accepts_the_right_password():
    assert verify_digest(DIGEST, PASSWORD)


def test_the_digest_refuses_a_wrong_password():
    assert not verify_digest(DIGEST, "a-long-passworb")
    assert not verify_digest(DIGEST, "")
    assert not verify_digest(DIGEST, PASSWORD + " ")


def test_the_digest_refuses_a_non_textual_candidate():
    for candidate in (None, b"a-long-password", 12, ["x"]):
        assert not verify_digest(DIGEST, candidate)


def test_cost_parameters_read_from_the_digest():
    # An older, cheaper digest must stay accepted: that is what will allow
    # raising the cost later without breaking the existing .env files.
    old = custom_digest(PASSWORD, log2_n=10, r=4, p=2)
    assert digest_valid(old)
    assert verify_digest(old, PASSWORD)
    assert not verify_digest(old, "another-password")


def test_cost_parameters_out_of_bounds_refused():
    # `log2 n = 25` would ask for 4 GiB of memory. The bounds protect the
    # server from an absurd or hostile configuration.
    body = DIGEST.split("$")
    for index, value in ((1, "17"), (1, "9"), (1, "0"), (2, "1"), (2, "9"),
                         (3, "0"), (3, "3")):
        parts = list(body)
        parts[index] = value
        digest = "$".join(parts)
        assert not digest_valid(digest), digest[:30]
        assert not verify_digest(digest, PASSWORD)


def test_malformed_digests_refused_without_raising():
    body = DIGEST.split("$")
    cases = [
        "", None, 12, "scrypt", "scrypt$15$8$1", DIGEST + "$extra",
        DIGEST[:-4],                                # truncated digest
        "bcrypt$" + "$".join(body[1:]),             # unknown algorithm
        "$".join(["scrypt", "fifteen"] + body[2:]),  # non-numeric cost
        "$".join(["scrypt", "١٥"] + body[2:]),       # non-ASCII digits
        "$".join(body[:4] + ["!!!not base64!!!", body[5]]),
        "$".join(body[:5] + ["!!!not base64!!!"]),
        "$".join(body[:4] + ["", body[5]]),          # empty salt
        "$".join(body[:5] + [base64.b64encode(b"too short").decode()]),
    ]
    for digest in cases:
        assert not digest_valid(digest), repr(digest)[:40]
        assert not verify_digest(digest, PASSWORD), repr(digest)[:40]


def test_digest_valid_computes_nothing(monkeypatch):
    # It is used on start, on `DESKRTC_PASSWORD_HASH`: a shape check, not
    # 90 ms of scrypt.
    monkeypatch.setattr(auth_module.hashlib, "scrypt",
                        lambda *a, **k: pytest.fail("no computation expected"))
    assert digest_valid(DIGEST)
    assert not digest_valid("scrypt$15$8$1")


def test_authentication_delegates_to_the_digest():
    a = auth()
    assert a.verify_password(PASSWORD)
    assert not a.verify_password("another-password")


def test_a_malformed_digest_accepts_nothing():
    # Safety rail: if the configuration let a broken digest through, the
    # server must refuse everybody, never accept everybody.
    a = auth(digest="scrypt$broken")
    assert not a.verify_password(PASSWORD)
    assert not a.verify_password("")


def test_every_bound_is_usable():
    """Every corner of the bounds must really run.

    Without this test, an announced but impossible bound (memory beyond
    `INT_MAX`, or `n >= 2**(16*r)` which scrypt refuses) would lock the server
    silently: `verify_digest` would swallow the exception and would refuse
    everybody.
    """
    corners = itertools.product(auth_module.LOG2_N_BOUNDS, auth_module.R_BOUNDS,
                                auth_module.P_BOUNDS)
    for log2_n, r, p in corners:
        digest = custom_digest(PASSWORD, log2_n=log2_n, r=r, p=p)
        assert digest_valid(digest), (log2_n, r, p)
        assert verify_digest(digest, PASSWORD), (log2_n, r, p)
        assert not verify_digest(digest, "other"), (log2_n, r, p)


def test_the_default_parameters_are_within_the_bounds():
    assert (auth_module.LOG2_N_BOUNDS[0] <= auth_module.DEFAULT_LOG2_N
            <= auth_module.LOG2_N_BOUNDS[1])
    assert auth_module.R_BOUNDS[0] <= auth_module.DEFAULT_R <= auth_module.R_BOUNDS[1]
    assert auth_module.P_BOUNDS[0] <= auth_module.DEFAULT_P <= auth_module.P_BOUNDS[1]


def test_an_unusable_scrypt_is_logged(caplog, monkeypatch):
    # If scrypt refused anyway, the operator would see nothing: the server
    # would refuse everybody, without a word in the log.
    def broken_scrypt(*a, **k):
        raise ValueError("memory limit exceeded")

    monkeypatch.setattr(auth_module.hashlib, "scrypt", broken_scrypt)
    with caplog.at_level(logging.ERROR):
        assert not verify_digest(DIGEST, PASSWORD)
    messages = [rec.getMessage() for rec in caplog.records]
    assert any("unusable scrypt digest" in m for m in messages)
    # Neither the password nor the digest goes to the log.
    assert not any(PASSWORD in m or DIGEST in m for m in messages)
