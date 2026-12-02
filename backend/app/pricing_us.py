"""US price calculator (owner, 28 Nov 2026): separate from India's app/pricing.py so a change to one never touches the
other. Pure: no config reads, no database, no events. Every number is a figure Python already checked in its snippet.

Method (owner, 28 Nov):
- New price = the car's **original MSRP** (its model year and trim), not today's price of a trim that may be gone.
- Value kept per year from each listing = (listing / original MSRP) ^ (1 / listing age); fair value = original MSRP ×
  kept ^ car age (median → average of the top rates, as India). A listing at or above the MSRP is dropped.
- Repairs by what verify said to do: a minor / cosmetic repair uses repair-job prices only (low end of each range);
  a moderate repair the median repair job; a replacement part + labour. No mixing of part prices into a scratch fix.
- Two prices: US-wide (every listing) and the state's (state-query listings only), shown only with enough listings.

Stage E2 (owner 28 Nov, run r_rbuwdpwkd6sw gave "$17,600 to $17,600"):
- MSRP: labelled figures with match "exact" only (a VIN trim like "LE/SE/XLE/XSE" counts every trim it lists);
  an "MSRP" below the highest same-year used price is impossible and dropped (e.g. Autotrader TSRP read as MSRP).
- Listing pool adds private-party and dealer-retail valuations (trade-in stays out: always the lowest).
- Miles: each listing with stated miles is moved toward the car's miles at settings["miles_per_mile"] $ per mile.
- Range = 25th to 75th percentile of the per-listing fair values (never one number: at least settings["min_range_pct"]
  wide). Keys "median" / "max" kept for the report and node tables: they now hold the low and the high end.
"""
from __future__ import annotations

from statistics import median

LISTING_TYPES = ("single_listing", "range", "private_party", "dealer_retail")  # E2: + valuations
MSRP_TYPES = ("msrp", "invoice")  # preferred first
LIGHT = ("cosmetic", "minor")  # severities whose repair uses the low end of repair-job prices


def mid(f: dict) -> float:
    return sum(f["inr"]) / len(f["inr"])  # "inr" = the figure's amounts in the run's currency (key shared with extract)


def _low(f: dict) -> float:
    return min(f["inr"])


def usd(v: float) -> str:
    return f"${v:,.0f}"


def original_msrp(figures: list[dict], car: dict) -> dict | None:
    """The car's original MSRP: msrp figures (invoice only when there is no msrp) of the car's model year (or with no
    year stated); trim match exact first, else a trim containing it, else the median of every trim found."""
    figs = [f for f in figures if f["group"] == "new_price" and f.get("type") in MSRP_TYPES]
    if any("match" in f for f in figs):  # stage E2: labelled extract; other trims stay in figures for depreciation
        figs = [f for f in figs if f.get("match") == "exact"] or figs
    floor = max((mid(f) for f in figures if f["group"] == "listing" and f.get("type") in LISTING_TYPES
                 and f.get("year") == car.get("year")), default=0)
    figs = [f for f in figs if mid(f) > floor]  # a car is never cheaper new than used years later
    if not figs:
        return None
    kind = next(t for t in MSRP_TYPES if any(f["type"] == t for f in figs))
    figs = [f for f in figs if f["type"] == kind]
    year = car.get("year")
    same_year = [f for f in figs if f.get("year") == year]
    figs = same_year or [f for f in figs if not isinstance(f.get("year"), int)]
    if not figs:
        return None
    v = str(car.get("variant") or "").strip().lower()
    trims = {t.strip() for t in v.split("/") if t.strip()}  # vPIC may give several: "LE/SE/XLE/XSE"
    names = [str(f.get("variant") or "").strip().lower() for f in figs]
    exact = [f for f, n in zip(figs, names) if v and (n == v or n in trims)]
    matched = exact or [f for f, n in zip(figs, names) if v and v in n]
    use = matched or figs
    return {"value": median(mid(f) for f in use), "type": kind, "year": year if same_year else None,
            "variant_matched": bool(matched), "variant_match": "exact" if exact else "contains" if matched else "none",
            "sources": [f["source"] for f in use]}


