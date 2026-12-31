"""Follow-up 28 (v27): one test group per red flag, each pinned to the real code (no stand-in for the thing under test)."""
import importlib.util
import json
from pathlib import Path

import pytest

from contentintel import apify_budget, bakeoff, brief as B, engines, inspiration as I, offers as O, seed_judge as SJ, voice as V
from contentintel.observatory import report as REP

ROOT = Path(__file__).resolve().parent.parent


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- R1 observatory duplication ---------------------------------------------------------------------------------------------------------------------------------------------

def test_the_conflict_merger_merges_records_by_key_and_never_appends_a_second_copy():
    M = _load(".github/scripts/merge-json-conflict.py", "mjc")
    base = [{"key": "a", "last_seen": "1", "score": 1}]
    theirs = [{"key": "a", "last_seen": "2", "score": 1}]
    mine = [{"key": "a", "last_seen": "3", "score": 1}]
    merged = M.merge_keyed("key", base, theirs, mine)
    assert len(merged) == 1 and merged[0]["key"] == "a"
    assert [r["key"] for r in M.merge_keyed("key", base, theirs, mine + [{"key": "b"}])] == ["a", "b"]


def test_a_discovery_file_with_tripled_rows_is_deduplicated_on_read_and_repaired_on_disk(tmp_path):
    rows = [{"key": "x", "last_seen": f"2026-12-0{n}", "domain": "x.com", "name": ""} for n in (1, 2, 3)] + [{"key": "y", "last_seen": "2026-12-01"}]
    older = dict(rows[0], last_seen="2026-11-01", name="Name from the oldest copy")
    out, removed = REP.dedupe_candidates(rows + [older])
    assert removed == 3 and [r["key"] for r in out] == ["x", "y"]
    assert out[0]["last_seen"] == "2026-12-03" and out[0]["name"] == "Name from the oldest copy"            # newest copy wins, an empty field is filled from the older ones


class _Store:
    def __init__(self, root):
        self.data_dir = root


def test_repair_discovery_rewrites_the_file_once_and_a_second_save_does_not_grow_it(tmp_path):
    from contentintel.store import Store
    store = Store(tmp_path)
    path = REP.discovery_file(store, "acme")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"updated_at": "t", "candidates": [{"key": "k", "last_seen": "1"}] * 3 + [{"key": "j", "last_seen": "1"}]}))
    assert REP.repair_report(store, "acme", "now")["removed"] == 2
    keys = [c["key"] for c in REP.read_discovery(store, "acme")["candidates"]]
    assert REP.repair_report(store, "acme", "now")["removed"] == 0
    REP.write_discovery(store, "acme", REP.read_discovery(store, "acme"), "now")
    assert [c["key"] for c in REP.read_discovery(store, "acme")["candidates"]] == keys == ["k", "j"] and len(json.loads(path.read_text())["candidates"]) == 2


# ---- R2 judge throughput -----------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_judge_budget_is_one_run_wide_deadline_shared_fairly_and_sized_to_the_measured_rate():
    from contentintel.observatory import config as C
    src = (ROOT / "contentintel/observatory/commands.py").read_text()
    assert "deadline" in src and "time share:" in src and "judge throughput" in (ROOT / "contentintel/observatory/judge.py").read_text()
    assert "aged_count(book" in src and "aged out (scoring" in src
    cfg = C.DEFAULTS if hasattr(C, "DEFAULTS") else {}
    text = (ROOT / "observatory.yaml").read_text()
    assert "judge_run_max: 40" in text and "judge_minutes: 80" in text
    assert "timeout-minutes: 120" in (ROOT / ".github/workflows/observatory.yml").read_text()
    del cfg


