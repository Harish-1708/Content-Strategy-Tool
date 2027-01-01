"""ANSWERS H (28 Dec 2026, from Muse's runs after the answers G upload): every behaviour this update changes, pinned. Every page, name and value here is made up.

H1  Acceptance's login check reads the newer Instagram secret too, and a check that never read the proved secret cannot wipe its proof (Acceptance #67)
H2  Queue watch starts a lost scheduled run with the inputs its schedule uses, and not at all once a later run of it finished green (Queue watch #37, #42, #47)
H3  an observatory slice's catch map holds only its own checks, and a CONFLICT is a note, not a PARTLY merge (Catch map #56)
H4  the main sabotage runner reads the test files once, safely, with many checks at once (Tests #1708 slice 3)
H5  the brief writer keeps 300 s of a 540 s call for Claude; the free pool keeps its 240 s; a call that still runs out names the split (Brief #74)
H6  the run summary and the saved ranking keep Claude LAST, as the router calls it (Collect #133, Acceptance #67, Provider health #42; Pool retest #16/#17)
H7  the AI Gateway Health tab: a key that worked this month is never "no key"; a provider with no model and no call is "no model"
H8  a brief can be limited to named Idea Bank rows, still only approved ones (Muse: IB-1017 could not be tried alone)
H9  a retest measures picture jobs first among the never-measured ones (Pool retest #17: visual_review_json not measured)
H10 the saved profile name comes from the INSTAGRAM_PROFILE_USERNAME secret first (G6)
H11 Collect always says how many saved pictures were looked at, and why none (Collect #133)
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / ".github" / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "sabotage"))


def _wf(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _step(wf, name):
    for job in wf["jobs"].values():
        for st in job.get("steps", []):
            if st.get("name", "").startswith(name):
                return st
    raise AssertionError(name)


# ---- H1 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h1_acceptances_login_check_is_given_the_newer_instagram_secret_and_tries_it_first():
    st = _step(_wf("acceptance.yml"), "Stored login sessions")
    env = st["env"]
    assert env["INSTAGRAM_LOGIN_SESSION"] == "${{ secrets.INSTAGRAM_LOGIN_SESSION }}" and "INSTAGRAM_SESSION_B64" in env
    assert '"$INSTAGRAM_LOGIN_SESSION$INSTAGRAM_SESSION_B64' in st["run"]          # a run with only the newer secret still checks


def test_h1_every_workflow_that_reads_the_older_instagram_capture_also_reads_the_newer_one():
    for path in WF.glob("*.yml"):
        for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values():
            for where in [job] + list(job.get("steps") or []):
                env = where.get("env") or {}
                if "INSTAGRAM_SESSION_B64" in env:
                    assert "INSTAGRAM_LOGIN_SESSION" in env, f"{path.name}: {where.get('name', 'job env')}"


def _ledger(tmp_path):
    from contentintel import session_live as SL
    return SL, SL.SessionLedger(tmp_path / "sessions_health.json")


def test_h1_a_check_that_never_read_the_proved_secret_keeps_its_proof(tmp_path):
    SL, led = _ledger(tmp_path)
    led.record("instagram", SL.ACCEPTED, "logged in", "2026-12-24T12:55:00Z", secret="INSTAGRAM_LOGIN_SESSION", checked=["INSTAGRAM_LOGIN_SESSION"])
    led.record("instagram", SL.REJECTED, "login wall", "2026-12-25T11:54:00Z", secret="INSTAGRAM_SESSION_B64", checked=["INSTAGRAM_SESSION_B64"])
    assert led.proved_on("instagram") == "2026-12-24T12:55:00Z"
    entry = led.data["instagram"]
    assert entry["state"] == SL.REJECTED and "is KEPT" in entry["reason"] and "INSTAGRAM_LOGIN_SESSION was not checked" not in entry["reason"]
    assert "from the secret INSTAGRAM_LOGIN_SESSION is KEPT: that secret was not checked in this run (only INSTAGRAM_SESSION_B64)" in entry["reason"]


def test_h1_a_check_that_read_the_proved_secret_and_was_refused_still_clears_the_proof(tmp_path):
    # ANSWERS L (1 Jan 2027, owner requirement 5) directly replaces this for INSTAGRAM: a later REJECTED no longer blanks Instagram's proof date (it is kept for the record, never used as live proof).
    # The H1 rule itself is unchanged for every other platform, proved here with TikTok; the Instagram side is proved in test_answers_l_instagram.py.
    SL, led = _ledger(tmp_path)
    led.record("tiktok", SL.ACCEPTED, "logged in", "2026-12-24T12:55:00Z", secret="TIKTOK_SESSION_B64", checked=["TIKTOK_SESSION_B64"])
    led.record("tiktok", SL.REJECTED, "login wall", "2026-12-25T11:54:00Z", secret="TIKTOK_SESSION_B64", checked=["TIKTOK_SESSION_B64"])
    assert led.proved_on("tiktok") == "" and "proved_secret" not in led.data["tiktok"] and "KEPT" not in led.data["tiktok"]["reason"]
    led.record("instagram", SL.ACCEPTED, "logged in", "2026-12-24T12:55:00Z", secret="INSTAGRAM_LOGIN_SESSION", checked=["INSTAGRAM_LOGIN_SESSION"])
    led.record("instagram", SL.REJECTED, "login wall", "2026-12-25T11:54:00Z", secret="INSTAGRAM_SESSION_B64", checked=["INSTAGRAM_LOGIN_SESSION", "INSTAGRAM_SESSION_B64"])
    assert led.proved_on("instagram") == "2026-12-24T12:55:00Z" and "is KEPT" in led.data["instagram"]["reason"] and not led.proved("instagram", "2026-12-25T12:00:00Z")


def test_h1_a_record_with_no_secret_names_behaves_as_before(tmp_path):
    SL, led = _ledger(tmp_path)
    led.record("reddit", SL.ACCEPTED, "logged in", "2026-12-24T12:55:00Z")
    led.record("reddit", SL.REJECTED, "logged out", "2026-12-25T11:54:00Z")
    assert led.proved_on("reddit") == ""


def test_h1_the_check_hands_the_secrets_it_actually_read_to_the_ledger(tmp_path, monkeypatch):
    SL, led = _ledger(tmp_path)
    led.record("instagram", SL.ACCEPTED, "logged in", "2026-12-24T12:55:00Z", secret="INSTAGRAM_LOGIN_SESSION", checked=["INSTAGRAM_LOGIN_SESSION"])
    from contentintel import sessions as S
    cookies = [{"name": "sessionid", "value": "s", "domain": ".instagram.com", "expires": 1893456000}, {"name": "ds_user_id", "value": "1", "domain": ".instagram.com", "expires": 1893456000},
               {"name": "csrftoken", "value": "c", "domain": ".instagram.com", "expires": 1893456000}]
    env = {"INSTAGRAM_SESSION_B64": json.dumps(cookies)}                                         # the newer secret was NOT passed, as in Acceptance #67
    monkeypatch.setattr(SL, "switched_on", lambda settings, platform: (True, ""))
    proof = lambda platform, spec, session: {"state": SL.REJECTED, "reason": "the rendered Instagram page showed its login wall", "evidence": {}}          # noqa: E731
    row = SL.check_platform("instagram", {}, "contact", "python", environ=env, now="2026-12-25T11:54:00Z", ledger=led, proof=proof)
    assert row["state"] == SL.REJECTED and S.LOGIN_SESSION_FIRST["instagram"] not in [a["secret_name"] for a in row["proof_attempts"]]
    assert led.proved_on("instagram") == "2026-12-24T12:55:00Z" and "is KEPT" in row["reason"]


# ---- H2 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h2_batch3_is_started_with_the_action_its_schedule_uses():
    import schedule_inputs as SI
    assert SI.schedule_args(WF / "batch3-tools.yml") == ["-f", "action=forecast"]


def test_h2_a_required_input_with_no_value_is_named_never_guessed(tmp_path):
    import schedule_inputs as SI
    p = tmp_path / "w.yml"
    p.write_text("name: X\non:\n  schedule:\n    - cron: '1 1 * * *'\n  workflow_dispatch:\n    inputs:\n      target:\n        required: true\n      mode:\n        required: true\n        default: fast\n"
                 "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ inputs.mode }}\n", encoding="utf-8")
    assert SI.schedule_args(p) == ["MISSING target", "-f", "mode=fast"]


def test_h2_without_pyyaml_the_inputs_are_read_the_same_way_for_every_workflow():
    import schedule_inputs as SI
    for path in WF.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        on = yaml.safe_load(text).get(True) or {}
        inputs = ((on.get("workflow_dispatch") or {}) if isinstance(on, dict) else {}).get("inputs") or {}
        assert {k for k, v in inputs.items() if (v or {}).get("required")} == {k for k, v in SI._inputs_without_yaml(text).items() if v.get("required")}, path.name


def test_h2_the_helper_runs_with_the_runners_plain_python_and_prints_one_token_a_line():
    out = subprocess.run([sys.executable, str(ROOT / ".github/scripts/schedule_inputs.py"), str(WF / "batch3-tools.yml")], capture_output=True, text=True, check=True).stdout.split("\n")
    assert out[:2] == ["-f", "action=forecast"]


def _restart_script():
    st = _step(_wf("queue-watch.yml"), "Start a lost SCHEDULED run again")
    return st["run"]


def test_h2_the_restart_passes_those_inputs_and_names_a_workflow_it_cannot_start_that_way():
    run = _restart_script()
    assert 'python3 .github/scripts/schedule_inputs.py "$wfile"' in run and 'gh workflow run "$wf" "${fargs[@]}"' in run
    assert "NOT STARTED AGAIN: $wf: it needs input(s) $missing" in run and 'gh workflow run "$wf" 2>&1' not in run


def test_h2_a_lost_run_already_redone_green_is_not_started_again_and_does_not_use_the_one_restart():
    run = _restart_script()
    later = run.index("later run(s) of it already finished green")
    assert later < run.index("the cap of 1 restart per Queue watch run")                          # checked before the cap, so it never uses the single restart
    assert 'status=success&per_page=100&created=>=${wcreated:-$since}' in run


def test_h2_the_requeue_list_keeps_one_line_per_workflow_its_newest_lost_run(tmp_path):
    run = _restart_script()
    pipe = "sort -t" + run.split("done < <(sort -t", 1)[1].split(")          # ANSWERS H2", 1)[0].replace('"$RUNNER_TEMP/qw/requeue.txt"', str(tmp_path / "rq.txt"))
    (tmp_path / "rq.txt").write_text("Catalogue sync\t2026-12-26T05:52:06Z\nBatch 3 tools\t2026-12-24T15:39:34Z\nCatalogue sync\t2026-12-26T13:01:20Z\n", encoding="utf-8")
    out = subprocess.run(["bash", "-c", pipe], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == ["Batch 3 tools\t2026-12-24T15:39:34Z", "Catalogue sync\t2026-12-26T13:01:20Z"]


# ---- H3 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h3_a_slice_writes_only_its_own_checks_never_the_whole_old_map():
    import run_observatory_sabotage as RO
    old = {"a": "tests/test_old_a.py", "b": "tests/test_old_b.py", "z": "tests/test_other_slice.py"}
    got = RO.slice_catch_map([("a", "f", "x", "y", "w"), ("b", "f", "x", "y", "w")], old, {"b": "tests/test_new_b.py"})
    assert got == {"a": "tests/test_old_a.py", "b": "tests/test_new_b.py"}                            # z belongs to another slice: not re-sent, so it can never overrule that slice's new finding


def test_h3_the_slices_own_map_is_what_the_run_writes():
    src = (ROOT / "tests/sabotage/run_observatory_sabotage.py").read_text(encoding="utf-8")
    assert 'write_catch_map(os.environ["SABOTAGE_CATCH_JSON"], slice_catch_map(MUTATIONS, CATCH_MAP, new_map))' in src
    assert "{**CATCH_MAP, **new_map}" not in src


# ---- H4 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h4_many_checks_reading_the_test_files_at_once_never_see_a_half_filled_list(tmp_path, monkeypatch):
    import run_sabotage as RS
    (tmp_path / "tests").mkdir()
    for i in range(400):
        (tmp_path / "tests" / f"test_m{i}.py").write_text(f"import contentintel.widget{i % 7}  # distinctivename{i % 13}\n", encoding="utf-8")
    monkeypatch.setattr(RS, "_TEST_TEXTS", {})
    expected = {n: None for n in range(40)}
    errors, results = [], {}

    def work(n):
        try:
            time.sleep(n * 0.004)                                                                  # the checks arrive one after another while the first one is still reading the files
            results[n] = RS.first_tests(tmp_path, f"contentintel/widget{n % 7}.py", f"g{n}", f"distinctivename{n % 13} = 1")
        except Exception as exc:                                                                   # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(n,)) for n in expected]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(RS._TEST_TEXTS) == 400
    for n in expected:                                                                             # every check got the SAME answer as one made with the full list: none read a half-filled one
        assert results[n] == RS.first_tests(tmp_path, f"contentintel/widget{n % 7}.py", f"g{n}", f"distinctivename{n % 13} = 1"), n


# ---- H5 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h5_claude_keeps_300_s_of_a_540_s_call_and_the_free_pool_keeps_its_240_s(monkeypatch):
    from contentintel import brief as BR
    seen = {}

    class Routed:
        allow_claude, last_route, pool_stop_at = True, "", None

        def json_task(self, system, user, max_tokens=None):
            seen["pool"] = self.pool_stop_at - time.monotonic()
            self.last_route = "cohere/c"
            return {"ok": 1}
    monkeypatch.setattr(BR, "time_left", lambda: 2000.0)
    monkeypatch.setitem(BR._CLOCK, "step", "writer")
    monkeypatch.setitem(BR._CLOCK, "repair", False)
    monkeypatch.setitem(BR._CLOCK, "hold", 0)
    assert BR.counted_json(Routed(), SimpleNamespace(take=lambda: True, give_back=lambda: None, cap=600), "s", "u", 100) == {"ok": 1}
    assert BR.MAX_CALL_SECONDS == 540 and 235 < seen["pool"] <= 240
    assert BR._CLOCK["share"] == (240, 300)


def test_h5_a_short_call_still_keeps_most_of_its_time_for_claude_but_never_all(monkeypatch):
    from contentintel import brief as BR
    seen = {}

    class Routed:
        allow_claude, last_route, pool_stop_at = True, "", None

        def json_task(self, system, user, max_tokens=None):
            seen["pool"] = self.pool_stop_at - time.monotonic()
            return {"ok": 1}
    monkeypatch.setattr(BR, "time_left", lambda: 200.0)
    monkeypatch.setitem(BR._CLOCK, "step", "reviser 1")
    monkeypatch.setitem(BR._CLOCK, "repair", False)
    monkeypatch.setitem(BR._CLOCK, "hold", 0)
    BR.counted_json(Routed(), SimpleNamespace(take=lambda: True, give_back=lambda: None, cap=600), "s", "u", 100)
    assert 85 < seen["pool"] <= 90                                                                   # 44% of 200 s for the free pool, 56% kept for Claude


def test_h5_a_call_that_still_runs_out_names_who_had_how_long(monkeypatch):
    from contentintel import brief as BR
    monkeypatch.setitem(BR._CLOCK, "share", (240, 300))
    monkeypatch.setitem(BR._CLOCK, "step", "writer")
    slow = SimpleNamespace(json_task=lambda *a, **k: time.sleep(3))
    with pytest.raises(BR.BriefError) as err:
        BR._call_within_budget(slow, "s", "u", 10, 1.0)
    assert "[time split: the free pool up to 240 s, then Claude, the last route, about 300 s]" in str(err.value)


def test_h5_without_claude_allowed_no_split_is_set(monkeypatch):
    from contentintel import brief as BR

    class Routed:
        allow_claude, last_route, pool_stop_at = True, "", None

        def json_task(self, system, user, max_tokens=None):
            return {"ok": 1}
    monkeypatch.setattr(BR, "time_left", lambda: 2000.0)
    monkeypatch.setitem(BR._CLOCK, "step", "writer")
    monkeypatch.setitem(BR._CLOCK, "repair", False)
    monkeypatch.setitem(BR._CLOCK, "hold", 0)
    BR.counted_json(Routed(), SimpleNamespace(take=lambda: False, give_back=lambda: None, cap=600), "s", "u", 100)
    assert BR._CLOCK["share"] is None


# ---- H6 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _usage_and_ranks(tmp_path, ranking, lane="framing_json"):
    shared = tmp_path / "_shared"
    shared.mkdir()
    (shared / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-25": {
        "bazaarlink": {"requests": 1, "failures": 0, "by_lane": {lane: {"requests": 1}}},
        "claude": {"requests": 1, "failures": 0, "by_lane": {lane: {"requests": 1}}}}}}), encoding="utf-8")
    (shared / "ai_rankings.json").write_text(json.dumps({"measured_at": "2026-12-26", "jobs": {lane: {"ranking": ranking, "generated_at": "2026-12-26"}}}), encoding="utf-8")
    return shared


def test_h6_the_summary_never_says_the_order_puts_claude_first_for_a_lane_that_keeps_claude_last(tmp_path):
    from contentintel.ai import job_report as JR
    shared = _usage_and_ranks(tmp_path, [{"provider": "claude", "model": "m"}, {"provider": "cohere", "model": "c"}, {"provider": "bazaarlink", "model": "b"}])
    line = JR.job_lines(shared, "2026-12-25T12:00:00Z")[0]
    assert "puts claude first" not in line and "the measured order puts cohere first" in line
    assert "the measured order ranked Claude 1 of 3; Claude is kept LAST (owner rule), so this is the order used" in line


def test_h6_a_lane_that_leads_with_claude_keeps_its_order_in_the_summary(tmp_path):
    from contentintel.ai import job_report as JR
    shared = _usage_and_ranks(tmp_path, [{"provider": "claude", "model": "m"}, {"provider": "cohere", "model": "c"}], lane="strategic_reasoning")
    line = JR.job_lines(shared, "2026-12-25T12:00:00Z")[0]
    assert "puts claude first" in line and "kept LAST" not in line


def test_h6_the_saved_ranking_keeps_claude_last_and_where_it_measured():
    from contentintel.ai import ranking as RK
    ranked = [{"provider": "claude", "model": "m"}, {"provider": "groq", "model": "g"}, {"provider": "kilo", "model": "k"}]
    got = RK.keep_claude_last(ranked, SimpleNamespace(claude_leads=False))
    assert [r["provider"] for r in got] == ["groq", "kilo", "claude"] and got[-1]["measured_place"] == 1
    assert RK.keep_claude_last(ranked, SimpleNamespace(claude_leads=True)) == ranked
    assert RK.keep_claude_last([{"provider": "groq"}, {"provider": "claude"}], SimpleNamespace(claude_leads=False)) == [{"provider": "groq"}, {"provider": "claude"}]
    assert RK.keep_claude_last([{"provider": "claude"}], SimpleNamespace(claude_leads=False)) == [{"provider": "claude"}]


def test_h6_the_retest_applies_that_rule_to_every_job_it_saves():
    src = (ROOT / "contentintel/ai/ranking.py").read_text(encoding="utf-8")
    body = src.split("def run_ranking(", 1)[1].split("\ndef ", 1)[0]
    assert "ranking = keep_claude_last(ranking, lane)" in body
    assert body.index("ranking = keep_claude_last(ranking, lane)") < body.index('report[name] = {"ranking": ranking')


# ---- H7 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

class _Usage:
    def __init__(self, days):
        self.data = {"days": days}

    def day(self, pid, now):
        return {"requests": 0, "tokens_in": 0, "tokens_out": 0}

    def spend(self, now, month=False):
        return 0.0


def _provider(pid, *, env, models=1, paid=False):
    return SimpleNamespace(id=pid, label=pid.title(), enabled=True, retired=None, paid=paid, direct={}, credential_env=env, limits={}, approved_classes=["public"],
                           models=[SimpleNamespace(approved=True) for _ in range(models)], terms={}, owner_skip=None)


def test_h7_a_key_that_answered_calls_this_month_is_never_no_key_in_a_run_not_given_it():
    from contentintel.ai import sheetrows as SR
    reg = SimpleNamespace(providers={"claude": _provider("claude", env=("ANTHROPIC_API_KEY",), paid=True), "groq": _provider("groq", env=("GROQ_API_KEY",))}, daily_usd=0.5, monthly_usd=10)
    usage = _Usage({"2026-12-25": {"claude": {"requests": 3, "failures": 0, "cost_usd": 0.05}}})
    rows = SR.rows(reg, usage, {}, "2026-12-28T03:00:00Z", environ={"GROQ_API_KEY": "x"})
    assert rows["claude"]["status"] == "ready" and "key set: calls with it succeeded in the last 31 days" in rows["claude"]["note"]
    unused = SR.rows(reg, _Usage({}), {}, "2026-12-28T03:00:00Z", environ={"GROQ_API_KEY": "x"})
    assert unused["claude"]["status"] == "no key"                                                     # never used and not given: still said as before


def test_h7_a_provider_with_no_approved_model_and_no_call_this_month_is_no_model_not_ready():
    from contentintel.ai import sheetrows as SR
    reg = SimpleNamespace(providers={"nvidia": _provider("nvidia", env=("NVIDIA_API_KEY",), models=0)}, daily_usd=0.5, monthly_usd=10)
    rows = SR.rows(reg, _Usage({}), {}, "2026-12-28T03:00:00Z", environ={"NVIDIA_API_KEY": "x"})
    assert rows["nvidia"]["status"] == "no model" and "no model of this provider is approved" in rows["nvidia"]["note"]
    failed = SR.rows(reg, _Usage({"2026-12-20": {"nvidia": {"requests": 3, "failures": 3, "cost_usd": 0}}}), {}, "2026-12-28T03:00:00Z", environ={"NVIDIA_API_KEY": "x"})
    assert failed["nvidia"]["status"] == "no model"                                                 # the 28 Dec sheet: NVIDIA and xKiro, 3 calls this month, all failed
    called = SR.rows(reg, _Usage({"2026-12-20": {"nvidia": {"requests": 2, "failures": 0, "cost_usd": 0}}}), {}, "2026-12-28T03:00:00Z", environ={"NVIDIA_API_KEY": "x"})
    assert called["nvidia"]["status"] == "ready"


# ---- H8 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _bank():
    items = {f"IB-{n}": {"id": f"IB-{n}", "state": "kept"} for n in (1017, 1018, 1019, 1020)}
    items["IB-1020"]["state"] = "removed"
    return {"items": items}


DECISIONS = {"IB-1017": {"decision": "Use"}, "IB-1018": {"decision": "Use"}, "IB-1019": {"decision": "Maybe"}, "IB-1020": {"decision": "Use"}}


def test_h8_named_rows_keep_only_those_and_only_when_approved():
    from contentintel import brief as BR
    assert [i["id"] for i in BR.approved_items(_bank(), DECISIONS)] == ["IB-1017", "IB-1018"]
    assert [i["id"] for i in BR.approved_items(_bank(), DECISIONS, idea_ids=["IB-1017"])] == ["IB-1017"]
    assert [i["id"] for i in BR.approved_items(_bank(), DECISIONS, idea_ids=["IB-1019"])] == []
    assert [i["id"] for i in BR.approved_items(_bank(), DECISIONS, include_maybe=True, idea_ids=["IB-1019"])] == ["IB-1019"]


def test_h8_the_ids_are_read_however_they_are_typed():
    from contentintel import brief as BR
    assert BR.parse_idea_ids(" ib-1017, IB-1020 IB-1017;x ") == ["IB-1017", "IB-1020"] and BR.parse_idea_ids("") == []


def test_h8_the_note_says_which_named_rows_were_used_and_why_each_other_one_was_left_out():
    from contentintel import brief as BR
    used = BR.approved_items(_bank(), DECISIONS, idea_ids=["IB-1017", "IB-1019", "IB-1020", "IB-9999"])
    note = BR.named_ideas_note(_bank(), DECISIONS, ["IB-1017", "IB-1019", "IB-1020", "IB-9999"], used)
    assert note.startswith("Idea Bank rows named for this brief: 1 of 4 used (IB-1017)")
    assert "IB-1019 is not approved (Decision: maybe; Maybe counts only with include_maybe)" in note and "IB-1020 was removed from the Idea Bank" in note and "IB-9999 is not in the Idea Bank" in note
    assert BR.named_ideas_note(_bank(), DECISIONS, [], used) == ""


def test_h8_the_brief_form_and_command_take_the_rows_and_a_blank_box_changes_nothing():
    wf = _wf("brief.yml")
    inp = (wf.get(True) or {})["workflow_dispatch"]["inputs"]["ideas"]
    assert inp["required"] is False and inp["default"] == ""
    st = _step(wf, "Write the brief") if any(s.get("name", "").startswith("Write the brief") for j in wf["jobs"].values() for s in j.get("steps", [])) else None
    run = (st or {}).get("run") or (WF / "brief.yml").read_text(encoding="utf-8")
    assert 'if [ -n "$IDEAS" ]; then args+=(--ideas "$IDEAS"); fi' in run
    cli = (ROOT / "contentintel/cli.py").read_text(encoding="utf-8")
    assert 'p.add_argument("--ideas", default=""' in cli and 'idea_ids=brief_mod.parse_idea_ids(getattr(args, "ideas", ""))' in cli


def test_h8_naming_only_unusable_rows_stops_with_the_reason_not_with_every_approved_row(tmp_path, monkeypatch):
    from contentintel import brief as BR
    monkeypatch.setattr(BR, "catalogue_state", lambda slug, store, now: {"usable": True, "reasons": []})
    store = SimpleNamespace(read_ideabank=lambda slug: _bank())
    with pytest.raises(BR.BriefError) as err:
        BR.make_brief(SimpleNamespace(slug="swoveralls", name="Swoveralls"), store, brief_name="b", ask="new audience", ruleset=None, decisions=DECISIONS, claude_for=None,
                      settings=SimpleNamespace(brief_budget_minutes=0), budget=None, now="2026-12-28T05:00:00Z", idea_ids=["IB-1019"])
    assert "none of the Idea Bank rows named for this brief can be used" in str(err.value) and "IB-1019 is not approved" in str(err.value)


# ---- H9 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h9_picture_jobs_go_first_among_the_never_measured_then_the_order_is_as_before():
    from contentintel.ai import ranking as RK
    lanes = {n: SimpleNamespace(needs=("text",)) for n in ("a_json", "b_json", "visual_review_json", "c_json")}
    lanes["visual_review_json"] = SimpleNamespace(needs=("vision",))
    previous = {"jobs_retest": {"c_json": {"measured_at": "2026-12-20"}}}
    assert RK.oldest_first(["a_json", "b_json", "visual_review_json", "c_json"], previous, lanes) == ["visual_review_json", "a_json", "b_json", "c_json"]
    assert RK.oldest_first(["a_json", "b_json", "visual_review_json", "c_json"], previous) == ["a_json", "b_json", "visual_review_json", "c_json"]          # no lanes given: as before


def test_h9_the_retest_passes_its_lanes_to_that_order():
    assert "jobs = rk.oldest_first(jobs, previous, lanes)" in (ROOT / "contentintel/ai/commands.py").read_text(encoding="utf-8")


# ---- H10 --------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h10_the_saved_profile_name_comes_from_its_secret_first(monkeypatch):
    from contentintel import browser as B
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "secret.reader")
    assert B.load_browser_settings(ROOT / "browser.yaml")["sites"]["instagram"]["saved_profile"] == "secret.reader"
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "not a name; rm")
    shipped = yaml.safe_load((ROOT / "browser.yaml").read_text(encoding="utf-8"))["sites"]["instagram"].get("saved_profile")
    assert B.load_browser_settings(ROOT / "browser.yaml")["sites"]["instagram"].get("saved_profile") == shipped          # a value that is not an account name is ignored, never typed
    monkeypatch.delenv("INSTAGRAM_PROFILE_USERNAME")
    assert B.load_browser_settings(ROOT / "browser.yaml")["sites"]["instagram"].get("saved_profile") == shipped          # until the secret is added: browser.yaml, as before


def test_h10_the_login_code_itself_is_unchanged_it_reads_the_settings_as_before():
    assert 'handle = str(site_cfg.get("saved_profile") or "").strip()' in (ROOT / "contentintel/collectors.py").read_text(encoding="utf-8")


def test_h10_the_runs_that_read_instagram_and_their_debug_scrubs_are_given_that_secret():
    for name in ("collect.yml", "acceptance.yml", "request.yml", "research-tools.yml"):
        assert "INSTAGRAM_PROFILE_USERNAME: ${{ secrets.INSTAGRAM_PROFILE_USERNAME }}" in (WF / name).read_text(encoding="utf-8"), name
    from contentintel import debug_scrub as DS
    assert DS._SECRET_ENV.search("INSTAGRAM_PROFILE_USERNAME")                                       # its value is redacted from debug files like every *_USERNAME secret


# ---- H11 --------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h11_the_reason_no_picture_was_looked_at_is_always_said():
    from contentintel import ideabank as IB
    on = SimpleNamespace(vision=True, vision_calls_per_run=3, vision_batch=4)
    client = SimpleNamespace(json_task_with_images=lambda *a, **k: {})
    assert "switched off" in IB.visual_skip_reason({"items": {}}, client, SimpleNamespace(vision=False, vision_calls_per_run=3), object())
    assert "no picture-capable model client" in IB.visual_skip_reason({"items": {}}, SimpleNamespace(), on, object())
    assert "no saved picture waits for a look" in IB.visual_skip_reason({"items": {}}, client, on, object())


def test_h11_the_collect_intake_prints_the_line_when_nothing_was_looked_at():
    src = (ROOT / "contentintel/ideabank.py").read_text(encoding="utf-8")
    assert 'saved picture(s) looked at: {visual_skip_reason(bank, claude, settings, budget) or' in src


# ==== The Partly items, rechecked on 28 Dec at Harish's ask (H13 to H18, and S09) ===================================================================================================

# ---- H13 (C12) --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h13_each_half_of_the_duplicate_judge_probe_is_named_on_its_own():
    from contentintel import dup_judge as DJ
    assert DJ.probe_parts([{"same": True}, {"same": True}]) == {"same pair called same": True, "different pair called different": False}
    assert DJ.probe_parts([{"same": True}, {"same": False}]) == {"same pair called same": True, "different pair called different": True}
    assert DJ.probe_parts([]) == {"same pair called same": False, "different pair called different": False}
    assert DJ.probe_score_pair.parts is DJ.probe_parts


class _ProbeRouter:
    """A router that answers the duplicate-judge probe: 'always same' for one model, right both times for the other."""
    def __init__(self):
        self.routes = [{"provider": "groq", "model": "always-same"}, {"provider": "kilo", "model": "tells-apart"}]
        self.registry = SimpleNamespace(providers={})
        self.usage = SimpleNamespace(load=lambda prov, now: 0.0)

    def _routes(self, lane):
        return list(self.routes)

    def run_route(self, name, route, *, instructions, system, now, ignore_rests, images=()):
        different = "retired coach" in instructions
        same = True if route["model"] == "always-same" else not different
        return {"status": "ok", "output": {"same": same, "why": "x"}, "completion": SimpleNamespace(latency_ms=5)}


def test_h13_the_retest_log_and_saved_rows_say_how_often_each_half_was_right():
    from contentintel.ai import ranking as RK
    lines = []
    report = RK.run_ranking(_ProbeRouter(), {"duplicate_judge_json": SimpleNamespace(claude_leads=False)}, ["duplicate_judge_json"], now="2026-12-28T05:00:00Z", runs=2, progress=lines.append)
    assert any("groq/always-same: 0/2 passed; same pair called same 2/2, different pair called different 0/2" in ln for ln in lines), lines
    assert any("kilo/tells-apart: 2/2 passed; same pair called same 2/2, different pair called different 2/2" in ln for ln in lines), lines
    job = report["duplicate_judge_json"]
    assert [r["model"] for r in job["ranking"]] == ["tells-apart"] and job["excluded"][0]["parts"] == {"same pair called same": "2/2", "different pair called different": "0/2"}


# ---- H14 (S03) --------------------------------------------------------------------------------------------------------------------------------------------------------------

def _oe(when):
    return f"https://scontent.cdninstagram.com/v/p.jpg?stp=x&oe={int(when.timestamp()):08X}&oh=y"


def test_h14_a_picture_link_ending_within_3_days_is_soon_but_one_already_dead_or_with_no_date_is_not():
    from datetime import datetime, timedelta, timezone
    from contentintel import ideabank as IB
    now = datetime(2026, 12, 28, 5, 0, tzinfo=timezone.utc)
    soon = {"assets": [], "media_url": _oe(now + timedelta(days=2))}
    assert IB.link_expires_soon(soon, "2026-12-28T05:00:00Z")
    assert not IB.link_expires_soon({**soon, "media_url": _oe(now + timedelta(days=5))}, "2026-12-28T05:00:00Z")
    assert not IB.link_expires_soon({**soon, "media_url": _oe(now - timedelta(hours=1))}, "2026-12-28T05:00:00Z")          # already dead: scoring it first saves nothing
    assert not IB.link_expires_soon({**soon, "media_url": "https://cdn.example/a.jpg"}, "2026-12-28T05:00:00Z")
    assert not IB.link_expires_soon({**soon, "assets": ["x"]}, "2026-12-28T05:00:00Z")


def test_h14_an_item_whose_picture_link_ends_soon_is_scored_before_a_more_interesting_one(tmp_path, monkeypatch):
    from datetime import timedelta
    from contentintel import ideabank as IB
    import test_ideabank as TI
    from fake_browser import FakeClaude
    bank = TI.bank_with("A", "B", "C")
    now = TI.NOW if hasattr(TI, "NOW") else "2026-11-01T10:00:00Z"
    clock = IB._parse_time(now)
    bank["items"]["IB-0001"]["metrics"] = {"days_running": 900, "likes": 90000}                    # the most interesting
    bank["items"]["IB-0003"]["media_url"] = _oe(clock + timedelta(days=1))                         # the least interesting, but its picture link ends tomorrow
    seen = []
    monkeypatch.setattr(IB, "brand_context", lambda brand, store: "ctx")
    monkeypatch.setattr(IB, "_voice_of", lambda store, brand: None)
    claude = FakeClaude()
    claude.json_answers = [{"items": []}] * 5
    orig = claude.json_task

    def spy(system, user, *a, **k):
        seen.append(user)
        return orig(system, user, *a, **k)
    claude.json_task = spy
    IB.score_items(bank, list(bank["items"]), claude, SimpleNamespace(slug="b", name="B"), None, replace_settings(TI.S, score_batch=1, max_scoring_calls=3), IB.ClaudeBudget(_Store(tmp_path), now, 10), now)
    order = [next(i for i in ("IB-0001", "IB-0002", "IB-0003") if i in u) for u in seen]
    assert order[0] == "IB-0003" and order[1] == "IB-0001", order


def replace_settings(s, **kw):
    from dataclasses import replace
    return replace(s, **kw)


class _Store:
    def __init__(self, root):
        self.data_dir = str(root)

    def read_claude_usage(self):
        return {}

    def write_claude_usage(self, data):
        pass


# ---- H15 (W09) --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h15_the_job_line_says_how_many_calls_each_provider_answered_once_failures_are_recorded(tmp_path):
    from contentintel.ai import job_report as JR
    from contentintel.ai import usage as U
    shared = tmp_path / "_shared"
    shared.mkdir()
    led = U.UsageLedger(shared / "ai_usage.json")
    p = lambda pid: SimpleNamespace(id=pid, paid=False, prices={}, models=[])          # noqa: E731
    for ok in (True, True):
        led.record(p("mistral"), "framing_json", "2026-12-28T05:00:00Z", ok=ok)
    for ok in (False, False, True):
        led.record(p("siliconflow"), "framing_json", "2026-12-28T05:00:00Z", ok=ok)
    led.save()
    line = JR.job_lines(shared, "2026-12-28T06:00:00Z")[0]
    assert "calls answered (W09, ANSWERS H15): siliconflow 1 of 3, mistral 2 of 2" in line and line.endswith("; Claude: not used")
    assert led.data["days"]["2026-12-28"]["mistral"]["by_lane"]["framing_json"] == {"requests": 2, "tokens": 0, "cost_usd": 0.0}          # the per-job record keeps its shape


def test_h15_a_day_recorded_before_this_update_keeps_its_line_as_it_was(tmp_path):
    from contentintel.ai import job_report as JR
    shared = tmp_path / "_shared"
    shared.mkdir()
    (shared / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-25": {"groq": {"requests": 2, "failures": 1, "by_lane": {"a_json": {"requests": 2}}}}}}), encoding="utf-8")
    assert "calls answered" not in JR.job_lines(shared, "2026-12-25T06:00:00Z")[0]


# ---- H16 (W10) --------------------------------------------------------------------------------------------------------------------------------------------------------------

def _debug_tree(tmp_path, report):
    root = tmp_path / "debug"
    root.mkdir()
    (root / "page.html").write_text('<html><body><a href="/accounts/">Saved account: made.up.handle</a></body></html>', encoding="utf-8")
    (root / "page.png").write_bytes(b"\x89PNG fake")
    (root / "page.mask.json").write_text(json.dumps(report), encoding="utf-8")
    return root


def test_h16_a_blurred_picture_with_nothing_left_showing_is_kept_and_one_with_a_place_left_showing_is_left_out(tmp_path, monkeypatch):
    from contentintel import debug_scrub as DS
    monkeypatch.setattr(DS, "account_names", lambda html, environ=None: ["made.up.handle"] if "made.up.handle" in html else [])
    out = []
    root = _debug_tree(tmp_path / "a", {"masking": "on", "account_names_found": 1, "masked_elements": 2, "still_visible": 0}) if (tmp_path / "a").mkdir() is None else None
    DS.scrub_tree(root, environ={}, out=out.append)
    assert (root / "page.png").exists()
    root = _debug_tree(tmp_path / "b", {"masking": "on", "account_names_found": 1, "masked_elements": 2, "still_visible": 1}) if (tmp_path / "b").mkdir() is None else None
    DS.scrub_tree(root, environ={}, out=out.append)
    assert not (root / "page.png").exists() and "page.png (the blur left 1 place(s) uncovered)" in out[-1]
    root = _debug_tree(tmp_path / "c", {"masking": "on", "account_names_found": 1, "masked_elements": 2, "still_visible": -1}) if (tmp_path / "c").mkdir() is None else None
    DS.scrub_tree(root, environ={}, out=out.append)
    assert not (root / "page.png").exists()                                                         # the check could not run: left out, never kept on trust
    root = _debug_tree(tmp_path / "d", {"masking": "on", "account_names_found": 1, "masked_elements": 2}) if (tmp_path / "d").mkdir() is None else None
    DS.scrub_tree(root, environ={}, out=out.append)
    assert (root / "page.png").exists()                                                             # a picture from before this update (no check recorded): as before


class _MaskPage:
    def __init__(self, left):
        self.left, self.calls = left, []

    def evaluate(self, js, *args):
        from contentintel import debug_scrub as DS
        self.calls.append("verify" if js == DS.VERIFY_JS else "mask" if js == DS.MASK_JS else "unmask")
        return self.left if js == DS.VERIFY_JS else 3 if js == DS.MASK_JS else True

    def screenshot(self, path, full_page=False):
        self.calls.append("shot")
        Path(path).write_bytes(b"png")


def test_h16_the_browser_checks_its_blur_before_the_picture_and_records_what_it_found(tmp_path, monkeypatch):
    from contentintel import browser as B
    from contentintel import debug_scrub as DS
    monkeypatch.setattr(DS, "account_names", lambda html, environ=None: ["made.up.handle"])
    page = _MaskPage(left=2)
    fake = SimpleNamespace(page=page, debug_dir=tmp_path, html=lambda: "<html>made.up.handle</html>")
    _call_capture(B, fake)
    assert page.calls[:3] == ["mask", "verify", "shot"]
    assert json.loads((tmp_path / "p.mask.json").read_text())["still_visible"] == 2


def _call_capture(B, fake):
    for name in dir(B.PlaywrightBrowser):
        fn = getattr(B.PlaywrightBrowser, name)
        if callable(fn) and "VERIFY_JS" in getattr(getattr(fn, "__code__", None), "co_names", ()):
            return fn(fake, "p")
    raise AssertionError("no capture method found")


def test_h16_the_check_script_finds_the_same_places_the_blur_looks_for():
    from contentintel import debug_scrub as DS
    for piece in ("NodeFilter.SHOW_TEXT", "[aria-label],[alt],[title]", "avatar|profile", "data-ci-debug-mask"):
        assert piece in DS.VERIFY_JS and (piece in DS.MASK_JS or piece == "data-ci-debug-mask"), piece


# ---- H17 (W11) --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h17_checks_with_a_known_catching_file_start_first_and_none_is_dropped():
    import run_sabotage as RS
    todo = [("a", 1), ("b", 2), ("c", 3), ("d", 4)]
    got = RS.mapped_order(todo, {"c": "tests/x.py", "a": "tests/y.py"})
    assert got == [("a", 1), ("c", 3), ("b", 2), ("d", 4)] and sorted(got) == sorted(todo)


def test_h17_the_runner_uses_that_order():
    src = (ROOT / "tests/sabotage/run_sabotage.py").read_text(encoding="utf-8")
    assert "    queue = mapped_order(todo, CATCH_MAP)" in src and "    queue = list(todo)\n" not in src


# ---- H18 (N3) ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_h18_rows_with_no_brand_are_counted_and_shown_never_filed_under_a_brand(tmp_path):
    from contentintel.observatory import commands as OCMD
    assert OCMD.shared_rows_line(tmp_path) == ""
    area = tmp_path / "_shared" / "agent_reach"
    area.mkdir(parents=True)
    (area / "collected.jsonl").write_text(json.dumps({"at": "x", "items": [{"a": 1}, {"b": 2}]}) + "\n" + json.dumps({"at": "y", "items": [{"c": 3}]}) + "\n", encoding="utf-8")
    line = OCMD.shared_rows_line(tmp_path)
    assert line.startswith("Rows collected with no brand (data/_shared, N3): agent_reach 3.") and "until you say which brand" in line


def test_h18_the_status_and_report_runs_print_that_line():
    src = (ROOT / "contentintel/observatory/commands.py").read_text(encoding="utf-8")
    body = src.split("def run(args, store, ledger, now):", 1)[1].split("\ndef ", 1)[0]
    assert 'if args.action in ("status", "report", "reddit", "agentreach"):' in body and "shared_rows_line(args.data_dir)" in body


# ---- S09 --------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_s09_turning_a_provider_off_in_the_controls_tab_stops_its_calls_and_on_brings_it_back(tmp_path):
    from contentintel import services as SVC
    data = tmp_path / "data"
    (data / "_shared").mkdir(parents=True)
    settings = SVC.load_settings(None, str(data))
    tab = SVC.sheet_tab(settings, str(data), "2026-12-28T05:00:00Z")                              # what the update writes to the sheet
    cols = list(tab["columns"])
    rows = [cols] + [[r.get(c, "") for c in cols] for r in tab["rows_by_key"].values()]
    row = next(r for r in rows if r[cols.index("key")] == "services.ai_gateway.channels.groq")
    row[cols.index("value")] = "off"                                                                 # a person turns groq off in the Controls tab
    changes, problems = SVC.apply_sheet_controls(rows, settings, str(data), "2026-12-28T05:05:00Z")
    assert not problems and any("groq" in c for c in changes), (changes, problems)
    after = SVC.load_settings(None, str(data))
    assert after["services"]["ai_gateway"]["channels"]["groq"] is False and after["services"]["ai_gateway"]["channels"]["kilo"] is True
