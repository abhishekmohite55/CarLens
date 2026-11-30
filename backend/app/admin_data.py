"""Admin actions and lists (platform step 6, docs/platform/06-admin.md §6.4, §6.5, §6.8).

Every change writes its audit_log row in the same transaction. Rules live here, not in the screens.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (String, Table, Text, and_, cast, delete, distinct, false, func, insert, or_, select, text,
                        update)
from sqlalchemy.engine import Connection
from sqlalchemy.orm import aliased

from .auth import AuthError, hash_password
from .config import get_config, root_admin_email
from .db import require_engine
from .storage import delete_run_files
from .market import MARKETS, US_HIDDEN_NODES
from .settings_store import us_only_keys
from .models import AuditLog, Base, NodeRun, Run, RunEvent, Session, User
from .users import MIN_PASSWORD, looks_like_email, normal_email


def _audit(conn: Connection, admin_id: int, action: str, target: str, details: dict | None = None) -> None:
    conn.execute(insert(AuditLog).values(admin_id=admin_id, action=action, target=target, details=details or {}))


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def new_tokens(current: int, set_to: int | None, add: int | None) -> int:
    """Token change from the admin: set an exact number or add / remove some; never below 0."""
    if set_to is not None:
        return max(0, set_to)
    return max(0, current + (add or 0))


# --- market filter (stage M0): None = every market ---

def _user_in_market(market: str, us_view: bool = False):
    """Owner's rule (26 Nov): a user belongs to a market when pinned to it, or when they have a run in it.
    us_view (step 13, an admin who is not the root): every user except those pinned to India or with India runs only
    (a new user with no run is shown)."""
    if us_view:
        india_runs = select(Run.user_id).where(Run.market == "in", Run.user_id.is_not(None))
        us_runs = select(Run.user_id).where(Run.market == "us", Run.user_id.is_not(None))
        return and_(or_(User.market.is_(None), User.market != "in"),
                    or_(User.id.not_in(india_runs), User.id.in_(us_runs)))
    return or_(User.market == market, User.id.in_(select(Run.user_id).where(Run.market == market)))


def run_in_view(run_id: str, us_view: bool) -> None:
    """Step 13: an admin who is not the root acts on US runs only; any other run answers 404 (ids cannot be probed)."""
    if not us_view:
        return
    with require_engine().connect() as conn:
        market = conn.execute(select(Run.market).where(Run.id == run_id)).scalar_one_or_none()
    if market != "us":
        raise AuthError(404, "not_found", "Run not found.")


# --- users ---

def list_users(status: str | None = None, market: str | None = None, us_view: bool = False) -> list[dict[str, Any]]:
    """us_view (step 13): users outside India only; their run count and run markets count US runs only."""
    now = datetime.now(timezone.utc)
    shown_runs = [Run.market == "us"] if us_view else []
    runs = select(Run.user_id, func.count().label("n")).where(*shown_runs).group_by(Run.user_id).subquery()
    sessions = (select(Session.user_id, func.count().label("n")).where(Session.expires_at > now)
                .group_by(Session.user_id).subquery())
    run_markets = (select(Run.user_id, func.array_agg(distinct(Run.market)).label("markets"))
                   .where(*shown_runs).group_by(Run.user_id).subquery())
    q = (select(User, func.coalesce(runs.c.n, 0).label("runs"), func.coalesce(sessions.c.n, 0).label("sessions"),
                run_markets.c.markets.label("run_markets"))
         .outerjoin(runs, runs.c.user_id == User.id).outerjoin(sessions, sessions.c.user_id == User.id)
         .outerjoin(run_markets, run_markets.c.user_id == User.id)
         .order_by(User.created_at.desc()))
    if status:
        q = q.where(User.status == status)
    if market or us_view:
        q = q.where(_user_in_market(market, us_view))
    with require_engine().connect() as conn:
        rows = conn.execute(q).all()
    return [{"id": r.id, "email": r.email, "role": r.role, "status": r.status, "tokens": r.tokens,
             "has_password": r.password_hash is not None, "google": r.google_sub is not None,
             "locked": bool(r.locked_until and r.locked_until > now), "runs": r.runs, "sessions": r.sessions,
             "created_at": _iso(r.created_at), "approved_at": _iso(r.approved_at),
             "last_login_at": _iso(r.last_login_at),
             "market": r.market, "run_markets": sorted(r.run_markets or []),
             # step 12: the root admin's own row cannot be changed from the UI; totp_set = authenticator confirmed
             # step 13: another admin sees the root as a normal admin (us_view: never marked root)
             "root": not us_view and r.role == "admin" and r.email.lower() == root_admin_email(),
             "totp_set": bool(r.totp_confirmed),
             "must_change_password": bool(r.must_change_password)} for r in rows]


def _user(conn: Connection, user_id: int, allow_admin: bool = False):
    """The user row. Admin rows only for the root admin (allow_admin, step 12); the root's own row never."""
    user = conn.execute(select(User).where(User.id == user_id).with_for_update()).first()
    if user is None:
        raise AuthError(404, "not_found", "User not found.")
    if user.role == "admin" and not allow_admin:  # step 13: the same answer for the root's row (not named)
        raise AuthError(403, "admin_account", "Admin accounts are not changed from here.")
    if user.role == "admin" and user.email.lower() == root_admin_email():
        raise AuthError(403, "root_account", "The root admin account is not changed from here.")
    return user


