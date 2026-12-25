"""AUDIT-FIX group C (2026-12-21): the workflows, the wrong-brand monitor, the Collector Health tab, the Controls switches, the docs and the catch map.

Each test here fails when its fix is taken back (the sabotage check recorded in the group's notes)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import ROOT

WF = ROOT / ".github" / "workflows"


def _wf(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _step(wf, job, prefix):
    return next(s for s in _wf(wf)["jobs"][job]["steps"] if str(s.get("name", "")).startswith(prefix))


# ---- W02: the closing-check test does not read the runner's own workflow ------------------------------------------------------------------------------------------------------------
def test_w02_the_verdict_test_narrows_the_blame_from_ai_gateway_even_when_github_points_at_tests_yml(monkeypatch):
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "owner/repo/.github/workflows/tests.yml@refs/heads/main")          # what the runner sets inside Tests on GitHub
    monkeypatch.setenv("GITHUB_WORKFLOW", "Tests")
    import tests.test_followup72 as T72
    rc, out = T72._verdict({"mock": "failure", "live": "skipped"})
    assert rc == 1 and "RESULT: job live was SKIPPED because job mock ended failure: it never ran" in out
    assert "NOT narrowed" not in out                                                                         # the job graph really came from ai-gateway.yml (live needs mock)
    rc2, out2 = T72._verdict({"guard": "success", "collect": "skipped"})
    assert rc2 == 0 and "RESULT" not in out2
    T72.test_a_job_skipped_because_an_earlier_job_failed_is_named_and_a_skip_by_design_is_not()                 # the original test passes with the GitHub value set


# ---- W06: the wrong-brand monitor -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _brands(tmp_path):
    brands, data = tmp_path / "brands", tmp_path / "data"
    for slug, name, dom in (("alpha", "Alpha Goods", "alphagoods.example"), ("bravo", "Bravo Bakes", "bravobakes.example")):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {name}\ndomain: {dom}\n", encoding="utf-8")
    return str(data), str(brands), data


def _put(data, rel, text):
    p = data / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_w06_a_competitor_mention_in_an_analysis_file_is_allowed_but_the_same_words_in_a_brief_stay_a_finding(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _brands(tmp_path)
    _put(d, "bravo/extras/stage_seo_lens.json", json.dumps({"text": "Content gaps: 1. Robes for women. Competitors like Alpha Goods and PajamaCo have explicit pages."}))
    _put(d, "bravo/briefs/b1.md", "Competitors like Alpha Goods have explicit pages.")                         # briefs are the brand's own output: never allowed
    found = BG.scan(data, brands)
    assert [(f[0], f[1]) for f in found] == [("bravo", "bravo/briefs/b1.md")]
    assert [(a[0], a[1], a[2]) for a in BG.ALLOWED] == [("bravo", "bravo/extras/stage_seo_lens.json", "alpha")]
    r = BG.run(data, brands)
    assert r["found"] == 1 and any(line.startswith("competitor mention (allowed): bravo: bravo/extras/stage_seo_lens.json names alpha") for line in r["lines"])


def test_w06_one_plain_mention_beside_a_competitor_mention_keeps_the_file_a_finding(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _brands(tmp_path)
    _put(d, "bravo/research/notes.txt", "Competitors like Alpha Goods sell hats.\nWe should open on the Alpha Goods home page.")
    found = BG.scan(data, brands)
    assert len(found) == 1 and "open on the Alpha Goods home page" in found[0][4] and BG.ALLOWED == []


def test_w06_a_search_record_asking_for_competitors_is_allowed_and_one_asking_for_something_else_is_not(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _brands(tmp_path)
    rec1 = {"query": '"Bravo Bakes" competitors', "results": [{"snippet": "Top rivals list: Alpha Goods, Crumbs Co"}]}
    rec2 = {"query": '"Bravo Bakes" TikTok', "results": [{"snippet": "Bravo Bakes on TikTok"}]}
    _put(d, "bravo/research/searches.jsonl", json.dumps(rec1) + "\n" + json.dumps(rec2) + "\n")
    assert BG.scan(data, brands) == [] and len(BG.ALLOWED) == 1
    rec3 = {"query": '"Bravo Bakes" TikTok', "results": [{"snippet": "Bravo Bakes and Alpha Goods spent more than $2"}]}
    _put(d, "bravo/research/searches.jsonl", json.dumps(rec1) + "\n" + json.dumps(rec2) + "\n" + json.dumps(rec3) + "\n")
    found = BG.scan(data, brands)
    assert len(found) == 1 and "spent more than" in found[0][4] and BG.ALLOWED == []


def _tree(d):
    return {str(p): p.read_text() for p in sorted(Path(d).rglob("*")) if p.is_file()}


def test_w06_the_read_only_monitor_is_red_only_for_a_new_finding_and_still_prints_every_finding(tmp_path, capsys):
    from contentintel import brand_guard as BG
    data, brands, d = _brands(tmp_path)
    _put(d, "bravo/ideabank/items.json", '{"idea": "Alpha Goods loves this"}')
    before = _tree(d)
    assert BG.main(["--read-only", data, brands]) == 1                                                     # nothing recorded yet: the finding is new
    out = capsys.readouterr().out
    assert "wrong-brand NEW: bravo: bravo/ideabank/items.json names alpha" in out and _tree(d) == before    # the read-only run wrote nothing
    assert BG.main(["--propose", data, brands]) == 1                                                       # Brand fix's write_proposals records it (pending)
    capsys.readouterr()
    after_record = _tree(d)
    assert BG.main(["--read-only", data, brands]) == 0                                                     # known: not red again
    out = capsys.readouterr().out
    assert "wrong-brand: bravo: bravo/ideabank/items.json names alpha" in out and "0 of 1 finding(s) NEW" in out and "::warning::" in out
    assert _tree(d) == after_record
    assert BG.main([data, brands]) == 1                                                                    # a plain call keeps its old exit: 1 on any finding
    capsys.readouterr()
    _put(d, "bravo/briefs/b2.md", "Shot of AlphaGoods.example")
    assert BG.main(["--read-only", data, brands]) == 1                                                     # a NEW finding turns it red again
    out = capsys.readouterr().out
    assert "wrong-brand NEW: bravo: bravo/briefs/b2.md" in out and "wrong-brand NEW: bravo: bravo/ideabank/items.json" not in out


def test_w06_brand_fix_runs_the_monitor_with_new_only_and_the_env_switch_works(tmp_path, monkeypatch, capsys):
    from contentintel import brand_guard as BG
    step = _step("brand-fix.yml", "fix", "Fix the wrong-brand data")
    assert step["env"]["BRAND_GUARD_NEW_ONLY"] == "true"
    assert "python -m contentintel.brand_guard $flag 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?" in step["run"]
    assert "python -m contentintel.brand_guard --read-only 2>&1" in (WF / "in-use-audit.yml").read_text(encoding="utf-8")
    data, brands, d = _brands(tmp_path)
    _put(d, "bravo/ideabank/items.json", '{"idea": "Alpha Goods loves this"}')
    BG.main(["--propose", data, brands])
    monkeypatch.setenv("BRAND_GUARD_NEW_ONLY", "true")
    assert BG.main(["--apply-approved", data, brands]) == 0                                               # the scheduled Brand fix: the recorded finding no longer turns it red
    monkeypatch.delenv("BRAND_GUARD_NEW_ONLY")
    assert BG.main(["--apply-approved", data, brands]) == 1


def test_w06_the_real_seo_lens_competitor_line_is_allowed():
    from contentintel import brand_guard as BG
    BG.scan(str(ROOT / "data"), str(ROOT / "brands"))
    if not (ROOT / "data" / "duderobe" / "extras" / "stage_seo_lens.json").is_file():
        pytest.skip("no live data in this copy")
    assert any(a[1] == "duderobe/extras/stage_seo_lens.json" for a in BG.ALLOWED)


# ---- W04: one restart at a time, never into a queue that already has a waiting run -------------------------------------------------------------------------------------------------------
def test_w04_queue_watch_starts_at_most_one_lost_run(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {})
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Brand fix\nCatalogue sync\nProvider health\n", "count.txt": "3\n", "since.txt": "x\n"})
    log = (tmp_path / "requests.log").read_text()
    assert r.returncode == 0 and log.count("workflow run ") == 1
    summary = (tmp_path / "summary.md").read_text()
    assert "NOT STARTED AGAIN: Catalogue sync: the cap of 1 restart per Queue watch run" in summary and "NOT STARTED AGAIN: Provider health: the cap of 1 restart" in summary


def test_w04_queue_watch_does_not_restart_into_a_group_that_already_has_a_waiting_run(tmp_path):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, {"status=queued@.head_branch": "Observatory\t32\tschedule\tmain"})          # a waiting run of ANOTHER catalogue-data workflow (ANSWERS-17: Provider health has its own queue since 22 Dec 2026)
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"requeue.txt": "Catalogue sync\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert r.returncode == 0 and "workflow run" not in (tmp_path / "requests.log").read_text()
    assert "its queue (group catalogue-data) already holds a waiting run, Observatory #32" in (tmp_path / "summary.md").read_text()
    (tmp_path / "b").mkdir()
    env2 = _fake_gh73(tmp_path / "b", {"status=queued@.head_branch": "Tests\t9\tpush\tmain"})                 # a waiting run of a DIFFERENT group is no reason to wait
    r2 = _qw_run(tmp_path / "b", "Start a lost SCHEDULED", env2, pre={"requeue.txt": "Catalogue sync\n", "count.txt": "1\n", "since.txt": "x\n"})
    assert r2.returncode == 0 and (tmp_path / "b" / "requests.log").read_text().count("workflow run Catalogue sync") == 1


def _fake_bin(tmp_path, eligible):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "gh").write_text('#!/usr/bin/env bash\necho "$*" >> "$GH_LOG"\n', encoding="utf-8")
    (b / "python").write_text("#!/usr/bin/env bash\n" + "".join(f'echo "sessions: {p}: password backup ELIGIBLE (three checks in a row)"\n' for p in eligible), encoding="utf-8")
    for f in b.iterdir():
        f.chmod(0o755)
    return b


def test_w04_stored_sessions_starts_one_backup_and_chains_the_sheets_update_to_it(tmp_path):
    b = _fake_bin(tmp_path, ["instagram", "tiktok"])
    hand = _step("sessions.yml", "sessions", "Password backup hand-off")
    sheets = _step("sessions.yml", "sessions", "Update the Google Sheets with what was found")
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "GH_LOG": str(tmp_path / "gh.log"), "GITHUB_OUTPUT": str(tmp_path / "out.txt"), "AUTO_BACKUP": "true", "SHEETS_AFTER": "true",
           "GITHUB_STEP_SUMMARY": str(tmp_path / "sum.md"), "GITHUB_REF_NAME": "main"}
    r = subprocess.run(["bash", "-c", hand["run"]], cwd=ROOT, capture_output=True, text=True, env=env)
    log = (tmp_path / "gh.log").read_text()
    assert log.count("workflow run sessions-password-backup.yml") == 1 and "-f platform=instagram -f then_sheets=true" in log
    assert "tiktok is eligible but was NOT started in this run" in r.stdout and (tmp_path / "out.txt").read_text().strip() == "started=true"
    r2 = subprocess.run(["bash", "-c", sheets["run"]], capture_output=True, text=True, env={**env, "BACKUP_STARTED": "true"})
    assert r2.returncode == 0 and "CHAINED" in r2.stdout and "sheets.yml" not in (tmp_path / "gh.log").read_text()
    subprocess.run(["bash", "-c", sheets["run"]], capture_output=True, text=True, env={**env, "BACKUP_STARTED": ""})
    assert "workflow run sheets.yml --ref main -f brand=all -f dry_run=false" in (tmp_path / "gh.log").read_text()          # no backup started: the Sheets update is dispatched as before


def test_w04_the_password_backup_starts_the_chained_sheets_update_only_when_asked():
    wf = _wf("sessions-password-backup.yml")
    inp = wf[True]["workflow_dispatch"]["inputs"]["then_sheets"]
    assert inp["type"] == "boolean" and inp["default"] is False and wf["permissions"]["actions"] == "write"
    chain = _step("sessions-password-backup.yml", "backup", "Chained Sheets update")
    assert chain["if"].replace(" ", "") == "${{!cancelled()&&inputs.then_sheets}}" and "gh workflow run sheets.yml" in chain["run"]


# ---- W13: a cancelled run saves nothing, in every workflow ------------------------------------------------------------------------------------------------------------------------------------
def test_w13_every_save_step_that_runs_under_always_passes_the_cancel_state_to_the_save_helper():
    missing, count = [], 0
    for p in sorted(WF.glob("*.yml")):
        for jn, job in (yaml.safe_load(p.read_text(encoding="utf-8")).get("jobs") or {}).items():
            for st in job.get("steps", []):
                if "push-with-retry" in str(st.get("run", "")):
                    count += 1
                    val = str((st.get("env") or {}).get("CANCELLED", ""))
                    if "always()" in str(st.get("if", "")) and val.replace(" ", "") not in ("${{job.status=='cancelled'}}", "${{steps.cancelcheck.outputs.cancelled}}"):
                        missing.append(f"{p.name}:{st.get('name')}")
    assert count >= 30 and missing == []


def test_w13_the_save_helper_saves_nothing_for_a_cancelled_run(tmp_path):
    r = subprocess.run(["bash", str(ROOT / ".github/scripts/push-with-retry.sh")], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "CANCELLED": "true"})
    assert r.returncode == 0 and "NOT SAVED: this run was cancelled" in r.stdout


# ---- W14: a save that meets an owner upload keeps the owner's file -------------------------------------------------------------------------------------------------------------------------------
def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_w14_a_rebase_conflict_on_a_yaml_file_keeps_the_owners_copy_and_still_saves_the_runs_json(tmp_path):
    origin, a, b = tmp_path / "origin.git", tmp_path / "a", tmp_path / "b"
    _git(tmp_path, "init", "-q", "--bare", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(a))
    _git(a, "checkout", "-q", "-b", "main")
    (a / "ai_lanes.yaml").write_text("v: 1\n")
    (a / "health.json").write_text('{"a": 1}\n')
    _git(a, "add", ".")
    _git(a, "commit", "-qm", "init")
    _git(a, "push", "-q", "origin", "main")
    _git(tmp_path, "clone", "-q", "-b", "main", str(origin), str(b))
    (b / "ai_lanes.yaml").write_text("v: owner upload\n")                                                  # the owner's upload lands while the run works
    _git(b, "commit", "-qam", "owner")
    _git(b, "push", "-q", "origin", "main")
    (a / "ai_lanes.yaml").write_text("v: written by the run\n")
    (a / "health.json").write_text('{"a": 1, "b": 2}\n')
    _git(a, "commit", "-qam", "run")
    r = subprocess.run(["bash", str(ROOT / ".github/scripts/push-with-retry.sh")], cwd=a, capture_output=True, text=True, env={**os.environ, "SAVE_TRIES": "2", "SAVE_WAIT": "0", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    assert r.returncode == 0 and "NOT SAVED (kept the repository's newer copy): ai_lanes.yaml" in r.stdout
    c = tmp_path / "c"
    _git(tmp_path, "clone", "-q", "-b", "main", str(origin), str(c))
    assert (c / "ai_lanes.yaml").read_text() == "v: owner upload\n"                                       # the owner's upload was NOT reverted
    assert json.loads((c / "health.json").read_text()) == {"a": 1, "b": 2}                                 # the run's own data was saved


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_w14_a_run_whose_only_change_was_dropped_skips_its_empty_commit_and_ends_saved(tmp_path):
    origin, a, b = tmp_path / "origin.git", tmp_path / "a", tmp_path / "b"
    _git(tmp_path, "init", "-q", "--bare", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(a))
    _git(a, "checkout", "-q", "-b", "main")
    (a / "notes.md").write_text("one\n")
    _git(a, "add", ".")
    _git(a, "commit", "-qm", "init")
    _git(a, "push", "-q", "origin", "main")
    _git(tmp_path, "clone", "-q", "-b", "main", str(origin), str(b))
    (b / "notes.md").write_text("owner\n")
    _git(b, "commit", "-qam", "owner")
    _git(b, "push", "-q", "origin", "main")
    (a / "notes.md").write_text("run\n")
    _git(a, "commit", "-qam", "run")
    r = subprocess.run(["bash", str(ROOT / ".github/scripts/push-with-retry.sh")], cwd=a, capture_output=True, text=True, env={**os.environ, "SAVE_TRIES": "1", "SAVE_WAIT": "0", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    assert r.returncode == 0 and "SAVED: pushed" in r.stdout and (a / "notes.md").read_text() == "owner\n"


# ---- W11: the full sabotage run leaves runners free ---------------------------------------------------------------------------------------------------------------------------------------------
def test_w11_the_observatory_slices_are_capped_and_the_counts_and_text_match():
    wf = _wf("tests.yml")
    obs, main = wf["jobs"]["sabotage-full-observatory"]["strategy"], wf["jobs"]["sabotage-full-main"]["strategy"]
    assert obs["max-parallel"] == 4 and len(obs["matrix"]["chunk"]) == 8 and len(main["matrix"]["chunk"]) == 12            # same slices and coverage, fewer at once
    assert 1 + obs["max-parallel"] + 8 <= 13
    desc = wf[True]["workflow_dispatch"]["inputs"]["sabotage_full"]["description"]
    assert "20 parallel slices" in desc and "18 parallel slices" not in desc


# ---- W22: the catch map runs only after a Tests run that finished success or failure -------------------------------------------------------------------------------------------------------------
def _catch_map_runs(conclusion, event="workflow_run", branch="main", run_event="push"):
    cond = _wf("sabotage-catch-map.yml")["jobs"]["merge"]["if"]
    expr = cond.strip()[3:-2]
    expr = expr.replace("github.event.workflow_run.event", repr(run_event))                                     # ANSWERS G N20: how the finished Tests run was started (push, or a person's full run)
    expr = expr.replace("github.event_name", repr(event)).replace("github.event.workflow_run.head_branch", repr(branch)).replace("github.event.workflow_run.conclusion", repr(conclusion))
    expr = expr.replace("contains(fromJSON('[\"success\",\"failure\"]'), ", "(lambda v: v in ('success', 'failure'))(").replace("||", " or ").replace("&&", " and ")
    return eval(expr)                                                                                          # noqa: S307 - a fixed expression from the repository's own workflow file


def test_w22_the_catch_map_merges_only_after_a_success_or_a_failure():
    assert _catch_map_runs("success") and _catch_map_runs("failure")
    assert not _catch_map_runs("cancelled") and not _catch_map_runs("skipped") and not _catch_map_runs("neutral") and not _catch_map_runs("stale")
    assert _catch_map_runs("cancelled", event="workflow_dispatch") and not _catch_map_runs("success", branch="other")
    assert _catch_map_runs("cancelled", run_event="workflow_dispatch") and not _catch_map_runs("cancelled", run_event="push")          # ANSWERS G N20: a full run stopped by its time limit is merged; a cancelled push run still never is


# ---- S09: the Controls switches follow ai_providers.yaml ----------------------------------------------------------------------------------------------------------------------------------------------
def test_s09_every_enabled_provider_gets_its_two_switches_read_from_the_file(tmp_path):
    from contentintel.observatory import config as OC
    p = tmp_path / "ai_providers.yaml"
    p.write_text(yaml.safe_dump({"providers": {"claude": {"enabled": True}, "groq": {"enabled": True}, "newprov": {"enabled": True}, "offprov": {"enabled": False},
                                               "gone": {"enabled": True, "retired": {"date": "2026-07-30"}}, "cohere": {"enabled": True}}}), encoding="utf-8")
    assert OC.gateway_providers(p, known=("cohere", "groq", "zhipu")) == ("cohere", "groq", "newprov")     # known order kept, a new one added, off/retired/Claude left out
    assert OC.gateway_providers(tmp_path / "missing.yaml", known=("a", "b")) == ("a", "b")
    real = sorted(k for k, v in yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))["providers"].items() if v.get("enabled") and not v.get("retired") and k != "claude")
    assert sorted(OC.GATEWAY_PROVIDERS) == real


def test_s09_every_provider_switch_in_controls_is_honoured_by_the_router(tmp_path):
    from contentintel import health as HLTH, services as SVC, sources as SRCS
    from contentintel.observatory import config as OC
    from contentintel.store import Store
    for p in OC.GATEWAY_PROVIDERS:
        assert SVC.BY_KEY[f"services.ai_gateway.channels.{p}"]["default"] is True and SVC.BY_KEY[f"services.ai_internal_data.channels.{p}"]["default"] is True
    store = Store(tmp_path / "data")
    ledger = HLTH.HealthLedger.load(store, SRCS.load_sources(ROOT / "sources.yaml"))
    settings = SVC.load_settings(None, str(tmp_path))
    settings["services"]["ai_gateway"]["channels"] = {p: False for p in OC.GATEWAY_PROVIDERS}
    settings["services"]["ai_internal_data"]["channels"] = {p: False for p in OC.GATEWAY_PROVIDERS}
    kw = dict(providers_config=str(ROOT / "ai_providers.yaml"), lanes_config=str(ROOT / "ai_lanes.yaml"), gateway_dir=str(tmp_path / "no-gateway"), workdir=str(tmp_path / "ai-work"))
    *_rest, notes, finish = SVC.ai_stack(store, ledger, {}, settings=settings, **kw)
    finish()
    for p in OC.GATEWAY_PROVIDERS:
        assert any(n.startswith(f"SKIPPED: {p}: switched off by the owner") for n in notes), p
        assert any(n.startswith(f"NOTE: {p}: Internal data switched off by the owner") for n in notes), p


# ---- S04: the Collector Health tab shows what the latest attempt did ------------------------------------------------------------------------------------------------------------------------------------
def test_s04_a_healthy_route_whose_latest_attempt_failed_shows_degraded_and_an_old_error_says_it_is_old(tmp_path):
    from contentintel import contract as K, health as H
    from stage1_helpers import NOW, at, registry
    led = H.HealthLedger({}, registry(tmp_path))
    src, rt = "tiktok", "browser"
    led.record_acceptance({"at": at(NOW, hours=-1), "run": "r", "source": src, "route": rt, "items": 3, "passed": True, "code": "", "message": "ok", "version": "v", "route_hash": led.route_hash(src, rt)})
    led.observe(src, rt, ok=False, code=K.TIMEOUT, message="the page timed out", now=NOW)
    later = at(NOW, minutes=10)                                                                                # after the 60-second rest
    row = next(r for r in led.rows(later) if r["route_key"] == f"{src}|{rt}")
    assert row["status"] == "degraded" and row["last_success"] == at(NOW, hours=-1) and row["error_code"] == K.TIMEOUT
    assert led.status(src, rt, later) == "healthy"                                                              # the ledger's own status (scoring, routes) is unchanged
    led.observe(src, rt, ok=True, items=2, now=at(NOW, minutes=20))
    row = next(r for r in led.rows(at(NOW, minutes=30)) if r["route_key"] == f"{src}|{rt}")
    assert row["status"] == "healthy" and row["last_error"].startswith("the page timed out") and f"(at {NOW[:10]}; an OLDER error" in row["last_error"]


# ---- D05: the docs say what is true now --------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_d05_the_out_of_date_doc_lines_are_corrected():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Nothing in the platform calls the router yet" not in readme and "## Batch 2 (in progress)" not in readme and "## Audit fix update (2026-12-21)" in readme
    matrix = (ROOT / "docs/platform/integration-matrix.md").read_text(encoding="utf-8")
    assert "Actions are on hold" not in matrix
    lanes = (ROOT / "docs/ai/ranked-lanes.md").read_text(encoding="utf-8")
    assert "| NOT YET MEASURED" not in lanes and "No provider has been measured per job yet" not in lanes and "Pool retest" in lanes
    money = (ROOT / "docs/platform/apify-budget.md").read_text(encoding="utf-8")
    gw = yaml.safe_load((ROOT / "apify_gateway.yaml").read_text(encoding="utf-8"))
    keys = len(gw["keys"])
    assert f"**Budget used now: {keys * 5} dollars a month = {keys} working keys" in money and f"{next(v for v in gw.values() if isinstance(v, dict) and 'total' in v)['total']:,}" in money


# ---- D06: the catch map names real test files -----------------------------------------------------------------------------------------------------------------------------------------------------------
def test_d06_every_catch_map_entry_names_a_test_file_that_exists_and_the_parser_prefers_pytests_summary_line():
    cm = json.loads((ROOT / "tests/sabotage/catch_map.json").read_text(encoding="utf-8"))
    missing = sorted({v for v in cm.values() if isinstance(v, str) and v.startswith("tests/") and not (ROOT / v).is_file()})
    assert missing == []
    # UPDATE 127 (v74): the catch map is a file the Sabotage catch map workflow regenerates (it is not part of an upload), so this test must not depend on WHICH bugs a given copy lists; the two named
    # entries are checked whenever the copy has them (the live map has both), and each of them must name the file that really catches it
    assert {cm[k] for k in ("u110-tests-exit", "u112-tests-exit") if k in cm} <= {"tests/test_followup56.py"}
    import importlib.util
    spec = importlib.util.spec_from_file_location("ros_c", ROOT / "tests/sabotage/run_observatory_sabotage.py")
    RS = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(RS)
    tail = ('>       assert code == 1 and "tests/test_x.py::test_y" in summary\nE   AssertionError: assert ("FAILED tests/test_x.py::test_y - x")\n'
            "FAILED tests/test_followup56.py::test_a_red_pytest - AssertionError: FAILED tests/test_x.py::test_y\n1 failed")
    assert RS.caught_by(tail) == "tests/test_followup56.py" and RS.caught_by("FAILED tests/test_c.py::t - boom") == "tests/test_c.py"