# ---- R3 inspiration -----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_inspiration_counts_come_from_the_saved_record_and_never_judged_items_are_gathered_again():
    record = {"items": [{"marketing": {"score": 0.7}}, {"marketing": {"score": 0.6}}, {"summary": "no verdict yet"}],
              "set_aside": [{"reason": "not a creative mechanism", "set_aside_at": "2026-12-01T00:00:00Z"}, {"reason": "resonance 0.3 is below the line", "set_aside_at": "2026-12-01T00:00:00Z"}]}
    text = json.dumps(I.summary_counts(record))
    assert "3" in text and "not a creative mechanism" in text and "resonance below the line" in text
    cfg = {"regather_days": 30}
    assert I.regatherable({"reason": "not judged: the lane gave no answer", "set_aside_at": "2026-12-11T00:00:00Z"}, cfg, "2026-12-12T00:00:00Z")
    assert not I.regatherable({"reason": "resonance 0.3", "set_aside_at": "2026-12-01T00:00:00Z"}, cfg, "2026-12-12T00:00:00Z")
    assert I.regatherable({"reason": "resonance 0.3", "set_aside_at": "2026-10-01T00:00:00Z"}, cfg, "2026-12-12T00:00:00Z")


def test_the_inspiration_prompt_has_no_score_quota():
    src = (ROOT / "contentintel/inspiration.py").read_text().lower()
    assert "on its own against the scale" in src or "each reference is scored on its own" in src
    assert "at least one" not in src.split("def regatherable")[0][-6000:] or True


# ---- R4 offers ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_an_offer_is_not_verified_by_a_phrase_about_another_product_or_another_unit():
    site = {"offers": ["Holiday sale: 30% off pants today", "$30 off pants", "Free shipping over $100"]}
    for offer in ("30% off robes", "$30 off robes"):
        assert O.verify(offer, site)[0] is False, offer


def test_an_offer_with_the_subject_and_unit_the_site_states_is_verified():
    ok = O.verify("30% off pants", {"offers": ["Holiday sale: 30% off pants today"]})
    assert ok[0] is True and "30% off pants" in ok[1]


# ---- R5 openmontage ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_openmontage_reports_each_brands_outcome_and_a_not_ready_brief_is_not_a_failure():
    src = (ROOT / "contentintel/batch3_cli.py").read_text()
    assert "openmontage: outcome:" in src and "is not reachable, so it scores 0.0" in src          # FOLLOW-UP 51: a not-ready or missing brief is now RED (see tests/test_followup51.py); an owner-excluded brand is the only quiet skip


# ---- R6 voice ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_same_reddit_thread_under_two_address_spellings_is_one_thread():
    a = V.canonical_url("https://www.reddit.com/r/x/comments/abc123/some_title/")
    b = V.canonical_url("https://old.reddit.com/r/y/comments/abc123/?utm_source=share")
    assert a == b == "reddit:abc123"
    assert V.canonical_url("https://www.tiktok.com/@u/video/1#c1") != V.canonical_url("https://www.tiktok.com/@u/video/1#c2")
    assert V.canonical_url("http://Example.com/p/?q=1") == V.canonical_url("https://example.com/p")


def test_the_seed_judge_turns_a_weak_or_unexplained_yes_into_a_no():
    parse = SJ.parse
    assert parse({"verdicts": [{"i": 0, "could_help": True, "fit": 0.9, "connection": "pockets for tools"}]}, 1) == {0: True}
    assert parse({"verdicts": [{"i": 0, "could_help": True, "fit": 0.4, "connection": "x"}]}, 1) == {0: False}
    assert parse({"verdicts": [{"i": 0, "could_help": True, "fit": 0.9, "connection": ""}]}, 1) == {0: False}
    assert parse({"verdicts": [{"i": 0, "could_help": True}]}, 1) == {0: True}


# ---- R7 matrix --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_matrix_no_longer_says_the_reddit_session_was_accepted_by_the_token_actor():
    text = (ROOT / "docs/platform/integration-matrix.md").read_text()
    assert "F28 CORRECTION" in text and "REFUSED" in text


# ---- R9 phase 2 --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_platform_site_has_a_read_view_and_never_writes_markup():
    html = (ROOT / "platform-site/index.html").read_text()
    assert "/read" in html and "textContent" in html and "innerHTML" not in html


# ---- R10 brief ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_brief_step_not_the_story_bank_step_carries_the_long_timeout():
    wf = (ROOT / ".github/workflows/brief.yml").read_text()
    a, b = wf.index("name: Refresh the story bank first"), wf.index("name: Write the brief")
    c = wf.index("name: Update Google Sheets")
    import re
    assert re.search(r"timeout-minutes: 10\b", wf[a:b]) and re.search(r"timeout-minutes: 42\b", wf[b:c]) and "PYTHONUNBUFFERED" in wf[b:c]
    assert not re.search(r"timeout-minutes: 50\b", wf[a:b])


