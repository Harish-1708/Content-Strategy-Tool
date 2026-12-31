"""FOLLOW-UP 73 (v70 / Update 123): behavioural tests. Synthetic data only; workflow scripts are executed, not string-matched."""
import json
import sys
import os
import subprocess
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
import tests.test_ideabank as _IBT  # noqa: E402
store = _IBT.store                      # the ideabank store fixture, reused


def _wf(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _step_run(wf, job, name_starts):
    return next(s["run"] for s in wf["jobs"][job]["steps"] if str(s.get("name", "")).startswith(name_starts))


# ---- item 1: per-peer cookie outcome ---------------------------------------------------------------------------------------------------------------------------------------------
def _reader_rd():
    from contentintel import session_reader as R
    rd = R.CookieReader.__new__(R.CookieReader)
    rd.platforms = ("tiktok", "instagram")
    rd.pages = {"tiktok": 0, "instagram": 0}
    rd.stopped, rd.announced, rd.outcome, rd.outcome_for = {}, set(), {}, {}
    rd.summary = {p: {"asked": 0, "read": 0, "posts": 0, "trouble": {}} for p in rd.platforms}
    return rd


def test_one_peers_login_wall_does_not_decide_another_peers_apify_read():
    rd = _reader_rd()
    rd._note_outcome("tiktok", "", 3, entity="peer_a")                    # peer A read posts through the stored session
    rd._note_outcome("tiktok", "LOGIN_WALL", 0, entity="peer_b")           # peer B hit a wall
    assert rd.apify_trigger("tiktok", "peer_a") == "" and rd.apify_trigger("tiktok", "peer_b") == "LOGIN_WALL"
    assert rd.apify_trigger("tiktok", "peer_c") == "NO_SESSION"           # never asked through the session: its own reason, not a neighbour's
    assert rd.apify_trigger("tiktok") == "LOGIN_WALL"                      # the platform-level call keeps the old meaning (the last ask)


def test_a_second_summary_print_shows_only_what_happened_after_the_first():
    rd = _reader_rd()
    rd._note_outcome("tiktok", "", 2, entity="a")
    first = rd.summary_lines()
    assert first and "tried FIRST for 1 ask(s)" in first[0]
    assert rd.summary_lines() == []                                       # nothing new: not reprinted
    rd._note_outcome("tiktok", "LOGIN_WALL", 0, entity="b")
    again = rd.summary_lines()
    assert again and "tried FIRST for 1 ask(s)" in again[0] and "LOGIN_WALL x1" in again[0]


def test_voice_asks_the_peer_specific_outcome_from_the_cookie_reader():
    from contentintel import voice as V
    seen = []
    lane = V.ApifyVoice.__new__(V.ApifyVoice)
    lane.cookie_first = lambda source, entity=None: seen.append((source, entity)) or ""
    # the call site: the lane passes the ENTITY it is reading for
    import inspect
    assert "self.cookie_first(source, entity)" in inspect.getsource(V.ApifyVoice.run)
    assert lane.cookie_first("tiktok", "peer_a") == "" and seen == [("tiktok", "peer_a")]


# ---- item 4: the brand guard writes nothing by default ---------------------------------------------------------------------------------------------------------------------------
def _wb_world(tmp_path):
    import test_followup43 as T43
    return T43._wb_world(tmp_path)


def _tree(d):
    return {str(p): p.read_text() for p in sorted(Path(d).rglob("*")) if p.is_file()}


def test_the_default_run_call_writes_no_flag_no_proposal_and_moves_no_row(tmp_path):
    from contentintel import brand_guard as BG
    d, brands = _wb_world(tmp_path)
    before = _tree(d)
    r = BG.run(str(d), str(brands))                                       # the DEFAULT call
    assert r["found"] > 0 and r["quarantined"] == 0 and _tree(d) == before
    assert BG.main([str(d), str(brands)]) == 1 and _tree(d) == before
    assert BG.main(["--apply-approved", str(d), str(brands)]) == 1 and _tree(d) == before      # the scheduled run: nothing approved, nothing written


def test_flags_and_proposals_are_written_only_with_propose_and_rows_move_only_with_fix(tmp_path):
    from contentintel import brand_guard as BG
    d, brands = _wb_world(tmp_path)
    before = _tree(d)
    BG.main(["--propose", str(d), str(brands)])
    after = _tree(d)
    assert set(after) - set(before) and all(after[k] == v for k, v in before.items() if "proposal" not in k and "wrong_brand_flags" not in k)
    BG.main(["--fix", str(d), str(brands)])
    assert _tree(d) != after


def test_the_scheduled_workflow_flags_carry_no_write_flag_and_the_inputs_add_them():
    run = next(st["run"] for st in _wf("brand-fix.yml")["jobs"]["fix"]["steps"] if "brand_guard" in str(st.get("run", "")))
    def flags(apply, propose, move):
        script = run.split("python -m contentintel.brand_guard")[0].replace("${{ inputs.apply_approved }}", apply).replace("${{ inputs.write_proposals }}", propose).replace("${{ inputs.move_rows }}", move)
        out = subprocess.run(["bash", "-c", script + '\necho "FLAGS=$flag"'], capture_output=True, text=True, env={**os.environ, "GITHUB_STEP_SUMMARY": "/dev/null"}).stdout
        return out.split("FLAGS=")[-1].strip()
    assert flags("", "", "") == "--apply-approved"                        # the daily schedule has no inputs
    assert flags("true", "false", "false") == "--apply-approved"
    assert "--propose" in flags("true", "true", "false") and "--fix" not in flags("true", "true", "false")
    assert "--fix" in flags("true", "false", "true")


# ---- item 5: taken counted at its source, not against itself ----------------------------------------------------------------------------------------------------------------------
def _bank(tmp_path, slug, rows):
    d = tmp_path / slug / "ideabank"
    d.mkdir(parents=True, exist_ok=True)
    (d / "items.json").write_text(json.dumps({"items": {str(i): r for i, r in enumerate(rows)}}), encoding="utf-8")


def _primary_world(tmp_path, n_rows, gate_new):
    from contentintel import two_way as TW
    line = TW.keep_from()
    rows = [{"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line + 10, "state": "kept"} for _ in range(n_rows)]
    _bank(tmp_path, "b1", rows)
    TW.rollup(str(tmp_path), ["b1"], "2026-12-20T00:00:00Z")
    (tmp_path / "_shared").mkdir(exist_ok=True)
    if gate_new is not None:
        (tmp_path / "_shared" / "intake_gate_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T00:30:00Z", "counts": {"read": gate_new, "new": gate_new}}}), encoding="utf-8")
    return TW


def test_taken_is_counted_at_the_intake_and_a_difference_from_the_saved_rows_is_a_mismatch(tmp_path):
    TW = _primary_world(tmp_path, 3, 5)                                   # the intake says it stored 5, only 3 rows are saved
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 5, 3, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "the intake stored 5 at its source against 3 saved row(s)" in out and "!! MISMATCH: stored rows and the intake's own count differ" in out
    assert "2 (the intake stored 5" in out


def test_no_source_counter_means_not_measured_never_a_remainder_made_from_the_same_rows(tmp_path):
    TW = _primary_world(tmp_path, 3, None)
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 3, 3, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "NOT MEASURED (the intake counters of this run were not recorded)" in out and "against 3 saved row(s)" not in out


def test_ai_inspiration_counts_only_this_runs_items_and_names_the_older_apart(tmp_path):
    from contentintel import two_way as TW
    (tmp_path / "_shared").mkdir()
    since = "2026-12-20T00:00:00Z"
    (tmp_path / "_shared" / "secondary_intake_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T03:00:00Z", "refs": 4, "counts": {"added": 1, "ambiguous": 1}}}), encoding="utf-8")
    (tmp_path / "_shared" / "inspiration.json").write_text(json.dumps({"items": [{"id": "n1", "found_at": "2026-12-20T02:00:00Z"}, {"id": "o1", "found_at": "2026-10-01T02:00:00Z"}, {"id": "o2", "found_at": "2026-10-02T02:00:00Z"}],
        "pending": [], "set_aside": [{"reason": "not judged: the clock", "at": "2026-12-20T02:30:00Z"}, {"reason": "cut: size", "at": "2026-09-01T00:00:00Z"}]}), encoding="utf-8")
    out = "\n".join(TW.reconcile_lines(TW.SECONDARY, 2, 2, "success", str(tmp_path), since))
    assert "1 item(s) found this run awaiting judgment (+2 older)" in out and "1 set aside this run as never judged or cut for size (+1 older)" in out


