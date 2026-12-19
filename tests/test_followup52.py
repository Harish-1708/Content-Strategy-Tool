"""FOLLOW-UP 52 (v51 / Update 104): two-way Collect, Inspiration top-up and scout retry, DeFi Use pre-flight, Brief required fields."""
import json
from pathlib import Path
from types import SimpleNamespace

from contentintel import two_way as TW

ROOT = Path(__file__).resolve().parents[1]


def _bank(tmp_path, slug, items):
    d = tmp_path / slug / "ideabank"
    d.mkdir(parents=True)
    (d / "items.json").write_text(json.dumps({"items": {f"IB-{n}": it for n, it in enumerate(items)}, "next": 99}))


def test_the_rollup_counts_each_way_separately_with_its_proper_name_and_a_score_spread(tmp_path):
    new = "2026-12-16T10:00:00Z"
    _bank(tmp_path, "b", [
        {"added_at": new, "method": "collector: tiktok via apify:clockworks/tiktok-scraper (found by: #x)", "relevance": 55, "state": "kept"},
        {"added_at": new, "method": "collector: youtube via api", "relevance": 12, "state": "removed"},
        {"added_at": new, "method": "AI scout angle: a funny angle", "relevance": 70, "state": "kept"},
        {"added_at": "2026-12-01T00:00:00Z", "method": "collector: old", "relevance": 90, "state": "kept"}])
    lines, totals = TW.rollup(tmp_path, ["b"], "2026-12-16T00:00:00Z")
    assert totals[TW.PRIMARY] == [2, 1] and totals[TW.SECONDARY] == [1, 1]
    assert lines[0].startswith("Collect by method: PRIMARY (collectors and fixed methods): 2 taken in, 1 kept; SECONDARY (AI loop): 1 taken in, 1 kept")
    assert "collector: tiktok via apify:clockworks/tiktok-scraper 1" in lines[1] and "AI scout angle: a funny angle 1" in lines[1] and "0-9: 0, 10-19: 1" in lines[1]


def test_a_brand_with_nothing_from_the_primary_way_is_said_to_be_thin_with_the_reason(tmp_path):
    _bank(tmp_path, "b", [])
    lines, _ = TW.rollup(tmp_path, ["b"], "2026-12-16T00:00:00Z")
    assert any("PRIMARY THIN" in x and "already in the catalogue" in x for x in lines)
    _bank(tmp_path, "c", [{"added_at": "2026-12-16T01:00:00Z", "method": "collector: x", "relevance": 5, "state": "removed"}])
    lines, _ = TW.rollup(tmp_path, ["c"], "2026-12-16T00:00:00Z")
    assert any("PRIMARY TOOK IN 1 BUT KEPT 0" in x for x in lines)


def test_the_collect_workflow_runs_the_secondary_loop_after_the_primary_and_never_stops_the_run():
    text = (ROOT / ".github/workflows/collect.yml").read_text()
    save = text.index("- name: Save the data")
    sec = text.index("- name: Secondary loop")
    assert text.index("- name: Update Google Sheets") < sec < save
    block = text[sec:save]
    assert "continue-on-error: true" in text[sec:text.index("- name:", sec + 10)]          # the secondary step ITSELF can never fail the run (FOLLOW-UP 53 added steps after it)
    assert "continue-on-error: true" in block and "use_ai_secondary" in block and "collect_ai --stage scout" in block and "collect-methods" in block
    assert "use_ai_secondary:" in text and "default: true" in text.split("use_ai_secondary:")[1][:300]


def test_a_scout_answer_with_no_usable_angle_is_asked_again_of_a_different_provider_once():
    from contentintel import scout as SC
    class Client:
        def __init__(self):
            self.exclude_providers, self.last_route, self.calls = (), "", []
        def json_task(self, system, user, max_tokens=None):
            self.calls.append(self.exclude_providers)
            if not self.exclude_providers:
                self.last_route = "cloudflare/llama"
                return {"x": 1}
            self.last_route = "groq/oss"
            return {"angles": [{"angle": "a fresh funny angle", "queries": ["funny snack pov"], "why": "w"}]}
    c = SC.controls({"scout_enabled": True})
    cl = Client()
    angles, lines = SC.derive(cl, ["evidence"], "2026-12-16T00:00:00Z", {}, c)
    assert cl.calls == [(), ("cloudflare",)] and cl.exclude_providers == ()
    assert angles and any("asking a different provider once" in x for x in lines) and any("second answer by groq/oss: 1 usable angle" in x for x in lines)


