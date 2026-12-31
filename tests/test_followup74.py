"""FOLLOW-UP 74 (v71): the 12 items Muse's code check found PARTLY wired. Every test here runs the real code on made-up data (no captured pages, no secret)."""
import json
import os
import subprocess as _sp
import threading
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _wf(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


# ---- item 5: the source count and the partial-brand / date cases -------------------------------------------------------------------------------------------------------------------------
def _rows_world(tmp_path, slug, n):
    from contentintel import two_way as TW
    line = TW.keep_from()
    d = tmp_path / slug / "ideabank"
    d.mkdir(parents=True, exist_ok=True)
    (d / "items.json").write_text(json.dumps({"items": {str(i): {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line + 10, "state": "kept"} for i in range(n)}}), encoding="utf-8")


def _gate(tmp_path, entries, name="intake_gate_last.json"):
    (tmp_path / "_shared").mkdir(exist_ok=True)
    (tmp_path / "_shared" / name).write_text(json.dumps(entries), encoding="utf-8")


def test_an_ambiguous_item_is_one_item_not_two_so_it_is_no_false_mismatch(tmp_path):
    from contentintel import two_way as TW
    _rows_world(tmp_path, "b1", 3)
    TW.rollup(str(tmp_path), ["b1"], "2026-12-20T00:00:00Z")
    _gate(tmp_path, {"b1": {"at": "2026-12-20T00:30:00Z", "counts": {"read": 4, "new": 3, "ambiguous": 2}}})          # the gate counts an ambiguous item in new AND in ambiguous
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 3, 3, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "MISMATCH" not in out and "against 3 saved row(s)" in out and "the intake stored 3 at its source" in out


def test_the_ai_way_counts_added_which_already_includes_its_ambiguous_items(tmp_path):
    from contentintel import two_way as TW
    TW.RUN_SLUGS[:] = ["b1"]
    _gate(tmp_path, {"b1": {"at": "2026-12-20T03:00:00Z", "counts": {"added": 4, "ambiguous": 3}}}, "secondary_intake_last.json")
    assert TW._source_taken(TW.SECONDARY, str(tmp_path), "2026-12-20T00:00:00Z", ["b1"]) == 4


def test_a_brand_with_saved_rows_but_no_counter_of_this_run_makes_the_whole_figure_not_measured(tmp_path):
    from contentintel import two_way as TW
    _rows_world(tmp_path, "b1", 2)
    _rows_world(tmp_path, "b2", 2)
    TW.rollup(str(tmp_path), ["b1", "b2"], "2026-12-20T00:00:00Z")
    _gate(tmp_path, {"b1": {"at": "2026-12-20T00:30:00Z", "counts": {"new": 2}}})                                       # b2 has rows and no counter: summing b1 alone would be a false MISMATCH
    assert TW._source_taken(TW.PRIMARY, str(tmp_path), "2026-12-20T00:00:00Z") is None
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 4, 4, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "MISMATCH" not in out and "NOT MEASURED" in out


def test_a_counter_older_than_the_run_and_one_of_another_brand_are_not_counted(tmp_path):
    from contentintel import two_way as TW
    _gate(tmp_path, {"b1": {"at": "2026-12-19T23:00:00Z", "counts": {"new": 9}}, "other": {"at": "2026-12-20T01:00:00Z", "counts": {"new": 7}}})
    assert TW._source_taken(TW.PRIMARY, str(tmp_path), "2026-12-20T00:00:00Z", ["b1"]) is None            # b1's counter is older than the run, "other" is not in this call
    _gate(tmp_path, {"b1": {"at": "2026-12-20T01:00:00+00:00", "counts": {"new": 2}}, "other": {"at": "2026-12-20T01:00:00Z", "counts": {"new": 7}}})
    assert TW._source_taken(TW.PRIMARY, str(tmp_path), "2026-12-20T00:00:00Z", ["b1"]) == 2               # a +00:00 stamp is compared as a TIME, and only b1 counts


# ---- item 6: cheaper-first on every route -------------------------------------------------------------------------------------------------------------------------------------------------
def test_every_cheaper_route_a_reason_claims_must_be_recorded_and_each_missing_one_is_named():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.require_trigger(True)
    RL.set_trigger("ROUTE_FAILED", needs=("cookie", "archive"))
    RL.note_route("cookie")
    ok, line = RL.judge_call("collect", "a/b", 5)
    assert not ok and "archive" in line and "cookie route was tried" not in line
    RL._CTX["tried"] = []                                                                                      # FOLLOW-UP 76: a REFUSED read keeps what it tried (its retry is the same read); this is a NEW read with nothing tried
    RL.set_trigger("ROUTE_FAILED", needs=("cookie", "archive"))                                                # none recorded: BOTH are named
    ok2, line2 = RL.judge_call("collect", "a/b", 5)
    assert not ok2 and "cookie and archive route was tried" in line2
    RL.set_trigger("ROUTE_FAILED", needs=("cookie", "archive"))
    RL.note_route("cookie")
    RL.note_route("archive")
    assert RL.judge_call("collect", "a/b", 5)[0]
    RL.set_trigger("ROUTE_FAILED", needs="cookie")                                                            # a plain string still works
    assert not RL.judge_call("collect", "a/b", 5)[0]
    RL.require_trigger(False)


def test_a_missing_session_or_free_route_does_not_record_a_cookie_that_was_never_tried(monkeypatch):
    from contentintel import voice as V, route_ladder as RL, research as LG
    from contentintel.apify import ProviderConfigError
    for trig in ("NO_SESSION", "NO_FREE_ROUTE"):
        RL.reset_run()
        RL.require_trigger(True)
        seen = []

        class Apify:
            def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
                seen.append(list(RL._CTX["tried"]))
                ok, line = RL.judge_call("unassigned", actor, max_items)
                if not ok:
                    raise ProviderConfigError(line)
                return []
        lane = V.ApifyVoice(Apify(), LG.Ledger({}, "2026-12"), per_run=40, monthly=60, shared_cap=100, normalize=lambda source, raw: ([], len(raw)), day="2026-12-20")
        lane.cookie_first = lambda source, entity=None, _t=trig: _t
        lane.run("overalls", entity="peer_a")
        assert seen and all("cookie" not in t for t in seen), (trig, seen)
        RL.require_trigger(False)


def test_a_real_cookie_ask_that_failed_is_recorded_as_tried(monkeypatch):
    from contentintel import voice as V, route_ladder as RL, research as LG
    RL.reset_run()
    seen = []

    class Apify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            seen.append(list(RL._CTX["tried"]))
            return []
    lane = V.ApifyVoice(Apify(), LG.Ledger({}, "2026-12"), per_run=40, monthly=60, shared_cap=100, normalize=lambda source, raw: ([], len(raw)), day="2026-12-20")
    lane.cookie_first = lambda source, entity=None: "LOGIN_WALL"
    lane.run("overalls", entity="peer_a")
    assert seen and "cookie" in seen[0]


# ---- item 8: the real-spend counters, the synchronous-read note and the data folder --------------------------------------------------------------------------------------------------------
def test_the_real_spend_counters_belong_to_the_thread_that_made_the_read():
    from contentintel import apify as AP
    AP._REAL.clear()
    AP._REAL["usd"] = 1.5
    AP._REAL["sync"] = 2
    other = {}

    def work():
        other["before"] = (AP._REAL["usd"], AP._REAL["sync"])
        AP._REAL["usd"] = 9.0
        other["runs"] = AP._REAL["runs"]
    t = threading.Thread(target=work)
    t.start()
    t.join()
    assert other["before"] == (None, 0) and AP._REAL["usd"] == 1.5 and AP._REAL["sync"] == 2          # the other thread neither saw nor changed this thread's read
    AP._REAL.clear()


def test_a_synchronous_read_says_its_cost_is_estimated_because_no_run_record_came_back(tmp_path):
    from contentintel import apify as AP, route_ladder as RL

    def call(actor, payload, *, max_items, max_cost_usd):
        AP._REAL["sync"] = int(AP._REAL.get("sync") or 0) + 1                           # what _call_sync does on a 200
        return [{"id": 1}]
    RL.reset_run()
    AP._ladder_run(call, "a/b", {"q": "x"}, 5, 1.0)
    assert "synchronous read" in RL.CALLS[-1]["cost_basis"] and "estimated at the listed price" in RL.CALLS[-1]["cost_basis"]
    RL.persist(str(tmp_path), "2026-12-20T10:00:00Z")
    rows = json.loads((tmp_path / "_shared" / "apify_runs.json").read_text())
    assert "synchronous read" in rows[-1]["cost_basis"]


def test_a_real_synchronous_call_counts_itself_in_this_threads_read_and_a_failed_one_does_not():
    from contentintel import apify as AP
    cl = AP.Apify.__new__(AP.Apify)
    cl.label, cl.base = "apify", "https://api.apify.test/v2"
    cl._auth = lambda: {}
    cl.sleep = lambda s: None
    cl.http = lambda *a, **k: (200, [{"id": 1}], None)
    AP._REAL.clear()
    assert cl._call_sync("a/b", {}, max_items=1, max_cost_usd=1.0, timeout=5) == [{"id": 1}]
    assert AP._REAL["sync"] == 1
    AP._REAL.clear()
    cl.http = lambda *a, **k: (401, "no", None)
    with pytest.raises(AP.AuthError):
        cl._call_sync("a/b", {}, max_items=1, max_cost_usd=1.0, timeout=5)
    assert AP._REAL["sync"] == 0


def test_a_run_record_without_a_usable_cost_gets_its_own_wording_and_a_priced_run_gets_none():
    from contentintel import apify as AP, route_ladder as RL

    def no_cost(actor, payload, *, max_items, max_cost_usd):
        AP._note_run_cost({"id": "r"})
        return [{"id": 1}]

    def priced(actor, payload, *, max_items, max_cost_usd):
        AP._note_run_cost({"usageTotalUsd": 0.04})
        return [{"id": 1}]
    RL.reset_run()
    AP._ladder_run(no_cost, "a/b", {"q": "x"}, 5, 1.0)
    assert "run record carried no usable cost" in RL.CALLS[-1]["cost_basis"] and "synchronous" not in RL.CALLS[-1]["cost_basis"]
    AP._ladder_run(priced, "a/b", {"q": "x"}, 5, 1.0)
    assert not RL.CALLS[-1].get("cost_basis")


def test_the_method_line_counts_the_synchronous_reads_whose_cost_was_never_seen(tmp_path, monkeypatch):
    from contentintel import two_way as TW
    monkeypatch.delenv("CONTENTINTEL_YIELD_FILE", raising=False)
    sh = tmp_path / "_shared"
    sh.mkdir()
    (sh / "apify_runs.json").write_text(json.dumps([
        {"at": "2026-12-20T10:00:00Z", "feature": "collect", "actor": "a/b", "trigger": "ROUTE_FAILED", "asked": 5, "read": 5, "allowed": True, "usd": 0.05, "cost_basis": "estimated at the listed price: a synchronous read returns no run record, so Apify's own cost was not seen"},
        {"at": "2026-12-20T10:01:00Z", "feature": "collect", "actor": "a/b", "trigger": "ROUTE_FAILED", "asked": 5, "read": 5, "allowed": True, "usd": 0.05, "cost_basis": "estimated at the listed price: a synchronous read returns no run record, so Apify's own cost was not seen"}]), encoding="utf-8")
    out = "\n".join(TW.method_accounting(str(tmp_path), {TW.PRIMARY: [0, 0], TW.SECONDARY: [0, 0]}, "2026-12-20T09:00:00Z", env={}))
    assert "2 of those were synchronous read" in out


def test_a_run_binds_the_ledger_and_writes_its_run_files_in_the_data_folder_it_was_given(tmp_path, monkeypatch):
    from contentintel import cli, route_ladder as RL, apify_gateway as GW, yield_ledger as YL
    monkeypatch.delenv("CONTENTINTEL_YIELD_FILE", raising=False)
    monkeypatch.chdir(tmp_path)
    real = cli._main
    seen = {}

    def spy(argv=None):
        code = real(argv)
        seen["ledger"] = YL._path()
        RL.CALLS.append({"feature": "collect", "actor": "a/b", "asked": 1, "trigger": "ROUTE_FAILED", "allowed": True, "got": 1, "failed": 0, "skipped": 0, "outcome": "", "tried": []})
        GW._STEPS.append(("collect", "LIVE", 1, 1))
        return code
    monkeypatch.setattr(cli, "_main", spy)
    d = tmp_path / "mydata"
    cli.main(["health", "--data-dir", str(d), "--sources-config", str(ROOT / "sources.yaml"), "--browser-config", str(ROOT / "browser.yaml")])
    assert seen["ledger"] == d / "yield_ledger.json"                                                          # the ledger of the run is in the folder the run was given
    assert (d / "_shared" / "apify_runs.json").exists() and (d / "_shared" / "apify_steps.json").exists()          # not in a folder called data next to the working directory
    assert not (tmp_path / "data").exists()


# ---- item 9: the gateway's steps: nothing counted twice, a room query is not a read ------------------------------------------------------------------------------------------------------------
def _decide(feature="collect", record=True):
    from contentintel import apify_gateway as GW
    __import__("conftest").reset_live()
    cfg = dict(GW.load_config(), live_total=False)
    return GW.preflight(feature, 10, {}, "2026-12", "2026-12-20", cfg, record=record)


def test_asking_how_much_room_is_left_adds_no_step_but_a_read_adds_one():
    from contentintel import apify_gateway as GW
    from contentintel.apify import CappedApify
    GW.reset_run()
    pool = CappedApify(object(), 0, 500, "collect", usage={"months": {}}, month="2026-12", today="2026-12-20")
    pool.room()
    pool.room()
    assert GW._STEPS == []
    _decide("collect")
    assert len(GW._STEPS) == 1
    _decide("collect", record=False)
    assert len(GW._STEPS) == 1


def test_steps_already_saved_by_this_process_are_not_counted_a_second_time(tmp_path):
    from contentintel import apify_gateway as GW
    GW.reset_run()
    _decide("collect")
    _decide("voice")
    assert GW.persist_steps(str(tmp_path), "2026-12-20T10:00:00Z") == 2
    assert GW.persist_steps(str(tmp_path), "2026-12-20T10:00:00Z") == 0                               # nothing new: nothing written again
    out = "\n".join(GW.step_reconcile_lines(str(tmp_path), "2026-12-20T09:00:00Z"))
    assert "2 gateway decision(s)" in out and "4 gateway" not in out
    _decide("collect")
    assert GW.persist_steps(str(tmp_path), "2026-12-20T10:05:00Z") == 1
    assert len(json.loads((tmp_path / "_shared" / "apify_steps.json").read_text())) == 3
    assert "3 gateway decision(s)" in "\n".join(GW.step_reconcile_lines(str(tmp_path), "2026-12-20T09:00:00Z"))
    GW.reset_run()


# ---- item 10: the Inspiration pending list: every field checked, a malformed entry never crashes, a twin by address is one ---------------------------------------------------------------------
_MECH = {"fit": 0.9, "why": "w", "hook": "h", "format": "f", "structure": "s", "emotion": "e", "occasions": "o"}


def _ins(monkeypatch, n, extra):
    import tests.test_followup72 as T72
    INS, cfg, client, previous = T72._ins_world(monkeypatch, n)
    previous["pending"] += extra
    return INS, cfg, client, previous


def _run(INS, cfg, client, previous):
    return INS.run(cfg, client, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=previous)


def test_malformed_pending_entries_do_not_crash_the_run_and_are_named(monkeypatch):
    bad = [{"ref": {"id": "m1", "title": "t", "url": ["not", "a", "string"]}, "mech": _MECH},
           {"ref": {"id": "m2", "title": 7, "url": "u2"}, "mech": _MECH},
           {"ref": {"id": "", "title": "t"}, "mech": _MECH},
           {"ref": {"id": "m4", "text": {"x": 1}}, "mech": _MECH},
           {"ref": {"id": "m6", "title": "ok", "text": ["a", "b"]}, "mech": _MECH},                                   # a title is there, the text is a list: not text
           {"ref": {"id": "m7", "title": "ok", "url": "https://ok.example/7"}, "mech": {**_MECH, "occasions": 5}},      # passes every shape check and then breaks inside the mechanism parser
           {"ref": "not a dict", "mech": _MECH}, "not a dict either", None,
           {"ref": {"id": "m5", "title": "ok", "url": "https://ok.example/5"}, "mech": _MECH}]
    INS, cfg, client, previous = _ins(monkeypatch, 1, bad)
    rec, lines = _run(INS, cfg, client, previous)
    ids = {q["ref"]["id"] for q in rec["pending"]}
    assert "m5" in ids and not ids & {"m1", "m2", "m4", "m6", "m7"} and "" not in ids
    assert any("pending reference(s) saved by an earlier run were not usable" in l for l in lines)


def test_two_pending_entries_with_one_address_are_one_reference(monkeypatch):
    twins = [{"ref": {"id": "a1", "title": "t", "url": "https://same.example/x"}, "mech": _MECH},
             {"ref": {"id": "a2", "title": "t", "url": "https://same.example/x"}, "mech": _MECH}]
    INS, cfg, client, previous = _ins(monkeypatch, 1, twins)
    rec, _ = _run(INS, cfg, client, previous)
    assert len([q for q in rec["pending"] if q["ref"].get("url") == "https://same.example/x"]) == 1


def test_a_fresh_reference_whose_address_is_already_pending_is_not_added_again(monkeypatch):
    INS, cfg, client, previous = _ins(monkeypatch, 2, [{"ref": {"id": "zz", "title": "t", "url": "u0"}, "mech": _MECH}])          # the fresh world names its references r0, r1 with address u0, u1
    rec, _ = _run(INS, cfg, client, previous)
    assert len([q for q in rec["pending"] if q["ref"].get("url") == "u0"]) <= 1


# ---- item 12: the backoff filter is ALWAYS applied, and a page given up is never asked for again ----------------------------------------------------------------------------------------
def test_a_page_inside_its_backoff_is_not_fetched_even_when_nothing_else_is_due(tmp_path):
    from test_stage2 import NAME, search_for, Claude
    from tests.test_followup73 import _retry_world
    from contentintel import story_refresh as SR
    r, _f = _retry_world(tmp_path, {"https://news.example/w": {"attempts": 2, "last": "2026-11-17T06:00:00Z", "reason": "x"}})        # 2 h into a 6 h wait; no other entry is due
    fetched = []
    SR.run(r, NAME, [], search=search_for(["https://news.example/w"]), get=lambda u: fetched.append(u) or "", claude=Claude([]), now="2026-11-17T08:00:00Z", max_queries=1)
    assert fetched == []                                                                       # the old filter ran only when something was due: the search result was fetched again at once


def test_a_page_given_up_after_the_attempt_cap_is_not_fetched_by_the_search_that_finds_it_again(tmp_path):
    from test_stage2 import NAME, search_for, Claude
    from tests.test_followup73 import _retry_world
    from contentintel import story_refresh as SR
    r, _f = _retry_world(tmp_path, {"https://news.example/g": {"attempts": SR.RETRY_MAX_ATTEMPTS, "last": "2026-11-16T00:00:00Z", "reason": "x"}})
    fetched = []
    SR.run(r, NAME, [], search=search_for(["https://news.example/g", "https://news.example/new"]), get=lambda u: fetched.append(u) or "", claude=Claude([]), now="2026-11-17T08:00:00Z", max_queries=1)
    assert "https://news.example/g" not in fetched and "https://news.example/new" in fetched      # a new page is still read as before


# ---- item 13: queue-watch: every page of the jobs, the status "requested", and what it did NOT start again ------------------------------------------------------------------------------------------
def test_a_cancelled_run_whose_started_job_is_on_page_two_of_its_jobs_is_not_called_lost(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {"runs?status=cancelled": "7\tBrand fix\t3\tschedule\t2020-01-01T00:00:00Z", "/jobs": ["0", "2"]})
    r = _qw_run(tmp_path, "List the runs", env)
    assert "LOST: Brand fix" not in r.stdout and (tmp_path / "rt" / "qw" / "count.txt").read_text().strip() == "0"
    log = (tmp_path / "requests.log").read_text()
    assert "jobs?per_page=100" in log and "--paginate" in [x for l in log.splitlines() if "/jobs" in l for x in l.split()]


def test_a_jobs_call_that_fails_is_unknown_not_lost_and_not_started(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {"runs?status=cancelled": "7\tBrand fix\t3\tschedule\t2020-01-01T00:00:00Z"}, fail_api=["/jobs"])
    r = _qw_run(tmp_path, "List the runs", env)
    assert "UNKNOWN: Brand fix #3" in r.stdout and "LOST: Brand fix" not in r.stdout


def test_a_run_waiting_in_the_requested_status_is_listed_and_counts_as_busy(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {"status=requested": "9\tBrand fix\t5\tschedule\t2020-01-01T00:00:00Z\tmain"})
    _qw_run(tmp_path, "Name what every waiting run", env | {"RUNNER_LIMIT": "20"})
    assert "status=requested" in (tmp_path / "requests.log").read_text()
    (tmp_path / "b").mkdir(exist_ok=True)
    env2 = _fake_gh73(tmp_path / "b", {"status=requested": "1"})
    r = _qw_run(tmp_path / "b", "Start a lost SCHEDULED", env2, pre={"requeue.txt": "Brand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert "workflow run Brand" not in (tmp_path / "b" / "requests.log").read_text() and "NOT STARTED AGAIN: Brand fix" in (tmp_path / "b" / "summary.md").read_text() and r is not None


def test_what_the_watcher_did_not_start_again_is_said_in_the_summary_and_is_not_a_failure(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {"status=in_progress": "1"})                                    # a run of the workflow is in progress
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    summary = (tmp_path / "summary.md").read_text()
    assert r.returncode == 0 and "Not started again (said, not a failure):" in summary and "NOT STARTED AGAIN: Brand fix" in summary and "RESULT PARTLY" not in summary
    (tmp_path / "c").mkdir(exist_ok=True)
    env3 = _fake_gh73(tmp_path / "c", {})
    r3 = _qw_run(tmp_path / "c", "Start a lost SCHEDULED", env3, pre={"requeue.txt": "A\nB\nC\n", "count.txt": "3\n", "since.txt": "x\n"})
    assert (tmp_path / "c" / "requests.log").read_text().count("workflow run ") == 1 and "NOT STARTED AGAIN: C: the cap of 1 restart per Queue watch run" in (tmp_path / "c" / "summary.md").read_text() and "NOT STARTED AGAIN: B: the cap of 1 restart" in (tmp_path / "c" / "summary.md").read_text() and r3.returncode == 0          # AUDIT-FIX W04: at most ONE restart per Queue watch run (was 2: two restarts into one queue cancelled each other)


# ---- item 14: the config audit: every entry, nothing left behind, an ORDERED key chain ------------------------------------------------------------------------------------------------------------------
def test_every_entry_of_a_list_is_swept_not_a_sample():
    from contentintel import config_audit as CA
    paths = [p[1] for p, _v in CA._leaves({"k": list(range(40))}) if len(p) == 2]
    assert paths == list(range(40))


def test_a_module_first_imported_during_a_sweep_is_removed_again(tmp_path):
    import sys
    import types
    from contentintel import config_audit as CA
    import contentintel
    name = "contentintel._f74_probe"

    def call():
        mod = types.ModuleType(name)
        sys.modules[name] = mod
        contentintel._f74_probe = mod
        return 1
    assert CA._isolated({}, call) == 1
    assert name not in sys.modules and not hasattr(contentintel, "_f74_probe")


def _chain_problem(tmp_path, monkeypatch, body):
    from contentintel import config_audit as CA
    (tmp_path / "contentintel").mkdir(exist_ok=True)
    (tmp_path / "contentintel" / "m.py").write_text("import yaml\n\n\ndef f():\n    cfg = yaml.safe_load(open('x.yaml'))\n" + body)          # FOLLOW-UP 76: the mapping must COME from a yaml load (a bare parameter proves nothing)
    monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", "a.depth"): "contentintel/m.py"})
    return CA.raw_read_problems(tmp_path)


def test_the_raw_read_proof_needs_the_keys_in_order(tmp_path, monkeypatch):
    assert not _chain_problem(tmp_path, monkeypatch, "    return cfg.get('a').get('depth')\n")
    assert not _chain_problem(tmp_path, monkeypatch, "    x = cfg.get('a') or {}\n    return x.get('depth')\n")
    assert not _chain_problem(tmp_path, monkeypatch, "    return cfg['a']['depth']\n")
    assert _chain_problem(tmp_path, monkeypatch, "    return cfg.get('depth').get('a')\n")                  # the words are there, in the WRONG order
    assert _chain_problem(tmp_path, monkeypatch, "    x = cfg.get('a')\n    y = other.get('depth')\n    return x, y\n")          # scattered: the second word is read from something else
    assert _chain_problem(tmp_path, monkeypatch, "    return cfg.get('depth')\n")                              # only the leaf
    assert not _chain_problem(tmp_path, monkeypatch, "    return g(cfg.get('a'))\n\n\ndef g(sub):\n    return sub.get('depth')\n")          # the sub-mapping is handed to a function that reads the leaf
    assert not _chain_problem(tmp_path, monkeypatch, "    return section(cfg).get('depth')\n\n\ndef section(d):\n    return d.get('a')\n")                    # a helper RETURNS the sub-mapping


# ---- item 15: an unreadable steps context fails the guard; PARTLY in the weekly wiring audit can be made to fail --------------------------------------------------------------------------------
def test_an_empty_or_unreadable_steps_context_fails_every_guard_of_every_workflow(tmp_path):
    n = 0
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(f.read_text(encoding="utf-8"))
        for job, spec in wf["jobs"].items():
            guard = next((s for s in spec["steps"] if str(s.get("name", "")).startswith("Result guard")), None)
            assert guard, (f.name, job)
            for bad in ("", "not json", "[1, 2]", "null"):
                summary = tmp_path / "s.md"
                summary.write_text("")
                r = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": "success", "STEPS_JSON": bad, "GITHUB_STEP_SUMMARY": str(summary)})
                assert r.returncode == 1 and "RESULT PARTLY: the steps context of this job could not be read" in summary.read_text(), (f.name, job, bad)
            ok = tmp_path / "ok.md"
            ok.write_text("")
            r2 = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": "success", "STEPS_JSON": json.dumps({"a": {"outcome": "success", "conclusion": "success"}}), "GITHUB_STEP_SUMMARY": str(ok)})
            assert r2.returncode == 0 and ok.read_text().strip() == "", (f.name, job)                  # a healthy job is still green and silent
            n += 1
    assert n >= 48


def test_the_wiring_audit_returns_partly_as_green_by_default_and_as_red_when_the_owner_decides(tmp_path, monkeypatch, capsys):
    from tests.test_followup72 import _mini_pkg
    WA = _mini_pkg(tmp_path, monkeypatch, {"writer.py": "import json\n\n\ndef save(p):\n    (p / 'made.json').write_text(json.dumps({'a': 1}))\n", "main.py": "from .writer import save\n\n\ndef main(p):\n    return save(p)\n"})
    (tmp_path / "data").mkdir()
    monkeypatch.delenv("WIRING_PARTLY_FAILS", raising=False)
    assert WA.main() == 0 and "RESULT: PARTLY" in capsys.readouterr().out                         # unchanged default: the weekly job stays green
    assert WA.main(["--partly-fails"]) == 1 and "RESULT: PARTLY" in capsys.readouterr().out
    monkeypatch.setenv("WIRING_PARTLY_FAILS", "true")
    assert WA.main() == 1
    monkeypatch.setenv("WIRING_PARTLY_FAILS", "no")
    assert WA.main() == 0


def test_the_in_use_audit_workflow_offers_the_switch_and_passes_it_on():
    wf = _wf("in-use-audit.yml")
    trig = wf.get("on") or wf.get(True)
    inp = trig["workflow_dispatch"]["inputs"]["partly_fails"]
    assert inp["type"] == "boolean" and inp["default"] is False
    text = (ROOT / ".github" / "workflows" / "in-use-audit.yml").read_text(encoding="utf-8")
    assert 'WIRING_PARTLY_FAILS="${{ inputs.partly_fails }}" python -m contentintel.wiring_audit' in text


# ---- item 16 / 18: the wiring audit: qualified methods, one name bound to two modules, orphan chains, a write in dead code makes no claim ----------------------------------------------------------------------------------
def _wa(tmp_path, monkeypatch, files, workflow=""):
    from tests.test_followup73 import _wa as w
    return w(tmp_path, monkeypatch, files, workflow)


def _dead(WA):
    return {(m, q) for m, q, _k, _w in WA.dead_functions()}


def test_a_method_counts_as_used_only_when_its_own_class_is_live(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "a.py": "class Dead:\n    def go(self):\n        return 1\n\n\nclass Live:\n    def go(self):\n        return 2\n",
        "main.py": "from .a import Live\n\n\ndef main():\n    return Live().go()\n"})
    dead = _dead(WA)
    assert ("a", "Live.go") not in dead and ("a", "Dead.go") in dead                      # the name `go` is read, but only the live class's method is used


def test_a_method_of_a_class_only_a_dead_function_builds_is_dead_too(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "a.py": "class K:\n    def run(self):\n        return 1\n",
        "b.py": "from .a import K\n\n\ndef never():\n    return K().run()\n",
        "main.py": "def main():\n    return 1\n"})
    assert ("a", "K.run") in _dead(WA)


def test_one_short_name_bound_to_different_modules_in_different_functions_keeps_both_alive(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "one.py": "def build():\n    return 1\n",
        "two.py": "def render():\n    return 2\n",
        "main.py": "def main():\n    from . import one as SP\n    return SP.build(), other()\n\n\ndef other():\n    from . import two as SP\n    return SP.render()\n"})
    dead = _dead(WA)
    assert ("one", "build") not in dead and ("two", "render") not in dead                    # both functions are live: neither binding of SP is lost to the other