# ---- item 6: the route ladder ------------------------------------------------------------------------------------------------------------------------------------------------------
def _capped():
    from contentintel.apify import CappedApify
    calls = []

    class Inner:
        count = 7

        def run(self, actor, payload, max_items=None, **kw):
            calls.append((actor, max_items, kw.get("max_cost_usd")))
            return []

        def run_actor(self, actor, payload):                              # a paid read that does NOT go through run()
            calls.append(("RAW", actor))
            return []
    return CappedApify(Inner(), used=0, cap=1000, feature="collect", usage={}, month="2026-12", today="2026-12-20"), calls


@pytest.mark.parametrize("bad", [0, -1, 0.0, float("nan"), None, "x"])
def test_a_read_without_a_real_cost_ceiling_is_refused_and_nothing_is_asked(bad):
    from contentintel.providers import ProviderConfigError
    capped, calls = _capped()
    with pytest.raises(ProviderConfigError) as e:
        capped.run("a/b", {}, max_items=5, max_cost_usd=bad)
    assert "max_cost_usd" in str(e.value) and calls == [] and capped.lines == []


def test_a_paid_method_on_the_wrapped_pool_cannot_be_reached_around_the_cap_but_plain_data_still_passes():
    from contentintel.providers import ProviderConfigError
    capped, calls = _capped()
    with pytest.raises(ProviderConfigError):
        capped.run_actor("a/b", {})
    assert calls == [] and capped.count == 7


def test_a_reason_that_claims_the_cookie_route_was_tried_is_refused_when_no_cookie_ask_is_recorded_and_allowed_when_it_was():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.require_trigger(True)
    RL.set_trigger("LOGIN_WALL", needs="cookie")
    ok, line = RL.judge_call("voice", "a/b", 5)
    assert not ok and "cookie route was tried first" in line and RL.CALLS[-1]["allowed"] is False
    RL.note_route("cookie")
    RL.set_trigger("LOGIN_WALL", needs="cookie")
    ok, line = RL.judge_call("voice", "a/b", 5)
    assert ok and RL.CALLS[-1]["tried"] == ["cookie"]


def test_the_tried_routes_of_one_read_never_appear_on_the_next_read():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.require_trigger(True)
    RL.note_route("cookie")
    RL.set_trigger("LOGIN_WALL")
    RL.judge_call("voice", "a/b", 5)
    RL.set_trigger("NO_FREE_ROUTE")
    RL.judge_call("voice", "c/d", 5)
    assert RL.CALLS[-1]["tried"] == [] and RL.CALLS[-2]["tried"] == ["cookie"]


def test_a_persistent_lane_starts_each_read_with_no_routes_tried():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.start_read()
    RL.note_route("cookie")
    RL.set_trigger("LOGIN_WALL", persist=True, needs="cookie")
    RL.judge_call("voice", "a/b", 5)
    RL.start_read()
    RL.set_trigger("NO_FREE_ROUTE", persist=True)
    RL.judge_call("voice", "c/d", 5)
    RL.end_lane()
    assert [c["tried"] for c in RL.CALLS[-2:]] == [["cookie"], []]


# ---- item 7: the AI-secondary embedding match is judged; the dry run says what the picture layer did ---------------------------------------------------------------------------------
def _ai_world(monkeypatch, sim):
    from contentintel import dupgate as DG
    orig_init = DG.Gate.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        self.emb = object()                                              # the embedding layer is "on"
    monkeypatch.setattr(DG.Gate, "__init__", init)
    monkeypatch.setattr(DG.Gate, "embedding_best", lambda self, item: ("IB-0001", sim) if "IB-0001" in self.items else (None, 0.0))
    bank = {"next": 100, "items": {"IB-0001": {"id": "IB-0001", "title": "t", "text": "", "url": "", "handle": "", "metrics": {}, "state": "kept", "platform": "tiktok", "kind": "social post",
            "source_item_id": "tiktok:1", "fingerprint": "", "approved": False, "assets": [], "media_url": "", "mechanism": "quiet reveal of a surprise gift", "hook_line": "unwrap slowly", "concept": "gift"}}}
    ref = {"id": "r9", "title": "ref r9", "source": "x", "url": "https://example.com/r9", "mechanism": {"hook": "zebra quantum harbour lantern", "fit": 80, "why": "w", "structure": "s", "format": "f"},
           "marketing": {"score": 80}, "adapted": {"b1": {"hook": "zebra quantum harbour lantern", "concept": "orbit marmalade violin cascade"}}}
    return bank, ref


@pytest.mark.parametrize("sim, label", [(0.97, "exact band"), (0.88, "ambiguous band")])
def test_an_ai_scout_embedding_match_is_judged_same_rejects_different_stores_and_no_answer_stores_labelled(monkeypatch, sim, label):
    from contentintel import ai_secondary as AS
    asked = []
    bank, ref = _ai_world(monkeypatch, sim)
    new, c = AS.intake(bank, [ref], "b1", "2026-12-20T10:00:00Z", judge=lambda a, b: asked.append(1) or True)
    assert asked == [1] and new == [] and c["added"] == 0 and c["same_mechanism"] == 1, label
    bank, ref = _ai_world(monkeypatch, sim)
    new, c = AS.intake(bank, [ref], "b1", "2026-12-20T10:00:00Z", judge=lambda a, b: False)
    assert len(new) == 1 and c["added"] == 1 and c["same_mechanism"] == 0
    bank, ref = _ai_world(monkeypatch, sim)
    new, c = AS.intake(bank, [ref], "b1", "2026-12-20T10:00:00Z", judge=None)           # no judge: never rejected on the score alone
    assert len(new) == 1 and c["added"] == 1 and c["ambiguous"] == 1 and c["same_mechanism"] == 0


def test_an_embedding_ambiguous_match_is_not_lifted_to_a_rejection_by_the_word_overlap_line(monkeypatch):
    from contentintel import dupgate as DG
    bank, _ref = _ai_world(monkeypatch, 0.88)
    g = DG.Gate(bank, {**DG.DEFAULTS, "semantic_duplicate": 0.1})            # a LOW overlap line: before the fix 0.88 >= it turned an ambiguous embedding match into an exact one
    v = g.classify_mechanism({"mechanism": "zebra quantum harbour lantern", "hook_line": "orbit marmalade violin cascade", "concept": "x"}, None)
    assert v.kind == "ambiguous" and "embedding" in v.layer


def test_a_dry_run_says_the_picture_layer_did_not_run(store, swov):
    import tests.test_followup72 as T72
    from contentintel import ideabank as IB
    T72.seeded(store)
    _new, lines = IB.run_ideabank(swov, store, settings=T72._S, now=T72._NOW, claude=None, drive=None, get=T72.getter(), budget=IB.ClaudeBudget(store, T72._NOW, 10), dry_run=True)
    pic = [str(x) for x in lines if "picture hash (duplicate layer 3)" in str(x)]
    assert len(pic) == 1 and "NOT RUN in a dry run" in pic[0] and "0 picture(s) hashed" not in pic[0]


# ---- item 8: yield and real spend -------------------------------------------------------------------------------------------------------------------------------------------------------------
def _ladder(call_costs, rows_back=2):
    """Run ONE ladder read whose `call` makes the given runs (each a usageTotalUsd or None) and returns rows_back rows."""
    from contentintel import apify as AP, route_ladder as RL
    RL.reset_run()
    RL.set_trigger("LOGIN_WALL")
    RL.require_trigger(True)

    def call(actor, payload, max_items=None, max_cost_usd=None):
        for c in call_costs:
            AP._note_run_cost({"id": "r", "usageTotalUsd": c})
        return [{"id": str(i), "url": f"https://www.instagram.com/p/{i}/"} for i in range(rows_back)]
    AP._ladder_run(call, "a/b", {"q": "x"}, 5, 1.0)
    return RL.CALLS[-1]


def test_every_run_of_a_split_or_failover_read_is_added_to_the_real_spend():
    c = _ladder([0.02, 0.031])                                            # two runs for one read (a failover or a split)
    assert round(c["real_usd"], 4) == 0.051