def approve_user(admin_id: int, user_id: int) -> None:
    tokens = get_config().access.default_tokens
    with require_engine().begin() as conn:
        _user(conn, user_id)
        conn.execute(update(User).where(User.id == user_id).values(
            status="approved", tokens=tokens, approved_at=datetime.now(timezone.utc)))
        _audit(conn, admin_id, "approve_user", f"user {user_id}", {"tokens": tokens})


def reject_user(admin_id: int, user_id: int) -> None:
    with require_engine().begin() as conn:
        _user(conn, user_id)
        conn.execute(update(User).where(User.id == user_id).values(status="rejected", tokens=0))
        _audit(conn, admin_id, "reject_user", f"user {user_id}")


def change_tokens(admin_id: int, user_id: int, set_to: int | None, add: int | None) -> int:
    with require_engine().begin() as conn:
        user = _user(conn, user_id)
        tokens = new_tokens(user.tokens, set_to, add)
        conn.execute(update(User).where(User.id == user_id).values(tokens=tokens))
        _audit(conn, admin_id, "set_tokens", f"user {user_id}", {"from": user.tokens, "to": tokens})
    return tokens


def set_market(admin_id: int, user_id: int, market: str | None) -> None:
    """Stage M0: pin a user to a market (in / us); None = by location again."""
    if market is not None and market not in MARKETS:
        raise AuthError(400, "bad_market", f"Market must be one of {', '.join(MARKETS)}, or empty.")
    with require_engine().begin() as conn:
        user = _user(conn, user_id)
        conn.execute(update(User).where(User.id == user_id).values(market=market))
        _audit(conn, admin_id, "set_market", f"user {user_id}", {"from": user.market, "to": market, "market": market})


def reset_password(admin_id: int, user_id: int, password: str, allow_admin: bool = False) -> None:
    """New password set by the owner; the lockout is cleared and the user is signed out everywhere.
    Step 12: for an admin (root only) it is a welcome password, changed at their next /admin visit."""
    if len(password) < MIN_PASSWORD:
        raise AuthError(400, "short_password", f"Use at least {MIN_PASSWORD} characters.")
    with require_engine().begin() as conn:
        user = _user(conn, user_id, allow_admin)
        conn.execute(update(User).where(User.id == user_id).values(
            password_hash=hash_password(password), failed_logins=0, locked_until=None,
            must_change_password=user.role == "admin"))
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, admin_id, "reset_password", f"user {user_id}")


def sign_out_user(admin_id: int, user_id: int) -> None:
    with require_engine().begin() as conn:
        _user(conn, user_id)
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, admin_id, "sign_out_user", f"user {user_id}")


