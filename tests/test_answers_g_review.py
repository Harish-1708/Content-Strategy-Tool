"""Review of the Answers G update (25 Dec 2026): behaviours the update's own tests did not pin.
Found by deliberate breaks that no behaviour test caught:
  N19  a brand's own actor-run cap ("not asked") must not stop the Reddit actors for every later brand (fixed in contentintel/reddit_posts.py),
       and the 'actors were stopped' line is said once per brand, not once per search
  N22  the same rule for an old login CHALLENGE page, and Acceptance really hands the Sessions check's proof to the gate
  N23  Claude's own call is never cut to the free pool's share; a running free route is cut to what is left of it"""
import json
from types import SimpleNamespace

import pytest

import test_answers_g as G
from contentintel import cli
from contentintel import read_gate as RG
from contentintel.ai import router as RT
from contentintel.store import Store


def test_n19_a_brands_own_run_cap_does_not_stop_the_actors_for_the_next_brand(tmp_path):
    pool = G.Pool(lambda p: [])                                                                   # the token actor refuses, the no-login actor answers with nothing, every time
    state = {}
    _new, notes_a = G._brand("duderobe", "DudeRobe", ("robe", "robe gift"), tmp_path, pool, state)
    assert any("not asked" in n and "actor runs" in n for n in notes_a), "this setup must reach the brand's own cap of actor runs"
    assert not state.get("dead"), "one brand using its 3 actor runs is not every actor refusing"
    before = len(pool.calls)
    G._brand("swoveralls", "Swoveralls", ("overalls",), tmp_path, pool, state)
    assert len(pool.calls) > before, "the next brand is still asked"


def test_n19_the_actors_were_stopped_line_is_said_once_per_brand(tmp_path):
    pool = G.Pool(RuntimeError("HTTP 403: not allowed"))
    state = {"dead": True, "dead_why": "duderobe's search 'robe' found every Reddit actor refusing"}
    _new, notes = G._brand("swoveralls", "Swoveralls", ("overalls", "sweat overalls", "overalls gift"), tmp_path, pool, state)
    told = [n for n in notes if "were not asked for this brand" in n]
    assert len(told) == 1 and pool.calls == []


def test_n22_an_old_challenge_page_is_not_tested_either_when_a_newer_capture_was_accepted():
    row = RG.reuse_row("instagram", "reuse", {**G.WALL, "state": RG.CHALLENGE}, G.SITE, "2026-12-24T13:56:00Z", newer_proof="2026-12-24T12:56:00Z")
    assert row["detail"].startswith("skipped: NOT TESTED (not a route failure)")


def test_n22_acceptance_hands_the_sessions_checks_proof_to_the_gate(tmp_path, monkeypatch):
    import test_stage1_wiring as W
    data = tmp_path / "data"
    store = Store(data)
    log = store.read_page_log()
    RG.record(log, "instagram", "2026-11-26T09:38:00Z", by="collect", state=RG.LOGIN_WALL, pages=0, detail="the site showed its login page")
    store.write_page_log(log)
    (data / "_shared").mkdir(parents=True, exist_ok=True)

    def row_with_proof(proved_on):
        (data / "_shared" / "sessions_health.json").write_text(json.dumps({"instagram": {"state": "ACCEPTED", "proved_on": proved_on, "proved_via": "browser"}}), encoding="utf-8")
        return cli._acceptance_context(Args, store, W.REG, "2026-11-26T16:58:00Z").collect_check("instagram", "browser")
    assert row_with_proof("2026-11-26T12:00:00Z")["detail"].startswith("skipped: NOT TESTED"), "a proof newer than the wall means the wall is not this capture's failure"
    assert not row_with_proof("2026-11-26T08:00:00Z")["detail"].startswith("skipped"), "a proof older than the wall changes nothing"


