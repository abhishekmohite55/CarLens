"""/api/admin/* (platform step 6, docs/platform/06-admin.md §6). Admin only; every change is audited."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import admin_data, health, settings_store
from .auth import AuthError, SignedIn, require_admin, require_root, sees_india
from .config import get_config
from .graph import ORDER, forget_run
from .market import MARKETS, US_NODES, checked_market
from .run_index import is_run_id
from .runs import run_dir

router = APIRouter(prefix="/api/admin")


class TokensBody(BaseModel):
    set: int | None = None  # exact number
    add: int | None = None  # or a change (negative removes)


class PasswordBody(BaseModel):
    password: str


class MarketBody(BaseModel):
    market: str | None = None  # in / us; empty = by location


def _one_market(market: str | None) -> str:
    """Prompt routes work on one market's prompts: in (default, as before stage M0) or us."""
    if market in (None, ""):
        return "in"
    if market not in MARKETS:
        raise HTTPException(400, detail=f"market must be one of {', '.join(MARKETS)}")
    return market


# Stage M0: every list takes ?market=all|in|us (the admin header switch); empty / all = every market.
# Step 13 (docs/platform/13-us-only-view.md): only the root admin has the switch; every other admin sees US only
# (us_view): no India run, user, audit row, table, column, setting or prompt.

def _us_view(admin: SignedIn) -> bool:
    return not sees_india(admin)


def _market(admin: SignedIn, market: str | None) -> str | None:
    return checked_market(market) if sees_india(admin) else "us"


@router.get("/users")
def users(status: str | None = None, market: str | None = None, admin: SignedIn = Depends(require_admin)):
    return {"users": admin_data.list_users(status, _market(admin, market), us_view=_us_view(admin))}


@router.patch("/users/{user_id}/market")
def user_market(user_id: int, body: MarketBody, admin: SignedIn = Depends(require_admin)):
    if _us_view(admin) and body.market not in (None, "", "us"):  # step 13: only the root pins a user to India
        raise AuthError(403, "root_only", "This is not available for your account.")
    admin_data.set_market(admin.id, user_id, body.market or None)
    return {"market": body.market or None}


@router.post("/users/{user_id}/approve")
def approve(user_id: int, admin: SignedIn = Depends(require_admin)):
    admin_data.approve_user(admin.id, user_id)
    return {"ok": True}


@router.post("/users/{user_id}/reject")
def reject(user_id: int, admin: SignedIn = Depends(require_admin)):
    admin_data.reject_user(admin.id, user_id)
    return {"ok": True}


@router.patch("/users/{user_id}/tokens")
def tokens(user_id: int, body: TokensBody, admin: SignedIn = Depends(require_admin)):
    return {"tokens": admin_data.change_tokens(admin.id, user_id, body.set, body.add)}


@router.post("/users/{user_id}/password")
def password(user_id: int, body: PasswordBody, admin: SignedIn = Depends(require_admin)):
    admin_data.reset_password(admin.id, user_id, body.password, allow_admin=admin.root)  # admins: root only
    return {"ok": True}


@router.post("/users/{user_id}/signout")
def signout(user_id: int, admin: SignedIn = Depends(require_admin)):
    admin_data.sign_out_user(admin.id, user_id)
    return {"ok": True}


@router.delete("/users/{user_id}")
def remove_user(user_id: int, admin: SignedIn = Depends(require_admin)):
    admin_data.delete_user(admin.id, user_id, allow_admin=admin.root)  # admins: root only (step 12)
    return {"ok": True}


# --- step 12: admin accounts, root admin only (docs/platform/12-admin-accounts.md) ---

class NewAdminBody(BaseModel):
    email: str
    password: str


class EmailBody(BaseModel):
    email: str


@router.post("/admins")
def new_admin(body: NewAdminBody, root: SignedIn = Depends(require_root)):
    return {"id": admin_data.create_admin(root.id, body.email, body.password)}


