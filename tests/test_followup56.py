"""FOLLOW-UP 56 (Update 108 / v55): CI isolation, Inspiration whole-run clock, flushed output, disputed claims, call cap, lending between reserves, reddit lane, route ladder, diversity."""
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def test_the_guard_removes_the_run_id_job_and_runner_temp_that_made_four_tests_fail_on_github():
    env = dict(os.environ, GITHUB_RUN_ID="1", GITHUB_JOB="tests", RUNNER_TEMP="/tmp/never-used", GITHUB_STEP_SUMMARY="/tmp/never.md")
    me = Path(__file__).resolve()
    done = subprocess.run([sys.executable, "-m", "pytest", f"{me}::test_inside_a_test_none_of_the_github_run_variables_exist", "-q", "-p", "no:cacheprovider"], env=env, capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout[-500:]


def test_inside_a_test_none_of_the_github_run_variables_exist():
    assert not [n for n in ("GITHUB_RUN_ID", "GITHUB_JOB", "RUNNER_TEMP", "GITHUB_STEP_SUMMARY") if n in os.environ]


def test_the_stage1_and_observatory_tests_pass_with_the_github_variables_set():
    env = dict(os.environ, GITHUB_RUN_ID="77", GITHUB_JOB="tests", RUNNER_TEMP=str(ROOT / "data" / "_nope"), GITHUB_ACTIONS="true")
    done = subprocess.run([sys.executable, "-m", "pytest", "tests/test_stage1_wiring.py", "tests/test_observatory_commands.py", "-q", "-p", "no:cacheprovider", "-x"], env=env, capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout[-800:]


def test_the_inspiration_clock_starts_before_gathering_and_the_scout_and_top_ups_obey_it():
    src = (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")
    start = src.index("def run_inspiration")
    body = src[start:src.index("\ndef ", start + 10)]
    assert body.index("_t0 = time.monotonic()") < body.index("INS.gather(")
    assert "_over = lambda minutes: (time.monotonic() - _t0) > float(minutes) * 60 " in body
    assert 'if _over(cfg.get("find_minutes", 8)):' in body and 'sc["scout_enabled"] and _over(' in body
    assert '"max_minutes": max(1.0, float(cfg.get("max_minutes", 22) or 22) - (time.monotonic() - _t0) / 60)' in body
    from contentintel import inspiration as INS
    assert INS.load_config(str(ROOT / "inspiration.yaml"))["find_minutes"] == 8


def test_every_printed_line_is_written_at_once_so_a_cancelled_run_keeps_its_summary():
    src = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    main = src[src.index("def main(argv=None):"):][:900]
    assert "reconfigure(line_buffering=True)" in main


def test_a_licensed_claim_the_ledger_disputes_is_not_offered_to_the_writer():
    from contentintel import brief as BR
    extras = "APPROVED CANON ...\n\nDO NOT STATE (the claims ledger blocks or disputes these):\n- As seen on Shark Tank (conflicted)\n- Free returns forever (blocked)\n\nMAY STATE AS FACT (verified):\n- (none yet)"
    assert BR.disputed_texts(extras) == ["as seen on shark tank", "free returns forever"]
    assert BR.disputed_texts("") == [] and BR.disputed_texts("DO NOT STATE (x):\n- (none)\n\nMAY STATE AS FACT") == []
    brand = SimpleNamespace(claims=[{"text": "As seen on Shark Tank", "status": "licensed"}, {"text": "Made in Portugal", "status": "approved"}])
    ruleset = SimpleNamespace(rules={})
    text = BR.claim_lines(brand, ruleset, {}, BR.disputed_texts(extras))
    assert "Approved claims you may use word for word: Made in Portugal" in text and "Shark Tank" in text.split("Do NOT use these claims")[1]
    assert "Approved claims you may use word for word: As seen" not in text


def test_one_writer_or_reviser_call_is_capped_but_hook_repair_keeps_the_rest_of_the_budget():
    from contentintel import brief
    seen = {}
    orig = brief._call_within_budget
    brief._call_within_budget = lambda claude, system, user, max_tokens, left: seen.update(left=left) or {"x": 1}
    budget = SimpleNamespace(take=lambda: True, give_back=lambda: None, cap=9, left=9)
    try:
        brief._CLOCK.update({"deadline": time.monotonic() + 2000, "hold": 0, "repair": False, "step": "reviser 1"})
        brief.counted_json(SimpleNamespace(json_task=lambda *a, **k: {}), budget, "s", "u", 10)
        assert brief.MAX_CALL_SECONDS == 420 and seen["left"] <= 420
        brief._CLOCK["repair"] = True
        brief.counted_json(SimpleNamespace(json_task=lambda *a, **k: {}), budget, "s", "u", 10)
        assert seen["left"] > 1500
    finally:
        brief._call_within_budget = orig
        brief._CLOCK.update({"deadline": None, "hold": 0, "repair": False, "step": "writer"})


def test_reddit_runs_beside_the_free_search_only_when_the_owner_asks_for_always():
    from contentintel import apify as AP, voice as V
    assert AP.reddit_lane(str(ROOT / "research.yaml")) == "backup"
    assert not V.reddit_wanted({"reddit": "ok"}) and V.reddit_wanted({"reddit": "unreachable"}) and V.reddit_wanted({"reddit": "ok"}, "always")


# ---- route ladder ----------------------------------------------------------------------------------------------------------------------------------
def test_apify_needs_a_classified_trouble_and_a_target_that_is_still_unknown():
    from contentintel import route_ladder as L
    assert L.apify_allowed(None, [{"id": 1}])[0] is False
    assert L.apify_allowed("CURIOSITY", [{"id": 1}])[0] is False
    ok, line = L.apify_allowed("LOGIN_WALL", [{"id": 1}, {"id": 2}])
    assert ok and "LOGIN_WALL" in line and "2 target(s)" in line
    ok, line = L.apify_allowed("CHALLENGE", [])
    assert not ok and "nothing to fetch, nothing to spend" in line
    assert not L.apify_allowed("CHALLENGE", [{"id": 1}], route_enabled=False)[0]


def test_trouble_is_classified_and_a_429_waits_before_it_counts():
    from contentintel import route_ladder as L
    assert L.classify(status=429, retries_done=1) is None
    assert L.classify(status=429, retries_done=3) == "RATE_LIMITED_AFTER_BACKOFF"
    assert L.classify(status=403) == "CHALLENGE" and L.classify(text="Please log in to continue") == "LOGIN_WALL"
    assert L.classify(status=200, rows=[]) == "EMPTY_UNREADABLE" and L.classify(status=200, rows=[1]) is None
    assert L.classify(session=L.EXPIRED) == "COOKIE_EXPIRED" and L.classify(session=L.RESTING) == "ACCOUNT_RESTING"
    assert L.backoff_seconds(1, retry_after=7) == 7.0 and L.backoff_seconds(1, retry_after=9999) == 120.0
    assert L.backoff_seconds(3, rng=lambda: 1.0) == 8.0 and L.backoff_seconds(3, rng=lambda: 0.0) == 4.0


def test_the_plan_skips_known_targets_drops_walled_cookie_rungs_and_keeps_apify_last_and_only_with_a_trigger():
    from contentintel import route_ladder as L
    targets = [{"id": "a"}, {"id": "b"}, {"id": "b"}, {"id": "c"}]
    plan, line = L.plan(targets, {"a"}, L.HEALTHY)
    assert [f["target"]["id"] for f in plan["fetch"]] == ["b", "c"] and len(plan["skip"]) == 2 and "2 already known" in line          # the stored id and the repeat inside the same list
    assert plan["fetch"][0]["routes"] == ["official", "cookie", "alternate_cookie", "browser", "scrapecreators"]        # no trigger: no Apify
    walled, _ = L.plan(targets, set(), L.WALL, apify_trigger="LOGIN_WALL")
    r = walled["fetch"][0]["routes"]
    assert "cookie" not in r and "alternate_cookie" not in r and r.index("apify") > r.index("browser") and r[-1] == "scrapecreators"


def test_a_walled_session_is_stopped_for_the_rest_of_the_run_and_counts_must_reconcile():
    from contentintel import route_ladder as L
    b = L.Breaker(limit=2)
    assert b.allowed("instagram", "s1") and b.record("instagram", "s1", "CHALLENGE") is False
    assert b.record("instagram", "s1", "LOGIN_WALL") is True and not b.allowed("instagram", "s1") and b.allowed("instagram", "s2")
    assert L.reconcile(10, 6, 2, 1, 1, 3, 2, 1) == []
    assert len(L.reconcile(10, 6, 2, 1, 0, 3, 2, 0)) == 2


# ---- FOLLOW-UP 57: the Tests step's verdict is pytest's exit code and nothing else ---------------------------------------------------------------------
def _run_the_tests_step(tmp_path, pytest_code, pytest_output):
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
    script = next(s["run"] for job in wf["jobs"].values() for s in job["steps"] if s.get("name") == "Tests")
    shim = tmp_path / "bin"
    shim.mkdir(exist_ok=True)
    (shim / "python").write_text(f"#!/bin/bash\ncat <<'EOT'\n{pytest_output}\nEOT\nexit {pytest_code}\n")
    (shim / "python").chmod(0o755)
    summary = tmp_path / "summary.md"
    summary.write_text("")
    env = dict(os.environ, PATH=f"{shim}:{os.environ['PATH']}", GITHUB_STEP_SUMMARY=str(summary))
    done = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True)
    return done.returncode, summary.read_text()


def test_a_green_pytest_with_no_skipped_lines_leaves_the_step_green_with_a_complete_summary(tmp_path):
    code, summary = _run_the_tests_step(tmp_path, 0, "7321 passed, 8 skipped in 715.88s (0:11:55)")
    assert code == 0 and "### Tests: 7321 passed, 8 skipped" in summary and "(exit code 0)" in summary and "Skipped tests, with the reason" in summary


def test_a_red_pytest_gives_the_step_pytests_own_exit_code_and_names_the_failed_tests(tmp_path):
    code, summary = _run_the_tests_step(tmp_path, 1, "FAILED tests/test_x.py::test_y - assert 1 == 2\n1 failed, 5 passed in 1s")
    assert code == 1 and "FAILED TESTS" in summary and "tests/test_x.py::test_y" in summary
    code, summary = _run_the_tests_step(tmp_path, 4, "no tests ran")
    assert code == 4 and "NO RESULT LINE" in summary


def test_pytest_is_given_one_r_option_naming_both_letters():
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "-rfs " in text and "-rs -rf" not in text and "-rf -rs" not in text            # a second -r replaces the first: that is why #1625 listed no skipped test


def test_a_feature_is_never_stopped_while_the_whole_cap_has_items_left():
    """FOLLOW-UP 57: Harish's rule (borrow from the other reserves, do not pause, hard stop only at the total). Over many usage patterns, whenever the cap has an item left and a feature asks, it may read."""
    import itertools
    import random
    from contentintel import apify_gateway as GW
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    assert cfg["lend_fraction"] == 1.0 and cfg["borrow_cap_per_run"] == 1.0
    rng = random.Random(56)
    feats = list(GW.FEATURES)
    for _ in range(400):
        GW.reset_run()
        used = {f: rng.choice([0, 10, 100, 400, 800, 1500, 2500]) for f in feats}
        total_used = sum(used.values())
        if total_used >= 3625:
            continue
        usage = {"months": {"2026-12": {"apify_items": total_used, **{f"apify_feat_{f}_items": v for f, v in used.items()}}}, "lifetime": {}}
        for f, ask in itertools.product(feats, (1, 50, 700)):
            d = GW.preflight(f, ask, usage, "2026-12", "2026-12-10", cfg)
            assert d.allowed > 0 and not d.blocked, (used, f, ask, d.line)
            assert d.allowed <= min(ask, 3625 - total_used)


# ---- FOLLOW-UP 57: the ladder is called where every Apify read passes -----------------------------------------------------------------------------------
class _FakeClient:
    def __init__(self):
        self.calls = 0

    def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
        self.calls += 1
        return [{"id": i} for i in range(min(2, max_items))]


def _pool():
    from contentintel import apify as A
    pool = A.ApifyPool.__new__(A.ApifyPool)
    pool.clients, pool.dropped, pool.events, pool.served, pool.items_read, pool.label = [_FakeClient()], {}, [], {}, 0, "t"
    return pool


def test_every_apify_read_is_judged_by_the_ladder_and_a_curiosity_read_is_refused_before_any_call(monkeypatch):
    monkeypatch.setenv("CONTENTINTEL_ROUTE_REASON", "on")                                  # the ladder's own test: the conftest default (off) is for tests of other things
    from contentintel import route_ladder as L, apify_gateway as GW
    import pytest as _pt
    from contentintel.providers import ProviderConfigError
    L.reset_run()
    GW.set_feature("collect")
    pool = _pool()
    L.set_trigger("LOGIN_WALL")
    assert len(pool.run("actor/a", {}, max_items=5, max_cost_usd=0.5)) == 2
    L.set_trigger("OWNER_BACKEND")
    pool.run("actor/b", {}, max_items=5, max_cost_usd=0.5)
    L.set_trigger("QUALITY_CURIOSITY")
    with _pt.raises(ProviderConfigError, match="not a classified trouble"):
        pool.run("actor/c", {}, max_items=5, max_cost_usd=0.5)
    assert pool.clients[0].calls == 2                                                     # the refused read never reached Apify
    text = "\n".join(L.table_lines())
    assert "collect | actor/a | LOGIN_WALL | 1 | 5 | 2" in text and "actor/c | QUALITY_CURIOSITY (REFUSED)" in text
    with _pt.raises(ProviderConfigError, match="UNCLASSIFIED"):                           # FOLLOW-UP 58: a lane that declares nothing is REFUSED by default (require_route_reason ON)
        pool.run("actor/d", {}, max_items=5, max_cost_usd=0.5)
    assert "1 Apify read(s) came from a lane that declares no reason yet" in "\n".join(L.table_lines())
    L.reset_run()


def test_voice_gives_each_source_its_own_reason_and_reddit_follows_the_free_searchs_failure():
    from contentintel import route_ladder as L
    assert L.voice_reddit_trigger({"reddit": "auth-failed"}, "backup") == "LOGIN_WALL"
    assert L.voice_reddit_trigger({"reddit": "bot-check"}, "backup") == "CHALLENGE"
    assert L.voice_reddit_trigger({"reddit": "rate-limited"}, "backup") == "RATE_LIMITED_AFTER_BACKOFF"
    assert L.voice_reddit_trigger({"reddit": "unreachable"}, "backup") == "EMPTY_UNREADABLE"
    assert L.voice_reddit_trigger({"reddit": "ok"}, "always") == "OWNER_COMPARE"
    src = (ROOT / "contentintel" / "voice.py").read_text(encoding="utf-8")
    assert 'RL.set_trigger(self.reddit_trigger if source == "reddit" else "NO_FREE_ROUTE", persist=True)' in src
    cli = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    assert '"fallback": "ROUTE_FAILED", "apify": "OWNER_BACKEND", "extra": "OWNER_COMPARE"' in cli and 'set_trigger("ACCEPTANCE_PROBE")' in cli and "_RL.table_lines()" in cli


# ---- FOLLOW-UP 57: the ambiguous-duplicate judge is wired ----------------------------------------------------------------------------------------------
class _Pool:
    def __init__(self, answers):
        self.answers, self.exclude_providers, self.last_route, self.seen = list(answers), (), "", []

    def json_task(self, system, user, max_tokens=None):
        provider, out = self.answers.pop(0)
        self.seen.append(self.exclude_providers)
        self.last_route = f"{provider}/m"
        return out


def test_two_different_providers_that_agree_decide_and_a_disagreement_goes_to_a_person():
    from contentintel import dup_judge as DJ
    rep = {}
    pool = _Pool([("a", {"same": True}), ("b", {"same": True}), ("a", {"same": False}), ("b", {"same": True}), ("a", {"same": False}), ("b", None)])
    judge = DJ.make_judge(pool, report=rep)
    item, other = {"mechanism": "x y z w", "hook_line": "h"}, {"mechanism": "x y z w", "hook_line": "g"}
    assert judge(item, other) is True and pool.seen[1] == ("a",)                          # the second opinion excludes the first provider
    assert judge(item, other) is None                                                      # they disagree: a person decides
    assert judge(item, other) is None                                                      # the second gave no usable answer
    assert rep["asked"] == 3 and rep["agreed"] == 1 and rep["disagreed"] == 1 and rep["unanswered"] == 1
    assert "1 decided by two agreeing answers" in DJ.report_line(rep)


def test_the_judge_has_a_call_cap_and_its_own_ranked_lane_and_probe():
    from contentintel import dup_judge as DJ
    from contentintel.ai import ranking
    judge = DJ.make_judge(_Pool([("a", {"same": False}), ("b", {"same": False})] * 20), max_pairs=1, report={})
    assert judge({}, {}) is False and judge({}, {}) is None
    assert DJ.probe_score({"same": True}) == 1.0 and DJ.probe_score({"same": False}) == 0.0 and "duplicate_judge_json" in ranking.JOBS
    assert "duplicate_judge_json:" in (ROOT / "ai_lanes.yaml").read_text(encoding="utf-8")
    from contentintel import services
    assert services.JOB_LANES["duplicate_judge"] == "duplicate_judge_json"
    src = (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")
    assert "reuse=reuse, judge=_judge)" in src and 'for_job("duplicate_judge")' in src


def test_paused_is_not_dead_and_is_never_a_prune_candidate():
    from contentintel.ai import provider_health as PH
    paused = {"ok": False, "class": PH.classify("model paused by provider free limits; comes back in about 20 minutes"), "error": "x"}
    assert paused["class"] == "rate_limited" and PH.state_of(paused) == "paused"
    assert PH.state_of({"ok": False, "class": PH.classify("404 model not found"), "error": ""}) == "dead"
    assert PH.state_of({"ok": False, "class": "timeout"}) == "unusable" and PH.state_of({"ok": True}) == "alive"
    probes = {("p", "a"): paused, ("p", "b"): {"ok": False, "class": "dead"}, ("p", "c"): {"ok": True}}
    answers, cands = PH.split_unlisted("p", ["a", "b", "c", "d"], probes)
    assert answers == ["c"] and cands == ["b"]                                           # paused 'a' is kept, dead 'b' is a candidate, unprobed 'd' is neither
    assert PH.state_counts(probes) == {"alive": 1, "paused": 1, "dead": 1, "unusable": 0}


def test_single_reference_cap_and_labelled_fill_for_empty_brief_fields():
    from contentintel import brief as B
    brief = {"concepts": [{"n": 1}, {"n": 2}, {"n": 3}], "objective": "", "audience": " ", "key_message": "kept line"}
    notes = B.cap_single_reference(brief, [{"id": "IB-1"}], 2)
    assert len(brief["concepts"]) == 2 and "single-reference cap" in notes[0]
    assert B.cap_single_reference({"concepts": [{}, {}, {}]}, [{"id": "a"}, {"id": "b"}], 2) == [] and B.cap_single_reference({"concepts": [{}, {}, {}]}, [{"id": "a"}], 0) == []
    note = B.label_empty_fields(brief, "a holiday gift for mums")
    assert brief["key_message"] == "kept line" and all(brief[f] for f in ("objective", "audience")) and brief["objective"].startswith("[written by the tool")
    assert "objective, audience" in note[0] and B.label_empty_fields(brief, "x") == []


def test_result_first_tee_puts_the_result_block_above_the_full_log_and_never_fails_the_step(tmp_path):
    import subprocess
    summary = tmp_path / "s.md"
    script = ROOT / ".github" / "scripts" / "result-first-tee.sh"
    text = "start\nworking\nSECONDARY_ADDED=3\nnothing odd\nERROR: one brand failed\nend\n"
    r = subprocess.run(["bash", str(script)], input=text, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary)})
    assert r.returncode == 0 and r.stdout == text                                          # the log still streams unchanged
    out = summary.read_text()
    head, _, full = out.partition("----- full log -----")
    assert out.startswith("RESULT (read this first):")
    assert "SECONDARY_ADDED=3" in head and "ERROR: one brand failed" in head and "working" not in head and full.endswith(text)
    empty = subprocess.run(["bash", str(script)], input="", capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary)})
    assert empty.returncode == 0 and "(this step printed nothing)" in summary.read_text()


