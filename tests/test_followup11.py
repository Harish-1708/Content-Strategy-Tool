"""Update 73 v9 (follow-up 11): the v8 round's findings: a review-app 404 is not a gone product, readers say what is missing, Reddit's session token, the saved-profile login, dead models cleaned out by the health run, and the sabotage checks kept honest."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import reviews as R
from contentintel import reviews_cli
from contentintel import collectors as C
from contentintel import voice as V
from contentintel import validators as VAL
from contentintel.ai import lane_clean as LC
from contentintel.browser import LoginWall, PlaywrightBrowser
from contentintel.providers import ProviderError
from test_reviews import NOW, collect_args, store_with_products
from test_followup10 import SHOP, YOTPO, JUDGE

IG = {**yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))["sites"]["instagram"], "saved_profile": "dummy_profile.1", "one_capture": False}          # ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture (no Continue click, no second capture, no password after the first login wall); these tests keep proving the older chain for when the owner sets one_capture: false; ANSWERS J12: the real name lives only in the secret INSTAGRAM_PROFILE_USERNAME; tests use a made-up one


# ---- reviews: a review-app 404 is not a gone product; readers say what they are missing ------------------------------------------------------------------------------------------------------------

class PageStore:
    """A store whose product page and own product data answer as told, with no review app behind them."""

    def __init__(self, page, data):
        self.page, self.data, self.asked = page, data, []

    def get(self, url):
        self.asked.append(url)
        return (self.data if url.endswith(".json") else self.page), ("{}" if url.endswith(".json") else "")


def test_a_product_page_that_answers_404_is_marked_gone_only_when_the_stores_own_product_data_says_so_too(tmp_path, capsys):
    store = store_with_products(tmp_path, ["live", "dead"])
    server = PageStore(404, 200)                                                                       # the page address answers 404 but the store's product data still has the product
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert R.load(store, "duderobe").get("collect", {}) == {} and "the product page answered 404 but the store's own product data answered 200 (not 404 or 410): not marked gone, asked again next run" in out
    assert [u for u in server.asked if u.endswith(".json")] == ["https://duderobe.com/products/dead.json", "https://duderobe.com/products/live.json"]
    both = PageStore(404, 404)
    reviews_cli.run_reviews(collect_args(), store, NOW, get=both.get, sleep=lambda s: None)
    entry = R.load(store, "duderobe")["collect"]["live"]
    assert entry["gone"] is True and entry["note"] == "the product page answered 404 and the store's own product data answered 404: the store no longer has this product (the catalogue copy is older than the store)"


def test_a_review_apps_404_never_marks_a_live_product_gone(tmp_path, capsys):
    page = "<html>" + SHOP + JUDGE + "</html>"
    asked = []

    def get(url):
        asked.append(url)
        if url.startswith("https://judge.me/"):
            return 404, ""                                                                              # the review app's address refuses; the store's own page answers 200
        return (200, page) if "/products/" in url and not url.endswith(".json") else (404, "")
    store = store_with_products(tmp_path, ["live"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=get, sleep=lambda s: None)
    capsys.readouterr()
    entry = R.load(store, "duderobe")["collect"]["live"]
    assert not entry.get("gone") and "Judge.me's page address answered 404 on page 1" in entry["note"] and not [u for u in asked if u.endswith(".json")]


def test_a_new_okendo_page_names_its_subscriber_in_a_meta_tag_and_a_new_yotpo_widget_is_read_through_the_storefront_address():
    meta = SHOP + '<script src="https://cdn.okendo.io/x.js"></script><meta name="oke:subscriber_id" content="11111111-2222-3333-4444-555555555555"><div data-oke-reviews-product-id="shopify-4455667788"></div>'
    readers, apps = R.readers_for(meta, "h", "u", 10)
    assert apps == ["Okendo"] and readers[0]["first"] == "https://api.okendo.io/v1/stores/11111111-2222-3333-4444-555555555555/products/shopify-4455667788/reviews?limit=25&orderBy=date+desc"
    reversed_meta = SHOP + '<script src="https://cdn.okendo.io/x.js"></script><meta content="11111111-2222-3333-4444-555555555555" name="oke:subscriber_id">'
    assert R.readers_for(reversed_meta, "h", "u", 10)[0][0]["app"] == "Okendo"
    yot, _ = R.readers_for(SHOP + YOTPO, "h", "u", 10)
    assert [r["app"] for r in yot] == ["Yotpo", "Yotpo (new widget)"] and yot[1]["first"] == "https://api-cdn.yotpo.com/v3/storefront/store/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/product/4455667788/reviews?page=1&perPage=100"
    assert yot[1]["next"](2, "") == "https://api-cdn.yotpo.com/v3/storefront/store/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/product/4455667788/reviews?page=2&perPage=100"
    loader = '<script src="https://cdn-widgetsrepository.yotpo.com/v1/loader/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"></script><div class="yotpo-widget-instance" data-yotpo-product-id="4455667788"></div>'
    assert [r["app"] for r in R.readers_for(SHOP + loader, "h", "u", 10)[0]] == ["Yotpo", "Yotpo (new widget)"]                                       # the newer loader address carries the app key too
    body = json.dumps({"reviews": [{"id": 1, "title": "Great", "content": "Fits perfectly and the pockets are deep.", "score": 5, "createdAt": "2026-11-02T10:00:00Z", "user": {"displayName": "Sam"}}, {"id": 2, "content": ""}, "junk"], "pagination": {"page": 1}})
    got = R.parse_yotpo_v3(body, "h", "u")
    assert len(got) == 1 and got[0]["who"] == "Sam" and got[0]["date"] == "2026-11-02" and got[0]["rating"] == 5 and got[0]["source"] == "yotpo storefront address" and R.parse_yotpo_v3("junk") == []


def test_a_named_app_whose_identifier_is_not_in_the_page_says_what_is_missing_and_what_the_page_shows_of_it(tmp_path, capsys):
    page = "<html>" + SHOP + '<script src="//cdn.okendo.io/reviews-widget-plus/js/okendo-reviews.js?v=1"></script><link href="https://cdn-static.junip.co/x.css"><div class="junip-product-summary"></div></html>'
    assert R.reader_gaps(page, ["Okendo", "Junip"], []) == ["Okendo is named but its subscriber id is not in the page's HTML"]
    assert R.app_hints(page, ["Okendo", "Junip"]) == {"Okendo": ["//cdn.okendo.io/reviews-widget-plus/js/okendo-reviews.js"], "Junip": ["//cdn-static.junip.co/x.css"]}
    server = PageStore(200, 200)
    server.get = lambda url, page=page: (200, page) if "/products/" in url else (404, "")
    store = store_with_products(tmp_path, ["a"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    note = R.load(store, "duderobe")["collect"]["a"]["note"]
    assert note.startswith("the review app on this page is Okendo, Junip: Okendo is named but its subscriber id is not in the page's HTML; only the reviews drawn into the page itself were kept. What the page shows of it: Okendo: //cdn.okendo.io/")
    assert "Junip: //cdn-static.junip.co/x.css" in note


# ---- Reddit's session token, log lines, the catalogue route, the Never lines -------------------------------------------------------------------------------------------------------------------------

def test_a_reddit_actor_that_wants_a_session_token_is_asked_again_as_a_search_address_and_a_long_log_line_is_kept_whole(tmp_path):
    from test_apify_budget import lane
    seen = []

    class TokenReddit:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            seen.append(payload)
            if "searches" in payload:
                raise ProviderError("Apify: the actor run RUN1 ended FAILED: the actor said: Invalid input - searches require a sessionToken (last error in its log: " + "ERROR Invalid input - searches require a sessionToken to be set to a logged in Reddit session " * 2 + "END)")
            return []
    lv = lane(TokenReddit())
    _items, notes = lv.run("overalls", reddit_backup=True)
    reddit = [p for p in seen if "searches" in p or "startUrls" in p]
    assert "searches" in reddit[0] and "startUrls" in reddit[1] and reddit[1]["startUrls"][0]["url"].startswith("https://www.reddit.com/search/?q=overalls") and len(reddit) == 2
    assert any("the search form was refused" in n and "asking once more as a search address" in n for n in notes)
    first = next(n for n in notes if "the search form was refused" in n)
    assert "sessionToken" in first
    long = V.scrub("x" * 10, 520)
    assert long == "x" * 10 and 'scrub(str(exc), 520)' in Path("contentintel/voice.py").read_text(encoding="utf-8") and "cut_at_word(self._clean(pick), 600)" in Path("contentintel/apify.py").read_text(encoding="utf-8")


def test_a_live_acceptance_message_is_cut_at_the_end_of_a_clause_never_mid_word():
    from contentintel import acceptance as A
    long = "read as tiktok; " + "a clause of ordinary words; " * 40
    cut = A._clause_cut(long, 700)
    assert len(cut) <= 704 and cut.endswith(" ...") and not cut[:-4].endswith(("; a", "of", "ord")) and cut[:-4].rstrip().endswith("words")
    assert A._clause_cut("short message", 700) == "short message"


def test_the_catalogue_check_of_a_run_for_all_brands_tries_the_first_brand_not_a_brand_called_all():
    from contentintel import cli
    assert cli._catalogue_slug("all", ["duderobe", "swoveralls"]) == "duderobe" and cli._catalogue_slug("", ["a", "b"]) == "a" and cli._catalogue_slug("swoveralls", ["a"]) == "swoveralls" and cli._catalogue_slug("all", []) == ""


def test_a_brief_whose_concepts_all_carry_the_same_never_lines_is_warned_and_the_writer_is_told_to_tailor_them():
    same = {"concepts": [{"never": ["Never mention price", "Never use pastel colors"]}, {"never": ["never use pastel colors", "Never mention price"]}, {"never": ["Never mention price", "Never use pastel colors"]}]}
    assert VAL.f_never_repeat(same, same["concepts"][0]) is True
    mixed = {"concepts": [{"never": ["Never mention price"]}, {"never": ["Never show the zip open"]}]}
    assert VAL.f_never_repeat(mixed, mixed["concepts"][0]) is False and VAL.f_never_repeat({"concepts": [{"never": ["x"]}]}, {"never": ["x"]}) is False and VAL.f_never_repeat({"concepts": [{}, {}]}, {}) is False
    assert "written for THAT concept alone: its own claim, visual or tone, never one list copied across concepts" in Path("contentintel/brief.py").read_text(encoding="utf-8")
    assert '"same_never_lines", "warning"' in Path("contentintel/validators.py").read_text(encoding="utf-8")


# ---- the saved-profile login (dummy_profile.1 only) and the other capture ------------------------------------------------------------------------------------------------------------------------------

class Row:
    def __init__(self, n, log):
        self.n, self.log = n, log

    def count(self):
        return self.n

    @property
    def first(self):
        return SimpleNamespace(click=lambda timeout=None: self.log.append("clicked"))


class FakePage:
    def __init__(self, names):
        self.names, self.log = names, []

    def get_by_text(self, text, exact=False):
        self.log.append((text, exact))
        return Row(self.names.count(text) if exact else 0, self.log)


def test_the_saved_profile_is_clicked_only_when_exactly_one_row_has_the_configured_name():
    page = FakePage(["dummy_profile.1", "other_profile_2", "other_profile_3"])
    b = PlaywrightBrowser.__new__(PlaywrightBrowser)
    b.page = page
    assert b.click_saved_profile("dummy_profile.1") is True and page.log == [("dummy_profile.1", True), "clicked"]                                         # the exact name, once; no other row is asked for
    other = FakePage(["other_profile_2", "other_profile_3"])
    b.page = other
    assert b.click_saved_profile("dummy_profile.1") is False and "clicked" not in other.log
    twice = FakePage(["dummy_profile.1", "dummy_profile.1"])
    b.page = twice
    assert b.click_saved_profile("dummy_profile.1") is False and "clicked" not in twice.log                                                              # two rows with the name: nothing is clicked
    assert IG["saved_profile"] == "dummy_profile.1"
    sites = yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))["sites"]
    assert [n for n, c in sites.items() if c.get("saved_profile")] == []                            # ANSWERS J12: no site keeps a profile name in the public file; the secret supplies it


class ProfileBrowser:
    identity = {"allow_login": False}

    def __init__(self, clicks=True):
        self.clicks, self.log = clicks, []

    def open(self, url): self.log.append("open")
    def wait(self, s): self.log.append("wait")
    def screenshot(self, n): pass
    def click(self, s): return False

    def click_saved_profile(self, handle):
        self.log.append(("saved", handle))
        return self.clicks


def states(monkeypatch, *seq):
    it = iter(seq)
    monkeypatch.setattr(C, "session_state", lambda b, c: next(it))
    monkeypatch.setattr(C, "check_warning", lambda *a, **k: None)


def test_a_login_wall_is_answered_by_one_click_on_the_saved_profile_and_never_by_typing_a_password(monkeypatch, capsys):
    states(monkeypatch, "login_wall", "ok")
    creds = {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES"}
    b = ProfileBrowser()
    assert C.ensure_session(b, "instagram", IG, creds) == "ok"
    assert [x for x in b.log if isinstance(x, tuple)] == [("saved", "dummy_profile.1")]
    _out = capsys.readouterr().out
    assert "the saved profile (account name kept out of the log) was clicked on the login page and the site let it in (no password typed)" in _out and creds["cookies_from"] == "the saved profile (account name kept out of the log)"
    assert "dummy_profile.1" not in _out                                                             # ANSWERS J9: the name finds the button and is never printed
    states(monkeypatch, "login_wall", "login_wall")
    with pytest.raises(LoginWall) as e:
        C.ensure_session(ProfileBrowser(), "instagram", IG, {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES"})
    assert "The saved profile (account name kept out of the log) was clicked and the site still did not let it in (a password prompt is never filled in)." in str(e.value)
    states(monkeypatch, "login_wall")
    with pytest.raises(LoginWall) as e2:
        C.ensure_session(ProfileBrowser(clicks=False), "instagram", IG, {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES"})
    assert "The saved profile (account name kept out of the log) was not found on the login page, so nothing was clicked." in str(e2.value)
    states(monkeypatch, "login_wall")
    again = {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES", "_profile_tried": True}
    nb = ProfileBrowser()
    with pytest.raises(LoginWall):
        C.ensure_session(nb, "instagram", IG, again)
    assert not [x for x in nb.log if isinstance(x, tuple)]                                                                                               # once per run


def test_a_browser_that_cannot_swap_cookies_still_says_the_other_capture_was_not_tried(monkeypatch, capsys):
    states(monkeypatch, "login_wall")
    plain = SimpleNamespace(identity={"allow_login": False}, open=lambda u: None, wait=lambda s: None, screenshot=lambda n: None, click=lambda s: False)
    cfg = {k: v for k, v in IG.items() if k != "saved_profile"}
    with pytest.raises(LoginWall) as e:
        C.ensure_session(plain, "instagram", cfg, {"cookies": "[]", "cookies_from": "INSTAGRAM_SESSION_B64", "cookies_alt": "[]", "cookies_alt_from": "INSTAGRAM_COOKIES"})
    assert "the other capture (INSTAGRAM_COOKIES) could not be tried: this browser cannot swap cookies, so the first verdict stands" in capsys.readouterr().out
    assert "The other capture (INSTAGRAM_COOKIES) was tried too and showed the login page as well." in str(e.value)


# ---- footage: a rate limit leaves the platform alone for the run ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_platform_that_answers_rate_limited_is_left_alone_for_the_rest_of_the_run_across_brands(tmp_path):
    from contentintel import footage_fetch as FF
    from contentintel.brands import load_brand
    from test_footage import UploadDrive, fetch_world, Done
    brand = load_brand("swoveralls", "brands")
    store, drive, asked, deps = fetch_world(tmp_path, ["a1", "a2"])
    limited = set()

    def run_list(cmd, **kw):
        if "instagram" in cmd[-1]:
            return Done("", "ERROR: [Instagram] HTTP Error 429: Too Many Requests", 1)
        return Done(json.dumps({"id": "t1", "url": "https://www.tiktok.com/x/t1", "title": "T", "duration": 9}))
    lines, brought = FF.fetch_brand(brand, {}, store, drive, "2026-12-02T00:00:00Z", **{**deps, "run_list": run_list}, limited=limited)
    assert limited == {"instagram"} and brought >= 1
    lines2, _ = FF.fetch_brand(brand, {}, store, UploadDrive(), "2026-12-03T00:00:00Z", **{**deps, "run_list": run_list}, limited=limited)
    assert any("instagram swoveralls_: left for the next run (instagram already answered 'rate limited' in this run)" in ln or "instagram" in ln and "left for the next run" in ln for ln in lines2)
    store3, drive3, _a, deps3 = fetch_world(tmp_path / "two", ["p1", "p2", "p3"], failing={"p1"})
    deps3["download"] = lambda url, dest, c, m, t: (None, "ERROR: [instagram] HTTP Error 429: Too Many Requests")
    lim = set()
    lines3, none = FF.fetch_brand(brand, {}, store3, drive3, "2026-12-02T00:00:00Z", **deps3, limited=lim)
    assert none == 0 and "instagram" in lim and any("answered 'rate limited' (429): the rest of its posts are left for the next run" in ln for ln in lines3)


# ---- the daily health run cleans proven-dead models out of the lane chains -------------------------------------------------------------------------------------------------------------------------------

LANES = """lanes:
  alpha:
    chain:
      - {provider: p1, model: m1}
      - {provider: p2, model: "m/2:free"}
      - {provider: p3, model: m3}
  beta:
    chain:
      - {provider: p2, model: "m/2:free"}
