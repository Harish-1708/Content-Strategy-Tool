"""Follow-up 72 (v69): behaviour tests. SYNTHETIC data only. Workflow scripts are EXECUTED, not pattern-matched."""
import json
import re
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _wf(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _step_run(wf, job, startswith):
    return next(s["run"] for s in wf["jobs"][job]["steps"] if str(s.get("name", "")).startswith(startswith))


# ---- item 19: the catch map ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def _merge_script():
    run = _step_run(_wf("sabotage-catch-map.yml"), "merge", "Merge the slice maps")
    return run.split("python - <<'PY' 2>&1 | bash .github/scripts/result-first-tee.sh\n", 1)[1].rsplit("\nPY", 1)[0]


def _dedent(t):
    lines = t.split("\n")
    pad = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
    return "\n".join(l[pad:] for l in lines)


def _run_merge(tmp_path, slice_ids):
    work = tmp_path / "w"
    (work / ".github" / "workflows").mkdir(parents=True)
    (work / "tests" / "sabotage").mkdir(parents=True)
    shutil.copy(ROOT / ".github" / "workflows" / "tests.yml", work / ".github" / "workflows" / "tests.yml")
    for i in slice_ids:
        d = work / "obs-slices" / f"sabotage-obs-slice-{i}"
        d.mkdir(parents=True)
        (d / "catch_map.json").write_text(json.dumps({f"bug-{i}": "tests/test_x.py"}), encoding="utf-8")
    script = tmp_path / "merge.py"
    script.write_text(_dedent(_merge_script()), encoding="utf-8")
    r = subprocess.run(["python", str(script)], cwd=work, capture_output=True, text=True, env={**os.environ, "RUN_ID": "9", "RUN_NUM": "7", "NOTE": "a test"})
    return r.stdout + r.stderr, (work / "catchmap-state.txt").read_text()


def test_the_expected_slice_count_is_the_8_of_the_uploading_job_not_the_length_of_a_matrix_string(tmp_path):
    out, state = _run_merge(tmp_path, [0, 1, 2, 3, 4, 5, 6])                              # slice 7 of 8 is missing
    assert "missing slice(s): 8/8" in out and "7 of 8" in out and state == "partial"
    assert "of 51" not in out


def test_a_full_slice_set_is_merged_and_is_not_yet_a_pass(tmp_path):
    out, state = _run_merge(tmp_path, list(range(8)))
    assert state == "merged" and "CATCH MAP MERGE: merged 8 of 8" in out and "VERDICT: PASSED" not in out      # PASSED comes only from the save step


def _final_step():
    return _step_run(_wf("sabotage-catch-map.yml"), "merge", "Save the data and give the verdict")


def _repo(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True, capture_output=True)
    git = lambda *a: subprocess.run(["git", "-C", str(work), *a], check=True, capture_output=True)
    git("config", "user.name", "t")
    git("config", "user.email", "t@x")
    (work / "tests" / "sabotage").mkdir(parents=True)
    (work / "tests" / "sabotage" / "catch_map.json").write_text("{}")
    (work / ".github").mkdir()
    os.symlink(ROOT / ".github" / "scripts", work / ".github" / "scripts")
    git("add", "-A")
    git("commit", "-qm", "base")
    git("push", "-q", "origin", "HEAD:main")
    git("branch", "--set-upstream-to=origin/main")
    return work


def _run_final(work, state, change=False, break_push=False):
    (work / "catchmap-state.txt").write_text(state)
    if change:
        (work / "tests" / "sabotage" / "catch_map.json").write_text(json.dumps({"a": "b"}))
    if break_push:
        subprocess.run(["git", "-C", str(work), "remote", "set-url", "origin", "/nonexistent/none.git"], check=True)
    script = work / "final.sh"
    script.write_text(_final_step())
    r = subprocess.run(["bash", str(script)], cwd=work, capture_output=True, text=True, env={**os.environ, "SAVE_TRIES": "1", "SAVE_WAIT": "0"})
    return r.returncode, r.stdout + r.stderr


def test_merged_and_saved_passes_only_after_the_remote_has_the_commit(tmp_path):
    work = _repo(tmp_path)
    rc, out = _run_final(work, "merged", change=True)
    assert rc == 0 and "VERDICT: PASSED (merged and saved: save commit" in out
    assert subprocess.run(["git", "-C", str(work), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() == subprocess.run(["git", "-C", str(work), "ls-remote", "origin", "HEAD"], capture_output=True, text=True).stdout[:40]


def test_a_save_that_cannot_reach_the_remote_is_failed_and_the_exit_status_says_so(tmp_path):
    work = _repo(tmp_path)
    rc, out = _run_final(work, "merged", change=True, break_push=True)
    assert rc == 1 and "VERDICT: FAILED" in out and "PASSED" not in out


@pytest.mark.parametrize("state", ["noop", "partial", "download_failed", "none"])
def test_noop_partial_download_failure_and_a_missing_state_exit_non_zero_through_the_pipeline(tmp_path, state):
    work = _repo(tmp_path)
    rc, out = _run_final(work, state)
    assert rc == 1 and "PASSED" not in out


def test_an_identical_merge_is_passed_only_when_the_saved_files_equal_the_remote_head(tmp_path):
    (tmp_path / "b").mkdir()
    work = _repo(tmp_path)
    rc, out = _run_final(work, "identical")
    assert rc == 0 and "identical merge, and the saved files equal the remote head: verified" in out
    work2 = _repo(tmp_path / "b")
    rc2, out2 = _run_final(work2, "identical", change=True, break_push=True)                           # the files differ from the remote and the save cannot be verified
    assert rc2 == 1 and "PASSED" not in out2


# ---- item 6: the route ladder / CappedApify -----------------------------------------------------------------------------------------------------------------------------------------
def _pool():
    from contentintel.apify import CappedApify

    class Inner:
        seen = []

        def run(self, actor, payload, max_items=None, **kw):
            self.seen.append(max_items)
            return [{}] * min(3, max_items)

    inner = Inner()
    return inner, CappedApify(inner, used=0, cap=1200, feature="voice")


def test_max_items_zero_never_reaches_the_actor_and_spends_nothing():
    from contentintel.providers import ProviderConfigError
    inner, pool = _pool()
    with pytest.raises(ProviderConfigError):
        pool.run("a", {}, max_items=0, max_cost_usd=1.0)
    assert inner.seen == [] and pool._spent == 0


def test_a_read_that_declares_no_limit_is_refused_instead_of_taking_the_whole_remaining_cap():
    from contentintel.providers import ProviderConfigError
    inner, pool = _pool()
    for kw in ({"max_cost_usd": 1.0}, {"max_items": 5}, {}):
        with pytest.raises(ProviderConfigError):
            pool.run("a", {}, **kw)
    assert inner.seen == []
    assert len(pool.run("a", {}, max_items=5, max_cost_usd=0.5)) == 3 and inner.seen == [5]            # a declared read still works and is bounded by what it declared


def test_routes_tried_belong_to_one_read_and_cache_is_shown_only_when_the_bank_really_held_a_target():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.set_trigger("LOGIN_WALL")
    RL.note_route("cookie")
    RL.judge_call("voice", "actor/one", 5)
    RL.set_trigger("LOGIN_WALL")
    RL.judge_call("voice", "actor/two", 5)                                                   # a second read: the cookie ask of the first must not leak onto it
    assert RL.CALLS[0]["tried"] == ["cookie"] and RL.CALLS[1]["tried"] == []
    RL.KNOWN.add("x")                                                                          # a cache that exists is not a cache that was used
    RL.set_trigger("LOGIN_WALL")
    RL.judge_call("voice", "actor/three", 5)
    assert RL.CALLS[2]["tried"] == []
    RL.reset_run()


def test_the_ladder_refuses_a_zero_read_before_judging_it(monkeypatch):
    from contentintel import apify as AP, route_ladder as RL
    from contentintel.providers import ProviderConfigError
    RL.reset_run()
    called = []
    with pytest.raises(ProviderConfigError):
        AP._ladder_run(lambda a, p, **k: called.append(1) or [], "a/b", {}, 0, 1.0)
    assert called == [] and RL.CALLS == []


# ---- item 4: the brand guard ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def _brand_flags(apply_v, move_v):
    run = _step_run(_wf("brand-fix.yml"), "fix", "Fix the wrong-brand data")
    body = run.replace("${{ inputs.apply_approved }}", apply_v).replace("${{ inputs.move_rows }}", move_v)
    lines = [l for l in body.splitlines() if l.strip().startswith(("if [", "if [ "))]
    script = "\n".join(lines) + '\necho "FLAGS=[$flag]"\n'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout
    return re.search(r"FLAGS=\[(.*)\]", out).group(1).split()


def test_the_scheduled_run_and_the_default_button_never_ask_for_the_row_move_only_the_owner_does():
    assert "--fix" not in _brand_flags("", "")                                         # the daily schedule has no inputs at all
    assert "--fix" not in _brand_flags("true", "false")                                # the button's defaults
    assert "--fix" in _brand_flags("true", "true")                                     # moving rows is the owner's explicit tick
    assert "--apply-approved" in _brand_flags("", "")                                  # approved proposals are still applied (the owner approved them)


def test_the_default_monitor_run_changes_no_stored_row_and_keeps_the_structured_counts(tmp_path):
    from contentintel import brand_guard as BG
    import tests.test_followup43 as T43
    d, brands = T43._wb_world(tmp_path)
    files = sorted(p for p in d.rglob("*.json"))
    before = {str(p): p.read_text() for p in files if "proposal" not in p.name and "wrong_brand" not in p.name}
    r = BG.run(str(d), str(brands), fix_it=False, apply=False, write=True)
    assert r["found"] > 0 and r["quarantined"] == 0 and set(r) >= {"brands", "files", "found", "quarantined", "applied", "pending", "lines", "findings"}
    assert all(Path(p).read_text() == t for p, t in before.items())
    assert BG.main([str(d), str(brands)]) == 1 and all(Path(p).read_text() == t for p, t in before.items())


# ---- item 1: Voice ------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _reader():
    from contentintel import session_reader as R
    rd = R.CookieReader.__new__(R.CookieReader)
    rd.platforms = ("tiktok", "instagram")
    rd.pages = {"tiktok": 0, "instagram": 0}
    rd.stopped, rd.announced, rd.outcome, rd.outcome_for = {}, set(), {}, {}
    rd.summary = {p: {"asked": 0, "read": 0, "posts": 0, "trouble": {}} for p in rd.platforms}
    return rd


def test_a_brands_cookie_summary_counts_only_its_own_asks_not_the_runs_running_total():
    rd = _reader()
    rd.begin_brand(3)
    rd._note_outcome("tiktok", "", posts=4)
    rd._note_outcome("tiktok", "LOGIN_WALL")
    first = rd.summary_lines()
    rd.begin_brand(2)
    rd._note_outcome("tiktok", "", posts=1)
    second = rd.summary_lines()
    assert "tried FIRST for 2 ask(s); 1 read posts (4 post(s)" in first[0] and "LOGIN_WALL x1" in first[0]
    assert "tried FIRST for 1 ask(s); 1 read posts (1 post(s)" in second[0] and "LOGIN_WALL" not in second[0]       # the first brand's wall is not reprinted under the second


def test_the_session_page_load_of_one_brand_is_bounded_so_the_brands_still_to_come_keep_their_share(monkeypatch):
    from contentintel import session_reader as R
    rd = _reader()
    monkeypatch.setattr(R, "MAX_PAGES_PER_PLATFORM", 3)
    monkeypatch.setattr(rd, "_gate", R.CookieReader._gate.__get__(rd), raising=False)
    rd.begin_brand(3)                                                                         # 3 brands share 3 pages: one page each
    assert rd._brand_cap == {"tiktok": 1, "instagram": 1}
    rd.pages["tiktok"] = 1
    rd.begin_brand(2)
    assert rd._brand_cap["tiktok"] == 1                                                       # the 2 pages left are split between the 2 brands still to come
    rd.pages["tiktok"] = 2
    rd.begin_brand(1)
    assert rd._brand_cap["tiktok"] == 1 and rd._start["tiktok"] == 2
    rd.pages["tiktok"] = 3
    rd.begin_brand(1)
    assert rd._brand_cap["tiktok"] == 0


def _discover_with_failed_reddit(tmp_path, monkeypatch, capsys, held):
    from contentintel import voice as VOICE, route_ladder as RL
    import tests.test_followup71 as T71
    monkeypatch.setattr(VOICE, "gather", lambda *a, **k: ([], {"reddit": "auth-failed"}, "builtin"))
    monkeypatch.setattr(VOICE, "archive_discover", lambda *a, **k: ([], "the archive had nothing"))
    monkeypatch.setattr(VOICE, "reddit_held", lambda: held)
    seen = []

    def fake_actor(seeds, pool, tokens, **k):
        seen.append(RL._CTX["trigger"])
        return [], "asked"
    monkeypatch.setattr(VOICE, "actor_discover", fake_actor)
    monkeypatch.setattr("contentintel.apify.build_apify", lambda env: object())
    monkeypatch.setattr("contentintel.apify.capped", lambda *a, **k: object())
    monkeypatch.setattr("contentintel.apify.settle_items", lambda *a, **k: "")
    T71._voice_run(tmp_path, monkeypatch, capsys, "--mode", "discover", "--topic", "sweatpant overalls")
    return seen


def test_the_discover_reddit_actor_is_asked_with_a_reason_after_the_free_routes_and_never_through_the_owners_hold(tmp_path, monkeypatch, capsys):
    seen = _discover_with_failed_reddit(tmp_path, monkeypatch, capsys, held=False)
    assert seen == ["LOGIN_WALL"]                                                              # the lane declared why: the engine's own Reddit read was walled and the free archive had nothing
    seen2 = _discover_with_failed_reddit(tmp_path / "b", monkeypatch, capsys, held=True)
    assert seen2 == []                                                                         # the owner's hold on Reddit through Apify is honoured in discover too


# ---- item 5: the Collect reconcile --------------------------------------------------------------------------------------------------------------------------------------------------------
def _collect121(tmp_path):
    """The shape of Collect #121 (SYNTHETIC numbers): primary took in 1 and kept 0; the AI way took in 0 after a 25-minute timeout; a browser route failed twice."""
    from contentintel import two_way as TW
    line = TW.keep_from()
    d = tmp_path / "b1" / "ideabank"
    d.mkdir(parents=True)
    (d / "items.json").write_text(json.dumps({"items": {"0": {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line - 5, "state": "new"}}}), encoding="utf-8")
    sh = tmp_path / "_shared"
    sh.mkdir()
    (sh / "collector_health.json").write_text(json.dumps({"routes": {"browser/tiktok": {"history": [{"at": "2026-12-20T01:10:00Z", "ok": False, "code": "LOGIN_WALL"}] * 2}}}), encoding="utf-8")
    (sh / "secondary_intake_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T03:00:00Z", "refs": 9, "counts": {"already": 1, "not_adapted": 2, "below_resonance": 1, "same_mechanism": 0, "added": 0, "max_new_cut": 5}}}), encoding="utf-8")
    (sh / "inspiration.json").write_text(json.dumps({"items": [{"id": "a", "found_at": "2026-12-20T10:00:00Z"}, {"id": "old", "found_at": "2026-11-01T10:00:00Z"}, {"id": "b", "marketing": {"score": 70}, "found_at": "2026-12-20T10:00:00Z"}], "pending": [{"ref": {"id": "c"}}] * 3, "set_aside": [{"reason": "not judged: the clock", "at": "2026-12-20T11:00:00Z"}, {"reason": "resonance below"}]}), encoding="utf-8")
    TW.rollup(str(tmp_path), ["b1"], "2026-12-20T00:00:00Z")
    return TW


