"""AUDIT-FIX round 2, worker R1: W16 (Acceptance verdict), W15 (outside tools run without secrets, versions on record), W18 (Brief inputs), W19 (password backup platforms),
D02 (Brand fix copies outside data/), D04 (monthly stage proposals), W23 (Catalogue admin input check)."""
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import acceptance as A
from contentintel import bakeoff as BO
from contentintel import cli
from contentintel import contract as K

from conftest import BRANDS_DIR
from test_collectors import BROWSER_YAML
from test_stage1_wiring import YT

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows"


def _wf(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _step(name, job, prefix):
    return next(s for s in _wf(name)["jobs"][job]["steps"] if str(s.get("name", "")).startswith(prefix))


def _fake_bin(tmp_path, name, body):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    p = b / name
    p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    p.chmod(0o755)
    return b


# ---- W16: Acceptance red only for a real breakage -----------------------------------------------------------------------------------------------------

@pytest.fixture
def acc_cli(tmp_path, monkeypatch):
    """The real `acceptance` command in a temporary folder (the same set-up as test_stage1_wiring's run_cli)."""
    import shutil
    monkeypatch.chdir(tmp_path)
    for name in ("browser.yaml", "sources.yaml", "research.yaml"):
        shutil.copy(BROWSER_YAML.replace("browser.yaml", name), tmp_path / name)
    shutil.copytree(BRANDS_DIR, tmp_path / "brands")
    for name in ("INSTAGRAM_COOKIES", "TIKTOK_COOKIES", "GEMINI_COOKIES", "APIFY_TOKEN", "ANTHROPIC_API_KEY", "SERPER_API_KEY", "TAVILY_API_KEY", "SERPAPI_API_KEY", "GITHUB_SHA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0")
    return lambda *args: cli.main([args[0], "--data-dir", str(tmp_path / "data"), "--brands-dir", str(tmp_path / "brands"), *args[1:]])


def _r(source, route, code, detail, status="failed"):
    return {"source": source, "action": "check", "route": route, "items": 0, "code": code, "detail": detail, "elapsed_ms": 1, "status": status}


def test_w16_spent_caps_and_parked_routes_are_sorted_apart_from_real_breakage():
    rows = [_r("reddit", "apify", K.RATE_LIMITED, "skipped: no Apify items left under the month's shared cap (2900 of 2900); no read was made"),
            _r("youtube_public", "data_api", K.RATE_LIMITED, "the free daily quota is used up (quotaExceeded)"),
            _r("web_search", "serper_dev", K.RATE_LIMITED, "Serper.dev is out of credits (HTTP 400)"),
            _r("x_posts", "public_search", K.NEED_SETUP, "switched off by the owner switch x_public_search in observatory.yaml"),
            _r("competitor_pages", "static_fetch", K.UPSTREAM_BROKEN, "HTTP 500 from the page"),
            _r("web_search", "tavily", K.RATE_LIMITED, "HTTP 429 too many requests"),
            _r("instagram", "apify", K.NEED_SETUP, "the key was rejected"),
            _r("claude", "api", "", "ok", status="passed")]
    v = A.verdict(rows)
    assert [r["route"] for r in v["spent"]] == ["apify", "data_api", "serper_dev"]
    assert [r["route"] for r in v["parked"]] == ["public_search"]
    assert [r["route"] for r in v["broken"]] == ["static_fetch", "tavily", "apify"]          # a passing 429, a 500 and a rejected key stay real breakage
    text = A.format_results(rows, environ={})
    assert "  verdict: 3 real breakage(s) turn this run red: competitor_pages/static_fetch (UPSTREAM_BROKEN), web_search/tavily (RATE_LIMITED), instagram/apify (NEED_SETUP)" in text
    assert "SPENT QUOTA OR CAP (3;" in text and "reddit/apify (RATE_LIMITED)" in text and "PARKED BY THE OWNER (1;" in text
    assert "  1 passed, 7 failed, 0 skipped" in text and "why and who acts" in text                    # every line printed before is still printed
    empty = A.format_results([_r("claude", "api", "", "ok", status="passed")], environ={})
    assert "SPENT QUOTA OR CAP (0; " in empty and "none (explicit zero)" in empty


def test_w16_a_spent_quota_keeps_the_command_green(acc_cli, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_YT_API_GET", lambda url, **kw: YT(403, {"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}}))
    assert acc_cli("acceptance", "--only", "youtube_public") == 0
    out = capsys.readouterr().out
    assert "FAILED" in out and "::warning::youtube_public / data_api failed acceptance (RATE_LIMITED)" in out and "a spent quota or cap" in out and "::error::youtube_public" not in out


