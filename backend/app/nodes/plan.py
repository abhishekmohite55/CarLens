"""Plan node: listing queries from templates (Python) + part/tyre queries from the plan LLM chain, saved in the database."""
from __future__ import annotations

import logging
import random
import threading
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage

from ..config import get_config, market_config, pinned
from ..settings_store import load_prompt
from ..llm.chat import ask_chain
from ..llm.tracing import langchain_callbacks
from ..plan import (add_replace_queries, build_user_prompt, car_problem, check_plan, damage_findings, fixed_queries,
                    listing_queries, market_listing_queries,
                    tyres_not_seen, tyres_to_judge)
from ..photos import apply_photos
from ..results import load_result, save_result
from ..runs import append_event
from .photos import load_photos_answer
from .vin_details import wait_for_details
from ..config import current_market
from ..vin.details import details_lines

log = logging.getLogger(__name__)

_running: set[str] = set()
_running_lock = threading.Lock()


def try_claim(run_id: str) -> bool:
    with _running_lock:
        if run_id in _running:
            return False
        _running.add(run_id)
        return True


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _validate(parsed) -> str | None:
    return None if isinstance(parsed, dict) and isinstance(parsed.get("parts"), list) else "answer has no parts list"


def make_plan(confirm: dict, findings: list[dict], emit, callbacks: list, metadata: dict | None = None,
              extra: dict | None = None) -> dict:
    """Everything plan does without a run folder. Used by the node and scripts/check_plan.py.
    Returns {"request": dict | None, "response": dict | None, "queries": dict}; request/response are None when no LLM call.
    extra (stage U4, US): miles / VIN / vehicle details for the plan model. US listing queries carry query_groups."""
    cfg = get_config()
    market = market_config()  # templates of the run's market (stage M0)
    seed = random.randrange(1_000_000)
    place = {"city": confirm.get("city"), "state": confirm.get("state")}
    groups = None
    if hasattr(market, "state_templates_max"):  # US: a few {state} queries, the rest US-wide (07 §8)
        listing, groups, empty = market_listing_queries(confirm.get("car") or {}, place, market.listing_templates,
                                                        cfg.plan.listing_queries_per_run, market.state_templates_max,
                                                        random.Random(seed))
        trade_in = [q for q in fixed_queries(confirm.get("car") or {}, market.trade_in_templates) if q not in listing]
        listing += trade_in  # D2: always searched, US-wide
        groups.update({q: "us" for q in trade_in})
    else:
        listing, empty = listing_queries(confirm.get("car") or {}, place,
                                         market.listing_templates, cfg.plan.listing_queries_per_run, random.Random(seed))
    damage = damage_findings(findings)
    tyres = tyres_to_judge(findings, cfg.plan.tyre_ok_score)
    new_price, _ = listing_queries(confirm.get("car") or {}, {"city": confirm.get("city"), "state": confirm.get("state")},
                                   market.new_price_templates, cfg.plan.new_price_queries_per_run, random.Random(seed))
    queries = {"listing": listing, "new_price": new_price, "listing_seed": seed, "llm_called": bool(damage or tyres),
               "parts": [], "tyres": [], "tyres_not_seen": tyres_not_seen(findings), "problems": []}
    if groups is not None:
        queries["query_groups"] = groups  # stage U4: listing query → "state" | "us"
    if len(listing) < cfg.plan.listing_queries_per_run:
        queries["problems"].append(f"{len(listing)} of {cfg.plan.listing_queries_per_run} listing queries"
                                   f" (empty fields: {', '.join(empty) or 'none'})")
    if not queries["llm_called"]:
        return {"request": None, "response": None, "queries": queries}

    system_prompt = load_prompt("plan_searches.system.md")
    user_prompt = build_user_prompt(load_prompt("plan_searches.user.md"),
                                    confirm, damage, tyres, cfg.plan.queries_per_part, extra)
    request = {"node": "plan", "chain": [{"provider": e.provider, "model": e.model} for e in cfg.models.plan_chain],
               "timeout_per_model_sec": cfg.models.plan_timeout_per_model_sec,
               "system_prompt": system_prompt, "user_prompt": user_prompt, "sent_at": _now()}
    answer = ask_chain(cfg.models.plan_chain,
                       lambda entry: [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                       temperature=cfg.models.temperature, timeout_sec=cfg.models.plan_timeout_per_model_sec,
                       thinking_level=None, validate=_validate, emit=emit, callbacks=callbacks, metadata=metadata,
                       max_in_flight=cfg.models.max_calls_in_flight)
    response = {"received_at": _now(), **answer}
    if answer["parsed"] is None:
        queries["problems"].append("every plan model failed")
    else:
        plan, problems = check_plan(answer["parsed"], damage, tyres, cfg.plan.queries_per_part)
        plan["parts"] = add_replace_queries(plan["parts"], confirm.get("car") or {}, getattr(market, "part_replace_template", ""))
        queries.update(plan)
        queries["problems"] += problems
    return {"request": request, "response": response, "queries": queries}


@pinned
def run_plan(run_id: str, claimed: bool = False) -> None:
    if not claimed and not try_claim(run_id):
        log.warning("plan already running for %s", run_id)
        return
    try:
        _run_plan_inner(run_id)
    except Exception as exc:
        log.exception("run_plan failed for %s", run_id)
        append_event(run_id, "plan", "node_failed", {"error": f"Unexpected error: {exc}"})
    finally:
        with _running_lock:
            _running.discard(run_id)


def _us_extra(run_id: str, confirm: dict, emit) -> dict:
    """Stage U4: what the US plan model gets beyond the car: VIN, miles used, vehicle details (waits for them)."""
    details = wait_for_details(run_id, get_config().vin.details_wait_sec, emit)
    miles = load_result(run_id, "03_verify/miles.json") or {}
    return {"vin": confirm.get("vin"), "miles_used": miles.get("miles_used", confirm.get("miles_user")),
            "vehicle_details": details_lines(details) or ["not available"]}


def _run_plan_inner(run_id: str) -> None:
    confirm = load_result(run_id, "04_confirm.json")
    if confirm is None:
        append_event(run_id, "plan", "node_skipped", {"reason": "Confirm not done"})
        return
    append_event(run_id, "plan", "node_started", {"label": "Planning web searches"})
    problem = car_problem(confirm.get("car") or {})
    if problem:
        append_event(run_id, "plan", "node_failed", {"error": problem})
        return

    findings = ((load_result(run_id, "03_verify/response.json") or {}).get("parsed") or {}).get("findings") or []
    manifest = load_result(run_id, "02_frames/manifest.json")
    if manifest is not None:  # locate category lets damage_findings tell a scratch from a badge
        categories = {i["item_id"]: i.get("category") for i in manifest["items"]}
        findings = [{**f, "category": categories.get(f.get("item_id"))} for f in findings]
    # extra photos (Stage 6): tyre photos replace video tyres, a confident odometer photo sets km; no photos = unchanged
    confirm, findings, _ = apply_photos(confirm, findings, load_photos_answer(run_id), get_config().photos.km_min_confidence)

    emit = lambda msg: append_event(run_id, "plan", "node_progress", {"message": msg})  # noqa: E731
    extra = _us_extra(run_id, confirm, emit) if current_market() == "us" else None
    result = make_plan(confirm, findings, emit=emit,
                       callbacks=langchain_callbacks(run_id, "plan"),
                       metadata={"langfuse_session_id": run_id, "langfuse_trace_name": "plan"}, extra=extra)
    files = []
    for name in ("request", "response", "queries"):
        if result[name] is not None:
            save_result(run_id, f"06_plan/{name}.json", result[name])  # queries.json also fills plan_queries
            files.append(f"06_plan/{name}.json")

    q = result["queries"]
    if q["llm_called"] and result["response"]["parsed"] is None:
        append_event(run_id, "plan", "node_failed", {"error": "Every plan model failed", "files": files})
        return
    total = len(q["listing"]) + len(q.get("new_price") or []) + sum(len(p["queries"]) for p in q["parts"]) + sum(len(t["queries"]) for t in q["tyres"])
    who = result["response"]["answered_by"]["model"] if q["llm_called"] else "no LLM (no damage)"
    append_event(run_id, "plan", "packet", {"from": "plan", "to": "search", "label": f"{total} queries"})
    append_event(run_id, "plan", "node_done", {
        "summary": f"{total} queries ({len(q['listing'])} listing, {len(q.get('new_price') or [])} new price, {len(q['parts'])} parts, "
                   f"{len(q['tyres'])} tyres) by {who}; {len(q['problems'])} problems",
        "files": files})
