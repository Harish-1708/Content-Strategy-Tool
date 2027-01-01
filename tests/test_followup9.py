"""Update 73 v7 (follow-up 9): the Reddit actor's failures, and the other fixes of the v6 round."""
import pytest
from pathlib import Path

from contentintel import apify as AP
from contentintel import voice as V
from contentintel.providers import ProviderError
from test_apify_budget import Apify, lane


class BrokenReddit(Apify):
    """Apify whose Reddit actor refuses every input, as in Acceptance #22 and #23 (HTTP 400)."""

    def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
        if actor == "trudax/reddit-scraper-lite":
            self.calls.append((actor, payload, max_items, max_cost_usd))
            raise ProviderError("Apify: HTTP 400: invalid-input: Input is not valid: Field input.searches is not allowed")
        return super().run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, **kw)


def _first_reader(html, handle, url, per_page):
    """The first reader that fits, from the live readers_for (ANSWERS K FINAL, 31 Dec 2026: the unused reader_for wrapper was deleted, owner-approved)."""
    readers, apps = R.readers_for(html, handle, url, per_page)
    return (readers[0] if readers else None), apps


def _relevant(questions, brief):
    """(kept, dropped) from the live split_open_questions (the unused relevant_open_questions wrapper was deleted, owner-approved)."""
    kept, by_shape, by_topic = BR.split_open_questions(questions, brief)
    return kept, by_shape + by_topic


def test_a_failing_reddit_actor_gives_its_ceiling_back_asks_once_more_as_a_search_address_and_is_left_alone_after_two_failures():
    a = BrokenReddit()
    lv = lane(a)
    lv.archive_http = lambda url, timeout=25: (503, "")                          # the public archive is down too: nothing real is read
    items, notes = lv.run("overalls", reddit_backup=True)
    reddit = [c for c in a.calls if c[0] == "trudax/reddit-scraper-lite"]
    assert len(reddit) == 2 and "searches" in reddit[0][1] and reddit[1][1] == {"startUrls": [{"url": "https://www.reddit.com/search/?q=overalls&sort=top"}], "maxItems": 10, "maxPostCount": 10, "skipComments": True}
    assert any("the search form was refused" in n and "invalid-input: Input is not valid" in n and "asking once more as a search address" in n for n in notes)
    assert any(n.startswith("apify reddit for 'overalls': ProviderError: Apify: HTTP 400: invalid-input") and n.endswith("(nothing was charged: the call returned no items)") for n in notes)
    others = lv.ceiling("tiktok") + lv.ceiling("instagram")
    assert lv.committed_usd == pytest.approx(others) and lv.reddit_failures == 1 and not [i for i in items if i["source"] == "apify reddit"]          # the failed Reddit calls did not eat the run's spending cap: only the other sources' ceilings are committed
    lv.run("zipper", reddit_backup=True)
    assert lv.reddit_failures == 2 and lv.committed_usd == pytest.approx(2 * others)
    before = len(a.calls)
    _items, third = lv.run("snaps", reddit_backup=True)
    assert len([c for c in a.calls[before:] if c[0] == "trudax/reddit-scraper-lite"]) == 0 and any("not asked (the Reddit actor already failed 2 times in this run" in n for n in third)
    assert lv.committed_usd == pytest.approx(3 * others) and V.REDDIT_BREAKER == 2


class RefusesTheFirstForm(Apify):
    def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
        if actor == "trudax/reddit-scraper-lite" and "searches" in payload:
            self.calls.append((actor, payload, max_items, max_cost_usd))
            raise ProviderError("Apify: HTTP 400: invalid-input: the search form is not accepted")
        return super().run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, **kw)


def test_a_reddit_search_refused_as_a_search_form_succeeds_as_a_search_address_and_the_quality_line_says_what_was_asked_read_and_spent():
    a = RefusesTheFirstForm()
    lv = lane(a)
    items, notes = lv.run("overalls", reddit_backup=True)
    assert [i for i in items if i["source"] == "apify reddit"] and lv.reddit_failures == 0
    quality = next(n for n in notes if n.startswith("apify reddit quality for 'overalls': "))
    assert "asked for 10, 10 read, 10 usable, at most $0.25 spent (ceiling $0.25 a call, 1 call(s) charged, after the first form was refused); 10 post(s): " in quality     # the refused call cost nothing
    assert lv.committed_usd == pytest.approx(lv.ceiling("tiktok") + lv.ceiling("instagram") + 0.25)