def test_the_inspiration_top_up_controls_are_owner_settings_on_by_default():
    from contentintel import inspiration as INS
    cfg = INS.load_config(ROOT / "inspiration.yaml")
    assert cfg["topup_min_fresh"] == 12 and cfg["topup_passes"] == 3
    text = (ROOT / "contentintel/intel_cli.py").read_text()
    assert "inspiration top-up pass" in text and "day_number=day + _pass" in text


def test_brief_preflight_stops_in_seconds_with_labelled_proposals_when_nothing_is_approved(tmp_path, monkeypatch, capsys):
    from contentintel import cli as CLI
    from contentintel.store import Store
    store = Store(tmp_path)
    bank = {"items": {"IB-1": {"id": "IB-1", "state": "kept", "score": 80, "platform": "tiktok", "title": "best", "url": "u1"},
                      "IB-2": {"id": "IB-2", "state": "kept", "score": 40, "platform": "web", "title": "less", "url": "u2"},
                      "IB-3": {"id": "IB-3", "state": "removed", "score": 90, "title": "gone"}}, "next": 4}
    monkeypatch.setattr(store, "read_ideabank", lambda slug: bank)
    monkeypatch.setattr(CLI.sheets_mod, "fetch_decisions", lambda *a, **k: {})
    code = CLI._brief_preflight(SimpleNamespace(include_maybe=False, request="", propose=8), store, SimpleNamespace(slug="defi_snacks"), "{}", object())
    out = capsys.readouterr().out
    assert code == 1 and "STOPPED before anything was spent" in out and "PROPOSALS (labelled; none of them is approved" in out
    assert out.index("PROPOSED IB-1") < out.index("PROPOSED IB-2") and "IB-3" not in out
    monkeypatch.setattr(CLI.sheets_mod, "fetch_decisions", lambda *a, **k: {"IB-2": {"decision": "Use"}})
    code = CLI._brief_preflight(SimpleNamespace(include_maybe=False, request="", propose=8), store, SimpleNamespace(slug="defi_snacks"), "{}", object())
    assert code == 0 and "brief pre-flight: OK, the brief can be written from 1 item(s): IB-2" in capsys.readouterr().out


def test_the_brief_workflow_checks_approval_before_the_story_bank_is_refreshed():
    text = (ROOT / ".github/workflows/brief.yml").read_text()
    assert text.index("- name: Pre-flight, are any Idea Bank rows approved") < text.index("- name: Refresh the story bank first")


def test_only_the_missing_brief_fields_are_asked_for_in_one_short_call(monkeypatch):
    from contentintel import brief as BR
    seen = []
    def fake(claude, budget, system, user, max_tokens, per_call=None):
        seen.append((user, per_call))
        return {"objective": "Sell the overalls to new parents", "audience": "", "key_message": "Soft all day", "title": "IGNORED"}
    monkeypatch.setattr(BR, "counted_json", fake)
    brief = {"title": "T", "objective": "", "audience": "", "key_message": "", "concepts": [{"name": "a", "hook": "h"}]}
    notes = BR.ask_missing_fields(brief, "an ask", "Brand", object(), object())
    assert len(seen) == 1 and "Missing: objective, audience, key_message" in seen[0][0] and seen[0][1] == 90
    assert brief["objective"] == "Sell the overalls to new parents" and brief["key_message"] == "Soft all day" and brief["audience"] == "" and brief["title"] == "T"
    assert "filled: objective, key_message; still empty: audience" in notes[0]
    seen.clear()
    assert BR.ask_missing_fields({"objective": "o", "audience": "a", "key_message": "k"}, "x", "B", object(), object()) == [] and not seen


