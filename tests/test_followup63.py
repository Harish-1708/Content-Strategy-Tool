"""FOLLOW-UP 63 (Update 115 / v62): the A/B pre-fetch pair, the ladder switches the yaml never reached, the Apify cap proof lines, the rung proof lines, the queue root cause (runner capacity, separate Tests groups) and the catch-map queue proof."""
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def ladder(monkeypatch):
    from contentintel import route_ladder as RL
    monkeypatch.delenv("CONTENTINTEL_PREFETCH", raising=False)
    monkeypatch.delenv("CONTENTINTEL_ROUTE_REASON", raising=False)
    RL.reset_run()
    RL.QMEM.clear()
    yield RL
    RL.QMEM.clear()
    RL.reset_run()


def _pool(seen):
    from contentintel import apify
    pool = apify.ApifyPool.__new__(apify.ApifyPool)
    pool._run_pool = lambda actor, payload, **k: seen.update(payload=payload, **k) or [{"id": 1}]
    return pool


def test_the_yaml_ladder_switches_are_read_and_the_default_is_on(tmp_path, monkeypatch):
    from contentintel import apify_gateway as GW
    monkeypatch.delenv("CONTENTINTEL_PREFETCH", raising=False)
    base = GW.load_config()
    assert base["prefetch_skip"] is True and base["query_cooldown_hours"] == 20 and base["yield_throttle"] is True and base["require_route_reason"] is True      # the shipped yaml still says ON
    p = tmp_path / "g.yaml"
    p.write_text("gateway:\n  prefetch_skip: false\n  query_cooldown_hours: 3\n  yield_throttle: false\n  yield_floor: 0.25\n  yield_min_runs: 5\n  cost_per_kept_ceiling_usd: 2.5\n  require_route_reason: false\n")
    cfg = GW.load_config(str(p))
    assert cfg["prefetch_skip"] is False and cfg["query_cooldown_hours"] == 3.0 and cfg["yield_throttle"] is False and cfg["yield_floor"] == 0.25 and cfg["yield_min_runs"] == 5
    assert cfg["cost_per_kept_ceiling_usd"] == 2.5 and cfg["require_route_reason"] is False
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "off")
    cfg = GW.load_config()
    assert cfg["prefetch_skip"] is False and cfg["query_cooldown_hours"] == 0.0                 # the baseline arm of the A/B pair
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "on")
    assert GW.load_config()["prefetch_skip"] is True


def test_the_two_arms_really_differ_in_what_is_asked_of_apify(ladder, monkeypatch):
    RL = ladder
    urls = {"directUrls": ["https://x.com/p/1", "https://x.com/p/2"]}
    RL.set_known(["https://x.com/p/1"])
    on = {}
    RL.require_trigger(True)
    RL.set_trigger("NO_FREE_ROUTE")
    _pool(on).run("a/b", dict(urls), max_items=3, max_cost_usd=1)
    assert on["payload"]["directUrls"] == ["https://x.com/p/2"]                                  # ON: the known page is skipped before spend
    RL.reset_run()
    RL.set_known(["https://x.com/p/1"])
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "off")
    off = {}
    RL.require_trigger(True)
    RL.set_trigger("NO_FREE_ROUTE")
    _pool(off).run("a/b", dict(urls), max_items=3, max_cost_usd=1)
    assert off["payload"]["directUrls"] == ["https://x.com/p/1", "https://x.com/p/2"]            # OFF: the baseline asks for both