@router.post("/users/{user_id}/make-admin")
def make_admin(user_id: int, root: SignedIn = Depends(require_root)):
    admin_data.make_admin(root.id, user_id)
    return {"ok": True}


@router.post("/users/{user_id}/remove-admin")
def remove_admin(user_id: int, root: SignedIn = Depends(require_root)):
    admin_data.remove_admin(root.id, user_id)
    return {"ok": True}


@router.patch("/users/{user_id}/email")
def change_email(user_id: int, body: EmailBody, root: SignedIn = Depends(require_root)):
    admin_data.change_email(root.id, user_id, body.email)
    return {"ok": True}


@router.post("/users/{user_id}/reset-authenticator")
def reset_authenticator(user_id: int, root: SignedIn = Depends(require_root)):
    admin_data.reset_authenticator(root.id, user_id)
    return {"ok": True}


@router.get("/runs")
def runs(status: str | None = None, market: str | None = None, admin: SignedIn = Depends(require_admin)):
    return {"runs": admin_data.list_runs(status, market=_market(admin, market))}


def _checked_run_id(run_id: str) -> str:
    """Hardening S14: only real run ids reach the database, the run folder and S3."""
    if not is_run_id(run_id):
        raise HTTPException(404, detail="Run not found.")
    return run_id


@router.get("/runs/{run_id}")
def run_detail(run_id: str = Depends(_checked_run_id), admin: SignedIn = Depends(require_admin)):
    return {"run_id": run_id, "steps": admin_data.run_steps(run_id, us_view=_us_view(admin))}


@router.post("/runs/{run_id}/fail")
def fail_run(run_id: str = Depends(_checked_run_id), admin: SignedIn = Depends(require_admin)):
    admin_data.run_in_view(run_id, _us_view(admin))
    admin_data.mark_run_failed(admin.id, run_id)
    return {"ok": True}


@router.delete("/runs/{run_id}")
def remove_run(run_id: str = Depends(_checked_run_id), admin: SignedIn = Depends(require_admin)):
    admin_data.run_in_view(run_id, _us_view(admin))
    admin_data.delete_run(admin.id, run_id, run_dir(run_id), forget_run)
    return {"ok": True}


@router.get("/audit")
def audit(action: str | None = None, market: str | None = None, admin: SignedIn = Depends(require_admin)):
    return {"entries": admin_data.list_audit(action, market=_market(admin, market), us_view=_us_view(admin))}


# --- config and prompts (stage 6.3): versions in the database; a save applies to runs that start from now ---
# Step 13: other admins read the US part only; every change (save, rollback, import) is the root admin's.

class ConfigBody(BaseModel):
    data: dict[str, Any]
    note: str | None = None


class PromptBody(BaseModel):
    text: str
    note: str | None = None


def _shown_version(version: dict, admin: SignedIn) -> dict:
    """Step 13: another admin sees the version without the India settings, and read-only."""
    if sees_india(admin):
        return {**version, "read_only": False}
    return {**version, "data": settings_store.us_only_config(version.get("data")),
            "note": settings_store.us_only_note(version.get("note")), "read_only": True}


@router.get("/config")
def config(admin: SignedIn = Depends(require_admin)):
    india = sees_india(admin)
    return {**_shown_version(settings_store.get_config_version(), admin),
            "options": {"stop_after": ORDER if india else [], "stop_after_us": list(US_NODES),
                        "markets": list(MARKETS) if india else ["us"], "providers": list(settings_store.PROVIDERS)}}


@router.get("/config/versions")
def config_versions(admin: SignedIn = Depends(require_admin)):
    versions = settings_store.list_config_versions()
    if not sees_india(admin):
        versions = [{**v, "note": settings_store.us_only_note(v.get("note"))} for v in versions]
    return {"versions": versions}


@router.get("/config/versions/{version_id}")
def config_version(version_id: int, admin: SignedIn = Depends(require_admin)):
    return _shown_version(settings_store.get_config_version(version_id), admin)


