"""ANSWERS 22 Dec 2026 (builder C): item 17 (own queues for Provider health and Acceptance), N1 (catch-map notice), item 16 (Batch 3 names the missing brief),
item 21 (guards split), item 14 (debug artifacts scrubbed), item 18 (Lightpanda / Obscura logged-in lanes)."""
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF_DIR = ROOT / ".github" / "workflows"
PUSH = ROOT / ".github" / "scripts" / "push-with-retry.sh"


def _wf(name):
    return yaml.safe_load((WF_DIR / name).read_text(encoding="utf-8"))


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


# ---- ITEM 17: Provider health and Acceptance in their own queues, every other writer in catalogue-data --------------------------------------------------

def test_17_provider_health_and_acceptance_have_their_own_queue_and_every_other_writer_stays_in_catalogue_data():
    assert _wf("provider-health.yml")["concurrency"] == {"group": "provider-health", "cancel-in-progress": False}
    assert _wf("acceptance.yml")["concurrency"] == {"group": "acceptance", "cancel-in-progress": False}
    for name in ("provider-health.yml", "acceptance.yml"):
        text = (WF_DIR / name).read_text(encoding="utf-8")
        assert "ANSWERS-17 (owner approval 22 Dec 2026" in text                                        # the rule change carries the owner's approval date
    writers = 0
    for p in sorted(WF_DIR.glob("*.yml")):
        if p.name in ("provider-health.yml", "acceptance.yml"):
            continue
        doc = yaml.safe_load(p.read_text(encoding="utf-8"))
        if "push-with-retry.sh" in p.read_text(encoding="utf-8") and p.name not in ("generation.yml", "photo-trial.yml", "video-trial.yml", "sabotage-catch-map.yml"):          # those keep their earlier owner-decided groups
            writers += 1
            assert doc["concurrency"]["group"] == "catalogue-data" and doc["concurrency"]["cancel-in-progress"] is False, p.name
    assert writers >= 20


def test_17_the_group_helper_resolves_the_new_groups_so_queue_watch_covers_them():
    out = subprocess.run(["bash", "-c", '. .github/scripts/group-of.sh; echo "P=$(group_of .github/workflows/provider-health.yml schedule)"; echo "A=$(group_of .github/workflows/acceptance.yml workflow_dispatch)"; echo "C=$(group_of .github/workflows/collect.yml schedule)"'],
                         cwd=ROOT, capture_output=True, text=True).stdout
    vals = dict(line.split("=", 1) for line in out.split())
    assert vals == {"P": "provider-health", "A": "acceptance", "C": "catalogue-data"}


def test_17_acceptance_updates_the_sheet_after_its_save_and_saves_what_the_sheet_update_wrote():
    steps = [s.get("name") for s in _wf("acceptance.yml")["jobs"]["acceptance"]["steps"]]
    assert steps.index("Save the results") < steps.index("Update Google Sheets") < steps.index("Save what the Sheets update wrote") < steps.index("Keep the unsaved data (only when the save failed)")
    by = {s.get("name"): s for s in _wf("acceptance.yml")["jobs"]["acceptance"]["steps"]}
    second = by["Save what the Sheets update wrote"]
    assert "push-with-retry.sh" in second["run"] and "always()" in second["if"] and "!cancelled()" in second["if"] and "inputs.plan != true" in second["if"]
    assert "steps.save.outcome == 'failure'" in by["Update Google Sheets"]["if"] and by["Save the results"]["id"] == "save"
    sheets = by["Update Google Sheets"]["run"]
    lines = [ln.strip() for ln in sheets.splitlines()]
    pull = next(i for i, ln in enumerate(lines) if ln.startswith("git pull --quiet --rebase --autostash origin "))          # a real command line, not text inside another command
    assert pull < next(i for i, ln in enumerate(lines) if ln.startswith("python -m contentintel sheets --all"))          # the newest data first, even when this run had nothing to save


def _clones(tmp_path, seed_files):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True, capture_output=True)
    for rel, text in seed_files.items():
        (seed / rel).parent.mkdir(parents=True, exist_ok=True)
        (seed / rel).write_text(text, encoding="utf-8")
    for args in (("config", "user.name", "s"), ("config", "user.email", "s@t"), ("add", "-A"), ("commit", "-qm", "seed"), ("push", "-q", "origin", "HEAD:main")):
        _git(seed, *args)
    out = []
    for n in ("writer", "health"):
        d = tmp_path / n
        subprocess.run(["git", "clone", "-q", str(remote), str(d)], check=True, capture_output=True)
        _git(d, "config", "user.name", n)
        _git(d, "config", "user.email", f"{n}@t")
        out.append(d)
    return remote, out


def test_17_a_provider_health_save_racing_a_data_writer_loses_neither_runs_counts_nor_lists(tmp_path):
    usage = {"days": {"2026-12-22": {"groq": {"requests": 10, "tokens_in": 100}}}}
    ranks = {"jobs": {"idea_generation": ["groq/a"]}, "generated_at": "old"}
    remote, (writer, health) = _clones(tmp_path, {"data/_shared/ai_usage.json": json.dumps(usage, indent=1) + "\n", "data/_shared/ai_rankings.json": json.dumps(ranks, indent=1) + "\n", "ai_lanes.yaml": "lanes: {}\n"})
    # a Collect-like writer (catalogue-data) saves first: 5 more groq calls
    w = json.loads(json.dumps(usage))
    w["days"]["2026-12-22"]["groq"]["requests"] = 15
    w["days"]["2026-12-22"]["groq"]["tokens_in"] = 150
    (writer / "data/_shared/ai_usage.json").write_text(json.dumps(w, indent=1) + "\n", encoding="utf-8")
    _git(writer, "commit", "-qam", "collect")
    assert subprocess.run(["bash", str(PUSH)], cwd=writer, capture_output=True, text=True, env={**os.environ, "SAVE_WAIT": "0"}).returncode == 0
    # Provider health (its own queue) started BEFORE that save: 3 probe calls, new lists, a lane clean-up
    h = json.loads(json.dumps(usage))
    h["days"]["2026-12-22"]["groq"]["requests"] = 13
    h["days"]["2026-12-22"]["groq"]["tokens_in"] = 130
    (health / "data/_shared/ai_usage.json").write_text(json.dumps(h, indent=1) + "\n", encoding="utf-8")
    (health / "data/_shared/ai_rankings.json").write_text(json.dumps({"jobs": {"idea_generation": ["groq/b", "groq/a"]}, "generated_at": "new"}, indent=1) + "\n", encoding="utf-8")
    (health / "ai_lanes.yaml").write_text("lanes: {cleaned: true}\n", encoding="utf-8")
    _git(health, "commit", "-qam", "Provider health")
    res = subprocess.run(["bash", str(PUSH)], cwd=health, capture_output=True, text=True, env={**os.environ, "SAVE_WAIT": "0"})
    assert res.returncode == 0 and "SAVED: pushed" in res.stdout
    final = tmp_path / "final"
    subprocess.run(["git", "clone", "-q", str(remote), str(final)], check=True, capture_output=True)
    got = json.loads((final / "data/_shared/ai_usage.json").read_text(encoding="utf-8"))["days"]["2026-12-22"]["groq"]
    assert got == {"requests": 18, "tokens_in": 180}                                                   # 10 + 5 (writer) + 3 (health): no run's calls are lost from the daily caps
    assert json.loads((final / "data/_shared/ai_rankings.json").read_text(encoding="utf-8"))["generated_at"] == "new"
    assert "cleaned" in (final / "ai_lanes.yaml").read_text(encoding="utf-8")


