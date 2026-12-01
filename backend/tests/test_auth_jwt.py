"""JWT local: ES256, audiencia, caducidad y recarga si el kid no está."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.assistant import _user
from app.auth import verify_jwt
from app.main import app
from app.settings import settings


def _token(private, *, aud="authenticated", exp_delta=timedelta(minutes=5), iss="https://example.supabase.co/auth/v1"):
    payload = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "aud": aud,
        "email": "ada@example.org",
        "exp": datetime.now(UTC) + exp_delta,
        "iss": iss,
        "is_anonymous": False,
    }
    return jwt.encode(payload, private, algorithm="ES256", headers={"kid": "k1"})


def _patch(monkeypatch, public, *, fail_first=False):
    calls = []

    class Fake:
        def __init__(self, force):
            self.force = force

        def get_signing_key(self, _kid):
            calls.append(self.force)
            if fail_first and not self.force:
                raise jwt.PyJWKClientError("missing")
            return type("Key", (), {"key": public})()

    monkeypatch.setattr("app.auth._client", lambda url, force=False: Fake(force))
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(settings, "supabase_jwks_url", "")
    return calls


def test_verifies_es256(monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    _patch(monkeypatch, private.public_key())
    claims = verify_jwt(_token(private))
    assert claims["user_id"].startswith("11111111")
    assert claims["email"] == "ada@example.org"


def test_rejects_expired_and_wrong_audience(monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    _patch(monkeypatch, private.public_key())
    with pytest.raises(HTTPException):
        verify_jwt(_token(private, exp_delta=timedelta(minutes=-5)))
    with pytest.raises(HTTPException):
        verify_jwt(_token(private, aud="anon"))


def test_unknown_kid_reloads(monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    calls = _patch(monkeypatch, private.public_key(), fail_first=True)
    assert verify_jwt(_token(private))["email"] == "ada@example.org"
    assert calls == [False, True]


def test_demo_header_is_off_without_the_flag():
    monkeypatch_off = settings
    previous = monkeypatch_off.allow_demo_auth
    settings.allow_demo_auth = False
    try:
        client = TestClient(app)
        assert client.get("/me").status_code == 401
    finally:
        settings.allow_demo_auth = previous


def test_a_valid_bearer_does_not_close_the_assistant(monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    _patch(monkeypatch, private.public_key())
    monkeypatch.setattr(settings, "assistant_requires_account", True)
    monkeypatch.setattr(settings, "assistant_public", False)
    user = _user(f"Bearer {_token(private)}", None)
    assert user.startswith("11111111")