def test_a_failed_field_call_leaves_the_fields_empty_and_invents_nothing(monkeypatch):
    from contentintel import brief as BR
    def boom(*a, **k):
        raise BR.BriefError("time budget used up")
    monkeypatch.setattr(BR, "counted_json", boom)
    brief = {"objective": "", "audience": "x", "key_message": "y", "concepts": []}
    notes = BR.ask_missing_fields(brief, "ask", "B", object(), object())
    assert brief["objective"] == "" and "stay empty and stay rule errors" in notes[0]


def test_reddit_is_read_subreddit_first_with_tool_found_subreddits_and_the_ai_judge_removes_off_topic_posts():
    from contentintel import reddit_discovery as RD
    class Client:
        def json_task(self, system, user, max_tokens=None):
            if "name subreddits" in system:
                return {"subreddits": ["r/HealthyFood", "snackexchange", "NotReal Sub!"]}
            return {"on_topic": [1]}
    pairs, line = RD.plan({"reddit": {"discover_subs": 4}}, {"snacks": {"kept": 5, "dropped": 1}, "cookies": {"kept": 0, "dropped": 9}}, ["HealthyFood"], Client(), "Defi", ["crispy superfood bites", "healthy chocolate snack"])
    subs = [s for _t, s in pairs]
    assert subs[0] == "snacks" and "HealthyFood" not in subs and "cookies" not in subs and "snackexchange" in subs and "NotRealSub" in subs
    assert "1 remembered from earlier reads" in line and "named by the pool model" in line
    assert RD.plan({"reddit": {"discover_subs": 0}}, {}, [], Client(), "D", ["x"])[0] == []
    rows = [{"title": "healthy snack bites", "text": ""}, {"title": "a bakery near me has Fuck Ice cookies", "text": ""}]
    kept, jline = RD.judge(Client(), "Defi", ["snack"], rows)
    assert kept == rows[:1] and "1 set aside" in jline
    class Broken:
        def json_task(self, *a, **k):
            raise RuntimeError("down")
    kept, jline = RD.judge(Broken(), "Defi", ["snack"], rows)
    assert kept == rows and "kept everything" in jline
    mem = {}
    RD.note_result(mem, "snacks", 3, 1, "2026-12-16T00:00:00Z")
    assert mem["snacks"] == {"kept": 3, "dropped": 1, "last": "2026-12-16"}


def test_the_reddit_collector_wires_discovery_first_and_remembers_what_worked():
    text = (ROOT / "contentintel/reddit_posts.py").read_text()
    assert "disc_pairs + pairs" in text and "RD.judge(" in text and "RD.save_memory(" in text and "_voice_analyze_client" in text


def test_product_audience_is_read_from_the_catalogues_own_words_and_a_mismatch_is_only_a_warning():
    from contentintel import brief as BR
    assert BR.product_audience({"title": "Men's Indoor Camo Jumpsuit"}) == "men" and BR.product_audience({"title": "Soft overalls", "tags": ["Kids"]}) == "kids" and BR.product_audience({"title": "Overalls"}) == ""
    products = {"indoorcamo": {"title": "Men's Indoor Camo Jumpsuit"}, "plain": {"title": "Overalls"}}
    brief = {"concepts": [{"product": "indoorcamo"}, {"product": "plain"}]}
    notes = BR.product_fit_notes(brief, products, "a holiday gift for mum")
    assert len(notes) == 1 and "concept 1" in notes[0] and "described as men's" in notes[0] and "a person should check" in notes[0]
    assert BR.product_fit_notes(brief, products, "a gift for dad") == []


def test_scrapecreators_is_handed_over_only_when_the_owner_ticks_it_and_inspiration_never_ends_plain_green_with_nothing_judged():
    wf = (ROOT / ".github/workflows/research-tools.yml").read_text()
    assert 'if [ "$USE_SCRAPECREATORS" != "true" ]; then unset SCRAPECREATORS_API_KEY; fi' in wf and "use_scrapecreators:" in wf
    text = (ROOT / "contentintel/intel_cli.py").read_text()
    assert "if judged_now == 0:" in text and "inspiration: RESULT PARTIAL: 0 judged, 0 kept" in text and "::warning title=Inspiration judged nothing::" in text
    qw = (ROOT / ".github/workflows/queue-watch.yml").read_text()
    assert "-ge \"$(date -u -d '26 hours ago' +%s)\"" in qw and "is ALWAYS listed" in qw