def test_w16_a_real_breakage_still_turns_the_command_red(acc_cli, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_YT_API_GET", lambda url, **kw: YT(500, {"error": {"message": "backend error"}}))
    assert acc_cli("acceptance", "--only", "youtube_public") == 1
    out = capsys.readouterr().out
    assert "::error::youtube_public / data_api failed acceptance" in out and "verdict: 1 real breakage(s) turn this run red: youtube_public/data_api" in out


def test_w16_the_workflow_still_turns_red_from_the_acceptance_step():
    step = _step("acceptance.yml", "acceptance", "Show the run as red when a route failed")
    assert "steps.acceptance.outcome == 'failure'" in step["if"] and step["run"].strip() == "exit 1"


# ---- W15: outside tools run without secrets; the versions are on record --------------------------------------------------------------------------------

SECRETS = {"GROQ_API_KEY": "g", "INSTAGRAM_SESSION_B64": "s", "FACEBOOK_COOKIES": "c", "GOOGLE_SERVICE_ACCOUNT_JSON": "{}", "FREEAPI_ADMIN_PASSWORD": "p", "CLOUDFLARE_API_TOKEN": "t",
           "GITHUB_TOKEN": "gh", "APIFY_TOKEN_2": "a2", "REDDIT_CLIENT_SECRET": "r", "INSTAGRAM_LOGIN_SESSION": "l"}
KEEP = {"PATH": "/usr/bin:/bin", "HOME": "/home/x", "LIGHTPANDA_DISABLE_TELEMETRY": "true", "PLAYWRIGHT_BROWSERS_PATH": "/c", "CLOUDFLARE_ACCOUNT_ID_NOTE": "n"}


def test_w15_the_outside_tool_environment_keeps_ordinary_variables_and_drops_every_secret():
    env = BO.outside_tool_env({**SECRETS, **KEEP})
    assert env == KEEP


def test_w15_a_real_engine_process_gets_no_secret(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        return SimpleNamespace(returncode=0, stdout="<html>" + "word " * 100 + "</html>", stderr="")
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(subprocess, "run", fake_run)
    html, _s, why = BO.run_engine({"command": "sh {url}"}, "https://x.test", runner=subprocess.run)
    assert html and not why and "env" in seen and not set(SECRETS) & set(seen["env"]) and seen["env"].get("PATH") == os.environ["PATH"]
    seen.clear()
    BO.run_engine({"command": "sh {url}"}, "https://x.test", runner=lambda argv, **kw: seen.update(kw) or SimpleNamespace(returncode=0, stdout="x" * 300, stderr=""))
    assert "env" not in seen                                                                     # a fake runner is called exactly as before


def test_w15_the_agent_browser_trial_and_vibeasr_get_no_secret(monkeypatch, tmp_path):
    from contentintel import agent_browser_trial as ABT
    from contentintel import transcribe as TR
    from contentintel.store import Store
    calls = []

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        return SimpleNamespace(returncode=0, stdout="<html>" + "x" * 3000 + "</html>" if argv[1:3] == ["get", "html"] else "hello words here", stderr="")
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(subprocess, "run", fake_run)
    ABT.run_trial(Store(tmp_path / "data"), "2026-12-21T10:00:00Z", "instagram", "https://www.instagram.com/x/", '[{"name": "sessionid", "value": "v", "domain": ".instagram.com"}]', {},
                  runner=subprocess.run, health_path=str(tmp_path / "h.json"), log_path=str(tmp_path / "log.json"))
    assert calls and all(c[0][0] == "agent-browser" and "env" in c[1] and not set(SECRETS) & set(c[1]["env"]) for c in calls)
    calls.clear()
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    try:
        TR.vibevoice_asr(str(audio), command="v {audio}")
    except Exception:                                                                            # noqa: BLE001 - the answer's parsing is not what is tested
        pass
    assert calls and "env" in calls[0][1] and not set(SECRETS) & set(calls[0][1]["env"])


def test_w15_the_shell_scrub_runs_a_command_without_secrets(tmp_path):
    env = {**SECRETS, **KEEP, "PATH": os.environ["PATH"]}
    out = subprocess.run(["bash", str(ROOT / ".github/scripts/scrub-env.sh"), "env"], capture_output=True, text=True, env=env).stdout
    names = {line.split("=", 1)[0] for line in out.splitlines() if "=" in line}
    assert not set(SECRETS) & names and {"HOME", "LIGHTPANDA_DISABLE_TELEMETRY", "PLAYWRIGHT_BROWSERS_PATH"} <= names


def test_w15_the_workflows_install_the_engines_without_secrets_and_record_their_versions():
    sh = (ROOT / ".github/scripts/install-engines.sh").read_text()
    assert 'bash "$scrub" npm install -g agent-browser' in sh and 'bash "$scrub" curl -fsSL -o "$HOME/bin/lightpanda"' in sh and "engine version: agent-browser" in sh and "engine version: lightpanda nightly, sha256" in sh
    assert "releases/download/nightly" in sh                                                     # the owner's version mode stays "latest": nothing is pinned
    st = {s.get("name"): s for s in _wf("stage-tools.yml")["jobs"]["stage"]["steps"]}
    obs = st["Install Obscura (bake-off engine)"]["run"]
    assert "releases/latest" in obs and "scrub-env.sh curl" in obs and "engine version: obscura ${tag:-unknown release}" in obs
    assert "scrub-env.sh npm install -g agent-browser" in st["Install agent-browser (bake-off engine, public pages only)"]["run"]
    assert "engine version: lightpanda nightly" in st["Install Lightpanda (bake-off engine)"]["run"]
    assert st["Run it"]["env"]["GROQ_API_KEY"] == "${{ secrets.GROQ_API_KEY }}"                    # the secret references themselves are unchanged
    brief = _step("brief.yml", "brief", "Install the page engines for the offer read")["run"]
    assert 'bash "$scrub" npm install -g agent-browser' in brief and 'bash "$scrub" curl -fL -o "$HOME/bin/lightpanda"' in brief and "engine version: agent-browser" in brief


STAGE_SECRETS = ("INSTAGRAM_SESSION_B64", "TIKTOK_SESSION_B64", "FACEBOOK_SESSION_B64", "GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")


@pytest.mark.parametrize("action,site,kept", [("bakeoff", "instagram", set()), ("engine-proof", "instagram", set()), ("agent-browser-trial", "tiktok", {"TIKTOK_SESSION_B64"}),
                                              ("transcribe", "instagram", {"GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"}), ("probe-transcribe", "facebook", {"GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"})])
def test_w15_stage_tools_keeps_each_secret_only_for_the_action_that_uses_it(tmp_path, action, site, kept):
    step = _step("stage-tools.yml", "stage", "Run it")
    seen = tmp_path / "env.txt"
    b = _fake_bin(tmp_path, "python", f'env | cut -d= -f1 > "{seen}"\nexit 0\n')
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ACTION": action, "TRIAL_SITE": site, "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md"), **{k: "v" for k in STAGE_SECRETS}}
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert set(STAGE_SECRETS) & set(seen.read_text().split()) == kept
    assert f"secrets kept for {action} (names only): " in done.stdout


# ---- W18: Brief inputs say what to type ------------------------------------------------------------------------------------------------------------------

def test_w18_the_brief_inputs_say_what_to_type_and_name_folders_that_exist():
    inputs = _wf("brief.yml")[True]["workflow_dispatch"]["inputs"]
    assert inputs["ask"]["description"].startswith("REQUIRED for a new brief") and "revise or framing_only" in inputs["ask"]["description"]
    desc = inputs["brief"]["description"]
    named = [w for w in desc.replace(",", " ").split() if "-" in w and w.islower()]
    assert named and all((ROOT / "briefs" / n / "rules.yaml").is_file() for n in named), named
    assert "Decision = Use" in inputs["brand"]["description"]
    pre = _step("brief.yml", "brief", "Pre-flight, are any Idea Bank rows approved")["run"]
    assert "Nothing approved::No Idea Bank row is approved (Use)" in pre and "type Use in the Decision column of AT LEAST ONE row" in pre
    guard = _step("brief.yml", "brief", "Check the inputs before anything is spent")["run"]
    assert "exit 1" in guard                                                                     # the guards themselves are unchanged


def test_w18_the_preflight_names_the_one_sheet_action(tmp_path, monkeypatch, capsys):
    from contentintel import cli as CLI
    from contentintel.store import Store
    store = Store(tmp_path)
    monkeypatch.setattr(store, "read_ideabank", lambda slug: {"items": {"IB-1": {"id": "IB-1", "state": "kept", "score": 5, "title": "t", "url": "u"}}, "next": 2})
    monkeypatch.setattr(CLI.sheets_mod, "fetch_decisions", lambda *a, **k: {})
    assert CLI._brief_preflight(SimpleNamespace(include_maybe=False, request="", propose=8), store, SimpleNamespace(slug="alpha"), "{}", object()) == 1
    out = capsys.readouterr().out
    assert "alpha: WHAT TO DO IN THE SHEET: in the alpha sheet's Idea Bank tab, set Decision = Use on AT LEAST ONE row" in out and "STOPPED before anything was spent" in out


# ---- W19: password backup, platforms that cannot work say why -------------------------------------------------------------------------------------------

def test_w19_an_unwired_platform_says_not_supported_and_tries_nothing(tmp_path):
    step = _step("sessions-password-backup.yml", "backup", "Check this platform can be backed up here")
    results = {}
    for p in ("instagram", "tiktok", "x", "reddit", "facebook", "linkedin"):
        out_file, summary = tmp_path / f"{p}.out", tmp_path / f"{p}.sum"
        done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "PLATFORM": p, "GITHUB_OUTPUT": str(out_file), "GITHUB_STEP_SUMMARY": str(summary)})
        assert done.returncode == 0, done.stderr
        results[p] = (out_file.read_text().strip(), done.stdout)
    assert results["instagram"][0] == "ok=true" and results["tiktok"][0] == "ok=true"
    for p in ("x", "reddit", "facebook", "linkedin"):
        assert results[p][0] == "ok=false" and f"Password backup not supported for {p}::not supported because" in results[p][1] and f"{p.upper()}_USERNAME" in results[p][1]
    steps = {s.get("name"): s for s in _wf("sessions-password-backup.yml")["jobs"]["backup"]["steps"]}
    assert steps["Try the backup"]["if"] == "steps.supported.outputs.ok == 'true'" and steps["Install the browser"]["if"] == "steps.supported.outputs.ok == 'true'"
    assert "if" not in steps["Save the attempt record"] or "supported" not in steps["Save the attempt record"]["if"]
    assert "supported" not in steps["Chained Sheets update (only when Stored login sessions started this run with then_sheets)"]["if"]          # the chained Sheets update still runs
    assert _wf("sessions-password-backup.yml")[True]["workflow_dispatch"]["inputs"]["platform"]["options"] == ["instagram", "tiktok", "x", "reddit", "facebook", "linkedin"]


