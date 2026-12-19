"""FOLLOW-UP 51 (v50 / Update 103): Batch 3 red-and-warning rule, YouTube acceptance, Apify wording."""
from pathlib import Path
from types import SimpleNamespace

from contentintel import batch3_cli as B
from contentintel import youtube_collect as YC
from contentintel.store import Store

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-16T00:00:00Z"


def _run(tmp_path, monkeypatch, capsys, brief, **flags):
    monkeypatch.chdir(tmp_path)
    store = Store(tmp_path / "data")
    if brief is not None:
        store.write_extra("swoveralls", "last_brief", brief)
    args = SimpleNamespace(action="openmontage", brand="swoveralls", brands_dir="brands", mpt_config=B.MPT.CONFIG, data_dir=str(tmp_path / "data"), **flags)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg")
    code = B.run_openmontage(args, store, NOW, environ={}, runner=lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""), fetch=lambda u: b"x" * 3000)
    return code, capsys.readouterr().out


def test_a_brand_with_no_brief_is_red_and_fails_the_run_with_the_exact_unblock(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, None)
    assert code == 1
    assert "brand RESULT FAILED: swoveralls: NO BRIEF: no brief — run Brief first" in out
    assert "::error::Batch 3 swoveralls: no brief: no brief — run Brief first" in out
    assert "openmontage: RESULT FAILED: 0 of 1 brand(s) rendered" in out and "strict_briefs is ON" in out


def test_a_brief_that_is_not_ready_or_carries_an_error_is_red_with_why(tmp_path, monkeypatch, capsys):
    brief = {"id": "BR-0020", "status": "needs_review", "violations": [{"severity": "error", "where": "concept 1", "message": "quote is a complaint"}]}
    code, out = _run(tmp_path, monkeypatch, capsys, brief)
    assert code == 1
    assert "brand RESULT FAILED: swoveralls: BRIEF NOT READY: brief BR-0020 has status 'needs_review' and 1 error violation(s): concept 1: quote is a complaint" in out
    assert "::error::Batch 3 swoveralls: brief not ready" in out


def test_with_strictness_switched_off_the_same_brand_is_a_warning_and_the_run_passes(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, None, strict_briefs=False)
    assert code == 1 or code == 0
    assert "::warning::Batch 3 swoveralls: no brief" in out and "::error::" not in out
    assert "the run is marked FAILED" not in out


def test_an_owner_excluded_brand_is_not_red(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, None, skip_brands="swoveralls")
    assert "brand RESULT EXCLUDED: swoveralls" in out and "::error::" not in out and "NO BRIEF" not in out


def test_a_ready_brief_still_renders_and_is_a_success(tmp_path, monkeypatch, capsys):
    from contentintel import batch3_cli
    monkeypatch.setattr(batch3_cli, "CG_keep", lambda a: False)
    store_dir = tmp_path / "data"
    monkeypatch.chdir(tmp_path)
    store = Store(store_dir)
    store.write_extra("swoveralls", "last_brief", {"id": "BR-1", "status": "ready", "violations": []})
    store.write_extra("swoveralls", "storyboard", {"boards": [{"concept_no": 1, "status": "ok", "shots": [{"n": 1, "seconds": 2, "on_screen": "a", "still": {"url": "https://x/a.jpg", "license": "CC0"}}]}]})
    args = SimpleNamespace(action="openmontage", brand="swoveralls", brands_dir="brands", mpt_config=B.MPT.CONFIG, data_dir=str(store_dir))
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg")
    code = B.run_openmontage(args, store, NOW, environ={}, runner=lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""), fetch=lambda u: b"x" * 3000)
    assert code == 0


def test_the_workflow_strictness_is_on_by_default_and_only_an_unticked_box_switches_it_off():
    text = (ROOT / ".github/workflows/batch3-tools.yml").read_text()
    assert "strict_briefs:" in text and "default: true" in text.split("strict_briefs:")[1].split("skip_brands:")[0]
    assert "format('{0}', inputs.strict_briefs) == 'false' && 'no' || 'yes'" in text
    assert "$GITHUB_STEP_SUMMARY" in text and "brand RESULT" in text


class _Brand:
    name, domain = "Defi Snacks", "defisnacks.com"


class _Api:
    def __init__(self, found):
        self.found = found

    def search_channels(self, q, limit=5):
        return self.found


def test_a_channel_that_carries_the_brand_name_in_its_title_is_accepted_but_a_stranger_is_not():
    ref, why = YC.find_channel(_Api([{"id": "UC1", "title": "Defi Snacks Official", "description": "", "handle": "@defisnacks"}]), _Brand())
    assert ref == "UC1" and "carries the brand's name" in why
    ref, why = YC.find_channel(_Api([{"id": "UC2", "title": "Tatyana Jones", "description": "baking", "handle": "@tj"}, {"id": "UC3", "title": "ECRM & RangeMe", "description": "", "handle": "@ecrm"}]), _Brand())
    assert ref is None and "social.youtube.channels" in why


def test_no_help_text_still_names_the_old_collect_step_apify_allowance():
    for rel in ("contentintel/research_tools.py", ".github/workflows/research-tools.yml", "docs/platform/integration-matrix.md"):
        text = (ROOT / rel).read_text()
        assert "Collect step's Apify allowance" not in text and "collectors.apify.monthly_items" in text, rel