def test_the_remainder_is_a_real_check_and_a_step_that_reports_more_than_was_saved_is_called_a_mismatch(tmp_path):
    TW = _collect121(tmp_path)
    (tmp_path / "_shared" / "intake_gate_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T03:00:00Z", "counts": {"read": 1, "new": 1}}}), encoding="utf-8")
    ok = "\n".join(TW.reconcile_lines(TW.PRIMARY, 1, 0, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "the intake stored 1 at its source against 1 saved row(s)" in ok and "MISMATCH" not in ok and "below the keep line (50) 1" in ok
    bad = "\n".join(TW.reconcile_lines(TW.PRIMARY, 3, 0, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "the step reported 3 taken in but the intake stored 1 at its source (difference 2) !! MISMATCH" in bad


def test_an_unmeasured_call_says_not_measured_instead_of_inventing_taken_minus_kept(tmp_path):
    from contentintel import two_way as TW
    TW.TRANSITIONS.clear()
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 7, 2, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "below the keep line NOT MEASURED" in out and "below the keep line 5" not in out and "kept 2" in out


def test_the_ai_way_names_browser_cap_reserve_and_max_new_causes_and_the_health_line_is_printed_once(tmp_path):
    TW = _collect121(tmp_path)
    prim = "\n".join(TW.zero_cause_lines(TW.PRIMARY, 1, 0, "success", [], [], str(tmp_path), "2026-12-20T00:00:00Z"))
    ai = "\n".join(TW.zero_cause_lines(TW.SECONDARY, 0, 0, "cancelled", [], [], str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "browser, session or cookie failures this run 2" in ai and "over the max-new-per-run limit 5" in ai and "not adapted for the brand 2" in ai and "resonance below the line 1" in ai
    assert "1 item(s) found this run awaiting judgment (+1 older), 3 kept on mechanism but cut by the clock" in ai and "1 set aside this run as never judged" in ai
    assert "SOURCE FAILURES" in prim and "SOURCE FAILURES" not in ai                          # one run-wide fact, printed once


def test_the_scout_intake_counts_the_references_the_max_new_limit_stopped_it_from_examining():
    from contentintel import ai_secondary as AS
    refs = [{"id": str(i), "marketing": {"score": 90 - i}, "adapted": {"b1": {"hook": "h", "script": "s"}}} for i in range(6)]
    bank = {"next": 1, "items": {}}
    _new, c = AS.intake(bank, refs, "b1", "2026-12-20T03:00:00Z", max_new=2)
    assert c["added"] <= 2 and c["max_new_cut"] == 6 - (c["added"] + c["already"] + c["not_adapted"] + c["below_resonance"] + c["same_mechanism"] + c["reuse_capped"])


# ---- item 7: the duplicate judge ----------------------------------------------------------------------------------------------------------------------------------------------------------
import tests.test_ideabank as _IBT  # noqa: E402
store, seeded, scored, getter, _S, _NOW = _IBT.store, _IBT.seeded, _IBT.scored, _IBT.getter, _IBT.S, _IBT.NOW      # the ideabank fixtures, reused here


def _embedding_verdict(monkeypatch, sim=0.95):
    from contentintel import dupgate as DG
    real = DG.Gate.classify

    def fake(self, item):
        base = real(self, item)
        if base.kind == "new" and self.items:
            return DG.Verdict("near", "same meaning (embedding)", next(iter(self.items)), sim)
        return base
    monkeypatch.setattr(DG.Gate, "classify", fake)


def _web(judge):
    from contentintel import ideabank as IB
    bank = {"next": 1, "items": {}}
    sk = {}
    IB.intake_web(bank, {"s1": {"title": "alpha winter overalls guide", "url": "https://a.example/1", "snippet": "alpha one", "domain": "a.example"}}, _S, _NOW, None, None, (), sk)
    IB.intake_web(bank, {"s2": {"title": "a very different page about boots", "url": "https://b.example/2", "snippet": "boots two", "domain": "b.example"}}, _S, _NOW, None, None, (), sk, judge=judge)
    return bank, sk


def test_an_embedding_match_of_0_93_or_more_is_judged_never_rejected_on_the_score_alone(monkeypatch):
    _embedding_verdict(monkeypatch, 0.97)
    bank, sk = _web(None)                                                                      # no judge answered: stored and labelled, NOT rejected
    assert len(bank["items"]) == 2 and sk["gate"]["unjudged_embedding"] == 1 and sk["gate"]["ambiguous"] == 1
    asked = []
    bank, sk = _web(lambda a, b: asked.append(1) or True)                                      # the judge said the same creative: a duplicate
    assert asked == [1] and len(bank["items"]) == 1 and sk["gate"]["near"] == 1
    bank, sk = _web(lambda a, b: False)                                                         # the judge said different: a variation, kept
    assert len(bank["items"]) == 2 and sk["gate"]["variation"] == 1
    bank, sk = _web(lambda a, b: (_ for _ in ()).throw(RuntimeError("down")))
    assert len(bank["items"]) == 2 and sk["gate"]["unjudged_embedding"] == 1


def test_the_collected_intake_applies_the_same_rule_to_an_embedding_match(monkeypatch):
    from dataclasses import replace
    from contentintel import ideabank as IB
    from tests.test_ideabank import record, row
    bank = {"next": 1, "items": {}}
    mk = lambda i, t: record([row("instagram", i, handle="u" + i, title="post " + i, text=t, url=f"https://www.instagram.com/p/{i}/", media_url=f"https://cdn.example/{i}.jpg", likes=10)])
    IB.intake_collected(bank, [mk("AAA", "winter overalls with a sherpa lining for cold mornings outside")], replace(_S, max_new_per_run=60), _NOW)
    _embedding_verdict(monkeypatch, 0.96)
    sk = {}
    IB.intake_collected(bank, [mk("BBB", "completely other words about a nap in a hammock by the sea shore")], replace(_S, max_new_per_run=60), _NOW, skipped=sk)
    assert len(bank["items"]) == 2 and sk["gate"]["unjudged_embedding"] == 1


def test_the_picture_layer_line_is_printed_with_zeros_and_the_reason_when_no_picture_was_saved(store, swov):
    seeded(store)
    claude = scored(("IB-0001", 80, "a"), ("IB-0002", 80, "b"))
    from contentintel import ideabank as IB
    _new, lines = IB.run_ideabank(swov, store, settings=_S, now=_NOW, claude=claude, drive=None, get=getter(), budget=IB.ClaudeBudget(store, _NOW, 10))
    pic = [l for l in lines if str(l).startswith("picture hash (duplicate layer 3, live)")]
    assert len(pic) == 1 and "0 picture(s) hashed" in pic[0] and "0 dropped as the same creative" in pic[0] and "no Drive folder is set up" in pic[0]


# ---- item 8: per-actor yield ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_reset_run_does_not_erase_provenance_and_a_later_process_loads_it_from_its_own_data_folder(tmp_path, store, swov):
    from contentintel import route_ladder as RL, ideabank as IB
    from tests.test_ideabank import NOW as N
    data = tmp_path / "other_data"                                                              # NOT the default data folder
    RL.note_items("clockworks/tiktok-scraper", [{"id": "AAA", "webVideoUrl": "https://www.instagram.com/p/AAA/"}])
    RL.reset_run()
    assert RL.actor_for({"url": "https://www.instagram.com/p/AAA/"}) == "clockworks/tiktok-scraper"                       # a run's start does not erase it
    RL.CALLS.append({"feature": "collect", "actor": "clockworks/tiktok-scraper", "trigger": "NO_FREE_ROUTE", "allowed": True, "asked": 1, "got": 1})
    assert RL.persist(str(data), N) == 1                                                       # the Collect process saves the map
    __import__("conftest").reset_provenance()                                                                      # ... and the Idea Bank is another process: a blank memory
    assert RL.actor_for({"url": "https://www.instagram.com/p/AAA/"}) == ""
    from tests.test_ideabank import Store
    st = Store(data)
    _new, lines = IB.run_ideabank(swov, st, settings=_S, now=N, claude=None, drive=None, get=getter())
    assert any("provenance: 2 item(s) are known by the Apify actor" in l for l in lines), lines
    assert RL.actor_for({"url": "https://www.instagram.com/p/AAA/"}) == "clockworks/tiktok-scraper"


def test_an_ai_scout_item_is_stamped_with_its_own_source_and_never_with_a_collector_actor_that_read_the_same_address():
    from contentintel import route_ladder as RL, ai_secondary as AS
    RL.note_items("clockworks/tiktok-scraper", [{"url": "https://www.tiktok.com/@x/video/1"}])
    ref = {"id": "r1", "title": "t", "url": "https://www.tiktok.com/@x/video/1", "source": "src", "mechanism": {"fit": 0.8, "hook": "h", "why": "w", "structure": "s", "format": "f", "emotion": "e", "occasions": "o"},
           "marketing": {"score": 0.8}, "adapted": {"b1": {"hook": "x", "concept": "c", "cta": "", "moments": "m"}}}
    item = AS.build_item(ref, "b1", "IB-0001", "2026-12-20T03:00:00Z", 50)
    assert item is not None and item["source_actor"] == "ai-scout"


def test_a_paid_actor_with_no_attributable_item_is_not_recorded_as_a_measured_zero(tmp_path, monkeypatch):
    from contentintel import two_way as TW, yield_ledger as YL
    monkeypatch.setattr(YL, "_path", lambda: tmp_path / "yield.json")
    line = TW.keep_from()
    d = tmp_path / "b1" / "ideabank"
    d.mkdir(parents=True)
    (d / "items.json").write_text(json.dumps({"items": {"0": {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line + 9, "state": "kept", "source_actor": "other/actor"}}}), encoding="utf-8")
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "apify_runs.json").write_text(json.dumps([{"at": "2026-12-20T01:00:00Z", "feature": "collect", "actor": "clockworks/tiktok-scraper", "allowed": True, "asked": 20, "read": 20, "reason": "NO_FREE_ROUTE", "usd": 0.1}]), encoding="utf-8")
    __import__("conftest").reset_provenance()
    TW.rollup(str(tmp_path), ["b1"], "2026-12-20T00:00:00Z")
    totals = {TW.PRIMARY: [1, 1], TW.SECONDARY: [0, 0]}
    out = "\n".join(TW.method_accounting(str(tmp_path), totals, "2026-12-20T00:00:00Z", env={}))
    assert "actor yield (NOT recorded): clockworks/tiktok-scraper" in out and "false MEASURED zero" in out
    assert YL.stats("collect/clockworks/tiktok-scraper")["runs"] == 0                          # the throttle was not taught a zero


def test_a_whole_method_that_paid_for_items_and_took_none_in_is_recorded_as_a_zero_and_the_real_cost_is_used(tmp_path, monkeypatch):
    from contentintel import two_way as TW, yield_ledger as YL
    monkeypatch.setattr(YL, "_path", lambda: tmp_path / "yield.json")
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "apify_runs.json").write_text(json.dumps([{"at": "2026-12-20T01:00:00Z", "feature": "collect", "actor": "a/b", "allowed": True, "asked": 30, "read": 30, "reason": "NO_FREE_ROUTE", "usd": 0.42, "usd_real": True}]), encoding="utf-8")
    __import__("conftest").reset_provenance()
    out = "\n".join(TW.method_accounting(str(tmp_path), {TW.PRIMARY: [0, 0], TW.SECONDARY: [0, 0]}, "2026-12-20T00:00:00Z", env={}))
    st = YL.stats(f"method/{TW.PRIMARY}")
    assert st["runs"] == 1 and st["asked"] == 30 and st["kept"] == 0
    assert "about $0.420 (1 of 1 read(s) priced by Apify's own reported run cost" in out


def test_the_apify_run_cost_reported_by_apify_is_kept_for_the_route_table_and_persisted(tmp_path):
    from contentintel import apify as AP, route_ladder as RL
    RL.reset_run()
    RL.set_trigger("LOGIN_WALL")
    RL.require_trigger(True)

    class Fake(AP.Apify):
        def __init__(self):
            pass
    f = Fake()
    f.base, f.label = "https://x", "k"
    f._call = lambda *a, **k: [{"id": "1", "url": "https://www.instagram.com/p/Z/"}]
    f._auth = lambda: {}
    AP._REAL.update({"usd": None, "runs": 0, "missing": 0})                                       # FOLLOW-UP 73 item 8: costs are ADDED within one read, so a test starts the read blank
    f._fetch_dataset({"id": "r", "defaultDatasetId": "d", "usageTotalUsd": 0.0731}, max_items=3)
    assert AP._REAL["usd"] == 0.0731
    RL.judge_call("collect", "a/b", 3)
    RL.note_real_usd(AP._REAL["usd"])
    RL.note_result(3)
    assert RL.persist(str(tmp_path), "2026-12-20T01:00:00Z") == 1
    row = json.loads((tmp_path / "_shared" / "apify_runs.json").read_text())[0]
    assert row["usd"] == 0.0731 and row["usd_real"] is True


# ---- item 10: the inspiration checkpoint and the resumed run ----------------------------------------------------------------------------------------------------------------------
def _ins_world(monkeypatch, refs_pending, previous_extra=None, checkpoints=None):
    from contentintel import inspiration as INS
    state = {"late": False}
    monkeypatch.setattr(INS.time, "monotonic", lambda: 100000.0 if state["late"] else 0.0)
    monkeypatch.setattr(INS, "BATCH", 1)

    class Client:
        def json_task(self, *a, **k):
            return {}

    def marks(client, batch, aud):
        state["late"] = True                                                                       # the clock passes after the first marketing batch
        return {rid: {"score": 0.9, "resonance": 0.9, "originality": 0.9, "trend": None, "verdict": "use", "v": INS.MARKETING_VERSION} for rid, _m, _r in batch}
    monkeypatch.setattr(INS, "judge_many", marks)
    monkeypatch.setattr(INS, "adapt", lambda client, mech, ref, b: ({"hook": "x"}, ""))
    cfg = dict(INS.load_config(str(ROOT / "inspiration.yaml")))
    cfg["parallel_judges"] = 1
    mech = {"fit": 0.9, "why": "w", "hook": "h", "format": "f", "structure": "s", "emotion": "e", "occasions": "o"}
    pend = [{"ref": {"id": f"r{i}", "source": "archive", "title": "t", "text": "x", "url": f"u{i}"}, "mech": mech} for i in range(refs_pending)]
    previous = {"pending": pend, **(previous_extra or {})}
    return INS, cfg, Client(), previous


def test_a_marketing_time_cut_carries_the_unjudged_kept_references_and_the_resumed_accounting_holds(monkeypatch):
    INS, cfg, client, previous = _ins_world(monkeypatch, 4)
    saved = []
    record, lines = INS.run(cfg, client, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=previous, checkpoint=lambda items, aside, progress=None: saved.append(progress))
    ids = {q["ref"]["id"] for q in record["pending"]}
    assert ids == {"r0", "r1", "r2", "r3"}                                                      # none dropped: the cut ones are carried with the rest
    acc = next(l for l in lines if l.startswith("inspiration: accounting:"))
    assert "0 judged on mechanism + 4 resumed from an earlier run's pending list" in acc and "MISMATCH" not in acc
    assert "cut by the time limit (kept on mechanism and carried to the next run)" in acc and "4 cut by the time limit" in acc      # the identity names the cut term, with the count
    assert any(p and {q["ref"]["id"] for q in p["pending"]} >= {"r1", "r2", "r3"} for p in saved)      # and the CHECKPOINT carried them too, not only the final save


def test_the_checkpoint_after_a_marketing_group_counts_that_groups_marks_at_once(monkeypatch):
    INS, cfg, client, previous = _ins_world(monkeypatch, 3)
    saved = []
    INS.run(cfg, client, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=previous, checkpoint=lambda items, aside, progress=None: saved.append(dict(progress or {})))
    first = next(p for p in saved if p)
    assert first["marketing_kept"] >= 1                                                         # the first group was judged before the clock ran out: its keep is in the first marketing checkpoint


def test_unusable_pending_entries_are_named_and_the_carry_limit_is_stated_not_silent(monkeypatch):
    INS, cfg, client, previous = _ins_world(monkeypatch, 2)
    previous["pending"] += [{"ref": {"id": "bad"}, "mech": {}}, "junk", {"ref": {"id": "bad2"}, "mech": {"fit": "high"}}]
    _rec, lines = INS.run(cfg, client, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=previous)
    assert any("3 of the 5 pending reference(s) saved by an earlier run were not usable" in l for l in lines)
    monkeypatch.setattr(INS, "PENDING_CAP", 1)
    INS2, cfg2, client2, prev2 = _ins_world(monkeypatch, 3)
    monkeypatch.setattr(INS2, "PENDING_CAP", 1)
    rec2, lines2 = INS2.run(cfg2, client2, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=prev2)
    assert len(rec2["pending"]) == 1 and any("beyond the carry limit of 1 are NOT carried" in l for l in lines2)


# ---- item 12: the story refresh retry ----------------------------------------------------------------------------------------------------------------------------------------------------
def _retry_file(r):
    return Path(r.path).parent / "refresh_retry.json"


def test_an_empty_fetch_is_retried_and_never_marked_read(tmp_path):
    from test_stage2 import AT, NAME, reg, search_for, Claude
    from contentintel import story_refresh as SR
    r = reg(tmp_path)
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/e"]), get=lambda u: "", claude=Claude([]), now=AT, max_queries=1)
    assert "https://news.example/e" not in r.refresh_seen() and rep["retry_failed"] == 1
    assert json.loads(_retry_file(r).read_text())["https://news.example/e"]["reason"] == "the fetch returned an empty page"


def test_an_incomplete_conflict_answer_leaves_the_page_unread_and_on_the_retry_list(tmp_path):
    from test_stage2 import AT, NAME, PAGE, QUOTE, seeded, search_for, Claude
    from contentintel import story_refresh as SR
    r = seeded(tmp_path)

    class Partial(Claude):
        def json_task(self, system, user, max_tokens=None):
            if "Pairs of statements" in system:
                return {"relations": []}                                                          # answers, but leaves every pair out
            return super().json_task(system, user, max_tokens)
    facts = [{"fact": "Swoveralls sold $230,000 of overalls in its first year.", "quote": QUOTE, "category": "figure"}]
    before = len(r.state()["claims"])
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/p"]), get=lambda u: PAGE, claude=Partial(facts), now=AT, max_queries=1)
    assert rep.get("compare_failed", 0) >= 1 and "https://news.example/p" not in r.refresh_seen() and len(r.state()["claims"]) == before
    assert "https://news.example/p" in json.loads(_retry_file(r).read_text())


def test_the_retry_list_has_a_backoff_an_attempt_cap_and_an_expiry():
    from contentintel import story_refresh as SR
    now = "2026-12-20T12:00:00Z"
    retry = {"https://a.example/waiting": {"attempts": 1, "last": "2026-12-20T10:00:00Z", "reason": "x"},          # failed 2 h ago, waits 6 h after its 2nd failure only; after the 1st the wait is 0
             "https://a.example/second": {"attempts": 2, "last": "2026-12-20T10:00:00Z", "reason": "x"},           # 2 failures: waits 6 h, 2 h passed
             "https://a.example/ready": {"attempts": 2, "last": "2026-12-20T04:00:00Z", "reason": "x"},            # 8 h passed
             "https://a.example/capped": {"attempts": 4, "last": "2026-12-20T04:00:00Z", "reason": "x"},
             "https://a.example/old": {"attempts": 2, "last": "2026-10-01T04:00:00Z", "reason": "x"}}
    due, waiting, expired, exhausted = SR.retry_due(retry, now)
    assert sorted(due) == ["https://a.example/ready", "https://a.example/waiting"]
    assert [u for u, _h in waiting] == ["https://a.example/second"] and expired == ["https://a.example/old"] and exhausted == ["https://a.example/capped"]


def test_a_capped_page_is_given_up_and_marked_read_and_an_expired_one_is_dropped_on_the_next_refresh(tmp_path):
    from test_stage2 import AT, NAME, reg, search_for, Claude
    from contentintel import story_refresh as SR
    r = reg(tmp_path)
    _retry_file(r).parent.mkdir(parents=True, exist_ok=True)
    _retry_file(r).write_text(json.dumps({"https://news.example/c": {"attempts": 4, "last": AT, "reason": "x"}, "https://news.example/o": {"attempts": 2, "last": "2020-01-01T00:00:00Z", "reason": "x"}}), encoding="utf-8")
    rep = SR.run(r, NAME, [], search=search_for([]), get=lambda u: "", claude=Claude([]), now=AT, max_queries=1)
    assert "https://news.example/c" in r.refresh_seen() and any("given up after 4 failed attempts" in n for n in rep["notes"])
    assert json.loads(_retry_file(r).read_text()) == {}


def test_the_retry_list_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    from test_stage2 import AT, reg
    from contentintel import story_refresh as SR
    r = reg(tmp_path)
    SR._retry_save(r, {"https://x.example/1": {"attempts": 1, "last": AT, "reason": "r"}})
    good = _retry_file(r).read_text()
    real = Path.replace

    def boom(self, target):
        raise OSError("cut")
    monkeypatch.setattr(Path, "replace", boom)
    SR._retry_save(r, {"https://x.example/2": {"attempts": 1, "last": AT, "reason": "r"}})                 # the move fails: the earlier file is intact
    monkeypatch.setattr(Path, "replace", real)
    assert _retry_file(r).read_text() == good


# ---- item 13: queue-watch (the scripts and the step are EXECUTED with a fake gh) -----------------------------------------------------------------------------------------------------
def _fake_gh(tmp_path, answers, fail=()):
    """A `gh` that answers by endpoint (each answer is what the --jq filter would print, one string per PAGE) and fails the endpoints named in `fail`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (tmp_path / "answers.json").write_text(json.dumps({"answers": answers, "fail": list(fail)}), encoding="utf-8")
    script = bin_dir / "gh"
    script.write_text('''#!/usr/bin/env python3
import json, sys, os
cfg = json.load(open(os.environ["FAKE_GH"]))
args = sys.argv[1:]
ep = args[1] if args and args[0] == "api" else " ".join(args)
paginate = "--paginate" in args
for bad in cfg["fail"]:
    if bad in ep:
        sys.stderr.write("HTTP 502 simulated")
        sys.exit(1)
jq = args[args.index("--jq") + 1] if "--jq" in args else ""
for key, pages in cfg["answers"].items():
    base, _, sub = key.partition("@")
    if base in ep and (not sub or sub in jq):
        pages = pages if isinstance(pages, list) else [pages]
        for page in (pages if paginate else pages[:1]):
            if page:
                print(page)
        sys.exit(0)
sys.exit(0)
''', encoding="utf-8")
    script.chmod(0o755)
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH": str(tmp_path / "answers.json"), "RUNNER_TEMP": str(tmp_path / "rt")}


def _bash(script, cwd, env):
    return subprocess.run(["bash", "-c", script], cwd=cwd, capture_output=True, text=True, env={**os.environ, **env})


def test_qapi_counts_a_failed_call_and_never_fails_the_caller_and_passes_output_through(tmp_path):
    env = _fake_gh(tmp_path, {"runs?status=queued": ["1\tA", "2\tB"]}, fail=["status=bad"])
    out = _bash('. .github/scripts/qapi.sh; qapi repos/x/actions/runs?status=queued --paginate --jq x; echo "rc=$?"; qapi repos/x/actions/runs?status=bad; echo "rc=$?"; echo "fails=$(api_failures)"; cat "$RUNNER_TEMP/qw/apifail.txt"', ROOT, env)
    assert "1\tA\n2\tB\nrc=0" in out.stdout and "rc=0\nfails=1" in out.stdout and "failed (exit 1)" in out.stdout and "HTTP 502" in out.stdout


def test_group_of_resolves_each_workflows_real_group_and_says_when_a_part_is_not_visible(tmp_path):
    out = _bash('. .github/scripts/group-of.sh; echo "A=$(group_of .github/workflows/brand-fix.yml schedule)"; echo "B=$(group_of .github/workflows/queue-watch.yml schedule)"; g="$(group_of .github/workflows/tests.yml push main)"; echo "C=$g"; echo "E1=$(group_exact catalogue-data)"; echo "E2=$(group_exact "$g")"', ROOT, {})
    lines = dict(l.split("=", 1) for l in out.stdout.splitlines() if "=" in l)
    assert lines["A"] == "catalogue-data" and lines["B"] == "none" and lines["E1"] == "yes"
    assert lines["C"].startswith("tests-") and "<sabotage-or-plain>" in lines["C"] and lines["E2"] == "no"        # the sabotage/plain part of the Tests group is not visible through the API


def _stall_step():
    return _step_run(_wf("queue-watch.yml"), "watch", "Name what every waiting run is waiting for")


def _run_stall(tmp_path, answers, fail=(), limit="20"):
    env = _fake_gh(tmp_path, answers, fail)
    (tmp_path / "rt").mkdir(exist_ok=True)
    work = tmp_path / "w"
    work.mkdir()
    os.symlink(ROOT / ".github", work / ".github")
    (work / "step.sh").write_text(_stall_step())
    r = _bash("bash step.sh", work, {**env, "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "REPO": "o/r", "GH_TOKEN": "x", "RUNNER_LIMIT": limit})
    return r, (tmp_path / "summary.md").read_text() if (tmp_path / "summary.md").exists() else ""


OLD = "2020-01-01T00:00:00Z"                                                                  # queued long ago: past the 20-minute normal wait


def test_a_lock_holder_is_named_before_runner_capacity_is_blamed(tmp_path):
    answers = {"runs?status=in_progress@.id": ["101"], "runs?status=in_progress": ["Collect\t5\tschedule\tmain"], "runs?status=queued": [f"9\tBrand fix\t3\tschedule\t{OLD}\tmain"], "/jobs": ["30"]}          # 30 jobs in progress: over the limit of 20
    r, _s = _run_stall(tmp_path, answers)
    assert "VERDICT: HOLDER FOUND: it waits behind Collect #5 (schedule)" in r.stdout and "RUNNER CAPACITY" not in r.stdout and r.returncode == 0


def test_capacity_is_named_only_when_no_holder_exists_and_the_runs_in_every_waiting_status_are_listed(tmp_path):
    answers = {"runs?status=in_progress@.id": ["101"], "runs?status=in_progress": ["Tests\t5\tpush\tmain"], "runs?status=queued": [f"9\tBrand fix\t3\tschedule\t{OLD}\tmain"], "runs?status=waiting": [f"8\tCollect\t4\tworkflow_dispatch\t{OLD}\tmain"],
               "runs?status=pending": [f"7\tAcceptance\t2\tworkflow_dispatch\t{OLD}\tmain"], "/jobs": ["30"]}
    r, _s = _run_stall(tmp_path, answers)
    for name in ("Brand fix #3", "Collect #4", "Acceptance #2"):
        assert f"STALLED: {name}" in r.stdout
    assert "RUNNER CAPACITY" in r.stdout


def test_pages_beyond_the_first_are_read_and_job_counts_are_summed_across_pages(tmp_path):
    answers = {"runs?status=in_progress@.id": ["101", "102"], "runs?status=in_progress": ["Tests\t5\tpush\tmain", "Collect\t6\tschedule\tmain"], "/jobs": ["12", "9"]}
    r, _s = _run_stall(tmp_path, answers)
    assert "runner load: 42 job(s) in progress across 2 run(s)" in r.stdout                 # 2 runs x (12 + 9 over two pages): every page is read and summed


def test_a_queue_that_could_not_be_read_in_full_makes_the_step_fail_and_says_partly(tmp_path):
    answers = {"runs?status=in_progress@.id": ["101"], "runs?status=in_progress": ["Tests\t5\tpush\tmain"], "/jobs": ["3"]}
    r, summary = _run_stall(tmp_path, answers, fail=["status=queued"])
    assert r.returncode == 1 and "Queue could not be read in full" in r.stdout
    assert "RESULT: PARTLY, NOT the expected result: the queue could not be read in full" in summary or "RESULT: PARTLY" in r.stdout


# ---- item 15: result-first (the guard and the summaries are EXECUTED) ---------------------------------------------------------------------------------------------------------------
def _all_jobs():
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(f.read_text(encoding="utf-8"))
        for jn, j in wf["jobs"].items():
            yield f.name, jn, j


def _is_guard(step):
    return str(step.get("name", "")).startswith("Result guard")


def test_every_job_pipes_a_summary_through_the_result_first_tee_or_the_summary_file_apart_from_its_guard():
    bare = []
    for f, jn, j in _all_jobs():
        runs = [s.get("run", "") for s in j.get("steps", []) if not _is_guard(s)]
        if not any("result-first-tee" in r or "GITHUB_STEP_SUMMARY" in r for r in runs):
            bare.append(f"{f}:{jn}")
    assert bare == []


def test_the_five_jobs_that_never_piped_a_summary_and_the_batch3_main_step_now_do():
    tests = _wf("tests.yml")["jobs"]
    for job, marker, keep in (("sabotage-plan", "GITHUB_STEP_SUMMARY", ""), ("sabotage-updated", "result-first-tee", "PIPESTATUS[0]"), ("sabotage-full-observatory", "result-first-tee", "PIPESTATUS[0]"), ("sabotage-full-main", "result-first-tee", "PIPESTATUS[0]")):
        assert any(marker in s.get("run", "") and keep in s.get("run", "") for s in tests[job]["steps"]), job            # written to the summary AND the step's own exit code kept
    run_it = _step_run(_wf("batch3-tools.yml"), "batch3", "Run it")
    assert "| tee /tmp/batch3.log | bash .github/scripts/result-first-tee.sh" in run_it and 'status=${PIPESTATUS[0]}' in run_it
    assert any("result-first-tee" in s.get("run", "") for s in _wf("collect.yml")["jobs"]["guard"]["steps"])


def _run_guard(tmp_path, wf, job, job_status, steps):
    guard = next(s for s in _wf(wf)["jobs"][job]["steps"] if _is_guard(s))
    summary = tmp_path / "summary.md"
    summary.write_text("")
    r = subprocess.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": job_status, "STEPS_JSON": json.dumps(steps), "GITHUB_STEP_SUMMARY": str(summary)})
    return r, summary.read_text()


def test_the_guard_names_a_continue_on_error_failure_even_when_the_job_shows_success(tmp_path):
    steps = {"coe_collect": {"outcome": "failure", "conclusion": "success"}, "fine": {"outcome": "success", "conclusion": "success"}, "skipped": {"outcome": "skipped", "conclusion": "skipped"}}
    r, summary = _run_guard(tmp_path, "collect.yml", "collect", "success", steps)
    assert "RESULT PARTLY: step 'coe_collect' ended failure but is allowed to continue" in summary and "fine" not in summary and "skipped" not in summary and r.returncode == 1          # FOLLOW-UP 73 item 15: PARTLY is RED
    r2, clean = _run_guard(tmp_path, "collect.yml", "collect", "success", {"a": {"outcome": "success", "conclusion": "success"}})
    assert clean.strip() == "" and r2.returncode == 0                                          # nothing wrong, nothing printed, green
    r3, failed = _run_guard(tmp_path, "collect.yml", "collect", "failure", {})
    assert "RESULT: job collect ended failure, NOT the expected result" in failed


def test_every_continue_on_error_step_has_an_id_so_the_guard_can_see_it():
    missing = [f"{f}:{jn}:{s.get('name')}" for f, jn, j in _all_jobs() for s in j.get("steps", []) if s.get("continue-on-error") is True and not s.get("id")]
    assert missing == []


def _verdict(needs):
    r = subprocess.run(["python3", str(ROOT / ".github" / "scripts" / "needs-verdict.py")], capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}, "WORKFLOW_FILE": str(ROOT / ".github" / "workflows" / "ai-gateway.yml"), "NEEDS_JSON": json.dumps({k: {"result": v} for k, v in needs.items()})})          # FOLLOW-UP 76: on GitHub the runner sets GITHUB_WORKFLOW_REF to the Tests workflow, whose jobs are not these made-up ones. AUDIT-FIX W02: no GITHUB_* value of the runner reaches the script, and the job graph is read from ai-gateway.yml (live needs mock), so the blame is really narrowed, on GitHub and locally alike
    return r.returncode, r.stdout


def test_a_job_skipped_because_an_earlier_job_failed_is_named_and_a_skip_by_design_is_not():
    rc, out = _verdict({"guard": "success", "collect": "skipped"})
    assert rc == 0 and "RESULT" not in out                                                       # the weekly guard said no: skipped on purpose
    rc, out = _verdict({"mock": "failure", "live": "skipped"})
    assert rc == 1 and "RESULT: job mock ended failure" in out and "RESULT: job live was SKIPPED because job mock ended failure" in out
    rc, out = _verdict({"a": "cancelled", "b": "success"})
    assert rc == 1 and "job a ended cancelled" in out


def test_the_closing_job_waits_for_every_other_job_whatever_they_did():
    for wf, jobs in (("tests.yml", {"test", "sabotage-plan", "sabotage-updated", "sabotage-full-observatory", "sabotage-full-main", "sabotage-full-total"}), ("collect.yml", {"guard", "collect"}), ("ai-gateway.yml", {"mock", "live"})):
        j = _wf(wf)["jobs"]
        assert set(j["verdict"]["needs"]) == jobs == set(j) - {"verdict"} and j["verdict"]["if"].replace(" ", "") == "${{always()}}"


def test_the_sabotage_plan_step_keeps_its_exit_code_through_the_summary_pipe(tmp_path):
    run = _step_run(_wf("tests.yml"), "sabotage-plan", "Which slices to run")
    out_file = tmp_path / "out.txt"
    summary = tmp_path / "s.md"
    r = subprocess.run(["bash", "-c", run], capture_output=True, text=True, env={**os.environ, "CHUNKS": "99/12", "GITHUB_OUTPUT": str(out_file), "GITHUB_STEP_SUMMARY": str(summary)})
    assert r.returncode == 1 and "not a slice of the 12" in summary.read_text()
    ok = subprocess.run(["bash", "-c", run], capture_output=True, text=True, env={**os.environ, "CHUNKS": "1/12,2/12", "GITHUB_OUTPUT": str(out_file), "GITHUB_STEP_SUMMARY": str(summary)})
    assert ok.returncode == 0 and 'chunks=["1/12", "2/12"]' in out_file.read_text()


# ---- items 16 and 18: the wiring audit (qualified names, pinned allow-list, expiry, stale, untraced, real writers) --------------------------------------------------------------------
def _mini_pkg(tmp_path, monkeypatch, files, test_src=""):
    from contentintel import wiring_audit as WA
    pkg, tests = tmp_path / "contentintel", tmp_path / "tests"
    pkg.mkdir()
    tests.mkdir()
    (pkg / "__init__.py").write_text("")
    for n, src in files.items():
        (pkg / n).write_text(src)
    (tests / "test_x.py").write_text(test_src)
    monkeypatch.setattr(WA, "ROOT", tmp_path)
    monkeypatch.setattr(WA, "PKG", pkg)
    for c in (WA._CACHE, WA._AST, WA._GRAPH):
        c.clear()
    (tmp_path / "wiring_allow.txt").write_text("main  # the entry module of this tiny package\nwriter  # entry\n")
    return WA


@pytest.fixture(autouse=True)
def _wiring_caches_clean():
    from contentintel import wiring_audit as WA
    for c in (WA._CACHE, WA._AST, WA._GRAPH):
        c.clear()
    yield
    for c in (WA._CACHE, WA._AST, WA._GRAPH):
        c.clear()


def test_two_modules_with_a_function_of_the_same_name_no_longer_cover_for_each_other(tmp_path, monkeypatch):
    WA = _mini_pkg(tmp_path, monkeypatch, {
        "a.py": "def clean():\n    return 1\n",
        "b.py": "def clean():\n    return 2\n",
        "main.py": "from .b import clean\n\n\ndef main():\n    return clean()\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("a", "clean") in dead and ("b", "clean") not in dead          # the bare-name count said NEITHER was dead


def test_a_function_that_only_calls_itself_is_dead_and_a_caller_in_the_same_module_makes_it_used(tmp_path, monkeypatch):
    WA = _mini_pkg(tmp_path, monkeypatch, {
        "a.py": "def loop(n):\n    return loop(n - 1) if n else 0\n\n\ndef helper():\n    return 1\n\n\ndef top():\n    return helper()\n",
        "main.py": "from .a import top\n\n\ndef main():\n    return top()\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("a", "loop") in dead and ("a", "helper") not in dead and ("a", "top") not in dead


def test_the_allow_list_is_pinned_and_every_entry_has_an_owner_and_an_unexpired_date():
    from contentintel import wiring_audit as WA
    entries = WA._function_entries()
    assert len(entries) == 11, sorted(entries)                                      # ANSWERS K FINAL (31 Dec 2026): 33 -> 11, the 22 allow-listed definitions nothing live called were deleted (owner-approved; 3 more deleted were not listed: two hung from write_private, one from services.unregister_purpose). ANSWERS K (31 Dec 2026): 36 -> 33, ai.smoke.run_smoke, safety.host_matches and canon.is_medical_disclosure are wired to live paths. ANSWERS I13 (29 Dec 2026): 42 -> 36, the 6 functions nothing used were deleted with their entries. FOLLOW-UP 74: 43 -> 42 (observatory.social_profiles.build_reader is wired: commands.py calls it through SP, a name bound to two modules in one file that the audit used to read as one). FOLLOW-UP 73: 39 -> 38 -> 43: 38 because apify_gateway.reset_run is now WIRED (RL.reset_run calls it at every production run start, item 9), so its test-hook entry went stale and was removed; AND 5 pending entries were added for definitions the stricter detection newly found dead (owner decision pending); a new allowed definition is a decision: change this number on purpose
    assert all(o and e for o, e in entries.values())
    assert WA.allow_list_problems(WA.dead_functions(), today="2026-12-20") == []
    assert {"gate.GateResult.codes", "safety.load_json_file", "ai.data_class.highest"} <= set(entries) and not {"canon.is_medical_disclosure", "safety.host_matches", "ai.smoke.run_smoke", "route_ladder.reset_provenance", "story_refresh.compare"} & set(entries)


def test_an_expired_a_stale_and_an_ownerless_allow_entry_each_fail_the_audit(tmp_path, monkeypatch, capsys):
    WA = _mini_pkg(tmp_path, monkeypatch, {"a.py": "def dead():\n    return 1\n", "main.py": "def main():\n    return 1\n"})
    (tmp_path / "wiring_allow.txt").write_text(
        "main\na\n"
        "function: a.dead  # nothing calls it (owner: Harish, decision: delete) [expires: 2020-01-01]\n"
        "function: a.gone  # was deleted (owner: Harish) [expires: 2099-01-01]\n"
        "function: a.noowner  # nothing [expires: 2099-01-01]\n")
    dead = WA.dead_functions()
    probs = "\n".join(WA.allow_list_problems(dead, today="2026-12-20"))
    assert "a.dead: its allow-list entry EXPIRED on 2020-01-01" in probs
    assert "a.gone: STALE allow-list entry" in probs and "a.noowner: no owner" in probs
    rc = WA.main()
    out = capsys.readouterr().out
    assert rc == 1 and "RESULT: FAILED" in out and "problem(s) with the allow-list itself" in out


def test_a_valid_allow_entry_gives_partly_with_the_true_count_and_never_passed(tmp_path, monkeypatch, capsys):
    WA = _mini_pkg(tmp_path, monkeypatch, {"a.py": "def dead():\n    return 1\n", "main.py": "def main():\n    return 1\n"})
    (tmp_path / "wiring_allow.txt").write_text("main\na\nfunction: a.dead  # nothing calls it (owner: Harish, decision: delete) [expires: 2099-01-01]\n")
    assert WA.main() == 0
    out = capsys.readouterr().out
    assert "RESULT: PARTLY" in out and "1 owner-allowed definition(s) (0 test-only, 1 unused)" in out and "PASSED" not in out


def test_a_file_name_a_module_only_reads_does_not_make_it_the_writer(tmp_path, monkeypatch):
    WA = _mini_pkg(tmp_path, monkeypatch, {
        "writer.py": "import json\n\nFILE = 'made.json'\n\n\ndef save(d, p):\n    (p / FILE).write_text(json.dumps(d))\n",
        "reader.py": "import json\n\n\ndef load(p):\n    return json.loads((p / 'made.json').read_text())\n",
        "inline.py": "def keep(p):\n    open(p / 'kept.jsonl', 'a').write('x')\n",
        "main.py": "from . import writer, reader, inline\n\n\ndef main(p):\n    writer.save({}, p)\n    reader.load(p)\n    inline.keep(p)\n"})          # FOLLOW-UP 74 item 18: only a write in a function something live CALLS makes a claim
    assert WA._derived_trace_names("writer") == {"made.json"}
    assert WA._derived_trace_names("reader") == set()                               # the old rule listed it as a writer too
    assert WA._derived_trace_names("inline") == {"kept.jsonl"}


def test_untraced_writers_make_the_verdict_partly_not_passed_and_no_data_folder_is_not_measured(tmp_path, monkeypatch, capsys):
    WA = _mini_pkg(tmp_path, monkeypatch, {"writer.py": "import json\n\n\ndef save(p):\n    (p / 'made.json').write_text(json.dumps({'a': 1}))\n", "main.py": "from .writer import save\n\n\ndef main(p):\n    return save(p)\n"})
    assert WA.main() == 0
    assert "NOT MEASURED" in capsys.readouterr().out and "PASSED" not in capsys.readouterr().out         # no data/ folder here
    (tmp_path / "data").mkdir()
    assert WA.main() == 0
    out = capsys.readouterr().out
    assert "RESULT: PARTLY" in out and "1 of 1 module(s) that write a data file have no live trace" in out and "PASSED" not in out
    (tmp_path / "data" / "made.json").write_text('{"rows": [{"a": 1}]}')
    for c in (WA._CACHE, WA._AST, WA._GRAPH):
        c.clear()
    assert WA.main() == 0
    assert "RESULT: PASSED" in capsys.readouterr().out


# ---- item 20: Judge.me sort/star routes wait through the held part, say the exact remainder, and say when a parameter is ignored (Reviews #23: indoorcamo 1081 of 2532, page 101 repeated) ----------
def _judge_server(default_pages, routes, total):
    from test_reviews import FakeJudgeMe, block
    import json as _json

    class Srv(FakeJudgeMe):
        def get(self, url):
            if "reviews_for_widget" in url:
                self.asked.append(url)
                q = dict(x.split("=") for x in url.split("?")[1].split("&"))
                page = int(q["page"])
                route = q.get("sort_by") or q.get("rating") or ""
                rows = routes.get(route, default_pages)(page)
                return 200, _json.dumps({"total": total, "html": "".join(block(r) for r in rows)})
            return super().get(url)
    return Srv


def test_a_sort_route_is_not_dropped_after_three_dry_pages_when_the_unread_reviews_start_after_the_held_part(tmp_path, capsys):
    from contentintel import reviews as R
    from contentintel import reviews_cli
    from test_reviews import NOW, collect_args, make_reviews, store_with_products
    allr = make_reviews("r", 120)                                   # 120 reviews in all; the default order shows only the first 50 then repeats its page 5

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]

    def lowest(page):                                                # the same held 50 in another order for 5 pages, then the 70 unread ones
        held = list(reversed(allr[:50]))
        pool = held + allr[50:]
        return pool[(page - 1) * 10: page * 10]
    Srv = _judge_server(default, {"lowest_rating": lowest}, 120)
    server = Srv({"capped": ("1", allr)})
    store = store_with_products(tmp_path, ["capped"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    note = R.load(store, "duderobe")["collect"]["capped"]["note"]
    assert "sort order 'lowest_rating' gave 70 more review(s)" in out                       # the old flat 3-dry-page rule gave 0 here
    assert "UNREAD REMAINDER 0 (all read)" in out and "120 held now of the app's 120" in note


def test_an_exact_unread_remainder_is_named_and_an_unstated_total_says_unknown(tmp_path, capsys):
    from contentintel import reviews_cli
    from test_reviews import NOW, collect_args, make_reviews, store_with_products
    allr = make_reviews("q", 50)
    Srv = _judge_server(lambda page: allr[(min(page, 5) - 1) * 10: min(page, 5) * 10], {}, 80)         # states 80, only 50 exist anywhere
    server = Srv({"capped": ("1", allr)})
    reviews_cli.run_reviews(collect_args(), store_with_products(tmp_path, ["capped"]), NOW, get=server.get, sleep=lambda s: None)
    assert "Judge.me states 80 review(s); 50 held now; UNREAD REMAINDER 30" in capsys.readouterr().out


def test_a_parameter_the_app_ignores_is_named_and_dropped_after_one_page_each(tmp_path, capsys):
    from contentintel import reviews_cli
    from test_reviews import NOW, collect_args, make_reviews, store_with_products
    allr = make_reviews("z", 120)

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]
    Srv = _judge_server(default, {k: default for k in ("lowest_rating", "highest_rating", "oldest", "5", "4", "3", "2", "1")}, 120)
    server = Srv({"capped": ("1", allr)})
    reviews_cli.run_reviews(collect_args(), store_with_products(tmp_path, ["capped"]), NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert "seems to IGNORE the parameter sort_by=" in out and "seems to IGNORE the parameter rating=" in out and "UNPROVEN" in out
    asked = [u for u in server.asked if "sort_by=" in u or "rating=" in u]
    assert len(asked) == 8                                          # one page per route, not 110


def test_the_dry_patience_follows_the_held_part_not_a_flat_three():
    from contentintel import reviews_cli as RC
    assert RC.dry_patience(0, 10) == 3 and RC.dry_patience(20, 10) == 3 and RC.dry_patience(1081, 10) == 110 and RC.dry_patience(55, 10) == 7


# ---- item 9: the gateway enforces Collect's and Voice's reads, fails closed, and each step says which cap decided it --------------------------------------------------------------------
def _collect_one(tmp_path, monkeypatch, preflight):
    import dataclasses
    import test_apify_backend as TA
    from contentintel import apify_gateway as GW, browser as B, collectors as C
    from contentintel.store import Store
    monkeypatch.setattr(GW, "preflight", preflight)
    cfg = B.load_browser_settings("browser.yaml")
    settings = dataclasses.replace(C.load_collector_settings("does-not-exist.yaml"), benchmarks_enabled=False)
    http, apify = TA.apify_world()
    return TA, http, apify, cfg, settings, Store(tmp_path / "data")


def test_a_collect_read_is_cut_to_what_the_gateway_allows_and_the_borrow_is_noted(tmp_path, monkeypatch, swov):
    from contentintel import apify_gateway as GW
    real = GW.preflight
    noted = []
    monkeypatch.setattr(GW, "note_borrow", lambda f, n: noted.append((f, n)))

    def cut(feature, ask, usage, month, today, cfg=None, total=None):
        d = real(feature, ask, usage, month, today, cfg, total)
        d.allowed, d.from_reserve, d.blocked = 1, 0, False                                # the gateway lets only ONE item through, none from the reserve
        return d
    TA, http, apify, cfg, settings, store = _collect_one(tmp_path, monkeypatch, cut)
    from test_collectors import world
    res = TA.run(store, tmp_path, swov, cfg, settings, world(cfg), apify=apify, backend="apify", sources=("meta_ads",))
    call = http.calls[0]
    assert call["params"]["maxItems"] == 1                                                # asked for more, cut to what the gateway allowed
    assert noted and noted[0][0] == "collect" and noted[0][1] == 1 and any("Apify gateway: collect" in n for n in res.notes)


def test_a_collect_read_is_not_made_when_the_gateway_blocks_or_cannot_decide(tmp_path, monkeypatch, swov):
    from contentintel import apify_gateway as GW
    real = GW.preflight

    def blocked(feature, ask, usage, month, today, cfg=None, total=None):
        d = real(feature, ask, usage, month, today, cfg, total)
        d.allowed, d.blocked = 0, True
        return d

    def broken(*a, **k):
        raise RuntimeError("the gateway file is unreadable")
    for fn, words in ((blocked, "has no room for the collect feature"), (broken, "the gateway could not decide")):
        TA, http, apify, cfg, settings, store = _collect_one(tmp_path / fn.__name__, monkeypatch, fn)
        from test_collectors import world
        res = TA.run(store, tmp_path / fn.__name__, swov, cfg, settings, world(cfg), apify=apify, backend="apify", sources=("meta_ads",))
        assert http.calls == []                                                           # NOTHING was sent to Apify
        text = " ".join(str(x) for x in list(res.problems or []) + [getattr(r, "detail", "") for rows in res.brands.values() for r in rows])
        assert words in text, text


def test_each_gateway_step_says_which_cap_decided_it_and_a_mix_is_a_mismatch():
    from contentintel import apify_gateway as GW
    GW.reset_run()
    assert "no gateway decision was made" in GW.step_reconcile_lines()[0]
    GW._STEPS.extend([("collect", "LIVE", 10, 10), ("voice", "LIVE", 5, 3)])
    out = "\n".join(GW.step_reconcile_lines())
    assert "2 gateway decision(s): 2 on the LIVE cap, 0 on the FALLBACK cap" in out and "MISMATCH" not in out and "voice: 1 live + 0 fallback decision(s); asked 5, allowed 3" in out
    GW._STEPS.append(("collect", "FALLBACK", 10, 10))
    out = "\n".join(GW.step_reconcile_lines())
    assert "MISMATCH" in out and "FALLBACK counts as PARTLY" in out
    GW.reset_run()


def test_every_real_preflight_is_recorded_as_a_step_with_its_basis():
    from contentintel import apify_gateway as GW
    GW.reset_run()
    __import__("conftest").reset_live()
    cfg = GW.load_config()
    cfg = dict(cfg, live_total=False)                                                      # no live read here: the FALLBACK basis is what must be recorded
    GW.preflight("collect", 5, {}, "2026-12", "2026-12-20", cfg)
    assert GW._STEPS and GW._STEPS[-1][:2] == ("collect", "FALLBACK")
    GW.reset_run()


def _voice_with_lane(tmp_path, monkeypatch, capsys, preflight):
    import tests.test_followup71 as T71
    from contentintel import apify_gateway as GW, research_tools as RT
    asked = []

    class Lane:
        per_run = 40
        spent_this_run = 0
        brand_cap = 0
        brand_words = ()
        reddit_trigger = ""
        cookie_first = ""
        gateway_from_reserve = 0
        gateway_allowed = 0
        asks_made = 0

        def room(self):
            return 40 - self.spent_this_run

        def run(self, ask, share=None, entity="", reddit_backup=False):
            asked.append(share)
            self.spent_this_run += int(share or 0)
            return [], []

    class Led:
        usage = {}
    monkeypatch.setattr(RT, "_apify_lane", lambda *a, **k: (Lane(), Led()))
    monkeypatch.setattr(GW, "preflight", preflight)
    noted = []
    monkeypatch.setattr(GW, "note_borrow", lambda f, n: noted.append((f, n)))
    T71._voice_run(tmp_path, monkeypatch, capsys, "--topic", "sweatpant overalls")
    return asked, noted


def _decision(allowed, blocked=False, from_reserve=0):
    from contentintel.apify_gateway import Decision
    return Decision("voice", 40, allowed, 0, 0, from_reserve, allowed - from_reserve, 0, "Apify gateway: voice: test decision", blocked)


def test_a_voice_read_is_cut_to_the_gateways_allowance_and_the_borrow_is_noted(tmp_path, monkeypatch, capsys):
    asked, noted = _voice_with_lane(tmp_path, monkeypatch, capsys, lambda *a, **k: _decision(7, from_reserve=2))
    assert asked == [7] and noted == [("voice", 5)]                                    # 40 asked, 7 allowed, 5 of them beyond Voice's own reserve


def test_a_voice_read_is_not_made_when_the_gateway_blocks_or_raises(tmp_path, monkeypatch, capsys):
    asked, _n = _voice_with_lane(tmp_path / "a", monkeypatch, capsys, lambda *a, **k: _decision(0, blocked=True))
    assert asked == []

    def boom(*a, **k):
        raise RuntimeError("unreadable")
    asked2, _n2 = _voice_with_lane(tmp_path / "b", monkeypatch, capsys, boom)
    assert asked2 == []


# ---- item 14: the config audit fails on an unstable or empty loader, restores EVERYTHING, proves list leaves, and proves raw reads from code ---------------------------------------------------
def _tiny_config(tmp_path, monkeypatch, loader):
    from contentintel import config_audit as CA
    f = tmp_path / "tiny.yaml"
    f.write_text("alpha: 1\nitems:\n  - one\n  - two\n  - three\n  - four\n  - five\n", encoding="utf-8")
    mod = type(os)("tiny_cfg_mod")
    mod.loader = loader
    import sys
    sys.modules["tiny_cfg_mod"] = mod
    monkeypatch.setattr(CA, "LOADERS", {"tiny.yaml": [("tiny_cfg_mod", "loader")]})
    return CA, f


def test_an_unstable_loader_fails_the_sweep(tmp_path, monkeypatch):
    import itertools
    counter = itertools.count()
    CA, _f = _tiny_config(tmp_path, monkeypatch, lambda path: {"id": next(counter)})
    res = CA.sweep(tmp_path)["tiny.yaml"]
    assert any("UNSTABLE" in p for p in res["problems"]) and res["proved"] == []
    assert "RESULT: FAILED" in CA.verdict_line({"tiny.yaml": res}, [])


def test_a_loader_that_returns_nothing_on_the_unchanged_file_fails(tmp_path, monkeypatch):
    CA, _f = _tiny_config(tmp_path, monkeypatch, lambda path: {})
    res = CA.sweep(tmp_path)["tiny.yaml"]
    assert any("returns nothing" in p for p in res["problems"]) and res["proved"] == []
    assert "RESULT: FAILED" in CA.verdict_line({"tiny.yaml": res}, [])


def test_a_list_leaf_is_proved_read_and_an_unread_one_is_named(tmp_path, monkeypatch):
    seen = {}

    def loader(path):
        import yaml as _y
        d = _y.safe_load(open(path, encoding="utf-8"))
        return repr((d["alpha"], d["items"][:3]))                                   # reads the first three list entries only
    CA, _f = _tiny_config(tmp_path, monkeypatch, loader)
    res = CA.sweep(tmp_path)["tiny.yaml"]
    assert "alpha" in res["proved"] and "items.0" in res["proved"] and "items.2" in res["proved"]
    assert "items.4" in res["unread"] or "items.3" in res["unread"]                 # the LAST entry is swept too and nothing reads it: named, not skipped
    seen["x"] = 1


def test_the_isolation_restores_text_numbers_flags_and_the_environment(monkeypatch):
    import types
    from contentintel import config_audit as CA
    mod = types.ModuleType("iso_mod")
    mod.NAME = "before"
    mod.COUNT = 3
    mod.FLAG = True
    mod.ITEMS = [1, 2]
    monkeypatch.setenv("ISO_SENTINEL", "keep")

    def messy():
        mod.NAME, mod.COUNT, mod.FLAG = "after", 99, False
        mod.ITEMS.append(3)
        mod.CREATED = {"x": 1}
        os.environ["ISO_SENTINEL"] = "changed"
        os.environ["ISO_NEW"] = "1"
    CA._isolated([mod], messy)
    assert (mod.NAME, mod.COUNT, mod.FLAG, mod.ITEMS) == ("before", 3, True, [1, 2]) and not hasattr(mod, "CREATED")
    assert os.environ["ISO_SENTINEL"] == "keep" and "ISO_NEW" not in os.environ


def test_a_raw_read_claim_is_proved_from_code_not_from_a_comment_or_a_docstring(tmp_path, monkeypatch):
    from contentintel import config_audit as CA
    (tmp_path / "contentintel").mkdir()
    (tmp_path / "contentintel" / "good.py").write_text('import yaml\n\n\ndef f():\n    cfg = yaml.safe_load(open("x.yaml"))\n    return cfg.get("a").get("depth")\n')
    (tmp_path / "contentintel" / "comment.py").write_text('"""reads x.yaml and the depth key"""\n# cfg.get("depth") x.yaml\n\n\ndef f(cfg):\n    return 1\n')
    monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", "a.depth"): "contentintel/good.py"})
    assert CA.raw_read_problems(tmp_path) == []
    monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", "a.depth"): "contentintel/comment.py"})
    assert CA.raw_read_problems(tmp_path)                                           # a substring check would have called this proved


def test_the_capped_wrapper_refuses_a_zero_item_read_before_it_asks_the_gateway():
    from contentintel.apify import CappedApify
    from contentintel.providers import ProviderConfigError
    calls = []

    class Inner:
        def run(self, actor, payload, max_items=None, **kw):
            calls.append(max_items)
            return []
    capped = CappedApify(Inner(), used=0, cap=1000, feature="collect", usage={}, month="2026-12", today="2026-12-20")
    with pytest.raises(ProviderConfigError) as e:
        capped.run("a/b", {}, max_items=0, max_cost_usd=1.0)
    assert "max_items is 0" in str(e.value) and calls == [] and capped.lines == []         # no gateway decision was even asked for, and nothing reached the actor
