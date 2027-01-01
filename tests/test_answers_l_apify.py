"""ANSWERS L (1 Jan 2027, owner requirement): Instagram through the saved login AND Apify in the same run, and the owner's per-platform Apify budget ($25 plan inside the live $30 pool).

Owner's words: "Use Apify alongside cookie, not only fallback: cookie for named creators/profiles and logged-in context; Apify hashtag/discovery for broader public posts/reels. Merge, dedupe by URL/shortcode,
per-creator/per-hashtag caps, judge. Don't spend Apify duplicating items cookie already returned well. If cookie refused, Apify carries Instagram same run, including scheduled Collect Wed Jan 6.
Apify budget: Instagram $6 max of $25, TikTok $6, Meta $3.50, Reddit $2, X+LinkedIn $1, Inspiration/other $2, Acceptance $1.50, reserve $3. Platform caps + protected floors, actual spend by platform,
cost per kept item. Reconcile live pool 5 keys/$30, $8.69 left."   All names below are made up; no network, no real Apify."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from contentintel import apify as A
from contentintel import apify_platforms as AP
from contentintel import browser as B
from contentintel import collectors as C
from contentintel import instagram_mix as IGM
from contentintel import research as R
from contentintel import route_ladder as RL
from contentintel import yield_ledger as YL
from contentintel.providers import ProviderConfigError
from contentintel.store import Store

from fake_browser import Factory, FakeBrowser
from test_collectors import CREDS, site, write_research

NOW = "2027-01-06T06:00:00Z"                     # the scheduled Collect of Wednesday 6 January 2027
HASHTAG_ACTOR = "apify/instagram-hashtag-scraper"
PROFILE_ACTOR = "apify/instagram-scraper"
LIVE = [("key1", {"limit": 5.0, "used": 0.0, "ends": "2027-01-20"}), ("key2", {"limit": 5.0, "used": 4.79, "ends": "2027-01-15"}), ("key3", {"limit": 5.0, "used": 2.90, "ends": "2027-01-18"}),
        ("key4", {"limit": 5.0, "used": 4.77, "ends": "2027-01-01"}), ("key5", {"limit": 10.0, "used": 8.90, "ends": "2027-01-17"})]          # the Acceptance #74 log of 1 Jan 2027: $8.64 left of $30.00


@pytest.fixture
def cfg():
    return B.load_browser_settings("browser.yaml")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def settings():
    return replace(C.load_collector_settings("does-not-exist.yaml"), benchmarks_enabled=False, auto_enabled=False)


def post(code, who, tags=()):
    return {"pk": code, "code": code, "taken_at": 1767000000, "caption": {"text": f"post {code} " + " ".join("#" + t for t in tags)}, "like_count": 3, "comment_count": 1, "user": {"username": who}}


def apify_post(code, who, tags=(), reel=False):
    return {"shortCode": code, "url": f"https://www.instagram.com/{'reel' if reel else 'p'}/{code}/?utm=x", "caption": f"apify {code}", "ownerUsername": who, "hashtags": list(tags),
            "likesCount": 9, "commentsCount": 2, "timestamp": "2026-12-30T10:00:00.000Z"}


class FakeApify:
    """Stands in for the Apify pool: records every read, answers by actor."""

    def __init__(self, by_actor):
        self.by, self.calls = by_actor, []

    def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
        self.calls.append({"actor": actor, "payload": payload, "max_items": max_items, "reason": RL._CTX.get("trigger")})
        return [dict(x) for x in self.by.get(actor, [])]


def ig_world(cfg, profiles=None, tags=None, wall=False):
    logged = {site(cfg, "instagram")["logged_in_any"][0]}
    if wall:
        ig = FakeBrowser({}, present_always={site(cfg, "instagram")["login_wall_any"][0]})
    else:
        pages = {f"https://www.instagram.com/{name}/": {"json": [{"media": items}]} for name, items in (profiles or {}).items()}
        pages["https://www.instagram.com/explore/tags/"] = {"json": [{"media": tags or []}]}
        ig = FakeBrowser(pages, present_always=logged)
    return Factory({"instagram": ig})


SEEDS = {"social": {"instagram": {"hashtags": ["alpha", "beta"], "creators": ["maker_one", "maker_two"]}}}


def collect(store, tmp_path, swov, cfg, settings, factory, apify, backend="fallback", data=SEEDS):
    write_research(tmp_path, swov, {"track_own_brand": False, "auto_seeds": False, **data})
    return C.run_collect([swov], store, browser_factory=factory, creds=CREDS, settings=settings, browser_cfg=cfg, ledger_cls=R.Ledger, sources=["instagram"], now=NOW, run_id="r1",
                         root=str(tmp_path / "brands"), apify=apify, backend=backend)


# ---- the split: named creators through the saved login, hashtags through Apify, in the same run ----------------------------------------------------------------------------------

def test_named_creators_are_read_with_the_saved_login_and_hashtags_through_apify_in_the_same_run(tmp_path, store, swov, cfg, settings):
    f = ig_world(cfg, profiles={"maker_one": [post("one1", "maker_one"), post("one2", "maker_one"), post("one3", "maker_one")], "maker_two": [post("two1", "maker_two")]})
    fake = FakeApify({HASHTAG_ACTOR: [apify_post("tagA1", "someone_a", ["alpha"]), apify_post("tagB1", "someone_b", ["beta"])], PROFILE_ACTOR: [apify_post("two9", "maker_two")]})
    result = collect(store, tmp_path, swov, cfg, settings, f, fake)
    opened = f.browsers["instagram"].opened
    assert any(u.startswith("https://www.instagram.com/maker_one/") for u in opened) and not any("/explore/tags/" in u for u in opened)          # the browser went to the creators, never to a hashtag
    by = {c["actor"]: c for c in fake.calls}
    assert by[HASHTAG_ACTOR]["payload"]["hashtags"] == ["alpha", "beta"]                                             # hashtags through Apify although the saved login worked
    assert by[PROFILE_ACTOR]["payload"]["directUrls"] == ["https://www.instagram.com/maker_two/"]                    # only the creator the saved login did NOT return well
    assert by[HASHTAG_ACTOR]["reason"] == by[PROFILE_ACTOR]["reason"] == "OWNER_SPLIT" and RL._CTX.get("trigger") is None          # the owner's alongside rule is the route reason; the lane's own comes back after
    assert any("the hashtags are read through Apify only in this run" in n for n in result.notes)
    assert any("Apify is NOT asked for 1 profile(s) the saved login already returned well" in n and "@maker_one" in n for n in result.notes)
    saved = {r["via"]: [i["item_id"] for i in r["items"]] for r in store.read_collected("swoveralls")}
    assert set(saved["browser+apify"]) == {"instagram:one1", "instagram:one2", "instagram:one3", "instagram:two1", "instagram:two9"}
    assert set(saved["apify"]) == {"instagram:tagA1", "instagram:tagB1"}


def test_a_profile_the_saved_login_returned_well_is_never_paid_for_again(tmp_path, store, swov, cfg, settings):
    three = lambda who: [post(f"{who}{i}", who) for i in range(3)]          # noqa: E731
    f = ig_world(cfg, profiles={"maker_one": three("maker_one"), "maker_two": three("maker_two")})
    fake = FakeApify({HASHTAG_ACTOR: [apify_post("tagA1", "someone_a", ["alpha"])], PROFILE_ACTOR: [apify_post("x1", "maker_one")]})
    collect(store, tmp_path, swov, cfg, settings, f, fake)
    assert [c["actor"] for c in fake.calls] == [HASHTAG_ACTOR]                                                      # no profile read at all: both creators came back well


def test_without_named_creators_the_browser_reads_hashtags_and_apify_reads_only_what_it_did_not_return(tmp_path, store, swov, cfg, settings):
    f = ig_world(cfg, tags=[post("t1", "someone_a"), post("t2", "someone_b")])
    fake = FakeApify({HASHTAG_ACTOR: [apify_post("t9", "someone_c", ["gamma"])]})
    collect(store, tmp_path, swov, cfg, settings, f, fake, data={"social": {"instagram": {"hashtags": ["alpha", "beta", "gamma"]}}})
    assert sum(1 for u in f.browsers["instagram"].opened if "/explore/tags/" in u) == 2                              # careful mode: two hashtag pages a run
    assert [c["payload"]["hashtags"] for c in fake.calls] == [["gamma"]]                                             # the third tag, alongside, in the same run


# ---- a refused saved login: Apify carries Instagram in the same run, also in a scheduled run ------------------------------------------------------------------------------------

def test_a_refused_saved_login_hands_the_named_creators_and_the_hashtags_to_apify_in_the_same_scheduled_run(tmp_path, store, swov, cfg, settings):
    backend = C.effective_backend("auto", C.load_collector_settings("research.yaml"))                               # what a scheduled Collect (no inputs) runs with
    assert backend == "fallback"
    f = ig_world(cfg, wall=True)
    fake = FakeApify({HASHTAG_ACTOR: [apify_post("tagA1", "someone_a", ["alpha"])], PROFILE_ACTOR: [apify_post("p1", "maker_one"), apify_post("p2", "maker_two")]})
    result = collect(store, tmp_path, swov, cfg, settings, f, fake, backend=backend)
    by = {c["actor"]: c for c in fake.calls}
    assert by[PROFILE_ACTOR]["payload"]["directUrls"] == ["https://www.instagram.com/maker_one/", "https://www.instagram.com/maker_two/"]
    assert by[HASHTAG_ACTOR]["payload"]["hashtags"] == ["alpha", "beta"] and "OWNER_SPLIT" not in (by[PROFILE_ACTOR]["reason"], by[HASHTAG_ACTOR]["reason"])          # a refused login is a route failure, not the alongside rule
    assert list(result.needs_you) == ["instagram"]                                                                   # the saved login still needs the owner
    assert len([u for u in f.browsers["instagram"].opened if "instagram.com" in u]) <= 1                             # one logged-in attempt, stopped at the first login wall
    assert {i["item_id"] for r in store.read_collected("swoveralls") for i in r["items"]} == {"instagram:p1", "instagram:p2", "instagram:tagA1"}


# ---- merge, dedupe by shortcode, caps ----------------------------------------------------------------------------------------------------------------------------------------------

def test_every_address_form_of_one_post_is_one_shortcode_and_is_kept_once():
    forms = ["https://www.instagram.com/p/AbC_1/", "https://www.instagram.com/reel/AbC_1/?igsh=xyz", "https://instagram.com/reels/AbC_1", "https://www.instagram.com/maker_one/reel/AbC_1/",
             "https://www.instagram.com/tv/AbC_1/"]
    assert {IGM.shortcode(u) for u in forms} == {"AbC_1"} and IGM.shortcode("https://www.instagram.com/p/abc_1/") == "abc_1"          # case is kept: shortcodes are case-sensitive
    rows = [{"item_id": f"instagram:x{i}", "url": u, "handle": "", "found_via": f"#t{i}", "likes": None} for i, u in enumerate(forms)] + [{"item_id": "instagram:AbC_1", "url": "", "handle": "maker_one", "likes": 4, "found_via": "@maker_one"}]
    kept, dropped = IGM.dedupe(rows)
    assert len(kept) == 1 and dropped == 5 and kept[0]["handle"] == "maker_one" and kept[0]["likes"] == 4 and set(kept[0]["found_via"].split(" | ")) == {"#t0", "#t1", "#t2", "#t3", "#t4", "@maker_one"}


def test_the_caps_keep_at_most_five_posts_a_creator_and_ten_a_hashtag():
    rows = [{"item_id": f"instagram:c{i}", "url": f"https://www.instagram.com/p/c{i}/", "handle": "loud_one", "found_via": "#alpha"} for i in range(7)]
    rows += [{"item_id": f"instagram:h{i}", "url": f"https://www.instagram.com/p/h{i}/", "handle": f"user_{i}", "found_via": "#beta"} for i in range(12)]
    kept, line = IGM.finish(rows, IGM.load_config())
    assert sum(1 for r in kept if r["handle"] == "loud_one") == 5 and sum(1 for r in kept if "#beta" in r["found_via"]) == 10
    assert "2 over 5 per creator, 2 over 10 per hashtag" in line


def test_a_post_found_through_a_creator_and_again_through_a_hashtag_is_kept_once_in_the_run(tmp_path, store, swov, cfg, settings):
    f = ig_world(cfg, profiles={"maker_one": [post("same1", "maker_one")], "maker_two": [post("two1", "maker_two")]})
    fake = FakeApify({HASHTAG_ACTOR: [apify_post("same1", "maker_one", ["alpha"], reel=True), apify_post("new1", "someone_a", ["alpha"])], PROFILE_ACTOR: []})
    collect(store, tmp_path, swov, cfg, settings, f, fake)
    ids = [i["item_id"] for r in store.read_collected("swoveralls") for i in r["items"]]
    assert ids.count("instagram:same1") == 1 and "instagram:new1" in ids


# ---- the per-platform budget ---------------------------------------------------------------------------------------------------------------------------------------------------------

def _saved(tmp_path, rows):
    d = tmp_path / "data"
    (d / "_shared").mkdir(parents=True, exist_ok=True)
    (d / "_shared" / "apify_runs.json").write_text(json.dumps(rows), encoding="utf-8")
    return str(d)


def test_the_owner_figures_are_the_defaults_and_the_shipped_file_says_the_same():
    cfg = AP.load_config()
    assert cfg["caps"] == {"instagram": 6.0, "tiktok": 6.0, "meta": 3.5, "reddit": 2.0, "x_linkedin": 1.0, "inspiration_other": 2.0, "acceptance": 1.5, "reserve": 3.0} == AP.load_config("does-not-exist.yaml")["caps"]
    assert AP.plan_total(cfg) == 25.0 and cfg["enabled"] is True and cfg["use_reserve"] is False and cfg["floor_calls"] == 1 and IGM.load_config()["enabled"] is True
    assert AP.platform_of("apify/instagram-scraper") == "instagram" and AP.platform_of("khadinakbar/x-tweet-scraper") == "x_linkedin" and AP.platform_of("harvestapi/linkedin-company-posts") == "x_linkedin"
    assert AP.platform_of("apify/facebook-ads-scraper") == "meta" and AP.platform_of("clockworks/tiktok-scraper", "acceptance") == "acceptance" and AP.platform_of("streamers/youtube-scraper") == "inspiration_other"


def test_a_read_that_would_take_a_platform_past_its_cap_is_not_made_and_says_what_was_left(tmp_path):
    d = _saved(tmp_path, [{"at": "2027-01-03T10:00:00Z", "feature": "collect", "actor": HASHTAG_ACTOR, "allowed": True, "usd": 6.0}])
    dec = AP.check(HASHTAG_ACTOR, "collect", 30, day="2027-01-06", data_dir=d, live_left=8.64)
    assert not dec.ok and dec.allowed == 0 and "was NOT made" in dec.line and "$6.00 of its $6.00 monthly cap" in dec.line and "$0.00 left" in dec.line
    d2 = _saved(tmp_path / "b", [{"at": "2027-01-03T10:00:00Z", "feature": "collect", "actor": HASHTAG_ACTOR, "allowed": True, "usd": 5.95}])
    cut = AP.check(HASHTAG_ACTOR, "collect", 30, day="2027-01-06", data_dir=d2, live_left=8.64)
    assert cut.ok and cut.allowed == 10 and "CUT from 30 to 10" in cut.line                                          # $0.05 left at $0.005 an item
    old = _saved(tmp_path / "c", [{"at": "2026-12-20T10:00:00Z", "feature": "collect", "actor": HASHTAG_ACTOR, "allowed": True, "usd": 6.0}])
    assert AP.check(HASHTAG_ACTOR, "collect", 30, day="2027-01-06", data_dir=old, live_left=8.64).allowed == 30        # December's spend is December's


def test_the_protected_floor_lets_a_platform_make_its_first_call_of_the_month_and_only_that(tmp_path):
    cfg = AP.load_config()
    cfg["caps"]["x_linkedin"] = 0.10
    first = AP.check("khadinakbar/x-tweet-scraper", "other", 100, day="2027-01-06", data_dir=_saved(tmp_path, []), cfg=cfg, live_left=8.64)          # about $0.15 against a $0.10 cap
    assert first.ok and first.allowed == 100 and "first call this month" in first.line
    done = [{"actor": "khadinakbar/x-tweet-scraper", "feature": "other", "allowed": True, "got": 100, "asked": 100}]
    second = AP.check("khadinakbar/x-tweet-scraper", "other", 60, day="2027-01-06", data_dir=_saved(tmp_path, []), cfg=cfg, live_left=8.64, calls=done)
    assert not second.ok and "NOT made" in second.line
    assert not AP.check("khadinakbar/x-tweet-scraper", "other", 60, day="2027-01-06", data_dir=_saved(tmp_path, []), cfg=cfg, live_left=0.10).ok          # an empty pool: no floor


def test_the_floor_of_the_platforms_not_yet_tried_is_kept_from_the_others(tmp_path):
    d = _saved(tmp_path, [{"at": "2027-01-05T10:00:00Z", "feature": "collect", "actor": "clockworks/tiktok-scraper", "allowed": True, "usd": 0.2}])
    dec = AP.check("clockworks/tiktok-scraper", "collect", 100, day="2027-01-06", data_dir=d, live_left=1.6)
    assert dec.ok and dec.allowed == 20 and "protected for the 6 other platform(s)" in dec.line                        # $1.60 - 6 x $0.25 = $0.10 = 20 items at $0.005


def test_the_reserve_is_not_used_unless_the_owner_allows_it(tmp_path):
    d = _saved(tmp_path, [{"at": "2027-01-03T10:00:00Z", "feature": "collect", "actor": PROFILE_ACTOR, "allowed": True, "usd": 6.0}])
    no = AP.check(PROFILE_ACTOR, "collect", 20, day="2027-01-06", data_dir=d, live_left=8.64)
    assert not no.ok and "NOT used automatically" in no.line
    cfg = AP.load_config()
    cfg["use_reserve"] = True
    assert AP.check(PROFILE_ACTOR, "collect", 20, day="2027-01-06", data_dir=d, cfg=cfg, live_left=8.64).allowed == 20


def test_every_apify_read_of_a_command_run_passes_the_platform_cap_before_any_spend(tmp_path, capsys):
    d = _saved(tmp_path, [{"at": "2027-01-06T01:00:00Z", "feature": "collect", "actor": HASHTAG_ACTOR, "allowed": True, "usd": 6.0}])
    RL.reset_run()
    YL.bind(d)
    AP.bind(d)
    ran = []
    try:
        from contentintel import apify_gateway as GW
        GW.set_feature("collect")
        with pytest.raises(ProviderConfigError, match="apify platform cap"):
            A._ladder_run(lambda a, p, **k: ran.append(a) or [], HASHTAG_ACTOR, {"hashtags": ["alpha"]}, 30, 0.5)
        assert ran == [] and RL.CALLS[-1]["allowed"] is False and "was NOT made" in capsys.readouterr().out
        A._ladder_run(lambda a, p, **k: ran.append(a) or [], "clockworks/tiktok-scraper", {"hashtags": ["alpha"]}, 5, 0.5)
        assert ran == ["clockworks/tiktok-scraper"]                                                                  # another platform's cap is its own
    finally:
        AP.unbind()
        YL.bind("")
        RL.reset_run()


def test_the_reconciliation_line_adds_up_the_live_figures_of_1_january(tmp_path):
    d = _saved(tmp_path, [{"at": "2027-01-01T03:55:41Z", "feature": "collect", "actor": HASHTAG_ACTOR, "allowed": True, "usd": 0.30},
                          {"at": "2027-01-01T03:56:00Z", "feature": "collect", "actor": "clockworks/tiktok-scraper", "allowed": True, "usd": 0.15},
                          {"at": "2027-01-01T03:57:00Z", "feature": "acceptance", "actor": "harvestapi/linkedin-company-posts", "allowed": True, "usd": 0.002}])
    lines = AP.reconcile_lines("2027-01-01", d, readings=LIVE, calls=[], kept={"instagram": 3, "tiktok": 0})
    head = lines[0]
    assert "the live pool is $30.00 = $5.00 + $5.00 + $5.00 + $5.00 + $10.00" in head and "$8.64 of it is left" in head and "The owner's plan is $25.00" in head
    assert "SPENDING PLAN INSIDE the pool: $5.00 of the pool is not assigned to any platform" in head
    assert any(l.startswith("  next key cycle to end: key4 on 2027-01-01 ($0.23 left") for l in lines)
    assert any(l.startswith("  instagram: $0.30 spent this month of its $6.00 cap ($5.70 left; 1 call(s)); cost per kept item this month: $0.100 per kept item (3 kept)") for l in lines)
    assert any(l.startswith("  tiktok: $0.15 spent") and l.endswith("none kept") for l in lines)
    assert any(l.startswith("  acceptance: $0.00 spent") and "not judged" in l for l in lines)
    assert any("reserve: $3.00, NOT used automatically" in l and "all platforms spent $0.45" in l for l in lines)
    after = AP.reconcile_lines("2027-01-06", d, readings=LIVE, calls=[], kept={})
    assert "the live pool is $25.00" in after[0] and "keys whose cycle has ended" in after[1] and "key4 (ended 2027-01-01)" in after[1]          # on 6 Jan key 4's cycle has ended


def test_the_collect_and_acceptance_runs_print_the_reconciliation_and_bind_the_caps():
    src = Path("contentintel/cli.py").read_text(encoding="utf-8")
    assert '_APbind.bind(args.data_dir)' in src and 'in ("collect", "acceptance"):' in src and "_APr.reconcile_lines(" in src and "_APu.unbind()" in src
    assert "_platform_lines(store, since, now)" in Path("contentintel/intel_cli.py").read_text(encoding="utf-8")