def test_every_workflow_summary_goes_through_the_result_first_script():
    import re
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        if wf.name in ("tests.yml", "generation.yml", "photo-trial.yml", "video-trial.yml"):          # the Tests step has its own summary; the three trial/generation workflows are outside the package rules (only a person edits them)
            continue
        for line in wf.read_text(encoding="utf-8").splitlines():
            if re.search(r'\|\s*tee -a "\$GITHUB_STEP_SUMMARY"', line):
                assert re.search(r'echo "[^"]*" \| tee -a', line), (wf.name, line.strip()[:120])          # only a one-line message of the step's own may still go straight in


def test_the_gateway_defaults_and_the_shipped_file_both_borrow_without_pausing():
    from contentintel import apify_gateway as G
    assert G.DEFAULTS["lend_fraction"] == 1.0 and G.DEFAULTS["borrow_cap_per_run"] == 1.0
    cfg = G.load_config(str(ROOT / "apify_gateway.yaml"))
    assert cfg["lend_fraction"] == 1.0 and cfg["borrow_cap_per_run"] == 1.0
    cfg_missing = G.load_config(str(ROOT / "no-such-file.yaml"))
    assert cfg_missing["lend_fraction"] == 1.0 and cfg_missing["borrow_cap_per_run"] == 1.0
