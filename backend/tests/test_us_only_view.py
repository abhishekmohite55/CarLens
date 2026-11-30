"""Step 13 (docs/platform/13-us-only-view.md): only the root admin sees the India market. Pure helpers run anywhere;
the rest needs carlens_test."""
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, update

ORIGIN = {"Origin": "http://127.0.0.1:8000"}
PASSWORD = "admin password 1"


# --- pure helpers ---

def test_us_only_config_drops_the_india_keys_and_keeps_the_input():
    from app.settings_store import us_only_config
    data = {"confirm": {"year_range": 8}, "photos": {"max_size_mb": 10}, "plan": {"queries_per_part": 4},
            "models": {"photos_chain": ["a"], "photos_timeout_per_model_sec": 9, "verify_chain": ["b"]},
            "dev": {"stop_after": "locate", "stop_after_us": "", "markets_on": {"in": True, "us": True}},
            "markets": {"default": "in", "country_map": {"US": "us"}, "in": {"currency": "INR"},
                        "us": {"currency": "USD"}}}
    out = us_only_config(data)
    assert out == {"plan": {"queries_per_part": 4}, "models": {"verify_chain": ["b"]},
                   "markets": {"us": {"currency": "USD"}}}  # dev: market switches, root only
    assert data["markets"]["in"] == {"currency": "INR"} and "confirm" in data  # the input is not changed


def test_us_only_note_and_keys():
    from app.settings_store import us_only_keys, us_only_note
    assert us_only_note("auto: added markets.in.extract_mode, markets.us.miles_per_mile (defaults)") == \
        "auto: added markets.us.miles_per_mile (defaults)"
    assert us_only_note("auto: added markets.in.extract_mode (defaults)") == "auto: added settings (defaults)"
    assert us_only_note("import from config.yaml") == "import from config.yaml"
    assert us_only_keys(["confirm", "markets", "photos", "plan", "dev.stop_after_us"]) == ["markets", "plan"]


def test_hidden_nodes_are_not_streamed():
    from app.events import lines_after
    lines = ['{"seq":1,"node":"verify","type":"node_done"}', '{"seq":2,"node":"confirm","type":"node_skipped"}',
             '{"seq":3,"node":"photos","type":"node_skipped"}', '{"seq":4,"node":"pipeline","type":"run_done"}']
    fresh, ended = lines_after(lines, 0, frozenset({"confirm", "photos"}))
    assert [seq for seq, _ in fresh] == [1, 4] and ended


def test_only_the_root_admin_sees_india():
    from app.auth import SignedIn, sees_india
    assert sees_india(SignedIn(1, "r@x", "admin", "approved", 0, root=True))
    assert not sees_india(SignedIn(1, "r@x", "user", "approved", 0, root=True))  # 2FA not done yet
    assert not sees_india(SignedIn(2, "a@x", "admin", "approved", 0))


# --- carlens_test ---

def _account(db_engine, role="admin", market=None):
    from app.auth import hash_password
    from app.models import User
    email = f"{role}{uuid4().hex[:10]}@usview.test"
    with db_engine.begin() as conn:
        user_id = conn.execute(insert(User).values(email=email, password_hash=hash_password(PASSWORD), role=role,
                                                   status="approved", tokens=3, market=market,
                                                   totp_confirmed=role == "admin")
                               .returning(User.id)).scalar_one()
    return user_id, email


def _signed_in(db_engine, email, user_id, admin=True):
    """A real session; an admin's is marked 2FA-done (as after the code at /admin)."""
    from app.main import app
    from app.models import Session
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers=ORIGIN).status_code == 200
    if admin:
        with db_engine.begin() as conn:
            conn.execute(update(Session).where(Session.user_id == user_id).values(admin_verified=True))
    return client


@pytest.fixture
def other_admin(db_engine):
    """An admin who is not the root (e.g. the client's demo account)."""
    user_id, email = _account(db_engine)
    return _signed_in(db_engine, email, user_id), user_id


def _run(market, user_id=None):
    from app.run_index import create_run_row
    return create_run_row(sha256=uuid4().hex * 2, original_filename=f"{market}.mp4", size_bytes=1, duration_sec=1.0,
                          market=market, user_id=user_id)


def test_other_admin_sees_us_runs_only(db_engine, other_admin):
    client, admin_id = other_admin
    india, us, mine = _run("in"), _run("us"), _run("in", admin_id)
    listed = {r["run_id"] for r in client.get("/api/runs").json()["runs"]}
    assert us in listed and mine in listed and india not in listed
    admin_runs = client.get("/api/admin/runs?market=in").json()["runs"]  # the switch is ignored
    assert admin_runs and all(r["market"] == "us" for r in admin_runs)
    assert client.get(f"/api/admin/runs/{india}").status_code == 404
    assert client.get(f"/api/admin/runs/{us}").status_code == 200
    assert client.delete(f"/api/admin/runs/{india}", headers=ORIGIN).status_code == 404