# ---- D02: Brand fix copies are kept outside data/ ------------------------------------------------------------------------------------------------------

def _two_brands(tmp_path):
    brands, data = tmp_path / "brands", tmp_path / "data"
    for slug, name, dom in (("alpha", "Alpha Goods", "alphagoods.example"), ("bravo", "Bravo Bakes", "bravobakes.example")):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {name}\ndomain: {dom}\n", encoding="utf-8")
    return brands, data


def test_d02_an_applied_proposal_keeps_its_copy_beside_data_never_inside_it(tmp_path, monkeypatch):
    import json
    from contentintel import brand_guard as BG
    monkeypatch.delenv("BRAND_FIX_BACKUP_DIR", raising=False)
    monkeypatch.setenv("BRAND_FIX_ALLOW_WHOLE_FILE_APPLY", "true")          # ANSWERS-3: whole-file apply now runs only with the owner's switch on (owner decision 2026-12-22); this test still proves where its copy goes
    brands, data = _two_brands(tmp_path)
    (data / "alpha" / "ideabank").mkdir(parents=True)
    f = data / "alpha" / "ideabank" / "wrong.json"
    f.write_text('{"idea": "Bravo Bakes loves this"}', encoding="utf-8")
    (data / "alpha" / BG.PROPOSALS).write_text(json.dumps({"proposals": [{"file": "alpha/ideabank/wrong.json", "term": "Bravo Bakes", "replace_with": "Alpha Goods", "decision": "apply"}]}), encoding="utf-8")
    out = BG.apply_approved(str(data), str(brands))
    copy = tmp_path / "brand-fix-backups" / "alpha" / "ideabank" / "wrong.json.before-brand-fix"
    assert copy.read_text() == '{"idea": "Bravo Bakes loves this"}' and f.read_text() == '{"idea": "Alpha Goods loves this"}'
    assert not list(data.rglob("*.before-brand-fix")) and str(copy) in out[0] and "outside data/" in out[0]
    other = tmp_path / "elsewhere"
    monkeypatch.setenv("BRAND_FIX_BACKUP_DIR", str(other))
    assert BG._backup_path(f, str(data)) == other / "alpha" / "ideabank" / "wrong.json.before-brand-fix" and (other / "alpha" / "ideabank").is_dir()


