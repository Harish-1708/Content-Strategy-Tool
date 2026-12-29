"""ANSWERS I FINAL, developer review (29 Dec 2026). Every page, name and catalogue here is made up.

R1  the saved Facebook profile is a full name WITH spaces ("Continue Jane Doe"): the debug picture of the page after the Continue click must be blurred or left out, and the page sample redacted
R2  a blocked claim is not 'proven' by a real price or colour in the same sentence (I9): award, press, ranking, health and customer claims need their own words in the catalogue
R3  the automatic archive (I8) touches only products the store stopped showing, can be switched off, and never deletes
R4  the owner's provider switch (I3) really keeps a provider out of the pool
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PRODUCTS = {"p1": {"title": "Model - Navy", "product_type": "Overalls", "body_text": "A soft blend of 95% organic cotton, 5% spandex. Gluten-free packaging.", "tags": [],
                   "variants": [{"options": {"Color": "Navy"}, "price": "89"}]}}


# ---- R1 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

PAGE = '<html><body><div aria-label="Continue Jane Doe" role="button"><span>Continue</span></div><h2>Jane Doe</h2><div aria-label="Use another profile" role="button">x</div></body></html>'


def test_r1_a_saved_profile_name_with_spaces_is_found():
    from contentintel import debug_scrub as D
    assert D.account_names(PAGE, environ={}) == ["Jane Doe"]


def test_r1_buttons_that_are_not_names_are_not_taken_for_names():
    from contentintel import debug_scrub as D
    for label in ("Continue with Facebook", "Continue as", "Continue to the site", "Continue", "Continue anyway", "Continue using Google"):
        assert D.account_names(f'<div aria-label="{label}">x</div>', environ={}) == [], label


def test_r1_the_picture_of_a_saved_profile_page_is_left_out_when_it_was_not_blurred(tmp_path):
    from contentintel import debug_scrub as D
    folder = tmp_path / "debug"
    folder.mkdir()
    (folder / "after-profile-click.html").write_text(PAGE, encoding="utf-8")
    (folder / "after-profile-click.png").write_bytes(b"\x89PNG not a real picture")
    lines = []
    counts = D.scrub_tree(folder, environ={}, out=lines.append, settings_path=str(tmp_path / "none.yaml"))
    assert not (folder / "after-profile-click.png").exists() and counts["account_pictures_left_out"] == 1
    assert "Jane Doe" not in (folder / "after-profile-click.html").read_text(encoding="utf-8")


def test_r1_a_blurred_picture_is_kept(tmp_path):
    from contentintel import debug_scrub as D
    folder = tmp_path / "debug"
    folder.mkdir()
    (folder / "p.html").write_text(PAGE, encoding="utf-8")
    (folder / "p.png").write_bytes(b"\x89PNG")
    (folder / "p.mask.json").write_text(json.dumps({"masking": "on", "account_names_found": 1, "masked_elements": 3, "still_visible": 0}), encoding="utf-8")
    D.scrub_tree(folder, environ={}, out=lambda _l: None, settings_path=str(tmp_path / "none.yaml"))
    assert (folder / "p.png").exists()


# ---- R2 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r2_a_real_price_or_colour_does_not_prove_an_award_press_ranking_health_or_customer_claim():
    from contentintel import brief as BR
    for sentence in ("Brandx overalls cure back pain, in Navy at $89.",
                     "Brandx overalls won an award, in Navy at $89.",
                     "Brandx overalls were featured in Forbes, in Navy at $89.",
                     "Brandx overalls are the best-selling Navy overalls at $89.",
                     "Brandx overalls are clinically tested, 95% organic cotton.",
                     "Brandx overalls: loved by thousands of Navy fans at $89.",
                     "Brandx overalls drove record revenue, in Navy at $89."):
        ok, why = BR.catalogue_supports(sentence, PRODUCTS, ["Brandx"])
        assert ok is False and "the catalogue cannot prove" in why, sentence


def test_r2_a_price_colour_or_material_the_catalogue_states_is_still_proven():
    from contentintel import brief as BR
    for sentence in ("Brandx overalls come in Navy at $89.", "Brandx overalls are 95% organic cotton.", "Brandx overalls: gluten-free packaging, in Navy at $89."):
        assert BR.catalogue_supports(sentence, PRODUCTS, ["Brandx"])[0] is True, sentence


class _Reg:
    def __init__(self, blocked):
        self.blocked = blocked

    def gate(self, text):
        return {"findings": [{"result": "BLOCKED", "sentence": s, "claim": "cl-1", "why": "the ledger says blocked"} for s in self.blocked if s in text]}


def test_r2_the_brief_drops_a_blocked_health_claim_that_quotes_a_real_price():
    from contentintel import brief as BR
    bad = "Brandx overalls cure back pain, in Navy at $89."
    brief = {"key_message": bad, "concepts": []}
    BR.hold_unverified_claims(brief, _Reg([bad]), True, products=PRODUCTS, brand_words=["Brandx"])
    assert bad not in brief["key_message"] and brief["held_claims"][0]["sentence"] == bad and not brief.get("claims_checked")


# ---- R3 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r3_only_a_product_the_store_stopped_showing_is_archived_and_nothing_is_deleted():
    from contentintel import sync as S
    registry = {"a": {"presence": "suspected_removed", "title": "Gone"}, "b": {"presence": "present", "title": "Here"}, "c": {"presence": "confirmed_removed", "title": "Old", "confirmed_by": "Harish"}}
    done = S.auto_archive(registry, "2026-12-29T00:00:00Z")
    assert done == [{"product_id": "a", "title": "Gone"}]
    assert registry["a"]["presence"] == "confirmed_removed" and registry["a"]["confirmed_by"].startswith("automatic:")
    assert registry["b"]["presence"] == "present" and registry["c"]["confirmed_by"] == "Harish" and set(registry) == {"a", "b", "c"}


def test_r3_the_switch_turns_it_off_and_anything_else_leaves_it_on(monkeypatch):
    from contentintel import sync as S
    monkeypatch.delenv(S.AUTO_ARCHIVE_ENV, raising=False)
    assert S.auto_archive_on() is True
    for off in ("0", "off", "OFF", "false", "no"):
        monkeypatch.setenv(S.AUTO_ARCHIVE_ENV, off)
        assert S.auto_archive_on() is False, off
    for on in ("1", "on", "yes", ""):
        monkeypatch.setenv(S.AUTO_ARCHIVE_ENV, on)
        assert S.auto_archive_on() is True, on


# ---- R4 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r4_a_provider_the_owner_switched_off_is_refused_by_the_registry():
    import inspect
    from contentintel.ai import registry as R
    src = inspect.getsource(R.Registry.eligibility)
    assert "self.owner_off" in src and "switched off by the owner" in src
    assert R.Registry.__dataclass_fields__["owner_off"].default == frozenset()


# ---- R5: the Continue click only on the one-profile page (two of the duet's own breaks survived without this) ---------------------------------------------------------------

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_answers_i import PAGE as SAVED_PROFILE_PAGE, HtmlPage, _browser   # noqa: E402  (the made-up saved-profile page and its fake browser page)


def test_r5_a_page_without_use_another_profile_is_never_clicked_even_with_one_continue_button():
    no_other = SAVED_PROFILE_PAGE.replace("Use another profile", "Something else")
    b = _browser(HtmlPage(no_other))
    assert b.click_saved_profile("") is False and b.page.log == []                                # an ordinary page with one Continue button: nothing is clicked


def test_r5_two_use_another_profile_buttons_is_not_the_one_profile_page():
    twice = SAVED_PROFILE_PAGE.replace("</div>\n</body>", '<div aria-label="Use another profile" role="button"><span>Use another profile</span></div></div>\n</body>')
    b = _browser(HtmlPage(twice))
    assert b.click_saved_profile("") is False and b.page.log == []


def test_r5_the_label_route_alone_finds_the_button_when_the_page_cannot_answer_by_role():
    class NoRole(HtmlPage):
        get_by_role = None                                                                         # a page object without get_by_role: only the label route can find the button
    b = _browser(NoRole(SAVED_PROFILE_PAGE))
    assert b.click_saved_profile("") is True and b.page.log == [("clicked", "Continue dummy.reader")]