def test_a_persisted_read_carries_the_arm_the_skips_and_a_search_skip_flag(ladder, tmp_path, monkeypatch):
    RL = ladder
    from contentintel import ab_prefetch as AB
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "off")
    RL.CALLS.append({"feature": "collect", "actor": "a/b", "asked": 5, "trigger": "NO_FREE_ROUTE", "allowed": True, "got": 4, "failed": 0, "skipped": 2, "outcome": "ok"})
    RL.CALLS.append({"feature": "collect", "actor": "c/d", "asked": 5, "trigger": "NO_FREE_ROUTE", "allowed": False, "got": 0, "failed": 0, "skipped": 0, "outcome": "", "qskip": True})
    assert RL.persist(str(tmp_path), "2026-12-20T10:00:00Z") == 2
    rows = RL.calls_since(str(tmp_path), "2026-12-20T00:00:00Z")
    assert [r["arm"] for r in rows] == ["off", "off"] and rows[0]["skipped"] == 2 and rows[1]["qskip"] is True
    s = AB.summarize(rows, "2026-12-20T00:00:00Z")
    assert {k: v for k, v in s.items() if k != "by_method"} == {"calls": 2, "asked": 5, "read": 4, "skipped_targets": 2, "skipped_searches": 1, "arm": "off"}
    assert s["by_method"] == {"primary": {"targets": 2, "searches": 1}, "secondary": {"targets": 0, "searches": 0}}


def _rec(arm, kept, taken=20, asked=100, day="2026-12-20"):
    return {"arm": arm, "day": day, "primary_kept": kept, "primary_taken": taken, "asked": asked, "skipped_targets": 3 if arm == "on" else 0, "skipped_searches": 1 if arm == "on" else 0}


def test_the_ab_verdict_names_no_pair_no_regression_and_a_possible_regression():
    from contentintel import ab_prefetch as AB
    t, bad = AB.verdict(_rec("on", 10), None)
    assert "no pair yet" in t and "prefetch = off" in t and not bad
    t, bad = AB.verdict(_rec("on", 9, asked=60), _rec("off", 10, asked=100, day="2026-12-19"))
    assert "NO PRIMARY REGRESSION" in t and "saved 40 Apify item(s)" in t and not bad
    t, bad = AB.verdict(_rec("on", 4), _rec("off", 10, day="2026-12-19"))
    assert "POSSIBLE PRIMARY REGRESSION" in t and bad
    t, bad = AB.verdict(_rec("off", 10, day="2026-12-19"), _rec("on", 4))                         # judged the same whichever arm ran last
    assert "POSSIBLE PRIMARY REGRESSION" in t and bad


def test_finish_records_the_run_once_compares_with_the_other_arm_and_prints_the_arm(tmp_path, monkeypatch):
    from contentintel import ab_prefetch as AB
    from contentintel.two_way import PRIMARY
    d = str(tmp_path)
    rows_on = [{"at": "2026-12-20T10:00:00Z", "allowed": True, "asked": 40, "read": 30, "skipped": 2, "qskip": False, "arm": "on"}]
    rows_off = [{"at": "2026-12-21T10:00:00Z", "allowed": True, "asked": 90, "read": 80, "skipped": 0, "qskip": False, "arm": "off"}]
    monkeypatch.delenv("CONTENTINTEL_PREFETCH", raising=False)
    first = AB.finish(d, {PRIMARY: [12, 9]}, "2026-12-20T09:00:00Z", "2026-12-20", rows=rows_on)
    assert "arm ON" in first[0] and "primary kept 9 of 12" in first[0] and "no pair yet" in first[2]
    assert "per method: PRIMARY (collectors and fixed methods) 2 target(s) + 0 search(es); SECONDARY (AI loop) 0 target(s)" in first[1]
    AB.finish(d, {PRIMARY: [12, 9]}, "2026-12-20T09:00:00Z", "2026-12-20", rows=rows_on)          # the same run twice: still one record
    assert len(AB.load(d)) == 1
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "off")
    second = AB.finish(d, {PRIMARY: [14, 10]}, "2026-12-21T09:00:00Z", "2026-12-21", rows=rows_off)
    assert "arm OFF" in second[0] and "BASELINE" in second[0] and "NO PRIMARY REGRESSION" in second[2] and len(AB.load(d)) == 2
    third = AB.finish(d, {PRIMARY: [14, 3]}, "2026-12-22T09:00:00Z", "2026-12-22", rows=[{**rows_on[0], "at": "2026-12-22T10:00:00Z"}])
    monkeypatch.delenv("CONTENTINTEL_PREFETCH")
    assert "arm" in third[0]