def test_d02_the_copies_are_ignored_by_git_and_kept_as_the_runs_artifact():
    ignore = (ROOT / ".gitignore").read_text().splitlines()
    assert "brand-fix-backups/" in ignore and "*.before-brand-fix" in ignore
    step = _step("brand-fix.yml", "fix", "Keep the copies of the files this run changed")
    assert step["uses"].startswith("actions/upload-artifact@") and step["with"]["path"] == "brand-fix-backups/" and step["if"] == "always()"
    save = _step("brand-fix.yml", "fix", "Save the data")["run"]
    assert "git add -f data" in save and "brand-fix-backups" not in save


# ---- D04: the Batch 2 stage proposals are refreshed monthly --------------------------------------------------------------------------------------------

def _skills_run(tmp_path, event, stages=None, fail=""):
    step = _step("skills.yml", "skills", "Run it")
    log = tmp_path / f"calls-{event}-{stages}-{fail}.log"
    b = _fake_bin(tmp_path, "python", f'echo "$*" >> "{log}"\ncase "$*" in *"--stage {fail} "*) [ -n "{fail}" ] && exit 3 ;; esac\nexit 0\n')
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "GITHUB_EVENT_NAME": event, "ACTION": "refresh-story-bank", "BRAND": "all", "MAX_CALLS": "6", "STAGE": "",
           "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")}
    env["MONTHLY_STAGES"] = stages if stages is not None else "creator_chain listen_learn voice_creative"
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, env=env)
    return done, (log.read_text().splitlines() if log.exists() else [])


