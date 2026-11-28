"""Sign-in routes (platform step 5, docs/platform/05-login.md §6, §7.1).
5.1: admin sign-in (password + authenticator code). 5.2: user sign-up (password) and Google sign-in.
Step 12 (docs/platform/12-admin-accounts.md): everyone signs in the same way (password or Google); an admin account
becomes an admin in that session after the 6-digit code (/api/auth/admin/verify), first setting its own password
(welcome password) and its authenticator (QR) when needed.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pyotp
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import update

from .auth import AuthError, SignedIn, check_origin, code_matches, end_session, google_client_id, \
    hash_password, password_matches, require_admin_account, require_user, start_session, verify_google_token, \
    verify_session
from .db import require_engine
from .models import User
from .auth import effective_role
from .config import client_ip_header, get_config, root_admin_email
from .users import MIN_PASSWORD, create_user, find_google_user, find_user, is_locked, link_google, \
    looks_like_email, record_failed_login, record_login, signup_allowed, signups_last_hour

router = APIRouter()
_WRONG = "Wrong email, password or code."


class LoginBody(BaseModel):
    email: str
    password: str
    code: str | None = None


class SignupBody(BaseModel):
    email: str
    password: str


class GoogleBody(BaseModel):
    credential: str  # the ID token from Google's button


class CodeBody(BaseModel):
    code: str


class NewPasswordBody(BaseModel):
    password: str


def _me(user) -> dict:
    """role: "admin" only after the 2FA code in this session (step 12); the other keys drive the /admin gate.
    user: the SignedIn of the request, or a users row right after sign-in (a new session: code not entered)."""
    if not isinstance(user, SignedIn):  # a users row: the session just started, so not verified
        account = user.role == "admin"
        user = SignedIn(user.id, user.email, effective_role(user.role, False), user.status, user.tokens, user.market,
                        admin_account=account, totp_set=bool(user.totp_confirmed),
                        must_change_password=bool(user.must_change_password),
                        root=account and user.email.lower() == root_admin_email())
    out = {"email": user.email, "role": user.role, "status": user.status, "tokens": user.tokens}
    if user.admin_account:
        out.update({"admin_account": True, "admin_verified": user.admin_verified, "totp_set": user.totp_set,
                    "must_change_password": user.must_change_password, "root": user.root})
    return out


def _me_now(request: Request) -> dict:
    from .auth import signed_in_user  # the session as it is now (after a change in this request)
    return _me(signed_in_user(request))


def client_ip(header_value: str | None, peer: str | None) -> str:
    """The visitor's address: the header's value when one is configured and sent, else the direct peer."""
    if header_value and header_value.strip():
        return header_value.split(",")[0].strip()
    return peer or "unknown"


def _client_ip(request: Request) -> str:
    # On AWS, CloudFront → Caddy → nginx hide the visitor; a CloudFront Function puts the address in a header,
    # named by auth.client_ip_header (step 8.2). Trusted because Caddy only accepts requests from CloudFront.
    name = client_ip_header()  # CLIENT_IP_HEADER (Parameter Store) wins over the config (owner 28 Nov)
    return client_ip(request.headers.get(name) if name else None, request.client.host if request.client else None)


def _check_signup_limit(ip: str) -> None:
    if not signup_allowed(signups_last_hour(ip), get_config().auth.max_signups_per_hour):
        raise AuthError(429, "signup_limit", "Too many new accounts from this network. Try again in an hour.")


@router.post("/api/auth/login", dependencies=[Depends(check_origin)])
def api_login(body: LoginBody, response: Response):
    cfg = get_config().auth
    user = find_user(body.email)
    if user is not None and is_locked(user.locked_until, datetime.now(timezone.utc)):
        raise AuthError(429, "locked", f"Too many wrong tries. Wait up to {cfg.lockout_minutes} minutes.")
    if not password_matches(user.password_hash if user else None, body.password) or user is None:
        if user is not None:
            record_failed_login(user.id, user.failed_logins, cfg.max_failed_logins, cfg.lockout_minutes)
        raise AuthError(401, "wrong_login", _WRONG)
    # Step 12: no code here, also for an admin account; /admin asks it (/api/auth/admin/verify) once per session.
    record_login(user.id)
    start_session(response, user.id)
    return _me(user)


@router.post("/api/auth/signup", dependencies=[Depends(check_origin)])
def api_signup(body: SignupBody, request: Request, response: Response):
    """Sign-up = access request: a pending user, signed in at once so the page can show the status."""
    if not looks_like_email(body.email):
        raise AuthError(400, "bad_email", "Enter a valid email address.")
    if len(body.password) < MIN_PASSWORD:
        raise AuthError(400, "short_password", f"Use at least {MIN_PASSWORD} characters.")
    if find_user(body.email) is not None:
        raise AuthError(409, "email_taken", "This email already has an account. Sign in instead.")
    ip = _client_ip(request)
    _check_signup_limit(ip)
    user_id = create_user(body.email, ip, password_hash=hash_password(body.password))
    start_session(response, user_id)
    return _me(find_user(body.email))


@router.post("/api/auth/google", dependencies=[Depends(check_origin)])
def api_google(body: GoogleBody, request: Request, response: Response):
    """Google sign-in: Google proves the email; our rows decide everything else (pending, tokens, ...)."""
    try:
        claims = verify_google_token(body.credential)
    except ValueError:
        raise AuthError(401, "bad_google_token", "Google sign-in failed. Try again.")
    if not claims.get("email_verified") or not claims.get("email"):
        raise AuthError(401, "bad_google_token", "Google did not confirm this email.")
    sub, email = claims["sub"], claims["email"]

    user = find_google_user(sub) or find_user(email)
    # Step 12: admins sign in with Google too; their admin rights wait for the 2FA code at /admin.
    if user is None:
        ip = _client_ip(request)
        _check_signup_limit(ip)
        create_user(email, ip, google_sub=sub)
    elif user.google_sub is None:
        link_google(user.id, sub)  # same email signed up with a password before: one account
    user = find_google_user(sub)
    record_login(user.id)
    start_session(response, user.id)
    return _me(user)


@router.post("/api/auth/logout", dependencies=[Depends(check_origin)])
def api_logout(request: Request, response: Response):
    end_session(request, response)
    return {"ok": True}


@router.get("/api/auth/google-client-id")
def api_google_client_id():
    """Public: the app's Google button needs it before anyone is signed in (empty = Google not set up)."""
    return {"client_id": google_client_id()}


