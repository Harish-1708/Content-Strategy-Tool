"""FOLLOW-UP 64 (Update 116 / v63): the live cap decides every Apify ask (never the configured number), the loud fallback, the compare-vs-previous lines (audit item 25), per-method skip counts, the stall replay,
the hourly queue watch, the catch-map REPLACED note, the always-printed judge calibration and the wrong-brand guard against the real brands."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


# ---- item 5: the live cap decides, the fallback is loud ----------------------------------------------------------------------------------------------

def test_the_effective_cap_is_live_when_readable_and_configured_only_as_the_fallback(monkeypatch):
    from contentintel import apify_gateway as GW
    cfg = GW.load_config()
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: 5000)
    assert GW.effective_cap(3625, {}, "2026-12", "2026-12-20", cfg) == (5000, "live")             # live ABOVE the configured number: not clamped to 3625
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: 2000)
    assert GW.effective_cap(3625, {}, "2026-12", "2026-12-20", cfg) == (2000, "live")             # a lapsed key: the cap falls with the money
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: None)
    assert GW.effective_cap(3625, {}, "2026-12", "2026-12-20", cfg) == (3625, "configured")


def test_collect_acceptance_and_voice_build_their_ask_from_the_effective_cap_not_the_configured_total():
    cli = (ROOT / "contentintel/cli.py").read_text()
    assert "cap, _src = GW.effective_cap(settings.apify_monthly_items, usage" in cli and 'GW.preflight("collect", max(0, cap - int(used))' in cli
    assert "_gw.effective_cap(settings.apify_monthly_items, _usage" in cli
    voice = (ROOT / "contentintel/voice.py").read_text()
    assert voice.count("self._cap()") == 2 and "self.shared_cap - self.ledger.month_used" not in voice


def test_voice_is_not_held_to_a_configured_cap_below_what_the_live_keys_hold(monkeypatch):
    from contentintel import apify_gateway as GW, voice
    lane = voice.ApifyLane.__new__(voice.ApifyLane) if hasattr(voice, "ApifyLane") else None
    cls = next((v for v in vars(voice).values() if isinstance(v, type) and hasattr(v, "shared_room")), None)
    assert cls is not None
    lane = cls.__new__(cls)
    lane.shared_cap, lane.day = 100, ""
    lane.ledger = type("L", (), {"usage": {}, "month": "2026-12"})()
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: 900)
    assert lane._cap() == 900
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: None)
    assert lane._cap() == 100


def test_the_fallback_cap_says_partly_loudly_in_the_gateway_line_the_proof_and_the_summary(monkeypatch):
    from contentintel import apify_gateway as GW, two_way as TW
    cfg = GW.load_config()
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: None)
    d = GW.preflight("collect", 10, {}, "2026-12", "2026-12-20", cfg, 3625)
    assert "!! FALLBACK CAP, counts as PARTLY and never as Passed: cap from the configured total 3625" in d.line
    assert GW.cap_proof_lines(cfg, {}, "2026-12", "2026-12-20")[0].startswith("apify cap proof: PARTLY, NOT PROVEN live")
    line = TW.apify_cap_line({"months": {"2026-12": {"apify_items": 100}}}, "2026-12", today="2026-12-20")
    assert "FALLBACK, PARTLY" in line and "configured number, not the live one" in line
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: 4000)
    assert TW.apify_cap_line({"months": {"2026-12": {"apify_items": 100}}}, "2026-12", today="2026-12-20") == "Apify allowance 2026-12: 100 of 4000 items used (3900 left)"
    assert "REACHED" in TW.apify_cap_line({"months": {"2026-12": {"apify_items": 4000}}}, "2026-12", today="2026-12-20")


# ---- item 9: the judge calibration line is said on every run --------------------------------------------------------------------------------------------

def test_the_judge_calibration_line_is_always_printed():
    from contentintel.observatory import judge
    assert judge.calibration_table({}, []) == ["judge calibration: n/a (no verdict this run, so no confidence to calibrate; the bar stays 0.8)"]
    one = {"k1": {"suitability": "good", "relevant": True, "confidence": 0.9, "provider": "p1"}}
    out = judge.calibration_table(one, [{"key": "k1", "kind": "archive"}])
    assert any(l.startswith("judge calibration: 0 verdict(s) where both providers agreed (1 verdict(s) in all, 1 with no second answer)") for l in out)
    two = {"k1": {"suitability": "good", "relevant": True, "confidence": 0.3, "provider": "p1", "second": {"confidence": 0.4, "provider": "p2", "agrees": True}},
           "k2": {"suitability": "good", "relevant": True, "confidence": 0.2, "provider": "p1", "second": {"confidence": 0.3, "provider": "p2", "agrees": True}}}
    assert any("2 verdict(s) where both providers agreed; 2 of them with BOTH confidences under 0.8" in l for l in judge.calibration_table(two, []))


# ---- item 2 (audit item 25): compare vs the previous run ------------------------------------------------------------------------------------------------

def test_the_compare_line_names_the_baseline_then_same_or_better_then_down_with_examples(tmp_path):
    from contentintel import run_compare as RC
    d = str(tmp_path)
    m = lambda kept, ex: {"primary": {"taken": 20, "kept": kept, "examples": ex}}
    first = RC.compare(d, "collect", "all", "t1", "2026-12-18", m(10, ["a: hook one", "b: hook two"]))
    assert "no earlier run recorded: this run is the baseline" in first[0] and "examples now: a: hook one | b: hook two" in first[0]
    same = RC.compare(d, "collect", "all", "t2", "2026-12-19", m(9, ["c: new one"]))
    assert "kept 9 of 20 now against 10 of 20 before; SAME OR BETTER (9 against 10)" in same[0] and "examples now: c: new one; before: a: hook one | b: hook two" in same[0]
    down = RC.compare(d, "collect", "all", "t3", "2026-12-20", m(4, ["d"]))
    assert "DOWN BY 56% (4 against 9)" in down[0] and "read the examples" in down[0]
    RC.compare(d, "collect", "all", "t3", "2026-12-20", m(4, ["d"]))                                # the same run twice: one record
    assert len([h for h in RC.load(d) if h["key"] == "t3"]) == 1
    other = RC.compare(d, "collect", "swoveralls", "t4", "2026-12-20", m(1, []))                    # another scope has its own baseline
    assert "no earlier run recorded" in other[0]
    assert RC.compare(d, "inspiration", "all", "i1", "2026-12-20", {"kept": {"taken": 3, "kept": 2, "examples": []}})[0].startswith("compare vs previous inspiration kept run (all): no earlier run")
    zero = RC.compare(d, "collect", "all", "t5", "2026-12-21", m(0, []))
    assert "DOWN BY 100%" in zero[0]


def test_collect_inspiration_and_brief_print_the_compare_line():
    ic = (ROOT / "contentintel/intel_cli.py").read_text()
    assert 'RC.compare(store.data_dir, "collect"' in ic and '"inspiration", getattr(args, "brand", "all")' in ic and '+ _cmp + [' in ic
    assert "for _l in _brief_compare_lines(store, brand, record):" in (ROOT / "contentintel/cli.py").read_text()


def test_the_collect_result_prints_the_compare_line_for_a_real_run_twice(tmp_path):
    import json
    from contentintel import intel_cli as IC
    from contentintel.two_way import PRIMARY
    data = tmp_path / "data"
    (data / "swoveralls" / "ideabank").mkdir(parents=True)

    def bank(rows):
        (data / "swoveralls" / "ideabank" / "items.json").write_text(json.dumps({"items": {r["id"]: r for r in rows}}))
    mk = lambda i, t, at: {"id": i, "method": "TikTok hashtag", "title": t, "relevance": 90, "added_at": at, "state": "new"}
    store = type("S", (), {"data_dir": str(data), "load_usage": lambda self: {}})()
    args = argparse.Namespace(brand="swoveralls", brands_dir=str(ROOT / "brands"), since="2026-12-19T00:00:00Z")
    bank([mk("a", "Overalls haul", "2026-12-19T10:00:00Z"), mk("b", "Wash test", "2026-12-19T11:00:00Z")])
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        IC.run_collect_methods(args, store, "2026-12-19T12:00:00Z")
    assert "compare vs previous collect primary run (swoveralls): no earlier run recorded" in buf.getvalue() and "Overalls haul" in buf.getvalue()
    bank([mk("a", "Overalls haul", "2026-12-19T10:00:00Z"), mk("b", "Wash test", "2026-12-19T11:00:00Z"), mk("c", "Denim fit", "2026-12-20T10:00:00Z")])
    args.since = "2026-12-20T00:00:00Z"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        IC.run_collect_methods(args, store, "2026-12-20T12:00:00Z")
    out = buf.getvalue()
    assert "compare vs previous collect primary run (swoveralls, 2026-12-19): kept 1 of 1 now against 2 of 2 before; DOWN BY 50% (1 against 2)" in out and "examples now: swoveralls: Denim fit" in out
    assert PRIMARY in out or "PRIMARY" in out


# ---- item 1: skipped before spend, per method --------------------------------------------------------------------------------------------------------------

def test_the_skipped_before_spend_count_is_split_by_method():
    from contentintel import ab_prefetch as AB
    rows = [{"at": "2026-12-20T10:00:00Z", "feature": "collect", "allowed": True, "asked": 10, "read": 8, "skipped": 3, "qskip": False, "arm": "on"},
            {"at": "2026-12-20T10:01:00Z", "feature": "inspiration", "allowed": False, "asked": 5, "read": 0, "skipped": 0, "qskip": True, "arm": "on"},
            {"at": "2026-12-20T10:02:00Z", "feature": "inspiration", "allowed": True, "asked": 5, "read": 5, "skipped": 2, "qskip": False, "arm": "on"}]
    s = AB.summarize(rows, "2026-12-20T00:00:00Z")
    assert s["by_method"] == {"primary": {"targets": 3, "searches": 0}, "secondary": {"targets": 2, "searches": 1}}
    lines = AB.finish("/nonexistent-dir-for-test", {}, "2026-12-20T00:00:00Z", "2026-12-20", rows=rows)
    assert "PRIMARY (collectors and fixed methods) 3 target(s) + 0 search(es); SECONDARY (AI loop) 2 target(s) + 1 search(es)" in lines[1]


# ---- item 4: the stall replay and the hourly watch ----------------------------------------------------------------------------------------------------------

def test_the_stall_of_tests_1656_and_collect_120_would_have_printed_no_holder_in_the_stalled_verdict(tmp_path):
    from test_followup62 import _run_queue_step
    out, summ = _run_queue_step(tmp_path, [], 0, ["Tests", "Collect"], 150)                       # 0 in progress, both queued for 2.5 hours
    stalled = [l for l in out.splitlines() if l.startswith("  STALLED:")]
    assert len(stalled) == 2 and all("NO HOLDER: no run in this repository is in progress" in l for l in stalled) and "RUNNER CAPACITY" not in out and "HOLDER FOUND" not in out
    assert "githubstatus.com" in out and "2 waiting run(s) over 20 minutes" in summ


def test_the_queue_watch_runs_hourly_for_the_verdict_and_keeps_the_lost_run_restart_daily():
    wf = yaml.safe_load((ROOT / ".github/workflows/queue-watch.yml").read_text())
    crons = [c["cron"] for c in wf[True]["schedule"]]
    assert crons == ["41 5 * * *", "17 * * * *"]
    steps = {s["name"].split(" (")[0]: s for s in wf["jobs"]["watch"]["steps"] if "name" in s}
    daily = "github.event.schedule == '41 5 * * *'"
    assert daily in steps["List the runs that were cancelled while waiting"]["if"] and daily in steps["Start a lost SCHEDULED run again"]["if"]
    verdict = next(s for n, s in steps.items() if n.startswith("Name what every waiting run"))
    assert "if" in verdict and verdict["if"] == "always()"                                             # the verdict step runs on every trigger, hourly included


# ---- item 6: the catch-map says when it replaced a waiting merge ------------------------------------------------------------------------------------------

def _run_catchmap_proof(tmp_path, cancelled):
    wf = yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
    step = next(s for s in wf["jobs"]["merge"]["steps"] if s.get("name", "").startswith("Queue proof"))
    fake = tmp_path / "bin"
    fake.mkdir(parents=True)
    (fake / "gh").write_text("#!/usr/bin/env python3\nimport sys\na=' '.join(sys.argv[1:])\n"
                             f"cancelled={cancelled!r}\n"
                             "if 'status=cancelled' in a:\n    print(cancelled)\n"
                             "elif '.run_started_at' in a:\n    print('2026-12-20T10:00:30Z')\n"
                             "elif '.created_at' in a:\n    print('2026-12-20T10:00:00Z')\n"
                             "else:\n    print('3')\n")
    (fake / "gh").chmod(0o755)
    summary = tmp_path / "s.md"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "GITHUB_STEP_SUMMARY": str(summary), "REPO": "o/r", "GH_TOKEN": "x", "GITHUB_RUN_ID": "99"}
    r = subprocess.run(["bash", "-c", step["run"]], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr + (summary.read_text() if summary.exists() else "")


def test_the_catch_map_says_it_replaced_a_cancelled_waiting_run_and_says_when_it_did_not(tmp_path):
    out = _run_catchmap_proof(tmp_path / "a", "7\tworkflow_run\t2026-12-20T09:00:00Z")
    assert "REPLACED: Sabotage catch map #7 (workflow_run, created 2026-12-20T09:00:00Z) was cancelled while it waited" in out and "took its place" in out and "dispatch Sabotage catch map once with that Tests run's number" in out
    assert "QUEUE GROUP: sabotage-catch-map" in out and "waited 30 s" in out
    out = _run_catchmap_proof(tmp_path / "b", "")
    assert "REPLACED: no earlier catch-map run was cancelled while waiting in the last 3 hours" in out


# ---- item 8: the wrong-brand guard lets every real brand and 'all' through, refuses only an unknown name, and nothing writes brands/prabhat ------------------

def test_the_guard_passes_every_real_brand_and_all_and_refuses_only_an_unknown_name():
    from contentintel import intel_cli as IC
    from contentintel.brands import list_brand_slugs
    real = list_brand_slugs(str(ROOT / "brands"))
    assert set(real) >= {"defi_snacks", "duderobe", "swoveralls"}
    for slug in list(real) + ["all", "", None]:
        assert IC.unknown_brand(argparse.Namespace(brand=slug, brands_dir=str(ROOT / "brands"))) == "", slug
    msg = IC.unknown_brand(argparse.Namespace(brand="prabhat", brands_dir=str(ROOT / "brands")))
    assert "brand 'prabhat' is not a brand of this repository" in msg and "defi_snacks, duderobe, swoveralls" in msg and "nothing was run, nothing was saved" in msg


def test_an_unknown_brand_creates_no_folder_anywhere_and_no_module_writes_an_inspiration_bank_under_brands(tmp_path, capsys):
    from contentintel import intel_cli as IC
    before = sorted(p.name for p in (ROOT / "brands").iterdir())
    data = tmp_path / "data"
    args = argparse.Namespace(brand="prabhat", brands_dir=str(ROOT / "brands"), data_dir=str(data), inspiration_config="inspiration.yaml", research_config="research.yaml")
    assert IC.run_inspiration(args, None, "2026-12-20T00:00:00Z") == 1
    assert IC.run_secondary_intake(args, type("S", (), {"data_dir": str(data)})(), "2026-12-20T00:00:00Z") == 1
    assert sorted(p.name for p in (ROOT / "brands").iterdir()) == before and not (ROOT / "brands" / "prabhat").exists() and not data.exists()
    out = capsys.readouterr().out
    assert "::error title=Unknown brand::" in out and "SECONDARY_ADDED=0" in out
    for py in (ROOT / "contentintel").rglob("*.py"):
        assert "inspiration-bank" not in py.read_text(encoding="utf-8"), py                                 # the file name in the Inspiration #24 log is written by no code here


def test_the_brief_compare_lines_compare_concepts_with_the_previous_brief_of_the_same_brand(tmp_path):
    from contentintel import cli
    store = type("S", (), {"data_dir": str(tmp_path)})()
    brand = type("B", (), {"slug": "swoveralls"})()
    rec = lambda i, n, day: {"id": i, "created_at": day + "T10:00:00Z", "items": ["IB-1", "IB-2"], "content": {"concepts": [{"title": f"Concept {k}"} for k in range(n)]}}
    first = cli._brief_compare_lines(store, brand, rec("BR-1", 5, "2026-12-18"))
    assert "compare vs previous brief concepts run (swoveralls): no earlier run recorded" in first[0] and "Concept 0 | Concept 1 | Concept 2" in first[0]
    second = cli._brief_compare_lines(store, brand, rec("BR-2", 2, "2026-12-20"))
    assert "kept 2 of 2 now against 5 of 2 before; DOWN BY 60% (2 against 5)" in second[0]


def test_the_inspiration_run_prints_a_compare_line_and_the_second_run_compares_with_the_first(tmp_path, capsys):
    from test_followup43 import NOW, RunClient, _brands, angle
    from contentintel import intel_cli
    args = _brands(tmp_path)
    mk = lambda: RunClient(angles=[angle("quiet craft close-ups", "quiet craft closeup")])
    arch = lambda q, n: ([{"title": f"hit for {q}", "body": "b", "url": f"https://r/{abs(hash(q)) % 99}"}], "")
    assert intel_cli.run_inspiration(args, None, NOW, client=mk(), archive=arch) == 0
    assert "compare vs previous inspiration kept run (all): no earlier run recorded" in capsys.readouterr().out
    assert intel_cli.run_inspiration(args, None, "2026-12-16T00:00:00Z", client=mk(), archive=lambda q, n: ([], "")) == 0
    assert "compare vs previous inspiration kept run (all, " in capsys.readouterr().out