def delete_user(admin_id: int, user_id: int, allow_admin: bool = False) -> None:
    """Only a user without runs (P5): runs keep their owner for the record. Admins: root only (step 12)."""
    with require_engine().begin() as conn:
        user = _user(conn, user_id, allow_admin)
        if conn.execute(select(func.count()).select_from(Run).where(Run.user_id == user_id)).scalar_one():
            raise AuthError(409, "has_runs", "This user has runs. Reject or sign out instead.")
        conn.execute(delete(User).where(User.id == user_id))
        _audit(conn, admin_id, "delete_user", f"user {user_id}", {"email": user.email})


# --- step 12: admin accounts, root admin only (docs/platform/12-admin-accounts.md) ---

def create_admin(root_id: int, email: str, password: str) -> int:
    """New admin with a welcome password; authenticator set up at their first /admin visit."""
    email = normal_email(email)
    if not looks_like_email(email):
        raise AuthError(400, "bad_email", "Enter a valid email address.")
    if len(password) < MIN_PASSWORD:
        raise AuthError(400, "short_password", f"Use at least {MIN_PASSWORD} characters.")
    with require_engine().begin() as conn:
        if conn.execute(select(User.id).where(User.email == email)).first():
            raise AuthError(409, "email_taken", "This email already has an account: use Make admin on its row.")
        new_id = conn.execute(insert(User).values(
            email=email, password_hash=hash_password(password), role="admin", status="approved", tokens=0,
            must_change_password=True, totp_confirmed=False, approved_at=datetime.now(timezone.utc))
            .returning(User.id)).scalar_one()
        _audit(conn, root_id, "create_admin", f"user {new_id}", {"email": email})
    return new_id


def make_admin(root_id: int, user_id: int) -> None:
    """An existing user (often signed up with Google, so the email is real) becomes an admin."""
    with require_engine().begin() as conn:
        user = _user(conn, user_id)
        conn.execute(update(User).where(User.id == user_id).values(
            role="admin", status="approved", totp_secret=None, totp_confirmed=False,
            approved_at=user.approved_at or datetime.now(timezone.utc)))
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, root_id, "make_admin", f"user {user_id}", {"email": user.email})


def remove_admin(root_id: int, user_id: int) -> None:
    """Back to a normal user; the authenticator key is dropped and every session ends."""
    with require_engine().begin() as conn:
        user = _user(conn, user_id, allow_admin=True)
        if user.role != "admin":
            raise AuthError(409, "not_admin", "This user is not an admin.")
        conn.execute(update(User).where(User.id == user_id).values(
            role="user", totp_secret=None, totp_confirmed=False, must_change_password=False))
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, root_id, "remove_admin", f"user {user_id}", {"email": user.email})


def change_email(root_id: int, user_id: int, email: str) -> None:
    """Fix a typo in an account's email (e.g. …@email.com). Signs them out everywhere."""
    email = normal_email(email)
    if not looks_like_email(email):
        raise AuthError(400, "bad_email", "Enter a valid email address.")
    with require_engine().begin() as conn:
        user = _user(conn, user_id, allow_admin=True)
        if conn.execute(select(User.id).where(User.email == email, User.id != user_id)).first():
            raise AuthError(409, "email_taken", "Another account already has this email.")
        conn.execute(update(User).where(User.id == user_id).values(email=email))
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, root_id, "change_email", f"user {user_id}", {"from": user.email, "to": email})


def reset_authenticator(root_id: int, user_id: int) -> None:
    """Lost phone: the key is dropped; the admin sets up a new one at their next /admin visit."""
    with require_engine().begin() as conn:
        user = _user(conn, user_id, allow_admin=True)
        if user.role != "admin":
            raise AuthError(409, "not_admin", "This user is not an admin.")
        conn.execute(update(User).where(User.id == user_id).values(totp_secret=None, totp_confirmed=False))
        conn.execute(delete(Session).where(Session.user_id == user_id))
        _audit(conn, root_id, "reset_authenticator", f"user {user_id}", {"email": user.email})


# --- runs ---