def test_other_admin_and_users_are_us(db_engine, other_admin):
    client, _ = other_admin
    cfg = client.get("/api/config?market=in").json()
    assert cfg["market"] == "us" and set(cfg["markets_on"]) == {"us"}
    assert not {n["id"] for n in cfg["nodes"]} & {"confirm", "photos"}
    user_id, email = _account(db_engine, role="user")
    user = _signed_in(db_engine, email, user_id, admin=False)
    assert user.get("/api/config?market=in").json()["market"] == "us"
    pinned_id, pinned_email = _account(db_engine, role="user", market="in")  # the root pinned this user to India
    assert _signed_in(db_engine, pinned_email, pinned_id, admin=False).get("/api/config").json()["market"] == "in"


def test_other_admin_sees_the_root_as_a_normal_admin(db_engine, other_admin, monkeypatch):
    client, _ = other_admin
    _, root_email = _account(db_engine)
    monkeypatch.setenv("ROOT_ADMIN_EMAIL", root_email)
    row = next(u for u in client.get("/api/admin/users").json()["users"] if u["email"] == root_email)
    assert row["root"] is False and row["role"] == "admin"
    error = client.post(f"/api/admin/users/{row['id']}/reject", headers=ORIGIN).json()["error"]
    assert error["code"] == "admin_account" and "root" not in error["message"].lower()
    error = client.post("/api/admin/config/import", headers=ORIGIN).json()["error"]
    assert "root" not in error["message"].lower()


def test_other_admin_lists_hide_india(db_engine, other_admin):
    client, _ = other_admin
    _, india_email = _account(db_engine, role="user", market="in")
    new_id, new_email = _account(db_engine, role="user")  # no pin, no run yet: shown
    emails = {u["email"] for u in client.get("/api/admin/users?market=in").json()["users"]}
    assert new_email in emails and india_email not in emails
    assert client.patch(f"/api/admin/users/{new_id}/market", json={"market": "in"}, headers=ORIGIN).status_code == 403
    assert client.patch(f"/api/admin/users/{new_id}/market", json={"market": "us"}, headers=ORIGIN).status_code == 200
    assert all(e["market"] in (None, "us") for e in client.get("/api/admin/audit").json()["entries"])
    assert client.get("/api/admin/dashboard?market=in").json()["problems"] == []


def test_other_admin_tables_hide_india(other_admin):
    client, _ = other_admin
    tables = {t["name"]: t for t in client.get("/api/admin/tables?market=in").json()["tables"]}
    assert not {"states", "rto_codes", "photo_results", "prices", "price_figures", "search_results",
                "config_versions", "audit_log"} & set(tables)
    assert "plate" not in tables["verify_vehicle"]["columns"] and "market" not in tables["runs"]["columns"]
    assert client.get("/api/admin/tables/rto_codes").status_code == 404
    page = client.get("/api/admin/tables/runs").json()
    assert "market" not in page["columns"] and all("market" not in row for row in page["rows"])
    assert client.get("/api/admin/tables/runs", params={"sort": "market"}).status_code == 400


def test_other_admin_reads_us_config_and_prompts_only(other_admin):
    client, _ = other_admin
    cfg = client.get("/api/admin/config").json()
    assert cfg["read_only"] and "in" not in cfg["data"]["markets"] and not {"confirm", "dev"} & set(cfg["data"])
    assert not {"allowed_origins", "client_ip_header", "root_admin_email"} & set(cfg["data"]["auth"])
    assert "server" not in cfg
    assert cfg["options"]["markets"] == ["us"]
    assert client.put("/api/admin/config", json={"data": cfg["data"]}, headers=ORIGIN).status_code == 403
    assert client.post("/api/admin/config/import", headers=ORIGIN).status_code == 403
    prompts = client.get("/api/admin/prompts?market=in").json()
    assert prompts["read_only"] and {p["market"] for p in prompts["prompts"]} == {"us"}
    assert client.get("/api/admin/prompts/verify.system.md?market=in").json()["market"] == "us"
    assert client.put("/api/admin/prompts/verify.system.md?market=us", json={"text": "x"},
                      headers=ORIGIN).status_code == 403


def test_inspector_and_docs_are_root_only(other_admin):
    client, _ = other_admin
    assert client.get("/inspector", follow_redirects=False).headers["location"] == "/admin"
    assert client.get("/docs").status_code == 403 and client.get("/openapi.json").status_code == 403


def test_us_run_never_shows_confirm_or_photos(db_engine):
    from datetime import datetime, timezone
    from app import admin_data, graph
    from app.models import NodeRun
    us = _run("us")
    now = datetime.now(timezone.utc)
    with db_engine.begin() as conn:  # an older US run: "skipped" rows from before step 13
        for node in ("verify", "confirm", "photos"):
            conn.execute(insert(NodeRun).values(run_id=us, node=node, status="skipped", started_at=now, finished_at=now))
    assert [s["node"] for s in admin_data.run_steps(us)] == ["verify"]
    called = []
    state = graph._step("photos", called.append)({"run_id": us})
    assert state["photos_status"] == "skipped" and called == []  # skipped silently: no event, no node call