pool:
  - {provider: p1, model: m1}
  - {provider: p2, model: "m/2:free"}
"""
DEAD = {"ok": False, "class": "dead", "error": "Not Found"}
NOT_AVAILABLE = {"ok": False, "class": "error", "error": "every routed provider reports the model as not available"}
GOOD = {"ok": True, "class": "", "error": ""}


@pytest.mark.parametrize("rec,dead", [(DEAD, True), (NOT_AVAILABLE, True), ({"ok": False, "class": "timeout", "error": "timed out"}, False), ({"ok": False, "class": "rate_limited", "error": "429 too many requests"}, False),
                                       ({"ok": False, "class": "error", "error": "HTTP 503 upstream error"}, False), ({"ok": False, "class": "credits", "error": "402 payment required"}, False), ({"ok": False, "class": "auth", "error": "401"}, False),
                                       (GOOD, False), ({"ok": False, "class": "skipped", "error": "Not Found"}, False)])
def test_only_a_not_found_or_a_model_every_provider_reports_unavailable_is_dead(rec, dead):
    assert LC.proven_dead(rec) is dead


def test_a_model_is_due_only_after_two_daily_runs_in_a_row_and_any_other_answer_breaks_the_row():
    s = LC.update_streaks({}, {("p2", "m"): DEAD, ("claude", "x"): DEAD}, "2026-12-01T05:00:00Z")
    assert s == {"p2/m": {"streak": 1, "last": "2026-12-01", "reason": "Not Found"}} and LC.due(s) == []
    s = LC.update_streaks(s, {("p2", "m"): DEAD}, "2026-12-01T17:00:00Z")
    assert s["p2/m"]["streak"] == 1                                                                                                                   # the same day counts once
    assert LC.due(LC.update_streaks(s, {("p2", "m"): DEAD}, "2026-12-02T05:00:00Z")) == ["p2/m"]
    assert LC.update_streaks(s, {("p2", "m"): {"ok": False, "class": "timeout", "error": "timed out"}}, "2026-12-02T05:00:00Z") == {}               # a bad day is not a dead model
    assert LC.update_streaks(s, {("p2", "m"): GOOD}, "2026-12-02T05:00:00Z") == {}
    assert LC.update_streaks(s, {("p2", "m"): {"ok": False, "class": "skipped", "error": ""}}, "2026-12-02T05:00:00Z") == s and LC.update_streaks(s, {}, "2026-12-02T05:00:00Z") == s


def test_removing_a_model_takes_its_exact_line_out_of_every_chain_and_the_pool_and_restoring_puts_each_back_where_it_stood():
    out, places = LC.remove_entries(LANES, "p2", "m/2:free")
    assert "m/2:free" not in out and [(p["label"], p["position"]) for p in places] == [("alpha", 1), ("beta", 0), ("pool", 1)] and out.count("provider: p1") == 2 and "{provider: p3, model: m3}" in out
    assert LC.restore_entries(out, "p2", "m/2:free", places) == LANES
    assert LC.remove_entries(LANES, "p9", "none")[1] == [] and LC.remove_entries(LANES, "p2", "m")[1] == []                                          # an exact provider and model, never a prefix
    assert LC.restore_entries("lanes:\n  alpha:\n    chain:\n      - {provider: p1, model: m1}\n", "p2", "m/2:free", [{"label": "gone", "position": 0, "line": ""}]) == "lanes:\n  alpha:\n    chain:\n      - {provider: p1, model: m1}\n"


def clean_world(tmp_path):
    lanes, dead, removed = tmp_path / "ai_lanes.yaml", tmp_path / "data" / "ai_model_dead.json", tmp_path / "ai_removed_models.json"
    lanes.write_text(LANES, encoding="utf-8")
    return lanes, dead, removed


def test_two_dead_runs_in_a_row_remove_the_model_and_record_it_and_a_later_good_answer_restores_it_where_it_stood(tmp_path):
    lanes, dead, removed = clean_world(tmp_path)
    kw = dict(lanes_path=lanes, dead_path=dead, removed_path=removed)
    r1 = LC.clean({("p2", "m/2:free"): DEAD, ("p1", "m1"): GOOD}, None, {}, "2026-12-01T05:00:00Z", **kw)
    assert r1["removed"] == [] and lanes.read_text(encoding="utf-8") == LANES and json.loads(dead.read_text(encoding="utf-8"))["p2/m/2:free"]["streak"] == 1 and not removed.exists()
    r2 = LC.clean({("p2", "m/2:free"): DEAD, ("p1", "m1"): GOOD}, None, {}, "2026-12-02T05:00:00Z", **kw)
    assert r2["removed"] == ["p2/m/2:free"] and "m/2:free" not in lanes.read_text(encoding="utf-8") and str(lanes) in r2["written"] and str(removed) in r2["written"]
    entry = json.loads(removed.read_text(encoding="utf-8"))[0]
    assert (entry["provider"], entry["model"], entry["date"], entry["reason"], entry["runs_dead"], entry["lanes"]) == ("p2", "m/2:free", "2026-12-02", "Not Found", 2, ["alpha", "beta", "pool"]) and LC.message_part(r2) == "removed dead model(s): p2/m/2:free"
    assert json.loads(dead.read_text(encoding="utf-8")) == {}                                                                                           # the streak of a removed model is closed
    still = LC.clean({}, None, {}, "2026-12-03T05:00:00Z", probe=lambda router, entries, cfg, now: {"p2/m/2:free": {"ok": False, "error": "Not Found"}}, **kw)
    assert still["restored"] == [] and "m/2:free" not in lanes.read_text(encoding="utf-8") and len(json.loads(removed.read_text(encoding="utf-8"))) == 1       # kept on the list and probed again
    back = LC.clean({}, None, {}, "2026-12-04T05:00:00Z", probe=lambda router, entries, cfg, now: {"p2/m/2:free": {"ok": True, "error": ""}}, **kw)
    assert back["restored"] == ["p2/m/2:free"] and lanes.read_text(encoding="utf-8") == LANES and json.loads(removed.read_text(encoding="utf-8")) == [] and LC.message_part(back) == "restored: p2/m/2:free"


def test_a_bad_day_never_removes_a_model_and_a_model_in_no_chain_is_not_kept_counting(tmp_path):
    lanes, dead, removed = clean_world(tmp_path)
    kw = dict(lanes_path=lanes, dead_path=dead, removed_path=removed)
    for day, rec in (("01", DEAD), ("02", {"ok": False, "class": "timeout", "error": "timed out"}), ("03", DEAD), ("04", {"ok": False, "class": "rate_limited", "error": "429"}), ("05", DEAD)):
        assert LC.clean({("p2", "m/2:free"): rec}, None, {}, f"2026-12-{day}T05:00:00Z", **kw)["removed"] == []
    assert lanes.read_text(encoding="utf-8") == LANES and not removed.exists()
    for day in ("06", "07"):
        out = LC.clean({("zz", "nowhere"): DEAD}, None, {}, f"2026-12-{day}T05:00:00Z", **kw)
    assert out["removed"] == [] and "zz/nowhere" not in json.loads(dead.read_text(encoding="utf-8"))


def test_the_health_command_runs_the_clean_up_only_when_auto_update_is_on_and_puts_its_words_in_the_commit_message():
    src = Path("contentintel/ai/commands.py").read_text(encoding="utf-8")
    assert 'if cfg["auto_update"]:' in src and "lc.clean(probes, router, cfg, now" in src and "lc.message_part(cleaned)" in src and 'removed_path=root / "ai_removed_models.json"' in src and "if lanes_file.is_file() else" in src
    wf = Path(".github/workflows/provider-health.yml").read_text(encoding="utf-8")
    assert "data/_shared/ai_model_dead.json data/_shared/ai_usage.json ai_lanes.yaml ai_removed_models.json" in wf and "ai_providers.yaml" not in wf.split("add_each data")[1].split("\n")[0]


def test_the_two_dead_models_are_out_of_every_chain_and_on_the_removed_list_and_restoring_them_gives_back_the_old_file():
    lanes = Path("ai_lanes.yaml").read_text(encoding="utf-8")
    removed = json.loads(Path("ai_removed_models.json").read_text(encoding="utf-8"))
    first_two = {("anyapi", "dots-studio/dots-3-note-preview:free"), ("nvidia", "google/gemma-4-31b-it")}                       # the two the first clean-up removed; later daily clean-ups add more entries (xkiro, 2026-12-03) and the list only grows
    assert first_two <= {(e["provider"], e["model"]) for e in removed}
    removed_all, removed = removed, [e for e in removed if (e["provider"], e["model"]) in first_two]
    assert "provider: nvidia, model: google/gemma-4-31b-it" not in lanes and "dots-3-note-preview" not in lanes and all(e["places"] and e["reason"] for e in removed_all)
    assert "account_verify_json" in lanes and sum(len(e["places"]) for e in removed) == 13
    back = lanes
    for e in reversed(removed):
        back = LC.restore_entries(back, e["provider"], e["model"], e["places"])
    assert back.count("dots-studio/dots-3-note-preview:free") == 1 and back.count("model: google/gemma-4-31b-it}") >= 12


# ---- the sabotage checks are kept honest on every push ---------------------------------------------------------------------------------------------------------------------------------------------

def test_the_retargeted_checks_are_applied_and_the_retired_ones_are_gone():
    sys.path.insert(0, "tests/sabotage")
    import retargets73 as T
    import run_observatory_sabotage as RS
    ids = {m[0] for m in RS.MUTATIONS}
    assert not ids & set(T.RETIRED) and set(T.RETARGET) <= ids and len(T.RETARGET) == 53 and len(T.RETIRED) == 7 and all(T.RETIRED.values())
    by = {m[0]: m for m in RS.MUTATIONS}
    assert by["u73z-time"][1:4] == T.RETARGET["u73z-time"] and by["u72-ca-lower-contra"][2] == T.RETARGET["u72-ca-lower-contra"][1]
    assert not ids & set(T.RETIRED) and "u73z-page-limit" not in {m[0] for m in RS.UPDATED_IDS_LIST} if hasattr(RS, "UPDATED_IDS_LIST") else True


def test_every_sabotage_check_targets_text_that_exists_exactly_once():
    sys.path.insert(0, "tests/sabotage")
    import run_observatory_sabotage as RS
    texts, bad = {}, []
    for mid, path, old, new, *_ in RS.MUTATIONS:
        texts.setdefault(path, Path(path).read_text(encoding="utf-8") if Path(path).is_file() else None)
        if texts[path] is None or texts[path].count(old) != 1 or old == new:
            bad.append(mid)
    assert not bad, f"{len(bad)} deliberate-bug check(s) would be called BAD (the text to break is not found exactly once): {sorted(bad)[:12]}"


def test_a_product_page_that_did_not_answer_is_not_read_and_a_run_with_nothing_read_still_prints_its_summary(tmp_path, capsys):
    store = store_with_products(tmp_path, ["a", "b"])
    calls = []

    def get(url):
        calls.append(url)
        return (503, "<html>" + SHOP + JUDGE + "</html>")                                              # a body is there, but the page did not answer: it must not be read as if it had
    assert reviews_cli.run_reviews(collect_args(), store, NOW, get=get, sleep=lambda s: None) == 1
    out = capsys.readouterr().out
    assert "a: the product page answered 503" in out and "b: the product page answered 503" in out and "read 0 of 2 product(s)" in out
    assert R.load(store, "duderobe").get("collect", {}) == {} and not [u for u in calls if "judge.me" in u]


# ---- the six checks the sabotage run showed the tests did not catch ---------------------------------------------------------------------------------------------------------------------------------

def test_the_smoke_tests_add_model_proof_records_what_the_gateways_call_returned(monkeypatch):
    from contentintel.ai import smoke
    ok = SimpleNamespace(add_missing_models=lambda pw, reg, env: (["groq/x", "kilo/y"], []))
    assert smoke.prove_add(ok, "pw", None, {}) == (smoke.ADD_CHECK, True, "2 added: groq/x, kilo/y")
    none = SimpleNamespace(add_missing_models=lambda pw, reg, env: ([], []))
    assert smoke.prove_add(none, "pw", None, {}) == (smoke.ADD_CHECK, True, "0 added")
    bad = SimpleNamespace(add_missing_models=lambda pw, reg, env: ([], ["groq/x: refused", "kilo/y: refused"]))
    assert smoke.prove_add(bad, "pw", None, {}) == (smoke.ADD_CHECK, False, "groq/x: refused; kilo/y: refused")
    monkeypatch.setattr(smoke, "switch_check", lambda rows, reg, env: (False, "openrouter/x is on but not approved"))
    assert smoke.switch_result([], None, {}) == (smoke.SWITCH_CHECK, False, "openrouter/x is on but not approved")
    monkeypatch.setattr(smoke, "switch_check", lambda rows, reg, env: (True, "all switched as expected"))
    assert smoke.switch_result([], None, {}) == (smoke.SWITCH_CHECK, True, "all switched as expected")
    src = Path("contentintel/ai/smoke.py").read_text(encoding="utf-8")
    assert "check(*prove_add(side, password, registry, environ))" in src and "check(*switch_result(rows, registry, environ))" in src


def test_a_voice_run_whose_every_ask_was_refused_says_that_no_call_was_made():
    from contentintel import research_tools as RT
    led = SimpleNamespace(month_used=lambda k: {"voice_apify_items": 12, "apify_items": 40}[k])
    asked = SimpleNamespace(monthly=60, shared_cap=300, spent_this_run=0, attempted=0)
    line = RT.apify_usage_line(asked, led)
    assert line == "Apify usage after this run: voice 12/60 items this month, all Apify use 40/300 (this run read 0; no call was made: every ask was refused, see the notes above)."
    made = SimpleNamespace(monthly=60, shared_cap=300, spent_this_run=25, attempted=2)
    assert RT.apify_usage_line(made, led) == "Apify usage after this run: voice 12/60 items this month, all Apify use 40/300 (this run read 25)."
    assert "print(apify_usage_line(lane, led))" in Path("contentintel/research_tools.py").read_text(encoding="utf-8")


def test_collect_prints_the_money_apify_has_left_whenever_apify_can_be_used(monkeypatch):
    from contentintel import cli
    monkeypatch.setattr(cli, "apify_budget_lines", lambda apify, today="": ["Apify budget: $12.40 left on the best key", "Apify keys: 2"])
    seen = []
    cli._print_apify_budget(object(), "apify", out=seen.append)
    assert seen == ["Apify budget: $12.40 left on the best key", "Apify keys: 2"]
    seen.clear()
    cli._print_apify_budget(object(), "fallback", out=seen.append)
    assert len(seen) == 2
    seen.clear()
    cli._print_apify_budget(object(), "browser", out=seen.append)
    cli._print_apify_budget(None, "apify", out=seen.append)
    assert seen == []                                                                                                                                  # a browser-only run and a run with no Apify key print nothing
    assert "    _print_apify_budget(apify, backend)" in Path("contentintel/cli.py").read_text(encoding="utf-8")


def test_a_call_that_is_about_to_spend_money_forgets_the_stale_usage_reading_first():
    import time
    from contentintel import apify as AP

    def http(method, url, *, params=None, json_body=None, headers=None, timeout=None):
        return 400, {"error": {"type": "invalid-input", "message": "bad"}}, None
    client = AP.Apify("tok", http=http, sleep=lambda s: None)
    client._usage_cache = (time.monotonic(), {"monthlyUsageUsd": 1.0})
    with pytest.raises(ProviderError):
        client.run("a/b", {}, max_items=1, max_cost_usd=0.1, mode="async")
    assert client._usage_cache is None


# ---- the login chain: the new session secret, then the saved-profile click, then the existing captures ---------------------------------------------------------------------------------------------------

import base64
from contentintel import cli as CLI

COOKIES = [{"name": "sessionid", "value": "abc", "domain": ".instagram.com", "path": "/"}, {"name": "csrftoken", "value": "t", "domain": ".instagram.com", "path": "/"}, {"name": "other", "value": "x", "domain": ".example.com", "path": "/"}]


def b64(obj):
    return base64.b64encode(json.dumps(obj).encode()).decode()


@pytest.mark.parametrize("value", [json.dumps(COOKIES), json.dumps({"cookies": COOKIES, "origins": []}), b64(COOKIES), b64({"cookies": COOKIES, "origins": []}), "  " + json.dumps(COOKIES) + "\n"])
def test_the_new_login_session_secret_may_be_a_cookie_export_a_storage_state_or_the_base64_of_either(value):
    got, why = CLI._login_session({"INSTAGRAM_LOGIN_SESSION": value})
    assert why == "" and [c["name"] for c in json.loads(got)] == ["sessionid", "csrftoken"]                                                       # only instagram.com cookies are kept


def test_an_unusable_login_session_secret_says_why_and_an_unset_one_says_nothing():
    assert CLI._login_session({}) == (None, "") and CLI._login_session({"INSTAGRAM_LOGIN_SESSION": "  "}) == (None, "")
    assert "is set but is not a cookie export" in CLI._login_session({"INSTAGRAM_LOGIN_SESSION": "just some text"})[1]
    assert "is set but is not a cookie export" in CLI._login_session({"INSTAGRAM_LOGIN_SESSION": json.dumps({"no": "cookies"})})[1]
    assert "holds no instagram.com sessionid cookie" in CLI._login_session({"INSTAGRAM_LOGIN_SESSION": json.dumps([COOKIES[1], COOKIES[2]])})[1]
    assert "holds no instagram.com sessionid cookie" in CLI._login_session({"INSTAGRAM_LOGIN_SESSION": json.dumps([{"name": "sessionid", "value": "", "domain": ".instagram.com"}])})[1]
    assert "holds no instagram.com sessionid cookie" in CLI._login_session({"INSTAGRAM_LOGIN_SESSION": json.dumps([{"name": "sessionid", "value": "v", "domain": ".example.com"}])})[1]


def test_the_chain_puts_the_new_session_first_and_the_existing_captures_after_it(monkeypatch):
    cfg = yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))
    state = {"cookies": [{"name": n, "value": "v", "domain": ".instagram.com", "path": "/", "expires": 4102444800} for n in ("sessionid", "csrftoken", "ds_user_id")], "origins": []}
    from contentintel import sessions as SS
    env = {SS.PLATFORMS["instagram"]["secret"]: b64(state), "INSTAGRAM_COOKIES": json.dumps([{"name": "sessionid", "value": "old", "domain": ".instagram.com", "path": "/"}]), "INSTAGRAM_LOGIN_SESSION": json.dumps(COOKIES)}
    e = CLI._site_creds(cfg, env)["instagram"]
    assert e["cookies_from"] == "INSTAGRAM_LOGIN_SESSION" and [c["name"] for c in json.loads(e["cookies"])] == ["sessionid", "csrftoken"]
    assert e["cookies_alt_from"] == "INSTAGRAM_SESSION_B64" and e["cookies_alt2_from"] == "INSTAGRAM_COOKIES" and "login_session_problem" not in e
    only = CLI._site_creds(cfg, {"INSTAGRAM_LOGIN_SESSION": json.dumps(COOKIES)})["instagram"]
    assert only["cookies_from"] == "INSTAGRAM_LOGIN_SESSION" and not [k for k in only if k.startswith("cookies_alt")]
    plain = CLI._site_creds(cfg, {"INSTAGRAM_COOKIES": env["INSTAGRAM_COOKIES"]})["instagram"]
    assert plain["cookies"] == env["INSTAGRAM_COOKIES"] and "cookies_alt" not in plain and "cookies_from" not in plain                              # no new secret: nothing changes
    bad = CLI._site_creds(cfg, {"INSTAGRAM_COOKIES": env["INSTAGRAM_COOKIES"], "INSTAGRAM_LOGIN_SESSION": "junk"})["instagram"]
    assert bad["cookies"] == env["INSTAGRAM_COOKIES"] and "is set but is not a cookie export" in bad["login_session_problem"]
    assert CLI.LOGIN_SESSION_SECRET in dict(CLI._secrets_status(cfg, {"INSTAGRAM_LOGIN_SESSION": "x"})) and dict(CLI._secrets_status(cfg, {"INSTAGRAM_LOGIN_SESSION": "x"}))["INSTAGRAM_LOGIN_SESSION"] == "set"


class ChainBrowser:
    identity = {"allow_login": False}

    def __init__(self, click=True):
        self.click, self.log = click, []

    def open(self, url): self.log.append("open")
    def wait(self, s): pass
    def screenshot(self, n): pass
    def click_saved_profile(self, handle): self.log.append(("click", handle)); return self.click
    def swap_cookies(self, cookies): self.log.append(("swap", cookies[0]["value"]))


ALT = json.dumps([{"name": "sessionid", "value": "alt1", "domain": ".instagram.com", "path": "/"}])
ALT2 = json.dumps([{"name": "sessionid", "value": "alt2", "domain": ".instagram.com", "path": "/"}])


def chain_creds():
    return {"cookies": json.dumps(COOKIES), "cookies_from": "INSTAGRAM_LOGIN_SESSION", "cookies_alt": ALT, "cookies_alt_from": "INSTAGRAM_SESSION_B64", "cookies_alt2": ALT2, "cookies_alt2_from": "INSTAGRAM_COOKIES"}


def test_when_the_new_session_is_refused_the_saved_profile_is_clicked_before_any_existing_capture_is_swapped_in(monkeypatch, capsys):
    states(monkeypatch, "login_wall", "ok")                                                                                                           # the click lets it in: the existing captures are never swapped in
    b = ChainBrowser()
    creds = chain_creds()
    assert C.ensure_session(b, "instagram", IG, creds) == "ok" and [x for x in b.log if isinstance(x, tuple)] == [("click", "dummy_profile.1")]
    states(monkeypatch, "login_wall", "login_wall", "login_wall", "ok")                                                                               # the click fails too: the first existing capture still wall, the second lets it in
    b2 = ChainBrowser()
    creds2 = chain_creds()
    assert C.ensure_session(b2, "instagram", IG, creds2) == "ok"
    assert [x for x in b2.log if isinstance(x, tuple)] == [("click", "dummy_profile.1"), ("swap", "alt1"), ("swap", "alt2")]
    out = capsys.readouterr().out
    assert "the other capture (INSTAGRAM_COOKIES) worked and was used for this read" in out and creds2["cookies_from"] == "INSTAGRAM_COOKIES"


def test_when_every_route_in_the_chain_fails_the_message_names_each_one_tried(monkeypatch):
    states(monkeypatch, "login_wall", "login_wall", "login_wall")
    b = ChainBrowser(click=False)
    creds = chain_creds()
    creds["login_session_problem"] = "INSTAGRAM_LOGIN_SESSION is set but holds no instagram.com sessionid cookie"
    with pytest.raises(LoginWall) as e:
        C.ensure_session(b, "instagram", IG, creds)
    msg = str(e.value)
    assert [x for x in b.log if isinstance(x, tuple)] == [("click", "dummy_profile.1"), ("swap", "alt1"), ("swap", "alt2")]
    assert "the session in INSTAGRAM_LOGIN_SESSION was not accepted from this runner." in msg and "The other captures (INSTAGRAM_SESSION_B64 and INSTAGRAM_COOKIES) were tried too and showed the login page as well." in msg
    assert "The saved profile (account name kept out of the log) was not found on the login page, so nothing was clicked." in msg and "INSTAGRAM_LOGIN_SESSION is set but holds no instagram.com sessionid cookie." in msg


@pytest.mark.parametrize("wf", ["acceptance", "collect", "request", "research-tools"])
def test_the_new_login_session_secret_reaches_every_step_that_hands_the_collectors_their_captures(wf):
    doc = yaml.safe_load(Path(f".github/workflows/{wf}.yml").read_text(encoding="utf-8"))
    seen = 0
    for job in doc["jobs"].values():
        for step in job.get("steps", []):
            env = step.get("env") or {}
            if "INSTAGRAM_COOKIES" in env and "INSTAGRAM_SESSION_B64" in env:
                seen += 1
                assert env.get("INSTAGRAM_LOGIN_SESSION") == "${{ secrets.INSTAGRAM_LOGIN_SESSION }}", f"{wf}: {step.get('name')}"
    assert seen >= 1


def test_the_saved_profile_setting_must_be_a_plain_account_name():
    from contentintel import browser as B
    cfg = yaml.safe_load(Path("browser.yaml").read_text(encoding="utf-8"))
    for bad in ("https://www.instagram.com/dummy_profile.1/", "dummy profile 1", "", "h", 5, "x" * 31):
        broken = json.loads(json.dumps(cfg))
        broken["sites"]["instagram"]["saved_profile"] = bad
        Path("/tmp/browser_bad.yaml").write_text(yaml.safe_dump(broken), encoding="utf-8")
        with pytest.raises(B.BrowserError, match="saved_profile must be an account name"):
            B.load_browser_settings("/tmp/browser_bad.yaml")
    assert "saved_profile" not in B.load_browser_settings("browser.yaml")["sites"]["instagram"]          # ANSWERS J12: no name in the public file
