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


# ---- diversity -------------------------------------------------------------------------------------------------------------------------------------
def _it(i, score, tags, creator="c", platform="p", lane="A", text=""):
    return {"id": i, "score": score, "tags": tags, "creator": creator, "platform": platform, "lane": lane, "text": text}


def test_mmr_prefers_a_different_mechanism_over_a_slightly_better_copy():
    from contentintel import diversity as D
    items = [_it("a", 0.90, ["nostalgia", "gift"], creator="x1", platform="p1"), _it("b", 0.89, ["nostalgia", "gift"], creator="x2", platform="p2"), _it("c", 0.70, ["humour", "reveal"], creator="x3", platform="p3")]
    chosen, _ = D.select(items, 2)
    assert [i["id"] for i in chosen] == ["a", "c"]
    plain, _ = D.select(items, 2, lam=0.0, bonus=0.0)
    assert [i["id"] for i in plain] == ["a", "b"]                                                            # without the penalty the near-copy wins: the penalty is what changes the set


def test_caps_stop_one_creator_or_platform_from_taking_the_set_and_the_stop_is_said():
    from contentintel import diversity as D
    items = [_it(f"i{n}", 0.9 - n * 0.01, [f"t{n}"], creator="same") for n in range(5)] + [_it("z", 0.5, ["zz"], creator="other")]
    chosen, notes = D.select(items, 4, caps={"creator": 2})
    assert sum(1 for i in chosen if i["creator"] == "same") == 2 and any(i["id"] == "z" for i in chosen)
    only = [_it(f"i{n}", 0.9, [f"t{n}"], creator="same") for n in range(4)]
    chosen, notes = D.select(only, 4, caps={"creator": 2})
    assert len(chosen) == 2 and notes and "over a cap" in notes[0]


def test_the_report_warns_about_a_dominating_theme_but_never_about_the_brands_own_word():
    from contentintel import diversity as D
    chosen = [_it(f"i{n}", 0.8, ["snack", "gift"] if n < 5 else ["x"], creator=f"c{n}", platform=f"p{n % 3}", lane=f"l{n % 3}") for n in range(8)]
    text = "\n".join(D.report(chosen))
    assert "theme 'gift' is in 5 of 8" in text and "theme 'snack'" in text
    own = "\n".join(D.report(chosen, own_words=["snack"]))
    assert "theme 'gift'" in own and "theme 'snack'" not in own
