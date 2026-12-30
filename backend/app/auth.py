"""Optional single-user login for the web UI (signed session cookie)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import math
import secrets
import threading
import time

from fastapi import HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import settings_store
from .db import session_scope

COOKIE = "epgagg_session"
MAX_AGE = 30 * 86400
REVOKED = "revoked_sessions"  # setting: logged-out sessions -> when their cookies run out anyway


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


_NOBODY = hash_password("nobody")


def check_login(username: str, password: str, values: dict) -> bool:
    """Whether they're the login's. A wrong username takes as long to refuse as a wrong password."""
    known = hmac.compare_digest(username.encode(), str(values.get("auth_username") or "").encode())
    right = verify_password(password, values.get("auth_password_hash") or _NOBODY)
    return known and right and bool(values.get("auth_password_hash"))


# ------------------------------------------------------------------ guessing passwords


class Guesses:
    """Wrong passwords lately. After a few from one address it has to wait. An address can be made
    up (X-Forwarded-For), so there's a limit for all of them together too: until it passes nobody
    can log in, while devices already logged in carry on."""

    WINDOW = 5 * 60
    EACH = 8
    ALL = 60

    def __init__(self):
        self.lock = threading.Lock()
        self.wrong: list[tuple[float, str]] = []

    def start(self, address: str) -> tuple[float, str]:
        """Call before checking a password: counts as wrong until `right` is called, so many at
        once can't slip through. HTTPException(429) when there have been too many."""
        now = time.monotonic()
        with self.lock:
            self.wrong = [w for w in self.wrong if now - w[0] < self.WINDOW]
            for seen, most in (([w for w in self.wrong if w[1] == address], self.EACH), (self.wrong, self.ALL)):
                if len(seen) >= most:
                    wait = max(1, math.ceil(self.WINDOW - (now - seen[-most][0])))
                    minutes = math.ceil(wait / 60)
                    raise HTTPException(429, f"Too many wrong passwords. Try again in {minutes} minute{'s' if minutes != 1 else ''}",
                                        headers={"Retry-After": str(wait)})
            guess = (now, address)
            self.wrong.append(guess)
            return guess

    def right(self, address: str) -> None:
        with self.lock:
            self.wrong = [w for w in self.wrong if w[1] != address]


guesses = Guesses()


# ------------------------------------------------------------------ sessions


def _serializer(s) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings_store.session_secret(s), salt="epgagg-session")


def _login_mark(s) -> str:
    """Changes with the username or password, which ends every session made before."""
    login = f"{settings_store.get(s, 'auth_username')}\n{settings_store.get(s, 'auth_password_hash')}"
    return hashlib.sha256(login.encode()).hexdigest()[:24]


def make_cookie(s, username: str) -> str:
    return _serializer(s).dumps({"u": username, "s": secrets.token_urlsafe(12), "k": _login_mark(s)})


def _session(s, request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        data = _serializer(s).loads(token, max_age=MAX_AGE)
    except BadSignature:
        return None
    if not isinstance(data, dict) or not data.get("s") or data.get("k") != _login_mark(s):
        return None
    return None if data["s"] in (settings_store.get(s, REVOKED) or {}) else data


def current_user(request: Request) -> str | None:
    with session_scope() as s:
        data = _session(s, request)
    return data.get("u") if data else None


def end_session(s, request: Request) -> None:
    """Log out: the cookie stops working, also a copy of it."""
    data = _session(s, request)
    if data:
        now = int(time.time())
        ended = {k: t for k, t in (settings_store.get(s, REVOKED) or {}).items() if t > now}
        settings_store.set_many(s, {REVOKED: {**ended, data["s"]: now + MAX_AGE}})


def set_cookie(s, request: Request, response, username: str) -> None:
    response.set_cookie(COOKIE, make_cookie(s, username), max_age=MAX_AGE, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https")


def allowed(request: Request) -> bool:
    """Whether the request may use the API: it's logged in, or no login is set."""
    with session_scope() as s:
        return not settings_store.get(s, "auth_enabled") or _session(s, request) is not None


def require_user(request: Request) -> None:
    """FastAPI dependency for protected API routes."""
    if not allowed(request):
        raise HTTPException(status_code=401, detail="Login required")