def yearly_rates(figures: list[dict], msrp: float, current_year: int, min_age: int, car_miles: float | None = None,
                 per_mile: float = 0) -> tuple[list[dict], list[dict]]:
    """Per listing with a stated year: value kept per year against the original MSRP. Dropped: younger than min_age,
    at or above the MSRP, the same car twice (same year, price and miles). Stage E2: a listing with stated miles is
    first moved toward the car's miles (price + (listing miles − car miles) × per_mile, never below half its price)."""
    out, dropped = [], []
    seen: dict[tuple, str] = {}
    for f in figures:
        if f["group"] != "listing" or f.get("type") not in LISTING_TYPES or not isinstance(f.get("year"), int):
            continue
        age, price = current_year - f["year"], mid(f)
        base = {"source": f["source"], "year": f["year"], "price": price}
        if age < max(1, min_age):
            dropped.append({**base, "reason": f"under {max(1, min_age)} years old"})
            continue
        if price >= msrp:
            dropped.append({**base, "reason": "at or above the original MSRP"})
            continue
        key = (f["year"], round(price), f.get("miles"))
        if key in seen:
            dropped.append({**base, "reason": f"duplicate of {seen[key]}"})
            continue
        seen[key] = f["source"]
        adj = 0.0
        if per_mile and car_miles and isinstance(f.get("miles"), (int, float)):
            adj = max((f["miles"] - car_miles) * per_mile, -price / 2)
        out.append({**base, "age": age, "rate": ((price + adj) / msrp) ** (1 / age), "query_group": f.get("query_group"),
                    **({"miles": f["miles"], "miles_adjust": round(adj)} if adj else {}),
                    **({"type": f["type"]} if f.get("type") != "single_listing" else {})})
    return out, dropped


def repair_cost(figs: list[dict], action: str | None, severity: str | None) -> dict | None:
    """One part's cost from its figures, by what verify said to do. None when it has no figures at all.
    Owner 28 Nov: cosmetic / minor damage is always repaired (buffing, touch up, PDR, chip repair), never replaced."""
    if not figs:
        return None
    by = lambda *types: [f for f in figs if f.get("type") in types]  # noqa: E731
    jobs, parts, labour = by("repair_total"), by("part_price"), by("labour")
    if action == "replace" and severity not in LIGHT:
        if parts and labour:
            return {"cost": median(mid(f) for f in parts) + median(mid(f) for f in labour),
                    "basis": "part + labour (median of each)", "used": parts + labour}
        if jobs:
            return {"cost": median(mid(f) for f in jobs), "basis": "replacement job (median)", "used": jobs}
        if parts:
            return {"cost": median(mid(f) for f in parts), "basis": "part only (no labour price found)", "used": parts}
    else:
        light = severity in LIGHT
        for chosen, name in ((jobs, "repair job"), (labour, "labour")):
            if chosen:
                cost = median(_low(f) for f in chosen) if light else median(mid(f) for f in chosen)
                return {"cost": cost, "used": chosen,
                        "basis": f"{name}, low end of each price ({severity})" if light else f"{name} (median)"}
    return {"cost": median(mid(f) for f in figs), "basis": "estimate: mixed prices", "used": figs}


def repairs(figures: list[dict], tyres: list[dict], parts: list[dict], minor_wear: int) -> dict:
    """Cost per damaged part (repair_cost) and per tyre marked replace (median tyre price), plus the fixed deduction
    per tyre the plan marked minor_wear. parts: plan's parts [{part, action, severity}]."""
    info = {p.get("part"): p for p in parts}
    groups: dict[str, list[dict]] = {}
    for f in figures:
        if f["group"] not in ("listing", "new_price"):
            groups.setdefault(f["group"], []).append(f)
    items = []
    for group, figs in groups.items():
        p = info.get(group)
        r = (repair_cost(figs, p.get("action"), p.get("severity")) if p
             else {"cost": median(mid(f) for f in figs), "basis": "tyre price (median)", "used": figs})
        values = [mid(f) for f in r["used"]]
        items.append({"for": group, "cost": r["cost"], "min": min(values), "max": max(values), "figures": len(values),
                      "basis": r["basis"], "note": f"{r['basis']}; {len(values)} prices, up to {usd(max(values))}",
                      "sources": sorted({f["url"] for f in r["used"]})})
    items += [{"for": t.get("item_id"), "cost": minor_wear, "fixed": "minor_wear (config)"}
              for t in tyres if t.get("tier") == "minor_wear"]
    return {"items": items, "total": sum(i["cost"] for i in items)}


