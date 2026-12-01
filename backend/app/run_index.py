"""Run index (platform stage 2.1): runs rows, node_runs rows from events, run ids, git commit.

Only this module writes `runs` and `node_runs`.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import string
import subprocess
from datetime import datetime

from sqlalchemy import delete, func, insert, or_, select, text, update
from sqlalchemy.exc import IntegrityError

from .config import PROJECT_ROOT
from .db import require_engine
from .models import AuditLog, NodeResult, NodeRun, Run, RunEvent, User

log = logging.getLogger(__name__)

TERMINAL = {"node_done": "done", "node_failed": "failed", "node_skipped": "skipped"}

# Fix 20 Nov: one start at a time checks the limits (Postgres transaction lock, released at commit), so two
# uploads at the same instant cannot both pass the server's run limit or the one-run-per-user rule.
_ADMISSION_LOCK = 724_215_001

_ID_CHARS = string.ascii_lowercase + string.digits
_RUN_ID_RE = re.compile(r"r_[a-z0-9]{12}")


def new_run_id() -> str:
    """r_ + 12 random letters/digits (owner, 10 Nov 2026: no date, no sha256; uniqueness from the primary key)."""
    return "r_" + "".join(secrets.choice(_ID_CHARS) for _ in range(12))


def is_run_id(value: str) -> bool:
    """True only for the ids new_run_id makes (hardening S14): anything else from a request never reaches
    run folders, S3 keys or logs."""
    return isinstance(value, str) and _RUN_ID_RE.fullmatch(value) is not None


def git_commit() -> str | None:
    """Short commit of the code that runs, + '-dirty' when files differ from it.
    Without git (the container) the commit baked in at build time (CARLENS_GIT_COMMIT), else None."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True,
                               timeout=5, check=True).stdout.strip()
    try:
        return git("rev-parse", "--short", "HEAD") + ("-dirty" if git("status", "--porcelain") else "")
    except Exception:
        return os.environ.get("CARLENS_GIT_COMMIT") or None


# A run in one of these states is the user's "run in progress" (paused at confirm counts: owner F5).
ACTIVE_STATUSES = ("uploaded", "running", "awaiting_confirm")


class RunRefused(Exception):
    """A user may not start a run now (platform step 5, 05-login.md §7.2)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


BUSY_STATUSES = ("uploaded", "running")  # hardening A7: these use the server; awaiting_confirm does not


def busy(busy_count: int, max_active_runs: int | None) -> bool:
    """Hardening A7: the server already runs as many runs as it may (None = no limit)."""
    return max_active_runs is not None and busy_count >= max_active_runs


def busy_refusal() -> RunRefused:
    return RunRefused(503, "busy", "CarLens is busy right now. Try again in a few minutes.")


def market_off_refusal(market: str) -> RunRefused:
    """Stage M0: dev.markets_on has this market off (no new runs, fresh runs, resumes or re-runs; no tokens spent)."""
    label = "Inspections" if market == "us" else "India inspections"  # step 13: the US product never names a market
    return RunRefused(409, "market_off", f"{label} are paused right now. Please come back later.")


def resume_allowed(failures: int, free_resumes: int) -> bool:
    """Hardening A7: a user may resume while the run has failed at most free_resumes times."""
    return failures <= free_resumes


def busy_runs() -> int:
    """Runs uploaded or working right now, all users."""
    with require_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(Run).where(Run.status.in_(BUSY_STATUSES))).scalar_one()


def run_refusal(active_runs: int, tokens: int) -> RunRefused | None:
    """One run at a time, and a token for each new run."""
    if active_runs > 0:
        return RunRefused(409, "run_in_progress", "You already have a run in progress. Wait until it is finished.")
    if tokens <= 0:
        return RunRefused(403, "no_tokens", "You have no runs left. Ask the owner for more.")
    return None


def upload_refusal(active_runs: int, tokens: int, busy_count: int, max_active_runs: int | None) -> RunRefused | None:
    """Hardening A2: the same rules as a new run, checked before an upload's body is read."""
    refused = run_refusal(active_runs, tokens)
    if refused:
        return refused
    return busy_refusal() if busy(busy_count, max_active_runs) else None


