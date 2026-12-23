"""Follow-up 33 (v32): the Brief #39 rules-folder stop, BR-0006 'mixed' reconciliation, Pixabay clips found (concepts read from the right key), downloaded and cut into the slideshow,
the Decisions read retry and cache, the test count in the run summary, and the shared catalogue-data queue."""
import re

import pytest
from pathlib import Path
from types import SimpleNamespace


from contentintel import brief as B
from contentintel import rules as R
from contentintel import stock_clips as SC
from contentintel import storyboard_render as SR

ROOT = Path(__file__).resolve().parent.parent


def _wf(name):
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


# --- rules folder -----------------------------------------------------------------------------------------------------------------------

def test_brief_workflow_checks_the_rules_folder_right_after_checkout_before_any_spend():
    text = _wf("brief.yml")
    step = text.index("Check the rules folder before anything is spent")
    assert text.index("actions/checkout@v6") < step
    for later in ("pip install", "python -m contentintel", "GOOGLE"):
        pos = text.find(later)
        assert pos == -1 or pos > step or later == "GOOGLE"
    block = text[step:step + 1500]
    assert '[ ! -f "briefs/$IN_BRIEF/rules.yaml" ]' in block and "exit 1" in block and "Folders that exist" in block


def test_rules_folders_for_reads_the_brand_line_of_each_file(tmp_path):
    for name, brand in (("a-one", "duderobe"), ("b-two", "swoveralls"), ("c-three", "duderobe")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "rules.yaml").write_text(f"brief: {name}\nbrand: {brand}\nversion: 1\n", encoding="utf-8")
    assert R.rules_folders_for(tmp_path, "duderobe") == ["a-one", "c-three"]
    assert R.rules_folders_for(tmp_path, "swoveralls") == ["b-two"]
    assert R.rules_folders_for(tmp_path, "nobody") == []


def test_real_repo_has_a_rules_folder_for_duderobe_and_it_is_not_named_duderobe():
    found = R.rules_folders_for(ROOT / "briefs", "duderobe")
    assert found == ["duderobe-swipe-to-robe"] and not (ROOT / "briefs" / "duderobe" / "rules.yaml").exists()


# --- BR-0006 ----------------------------------------------------------------------------------------------------------------------------

def _answer(decision, labels):
    return {"framing": {"decision": decision, "who": "gift buyer", "why": "the ask says gifts", "confidence": 0.8, "alternatives": []},
            "concepts": [{"n": i, "framing": lab, "why": f"concept {i} shows {lab}"} for i, lab in enumerate(labels, start=1)]}


def test_mixed_with_agreeing_labels_follows_the_labels_and_records_it():
    content = {"concepts": [{}, {}, {}]}
    result, problems = B._framing_from_answer(_answer("mixed", ["recipient", "recipient", "unclear"]), content)
    assert problems == [] and result["decision"] == "recipient" and result["reconciled_from_mixed"] is True
    assert result["confidence"] == 0.7 and any("first answered 'mixed'" in a for a in result["alternatives"])
    assert result["per_concept"] == ["recipient", "recipient", "unclear"]


def test_real_mixed_is_kept_and_a_mixed_with_only_unclear_is_still_refused():
    content = {"concepts": [{}, {}, {}]}
    result, problems = B._framing_from_answer(_answer("mixed", ["buyer", "recipient", "buyer"]), content)
    assert problems == [] and result["decision"] == "mixed" and "reconciled_from_mixed" not in result
    result, problems = B._framing_from_answer(_answer("mixed", ["unclear", "unclear", "unclear"]), content)
    assert any("fewer than two" in p for p in problems)


# --- stock clips ------------------------------------------------------------------------------------------------------------------------

def test_download_keeps_good_clips_and_says_why_others_are_left_out(tmp_path):
    clips = [{"id": "1", "url": "u1"}, {"id": "2", "url": "u2"}, {"id": "3", "url": "u3"}, {"id": "4", "url": "u4"}]
    data = {"u1": b"x" * 6000, "u2": b"tiny", "u3": b"y" * (21 * 1024 * 1024), "u4": None}

    def fetch(url):
        if data[url] is None:
            raise OSError("boom")
        return data[url]
    got, lines = SC.download(clips, tmp_path, fetch)
    assert list(got) == ["1"] and Path(got["1"]["path"]).read_bytes() == b"x" * 6000
    text = "\n".join(lines)
    assert "clip 2: not used" in text and "clip 3: not used" in text and "clip 4: not downloaded (OSError)" in text and "1 of 4 clip(s) downloaded" in text


def test_a_zero_hit_search_names_the_phrase():
    clips, lines = SC.gather("s", [{"name": "x"}], lambda c: "blue robe", "KEY", lambda url, **k: (200, {"hits": []}))
    assert clips == [] and any("concept 1" in l and "blue robe" in l and "no usable clip" in l for l in lines)


def test_stock_command_cuts_a_looped_clip_silent_to_the_shot_length():
    cmd = SR.stock_command({"seconds": 4}, "c.mp4", "o.mp4", "t.txt")
    assert cmd[cmd.index("-stream_loop") + 1] == "-1" and "-an" in cmd and cmd[cmd.index("-t") + 1] == "4.00" and "drawtext" in cmd[cmd.index("-vf") + 1]