def _round(x: float) -> int:
    return int(round(x / 100) * 100)  # US prices to the nearest $100


def _quantile(values: list[float], q: float) -> float:
    v = sorted(values)
    pos = (len(v) - 1) * q
    lo = int(pos)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (pos - lo)


def value_range(values: list[float], min_pct: float) -> dict:
    """{"median": low end, "max": high end, "mid"}: 25th–75th percentile, at least min_pct of the middle wide."""
    low, high, middle = _quantile(values, 0.25), _quantile(values, 0.75), median(values)
    if middle and (high - low) / middle < min_pct:
        low, high = middle * (1 - min_pct / 2), middle * (1 + min_pct / 2)
    return {"median": low, "max": high, "mid": middle}


def price_report(figures: list[dict], queries: dict, car: dict, current_year: int, settings: dict) -> dict:
    """settings: min_listings_with_year, max_from_top, min_listing_age, tyre_minor_wear_deduction."""
    msrp = original_msrp(figures, car)
    rep = repairs(figures, queries.get("tyres") or [], queries.get("parts") or [], settings["tyre_minor_wear_deduction"])
    base = {"new_price": msrp, "repairs": rep}
    if msrp is None:
        return {**base, "status": "unavailable", "reason": "no original MSRP found for this model year"}
    rates, dropped = yearly_rates(figures, msrp["value"], current_year, settings.get("min_listing_age", 1),
                                  settings.get("car_miles"), settings.get("miles_per_mile", 0))
    base["listings_used"], base["listings_dropped"] = rates, dropped
    if len(rates) < settings["min_listings_with_year"]:
        return {**base, "status": "unavailable", "listings_short": True,
                "reason": f"{len(rates)} listings with a year, need {settings['min_listings_with_year']}"}
    r = [x["rate"] for x in rates]
    age = max(0, current_year - int(car["year"]))
    # stage E2: the range is the spread of the per-listing fair values (25th–75th percentile), not median → top-3
    fair = value_range([msrp["value"] * x ** age for x in r], settings.get("min_range_pct", 0))
    kept = {k: (v / msrp["value"]) ** (1 / age) if age else 1.0 for k, v in fair.items()}
    return {**base, "status": "ok", "car_age_years": age, "yearly_value_kept": kept,
            "fair_value": {k: _round(v) for k, v in fair.items()},
            "after_repairs": {k: _round(v - rep["total"]) for k, v in fair.items()}}


def state_figures(figures: list[dict]) -> list[dict]:
    """Figures for the state price: listings found by a {state} query, plus every new-price and repair figure."""
    return [f for f in figures if f["group"] != "listing" or f.get("query_group") == "state"]


def two_prices(figures: list[dict], queries: dict, car: dict, current_year: int, settings: dict,
               state: str | None) -> dict:
    """US-wide price + the state's (07-us-market.md §8). The state's message says the real reason: "Not enough
    listings in Texas" only when listings are short; otherwise the reason itself (e.g. no original MSRP)."""
    out = price_report(figures, queries, car, current_year, settings)
    if not state:
        return {**out, "state": None}
    st = price_report(state_figures(figures), queries, car, current_year, settings)
    if st["status"] == "ok":
        return {**out, "state": {**st, "name": state}}
    reason = f"Not enough listings in {state}" if st.get("listings_short") else f"{state} price unavailable: {st['reason']}"
    return {**out, "state": {"status": "unavailable", "name": state, "reason": reason, "detail": st.get("reason"),
                             "listings_used": st.get("listings_used") or []}}


# --- D4 (owner 1–2 Dec 2026, docs/backend/11-dealer-offer.md): the dealer offer. Pure. ---
# min = trade-in (else private party × ratio, dealer retail × ratio, ≥ min_listings same-year listings × ratio)
#       − the median repair of every damaged part − tyres;
# max = the first of private party, dealer retail, listings that is above min + highest repairs + gap, minus the
#       highest repairs and tyres; else min + gap. gap = max(gap_min, gap_pct × min). Guide values are moved to the
#       car's miles (typical_miles_per_year); condition "good", "fair" when verify found moderate or worse damage.