def list_runs(status: str | None = None, limit: int = 200, market: str | None = None) -> list[dict[str, Any]]:
    # last step that finished, for "stopped after …" (owner, 12 Nov)
    last_step = (select(NodeRun.node).where(NodeRun.run_id == Run.id, NodeRun.status == "done")
                 .order_by(NodeRun.finished_at.desc()).limit(1).scalar_subquery())
    q = (select(Run.id, Run.original_filename, Run.status, Run.failed_at, Run.error, Run.created_at, Run.updated_at,
                Run.git_commit, Run.market, User.email, last_step.label("last_step"))
         .outerjoin(User, User.id == Run.user_id).order_by(Run.created_at.desc()).limit(limit))
    if status:
        q = q.where(Run.status == status)
    if market:
        q = q.where(Run.market == market)
    with require_engine().connect() as conn:
        return [{"run_id": r.id, "file": r.original_filename, "status": r.status, "failed_at": r.failed_at,
                 "error": r.error, "user": r.email, "last_step": r.last_step, "created_at": _iso(r.created_at),
                 "updated_at": _iso(r.updated_at), "git_commit": r.git_commit, "market": r.market}
                for r in conn.execute(q)]


def step_status(node: str, status: str, finished_at: datetime | None) -> str:
    """An open confirm step is the run waiting for the user, not work in progress (owner, 12 Nov)."""
    return "awaiting_confirm" if node == "confirm" and status == "running" and finished_at is None else status


def run_steps(run_id: str, us_view: bool = False) -> list[dict[str, Any]]:
    """Every node attempt of a run, oldest first (a re-run or resume adds a row).
    Step 13: a US run never lists confirm / photos (older runs have "skipped" rows); us_view = US runs only."""
    with require_engine().connect() as conn:
        market = conn.execute(select(Run.market).where(Run.id == run_id)).scalar_one_or_none()
        if market is None or (us_view and market != "us"):
            raise AuthError(404, "not_found", "Run not found.")
        hidden = list(US_HIDDEN_NODES) if market == "us" else []
        rows = conn.execute(select(NodeRun).where(NodeRun.run_id == run_id, NodeRun.node.not_in(hidden))
                            .order_by(NodeRun.started_at)).all()
    return [{"node": r.node, "status": step_status(r.node, r.status, r.finished_at),
             "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
             "seconds": round((r.finished_at - r.started_at).total_seconds(), 1) if r.finished_at else None,
             "summary": r.summary, "error": r.error} for r in rows]


def node_running(run_id: str) -> bool:
    """A node of this run is working right now (its node_runs row is open; a server stop closes these: H1)."""
    with require_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(NodeRun).where(
            NodeRun.run_id == run_id, NodeRun.status == "running", NodeRun.finished_at.is_(None),
            NodeRun.node != "confirm")).scalar_one() > 0


def _run_row(conn: Connection, run_id: str):
    run = conn.execute(select(Run).where(Run.id == run_id).with_for_update()).first()
    if run is None:
        raise AuthError(404, "not_found", "Run not found.")
    return run


def mark_run_failed(admin_id: int, run_id: str) -> None:
    """A stuck run (e.g. waiting at confirm forever) → failed; frees the user's one-run slot. Resume stays possible."""
    if node_running(run_id):
        raise AuthError(409, "running_now", "A step of this run is running right now. Wait for it to finish.")
    with require_engine().begin() as conn:
        run = _run_row(conn, run_id)
        conn.execute(update(Run).where(Run.id == run_id).values(
            status="failed", failed_at=run.failed_at or "admin", error="Marked failed by the admin",
            updated_at=datetime.now(timezone.utc)))
        _audit(conn, admin_id, "mark_run_failed", f"run {run_id}", {"was": run.status, "market": run.market})