def test_a_run_with_no_reported_cost_makes_the_whole_read_estimated_never_half_real():
    c = _ladder([0.02, None])
    assert "real_usd" not in c or c["real_usd"] is None


def test_a_reported_zero_with_items_back_is_a_stale_zero_and_is_estimated_not_recorded_as_free():
    c = _ladder([0.0])
    assert "real_usd" not in c or c["real_usd"] is None


def test_a_failed_run_that_was_still_charged_is_counted(monkeypatch):
    from contentintel import apify as AP, route_ladder as RL
    RL.reset_run()
    RL.set_trigger("LOGIN_WALL")
    RL.require_trigger(True)

    def call(actor, payload, max_items=None, max_cost_usd=None):
        AP._note_run_cost({"id": "r", "usageTotalUsd": 0.04})
        raise AP.ProviderError("the actor run r ended FAILED")
    with pytest.raises(AP.ProviderError):
        AP._ladder_run(call, "a/b", {"q": "x"}, 5, 1.0)
    assert round(RL.CALLS[-1]["real_usd"], 4) == 0.04


def test_an_apportioned_actor_share_is_printed_but_never_recorded_in_the_yield_ledger(tmp_path, monkeypatch):
    from contentintel import two_way as TW, route_ladder as RL
    monkeypatch.delenv("CONTENTINTEL_YIELD_FILE", raising=False)
    RL.reset_run()
    __import__("conftest").reset_provenance()
    since = "2026-12-20T00:00:00Z"
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "apify_runs.json").write_text(json.dumps([{"at": "2026-12-20T01:00:00Z", "feature": "collect", "actor": "x/y", "reason": "LOGIN_WALL", "allowed": True, "asked": 5, "read": 5, "usd": 0.05, "usd_real": True}]), encoding="utf-8")
    out = "\n".join(TW.method_accounting(str(tmp_path), {TW.PRIMARY: [5, 2], TW.SECONDARY: [0, 0]}, since, env={}))
    assert "APPORTIONED" in out and "never teaches the throttle" in out
    assert "collect/x/y" not in json.loads((tmp_path / "yield_ledger.json").read_text())      # method/<way> is recorded (and lives in THIS data folder); the guessed actor share is not


def test_the_yield_ledger_is_written_in_the_data_folder_the_caller_names_and_the_env_override_still_wins(tmp_path, monkeypatch):
    from contentintel import yield_ledger as YL
    monkeypatch.delenv("CONTENTINTEL_YIELD_FILE", raising=False)
    YL.bind(str(tmp_path / "d1"))
    YL.record("s", 3, 1)
    assert (tmp_path / "d1" / "yield_ledger.json").exists()
    monkeypatch.setenv("CONTENTINTEL_YIELD_FILE", str(tmp_path / "env.json"))
    YL.record("s", 3, 1)
    assert (tmp_path / "env.json").exists()
    YL.bind("")


# ---- item 9: the gateway's per-step account crosses processes, ignores probes and is reset in production --------------------------------------------------------------------------------
def _decide(feature="collect", live=True):
    from contentintel import apify_gateway as GW
    __import__("conftest").reset_live()
    cfg = dict(GW.load_config(), live_total=False)                       # no key can be read in a test: every decision is on the FALLBACK basis
    return GW.preflight(feature, 10, {}, "2026-12", "2026-12-20", cfg)


def test_the_gateway_decisions_of_one_process_are_read_by_the_summary_of_another(tmp_path):
    from contentintel import apify_gateway as GW
    GW.reset_run()
    _decide("collect")
    _decide("voice")
    assert GW.persist_steps(str(tmp_path), "2026-12-20T10:00:00Z") == 2
    GW.reset_run()                                                       # the summary is another process: nothing in memory
    out = "\n".join(GW.step_reconcile_lines(str(tmp_path), "2026-12-20T09:00:00Z"))
    assert "2 gateway decision(s)" in out and "collect:" in out and "voice:" in out
    assert "no gateway decision" in "\n".join(GW.step_reconcile_lines(str(tmp_path), "2026-12-21T00:00:00Z"))         # an older run's decisions are not this run's


def test_an_acceptance_probe_is_not_counted_as_a_step_of_the_run():
    from contentintel import apify_gateway as GW, route_ladder as RL
    GW.reset_run()
    RL.set_trigger("ACCEPTANCE_PROBE")
    _decide("acceptance")
    RL.end_lane()
    assert GW._STEPS == []
    _decide("collect")
    assert len(GW._STEPS) == 1


def test_a_production_run_start_clears_the_gateway_decisions_of_the_one_before():
    from contentintel import apify_gateway as GW, route_ladder as RL
    GW.reset_run()
    _decide("collect")
    assert GW._STEPS
    RL.reset_run()                                                       # cli.main calls this at the start of every command
    assert GW._STEPS == []


def test_a_fallback_decision_in_any_process_makes_the_collect_summary_partly(tmp_path, monkeypatch):
    from contentintel import apify_gateway as GW, two_way as TW
    monkeypatch.delenv("CONTENTINTEL_YIELD_FILE", raising=False)
    GW.reset_run()
    _decide("collect", live=False)
    GW.persist_steps(str(tmp_path), "2026-12-20T10:00:00Z")
    GW.reset_run()
    out = "\n".join(TW.method_accounting(str(tmp_path), {TW.PRIMARY: [0, 0], TW.SECONDARY: [0, 0]}, "2026-12-20T09:00:00Z", env={}))
    assert "RESULT PARTLY: 1 gateway decision(s) of this run were made on the FALLBACK cap" in out and "apify step reconcile: 1 gateway decision(s)" in out


# ---- item 10: the Inspiration pending list ---------------------------------------------------------------------------------------------------------------------------------------------
def _ins(monkeypatch, n, extra=None, previous_extra=None):
    import tests.test_followup72 as T72
    INS, cfg, client, previous = T72._ins_world(monkeypatch, n, previous_extra=previous_extra)
    previous["pending"] += extra or []
    return INS, cfg, client, previous


_MECH = {"fit": 0.9, "why": "w", "hook": "h", "format": "f", "structure": "s", "emotion": "e", "occasions": "o"}


def _run(INS, cfg, client, previous, **kw):
    return INS.run(cfg, client, [], [{"slug": "b", "name": "B"}], "2026-12-20T00:00:00Z", previous=previous, **kw)


def test_a_pending_entry_with_nan_infinity_a_boolean_an_out_of_range_fit_no_title_or_a_twin_is_not_resumed_and_is_named(monkeypatch):
    bad = [{"ref": {"id": "n1", "title": "t"}, "mech": {**_MECH, "fit": float("nan")}}, {"ref": {"id": "n2", "title": "t"}, "mech": {**_MECH, "fit": float("inf")}},
           {"ref": {"id": "n3", "title": "t"}, "mech": {**_MECH, "fit": True}}, {"ref": {"id": "n4", "title": "t"}, "mech": {**_MECH, "fit": 7}},
           {"ref": {"id": "n5"}, "mech": _MECH}, {"ref": {"id": "r0", "title": "twin", "url": "uz"}, "mech": _MECH}]
    INS, cfg, client, previous = _ins(monkeypatch, 1, bad)                    # r0 is already pending: the sixth entry is a twin
    rec, lines = _run(INS, cfg, client, previous)
    ids = {q["ref"]["id"] for q in rec["pending"]}
    assert ids == {"r0"} and not ids & {"n1", "n2", "n3", "n4", "n5"}
    assert any("6 of the 7 pending reference(s)" in l and "1 saved twice" in l for l in lines)


def test_a_pending_reference_whose_address_was_kept_or_set_aside_since_is_not_resumed(monkeypatch):
    INS, cfg, client, previous = _ins(monkeypatch, 2, None, {"items": [{"id": "other-id", "url": "u0"}], "set_aside": [{"id": "x", "url": "u1", "reason": "rejected", "at": "2026-12-19T00:00:00Z"}]})
    rec, lines = _run(INS, cfg, client, previous)
    assert not {q["ref"]["id"] for q in rec["pending"]} & {"r0", "r1"}        # same address as a kept / a rejected one, different id
    assert any("2 pending reference(s) were already kept or set aside" in l for l in lines)


