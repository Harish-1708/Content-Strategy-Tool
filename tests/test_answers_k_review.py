"""ANSWERS K REVIEW (31 Dec 2026): what the developer's review of Answers K final found and fixed.
R1  K9: the catalogue line counted "new to the catalogue" by comparing a date with the date the sync used; the command passes it a LATER clock reading, so the line said "0 new" beside "4 new".
R2  K1: the debug cleaner missed a suggested account when the page writes the "Suggested for you" label BEFORE the account, or when the account's object has an inner object before its names.
R3  K6: an occasion in the ask was found inside other words ("Eastern region" read as Easter).
All names are made up."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel import debug_scrub as DS                                                           # noqa: E402


# ---- R1 / K9 ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r1_the_new_count_does_not_depend_on_the_clock_reading_passed_in(swov, tmp_path):
    from conftest import raw_products
    from contentintel import sync as SY
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    raw = raw_products("swoveralls_full_72.json")
    SY.run_sync(swov, store, raw_products=raw[:70], now="2026-10-19T08:00:00Z")
    SY.confirm_baseline("swoveralls", store, 70, "Owner", "2026-10-19T08:00:00Z")
    res = SY.run_sync(swov, store, raw_products=raw, now="2026-10-20T08:00:00Z")
    assert sum(1 for e in res.events if e["type"] == "new") == 2
    out = SY.record_catalogue_status(store, "swoveralls", res, {}, "2026-10-20T08:03:41Z")           # the command reads the clock again, after the store checks: a later second
    assert "; 2 new to the catalogue this sync" in out[0], out[0]
    quiet = SY.run_sync(swov, store, raw_products=raw, now="2026-10-21T08:00:00Z")
    out = SY.record_catalogue_status(store, "swoveralls", quiet, {}, "2026-10-21T08:00:09Z")
    assert "; 0 new to the catalogue this sync" in out[0], out[0]                                         # a product seen in an earlier sync is not new now


# ---- R2 / K1 ----------------------------------------------------------------------------------------------------------------------------------------------------------------

LABEL_FIRST = ('{"edges":[{"node":{"social_context":"Suggested for you","user":{"pk":"1","username":"other_profile_a","full_name":"Other Person A"}}},'
               '{"node":{"social_context":"Suggested for you","user":{"pk":"2","username":"other_profile_b","full_name":"Other Person B"}}}],'
               '"media":{"user":{"pk":"9","username":"public_creator_one"},"caption":"Overalls video"}}')
INNER_OBJECT = '{"social_context":"Suggested for you","user":{"pk":"1","profile_pic":{"url":"u"},"friendship":{"following":false},"username":"other_profile_c","full_name":"Other Person C"}}'
LABEL_AFTER = ('{"items":[{"user":{"pk":"1","username":"other_profile_d","full_name":"Other Person D","profile_pic_url":"x"},"uuid":"u|1","social_context":"Suggested for you"},'
               '{"user":{"pk":"2","username":"other_profile_e","full_name":"Other Person E"},"uuid":"u|2","social_context":"Suggested for you"}],"media":{"user":{"username":"public_creator_one"}}}')


def test_r2_a_label_written_before_its_account_marks_every_account_of_the_list_including_the_last():
    assert set(DS.shown_accounts(LABEL_FIRST)) == {"other_profile_a", "Other Person A", "other_profile_b", "Other Person B"}       # the creator of the post is not one of them
    assert set(DS.shown_accounts(LABEL_AFTER)) == {"other_profile_d", "Other Person D", "other_profile_e", "Other Person E"}


def test_r2_an_account_object_with_inner_objects_before_its_names_is_still_read():
    assert set(DS.shown_accounts(INNER_OBJECT)) == {"other_profile_c", "Other Person C"}


def test_r2_a_post_s_creator_next_to_a_suggestion_card_is_kept_and_a_card_with_no_label_is_not_read():
    page = '{"media":{"user":{"username":"public_creator_one","friendship":{"a":1}},"caption":"x"}}'
    assert DS.shown_accounts(page) == []
    assert DS.shown_accounts('{"user_card":{"user":{"username":"other_profile_f","friendship_status":{"following":false}}}}') == ["other_profile_f"]


def test_r2_the_whole_page_is_scrubbed_for_each_layout_and_the_post_creator_stays():
    for page in (LABEL_FIRST, INNER_OBJECT, LABEL_AFTER):
        text = f'<html><body><span>@public_creator_one</span><div id="d">{page}</div></body></html>'
        out = DS.scrub_text(text, environ={}, counts={})
        for name in ("other_profile_a", "Other Person A", "other_profile_b", "Other Person B", "other_profile_c", "Other Person C", "other_profile_d", "Other Person D", "other_profile_e", "Other Person E"):
            assert name not in out, name
        assert "public_creator_one" in out


# ---- R3 / K6 ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r3_an_occasion_is_a_whole_word_of_the_ask():
    assert BR.ask_occasion("Eastern region launch") == "" and BR.ask_occasion("Summerfield store opening") == ""
    assert BR.ask_occasion("Easter basket gifts") == "Easter" and BR.ask_occasion("New Year's comfort push") == "New Year" and BR.ask_occasion("summers are hot") == "summer"
    assert BR.occasion_note("Eastern region launch") == ""
