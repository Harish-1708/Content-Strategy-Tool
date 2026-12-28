"""Update after Muse's runs of 24 and 25 Dec 2026 (the 'answers G' fixes): each test names the run that showed the problem.

N19  Collect #132: one empty Reddit search for DudeRobe stopped the Reddit actors for the whole run, so Swoveralls made 0 of its 3 calls, with no line saying why.
N20  Tests #1705: every main sabotage slice ran into its 345-minute limit and left no counts (each check could fall back to the whole 8,199-test suite).
N21  Pool retest #14/#15: the measured order put Claude first for 5 jobs, and Brief #72 called Claude first for framing: against the owner rule (free pool first, Claude last).
N22  Acceptance #66: a login wall read with the capture Harish then replaced was reported as a failure, though the Sessions check had ACCEPTED the new capture since.
"""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from conftest import ROOT
from contentintel import acceptance as ACC
from contentintel import read_gate as RG
from contentintel import reddit_posts as RP
from contentintel.ai import lanes as LN
from contentintel.ai import ranking as RK
from contentintel.ai import router as RT
from contentintel.store import Store

NOW = "2026-12-25T06:00:00Z"
POST = lambda i, t, sub="robes": {"record_type": "post", "id": f"t3_{i}", "title": t, "body": "good robe body text", "community": sub, "url": f"https://www.reddit.com/r/{sub}/comments/{i}/x/", "score": 7, "comments_total": 2, "created_at": "2026-12-01T00:00:00Z"}


# ---- N19: one empty search no longer stops the Reddit actors for the next brands ------------------------------------------------------------