def test_d04_the_monthly_run_refreshes_the_three_stage_proposals_one_after_the_other(tmp_path):
    done, calls = _skills_run(tmp_path, "schedule")
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls == ["-m contentintel canon --action refresh", "-m contentintel canon --action stage --stage creator_chain --max-calls 6",
                     "-m contentintel canon --action stage --stage listen_learn --max-calls 6", "-m contentintel canon --action stage --stage voice_creative --max-calls 6"]
    done, calls = _skills_run(tmp_path, "schedule", fail="listen_learn")
    assert done.returncode == 3 and len(calls) == 4 and "monthly stage refresh: listen_learn FAILED (exit 3); the next stage still runs" in done.stdout
    _d, calls = _skills_run(tmp_path, "schedule", stages="none")
    assert calls == ["-m contentintel canon --action refresh"]                                    # the owner's off switch
    _d, calls = _skills_run(tmp_path, "workflow_dispatch")
    assert calls == ["-m contentintel canon --action refresh"]                                    # a manual run does only what was asked
    wf = _wf("skills.yml")
    assert wf[True]["schedule"][0]["cron"] == "17 5 2 * *" and "github.event_name == 'schedule'" in _step("skills.yml", "skills", "Check out the skills repository")["if"]
    assert "creator_chain listen_learn voice_creative" in _step("skills.yml", "skills", "Run it")["env"]["MONTHLY_STAGES"]


# ---- W23: Catalogue admin says an empty required box in plain words -----------------------------------------------------------------------------------

def test_w23_catalogue_admin_says_an_empty_count_before_the_command_runs(tmp_path):
    step = _step("catalogue-admin.yml", "admin", "Run the action")
    log = tmp_path / "calls.log"
    b = _fake_bin(tmp_path, "python", f'echo "$*" >> "{log}"\nexit 0\n')
    base = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "BRAND": "alpha", "WHO": "me", "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md")}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, env={**base, "ACTION": "confirm-baseline", "COUNT": "", "PRODUCT_ID": ""})
    assert done.returncode == 1 and "confirm-baseline needs 'count'" in done.stdout and not log.exists()
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, env={**base, "ACTION": "confirm-removed", "COUNT": "", "PRODUCT_ID": " "})
    assert done.returncode == 1 and "confirm-removed needs 'product_id'" in done.stdout and not log.exists()
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, env={**base, "ACTION": "confirm-baseline", "COUNT": "31", "PRODUCT_ID": ""})
    assert done.returncode == 0 and log.read_text().split() == ["-m", "contentintel", "confirm-baseline", "--brand", "alpha", "--count", "31", "--by", "me"]


@pytest.mark.parametrize("cmd", ["confirm-baseline", "confirm-removed", "reset-baseline", "status"])
def test_w23_the_catalogue_admin_commands_still_exist_with_the_flags_the_workflow_passes(cmd, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([cmd, "-h"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "--brand" in out and (cmd != "confirm-baseline" or "--count" in out) and (cmd != "confirm-removed" or "--product-id" in out) and (cmd == "status" or "--by" in out)