def delete_run(admin_id: int, run_id: str, run_folder, forget_checkpoint) -> None:
    """Delete a run's data: its database rows (node results, node tables, node times, events), its paused state
    and its folder. Shared price knowledge (price_figures, search_results) is kept; their first_run_id becomes NULL."""
    if node_running(run_id):
        raise AuthError(409, "running_now", "A step of this run is running right now. Wait for it to finish.")
    with require_engine().begin() as conn:
        run = _run_row(conn, run_id)
        conn.execute(delete(RunEvent).where(RunEvent.run_id == run_id))  # no foreign key on run_events
        conn.execute(delete(Run).where(Run.id == run_id))  # node_runs, node_results, node tables: ON DELETE CASCADE
        _audit(conn, admin_id, "delete_run", f"run {run_id}",
               {"file": run.original_filename, "status": run.status, "user_id": run.user_id, "market": run.market})
    forget_checkpoint(run_id)
    shutil.rmtree(run_folder, ignore_errors=True)
    delete_run_files(run_id)  # S3 copy (step 8.1)


# --- audit log ---

def _audit_market():
    """Stage M0: the market an audit row belongs to: details.market (prompts, run actions, set_market), else the run it
    names (target "run <id>" or details.run_id), else the user's pin (target "user <id>"); NULL = not market-linked
    (config, deploys) — shown only when every market is shown."""
    named = aliased(User)  # not the outer query's User (the admin who acted)
    target_run = (select(Run.market).where(or_(AuditLog.target == func.concat("run ", Run.id),
                                               Run.id == AuditLog.details["run_id"].astext))
                  .correlate(AuditLog).limit(1).scalar_subquery())
    target_user = (select(named.market).where(AuditLog.target == func.concat("user ", cast(named.id, Text)))
                   .correlate(AuditLog).limit(1).scalar_subquery())
    return func.coalesce(AuditLog.details["market"].astext, target_run, target_user)


def _us_only_details(details: Any) -> Any:
    """Step 13: audit details without India setting paths (auto_config "added", save_config "changed")."""
    if not isinstance(details, dict):
        return details
    return {k: us_only_keys(v) if k in ("added", "changed") else v for k, v in details.items()}


def list_audit(action: str | None = None, limit: int = 200, market: str | None = None,
               us_view: bool = False) -> list[dict[str, Any]]:
    """us_view (step 13): US rows and rows of no market (config, deploys, users with no run), India paths removed."""
    row_market = _audit_market().label("market")
    q = (select(AuditLog.id, AuditLog.at, AuditLog.action, AuditLog.target, AuditLog.details, User.email, row_market)
         .outerjoin(User, User.id == AuditLog.admin_id).order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(limit))
    if action:
        q = q.where(AuditLog.action == action)
    if us_view:
        q = q.where(func.coalesce(_audit_market(), "us") == "us")
    elif market:
        q = q.where(_audit_market() == market)
    with require_engine().connect() as conn:
        return [{"id": r.id, "at": _iso(r.at), "admin": r.email, "action": r.action, "target": r.target,
                 "details": _us_only_details(r.details) if us_view else r.details, "market": r.market}
                for r in conn.execute(q)]


# --- dashboard (stage 6.4, 06-admin.md §6.6) ---

AI_NODES = ("verify", "photos", "plan", "extract")
TAVILY_FREE_CREDITS = 1000  # Tavily free plan per month (basic search = 1 credit per query)


# Stage M0 dashboard filter: :market NULL = every market. RUN_OF(col) keeps rows whose run is in the market;
# USER_OF(col) keeps users of the market (pinned to it, or with a run in it).
_ALL = "CAST(:market AS text) IS NULL"


def _run_of(col: str) -> str:
    return f"({_ALL} OR {col} IN (SELECT id FROM runs WHERE market = :market))"


def _user_of(col: str) -> str:
    """:us_view (step 13): users outside India (same rule as _user_in_market), else users of :market."""
    not_india = (f"{col} NOT IN (SELECT id FROM users WHERE market = 'in')"
                 f" AND ({col} NOT IN (SELECT user_id FROM runs WHERE market = 'in' AND user_id IS NOT NULL)"
                 f" OR {col} IN (SELECT user_id FROM runs WHERE market = 'us'))")
    return (f"((CAST(:us_view AS boolean) AND {not_india}) OR (NOT CAST(:us_view AS boolean) AND"
            f" ({_ALL} OR {col} IN (SELECT id FROM users WHERE market = :market)"
            f" OR {col} IN (SELECT user_id FROM runs WHERE market = :market))))")


