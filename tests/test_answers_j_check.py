"""ANSWERS J, check of the developer's review (30 Dec 2026). Every store, page and message here is made up.

C1  the developer's "one" guard (R1) kept "one day" and "one more" out of the count check, so "ships in one day, in Navy at $79" was kept as shown by the store; they stay counts
C2  the developer's per-day rule (R3) read only the first line of a message: a 429 whose "free-models-per-day" sits on the next line was not paused; the whole message is read
D1  Harish's decision of 30 Dec 2026: Father's Day, Mother's Day, Christmas (Xmas) and Valentine's Day are gift asks; birthday and anniversary alone are not; the writer and the reviewer read the ask the same way
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel import validators as V                                                             # noqa: E402
from contentintel.ai import provider_health as PH                                                    # noqa: E402

PRODUCTS = {"overalls-navy": {"title": "Brandx - Navy", "product_type": "Overalls", "body_text": "Six pockets, adjustable straps. 95% organic cotton, 5% spandex.", "tags": [],
                              "variants": [{"options": [{"name": "Color", "value": "Navy"}], "price": 79.0}]}}


@pytest.mark.parametrize("sentence", ["Brandx ships in one day, in Navy at $79.", "Navy Brandx, $79, with one more pocket than jeans."])
def test_c1_one_day_and_one_more_are_still_counts_the_store_must_show(sentence):
    ok, why, missing = BR.catalogue_check(sentence, PRODUCTS, ["Brandx"])
    assert ok is False and missing, (sentence, why)


def test_c1_the_pronoun_one_is_still_not_a_count():
    assert BR.catalogue_check("The one you will reach for, in Navy at $79.", PRODUCTS, ["Brandx"])[0] is True


def test_c2_a_daily_cap_on_the_next_line_of_the_message_is_paused_and_a_price_is_not():
    assert PH.classify('Error 429\n{"message": "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock"}') == "rate_limited"
    assert PH.classify("Error 429:\n tokens per day (tpd): limit 100000") == "rate_limited"
    assert PH.classify("402 payment required\nupgrade to the $5 per day plan") == "credits"


@pytest.mark.parametrize("ask", ["Father's Day campaign", "Fathers Day push", "father\u2019s day ideas", "Mother's Day sale", "mothers day drop", "Christmas ideas", "Xmas drop", "X-mas promo",
                                 "Valentine's Day", "valentines day picks", "A Valentines push"])
def test_d1_each_occasion_is_a_gift_ask_for_the_writer_the_reviewer_and_the_role_check(ask, monkeypatch):
    assert V.self_purchase(ask) is False and BR.ask_role(ask) != "self"
    assert V.SELF_PURCHASE_NOTE not in V.review_prompt({"title": "t", "key_message": "k", "concepts": []}, [], ask=ask)
    monkeypatch.setattr(BR, "claim_lines", lambda *a, **k: "")
    monkeypatch.setattr(BR, "_rules_text", lambda r: "")
    assert V.SELF_PURCHASE_NOTE not in BR.build_prompt(SimpleNamespace(name="Brandx", domain="brandx.example"), ask, [], {}, None, 3)


@pytest.mark.parametrize("ask", ["Birthday sale", "Anniversary week", "A New Year comfort push for first-time buyers", "A motherboard of looks"])
def test_d1_birthday_anniversary_and_first_time_buyers_alone_are_people_buying_for_themselves(ask, monkeypatch):
    assert V.self_purchase(ask) is True and BR.ask_role(ask) == "self"
    assert V.SELF_PURCHASE_NOTE in V.review_prompt({"title": "t", "key_message": "k", "concepts": []}, [], ask=ask)
    monkeypatch.setattr(BR, "claim_lines", lambda *a, **k: "")
    monkeypatch.setattr(BR, "_rules_text", lambda r: "")
    assert V.SELF_PURCHASE_NOTE in BR.build_prompt(SimpleNamespace(name="Brandx", domain="brandx.example"), ask, [], {}, None, 3)
