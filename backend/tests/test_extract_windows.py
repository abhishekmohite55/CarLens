"""D3 (owner 2 Dec 2026): the US price-window trim (app/extract.py). Pure."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.extract import clean_text, real_amounts, render_trimmed, trim_windows, window_trim

AUTOTRADER = ("Image 4: Used 2017 Toyota Camry SE Used### 2017 Toyota Camry SE 114K mi 13,494 See payment Good Price "
              "Dealer Fees Included Sponsored by Matick Toyota (586) 868-4685 Check Availability Price Drop -$229 "
              "2017 Camry LE 75,099 mi $337/mo Cars Under $5,000 save up to $1,500")


def test_real_amounts_skip_miles_payments_and_noise():
    assert [a["value"] for a in real_amounts(clean_text(AUTOTRADER))] == [13494]  # no "$" needed


def test_window_keeps_the_car_and_its_miles_and_drops_junk():
    w = window_trim(AUTOTRADER)
    assert "2017 Toyota Camry SE 114K mi 13,494" in w
    assert "See payment" not in w and "868-4685" not in w and "Check Availability" not in w
    assert window_trim("no prices here") == ""


def test_trim_windows_every_priced_result_once_per_group_with_url():
    search = {"queries": [
        {"kind": "listing", "group": "us", "results": [
            {"url": "https://www.autotrader.com/a", "title": "Used 2017 Camry", "content": AUTOTRADER, "score": 0.5},
            {"url": "https://x.com/none", "title": "No price", "content": "nothing", "score": 0.9}]},
        {"kind": "listing", "group": "state", "results": [
            {"url": "https://www.autotrader.com/a", "title": "Used 2017 Camry", "content": AUTOTRADER, "score": 0.5}]}]}
    t = trim_windows(search, {})
    assert t["stats"]["kept"] == 1 and t["stats"]["dropped_no_price"] == 1 and t["stats"]["dropped_duplicate"] == 1
    item = t["groups"][0]["items"][0]
    assert item["url"] == "https://www.autotrader.com/a" and t["sources"]["S1"]["query_group"] == "us"
    assert "   URL: https://www.autotrader.com/a" in render_trimmed("CAR", t)
