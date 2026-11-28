"""Step 12 (docs/platform/12-admin-accounts.md): root admin manages admins; welcome password → authenticator (QR)
→ code at /admin. Needs the carlens_test database."""
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent.parent))

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

ORIGIN = {"Origin": "http://127.0.0.1:8000"}
PASSWORD = "admin password 1"


def _admin(db_engine, email, confirmed=True):
    from app.auth import hash_password
    from app.models import User
    secret = pyotp.random_base32()
    with db_engine.begin() as conn:
        uid = conn.execute(insert(User).values(email=email, password_hash=hash_password(PASSWORD), role="admin",
                                               status="approved", tokens=0, totp_secret=secret,
                                               totp_confirmed=confirmed).returning(User.id)).scalar_one()
    return uid, secret


def _signed_in_admin(email, secret):
    from app.main import app
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers=ORIGIN).status_code == 200
    r = client.post("/api/auth/admin/verify", json={"code": pyotp.TOTP(secret).now()}, headers=ORIGIN)
    assert r.json()["role"] == "admin", r.json()
    return client


@pytest.fixture
def root(db_engine, monkeypatch):
    email = f"root{uuid4().hex[:8]}@admins.test"
    monkeypatch.setenv("ROOT_ADMIN_EMAIL", email)
    uid, secret = _admin(db_engine, email)
    client = _signed_in_admin(email, secret)
    assert client.get("/api/auth/me").json()["root"] is True
    return client, uid


def test_root_creates_admin_who_sets_password_then_authenticator(root, db_engine):
    from app.main import app
    client, _ = root
    email = f"new{uuid4().hex[:8]}@admins.test"
    assert client.post("/api/admin/admins", json={"email": email, "password": "welcome password 1"},
                       headers=ORIGIN).status_code == 200

    new = TestClient(app)
    me = new.post("/api/auth/login", json={"email": email, "password": "welcome password 1"}, headers=ORIGIN).json()
    assert me["must_change_password"] is True and me["totp_set"] is False and me["role"] == "user"
    assert new.post("/api/auth/totp/setup", headers=ORIGIN).json()["error"]["code"] == "password_change_required"
    assert new.post("/api/auth/password", json={"password": "my own password 1"}, headers=ORIGIN).json()[
        "must_change_password"] is False
    setup = new.post("/api/auth/totp/setup", headers=ORIGIN).json()
    assert setup["qr"].startswith("data:image/svg+xml") and setup["uri"].startswith("otpauth://totp/")
    assert new.post("/api/auth/admin/verify", json={"code": "123456"}, headers=ORIGIN).json()["error"][
        "code"] == "totp_setup_required"
    me = new.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(setup["secret"]).now()}, headers=ORIGIN).json()
    assert me["role"] == "admin" and me["totp_set"] is True and me["root"] is False
    assert new.post("/api/admin/admins", json={"email": "x@y.com", "password": "p" * 12},
                    headers=ORIGIN).json()["error"]["code"] == "root_only"  # only the root manages admins


def test_root_fixes_email_resets_and_removes_admins(root, db_engine):
    from app.models import User
    client, root_id = root
    uid, _ = _admin(db_engine, f"typo{uuid4().hex[:8]}@email.com")
    fixed = f"fixed{uuid4().hex[:8]}@gmail.com"
    assert client.patch(f"/api/admin/users/{uid}/email", json={"email": fixed}, headers=ORIGIN).status_code == 200
    assert client.post(f"/api/admin/users/{uid}/reset-authenticator", headers=ORIGIN).status_code == 200
    assert client.post(f"/api/admin/users/{uid}/password", json={"password": "another one 12"},
                       headers=ORIGIN).status_code == 200
    with db_engine.connect() as conn:
        row = conn.execute(select(User).where(User.id == uid)).first()
    assert row.email == fixed and row.totp_secret is None and not row.totp_confirmed and row.must_change_password
    assert client.post(f"/api/admin/users/{uid}/remove-admin", headers=ORIGIN).status_code == 200
    assert client.post(f"/api/admin/users/{uid}/make-admin", headers=ORIGIN).status_code == 200
    assert client.delete(f"/api/admin/users/{uid}", headers=ORIGIN).status_code == 200  # no runs: deleted
    assert client.delete(f"/api/admin/users/{root_id}", headers=ORIGIN).json()["error"]["code"] == "root_account"