def dashboard(days: int = 30, flag_window_min: int = 60, flag_count: int = 3, market: str | None = None,
              us_view: bool = False) -> dict[str, Any]:
    """Numbers for the admin dashboard over the last `days` days (status counts and access: now).
    flagged (hardening A2): users with flag_count or more same-video / refused uploads in the last flag_window_min.
    market (stage M0): only runs (and users) of that market; None = all.
    us_view (step 13, an admin who is not the root): US runs, users outside India."""
    days = max(1, min(days, 365))
    if us_view:
        market = "us"
    problems: list[dict[str, str]] = []  # step 9.3: a part that fails is reported, the rest still loads

    def rows(part: str, sql: str, **params) -> list[dict]:
        try:
            with require_engine().connect() as conn:
                return [dict(r._mapping) for r in conn.execute(text(sql), {"days": days, "market": market,
                                                                          "us_view": us_view, **params})]
        except Exception as exc:  # noqa: BLE001
            problems.append({"part": part, "error": str(exc).splitlines()[0][:300]})
            return []

    runs_per_day = rows("runs_per_day", """
        SELECT (created_at AT TIME ZONE 'Asia/Kolkata')::date::text AS day, status, count(*) AS n
        FROM runs WHERE created_at > now() - make_interval(days => :days) AND (""" + _ALL + """ OR market = :market)
        GROUP BY 1, 2 ORDER BY 1""")
    steps = rows("steps", """
        SELECT node,
               count(*) FILTER (WHERE status = 'done') AS done,
               count(*) FILTER (WHERE status = 'failed') AS failed,
               round(avg(extract(epoch FROM finished_at - started_at)) FILTER (WHERE status = 'done')::numeric, 1) AS avg_sec,
               round(max(extract(epoch FROM finished_at - started_at)) FILTER (WHERE status = 'done')::numeric, 1) AS max_sec
        FROM node_runs WHERE started_at > now() - make_interval(days => :days) AND node NOT IN ('upload', 'confirm')
          AND NOT (node = 'photos' AND run_id IN (SELECT id FROM runs WHERE market = 'us'))
          AND """ + _run_of("run_id") + """
        GROUP BY node""")
    last_errors = rows("last_errors", """
        SELECT node, run_id, error, finished_at::text AS at FROM node_runs
        WHERE status = 'failed' AND started_at > now() - make_interval(days => :days) AND """ + _run_of("run_id") + """
        ORDER BY finished_at DESC NULLS LAST LIMIT 10""")
    models = rows("models", """
        SELECT node, data->'answered_by'->>'model' AS model,
               count(*) AS answers,
               count(*) FILTER (WHERE jsonb_array_length(coalesce(data->'attempts', '[]')) > 1) AS after_fallback
        FROM node_results
        WHERE name = 'response.json' AND node = ANY(:nodes) AND saved_at > now() - make_interval(days => :days)
          AND """ + _run_of("run_id") + """
        GROUP BY 1, 2 ORDER BY 1, 3 DESC""", nodes=list(AI_NODES))
    tavily_rows = rows("tavily", """
        SELECT coalesce(sum((SELECT count(*) FROM plan_queries q WHERE q.run_id = n.run_id)), 0)
        FROM node_runs n
        WHERE n.node = 'search' AND n.status = 'done'
          AND n.started_at >= date_trunc('month', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata'
          AND """ + _run_of("n.run_id"))
    tavily = next(iter(tavily_rows[0].values()), 0) if tavily_rows else 0
    access_rows = rows("access", """
        SELECT count(*) FILTER (WHERE status = 'pending' AND role = 'user') AS pending,
               count(*) FILTER (WHERE status = 'approved' AND role = 'user') AS approved,
               count(*) FILTER (WHERE locked_until > now()) AS locked
        FROM users WHERE """ + _user_of("id"))
    access = access_rows[0] if access_rows else {"pending": 0, "approved": 0, "locked": 0}
    tokens = rows("tokens", """
        SELECT u.email, u.tokens AS tokens_left, count(r.id) AS runs
        FROM users u LEFT JOIN runs r ON r.user_id = u.id AND (""" + _ALL + """ OR r.market = :market)
        WHERE u.role = 'user' AND u.status = 'approved' AND """ + _user_of("u.id") + """
        GROUP BY u.id ORDER BY runs DESC, u.email LIMIT 50""")
    prices = rows("prices", """
        SELECT coalesce(p.status, 'none') AS status, count(*) AS n FROM prices p JOIN runs r ON r.id = p.run_id
        WHERE r.created_at > now() - make_interval(days => :days) AND (""" + _ALL + """ OR r.market = :market)
        GROUP BY 1""")
    now_runs = rows("now_runs", """
        SELECT r.id AS run_id, r.status, r.original_filename AS file, u.email AS user, r.updated_at::text AS since,
               r.market
        FROM runs r LEFT JOIN users u ON u.id = r.user_id
        WHERE r.status IN ('uploaded', 'running', 'awaiting_confirm') AND (""" + _ALL + """ OR r.market = :market)
        ORDER BY r.updated_at DESC LIMIT 50""")
    flagged = rows("flagged", """
        SELECT u.id AS user_id, u.email, count(*) AS n,
               count(*) FILTER (WHERE a.action = 'upload_same_video') AS same_video,
               count(*) FILTER (WHERE a.action = 'upload_refused') AS refused
        FROM audit_log a JOIN users u ON u.id = (a.details->>'user_id')::bigint
        WHERE a.action IN ('upload_same_video', 'upload_refused') AND a.at > now() - make_interval(mins => :mins)
          AND """ + _user_of("u.id") + """
        GROUP BY u.id, u.email HAVING count(*) >= :flag_count ORDER BY n DESC LIMIT 20""",
                   mins=max(1, flag_window_min), flag_count=max(1, flag_count))
    langfuse = os.environ.get("LANGFUSE_HOST", "").strip() or None
    return {"days": days, "market": None if us_view else market, "runs_per_day": runs_per_day, "steps": steps,
            "last_errors": last_errors,
            "models": models,
            "tavily": {"queries_this_month": int(tavily), "free_credits": TAVILY_FREE_CREDITS,
                       "note": "approximate: search runs this month x their plan queries (1 credit each, basic)"},
            "access": access, "tokens": tokens, "prices": prices, "in_progress": now_runs, "langfuse_url": langfuse,
            "flagged": flagged, "flag_window_min": flag_window_min,
            "problems": problems}