def admission_refusal(user_id: int, max_active_runs: int | None) -> RunRefused | None:
    """Hardening A2: may this user upload now? Read only; create_run_row repeats the check atomically."""
    with require_engine().connect() as conn:
        tokens = conn.execute(select(User.tokens).where(User.id == user_id)).scalar_one_or_none() or 0
        active = conn.execute(select(func.count()).select_from(Run).where(
            Run.user_id == user_id, Run.status.in_(ACTIVE_STATUSES))).scalar_one()
        busy_count = conn.execute(select(func.count()).select_from(Run).where(
            Run.status.in_(BUSY_STATUSES))).scalar_one()
    return upload_refusal(active, tokens, busy_count, max_active_runs)


UPLOAD_FLAGS = ("upload_same_video", "upload_refused")  # audit actions that flag a user on the dashboard
FLAGGED_REFUSALS = ("no_tokens", "run_in_progress")  # refusals a normal user never meets (Home blocks them)


def log_upload_event(user_id: int, action: str, details: dict) -> None:
    """Hardening A2: a same-video or refused upload, in the audit log (no admin: the user did it). Never raises."""
    try:
        with require_engine().begin() as conn:
            conn.execute(insert(AuditLog).values(admin_id=None, action=action, target=f"user {user_id}",
                                                 details={"user_id": user_id, **details}))
    except Exception as exc:  # noqa: BLE001
        log.warning("upload audit row not written: %s", exc)


def create_run_row(*, sha256: str, original_filename: str, size_bytes: int, duration_sec: float,
                   user_id: int | None = None, spend_token: bool = False, max_active_runs: int | None = None,
                   market: str = "in") -> str:
    """Insert the runs row under a new random id and return the id. A clash draws a new id.
    spend_token (users): in the same transaction, check one run at a time, the server's run limit
    (max_active_runs, hardening A7) and take 1 token; raises RunRefused.
    market (stage M0): stored on the row and never changed; the run's prompts are pinned from that market."""
    from .settings_store import new_run_pins  # imported here: settings_store imports config and models too

    engine = require_engine()
    commit = git_commit()
    config_id, prompt_ids = new_run_pins(market)  # the run keeps these versions (step 6.3)
    for _ in range(5):
        run_id = new_run_id()
        try:
            with engine.begin() as conn:
                if spend_token:
                    conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _ADMISSION_LOCK})
                    tokens = conn.execute(select(User.tokens).where(User.id == user_id).with_for_update()).scalar_one()
                    active = conn.execute(select(func.count()).select_from(Run).where(
                        Run.user_id == user_id, Run.status.in_(ACTIVE_STATUSES))).scalar_one()
                    refused = run_refusal(active, tokens)
                    if refused:
                        raise refused
                    all_busy = conn.execute(select(func.count()).select_from(Run).where(
                        Run.status.in_(BUSY_STATUSES))).scalar_one()
                    if busy(all_busy, max_active_runs):
                        raise busy_refusal()
                    conn.execute(update(User).where(User.id == user_id).values(tokens=User.tokens - 1))
                conn.execute(insert(Run).values(
                    id=run_id, video_sha256=sha256, original_filename=original_filename,
                    size_bytes=size_bytes, duration_sec=duration_sec, git_commit=commit, user_id=user_id,
                    config_version_id=config_id, prompt_version_ids=prompt_ids, market=market))
            return run_id
        except IntegrityError as exc:
            if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "runs_pkey":
                continue  # the random id is taken: draw another
            raise  # any other refusal (missing value, foreign key) is a real error
    raise RuntimeError("Could not draw a free run id")


def drop_run_row(run_id: str, refund_user: int | None) -> None:
    """Undo create_run_row when starting the run failed right after it (fix 20 Nov): the row and anything recorded
    for it go, and a user's token comes back. Never used on a run that has started working."""
    with require_engine().begin() as conn:
        conn.execute(delete(RunEvent).where(RunEvent.run_id == run_id))
        conn.execute(delete(NodeResult).where(NodeResult.run_id == run_id))
        conn.execute(delete(NodeRun).where(NodeRun.run_id == run_id))
        conn.execute(delete(Run).where(Run.id == run_id))
        if refund_user is not None:
            conn.execute(update(User).where(User.id == refund_user).values(tokens=User.tokens + 1))


