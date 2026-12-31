"""Follow-up 67 (v65): the last known Apify pool, the foreign-source guard, the parallel proof lines, the zero-cause lines, the sweep of the three files that were only named, and the catch-map timestamp."""
import json
import os
import subprocess
from pathlib import Path

import yaml

from contentintel import apify_budget as AB
from test_followup65 import _SlowAdaptClient, _fake_gh, _merge_script, _run_merge

ROOT = Path(__file__).resolve().parent.parent


def test_the_last_real_read_replaces_the_built_in_numbers_when_no_key_can_be_read():
    """No built-in number may decide while a real read exists: after a live read of 3 keys / $12, a run that reads nothing plans with 3 keys at $4 each and says so."""
    assert AB.last_known() is None and AB.usd_per_key() == AB.MONTH_USD_PER_KEY
    AB.set_live_pool(3, 12.0)
    __import__("conftest").reset_live_pool()                                                                  # a new process: nothing live, the file remains
    assert AB.live_keys() == 0 and AB.last_known()[:2] == (3, 12.0)
    assert AB.usd_per_key() == 4.0 and AB.plan(None)["voice"]["items"] == AB.plan(3)["voice"]["items"]
    AB.shared_items()
    line = AB.pacing_lines()[0]
    assert line.startswith("apify pacing: !! PACING FALLBACK, counts as PARTLY") and "from the LAST KNOWN live read of" in line and "no built-in number decided" in line
    assert "configured fallback: 5 key(s)" not in line and "the last real read is the stand-in" in line


def test_with_no_real_read_at_all_the_built_in_numbers_still_decide_and_are_named():
    AB.shared_items()
    line = AB.pacing_lines()[0]
    assert "configured fallback: 5 key(s) x 5.00 dollars" in line and "PARTLY" in line


def test_a_stored_item_with_a_source_that_is_not_ours_is_named_and_never_counted_as_a_brand():
    from contentintel import inspiration as INS
    rec = {"items": [{"id": "a", "source": "kashmir", "marketing": 1, "mechanism": {}, "adapted": {"swoveralls": {}}}, {"id": "b", "source": "youtube", "marketing": 1, "mechanism": {}}],
           "set_aside": [{"id": "c", "source": "world", "reason": "resonance below"}]}
    lines = INS.source_lines(rec)
    text = "\n".join(lines)
    assert "!! FOREIGN SOURCE NAME 'kashmir'" in text and "!! FOREIGN SOURCE NAME 'world'" in text and "FOREIGN SOURCE NAME 'youtube'" not in text
    assert "BRAND/SOURCE GUARD: 2 stored item(s) carry the source name(s) kashmir, world" in text and "nothing is deleted" in text
    assert "BRAND/SOURCE GUARD" not in "\n".join(INS.source_lines({"items": [{"id": "b", "source": "youtube", "marketing": 1}], "set_aside": []}))


def test_the_parallel_proof_lines_measure_calls_wall_time_and_peak():
    from contentintel import inspiration as INS
    refs = [{"id": f"x-{i}", "source": "inbox", "title": f"t{i}", "text": "", "url": f"u{i}"} for i in range(6)]
    brands = [{"slug": s, "name": n, "sells": "x"} for s, n in (("a", "Alpha"), ("b", "Beta"), ("c", "Gamma"))]
    _rec, lines = INS.run({**INS.DEFAULTS, "parallel_judges": 4}, _SlowAdaptClient(), refs, brands, "2026-12-20")
    proof = [l for l in lines if l.startswith("inspiration parallel proof:")]
    ad = next(l for l in proof if ": adaptation:" in l)
    assert "18 call(s)" in ad and "if one at a time" in ad and "(owner setting parallel_judges = 4)" in ad
    peak = int(ad.split("at most ")[1].split(" at once")[0])
    assert peak >= 2
    assert any(": mechanism judging:" in l and "6 call(s)" in l for l in proof)
    _r1, one = INS.run({**INS.DEFAULTS, "parallel_judges": 1}, _SlowAdaptClient(), refs, brands, "2026-12-20")
    assert "at most 1 at once" in next(l for l in one if ": adaptation:" in l)