KINDS = {"trade_in": ("listing", "trade_in"), "private_party": ("listing", "private_party"),
         "dealer_retail": ("listing", "dealer_retail"), "average": ("listing", "average"),
         "listings": ("listing", "single_listing"), "msrp": ("new_price", "msrp")}
GUIDES = ("trade_in", "private_party", "dealer_retail", "average")
CONDITION_WORDS = {"outstanding": "excellent", "clean": "good", "average": "fair", "rough": "poor", "very good": "very_good"}
REPLACE_WORK = ("new_part", "used_part")
REPAIR_WORK = ("buffing", "touch_up", "scratch_repair", "dent_repair", "repaint", "chip_repair", "full_repair_job", "labour")
OFF_MATCH = ("other_part", "other_position", "not_a_price")
HEAVY = ("moderate", "severe")


def _median(values: list[float]) -> float:
    return median(values)


def _condition(f: dict) -> str | None:
    c = str(f.get("condition") or "").strip().lower().replace("-", " ")
    return CONDITION_WORDS.get(c, c.replace(" ", "_")) if c else None


def market_values(kept: list[dict], car: dict, current_year: int, car_miles: float | None, per_mile: float,
                  typical_per_year: int, wanted_condition: str) -> dict:
    """Every value of the car's own year by kind (exact trim first, else every trim), miles-moved, with its source.
    {kind: {"n", "low", "high", "median", "rows": [{value, price, trim, miles, condition, url}]}} (kinds with values)."""
    year = car.get("year")
    age = max(1, current_year - int(year)) if str(year or "").isdigit() else 1
    typical = typical_per_year * age
    out: dict[str, dict] = {}
    for kind, (group, ftype) in KINDS.items():
        rows = [f for f in kept if f.get("group") == group and f.get("type") == ftype and str(f.get("year")) == str(year)]
        if any(f.get("match") == "exact" for f in rows):
            rows = [f for f in rows if f.get("match") == "exact"]
        if kind in GUIDES and any(_condition(f) == wanted_condition for f in rows):
            rows = [f for f in rows if _condition(f) in (wanted_condition, None)]
        seen, items = set(), []
        for f in rows:
            price = mid(f)
            key = (round(price), f.get("url"), f.get("variant") or f.get("trim"), _condition(f))
            if key in seen:
                continue
            seen.add(key)
            adj = 0.0
            if per_mile and car_miles:
                if kind in GUIDES:
                    adj = (typical - car_miles) * per_mile
                elif kind == "listings" and isinstance(f.get("miles"), (int, float)):
                    adj = (f["miles"] - car_miles) * per_mile
                adj = max(adj, -price / 2)
            items.append({"value": price + adj, "price": price, "miles_adjust": round(adj),
                          "trim": f.get("variant") or f.get("trim"), "miles": f.get("miles"),
                          "condition": _condition(f), "url": f.get("url")})
        if items:
            v = [i["value"] for i in items]
            out[kind] = {"n": len(v), "low": min(v), "high": max(v), "median": _median(v),
                         "rows": sorted(items, key=lambda i: i["value"])}
    return out


def _amounts(f: dict, parse) -> list[int]:
    if f.get("inr"):
        return list(f["inr"])
    texts = f.get("price_text") or []
    texts = [texts] if isinstance(texts, str) else texts
    return [a for a in (parse(t) for t in texts) if a is not None]


