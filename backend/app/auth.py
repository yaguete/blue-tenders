"""Sesión. El JWT se valida en local contra el JWKS de Supabase. Sin red por petición.

`X-Demo-User` solo con ALLOW_DEMO_AUTH=1 y sin clave de Resend: un servidor que manda
correo es producción.
"""

import time

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient

from app.settings import settings

_TTL = 600
_CACHE: dict[str, tuple[float, PyJWKClient]] = {}


def jwks_url() -> str:
    if settings.supabase_jwks_url:
        return settings.supabase_jwks_url
    base = (settings.supabase_url or "").rstrip("/")
    return f"{base}/auth/v1/.well-known/jwks.json" if base else ""


def _client(url: str, force: bool = False) -> PyJWKClient:
    now = time.monotonic()
    cached = _CACHE.get(url)
    if cached and not force and now - cached[0] < _TTL:
        return cached[1]
    client = PyJWKClient(url, cache_keys=True, lifespan=_TTL)
    _CACHE[url] = (now, client)
    return client


def verify_jwt(token: str) -> dict:
    url = jwks_url()
    if not url:
        raise HTTPException(status_code=401, detail="Invalid session")
    issuer = ""
    if settings.supabase_url:
        issuer = settings.supabase_url.rstrip("/") + "/auth/v1"
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid session") from exc
    key = _key(url, kid)
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            issuer=issuer or None,
            options={"verify_iss": bool(issuer)},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid session") from exc
    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid session")
    return {
        "user_id": str(user_id),
        "email": str(claims.get("email") or ""),
        "is_anonymous": bool(claims.get("is_anonymous")),
    }


def _key(url: str, kid: str | None):
    try:
        return _client(url).get_signing_key(kid).key
    except Exception:  # noqa: BLE001  un JWKS a medias se vuelve a pedir una vez
        try:
            return _client(url, force=True).get_signing_key(kid).key
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Invalid session") from exc


def identify(
    authorization: str | None = None,
    x_demo_user: str | None = None,
) -> dict:
    if authorization and authorization.lower().startswith("bearer "):
        return verify_jwt(authorization.split(" ", 1)[1])
    # La demo es FileStore. Con Supabase, X-Demo-User suplantaría a cualquier uuid.
    demo_ok = settings.allow_demo_auth and not settings.supabase_url
    if demo_ok and x_demo_user:
        return {"user_id": x_demo_user[:80], "email": "", "is_anonymous": False}
    raise HTTPException(status_code=401, detail="Sign in required")


def current_user(
    authorization: str | None = Header(default=None),
    x_demo_user: str | None = Header(default=None),
) -> str:
    return identify(authorization, x_demo_user)["user_id"]


def optional_identity(authorization: str | None = None, x_demo_user: str | None = None) -> dict | None:
    if not isinstance(authorization, str):
        authorization = None
    if not isinstance(x_demo_user, str):
        x_demo_user = None
    if not authorization and not (settings.allow_demo_auth and not settings.supabase_url and x_demo_user):
        return None
    try:
        return identify(authorization, x_demo_user)
    except HTTPException:
        return None
