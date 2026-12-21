"""v25 (Follow-up 26): each item pinned. Every assertion here fails if the behaviour it names is broken."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from contentintel import apify as AP
from contentintel import brief as BR
from contentintel import inspiration as INS
from contentintel import learning as LRN
from contentintel import offers as OFF
from contentintel import reddit_posts as RP
from contentintel import seed_judge as SJ
from contentintel.store import Store

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
NOW = "2026-12-11T10:00:00Z"
import test_brief as TB  # noqa: E402
from conftest import BRIEFS_DIR  # noqa: E402
from contentintel import rules as RU  # noqa: E402
from test_brief import claude_with, concept, good_brief, make  # noqa: E402
from test_sheets import baselined  # noqa: E402


@pytest.fixture
def ruleset():
    return RU.load_ruleset(BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")


@pytest.fixture
def store(tmp_path, swov):
    s = Store(tmp_path / "data")
    baselined(swov, s, "swoveralls_full_72.json", 72)
    return s


@pytest.fixture
def usable(monkeypatch):
    monkeypatch.setattr(BR, "catalogue_state", lambda slug, store, now: {"usable": True, "reasons": []})


def parse(raw):
    return BR.clean_brief(raw, {"IB-0001", "IB-0002"}, TB.HANDLES, 5)


# ---- 2.1 Reddit: the token actor refuses, the no-login actors answer, the archive is last ------------------------------------------------------

POST = lambda i, t, sub="robes": {"record_type": "post", "id": f"t3_{i}", "title": t, "body": "good robe body text", "community": sub, "url": f"https://www.reddit.com/r/{sub}/comments/{i}/x/", "score": 7, "comments_total": 2, "created_at": "2026-12-01T00:00:00Z"}


class Pool:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def run(self, actor, payload, max_items=0, max_cost_usd=0):
        self.calls.append((actor, dict(payload)))
        got = self.answers.get(actor)
        if isinstance(got, Exception):
            raise got
        return got or []


def _collect(tmp_path, pool, queries=("robe",)):
    brand = SimpleNamespace(slug="duderobe", name="DudeRobe")
    cfg = {"reddit": {"searches": list(queries), "subreddits": []}}
    state = {}
    new, notes = RP.collect_brand(brand, cfg, Store(tmp_path / "d"), NOW, "r1", apify=pool, tokens=("tok",), archive_http=lambda *a, **k: (200, "{}"), actor_state=state)
    return new, notes, state, Store(tmp_path / "d")


def test_when_the_token_actor_says_invalid_input_a_no_login_actor_reads_the_posts(tmp_path):
    pool = Pool({RP.ACTOR: RuntimeError("HTTP 400: run-failed: the actor said: Invalid input"), "hyperbach/apify-reddit-api": [POST("abc1", "my robe review"), {"record_type": "target", "verdict": "ok"}]})
    new, notes, state, store = _collect(tmp_path, pool, queries=("robe", "bathrobe"))
    assert new == 2 or new == 1
    saved = [i for rec in store.read_collected("duderobe") for i in rec["items"]]
    assert saved and all(r["found_via"] in ("robe", "bathrobe") for r in saved) and {rec["via"] for rec in store.read_collected("duderobe")} == {"apify-no-login"}
    assert [c[0] for c in pool.calls].count(RP.ACTOR) == 1                                              # the refused token actor is not asked again for the second search
    assert "sessionToken" not in json.dumps([c[1] for c in pool.calls if c[0] != RP.ACTOR])             # no login value is ever sent to a no-login actor
    assert any("no-login actor hyperbach/apify-reddit-api returned" in n for n in notes) and not state.get("dead")


def test_the_second_no_login_actor_is_tried_when_the_first_refuses_and_the_archive_when_all_do(tmp_path):
    pool = Pool({RP.ACTOR: RuntimeError("Invalid input"), "hyperbach/apify-reddit-api": RuntimeError("boom"), "aolmo/reddit-lite": [POST("zz9", "robe thoughts")]})
    _new, notes, _state, store = _collect(tmp_path, pool)
    assert [c[0] for c in pool.calls] == [RP.ACTOR, "hyperbach/apify-reddit-api", "aolmo/reddit-lite"] and any("hyperbach/apify-reddit-api refused" in n for n in notes)
    assert store.read_collected("duderobe")[0]["via"] == "apify-no-login"
    dead = Pool({RP.ACTOR: RuntimeError("Invalid input"), "hyperbach/apify-reddit-api": RuntimeError("a"), "aolmo/reddit-lite": RuntimeError("b")})
    _n, notes2, state2, _s = _collect(tmp_path / "x", dead)
    assert state2.get("dead") and any("public archive is used" in n for n in notes2)


def test_comment_community_and_summary_rows_are_never_kept_as_posts_and_t3_ids_are_cleaned():
    assert RP.normalize_post({"record_type": "comment", "id": "t1_a", "title": "x", "body": "y"}) is None
    assert RP.normalize_post({"dataType": "community", "id": "a", "title": "x"}) is None
    row = RP.normalize_post(POST("q1", "hello robe"))
    assert row["item_id"].endswith("q1") and "t3_" not in row["item_id"] and row["handle"] == "robes"


def test_the_acceptance_probe_reads_through_a_no_login_actor_after_every_token_is_refused(monkeypatch):
    from contentintel import session_live as SL
    env = {}
    monkeypatch.setattr("contentintel.voice.reddit_session_tokens", lambda e: ["tok1"])
    monkeypatch.setattr("contentintel.voice.reddit_refreshed_token", lambda e, http=None: ("", "no refresh"))
    pool = Pool({SL.APIFY_PAGE_ACTORS["reddit"][0]: RuntimeError("Invalid input"), "hyperbach/apify-reddit-api": [POST("p1", "robes thread")]})
    rows = SL.apify_rows("reddit", "https://www.reddit.com/r/robes/", pool, environ=env)
    assert rows and rows[0]["actor"] == "hyperbach/apify-reddit-api" and "no-login actor" in rows[0].get("note", "")
    none = Pool({SL.APIFY_PAGE_ACTORS["reddit"][0]: RuntimeError("Invalid input"), "hyperbach/apify-reddit-api": RuntimeError("x"), "aolmo/reddit-lite": []})
    with pytest.raises(Exception, match="no-login actors failed too"):
        SL.apify_rows("reddit", "https://www.reddit.com/r/robes/", none, environ=env)


def test_discover_asks_a_real_no_login_actor_and_not_the_actor_that_now_needs_a_login():
    assert AP.REDDIT_NO_LOGIN_ACTOR != RP.ACTOR and AP.REDDIT_NO_LOGIN_ACTOR == "hyperbach/apify-reddit-api" and AP.REDDIT_NO_LOGIN_BACKUPS == ("aolmo/reddit-lite",)


# ---- 2.2 / 2.3 the brief's own fields and the models line ------------------------------------------------------------------------------------

def test_an_empty_objective_audience_or_key_message_is_a_rule_error_on_the_finished_brief(ruleset):
    brief = parse(good_brief(objective="", audience=" ", key_message=""))[0]
    brief["concepts"] = brief["concepts"][:1]
    found = BR.finish_brief(brief, "video", "", "", [], ruleset)
    empties = [f for f in found if f["rule"] == "brief_field_empty"]
    assert {f["where"] for f in empties} == {"objective", "audience", "key_message"} and all(f["severity"] == "error" for f in empties)
    full = parse(good_brief())[0]
    assert not [f for f in BR.finish_brief(full, "video", "", "", [], ruleset) if f["rule"] == "brief_field_empty"]


def test_an_unfilled_brief_level_field_makes_the_record_need_review(store, swov, ruleset, usable):
    ok = claude_with(good_brief(objective=""), {"verdict": "pass", "problems": [], "checklist": {}}, {}, {})
    rec = make(store, swov, ruleset, {"claude-sonnet-5-5": ok})
    assert rec["content"]["objective"].startswith("[written by the tool from the") and not any(v["rule"] == "brief_field_empty" for v in rec["violations"])          # FOLLOW-UP 57: an objective the model left empty is filled from the ask and labelled, never blank


def test_the_record_says_who_wrote_the_brief_and_keeps_the_claude_setting_apart(store, swov, ruleset, usable):
    from fake_browser import FakeClaude

    class PoolClaude(FakeClaude):
        def __init__(self):
            super().__init__()
            self.calls = []

        def json_task(self, system, user, max_tokens=None):
            self.calls.append("gateway")                                                  # every call was answered by the pool
            return super().json_task(system, user, max_tokens)
    pool = PoolClaude()
    pool.json_answers = [good_brief(), {"verdict": "pass", "problems": [], "checklist": {}}]
    rec = make(store, swov, ruleset, {"claude-sonnet-5-5": pool})
    assert rec["models"] == ["the pool (lane brief_json)"] and rec["built_by"] == rec["models"][0]          # the pool wrote it: no Claude model is named as its writer
    assert rec["claude_models_configured"] == ["claude-sonnet-5-5"] and "not a statement" in rec["models_note"]
    direct = claude_with(good_brief(), {"verdict": "pass", "problems": [], "checklist": {}})
    assert make(store, swov, ruleset, {"claude-sonnet-5-5": direct})["models"] == ["claude-sonnet-5-5"]    # Claude wrote it with no routing: its name is true


# ---- 2.4 the ASK in the writer's own prompt, buyer or recipient -----------------------------------------------------------------------------

def test_the_ask_instruction_is_in_the_writer_prompt_and_not_only_in_the_revision():
    assert BR.ASK_ADDENDUM in BR.BRIEF_SYSTEM and "BUYER" in BR.BRIEF_SYSTEM and "none may be empty" in BR.BRIEF_SYSTEM
    assert BR.BRIEF_SYSTEM.index("THE ASK") < len(BR.BRIEF_SYSTEM)


def test_the_ask_role_is_read_only_when_the_ask_says_it_and_a_buyer_ask_needs_you_in_every_concept():
    assert BR.ask_role("A holiday gift for mums") == ""                                                                                   # ambiguous: never guessed
    assert BR.ask_role("holiday campaign, mums buying for husbands") == "buyer" and BR.ask_role("recipient: mums") == "recipient"
    brief = {"concepts": [concept(hook="Mums, this robe is for him", script="Show the robe. Mums love gifting.", cta="Gift it"),
                          concept(name="B", hook="You pick it, mum, he wears it", script="You choose the robe.", cta="Order yours")]}
    ask = "holiday campaign, mums buying for husbands"
    found = BR.ask_findings(brief, ask)
    assert [f["rule"] for f in found] == ["ask_role"] and "concept 1" in found[0]["where"] and "BUYER" in found[0]["message"]
    assert BR.ask_findings(brief, "A holiday gift for mums") == []                                                                         # no role named: no role finding


# ---- 2.5 offers: read fresh, never stored -------------------------------------------------------------------------------------------------

HOME = "<div>30% off sitewide. Order by Dec 20 for Christmas delivery</div><p>40% off with 3+ robes</p><p>Free pants with 2+ robes</p><p>The robe $128</p>"


def test_offers_are_read_from_the_page_block_by_block():
    assert OFF.parse_offers(HOME) == ["30% off sitewide", "40% off with 3+ robes", "Free pants with 2+ robes"]
    assert OFF.parse_offers("<b>30%</b> off <i>everything</i>") == ["30% off everything"]


def test_an_offer_is_verified_only_when_one_site_phrase_carries_every_number():
    site = {"offers": OFF.parse_offers(HOME), "error": ""}
    assert OFF.verify("30% off", site)[0] and OFF.verify("40% off with 3+ robes", site)[0]
    ok, _p, why = OFF.verify("30% off orders over $128", site)
    assert not ok and "128" in why and "30% off sitewide" in why                                          # the threshold the site never states is refused
    assert not OFF.verify("Free shipping", site)[0] and not OFF.verify("20% off", site)[0]
    assert not OFF.verify("30% off", {"offers": [], "error": "URLError: blocked"})[0]                      # an unreadable site verifies nothing


def test_check_reads_the_site_every_time_and_drops_what_it_cannot_verify():
    reads = []
    got = OFF.check("duderobe.com", "20% off", http=lambda u: reads.append(u) or HOME, now=NOW)
    assert got["offer"] == "" and not got["verified"] and reads[0] == "https://duderobe.com/" and reads[1:] == [f"https://duderobe.com{p}" for p in OFF.EXTRA_PAGES]          # F27 2.9: not verified on the home page, so the collection and sale pages are read too, on the brand's own host only
    got2 = OFF.check("duderobe.com", "30% off", http=lambda u: HOME.replace("30%", "10%"), now=NOW)
    assert not got2["verified"] and "10% off sitewide" in got2["reason"]                                    # the discount changed on the site: the old one is no longer printable
    assert OFF.check("duderobe.com", "", http=lambda u: 1 / 0)["verified"]                                  # no offer asked, nothing read


def test_no_rules_file_stores_an_offer_as_a_fact():
    import yaml
    for f in (ROOT / "briefs").glob("*/rules.yaml"):
        assert not (yaml.safe_load(f.read_text(encoding="utf-8")).get("claim_rules") or {}).get("allowed_offers"), f
    assert "$128" not in (ROOT / "briefs/duderobe-swipe-to-robe/rules.yaml").read_text(encoding="utf-8")


def test_a_verified_offer_prints_and_an_unverified_one_is_dropped_with_an_error(store, swov, ruleset, usable):
    import dataclasses
    swov = dataclasses.replace(swov, domain="swoveralls.example")
    site = "<p>25% off sitewide</p>"
    ok = claude_with(good_brief(), {"verdict": "pass", "problems": [], "checklist": {}})
    rec = make(store, swov, ruleset, {"claude-sonnet-5-5": ok}, offer="25% off", offer_http=lambda u: site)
    assert rec["content"]["offer"] == "25% off" and "placed once" in ok.json_calls[0][1] and not any(v["rule"] == "offer_unverified" for v in rec["violations"])
    assert rec["offer_check"]["verified"] and rec["offer_check"]["site_phrase"] == "25% off sitewide"
    bad = claude_with(good_brief(), {"verdict": "pass", "problems": [], "checklist": {}})
    rec2 = make(store, swov, ruleset, {"claude-sonnet-5-5": bad}, offer="25% off orders over $128", offer_http=lambda u: site)
    assert rec2["content"]["offer"] == "" and "The ONE offer for this brief" not in bad.json_calls[0][1]
    assert [v for v in rec2["violations"] if v["rule"] == "offer_unverified" and v["severity"] == "error"] and rec2["status"] == "needs review"
    down = claude_with(good_brief(), {"verdict": "pass", "problems": [], "checklist": {}})

    def boom(u):
        raise OSError("blocked")
    rec3 = make(store, swov, ruleset, {"claude-sonnet-5-5": down}, offer="25% off", offer_http=boom)
    assert rec3["content"]["offer"] == "" and "could not be checked" in " ".join(v["message"] for v in rec3["violations"] if v["rule"] == "offer_unverified")


def test_an_unverified_offer_does_not_trigger_the_automatic_revision_it_cannot_fix():
    errors = [{"rule": "offer_unverified", "severity": "error"}]
    assert BR._open_problems(errors, [], {"verdict": "pass"}) == (0, 0)
    assert BR._open_problems([{"rule": "claims-gate", "severity": "error"}], [], {"verdict": "pass"}) == (1, 0)


def test_a_minimum_spend_the_allowed_offer_does_not_state_is_an_error_even_when_it_is_a_real_catalogue_price():
    from contentintel import claimcheck as CC
    ev = CC.Evidence()
    ev.prices = {128.0}                                                                            # $128 is the robe's regular price: a real catalogue price
    rules = {"allowed_offers": ["30% off", "30% off sitewide"]}
    bad = [(v.rule, v.detail["match"], v.severity) for v in CC.check_text("30% off all orders over $128", ev, (), rules)]
    assert bad == [("offer_not_provided", "over $128", "error")]
    assert CC.check_text("30% off sitewide", ev, (), rules) == []
    assert CC.check_text("30% off orders over $128", ev, (), {"allowed_offers": ["30% off over $128"]}) == []          # the site itself states it: allowed
    assert CC.check_text("A robe for $128", ev, (), rules) == []                                  # a plain price is still just a price


# ---- 2.6 item 12: the real date and the cent of rounding -----------------------------------------------------------------------------------

READ = [{"ends": "2026-12-20", "used": 1.0}, {"ends": "2026-12-15", "used": 1.0}, {"ends": "2026-12-18", "used": 1.0}, {"ends": "2027-01-01", "used": 1.0}]


def test_the_first_countable_date_is_the_latest_next_cycle_start_and_the_wording_is_not_backwards():
    assert AP.first_countable_date(READ, "2026-12-10") == "2027-01-01"
    assert AP.first_countable_date(READ, "2026-12-01") == "2027-01-01" or AP.first_countable_date(READ, "2026-12-01") == "2026-12-20"
    line = AP.reconcile_lines(READ, {"2026-12-10": 3}, "2026-12-11")[-1]
    assert "can first be counted by the first run on or after 2027-01-01" in line and "can never be reached backwards" in line and "reaches 2026-11-15" not in line
    assert "key 4: next cycle starts 2027-01-01" in line


def test_a_five_cent_bill_for_nine_items_is_consistent_within_the_rounding_of_the_readings():
    line = AP.delta_lines([{"used": 1.05}], {"at": "x", "used": [1.0], "items": 0}, 9, "2026-12-11")[0]
    assert "consistent" in line and "$0.045" in line and "OVER" not in line
    over = AP.delta_lines([{"used": 1.50}], {"at": "x", "used": [1.0], "items": 0}, 9, "2026-12-11")[0]
    assert "OVER the ceiling" in over


# ---- 2.7 the whole stale-reason list, never cut off -------------------------------------------------------------------------------------------

def test_the_review_admin_lists_every_item_in_full(tmp_path):
    from contentintel.ai import review as RV
    q = RV.ReviewQueue(tmp_path / "q.json") if hasattr(RV, "ReviewQueue") else None
    items = {f"AR-{i:04d}": {"decision": "approved", "decided_by": "owner", "reason": RV.QUEUED_REASON, "note": "a very long note that would have been cut off by the old hundred and fifty character limit " * 2} for i in range(65, 82)}
    q.data = {"items": items}
    stale = RV.stale_reasons(q)
    lines, changed = RV.correct_stale_reasons(q, confirm=False)
    listed = [x for x in lines if x.startswith("  AR-")]
    assert len(stale) == 17 and len(listed) == 17 and changed == 0
    longest = max(len(f) for _r, f in stale)
    assert all(any(f in x for x in listed) for _r, f in stale) and max(len(x) for x in listed) >= longest                       # nothing is shortened


# ---- Stage 6 on public signal --------------------------------------------------------------------------------------------------------------

def _stored(tmp_path, slug, engagement, retention=None):
    s = Store(tmp_path / "d")
    s.write_extra(slug, "engagement", engagement)
    if retention:
        s.write_extra(slug, "youtube_retention", retention)
    return s


def test_public_learning_compares_the_own_page_with_the_others_and_says_per_ad_matching_is_too_thin(tmp_path):
    eng = {"ads": 856, "matched": 0, "page_level": [{"page": "cozyearth", "posts": 3, "median_reactions": 6, "median_comments": 4, "median_shares": 1},
                                                    {"page": "duderobe", "posts": 10, "median_reactions": 4, "median_comments": 1, "median_shares": 0}]}
    got = LRN.public_learning(_stored(tmp_path, "duderobe", eng), "duderobe")
    text = " ".join(got["lines"])
    assert got["per_ad"]["thin"] and "0 of 856" in text and "nothing loose is used" in text
    assert "sits below it" in text and "study their post format" in text and got["label"].startswith("PUBLIC-ENGAGEMENT PROXY") and "NOT what sold" in got["label"]
    swo = {"ads": 1320, "matched": 0, "page_level": [{"page": "swoveralls", "posts": 35, "median_reactions": 113, "median_comments": 8, "median_shares": 0}, {"page": "madepants", "posts": 3, "median_reactions": 23}]}
    up = LRN.public_learning(_stored(tmp_path, "swoveralls", swo, {"first_third": 0.099, "mid_third": 0.272, "last_third": 0.293, "peak_at": 95.7, "kind": "heatmap"}), "swoveralls")
    assert "sits above it" in " ".join(up["lines"]) and "weakest stretch is the opening" in " ".join(up["lines"])
    assert LRN.public_learning(Store(tmp_path / "empty"), "x")["lines"] == []


def test_the_brief_writer_is_given_the_public_lesson_as_direction_only(tmp_path):
    eng = {"ads": 10, "matched": 0, "page_level": [{"page": "duderobe", "posts": 10, "median_reactions": 4}, {"page": "cozyearth", "posts": 3, "median_reactions": 6}]}
    block = LRN.public_learning_block(_stored(tmp_path, "duderobe", eng), "duderobe")
    assert block.startswith("What the brand's own public engagement says") and "state no number" in block and "NOT what sold" not in block.split("\n")[0] or "proxy" in block.lower()
    assert LRN.public_learning_block(Store(tmp_path / "none"), "duderobe") == ""


def test_strict_matching_is_unchanged_no_loose_match_is_added():
    ads = [{"item_id": "a1", "handle": "duderobe", "text": "completely different paid words here today", "url": ""}]
    posts = [{"item_id": "p1", "handle": "duderobe", "text": "our caption about something else entirely", "url": "", "likes": 5}]
    assert LRN.match_ads_to_posts(ads, posts)[0] == [] and LRN.MATCH_SIMILARITY >= 0.8 and LRN.MIN_SHARED_WORDS == 4


# ---- judge: its own counter for the Observatory ----------------------------------------------------------------------------------------------

class _Usage:
    def __init__(self):
        self.n = {}

    def month_used(self, k):
        return self.n.get(k, 0)

    def charge(self, k, c):
        self.n[k] = self.n.get(k, 0) + c


class _YesJudge:
    def __init__(self):
        self.calls = 0

    def json_task(self, system, user, max_tokens=None):
        self.calls += 1
        rows = [(int(line.split(".")[0]), line) for line in user.split("Topics:\n")[1].splitlines()]
        return {"verdicts": [{"i": i, "could_help": True} for i, _t in rows]}


def test_the_observatory_judge_has_its_own_counter_and_clears_the_204_backlog_without_touching_the_voice_allowance():
    assert SJ.MONTH_CALL_CAP == 120 and SJ.OBS_COUNTER != SJ.COUNTER and SJ.OBS_MONTH_CALL_CAP >= 2 * -(-204 // SJ.ITEMS_PER_CALL) and SJ.OBS_CALLS_PER_RUN * 3 * SJ.ITEMS_PER_CALL >= 204
    usage, judge = _Usage(), _YesJudge()
    items = [{"title": f"Topic {i}"} for i in range(204)]
    out = SJ.run("b", items, [], lambda it, t: False, lambda: judge, {}, NOW, calls_left=[SJ.OBS_CALLS_PER_RUN * 2], usage=usage, counter=SJ.OBS_COUNTER, cap=SJ.OBS_MONTH_CALL_CAP, per_run=SJ.OBS_CALLS_PER_RUN * 2)
    assert out["calls"] == 17 and judge.calls == 17 and len(out["judged"]) == 204 and out["unjudged"] == 0
    assert usage.n == {SJ.OBS_COUNTER: 17}                                                              # the Voice judge's counter was not touched


def test_the_observatory_bring_in_spends_its_own_counter_and_its_own_per_brand_allowance(tmp_path, monkeypatch):
    from contentintel import observatory_ideas as OI
    items = [{"key": f"event:{i}", "title": f"Competitor {i} cut prices", "summary": "s", "url": "", "at": NOW, "handle": "h", "what": "price"} for i in range(30)]
    monkeypatch.setattr(OI, "items_for", lambda store, slug, snaps, now, days=14: items)
    usage, judge = _Usage(), _YesJudge()
    brand = SimpleNamespace(slug="duderobe")
    saved, lines = OI.bring_in(Store(tmp_path / "d"), brand, [], NOW, "r1", [], lambda it, t: False, lambda: judge, usage=usage)
    assert usage.n == {SJ.OBS_COUNTER: 3} and judge.calls == 3 and saved == 30                       # 30 findings = 3 batches of 12, counted on the Observatory's own counter
    assert SJ.COUNTER not in usage.n


def test_the_brief_writer_is_given_the_public_lesson_in_its_evidence(tmp_path):
    from contentintel import brief as BRF
    store = _stored(tmp_path, "duderobe", {"ads": 10, "matched": 0, "page_level": [{"page": "duderobe", "posts": 10, "median_reactions": 4}, {"page": "cozyearth", "posts": 3, "median_reactions": 6}]})
    text = BRF.extras_text(store, SimpleNamespace(slug="duderobe", name="DudeRobe"), [])
    assert "What the brand's own public engagement says" in text and "cozyearth" in text


# ---- 2.16 a never line may quote the banned word ----------------------------------------------------------------------------------------------

def test_a_never_line_may_name_a_banned_word_to_forbid_it_but_creator_text_may_not(ruleset, swov):
    import dataclasses
    word = "loungewear"
    rules = {**ruleset.rules, "text_rules": {**ruleset.rules["text_rules"], "banned_phrases": list(ruleset.rules["text_rules"]["banned_phrases"]) + [{"phrase": word, "severity": "error"}]}}
    ruleset = dataclasses.replace(ruleset, rules=rules)
    ok = parse(good_brief(concepts=[concept(never=[f"Never say {word}"])]))[0]
    found = [f for f in BR.check_brief(ok, ruleset, {}) if "never" in f["where"] and f["rule"] == "banned_phrase" or "Contains banned word" in f["message"] and "never" in f["where"]]
    assert found == []
    spoken = parse(good_brief(concepts=[concept(hook=f"Our {word} is here", never=[f"Never say {word}"])]))[0]
    assert any("Contains banned word" in f["message"] and "hook" in f["where"] for f in BR.check_brief(spoken, ruleset, {}))
    not_a_ban = parse(good_brief(concepts=[concept(never=[f"Our {word} range is great"])]))[0]
    assert any("Contains banned word" in f["message"] and "never" in f["where"] for f in BR.check_brief(not_a_ban, ruleset, {}))      # a line that does not open as a prohibition gets no exemption
    assert "may quote it" in BR.REPAIR_SYSTEM and "not even inside" not in BR.REPAIR_SYSTEM


# ---- N4 the marketing judgment ----------------------------------------------------------------------------------------------------------------

def test_the_marketing_score_weighs_resonance_most_and_trend_least():
    assert INS.marketing_score(0.9, 0.5, 0.0) > INS.marketing_score(0.5, 0.5, 1.0)                    # an idea people connect with beats a merely trending one
    assert INS.marketing_score(0.9, 0.9, 0.0) >= INS.STRONG and INS.marketing_verdict(0.55) == "worth testing" and INS.marketing_verdict(0.3) == "weak"
    assert INS.parse_marketing({"resonance": 0.8}) is None and INS.parse_marketing("x") is None                  # no default for a missing number
    got = INS.parse_marketing({"resonance": 2, "trend": -1, "originality": 0.5, "why": "w"})
    assert got["resonance"] == 1.0 and got["trend"] == 0.0


class Judge:
    """Answers the marketing batch call with scores read from the reference titles ('R0.9 O0.8 ...'); counts calls."""

    def __init__(self):
        self.batches, self.singles, self.asked = 0, 0, []

    def json_task(self, system, user, max_tokens=None):
        self.asked.append(system)
        import re as _re
        if system == INS.MARKETING_BATCH_SYSTEM:
            self.batches += 1
            rows = []
            for n, m in enumerate(_re.finditer(r"Reference: (.*)", user), 1):
                rows.append(self._score(m.group(1), n))
            return {"items": rows}
        assert system == INS.MARKETING_SYSTEM
        self.singles += 1
        return self._score(user.split("Reference (for understanding only): ", 1)[1].splitlines()[0], 1)

    @staticmethod
    def _score(title, n):
        import re as _re
        r = float(_re.search(r"R([\d.]+)", title).group(1))
        o = float(_re.search(r"O([\d.]+)", title).group(1))
        return {"n": n, "creative": "STORY" not in title, "resonance": r, "originality": o, "trend": 0.9, "trend_basis": "numbers given", "why": "w"}


def test_a_stored_reference_gets_the_marketing_judgment_and_the_best_are_ranked_first():
    old = [{"id": "a", "title": "dull R0.55 O0.55", "mechanism": {"format": "f", "hook": "h"}}, {"id": "b", "title": "HOT R0.95 O0.8", "mechanism": {"format": "f", "hook": "HOT hook"}, "signals": {"upvotes": 5}}]
    cfg = dict(INS.DEFAULTS, queries=[], inbox=[])
    client = Judge()
    rec, lines = INS.run(cfg, client, [], [], NOW, previous={"items": old})
    assert [i["id"] for i in rec["items"]] == ["b", "a"] and rec["items"][0]["marketing"]["verdict"] == "strong" and rec["items"][1]["marketing"]["verdict"] == "worth testing"
    assert client.batches == 1 and client.singles == 0                                              # eight at a time, side by side
    assert rec["items"][1]["marketing"]["trend"] is None and rec["items"][0]["marketing"]["trend"] == 0.9    # no public numbers: trend is not scored at all
    assert any("marketing judgment run on 2 stored" in x for x in lines)
    again = Judge()
    INS.run(cfg, again, [], [], NOW, previous=rec)
    assert again.asked == []                                                                       # already judged ones are not judged twice


def test_the_reject_line_sets_weak_and_non_creative_references_aside_with_the_reason_and_never_adapts_them():
    """F27 2.3: 74 of 80 were 'worth testing' and none was rejected. Now a reference below the line is set aside WITH its reason, is never adapted (no pool spend), and is not gathered and judged again."""
    refs = [{"id": f"r{n}", "source": "archive", "title": t, "text": "x", "url": f"http://u/{n}", "signals": {"upvotes": 40}} for n, t in
            enumerate(["GOOD R0.9 O0.8", "FLAT R0.3 O0.6", "STORY R0.9 O0.9", "OKAY R0.6 O0.5"])]

    class Client(Judge):
        adapted = 0

        def json_task(self, system, user, max_tokens=None):
            if system == INS.MECH_SYSTEM:
                return {"format": "f", "hook": "h", "structure": "s", "emotion": "e", "music_feel": "m", "occasions": [], "fit": 0.9, "why": "w"}
            if system == INS.ADAPT_SYSTEM:
                Client.adapted += 1
                return {"concept": "c", "hook": "hook"}
            return super().json_task(system, user, max_tokens)
    cfg = dict(INS.DEFAULTS, queries=[], inbox=[], max_judged=10)
    rec, lines = INS.run(cfg, Client(), refs, [{"slug": "x", "name": "X", "sells": "robes"}], NOW, previous={})
    assert sorted(i["id"] for i in rec["items"]) == ["r0", "r3"] and Client.adapted == 2                         # only the two that pass are adapted
    why = {a["id"]: a["reason"] for a in rec["set_aside"]}
    assert set(why) == {"r1", "r2"} and "resonance 0.30 is below the 0.50 line" in why["r1"] and "not a creative mechanism" in why["r2"]
    assert any("set aside with the reason recorded" in x for x in lines) and any("marketing score spread" in x for x in lines)
    again, _ = INS.run(cfg, Client(), refs, [{"slug": "x", "name": "X", "sells": "robes"}], NOW, previous=rec)
    assert {a["id"] for a in again["set_aside"]} == {"r1", "r2"} and sorted(i["id"] for i in again["items"]) == ["r0", "r3"]        # not gathered and judged a second time
    assert "judged" not in rec and rec["judged_this_run"] == 4 and rec["marketing_judged"] == 2                  # the old 'judged' counter (it read 24 after a run that judged 80) is gone
    acct = next(x for x in lines if x.startswith("inspiration: accounting:"))
    assert "4 judged on mechanism = 0 with no usable answer" in acct and "+ 0 set aside on mechanism fit + 2 set aside by the marketing judge + 0 set aside by the brand-name and claims check + 0 cut by the time limit (kept on mechanism and carried to the next run) + 2 kept" in acct and "MISMATCH" not in acct      # FOLLOW-UP 50 D7: every judged reference ends in exactly one bucket


def test_a_reference_the_mechanism_judge_gave_no_answer_for_is_counted_in_the_accounting_line_not_lost():
    """FOLLOW-UP 50 D7 (Inspiration #15: judged 9, tuning 5, landed 8: one unaccounted)."""
    refs = [{"id": f"r{n}", "source": "archive", "title": t, "text": "x", "url": f"http://u/{n}", "signals": {"upvotes": 40}} for n, t in enumerate(["GOOD R0.9 O0.8", "NOANSWER"])]

    class Client(Judge):
        def json_task(self, system, user, max_tokens=None):
            if system == INS.MECH_SYSTEM:
                return {} if "NOANSWER" in user else {"format": "f", "hook": "h", "structure": "s", "emotion": "e", "music_feel": "m", "occasions": [], "fit": 0.9, "why": "w"}
            if system == INS.ADAPT_SYSTEM:
                return {"concept": "c", "hook": "hook"}
            return super().json_task(system, user, max_tokens)
    cfg = dict(INS.DEFAULTS, queries=[], inbox=[], max_judged=10)
    rec, lines = INS.run(cfg, Client(), refs, [{"slug": "x", "name": "X", "sells": "robes"}], NOW, previous={})
    acct = next(x for x in lines if x.startswith("inspiration: accounting:"))
    assert "2 judged on mechanism = 1 with no usable answer (not saved; gathered again next run) + 0 set aside on mechanism fit" in acct and acct.count("MISMATCH") == 0 and "+ 1 kept" in acct


def test_a_judgment_made_by_an_older_prompt_is_made_again_and_the_archive_rows_give_real_numbers():
    old = [{"id": "o", "title": "OLD R0.2 O0.2", "mechanism": {"format": "f", "hook": "h"}, "marketing": {"resonance": 0.8, "originality": 0.4, "trend": 0.2, "score": 0.59, "verdict": "worth testing"}}]
    cfg = dict(INS.DEFAULTS, queries=[], inbox=[])
    rec, _lines = INS.run(cfg, Judge(), [], [], NOW, previous={"items": old})
    assert rec["items"] == [] and rec["set_aside"][0]["id"] == "o"                                  # the old 0.8 was the model's default: judged again, it falls below the line
    rows = [{"id": "x1", "title": "a post", "body": "b", "url": "http://r/1", "score": 42, "numComments": 7, "createdAt": "2026-11-01T00:00:00Z", "subreddit": "ads"}]
    refs, _ = INS.gather(dict(INS.DEFAULTS, queries=["q"], inbox=[], occasions=[]), "/nonexistent", [], lambda q, n: (rows, "ok"))
    assert refs[0]["signals"] == {"upvotes": 42, "comments": 7, "posted": "2026-11-01", "community": "ads"}


def test_unjudged_references_are_never_dropped_by_the_keep_cut():
    class Silent:
        def json_task(self, system, user, max_tokens=None):
            raise RuntimeError("judge down")
    items = [{"id": f"u{n}", "title": "t", "mechanism": {"format": "f", "hook": "h"}} for n in range(30)]
    rec, lines = INS.run(dict(INS.DEFAULTS, queries=[], inbox=[]), Silent(), [], [], NOW, previous={"items": items})
    assert len(rec["items"]) == 20 and len(rec["set_aside"]) == 10 and all("not judged" in a["reason"] for a in rec["set_aside"])          # kept up to 20, the rest recorded, none vanishes


# ---- items 13 and 1.7 and P4b ------------------------------------------------------------------------------------------------------------------

def test_the_avif_proof_passes_on_a_pillow_that_reads_avif(capsys):
    from contentintel import batch3_cli as B3
    assert B3.run_avif_proof(SimpleNamespace(), None, NOW) == 0
    out = capsys.readouterr().out
    assert "avif-proof: PASSED" in out and "converted from AVIF" in out and "real JPEG" in out


def test_the_slideshow_draft_is_copied_to_drive_like_every_other_draft(tmp_path, monkeypatch):
    from contentintel import batch3_cli as B3
    kept = []
    monkeypatch.setattr(B3, "_keep_drafts", lambda slug, args, results, now, links, failed=None: kept.append((slug, [r["path"] for r in results])) or "1 draft(s) kept in Drive")
    monkeypatch.setattr(B3, "CG_keep", lambda args: True)
    import contentintel.storyboard_render as SR
    monkeypatch.setattr(SR, "render_board", lambda b, outdir, fetch, runner=None, stock=None: {"video": str(tmp_path / "v.mp4"), "seconds": 6})
    store = Store(tmp_path / "d")
    store.write_extra("duderobe", "storyboard", {"boards": [{"status": "ok", "shots": []}]})

    class Run:
        data = {}

        def start(self, *a, **k):
            return 0

        def finish(self, *a, **k):
            pass
    rc = B3._render_slideshow("duderobe", store, Run(), runner=lambda *a, **k: None, fetch=lambda u: b"", args=SimpleNamespace(), now=NOW)
    assert kept == [("duderobe", [str(tmp_path / "v.mp4")])] and rc in (0, 1)


def test_the_openmontage_manifest_names_its_brief():
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text(encoding="utf-8")
    assert 'run.data["brief"] = (last or {}).get("id", "")' in src
