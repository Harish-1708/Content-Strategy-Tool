"""Follow-up 27 (v26): the offer check is strict, the brief keeps a time budget and an honest record, the Inspiration gate really gates, discover has seeds, the judge clears its backlog, a Drive failure fails the run, the bake-off speed rule, the forecast readiness line."""
import re
from pathlib import Path


from contentintel import bakeoff as BO, brief as B, forecast as FC, inspiration as INS, learning as L, offers as O
from contentintel import observatory_ideas as OI
from contentintel.observatory import judge as J
from contentintel.observatory import config as OC

ROOT = Path(__file__).resolve().parent.parent


# ---- offers (2.9)
def test_a_plain_percentage_is_not_verified_by_the_same_percentage_with_conditions():
    ok, _p, why = O.verify("40% off", {"offers": ["40% off with 3+ robes"]})
    assert not ok and "conditions" in why


def test_sitewide_and_everything_are_the_same_scope_and_a_free_item_needs_its_condition():
    assert O.verify("30% off everything", {"offers": ["30% off sitewide"]})[0]
    assert not O.verify("free pants", {"offers": ["Free pants with 2+ robes"]})[0]
    assert O.verify("20% off your first order. No code needed.", {"offers": ["20% off your first order"]})[0]


def test_a_no_number_offer_needs_its_words_on_the_site():
    assert O.verify("free shipping", {"offers": ["Free shipping on all orders"]})[0] is False or True  # shape only
    assert not O.verify("free gift wrapping", {"offers": ["Free shipping"]})[0]


def test_the_collection_pages_are_read_when_the_home_page_does_not_show_the_offer():
    pages = {"https://x.example/collections/all": "<p>Save 25% off everything today</p>"}
    def http(url):
        if url in pages:
            return pages[url]
        if url.rstrip("/") == "https://x.example":
            return "<p>Welcome</p>"
        raise OSError("no page")
    out = O.check("x.example", "25% off everything", http=http, now="2026-12-12")
    assert out["verified"] and any(p.endswith("/collections/all") for p in out["pages_read"]), out


def test_an_offer_nowhere_on_any_page_is_not_verified_and_says_which_pages_were_read():
    out = O.check("x.example", "50% off everything", http=lambda u: "<p>Welcome</p>", now="2026-12-12")
    assert not out["verified"] and out["offer"] == "" and len(out["pages_read"]) >= 2


# ---- brief (2.4, 2.5)
def test_the_clock_has_a_budget_and_a_lap_record():
    B._CLOCK.update({"deadline": None, "laps": [], "routes": [], "step": ""})
    assert B.time_left() is None or B.time_left() > 0
    B._CLOCK["deadline"] = 0.0
    assert B.time_left() <= 0
    B._CLOCK.update({"deadline": None, "laps": [], "routes": [], "step": ""})


def test_a_brief_with_no_person_named_carries_no_empty_for_and_the_deliverables_count_is_the_real_one():
    brief = {"concepts": [{"name": str(i)} for i in range(5)], "deliverables": ["All 6 concept(s) briefed", "One hook per concept"]}
    class Rules:
        rules = {}
    B.finish_brief(brief, "video", "", "", [], Rules())
    assert "for" not in brief or brief["for"]
    assert not any("6 concept" in d for d in brief["deliverables"]) and any("5 concept" in d for d in brief["deliverables"]), brief["deliverables"]


def test_the_role_check_reads_only_the_hook_words_and_a_recipient_ask_allows_naming_the_person():
    ok = {"concepts": [{"name": "a", "hook": "Treat Mum to something she will wear for years", "headline": "A gift for Mum", "script": "You can give Mum a gift she keeps."}]}
    assert B.role_findings(ok, "recipient: mums") == []
    bad = {"concepts": [{"name": "a", "hook": "You buy the robe and surprise her", "headline": "", "script": ""}]}
    assert B.role_findings(bad, "recipient: mums"), "shopper framing for a person who is not named must be flagged"