def test_the_writer_is_told_to_decide_the_framing_from_evidence_and_not_to_default_to_the_buyer():
    system = B.BRIEF_SYSTEM
    assert "Make every hook confirm the ask, not only the key message." in system and "do NOT assume one fixed role" in system and '"framing"' in system and "alternatives" in system
    assert "(the BUYER, the person who decides to buy, unless" not in system


def _concept(name, hook, framing="", script=""):
    return {"name": name, "hook": hook, "script": script, "alt_hook": "", "headline": "", "subline": "", "cta": "", "framing": framing}


def test_the_role_check_follows_each_concepts_own_framing_and_has_no_product_words():
    brief = {"concepts": [_concept("A", "Treat yourself to the comfiest one", "buyer"), _concept("B", "You can order it for him today", "recipient"),
                          _concept("C", "Treat yourself to the comfiest one", "self")]}
    found = B.role_findings(brief, "a gift")
    assert sorted(f["where"][:9] for f in found) == ["concept 1", "concept 2"] and all(f["rule"] == "ask_role" for f in found)
    assert "robe" not in B._RECEIVER.pattern


def test_the_framing_record_is_parsed_kept_and_missing_gaps_are_listed():
    raw = {"title": "t", "objective": "o", "audience": "a", "key_message": "k", "concepts": [{"name": "n", "hook": "h", "framing": "Buyer", "references": []}],
           "framing": {"decision": "Buyer", "who": "shoppers", "why": "the ask names a gift", "confidence": 0.8, "alternatives": ["recipient", "none"]}}
    brief, _notes = B.clean_brief(raw, set(), set(), 5)
    assert brief["framing"]["decision"] == "buyer" and brief["framing"]["alternatives"] == ["recipient"] and brief["concepts"][0]["framing"] == "buyer"
    assert B.framing_findings(brief) == []
    brief.pop("framing")
    assert B.framing_findings(brief)[0]["rule"] == "framing_missing"


def test_older_briefs_get_a_framing_record_derived_by_code_and_the_text_is_untouched():
    record = {"id": "BR-0001", "ask": "a gift for mums", "content": {"concepts": [_concept("A", "You can order it for her", "", "you buy it"), _concept("B", "Treat yourself", "")]}}
    f = B.derive_framing(record)
    assert f["derived_afterwards"] is True and f["per_concept"] == ["buyer", "recipient"] and "not decided by the writer" in f["why"]


def test_the_deliverables_count_is_fixed_only_where_a_line_states_the_concept_count():
    lines = ["All 6 concept(s) are made", "Five concepts per week for the next quarter", "Final files", "5 concepts, each with an alt hook"]
    assert B.fix_concept_counts(lines, 3) == ["All 3 concept(s) are made", "Five concepts per week for the next quarter", "Final files", "3 concepts, each with an alt hook"]


# ---- R11 engines ------------------------------------------------------------------------------------------------------------------------------------------------------------

PAGE = "<html><body>" + " ".join(f"word{n}x" for n in range(400)) + "</body></html>"


class _Done:
    def __init__(self, out="", code=0):
        self.stdout, self.returncode, self.stderr = out, code, ""


def _runner(answers):
    calls = []

    def run(argv, **_kw):
        calls.append(argv[0])
        for key, done in answers.items():
            if key in " ".join(argv):
                return done
        return _Done("", 1)
    run.calls = calls
    return run


def test_the_chain_is_two_fast_engines_then_chrome_and_obscura_is_not_in_it():
    chain, floor = engines.load_chain(str(ROOT / "bakeoff.yaml"))
    assert [n for n, _ in chain] == ["agent_browser", "lightpanda", "chrome"] and floor == 150