def _qw(tmp_path, answers, pre):
    from tests.test_followup73 import _fake_gh73, _qw_run
    env = _fake_gh73(tmp_path, answers)
    r = _qw_run(tmp_path, "Start a lost SCHEDULED", env, pre={"count.txt": "1\n", "since.txt": "x\n", **pre})
    return r, (tmp_path / "requests.log").read_text() if (tmp_path / "requests.log").exists() else "", (tmp_path / "summary.md").read_text() if (tmp_path / "summary.md").exists() else ""


def test_17_a_waiting_collect_no_longer_blocks_or_cancels_a_lost_provider_health_run(tmp_path):
    r, log, _ = _qw(tmp_path, {"status=queued@.head_branch": "Collect\t120\tworkflow_dispatch\tmain"}, {"requeue.txt": "Provider health\n"})
    assert r.returncode == 0 and log.count("workflow run Provider health") == 1                          # a different queue: restarted, and the waiting Collect is not cancelled by it


def test_17_a_lost_provider_health_run_is_not_restarted_into_its_own_queue_while_one_waits_there(tmp_path):
    r, log, summ = _qw(tmp_path, {"status=queued@.head_branch": "Provider health\t36\tworkflow_dispatch\tmain", "status=queued@select": "0"}, {"requeue.txt": "Provider health\n"})
    assert "workflow run Provider health" not in log
    assert "its queue (group provider-health) already holds a waiting run, Provider health #36" in summ or "run(s) of it are already waiting or running" in summ


def test_17_a_waiting_provider_health_does_not_block_a_catalogue_data_restart_any_more(tmp_path):
    r, log, _ = _qw(tmp_path, {"status=queued@.head_branch": "Provider health\t36\tschedule\tmain"}, {"requeue.txt": "Catalogue sync\n"})
    assert r.returncode == 0 and log.count("workflow run Catalogue sync") == 1


def test_17_queue_watch_summary_states_the_new_queues():
    text = (WF_DIR / "queue-watch.yml").read_text(encoding="utf-8")
    assert "Provider health (group provider-health) and Acceptance (group acceptance)" in text and "at most 1 restart per Queue watch run" in text


# ---- N1: the catch map after an ordinary Tests run is a green notice; a real failure stays red -------------------------------------------------------------

def _gh_table(bindir, table):
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "gh").write_text("#!/usr/bin/env bash\n" + table, encoding="utf-8")
    (bindir / "gh").chmod(0o755)


def _merge_step():
    wf = _wf("sabotage-catch-map.yml")
    return next(s for s in wf["jobs"]["merge"]["steps"] if s.get("name") == "Merge the slice maps into one catch map")["run"]


def _catch(tmp_path, table, run_id="500"):
    (tmp_path / ".github/scripts").mkdir(parents=True)
    (tmp_path / ".github/scripts/result-first-tee.sh").write_text((ROOT / ".github/scripts/result-first-tee.sh").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "tests/sabotage").mkdir(parents=True)
    (tmp_path / "tests/sabotage/catch_map.json").write_text("{}", encoding="utf-8")
    _gh_table(tmp_path / "bin", table)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "x", "REPO": "r", "RUN_ID": run_id, "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")}
    done = subprocess.run(["bash", "-c", _merge_step()], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    state = (tmp_path / "catchmap-state.txt").read_text().strip() if (tmp_path / "catchmap-state.txt").exists() else ""
    return done.stdout + done.stderr + ((tmp_path / "summary.md").read_text() if (tmp_path / "summary.md").exists() else ""), state, tmp_path / "requests.log"


def test_n1_an_ordinary_tests_run_is_a_notice_and_nothing_is_merged(tmp_path):
    table = 'echo "$*" >> requests.log\ncase "$*" in\n  *"runs/500/jobs"*) echo 0;;\n  *"runs/500/artifacts"*) echo 0;;\n  *"actions/runs/500 "*) echo 1699;;\nesac\n'
    out, state, log = _catch(tmp_path, table)
    assert state == "notice" and "CATCH MAP RESULT: NOTICE: Tests #1699 (run id 500) ran no sabotage jobs" in out and "::notice title=Catch map: nothing to merge" in out
    assert "NO-OP, PARTLY" not in out and "run list" not in log.read_text()                          # no look-back to an older run after an ordinary Tests run
    assert "runs/500/jobs?per_page=100 --paginate" in log.read_text()                                # the triggering run's OWN jobs are read, every page


def test_n1_a_light_sabotage_run_without_slice_maps_is_a_notice_too(tmp_path):
    table = 'case "$*" in\n  *"runs/500/jobs"*sabotage-full-observatory*) echo 0;;\n  *"runs/500/jobs"*) echo 2;;\n  *"runs/500/artifacts"*) echo 0;;\n  *"actions/runs/500 "*) echo 1700;;\nesac\n'
    out, state, _ = _catch(tmp_path, table)
    assert state == "notice" and "ran 2 sabotage job(s), but not the full sabotage" in out


def test_n1_jobs_that_cannot_be_read_are_a_real_failure_and_stay_red(tmp_path):
    table = 'case "$*" in\n  *"runs/500/jobs"*) echo "HTTP 502" >&2; exit 1;;\n  *"actions/runs/500 "*) echo 1701;;\nesac\n'
    out, state, _ = _catch(tmp_path, table)
    assert state == "jobs_unreadable" and "CATCH MAP RESULT: FAILED" in out and "::error title=Catch map: jobs unreadable" in out


def test_n1_the_final_step_ends_green_on_a_notice_and_red_on_unreadable_jobs(tmp_path):
    from tests.test_followup72 import _repo, _run_final
    work = _repo(tmp_path)
    rc, out = _run_final(work, "notice")
    assert rc == 0 and "CATCH MAP VERDICT: NOTICE" in out and "PASSED" not in out
    (tmp_path / "x").mkdir()
    work2 = _repo(tmp_path / "x")
    rc2, out2 = _run_final(work2, "jobs_unreadable")
    assert rc2 == 1 and "VERDICT: FAILED" in out2


def test_n1_a_sabotage_run_with_slice_maps_is_merged(tmp_path):
    table = ('case "$*" in\n  *"runs/500/jobs"*) echo 9;;\n  *"runs/500/artifacts"*) echo 1;;\n  *"actions/runs/500 "*) echo 1702;;\n'
             '  "run download"*) mkdir -p obs-slices/sabotage-obs-slice-0; echo \'{"b1": "tests/test_x.py"}\' > obs-slices/sabotage-obs-slice-0/catch_map.json;;\nesac\n')
    out, state, _ = _catch(tmp_path, table)
    assert state == "partial" and "CATCH MAP RESULT: MERGED 1 slice file(s) from Tests #1702" in out
    assert json.loads((tmp_path / "tests/sabotage/catch_map.json").read_text()) == {"b1": "tests/test_x.py"}


# ---- ITEM 16: the Batch 3 red names which brand and which brief ------------------------------------------------------------------------------------------------

def _b3(tmp_path, monkeypatch, capsys, briefs, brand="swoveralls"):
    from types import SimpleNamespace
    from contentintel import batch3_cli as B
    from contentintel.store import Store
    monkeypatch.chdir(tmp_path)
    store = Store(tmp_path / "data")
    for slug, brief in briefs.items():
        if brief is not None:
            store.write_extra(slug, "last_brief", brief)
    args = SimpleNamespace(action="openmontage", brand=brand, brands_dir="brands", mpt_config=B.MPT.CONFIG, data_dir=str(tmp_path / "data"))
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg")
    code = B.run_openmontage(args, store, "2026-12-22T00:00:00Z", environ={}, runner=lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""), fetch=lambda u: b"x" * 3000)
    return code, capsys.readouterr().out


