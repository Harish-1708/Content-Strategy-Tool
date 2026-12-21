"""FOLLOW-UP 59 (Update 111 / v58): the fixes for what the v57 live runs showed, each pinned with an assertion that fails when the fix is taken out
(see U114A in tests/sabotage/update70_mutations.py)."""
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"


def _wf(name):
    return (WF / name).read_text(encoding="utf-8")


# ---- the three generation workflows are RESULT FIRST ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,calls", [("generation.yml", 4), ("photo-trial.yml", 1), ("video-trial.yml", 1)])
def test_generation_and_the_two_trial_workflows_write_their_summary_result_first(name, calls):
    text = _wf(name)
    assert text.count("| bash .github/scripts/result-first-tee.sh") == calls
    assert 'tee -a "$GITHUB_STEP_SUMMARY"' not in text
    assert "code=${PIPESTATUS[0]}" in text                                                # the step's verdict is still the command's, not the tee's
    yaml.safe_load(text)


def test_every_workflow_that_writes_a_command_summary_is_result_first_and_the_counts_are_true():
    files = sorted(WF.glob("*.yml"))
    first = [f for f in files if "result-first-tee.sh" in f.read_text(encoding="utf-8")]
    calls = sum(f.read_text(encoding="utf-8").count("result-first-tee.sh") for f in first)
    assert len(files) == 37 and len(first) == 37 and calls >= 100                         # FOLLOW-UP 70 item 15: 37 of 37 (it was 31 of 37 in the Follow-up 59 answer)
    plain = [f.name for f in files if 'tee -a "$GITHUB_STEP_SUMMARY"' in f.read_text(encoding="utf-8")]
    assert plain == ["agent-reach-cloudrun.yml", "research-tools.yml", "tests.yml"] or set(plain) <= {"agent-reach-cloudrun.yml", "research-tools.yml", "tests.yml"}


def _run_tee(tmp_path, lines):
    summary = tmp_path / "s.md"
    subprocess.run(["bash", str(ROOT / ".github/scripts/result-first-tee.sh")], input="\n".join(lines) + "\n", text=True, capture_output=True, env={"GITHUB_STEP_SUMMARY": str(summary), "PATH": "/usr/bin:/bin"}, cwd=ROOT)
    return summary.read_text(encoding="utf-8")


def test_the_summary_gets_an_evidence_block_above_the_full_log(tmp_path):
    out = _run_tee(tmp_path, ["noise", "route ladder: 4 address(es) already in the Idea Bank are known before any Apify spend", "yield ledger (kept per asked): no history yet",
                              "embeddings: provider jina", "header proof (x): columns proof OK", "PUSHED SHA (remote head of main): abc1234", "RESULT done"])
    assert out.index("RESULT (read this first)") < out.index("EVIDENCE") < out.index("----- full log -----")
    ev = out[out.index("EVIDENCE"):out.index("----- full log -----")]
    assert "known before any Apify" in ev and "yield ledger" in ev and "embeddings: provider" in ev and "columns proof OK" in ev and "PUSHED SHA" in ev and "noise" not in ev


def test_a_log_with_no_evidence_gets_no_empty_evidence_block(tmp_path):
    assert "EVIDENCE" not in _run_tee(tmp_path, ["just a line"])


# ---- the Brief save step, the 8-slice totals and the catch map ------------------------------------------------------------------------------------------

def test_the_brief_save_step_runs_only_after_a_checkout_so_an_empty_ask_ends_cleanly():
    wf = yaml.safe_load(_wf("brief.yml"))
    steps = next(j for j in wf["jobs"].values() if any(s.get("name") == "Save the data" for s in j["steps"]))["steps"]
    save = next(s for s in steps if s.get("name") == "Save the data")
    co = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout"))
    assert co.get("id") == "checkout" and "steps.checkout.outcome == 'success'" in save["if"] and "always()" in save["if"]
    assert steps.index(co) > 0 and "Input missing" in str(steps[0])                       # the empty-ask check still comes first, before anything is spent


def test_the_sabotage_totals_count_eight_observatory_slices_and_a_workflow_merges_and_commits_the_catch_map():
    text = _wf("tests.yml")
    assert "of 8 slice(s) reported" in text and "of 6 slice" not in text and "len(obs) < 8" in text
    wf = yaml.safe_load(_wf("sabotage-catch-map.yml"))
    steps = wf["jobs"]["merge"]["steps"]
    run = " ".join(str(s.get("run", "")) for s in steps)
    assert wf["permissions"]["contents"] == "write" and wf["concurrency"]["group"] == "sabotage-catch-map" and wf["concurrency"]["cancel-in-progress"] is False          # FOLLOW-UP 62: its own group, a Catalogue sync cannot displace it
    assert "gh run download" in run and "merged[bug] = owner_slice[bug][1]" in run and "obs-slices/*/catch_map.json" in run
    save = next(s for s in steps if s.get("name") == "Save the data and give the verdict")
    assert "always()" in save["if"] and "push-with-retry.sh" in save["run"] and "tests/sabotage/catch_map.json" in save["run"]