def test_a_pending_reference_under_this_runs_fit_line_is_not_resumed(monkeypatch):
    INS, cfg, client, previous = _ins(monkeypatch, 2)
    cfg["min_fit"] = 0.95                                                      # the owner raised the line above the saved verdict of 0.9
    rec, _lines = _run(INS, cfg, client, previous)
    assert rec["pending"] == []


def test_the_carry_limit_is_said_once_per_run_not_at_every_checkpoint(monkeypatch):
    import tests.test_followup72 as T72
    INS, cfg, client, previous = _ins(monkeypatch, 4)
    monkeypatch.setattr(INS, "PENDING_CAP", 1)
    saves = []
    _rec, lines = _run(INS, cfg, client, previous, checkpoint=lambda items, aside, progress=None: saves.append(1))
    said = [l for l in lines if "beyond the carry limit of 1 are NOT carried" in l]
    assert len(saves) >= 2 and len(said) == 1, (len(saves), len(said))
    assert T72 is not None


# ---- item 12: the story refresh retry --------------------------------------------------------------------------------------------------------------------------------------------------------
def _retry_world(tmp_path, entries):
    from test_stage2 import reg
    r = reg(tmp_path)
    f = Path(r.path).parent / "refresh_retry.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(entries), encoding="utf-8")
    return r, f


def test_a_page_inside_its_backoff_is_not_fetched_and_one_past_it_is(tmp_path):
    from test_stage2 import NAME, search_for, Claude
    from contentintel import story_refresh as SR
    now = "2026-11-17T08:00:00Z"
    r, f = _retry_world(tmp_path, {"https://news.example/w": {"attempts": 2, "last": "2026-11-17T04:00:00Z", "reason": "x"},      # waits 6 h after the 2nd failure: 2 h in, still waiting
                                   "https://news.example/d": {"attempts": 2, "last": "2026-11-17T00:00:00Z", "reason": "x"}})     # 8 h in: due
    fetched = []
    SR.run(r, NAME, [], search=search_for(["https://news.example/w"]), get=lambda u: fetched.append(u) or "", claude=Claude([]), now=now, max_queries=1)
    assert fetched == ["https://news.example/d"]


def test_an_entry_whose_time_cannot_be_read_waits_from_now_instead_of_being_due_for_ever(tmp_path):
    from test_stage2 import NAME, search_for, Claude
    from contentintel import story_refresh as SR
    r, f = _retry_world(tmp_path, {"https://news.example/m": {"attempts": 3, "last": "garbage", "reason": "x"}})
    fetched = []
    SR.run(r, NAME, [], search=search_for([]), get=lambda u: fetched.append(u) or "", claude=Claude([]), now="2026-11-17T08:00:00Z", max_queries=1)
    assert fetched == []                                                                       # attempt 3 waits 24 h: from now
    assert json.loads(f.read_text())["https://news.example/m"]["last"] == "2026-11-17T08:00:00Z"


