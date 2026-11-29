"""Tests for the Cloudflare Access check the app runs on the Mini."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from research_library import access

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISS = "https://lazyeconomist.cloudflareaccess.com"


def _token(aud="AUD1", iss=ISS, exp_in=300, key=KEY):
    return jwt.encode({"aud": [aud], "iss": iss, "exp": int(time.time()) + exp_in, "email": "x@example.org"},
                      key, algorithm="RS256")


def _decode(token, aud="AUD1"):
    return access.decode_cloudflare(token, aud, "lazyeconomist", key_for=lambda t: KEY.public_key())


def test_a_good_token_is_accepted():
    assert _decode(_token())["email"] == "x@example.org"


@pytest.mark.parametrize("token", [
    _token(aud="OTHER-APP"), _token(iss="https://evil.cloudflareaccess.com"), _token(exp_in=-60),
    _token(key=rsa.generate_private_key(public_exponent=65537, key_size=2048)), "not-a-token"])
def test_a_bad_token_is_refused(token):
    with pytest.raises(Exception):
        _decode(token)


def test_an_unsigned_token_is_refused():
    with pytest.raises(Exception):
        _decode(jwt.encode({"aud": ["AUD1"], "iss": ISS, "exp": int(time.time()) + 300}, None, algorithm="none"))


def OK(token, aud, team):
    return {"email": "x@example.org"}


ENV = {"AUTH_MODE": "cloudflare", "CF_ACCESS_AUD": "AUD1"}


def test_off_or_unset_lets_everything_through():
    assert access.access_problem({}, {}) is None
    assert access.access_problem({}, {"AUTH_MODE": "off"}) is None


def test_cloudflare_mode_needs_a_verified_token():
    assert access.access_problem({"cf-access-jwt-assertion": "t"}, ENV, decode=OK) is None
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, ENV, decode=OK) is None
    assert access.access_problem({}, ENV, decode=OK)
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, {"AUTH_MODE": "cloudflare"}, decode=OK)


def test_fails_closed_when_verification_blows_up_or_the_mode_is_misspelt():
    def unreachable(token, aud, team):
        raise OSError("certs endpoint unreachable")
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, ENV, decode=unreachable)
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, {**ENV, "AUTH_MODE": "cloudfare"}, decode=OK)


def test_decode_is_told_the_audience_and_team():
    seen = []
    access.access_problem({"Cf-Access-Jwt-Assertion": "tok"}, {**ENV, "CF_ACCESS_TEAM_DOMAIN": "other"},
                          decode=lambda *a: seen.append(a) or {})
    assert seen == [("tok", "AUD1", "other")]