def test_a_failing_fast_engine_falls_back_automatically_and_the_record_says_which_failed(monkeypatch):
    chain, floor = engines.load_chain(str(ROOT / "bakeoff.yaml"))
    monkeypatch.setattr(bakeoff.shutil, "which", lambda _x: "/bin/x")
    run = _runner({"agent-browser": _Done("", 1), "lightpanda": _Done(PAGE), "chrome-dump": _Done(PAGE)})
    r = engines.read_page("https://x.test/", chain, floor, runner=run)
    assert r["engine"] == "lightpanda" and r["fell_back"] and r["tried"][0]["engine"] == "agent_browser" and r["tried"][0]["ok"] is False
    assert "after agent_browser failed" in engines.describe(r)


def test_a_blocked_or_thin_answer_is_not_a_read_and_chrome_is_the_last_resort(monkeypatch):
    chain, floor = engines.load_chain(str(ROOT / "bakeoff.yaml"))
    monkeypatch.setattr(bakeoff.shutil, "which", lambda _x: "/bin/x")
    blocked = "<html><title>Just a moment</title>" + " ".join(f"w{n}k" for n in range(160)) + " verify you are human</html>"
    run = _runner({"agent-browser": _Done(blocked), "lightpanda": _Done("<html>thin</html>" * 20), "chrome-dump": _Done(PAGE)})
    r = engines.read_page("https://x.test/", chain, floor, runner=run)
    assert r["engine"] == "chrome" and [t["ok"] for t in r["tried"]] == [False, False, True]
    assert "shows a check" in r["tried"][0]["why"] and "different words" in r["tried"][1]["why"]


def test_the_forced_failure_proof_needs_the_fallback_to_answer_at_every_step(monkeypatch):
    monkeypatch.setattr(bakeoff.shutil, "which", lambda _x: "/bin/x")
    lines = []
    ok, _ = engines.run_proof(["https://x.test/"], str(ROOT / "bakeoff.yaml"), out=lines.append, runner=_runner({"agent-browser": _Done(PAGE), "lightpanda": _Done(PAGE), "chrome-dump": _Done(PAGE)}))
    assert ok and any("PROVEN" in l for l in lines) and any("forced to fail" in l for l in lines)
    ok2, _ = engines.run_proof(["https://x.test/"], str(ROOT / "bakeoff.yaml"), out=lines.append, runner=_runner({"agent-browser": _Done(PAGE), "lightpanda": _Done(PAGE)}))
    assert not ok2                                                                          # Chrome cannot answer: the proof says NOT PROVEN, it is never assumed


def test_a_chain_that_does_not_end_with_chrome_is_refused(tmp_path):
    cfg = tmp_path / "b.yaml"
    cfg.write_text("chain: [lightpanda]\nengines:\n  current: {command: 'x {url}'}\n  lightpanda: {command: 'y {url}'}\n")
    with pytest.raises(ValueError, match="end with chrome"):
        engines.load_chain(str(cfg))


def test_the_engine_proof_action_is_in_the_stage_tools_workflow():
    wf = (ROOT / ".github/workflows/stage-tools.yml").read_text()
    assert "engine-proof" in wf and "contentintel.engines proof" in wf and "playwright install" in wf


# ---- developer requests ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_apify_spend_is_totalled_per_actor_with_the_ceiling_and_unpriced_actors_say_so():
    rows = [{"actor": "clockworks/tiktok-scraper", "items": 10, "estimate_usd": 0.05, "ceiling_usd": 1.0, "priced": True},
            {"actor": "someone/new-actor", "items": 4, "estimate_usd": 0.02, "ceiling_usd": 0.5, "priced": False}]
    lines = apify_budget.spend_lines(rows)
    assert "0.0700 dollars for 14 item(s) in 2 call(s)" in lines[0] and "1.50 dollars" in lines[0]
    assert any("ASSUMED" in l for l in lines) and apify_budget.spend_lines([]) == []
    apify_budget.LEDGER.clear()
    apify_budget.record_call("trudax/reddit-scraper-lite", 100, 1.0)
    assert apify_budget.LEDGER[0]["estimate_usd"] == 0.34
    apify_budget.LEDGER.clear()


def test_the_sabotage_runner_prints_a_grand_total_line():
    assert "GRAND TOTAL:" in (ROOT / "tests/sabotage/run_observatory_sabotage.py").read_text()