def test_an_apify_refusal_says_why_when_apify_gave_a_reason():
    assert AP.Apify._apify_reason({"error": {"type": "invalid-input", "message": "Input is not valid: Field input.maxItems must be integer"}}, "x") == "invalid-input: Input is not valid: Field input.maxItems must be integer"
    assert AP.Apify._apify_reason({"error": {"message": "only a message"}}, "x") == "error: only a message" and AP.Apify._apify_reason("plain text", "plain text") == "plain text" and AP.Apify._apify_reason({"data": 1}, '{"data": 1}') == '{"data": 1}'


# ---- reviews: the same set on every product, the right product number, and other review apps ----------------------------------------------------------------------------------------------------------

import json as _json
from types import SimpleNamespace

from contentintel import reviews as R
from contentintel import reviews_cli
from contentintel.store import Store
from test_reviews import FakeJudgeMe, NOW, Args, block, collect_args, make_reviews, store_with_products


class StoreWide(FakeJudgeMe):
    """Every product asks for its own number but Judge.me answers with the SAME reviews (a store-wide widget, or a number the endpoint ignores), as for eight DudeRobe products in Reviews #1."""

    def __init__(self, handles, reviews):
        super().__init__({h: (str(100 + i), reviews) for i, h in enumerate(handles)})
        self.shared = reviews

    def get(self, url):
        if "reviews_for_widget" in url:
            self.asked.append(url)
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            page, per = int(q["page"]), int(q["per_page"])
            return 200, _json.dumps({"html": "".join(block(r) for r in self.shared[(page - 1) * per: page * per])})
        return super().get(url)


def test_products_that_return_the_same_reviews_stop_after_their_first_page_and_say_it_is_a_store_wide_set(tmp_path, capsys):
    handles = [f"p{n}" for n in range(8)]
    server = StoreWide(handles, make_reviews("shared", 25))
    store = store_with_products(tmp_path, handles)
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    data = R.load(store, "duderobe")
    widget = [u for u in server.asked if "reviews_for_widget" in u]
    assert data["count"] == 25 and len(widget) == 4 + 7 * 1                                                                                              # the first product's 3 pages and the empty one, then ONE page for each of the other 7 (not 600 pages each)
    assert data["collect"]["p0"]["complete"] and not data["collect"]["p0"]["shared_with"] and all(data["collect"][h]["shared_with"] == "p0" and data["collect"][h]["complete"] for h in handles[1:])
    assert "gives the same reviews as p0 (a store-wide set, not this product's own): stopped after page 1" in data["collect"]["p1"]["note"] and "7 product(s) share a store-wide set of reviews" in out
    assert "review app(s) named by the product pages: Judge.me 8" in out