def part_costs(figures: dict, queries: dict, parse, outlier: float) -> list[dict]:
    """Per damaged part: repair (median of the repair prices found) and its real highest (tops of each price, open-ended
    and > outlier × median top left out, capped at the median replacement), replacement (median and highest), and every
    price behind them. Read from kept and rejected figures of the part's group (repeated prices once)."""
    all_figs = (figures.get("kept") or []) + (figures.get("rejected") or [])
    out = []
    for job in queries.get("parts") or []:
        part = job.get("part")
        repair, replace, seen = [], [], set()
        for f in all_figs:
            if f.get("group") != part or f.get("match") in OFF_MATCH or f.get("car_specific") == "other_car":
                continue
            amounts = _amounts(f, parse)
            texts = f.get("price_text") or []
            key = (f.get("source"), tuple(texts) if isinstance(texts, list) else texts)
            if not amounts or key in seen:
                continue
            seen.add(key)
            row = {"text": " – ".join(texts) if isinstance(texts, list) else str(texts), "work": f.get("work"),
                   "low": min(amounts), "top": max(amounts), "mid": sum(amounts) / len(amounts), "url": f.get("url"),
                   "source": f.get("source"), "open_ended": any("+" in str(t) or " up" in str(t).lower() for t in texts)}
            if f.get("work") in REPLACE_WORK or (not f.get("work") and f.get("type") == "part_price"):
                replace.append(row)
            elif f.get("work") in REPAIR_WORK or f.get("type") in ("repair_total", "labour"):
                repair.append(row)
        tops = [r["top"] for r in repair if not r["open_ended"]]
        real = [t for t in tops if t <= median(tops) * outlier] if tops else []
        rep_median = median(r["mid"] for r in repair) if repair else None
        repl_median = median(r["mid"] for r in replace) if replace else None
        rep_high = max(real) if real else rep_median
        if rep_high is not None and repl_median is not None:
            rep_high = min(rep_high, repl_median)  # a repair never costs more than replacing the part
        if rep_median is not None and rep_high is not None:
            rep_median = min(rep_median, rep_high)
        if rep_median is None:  # no repair price: the replacement is what it costs
            rep_median = rep_high = repl_median
        out.append({"for": part, "issue": job.get("issue"), "severity": job.get("severity"), "action": job.get("action"),
                    "repair": rep_median, "repair_high": rep_high, "replace": repl_median,
                    "replace_high": max(r["top"] for r in replace) if replace else None,
                    "repair_prices": sorted(repair, key=lambda r: r["mid"]),
                    "replace_prices": sorted(replace, key=lambda r: r["mid"])})
    return out


def dealer_offer(figures: dict, queries: dict, car: dict, current_year: int, car_miles: float | None, per_mile: float,
                 dealer: dict, tyre_items: list[dict], parse) -> dict:
    """The offer range a dealer would pay (method above). dealer: markets.us.dealer as a dict. tyre_items: the tyre
    lines of repairs() (taken off both ends)."""
    severities = {str(p.get("severity") or "").lower() for p in queries.get("parts") or []}
    condition = "fair" if severities & set(HEAVY) else "good"
    values = market_values(figures.get("kept") or [], car, current_year, car_miles, per_mile,
                           dealer["typical_miles_per_year"], condition)
    parts = part_costs(figures, queries, parse, dealer["repair_outlier"])
    tyres = sum(i["cost"] for i in tyre_items)
    rep_mid = sum(p["repair"] or 0 for p in parts) + tyres
    rep_high = sum(p["repair_high"] or 0 for p in parts) + tyres
    base = {"condition": condition, "values": values,
            "deductions": {"items": parts, "tyres": tyre_items, "repair_total": rep_mid, "repair_high_total": rep_high,
                           "unpriced": [p["for"] for p in parts if p["repair"] is None]}}
    ladder = [("trade_in", 1.0), ("private_party", dealer["private_party_ratio"]),
              ("dealer_retail", dealer["dealer_retail_ratio"]), ("listings", dealer["dealer_retail_ratio"])]
    start = None
    for kind, ratio in ladder:
        v = values.get(kind)
        if v and (kind != "listings" or v["n"] >= dealer["min_listings"]):
            start = {"source": kind, "value": v["median"], "ratio": ratio, "start": v["median"] * ratio}
            break
    if start is None:
        return {**base, "status": "unavailable", "reason": "not enough market data for this car (no trade-in, private "
                "party or dealer retail value, and fewer than "
                f"{dealer['min_listings']} listings of its year)"}
    low = start["start"] - rep_mid
    gap = max(dealer["gap_min"], dealer["gap_pct"] * low)
    high, high_source = low + gap, "min + gap"
    for kind in ("private_party", "dealer_retail", "listings"):
        v = values.get(kind)
        if not v or (kind == "listings" and v["n"] < dealer["min_listings"]):
            continue
        if v["median"] > low + rep_high + gap:
            high, high_source = v["median"] - rep_high, kind
            break
    low_r, high_r = _round(low), _round(high)
    return {**base, "status": "ok", "low": low_r, "high": max(high_r, low_r), "gap": gap,
            "min": {**start, "minus_repairs": rep_mid}, "max": {"source": high_source,
                                                               "minus_repairs": rep_high if high_source != "min + gap" else None}}