def latest_node_result(run_id: str, node: str) -> tuple[str | None, str | None]:
    """(status, error) of the newest attempt of one node of a run."""
    with require_engine().connect() as conn:
        row = conn.execute(select(NodeRun.status, NodeRun.error).where(NodeRun.run_id == run_id, NodeRun.node == node)
                           .order_by(NodeRun.started_at.desc()).limit(1)).first()
    return (row.status, row.error) if row else (None, None)


def run_status(run_id: str) -> str | None:
    """The run's status (uploaded / running / awaiting_confirm / complete / partial / failed), None if no such run."""
    with require_engine().connect() as conn:
        return conn.execute(select(Run.status).where(Run.id == run_id)).scalar_one_or_none()


def run_owner(run_id: str) -> tuple[bool, int | None]:
    """(run exists, its user id)."""
    with require_engine().connect() as conn:
        row = conn.execute(select(Run.user_id).where(Run.id == run_id)).first()
    return (row is not None, row.user_id if row else None)


def user_runs(user_id: int | None, limit: int = 50, market: str | None = None, or_user: int | None = None) -> list[dict]:
    """Newest runs of one user (None = every run, for the admin). Step 13: market = only runs of that market, plus
    the runs of or_user (an admin who is not the root: every US run and their own)."""
    q = select(Run.id, Run.original_filename, Run.status, Run.failed_at, Run.created_at).order_by(
        Run.created_at.desc()).limit(limit)
    if user_id is not None:
        q = q.where(Run.user_id == user_id)
    if market is not None:
        q = q.where(or_(Run.market == market, Run.user_id == or_user) if or_user is not None else Run.market == market)
    with require_engine().connect() as conn:
        rows = [{"run_id": r.id, "file": r.original_filename, "status": r.status, "failed_at": r.failed_at,
                 "created_at": r.created_at.isoformat()} for r in conn.execute(q)]
        saved: dict[tuple[str, str], dict] = {}
        if rows:  # owner 2 Dec: car, price, damages and a thumbnail so a run can be recognised in My runs
            for run_id, name, data in conn.execute(select(NodeResult.run_id, NodeResult.name, NodeResult.data).where(
                    NodeResult.run_id.in_([r["run_id"] for r in rows]),
                    NodeResult.name.in_(["report.json", "04_confirm.json", "manifest.json"]))):
                saved[(run_id, name)] = data or {}
    return [{**r, **run_summary(saved.get((r["run_id"], "report.json")), saved.get((r["run_id"], "04_confirm.json")),
                                saved.get((r["run_id"], "manifest.json")))} for r in rows]


def badge_frame(manifest: dict | None) -> str | None:
    """Owner 2 Dec: the thumbnail is the sharpest model-badge frame of the run (02_frames/manifest.json)."""
    best = max((r["sharpest"] for r in (manifest or {}).get("items") or []
                if "_model_badge_" in str((r.get("sharpest") or {}).get("file"))),
               key=lambda f: f.get("sharpness") or 0, default=None)
    return f"02_frames/{best['file']}" if best else None


def run_summary(report: dict | None, confirm: dict | None, manifest: dict | None = None) -> dict:
    """The few facts My runs shows: from the report when there is one, else from confirm. Missing = left out.
    Thumbnail: the model-badge frame, else the first damage frame."""
    badge = badge_frame(manifest)
    if report:
        v, p = report.get("vehicle") or {}, report.get("price") or {}
        frame = badge or next((d["frame"] for d in report.get("damage") or [] if d.get("frame")), None)
        out = {"car": {k: v.get(k) for k in ("year", "make", "model", "variant")}, "state": v.get("state") or v.get("state_code"),
               "miles": v.get("miles_used"), "damages": len(report.get("damage") or []), "thumbnail": frame}
        if p.get("status") == "ok":
            out["price"] = {"low": p.get("low"), "high": p.get("high"), "currency": p.get("currency", "INR")}
        return {k: x for k, x in out.items() if x is not None}
    if confirm:
        car = confirm.get("car") or {}
        out = {"car": {k: car.get(k) for k in ("year", "make", "model", "variant")}, "state": confirm.get("state"),
               "miles": confirm.get("miles_user"), "thumbnail": badge}
        return {k: x for k, x in out.items() if x is not None}
    return {"thumbnail": badge} if badge else {}


