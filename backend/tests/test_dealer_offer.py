"""D4 (owner 1–2 Dec 2026, docs/backend/11-dealer-offer.md): the US dealer offer (app/pricing_us.py). Pure."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import UsMarketConfig
from app.extract import parse_usd
from app.pricing_us import dealer_offer, part_costs

CAR = {"year": 2017, "make": "TOYOTA", "model": "Camry", "variant": "SE"}
DEALER = UsMarketConfig().dealer.model_dump()
NO_PARTS = {"parts": [], "tyres": []}
BUMPER = {"parts": [{"part": "front_bumper", "issue": "scratch", "severity": "minor", "action": "repair"}]}


def _v(kind, price, year=2017, **kw):
    return {"group": "listing", "type": kind, "inr": [price], "year": year, "url": f"u{price}", "match": "exact", **kw}


def _offer(kept, queries=NO_PARTS, rejected=(), miles=None, tyres=()):
    return dealer_offer({"kept": list(kept), "rejected": list(rejected)}, queries, CAR, 2026, miles, 0.05, DEALER,
                        list(tyres), parse_usd)


def test_defaults_are_the_owners():
    assert (DEALER["private_party_ratio"], DEALER["dealer_retail_ratio"], DEALER["gap_pct"], DEALER["gap_min"]) == \
        (0.72, 0.67, 0.10, 800)


def test_trade_in_start_and_private_party_high_end():
    o = _offer([_v("trade_in", 8900), _v("trade_in", 10900), _v("private_party", 12400), _v("private_party", 14400)])
    assert (o["status"], o["low"], o["high"]) == ("ok", 9900, 13400)
    assert o["min"]["source"] == "trade_in" and o["max"]["source"] == "private_party"


def test_fallbacks_are_converted():
    o = _offer([_v("private_party", 12500)])
    assert (o["min"]["source"], o["min"]["ratio"], o["low"], o["high"]) == ("private_party", 0.72, 9000, 12500)
    two = _offer([_v("single_listing", 14000), _v("single_listing", 16000)])
    assert two["status"] == "unavailable" and "not enough market data" in two["reason"]
    o = _offer([_v("single_listing", 14000), _v("single_listing", 15500), _v("single_listing", 16000)])
    assert (o["min"]["source"], o["low"], o["high"]) == ("listings", 10400, 15500)  # 15,500 x 0.67


def test_high_end_is_min_plus_gap_when_nothing_is_above_the_line():
    o = _offer([_v("trade_in", 10000), _v("private_party", 10500)])
    assert (o["low"], o["high"], o["max"]["source"]) == (10000, 11000, "min + gap")
    small = _offer([_v("trade_in", 5000)])
    assert small["high"] == 5800  # gap never below $800


def test_repairs_median_at_low_end_highest_at_high_end():
    kept = [_v("trade_in", 9000), _v("private_party", 11000),
            {"group": "front_bumper", "type": "repair_total", "inr": [300, 1000], "price_text": ["$300", "$1,000"], "source": "S1"},
            {"group": "front_bumper", "type": "repair_total", "inr": [150, 500], "price_text": ["$150", "$500"], "source": "S2"}]
    rejected = [{"group": "front_bumper", "work": "new_part", "match": "other_work", "price_text": ["$1,200"], "source": "S3"},
                {"group": "front_bumper", "work": "new_part", "match": "other_work", "price_text": ["$1,600"], "source": "S4"},
                {"group": "front_bumper", "work": "new_part", "match": "other_part", "price_text": ["$9,000"], "source": "S5"}]
    o = _offer(kept, BUMPER, rejected)
    part = o["deductions"]["items"][0]
    assert (part["repair"], part["repair_high"], part["replace"], part["replace_high"]) == (487.5, 1000, 1400, 1600)
    assert (o["low"], o["high"]) == (8500, 10000)  # 9,000 − 487.5; 11,000 − 1,000


def test_repair_never_above_replacement_and_repeated_once():
    figs = {"kept": [{"group": "front_bumper", "type": "repair_total", "inr": [2000], "price_text": ["$2,000"], "source": "S1"},
                     {"group": "front_bumper", "type": "repair_total", "inr": [2000], "price_text": ["$2,000"], "source": "S1"}],
            "rejected": [{"group": "front_bumper", "work": "new_part", "match": "other_work", "price_text": ["$1,400"], "source": "S3"}]}
    part = part_costs(figs, BUMPER, parse_usd, 3)[0]
    assert len(part["repair_prices"]) == 1 and part["repair_high"] == 1400 and part["repair"] == 1400


def test_guides_move_to_the_cars_miles_and_tyres_come_off_both_ends():
    o = _offer([_v("trade_in", 9900)], miles=127089, tyres=[{"for": "L6", "cost": 50}])
    assert o["values"]["trade_in"]["rows"][0]["miles_adjust"] == round((12000 * 9 - 127089) * 0.05)  # -954
    assert o["low"] == 8900  # 9,900 − 954 − 50


def test_condition_and_exact_trim():
    vals = [_v("trade_in", 9815, condition="fair"), _v("trade_in", 10740, condition="good"),
            _v("trade_in", 11440, condition="excellent"), _v("trade_in", 9050, match="same_model_other_trim")]
    assert _offer(vals)["low"] == 10700  # good, exact trim only
    heavy = {"parts": [{"part": "door", "severity": "moderate", "action": "repair"}]}
    assert _offer(vals, heavy)["low"] == 9800  # fair when the damage is moderate or worse (door: no price found)
    assert _offer([_v("trade_in", 9000, year=2016)])["status"] == "unavailable"  # another year never counts


def test_report_shows_the_offer_not_the_retail_value():
    from app.report import build_report
    offer = _offer([_v("trade_in", 8900), _v("trade_in", 10900), _v("private_party", 12400), _v("private_party", 14400)])
    price = {"status": "ok", "currency": "USD", "repairs": {"items": [], "total": 0}, "new_price": {"value": 1, "type": "msrp", "sources": []},
             "yearly_value_kept": {"median": 0.9, "max": 0.9}, "after_repairs": {"median": 1, "max": 2},
             "fair_value": {"median": 1, "max": 2}, "listings_used": [], "car_age_years": 9, "offer": offer}
    confirm = {"car": CAR, "plate": None, "city": None, "state": "Arizona", "odometer_km": None, "changed": [], "skipped": [],
               "vin": "4T1BF1FK0HU397022", "miles_user": 127089}
    us = {"miles": {"miles_user": 127089, "miles_used": 127089, "source": "you"}, "vin_match": None, "details": None}
    r = build_report({"confirm": confirm, "verify": {}, "price": price, "us": us})
    p = r["price"]
    assert (p["scope"], p["low"], p["high"], p["min_source"], p["max_source"]) == ("dealer offer", 9900, 13400, "trade_in", "private_party")
    assert "new_price" not in p and "listings_used" not in p and p["values"]["trade_in"]["n"] == 2  # retail check stays out
    assert not any(s.startswith("Miles:") for s in r["condition_summary"])  # shown once, in the price card