def test_a_page_that_repeats_what_the_same_product_already_gave_ends_its_first_reading_instead_of_running_to_the_page_limit(tmp_path, capsys):
    reviews = make_reviews("loop", 10)

    class IgnoresThePage(FakeJudgeMe):
        def get(self, url):
            if "reviews_for_widget" in url:
                self.asked.append(url)
                return 200, _json.dumps({"html": "".join(block(r) for r in reviews)})                                                                  # every page is the first page
            return super().get(url)
    server = IgnoresThePage({"loop": ("1", reviews)})
    store = store_with_products(tmp_path, ["loop"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    capsys.readouterr()
    assert len([u for u in server.asked if "reviews_for_widget" in u]) == 2 and R.load(store, "duderobe")["collect"]["loop"]["note"] == "page 2 repeated reviews already read from this product: stopped"


def test_the_product_number_is_the_pages_own_product_not_the_first_judge_me_element_on_the_page():
    page = ('<script>Shopify.shop = "d.myshopify.com"; ShopifyAnalytics.meta = {"page":{"pageType":"product"},"product":{"id":7788990011,"gid":"gid://shopify/Product/7788990011"}};</script>'
            '<div class="jdgm-prev-badge" data-id="555000111"></div><div class="jdgm-widget jdgm-review-widget" data-id="7788990011"></div>')
    assert R.shop_info(page) == {"shop": "d.myshopify.com", "product_id": "7788990011", "id_source": "the page's own product number"}
    no_meta = page.split("ShopifyAnalytics.meta")[0].replace('Shopify.shop = "d.myshopify.com";', 'Shopify.shop = "d.myshopify.com";</script><script>') + '</script>' + page.split("</script>", 1)[1]
    got = R.shop_info(no_meta)
    assert got["product_id"] == "7788990011" and got["id_source"] == "the widget's product number"                                                       # the MAIN widget wins over a badge that comes first on the page
    badge_only = '<script>Shopify.shop = "d.myshopify.com"</script><div class="jdgm-prev-badge" data-id="555000111"></div>'
    assert R.shop_info(badge_only)["product_id"] == "555000111" and R.shop_info(badge_only)["id_source"] == "the preview badge's product number"
    assert R.page_product_id('{"productId":"1234567"}') == "1234567" and R.page_product_id("<html></html>") == ""


def test_the_review_app_a_page_uses_is_named_from_its_own_html_even_when_the_reviews_are_drawn_later():
    assert R.apps_in('<script src="https://cdn.okendo.io/x.js"></script>') == ["Okendo"] and R.apps_in('<script src="//staticw2.yotpo.com/AbC/widget.js">') == ["Yotpo"]
    assert R.apps_in('<link href="https://cdn.judge.me/x.css"><div class="jdgm-widget"></div>') == ["Judge.me"] and R.apps_in('<script src="https://cdn.shopify.com/s/files/stamped.io/main.js">') == ["Stamped"]
    assert R.apps_in("<html><body>nothing</body></html>") == [] and R.apps_in(None) == [] and R.apps_in('<div class="loox-rating"></div><script src="loox.io/w.js"></script>') == ["Loox"]


OKENDO_PAGE = ('<html><script>window.okeWidgetConfig = {"subscriberId":"11111111-2222-3333-4444-555555555555"};</script>'
               '<div data-oke-widget data-oke-reviews-product-id="shopify-9988776655"></div></html>')


def test_an_okendo_shop_is_read_page_by_page_through_the_address_each_answer_names():
    pages = {"1": {"reviews": [{"reviewId": "a", "title": "Great", "body": "Super comfortable and the fit is perfect, I love them.", "rating": 5, "dateCreated": "2026-10-01T10:00:00Z", "reviewer": {"displayName": "Aarren"}}], "nextUrl": "/stores/11111111-2222-3333-4444-555555555555/products/shopify-9988776655/reviews?cursor=abc"},
             "2": {"reviews": [{"reviewId": "b", "title": "", "body": "Runs a little large but the quality is superb overall.", "rating": 4, "dateCreated": "2026-09-20T10:00:00Z", "reviewer": {"displayName": "ABIGAIL Z"}}]}}
    asked = []

    def get(url):
        asked.append(url)
        if "/products/" in url and url.startswith("https://sw.example"):
            return 200, OKENDO_PAGE
        return 200, _json.dumps(pages["2"] if "cursor=abc" in url else pages["1"])
    reader, apps = _first_reader(OKENDO_PAGE, "swoveralls-navy", "https://sw.example/products/swoveralls-navy", 10)
    assert apps == ["Okendo"] and reader["app"] == "Okendo" and reader["first"] == "https://api.okendo.io/v1/stores/11111111-2222-3333-4444-555555555555/products/shopify-9988776655/reviews?limit=25&orderBy=date+desc"
    first = reader["parse"](get(reader["first"])[1])
    assert [r["reviewer"] for r in first] == ["Aarren"] and first[0]["rating"] == 5 and first[0]["date"] == "2026-10-01" and first[0]["source"] == "okendo reviews address"
    address = reader["next"](2, "")
    assert address == "https://api.okendo.io/v1/stores/11111111-2222-3333-4444-555555555555/products/shopify-9988776655/reviews?cursor=abc"
    second = reader["parse"](get(address)[1])
    assert [r["reviewer"] for r in second] == ["ABIGAIL Z"] and reader["next"](3, "") == ""                                                                     # the last answer names no next page
    assert R.parse_okendo("not json") == ([], "") and R.parse_okendo('{"reviews": [{"body": ""}]}') == ([], "")


YOTPO_PAGE = '<html><script src="//staticw2.yotpo.com/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/widget.js"></script><div class="yotpo-widget-instance" data-yotpo-product-id="1122334455"></div></html>'


def test_a_yotpo_shop_is_read_by_page_number():
    reader, apps = _first_reader(YOTPO_PAGE, "defi-box", "https://d.example/products/defi-box", 10)
    assert apps == ["Yotpo"] and reader["app"] == "Yotpo" and reader["first"] == "https://api-cdn.yotpo.com/v1/widget/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/products/1122334455/reviews.json?per_page=10&page=1"
    assert reader["next"](3, "").endswith("page=3")
    got = reader["parse"](_json.dumps({"response": {"reviews": [{"id": 1, "title": "Yum", "content": "These snacks are delicious and the flavours are real.", "score": 5, "created_at": "2026-11-01T00:00:00.000Z", "user": {"display_name": "Pat"}}]}}))
    assert [r["reviewer"] for r in got] == ["Pat"] and got[0]["source"] == "yotpo reviews address" and R.parse_yotpo("nope") == [] and R.parse_yotpo('{"response": {}}') == []


def test_a_shop_with_an_app_that_has_no_reader_yet_says_which_app_it_is(tmp_path, capsys):
    page = '<html><script src="https://cdn.stamped.io/main.js"></script><div class="stamped-main-widget"></div></html>'
    store = store_with_products(tmp_path, ["navy"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=lambda url: (200, page), sleep=lambda s: None)
    out = capsys.readouterr().out
    note = R.load(store, "duderobe")["collect"]["navy"]["note"]
    assert "review app(s) named by the product pages: Stamped 1" in out and note.startswith("the review app on this page is Stamped: there is no reader for it yet") and R.load(store, "duderobe")["collect"]["navy"]["app"] == "Stamped"
    assert SimpleNamespace is not None and Args is not None and Store is not None


# ---- brief fixes: Never lists, open questions that exist, headline kinds, the approved-item line, approvals synced ------------------------------------------------------------------------------------

from contentintel import brief as BR
from contentintel import validators as VAL
from contentintel import formulas as FM


def raw_concept(**over):
    base = {"name": "A", "format": "carousel 4:5", "hook": "Soft cotton, big pockets", "script": "Slide 1: a\nSlide 2: b\nSlide 3: c", "visual_direction": "v", "cta": "c", "product": "swoveralls-navy", "references": ["IB-0001"]}
    base.update(over)
    return base


def raw_brief(concepts, donts=("never say replaces jeans", "never show a price", "never promise a fit", "never fourth")):
    return {"title": "t", "objective": "o", "audience": "a", "key_message": "k", "tone": "t", "concepts": concepts, "dos": [], "donts": list(donts), "deliverables": [], "notes_for_creators": ""}


def test_a_concept_the_writer_left_without_a_never_list_takes_the_briefs_own_donts_and_the_prompt_asks_for_two_in_every_kind():
    brief, notes = BR.clean_brief(raw_brief([raw_concept(), raw_concept(name="B", never=["only for this one"])]), {"IB-0001"}, {"swoveralls-navy"}, 7)
    assert brief["concepts"][0]["never"] == ["never say replaces jeans", "never show a price", "never promise a fit"] and brief["concepts"][1]["never"] == ["only for this one"]
    assert "1 concept(s) had no Never list: it was filled from the brief's own Don'ts" in notes
    none, quiet = BR.clean_brief(raw_brief([raw_concept()], donts=()), {"IB-0001"}, {"swoveralls-navy"}, 7)
    assert none["concepts"][0]["never"] == [] and not any("Never list" in n for n in quiet)                                                              # nothing to fill it from: left empty, not invented
    assert "EVERY concept of EVERY kind of brief, carousels included, must have at least two entries" in BR.BRIEF_SYSTEM


def test_open_questions_name_only_concepts_and_kinds_the_brief_has():
    qs = ["Concepts 1, 5 and 6 use 'overalls' in the hook. Does it apply?", "The Black rule is written under the static concepts (3 to 7). Does it also bind the video concepts?", "Is the tone right for concept 2?", "A question about nothing in particular.",
          "Do the video concepts need captions?"]
    static5 = {"kind": "static", "concepts": [{}] * 5}
    kept, dropped = _relevant(qs, static5)
    assert kept == ["Is the tone right for concept 2?", "A question about nothing in particular."] and dropped == [qs[0], qs[1], qs[4]]                          # BR-0004's own two questions (a Concept 6 and static concepts 3 to 7 in a 5-concept static brief) and a question about video concepts
    video7 = {"kind": "video", "concepts": [{}] * 7}
    kept7, dropped7 = _relevant(qs, video7)
    assert kept7 == [qs[0], qs[2], qs[3], qs[4]] and dropped7 == [qs[1]]                                                                                    # 7 video concepts: Concepts 1, 5 and 6 exist and the video question applies; a question about static concepts does not
    assert _relevant([], video7) == ([], [])
    bracket = ["Do concepts (3 to 7) need captions?", "Do concepts (2 and 3) need captions?", "Concepts (1-4) share a hook."]
    assert _relevant(bracket, video7) == (bracket, [])                                                                                      # all inside 7 concepts
    assert _relevant(bracket, {"kind": "video", "concepts": [{}] * 4}) == ([bracket[1], bracket[2]], [bracket[0]])                          # "(3 to 7)" reaches past a 4-concept brief although the question names no kind


def test_a_headline_of_a_static_or_carousel_brief_is_not_faulted_for_matching_no_spoken_hook_formula_but_a_video_hook_still_is():
    lib = FM.load_library()
    plain = "Soft cotton, big pockets"
    for kind, expect in (("static", False), ("carousel", False), ("video", True), ("cuts", True)):
        found = VAL.brief_bank({"kind": kind, "concepts": [raw_concept(hook=plain, alt_hook="Roomy and warm", angle="a", awareness="Cold", tests="t")]}, lib)
        assert any(f["rule"] == "hook_no_formula" for f in found) is expect, kind
    assert "do not fault it for matching no known spoken-hook formula" in VAL.REVIEW_SYSTEM and VAL.HEADLINE_KINDS == ("static", "carousel")


from contentintel import cli
from contentintel import ideabank as IB


def test_the_brief_summary_says_how_many_approved_items_were_used_and_which_were_not():
    rec = {"items": ["IB-0001", "IB-0002", "IB-0003", "IB-0004"], "used_items": ["IB-0001", "IB-0003"], "content": {"concepts": [{}, {}]}, "violations": [], "built_by": "the pool (lane brief_json)", "models": ["m"], "review": {"verdict": "revise"}}
    assert cli._brief_summary_line(rec) == ("  built from 4 approved item(s), 2 of them used by the 2 concept(s) (not used: IB-0002, IB-0004: the writer takes the items its concepts need, up to the concept limit); "
                                            "0 rule error(s) and 0 warning(s) left (rules and claims); validator bank: 0 error(s) and 0 warning(s); reviewer: revise; written by the pool (lane brief_json)")
    all_used = dict(rec, items=["IB-0001"], used_items=["IB-0001"], content={"concepts": [{}]}, revision_of="BR-0001", revision=2)
    assert cli._brief_summary_line(all_used) == "  built from 1 approved item(s), 1 of them used by the 1 concept(s); 0 rule error(s) and 0 warning(s) left (rules and claims); validator bank: 0 error(s) and 0 warning(s); reviewer: revise; written by the pool (lane brief_json); revision 2 of BR-0001"


def test_a_sheet_update_writes_the_sheets_use_marks_into_the_repositorys_idea_bank_so_the_saved_flag_does_not_lag(tmp_path, monkeypatch):
    from test_idea_commands import seed_bank
    store = Store(tmp_path / "data")
    seed_bank(store, ids=("A", "B", "C"))
    bank = IB.normalise_bank(store.read_ideabank("swoveralls"))
    ids = sorted(bank["items"])
    bank["items"][ids[1]]["approved"] = True
    bank["items"][ids[2]]["state"] = "removed"
    store.write_ideabank("swoveralls", bank)
    brand = SimpleNamespace(slug="swoveralls")
    monkeypatch.setattr(cli, "_decided", lambda b, s_, a: ([ids[0], ids[2]], ""))
    line = cli._sync_approvals(brand, store, SimpleNamespace())
    saved = IB.normalise_bank(store.read_ideabank("swoveralls"))["items"]
    assert line == "swoveralls: approvals synced from the sheet: 2 item(s) changed, 1 approved now"
    assert saved[ids[0]]["approved"] is True and saved[ids[1]]["approved"] is False and saved[ids[2]]["approved"] is False                                   # an item no longer kept is never approved
    assert cli._sync_approvals(brand, store, SimpleNamespace()) == "swoveralls: approvals synced from the sheet: 0 item(s) changed, 1 approved now"          # nothing to change: nothing is rewritten
    monkeypatch.setattr(cli, "_decided", lambda b, s_, a: (None, "swoveralls: your Decisions could not be read (X)"))
    assert cli._sync_approvals(brand, store, SimpleNamespace()) == "swoveralls: your Decisions could not be read (X)"
    assert IB.normalise_bank(store.read_ideabank("swoveralls"))["items"][ids[0]]["approved"] is True                                                         # a sheet that could not be read changes nothing
    monkeypatch.setattr(cli, "_decided", lambda b, s_, a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert cli._sync_approvals(brand, store, SimpleNamespace()).startswith("swoveralls: approvals not synced (RuntimeError: boom)")
    assert "_sync_approvals(next(b for b in brands if b.slug == slug), store, args)" in Path("contentintel/cli.py").read_text(encoding="utf-8")


# ---- the other capture is tried when the preferred one meets the login wall -----------------------------------------------------------------------------------------------------------------------------

import json
import yaml
from contentintel import collectors as C
from contentintel import sessions as SS
from contentintel.browser import LoginWall

IG_CFG = {**yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))["sites"]["instagram"], "one_capture": False}          # ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture (no Continue click, no second capture, no password after the first login wall); these tests keep proving the older chain for when the owner sets one_capture: false
ALT = '[{"name": "sessionid", "value": "alt", "domain": ".instagram.com", "path": "/"}]'


class FB:
    identity = {"allow_login": False}

    def __init__(self):
        self.swapped, self.opened = [], []

    def open(self, url): self.opened.append(url)
    def wait(self, s): pass
    def screenshot(self, n): pass
    def click(self, s): return False
    def swap_cookies(self, cookies): self.swapped.append(cookies)


def states(monkeypatch, *seq):
    it = iter(seq)
    monkeypatch.setattr(C, "session_state", lambda b, c: next(it))
    monkeypatch.setattr(C, "check_warning", lambda *a, **k: None)


def test_when_the_preferred_capture_meets_the_login_wall_the_other_capture_is_tried_once_in_the_same_browser(monkeypatch, capsys):
    states(monkeypatch, "login_wall", "ok")
    creds = {"cookies": "[]", "cookies_from": "INSTAGRAM_SESSION_B64", "cookies_alt": ALT, "cookies_alt_from": "INSTAGRAM_COOKIES"}
    fb = FB()
    assert C.ensure_session(fb, "instagram", IG_CFG, creds) == "ok"
    assert len(fb.swapped) == 1 and fb.swapped[0][0]["name"] == "sessionid" and fb.swapped[0][0]["value"] == "alt" and fb.opened == [IG_CFG["home"], IG_CFG["home"]]
    assert "the preferred capture (INSTAGRAM_SESSION_B64) showed the login page; the other capture (INSTAGRAM_COOKIES) worked and was used for this read" in capsys.readouterr().out
    assert creds["cookies_from"] == "INSTAGRAM_COOKIES" and creds["cookies_alt_from"] == "INSTAGRAM_SESSION_B64"


def test_when_both_captures_meet_the_login_wall_the_message_says_both_were_tried_and_the_second_is_never_tried_twice(monkeypatch):
    states(monkeypatch, "login_wall", "login_wall")
    creds = {"cookies": "[]", "cookies_from": "INSTAGRAM_SESSION_B64", "cookies_alt": ALT, "cookies_alt_from": "INSTAGRAM_COOKIES"}
    fb = FB()
    with pytest.raises(LoginWall) as e:
        C.ensure_session(fb, "instagram", IG_CFG, creds)
    assert "the session in INSTAGRAM_SESSION_B64 was not accepted from this runner. The other capture (INSTAGRAM_COOKIES) was tried too and showed the login page as well." in str(e.value) and len(fb.swapped) == 1
    states(monkeypatch, "login_wall")
    again = FB()
    with pytest.raises(LoginWall):
        C.ensure_session(again, "instagram", IG_CFG, creds)
    assert again.swapped == []                                                                                                                             # the same creds again: no second swap
    states(monkeypatch, "login_wall")
    plain = FB()
    with pytest.raises(LoginWall) as e2:
        C.ensure_session(plain, "instagram", IG_CFG, {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES"})
    assert plain.swapped == [] and "was tried too" not in str(e2.value)                                                                                  # no other capture: unchanged


def test_the_collectors_keep_the_sites_own_cookies_as_the_fallback_to_the_stored_session_capture():
    import base64
    browser_cfg = yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))
    state = {"cookies": [{"name": n, "value": "v", "domain": ".instagram.com", "path": "/", "expires": 4102444800} for n in SS.PLATFORMS["instagram"]["required"]], "origins": []}
    env = {SS.PLATFORMS["instagram"]["secret"]: base64.b64encode(json.dumps(state).encode()).decode(), "INSTAGRAM_COOKIES": ALT}
    got = cli._site_creds(browser_cfg, env)["instagram"]
    assert got["cookies_from"] == "INSTAGRAM_SESSION_B64" and got["cookies_alt"] == ALT and got["cookies_alt_from"] == "INSTAGRAM_COOKIES"
    same = cli._site_creds(browser_cfg, {**env, "INSTAGRAM_COOKIES": got["cookies"]})["instagram"]
    assert "cookies_alt" not in same                                                                                                                      # the same cookies twice: nothing to fall back to
    only = cli._site_creds(browser_cfg, {SS.PLATFORMS["instagram"]["secret"]: env[SS.PLATFORMS["instagram"]["secret"]]})["instagram"]
    assert "cookies_alt" not in only and cli._site_creds(browser_cfg, {"INSTAGRAM_COOKIES": ALT})["instagram"].get("cookies_alt") is None
    assert "def swap_cookies" in Path("contentintel/browser.py").read_text(encoding="utf-8")


# ---- YouTube: say why it failed, and leave it out of the later asks of the run ---------------------------------------------------------------------------------------------------------------------

import subprocess
from contentintel import contract as K


def test_a_youtube_failure_is_explained_as_a_bot_check_or_a_real_rate_limit_from_what_the_engine_said():
    bot = V.explain_youtube("youtube: ERROR: Sign in to confirm you're not a bot | something else")
    assert bot.startswith("youtube failed because of a bot check: YouTube refuses GitHub's data-centre addresses (the route itself is not broken") and "the engine said: youtube: ERROR: Sign in to confirm you're not a bot" in bot and "something else" not in bot
    limit = V.explain_youtube("youtube returned HTTP 429 Too Many Requests")
    assert limit.startswith("youtube failed because of a real rate limit (HTTP 429): YouTube asked the runner to slow down")
    assert V.explain_youtube("youtube errored").startswith("youtube failed because of an error the engine did not explain") and V.explain_youtube("reddit failed") == "" and V.explain_youtube(None) == ""


def test_a_source_that_failed_in_one_ask_is_left_out_of_the_asks_after_it_in_the_same_run(tmp_path):
    from test_update64 import Runner, SETTINGS, checkout
    report = json.dumps({"results": [{"title": "t", "url": "https://x.example/1", "sources": ["reddit"], "summary": "s"}], "clusters": [], "source_status": {"reddit": "ok", "youtube": "rate-limited", "hackernews": "ok"}})
    runner = Runner(report)
    ext = V.ExternalLast30Days(SETTINGS, root=checkout(tmp_path), environ={}, runner=runner, python="py")
    plans = []
    original = V.build_plan
    V.build_plan = lambda topic, lanes=None, *a, **k: plans.append(tuple(lanes or ())) or original(topic, lanes, *a, **k)
    try:
        ext.run("first ask")
        ext.run("second ask")
    finally:
        V.build_plan = original
    assert "youtube" in plans[0] and "youtube" not in plans[1] and ext.skipped == {"youtube"} and "reddit" in plans[1]                                     # YouTube is asked once; after it failed it is not asked again in this run
    assert V.SKIP_AFTER_FAILURE == ("youtube",) and "VOICE.explain_youtube(external.engine_notes" in Path("contentintel/research_tools.py").read_text(encoding="utf-8")
    assert subprocess is not None and K is not None


# ---- Exa's free hosted search: every shape of MCP answer, and a reason when none can be read -----------------------------------------------------------------------------------------------------

from contentintel import providers as PR


def exa_with(answer):
    class Http:
        def __call__(self, method, url, *, headers, body=None, timeout=None, params=None, json_body=None):
            return 200, answer, None
    ex = PR.ExaMcp("on", http=lambda *a, **k: (200, answer, None), sleep=lambda s: None)
    return ex


RESULT = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "Title: Overalls guide\nURL: https://example.com/guide\nPublished Date: 2026-11-01\nText: Everything about overalls and how they fit."}]}}