def test_the_collect_summary_calls_the_ab_comparison_and_collect_has_the_arm_input():
    assert "AB.finish(store.data_dir, _totals, since, now[:10])" in (ROOT / "contentintel/intel_cli.py").read_text()
    wf = yaml.safe_load((ROOT / ".github/workflows/collect.yml").read_text())
    inp = wf[True]["workflow_dispatch"]["inputs"]["prefetch"]
    assert inp["options"] == ["on", "off"] and inp["default"] == "on"
    assert wf["jobs"]["collect"]["env"]["CONTENTINTEL_PREFETCH"] == "${{ inputs.prefetch || 'on' }}"
    assert "pre-fetch arm" in (ROOT / "contentintel/cli.py").read_text()


def test_the_apify_cap_proof_lines_say_live_not_proven_and_used_up(monkeypatch):
    from contentintel import apify_gateway as GW
    cfg = GW.load_config()
    usage = {"months": {"2026-12": {"apify_items": 300}}}
    __import__("conftest").reset_live()
    GW._LIVE.update({"used0": 300, "left_usd": 7.0, "keys": 3, "ended": 1, "done": True})
    live = 300 + int(7.0 * 145)
    a, b = GW.cap_proof_lines(cfg, usage, "2026-12", "2026-12-20", live=live)
    assert f"the cap is LIVE: {live} item(s)" in a and "2 key(s) whose cycle has not ended (1 ended)" in a and "only the fallback" in a
    assert "reads continue" in b and f"{live - 300} of room" in b
    c = GW.cap_proof_lines(cfg, {"months": {"2026-12": {"apify_items": live}}}, "2026-12", "2026-12-20", live=live)[1]
    assert "USED UP" in c
    __import__("conftest").reset_live()
    monkeypatch.setattr(GW, "live_total", lambda *a, **k: None)
    assert "NOT PROVEN live" in GW.cap_proof_lines(cfg, usage, "2026-12", "2026-12-20")[0]
    assert "GW.cap_proof_lines(cfg, usage, month, today)" in (ROOT / "contentintel/two_way.py").read_text()


def test_the_engine_proof_names_each_rung_proven_or_not_with_its_own_reason():
    from contentintel import engines as EN
    saved = {"https://a/": {"compare": [{"engine": "agent_browser", "ok": True, "seconds": 3.1, "words_visible": 420, "why": ""},
                                        {"engine": "lightpanda", "ok": False, "seconds": 0.4, "words_visible": 0, "why": "exit 1, 0 characters: no_active_page"}]},
             "https://b/": {"compare": [{"engine": "agent_browser", "ok": False, "seconds": 1.0, "words_visible": 0, "why": "exit 3: no_active_page: the page could not be opened"}]}}
    text = "\n".join(EN.rung_proof_lines(saved))
    assert "agent_browser rung: PROVEN on https://a/" in text and "420 visible words" in text
    assert "agent_browser rung: NOT PROVEN on https://b/: exit 3: no_active_page" in text and "agent_browser rung: 1 of 2 page(s) read" in text
    assert "lightpanda rung: NOT PROVEN on https://a/" in text and "lightpanda rung: 0 of 1 page(s) read" in text
    assert "not in the chain" in "\n".join(EN.rung_proof_lines({"u": {"compare": []}}))
    assert "for _v in rung_proof_lines(saved):" in (ROOT / "contentintel/engines.py").read_text()