def _run_main_with(RS, monkeypatch, tmp_path, one, *, deadline):
    """Like the duet's _run_main, but with the caller's own `one` (the check) so a test can watch or move the clock while a check runs."""
    import sys
    import time
    from pathlib import Path
    monkeypatch.setattr(RS, "MUTATIONS", [("g-a", "contentintel/a.py", "x", "y", "a"), ("g-b", "contentintel/b.py", "x", "y", "b"), ("g-c", "contentintel/c.py", "x", "y", "c")])
    monkeypatch.setattr(RS, "prepare_copy", lambda dest: Path(dest).mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(RS, "run_tests", lambda *a, **k: (0, "8199 passed"))
    monkeypatch.setattr(RS, "one", one)
    monkeypatch.setattr(RS, "load_catch_map", lambda path=None: {})
    monkeypatch.setattr(RS, "DEADLINE_MINUTES", deadline)
    monkeypatch.setattr(RS, "STARTED", time.monotonic())
    monkeypatch.setenv("SABOTAGE_SLICE_JSON", str(tmp_path / "slice-out" / "slice.json"))
    monkeypatch.setattr(sys, "argv", ["run_sabotage.py"])
    for var in ("SABOTAGE_CHUNK", "SABOTAGE_RESULTS", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(var, raising=False)
    for mod in ("retargets69", "retargets74", "retargets106"):
        monkeypatch.setitem(sys.modules, mod, SimpleNamespace(apply=(lambda ms: (list(ms), [])) if mod == "retargets69" else (lambda ms: list(ms))))
    return RS.main()


class Args:
    brand, brands_dir, research_config, browser_config, debug_dir = "swoveralls", "brands", "research.yaml", "browser.yaml", "debug"


class _Stop(BaseException):
    pass


def _timeout_given_to(pid, stop_in):
    """The timeout Router._try hands the client for provider `pid` when the caller's free-pool time ends `stop_in` seconds from now."""
    import time
    seen = {}

    def complete(route, system, prompt, cap, **kw):
        seen.update(kw)
        raise _Stop()
    fake = SimpleNamespace(
        registry=SimpleNamespace(provider=lambda p: SimpleNamespace(timeout_seconds=300, gateway_platform="x")),
        clients={pid: SimpleNamespace(complete=complete)},
        pacer=SimpleNamespace(acquire=lambda *a, **k: (True, 0), release=lambda *a, **k: None, max_wait=1, fast_wait=1),
        learned_caps={})
    lane = SimpleNamespace(max_tokens=500, timeout_seconds=0, name="brief_revise_json")
    with pytest.raises(_Stop):
        RT.Router._try(fake, lane, {"provider": pid, "model": "m"}, "s", "p", "2026-12-25T06:00:00Z", {"attempts": []}, patient=False, stop_at=time.monotonic() + stop_in)
    return seen.get("timeout")


def test_n23_a_running_free_route_is_cut_to_what_is_left_of_the_free_pools_time():
    cut = _timeout_given_to("cohere", 60)
    assert cut is not None and 50 <= cut <= 60, "300 seconds would let one slow free route use the time kept for Claude"


def test_n23_claudes_own_call_is_never_cut_to_the_free_pools_time():
    got = _timeout_given_to("claude", -1000)
    assert got is None or got > 100, "Claude is the last route: the free pool's share must not cut its call"


# ---- N20: a slice stopped by its time limit is never green, and its counts say so -----------------------------------------------------------------------------------

def test_n20_a_slice_stopped_part_way_exits_red_and_its_interim_counts_say_they_are_not_final(tmp_path, monkeypatch, capsys):
    import time
    RS = G._rs()
    interim = []
    slice_json = tmp_path / "slice-out" / "slice.json"
    monkeypatch.setenv("SABOTAGE_WORKERS", "1")

    def one(m):
        if slice_json.exists():
            interim.append(json.loads(slice_json.read_text(encoding="utf-8")))
        time.sleep(0.3)                                                                              # the time limit (0.03 s) passes while the first check runs
        return (m[0], "CAUGHT", "1 failed", m[4])
    code = _run_main_with(RS, monkeypatch, tmp_path, one, deadline=0.0005)
    assert code == 1, "checks that never started must keep the slice from being green"
    data = json.loads(slice_json.read_text(encoding="utf-8"))
    assert data["tried"] == 1 and data["queued"] == 3 and "NOT STARTED" in capsys.readouterr().out


def test_n20_the_interim_counts_written_after_each_check_are_marked_unfinished(tmp_path, monkeypatch):
    RS = G._rs()
    seen = []
    slice_json = tmp_path / "slice-out" / "slice.json"
    monkeypatch.setenv("SABOTAGE_WORKERS", "1")
    calls = {"n": 0}

    def one(m):
        calls["n"] += 1
        if calls["n"] == 2:
            seen.append(json.loads(slice_json.read_text(encoding="utf-8")))                          # what a job killed right now would leave behind
        return (m[0], "CAUGHT", "1 failed", m[4])
    assert _run_main_with(RS, monkeypatch, tmp_path, one, deadline=300) == 0
    assert seen and seen[0]["finished"] is False and seen[0]["tried"] == 1 and seen[0]["queued"] == 3


def _total_step(tmp_path, main_rows, obs_rows):
    import os
    import subprocess
    import sys
    import yaml
    wf = yaml.safe_load((G.ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))
    step = next(s for s in wf["jobs"]["sabotage-full-total"]["steps"] if s.get("name") == "GRAND TOTAL of the main slices")
    script = step["run"].split("<<'PY'")[1].split("\n", 1)[1].split("\nPY")[0]
    for folder, rows in (("slices", main_rows), ("obs-slices", obs_rows)):
        (tmp_path / folder).mkdir(exist_ok=True)
        for i, row in enumerate(rows):
            (tmp_path / folder / f"s{i}").mkdir(exist_ok=True)
            (tmp_path / folder / f"s{i}" / "slice.json").write_text(json.dumps(row), encoding="utf-8")
    return subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env={**os.environ, "MAIN_RESULT": "failure"}, capture_output=True, text=True, timeout=30)


def test_n20_the_grand_total_is_red_and_says_partial_when_a_main_slice_did_not_finish_even_if_every_count_matches(tmp_path):
    obs = [{"slice": f"{i}/8", "tried": 5, "caught": 5, "started": True} for i in range(8)]
    complete = [{"slice": f"{i}/12", "tried": 4, "caught": 4, "started": True, "queued": 4} for i in range(12)]
    ok = _total_step(tmp_path / "ok", complete, obs) if (tmp_path / "ok").mkdir() is None else None
    assert ok.returncode == 0 and "PARTIAL" not in ok.stdout, ok.stdout
    partial = list(complete)
    partial[3] = {"slice": "3/12", "tried": 2, "caught": 2, "started": True, "queued": 4, "finished": False}
    (tmp_path / "bad").mkdir()
    bad = _total_step(tmp_path / "bad", partial, obs)
    assert bad.returncode == 1 and "MAIN PARTIAL" in bad.stdout and "NOT verified" in bad.stdout, bad.stdout