def test_16_a_missing_brief_red_names_the_brand_and_the_file_that_does_not_exist(tmp_path, monkeypatch, capsys):
    code, out = _b3(tmp_path, monkeypatch, capsys, {"swoveralls": None})
    assert code == 1
    assert "openmontage: swoveralls: stopped, which brief: swoveralls: no brief exists yet (data/swoveralls/extras/last_brief.json is absent): run Brief for swoveralls" in out
    assert "(strict_briefs is ON): swoveralls: no brief exists yet" in out                                # the RESULT line names it, in the summary
    assert "::error::Batch 3 swoveralls: no brief: no brief — run Brief first (which brief: swoveralls: no brief exists yet" in out


def test_16_a_not_ready_brief_red_names_its_id_title_and_status(tmp_path, monkeypatch, capsys):
    brief = {"id": "BR-0025", "title": "Cosy winter overalls", "status": "needs review", "violations": [{"severity": "error", "where": "objective", "message": "empty"}, {"severity": "warning", "where": "x", "message": "y"}]}
    code, out = _b3(tmp_path, monkeypatch, capsys, {"swoveralls": brief})
    assert code == 1
    want = "swoveralls: brief BR-0025 'Cosy winter overalls' is not ready (status 'needs review', 1 error violation(s)): revise it with Brief (revise set) for swoveralls"
    assert f"openmontage: swoveralls: stopped, which brief: {want}" in out and f"(strict_briefs is ON): {want}" in out


def test_16_the_workflow_summary_keeps_the_which_brief_line():
    import re as _re
    text = (WF_DIR / "batch3-tools.yml").read_text(encoding="utf-8")
    pattern = text.split('grep -E "', 1)[1].split('" /tmp/batch3.log', 1)[0]
    assert _re.search(pattern, "openmontage: swoveralls: stopped, which brief: swoveralls: no brief exists yet")
    assert _wf("batch3-tools.yml")[True]["workflow_dispatch"]["inputs"]["strict_briefs"]["default"] is True          # strict_briefs stays ON (owner, item 16)


# ---- ITEM 14: debug artifacts are scrubbed before upload (the repository is public) ---------------------------------------------------------------------------

FIXTURE_PAGE = ROOT / "tests" / "fixtures" / "answers_c_debug_page.html"


def _scrub_env():
    import base64 as _b64
    session = _b64.b64encode(json.dumps({"cookies": [{"name": "sessionid", "value": "IGSTOREDCOOKIEVALUE123"}]}).encode()).decode()
    return {"INSTAGRAM_SESSION_B64": session, "SERPER_API_KEY": "sk-live-ABCDEFGH12345678", "INSTAGRAM_USERNAME": "dummy.reader", "PATH": "/usr/bin", "BRAND": "swoveralls-long-value"}