def test_the_agent_browser_script_prints_a_proof_line_on_success(tmp_path):
    import os
    import subprocess
    d = tmp_path / "bin"
    d.mkdir()
    (d / "agent-browser").write_text("#!/bin/sh\ncase \"$1\" in get) echo '<html>OK</html>';; *) exit 0;; esac\n")
    (d / "agent-browser").chmod(0o755)
    r = subprocess.run(["bash", str(ROOT / ".github/scripts/agent-browser-read.sh"), "http://x"], capture_output=True, text=True, env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}"})
    assert r.returncode == 0 and r.stdout == "<html>OK</html>" and "agent-browser-read: PROOF opened=yes read=get html bytes=15" in r.stderr


def test_tests_dispatches_have_separate_queue_groups_and_the_full_sabotage_leaves_runners_free():
    wf = yaml.safe_load((ROOT / ".github/workflows/tests.yml").read_text())
    grp = wf["concurrency"]["group"]
    assert "github.event.inputs.sabotage == 'true'" in grp and "'sabotage' || 'plain'" in grp
    inp = wf[True]["workflow_dispatch"]["inputs"]["slices_at_once"]
    assert inp["default"] == 8 and inp["type"] == "number"
    assert wf["jobs"]["sabotage-full-main"]["strategy"]["max-parallel"] == "${{ fromJSON(format('{0}', inputs.slices_at_once || 8)) }}"          # ANSWERS N9: the same setting, turned into a plain number (the bare expression left the job uncreated)
    # one test job + 8 observatory + 8 of the main slices at a time = 17 of about 20 runners
    assert 1 + len(wf["jobs"]["sabotage-full-observatory"]["strategy"]["matrix"]["chunk"]) + 8 <= 17


def test_the_catch_map_prints_its_queue_proof():
    wf = yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
    step = next(s for s in wf["jobs"]["merge"]["steps"] if s.get("name", "").startswith("Queue proof"))
    assert "QUEUE GROUP:" in step["run"] and "QUEUE WAIT:" in step["run"] and "NOT PROVEN, it is the catalogue-data group again" in step["run"]
    assert "result-first-tee.sh" in step["run"]


def test_the_ab_record_file_name_and_shape(tmp_path):
    from contentintel import ab_prefetch as AB
    AB.finish(str(tmp_path), {}, "2026-12-20T00:00:00Z", "2026-12-20", rows=[])
    rows = json.loads((tmp_path / "_shared" / "ab_prefetch.json").read_text())
    assert rows[0]["arm"] == "on" and rows[0]["primary_kept"] == 0 and rows[0]["since"] == "2026-12-20T00:00:00Z"


def test_a_search_skipped_by_the_query_memory_is_flagged_for_the_ab_count_and_the_off_arm_reads_it(ladder, monkeypatch):
    RL = ladder
    from contentintel import apify
    payload = {"hashtags": ["pajamas"], "resultsPerPage": 5}
    RL.set_known([])
    RL.query_note("clockworks/tiktok-scraper", payload, [], "2099-01-01T00:00:00Z")                  # read recently, nothing new
    RL.require_trigger(True)
    RL.set_trigger("NO_FREE_ROUTE")
    seen = {}
    with pytest.raises(apify.ProviderConfigError):
        _pool(seen).run("clockworks/tiktok-scraper", dict(payload), max_items=3, max_cost_usd=1)
    assert not seen and RL.CALLS[-1]["qskip"] is True and RL.CALLS[-1]["allowed"] is False            # ON arm: skipped before spend, and counted as a search skip
    RL.reset_run()
    RL.set_known([])
    RL.query_note("clockworks/tiktok-scraper", payload, [], "2099-01-01T00:00:00Z")
    monkeypatch.setenv("CONTENTINTEL_PREFETCH", "off")
    RL.require_trigger(True)
    RL.set_trigger("NO_FREE_ROUTE")
    _pool(seen).run("clockworks/tiktok-scraper", dict(payload), max_items=3, max_cost_usd=1)
    assert seen["payload"]["hashtags"] == ["pajamas"] and not RL.CALLS[-1].get("qskip")              # OFF arm: the same search is read