def test_a_failed_save_of_the_retry_list_is_said_in_the_report_and_on_the_log(tmp_path, monkeypatch, capsys):
    from test_stage2 import reg, NAME, search_for, Claude, AT
    from contentintel import story_refresh as SR
    r = reg(tmp_path)

    def boom(self, *a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(Path, "write_text", boom)
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/e"]), get=lambda u: "", claude=Claude([]), now=AT, max_queries=1)
    monkeypatch.undo()
    assert rep["retry_save_failed"] >= 1 and any("the retry list could not be saved" in n for n in rep["notes"])
    assert "the retry list could not be saved" in capsys.readouterr().out


def test_a_page_with_almost_no_text_is_a_failed_read_retried_never_marked_read(tmp_path):
    from test_stage2 import reg, NAME, search_for, Claude, AT
    from contentintel import story_refresh as SR
    r = reg(tmp_path)
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/s"]), get=lambda u: "<html><body>Please enable JavaScript</body></html>", claude=Claude([]), now=AT, max_queries=1)
    assert "https://news.example/s" not in r.refresh_seen() and rep["retry_failed"] == 1 and rep["rejected"] == []
    long_page = "<html><body>" + ("Swoveralls makes warm overalls for the winter. " * 12) + "</body></html>"
    r2 = reg(tmp_path / "x")
    rep2 = SR.run(r2, NAME, [], search=search_for(["https://news.example/l"]), get=lambda u: long_page, claude=Claude([]), now=AT, max_queries=1)
    assert rep2["retry_failed"] == 0 and "https://news.example/l" in r2.refresh_seen()           # a real page is read as before


def test_an_entry_that_failed_once_and_was_never_retried_does_not_expire_but_a_retried_idle_one_does():
    from contentintel import story_refresh as SR
    now = "2026-12-20T00:00:00Z"
    due, waiting, expired, exhausted = SR.retry_due({"https://a/1": {"attempts": 1, "last": "2026-01-01T00:00:00Z"}, "https://a/2": {"attempts": 2, "last": "2026-01-01T00:00:00Z"}}, now)
    assert expired == ["https://a/2"] and due == ["https://a/1"]


# ---- item 13: queue-watch (the real steps run against a recording fake gh) ---------------------------------------------------------------------------------------------------------------
import subprocess as _sp  # noqa: E402


def _fake_gh73(tmp_path, answers, fail_api=(), fail_run=False):
    """A `gh` that LOGS every request, answers by endpoint (one string per page; `@jq` narrows by a word of the --jq filter), and fails what it is told to."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    cfg = {"answers": answers, "fail_api": list(fail_api), "fail_run": fail_run, "log": str(tmp_path / "requests.log")}
    (tmp_path / "gh.json").write_text(json.dumps(cfg), encoding="utf-8")
    g = bin_dir / "gh"
    g.write_text('''#!/usr/bin/env python3
import json, os, sys
cfg = json.load(open(os.environ["FAKE_GH"]))
a = sys.argv[1:]
open(cfg["log"], "a").write(" ".join(a) + "\\n")
if a[:2] == ["workflow", "run"]:
    if cfg["fail_run"]:
        sys.stderr.write("HTTP 403 workflow cannot be dispatched")
        sys.exit(1)
    sys.exit(0)
ep = a[1]
for bad in cfg["fail_api"]:
    if bad in ep:
        sys.stderr.write("HTTP 502 simulated")
        sys.exit(1)
jq = a[a.index("--jq") + 1] if "--jq" in a else ""
for key, pages in cfg["answers"].items():
    base, _, sub = key.partition("@")
    if base in ep and (not sub or sub in jq):
        pages = pages if isinstance(pages, list) else [pages]
        for page in (pages if "--paginate" in a else pages[:1]):
            if page != "":
                print(page)
        sys.exit(0)
sys.exit(0)
''', encoding="utf-8")
    g.chmod(0o755)
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH": str(tmp_path / "gh.json"), "RUNNER_TEMP": str(tmp_path / "rt"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "REPO": "o/r", "GH_TOKEN": "x"}


def _qw_run(tmp_path, step_prefix, env, pre=None):
    wf = _wf("queue-watch.yml")
    run = next(st["run"] for st in wf["jobs"]["watch"]["steps"] if str(st.get("name", "")).startswith(step_prefix))
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    if not (work / ".github").exists():
        os.symlink(ROOT / ".github", work / ".github")
    (tmp_path / "rt" / "qw").mkdir(parents=True, exist_ok=True)
    (work / "step.sh").write_text(run)
    if pre:
        for name, text in pre.items():
            (tmp_path / "rt" / "qw" / name).write_text(text)
    return _sp.run(["bash", "step.sh"], cwd=work, capture_output=True, text=True, env={**os.environ, **env})


def test_the_lost_run_step_asks_for_cancelled_runs_since_48_hours_with_every_page(tmp_path):
    env = _fake_gh73(tmp_path, {"runs?status=cancelled": ["1\tBrand fix\t3\tschedule\t2020-01-01T00:00:00Z", "2\tCollect\t4\tworkflow_dispatch\t2020-01-01T00:00:00Z"], "/jobs": "0"})
    r = _qw_run(tmp_path, "List the runs", env)
    log = (tmp_path / "requests.log").read_text()
    first = log.splitlines()[0]
    assert "status=cancelled" in first and "per_page=100" in first and "created=>=" in first and "--paginate" in first
    assert "LOST: Brand fix #3" in r.stdout and "LOST: Collect #4" in r.stdout                  # page 2 is read too


def test_one_steps_failed_call_is_not_counted_against_the_next_steps_verdict(tmp_path):
    env = _fake_gh73(tmp_path, {}, fail_api=["status=cancelled"])
    _qw_run(tmp_path, "List the runs", env)                                                    # the lost-run list fails
    assert (tmp_path / "rt" / "qw" / "apifail-list.txt").read_text().strip()
    r = _qw_run(tmp_path, "Name what every waiting run", env | {"RUNNER_LIMIT": "20"})
    assert r.returncode == 0 and "could not be read in full" not in r.stdout                  # the stall verdict read the queue fine: it does not inherit the other step's failure
    assert not (tmp_path / "rt" / "qw" / "apifail-stall.txt").read_text().strip()


def test_busy_is_read_across_all_statuses_and_pages_so_a_busy_workflow_is_not_started_a_second_time(tmp_path):
    env = _fake_gh73(tmp_path, {"status=in_progress": ["0", "1"], "status=queued": "0", "status=waiting": "0", "status=pending": "0"})
    _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    log = (tmp_path / "requests.log").read_text()
    assert all(f"status={st}&per_page=100" in log for st in ("queued", "in_progress", "waiting", "pending")) and "workflow run" not in log      # page 2 of in_progress held a run: not started again


def test_a_restart_that_fails_is_named_and_fails_the_job(tmp_path):
    env = _fake_gh73(tmp_path, {}, fail_run=True)
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert r.returncode == 1 and "RESTART FAILED: Brand fix: gh workflow run said: HTTP 403" in r.stdout
    assert "RESULT PARTLY: a lost scheduled run could NOT be started again" in (tmp_path / "summary.md").read_text()


def test_a_busy_check_that_could_not_be_read_does_not_start_the_run_blind_and_says_so(tmp_path):
    env = _fake_gh73(tmp_path, {}, fail_api=["status=queued"])
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert r.returncode == 1 and "NOT STARTED AGAIN: Brand fix" in r.stdout and "workflow run" not in (tmp_path / "requests.log").read_text()


def test_a_healthy_restart_still_starts_the_lost_scheduled_run_once(tmp_path):
    env = _fake_gh73(tmp_path, {})
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\nBrand fix\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert r.returncode == 0 and (tmp_path / "requests.log").read_text().count("workflow run Brand fix") == 1
    assert "STARTED AGAIN by this watcher (scheduled runs only, one per workflow): Brand fix;" in (tmp_path / "summary.md").read_text()


# ---- item 14: the config audit ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_two_loaders_with_the_same_function_name_are_judged_one_by_one(tmp_path):
    from contentintel import config_audit as CA
    y = tmp_path / "x.yaml"
    y.write_text("a: 1\nb: 2\n", encoding="utf-8")

    def load_config(path):                                                # reads the file
        return yaml.safe_load(open(path))

    def other_load_config(path):                                          # gives nothing on the unchanged file
        return {}
    other_load_config.__name__ = "load_config"                            # the SAME name as the good one
    res = CA._sweep_file("x.yaml", y, [load_config, other_load_config], {"a": 1, "b": 2})
    assert sorted(res["proved"]) == ["a", "b"]                            # the good loader still proves both keys: the empty one was dropped alone
    assert len(res["problems"]) == 1 and "returns nothing" in res["problems"][0]


def test_the_middle_entry_of_a_long_list_is_swept_too():
    from contentintel import config_audit as CA
    paths = [p for p, _v in CA._leaves({"k": list(range(9))}) if len(p) == 2]
    assert [p[1] for p in paths] == list(range(9))                        # FOLLOW-UP 74 item 14: EVERY entry (the old first-three/middle/last sample let entry 3 go unproved)


def test_a_middle_list_entry_that_no_loader_reads_is_named_unread(tmp_path):
    from contentintel import config_audit as CA
    y = tmp_path / "x.yaml"
    raw = {"k": [1, 2, 3, 4, 5, 6, 7, 8, 9]}
    y.write_text(yaml.safe_dump(raw), encoding="utf-8")

    def load(path):                                                        # reads every entry except the middle one
        d = yaml.safe_load(open(path))["k"]
        return [x for i, x in enumerate(d) if i != 4]
    res = CA._sweep_file("x.yaml", y, [load], raw)
    assert "k.4" in res["unread"] and "k.8" in res["proved"] and "k.0" in res["proved"]


def test_what_a_loader_registers_in_ANOTHER_module_is_put_back_too():
    import types
    from contentintel import config_audit as CA
    other = types.ModuleType("contentintel._iso_other")
    other.REGISTRY = {"a": 1}
    sys.modules["contentintel._iso_other"] = other
    own = types.ModuleType("contentintel._iso_own")
    sys.modules["contentintel._iso_own"] = own
    try:
        def load():
            other.REGISTRY["leak"] = 2                                     # a side effect in a module the loader imports, not in the loader's own module
            other.STATE = "dirty"
        CA._isolated([own], load)
        assert other.REGISTRY == {"a": 1} and not hasattr(other, "STATE")
    finally:
        sys.modules.pop("contentintel._iso_other", None)
        sys.modules.pop("contentintel._iso_own", None)


def test_a_raw_read_proof_needs_every_word_of_the_path_and_the_exact_file_name(tmp_path, monkeypatch):
    from contentintel import config_audit as CA
    (tmp_path / "contentintel").mkdir()
    (tmp_path / "contentintel" / "m.py").write_text('import yaml\n\n\ndef f():\n    cfg = yaml.safe_load(open("x.yaml"))\n    return cfg.get("depth")\n')                      # reads depth, never the parent 'a'
    (tmp_path / "contentintel" / "n.py").write_text('import yaml\n\n\ndef f():\n    cfg = yaml.safe_load(open("old_x.yaml.bak"))\n    return cfg.get("a").get("depth")\n')            # reads the path, opens a DIFFERENT file
    (tmp_path / "contentintel" / "ok.py").write_text('import yaml\n\n\ndef f():\n    cfg = yaml.safe_load(open("config/x.yaml"))\n    return cfg.get("a").get("depth")\n')
    for src, expect_bad in (("m", True), ("n", True), ("ok", False)):
        monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", "a.depth"): f"contentintel/{src}.py"})
        assert bool(CA.raw_read_problems(tmp_path)) is expect_bad, src


# ---- item 15: result-first ----------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _guard_run(tmp_path, wf, job, status, steps):
    guard = next(s for s in _wf(wf)["jobs"][job]["steps"] if str(s.get("name", "")).startswith("Result guard"))
    summary = tmp_path / "summary.md"
    summary.write_text("")
    r = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": status, "STEPS_JSON": json.dumps(steps), "GITHUB_STEP_SUMMARY": str(summary)})
    return r


def test_partly_is_red_in_every_guard_of_every_workflow(tmp_path):
    n = 0
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(f.read_text(encoding="utf-8"))
        for job in wf["jobs"]:
            r = _guard_run(tmp_path, f.name, job, "success", {"coe": {"outcome": "failure", "conclusion": "success"}})
            ok = _guard_run(tmp_path, f.name, job, "success", {"fine": {"outcome": "success", "conclusion": "success"}})
            assert r.returncode == 1 and "RESULT PARTLY" in r.stdout, (f.name, job)
            assert ok.returncode == 0, (f.name, job)                                           # a clean job stays green
            n += 1
    assert n >= 48


def _needs(needs, wf_file="", extra_env=None, raw=None):
    env = {**os.environ, "NEEDS_JSON": json.dumps({k: {"result": v} for k, v in needs.items()}) if raw is None else raw}
    env.pop("GITHUB_WORKFLOW_REF", None)
    env.pop("WORKFLOW_FILE", None)
    if wf_file:
        env["WORKFLOW_FILE"] = str(wf_file)
    env.update(extra_env or {})
    if raw == "__unset__":
        env.pop("NEEDS_JSON")
    r = _sp.run(["python3", str(ROOT / ".github" / "scripts" / "needs-verdict.py")], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout


@pytest.mark.parametrize("raw", ["", "{}", "   ", "not json", "[]", "__unset__"])
def test_an_empty_or_unreadable_needs_context_fails_the_closing_job(raw):
    rc, out = _needs({}, raw=raw)
    assert rc == 1 and "read NO job results" in out


def test_a_skipped_job_is_blamed_only_on_the_failed_job_it_depends_on(tmp_path):
    wf = tmp_path / "w.yml"
    wf.write_text("jobs:\n  a: {}\n  b:\n    needs: [a]\n  c: {}\n  d:\n    needs: [c]\n  e:\n    needs: [d]\n  verdict:\n    needs: [a, b, c, d, e]\n", encoding="utf-8")
    rc, out = _needs({"a": "failure", "b": "skipped", "c": "failure", "d": "skipped", "e": "skipped"}, wf)
    assert rc == 1
    assert "job b was SKIPPED because job a ended failure" in out and "job d was SKIPPED because job c ended failure" in out
    assert "job e was SKIPPED because job c ended failure" in out                            # transitive: e needs d needs c
    assert "job b was SKIPPED because job a, c" not in out and "job d was SKIPPED because job a" not in out
    rc2, out2 = _needs({"a": "failure", "b": "skipped", "c": "success", "d": "success", "e": "skipped"}, wf)
    assert "job b was SKIPPED because job a" in out2 and "job e" not in out2                  # e is skipped by its own condition, not downstream of the failure


def test_when_the_workflow_file_cannot_be_read_the_blame_is_said_not_to_be_narrowed(tmp_path):
    rc, out = _needs({"a": "failure", "b": "skipped"}, tmp_path / "missing.yml")
    assert rc == 1 and "the blame is NOT narrowed" in out


def test_the_mpt_deploy_workflow_has_a_closing_check_that_needs_exactly_one_of_its_two_jobs_to_have_run(tmp_path):
    wf = _wf("mpt-deploy.yml")
    assert set(wf["jobs"]["verdict"]["needs"]) == {"notice", "deploy"} and wf["jobs"]["verdict"]["if"].replace(" ", "") == "${{always()}}"
    run = next(st["run"] for st in wf["jobs"]["verdict"]["steps"] if str(st.get("name", "")).startswith("Name every job"))
    work = tmp_path / "w"
    work.mkdir()
    os.symlink(ROOT / ".github", work / ".github")
    (work / "s.sh").write_text(run)

    def go(needs):
        return _sp.run(["bash", "s.sh"], cwd=work, capture_output=True, text=True, env={**os.environ, "NEEDS_JSON": json.dumps({k: {"result": v} for k, v in needs.items()}), "WORKFLOW_FILE": str(ROOT / ".github/workflows/mpt-deploy.yml"), "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md")})
    assert go({"notice": "success", "deploy": "skipped"}).returncode == 0                      # the OFF notice ran: fine
    assert go({"notice": "skipped", "deploy": "success"}).returncode == 0
    bad = go({"notice": "skipped", "deploy": "failure"})
    assert bad.returncode == 1 and "job deploy ended failure" in bad.stdout
    none = go({"notice": "skipped", "deploy": "skipped"})
    assert none.returncode == 1 and "0 of the two jobs" in none.stdout


# ---- item 16: the wiring audit (qualified dynamic / workflow / method uses, transitive deadness) -------------------------------------------------------------------------------
def _wa(tmp_path, monkeypatch, files, workflow=""):
    import tests.test_followup72 as T72
    WA = T72._mini_pkg(tmp_path, monkeypatch, files)
    if workflow:
        d = tmp_path / ".github" / "workflows"
        d.mkdir(parents=True)
        (d / "w.yml").write_text(workflow)
    for c in (WA._CACHE, WA._AST, WA._GRAPH, WA._BASES):
        c.clear()
    return WA


def _dead(WA):
    return {(m, q) for m, q, _k, _w in WA.dead_functions()}


def test_a_word_and_a_bracket_in_a_workflow_no_longer_keep_a_function_alive_but_a_qualified_import_does(tmp_path, monkeypatch):
    wf = "jobs:\n  a:\n    steps:\n      - run: |\n          python -c 'import json; print(json.dumps({}))'\n          python -c 'from contentintel.a import used_in_wf; used_in_wf()'\n"
    WA = _wa(tmp_path, monkeypatch, {"a.py": "def dumps(x):\n    return x\n\n\ndef used_in_wf():\n    return 1\n", "main.py": "def main():\n    return 1\n"}, wf)
    dead = _dead(WA)
    assert ("a", "dumps") in dead and ("a", "used_in_wf") not in dead          # `json.dumps(` in the workflow is not a use of a.dumps


def test_a_getattr_keeps_a_definition_alive_only_when_it_is_made_from_live_code(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {"a.py": "def by_name():\n    return 1\n\n\ndef by_dead_name():\n    return 2\n",
                                     "b.py": "def never_called(m):\n    return getattr(m, 'by_dead_name')\n",
                                     "main.py": "from . import a\n\n\ndef main():\n    return getattr(a, 'by_name')()\n"})
    dead = _dead(WA)
    assert ("a", "by_name") not in dead and ("a", "by_dead_name") in dead and ("b", "never_called") in dead


def test_a_method_read_only_from_dead_code_or_tests_is_dead_and_one_read_from_live_code_is_used(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {"a.py": "class K:\n    def used(self):\n        return 1\n\n    def only_dead_reads(self):\n        return 2\n\n    def only_tests(self):\n        return 3\n",
                                     "b.py": "def dead_caller(k):\n    return k.only_dead_reads()\n",
                                     "main.py": "from .a import K\n\n\ndef main():\n    return K().used()\n"}) 
    dead = _dead(WA)
    assert ("a", "K.used") not in dead and ("a", "K.only_dead_reads") in dead and ("a", "K.only_tests") in dead


def test_a_function_used_only_by_dead_functions_is_dead_and_is_covered_by_the_decision_on_the_root(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {"a.py": "def root():\n    return helper()\n\n\ndef helper():\n    return leaf()\n\n\ndef leaf():\n    return 1\n\n\ndef live():\n    return 2\n",
                                     "main.py": "from .a import live\n\n\ndef main():\n    return live()\n"})
    dead = WA.dead_functions()
    assert {(m, q) for m, q, _k, _w in dead} == {("a", "root"), ("a", "helper"), ("a", "leaf")}      # the old count saw root->helper->leaf as three used names
    trans = {(m, q): who for m, q, who in WA.transitive_dead(dead)}
    assert trans[("a", "helper")] == ["a.root"] and trans[("a", "leaf")] == ["a.helper"]
    assert WA.covered(dead, {"a.root"}) == {"a.root", "a.helper", "a.leaf"}                               # one decision on the root covers the chain
    assert WA.covered(dead, set()) == set()                                                                 # no decision: nothing is covered


def test_two_dead_functions_that_only_call_each_other_are_both_dead(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {"a.py": "def ping():\n    return pong()\n\n\ndef pong():\n    return ping()\n", "main.py": "def main():\n    return 1\n"})
    assert _dead(WA) == {("a", "ping"), ("a", "pong")}


def test_the_real_repository_audit_is_partly_never_failed_and_never_passed_and_every_dead_definition_is_covered(capsys):
    from contentintel import wiring_audit as WA
    assert WA.main() == 0                                                  # one full audit of the real package (about a minute)
    out = capsys.readouterr().out
    assert "RESULT: PARTLY" in out and "RESULT: PASSED" not in out and "RESULT: FAILED" not in out and "ALLOW-LIST:" not in out and "NOT WIRED" not in out


@pytest.fixture(autouse=True)
def _wiring_caches_clean_73():
    from contentintel import wiring_audit as WA
    for c in (WA._CACHE, WA._AST, WA._GRAPH, WA._BASES):
        c.clear()
    yield
    for c in (WA._CACHE, WA._AST, WA._GRAPH, WA._BASES):
        c.clear()


# ---- item 18: traces (attribution by the actual write, path, schema, freshness) -----------------------------------------------------------------------------------------------------------
def test_a_module_is_the_writer_of_the_file_its_write_is_aimed_at_not_of_one_it_only_reads_in_the_same_function(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {
        "mix.py": "import json\n\n\ndef sync(p):\n    old = json.loads((p / 'source.json').read_text())\n    (p / 'result.json').write_text(json.dumps(old))\n",
        "viavar.py": "import json\n\n\ndef keep(p, d):\n    target = p / 'held.json'\n    target.write_text(json.dumps(d))\n",
        "viaconst.py": "import json\nNAME = 'named.jsonl'\n\n\ndef keep(p, d):\n    out = open(p / NAME, 'a')\n    out.write(json.dumps(d))\n",
        "reads.py": "import json\n\n\ndef look(p):\n    x = json.loads((p / 'only_read.json').read_text())\n    print(x)\n",
        "main.py": "from . import mix, viavar, viaconst, reads\n\n\ndef main(p):\n    mix.sync(p)\n    viavar.keep(p, {})\n    viaconst.keep(p, {})\n    reads.look(p)\n"})
    assert WA._derived_trace_names("mix") == {"result.json"}                              # the old rule also named source.json
    assert WA._derived_trace_names("viavar") == {"held.json"}
    assert WA._derived_trace_names("viaconst") == {"named.jsonl"}
    assert WA._derived_trace_names("reads") == set()


def _trace_world(tmp_path, monkeypatch, data_files):
    WA = _wa(tmp_path, monkeypatch, {"w.py": "import json\n\n\ndef save(p, d):\n    (p / 'made.json').write_text(json.dumps(d))\n", "main.py": "from . import w\n\n\ndef main(p):\n    return w.save(p, {})\n"})
    data = tmp_path / "data"
    for rel, text, age_days in data_files:
        f = data / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        t = __import__("time").time() - age_days * 86400
        os.utime(f, (t, t))
    return WA, data


def test_a_fresh_valid_file_at_an_accepted_path_is_traced(tmp_path, monkeypatch):
    WA, data = _trace_world(tmp_path, monkeypatch, [("_shared/made.json", '{"rows": [{"a": 1}]}', 1)])
    st, _why, row = WA.trace_status("w", str(data))
    assert st == "TRACED" and row[0] == "_shared/made.json" and row[2] == 1


def test_a_stale_trace_is_not_live_evidence(tmp_path, monkeypatch):
    WA, data = _trace_world(tmp_path, monkeypatch, [("_shared/made.json", '{"rows": [{"a": 1}]}', 40)])
    st, why, _row = WA.trace_status("w", str(data))
    assert st == "STALE" and "40 day(s) ago" in why and WA.trace_content("w", str(data)) is None


@pytest.mark.parametrize("rel", ["tests/fixtures/made.json", "backup/made.json", "a/b/c/d/e/made.json", "tmp_run/made.json"])
def test_a_same_named_file_in_a_test_backup_temporary_or_buried_folder_is_not_the_trace(tmp_path, monkeypatch, rel):
    WA, data = _trace_world(tmp_path, monkeypatch, [(rel, '{"rows": [{"a": 1}]}', 1)])
    assert WA.trace_status("w", str(data))[0] == "NONE"


@pytest.mark.parametrize("text, why", [("{not json", "not valid JSON"), ("[ ]", "an empty list"), ('{"a": null, "b": []}', "only empty values"), ("420", "a bare value")])
def test_a_file_that_is_not_a_record_store_fails_the_schema_proof(tmp_path, monkeypatch, text, why):
    WA, data = _trace_world(tmp_path, monkeypatch, [("_shared/made.json", text, 1)])
    st, detail, _row = WA.trace_status("w", str(data))
    assert st == "INVALID" and why in detail


def test_a_jsonl_trace_needs_every_line_to_be_a_json_object(tmp_path, monkeypatch):
    WA = _wa(tmp_path, monkeypatch, {"w.py": "def keep(p):\n    open(p / 'log.jsonl', 'a').write('x')\n", "main.py": "from . import w\n\n\ndef main(p):\n    return w.keep(p)\n"})
    data = tmp_path / "data"
    data.mkdir()
    (data / "log.jsonl").write_text('{"a": 1}\n{"b": 2}\n', encoding="utf-8")
    assert WA.trace_status("w", str(data))[0] == "TRACED" and WA.trace_status("w", str(data))[2][2] == 2
    (data / "log.jsonl").write_text('{"a": 1}\ngarbage\n', encoding="utf-8")
    st, why, _ = WA.trace_status("w", str(data))
    assert st == "INVALID" and "not valid JSON" in why


def test_the_summary_line_says_which_untraced_modules_are_stale_or_invalid(tmp_path, monkeypatch):
    WA, data = _trace_world(tmp_path, monkeypatch, [("_shared/made.json", '{"rows": [{"a": 1}]}', 40)])
    line = WA.trace_summary([("w", "WIRED", "-", "")], str(data))
    assert "0 traced, 1 untraced" in line and "STALE: w" in line and "path, schema and freshness proved" in line


# ---- item 19: the catch map merge (the real script is run on made-up slice folders) ---------------------------------------------------------------------------------------------------
def _merge73(tmp_path, slices):
    """slices: {folder suffix: file text or None (a folder with no catch_map.json)}."""
    import shutil
    import tests.test_followup72 as T72
    work = tmp_path / "w"
    (work / ".github" / "workflows").mkdir(parents=True)
    (work / "tests" / "sabotage").mkdir(parents=True)
    shutil.copy(ROOT / ".github" / "workflows" / "tests.yml", work / ".github" / "workflows" / "tests.yml")
    for i, text in slices.items():
        d = work / "obs-slices" / f"sabotage-obs-slice-{i}"
        d.mkdir(parents=True)
        if text is not None:
            (d / "catch_map.json").write_text(text, encoding="utf-8")
    script = tmp_path / "merge.py"
    script.write_text(T72._dedent(T72._merge_script()), encoding="utf-8")
    r = _sp.run(["python", str(script)], cwd=work, capture_output=True, text=True, env={**os.environ, "RUN_ID": "9", "RUN_NUM": "7", "NOTE": "a test"})
    return r.stdout + r.stderr, (work / "catchmap-state.txt").read_text(), work


def _ok(i):
    return json.dumps({f"bug-{i}": f"tests/test_{i}.py"})


def test_a_slice_folder_without_its_file_is_missing_and_named(tmp_path):
    slices = {i: _ok(i) for i in range(7)}
    slices[7] = None                                                       # the folder exists, the file does not
    out, state, _w = _merge73(tmp_path, slices)
    assert state == "partial" and "slice folder(s) with NO catch_map.json: 8" in out and "missing slice(s): 8/8" in out and "7 of 8" in out


@pytest.mark.parametrize("text", ["{broken", "[]", "{}", '{"bug-x": 5}'])
def test_a_corrupt_slice_file_is_named_and_not_merged_and_the_verdict_is_partly(tmp_path, text):
    slices = {i: _ok(i) for i in range(7)}
    slices[7] = text
    out, state, work = _merge73(tmp_path, slices)
    assert state == "partial" and "corrupt slice file(s): 7" in out and "VERDICT: PARTLY" in out
    merged = json.loads((work / "tests/sabotage/catch_map.json").read_text())
    assert set(merged) == {f"bug-{i}" for i in range(7)}                  # the good slices are merged, the corrupt one is not, nothing crashed


def test_a_slice_outside_the_matrix_is_extra_not_merged_and_makes_the_verdict_partly(tmp_path):
    slices = {i: _ok(i) for i in range(8)}
    slices[11] = _ok(11)
    out, state, work = _merge73(tmp_path, slices)
    assert state == "partial" and "EXTRA slice(s) outside the 8 of the matrix (not merged): 11" in out
    assert "bug-11" not in json.loads((work / "tests/sabotage/catch_map.json").read_text())


def test_two_slices_naming_different_catching_files_for_one_bug_are_a_conflict_and_the_lowest_slice_keeps_it(tmp_path):
    slices = {i: _ok(i) for i in range(8)}
    slices[1] = json.dumps({"bug-1": "tests/test_1.py", "shared": "tests/test_a.py"})
    slices[5] = json.dumps({"bug-5": "tests/test_5.py", "shared": "tests/test_b.py"})
    out, state, work = _merge73(tmp_path, slices)
    assert state == "merged" and "CATCH MAP NOTE: 1 CONFLICT(S)" in out and "shared: slice 2 says tests/test_a.py, slice 6 says tests/test_b.py" in out          # ANSWERS H3: said as a note; it no longer turns the merge PARTLY (both files catch the check)
    assert json.loads((work / "tests/sabotage/catch_map.json").read_text())["shared"] == "tests/test_a.py"


def test_the_same_bug_caught_by_the_same_file_in_two_slices_is_not_a_conflict(tmp_path):
    slices = {i: _ok(i) for i in range(8)}
    slices[1] = json.dumps({"bug-1": "tests/test_1.py", "twice": "tests/test_a.py"})
    slices[5] = json.dumps({"bug-5": "tests/test_5.py", "twice": "tests/test_a.py"})
    out, state, _w = _merge73(tmp_path, slices)
    assert state == "merged" and "CONFLICT" not in out


def test_a_clean_full_set_still_merges_and_a_second_identical_merge_is_identical(tmp_path):
    out, state, work = _merge73(tmp_path, {i: _ok(i) for i in range(8)})
    assert state == "merged" and "CATCH MAP MERGE: merged 8 of 8" in out and "PARTLY" not in out
    import tests.test_followup72 as T72
    r = _sp.run(["python", str(tmp_path / "merge.py")], cwd=work, capture_output=True, text=True, env={**os.environ, "RUN_ID": "9", "RUN_NUM": "7", "NOTE": "a test"})
    assert (work / "catchmap-state.txt").read_text() == "identical" and "identical" in r.stdout
    assert T72 is not None


# ---- item 20: Reviews (Judge.me routes) ---------------------------------------------------------------------------------------------------------------------------------------------------
def _judge73(default_pages, routes, total):
    """Like the v72 helper, but `total` may be a function of the page (an app that restates its total)."""
    from test_reviews import FakeJudgeMe, block

    class Srv(FakeJudgeMe):
        def get(self, url):
            if "reviews_for_widget" in url:
                self.asked.append(url)
                q = dict(x.split("=") for x in url.split("?")[1].split("&"))
                page = int(q["page"])
                route = q.get("sort_by") or q.get("rating") or ""
                rows = routes.get(route, default_pages)(page)
                t = total(page) if callable(total) else total
                return 200, json.dumps({"total": t, "html": "".join(block(r) for r in rows)})
            return super().get(url)
    return Srv


def _reviews_run(tmp_path, server_cls, allr):
    from contentintel import reviews_cli
    from test_reviews import NOW, collect_args, store_with_products
    server = server_cls({"capped": ("1", allr)})
    store = store_with_products(tmp_path, ["capped"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    return server, store


def test_a_route_that_reaches_the_110_page_ceiling_while_still_gaining_says_so(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("c", 1400)                                          # 140 pages of 10 exist on the route; the ceiling is 110

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]

    def lowest(page):
        pool = list(reversed(allr[:50])) + allr[50:]
        return pool[(page - 1) * 10: page * 10]
    _reviews_run(tmp_path, _judge73(default, {"lowest_rating": lowest}, 1400), allr)
    out = capsys.readouterr().out
    assert "reached the ceiling of 110 pages while it was STILL giving new reviews" in out and "NOT read this run" in out


def test_a_route_that_ends_before_the_ceiling_does_not_claim_one(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("d", 120)

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]

    def lowest(page):
        pool = list(reversed(allr[:50])) + allr[50:]
        return pool[(page - 1) * 10: page * 10]
    _reviews_run(tmp_path, _judge73(default, {"lowest_rating": lowest}, 120), allr)
    assert "ceiling of 110" not in capsys.readouterr().out


def test_the_other_routes_are_tried_when_the_default_order_ends_on_an_empty_page_too(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("e", 120)

    def default(page):                                                       # 50 reviews, then an EMPTY page (not a repeated one)
        return allr[(page - 1) * 10: page * 10] if page <= 5 else []

    def lowest(page):
        pool = list(reversed(allr[:50])) + allr[50:]
        return pool[(page - 1) * 10: page * 10]
    server, _store = _reviews_run(tmp_path, _judge73(default, {"lowest_rating": lowest}, 120), allr)
    out = capsys.readouterr().out
    assert any("sort_by=lowest_rating" in u for u in server.asked) and "sort order 'lowest_rating' gave 70 more review(s)" in out and "UNREAD REMAINDER 0 (all read)" in out


def test_the_routes_are_not_tried_after_a_time_limit_or_a_store_wide_shared_set(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("f", 60)
    server, _s = _reviews_run(tmp_path, _judge73(lambda page: allr[(page - 1) * 10: page * 10] if page <= 6 else [], {}, 60), allr)         # all 60 read: nothing unread, no route
    assert not any("sort_by=" in u or "rating=" in u for u in server.asked)


def test_the_unread_remainder_uses_the_total_the_app_restated_on_a_later_page(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("g", 50)
    pages = lambda page: allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]          # noqa: E731
    Srv = _judge73(pages, {}, lambda page: 80 if page == 1 else 95)                 # page 1 says 80; from page 2 on the app says 95
    _reviews_run(tmp_path, Srv, allr)
    out = capsys.readouterr().out
    assert "restated its total on page 2: 95 (the first page said 80)" in out and "Judge.me states 95 review(s); 50 held now; UNREAD REMAINDER 45" in out


def test_a_route_that_works_this_run_still_says_its_parameter_is_unproven_live(tmp_path, capsys):
    from test_reviews import make_reviews
    allr = make_reviews("h", 120)

    def default(page):
        return allr[(min(page, 5) - 1) * 10: min(page, 5) * 10]

    def lowest(page):
        pool = list(reversed(allr[:50])) + allr[50:]
        return pool[(page - 1) * 10: page * 10]
    _reviews_run(tmp_path, _judge73(default, {"lowest_rating": lowest}, 120), allr)
    out = capsys.readouterr().out
    assert "the parameter name sort_by= stays UNPROVEN live" in out and "70 new review(s) is this run's evidence only" in out


# ---- the checks the first deliberate-bug run found missing ----------------------------------------------------------------------------------------------------------------------------
def test_the_pool_path_refuses_a_read_without_a_cost_ceiling_before_anything_is_asked():
    from contentintel import apify as AP, route_ladder as RL
    RL.reset_run()
    RL.set_trigger("NO_FREE_ROUTE")
    RL.require_trigger(True)
    asked = []

    def call(actor, payload, max_items=None, max_cost_usd=None):
        asked.append(actor)
        return []
    for bad in (0, -1, float("nan"), None, "x"):
        with pytest.raises(AP.ProviderConfigError) as e:
            AP._ladder_run(call, "a/b", {"q": "x"}, 5, bad)
        assert "max_cost_usd" in str(e.value) and "nothing was spent" in str(e.value)
    assert asked == [] and RL.CALLS == []                                   # not even judged: no ledger line for a read that never could start


def test_a_run_that_ended_failed_is_priced_from_the_run_record_the_poll_reads(monkeypatch):
    from contentintel import apify as AP
    cl = AP.Apify.__new__(AP.Apify)
    cl.label, cl.base = "apify", "https://api.apify.test/v2"
    cl._auth = lambda: {}
    cl._clean = lambda t: t
    cl._log_tail = lambda run_id: ""
    cl._call = lambda *a, **k: {"data": {"id": "r9", "status": "FAILED", "usageTotalUsd": 0.07, "statusMessage": "boom"}}
    AP._REAL.clear()
    with pytest.raises(AP.ProviderError):
        cl._poll_run("r9", poll_interval=0, max_wait=5)
    assert round(float(AP._REAL.get("usd") or 0), 4) == 0.07


def test_a_voice_read_after_a_cookie_trouble_is_allowed_to_reach_apify_because_the_cookie_ask_was_recorded(monkeypatch):
    from contentintel import voice as V, route_ladder as RL, research as LG
    from contentintel.apify import ProviderConfigError
    RL.reset_run()
    RL.require_trigger(True)
    asked = []

    class Apify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            ok, line = RL.judge_call("unassigned", actor, max_items)                      # the same judge the real ladder asks
            if not ok:
                raise ProviderConfigError(line)
            asked.append(actor)
            return []
    lane = V.ApifyVoice(Apify(), LG.Ledger({}, "2026-12"), per_run=40, monthly=60, shared_cap=100, normalize=lambda source, raw: ([], len(raw)), day="2026-12-20")
    lane.cookie_first = lambda source, entity=None: "LOGIN_WALL"
    notes = lane.run("overalls", entity="peer_a")[1]
    assert asked, notes                                                                # the stored-session ask was made and failed: Apify is the next route
    assert not any("cookie route was tried first" in str(n) for n in notes)