def test_14_every_secret_kind_is_removed_from_a_page_sample_and_plain_words_stay():
    from contentintel import debug_scrub as DS
    counts = {}
    out = DS.scrub_text(FIXTURE_PAGE.read_text(encoding="utf-8"), environ=_scrub_env(), counts=counts)
    for secret in ("AbCdEfGh1234567890csrf", "EAAG1234567890abcdef", "hunter2hunter2", "NAcN0dtsgSECRET99", "99887766SESSIONVAL", "dummy.reader+ig@example-mail.com", "owner@kelson.example",
                   "abcdefghijklmnopqrstuvwxyz0123", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0", "IGSTOREDCOOKIEVALUE123", "sk-live-ABCDEFGH12345678"):
        assert secret not in out, secret
    assert "[REDACTED:SERPER_API_KEY]" in out and "[REDACTED:INSTAGRAM_SESSION_B64 cookie]" in out and "[EMAIL REDACTED]" in out
    assert '"csrf_token":"[REDACTED]"' in out and 'name="fb_dtsg" value="[REDACTED]"' in out and "sessionid=[REDACTED]" in out
    assert "Swoveralls overalls, 12 likes" in out and '"viewerId":"5551234"' in out and "swoveralls-long-value" not in counts      # names, plain words and non-secret env values stay
    assert counts["emails"] >= 2 and counts["tokens"] >= 4 and counts["bearer_jwt"] >= 1 and counts["secret_values"] >= 2 and counts["cookies_headers"] >= 2
    assert DS.scrub_text("sent with bearer abcdefghijklmnopqrstu1234 in a log", environ={}) == "sent with bearer [REDACTED] in a log"


def test_14_the_tree_scrub_rewrites_text_keeps_pictures_and_leaves_out_what_it_cannot_check(tmp_path):
    from contentintel import debug_scrub as DS
    d = tmp_path / "debug"
    (d / "session-debug").mkdir(parents=True)
    (d / "page.html").write_text(FIXTURE_PAGE.read_text(encoding="utf-8"), encoding="utf-8")
    (d / "read-log.jsonl").write_text(json.dumps({"url": "https://x.example/?access_token=TOKVALUE12345"}) + "\n", encoding="utf-8")
    (d / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    (d / "session-debug" / "blob.bin").write_bytes(b"\xff\xfe\x00\x81secret")
    lines = []
    counts = DS.scrub_tree(d, environ=_scrub_env(), out=lines.append)
    assert "99887766SESSIONVAL" not in (d / "page.html").read_text(encoding="utf-8") and "TOKVALUE12345" not in (d / "read-log.jsonl").read_text(encoding="utf-8")
    assert (d / "shot.png").exists() and not (d / "session-debug" / "blob.bin").exists()
    assert counts["changed"] == 2 and counts["pictures_kept"] == 1 and counts["left_out"] == 1
    assert "LEFT OUT of the artifact" in lines[0] and "session-debug/blob.bin" in lines[0] and "sk-live" not in lines[0]


def test_14_the_main_entry_scrubs_the_folder_and_never_fails_the_run(tmp_path, monkeypatch, capsys):
    from contentintel import debug_scrub as DS
    d = tmp_path / "debug"
    d.mkdir()
    (d / "a.html").write_text("Cookie: sessionid=ZZZZZZZZZZ", encoding="utf-8")
    assert DS.main([str(d)]) == 0 and "ZZZZZZZZZZ" not in (d / "a.html").read_text(encoding="utf-8")
    assert DS.main([str(tmp_path / "missing")]) == 0 and "nothing to scrub" in capsys.readouterr().out


def test_14_each_debug_upload_is_preceded_by_the_scrub_with_the_same_condition():
    for name, upload, folder in (("collect.yml", "Keep the pictures and page samples", "debug"), ("acceptance.yml", "Keep the pictures and page samples", "debug"), ("request.yml", "Keep the pictures and page samples", "debug"),
                                 ("stage-tools.yml", "Keep the engine-proof debug (per engine - words, check-word context, start of the visible text)", "debug/engine-proof")):
        doc = _wf(name)
        steps = next(j["steps"] for j in doc["jobs"].values() if any(s.get("name") == upload for s in j["steps"]))
        names = [s.get("name") for s in steps]
        i = names.index(upload)
        scrub = steps[i - 1]
        assert "contentintel.debug_scrub " + folder + " " in scrub["run"], name
        assert scrub["if"] == steps[i]["if"], name
        assert scrub["env"]["INSTAGRAM_SESSION_B64"] == "${{ secrets.INSTAGRAM_SESSION_B64 }}" and "INSTAGRAM_USERNAME" in scrub["env"]


def test_14_the_code_debug_writers_scrub_what_they_write(tmp_path, monkeypatch):
    from contentintel import browser as BR, session_live as SL
    page = FIXTURE_PAGE.read_text(encoding="utf-8")

    class _Page:
        def screenshot(self, path, full_page):
            Path(path).write_bytes(b"png")

        def content(self):
            return page
    b = BR.PlaywrightBrowser.__new__(BR.PlaywrightBrowser)
    b.page, b.debug_dir = _Page(), tmp_path / "dbg"
    assert b.screenshot("x").endswith("x.png")
    written = (tmp_path / "dbg" / "x.html").read_text(encoding="utf-8")
    assert "99887766SESSIONVAL" not in written and "owner@kelson.example" not in written
    assert "AbCdEfGh1234567890csrf" not in SL._redact(page, None)


# ---- ITEM 21: guards split by class: destructive-protection ON, owner-decision OFF ------------------------------------------------------------------------------

def test_21_every_guard_has_a_class_and_its_default_follows_the_class(monkeypatch):
    from contentintel import guards as G
    monkeypatch.delenv("CONTENTINTEL_LEGACY_GUARDS", raising=False)
    assert set(G.GUARD_CLASS) == set(G.GUARDS)
    assert {g for g, c in G.GUARD_CLASS.items() if c == G.DESTRUCTIVE} == {"private_address_block", "ideabank_no_shrink"}
    assert {g for g, c in G.GUARD_CLASS.items() if c == G.OWNER} == {"robots_txt", "rest_after_refusal", "hosted_runner_block", "reddit_approval_required"}
    assert G.defaults() == {"robots_txt": False, "private_address_block": True, "rest_after_refusal": False, "hosted_runner_block": False, "reddit_approval_required": False, "ideabank_no_shrink": True}
    G.configure({})                                                                                    # nothing named: the class defaults
    assert G.on("private_address_block") and G.on("ideabank_no_shrink") and not G.on("robots_txt")
    G.configure({"private_address_block": False, "ideabank_no_shrink": False})                         # the owner can turn a destructive-protection guard OFF too
    assert not G.on("private_address_block") and not G.on("ideabank_no_shrink")
    G.configure(None)


def test_21_the_controls_carry_the_class_defaults_and_the_class_in_the_description():
    from contentintel import services as SV
    rows = {c["key"]: c for c in SV.CONTROLS if c["key"].startswith("services.guards.channels.")}
    assert rows["services.guards.channels.ideabank_no_shrink"]["text"].startswith("guard ideabank_no_shrink [destructive-protection, default ")
    assert "[owner-decision, default " in rows["services.guards.channels.robots_txt"]["text"]


def test_21_the_guard_line_is_printed_with_class_and_default(monkeypatch, capsys):
    from contentintel import guards as G, inuse_audit as IU
    monkeypatch.delenv("CONTENTINTEL_LEGACY_GUARDS", raising=False)
    G.configure({})
    line = G.summary_line()
    assert "private_address_block [destructive-protection] default ON, now ON" in line and "robots_txt [owner-decision] default OFF, now OFF" in line and "ideabank_no_shrink [destructive-protection] default ON" in line
    monkeypatch.chdir(ROOT)
    IU.main()
    assert "guards (ANSWERS-21" in capsys.readouterr().out
    G.configure(None)


def test_21_an_empty_or_failed_run_never_overwrites_a_good_idea_bank(tmp_path):
    from contentintel import guards as G
    from contentintel.store import Store, StoreError
    store = Store(tmp_path / "data")
    G.configure({"ideabank_no_shrink": True})
    good = {"next": 4, "items": {"IB-0001": {"state": "kept"}, "IB-0002": {"state": "kept"}, "IB-0003": {"state": "removed"}}}
    store.write_ideabank("swoveralls", good)
    store.write_ideabank("swoveralls", {"next": 5, "items": {**good["items"], "IB-0004": {"state": "kept"}}})          # growing and changing is fine
    for bad in ({"next": 1, "items": {}}, {"next": 2, "items": {"IB-0001": {"state": "kept"}}}):
        try:
            store.write_ideabank("swoveralls", bad)
            raise AssertionError("the shrinking write was saved")
        except StoreError as exc:
            assert "NOT SAVED (guard ideabank_no_shrink" in str(exc) and "IB-000" in str(exc)
    assert set(store.read_ideabank("swoveralls")["items"]) == {"IB-0001", "IB-0002", "IB-0003", "IB-0004"}           # the good bank is untouched
    G.configure({"ideabank_no_shrink": False})                                                       # the owner's OFF is obeyed
    store.write_ideabank("swoveralls", {"next": 1, "items": {}})
    assert store.read_ideabank("swoveralls")["items"] == {}
    G.configure(None)


# ---- ITEM 18: Lightpanda and Obscura as logged-in backup lanes, Chrome first, honest evidence ------------------------------------------------------------------

COOKIES = json.dumps([{"name": "sessionid", "value": "abcdefgh12345678", "domain": ".instagram.com", "path": "/"}, {"name": "csrftoken", "value": "zzzzzzzzzzzz", "domain": ".instagram.com", "path": "/"}])


class _FakeB:
    def __init__(self, name, fail_open=None, html="<html>" + "x" * 3000 + "</html>"):
        self.name, self.fail_open, self._html, self.opened = name, fail_open, html, []

    def open(self, url):
        if self.fail_open:
            raise self.fail_open
        self.opened.append(url)
        return "ok"

    def html(self):
        return self._html


def _opener(b=None, exc=None, log=None):
    from contextlib import contextmanager

    @contextmanager
    def cm(*a, **k):
        if log is not None:
            log.append((a, k))
        if exc:
            raise exc
        yield b
    return cm


def _lanes_cfg(order=("chrome", "lightpanda", "obscura"), on=None, enabled=True):
    return {"enabled": enabled, "order": list(order), "on": on or {"chrome": True, "lightpanda": True, "obscura": True}}


def _fresh_lanes():
    from contentintel import logged_in_lanes as LL
    LL.STATS.clear()
    return LL


def test_18_a_logged_out_read_or_lanes_switched_off_is_exactly_the_chrome_lane(tmp_path):
    LL = _fresh_lanes()
    chrome = _FakeB("chrome")
    used = []
    for cookies, cfg in (("", _lanes_cfg()), (COOKIES, _lanes_cfg(enabled=False))):
        with LL.open_logged_in("instagram", {}, {}, cookies, str(tmp_path), lanes_cfg=cfg, chrome_opener=_opener(chrome), lane_opener=lambda *a, **k: used.append(a), evidence=tmp_path / "ev.json") as b:
            assert b is chrome
    assert used == [] and not (tmp_path / "ev.json").exists()


def test_18_chrome_stays_first_and_reads_when_it_can(tmp_path):
    LL = _fresh_lanes()
    chrome, lp = _FakeB("chrome"), _FakeB("lp")
    lanes = []
    with LL.open_logged_in("instagram", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(), chrome_opener=_opener(chrome), lane_opener=lambda lane, *a, **k: (lanes.append(lane), _opener(lp)())[1], evidence=tmp_path / "ev.json", out=lambda s: None) as b:
        assert b.open("https://www.instagram.com/x/") == "ok" and b.lane == "chrome"
    assert lanes == [] and chrome.opened and LL.STATS["chrome"]["answered"] == 1 and "lightpanda" not in LL.STATS


def test_18_a_page_chrome_cannot_open_is_read_by_lightpanda_with_the_proof_line_and_evidence(tmp_path):
    from contentintel.browser import BrowserError
    LL = _fresh_lanes()
    chrome, lp = _FakeB("chrome", fail_open=BrowserError("could not open x: net::ERR_TIMED_OUT")), _FakeB("lp")
    out = []
    with LL.open_logged_in("instagram", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(), chrome_opener=_opener(chrome), lane_opener=lambda lane, *a, **k: _opener(lp if lane == "lightpanda" else None, exc=None if lane == "lightpanda" else BrowserError("no"))(), evidence=tmp_path / "ev.json", out=out.append, now="2026-12-22T10:00Z") as b:
        assert b.open("https://www.instagram.com/x/") == "ok" and b.lane == "lightpanda" and lp.opened == ["https://www.instagram.com/x/"]
        b.some_attribute = 7                                                                          # attributes reach the lane in use
        assert lp.some_attribute == 7
    assert any(s == "engine lightpanda: instagram: read with the stored session, 3013 chars" for s in out)
    ev = json.loads((tmp_path / "ev.json").read_text())["lanes"]
    assert ev["chrome"]["failed"] == 1 and "ERR_TIMED_OUT" in ev["chrome"]["last_reason"] and ev["lightpanda"]["answered"] == 1 and ev["lightpanda"]["attempted"] == 1


def test_18_a_wall_never_hands_the_session_to_another_engine(tmp_path):
    from contentintel.browser import LoginWall
    LL = _fresh_lanes()
    chrome = _FakeB("chrome", fail_open=LoginWall("instagram asked to log in"))
    asked = []
    try:
        with LL.open_logged_in("instagram", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(), chrome_opener=_opener(chrome), lane_opener=lambda lane, *a, **k: asked.append(lane), evidence=tmp_path / "ev.json", out=lambda s: None) as b:
            b.open("https://www.instagram.com/x/")
        raise AssertionError("the wall was swallowed")
    except LoginWall:
        pass
    assert asked == [] and LL.STATS["chrome"]["failed"] == 1


def test_18_lanes_that_cannot_start_are_named_and_the_last_reason_is_kept(tmp_path):
    from contentintel.browser import BrowserError
    LL = _fresh_lanes()
    out = []
    try:
        with LL.open_logged_in("tiktok", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(), chrome_opener=_opener(exc=BrowserError("could not start Playwright for tiktok: boom")),
                               lane_opener=lambda lane, *a, **k: _opener(exc=BrowserError(f"{lane} is not installed on this runner"))(), evidence=tmp_path / "ev.json", out=out.append):
            raise AssertionError("a lane started")
    except BrowserError as exc:
        assert str(exc).startswith("could not start Playwright for tiktok: boom (no backup logged-in lane could start for tiktok either: lightpanda: ") and "obscura: obscura is not installed on this runner" in str(exc)
    assert any("logged-in lane obscura: tiktok: NOT USED: obscura is not installed on this runner" in s for s in out)
    assert json.loads((tmp_path / "ev.json").read_text())["lanes"]["obscura"]["last_reason"] == "obscura is not installed on this runner"


def test_18_a_lane_that_failed_twice_is_not_asked_again_and_the_owner_off_switch_is_obeyed(tmp_path):
    from contentintel.browser import BrowserError
    LL = _fresh_lanes()
    LL.STATS["lightpanda"] = {"attempted": 2, "answered": 0, "failed": 2, "streak": 2, "last_reason": "timeout", "last_site": "x"}
    asked, out = [], []
    try:
        with LL.open_logged_in("instagram", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(on={"chrome": True, "lightpanda": True, "obscura": False}), chrome_opener=_opener(exc=BrowserError("no chrome")),
                               lane_opener=lambda lane, *a, **k: (asked.append(lane), _opener(_FakeB(lane))())[1], evidence=tmp_path / "ev.json", out=out.append):
            raise AssertionError("started")
    except BrowserError as exc:
        assert "lightpanda: not asked: it failed 2 times in a row" in str(exc)
    assert asked == [] and any("switched off by the owner (browser_accounts.yaml dummy_accounts): obscura" in s for s in out)


def test_18_the_owner_config_is_read_from_browser_accounts_yaml(tmp_path):
    LL = _fresh_lanes()
    c = LL.config(str(ROOT / "browser_accounts.yaml"))
    assert c["enabled"] is True and c["order"] == ["chrome", "lightpanda", "obscura"] and c["on"] == {"chrome": True, "lightpanda": True, "obscura": True}
    alt = tmp_path / "ba.yaml"
    alt.write_text(yaml.safe_dump({"browsers": [{"id": "obscura", "dummy_accounts": False}, {"id": "lightpanda", "dummy_accounts": True}], "logged_in_lanes": {"enabled": True, "order": ["lightpanda", "obscura"]}}), encoding="utf-8")
    c2 = LL.config(str(alt))
    assert c2["order"] == ["lightpanda", "obscura", "chrome"] and c2["on"]["obscura"] is False             # Chrome is always kept as the last rung
    assert LL.config(str(tmp_path / "missing.yaml"))["order"] == ["chrome"]


class _FakeCtx:
    def __init__(self, keep=None, log=None):
        self.keep, self.log, self.jar = keep, log, []

    def add_cookies(self, cookies):
        self.jar = [c for c in cookies if self.keep is None or c["name"] in self.keep]

    def cookies(self):
        return self.jar

    def new_page(self):
        return _FakePage()

    def close(self):
        self.log.append("context closed")


class _FakePage:
    def set_default_timeout(self, ms):
        self.timeout = ms

    def on(self, *a):
        pass

    def content(self):
        return "<html></html>"


class _FakePW:
    def __init__(self, log, keep=None, refuse_identity=False):
        self.log, self.keep, self.refuse = log, keep, refuse_identity
        outer = self

        class Chromium:
            def connect_over_cdp(self, endpoint):
                outer.log.append(("connect", endpoint))
                return outer

        self.chromium = Chromium()

    def new_context(self, **kw):
        self.log.append(("context", kw))
        if self.refuse:
            raise RuntimeError("Emulation.setUserAgentOverride is not supported")
        return _FakeCtx(self.keep, self.log)

    def close(self):
        self.log.append("browser closed")

    def stop(self):
        self.log.append("playwright stopped")


class _FakeProc:
    def __init__(self, argv, log):
        log.append(("popen", argv))
        self.log = log
        self.stderr = None

    def poll(self):
        return None

    def terminate(self):
        self.log.append("server stopped")

    def wait(self, timeout=None):
        return 0


def _open_lane(tmp_path, monkeypatch, lane="lightpanda", keep=None, refuse=False, installed=True):
    LL = _fresh_lanes()
    from contentintel import stealth as ST
    ident = {"viewport": [1440, 900], "user_agent": "UA-PINNED", "timezone_id": "Europe/London", "locale": "en-GB", "proxy": None}
    monkeypatch.setattr(ST, "resolve_identity", lambda site, cfg, identities_path=None: dict(ident))
    log = []
    cfg = {"stealth": {"enabled": True, "log_reads": False}}
    cm = LL.open_lane_browser(lane, "instagram", cfg, {"min_delay_seconds": 0, "max_delay_seconds": 0, "scroll_pause_seconds": 0}, COOKIES, str(tmp_path), popen=lambda argv, **k: _FakeProc(argv, log),
                              playwright_start=lambda: _FakePW(log, keep, refuse), which=(lambda b: f"/usr/bin/{b}") if installed else (lambda b: None), wait=lambda port, s, proc: True)
    return LL, cm, log, ident


def test_18_the_lane_uses_the_same_session_and_the_chrome_lanes_pinned_identity_and_no_stealth_flag(tmp_path, monkeypatch):
    for lane, words in (("lightpanda", ["serve", "--host", "127.0.0.1", "--port"]), ("obscura", ["serve", "--port"])):
        LL, cm, log, ident = _open_lane(tmp_path / lane, monkeypatch, lane=lane)
        with cm as b:
            assert b.lane == lane and b.identity["engine"] == lane
        argv = next(x[1] for x in log if isinstance(x, tuple) and x[0] == "popen")
        assert argv[0] == f"/usr/bin/{lane}" and argv[1:1 + len(words)] == words and not any("stealth" in a for a in argv)          # never Obscura's stealth flag
        ctx_kw = next(x[1] for x in log if isinstance(x, tuple) and x[0] == "context")
        assert ctx_kw == {"viewport": {"width": 1440, "height": 900}, "user_agent": "UA-PINNED", "timezone_id": "Europe/London", "locale": "en-GB", "proxy": None}          # exactly the Chrome plain path's options
        assert log[-1] == "server stopped" and "context closed" in log and "browser closed" in log


def test_18_a_lane_that_cannot_hold_the_session_or_the_identity_or_is_not_installed_says_so_and_opens_nothing(tmp_path, monkeypatch):
    from contentintel.browser import BrowserError
    for kw, want in (({"keep": {"sessionid"}}, "could not hold the stored session: 1 of 2 cookie(s) kept"), ({"refuse": True}, "the account's pinned identity could not be set on this engine"),
                     ({"installed": False}, "obscura is not installed on this runner")):
        LL, cm, log, _ = _open_lane(tmp_path / str(len(want)), monkeypatch, lane="obscura", **kw)
        try:
            with cm:
                raise AssertionError("opened")
        except BrowserError as exc:
            assert want in str(exc)


def test_18_the_in_use_audit_shows_the_lanes_wired_with_honest_evidence(tmp_path):
    from contentintel import browser_accounts as BA
    cfg = BA.load(str(ROOT / "browser_accounts.yaml"))
    wl = BA.wiring_lines(cfg, root=ROOT)
    assert "browser accounts wiring: lightpanda: wired: a page is read with the stored session by contentintel/logged_in_lanes.py open_lane_browser" in wl
    assert "browser accounts wiring: obscura: wired: a page is read with the stored session by contentintel/logged_in_lanes.py open_lane_browser" in wl
    assert wl[-1] == "browser accounts wiring: 4 of 4 logged-in lanes that are ON are wired" and not any("ON but not wired yet" in ln for ln in wl)
    assert "NOT proven live" in BA.evidence_line("obscura", evidence={})
    ev = {"obscura": {"attempted": 3, "answered": 0, "failed": 3, "last_reason": "obscura: its CDP server did not open port 1 within 20 s", "last_at": "2026-12-23T01:00Z"}, "lightpanda": {"attempted": 2, "answered": 1, "failed": 1, "last_reason": "x", "last_at": "t"}}
    assert "attempted 3, answered 0, failed 3 (last reason: obscura: its CDP server did not open" in BA.evidence_line("obscura", evidence=ev) and "NOT proven live (it was asked" in BA.evidence_line("obscura", evidence=ev)
    assert "PROVEN live" in BA.evidence_line("lightpanda", evidence=ev)


def test_18_the_collect_browser_factory_goes_through_the_lanes():
    text = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    body = text.split("def _real_factory(", 1)[1].split("\ndef ", 1)[0]
    assert "LANES.open_logged_in(site, browser_cfg[\"sites\"][site]" in body and "open_browser(" not in body
    sh = (ROOT / ".github" / "scripts" / "install-engines.sh").read_text(encoding="utf-8")
    assert 'bash "$scrub" curl -fsSL -o /tmp/obscura.tar.gz https://github.com/h4ckf0r0day/obscura/releases/latest/download/obscura-x86_64-linux.tar.gz' in sh and "engine NOT installed: obscura" in sh


# ---- ITEM 14 follow-up (22 Dec night): the real Collect #125 / Acceptance #62 debug artifacts were checked; account name, profile picture and one-tap login values ---------------------
# The fixture is MADE UP (a dummy name, fake values) in the shape of the logged-out Instagram "Continue as" page; nothing from a real artifact is copied into the repository.

CONTINUE_AS_PAGE = ROOT / "tests" / "fixtures" / "answers_c_continue_as_page.html"


def test_14b_the_saved_account_page_loses_its_account_name_picture_and_one_tap_login_values():
    from contentintel import debug_scrub as DS
    page = CONTINUE_AS_PAGE.read_text(encoding="utf-8")
    assert DS.account_names(page, environ={}) == ["dummy.reader"]                       # the page's own saved account; "Continue with Facebook" and a public creator are not account names
    counts = {}
    out = DS.scrub_text(page, environ={}, counts=counts)
    for secret in ("dummy.reader", "AYfakeONETAPvalue0123456789abcdef", "AYfakeUCIDvalue9876543210zyx", "AVfakeLSDvalue_99", "111_222_333_n.jpg"):
        assert secret not in out, secret
    assert '{"name":"crypted_string","value":"[REDACTED]"}' in out and '"ucid":"[REDACTED]"' in out and '"name":"[ACCOUNT NAME REDACTED]"' in out
    assert 'aria-label="Continue [ACCOUNT NAME REDACTED]"' in out and '<span dir="auto">[ACCOUNT NAME REDACTED]</span>' in out
    assert '"profile_picture":"[PROFILE PICTURE REDACTED]"' in out and 'xlink:href="[PROFILE PICTURE REDACTED]"' in out
    assert "public_creator_one" in out and "Continue with Facebook" in out and "Swoveralls overalls video, 12 likes" in out and "rsrc.php/logo.webp" in out          # what diagnoses the page stays
    assert counts["account_names"] == 3 and counts["profile_pictures"] >= 3 and counts["tokens"] >= 4


def test_14b_each_place_a_page_names_its_own_account_is_found_on_its_own():
    from contentintel import debug_scrub as DS
    for page in ('{"aymh_user_fields":{"ucid":"x","name":"dummy.reader","profile_picture":null}}',          # the saved-account chooser's data
                 '<div aria-label="Continue dummy.reader" role="button">Continue</div>',                     # its button
                 '<div aria-label="Continue as dummy.reader" role="button"></div>',
                 '<span>Continue as dummy.reader</span>',
                 '{"viewer":{"id":"1","username":"dummy.reader"}}',                                          # a signed-in page's viewer
                 '{"logged_in_user":{"pk":"1","username":"dummy.reader"}}'):
        assert DS.account_names(page, environ={}) == ["dummy.reader"], page
        assert "dummy.reader" not in DS.scrub_text(page, environ={}), page
    for page in ('<div aria-label="Continue with Facebook">', '<div aria-label="Continue reading">', '{"username":"public_creator_one"}'):
        assert DS.account_names(page, environ={}) == [], page
    assert DS.scrub_text('{"profile_pic_url":"https://cdn.example/p/abc.jpg"}', environ={}) == '{"profile_pic_url":"[PROFILE PICTURE REDACTED]"}'          # any CDN, not only the -19 addresses


def test_14b_the_runs_own_user_name_is_found_on_a_signed_in_page_and_the_switch_turns_names_off():
    from contentintel import debug_scrub as DS
    page = '<div><a href="/dummy.reader/">dummy.reader</a> Home Reels <span>@dummy.reader</span></div>'
    assert DS.account_names(page, environ={"INSTAGRAM_USERNAME": "@dummy.reader"}) == ["dummy.reader"]
    assert DS.account_names(page, environ={"INSTAGRAM_USERNAME": "someone.else"}) == []          # a user name that is not on the page is not "found"
    assert "dummy.reader" not in DS.scrub_text(page, environ={"TIKTOK_USERNAME": "dummy.reader"})
    off = dict(DS.PICTURE_DEFAULTS, redact_account_names=False)
    assert DS.scrub_text(CONTINUE_AS_PAGE.read_text(encoding="utf-8"), environ={}, settings=off).count("dummy.reader") == 3          # owner switch OFF: names stay (secrets still go)


def test_14b_the_owner_switches_are_on_in_browser_yaml_and_checked_by_the_loader(tmp_path):
    from contentintel import browser as BR, debug_scrub as DS
    doc = yaml.safe_load((ROOT / "browser.yaml").read_text(encoding="utf-8"))
    assert doc["debug_scrub"] == {"redact_account_names": True, "mask_account_in_pictures": True, "leave_out_unmasked_account_pictures": True}
    assert DS.PICTURE_DEFAULTS == doc["debug_scrub"] and DS.scrub_settings(ROOT / "browser.yaml") == doc["debug_scrub"]
    assert DS.scrub_settings(tmp_path / "missing.yaml") == DS.PICTURE_DEFAULTS                     # no settings file: every switch ON
    assert BR.load_browser_settings(ROOT / "browser.yaml")["debug_scrub"] == doc["debug_scrub"]          # the loader reads them too (the config audit proves each key is read)
    bad = dict(doc, debug_scrub={"mask_account_in_pictures": "yes"})
    (tmp_path / "browser.yaml").write_text(yaml.safe_dump(bad), encoding="utf-8")
    with pytest.raises(BR.BrowserError, match="debug_scrub"):
        BR.load_browser_settings(tmp_path / "browser.yaml")


def _debug_folder(tmp_path, page, mask=None):
    d = tmp_path / "debug" / "instagram"
    d.mkdir(parents=True)
    (d / "unknown-state-instagram.html").write_text(page, encoding="utf-8")
    (d / "unknown-state-instagram.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    if mask is not None:
        (d / "unknown-state-instagram.mask.json").write_text(json.dumps(mask), encoding="utf-8")
    return tmp_path / "debug", d


def test_14b_an_unmasked_picture_of_a_page_showing_the_account_is_left_out_and_named(tmp_path):
    from contentintel import debug_scrub as DS
    root, d = _debug_folder(tmp_path, CONTINUE_AS_PAGE.read_text(encoding="utf-8"))
    lines = []
    counts = DS.scrub_tree(root, environ={}, out=lines.append, settings_path=tmp_path / "none.yaml")
    assert not (d / "unknown-state-instagram.png").exists() and counts["account_pictures_left_out"] == 1
    assert "instagram/unknown-state-instagram.png" in lines[0] and "NOT masked, LEFT OUT" in lines[0] and "dummy.reader" not in lines[0]
    assert "dummy.reader" not in (d / "unknown-state-instagram.html").read_text(encoding="utf-8")


def test_14b_a_masked_picture_is_kept_and_a_picture_of_a_public_page_is_kept(tmp_path):
    from contentintel import debug_scrub as DS
    root, d = _debug_folder(tmp_path, CONTINUE_AS_PAGE.read_text(encoding="utf-8"), mask={"masking": "on", "account_names_found": 1, "masked_elements": 4})
    counts = DS.scrub_tree(root, environ={}, out=lambda *_: None, settings_path=tmp_path / "none.yaml")
    assert (d / "unknown-state-instagram.png").exists() and counts["pictures_masked"] == 1 and counts["account_pictures_left_out"] == 0
    root2, d2 = _debug_folder(tmp_path / "b", "<html><body>Ad Library: no results for overalls</body></html>")
    assert DS.scrub_tree(root2, environ={}, out=lambda *_: None, settings_path=tmp_path / "none.yaml")["pictures_kept"] == 1 and (d2 / "unknown-state-instagram.png").exists()
    root3, d3 = _debug_folder(tmp_path / "c", CONTINUE_AS_PAGE.read_text(encoding="utf-8"), mask={"masking": "failed", "account_names_found": 1, "masked_elements": 0})
    DS.scrub_tree(root3, environ={}, out=lambda *_: None, settings_path=tmp_path / "none.yaml")
    assert not (d3 / "unknown-state-instagram.png").exists()                                          # masking failed: left out


def test_14b_the_leave_out_switch_off_keeps_the_picture(tmp_path):
    from contentintel import debug_scrub as DS
    root, d = _debug_folder(tmp_path, CONTINUE_AS_PAGE.read_text(encoding="utf-8"))
    (tmp_path / "b.yaml").write_text("debug_scrub:\n  leave_out_unmasked_account_pictures: false\n", encoding="utf-8")
    DS.scrub_tree(root, environ={}, out=lambda *_: None, settings_path=tmp_path / "b.yaml")
    assert (d / "unknown-state-instagram.png").exists()


class _MaskPage:
    def __init__(self, html, fail=False):
        self.html, self.fail, self.calls = html, fail, []

    def content(self):
        return self.html

    def evaluate(self, script, *args):
        verify = "covered" in script                                                       # ANSWERS H16: the blur check that runs after the blur, before the picture
        self.calls.append(("unmask" if "removeAttribute" in script and not args else "verify" if verify else "mask", list(args[0]) if args else None))
        if self.fail and args:
            raise RuntimeError("page gone")
        return 0 if verify else 4

    def screenshot(self, path, full_page):
        self.calls.append(("shot", None))
        Path(path).write_bytes(b"png")


def test_14b_the_browser_blurs_the_account_just_for_the_picture_and_puts_the_page_back(tmp_path, monkeypatch):
    from contentintel import browser as BR
    monkeypatch.chdir(ROOT)
    page = _MaskPage(CONTINUE_AS_PAGE.read_text(encoding="utf-8"))
    b = BR.PlaywrightBrowser.__new__(BR.PlaywrightBrowser)
    b.page, b.debug_dir = page, tmp_path / "dbg"
    assert b.screenshot("unknown-state-instagram").endswith(".png")
    assert [c[0] for c in page.calls] == ["mask", "verify", "shot", "unmask"] and page.calls[0][1] == ["dummy.reader"]          # ANSWERS H16: the blur is checked before the picture
    rep = json.loads((tmp_path / "dbg" / "unknown-state-instagram.mask.json").read_text(encoding="utf-8"))
    assert rep == {"masking": "on", "account_names_found": 1, "masked_elements": 4, "still_visible": 0}
    assert "dummy.reader" not in (tmp_path / "dbg" / "unknown-state-instagram.html").read_text(encoding="utf-8")
    plain = _MaskPage("<html><body>no results</body></html>")
    b.page = plain
    b.screenshot("empty-x")
    assert [c[0] for c in plain.calls] == ["shot"] and not (tmp_path / "dbg" / "empty-x.mask.json").exists()          # a page without the account: the picture is taken as before


def test_14b_a_failed_mask_is_recorded_and_the_switch_off_takes_the_picture_unmasked(tmp_path, monkeypatch):
    from contentintel import browser as BR, debug_scrub as DS
    monkeypatch.chdir(ROOT)
    page = _MaskPage(CONTINUE_AS_PAGE.read_text(encoding="utf-8"), fail=True)
    b = BR.PlaywrightBrowser.__new__(BR.PlaywrightBrowser)
    b.page, b.debug_dir = page, tmp_path / "dbg"
    b.screenshot("a")
    assert json.loads((tmp_path / "dbg" / "a.mask.json").read_text(encoding="utf-8"))["masking"] == "failed" and (tmp_path / "dbg" / "a.png").exists()
    monkeypatch.setattr(DS, "scrub_settings", lambda path="browser.yaml": dict(DS.PICTURE_DEFAULTS, mask_account_in_pictures=False))
    off = _MaskPage(CONTINUE_AS_PAGE.read_text(encoding="utf-8"))
    b.page = off
    b.screenshot("b")
    assert [c[0] for c in off.calls] == ["shot"] and json.loads((tmp_path / "dbg" / "b.mask.json").read_text(encoding="utf-8"))["masking"].startswith("off by owner")


_FAKE_DOM_JS = r"""
const mk = (tag, attrs, parent) => ({tagName: tag, attrs: Object.assign({}, attrs), style: {filter: attrs._filter || ''},
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }, setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
  closest(sel) { return sel === 'svg' && parent && parent.tagName === 'SVG' ? parent : null; }});
const svg = mk('SVG', {});
const els = {
  h2span: mk('SPAN', {}), script: mk('SCRIPT', {}), cont: mk('DIV', {'aria-label': 'Continue dummy.reader'}), fb: mk('DIV', {'aria-label': 'Continue with Facebook'}),
  avatar: mk('IMAGE', {'xlink:href': 'https://scontent.example/v/t51.82787-19/1_n.jpg'}, svg), logo: mk('IMG', {src: 'https://static.example/logo.webp', alt: ''}), post: mk('P', {_filter: 'grayscale(1)'}),
};
const texts = [{nodeValue: 'dummy.reader', parentElement: els.h2span}, {nodeValue: '{"name":"dummy.reader"}', parentElement: els.script}, {nodeValue: 'A public post by someone', parentElement: els.post}];
const all = Object.values(els).concat([svg]);
globalThis.NodeFilter = {SHOW_TEXT: 4};
globalThis.document = {body: {}, documentElement: {},
  createTreeWalker() { let i = 0; return {nextNode() { return texts[i++] || null; }}; },
  querySelectorAll(sel) {
    if (sel.startsWith('[aria-label]')) return all.filter(e => ['aria-label', 'alt', 'title'].some(k => e.getAttribute(k) !== null));
    if (sel.startsWith('img,image')) return all.filter(e => ['IMG', 'IMAGE'].includes(e.tagName));
    if (sel === '[data-ci-debug-mask]') return all.filter(e => e.getAttribute('data-ci-debug-mask') !== null);
    throw new Error('unexpected selector ' + sel);
  }};
const mask = eval(MASK), unmask = eval(UNMASK);
const n = mask(['dummy.reader']);
const blurred = Object.entries(els).filter(([k, e]) => e.style.filter === 'blur(18px)').map(([k]) => k).concat(svg.style.filter === 'blur(18px)' ? ['svg'] : []).sort();
unmask();
const back = all.every(e => e.getAttribute('data-ci-debug-mask') === null) && els.post.style.filter === 'grayscale(1)' && els.h2span.style.filter === '' && svg.style.filter === '';
console.log(JSON.stringify({n, blurred, back}));
"""


def test_14b_the_mask_script_blurs_the_name_and_picture_only_and_unmask_restores_the_page():
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here (GitHub's runner has it)")
    from contentintel import debug_scrub as DS
    js = "const MASK = " + json.dumps("(" + DS.MASK_JS + ")") + ";\nconst UNMASK = " + json.dumps("(" + DS.UNMASK_JS + ")") + ";\n" + _FAKE_DOM_JS
    res = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    got = json.loads(res.stdout.strip().splitlines()[-1])
    assert got == {"n": 3, "blurred": ["cont", "h2span", "svg"], "back": True}


# ---- N2 (Tests #1700, 22 Dec 2026): slice 1's clean copy ran the whole suite for 30 minutes and was stopped ("did not finish in 15 minutes"), so none of its checks ran -------------

def _runner(name):
    import importlib.util
    import sys
    sys.path.insert(0, str(ROOT / "tests" / "sabotage"))
    spec = importlib.util.spec_from_file_location(name + "_n2", ROOT / "tests" / "sabotage" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_n2_the_clean_copy_gets_its_own_longer_limit_and_a_time_limit_is_said_plainly(tmp_path, monkeypatch, capsys):
    RS = _runner("run_observatory_sabotage")
    assert RS.BASELINE_TIMEOUT == 3600 and RS.MUTATION_TIMEOUT == 1800                      # one broken copy keeps its 30 minutes; the clean copy (the whole suite) gets 60
    seen = []

    def fake_run(cmd, **kw):
        seen.append(kw["timeout"])
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(RS.subprocess, "run", fake_run)
    assert RS.run_tests(tmp_path, timeout=RS.BASELINE_TIMEOUT) == (False, "the tests did not finish in 60 minutes")
    assert RS.run_tests(tmp_path, "contentintel/x.py", "m1") == (False, "the tests did not finish in 30 minutes") and seen == [3600, 1800]
    monkeypatch.setattr(RS, "copy_project", lambda: (tmp_path / "t", tmp_path))
    monkeypatch.setattr(RS, "load_catch_map", lambda path=None: {})
    monkeypatch.setattr(RS, "MUTATIONS", [])
    assert RS.main() == 2
    out = capsys.readouterr().out
    assert "did not finish its own tests in 60 minutes (a time limit on this runner, not a failing test)" in out and seen[-1] == 3600


def test_n2_the_first_runner_gives_the_clean_copy_the_same_limit_and_never_crashes_on_it(tmp_path, monkeypatch, capsys):
    RS = _runner("run_sabotage")
    assert RS.BASELINE_TIMEOUT == 3600
    seen = []

    def fake_run(cmd, **kw):
        seen.append(kw["timeout"])
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(RS.subprocess, "run", fake_run)
    monkeypatch.setattr(RS, "prepare_copy", lambda work: None)
    monkeypatch.setattr(RS, "_slice_summary", lambda *a, **k: None)
    assert RS.main() == 1 and seen == [3600]
    assert "Clean copy: FAIL  (did not finish in 60 minutes (a time limit on this runner, not a failing test" in capsys.readouterr().out


def test_n2_every_step_that_uses_repository_files_has_a_checkout_before_it():
    """Tests #1700: the sabotage GRAND TOTAL piped into .github/scripts/result-first-tee.sh in a job with no checkout (exit 127, no total printed). Every workflow is held to it."""
    import re
    bad = []
    for wf in sorted(WF_DIR.glob("*.yml")):
        doc = yaml.safe_load(wf.read_text(encoding="utf-8"))
        for job, spec in (doc.get("jobs") or {}).items():
            steps = spec.get("steps") or []
            for i, step in enumerate(steps):
                if re.search(r"\.github/scripts/|python3? -m contentintel|tests/", str(step.get("run", ""))) and not any("actions/checkout" in str(s.get("uses", "")) for s in steps[:i]):
                    bad.append(f"{wf.name} {job}: {step.get('name') or step.get('run', '')[:40]}")
    assert bad == []
    total = yaml.safe_load((WF_DIR / "tests.yml").read_text(encoding="utf-8"))["jobs"]["sabotage-full-total"]["steps"]
    assert total[0]["uses"] == "actions/checkout@v6" and ".github/scripts" in total[0]["with"]["sparse-checkout"]
