"""Optional single-user login for the web UI (signed session cookie)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import settings_store
from .db import session_scope

COOKIE = "epgagg_session"
MAX_AGE = 30 * 86400


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


def _serializer() -> URLSafeTimedSerializer:
    with session_scope() as s:
        return URLSafeTimedSerializer(settings_store.session_secret(s), salt="epgagg-session")


def make_cookie(username: str) -> str:
    return _serializer().dumps({"u": username})


def current_user(request: Request) -> str | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        return _serializer().loads(token, max_age=MAX_AGE).get("u")
    except BadSignature:
        return None


def require_user(request: Request) -> None:
    """FastAPI dependency for protected API routes."""
    with session_scope() as s:
        enabled = bool(settings_store.get(s, "auth_enabled"))
    if enabled and current_user(request) is None:
        raise HTTPException(status_code=401, detail="Login required")