# --- table browser (stage 6.4, 06-admin.md §6.7): read-only, allow-listed tables, secrets masked ---

SECRET_COLUMNS = {("users", "password_hash"), ("users", "totp_secret"), ("sessions", "key_hash")}
# Step 13: tables and columns only the root admin sees (India data; price_figures / search_results / prices hold
# India runs only until they get a currency column, 08-us-db-notes.md; config_versions / audit_log have their pages).
INDIA_TABLES = {"states", "rto_codes", "photo_results", "prices", "price_figures", "search_results",
                "config_versions", "audit_log"}
INDIA_COLUMNS = {("users", "market"), ("runs", "market"), ("prompt_versions", "market"),
                 ("verify_vehicle", "plate"), ("verify_vehicle", "plate_source"), ("verify_vehicle", "plate_confidence"),
                 ("verify_vehicle", "odometer_km"), ("verify_findings", "tyre_position"),
                 ("verify_findings", "tyre_score"), ("confirmed_cars", "plate"), ("confirmed_cars", "city"),
                 ("confirmed_cars", "odometer_km")}
PAGE_SIZE = 50
CELL_CHARS = 400  # long text / JSON cells are cut in the list (full JSON: the run's files in the Runs page)


def _table(name: str) -> Table:
    table = Base.metadata.tables.get(name)
    if table is None:
        raise AuthError(404, "not_found", "Unknown table.")
    return table


