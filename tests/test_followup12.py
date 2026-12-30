"""Update 73 v10 (follow-up 11): the brief pipeline no longer accepts an answer with no concepts, a 500/429 never marks a product gone, long log lines are cut at a word."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contentintel import apify, brief as BF, reviews as R, reviews_cli                       # noqa: E402
from tests.test_followup11 import NOW, PageStore, collect_args, store_with_products         # noqa: E402


def test_a_brief_wrapped_or_renamed_by_the_model_is_read_as_the_brief_it_is():
    concept = {"name": "A", "hook": "Try this first"}
    assert BF._unwrap_brief({"brief": {"title": "t", "concepts": [concept]}})["concepts"] == [concept]
    assert BF._unwrap_brief({"result": {"output": {"concepts": [concept]}}})["concepts"] == [concept]
    assert BF._unwrap_brief([concept])["concepts"] == [concept]
    assert BF._unwrap_brief({"title": "t", "ideas": [concept]})["concepts"] == [concept]
    assert BF._unwrap_brief({"title": "t"}) == {"title": "t"} and BF._unwrap_brief("text") == "text"


def test_an_answer_with_no_concepts_fails_and_says_what_it_looked_like():
    with pytest.raises(BF.BriefError) as err:
        BF.clean_brief({"title": "t", "summary": "x"}, set(), set(), 6)
    assert "no 'concepts' list (its keys: summary, title)" in str(err.value)
    with pytest.raises(BF.BriefError) as err:
        BF.clean_brief({"concepts": [{"name": "a"}, "text", {"name": "b", "hook": ""}]}, set(), set(), 6)
    assert "'concepts' held 3 entries, 2 of them objects, 0 with a hook" in str(err.value)
    brief, _notes = BF.clean_brief({"brief": {"concepts": [{"name": "a", "hook": "Hello there"}]}}, set(), set(), 6)
    assert brief["concepts"][0]["hook"] == "Hello there"


def test_the_brief_lane_only_accepts_an_answer_with_concepts_that_have_hooks():
    import yaml
    lane = yaml.safe_load(Path("ai_lanes.yaml").read_text(encoding="utf-8"))["lanes"]["brief_json"]
    schema = lane["output"]["schema"]
    import jsonschema
    jsonschema.validate({"concepts": [{"hook": "Try this"}]}, schema)
    for bad in ({"title": "t"}, {"concepts": []}, {"concepts": [{"name": "x"}]}, {"concepts": [{"hook": ""}]}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)


def test_one_re_ask_follows_an_answer_with_no_concepts_and_the_prompt_says_why(monkeypatch):
    from types import SimpleNamespace
    asked = []

    class Fake:
        notes = []

        def json_task(self, system, user, max_tokens=None):
            asked.append(user)
            return {"title": "t"} if len(asked) == 1 else {"concepts": [{"name": "a", "hook": "A real hook", "script": "line", "visual_direction": "v", "cta": "c"}]}

    monkeypatch.setattr(BF.SR, "for_job", lambda client, job: client)
    monkeypatch.setattr(BF, "check_brief", lambda *a, **k: [])
    brand = SimpleNamespace(name="B", domain="b.com", claims=[], slug="b")
    ruleset = SimpleNamespace(rules={}, digest="d")
    monkeypatch.setattr(BF, "build_prompt", lambda *a, **k: "PROMPT")
    budget = SimpleNamespace(take=lambda: True, cap=10)
    settings = SimpleNamespace(brief_max_concepts=6, brief_max_calls=3)
    brief, _violations, notes, calls = BF.write_brief(Fake(), brand, "ask", [], {}, ruleset, settings, budget)
    assert len(asked) == 2 and "Your previous answer was rejected" in asked[1] and "no 'concepts' list" in asked[1]
    assert brief["concepts"][0]["hook"] == "A real hook" and calls == 2 and notes[0].startswith("the first answer had no usable concepts")
    asked.clear()
    settings.brief_max_calls = 1                                                                 # no call left: the failure stands, with its shape
    class Always(Fake):
        def json_task(self, system, user, max_tokens=None):
            asked.append(user)
            return {"title": "t"}
    with pytest.raises(BF.BriefError, match="no usable concepts"):
        BF.write_brief(Always(), brand, "ask", [], {}, ruleset, settings, budget)
    assert len(asked) == 1


@pytest.mark.parametrize("probe", [500, 429, 503, 0, 200])
def test_a_probe_that_is_not_404_or_410_never_marks_a_product_gone(tmp_path, capsys, probe):
    store = store_with_products(tmp_path, ["live"])
    server = PageStore(404, probe)
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert R.load(store, "duderobe").get("collect", {}) == {} and "not marked gone, asked again next run" in out and "(not 404 or 410)" in out


def test_a_410_on_both_addresses_is_gone(tmp_path):
    store = store_with_products(tmp_path, ["live"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=PageStore(410, 410).get, sleep=lambda s: None)
    assert R.load(store, "duderobe")["collect"]["live"]["gone"] is True


def test_a_long_line_is_cut_at_a_word_with_an_ellipsis_and_a_short_one_is_left_alone():
    assert apify.cut_at_word("short line", 600) == "short line"
    long = "word " * 200
    cut = apify.cut_at_word(long.strip(), 600)
    assert len(cut) <= 604 and cut.endswith("word ...") and "wor ..." not in cut
    assert apify.cut_at_word("a" * 700, 600).endswith("a ...") and apify.cut_at_word(None, 5) == ""


# ---- the any-app review reader ----------------------------------------------------------------------------------------------------------------------------------------------------------------------
from contentintel import review_sniff as SN                                                                          # noqa: E402


def _rows(n, start=0):
    return [{"id": i, "score": 5 - (i % 3), "content": f"Loved it number {i}", "title": f"T{i}", "createdAt": f"2026-11-{(i % 27) + 1:02d}T10:00:00Z", "user": {"displayName": f"Pat {i}"}} for i in range(start, start + n)]


def test_review_rows_are_found_in_any_apps_answer_whatever_its_keys_are_called():
    yotpo = {"reviews": _rows(3), "pagination": {"page": 1}}
    junip = {"data": {"product_reviews": [{"body": "Great fit", "rating": 4, "author": "Sam", "created_at": "2026-10-01"}, {"body": "Runs small", "star_rating": 2, "author": {"name": "Ann"}, "created_at": "2026-10-02"}]}}
    okendo = {"reviews": [{"reviewId": "x", "body": "Soft", "rating": 5, "reviewer": {"displayName": "Jo"}, "dateCreated": "2026-09-01"}]}
    import json
    for payload, count in ((yotpo, 3), (junip, 2), (okendo, 1)):
        got = SN.parse_generic(json.dumps(payload), handle="h", url="https://x/y")
        assert len(got) == count and all(r["body"] and r["rating"] >= 1 and r["handle"] == "h" for r in got)
    assert SN.parse_generic(json.dumps(junip))[1]["reviewer"] == "Ann" and SN.parse_generic(json.dumps(yotpo))[0]["date"] == "2026-11-01"
    for not_reviews in ('{"products": [{"title": "Overalls", "description": "Soft cotton overalls", "price": 5}]}', "<html>", '{"items": [{"text": "hi there", "name": "n"}]}', "", '{"reviews": []}', '[1, 2]'):
        assert SN.parse_generic(not_reviews) == []


def test_the_reader_picks_the_answer_with_the_most_reviews_and_names_the_other_hosts():
    import json
    answers = [("https://shop.com/cart.json", '{"items": []}'), ("https://api.reviewapp.io/v1/p/9/reviews?page=1", json.dumps({"reviews": _rows(4)})), ("https://cdn.other.com/x.json", json.dumps({"reviews": _rows(2)}))]
    url, text, count = SN.best_answer(answers, "shop.com")
    assert url.startswith("https://api.reviewapp.io") and count == 4
    assert SN.called_hosts(answers, "shop.com") == ["api.reviewapp.io", "cdn.other.com"] and SN.best_answer([("u", "{}")]) is None


def test_next_pages_follow_the_answers_own_address_then_a_page_number_and_otherwise_stop():
    import json
    assert SN.next_address("https://a.io/r?page=1&per=10", 2, "{}") == "https://a.io/r?page=2&per=10"
    assert SN.next_address("https://a.io/r/page/1", 3, "{}") == "https://a.io/r/page/3"
    assert SN.next_address("https://a.io/r?x=1", 2, json.dumps({"pagination": {"next": "/r?cursor=abc"}})) == "https://a.io/r?cursor=abc"
    assert SN.next_address("https://a.io/r?x=1", 2, json.dumps({"nextUrl": "https://a.io/n"})) == "https://a.io/n" and SN.next_address("https://a.io/r?x=1", 2, "{}") is None


class SniffStore:
    """The store: product pages that name no app, and a review service the 'browser' found, three pages long."""
    API = "https://api.reviewapp.io/v1/p/9/reviews"

    def __init__(self):
        self.asked, self.sniffed = [], []

    def get(self, url):
        self.asked.append(url)
        import json
        if url.startswith(self.API):
            page = int(url.split("page=")[1].split("&")[0]) if "page=" in url else 1
            return 200, json.dumps({"reviews": _rows(5, (page - 1) * 5) if page <= 3 else []})
        return 200, "<html><body>no app named here</body></html>"

    def sniff(self, url):
        import json
        self.sniffed.append(url)
        return [("https://shop.com/cart.json", "{}"), (self.API + "?page=1&per=5", json.dumps({"reviews": _rows(5)}))]


def test_a_store_whose_pages_name_no_app_is_read_through_the_address_its_widget_calls(tmp_path, capsys):
    store = store_with_products(tmp_path, ["live"])
    server = SniffStore()
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None, sniff=server.sniff)
    out = capsys.readouterr().out
    entry = R.load(store, "duderobe")["collect"]["live"]
    assert server.sniffed == ["https://duderobe.com/products/live"] and len(R.load(store, "duderobe")["reviews"]) == 15
    assert entry["complete"] is True and entry["pages"] == 3 and "api.reviewapp.io (found from the page)" in entry["app"]
    assert "the reviews on live come from api.reviewapp.io (found by watching the page's own requests)" in out and "app(s) that gave the reviews: api.reviewapp.io (found from the page)" in out
    assert [u for u in server.asked if u.startswith(server.API)] == [server.API + f"?page={n}&per=5" for n in (2, 3, 4)]


def test_without_a_browser_or_with_nothing_in_the_page_the_run_says_so_and_goes_on(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(reviews_cli, "SNIFF_GIVE_UP", 3)                                                  # the shipped value is 8 (tests/test_followup14.py); the rule itself is the same at any number
    store = store_with_products(tmp_path, ["a", "b", "c", "d"])
    server = SniffStore()
    calls = []

    def empty(url):
        calls.append(url)
        return [("https://widgets.example.net/a.json", '{"x": 1}')]
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None, sniff=empty)
    out = capsys.readouterr().out
    assert len([c for c in calls if "/products/" in c]) == 3 and "found no review list on 3 products in a row, so it is not used again for products in this run (the shop's own review pages are still opened); hosts the pages called: widgets.example.net" in out
    assert "hosts the product pages called when watched in a browser (none held a review list): widgets.example.net" in out
    assert "watched in a browser, the page called widgets.example.net and none of its JSON answers held a list of reviews" in R.load(store, "duderobe")["collect"]["a"]["note"]
    store2 = store_with_products(tmp_path / "two", ["a"])
    reviews_cli.run_reviews(collect_args(), store2, NOW, get=server.get, sleep=lambda s: None, sniff=lambda url: None)
    assert "no browser is installed in this run" in capsys.readouterr().out
    off = store_with_products(tmp_path / "three", ["a"])
    reviews_cli.run_reviews(collect_args(), off, NOW, get=server.get, sleep=lambda s: None)                           # no sniff given: a plain run starts no browser
    assert "watched in a browser" not in capsys.readouterr().out


def test_a_real_browser_finds_the_review_address_a_page_calls_after_it_loads(tmp_path):
    """End to end with the sandbox's Chromium: a page that fetches its reviews from a SECOND host after loading, nothing about the app in the HTML."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            page = int(self.path.split("page=")[1].split("&")[0]) if "page=" in self.path else 1
            body = json.dumps({"reviews": _rows(5, (page - 1) * 5) if page <= 2 else []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    api = HTTPServer(("127.0.0.1", 0), Api)

    class Shop(BaseHTTPRequestHandler):
        def do_GET(self):
            body = ("<html><body><h1>Overalls</h1><div id=r>loading</div><script>setTimeout(function(){fetch('http://127.0.0.1:%d/v1/reviews?page=1&per=5').then(r=>r.json()).then(j=>{document.getElementById('r').textContent='ok'})},800)</script></body></html>" % api.server_port).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    shop = HTTPServer(("127.0.0.1", 0), Shop)
    for s in (api, shop):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        if SN.default_sniffer() is None:
            pytest.skip("no Playwright in this environment")
        answers = SN.sniff_with_playwright(f"http://127.0.0.1:{shop.server_port}/", wait_seconds=3, scrolls=1)
    finally:
        api.shutdown()
        shop.shutdown()
    if answers is None:
        pytest.skip("Chromium could not start here")
    best = SN.best_answer(answers, "127.0.0.1")
    assert best is not None and "/v1/reviews?page=1" in best[0] and best[2] == 5
    reader = SN.build_reader(best[0], "api.test", "overalls")
    assert reader["next"](2, best[1]).endswith("page=2&per=5") and len(reader["parse"](best[1])) == 5


# ---- Reddit: the stored session is the actor's sessionToken -----------------------------------------------------------------------------------------------------------------------------------------
def _reddit_secret(cookies):
    import base64
    import json
    return base64.b64encode(json.dumps(cookies).encode()).decode()


def test_the_stored_reddit_session_gives_the_actor_its_session_token_and_nothing_else_is_taken():
    from contentintel import voice as V
    cookies = [{"name": "token_v2", "value": "JWT.value.here", "domain": ".reddit.com", "path": "/"}, {"name": "reddit_session", "value": "SESSIONVALUE", "domain": ".reddit.com", "path": "/"},
               {"name": "csv", "value": "other", "domain": ".reddit.com", "path": "/"}, {"name": "reddit_session", "value": "WRONGSITE", "domain": ".example.com", "path": "/"}]
    assert V.reddit_session_tokens({"REDDIT_SESSION_B64": _reddit_secret(cookies)}) == ["SESSIONVALUE", "JWT.value.here"]
    assert V.reddit_session_tokens({"REDDIT_SESSION_B64": json_text(cookies)}) == ["SESSIONVALUE", "JWT.value.here"]
    for bad in ({}, {"REDDIT_SESSION_B64": ""}, {"REDDIT_SESSION_B64": "not base64 !!"}, {"REDDIT_SESSION_B64": _reddit_secret([{"name": "csv", "value": "x", "domain": ".reddit.com"}])}):
        assert V.reddit_session_tokens(bad) == []


def json_text(obj):
    import json
    return json.dumps(obj)


def test_the_reddit_actor_is_asked_with_the_session_token_in_both_forms_and_a_failure_never_prints_it():
    from test_apify_budget import lane
    from contentintel.providers import ProviderError
    seen = []

    class Refusing:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            seen.append(payload)
            raise ProviderError("Apify: the actor run ended FAILED: Invalid input - sessionToken SESSIONVALUE was refused")
    lv = lane(Refusing())
    lv.reddit_tokens = ["SESSIONVALUE", "JWT.second"]
    _items, notes = lv.run("overalls", reddit_backup=True)
    reddit = [p for p in seen if ("searches" in p or "startUrls" in p) and "sessionToken" in p]               # (a third, token-free ask is the no-login fallback: tests/test_followup14.py)
    assert reddit[0]["sessionToken"] == "SESSIONVALUE" and reddit[1]["sessionToken"] == "JWT.second" and len(reddit) == 2
    assert not any("SESSIONVALUE" in n or "JWT.second" in n for n in notes) and any("[session token]" in n for n in notes)


def test_without_a_stored_session_the_actor_input_is_unchanged():
    from test_apify_budget import lane
    seen = []

    class Quiet:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            seen.append(payload)
            return []
    lv = lane(Quiet())
    lv.run("overalls", reddit_backup=True)
    assert all("sessionToken" not in p for p in seen) and lv.reddit_tokens == []


# ---- the login chain names every link and its result ------------------------------------------------------------------------------------------------------------------------------------------------
from types import SimpleNamespace                                                                                      # noqa: E402

from contentintel import collectors as C                                                                               # noqa: E402
from contentintel.browser import LoginWall                                                                              # noqa: E402
from tests.test_followup11 import IG, ProfileBrowser, states                                                            # noqa: E402


def test_the_log_names_each_chain_link_tried_and_what_it_gave(monkeypatch, capsys):
    states(monkeypatch, "login_wall", "ok")
    creds = {"cookies": "[]", "cookies_from": "INSTAGRAM_LOGIN_SESSION"}
    assert C.ensure_session(ProfileBrowser(), "instagram", IG, creds) == "ok"
    out = capsys.readouterr().out
    assert "instagram: login chain: INSTAGRAM_LOGIN_SESSION -> the login page; saved profile -> clicked, the site let it in. Read with: the saved profile (account name kept out of the log)" in out
    assert "dummy_profile.1" not in out                                                              # ANSWERS J9: the account name is never printed
    states(monkeypatch, "ok")
    C.ensure_session(ProfileBrowser(), "instagram", IG, {"cookies": "[]", "cookies_from": "INSTAGRAM_LOGIN_SESSION"})
    assert "instagram: login chain: INSTAGRAM_LOGIN_SESSION -> the site let it in. Read with: INSTAGRAM_LOGIN_SESSION" in capsys.readouterr().out


def test_a_chain_where_nothing_got_in_says_so_with_every_result(monkeypatch, capsys):
    states(monkeypatch, "login_wall", "login_wall")
    with pytest.raises(LoginWall):
        C.ensure_session(ProfileBrowser(), "instagram", IG, {"cookies": "[]", "cookies_from": "INSTAGRAM_LOGIN_SESSION"})
    out = capsys.readouterr().out
    assert "instagram: login chain: INSTAGRAM_LOGIN_SESSION -> the login page; saved profile -> clicked, the site still showed the login page. No link got in: the read goes on logged out and says so" in out
    assert "dummy_profile.1" not in out                                                              # ANSWERS J9
    states(monkeypatch, "login_wall")
    with pytest.raises(LoginWall):
        C.ensure_session(ProfileBrowser(clicks=False), "instagram", IG, {"cookies": "[]", "cookies_from": "INSTAGRAM_LOGIN_SESSION"})
    assert "saved profile -> not found on the login page, nothing clicked" in capsys.readouterr().out
    states(monkeypatch, "login_wall")
    plain = SimpleNamespace(identity={"allow_login": False}, open=lambda u: None, wait=lambda s: None, screenshot=lambda n: None, click=lambda s: False)
    with pytest.raises(LoginWall):
        C.ensure_session(plain, "instagram", {k: v for k, v in IG.items() if k != "saved_profile"}, {"cookies": "[]", "cookies_from": "A", "cookies_alt": "[]", "cookies_alt_from": "INSTAGRAM_COOKIES"})
    assert "INSTAGRAM_COOKIES -> could not be tried (this browser cannot swap cookies)" in capsys.readouterr().out


# ---- suspected removals: the store itself says which are real --------------------------------------------------------------------------------------------------------------------------------------
from contentintel import sync as SYNC                                                                                  # noqa: E402


def test_each_suspected_removal_is_checked_against_the_stores_own_product_page():
    pending = [{"product_id": "1", "title": "Gone Robe", "handle": "gone-robe", "suspected_since": "2026-12-01T00:00:00Z"},
               {"product_id": "2", "title": "Hidden Tee", "handle": "hidden-tee", "suspected_since": "2026-12-01T00:00:00Z"},
               {"product_id": "3", "title": "Busy", "handle": "busy", "suspected_since": "2026-12-01T00:00:00Z"},
               {"product_id": "4", "title": "No handle", "handle": "", "suspected_since": "2026-12-01T00:00:00Z"}]
    answers = {"https://s.com/products/gone-robe.json": 404, "https://s.com/products/hidden-tee.json": 200, "https://s.com/products/busy.json": 503}
    asked = []

    def get(url):
        asked.append(url)
        return answers[url], ""
    probes = SYNC.probe_pending("s.com", pending, get)
    assert probes == {"1": ("gone from the store", 404), "2": ("still served by the store (only missing from the feed)", 200), "3": ("unknown", 503), "4": ("unknown", 0)} and len(asked) == 3
    assert SYNC.probe_pending("s.com", [{"product_id": "9", "handle": "x"}], lambda u: (410, ""))["9"][0] == "gone from the store"
    result = SimpleNamespace(brand="b", state="ok", count=3, gate=SimpleNamespace(status="pass", reasons=[]), events=[], wrote=[], pending_removals=pending, readiness={}, needs_facts=[], unknown_manual_handles=[], fact_conflicts=[])
    text = SYNC.format_report(result, probes)
    text_ = SYNC.format_report(result, probes, "2026-12-11T00:00:00Z")                        # FOLLOW-UP 54: each line also says how long it has waited
    assert "Gone Robe (id 1, since 2026-12-01T00:00:00Z, waiting 10 day(s)): the store's own page says gone from the store (404)" in text_ and "NOTHING is deleted" in text_
    assert "Gone Robe (id 1, since 2026-12-01T00:00:00Z" in text and "): the store's own page says gone from the store (404)" in text
    assert "The store's own pages say: 1 gone from the store, 1 still served by the store (only missing from the feed), 2 unknown. A product the store no longer shows is archived automatically at the next sync" in text          # ANSWERS J7: the owner rule of 29 Dec 2026 replaced "only a person confirms"
    assert "the store's own page says" not in SYNC.format_report(result)


# ---- DeFi baseline rules -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_defi_snacks_has_a_rule_set_built_only_from_its_recorded_claim_gaps():
    from contentintel import rules as RULES
    import yaml
    rs = RULES.load_ruleset("briefs/defi-snacks-baseline/rules.yaml")
    assert rs.brand == "defi_snacks" and rs.rules["claim_rules"]["allowed_offers"] == [] and rs.open_questions
    found = {v.message for v in RULES.check_text(rs, "A Shelfies Award Winner seen on Good Morning America, guaranteed")}
    assert {"Contains banned word 'Shelfies Award Winner'", "Contains banned word 'Good Morning America'", "Contains banned word 'guaranteed'"} <= found
    assert not RULES.check_text(rs, "A 2025 Shelfie finalist with real chocolate and sprouted buckwheat crunch")
    seed = yaml.safe_load(Path("brands/defi_snacks/claims_seed.yaml").read_text(encoding="utf-8"))
    awards = [c["text"] for c in seed if c.get("status") in ("blocked", "unverified", "conflicted") and ("Shelfies" in c["text"] or "Good Morning" in c["text"])]
    assert len(awards) == 2                                                                                           # the two banned award/press phrases come from the research's own gap list