@router.get("/api/auth/me")
def api_me(user: SignedIn = Depends(require_user)):
    return _me(user)


# --- Step 12: the /admin gate (welcome password → authenticator setup → 6-digit code) ---

def _check_code(user: SignedIn, secret: str | None, code: str) -> None:
    """Wrong codes count towards the sign-in lockout (4 tries / 15 min)."""
    cfg = get_config().auth
    row = find_user(user.email)
    if is_locked(row.locked_until, datetime.now(timezone.utc)):
        raise AuthError(429, "locked", f"Too many wrong tries. Wait up to {cfg.lockout_minutes} minutes.")
    if not code_matches(secret, code):
        record_failed_login(row.id, row.failed_logins, cfg.max_failed_logins, cfg.lockout_minutes)
        raise AuthError(401, "wrong_code", "That code is not right. Check the authenticator app and try again.")


def _ready_for_code(user: SignedIn) -> None:
    if user.must_change_password:
        raise AuthError(409, "password_change_required", "Choose your own password first.")


@router.post("/api/auth/password", dependencies=[Depends(check_origin)])
def api_new_password(body: NewPasswordBody, request: Request, user: SignedIn = Depends(require_admin_account)):
    """Step 12: an admin replaces the welcome password the root admin gave them."""
    if not user.must_change_password:
        raise AuthError(409, "no_change_needed", "Your password is already your own.")
    if len(body.password) < MIN_PASSWORD:
        raise AuthError(400, "short_password", f"Use at least {MIN_PASSWORD} characters.")
    with require_engine().begin() as conn:
        conn.execute(update(User).where(User.id == user.id).values(
            password_hash=hash_password(body.password), must_change_password=False))
    return _me_now(request)


@router.post("/api/auth/totp/setup", dependencies=[Depends(check_origin)])
def api_totp_setup(user: SignedIn = Depends(require_admin_account)):
    """Step 12: a new authenticator key (kept until confirmed) + its QR code for the phone."""
    import segno  # only needed here

    _ready_for_code(user)
    if user.totp_set:
        raise AuthError(409, "totp_already_set", "Your authenticator is already set up. Enter its code.")
    secret = pyotp.random_base32()
    with require_engine().begin() as conn:
        conn.execute(update(User).where(User.id == user.id).values(totp_secret=secret, totp_confirmed=False))
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="CarLens")
    return {"secret": secret, "uri": uri, "qr": segno.make(uri, error="m").svg_data_uri(scale=6, border=2)}


@router.post("/api/auth/totp/confirm", dependencies=[Depends(check_origin)])
def api_totp_confirm(body: CodeBody, request: Request, user: SignedIn = Depends(require_admin_account)):
    """Step 12: the first code from the new key: the key is kept and this session becomes admin."""
    _ready_for_code(user)
    if user.totp_set:
        raise AuthError(409, "totp_already_set", "Your authenticator is already set up. Enter its code.")
    _check_code(user, find_user(user.email).totp_secret, body.code)
    with require_engine().begin() as conn:
        conn.execute(update(User).where(User.id == user.id).values(totp_confirmed=True, failed_logins=0))
    verify_session(request)
    return _me_now(request)


@router.post("/api/auth/admin/verify", dependencies=[Depends(check_origin)])
def api_admin_verify(body: CodeBody, request: Request, user: SignedIn = Depends(require_admin_account)):
    """Step 12: the 6-digit code, once per session: from now on this session is an admin."""
    _ready_for_code(user)
    if not user.totp_set:
        raise AuthError(409, "totp_setup_required", "Set up your authenticator app first.")
    _check_code(user, find_user(user.email).totp_secret, body.code)
    with require_engine().begin() as conn:
        conn.execute(update(User).where(User.id == user.id).values(failed_logins=0))
    verify_session(request)
    return _me_now(request)