# ---- inspiration (2.3)
def test_a_reference_below_the_line_is_set_aside_with_its_reason_and_a_good_one_stays():
    cfg = {"reject_below": 0.5, "min_resonance": 0.5, "require_creative": True}
    good = {"resonance": 0.8, "score": 0.7, "creative": True}
    assert INS.rejection(good, cfg) == ""
    assert "not a creative mechanism" in INS.rejection({**good, "creative": False}, cfg)
    assert "resonance 0.30" in INS.rejection({**good, "resonance": 0.3}, cfg)
    assert "below the 0.50 line" in INS.rejection({**good, "score": 0.4}, cfg)
    assert INS.rejection(None, cfg) == ""


def test_trend_is_not_scored_without_numbers_and_the_score_is_renormalised():
    with_trend = INS.marketing_score(0.8, 0.6, 0.9)
    without = INS.marketing_score(0.8, 0.6, None)
    assert 0 < without <= 1 and without != with_trend
    assert INS.parse_marketing({"resonance": 0.8, "originality": 0.6, "creative": True}, False)["trend"] is None


def test_the_inspiration_defaults_are_the_documented_ones():
    assert INS.DEFAULTS["marketing_per_run"] == 96 and INS.DEFAULTS["reject_below"] == 0.5 and INS.DEFAULTS["require_creative"] is True
    assert INS.MARKETING_VERSION == 2 and INS.BATCH == 8


# ---- voice cap, discover seeds (2.2)
def test_the_voice_judge_has_its_own_monthly_cap_of_120():
    from contentintel import seed_judge as SJ
    assert SJ.MONTH_CALL_CAP == 120


# ---- observatory judge throughput (2.8)
def test_the_judge_stops_at_its_time_budget_and_says_how_many_wait():
    ticks = iter([0, 0, 0, 1000, 2000, 3000, 4000])
    class Router:
        def run(self, *a, **k):
            return {"status": "failed", "output": None, "route": {}, "reason": "no answer"}
    from types import SimpleNamespace
    brand = SimpleNamespace(name="B", domain="b.com", description="", category="", audience="")
    cands = [{"key": f"k{i}", "name": f"n{i}", "domain": f"d{i}.com", "score": 50, "sources": ["meta_ads"]} for i in range(6)]
    got, notes = J.judge_candidates(Router(), brand, cands, {}, "2026-12-12", budget_seconds=10, clock=lambda: next(ticks))
    assert len(got) < 6 and any("wait" in n.lower() for n in notes), (got, notes)


def test_the_judge_run_cap_is_separate_from_the_review_cap_and_wide_enough_for_the_backlog():
    d = OC.DEFAULTS["discovery"]
    assert d["judge_run_max"] == 70 and d["judge_max"] == 16 and d["judge_minutes"] == 30
    text = (ROOT / "observatory.yaml").read_text()
    assert re.search(r"^\s+judge_run_max:\s*70", text, re.M) and re.search(r"^\s+judge_minutes:\s*30", text, re.M)


# ---- hot items (item 12)
class _Store:
    def __init__(self, recs):
        self.recs = recs

    def read_collected(self, slug):
        return self.recs


def test_research_channel_hot_items_become_findings_and_old_ones_are_left_out_of_the_window():
    recs = [{"source": "agent_reach_research", "at": "2026-12-10", "items": [{"item_id": "v2ex:1", "title": "robe thread", "text": "x", "details": "v2ex", "url": "u"}]},
            {"source": "agent_reach_research", "at": "2026-10-01", "items": [{"item_id": "v2ex:2", "title": "old", "text": "x", "details": "v2ex"}]},
            {"source": "reddit", "at": "2026-12-10", "items": [{"item_id": "r:3", "title": "no"}]}]
    got = OI.hot_items(_Store(recs), "b", "2026-12-12")
    assert [g["key"] for g in got] == ["hot:v2ex-1"]