def test_a_module_imported_only_by_a_module_nothing_live_imports_is_not_wired(tmp_path, monkeypatch):
    wf = "jobs:\n  a:\n    steps:\n      - run: python -m contentintel.live\n"
    WA = _wa(tmp_path, monkeypatch, {
        "live.py": "def main():\n    return 1\n",
        "orph1.py": "from . import orph2\n\n\ndef f():\n    return orph2.g()\n",
        "orph2.py": "def g():\n    return 2\n",
        "main.py": "def main():\n    return 1\n"}, wf)
    rows, bad = WA.audit()
    verdict = {r[0]: r[1] for r in rows}
    assert verdict["live"] == "WIRED" and verdict["orph2"] != "WIRED" and verdict["orph1"] != "WIRED"          # orph2 has a production importer, but that importer is itself unreachable


def test_a_module_handed_on_as_a_value_is_a_use_of_that_module(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "a.py": "def by_name():\n    return 1\n",
        "main.py": "from . import a\n\n\ndef main():\n    return getattr(a, 'by_name')()\n"})
    assert ("a", "by_name") not in _dead(WA)


def test_a_getattr_from_a_module_that_does_not_import_the_definitions_module_does_not_keep_it_alive(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "a.py": "def target():\n    return 1\n",
        "c.py": "def other():\n    return 2\n",
        "main.py": "from . import c\n\n\ndef main():\n    return getattr(c, 'target')\n"})
    assert ("a", "target") in _dead(WA)


