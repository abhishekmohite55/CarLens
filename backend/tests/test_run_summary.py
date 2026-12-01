"""Demo UI U2 (docs/frontend/14-demo-ui.md): the facts My runs shows for each run. Pure, runs anywhere."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.run_index import run_summary


def test_from_report():
    report = {"vehicle": {"year": 2017, "make": "TOYOTA", "model": "Camry", "variant": "SE", "state": "Arizona",
                          "miles_used": 127089},
              "price": {"status": "ok", "low": 14400, "high": 15800, "currency": "USD"},
              "damage": [{"item_id": "L1"}, {"item_id": "L3", "frame": "02_frames/L3.jpg"}]}
    assert run_summary(report, {"car": {"year": 1999}}) == {
        "car": {"year": 2017, "make": "TOYOTA", "model": "Camry", "variant": "SE"}, "state": "Arizona",
        "miles": 127089, "damages": 2, "thumbnail": "02_frames/L3.jpg",
        "price": {"low": 14400, "high": 15800, "currency": "USD"}}


def test_unpriced_report_has_no_price():
    out = run_summary({"vehicle": {}, "price": {"status": "unavailable", "reason": "x"}, "damage": []}, None)
    assert "price" not in out and "thumbnail" not in out and out["damages"] == 0


def test_confirm_only_and_nothing():
    assert run_summary(None, {"car": {"year": 2020, "make": "MAZDA", "model": "CX-5"}, "state": "TX", "miles_user": 50000}) == {
        "car": {"year": 2020, "make": "MAZDA", "model": "CX-5", "variant": None}, "state": "TX", "miles": 50000}
    assert run_summary(None, None) == {}


def test_thumbnail_is_the_sharpest_badge_frame():
    manifest = {"items": [{"sharpest": {"file": "L1_windshield_001.03s_sharp846.jpg", "sharpness": 900}},
                          {"sharpest": {"file": "L2_model_badge_001.03s_sharp846.jpg", "sharpness": 846}},
                          {"sharpest": {"file": "L6_model_badge_010.90s_sharp1683.jpg", "sharpness": 1683}},
                          {"skipped": "no frames"}]}
    report = {"vehicle": {}, "price": {}, "damage": [{"frame": "02_frames/L3.jpg"}]}
    assert run_summary(report, None, manifest)["thumbnail"] == "02_frames/L6_model_badge_010.90s_sharp1683.jpg"
    assert run_summary(report, None, {"items": []})["thumbnail"] == "02_frames/L3.jpg"  # no badge: first damage frame
    assert run_summary(None, None, manifest) == {"thumbnail": "02_frames/L6_model_badge_010.90s_sharp1683.jpg"}
