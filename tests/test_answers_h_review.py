"""REVIEW of the answers H update (28 Dec 2026): behaviours the update's own tests pinned only as text, or not at all, found with the reviewer's own deliberate breaks.

R1  H7: the AI Gateway Health tab says "key set" only for a key that really answered THIS month (the health ledger's last_success is the last success ever)
R2  H2: Queue watch's restart step is RUN (bash, a fake `gh`): it starts a lost scheduled run with its schedule's inputs, skips one already redone green without using the cap,
    and names a workflow whose required input has no value instead of guessing
R3  H1: stage-tools clears the newer Instagram secret like the other stored sessions when the action does not need it
Every name and value here is made up.
"""
import os
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace  # noqa: F401  (kept for helpers imported from test_answers_h)


sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_answers_h as H  # noqa: E402

from contentintel import ideabank as IB  # noqa: E402
import pytest  # noqa: E402
from contentintel.drive import DriveClient  # noqa: E402
from contentintel.store import Store  # noqa: E402
from fake_drive import EMAIL, ROOT as DRIVE_ROOT, FakeDrive  # noqa: E402
from test_ideabank import NOW, S, full_run, getter, scored, seeded  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def drive():
    fake = FakeDrive()
    return DriveClient(fake, DRIVE_ROOT, EMAIL, sleep=lambda s: None), fake

ROOT = H.ROOT
WF = H.WF


# ---- R1: H7 -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_r1_a_key_whose_last_success_is_months_old_is_still_no_key():
    from contentintel.ai import sheetrows as SR
    reg = SimpleNamespace(providers={"claude": H._provider("claude", env=("ANTHROPIC_API_KEY",), paid=True), "groq": H._provider("groq", env=("GROQ_API_KEY",))}, daily_usd=0.5, monthly_usd=10)
    old = {"routes": {"ai:claude|gateway": {"last_success": "2026-08-02T10:00:00Z"}}}
    rows = SR.rows(reg, H._Usage({}), old, "2026-12-28T03:00:00Z", environ={"GROQ_API_KEY": "x"})
    assert rows["claude"]["status"] == "no key" and "key set" not in rows["claude"]["note"]          # a success in August says nothing about a secret removed since


def test_r1_a_success_this_month_in_the_health_ledger_counts_as_key_set():
    from contentintel.ai import sheetrows as SR
    reg = SimpleNamespace(providers={"claude": H._provider("claude", env=("ANTHROPIC_API_KEY",), paid=True), "groq": H._provider("groq", env=("GROQ_API_KEY",))}, daily_usd=0.5, monthly_usd=10)
    fresh = {"routes": {"ai:claude|gateway": {"last_success": "2026-12-20T10:00:00Z"}}}
    rows = SR.rows(reg, H._Usage({}), fresh, "2026-12-28T03:00:00Z", environ={"GROQ_API_KEY": "x"})
    assert rows["claude"]["status"] == "ready" and "key set: calls with it succeeded in the last 31 days" in rows["claude"]["note"]


def test_r1b_the_window_is_31_days_rolling_so_a_new_month_does_not_turn_a_working_key_into_no_key():
    """H7 check of this review (28 Dec): a calendar-month rule would read Claude "no key" from the 1st until its first call of the month succeeds (10 Dec this month); a rolling 31 days does not."""
    from contentintel.ai import sheetrows as SR
    reg = SimpleNamespace(providers={"claude": H._provider("claude", env=("ANTHROPIC_API_KEY",), paid=True), "groq": H._provider("groq", env=("GROQ_API_KEY",))}, daily_usd=0.5, monthly_usd=10)
    late_dec = {"routes": {"ai:claude|gateway": {"last_success": "2026-12-28T05:00:00Z"}}}
    rows = SR.rows(reg, H._Usage({}), late_dec, "2027-01-02T03:00:00Z", environ={"GROQ_API_KEY": "x"})
    assert rows["claude"]["status"] == "ready" and "key set" in rows["claude"]["note"]
    assert SR.succeeded_lately("2026-11-20T00:00:00Z", "2027-01-02T03:00:00Z") is False and SR.succeeded_lately("2026-12-03T03:00:00Z", "2027-01-02T03:00:00Z") is True
    assert SR.succeeded_lately("", "2027-01-02T03:00:00Z") is False and SR.succeeded_lately("not a time", "2027-01-02T03:00:00Z") is False


# ---- R2: H2, the restart step run for real in bash with a fake gh --------------------------------------------------------------------------------------------------------------

FAKE_GH = textwrap.dedent('''\
    #!/usr/bin/env python3
    import os, re, sys
    a = sys.argv[1:]
    if a[:2] == ["workflow", "run"]:
        open(os.environ["FAKE_GH_LOG"], "a").write(" ".join(a[2:]) + "\\n")
        print("ok")
    elif a and a[0] == "api":
        url = a[1]
        jq = a[a.index("--jq") + 1] if "--jq" in a else ""
        if "| length" in jq:
            m = re.search(r'\\.name == "([^"]*)"', jq)
            print(1 if ("status=success" in url and m and m.group(1) in os.environ.get("FAKE_GREEN", "").split("|")) else 0)
    sys.exit(0)
    ''')