def test_a_write_inside_a_function_nothing_live_calls_makes_no_claim_that_the_module_writes_the_file(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "w.py": "import json\n\n\ndef dead_save(p):\n    (p / 'ghost.json').write_text(json.dumps({}))\n\n\ndef live_save(p):\n    (p / 'real.json').write_text(json.dumps({}))\n",
        "main.py": "from . import w\n\n\ndef main(p):\n    return w.live_save(p)\n"})
    assert WA._derived_trace_names("w") == {"real.json"}                                    # ghost.json is written only by code nothing runs: no live-writer claim


# ---- item 20: reviews: ONE total for the product, and the ceiling always said --------------------------------------------------------------------------------------------------------------------
def _held_50_then(tmp_path, capsys, monkeypatch, max_pages, lowest, total=120, restate=None):
    from tests.test_followup72 import _judge_server
    from contentintel import reviews_cli
    from test_reviews import NOW, collect_args, make_reviews, store_with_products
    allr = make_reviews("r", 120)
    monkeypatch.setattr(reviews_cli, "MAX_SORT_PAGES", max_pages)

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]
    Srv = _judge_server(default, {"lowest_rating": lambda page: lowest(allr, page)}, total)
    if restate is not None:
        base = Srv

        class Srv(base):
            def get(self, url):
                st, body = base.get(self, url)
                if "reviews_for_widget" in url and "page=1&" not in url + "&" and "page=1" not in url.split("?")[1].split("&"):
                    d = json.loads(body)
                    d["total"] = restate
                    body = json.dumps(d)
                return st, body
    server = Srv({"capped": ("1", allr)})
    store = store_with_products(tmp_path, ["capped"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    return capsys.readouterr().out, store


def test_the_page_ceiling_is_said_when_a_route_stops_there_even_if_its_last_page_gave_nothing_new(tmp_path, capsys, monkeypatch):
    def lowest(allr, page):
        return allr[50:60] if page == 1 else list(reversed(allr[:50]))[(page - 2) * 10: (page - 1) * 10]          # page 1 gives 10 new, page 2 (the ceiling) only what is held
    out, _ = _held_50_then(tmp_path, capsys, monkeypatch, 2, lowest)
    assert "the route sort_by=lowest_rating reached the ceiling of 2 pages (10 new review(s) from it, the last pages gave nothing new)" in out and "reaching the ceiling is not proof" in out


def test_the_ceiling_while_a_route_was_still_giving_keeps_its_stronger_wording(tmp_path, capsys, monkeypatch):
    def lowest(allr, page):
        return allr[50 + (page - 1) * 10: 50 + page * 10]
    out, _ = _held_50_then(tmp_path, capsys, monkeypatch, 2, lowest)
    assert "reached the ceiling of 2 pages while it was STILL giving new reviews" in out


def test_a_route_that_ends_before_the_ceiling_says_no_ceiling_note(tmp_path, capsys, monkeypatch):
    def lowest(allr, page):
        return allr[50:60] if page == 1 else []
    out, _ = _held_50_then(tmp_path, capsys, monkeypatch, 50, lowest)
    assert "reached the ceiling" not in out


def test_the_remainder_and_the_completeness_check_use_the_same_newest_total(tmp_path, capsys, monkeypatch):
    from contentintel import reviews as R
    def lowest(allr, page):
        return []
    out, store = _held_50_then(tmp_path, capsys, monkeypatch, 50, lowest, total=120, restate=60)       # page 1 says 120, every later page says 60: 50 held
    note = R.load(store, "duderobe")["collect"]["capped"]["note"]
    assert "restated its total" in out and "Judge.me states 60 review(s); 50 held now; UNREAD REMAINDER 10" in out
    assert "the review app says 60 reviews, 50 were read" in note and "120" not in note.split("the review app says")[-1]        # one number, the newest, in both places