def test_a_zero_names_the_measured_facts_and_a_method_that_took_in_nothing_is_not_held_against_its_sources(tmp_path, monkeypatch):
    from contentintel import two_way as TW, yield_ledger as YL
    monkeypatch.setenv("CONTENTINTEL_YIELD_FILE", str(tmp_path / "yl.json"))
    d = tmp_path / "data" / "_shared"
    d.mkdir(parents=True)
    (d / "apify_runs.json").write_text(json.dumps([
        {"at": "2026-12-20T10:00:00Z", "feature": "collect", "actor": "clockworks/tiktok", "allowed": True, "read": 10, "usd": 0.05, "reason": "x"},
        {"at": "2026-12-20T10:01:00Z", "feature": "collect", "actor": "trudax/reddit", "allowed": False, "read": 0, "usd": 0, "reason": "BREAKER_OPEN"}]))
    totals = {TW.PRIMARY: [0, 0], TW.SECONDARY: [0, 0]}
    out = TW.method_accounting(str(tmp_path / "data"), totals, "2026-12-20T00:00:00Z", env={"PRIMARY_OUTCOME": "success", "SECONDARY_OUTCOME": "success"})
    text = "\n".join(out)
    assert f"ZERO CAUSE ({TW.PRIMARY}: 0 taken in, 0 kept): 2 Apify call(s) were logged for this way (1 allowed, 1 refused: BREAKER_OPEN x 1); 10 paid item(s) were read" in text
    assert f"ZERO CAUSE ({TW.SECONDARY}: 0 taken in, 0 kept)" in text
    assert f"yield ledger: NOT recorded for the 1 paid source(s) of {TW.PRIMARY}: the method took in 0" in text
    assert YL.stats("collect/clockworks/tiktok")["runs"] == 0                             # nothing was written against the source
    totals = {TW.PRIMARY: [5, 2], TW.SECONDARY: [0, 0]}
    out2 = "\n".join(TW.method_accounting(str(tmp_path / "data"), totals, "2026-12-20T00:00:00Z", env={}))
    assert f"ZERO CAUSE ({TW.PRIMARY}" not in out2 and YL.stats("collect/clockworks/tiktok")["runs"] == 0 and "NOT measured, NOT recorded" in out2          # FOLLOW-UP 73 item 8: a share worked out from a total is a guess, so it is printed and never recorded


def test_the_three_files_that_were_only_named_are_now_swept_key_by_key():
    from contentintel import config_audit as C
    r = C.sweep(only={"browser.yaml", "sheets.yaml", "services_extra.yaml"})
    assert set(r) == {"browser.yaml", "sheets.yaml", "services_extra.yaml"}
    assert r["browser.yaml"]["keys"] > 100 and r["browser.yaml"]["unread"] == [] and r["sheets.yaml"]["keys"] == 3 and r["sheets.yaml"]["unread"] == [] and len(r["browser.yaml"]["proved"]) == r["browser.yaml"]["keys"] and len(r["sheets.yaml"]["proved"]) == 3
    assert sorted(r["services_extra.yaml"]["proved"]) == ["purposes", "services"] and not r["services_extra.yaml"]["raw"] and r["services_extra.yaml"]["unread"] == [] and C.raw_read_problems() == [] and C.coverage_problems() == []          # FOLLOW-UP 71 item 14: both keys are now proved by the PRODUCTION loader, not by name


def test_a_sheets_yaml_id_nobody_reads_would_be_found():
    """The sweep must be able to FAIL: with a loader that ignores a key, that key is reported unread."""
    from contentintel import config_audit as C
    C.LOADERS["sheets.yaml"] = [("contentintel.config_audit", "_blind_sheets_view")]
    C._blind_sheets_view = lambda path: {k: 1 for k in ("swoveralls",)}
    try:
        r = C.sweep(only={"sheets.yaml"})
    finally:
        C.LOADERS["sheets.yaml"] = [("contentintel.config_audit", "_sheets_view")]
        del C._blind_sheets_view
    assert r["sheets.yaml"]["unread"]


def test_the_same_catch_map_merge_again_does_not_rewrite_the_files_for_a_timestamp(tmp_path):
    out, _ = _run_merge(tmp_path, 100, {100: 18}, "100", {100: 1656}, {"new-bug": "tests/test_b.py"})
    src = tmp_path / "tests/sabotage/catch_map_source.json"
    data = json.loads(src.read_text())
    data["merged_at"] = "2000-01-01T00:00Z"
    src.write_text(json.dumps(data, indent=1, sort_keys=True))
    before = (tmp_path / "tests/sabotage/catch_map.json").read_text()
    _fake_gh(tmp_path / "bin", '''case "$1 $2" in
  "run list") echo "100";;
  "run download") mkdir -p obs-slices/sabotage-obs-slice-1; echo '{"new-bug": "tests/test_b.py"}' > obs-slices/sabotage-obs-slice-1/catch_map.json;;
  "api repos/r/actions/runs/100") echo 1656;;
  *) case "$*" in
  *"runs/100/artifacts"*) echo 18;;
  esac;;
esac
''')
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "x", "REPO": "r", "RUN_ID": "100", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary2.md")}
    done = subprocess.run(["bash", "-c", _merge_script()], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    text = done.stdout + done.stderr
    assert "CATCH MAP TIMESTAMP: the merge is identical to the saved one" in text
    assert json.loads(src.read_text())["merged_at"] == "2000-01-01T00:00Z" and (tmp_path / "tests/sabotage/catch_map.json").read_text() == before


def test_the_new_proof_words_are_in_the_result_first_block():
    tee = (ROOT / ".github/scripts/result-first-tee.sh").read_text()
    for word in ("ZERO CAUSE", "inspiration parallel proof", "BRAND\\/SOURCE GUARD", "FOREIGN SOURCE", "CATCH MAP TIMESTAMP"):
        assert word in tee, word
    assert yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