def _run_restart(tmp_path, requeue, green=(), extra_workflow=None):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / ".github", repo / ".github")
    if extra_workflow:
        (repo / ".github" / "workflows" / "zz-needs-target.yml").write_text(extra_workflow, encoding="utf-8")
    binary = tmp_path / "bin"
    binary.mkdir()
    gh = binary / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    rt = tmp_path / "rt"
    (rt / "qw").mkdir(parents=True)
    (rt / "qw" / "requeue.txt").write_text("".join(f"{n}\t{t}\n" for n, t in requeue), encoding="utf-8")
    (rt / "qw" / "count.txt").write_text(str(len(requeue)), encoding="utf-8")
    (rt / "qw" / "since.txt").write_text("2026-12-26T00:00:00Z", encoding="utf-8")
    (rt / "qw" / "lost.txt").write_text("LOST: made up\n", encoding="utf-8")
    log = tmp_path / "gh.log"
    log.write_text("", encoding="utf-8")
    script = tmp_path / "step.sh"
    script.write_text(H._restart_script(), encoding="utf-8")
    env = {**os.environ, "PATH": f"{binary}:{os.environ['PATH']}", "RUNNER_TEMP": str(rt), "GH_TOKEN": "x", "REPO": "o/r", "FAKE_GH_LOG": str(log), "FAKE_GREEN": "|".join(green),
           "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")}
    proc = subprocess.run(["bash", str(script)], cwd=repo, env=env, capture_output=True, text=True, timeout=120)
    note = (rt / "qw" / "restartnote.txt").read_text(encoding="utf-8")
    return log.read_text(encoding="utf-8").splitlines(), note, proc


def test_r2_a_lost_batch3_run_is_started_again_with_its_schedules_action(tmp_path):
    calls, note, _proc = _run_restart(tmp_path, [("Batch 3 tools", "2026-12-26T08:11:00Z")])
    assert calls == ["Batch 3 tools -f action=forecast"] and "NOT STARTED AGAIN" not in note


def test_r2_a_lost_run_already_redone_green_is_not_started_and_does_not_use_the_one_restart(tmp_path):
    names = sorted(["Batch 3 tools", "Research"])
    green, other = names[0], names[1]
    calls, note, _proc = _run_restart(tmp_path, [(green, "2026-12-26T08:11:00Z"), (other, "2026-12-26T09:00:00Z")], green=[green])
    assert green not in " ".join(calls) and "already finished green" in note and green in note
    assert len(calls) == 1 and calls[0].startswith(other)                          # the green one never used the cap of 1, so the other still restarted


def test_r2_a_required_input_with_no_value_is_named_and_nothing_is_started(tmp_path):
    wf = textwrap.dedent('''\
        name: ZZ Needs target
        on:
          schedule:
            - cron: "1 1 * * *"
          workflow_dispatch:
            inputs:
              target:
                description: "which"
                required: true
        jobs:
          a:
            runs-on: ubuntu-latest
            steps:
              - run: echo hi
        ''')
    calls, note, _proc = _run_restart(tmp_path, [("ZZ Needs target", "2026-12-26T08:11:00Z")], extra_workflow=wf)
    assert calls == [] and "it needs input(s) target" in note


# ---- R3: H1, stage-tools clears the newer secret --------------------------------------------------------------------------------------------------------------------------------

def test_r3_stage_tools_clears_the_newer_instagram_secret_when_the_action_does_not_need_it(tmp_path):
    text = (WF / "stage-tools.yml").read_text(encoding="utf-8")
    line = next(ln.strip() for ln in text.splitlines() if ln.strip().startswith('if [ "$ACTION" != "agent-browser-trial" ]; then unset'))
    out = subprocess.run(["bash", "-c", line + '; echo "L=${INSTAGRAM_LOGIN_SESSION:-}|B=${INSTAGRAM_SESSION_B64:-}"'], capture_output=True, text=True,
                         env={**os.environ, "ACTION": "transcribe", "INSTAGRAM_LOGIN_SESSION": "made-up-1", "INSTAGRAM_SESSION_B64": "made-up-2"}).stdout.strip()
    assert out == "L=|B="
    kept = subprocess.run(["bash", "-c", line + '; echo "L=${INSTAGRAM_LOGIN_SESSION:-}"'], capture_output=True, text=True,
                          env={**os.environ, "ACTION": "agent-browser-trial", "INSTAGRAM_LOGIN_SESSION": "made-up-1"}).stdout.strip()
    assert kept == "L=made-up-1"


# ---- R4: H11, the picture-look line is said whenever the look is not made --------------------------------------------------------------------------------------------------------

def test_r4_collect_says_why_no_saved_picture_was_looked_at_when_the_look_ran_and_found_none(store, swov, drive):
    seeded(store)
    claude = scored(("IB-0001", 80, "a"), ("IB-0002", 80, "b"))
    _new, lines = full_run(store, swov, drive, claude, settings=IB.IdeaBankSettings(max_per_technique=2, vision=False))
    assert [ln for ln in lines if "saved picture(s) looked at" in ln] == ["swoveralls: 0 saved picture(s) looked at: the picture look is switched off in the settings (vision / vision_calls_per_run)"]


def test_r4_collect_says_why_the_look_could_not_start_at_all_without_a_drive_folder(store, swov):
    seeded(store)
    claude = scored(("IB-0001", 80, "a"), ("IB-0002", 80, "b"))
    _new, lines = IB.run_ideabank(swov, store, settings=S, now=NOW, claude=claude, drive=None, get=getter(), budget=IB.ClaudeBudget(store, NOW, 10))
    assert [ln for ln in lines if "saved picture(s) looked at" in ln] == ["swoveralls: 0 saved picture(s) looked at: no Drive folder is set up in this run"]