class Pool:
    """The token actor refuses (as in Collect #132); the no-login actor answers per query from `answers` (a list of posts, [] for nothing, or an exception)."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def run(self, actor, payload, max_items=0, max_cost_usd=0):
        self.calls.append((actor, dict(payload)))
        if actor == RP.ACTOR:
            raise RuntimeError("HTTP 400: run-failed: the actor said: Invalid input")
        got = self.answers(payload) if callable(self.answers) else self.answers
        if isinstance(got, Exception):
            raise got
        return got


def _query_of(payload):
    return json.dumps(payload)


def _brand(slug, name, queries, tmp_path, pool, state):
    cfg = {"reddit": {"searches": list(queries), "subreddits": []}}
    return RP.collect_brand(SimpleNamespace(slug=slug, name=name), cfg, Store(tmp_path / "d"), NOW, "r1", apify=pool, tokens=("tok",), archive_http=lambda *a, **k: (200, "{}"), actor_state=state)


def test_n19_an_empty_search_leaves_the_actors_on_for_the_next_brand(tmp_path):
    pool = Pool(lambda p: [] if "gift" in _query_of(p) else [POST("a1", "my robe review"), POST("a2", "robe for winter")])
    state = {}
    _new, notes_a = _brand("duderobe", "DudeRobe", ("robe", "robe gift"), tmp_path, pool, state)
    assert not state.get("dead")                                                                   # before the fix: the empty 'robe gift' search set dead for the whole run
    assert any("answered but found no usable post" in n for n in notes_a)
    before = len(pool.calls)
    _new, notes_b = _brand("swoveralls", "Swoveralls", ("overalls",), tmp_path, pool, state)
    assert len(pool.calls) > before                                                                 # Swoveralls is asked (Collect #132: 0 of 3)
    assert not any("left alone for the rest of this run" in n for n in notes_a + notes_b)


def test_n19_actors_that_all_refuse_still_stop_and_the_next_brand_is_told_why(tmp_path):
    pool = Pool(RuntimeError("HTTP 403: the actor is not allowed"))
    state = {}
    _brand("duderobe", "DudeRobe", ("robe",), tmp_path, pool, state)
    assert state.get("dead") and "DudeRobe" not in state.get("dead_why", "") and "duderobe" in state.get("dead_why", "")
    before = len(pool.calls)
    _new, notes_b = _brand("swoveralls", "Swoveralls", ("overalls",), tmp_path, pool, state)
    assert len(pool.calls) == before                                                                # refusals still stop the actors: nothing is spent again
    assert any(n.startswith("swoveralls: the Reddit actors were not asked for this brand: they were stopped earlier in this run (duderobe") for n in notes_b)


# ---- N21: Claude is LAST in every job's order unless its lane leads with Claude --------------------------------------------------------------

def _lane(name, chain, leads=False):
    return LN.Lane(name=name, description="", max_data_class="public", chain=tuple(chain), claude_fallback=True, claude_model="claude-haiku-5-5", claude_leads=leads, output={},
                   forbid=(), review="none", review_sample_every=0, allow_experimental=False, max_tokens=500, min_confidence=0.0, use_pool=False)


def _routes(lane):
    fake = SimpleNamespace(pool=[], _spread=lambda chain, now, lane=None: chain)
    return RT.Router._routes(fake, lane)


def test_n21_a_measured_claude_first_order_is_called_with_claude_last():
    lane = _lane("framing_json", [{"provider": "claude", "model": "claude-haiku-5-5"}, {"provider": "cohere", "model": "command-a"}, {"provider": "groq", "model": "g"}])
    assert [r["provider"] for r in _routes(lane)] == ["cohere", "groq", "claude"]


def test_n21_a_lane_that_leads_with_claude_by_design_keeps_claude_first():
    lane = _lane("brief_generation", [{"provider": "claude", "model": "claude-sonnet-5-5"}, {"provider": "cohere", "model": "command-a"}], leads=True)
    assert [r["provider"] for r in _routes(lane)][0] == "claude"


def test_n21_the_retest_overlay_puts_claude_last_and_says_so(tmp_path):
    ranked = [{"provider": "claude", "model": "claude-haiku-5-5", "passes": 2, "runs": 2, "mean_score": 1.0, "median_ms": 3000, "status": "measured"},
              {"provider": "cohere", "model": "command-a", "passes": 2, "runs": 2, "mean_score": 1.0, "median_ms": 6000, "status": "measured"}]
    path = tmp_path / "ai_rankings.json"
    path.write_text(json.dumps({"measured_at": NOW, "jobs": {"framing_json": {"ranking": ranked, "excluded": []}, "brief_generation": {"ranking": ranked, "excluded": []}}}), encoding="utf-8")
    lanes = {"framing_json": _lane("framing_json", [{"provider": "groq", "model": "g"}]),
             "brief_generation": _lane("brief_generation", [{"provider": "claude", "model": "claude-haiku-5-5"}], leads=True)}
    out, notes = RK.apply_overlay(lanes, path, now=NOW)
    assert [r["provider"] for r in out["framing_json"].chain] == ["cohere", "groq", "claude"]
    assert any("framing_json: the measured order ranked Claude 1 of 3; Claude is kept LAST" in n for n in notes)
    assert out["brief_generation"].chain[0]["provider"] == "claude"                                  # a Claude-led lane (Harish's held decision) is left as it is


def test_n21_the_live_rankings_on_main_put_claude_last_for_every_non_led_lane():
    lanes = LN.load_lanes(ROOT / "ai_lanes.yaml") if hasattr(LN, "load_lanes") else None
    if lanes is None:
        pytest.skip("no lane loader")
    out, _notes = RK.apply_overlay(lanes, ROOT / "data" / "_shared" / "ai_rankings.json", now=NOW)
    for name, lane in out.items():
        if lane.claude_leads:
            continue
        chain = [r["provider"] for r in lane.chain]
        if "claude" in chain:
            assert all(p == "claude" for p in chain[chain.index("claude"):]), (name, chain)


# ---- N22: a login wall older than the session the Sessions check accepted is not a failure ---------------------------------------------------

WALL = {"at": "2026-12-24T12:43:00Z", "by": "acceptance", "state": RG.LOGIN_WALL, "pages": 1, "detail": "instagram: the site showed its login page"}
SITE = {"min_hours_between_runs": 12}


def test_n22_a_wall_from_before_the_new_capture_is_not_tested_not_failed():
    row = RG.reuse_row("instagram", "reuse", WALL, SITE, "2026-12-24T13:56:00Z", newer_proof="2026-12-24T12:56:00Z")
    assert row["detail"].startswith("skipped: NOT TESTED (not a route failure)") and "ACCEPTED the stored session later, at 12:56 UTC" in row["detail"]
    with pytest.raises(ACC.Skipped):
        ACC.row_result(row)


def test_n22_a_wall_after_the_last_proof_or_with_no_proof_is_still_a_failure():
    for proof in ("", "2026-12-24T09:00:00Z"):
        row = RG.reuse_row("instagram", "reuse", WALL, SITE, "2026-12-24T13:56:00Z", newer_proof=proof)
        assert "login wall" in row["detail"] and not row["detail"].startswith("skipped")
        with pytest.raises(Exception) as err:
            ACC.row_result(row)
        assert not isinstance(err.value, ACC.Skipped)


def test_n22_inside_the_gap_the_account_is_still_not_read():
    action, outcome = RG.decide({"last": {"instagram": WALL["at"]}, "outcomes": {"instagram": WALL}}, "instagram", SITE, "2026-12-24T13:56:00Z")
    assert action == "reuse" and outcome == WALL                                                       # the careful-account gap is unchanged


# ---- N20: the main sabotage slices: catch map first, a time limit they stop at, counts written as they go --------------------------------

def _rs():
    sys.path.insert(0, str(ROOT / "tests" / "sabotage"))
    import run_sabotage as RS
    return RS


def test_n20_caught_by_reads_pytests_own_summary_line():
    RS = _rs()
    out = "....F\nFAILED tests/test_store.py::test_x - assert 1 == 2\n1 failed, 4 passed in 2.0s"
    assert RS.caught_by(out) == "tests/test_store.py"
    assert RS.caught_by("assert 'FAILED tests/test_fake.py::t' in text\n1 failed") == ""               # a quoted line inside an assertion is not the summary


def test_n20_the_mapped_file_and_the_files_naming_the_broken_text_run_first(tmp_path):
    RS = _rs()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_alpha.py").write_text("def test_a():\n    assert snapshot_compact_flag\n", encoding="utf-8")
    (tmp_path / "tests" / "test_beta.py").write_text("def test_b():\n    pass\n", encoding="utf-8")
    RS._TEST_TEXTS.clear()
    RS.CATCH_MAP.clear()
    RS.CATCH_MAP["store-x"] = "tests/test_beta.py"
    first = RS.first_tests(tmp_path, "contentintel/zz_unrelated_module.py", "store-x", "if snapshot_compact_flag:")
    assert first[:2] == ["tests/test_beta.py", "tests/test_alpha.py"]
    RS._TEST_TEXTS.clear()
    RS.CATCH_MAP.clear()


def _run_main(RS, monkeypatch, tmp_path, *, deadline, started_ago):
    monkeypatch.setattr(RS, "MUTATIONS", [("g-a", "contentintel/a.py", "x", "y", "a"), ("g-b", "contentintel/b.py", "x", "y", "b"), ("g-c", "contentintel/c.py", "x", "y", "c")])
    monkeypatch.setattr(RS, "prepare_copy", lambda dest: Path(dest).mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(RS, "run_tests", lambda *a, **k: (0, "8199 passed"))
    monkeypatch.setattr(RS, "one", lambda m: (RS.LAST_OUTPUT.__setitem__(m[0], f"tests/test_{m[0][-1]}.py") or (m[0], "CAUGHT", "1 failed", m[4])))
    monkeypatch.setattr(RS, "load_catch_map", lambda path=None: {})
    monkeypatch.setattr(RS, "DEADLINE_MINUTES", deadline)
    monkeypatch.setattr(RS, "STARTED", time.monotonic() - started_ago)
    monkeypatch.setenv("SABOTAGE_SLICE_JSON", str(tmp_path / "slice-out" / "slice.json"))
    monkeypatch.setattr(sys, "argv", ["run_sabotage.py"])
    monkeypatch.delenv("SABOTAGE_CHUNK", raising=False)
    monkeypatch.delenv("SABOTAGE_RESULTS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    for mod in ("retargets69", "retargets74", "retargets106"):
        monkeypatch.setitem(sys.modules, mod, SimpleNamespace(apply=(lambda ms: (list(ms), [])) if mod == "retargets69" else (lambda ms: list(ms))))
    return RS.main()


def test_n20_a_slice_with_time_left_writes_its_counts_and_catch_map(tmp_path, monkeypatch):
    RS = _rs()
    assert _run_main(RS, monkeypatch, tmp_path, deadline=300, started_ago=0) == 0
    data = json.loads((tmp_path / "slice-out" / "slice.json").read_text(encoding="utf-8"))
    assert data["tried"] == 3 and data["caught"] == 3 and data["queued"] == 3 and data.get("finished", True) is True
    assert json.loads((tmp_path / "slice-out" / "catch_map.json").read_text(encoding="utf-8")) == {"g-a": "tests/test_a.py", "g-b": "tests/test_b.py", "g-c": "tests/test_c.py"}


def test_n20_a_slice_past_its_time_limit_starts_nothing_and_says_so(tmp_path, monkeypatch, capsys):
    RS = _rs()
    assert _run_main(RS, monkeypatch, tmp_path, deadline=1, started_ago=120) == 1
    data = json.loads((tmp_path / "slice-out" / "slice.json").read_text(encoding="utf-8"))
    assert data["tried"] == 0 and data["started"] is False and data["queued"] == 3
    assert "the time limit of 1 minutes passed before any check started" in capsys.readouterr().out


def test_n20_the_workflows_set_the_time_limit_keep_the_catch_map_and_merge_after_a_timed_out_full_run():
    tests_wf = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
    main = tests_wf["jobs"]["sabotage-full-main"]
    step = next(s for s in main["steps"] if str(s.get("name", "")).startswith("Sabotage check, the main checks"))
    assert 0 < int(step["env"]["SABOTAGE_DEADLINE_MINUTES"]) <= int(main["timeout-minutes"]) - 40          # room for the setup and a check still running
    keep = next(s for s in main["steps"] if str(s.get("name", "")).startswith("Keep this slice's counts"))
    assert keep["with"]["path"].strip().startswith("slice-out/") and not keep["with"]["path"].strip().endswith(".json")
    total = json.dumps(tests_wf["jobs"]["sabotage-full-total"])
    assert "MAIN PARTIAL" in total and "partial" in total
    cm = (ROOT / ".github" / "workflows" / "sabotage-catch-map.yml").read_text(encoding="utf-8")
    assert "github.event.workflow_run.conclusion == 'cancelled' && github.event.workflow_run.event == 'workflow_dispatch'" in cm
    assert "Merge the main slices' catch maps" in cm and "sabotage-slice-*" in cm


# ---- N23: the brief writer keeps time for Claude, the last route (Brief #72/#73 ran out while Claude was still writing) ----------------------

def test_n23_past_the_free_pools_share_no_free_route_starts_and_claude_is_still_asked():
    tried = []
    fake = SimpleNamespace(
        lanes={"brief_revise_json": SimpleNamespace(max_data_class="internal", needs=("text",))},
        _routes=lambda lane, now: [{"provider": "cohere", "model": "c"}, {"provider": "groq", "model": "g"}, {"provider": "claude", "model": "claude-sonnet-5-5"}],
        _eligible=lambda lane, route, data_class, now, est_in=0: (True, ""),
        _try=lambda lane, route, system, prompt, now, base, patient=True, stop_at=None: (tried.append(route["provider"]) or ({"ok": 1}, SimpleNamespace(text="{}"))) if route["provider"] == "claude" else tried.append(route["provider"]),
        _finish=lambda lane, route, result, data_class, item_ids, now, base: {**base, "status": "ok", "route": route})
    res = RT.Router.run(fake, "brief_revise_json", data_class="internal", instructions="write", now=NOW, stop_at=time.monotonic() - 1)
    assert tried == ["claude"] and res["route"]["provider"] == "claude"
    assert [s["provider"] for s in res["skipped"]] == ["cohere", "groq"] and all("time for the free pool is used" in s["reason"] for s in res["skipped"])


def test_n23_with_time_left_the_free_routes_are_asked_first_as_before():
    tried = []
    fake = SimpleNamespace(
        lanes={"brief_revise_json": SimpleNamespace(max_data_class="internal", needs=("text",))},
        _routes=lambda lane, now: [{"provider": "cohere", "model": "c"}, {"provider": "claude", "model": "claude-sonnet-5-5"}],
        _eligible=lambda lane, route, data_class, now, est_in=0: (True, ""),
        _try=lambda lane, route, system, prompt, now, base, patient=True, stop_at=None: tried.append((route["provider"], stop_at)) or ({"ok": 1}, SimpleNamespace(text="{}")),
        _finish=lambda lane, route, result, data_class, item_ids, now, base: {**base, "status": "ok", "route": route})
    stop = time.monotonic() + 300
    res = RT.Router.run(fake, "brief_revise_json", data_class="internal", instructions="write", now=NOW, stop_at=stop)
    assert tried == [("cohere", stop)] and res["route"]["provider"] == "cohere"


def test_n23_the_brief_writer_gives_the_free_pool_at_most_its_share_and_clears_it_after(monkeypatch):
    from contentintel import brief as BR
    seen = {}

    class Routed:
        allow_claude, last_route, pool_stop_at = True, "", None

        def json_task(self, system, user, max_tokens=None):
            seen["left"] = self.pool_stop_at - time.monotonic()
            self.last_route = "cohere/c"
            return {"ok": 1}
    routed = Routed()
    budget = SimpleNamespace(take=lambda: True, give_back=lambda: None, cap=600)
    monkeypatch.setattr(BR, "time_left", lambda: 1000.0)
    monkeypatch.setitem(BR._CLOCK, "step", "writer")
    monkeypatch.setitem(BR._CLOCK, "repair", False)
    monkeypatch.setitem(BR._CLOCK, "hold", 0)
    assert BR.counted_json(routed, budget, "s", "u", 100) == {"ok": 1}
    assert BR.MAX_CALL_SECONDS - BR.CLAUDE_RESERVE_SECONDS - 5 < seen["left"] <= BR.MAX_CALL_SECONDS - BR.CLAUDE_RESERVE_SECONDS     # the call's time minus what is kept for Claude (ANSWERS H5: 540 s, 300 kept)
    assert routed.pool_stop_at is None                                                                 # only that one call is limited


def test_n23_the_routed_client_passes_the_stop_time_to_the_gateway_only_when_set():
    from contentintel import services as SV
    asked = []
    stack = (SimpleNamespace(lanes={"brief_revise_json": 1}, run=lambda lane, **kw: asked.append(kw) or {"status": "ok", "output": {"a": 1}, "route": {"provider": "cohere", "model": "c"}}),)
    client = SV.RoutedClaude(SimpleNamespace(model="claude-x"), "brief", lambda: stack, lambda: NOW)
    client._stack = stack
    client.json_task("s", "u", lane="brief_revise_json")
    client.pool_stop_at = 123.0
    client.json_task("s", "u", lane="brief_revise_json")
    assert "stop_at" not in asked[0] and asked[1]["stop_at"] == 123.0