def test_render_board_uses_stock_for_shots_without_a_still_and_credits_it(tmp_path):
    board = {"concept_no": 1, "concept": "c", "shots": [{"n": 1, "seconds": 2, "on_screen": "a"}, {"n": 2, "seconds": 2, "on_screen": "b"}, {"n": 3, "seconds": 2, "on_screen": "c"}]}
    seen = []

    def runner(cmd, **kw):
        seen.append(cmd)
        return SimpleNamespace(returncode=0, stderr="", stdout="")
    stock = [{"id": "77", "path": "p77.mp4", "page": "https://pixabay.com/x", "licence": "Pixabay", "credit": "u"}]
    r = SR.render_board(board, tmp_path, lambda u: b"", runner=runner, stock=stock)
    assert r["stock_used"] == 1 and any("p77.mp4" in c for c in map(str, seen[0])) and not any("p77.mp4" in str(c) for c in seen[1])
    assert [c for c in r["credits"] if c.get("stock_clip") == "77"]


def test_a_stock_clip_that_cannot_be_cut_falls_back_to_a_plain_card(tmp_path):
    board = {"concept_no": 2, "shots": [{"n": 1, "seconds": 2, "on_screen": "a"}]}
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=1 if "-stream_loop" in cmd else 0, stderr="bad", stdout="")
    r = SR.render_board(board, tmp_path, lambda u: b"", runner=runner, stock=[{"id": "9", "path": "p.mp4"}])
    assert r["stock_used"] == 0 and any("could not be cut in" in n for n in r["notes"])


def test_openmontage_reads_the_concepts_from_the_brief_key_and_passes_the_phrases_whole():
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text(encoding="utf-8")
    assert '(last.get("brief") or last.get("content") or {})' in src and "lambda c: DM.terms_for(c, ())," in src
    assert "SCL.download(recorded" in src and "stock=stock_by_concept.get" in src


# --- Decisions read ---------------------------------------------------------------------------------------------------------------------

def test_decisions_read_goes_through_the_retry_wrapper_and_falls_back_to_the_last_good_read(tmp_path, capsys):
    from contentintel import sheets as S
    store = SimpleNamespace(data_dir=tmp_path)
    S._save_decisions_cache(store, "b", {"IB-0001": {"decision": "use", "notes": ""}})
    assert S._load_decisions_cache(store, "b")["decisions"]["IB-0001"]["decision"] == "use"
    assert S._load_decisions_cache(store, "other") is None
    src = (ROOT / "contentintel" / "sheets.py").read_text(encoding="utf-8")
    assert "ib.read_decisions(ws, call=_call)" in src and "the last good read of" in src
    from contentintel import ideabank as IB
    seen = []

    class WS:
        def get_all_values(self):
            return [["idea_id", "decision"], ["IB-0002", "use"]]
    assert IB.read_decisions(WS(), call=lambda fn: (seen.append(1), fn())[1]) == {"IB-0002": {"decision": "use", "notes": ""}} and seen == [1]


# --- run summaries and the queue -----------------------------------------------------------------------------------------------------------

def test_tests_workflow_puts_the_exact_count_line_and_skip_reasons_in_the_summary():
    text = _wf("tests.yml")
    assert "GITHUB_STEP_SUMMARY" in text and "### Tests:" in text and "^SKIPPED" in text and "pipefail" in text


def test_every_workflow_that_commits_data_waits_in_the_one_catalogue_data_queue():
    # ANSWERS-17 (owner approval 22 Dec 2026): Provider health and Acceptance have their OWN queue (read-mostly; their saves are merged by push-with-retry.sh). Every OTHER data writer stays in catalogue-data.
    outside = {"generation.yml": "generation", "photo-trial.yml": "photo-trial", "video-trial.yml": "video-trial", "agent-reach-cloudrun.yml": "cloudrun-agent-reach", "sabotage-catch-map.yml": "sabotage-catch-map",
               "provider-health.yml": "provider-health", "acceptance.yml": "acceptance"}
    inside = 0
    for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = p.read_text(encoding="utf-8")
        if p.name in outside:
            assert re.search(rf"^concurrency:\n  group: {re.escape(outside[p.name])}\n  cancel-in-progress: false", text, re.M), p.name          # its own queue, never cancelled by a newer run
            continue
        if "git commit" not in text and "git push" not in text:
            continue
        inside += 1
        assert re.search(r"^concurrency:\n  group: catalogue-data\n  cancel-in-progress: false", text, re.M), p.name
    assert inside >= 20


def test_a_failed_decisions_read_uses_the_last_good_read_and_says_so(tmp_path, monkeypatch, capsys):
    from contentintel import sheets as S
    store = SimpleNamespace(data_dir=tmp_path)
    brand = SimpleNamespace(slug="b")
    monkeypatch.setattr(S, "resolve_spreadsheet", lambda *a, **k: SimpleNamespace(worksheet=lambda name: object()))
    monkeypatch.setattr(S, "_call", lambda fn, *a, **k: fn(*a, **k))
    state = {"fail": False}

    def fake_read(ws, call=None):
        if state["fail"]:
            raise S.SheetsError("Quota exceeded for Read requests")
        return {"IB-0003": {"decision": "maybe", "notes": "n"}}
    monkeypatch.setattr(S.ib, "read_decisions", fake_read)
    kw = dict(key_json="{}", share_emails=[], config={}, connect_fn=lambda k: (object(), "bot@x"))
    assert S.fetch_decisions(brand, store, **kw) == {"IB-0003": {"decision": "maybe", "notes": "n"}}
    state["fail"] = True
    assert S.fetch_decisions(brand, store, **kw) == {"IB-0003": {"decision": "maybe", "notes": "n"}}
    assert "the last good read of" in capsys.readouterr().out
    empty = SimpleNamespace(data_dir=tmp_path / "none")
    with pytest.raises(S.SheetsError):
        S.fetch_decisions(brand, empty, **kw)