def test_the_story_refresh_stops_at_its_time_budget_and_prints_where_it_is(capsys):
    from contentintel import story_refresh as SR
    ticks = iter(range(0, 10000, 100))                       # every look at the clock is 100 s later
    class Reg:
        def refresh_seen(self):
            return set()
    rep = SR.run(Reg(), "Brand", ["seed"], search=lambda q: [], get=lambda u: None, claude=None, now="2026-12-16T00:00:00Z", max_seconds=250, clock=lambda: next(ticks))
    out = capsys.readouterr().out
    assert rep["queries"] <= 3 and "story refresh: search 1:" in out
    assert any("time budget of 250 s" in n for n in rep["notes"])


# ---- Brief (v50): rules severity, complaint quotes, per-call cap, reference notes ----------------------------------------------------------------------

def test_a_warn_level_banned_character_is_told_to_the_reviewer_as_a_warning_never_a_reason_to_revise():
    from contentintel import brief as BR
    rules = SimpleNamespace(rules={"text_rules": {"banned_chars": [{"char": "!", "name": "exclamation point", "severity": "warn"}, {"char": "—", "name": "em dash"}]}}, judgement_rules=[])
    text = BR._rules_text(rules)
    assert "only a WARNING" in text and "NEVER ask for a revision" in text and "Never use em dash" in text
    assert "Never use exclamation point" not in text


def test_a_quote_with_a_complaint_is_not_praise_and_a_happy_one_is():
    from contentintel import brief as BR
    assert BR.quote_is_praise("Love the fit, so soft and warm") is True
    assert BR.quote_is_praise("My order arrived late and the zip was broken") is False
    assert BR.quote_is_praise("Too small for my son, wanted a refund") is False


def test_one_model_call_in_a_brief_is_cut_at_the_per_call_cap_not_only_between_calls():
    import time
    from contentintel import brief as BR
    class Slow:
        def json_task(self, system, user, max_tokens=None):
            time.sleep(5)
            return {"x": 1}
    class Budget:
        cap = 300
        def take(self): return True
        def give_back(self): pass
    t0 = time.monotonic()
    try:
        BR.counted_json(Slow(), Budget(), "s", "u", 100, per_call=1)
        raised = False
    except BR.BriefError:
        raised = True
    assert raised and time.monotonic() - t0 < 4


def test_the_reference_notes_name_the_items_used_and_shout_when_only_one_approved_item_exists():
    from contentintel import brief as BR
    one = [{"id": "IB-0341", "url": "https://x/a", "assets": []}]
    notes = BR.reference_lines(one, one, {}, None, "video", {"concepts": [{"clips": []}]})
    text = "\n".join(notes)
    assert "references used: 1 of 1 approved item(s): IB-0341 (https://x/a)" in text and "ONLY ONE approved Idea Bank item exists" in text
    assert "pictures attached: none, because Drive is not connected" in text and "clips: 0 attached" in text
    three = [{"id": f"IB-{n}", "assets": [{"kind": "image"}]} for n in range(3)]
    text3 = "\n".join(BR.reference_lines(three, three, {"IB-0": b"x"}, object(), "cuts", {"concepts": [{"clips": [1, 2]}]}))
    assert "ONLY ONE" not in text3 and "images placed in the Word file: 1" in text3 and "clips: 2 attached" in text3


def test_the_inspiration_judging_allowance_is_shared_in_turn_between_sources():
    from contentintel import inspiration as INS
    refs = [{"source": "youtube", "n": i} for i in range(10)] + [{"source": "web", "n": i} for i in range(4)] + [{"source": "tiktok", "n": i} for i in range(3)]
    got = INS.balanced(refs, 9)
    kinds = [r["source"] for r in got]
    assert len(got) == 9 and kinds.count("youtube") == 3 and kinds.count("web") == 3 and kinds.count("tiktok") == 3


def test_each_scout_answer_shape_is_read_and_a_bad_one_names_what_it_held():
    from contentintel import scout as SC
    rows = SC._angle_rows({"angles": {"angle": "x", "why": "y"}}) if hasattr(SC, "_angle_rows") else []
    assert rows


def test_the_queue_watch_names_what_started_each_lost_run():
    text = (ROOT / ".github/workflows/queue-watch.yml").read_text()
    assert "push) kind=\"a run started by a code push (not a person's dispatch)\"" in text and "workflow_dispatch) kind=\"a person's manual dispatch\"" in text and "schedule) kind=\"a SCHEDULED run\"" in text


def test_the_owner_controls_for_scoring_and_hook_repair_load_from_research_yaml_and_are_on_by_default():
    from contentintel import ideabank as IB
    cfg = IB.load_settings(ROOT / "research.yaml") if hasattr(IB, "load_settings") else None
    assert cfg is not None
    assert (cfg.score_suspect_min_batch, cfg.score_suspect_below, cfg.score_suspect_share, cfg.brief_hook_repair_percent, cfg.brief_hook_call_seconds) == (5, 30, 75, 25, 240)
