"""Sign-in plumbing (platform step 5, docs/platform/05-login.md): password hashing, authenticator codes,
sessions in the database, the session cookie, the Origin check and the route guards.

Pure helpers take plain values; only the guards and session functions touch the request or the database.
"""
from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request, Response
from sqlalchemy import delete, insert, select, update

from .config import allowed_origins, get_config, root_admin_email
from .db import require_engine
from .models import Session, User

COOKIE = "carlens_session"
_hasher = PasswordHasher()
# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not-a-real-password")
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# Pages that depend on who is signed in: the browser must ask the server every time (no cached copy).
NO_STORE = {"Cache-Control": "no-store"}


class AuthError(Exception):
    """Answered as {"error": {"code", "message"}} like the other API errors (handler in main.py)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class SignedIn:
    id: int
    email: str
    role: str
    status: str
    tokens: int
    market: str | None = None  # stage M0: the admin's pin on this user (in / us); empty = by location
    # Step 12 (docs/platform/12-admin-accounts.md): `role` is "admin" only in a session where the 2FA code was entered;
    # before that an admin account acts as a normal user. admin_account = the stored role is admin.
    admin_account: bool = False
    admin_verified: bool = False
    totp_set: bool = False
    must_change_password: bool = False
    root: bool = False


# --- pure helpers ---

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(password_hash: str | None, password: str) -> bool:
    """argon2 check; a missing hash still costs one check (same timing as a wrong password)."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def code_matches(totp_secret: str | None, code: str | None) -> bool:
    """6-digit authenticator code; the code before and after the current 30 s window is also accepted (phone clock drift)."""
    if not totp_secret or not code:
        return False
    return pyotp.TOTP(totp_secret).verify(code.strip(), valid_window=1)


def key_hash(key: str) -> str:
    """Only this hash of the cookie value is stored, so a database leak gives no usable sessions."""
    return hashlib.sha256(key.encode()).hexdigest()


def origin_allowed(origin: str | None, referer: str | None, allowed: list[str]) -> bool:
    """CSRF check for changing requests: the Origin header (or, if absent, the Referer's origin) must be ours."""
    if not origin and referer:
        parts = urlsplit(referer)
        origin = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None
    if not origin:
        return False
    return origin.rstrip("/") in {a.rstrip("/") for a in allowed}


def google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def verify_google_token(credential: str) -> dict:
    """Checks the ID token from Google's button (signature, audience = our client ID, expiry) and returns its
    claims (sub, email, email_verified, ...). Raises ValueError when the token is not valid."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    client_id = google_client_id()
    if not client_id:
        raise ValueError("GOOGLE_CLIENT_ID is not set in .env")
    return id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)


# --- sessions ---

def start_session(response: Response, user_id: int) -> None:
    """New session row + cookie. The cookie value is random; only its hash goes to the database."""
    cfg = get_config().auth
    key = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with require_engine().begin() as conn:
        conn.execute(delete(Session).where(Session.user_id == user_id, Session.expires_at <= now))
        conn.execute(insert(Session).values(key_hash=key_hash(key), user_id=user_id,
                                            expires_at=now + timedelta(hours=cfg.session_hours)))
    response.set_cookie(COOKIE, key, max_age=cfg.session_hours * 3600, httponly=True, secure=cfg.cookie_secure,
                        samesite="lax", path="/")


def end_session(request: Request, response: Response) -> None:
    key = request.cookies.get(COOKIE)
    if key:
        with require_engine().begin() as conn:
            conn.execute(delete(Session).where(Session.key_hash == key_hash(key)))
    response.delete_cookie(COOKIE, path="/")


def effective_role(stored_role: str, admin_verified: bool) -> str:
    """Step 12: an admin account is an admin only in a session where the 2FA code was entered."""
    return "admin" if stored_role == "admin" and admin_verified else ("user" if stored_role == "admin" else stored_role)


def signed_in_user(request: Request) -> SignedIn | None:
    """The user behind the session cookie, or None (no cookie, unknown or expired session)."""
    key = request.cookies.get(COOKIE)
    if not key:
        return None
    now = datetime.now(timezone.utc)
    with require_engine().begin() as conn:
        row = conn.execute(
            select(User.id, User.email, User.role, User.status, User.tokens, User.market, Session.expires_at,
                   Session.admin_verified, User.totp_confirmed, User.must_change_password)
            .join(Session, Session.user_id == User.id).where(Session.key_hash == key_hash(key))).first()
        if row is None:
            return None
        if row.expires_at <= now:
            conn.execute(delete(Session).where(Session.key_hash == key_hash(key)))
            return None
    account = row.role == "admin"
    return SignedIn(row.id, row.email, effective_role(row.role, bool(row.admin_verified)), row.status, row.tokens,
                    row.market, admin_account=account, admin_verified=account and bool(row.admin_verified),
                    totp_set=bool(row.totp_confirmed), must_change_password=bool(row.must_change_password),
                    root=account and row.email.lower() == root_admin_email())


def sees_india(user: SignedIn) -> bool:
    """Step 13 (docs/platform/13-us-only-view.md): only the root admin, 2FA done, sees the India market anywhere
    (market switch, India runs, tables, config, prompts, inspector). Everyone else sees a US-only product."""
    return user.root and user.role == "admin"


def verify_session(request: Request) -> None:
    """Step 12: the 2FA code was entered: this session's admin account is an admin from now on."""
    key = request.cookies.get(COOKIE)
    if key:
        with require_engine().begin() as conn:
            conn.execute(update(Session).where(Session.key_hash == key_hash(key)).values(admin_verified=True))


# --- route guards (FastAPI dependencies) ---

def check_origin(request: Request) -> None:
    if request.method in _UNSAFE and not origin_allowed(
            request.headers.get("origin"), request.headers.get("referer"), allowed_origins()):  # + Parameter Store
        raise AuthError(403, "bad_origin", "Request from an unknown site.")


def require_user(request: Request) -> SignedIn:
    check_origin(request)
    user = signed_in_user(request)
    if user is None:
        raise AuthError(401, "not_signed_in", "Please sign in.")
    return user


def require_approved(request: Request) -> SignedIn:
    """Signed in and approved by the owner (the admin is approved too)."""
    user = require_user(request)
    if user.status != "approved":
        raise AuthError(403, "not_approved", "Your access request is waiting for approval.")
    return user


def require_admin(request: Request) -> SignedIn:
    user = require_user(request)
    if user.role != "admin":
        raise AuthError(403, "admin_only", "Only the admin can use this.")
    return user


def require_admin_account(request: Request) -> SignedIn:
    """Step 12: an admin account, code not entered yet (password change, authenticator setup, code check)."""
    user = require_user(request)
    if not user.admin_account:
        raise AuthError(403, "admin_only", "Only the admin can use this.")
    return user


def require_root(request: Request) -> SignedIn:
    """Step 12: the root admin (ROOT_ADMIN_EMAIL), 2FA done. Step 13: also the inspector, API docs and every
    config / prompt change. The message never names the root (other admins must not learn of it)."""
    user = require_admin(request)
    if not sees_india(user):
        raise AuthError(403, "root_only", "This is not available for your account.")
    return user