@pytest.mark.parametrize("answer", [
    "event: message\ndata: " + json.dumps(RESULT) + "\n\n",
    "event: message\ndata:" + json.dumps(RESULT) + "\n\n",                                                     # no space after the colon
    json.dumps(RESULT),                                                                                         # a bare JSON body
    "event: ping\ndata: {\"jsonrpc\": \"2.0\", \"method\": \"ping\"}\n\nevent: message\ndata: " + json.dumps(RESULT) + "\n\ndata: {\"jsonrpc\": \"2.0\", \"method\": \"notifications/done\"}\n",     # a ping before and a notice after the result
    "\ufeff" + json.dumps(RESULT) + "\n",
])
def test_every_shape_of_mcp_answer_that_carries_the_result_is_read(answer):
    found = exa_with(answer).search("overalls guide")
    assert found and found[0].url == "https://example.com/guide" and found[0].title == "Overalls guide"


def test_an_answer_that_cannot_be_read_says_what_it_looked_like():
    with pytest.raises(PR.ProviderError) as e:
        exa_with("<!DOCTYPE html><html><body>Checking your browser before accessing mcp.exa.ai</body></html>").search("x")
    assert "the answer could not be read (" in str(e.value) and "characters, it began: '<!DOCTYPE html><html><body>Checking your browser" in str(e.value)
    with pytest.raises(PR.ProviderError) as e2:
        exa_with("event: message\ndata: {\"jsonrpc\": \"2.0\", \"method\": \"ping\"}\n").search("x")
    assert "could not be read" in str(e2.value)                                                                  # a stream with no result in it
    with pytest.raises(PR.QuotaError):
        exa_with("data: " + json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"message": "Rate limit exceeded: free tier"}}) + "\n").search("x")