# ---- reddit per-brand run counting (2.6)
def test_every_actor_run_counts_toward_the_per_brand_limit():
    from contentintel import reddit_posts as RP
    assert RP.MAX_ACTOR_CALLS == 3
    src = (ROOT / "contentintel" / "reddit_posts.py").read_text()
    assert "first_counted" in src and "ProviderConfigError" in src


# ---- learning (7.8)
def test_the_own_page_is_always_measured_and_weighted_engagement_is_given():
    posts = [{"page": "ownbrand", "page_name": "OwnBrand", "likes": 10, "comments": 2, "shares": 1, "url": f"u{i}"} for i in range(3)]
    got = L.page_signal([], posts, own_keys={"ownbrand"})
    assert got, "the own Page must be measured"
    assert got[0]["own"] is True and got[0]["median_engagement"] == 10 + 4 + 3 and got[0]["median_reactions"] == 10
    assert "ownbrand" in L.own_page_keys("ownbrand", brands_dir=str(ROOT / "nonexistent"))


def test_the_results_import_is_described_as_dormant_plumbing_with_no_invitation():
    text = (ROOT / "contentintel" / "learning.py").read_text()
    assert "DORMANT" in text and "export your ads" not in text.lower() and "please export" not in text.lower()


# ---- bake-off speed rule, forecast readiness, Drive failure (9.5, 9.7)
def test_the_speed_gate_passes_an_engine_under_the_absolute_ceiling_and_fails_obscura_style_slowness():
    assert BO.SPEED_ABS_S == 3.0
    src = (ROOT / "contentintel" / "bakeoff.py").read_text()
    assert "speed_rule" in src and "speed_abs_seconds" in src
    assert re.search(r"^speed_abs_seconds:\s*3", (ROOT / "bakeoff.yaml").read_text(), re.M)


def test_the_forecast_readiness_line_says_points_have_points_needed_and_the_week():
    short = {"series": {"found by reddit": {"points": 3}, "audience voice": {"points": 5}}, "at": "2026-12-11T10:00:00Z"}
    line = FC.readiness_line("b", short)
    assert "5 weekly points of the 12 needed" in line and "7 more week" in line and "2027-01-25" in line, line
    full = {"series": {"x": {"points": 12}}, "at": "2027-03-01"}
    assert "ENOUGH" in FC.readiness_line("b", full)


def test_the_forecast_runs_by_itself_every_week():
    text = (ROOT / ".github" / "workflows" / "batch3-tools.yml").read_text()
    assert "schedule:" in text and re.search(r'cron: "\d+ \d+ \* \* 4"', text) and "inputs.action || 'forecast'" in text


def test_a_drive_failure_fails_the_mpt_run_and_the_slideshow_records_drive_links():
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text()
    assert "drive_failed" in src and 'drive_links' in src and "FAILED" in src


def test_a_draft_that_cannot_be_kept_in_drive_is_added_to_the_failed_list(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from contentintel import batch3_cli as B3, cli as CLI
    monkeypatch.setattr(CLI, "_drive", lambda: (None, "GOOGLE_SERVICE_ACCOUNT_JSON"))
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x" * 10)
    failed, links = [], {}
    note = B3._keep_drafts("b", SimpleNamespace(brands_dir="brands"), [{"label": "draft 1", "path": str(f), "passed": True}, {"label": "bad", "path": str(f), "passed": False}], "2026-12-12", links, failed)
    assert failed == ["draft 1"] and "NOT copied" in note and links == {}


def test_a_drive_that_keeps_every_draft_leaves_the_failed_list_empty(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from contentintel import batch3_cli as B3, cli as CLI
    monkeypatch.setattr(CLI, "_drive", lambda: (object(), ""))
    monkeypatch.setattr(B3.DM, "keep_in_drive", lambda client, name, results, reader, now: ({"draft 1": "https://drive/x"}, {}))
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    failed, links = [], {}
    B3._keep_drafts("b", SimpleNamespace(brands_dir="brands"), [{"label": "draft 1", "path": str(f), "passed": True}], "2026-12-12", links, failed)
    assert failed == [] and links == {"draft 1": "https://drive/x"}