@router.put("/config")
def save_config(body: ConfigBody, admin: SignedIn = Depends(require_root)):
    return {"version": settings_store.save_config(admin.id, body.data, body.note, ORDER)}


@router.post("/config/rollback/{version_id}")
def rollback_config(version_id: int, admin: SignedIn = Depends(require_root)):
    return {"version": settings_store.rollback_config(admin.id, version_id, ORDER)}


@router.post("/config/import")
def import_config(admin: SignedIn = Depends(require_root)):
    return {"version": settings_store.import_config(admin.id, ORDER)}


def _prompt_market(admin: SignedIn, market: str | None) -> str:
    """One market's prompts: the root admin chooses (in by default); another admin always us (step 13)."""
    return _one_market(market) if sees_india(admin) else "us"


@router.get("/prompts")
def prompts(market: str | None = None, admin: SignedIn = Depends(require_admin)):
    found = settings_store.list_prompts(_market(admin, market))
    return {"prompts": found, "read_only": not sees_india(admin)}


@router.post("/prompts/import-all")
def import_all_prompts(market: str | None = None, admin: SignedIn = Depends(require_root)):
    """Owner 28 Nov: every prompt file of the market (or all markets); only changed files get a new version."""
    results = settings_store.import_all_prompts(admin.id, checked_market(market))
    return {"results": results, "changed": sum(1 for r in results if r["changed"])}


@router.get("/prompts/{name}")
def prompt(name: str, version: int | None = None, market: str | None = None,
           admin: SignedIn = Depends(require_admin)):
    return {**settings_store.get_prompt(name, version, _prompt_market(admin, market)), "read_only": not sees_india(admin)}


@router.put("/prompts/{name}")
def save_prompt(name: str, body: PromptBody, market: str | None = None, admin: SignedIn = Depends(require_root)):
    m = _one_market(market)
    version_id = settings_store.save_prompt(admin.id, name, body.text, body.note, market=m)
    return {"version": settings_store.prompt_number(name, version_id, m)}


@router.post("/prompts/{name}/rollback/{version_id}")
def rollback_prompt(name: str, version_id: int, market: str | None = None,
                    admin: SignedIn = Depends(require_root)):
    m = _one_market(market)
    new_id = settings_store.rollback_prompt(admin.id, name, version_id, m)
    return {"version": settings_store.prompt_number(name, new_id, m)}


@router.post("/prompts/{name}/import")
def import_prompt(name: str, market: str | None = None, admin: SignedIn = Depends(require_root)):
    m = _one_market(market)
    result = settings_store.import_prompt_file(admin.id, name, m)  # owner 28 Nov: no new version when unchanged
    return {"version": settings_store.prompt_number(name, result["id"], m), "changed": result["changed"]}


# --- dashboard and tables (stage 6.4) ---

@router.get("/health")
def admin_health(admin: SignedIn = Depends(require_admin)):
    """Step 9.3: every problem in plain words (red banner in the admin app)."""
    return health.check(detail=True)


@router.get("/dashboard")
def dashboard(days: int = 30, market: str | None = None, admin: SignedIn = Depends(require_admin)):
    up = get_config().upload
    return admin_data.dashboard(days, up.repeat_window_min, up.repeat_warn_count, _market(admin, market),
                                us_view=_us_view(admin))


@router.get("/tables")
def tables(market: str | None = None, admin: SignedIn = Depends(require_admin)):
    return {"tables": admin_data.list_tables(_market(admin, market), us_view=_us_view(admin))}


@router.get("/tables/{name}")
def table(name: str, page: int = 1, sort: str | None = None, desc: bool = True, search: str | None = None,
          column: str | None = None, value: str | None = None, market: str | None = None,
          admin: SignedIn = Depends(require_admin)):
    return admin_data.table_rows(name, page, sort, desc, search, column, value, _market(admin, market),
                                 us_view=_us_view(admin))