# ---- the Tests workflow and the sabotage runner ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_newer_push_cancels_the_older_runs_tests_and_the_updated_sabotage_is_split_into_twelve_slices():
    wf = yaml.safe_load(Path(".github/workflows/tests.yml").read_text(encoding="utf-8"))
    assert wf["concurrency"]["group"].startswith("tests-${{ github.event_name }}-${{ github.ref }}-") and wf["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'push' || github.event_name == 'pull_request' }}"
    chunks = wf["jobs"]["sabotage-updated"]["strategy"]["matrix"]["chunk"]
    assert chunks == "${{ fromJSON(needs.sabotage-plan.outputs.chunks) }}" and wf["jobs"]["sabotage-updated"]["timeout-minutes"] == 330                           # the 12 slices (or a chosen batch of them) come from the plan job: see test_followup10


def test_the_sabotage_runner_tries_the_tests_that_mention_the_broken_module_first():
    import importlib.util
    import sys as _sys
    _sys.path.insert(0, "tests/sabotage")
    spec = importlib.util.spec_from_file_location("sabotage_runner", "tests/sabotage/run_observatory_sabotage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._TEST_TEXTS.clear()
    first = mod.related_tests(mod.ROOT, "contentintel/reviews.py")
    assert first and first[0] == "tests/test_reviews.py" and len(first) <= 12 and all(f.startswith("tests/test_") for f in first)
    assert mod.related_tests(mod.ROOT, "tests/test_reviews.py") == [] and mod.related_tests(mod.ROOT, "x.py") == [] and mod.related_tests(mod.ROOT, "contentintel/footage_fetch.py")[0] == "tests/test_footage.py"


def test_an_apify_http_400_shows_apifys_own_reason_in_the_error_a_run_reports_on_both_run_paths():
    body = {"error": {"type": "invalid-input", "message": "Input is not valid: Field input.searches must be array"}}
    reason = "Apify: HTTP 400: invalid-input: Input is not valid: Field input.searches must be array"
    sync_calls = []

    def sync_http(method, url, *, params=None, json_body=None, headers=None, timeout=None):
        sync_calls.append(url)
        return 400, body, None
    with pytest.raises(ProviderError) as e:
        AP.Apify("tok", http=sync_http, sleep=lambda s: None).run("trudax/reddit-scraper-lite", {"searches": ["x"]}, max_items=5, max_cost_usd=0.25)
    assert str(e.value) == reason and len(sync_calls) == 1                                                                                                   # the answering path, one attempt
    urls = []

    def async_http(method, url, *, params=None, json_body=None, headers=None, timeout=None):
        urls.append(url)
        return 400, body, None
    with pytest.raises(ProviderError) as e1:
        AP.Apify("tok", http=async_http, sleep=lambda s: None).run("trudax/reddit-scraper-lite", {"searches": ["x"]}, max_items=5, max_cost_usd=0.25, mode="async")
    assert str(e1.value) == reason and urls and urls[0].endswith("/runs")                                                                                    # the other way of starting a run, refused
    plain = AP.Apify("tok", http=lambda *a, **k: (400, "Bad request", None), sleep=lambda s: None)
    with pytest.raises(ProviderError) as e2:
        plain.run("a/b", {}, max_items=1, max_cost_usd=0.1)
    assert str(e2.value) == "Apify: HTTP 400: Bad request"