def user_run_with_video(user_id: int, sha256: str, market: str = "in") -> str | None:
    """The user's newest run of this video (same sha256) in this market (stage U2), if any."""
    with require_engine().connect() as conn:
        return conn.execute(select(Run.id).where(Run.user_id == user_id, Run.video_sha256 == sha256,
                                                 Run.market == market)
                            .order_by(Run.created_at.desc()).limit(1)).scalar_one_or_none()


def other_active_run(user_id: int, run_id: str) -> bool:
    """True when the user has a run in progress other than this one (resume must not make it two)."""
    with require_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(Run).where(
            Run.user_id == user_id, Run.id != run_id, Run.status.in_(ACTIVE_STATUSES))).scalar_one() > 0


def record_node_event(event: dict, ts: datetime) -> None:
    """Keep node_runs and runs.status in step with one event. Raises on a database error (caller logs it)."""
    run_id, node, type_ = event["run_id"], event["node"], event["type"]
    data = event.get("data") or {}
    with require_engine().begin() as conn:
        if type_ == "node_started":
            conn.execute(insert(NodeRun).values(run_id=run_id, node=node, status="running", started_at=ts))
            if node != "upload":
                conn.execute(update(Run).where(Run.id == run_id).values(
                    status="running", failed_at=None, error=None, updated_at=ts))
        elif type_ in TERMINAL:
            values = {"status": TERMINAL[type_], "finished_at": ts,
                      "summary": data.get("summary") or data.get("reason"), "error": data.get("error")}
            open_id = conn.execute(
                select(NodeRun.id).where(NodeRun.run_id == run_id, NodeRun.node == node, NodeRun.finished_at.is_(None))
                .order_by(NodeRun.id.desc()).limit(1)).scalar()
            if open_id is not None:
                conn.execute(update(NodeRun).where(NodeRun.id == open_id).values(**values))
            else:  # e.g. skipped without a start event
                conn.execute(insert(NodeRun).values(run_id=run_id, node=node, started_at=ts, **values))
        elif type_ == "run_resumed":  # fix 20 Nov: counts as busy from the moment Resume is accepted
            conn.execute(update(Run).where(Run.id == run_id).values(
                status="running", failed_at=None, error=None, updated_at=ts))
        elif type_ == "awaiting_confirm":
            conn.execute(update(Run).where(Run.id == run_id).values(status="awaiting_confirm", updated_at=ts))
        elif type_ == "run_done":
            conn.execute(update(Run).where(Run.id == run_id).values(
                status=data.get("status"), failed_at=data.get("failed_at"), error=data.get("error"), updated_at=ts))

def interrupted_nodes() -> list[tuple[str, str]]:
    """(run_id, node) still marked running: the server stopped in the middle of them (H1).
    Confirm is left out: it waits for the user on purpose and survives a restart."""
    with require_engine().connect() as conn:
        return [tuple(r) for r in conn.execute(
            select(NodeRun.run_id, NodeRun.node)
            .where(NodeRun.finished_at.is_(None), NodeRun.status == "running", NodeRun.node != "confirm")
            .distinct())]


def close_open_rows(run_id: str, node: str, error: str, ts: datetime) -> None:
    """Mark every still-open row of this node failed (older leftovers too), so it is not reported again."""
    with require_engine().begin() as conn:
        conn.execute(update(NodeRun).where(NodeRun.run_id == run_id, NodeRun.node == node,
                                           NodeRun.finished_at.is_(None))
                     .values(status="failed", finished_at=ts, error=error))
