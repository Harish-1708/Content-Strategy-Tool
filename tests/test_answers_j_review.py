"""ANSWERS J, developer review (30 Dec 2026). Every store, page and message here is made up.

R1  the pronoun "one" ("the one you will reach for", "one of the best") is not a count: it never turns a true sentence into one that needs a "1" in the catalogue
R2  the catalogue text has no joins that make a count nobody states: the last price of one product or variant never runs into the next title or option, nor the end of one product into the start of the next
R3  "per day" alone is also how a PRICE is written ("$5 per day plan"): it is a daily cap only beside a word that says so
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel.ai import provider_health as PH                                                    # noqa: E402

PRODUCTS = {
    "overalls-navy": {"title": "Brandx - Navy", "product_type": "Overalls", "body_text": "Six pockets, adjustable straps. 95% organic cotton, 5% spandex.", "tags": [],
                      "variants": [{"options": [{"name": "Color", "value": "Navy"}], "price": 79.0}]},
    "kids-navy": {"title": "Kids Brandx - Navy", "product_type": "Overalls", "body_text": "5 pockets and a hidden zip.", "tags": [],
                  "variants": [{"options": [{"name": "Color", "value": "Navy"}], "price": 9.5}]},
}


def test_r1_the_pronoun_one_is_not_a_count():
    for sentence in ("The one you will reach for, in Navy at $79.", "Brandx is one of the softest overalls, in Navy at $79.", "No one wears Brandx like this, in Navy at $79."):
        ok, why, _m = BR.catalogue_check(sentence, PRODUCTS, ["Brandx"])
        assert ok is True, (sentence, why)


def test_r1_one_in_front_of_a_counted_thing_is_still_a_count():
    ok, why, missing = BR.catalogue_check("Brandx have one pocket.", PRODUCTS, ["Brandx"])
    assert ok is False and missing == ["1 pocket"]                                                    # the catalogue counts pockets (six, 5), never one
    assert BR.catalogue_check("Brandx have six pockets.", PRODUCTS, ["Brandx"])[0] is True


def test_r2_no_price_runs_into_the_next_title_or_option():
    blob = BR.catalogue_blob(PRODUCTS)
    assert re.search(r"(?<![\d.])\d{1,3}\s+(?:[a-z-]+\s+){0,2}kids", blob) is None                    # "79 kids brandx": the end of one product and the start of the next
    assert re.search(r"(?<![\d.])\d{1,3}\s+(?:[a-z-]+\s+){0,2}brandx", blob) is None                  # "79 brandx": the end of one copy of the text and the start of the next


def test_r3_a_price_written_per_day_is_not_a_daily_cap():
    assert PH.classify("402 payment required: $5 per day plan, add credits") == "credits"
    assert PH.classify("429 free-models-per-day limit exceeded; add 10 credits to unlock") == "rate_limited"
    assert PH.classify("Daily limit reached") == "rate_limited"
    assert PH.classify("rate limit per day exceeded") == "rate_limited"
    assert PH.classify("HTTP 404 model not found per day") == "dead"


def test_r2_the_end_of_a_product_with_no_variants_never_runs_into_the_next_title():
    products = {"a": {"title": "Cap", "product_type": "Hat", "body_text": "Limited run of 12", "tags": [], "variants": []},
                "b": {"title": "Pockets Tee", "product_type": "Shirt", "body_text": "A plain tee", "tags": [], "variants": []},
                "c": {"title": "Tote", "product_type": "Bag", "body_text": "4 pockets inside", "tags": [], "variants": []}}
    ok, why, missing = BR.catalogue_check("The Cap has 12 pockets.", products, ["Brandx"])
    assert ok is False and missing == ["12 pockets"]                                                  # the catalogue counts pockets (4); "12 pockets tee" was only a join of two products