def _market_filter(name: str, table: Table, market: str | None, us_view: bool = False):
    """Stage M0: the WHERE for one market, or None when the table is not split by market (or every market is shown).
    runs / prompt_versions: their market column; users: pinned or with a run in it; tables with run_id: their run's.
    us_view (step 13): US rows; users outside India; no confirm / photos rows of US runs."""
    if us_view:
        market = "us"
    if market is None:
        return None
    cols = table.columns
    if name == "users":
        return _user_in_market(market, us_view)
    if "market" in cols:
        return cols["market"] == market
    if "run_id" in cols:
        where = cols["run_id"].in_(select(Run.id).where(Run.market == market))
        if us_view and "node" in cols:
            where = and_(where, cols["node"].not_in(list(US_HIDDEN_NODES)))
        return where
    return None


def _shown_columns(name: str, table: Table, us_view: bool) -> list:
    return [c for c in table.columns if not (us_view and (name, c.name) in INDIA_COLUMNS)]


def _split_by_market(name: str, table: Table) -> bool:
    return name == "users" or "market" in table.columns or "run_id" in table.columns


def list_tables(market: str | None = None, us_view: bool = False) -> list[dict[str, Any]]:
    """us_view (step 13): no India tables or columns; US rows only."""
    out = []
    with require_engine().connect() as conn:
        for name, t in sorted(Base.metadata.tables.items()):
            if us_view and name in INDIA_TABLES:
                continue
            q = select(func.count()).select_from(t)
            where = _market_filter(name, t, market, us_view)
            if where is not None:
                q = q.where(where)
            out.append({"name": name, "rows": conn.execute(q).scalar_one(),
                        "columns": [c.name for c in _shown_columns(name, t, us_view)],
                        "market_split": False if us_view else _split_by_market(name, t)})
    return out


def _cell(table: str, column: str, value: Any) -> Any:
    if (table, column) in SECRET_COLUMNS:
        return None if value is None else "•••"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and len(value) > CELL_CHARS:
        return value[:CELL_CHARS] + f"… ({len(value):,} chars)"
    return value


def table_rows(name: str, page: int = 1, sort: str | None = None, desc: bool = True, search: str | None = None,
               column: str | None = None, value: str | None = None, market: str | None = None,
               us_view: bool = False) -> dict[str, Any]:
    """One page of a table. sort / column must be real column names (checked); search looks in every text column.
    market (stage M0): only rows of that market, for tables split by market (others: every row).
    us_view (step 13): India tables answer "Unknown table"; India columns are left out (not sortable or searchable)."""
    if us_view and name in INDIA_TABLES:
        raise AuthError(404, "not_found", "Unknown table.")
    table = _table(name)
    shown = _shown_columns(name, table, us_view)
    cols = {c.name: c for c in shown}
    q = select(*shown)
    where = _market_filter(name, table, market, us_view)
    if where is not None:
        q = q.where(where)
    if search:
        texts = [c for c in shown if isinstance(c.type, (Text, String)) and (name, c.name) not in SECRET_COLUMNS]
        q = q.where(or_(*[c.ilike(f"%{search}%") for c in texts])) if texts else q.where(false())
    if column:
        if column not in cols or (name, column) in SECRET_COLUMNS:
            raise AuthError(400, "bad_column", f"No column {column} to filter on.")
        q = q.where(cast(cols[column], Text).ilike(f"%{value or ''}%"))
    order = cols.get(sort) if sort else next(iter(table.primary_key.columns), None)
    if sort and order is None:
        raise AuthError(400, "bad_column", f"No column {sort} to sort by.")
    if order is not None:
        q = q.order_by(order.desc() if desc else order.asc())
    page = max(1, page)
    with require_engine().connect() as conn:
        total = conn.execute(select(func.count()).select_from(q.subquery())).scalar_one()
        rows = conn.execute(q.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)).all()
    return {"table": name, "columns": list(cols), "page": page, "page_size": PAGE_SIZE, "total": total,
            "market_split": False if us_view else _split_by_market(name, table),
            "rows": [{k: _cell(name, k, v) for k, v in r._mapping.items()} for r in rows]}