# ---- the push summary and the sheet proof ---------------------------------------------------------------------------------------------------------------

def test_the_push_script_writes_the_pushed_sha_into_the_summary_not_only_the_log():
    sh = (ROOT / ".github/scripts/push-with-retry.sh").read_text(encoding="utf-8")
    assert 'PUSHED SHA ${pushed:-unknown} on $branch" >> "$GITHUB_STEP_SUMMARY"' in sh


class _WS:
    def __init__(self, head):
        self.head = head

    def row_values(self, n):
        return list(self.head)


def test_the_sheet_header_proof_names_each_new_column_and_says_decision_was_left_alone(monkeypatch):
    from contentintel import ideabank as ib, sheets as S
    monkeypatch.setattr(S, "_call", lambda f, *a, **k: f(*a, **k))
    head = ["idea_id", "kind", "Decision", "Notes"] + list(ib.IDEABANK_COLUMNS[2:])
    head = [h for h in head if h not in ib.IDEABANK_COLUMNS[-5:]] + list(ib.IDEABANK_COLUMNS[-5:])
    line = S._header_proof(_WS(head), "swoveralls", False)
    assert "columns proof OK" in line and all(f"{c}=col " in line for c in ib.IDEABANK_COLUMNS[-5:]) and "Decision=col 3 (untouched" in line
    bad = S._header_proof(_WS(head[:-2]), "swoveralls", False)
    assert "MISSING" in bad and ib.IDEABANK_COLUMNS[-1] in bad
    assert "dry run" in S._header_proof(None, "x", True)

    class Boom:
        def row_values(self, n):
            raise OSError("quota")
    assert "could not read" in S._header_proof(Boom(), "x", False)


def test_the_idea_bank_sync_calls_the_header_proof_after_the_tab_is_written():
    src = (ROOT / "contentintel" / "sheets.py").read_text(encoding="utf-8")
    assert src.index("dry_run=dry_run, starter_manual=STARTER_MANUAL[IDEABANK])") < src.index("report.notes.append(_header_proof(ws, brand.slug, dry_run))")


# ---- identity 2, plan() gone, the cap-versus-dollars line, orphans ------------------------------------------------------------------------------------------

def test_intake_identity_two_is_printed_per_method_and_flags_counts_that_do_not_reconcile():
    from contentintel import route_ladder as RL
    line, problems = RL.intake_line("primary", 100, 40, 10)
    assert problems == [] and "100 paid item(s) read = 10 kept + 30 rejected + 60 already known" in line and "BOTH IDENTITIES HOLD" in line
    line, _ = RL.intake_line("secondary", 0, 5, 2)
    assert "5 more item(s) came from the free routes" in line
    assert RL.reconcile(10, 10, 0, 0, 0, 1, 1, 1) and "fetched 10 != kept 1" in RL.reconcile(10, 10, 0, 0, 0, 1, 1, 1)[0]


def test_collect_result_by_method_prints_identity_two_for_each_way(tmp_path):
    src = (ROOT / "contentintel" / "two_way.py").read_text(encoding="utf-8")
    assert "RL.intake_line(way, items, taken, kept)[0]" in src


def test_the_unused_planner_is_deleted_and_prefetch_is_what_skips_known_targets():
    from contentintel import route_ladder as RL
    assert not hasattr(RL, "plan") and hasattr(RL, "prefetch") and hasattr(RL, "set_known")


def test_the_cap_versus_dollars_line_gives_the_cap_the_dollars_and_which_key_is_spent_first(monkeypatch):
    from contentintel import apify as A
    known = [{"limit": 5.0, "used": 4.0, "ends": "2027-01-20"}, {"limit": 5.0, "used": 1.0, "ends": "2027-01-05"}, {"limit": 5.0, "used": 5.0, "ends": "2027-01-01"}]
    line = A.cap_vs_dollars_lines(known, 5.0)[0]
    assert "item cap 3625 = 3 key(s)" in line and "$15.00 the keys hold" in line and "$5.00 still unspent" in line and "cycle ends 2027-01-05" in line and "none paused while it has money" in line


def test_the_wiring_guard_has_no_permanent_exception_and_the_orphan_module_is_gone():
    assert not (ROOT / "contentintel" / "gmail_otp.py").exists()
    from tests import test_followup58 as T58                                                  # noqa: F401
    assert T58.KNOWN_ORPHANS == []


# ---- embeddings: the cache survives several brands, the report says what it did ------------------------------------------------------------------------

def _post(calls):
    class R:
        status_code = 200

        def __init__(self, n):
            self.n = n

        def json(self):
            return {"data": [{"index": i, "embedding": [1.0, 2.0]} for i in range(self.n)], "usage": {"total_tokens": 5 * self.n}}
    def post(url, headers=None, json=None, timeout=0):
        calls.append(list(json["input"]))
        return R(len(json["input"]))
    return post


