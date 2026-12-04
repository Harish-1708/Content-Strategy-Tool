"""Follow-up 14 (v13): what each fix of the v12 test round does, pinned so a regression is caught."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import apify as AP
from contentintel import brief as BR
from contentintel import canon as CAN
from contentintel import footage_fetch as FF
from contentintel import formulas as F
from contentintel import mpt as MPT
from contentintel import reddit_posts as RP
from contentintel import validators as VAL
from contentintel import voice as V
from contentintel.ai import usage as UG
from contentintel.ai import review as RV
from contentintel.observatory import judge as J
from test_apify_budget import Apify, lane

ROOT = Path(__file__).resolve().parent.parent


# ---- Reddit (items 1, 5, 6, 8) ---------------------------------------------------------------------------
class BrokenAlways(Apify):
    def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
        if actor == "trudax/reddit-scraper-lite":
            self.calls.append((actor, payload, max_items, max_cost_usd))
            raise AP.ProviderError("Apify: HTTP 400: invalid-input") if hasattr(AP, "ProviderError") else RuntimeError("HTTP 400")
        return super().run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, **kw)


def archive_rows(n, title="best overalls for work"):
    return json.dumps({"data": [{"id": f"p{i}", "title": f"{title} {i}", "selftext": "", "permalink": f"/r/Workwear/comments/p{i}/x/", "score": 10 - i, "num_comments": 2, "created_utc": 1_760_000_000, "subreddit": "Workwear"} for i in range(n)]})


def test_on_topic_matches_whole_words_and_the_singular_or_plural_only():
    assert V.on_topic({"title": "My new overall is great"}, "overalls") and V.on_topic({"title": "Overalls sale"}, "overall")
    assert not V.on_topic({"title": "Swoveralls restock"}, "overalls") and not V.on_topic({"title": "garden tips", "parsedCommunityName": "r/gardening"}, "overalls")


def test_the_breaker_still_asks_the_public_archive_and_keeps_only_on_topic_posts_within_the_cap():
    a = BrokenAlways()
    lv = lane(a)
    asked = []

    def http(url, timeout=25):
        asked.append(url)
        return 200, archive_rows(30) if "overalls" in url else "{}"
    lv.archive_http = http
    lv.reddit_failures = V.REDDIT_BREAKER                                       # the breaker is already open
    items, notes = lv.run("overalls", reddit_backup=True)
    reddit = [i for i in items if i["source"] == "reddit"]
    assert asked and 0 < len(reddit) <= V.REDDIT_PER_ASK
    assert not [c for c in a.calls if c[0] == "trudax/reddit-scraper-lite"] and any("the public Reddit archive is still asked" in n for n in notes)


def test_the_archive_drops_posts_that_are_not_about_the_topic_and_says_so():
    a = BrokenAlways()
    lv = lane(a)
    lv.archive_http = lambda url, timeout=25: (200, archive_rows(5, title="how to grow tomatoes"))
    lv.reddit_failures = V.REDDIT_BREAKER
    items, notes = lv.run("overalls", reddit_backup=True)
    assert not [i for i in items if i["source"] == "reddit"] and any("were off-topic and dropped" in n for n in notes)


def test_every_brand_with_reddit_in_its_plan_has_searches_and_a_nameless_plan_falls_back_to_the_brand_name():
    for slug in ("defi_snacks", "duderobe"):
        cfg = yaml.safe_load((ROOT / "brands" / slug / "research.yaml").read_text(encoding="utf-8"))
        assert cfg["social"]["reddit"]["searches"] and RP.queries_for(cfg["social"], "X")[0][0] == cfg["social"]["reddit"]["searches"][0]
    assert RP.queries_for({}, "Swoveralls") == [("Swoveralls", "")]


# ---- Footage (item 41) -----------------------------------------------------------------------------------
class PageStore:
    def __init__(self):
        self.log = {}

    def read_page_log(self):
        return json.loads(json.dumps(self.log))

    def write_page_log(self, data):
        self.log = data


def test_an_expired_instagram_verdict_stops_the_browser_reads_like_a_rejected_one(tmp_path):
    health = tmp_path / "h.json"
    health.write_text(json.dumps({"instagram": {"state": "EXPIRED"}}), encoding="utf-8")
    called = []
    lister = FF.guarded_instagram_lister(PageStore(), "2026-12-04T10:00:00Z", "[]", {"min_hours_between_runs": 0}, health_path=str(health), reader=lambda a, c: (called.append(a), (["u"], ""))[1])
    posts, why = lister("acct")
    assert posts == [] and "EXPIRED" in why and not called and lister.stopped()


def test_only_a_few_profiles_are_opened_in_one_run(tmp_path):
    called = []
    lister = FF.guarded_instagram_lister(PageStore(), "2026-12-04T10:00:00Z", "[]", {"min_hours_between_runs": 0, "max_profiles_per_run": 2, "max_pages_per_day": 99}, health_path=str(tmp_path / "none.json"),
                                         reader=lambda a, c: (called.append(a), (["u"], ""))[1])
    results = [lister(f"a{i}") for i in range(4)]
    assert len(called) == 2 and "per-run profile cap" in results[2][1]


# ---- Brief (item 14) -------------------------------------------------------------------------------------
def test_an_open_question_is_asked_only_when_a_whole_word_of_it_is_in_the_brief():
    brief = {"concepts": [{"name": "Ship fast", "hook": "Swoveralls ship in a day"}], "audience": "", "title": ""}
    kept, _shape, by_topic = BR.split_open_questions([{"text": "Q about overalls?", "only_if": ["overalls"]}, {"text": "Q about ship?", "only_if": ["ship"]}], brief)
    assert kept == ["Q about ship?"] and by_topic == ["Q about overalls?"]


def test_typographic_marks_are_swapped_in_the_writers_text_but_never_in_a_customer_quote():
    brief = {"title": "A — B", "concepts": [{"hook": "“Hi” → go", "quote": {"review_id": "r1", "text": "Love it — “so soft”"}}]}
    n = BR.normalise_typography(brief)
    assert n >= 4 and "—" not in brief["title"] and "“" not in brief["concepts"][0]["hook"] and brief["concepts"][0]["quote"]["text"] == "Love it — “so soft”"


class Judge:
    def __init__(self, fail=0, verdict="pass"):
        self.fail, self.verdict, self.calls = fail, verdict, []

    def json_task(self, system, prompt, limit):
        self.calls.append(limit)
        if len(self.calls) <= self.fail:
            raise RuntimeError("the answer had no text")
        return {"verdict": self.verdict, "problems": [], "checklist": {}}


def test_the_reviewer_is_asked_again_with_a_longer_allowance_then_a_second_reviewer():
    j = Judge(fail=1)
    got = VAL.review({"concepts": []}, [], j)
    assert got["verdict"] == "pass" and j.calls == [700, 1800] and "attempt 2" in got["why"]
    first, second = Judge(fail=2), Judge()
    got = VAL.review({"concepts": []}, [], first, backup=second)
    assert got["verdict"] == "pass" and first.calls == [700, 1800] and second.calls == [1800]
    dead = Judge(fail=9)
    assert VAL.review({"concepts": []}, [], dead)["verdict"] == "unavailable"


# ---- MoneyPrinterTurbo job (item 22) ---------------------------------------------------------------------
def test_a_relative_task_path_is_resolved_against_the_servers_own_address():
    client = SimpleNamespace(base="http://127.0.0.1:8080")
    urls = MPT.video_urls(client, "abc123", "/tasks/abc123/final-1.mp4")
    assert urls[0] == "http://127.0.0.1:8080/tasks/abc123/final-1.mp4" and any("/api/v1/download/abc123/final-1.mp4" in u for u in urls)
    assert MPT.video_urls(client, "t", "https://cdn.example/x.mp4") == ["https://cdn.example/x.mp4"]
    tried = []

    def fetch(url):
        tried.append(url)
        if "/api/v1/download/" not in url:
            raise OSError("404")
        return b"video"
    assert MPT._fetch_first(client, "abc123", "tasks/abc123/final-1.mp4", fetch) == b"video" and len(tried) == 2
    with pytest.raises(MPT.MptError):
        MPT._fetch_first(client, "abc123", "x.mp4", lambda u: (_ for _ in ()).throw(OSError("no")))


def test_the_mpt_job_saves_its_record_takes_a_brief_id_and_pins_every_requirement():
    text = (ROOT / ".github/workflows/mpt-job.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    assert "brief_id" in wf[True]["workflow_dispatch"]["inputs"] and '--brief-id "$BRIEF_ID"' in text and "mpt_drafts.json" in text and "push-with-retry.sh" in text
    pins = (ROOT / ".github/mpt-constraints.txt").read_text(encoding="utf-8")
    assert all(re.search(rf"^{name}==\d", pins, re.M) for name in ("av", "PyJWT", "filelock")) and "-c .github/mpt-constraints.txt" in text


# ---- Storyboard, formulas, Apify, AI usage ---------------------------------------------------------------
def test_a_concept_without_a_name_is_labelled_with_its_number():
    from contentintel import storyboard as SB
    board = SB.build({"name": "", "format": "reel", "script": "Hook line. Next line."}, brief_id="BR-1", concept_no=3)
    assert board["concept"] == "Concept 3"


def test_the_cross_brand_adapt_note_is_per_brand_and_the_examples_come_from_the_full_formula_list():
    def rep(brand, winners, formulas, opps, formula_items):
        return {"brand": brand, "formulas": formulas, "winners": winners, "opportunities": opps, "formula_items": formula_items}
    a = rep("a", [{"id": "i1", "formula": "ig:2"}], [{"formula": "ig:2", "name": "Secret", "winners": 1}], [], {})
    b = rep("b", [], [{"formula": "ig:5", "name": "Other", "winners": 0}], [], {})
    out = F.cross_brand([a, b], {"b": {"name": "Brand B", "sells": "snacks"}})
    idea = next(i for i in out["ideas"] if i["formula"] == "ig:2")
    assert "Brand B" in idea["adapt"] and "snacks" in idea["adapt"] and "the winning items are the examples to study" not in idea["adapt"]
    c = rep("c", [], [{"formula": "ig:2", "name": "Secret", "winners": 0}], [], {"ig:2": ["c-7", "c-8"]})
    idea2 = next(i for i in F.cross_brand([a, c, b])["ideas"] if i["formula"] == "ig:2")
    assert idea2["winning_items"].get("a") == ["i1"]


def test_a_brands_own_formula_patterns_are_added_to_the_library(tmp_path):
    (tmp_path / "zed").mkdir()
    (tmp_path / "zed" / "formula_overrides.json").write_text(json.dumps({"instagram": {"7": {"add": ["\\bzed special\\b"]}}}), encoding="utf-8")
    plain = F.load_library()
    mine = F.load_library(brand="zed", brands_dir=str(tmp_path))
    assert plain.classify("zed special today") != mine.classify("zed special today") or mine.overrides["instagram"]["7"]["add"][-1] == "\\bzed special\\b"


def test_a_residential_proxy_request_is_refused_before_any_call_is_made():
    assert AP._asks_for_residential_proxy({"proxyConfiguration": {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"]}})
    assert AP._asks_for_residential_proxy([{"a": {"proxyGroups": "residential"}}]) and not AP._asks_for_residential_proxy({"proxyConfiguration": {"useApifyProxy": False}})
    calls = []
    client = AP.Apify("tok", http=lambda *a, **k: calls.append(a) or (200, []), sleep=lambda s: None)
    with pytest.raises(ValueError, match="residential"):
        client.run("x/y", {"proxyConfiguration": {"apifyProxyGroups": ["RESIDENTIAL"]}}, max_items=1, max_cost_usd=0.1)
    assert not calls


class PricedByModel:
    paid, price_per_million = True, None
    id = "anthropic"

    def price_for(self, model):
        return {"input": 3.0, "output": 15.0} if model == "m1" else {"input": 1.0, "output": 5.0}


def test_a_provider_priced_model_by_model_is_now_reconciled_per_model(tmp_path):
    prov = PricedByModel()
    led = UG.UsageLedger(tmp_path / "u.json")
    led.record(prov, "brief", "2026-12-04T10:00:00Z", ok=True, tokens_in=1000, tokens_out=500, model="m1")
    led.record(prov, "brief", "2026-12-04T11:00:00Z", ok=True, tokens_in=2000, tokens_out=100, model="m2")
    reg = SimpleNamespace(providers={"anthropic": prov})
    rec = UG.reconcile(led, reg, "2026-12-04T12:00:00Z")
    assert rec["ok"] and rec["rows"][0]["status"] == "ok" and rec["rows"][0]["expected_usd"] == pytest.approx(0.0105 + 0.0025)
    led.data["days"]["2026-12-04"]["anthropic"]["by_model"]["m1"]["cost_usd"] = 9.0
    led.data["days"]["2026-12-04"]["anthropic"]["cost_usd"] += 9.0 - 0.0105
    assert not UG.reconcile(led, reg, "2026-12-04T12:00:00Z")["ok"]


# ---- Canon (item 29) -------------------------------------------------------------------------------------
def test_an_unapproved_text_edit_in_the_sheet_is_kept_in_the_cell_by_the_next_rewrite(tmp_path):
    reg = CAN.Registry(str(tmp_path), "b")
    reg.propose_canon("Voice", "Original text", "src", "sha", "2026-12-01T00:00:00Z")
    eid = next(iter(reg.state()["canon"]))
    rows = [["id", "decision", "text"], [eid, "", "Owner's rewrite"]]
    done = reg.owner_decisions(rows, [], at="2026-12-02T00:00:00Z")
    assert done["pending_text"] == {eid: "Owner's rewrite"} and reg.state()["canon"][eid]["text"] == "Original text"
    tabs = CAN.sheet_tabs(str(tmp_path), "b", pending_text=done["pending_text"])
    assert tabs[0]["rows_by_key"][eid]["text"] == "Owner's rewrite" and CAN.sheet_tabs(str(tmp_path), "b")[0]["rows_by_key"][eid]["text"] == "Original text"


# ---- Judge auto-decide (item 43) -------------------------------------------------------------------------
class TwoProviderRouter:
    def __init__(self, queue, first, second):
        self.review, self.first, self.second, self.calls = queue, first, second, []

    def run(self, lane, *, data_class, instructions, context=(), now, system="", item_ids=(), exclude_providers=()):
        key = list(item_ids)[0]
        self.calls.append(exclude_providers)
        if exclude_providers:
            if self.second is None:
                return {"status": "deferred", "reason": "none", "route": None, "output": None, "review_id": ""}
            conf, rel = self.second
            return {"status": "ok", "output": {"competitors": [{"key": key, "relevant": rel, "confidence": conf, "suitability": "direct", "evidence": [], "reason": "r"}]}, "route": {"provider": "p2", "model": "m2"}, "review_id": ""}
        conf, rel = self.first
        out = {"competitors": [{"key": key, "relevant": rel, "confidence": conf, "suitability": "direct", "evidence": [], "reason": "r"}]}
        rid = self.review.add(lane=lane, now=now, output=out, route={"provider": "p1", "model": "m1"}, item_ids=[key], data_class=data_class, reason="human review")
        return {"status": "needs_review", "output": out, "route": {"provider": "p1", "model": "m1"}, "review_id": rid, "reason": ""}


BRAND = SimpleNamespace(name="Defi Snacks", domain="defi-snacks.com", description="", category="", audience="")


def judge_once(tmp_path, first, second, cand=None):
    queue = RV.ReviewQueue(tmp_path / "q.json")
    router = TwoProviderRouter(queue, first, second)
    cand = cand or {"key": "rival", "name": "Rival Bites", "domain": "rival.com", "score": 50, "sources": ["meta_ads"]}
    verdicts, notes = J.judge_candidates(router, BRAND, [cand], {}, "2026-12-04T10:00:00Z")
    return queue, verdicts, notes, router


def test_two_providers_agreeing_at_80_percent_decide_the_verdict_and_a_person_can_still_flip_it(tmp_path):
    queue, verdicts, notes, router = judge_once(tmp_path, (0.9, True), (0.85, True))
    v = verdicts["rival"]
    item = queue.data["items"][v["review_id"]]
    assert item["decision"] == "approved" and item["decided_by"].startswith("auto-judge") and "p1/m1 0.90" in item["decided_by"] and "p2/m2 0.85" in item["decided_by"] and router.calls[1] == ("p1",)
    assert v["auto"]["threshold"] == 0.8
    book = {"candidates": [{"key": "rival", "ai": v}]}
    assert J.sync_reviews(book, queue)["approved"] == 1 and "automatically" in J.summary(book["candidates"][0])
    queue.decide(v["review_id"], "rejected", "Harish", "2026-12-05T00:00:00Z")
    counts = J.sync_reviews(book, queue)
    assert counts["rejected"] == 1 and book["candidates"][0].get("ai_rejected") and queue.data["items"][v["review_id"]]["overridden"][0]["decided_by"].startswith("auto-judge")
    with pytest.raises(ValueError):
        queue.decide(v["review_id"], "approved", "Other", "2026-12-06T00:00:00Z")


@pytest.mark.parametrize("first,second", [((0.7, True), (0.9, True)), ((0.9, True), (0.9, False)), ((0.9, True), (0.7, True)), ((0.9, True), None)])
def test_without_two_firm_matching_answers_the_verdict_waits_for_a_person(tmp_path, first, second):
    queue, verdicts, _notes, _router = judge_once(tmp_path, first, second)
    assert queue.data["items"][verdicts["rival"]["review_id"]]["decision"] == "" and "auto" not in verdicts["rival"]


def test_the_brand_itself_is_never_decided_by_the_judge(tmp_path):
    queue, verdicts, notes, router = judge_once(tmp_path, (0.99, True), (0.99, True), cand={"key": "defisnacks", "name": "Defi Snacks", "domain": "www.defi-snacks.com", "score": 90, "sources": []})
    assert queue.data["items"][verdicts["defisnacks"]["review_id"]]["decision"] == "" and len(router.calls) == 1 and any("brand itself" in n for n in notes)


def test_the_json_lanes_with_a_fixed_shape_send_that_shape_to_the_schema_providers():
    from contentintel.ai import structured as ST
    fmt = ST.response_format_for("cerebras", "brief_json")
    assert fmt["json_schema"]["schema"]["required"] == ["title", "concepts"] and ST.response_format_for("groq", "brief_json") == {"type": "json_object"}
    assert ST.response_format_for("cerebras", "story_review_json")["json_schema"] is ST.OBJECT_SCHEMA and any("schemas sent" in line for line in ST.report())


def test_the_seed_judge_names_who_judged_and_a_routed_client_remembers_its_last_route():
    from contentintel import seed_judge as SJ
    from contentintel import services as SV

    class Named:
        last_route = "groq/llama"

        def json_task(self, system, user, max_tokens=None):
            return {"verdicts": [{"i": 0, "could_help": True}]}
    out = SJ.run("b", [{"title": "kids shoes", "id": "x1"}], ["overalls"], lambda it, t: False, lambda: Named(), {}, "2026-12-04", calls_left=[2])
    assert out["judge"] == "groq/llama"

    class Inner:
        model = "claude-x"

        def json_task(self, system, user, max_tokens=None):
            return {"ok": 1}
    routed = SV.RoutedClaude(Inner(), "p", lambda: None, lambda: "2026-12-04T00:00:00Z")
    routed.json_task("s", "u")
    assert routed.last_route == "claude/claude-x"