def test_two_embedders_sharing_one_cache_file_both_survive_and_the_token_count_adds_up(tmp_path):
    from contentintel import embeddings as E
    path, calls = tmp_path / "c.json", []
    a = E.Embedder({"JINA_API_KEY": "k"}, cache_path=path, post=_post(calls))
    b = E.Embedder({"JINA_API_KEY": "k"}, cache_path=path, post=_post(calls))             # both loaded the (empty) file at start: one per brand, like the live run
    a.vectors(["one", "two"])
    b.vectors(["three"])
    a.save()
    b.save()
    c = E.Embedder({"JINA_API_KEY": "k"}, cache_path=path, post=_post(calls))
    got, _ = c.vectors(["one", "two", "three"])
    assert len(got) == 3 and c.cached == 3 and c.embedded == 0
    assert c.data["tokens_used"] == 15


def test_the_embedding_report_says_ready_not_asked_when_nothing_needed_a_vector_and_none_when_no_key(tmp_path):
    from contentintel import embeddings as E
    ready = " ".join(E.Embedder({"JINA_API_KEY": "k"}, cache_path=tmp_path / "a.json").report())
    assert "ready, not asked" in ready and "provider none" not in ready
    none = " ".join(E.Embedder({}, cache_path=tmp_path / "b.json").report())
    assert "no embedding key is set" in none and "JINA_API_KEY" in none


# ---- Collect always prints its evidence lines; Inspiration keeps minutes for the scout ----------------------------------------------------------------

def test_main_prints_the_route_table_and_the_yield_ledger_lines_on_every_collect_even_with_no_apify_read():
    src = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    assert "for _line in _RL.table_lines() if (_RL.CALLS or (argv or sys.argv[1:] or [''])[0] == 'collect') else ():" in src
    assert "yield ledger (kept per asked, per source" in src and "no history yet, so nothing is throttled" in src


def test_the_route_table_says_no_apify_read_was_made_when_there_was_none():
    from contentintel import route_ladder as RL
    RL.reset_run()
    assert RL.table_lines()[0].startswith("route table: no Apify read was made this run")


def test_the_inspiration_top_ups_stop_early_so_the_scout_keeps_its_reserved_minutes():
    from contentintel import inspiration as INS
    assert INS.DEFAULTS["scout_reserve_minutes"] == 3 and INS.DEFAULTS["find_minutes"] == 8
    cfg = yaml.safe_load((ROOT / "inspiration.yaml").read_text(encoding="utf-8"))
    assert cfg["scout_reserve_minutes"] == 3
    body = (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")
    assert 'float(cfg.get("find_minutes", 8)) - float(cfg.get("scout_reserve_minutes", 3))' in body
    assert 'sc["scout_enabled"] and _over(float(cfg.get("find_minutes", 8)) + 1.0)' in body


def test_a_brief_that_names_its_rules_folder_says_so_in_the_log():
    src = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    assert 'rules: briefs/{args.brief}/rules.yaml, the folder you named (no default needed)' in src


def test_the_budget_report_ends_with_the_cap_versus_money_line():
    from contentintel import apify as A

    class One:
        def usage(self):
            return {"used": 1.0, "limit": 5.0, "ends": "2026-12-20"}
    lines, left = A.budget_report(One())
    assert left == 4.0 and any(l.startswith("  reconcile cap vs money: item cap 3625") for l in lines) and "$4.00 still unspent" in lines[-1]


def test_the_catch_map_workflow_writes_the_merged_file_only_when_slice_maps_were_found():
    text = _wf("sabotage-catch-map.yml")
    assert "if files and not unchanged:" in text and "json.dump(merged, open(\"tests/sabotage/catch_map.json\", \"w\")" in text and "NO slice maps" in text


def test_a_cache_that_already_holds_tokens_is_not_counted_twice_when_saved(tmp_path):
    from contentintel import embeddings as E
    path = tmp_path / "c.json"
    path.write_text('{"vectors": {}, "tokens_used": 10}', encoding="utf-8")
    e = E.Embedder({"JINA_API_KEY": "k"}, cache_path=path, post=_post([]))
    e.vectors(["x"])                                                                           # +5 tokens
    e.save()
    assert E.Embedder({"JINA_API_KEY": "k"}, cache_path=path).data["tokens_used"] == 15


def test_every_collect_step_that_can_embed_has_the_embedding_key():
    wf = yaml.safe_load(_wf("collect.yml"))
    steps = [s for j in wf["jobs"].values() for s in j["steps"]]
    for prefix in ("Secondary loop (AI scout angles)", "Secondary, bring the AI scout items", "Secondary, quality and diversity layer", "Add new items to the Idea Bank", "Collect"):
        step = next(s for s in steps if str(s.get("name", "")).startswith(prefix))
        assert "JINA_API_KEY" in (step.get("env") or {}), prefix
