"""Stored login sessions in use (Update 50): each of the eight platforms is checked on its own through the Scrapling worker, the result is kept without any secret value, and the fallback chain only ever uses a
session on its own platform's hosts, after a live check passed, and only while the owner has it on."""
import base64
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from contentintel import cli
from contentintel import contract as K
from contentintel import services as SV
from contentintel import session_chain as SC
from contentintel import session_live as SL
from contentintel import sessions as S
from conftest import ROOT

NOW = "2026-11-11T10:00:00Z"
PLATFORMS = list(S.PLATFORMS)
VALUE = "SECRETVALUE0123456789ABCDEF"


def epoch(date):
    return datetime.fromisoformat(date + "T00:00:00+00:00").timestamp()


def good(platform, expires="2027-01-20"):
    spec = S.PLATFORMS[platform]
    names = list(spec["required"]) or [spec["any_of"][0]]
    cookies = [{"name": n, "value": VALUE + n, "domain": "." + spec["hosts"][0], "path": "/", "httpOnly": True, "secure": True, "expires": epoch(expires)} for n in names]
    return {"cookies": cookies, "origins": []}


def secret(platform, obj=None):
    return base64.b64encode(json.dumps(obj if obj is not None else good(platform)).encode()).decode()


def environ(*platforms, **more):
    return {**{S.PLATFORMS[p]["secret"]: secret(p) for p in platforms}, **more}


def logged_in_page(platform):
    spec = S.PLATFORMS[platform]
    return {"ok": True, "status": 200, "final_url": spec["check_url"], "title": spec["label"], "text": "your home " * 40, "html": f"<html>{spec['logged_in'][0]} " + "page content " * 40 + "</html>"}


def login_wall(platform):
    spec = S.PLATFORMS[platform]
    return {"ok": False, "status": 200, "final_url": spec["login_url"], "html": f"<html>{spec['logged_out'][0]} " + "x " * 150 + "</html>", "text": "",
            "error": {"code": "UPSTREAM_BROKEN", "message": f"{spec['check_url']} shows only a login page"}}


class Worker:
    """A stand-in for the Scrapling worker process: it reads the job the core wrote and writes the result file, and records every job and the environment it was given."""

    def __init__(self, answer):
        self.answer, self.jobs, self.envs = answer, [], []

    def __call__(self, argv, env=None, **kw):
        job = json.loads(Path(argv[-2]).read_text(encoding="utf-8"))
        self.jobs.append(job)
        self.envs.append(dict(env or {}))
        Path(argv[-1]).write_text(json.dumps({"ok": True, "results": [self.answer(item) for item in job["items"]]}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")


def platform_of(item):
    return next(p for p, spec in S.PLATFORMS.items() if any(h in item["url"] for h in spec["hosts"]))


@pytest.fixture()
def settings(tmp_path):
    return SV.load_settings(None, str(tmp_path / "data"))


@pytest.fixture()
def ledger(tmp_path):
    return SL.SessionLedger(tmp_path / "sessions_health.json")


def check(platform, settings, ledger, worker, env=None, **kw):
    return SL.check_platform(platform, settings, "owner@example.com", sys.executable, environ=env if env is not None else environ(platform), runner=worker, now=kw.pop("now", NOW), ledger=ledger, **kw)


# ---- every platform on its own ---------------------------------------------------------------------------------------------------------------------

def test_each_of_the_eight_platforms_gets_its_own_result_and_one_platforms_trouble_never_spills_onto_another(settings, ledger):
    env = environ(*[p for p in PLATFORMS if p != "boss"], ANTHROPIC_API_KEY="sk-ant-NOT-FOR-THE-WORKER", GOOGLE_SERVICE_ACCOUNT_JSON="{}")
    env[S.PLATFORMS["linkedin"]["secret"]] = secret("linkedin", good("linkedin", expires="2026-10-01"))                # expired
    env[S.PLATFORMS["reddit"]["secret"]] = secret("reddit", {"cookies": [], "origins": []})                                # not a session
    answers = {"instagram": login_wall("instagram"), "tiktok": {"ok": False, "status": 403, "final_url": "https://www.tiktok.com/", "html": "", "error": {"code": "UPSTREAM_BROKEN", "message": "tiktok.com answered 403"}},
               "x": logged_in_page("x"), "facebook": logged_in_page("facebook"), "xiaohongshu": logged_in_page("xiaohongshu")}
    worker = Worker(lambda item: answers[platform_of(item)])
    rows = SL.check_all(settings, "owner@example.com", sys.executable, environ=env, runner=worker, now=NOW, ledger=ledger)
    assert [r["platform"] for r in rows] == PLATFORMS and len(rows) == 8
    assert {r["platform"]: r["state"] for r in rows} == {"instagram": SL.REJECTED, "x": SL.ACCEPTED, "tiktok": SL.REJECTED, "reddit": SL.BAD_CAPTURE, "facebook": SL.ACCEPTED,
                                                         "linkedin": SL.EXPIRED, "xiaohongshu": SL.ACCEPTED, "boss": SL.NOT_SET_UP}
    asked = sorted(platform_of(j["items"][0]) for j in worker.jobs)
    assert asked == ["facebook", "instagram", "tiktok", "x", "xiaohongshu"]                                               # an expired, unusable or missing session makes no request at all
    for job, got in zip(worker.jobs, worker.envs):
        platform = platform_of(job["items"][0])
        name = f"SESSION_COOKIES_{platform.upper()}"
        assert job["items"][0]["advanced"] == {"stealth": True, **(S.PLATFORMS[platform].get("adv") or {}), "cookies_env": name} and job["return_html"] is True
        assert json.loads(got[name]) == {n: VALUE + n for n in (list(S.PLATFORMS[platform]["required"]) or [S.PLATFORMS[platform]["any_of"][0]])}
        assert not [k for k in got if k.startswith("SESSION_COOKIES_") and k != name] and "ANTHROPIC_API_KEY" not in got and "GOOGLE_SERVICE_ACCOUNT_JSON" not in got     # one named secret, nothing else of ours
        assert not [k for k in got if k.endswith("_SESSION_B64")]
    assert SL.exit_code(rows) == 1                                                                                          # a refused, expired or unusable session needs a new capture: the run says so


def test_a_check_that_passes_is_live_proof_for_fourteen_days_and_a_later_refusal_voids_it(settings, ledger):
    good_worker = Worker(lambda item: logged_in_page("x"))
    row = check("x", settings, ledger, good_worker)
    assert row["state"] == SL.ACCEPTED and row["proved_on"] == NOW and ledger.proved("x", NOW) and ledger.proved("x", "2026-11-25T10:00:00Z") and not ledger.proved("x", "2026-11-25T10:00:01Z")
    assert not ledger.proved("x", "2026-11-10T10:00:00Z") and not ledger.proved("instagram", NOW)                         # not before it happened, not for another platform
    bad = check("x", settings, ledger, Worker(lambda item: login_wall("x")), now="2026-11-12T10:00:00Z")
    assert bad["state"] == SL.REJECTED and bad["proved_on"] == "" and not ledger.proved("x", "2026-11-12T10:00:00Z")      # a refusal voids the proof
    assert check("x", settings, ledger, good_worker, now="2026-11-13T10:00:00Z")["proved_on"] == "2026-11-13T10:00:00Z"
    kept = check("x", settings, ledger, Worker(lambda item: {"ok": False, "status": 503, "html": "", "error": {"code": "UPSTREAM_BROKEN", "message": "x.com answered 503"}}), now="2026-11-14T10:00:00Z")
    assert kept["state"] == SL.CANNOT_CHECK and kept["proved_on"] == "2026-11-13T10:00:00Z"                               # a check that could not be made learns nothing: the proof stays
    off = check("x", {**settings, "services": {**settings["services"], "stored_sessions": {**settings["services"]["stored_sessions"], "enabled": False}}}, ledger, good_worker, now="2026-11-15T10:00:00Z")
    assert off["state"] == SL.OFF and off["proved_on"] == "2026-11-13T10:00:00Z"
    gone = check("x", settings, ledger, good_worker, env={}, now="2026-11-16T10:00:00Z")
    assert gone["state"] == SL.NOT_SET_UP and gone["proved_on"] == ""                                                       # the secret was removed: nothing is proved any more


def test_the_ledger_holds_no_secret_value_and_a_damaged_file_is_ignored(settings, ledger, tmp_path):
    check("instagram", settings, ledger, Worker(lambda item: login_wall("instagram")))
    ledger.save()
    text = ledger.path.read_text(encoding="utf-8")
    assert VALUE not in text and secret("instagram") not in text and json.loads(text)["instagram"]["state"] == SL.REJECTED and ledger.path.parent.is_dir()
    assert SL.SessionLedger(ledger.path).data["instagram"]["state"] == SL.REJECTED
    for junk in ("not json", "[1, 2]", json.dumps({"instagram": "nope", "unknown": {"state": "x"}, "x": {"state": SL.ACCEPTED, "proved_on": NOW}})):
        ledger.path.write_text(junk, encoding="utf-8")
        assert list(SL.SessionLedger(ledger.path).data) in ([], ["x"])


def test_what_the_page_looked_like_decides_between_accepted_rejected_and_unconfirmed(settings, ledger):
    why = "BrowserType.launch: Executable doesn't exist at /home/runner/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell"
    plain = dict(logged_in_page("x"), browser_note="no browser is installed here, so the page was read over plain HTTP", browser_error=why)
    assert check("x", settings, ledger, Worker(lambda item: plain))["state"] == SL.ACCEPTED
    assert f"read over plain HTTP because the browser could not be used here ({why})" in ledger.data["x"]["reason"]
    shell = dict(login_wall("x"), browser_note="no browser is installed here, so the page was read over plain HTTP", browser_error=why)
    row = check("x", settings, ledger, Worker(lambda item: shell))
    assert row["state"] == SL.UNCONFIRMED and f"because the browser could not be used here ({why})" in row["reason"] and SL.exit_code([row]) == 0      # plain HTTP cannot tell: never called a refusal
    assert "browser box" not in row["reason"] and "tick" not in row["reason"]                                                     # it never points at an input that does not exist
    no_reason = dict(login_wall("x"), browser_note="no browser is installed here, so the page was read over plain HTTP")
    assert "the browser could not be used here (no reason was given)" in check("x", settings, ledger, Worker(lambda item: no_reason))["reason"]
    wrong = dict(logged_in_page("x"), final_url="https://evil.example/home")
    assert check("x", settings, ledger, Worker(lambda item: wrong))["state"] == SL.REJECTED
    challenge = dict(logged_in_page("instagram"), final_url="https://www.instagram.com/challenge/")
    assert check("instagram", settings, ledger, Worker(lambda item: challenge))["state"] == SL.REJECTED
    nothing = {"ok": False, "status": 0, "html": "", "error": {"code": "NEED_SETUP", "message": "the browser could not start"}}
    row = check("x", settings, ledger, Worker(lambda item: nothing))
    assert row["state"] == SL.CANNOT_CHECK and "the browser could not start" in row["reason"]
    forbidden = {"ok": False, "status": 403, "html": "", "error": {"code": "UPSTREAM_BROKEN", "message": "x.com answered 403"}}
    row = check("x", settings, ledger, Worker(lambda item: forbidden))
    assert row["state"] == SL.REJECTED and "blocked this runner" in row["reason"]


def test_a_worker_that_is_missing_or_broken_is_reported_as_cannot_check_and_never_raises(settings, ledger):
    row = SL.check_platform("x", settings, "owner@example.com", "", environ=environ("x"), now=NOW, ledger=ledger)
    assert row["state"] == SL.CANNOT_CHECK and "Scrapling environment is not set up" in row["reason"]
    class Broken(Worker):
        def __call__(self, argv, env=None, **kw):
            return subprocess.CompletedProcess(argv, 3, "", "boom with " + VALUE)
    row = check("x", settings, ledger, Broken(lambda item: {}))
    assert row["state"] == SL.CANNOT_CHECK and "the Scrapling worker failed" in row["reason"]
    empty = Worker(lambda item: None)
    empty.answer = lambda item: {}
    assert check("x", settings, ledger, Worker(lambda item: {}))["state"] == SL.CANNOT_CHECK


def test_the_owner_switches_stop_a_session_from_being_loaded_at_all(settings, ledger):
    worker = Worker(lambda item: logged_in_page("x"))
    sec = settings["services"]["stored_sessions"]
    assert sec["enabled"] is True and sec["channels"] == {p: True for p in PLATFORMS}                                       # every platform is ON until the owner turns one off
    one = {**settings, "services": {**settings["services"], "stored_sessions": {**sec, "channels": {**sec["channels"], "x": False}}}}
    row = check("x", one, ledger, worker, env=environ("x") | {"X_SESSION_B64": "garbage"})
    assert row["state"] == SL.OFF and "services.stored_sessions.channels.x" in row["reason"] and worker.jobs == []          # not even decoded: switched off means never loaded
    assert check("instagram", one, ledger, Worker(lambda item: logged_in_page("instagram")))["state"] == SL.ACCEPTED         # the others are unaffected
    assert "x" not in ledger.data                                                                                           # an OFF platform is not recorded as a result


def test_the_offline_status_makes_no_request_and_says_whether_the_session_was_ever_proved(settings, ledger):
    worker = Worker(lambda item: logged_in_page("x"))
    first = check("x", settings, ledger, worker, offline=True)
    assert first["state"] == "PRESENT" and "not yet proved against the live site" in first["reason"] and first["expires_on"] == "2027-01-20" and worker.jobs == []
    check("x", settings, ledger, worker)
    again = check("x", settings, ledger, worker, offline=True)
    assert "proved live on 2026-11-11" in again["reason"] and len(worker.jobs) == 1
    assert check("tiktok", settings, ledger, worker, env={}, offline=True)["state"] == SL.NOT_SET_UP
    assert check("x", settings, ledger, worker, env=environ("x") | {"X_SESSION_B64": secret("x", good("x", expires="2026-10-01"))}, offline=True)["state"] == SL.EXPIRED


def test_only_a_session_that_needs_a_new_capture_turns_the_run_red():
    rows = lambda *states: [{"state": s} for s in states]
    assert SL.exit_code(rows(SL.ACCEPTED, SL.NOT_SET_UP, SL.OFF, SL.CANNOT_CHECK, SL.UNCONFIRMED, "PRESENT")) == 0
    for state in (SL.REJECTED, SL.EXPIRED, SL.BAD_CAPTURE):
        assert SL.exit_code(rows(SL.ACCEPTED, state)) == 1
    assert SL.exit_code([]) == 0


def test_the_report_has_one_line_per_platform_a_count_line_and_says_what_accepted_does_not_mean(settings, ledger):
    worker = Worker(lambda item: logged_in_page("x") if platform_of(item) == "x" else login_wall("instagram"))
    rows = SL.check_all(settings, "owner@example.com", sys.executable, environ=environ("x", "instagram"), runner=worker, now=NOW, ledger=ledger)
    text = SL.format_report(rows)
    lines = text.splitlines()
    assert lines[0].startswith("Stored login sessions: each platform is judged on its own, live") and len([ln for ln in lines if not ln.startswith("      ")]) == 8 + 3          # the evidence lines are indented further
    by = {r["label"]: next(ln for ln in lines if ln.strip().startswith(r["label"])) for r in rows}
    assert "ACCEPTED" in by["X (Twitter)"] and "expires 2027-01-20" in by["X (Twitter)"] and "last proved 2026-11-11" in by["X (Twitter)"]
    assert "REJECTED" in by["Instagram"] and "NOT SET UP" in by["Boss (Zhipin)"] and "read from the secret INSTAGRAM_SESSION_B64" in by["Instagram"] and "BOSS_SESSION_B64" in by["Boss (Zhipin)"]
    assert lines[-2].strip() == "1 ACCEPTED, 1 REJECTED, 6 NOT SET UP" and "does not mean every kind of read works" in lines[-1]
    assert VALUE not in text and secret("x") not in text
    offline = SL.format_report(SL.check_all(settings, "", "", environ=environ("x"), now=NOW, ledger=ledger, offline=True), offline=True)
    assert offline.splitlines()[0].startswith("Stored login sessions: no request was made") and "1 PRESENT, 7 NOT SET UP" in offline and "does not mean" not in offline


# ---- one logged-in page through the fallback chain -------------------------------------------------------------------------------------------------

URL = "https://x.com/someaccount"


def page_for(with_cookies, without):
    def answer(item):
        return with_cookies if item["advanced"].get("cookies_env") else without
    return answer


PAGE = {"ok": True, "status": 200, "url": URL, "final_url": URL, "title": "Some account", "text": "posts and replies " * 30}


def read(settings, ledger, worker, url=URL, platform="x", env=None, **kw):
    return SL.read_page(platform, url, settings, "owner@example.com", sys.executable, environ=env if env is not None else environ(platform), runner=worker, now=NOW, ledger=ledger, **kw)


def test_the_plain_reader_is_tried_first_and_the_session_is_never_touched_when_it_works(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    worker = Worker(page_for(PAGE, PAGE))
    got = read(settings, ledger, worker)
    assert got.route == "primary" and got.rows[0]["route"] == "primary" and len(worker.jobs) == 1 and "cookies_env" not in worker.jobs[0]["items"][0]["advanced"]
    assert not [k for k in worker.envs[0] if k.startswith("SESSION_COOKIES_")]


WALL = {"ok": False, "status": 200, "url": URL, "final_url": "https://x.com/i/flow/login", "html": "log in", "error": {"code": "UPSTREAM_BROKEN", "message": f"{URL} shows only a login page"}}


def test_a_login_wall_sends_the_read_to_the_session_only_after_a_live_check_passed(settings, ledger):
    worker = Worker(page_for(PAGE, WALL))
    unproved = read(settings, ledger, worker)
    assert unproved.skipped and unproved.route == "" and [t[:2] for t in unproved.trail] == [("primary", K.NEED_LOGIN), ("session", "off"), ("apify", "off"), ("discovery", K.NEED_SETUP)]
    assert "run the sessions check first" in unproved.reason and len(worker.jobs) == 1                                        # never tried with the session
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    worker = Worker(page_for(PAGE, WALL))
    got = read(settings, ledger, worker)
    assert got.route == "session" and got.rows[0]["route"] == "session" and got.rows[0]["title"] == "Some account" and len(worker.jobs) == 2
    assert "cookies_env" not in worker.jobs[0]["items"][0]["advanced"] and worker.jobs[1]["items"][0]["advanced"]["cookies_env"] == "SESSION_COOKIES_X"
    assert [k for k in worker.envs[1] if k.startswith("SESSION_COOKIES_")] == ["SESSION_COOKIES_X"]
    assert got.trail[0][1] == K.NEED_LOGIN and got.trail[1][1] == "ok"


def test_a_proof_that_is_old_or_voided_or_a_switch_that_is_off_keeps_the_session_out_of_the_chain(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    old = SL.read_page("x", URL, settings, "o@example.com", sys.executable, environ=environ("x"), runner=Worker(page_for(PAGE, WALL)), now="2026-12-01T10:00:00Z", ledger=ledger)
    assert old.skipped and old.trail[1][1] == "off" and "run the sessions check first" in old.reason
    sec = settings["services"]["stored_sessions"]
    off = {**settings, "services": {**settings["services"], "stored_sessions": {**sec, "channels": {**sec["channels"], "x": False}}}}
    worker = Worker(page_for(PAGE, WALL))
    got = read(off, ledger, worker)
    assert got.skipped and "services.stored_sessions.channels.x" in got.reason and len(worker.jobs) == 1
    check("x", settings, ledger, Worker(lambda item: login_wall("x")))                                                      # the platform now refuses the session
    got = read(settings, ledger, Worker(page_for(PAGE, WALL)))
    assert got.skipped and got.trail[1][1] == "off"


def test_a_stored_session_is_never_sent_to_another_site(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    worker = Worker(page_for(PAGE, PAGE))
    for url in ("https://evil.example/x.com", "https://x.com.evil.example/home", "https://notx.com/", "http://127.0.0.1/x.com", "https://example.com/?u=https://x.com/"):
        with pytest.raises(K.Failure) as seen:
            read(settings, ledger, worker, url=url)
        assert seen.value.code == K.BAD_INPUT and "never sent to another site" in str(seen.value)
    assert worker.jobs == []                                                                                                 # nothing was requested, nothing was loaded
    assert read(settings, ledger, worker, url="https://twitter.com/someaccount").route == "primary"                           # the platform's other host is its own
    with pytest.raises(K.Failure) as seen:
        read(settings, ledger, worker, platform="myspace", env={})
    assert seen.value.code == K.BAD_INPUT and "no stored-session platform called 'myspace'" in str(seen.value)


def test_a_failing_primary_and_a_failing_session_end_in_an_honest_skip_with_both_reasons_and_one_attempt_each(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    gone = {"ok": False, "status": 404, "url": URL, "error": {"code": "NOT_FOUND", "message": f"{URL} does not exist (404)"}}
    worker = Worker(page_for(WALL, gone))
    got = read(settings, ledger, worker)
    assert got.skipped and len(worker.jobs) == 2 and [t[1] for t in got.trail] == [K.NOT_FOUND, K.NEED_LOGIN, "off", K.NEED_SETUP]
    assert "primary: NOT_FOUND" in got.reason and "session: NEED_LOGIN" in got.reason and "discovery: NEED_SETUP" in got.reason and VALUE not in got.reason
    empty = {"ok": True, "status": 200, "url": URL, "final_url": URL, "title": "", "text": ""}
    got = read(settings, ledger, Worker(page_for(empty, empty)))
    assert not got.skipped and got.route == "" and "found nothing" in got.reason                                              # an empty page is an answer, not a failure


# ---- the command, the controls and the workflows ---------------------------------------------------------------------------------------------------

def run_cli(tmp_path, monkeypatch, capsys, *argv, **env):
    for key in [k for k in list(__import__("os").environ) if k.endswith("_SESSION_B64") or k == "SCRAPLING_PYTHON"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OBSERVATORY_CONTACT", "owner@example.com")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    code = cli.main(["observatory", "sessions", "--all", "--data-dir", str(tmp_path / "data"), *argv])
    return code, capsys.readouterr().out


def test_the_sessions_command_lists_checks_and_reads_each_platform_and_explains_its_errors(tmp_path, monkeypatch, capsys):
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "list")
    assert code == 0 and out.count("NOT SET UP") == 8 + 1 and "8 NOT SET UP" in out and "no request was made" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "list", **{"X_SESSION_B64": secret("x")})
    assert code == 0 and "1 PRESENT, 7 NOT SET UP" in out and "VALUE" not in out and VALUE not in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "check", **{"X_SESSION_B64": secret("x")})
    assert code == 0 and "the Scrapling environment is not installed here" in out and "1 CANNOT CHECK" in out                    # no worker here: honest, and not a red run
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "check", "--key", "x", **{"X_SESSION_B64": secret("x", good("x", expires="2026-10-01"))})
    assert code == 1 and "1 EXPIRED" in out and "expired on 2026-10-01" in out and out.count("Instagram") == 0                      # only the one asked for; an expired one needs a new capture
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "check", "--key", "myspace")
    assert code == 1 and "no platform called 'myspace'" in out and "instagram, x, tiktok, reddit, facebook, linkedin, xiaohongshu, boss" in out
    for argv in (["--what", "read"], ["--what", "read", "--key", "x"], ["--what", "read", "--url", URL]):
        code, out = run_cli(tmp_path, monkeypatch, capsys, *argv)
        assert code == 1 and "read needs one platform (--key) and the address (--url)" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", "https://evil.example/")
    assert code == 1 and "never sent to another site" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 1 and "primary: NEED_SETUP" in out and "nothing real was read: " in out                                        # no worker here: skipped, with the reason for each route, and the run is not green


def test_the_eight_platform_switches_and_a_master_switch_are_owner_controls_that_default_to_on():
    keys = [c["key"] for c in SV.CONTROLS if "stored_sessions" in c["key"]]
    assert keys == ["services.stored_sessions.enabled"] + [f"services.stored_sessions.channels.{p}" for p in PLATFORMS]
    assert all(SV.BY_KEY[k]["default"] is True and SV.BY_KEY[k]["kind"] == "bool" for k in keys)
    assert "never loaded" in SV.BY_KEY["services.stored_sessions.channels.x"]["text"] and "master switch" in SV.BY_KEY["services.stored_sessions.enabled"]["text"]


def test_the_sessions_workflow_and_acceptance_hand_over_the_eight_optional_secrets_and_the_observatory_workflow_gets_none_of_them():
    names = [S.PLATFORMS[p]["secret"] for p in PLATFORMS]
    wf = ROOT / ".github" / "workflows"
    obs_text = (wf / "observatory.yml").read_text(encoding="utf-8")
    assert not [n for n in names if n in obs_text]                                                                           # the stored sessions live in their own workflow and in Acceptance, nowhere else
    sess = yaml.safe_load((wf / "sessions.yml").read_text(encoding="utf-8"))
    dispatch = (sess.get(True) or sess.get("on"))["workflow_dispatch"]["inputs"]
    assert dispatch["what"]["options"] == ["check", "list", "read", "compare"] and dispatch["platform"]["options"] == ["all", *sorted(PLATFORMS, key=lambda p: ["all", "x", "instagram", "tiktok", "reddit", "facebook", "linkedin", "xiaohongshu", "boss"].index(p))]
    steps = sess["jobs"]["sessions"]["steps"]
    run = next(s for s in steps if s.get("name") == "Stored login sessions")
    assert run["continue-on-error"] is True and all(run["env"][n] == "${{ secrets." + n + " }}" for n in names) and run["env"]["READ_URL"] == "${{ inputs.url }}"
    assert 'args=(observatory sessions --all --what "$WHAT")' in run["run"] and '--key "$PLATFORM"' in run["run"] and "${{ inputs" not in run["run"]            # inputs reach the script only as environment variables
    install = next(s for s in steps if str(s.get("name", "")).startswith("Install the isolated Scrapling"))
    assert install["if"] == "${{ inputs.what != 'list' }}" and "-m patchright install --with-deps chromium" in install["run"] and "-m playwright install" not in install["run"]      # the browser Scrapling's stealth fetcher actually runs on
    save = next(s for s in steps if str(s.get("name", "")).startswith("Save what was found"))
    assert "data/_shared/sessions_health.json" in save["run"] and 'git add -f "$f"' in save["run"] and "git add -f data\n" not in save["run"]
    assert next(s for s in steps if str(s.get("name", "")).startswith("Show the run as red"))["if"] == "steps.run.outcome == 'failure'"
    acc = yaml.safe_load((wf / "acceptance.yml").read_text(encoding="utf-8"))["jobs"]["acceptance"]["steps"]
    step = next(s for s in acc if str(s.get("name", "")).startswith("Stored login sessions"))
    assert step["continue-on-error"] is True and all(step["env"][n] == "${{ secrets." + n + " }}" for n in names) and step["id"] == "sessions"
    assert "observatory sessions --all --what check" in step["run"] and "observatory sessions --all --what list" in step["run"] and "-m patchright install --with-deps chromium" in step["run"] and "-m playwright install" not in step["run"]
    red = next(s for s in acc if s.get("name") == "Show the run as red when a route failed")
    assert "steps.sessions.outcome == 'failure'" in red["if"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for n in names:
        assert f"| `{n}` |" in readme, n


def test_a_platform_that_shows_the_runner_a_challenge_page_is_blocked_not_rejected_and_the_session_is_asked_once_only(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    blocked = {"ok": False, "status": 0, "html": "", "error": {"code": "PLATFORM_BLOCKED", "message": "x.com still refused after 1 attempt(s) (a bot-check or challenge page was shown)"}}
    worker = Worker(lambda item: blocked)
    row = check("x", settings, ledger, worker, now="2026-11-12T10:00:00Z")
    assert row["state"] == SL.BLOCKED and "bot-check or challenge page to this runner, so the session itself could not be judged" in row["reason"] and "not a bad session" in row["reason"]
    assert row["proved_on"] == NOW and SL.exit_code([row]) == 0 and "BLOCKED" in SL.ORDER                                       # a block learns nothing about the session: the proof stays and the run is not red
    assert worker.jobs[0]["retry"] == {"attempts": 1, "backoff_seconds": 0} and len(worker.jobs) == 1                              # a challenge page is never asked for again with the same session
    with_note = dict(blocked, browser_note="no browser is installed here, so the page was read over plain HTTP", browser_error="Executable doesn't exist")
    assert "; and the browser could not be used here (Executable doesn't exist)." in check("x", settings, ledger, Worker(lambda item: with_note))["reason"] + "."
    nothing = {"ok": False, "status": 503, "html": "", "error": {"code": "UPSTREAM_BROKEN", "message": "x.com answered 503"}}
    assert check("x", settings, ledger, Worker(lambda item: nothing))["state"] == SL.CANNOT_CHECK                              # only a bot-check is a block


def test_the_days_left_say_less_than_a_day_instead_of_zero_days(settings, ledger):
    rows = [{"platform": "reddit", "label": "Reddit", "state": SL.UNCONFIRMED, "reason": "r", "expires_on": "2026-11-13", "days_left": 0, "proved_on": ""},
            {"platform": "x", "label": "X (Twitter)", "state": SL.ACCEPTED, "reason": "r", "expires_on": "2027-11-12", "days_left": 364, "proved_on": ""},
            {"platform": "tiktok", "label": "TikTok", "state": SL.ACCEPTED, "reason": "r", "expires_on": "2026-11-14", "days_left": 1, "proved_on": ""}]
    lines = SL.format_report(rows).splitlines()
    assert "expires 2026-11-13 (less than a day left)" in lines[1] and "0 day(s)" not in "\n".join(lines)
    assert "expires 2027-11-12 (364 day(s) left)" in lines[2] and "expires 2026-11-14 (1 day(s) left)" in lines[3]
    assert lines[-2].strip() == "2 ACCEPTED, 1 UNCONFIRMED"


def test_every_workflow_that_installs_scrapling_s_browser_does_it_through_patchright_which_is_the_library_its_stealth_fetcher_runs_on():
    import re
    for name in ("sessions.yml", "acceptance.yml", "observatory.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        scrapling_lines = [ln for ln in text.splitlines() if "scrapling-env/bin/python" in ln and " -m " in ln and "install" in ln]
        assert scrapling_lines and all("-m patchright install --with-deps chromium" in ln for ln in scrapling_lines), name
        assert not [ln for ln in text.splitlines() if "scrapling-env" in ln and "-m playwright install" in ln], name
    worker = (ROOT / "contentintel" / "observatory" / "scrapling_worker.py").read_text(encoding="utf-8")
    assert "from scrapling.fetchers import StealthyFetcher" in worker
    pin = (ROOT / "requirements-scrapling.txt").read_text(encoding="utf-8")
    assert re.search(r"^scrapling\[fetchers\]==0\.5$", pin, re.M)                                                              # the version whose stealth fetcher imports patchright: a new one is checked before it is adopted


# ---- Update 52: what each page showed, the visible-text rule, the last resort for X, and discovery ----------------------------------------------------

def page_with(platform, **over):
    base = {"ok": False, "status": 200, "final_url": S.PLATFORMS[platform]["login_url"] + "?next=%2F&token=SECRETQUERYVALUE#frag", "title": "Log in",
            "html": '<html><head><title> Log in  </title></head><body><form><input type="password"></form>' + "x " * 120 + "</body></html>",
            "text": "Log in to continue. " + "word " * 80, "fetched_with": "browser", "cookie_names_back": ["csrftoken", "mid"],
            "error": {"code": "UPSTREAM_BROKEN", "message": "https://x.example/ shows only a login page"}}
    return {**base, **over}


def test_a_platform_that_was_really_checked_shows_what_its_page_showed_and_never_a_secret_or_a_query(settings, ledger):
    wall = page_with("instagram")
    row = check("instagram", settings, ledger, Worker(lambda item: wall))
    ev = row["evidence"]
    assert row["state"] == SL.REJECTED and ev["fetched_with"] == "browser" and ev["status"] == 200 and ev["title"] == "Log in" and ev["landed"] == "https://www.instagram.com/accounts/login/"
    assert ev["password_field"] is True and ev["login_word_in_address"] == "login" and ev["cookies_back"] == ["csrftoken", "mid"] and ev["cookies_sent"] == ["csrftoken", "sessionid"]
    assert ev["logged_in_found"] == [] and len(ev["logged_in_missing"]) == 4 and len(ev["text_starts"]) <= 240 and ev["text_starts"].startswith("Log in to continue.")
    lines = SL.evidence_lines(row)
    assert lines[0] == "      page: read with the browser; HTTP 200; landed on https://www.instagram.com/accounts/login/; title 'Log in'"
    assert lines[1] == "      cookies sent (names): csrftoken, sessionid; the platform sent back (names): csrftoken, mid"
    assert lines[2].startswith("      logged-in markers found: none of 4 (") and "password field on the page: yes; login or challenge word in the address: login" in lines[2]
    assert lines[3].startswith("      visible text starts: 'Log in to continue.") and lines[4] == "      the worker said: UPSTREAM_BROKEN: https://x.example/ shows only a login page"
    text = "\n".join(lines) + json.dumps(row)
    assert "SECRETQUERYVALUE" not in text and "frag" not in ev["landed"] and "?" not in ev["landed"] and VALUE not in text and secret("instagram") not in text          # no query, no fragment, no cookie value
    good = check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    one = SL.evidence_lines(good)
    assert len(one) == 1 and one[0].startswith("      page: read with the browser; HTTP 200; landed on https://x.com/home; title '") or one[0].startswith("      page: read with the browser; HTTP 200; landed on https://x.com/home; no title")
    assert "logged-in markers found: " in one[0] and "visible text" not in one[0] and "cookies sent" not in one[0]                                          # an ACCEPTED platform gets one line
    assert SL.evidence_lines({"state": SL.NOT_SET_UP}) == []                                                                                              # nothing was loaded: nothing to show


def test_the_report_prints_the_evidence_under_each_platform_that_was_checked_and_not_under_the_offline_list(settings, ledger):
    worker = Worker(lambda item: page_with("instagram") if platform_of(item) == "instagram" else logged_in_page("x"))
    rows = SL.check_all(settings, "owner@example.com", sys.executable, environ=environ("instagram", "x"), runner=worker, now=NOW, ledger=ledger)
    live = SL.format_report(rows).splitlines()
    at = next(i for i, ln in enumerate(live) if ln.strip().startswith("Instagram"))
    assert live[at + 1].startswith("      page: read with the browser") and live[at + 3].startswith("      logged-in markers found: none of")
    offline = SL.format_report(SL.check_all(settings, "", "", environ=environ("x"), now=NOW, ledger=ledger, offline=True), offline=True)
    assert "      page:" not in offline
    assert "If a session fails, a read falls back to discovery (the search layer, no login): not available in this run" in SL.format_report(rows, discovery=SL.discovery_status({}))


def test_the_logged_out_wording_counts_only_in_the_visible_text_not_in_the_pages_translations():
    html = '<html><title>TikTok</title><script>{"i18n":{"login":"Log in to TikTok"}}</script><div data-e2e="profile-icon">x</div>' + "filler " * 60 + "</html>"
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", html, 200)[0] is False                                    # no visible text given: the old rule, the whole page
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", html, 200, text="For You Following Upload Messages") == (True, "logged in")
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", html, 200, text="Log in to TikTok  Manage your account") == (False, "the page shows the logged-out state")
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", html, 200, text="  LOG IN   to   tiktok ")[0] is False                     # case and spacing do not hide it
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", html.replace('data-e2e="profile-icon"', "x"), 200, text="For You")[0] is False  # no logged-in marker at all is still not logged in
    ev = S.page_evidence("tiktok", "https://user:pw@www.tiktok.com/login?token=SECRET#frag", html, 200, "Log in to TikTok  Manage")
    assert ev["logged_out_in_text"] == ["log in to tiktok"] and ev["logged_out_only_in_code"] == [] and ev["landed"] == "https://www.tiktok.com/login" and "pw" not in ev["landed"]
    ev = S.page_evidence("tiktok", "https://www.tiktok.com/", html, 200, "For You")
    assert ev["logged_out_in_text"] == [] and ev["logged_out_only_in_code"] == ["log in to tiktok"] and ev["logged_in_found"] == ['data-e2e="profile-icon"'] and ev["login_word_in_address"] == ""


def test_the_worker_is_asked_for_the_visible_text_and_a_logged_in_page_with_wording_only_in_its_code_is_accepted(settings, ledger):
    page = dict(logged_in_page("tiktok"), html=logged_in_page("tiktok")["html"] + ' {"i18n":"Log in to TikTok"}', text="For You Following Upload")
    assert check("tiktok", settings, ledger, Worker(lambda item: page))["state"] == SL.ACCEPTED
    wall = dict(page, text="Log in to TikTok Use phone / email / username")
    assert check("tiktok", settings, ledger, Worker(lambda item: wall))["state"] == SL.REJECTED


# ---- the last resort for X ---------------------------------------------------------------------------------------------------------------------------

BLOCKED_X = {"ok": False, "status": 0, "html": "", "fetched_with": "browser", "error": {"code": "PLATFORM_BLOCKED", "message": "x.com showed a challenge or bot-check page"}}


def tw_python(tmp_path):
    path = tmp_path / "twscrape-python"
    path.write_text("#!/bin/sh\n")
    return str(path)


class TwRunner:
    """A stand-in for running the checker: records the command and the environment it was given, and answers with the given standard output."""

    def __init__(self, answer, code=0):
        self.answer, self.code, self.calls = answer, code, []

    def __call__(self, argv, env=None, **kw):
        self.calls.append((list(argv), dict(env or {}), kw))
        return subprocess.CompletedProcess(argv, self.code, self.answer, "log line on stderr")


def with_tw(worker, tw, tmp_path, **more):
    def run(argv, env=None, **kw):
        return tw(argv, env=env, **kw) if str(argv[0]) == tw_python(tmp_path) else worker(argv, env=env, **kw)
    return run, {**environ("x"), "TWSCRAPE_PYTHON": tw_python(tmp_path), "ANTHROPIC_API_KEY": "sk-ant-NOT-FOR-IT", **more}


def x_row(settings, ledger, tmp_path, answer, **kw):
    tw = TwRunner(answer, **kw)
    runner, env = with_tw(Worker(lambda item: BLOCKED_X), tw, tmp_path)
    row = SL.check_platform("x", settings, "owner@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)
    return row, tw


def test_when_x_shows_a_challenge_its_own_profile_interface_is_asked_with_the_stored_cookies_alone_and_a_good_answer_is_accepted(settings, ledger, tmp_path):
    row, tw = x_row(settings, ledger, tmp_path, json.dumps({"state": "accepted", "detail": "the profile of account id 123456789 was read through X's own interface with the stored cookies"}) + "\n")
    assert row["state"] == SL.ACCEPTED and row["via"] == "twscrape" and "so the browser read of x.com is not proved" in row["reason"] and "checked through twscrape because x.com's web page showed the runner a challenge" in row["reason"]
    argv, env, kw = tw.calls[0]
    assert argv == [tw_python(tmp_path), str(SL.TWSCRAPE_SCRIPT)] and SL.TWSCRAPE_SCRIPT.name == "x_twscrape_check.py" and kw["timeout"] == 150
    assert sorted(env) == ["DO_NOT_TRACK", "HOME", "PATH", "PYTHONDONTWRITEBYTECODE", "TWS_TELEMETRY", "X_SESSION_COOKIES"] and env["TWS_TELEMETRY"] == "0" and env["DO_NOT_TRACK"] == "1"           # one session's cookies, telemetry off, nothing else of ours
    assert json.loads(env["X_SESSION_COOKIES"]) == {n: VALUE + n for n in S.PLATFORMS["x"]["required"]} and "ANTHROPIC_API_KEY" not in env
    assert ledger.proved_via("x") == "twscrape" and ledger.proved_on("x") == NOW
    assert not ledger.proved("x", NOW) and ledger.proved("x", NOW, via="twscrape")                                              # a different route's proof is not proof for the browser read
    assert "last proved 2026-11-11 (through twscrape, not the browser)" in SL.format_report([row])
    assert SL.exit_code([row]) == 0


def test_a_rejection_from_x_voids_the_proof_and_turns_the_run_red_while_anything_that_judges_nothing_keeps_the_block(settings, ledger, tmp_path):
    reasons = {"rejected": "X did not accept the two cookies (error 32, could not authenticate you): the session has expired or was ended"}
    row, _ = x_row(settings, ledger, tmp_path, json.dumps({"state": "rejected", "detail": reasons["rejected"]}))
    assert row["state"] == SL.REJECTED and "error 32" in row["reason"] and "(checked through twscrape" in row["reason"] and row["proved_on"] == "" and SL.exit_code([row]) == 1
    for answer in (json.dumps({"state": "unreachable", "detail": "NoAccountError: No account available for queue UserByRestId"}), "not json at all", "", json.dumps({"state": "weird", "detail": "x"})):
        row, _ = x_row(settings, ledger, tmp_path, answer)
        assert row["state"] == SL.BLOCKED and "not a bad session" in row["reason"] and "The last-resort twscrape check could not judge it either:" in row["reason"] and SL.exit_code([row]) == 0
    row, _ = x_row(settings, ledger, tmp_path, "", code=3)
    assert "gave no answer (exit 3)" in row["reason"] and row["state"] == SL.BLOCKED
    class Dies(TwRunner):
        def __call__(self, argv, env=None, **kw):
            raise subprocess.TimeoutExpired(argv, 150)
    runner, env = with_tw(Worker(lambda item: BLOCKED_X), Dies(""), tmp_path)
    row = SL.check_platform("x", settings, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)
    assert row["state"] == SL.BLOCKED and "could not be run (TimeoutExpired)" in row["reason"]
    row = SL.check_platform("x", settings, "o@example.com", sys.executable, environ=environ("x"), runner=Worker(lambda item: BLOCKED_X), now=NOW, ledger=ledger)
    assert row["state"] == SL.BLOCKED and "the twscrape environment is not installed here (TWSCRAPE_PYTHON), so X's profile interface was not asked" in row["reason"]      # nothing is installed or run when it is not there


def test_only_x_gets_the_last_resort_and_only_when_the_browser_was_blocked(settings, ledger, tmp_path):
    tw = TwRunner(json.dumps({"state": "accepted", "detail": "ok"}))
    runner, env = with_tw(Worker(lambda item: dict(BLOCKED_X)), tw, tmp_path)
    env = {**env, **environ("instagram")}
    row = SL.check_platform("instagram", settings, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)
    assert row["state"] == SL.BLOCKED and tw.calls == [] and "twscrape" not in row["reason"]                                    # another platform is never sent to it
    runner, env = with_tw(Worker(lambda item: login_wall("x")), tw, tmp_path)
    assert SL.check_platform("x", settings, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)["state"] == SL.REJECTED and tw.calls == []       # a page that was loaded and said logged out is not second-guessed
    runner, env = with_tw(Worker(lambda item: logged_in_page("x")), tw, tmp_path)
    assert SL.check_platform("x", settings, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)["via"] == "browser" and tw.calls == []
    sec = settings["services"]["stored_sessions"]
    off = {**settings, "services": {**settings["services"], "stored_sessions": {**sec, "channels": {**sec["channels"], "x": False}}}}
    runner, env = with_tw(Worker(lambda item: dict(BLOCKED_X)), tw, tmp_path)
    assert SL.check_platform("x", off, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)["state"] == SL.OFF and tw.calls == []


# ---- the program that asks X (it runs in its own environment; here a stand-in for twscrape) ---------------------------------------------------------

from contentintel import x_twscrape_check as XT        # noqa: E402

AUTH, CT0, TWID = "AUTHTOKENVALUE0123456789", "CTZEROVALUE0123456789", "u%3D1234567890"
JAR = {"auth_token": AUTH, "ct0": CT0, "twid": TWID, "kdt": "ignored-cookie-value"}


class FakePool:
    def __init__(self, error_msg=None, active=True, fail_add=False):
        self.added, self.error_msg, self.active, self.fail_add = [], error_msg, active, fail_add

    async def add_account_cookies(self, name, header):
        if self.fail_add:
            raise RuntimeError("cannot add " + header)
        self.added.append((name, header))

    async def get_all(self):
        return [type("Account", (), {"error_msg": self.error_msg, "active": self.active})()]


class FakeApi:
    def __init__(self, user=None, pool=None, raises=None, slow=False):
        self.user, self.pool, self.raises, self.slow, self.asked = user, pool or FakePool(), raises, slow, []

    async def user_by_id(self, uid):
        self.asked.append(uid)
        if self.slow:
            import asyncio
            await asyncio.sleep(5)
        if self.raises:
            raise self.raises
        return self.user


def run_check(jar, api, timeout=60):
    import asyncio
    return asyncio.run(XT.check(jar, api_factory=lambda path: api, timeout=timeout))


def test_the_x_program_reads_one_profile_with_the_two_cookies_and_calls_a_returned_profile_accepted():
    api = FakeApi(user=object())
    got = run_check(JAR, api)
    assert got == {"state": "accepted", "detail": "the profile of account id 1234567890 was read through X's own interface with the stored cookies"}
    assert api.asked == [1234567890] and api.pool.added == [("session-check", f"auth_token={AUTH}; ct0={CT0}; twid={TWID}")]          # one profile; only the cookies it needs
    assert "ignored-cookie-value" not in json.dumps(api.pool.added)


def test_the_x_program_reports_what_x_said_about_the_account_and_never_guesses():
    cases = [("(32) Could not authenticate you", True, "rejected", "error 32"), ("(326) Authorization: Denied by access control: To protect our users ... this account is temporarily locked", True, "rejected", "error 326"),
             ("(88) Rate limit exceeded", True, "rejected", "error 88"), (None, False, "rejected", "answered 403")]
    for msg, active, state, word in cases:
        got = run_check(JAR, FakeApi(pool=FakePool(msg, active)))
        assert got["state"] == state and word in got["detail"], msg
    nothing = run_check(JAR, FakeApi(pool=FakePool(None, True)))
    assert nothing["state"] == "unreachable" and "a bot-check, a block or a network problem" in nothing["detail"]                 # no profile and no word from X: nothing is judged
    assert run_check(JAR, FakeApi(slow=True), timeout=0.05) == {"state": "unreachable", "detail": "the profile read timed out"}
    boom = run_check(JAR, FakeApi(raises=RuntimeError(f"connection broke while sending {AUTH} and {CT0}")))
    assert boom["state"] == "unreachable" and AUTH not in boom["detail"] and CT0 not in boom["detail"] and "RuntimeError: connection broke while sending *** and ***" == boom["detail"]
    fail = run_check(JAR, FakeApi(pool=FakePool(fail_add=True)))
    assert fail["state"] == "unreachable" and AUTH not in fail["detail"]


def test_the_x_program_needs_the_cookies_and_the_profile_id_and_says_so_without_asking_x_anything():
    api = FakeApi(user=object())
    for jar, word in (({"ct0": CT0, "twid": TWID}, "auth_token"), ({"auth_token": AUTH, "twid": TWID}, "ct0"), ({"auth_token": AUTH, "ct0": CT0}, "twid"), ({}, "auth_token or ct0")):
        got = run_check(jar, api)
        assert got["state"] == "unreachable" and word in got["detail"]
    assert api.asked == [] and api.pool.added == []
    assert [XT.user_id_from({"twid": v}) for v in ("u%3D1234567890", "u=1234567890", '"u=1234567890"', "1234567890", "u%3D12", "", "garbage")] == ["1234567890", "1234567890", "1234567890", "1234567890", "", "", ""]
    assert XT.explain(None, None) is None and XT.explain("", True) is None and XT.explain("(404) not found", True) is None


def test_the_x_program_prints_one_json_line_switches_telemetry_off_before_twscrape_loads_and_never_prints_a_cookie_value():
    import io
    out = io.StringIO()
    assert XT.main({"X_SESSION_COOKIES": json.dumps(JAR)}, out=out, api_factory=lambda path: FakeApi(user=object())) == 0
    assert json.loads(out.getvalue()) == {"state": "accepted", "detail": "the profile of account id 1234567890 was read through X's own interface with the stored cookies"} and out.getvalue().count("\n") == 1
    for bad in ("", "not json", "[1, 2]", "null"):
        out = io.StringIO()
        XT.main({"X_SESSION_COOKIES": bad}, out=out)
        got = json.loads(out.getvalue())
        assert got["state"] == "unreachable" and ("not handed over as an object" in got["detail"] or "no auth_token or ct0" in got["detail"])
    assert not [v for v in (AUTH, CT0) if v in out.getvalue()]
    source = Path(XT.__file__).read_text(encoding="utf-8")
    assert source.index('os.environ["TWS_TELEMETRY"] = "0"') < source.index("from twscrape import API") and 'os.environ["DO_NOT_TRACK"] = "1"' in source
    assert not [w for w in ("api.search", "api.tweet", "user_tweets", "tweet_details", "followers", "following", "retweeters") if w in source]            # it reads one profile and calls no search or timeline interface
    pin = (ROOT / "requirements-twscrape.txt").read_text(encoding="utf-8").split()
    assert pin == ["twscrape==0.20.1"]


@pytest.mark.skipif(not __import__("os").environ.get("TWSCRAPE_PYTHON"), reason="needs TWSCRAPE_PYTHON: an environment with twscrape installed")
def test_the_real_twscrape_library_runs_the_program_to_the_point_of_asking_x_and_reports_what_happened_in_one_json_line():
    env = {"X_SESSION_COOKIES": json.dumps(JAR), "PATH": __import__("os").environ.get("PATH", ""), "HOME": "/tmp"}
    done = subprocess.run([__import__("os").environ["TWSCRAPE_PYTHON"], str(SL.TWSCRAPE_SCRIPT)], env=env, capture_output=True, text=True, timeout=180)
    last = json.loads([ln for ln in done.stdout.splitlines() if ln.startswith("{")][-1])
    assert last["state"] in ("accepted", "rejected", "unreachable") and AUTH not in done.stdout and CT0 not in done.stdout and AUTH not in last["detail"]


# ---- discovery: the fallback when neither the plain reader nor the session can read the page --------------------------------------------------------

class FakeSearch:
    def __init__(self, results=None, raises=None):
        self.results, self.raises, self.queries = results or [], raises, []

    def search(self, query, *, kind="web", num=10, **kw):
        self.queries.append((query, kind, num))
        if self.raises:
            raise self.raises
        return self.results


def result(rank, title, url, snippet):
    from contentintel.providers import Result
    return Result(rank, title, url, snippet)


def test_when_the_page_and_the_session_cannot_be_read_discovery_answers_with_search_snippets_and_says_what_they_are(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    search = FakeSearch([result(1, "Some account (@someaccount) / X", "https://x.com/someaccount", "Posts about overalls"), result(2, "A post", "https://x.com/someaccount/status/1", "A short post"),
                         result(3, "", "https://example.com/empty", "")])
    got = read(settings, ledger, Worker(page_for(WALL, WALL)), providers=[("exa", search)])
    assert got.route == "discovery" and not got.skipped and [t[:2] for t in got.trail][:2] == [("primary", K.NEED_LOGIN), ("session", K.NEED_LOGIN)]
    assert [(r["title"], r["route"], r["provider"]) for r in got.rows] == [("Some account (@someaccount) / X", "discovery", "exa"), ("A post", "discovery", "exa")] and got.rows[0]["text"] == "Posts about overalls"
    assert search.queries == [("x.com someaccount", "web", 5)]                                                                  # one search, about the address, five results at most
    unproved = read(settings, SL.SessionLedger(tmp_ledger_path(ledger)), Worker(page_for(WALL, WALL)), providers=[("serper_dev", FakeSearch([result(1, "T", "https://x.com/someaccount", "s")]))])
    assert unproved.route == "discovery" and [t[:2] for t in unproved.trail][:2] == [("primary", K.NEED_LOGIN), ("session", "off")]          # a session that was never proved is skipped, and discovery still answers


def tmp_ledger_path(ledger):
    return ledger.path.with_name("empty_sessions_health.json")


def test_a_failing_search_ends_in_an_honest_skip_with_the_true_reason_and_a_search_is_made_only_once(settings, ledger):
    from contentintel import providers as P
    for exc, code in ((P.AuthError("Exa rejected the API key (HTTP 401)"), K.NEED_SETUP), (P.QuotaError("Exa is out of credits (HTTP 402)"), K.RATE_LIMITED), (P.ProviderError("Exa: HTTP 500"), K.UPSTREAM_BROKEN)):
        search = FakeSearch(raises=exc)
        got = read(settings, ledger, Worker(page_for(WALL, WALL)), providers=[("exa", search)])
        assert got.skipped and got.trail[-1][:2] == ("discovery", code) and len(search.queries) == 1 and "discovery:" in got.reason
    empty = FakeSearch([])
    got = read(settings, ledger, Worker(page_for(WALL, WALL)), providers=[("exa", empty)])
    assert not got.skipped and got.route == "" and len(empty.queries) == 1                                                      # a real, empty answer
    primary = Worker(page_for(PAGE, PAGE))
    search = FakeSearch([result(1, "T", "https://x.com/a", "s")])
    assert read(settings, ledger, primary, providers=[("exa", search)]).route == "primary" and search.queries == []             # discovery is never asked when the page was read


def test_the_discovery_status_names_the_provider_that_would_be_asked_and_says_when_none_can():
    assert SL.discovery_status({}) == "not available in this run: no search key (EXA_API_KEY, SERPER_API_KEY or TAVILY_API_KEY) is passed to it"
    assert SL.discovery_status({"SERPER_API_KEY": "k"}) == "available here, through serper_dev"
    assert SL.discovery_status({"TAVILY_API_KEY": "k", "EXA_API_KEY": "k", "SERPER_API_KEY": "k"}) == "available here, through serper_dev (then tavily, exa)"
    assert [n for n, _ in SL.discovery_providers({"EXA_API_KEY": "k", "SERPER_API_KEY": "k"})] == ["serper_dev", "exa"] and SL.SEARCH_ORDER[:3] == ("serper_dev", "tavily", "serpapi")      # the providers that return snippets are asked first: Exa's search here returns titles and links only
    assert [SL._query_for(u) for u in ("https://www.instagram.com/some_account/?hl=en#x", "https://x.com/someaccount", "https://www.reddit.com/r/overalls-fans/")] == ["instagram.com some account", "x.com someaccount", "reddit.com r overalls fans"]


def test_the_command_says_when_it_fell_back_to_discovery_and_prints_the_discovery_line_in_the_report(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(SL, "discovery_rows", lambda url, environ, providers=None: [{"url": "https://x.com/a", "final_url": "https://x.com/a", "title": "A title", "text": "A snippet", "chars": 9, "route": "discovery", "provider": "exa"}])
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 0 and "The page itself could not be read, so this is discovery (the search layer, exa, no login): titles and snippets about the address, not the page." in out and "- A title" in out and "A snippet" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "list")
    assert "If a session fails, a read falls back to discovery (the search layer, no login): not available in this run" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "list", EXA_API_KEY="k")
    assert "available here, through exa" in out


def test_the_workflows_pass_the_search_keys_to_the_read_and_install_twscrape_only_when_an_x_session_is_stored():
    wf = ROOT / ".github" / "workflows"
    sess = yaml.safe_load((wf / "sessions.yml").read_text(encoding="utf-8"))["jobs"]["sessions"]["steps"]
    run = next(s for s in sess if s.get("name") == "Stored login sessions")["env"]
    assert all(run[n] == "${{ secrets." + n + " }}" for n in ("SERPER_API_KEY", "TAVILY_API_KEY", "EXA_API_KEY"))
    install = next(s for s in sess if str(s.get("name", "")).startswith("Install the isolated twscrape environment"))
    assert install["if"] == "${{ inputs.what == 'check' }}" and install["env"] == {"X_SESSION_B64": "${{ secrets.X_SESSION_B64 }}"} and 'if [ -n "$X_SESSION_B64" ]; then' in install["run"]
    assert 'pip" install -q -r requirements-twscrape.txt' in install["run"] and 'TWSCRAPE_PYTHON=$RUNNER_TEMP/twscrape-env/bin/python" >> "$GITHUB_ENV"' in install["run"]
    acc = yaml.safe_load((wf / "acceptance.yml").read_text(encoding="utf-8"))["jobs"]["acceptance"]["steps"]
    step = next(s for s in acc if str(s.get("name", "")).startswith("Stored login sessions"))["run"]
    assert 'if [ -n "$X_SESSION_B64" ]; then' in step and "install -q -r requirements-twscrape.txt" in step and 'export TWSCRAPE_PYTHON=' in step
    assert step.index("twscrape-env") < step.index("observatory sessions --all --what check")


# ---- Update 53: a read the worker did not complete is never judged; a bot-check is a block; the evidence is honest about visible text ----------------

def test_a_page_the_worker_failed_to_read_cleanly_is_not_judged_and_never_called_a_rejection(settings, ledger):
    check("instagram", settings, ledger, Worker(lambda item: logged_in_page("instagram")))
    broken = dict(logged_in_page("instagram"), ok=False, text="", error={"code": "UPSTREAM_BROKEN", "message": "ValueError: dictionary update sequence element #0 has length 8; 2 is required"})
    broken.pop("text")
    row = check("instagram", settings, ledger, Worker(lambda item: broken), now="2026-11-12T10:00:00Z")
    assert row["state"] == SL.CANNOT_CHECK and "could not read the page cleanly (UPSTREAM_BROKEN: ValueError: dictionary update sequence element #0 has length 8; 2 is required)" in row["reason"]
    assert "nothing was judged; this is not the platform's answer" in row["reason"] and SL.exit_code([row]) == 0 and row["proved_on"] == NOW          # the earlier proof stays: nothing was learned
    assert row["evidence"]["html_chars"] > 0 and not any(ln.startswith("      the worker said:") for ln in SL.evidence_lines(row))      # the evidence is still shown, and the worker's words are said once: the verdict already carries them
    assert any(ln.startswith("      the worker said: UPSTREAM_BROKEN: ValueError") for ln in SL.evidence_lines({**row, "reason": "something else"}))     # and shown on their own when the verdict does not
    for message in ("x.com answered 500", "too many redirects, or one without a destination"):
        assert check("instagram", settings, ledger, Worker(lambda item: dict(broken, error={"code": "UPSTREAM_BROKEN", "message": message})))["state"] == SL.CANNOT_CHECK
    wall = dict(login_wall("instagram"), status=200)
    assert check("instagram", settings, ledger, Worker(lambda item: wall))["state"] == SL.REJECTED                                           # a login wall IS an answer: judged
    forbidden = dict(logged_in_page("instagram"), ok=False, status=403, html="<html>Forbidden " + "x " * 120 + "</html>", error={"code": "UPSTREAM_BROKEN", "message": "www.instagram.com answered 403"})
    assert check("instagram", settings, ledger, Worker(lambda item: forbidden))["state"] == SL.REJECTED                                      # so is a plain 401 or 403


def test_a_cloudflare_style_bot_check_is_a_block_even_when_the_worker_called_it_something_else_and_x_then_gets_the_last_resort(settings, ledger, tmp_path):
    page = {"ok": False, "status": 403, "final_url": "https://x.com/home", "title": "Just a moment...", "fetched_with": "browser", "text": "Verify you are human",
            "html": "<html><head><title>Just a moment...</title></head><body>" + "challenge-platform " * 30 + "</body></html>", "error": {"code": "UPSTREAM_BROKEN", "message": "ValueError: boom"}}
    tw = TwRunner(json.dumps({"state": "accepted", "detail": "the profile of account id 1 was read"}))
    runner, env = with_tw(Worker(lambda item: page), tw, tmp_path)
    row = SL.check_platform("x", settings, "o@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)
    assert row["state"] == SL.ACCEPTED and row["via"] == "twscrape" and len(tw.calls) == 1
    other = {**environ("instagram")}
    assert check("instagram", settings, ledger, Worker(lambda item: dict(page, final_url="https://www.instagram.com/")), env=other)["state"] == SL.BLOCKED
    for status, title, html in ((200, "Just a moment...", "x"), (403, "Forbidden", "<html>nothing special</html>"), (404, "Just a moment...", "x"), (0, "Just a moment...", "x")):
        assert SL.looks_like_challenge(status, html, title) is False, (status, title)
    for status in (401, 403, 429, 503):
        assert SL.looks_like_challenge(status, "<html>Attention Required! | Cloudflare</html>", "") and SL.looks_like_challenge(status, "", "Just a moment...")
    assert SL.looks_like_challenge(403, "<div id='cf-chl-widget'></div>", "") and SL.looks_like_challenge(403, "please enable JavaScript and cookies to continue", "")


def test_the_evidence_never_calls_wording_in_the_pages_code_visible_text_and_says_so_when_there_is_no_visible_text(settings, ledger):
    html = '<html><title>TikTok</title><script>{"i18n":"Log in to TikTok"}</script>' + "filler " * 60 + "</html>"
    no_text = {"ok": True, "status": 200, "final_url": "https://www.tiktok.com/", "html": html, "fetched_with": "browser", "text": ""}
    row = check("tiktok", settings, ledger, Worker(lambda item: no_text))
    ev = row["evidence"]
    assert ev["visible_text_available"] is False and ev["logged_out_in_text"] == [] and ev["logged_out_only_in_code"] == ["log in to tiktok"]
    lines = SL.evidence_lines(row)
    assert "no visible text was available, so the logged-out wording was not judged; in the page's code (not counted): log in to tiktok" in lines[2] and "logged-out wording in the visible text" not in lines[2]
    with_text = dict(no_text, text="Log in to TikTok  Use phone / email / username")
    row = check("tiktok", settings, ledger, Worker(lambda item: with_text))
    ev = row["evidence"]
    assert row["state"] == SL.REJECTED and ev["visible_text_available"] is True and ev["logged_out_in_text"] == ["log in to tiktok"] and ev["logged_out_only_in_code"] == []
    assert "logged-out wording in the visible text: log in to tiktok" in SL.evidence_lines(row)[2] and any(ln.startswith("      visible text starts: 'Log in to TikTok") for ln in SL.evidence_lines(row))


def test_tiktoks_logged_in_markers_do_not_include_a_word_that_is_also_on_its_logged_out_pages():
    assert "upload" not in S.PLATFORMS["tiktok"]["logged_in"] and S.PLATFORMS["tiktok"]["logged_in"] == ('"islogin":true', 'data-e2e="profile-icon"')
    page = '<html><title>TikTok</title><body><a href="/upload">Upload</a>' + "word " * 80 + "</body></html>"
    assert S.check_logged_in("tiktok", "https://www.tiktok.com/", page, 200, text="Upload For You Following")[0] is False      # the Upload button alone proves nothing


# ---- Update 54: Reddit, the page shape, compare, and twscrape's own words --------------------------------------------------------------------------------

REDDIT_PAGE = {"ok": True, "status": 200, "final_url": "https://www.reddit.com/settings/", "title": "Reddit - The heart of the internet", "fetched_with": "browser",
               "html": "<html><body><shreddit-app>" + "x " * 150 + "</shreddit-app></body></html>", "text": "Skip to main content Open inbox Expand user menu Open profile menu # Settings Account Profile Privacy"}


def test_reddit_is_accepted_on_the_words_its_logged_in_page_shows_and_the_evidence_names_them(settings, ledger):
    row = check("reddit", settings, ledger, Worker(lambda item: REDDIT_PAGE))
    assert row["state"] == SL.ACCEPTED and row["proved_on"] == NOW
    line = SL.evidence_lines(row)[0]
    assert "logged-in words in the visible text: expand user menu, open profile menu" in line and row["evidence"]["logged_in_text_found"] == ["expand user menu", "open profile menu"]
    wall = dict(REDDIT_PAGE, text="Skip to main content Log In Sign Up")
    row = check("reddit", settings, ledger, Worker(lambda item: wall))
    assert row["state"] == SL.UNCONFIRMED                                                                            # no logged-in words, and no logged-out wording either
    assert check("reddit", settings, ledger, Worker(lambda item: dict(REDDIT_PAGE, text="Log in to Reddit to continue " * 5)))["state"] == SL.REJECTED      # real logged-out wording is a refusal
    lines = SL.evidence_lines(row)
    assert "logged-in words in the visible text: none of 2 (expand user menu, open profile menu)" in lines[2]


def test_a_page_with_no_visible_text_is_described_by_its_shape_so_a_script_shell_can_be_told_from_an_empty_page(settings, ledger):
    shell = {"ok": True, "status": 200, "final_url": "https://www.instagram.com/", "title": "Instagram", "fetched_with": "browser", "text": "",
             "html": '<html><head><title>Instagram</title></head><body><div id="react-root"></div><noscript>JavaScript is required.</noscript>' + "<script>var x=1;</script>" * 8 + "</body></html>" + " " * 200}
    row = check("instagram", settings, ledger, Worker(lambda item: shell))
    assert row["state"] == SL.UNCONFIRMED
    lines = SL.evidence_lines(row)
    shape = next(ln for ln in lines if ln.startswith("      page code:"))
    assert shape == f"      page code: {row['evidence']['html_chars']} characters, 8 script tags, element ids: react-root; the no-script note says: 'JavaScript is required.'"
    worker = Worker(lambda item: shell)
    check("instagram", settings, ledger, worker)
    assert worker.jobs[0]["items"][0]["advanced"]["network_idle"] is True                                              # Instagram's page is waited for until it has finished loading
    with_text = dict(shell, text="Home Search Explore")
    assert not [ln for ln in SL.evidence_lines(check("instagram", settings, ledger, Worker(lambda item: with_text))) if ln.startswith("      page code:")]       # with visible text, no shape line
    other = Worker(lambda item: logged_in_page("facebook"))
    check("facebook", settings, ledger, other)
    assert "network_idle" not in other.jobs[0]["items"][0]["advanced"]                                                  # only the platform that needs it waits


def pages_for(public, session):
    def answer(item):
        return session if item["advanced"].get("cookies_env") else public
    return answer


RICH = {"ok": True, "status": 200, "url": URL, "final_url": URL + "?x=1#y", "title": "Some account", "text": "profile posts " + " ".join(f"public{i}" for i in range(30))}
RICHER = {"ok": True, "status": 200, "url": URL, "final_url": URL, "title": "Some account", "text": "profile posts " + " ".join(f"public{i}" for i in range(30)) + " " + " ".join(f"private{i}" for i in range(80))}


def compare(settings, ledger, worker, **kw):
    return SL.compare_page(kw.pop("platform", "x"), kw.pop("url", URL), settings, "o@example.com", sys.executable, environ=kw.pop("env", environ("x")), runner=worker, now=NOW, ledger=ledger)


def test_compare_reads_the_same_page_with_and_without_the_login_and_says_what_the_session_adds(settings, ledger):
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    worker = Worker(pages_for(RICH, RICHER))
    got = compare(settings, ledger, worker)
    assert len(worker.jobs) == 2 and "cookies_env" not in worker.jobs[0]["items"][0]["advanced"] and worker.jobs[1]["items"][0]["advanced"]["cookies_env"] == "SESSION_COOKIES_X"
    assert got["public"]["ok"] and got["public"]["landed"] == URL and got["session"]["used"] is True and got["session"]["chars"] > got["public"]["chars"]
    assert got["verdict"].startswith("the session adds content: ") and "80 words the public read did not show" in got["verdict"]
    same = compare(settings, ledger, Worker(pages_for(RICH, RICH)))
    assert same["verdict"] == f"the session adds little or nothing here: {RICH['text'].__len__()} characters against {RICH['text'].__len__()} in public, 0 words not in the public read"
    gone = {"ok": False, "status": 403, "url": URL, "error": {"code": "PLATFORM_BLOCKED", "message": "x.com still refused after 1 attempt(s)"}}
    assert compare(settings, ledger, Worker(pages_for(RICH, gone)))["verdict"] == "the public read works and the session read failed (PLATFORM_BLOCKED: x.com still refused after 1 attempt(s)): the session adds nothing here"
    assert compare(settings, ledger, Worker(pages_for(gone, RICHER)))["verdict"].startswith("only the session read works: the public read failed (PLATFORM_BLOCKED:")
    both = compare(settings, ledger, Worker(pages_for(gone, gone)))["verdict"]
    assert both.startswith("neither read works (public: PLATFORM_BLOCKED:") and "session: PLATFORM_BLOCKED:" in both


def test_compare_never_uses_a_session_that_was_not_proved_or_is_switched_off_and_never_sends_it_to_another_site(settings, ledger):
    worker = Worker(pages_for(RICH, RICHER))
    got = compare(settings, ledger, worker)
    assert got["session"]["used"] is False and "no live proof yet for x: run the sessions check first" in got["session"]["reason"] and len(worker.jobs) == 1
    assert got["verdict"].startswith("only the public read was made: no live proof yet for x")
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    sec = settings["services"]["stored_sessions"]
    off = {**settings, "services": {**settings["services"], "stored_sessions": {**sec, "channels": {**sec["channels"], "x": False}}}}
    worker = Worker(pages_for(RICH, RICHER))
    got = SL.compare_page("x", URL, off, "o@example.com", sys.executable, environ=environ("x"), runner=worker, now=NOW, ledger=ledger)
    assert got["session"]["used"] is False and "services.stored_sessions.channels.x" in got["session"]["reason"] and len(worker.jobs) == 1
    worker = Worker(pages_for(RICH, RICHER))
    for url in ("https://evil.example/x.com", "https://x.com.evil.example/home"):
        with pytest.raises(K.Failure) as seen:
            compare(settings, ledger, worker, url=url)
        assert seen.value.code == K.BAD_INPUT and "never sent to another site" in str(seen.value)
    with pytest.raises(K.Failure):
        compare(settings, ledger, worker, platform="myspace")
    assert worker.jobs == []
    broken = SL.compare_page("x", URL, settings, "o@example.com", "", environ=environ("x"), runner=worker, now=NOW, ledger=ledger)
    assert broken["public"]["ok"] is False and "Scrapling environment is not set up" in broken["public"]["error"]


def test_the_compare_command_prints_both_reads_and_the_verdict_and_asks_for_a_platform_and_an_address(tmp_path, monkeypatch, capsys):
    canned = {"public": {"ok": True, "chars": 120, "landed": URL, "title": "T", "starts": "public words"}, "session": {"used": True, "ok": True, "chars": 900, "landed": URL, "title": "T2", "starts": "more words"},
              "verdict": "the session adds content: 780 more characters and 60 words the public read did not show"}
    monkeypatch.setattr(SL, "compare_page", lambda *a, **k: canned)
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "compare", "--key", "x", "--url", URL)
    assert code == 0 and "  without a login: read 120 characters; landed on https://x.com/someaccount; title 'T'" in out and "through the stored session: read 900 characters" in out
    assert "verdict: the session adds content: 780 more characters" in out
    monkeypatch.setattr(SL, "compare_page", lambda *a, **k: {"public": {"ok": False, "error": "PLATFORM_BLOCKED: refused"}, "session": {"used": False, "reason": "no live proof yet for x"}, "verdict": "v"})
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "compare", "--key", "x", "--url", URL)
    assert "without a login: not read: PLATFORM_BLOCKED: refused" in out and "through the stored session: not used: no live proof yet for x" in out
    for argv in (["--what", "compare"], ["--what", "compare", "--key", "x"], ["--what", "compare", "--url", URL]):
        code, out = run_cli(tmp_path, monkeypatch, capsys, *argv)
        assert code == 1 and "compare needs one platform (--key) and the address (--url)" in out


def test_twscrape_s_own_warnings_explain_a_failure_and_a_known_one_is_judged(settings):
    logs = ["ConnectError; username=session-check; queue=UserByRestId; backend=httpx; proxy=False; cooling account for 60s", f"x {AUTH} y"]
    import asyncio
    got = asyncio.run(XT.check(JAR, api_factory=lambda path: FakeApi(pool=FakePool(None, True)), logs=logs))
    assert got["state"] == "unreachable" and "twscrape logged: ConnectError; username=session-check" in got["detail"] and AUTH not in got["detail"] and "x *** y" in got["detail"]
    assert len(got["detail"]) <= 600
    said = asyncio.run(XT.check(JAR, api_factory=lambda path: FakeApi(pool=FakePool(None, True)), logs=["(32) Could not authenticate you; username=session-check"]))
    assert said["state"] == "rejected" and "error 32" in said["detail"]
    locked = asyncio.run(XT.check(JAR, api_factory=lambda path: FakeApi(pool=FakePool(None, True)), logs=["(326) Authorization: Denied by access control: account locked"]))
    assert locked["state"] == "rejected" and "error 326" in locked["detail"]
    quiet = asyncio.run(XT.check(JAR, api_factory=lambda path: FakeApi(pool=FakePool(None, True)), logs=[]))
    assert "twscrape logged" not in quiet["detail"]
    source = Path(XT.__file__).read_text(encoding="utf-8")
    assert "logger.add(lambda message: logs.append" in source and 'level="WARNING"' in source


def test_the_compare_option_is_offered_by_the_sessions_workflow_and_a_long_twscrape_answer_is_kept_whole(settings, ledger, tmp_path):
    long_detail = "NoAccountError: " + "word " * 200
    row, _ = x_row(settings, ledger, tmp_path, json.dumps({"state": "unreachable", "detail": long_detail[:590]}))
    assert long_detail[:200] in row["reason"] and len(row["twscrape"]["detail"]) == 590                                 # up to 600 characters of twscrape's answer survive


# ---- Update 55: junk is not content, the wait is for reads, a refused visit is a block, and errors are in plain words --------------------------------

SHELL = {"ok": True, "status": 200, "url": "https://www.instagram.com/swoveralls/", "final_url": "https://www.instagram.com/swoveralls/", "title": "Instagram",
         "text": "InstagramDown chevron icon\nInstagram\n![](data:image/png;base64," + "iVBORw0KGgoAAAANSUhEUgAAAKAAAACg" * 400 + ")"}


def test_text_is_cleaned_of_image_data_and_judged_readable_only_when_it_has_enough_real_words():
    junk = "InstagramDown chevron icon Instagram ![](data:image/png;base64," + "A" * 5000 + ")"
    assert SL.clean_text(junk) == "InstagramDown chevron icon Instagram ![]([image])" and SL.clean_text("x" * 250 + " y") == "[data] y" and SL.clean_text(None) == ""
    assert SL.readable(SL.clean_text(junk)) is False and SL.readable("") is False and SL.readable("word " * 10) is False and SL.readable("a" * 100) is False       # too few words, or no words
    tiktok = "# Swoveralls ## swoveralls ### 405Following 73.3KFollowers 1.8MLikes ## Sweatpants + Overalls = Swoveralls FALL LIMITED EDITION PRINT DROP NOW LIVE linktr.ee/swoveralls Log in Log in"
    assert len(tiktok) > 80 and SL.readable(tiktok) is True                                                              # a short real profile counts
    assert SL.readable("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu") is False         # twelve words, but too few characters
    few_but_long = "abcdefghijklmnopqrstuvwxy " * 5                                                            # 130 characters, only five words
    assert len(few_but_long) > 80 and SL.readable(few_but_long) is False and SL.readable(few_but_long * 3) is True      # enough characters is not enough: it needs enough real words
    assert SL.readable("Drag the puzzle piece into place Audio") is False and SL.readable("word " * 20) is True and SL.readable(("12 34 " * 40)) is False   # a puzzle page and a page of numbers do not


def test_error_text_is_given_in_plain_words_with_the_original_kept():
    raw = "Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://www.linkedin.com/feed/\nCall log:\n  - navigating to x"
    plain = SL.humanise_error("UPSTREAM_BROKEN", raw, "linkedin")
    assert plain.startswith("the platform answered the browser with an error status instead of a page, which is its own refusal of an automated visit (LinkedIn does this with status 999) (UPSTREAM_BROKEN: Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE")
    assert "\n" not in plain and SL.humanise_error("UPSTREAM_BROKEN", "Page.goto: Timeout 30000ms exceeded.").startswith("the page did not finish loading in time (UPSTREAM_BROKEN: ")
    assert SL.humanise_error("X", "net::ERR_CONNECTION_RESET at https://x").startswith("a network error stopped the page from loading (X: ")
    assert SL.humanise_error("UPSTREAM_BROKEN", "something else entirely") == "UPSTREAM_BROKEN: something else entirely" and len(SL.humanise_error("C", "w " * 500)) <= 300
    assert str(SL._failure_from({"error": {"code": "UPSTREAM_BROKEN", "message": raw}})).startswith("the platform answered the browser with an error status instead of a page")      # a failed read says it in plain words too
    wall = "https://www.instagram.com/ shows only a login page"
    failure = SL._failure_from({"error": {"code": "UPSTREAM_BROKEN", "message": wall}})
    assert failure.code == K.NEED_LOGIN and str(failure) == wall                                                       # a login wall keeps its own wording and code


def test_a_read_that_returns_only_a_script_shell_moves_on_to_discovery_and_no_image_data_is_ever_returned(settings, ledger):
    search = FakeSearch([result(1, "Swoveralls (@swoveralls) - Instagram", "https://www.instagram.com/swoveralls/", "Sweatpants + Overalls = Swoveralls")])
    got = read(settings, ledger, Worker(lambda item: SHELL), platform="instagram", url="https://www.instagram.com/swoveralls/", env=environ("instagram"), providers=[("serper_dev", search)])
    assert got.route == "discovery" and [t[:2] for t in got.trail][:2] == [("primary", K.UPSTREAM_BROKEN), ("session", "off")]
    assert "no readable text" in got.reason or any("no readable text" in str(t) for t in got.trail)
    assert got.rows[0]["provider"] == "serper_dev" and "base64" not in json.dumps(got.rows) and search.queries == [("instagram.com swoveralls", "web", 5)]
    good = dict(SHELL, text="Swoveralls 405 Following 73K Followers a profile with real words in it that a reader can use " * 3)
    page = read(settings, ledger, Worker(lambda item: good), platform="instagram", url="https://www.instagram.com/swoveralls/", env=environ("instagram"))
    assert page.route == "primary" and "[image]" not in page.rows[0]["text"] and page.rows[0]["chars"] > 200
    with_image = dict(good, text=good["text"] + " ![](data:image/png;base64," + "B" * 600 + ")")
    cleaned = read(settings, ledger, Worker(lambda item: with_image), platform="instagram", url="https://www.instagram.com/swoveralls/", env=environ("instagram"))
    assert "[image]" in cleaned.rows[0]["text"] and "BBBBBB" not in cleaned.rows[0]["text"]


def test_compare_says_neither_read_works_for_pages_with_no_readable_text_and_a_puzzle_page_is_a_failed_session_read(settings, ledger):
    check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    profile = {"ok": True, "status": 200, "url": "https://www.tiktok.com/@swoveralls", "final_url": "https://www.tiktok.com/@swoveralls", "title": "TikTok - Make Your Day",
               "text": "# Swoveralls ## swoveralls ### 405Following 73.3KFollowers 1.8MLikes ## Sweatpants + Overalls = Swoveralls FALL LIMITED EDITION PRINT DROP NOW LIVE Log in"}
    puzzle = dict(profile, text="Drag the puzzle piece into place Audio")
    got = compare(settings, ledger, Worker(pages_for(profile, puzzle)), platform="tiktok", url="https://www.tiktok.com/@swoveralls", env=environ("tiktok"))
    assert got["public"]["ok"] and got["session"]["ok"] is False and "no readable text (38 characters" in got["session"]["error"]
    assert got["public"]["quality"] == "real text" and got["session"]["quality"] == "challenge page" and "a bot-check or puzzle page, not content" in got["session"]["error"]
    assert got["verdict"].startswith("the public read works and the session read failed (UPSTREAM_BROKEN: the page came back with no readable text (38 characters") and "the session adds nothing here" in got["verdict"]
    empty = dict(profile, text="", title="Swoveralls")
    both = compare(settings, ledger, Worker(pages_for(empty, empty)), platform="tiktok", url="https://www.tiktok.com/@swoveralls", env=environ("tiktok"))
    assert both["verdict"].startswith("neither read works (public: UPSTREAM_BROKEN: the page came back with no readable text (0 characters") and both["public"]["ok"] is False
    junk = compare(settings, ledger, Worker(pages_for(SHELL, SHELL)), platform="tiktok", url="https://www.tiktok.com/@swoveralls", env=environ("tiktok"))
    assert "base64" not in json.dumps({k: v for k, v in junk["public"].items() if k != "words"}) and junk["public"]["chars"] < 200 and junk["public"]["ok"] is False


def test_a_platform_that_answers_the_browser_with_an_error_status_is_a_block_in_plain_words_and_a_compare_explains_it(settings, ledger):
    refusal = {"ok": False, "status": 0, "html": "", "fetched_with": "browser", "error": {"code": "UPSTREAM_BROKEN",
               "message": "Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://www.linkedin.com/feed/\nCall log:\n  - navigating to \"https://www.linkedin.com/feed/\", waiting until \"load\""}}
    check("linkedin", settings, ledger, Worker(lambda item: logged_in_page("linkedin")))
    row = check("linkedin", settings, ledger, Worker(lambda item: refusal), env=environ("linkedin"), now="2026-11-14T10:00:00Z")
    assert row["state"] == SL.BLOCKED and row["proved_on"] == NOW and SL.exit_code([row]) == 0                              # a block learns nothing: the proof stays, the run is not red
    assert row["reason"].startswith("LinkedIn: the platform answered the browser with an error status instead of a page, which is its own refusal of an automated visit (LinkedIn does this with status 999) (UPSTREAM_BROKEN: Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://www.linkedin.com/feed/)")
    assert "Call log" not in row["reason"] and row["reason"].count("error status instead of a page") == 1
    assert "so the session itself could not be judged" in row["reason"] and "not a bad session" in row["reason"] and "\n" not in row["reason"]
    page = {"ok": True, "status": 200, "url": "https://www.linkedin.com/company/swoveralls", "final_url": "https://www.linkedin.com/company/swoveralls", "title": "Swoveralls | LinkedIn",
            "text": "Skip to main content LinkedIn Top Content People Learning Jobs Games Join now Sign in Swoveralls Retail Creating the world comfiest products using sustainable resources"}
    got = compare(settings, ledger, Worker(pages_for(page, refusal)), platform="linkedin", url="https://www.linkedin.com/company/swoveralls", env=environ("linkedin"), now="2026-11-13T10:00:00Z")
    assert got["session"]["error"].startswith("the platform answered the browser with an error status instead of a page") and "\n" not in got["session"]["error"]
    unrelated = dict(refusal, error={"code": "UPSTREAM_BROKEN", "message": "ValueError: something broke inside"})
    assert check("linkedin", settings, ledger, Worker(lambda item: unrelated), env=environ("linkedin"))["state"] == SL.CANNOT_CHECK                  # an unrelated error is still not judged


def test_only_a_read_waits_for_the_page_to_draw_itself_and_only_where_the_platform_needs_it(settings, ledger):
    for platform, check_wait, read_wait in (("instagram", 8000, 8000), ("facebook", None, 6000), ("tiktok", None, 3000), ("x", None, None), ("reddit", None, None), ("linkedin", None, None)):
        worker = Worker(lambda item, p=platform: logged_in_page(p))
        SL.check_platform(platform, settings, "o@example.com", sys.executable, environ=environ(platform), runner=worker, now=NOW, ledger=ledger)
        assert worker.jobs[0]["items"][0]["advanced"].get("wait") == check_wait, platform
        reader = Worker(lambda item, p=platform: {"ok": True, "status": 200, "final_url": S.PLATFORMS[p]["check_url"], "title": "T", "text": "real words " * 30})
        SL._read_once(platform, S.PLATFORMS[platform]["check_url"], settings, "o@example.com", sys.executable, environ(platform), reader, False)
        assert reader.jobs[0]["items"][0]["advanced"].get("wait") == read_wait, platform
        assert "cookies_env" not in reader.jobs[0]["items"][0]["advanced"]
    check("instagram", settings, ledger, Worker(lambda item: logged_in_page("instagram")))
    for platform, wait in (("instagram", 8000), ("facebook", 6000)):
        if platform == "facebook":
            check("facebook", settings, ledger, Worker(lambda item: logged_in_page("facebook")))
        worker = Worker(lambda item, p=platform: dict(WALL, final_url=S.PLATFORMS[p]["check_url"]))
        SL.read_page(platform, S.PLATFORMS[platform]["check_url"], settings, "o@example.com", sys.executable, environ=environ(platform), runner=worker, now=NOW, ledger=ledger, providers=[])
        assert [j["items"][0]["advanced"].get("wait") for j in worker.jobs] == [wait, wait] and "cookies_env" not in worker.jobs[0]["items"][0]["advanced"] and "cookies_env" in worker.jobs[1]["items"][0]["advanced"]      # the plain read and the session read both wait


def test_a_cut_page_is_said_to_be_cut_and_a_twscrape_403_says_the_runner_is_blocked_on_both_routes(settings, ledger, tmp_path):
    shell = {"ok": True, "status": 200, "final_url": "https://www.instagram.com/", "title": "Instagram", "fetched_with": "browser", "text": "", "html_truncated": True,
             "html": '<html><body><div id="splash-screen"></div>' + "<script>x</script>" * 46 + "</body></html>"}
    row = check("instagram", settings, ledger, Worker(lambda item: shell))
    line = next(ln for ln in SL.evidence_lines(row) if ln.startswith("      page code:"))
    assert "characters (cut at the limit: the rest was not searched), 46 script tags, element ids: splash-screen" in line
    whole = dict(shell, html_truncated=False)
    assert "(cut at the limit" not in next(ln for ln in SL.evidence_lines(check("instagram", settings, ledger, Worker(lambda item: whole))) if ln.startswith("      page code:"))
    x403 = json.dumps({"state": "unreachable", "detail": "NoAccountError: No account available for queue UserByRestId; twscrape logged: Unknown error. Account timeouted for 15 minutes. Err: HttpStatusError 403; username=session-check"})
    row, _ = x_row(settings, ledger, tmp_path, x403)
    assert row["state"] == SL.BLOCKED and "X has answered 403 to this runner's address on both routes (its web page and its profile interface) and has also accepted it (the check of 14 Nov 2026 reached x.com/home logged in), so it is intermittent: when it blocks, its session cannot be proved from GitHub's servers and only a different network address would change that" in row["reason"]
    other, _ = x_row(settings, ledger, tmp_path, json.dumps({"state": "unreachable", "detail": "the profile read timed out"}))
    assert "on both routes" not in other["reason"]


# ---- Update 56: the whole reason and the evidence are stored, reads and compares are kept, and the content is judged -----------------------------------

LONG_X = json.dumps({"state": "unreachable", "detail": "NoAccountError: No account available for queue UserByRestId; twscrape logged: Unknown error. Account timeouted for 15 minutes. Create issue please: https://github.com/vladkens/twscrape/issues If it mistake, you can unlock accounts with `twscrape reset_locks`. Err: HttpStatusError 403; username=session-check; queue=UserByRestId; backend=httpx; proxy=False"})


X_CHALLENGE = dict(BLOCKED_X, status=403, final_url="https://x.com/home", title="Just a moment...", text="Performing security verification This website uses a security service to protect against bots",
                   html="<html><head><title>Just a moment...</title></head><body>" + "challenge-platform " * 20 + "</body></html>", error={"code": "PLATFORM_BLOCKED", "message": "x.com still refused after 1 attempt(s)"})


def test_the_stored_verdict_keeps_the_whole_reason_and_the_evidence_and_never_the_pages_words(settings, ledger, tmp_path):
    runner, env = with_tw(Worker(lambda item: X_CHALLENGE), TwRunner(LONG_X), tmp_path)
    row = SL.check_platform("x", settings, "owner@example.com", sys.executable, environ=env, runner=runner, now=NOW, ledger=ledger)
    assert len(row["reason"]) > 300
    kept = ledger.data["x"]
    assert kept["reason"] == " ".join(row["reason"].split()) and "HttpStatusError 403" in kept["reason"] and "Account timeouted for 15 minutes" in kept["reason"]       # the real run's reason, not its first 300 characters
    assert kept["state"] == SL.BLOCKED and kept["expires_on"] == row["expires_on"] and kept["days_left"] == row["days_left"] and kept["twscrape"]["state"] == "unreachable" and "HttpStatusError 403" in kept["twscrape"]["detail"]
    ev = kept["evidence"]
    assert ev["status"] == 403 and ev["title"] == "Just a moment..." and ev["landed"] == "https://x.com/home" and ev["fetched_with"] == "browser" and ev["html_chars"] > 0 and ev["text_chars"] >= 0
    assert ev["logged_in_missing"] and ev["logged_in_found"] == [] and ev["cookies_sent"] == sorted(ev["cookies_sent"]) and "auth_token" in ev["cookies_sent"] and "scripts" in ev and "visible_text_available" in ev
    assert "text_starts" not in ev and set(ev) <= set(SL.EVIDENCE_KEEP)
    ledger.save()
    on_disk = (tmp_path / "sessions_health.json").read_text(encoding="utf-8")
    assert VALUE not in on_disk and "COOKIEVALUE" not in on_disk and json.loads(on_disk)["x"]["evidence"]["status"] == 403
    reloaded = SL.SessionLedger(tmp_path / "sessions_health.json")
    assert reloaded.data["x"] == kept


def test_a_later_verdict_without_evidence_does_not_keep_the_old_evidence_or_twscrape_answer(settings, ledger, tmp_path):
    x_row(settings, ledger, tmp_path, LONG_X)
    assert ledger.data["x"]["evidence"] and ledger.data["x"]["twscrape"]
    row = check("x", settings, ledger, Worker(lambda item: logged_in_page("x")), env={}, now="2026-11-14T10:00:00Z")
    assert row["state"] == SL.NOT_SET_UP and ledger.data["x"]["evidence"] == {} and "twscrape" not in ledger.data["x"] and ledger.data["x"]["checked_at"] == "2026-11-14T10:00:00Z"
    row = check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    kept = ledger.data["tiktok"]
    assert kept["state"] == SL.ACCEPTED and kept["evidence"]["logged_in_found"] and kept["evidence"]["landed"] == "https://www.tiktok.com/" and "twscrape" not in kept and kept["expires_on"] == row["expires_on"]
    assert SL.compact_evidence(None) == {} and SL.compact_evidence("nope") == {} and SL.compact_evidence({"title": "t" * 500, "text_starts": "secret words", "unknown": 1})["title"] == "t" * 200
    assert "text_starts" not in SL.compact_evidence({"text_starts": "words"}) and "unknown" not in SL.compact_evidence({"unknown": 1})
    ledger.record("x", SL.BLOCKED, "word \n " * 400, NOW)
    assert len(ledger.data["x"]["reason"]) == SL.REASON_LIMIT == 1500 and "\n" not in ledger.data["x"]["reason"]


def test_the_content_judge_looks_at_what_came_back_not_how_much():
    assert SL.judge_content("# Swoveralls ## swoveralls ### 405Following 73.3KFollowers 1.8MLikes ## Sweatpants + Overalls = Swoveralls FALL LIMITED EDITION PRINT DROP NOW LIVE Log in")[0] == "real text"
    assert SL.judge_content("Drag the puzzle piece into place Audio") == ("challenge page", "a bot-check or puzzle page, not content")
    assert SL.judge_content("Performing security verification This website uses a security service to protect against malicious bots")[0] == "challenge page"
    assert SL.judge_content("Verify you are human " + "real words about a long product page that goes on " * 30)[0] == "real text"                # a long page that mentions a captcha is still content
    junk = "InstagramDown chevron icon\nInstagram\n![](data:image/png;base64," + "iVBORw0KGgoAAAANSUhEUgAAAKAAAACg" * 700 + ")"
    assert len(junk) > 20000 and SL.judge_content(junk) == ("script shell", "a script shell, an icon or an image")                          # twenty thousand characters of image data
    assert SL.judge_content("Home Search Explore") == ("too little", "too little to be a page") and SL.judge_content("") == ("empty", "no text came back") and SL.judge_content(None)[0] == "empty"
    quality, detail = SL.judge_content("word " * 3000)
    assert quality == "real text" and detail == "14999 characters, 3000 words"
    row = SL._rows_from({"url": "u", "final_url": "u", "title": "T", "text": "real words " * 40}, "primary")[0]
    assert row["quality"] == "real text" and row["route"] == "primary"
    with pytest.raises(K.Failure) as seen:
        SL._rows_from({"text": junk}, "primary")
    assert seen.value.code == K.UPSTREAM_BROKEN and "no readable text (" in str(seen.value) and "a script shell, an icon or an image" in str(seen.value) and "base64" not in str(seen.value)
    with pytest.raises(K.Failure) as seen:
        SL._rows_from({"text": "Drag the puzzle piece into place Audio"}, "session")
    assert "a bot-check or puzzle page, not content" in str(seen.value) and SL._rows_from({"text": ""}, "primary") == [] and SL._rows_from({"text": "   "}, "primary") == []


def chain_result(route, rows=(), trail=(), skipped=False, reason=""):
    return SC.ChainResult("x page", route=route, rows=list(rows), trail=list(trail), skipped=skipped, reason=reason)


def test_a_read_is_stored_with_its_route_quality_and_trail_and_the_words_of_a_logged_in_read_are_not(tmp_path):
    row = {"url": "u", "final_url": "https://www.tiktok.com/@swoveralls?lang=en#top", "title": "TikTok", "text": "profile words " * 30, "chars": 420, "route": "primary", "quality": "real text"}
    got = SL.read_entry("tiktok", "https://www.tiktok.com/@swoveralls?lang=en&token=SECRETTOKEN", chain_result("primary", [row], [("primary", "ok", "")]))
    assert got["url"] == "https://www.tiktok.com/@swoveralls" and "SECRETTOKEN" not in json.dumps(got) and got["landed"] == "https://www.tiktok.com/@swoveralls" and got["route"] == "primary"
    assert got["quality"] == "real text" and got["chars"] == 420 and got["starts"] == ("profile words " * 30).strip()[:200] and got["trail"] == [["primary", "ok", ""]] and got["skipped"] is False
    private = SL.read_entry("tiktok", URL, chain_result("session", [dict(row, route="session")], [("primary", "UPSTREAM_BROKEN", "no readable text"), ("session", "ok", "")]))
    assert private["route"] == "session" and private["starts"] == "" and private["chars"] == 420 and private["trail"][0] == ["primary", "UPSTREAM_BROKEN", "no readable text"]
    snippets = SL.read_entry("instagram", URL, chain_result("discovery", [{"title": "Swoveralls - Instagram", "final_url": "https://www.instagram.com/swoveralls/", "text": "Sweatpants + Overalls", "chars": 21, "route": "discovery"}]))
    assert snippets["quality"] == "snippets about the address, not the page" and snippets["starts"] == "Sweatpants + Overalls" and snippets["route"] == "discovery"
    none = SL.read_entry("x", URL, chain_result("", [], [("primary", "PLATFORM_BLOCKED", "x" * 400)], skipped=True, reason="no route could run " * 30))
    assert none["route"] == "none" and none["skipped"] is True and none["chars"] == 0 and none["starts"] == "" and len(none["reason"]) == 300 and len(none["trail"][0][2]) == 200


def test_a_compare_is_stored_with_both_reads_and_the_verdict_and_only_the_public_words(tmp_path):
    public = {"ok": True, "chars": 184, "quality": "real text", "title": "TikTok", "landed": "https://www.tiktok.com/@swoveralls", "starts": "# Swoveralls 405 Following 73.3K Followers " * 10, "error": "", "words": {"a"}}
    session = {"used": True, "ok": False, "chars": 38, "quality": "challenge page", "title": "TikTok", "landed": "https://www.tiktok.com/@swoveralls", "starts": "Drag the puzzle piece into place Audio", "error": "UPSTREAM_BROKEN: no readable text (38 characters", "words": set()}
    got = SL.compare_entry("tiktok", "https://www.tiktok.com/@swoveralls?x=1", {"public": public, "session": session, "verdict": "the public read works and the session read failed"})
    assert got["kind"] == "compare" and got["url"] == "https://www.tiktok.com/@swoveralls" and got["verdict"] == "the public read works and the session read failed"
    assert got["public"]["starts"] == public["starts"][:200] and got["public"]["quality"] == "real text" and "words" not in got["public"]
    assert got["session"] == {"used": True, "ok": False, "chars": 38, "quality": "challenge page", "title": "TikTok", "landed": "https://www.tiktok.com/@swoveralls", "error": "UPSTREAM_BROKEN: no readable text (38 characters"}
    assert "Drag the puzzle" not in json.dumps(got["session"])                                                         # a logged-in read's words are never stored
    off = SL.compare_entry("x", URL, {"public": dict(public, ok=False, error="PLATFORM_BLOCKED: refused"), "session": {"used": False, "reason": "no live proof yet for x"}, "verdict": "v"})
    assert off["session"] == {"used": False, "reason": "no live proof yet for x"} and off["public"]["ok"] is False and off["public"]["error"] == "PLATFORM_BLOCKED: refused"


def test_the_read_log_keeps_the_latest_200_in_order_survives_a_bad_file_and_round_trips(tmp_path):
    path = tmp_path / "data" / "_shared" / "sessions_reads.json"
    log = SL.ReadLog(path)
    for i in range(205):
        log.add({"kind": "read", "n": i}, f"2026-11-13T10:{i % 60:02d}:00Z")
    assert len(log.items) == SL.MAX_READS == 200 and log.items[0]["n"] == 5 and log.items[-1]["n"] == 204 and log.items[-1]["at"] == "2026-11-13T10:24:00Z"
    log.save()
    again = SL.ReadLog(path)
    assert again.items == log.items
    again.add({"kind": "compare", "n": 205}, NOW)
    assert len(again.items) == 200 and again.items[0]["n"] == 6 and again.items[-1]["kind"] == "compare"
    path.write_text("not json", encoding="utf-8")
    assert SL.ReadLog(path).items == []
    path.write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert SL.ReadLog(path).items == []
    path.write_text(json.dumps([{"n": 1}, "junk", 3, {"n": 2}]), encoding="utf-8")
    assert [i["n"] for i in SL.ReadLog(path).items] == [1, 2]


def test_the_commands_store_every_read_and_compare_and_a_read_that_pulled_nothing_real_is_not_green(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONTENTINTEL_DATA_DIR", str(tmp_path / "data"))
    store = tmp_path / "data" / "_shared" / "sessions_reads.json"
    row = {"url": URL, "final_url": URL, "title": "Some account", "text": "profile posts " * 40, "chars": 560, "route": "primary", "quality": "real text"}
    monkeypatch.setattr(SL, "read_page", lambda *a, **k: chain_result("primary", [row], [("primary", "ok", "")]))
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 0 and "560 characters read through the primary route" in out and "content quality: real text (" in out and "words)" in out
    saved = json.loads(store.read_text(encoding="utf-8"))
    assert len(saved) == 1 and saved[0]["kind"] == "read" and saved[0]["route"] == "primary" and saved[0]["quality"] == "real text" and saved[0]["platform"] == "x" and saved[0]["at"]
    monkeypatch.setattr(SL, "read_page", lambda *a, **k: chain_result("discovery", [{"title": "T", "url": "https://x.com/u", "final_url": "https://x.com/u", "text": "snippet words", "chars": 13, "route": "discovery", "provider": "serper_dev"}], [("primary", "UPSTREAM_BROKEN", "no readable text")]))
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 0 and "content quality: snippets about the address, not the page" in out and "this is discovery" in out and len(json.loads(store.read_text(encoding="utf-8"))) == 2
    monkeypatch.setattr(SL, "read_page", lambda *a, **k: chain_result("", [], [("primary", "UPSTREAM_BROKEN", "the page came back with no readable text (20000 characters: a script shell, an icon or an image)"), ("session", "off", "no live proof"), ("discovery", "empty", "")], skipped=False, reason=""))
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 1 and "nothing real was read: every route answered with no usable text" in out and "primary: UPSTREAM_BROKEN" in out and "content quality" not in out
    last = json.loads(store.read_text(encoding="utf-8"))
    assert len(last) == 3 and last[-1]["route"] == "none" and last[-1]["quality"] == "" and last[-1]["trail"][0][0] == "primary"
    canned = {"public": {"ok": True, "chars": 120, "landed": URL, "title": "T", "starts": "public words", "quality": "real text", "error": ""}, "session": {"used": False, "reason": "no live proof yet for x"}, "verdict": "only the public read was made"}
    monkeypatch.setattr(SL, "compare_page", lambda *a, **k: canned)
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "compare", "--key", "x", "--url", URL)
    stored = json.loads(store.read_text(encoding="utf-8"))
    assert code == 0 and len(stored) == 4 and stored[-1]["kind"] == "compare" and stored[-1]["verdict"] == "only the public read was made" and stored[-1]["public"]["starts"] == "public words"
    monkeypatch.setattr(SL.ReadLog, "save", lambda self: (_ for _ in ()).throw(OSError("disk full")))
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "compare", "--key", "x", "--url", URL)
    assert code == 0 and "note: the read could not be stored (OSError); it is in this log only" in out


def test_the_sessions_workflow_saves_the_reads_and_compares_as_well_as_the_checks():
    text = (ROOT / ".github" / "workflows" / "sessions.yml").read_text(encoding="utf-8")
    step = text[text.index("- name: Save what was found"):text.index("- name: Update the Google Sheets")]                 # the save step only: the Sheets step after it has the same condition
    assert "if: ${{ always() && (inputs.what == 'check' || inputs.what == 'read' || inputs.what == 'compare') }}" in step
    assert "for f in data/_shared/sessions_health.json data/_shared/sessions_reads.json; do" in step and 'if [ -f "$f" ]; then git add -f "$f"' in step and "never a secret value" in step


# ---- Update 56: a page with no sign either way is not a refusal --------------------------------------------------------------------------------------

TIKTOK_GLITCH = {"ok": True, "status": 200, "final_url": "https://www.tiktok.com/", "title": "TikTok - Make Your Day", "fetched_with": "browser", "text": "We're having trouble playing this video. Please refresh and try again.",
                 "html": '<html><head><title>TikTok - Make Your Day</title></head><body>{"i18n":"Log in to TikTok"}' + "<script>x</script>" * 30 + "</body></html>"}


def test_a_half_drawn_or_error_page_is_unconfirmed_and_keeps_the_proof_instead_of_turning_the_run_red(settings, ledger):
    check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    assert ledger.proved("tiktok", NOW)
    row = check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now="2026-11-13T12:00:00Z")
    assert row["state"] == SL.UNCONFIRMED and SL.exit_code([row]) == 0 and ledger.proved("tiktok", "2026-11-13T12:00:00Z") and row["proved_on"] == NOW           # the earlier proof is not voided by one glitch
    assert "no sign of being logged in or logged out" in row["reason"] and "not counted as a refusal" in row["reason"] and "(this is check 1)" in row["reason"] and "3 such checks in a row" in row["reason"]
    assert row["evidence"]["logged_out_only_in_code"] == ["log in to tiktok"] and row["evidence"]["logged_out_in_text"] == []                                        # wording only in the code is not a refusal
    assert ledger.data["tiktok"]["unconfirmed_streak"] == 1 and ledger.data["tiktok"]["state"] == "UNCONFIRMED"


def test_three_checks_in_a_row_with_no_sign_either_way_count_as_a_refusal_and_a_good_check_starts_the_count_again(settings, ledger):
    check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    states = [check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now=f"2026-11-13T1{i}:00:00Z")["state"] for i in range(2)]
    assert states == [SL.UNCONFIRMED, SL.UNCONFIRMED] and ledger.data["tiktok"]["unconfirmed_streak"] == 2 and ledger.proved("tiktok", "2026-11-13T12:00:00Z")
    row = check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now="2026-11-13T13:00:00Z")
    assert row["state"] == SL.REJECTED and "no sign of being logged in was found on 3 checks in a row" in row["reason"] and SL.exit_code([row]) == 1 and not ledger.proved("tiktok", "2026-11-13T13:00:00Z")
    assert ledger.data["tiktok"]["unconfirmed_streak"] == 0                                                          # a refusal ends the streak
    again = check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now="2026-11-14T10:00:00Z")
    assert again["state"] == SL.REJECTED and "still no sign of being logged in" in again["reason"] and "earlier refusal stands" in again["reason"]                 # the refusal STAYS (Sessions #39 said REJECTED, then Acceptance #19 ran the same check and restarted the count at UNCONFIRMED 1 of 3)
    assert check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now="2026-11-14T11:00:00Z")["state"] == SL.REJECTED and ledger.data["tiktok"]["unconfirmed_streak"] == 0
    assert check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")), now="2026-11-14T12:00:00Z")["state"] == SL.ACCEPTED               # only a clear logged-in page lifts it
    assert ledger.data["tiktok"]["unconfirmed_streak"] == 0
    assert check("tiktok", settings, ledger, Worker(lambda item: TIKTOK_GLITCH), now="2026-11-14T13:00:00Z")["state"] == SL.UNCONFIRMED               # and then the count begins again
    assert ledger.data["tiktok"]["unconfirmed_streak"] == 1


def test_real_signs_of_being_logged_out_are_still_a_refusal_at_once(settings, ledger):
    wording = dict(TIKTOK_GLITCH, text="Log in to TikTok  Use phone / email / username")
    assert check("tiktok", settings, ledger, Worker(lambda item: wording))["state"] == SL.REJECTED
    on_login = dict(TIKTOK_GLITCH, final_url="https://www.tiktok.com/login", text="Welcome back " * 10)
    assert check("tiktok", settings, ledger, Worker(lambda item: on_login))["state"] == SL.REJECTED
    on_password_page = dict(TIKTOK_GLITCH, text="Welcome back " * 10, html=TIKTOK_GLITCH["html"] + '<input type="password">')
    assert check("tiktok", settings, ledger, Worker(lambda item: on_password_page))["state"] == SL.UNCONFIRMED       # a password field is reported in the evidence, not by itself a refusal (Reddit's settings page has one)
    check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    empty = dict(TIKTOK_GLITCH, html="<html></html>", text="")
    assert check("tiktok", settings, ledger, Worker(lambda item: empty))["state"] == SL.UNCONFIRMED                  # an empty page says nothing either way
    check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")))
    forbidden = dict(TIKTOK_GLITCH, status=403, html="<html>Forbidden " + "x " * 120 + "</html>", ok=False, error={"code": "UPSTREAM_BROKEN", "message": "www.tiktok.com answered 403"})
    assert check("tiktok", settings, ledger, Worker(lambda item: forbidden))["state"] == SL.REJECTED
    assert ledger.data["tiktok"]["unconfirmed_streak"] == 0


def test_the_command_says_which_results_about_a_different_account_were_left_out(tmp_path, monkeypatch, capsys):
    rows = [{"url": "https://x.com/a", "final_url": "https://x.com/a", "title": "A title", "text": "A snippet", "chars": 9, "route": "discovery", "provider": "exa", "left_out": ["@swoveralls_"]}]
    monkeypatch.setattr(SL, "discovery_rows", lambda url, environ, providers=None: rows)
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 0 and "Left out: 1 result(s) about a different account (@swoveralls_). An account with a similar name is never used for this address." in out
    rows[0] = {k: v for k, v in rows[0].items() if k != "left_out"}
    code, out = run_cli(tmp_path, monkeypatch, capsys, "--what", "read", "--key", "x", "--url", URL)
    assert code == 0 and "Left out:" not in out


def test_the_browsers_call_log_never_reaches_the_evidence_and_the_platform_is_named_only_where_it_is_right(settings, ledger):
    check("instagram", settings, ledger, Worker(lambda item: logged_in_page("instagram")))
    broken = dict(logged_in_page("instagram"), ok=False, error={"code": "UPSTREAM_BROKEN", "message": "Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://www.instagram.com/\nCall log:\n  - navigating to \"https://www.instagram.com/\""})
    broken.pop("text", None)
    row = check("instagram", settings, ledger, Worker(lambda item: broken), now="2026-11-12T10:00:00Z")
    assert "Call log" not in row["evidence"]["worker_error"] and "navigating" not in row["evidence"]["worker_error"] and row["evidence"]["worker_error"].startswith("UPSTREAM_BROKEN: Error: Page.goto")
    assert "LinkedIn" not in row["reason"] and "the browser does not say which status" in row["reason"] and "Call log" not in row["reason"]


def test_a_compare_that_fails_to_load_a_page_names_the_platform_correctly_in_its_error(settings, ledger):
    refused = dict(PAGE, ok=False, error={"code": "UPSTREAM_BROKEN", "message": "Error: Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://x.com/\nCall log:\n  - navigating"})
    refused.pop("text", None)
    check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    got = compare(settings, ledger, Worker(lambda item: refused))
    errors = [got["public"]["error"], got["session"]["error"]]
    assert all(e and "LinkedIn" not in e and "the browser does not say which status" in e and "Call log" not in e for e in errors), errors
    check("linkedin", settings, ledger, Worker(lambda item: logged_in_page("linkedin")))
    li = compare(settings, ledger, Worker(lambda item: refused), platform="linkedin", url="https://www.linkedin.com/company/swoveralls/", env=environ("linkedin"))
    assert all("(LinkedIn does this with status 999)" in e for e in (li["public"]["error"], li["session"]["error"])), li         # and for LinkedIn itself the explanation is given


def test_apify_answers_when_the_plain_reader_and_the_session_both_fail_and_is_off_without_a_key(settings, ledger):
    class Page:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            return [{"caption": "Soft overalls for grown-ups, the account's own words", "url": URL}]
    worker = Worker(page_for(WALL, WALL))
    got = read(settings, ledger, worker, apify=Page())
    assert got.route == "apify" and got.rows[0]["route"] == "apify" and [t[0] for t in got.trail][:3] == ["primary", "session", "apify"] and got.trail[2][1] == "ok"
    none = read(settings, ledger, Worker(page_for(WALL, WALL)), apify=None, env=environ("x"))
    assert [t[:2] for t in none.trail if t[0] == "apify"] == [("apify", "off")]


# ---- the rendered-page proof (Update 73 v5) ---------------------------------------------------------------------------------------------------------------------------------------------

import contextlib                                                                          # noqa: E402


class PageBrowser:
    """A browser whose page shows what the script says at each look: a list of states in the order the markers are read ('ok', 'login_wall', 'challenge' or 'unknown'), and a warning if given."""
    def __init__(self, looks, opens_fail=False, warning=""):
        self.looks, self.i, self.opened, self.waited, self.opens_fail, self.warning, self.url = list(looks), 0, [], [], opens_fail, warning, "https://www.tiktok.com/"

    def open(self, url):
        if self.opens_fail:
            raise RuntimeError("net::ERR_TOO_MANY_REDIRECTS")
        self.opened.append(url)

    def wait(self, seconds):
        self.waited.append(seconds)

    def _state(self):
        return self.looks[min(self.i, len(self.looks) - 1)]

    def exists(self, selectors):
        state = self._state()
        joined = " ".join(selectors)
        if "challenge" in joined or "captcha" in joined or "verify" in joined:
            return state == "challenge"
        if "profile-icon" in joined or "upload" in joined or "inbox" in joined:
            if state == "ok":
                self.i += 1
            return state == "ok"
        if "login" in joined.lower():
            if state == "login_wall":
                self.i += 1
            return state == "login_wall"
        return False


def proof_for(browser, platform="tiktok", with_session=True, **kw):
    seen = {}

    @contextlib.contextmanager
    def opener(site, cfg, pacing, text, debug, headless=True):
        seen["opened"] = (site, text)
        yield browser
    spec = SL.S.PLATFORMS[platform]
    session = S.load(platform, environ(platform), NOW) if with_session else None
    sleeps = []
    got = SL.browser_proof(platform, spec, session, opener=opener, sleep=sleeps.append, **kw)
    return got, seen, sleeps


def test_a_session_is_proved_by_the_rendered_page_loaded_with_the_stored_cookies_not_by_a_half_drawn_one(monkeypatch):
    from contentintel import collectors as C
    states = iter(["unknown", "unknown", "ok"])
    monkeypatch.setattr(C, "session_state", lambda br, cfg: next(states))
    monkeypatch.setattr(C, "warning_seen", lambda br, cfg: "")
    br = PageBrowser([])
    got, seen, sleeps = proof_for(br)
    assert got["state"] == SL.ACCEPTED and "check 3" in got["reason"] and got["evidence"]["polls"] == 3 and sleeps == [3, 3, 6]                          # a half-drawn page is given time, on the SAME page
    cookies = json.loads(seen["opened"][1])
    assert seen["opened"][0] == "tiktok" and cookies and all(c["name"] and c["domain"] for c in cookies) and br.opened == ["https://www.tiktok.com/"]                               # the stored cookies went into the browser, the home page was opened once


def test_the_proof_gives_up_as_unconfirmed_only_after_waiting_and_one_reload_a_login_wall_is_a_refusal_and_a_challenge_is_never_asked_twice(monkeypatch):
    from contentintel import collectors as C
    monkeypatch.setattr(C, "warning_seen", lambda br, cfg: "")
    monkeypatch.setattr(C, "session_state", lambda br, cfg: "unknown")
    br = PageBrowser([])
    got, _seen, sleeps = proof_for(br)
    assert got["state"] == SL.UNCONFIRMED and got["evidence"]["reloaded"] is True and len(br.opened) == 2 and sleeps == [3, 3, 6, 9]
    monkeypatch.setattr(C, "session_state", lambda br, cfg: "login_wall")
    wall, _s, _w = proof_for(PageBrowser([]))
    assert wall["state"] == SL.REJECTED and "login wall" in wall["reason"] and "capture a new one" in wall["reason"]
    monkeypatch.setattr(C, "session_state", lambda br, cfg: "challenge")
    br2 = PageBrowser([])
    chal, _s2, sleeps2 = proof_for(br2)
    assert chal["state"] == SL.BLOCKED and "not asked again" in chal["reason"] and br2.opened == ["https://www.tiktok.com/"] and sleeps2 == [3]               # one load, one look: never retried
    monkeypatch.setattr(C, "warning_seen", lambda br, cfg: "your account has been restricted")
    warned, _s3, _w3 = proof_for(PageBrowser([]))
    assert warned["state"] == SL.BLOCKED and "warning to the account" in warned["reason"]


def test_a_page_that_does_not_open_is_cannot_check_and_a_missing_browser_or_cookie_falls_back_to_the_older_route():
    got, _s, _w = proof_for(PageBrowser([], opens_fail=True))
    assert got["state"] == SL.CANNOT_CHECK and "ERR_TOO_MANY_REDIRECTS" in got["reason"] and "not the platform's answer" in got["reason"]
    assert proof_for(PageBrowser([]), with_session=False)[0] is None                                                                                    # no stored session: nothing to prove with
    spec = SL.S.PLATFORMS["tiktok"]
    session = S.load("tiktok", environ("tiktok"), NOW)

    def broken(*a, **k):
        raise RuntimeError("no browser engine")
    gone = SL.browser_proof("tiktok", spec, session, opener=broken)
    assert gone == {"unavailable": "the browser could not start (RuntimeError: no browser engine)"}                                                      # no engine here: the Scrapling route answers, and the row says the proof did not run
    assert SL.browser_proof("reddit", SL.S.PLATFORMS["reddit"], S.load("reddit", environ("reddit"), NOW)) is None                                   # a platform with no markers in browser.yaml
    assert SL.BROWSER_PROOF == ("tiktok", "instagram")


def test_check_platform_uses_the_browser_proof_for_tiktok_and_instagram_and_never_lets_a_public_read_stand_in(settings, ledger):
    calls = []

    def proof(platform, spec, session):
        calls.append(platform)
        return {"state": SL.ACCEPTED, "reason": "the rendered page showed a logged-in state (check 1)", "evidence": {"polls": 1}}
    row = SL.check_platform("tiktok", settings, "c@example.com", "python", environ=environ("tiktok"), runner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("the worker must not be asked")), now="2026-11-25T10:00:00Z", ledger=ledger, proof=proof)
    assert row["state"] == SL.ACCEPTED and calls == ["tiktok"] and ledger.proved("tiktok", "2026-11-25T10:00:00Z") and row["evidence"]["fetched_with"].startswith("browser")
    ambiguous = SL.check_platform("instagram", settings, "c@example.com", "python", environ=environ("instagram"), runner=lambda *a, **k: None, now="2026-11-25T11:00:00Z", ledger=ledger,
                                  proof=lambda p, s, sess: {"state": SL.UNCONFIRMED, "reason": "no sign", "evidence": {}})
    assert ambiguous["state"] == SL.UNCONFIRMED and ledger.data["instagram"]["unconfirmed_streak"] == 1                                                   # the same streak rule as the older route
    assert "browser_proof" in Path("contentintel/session_live.py").read_text(encoding="utf-8").split("def check_platform")[1]


def test_when_the_browser_cannot_start_the_older_route_answers_and_the_row_says_the_rendered_page_proof_did_not_run(settings, ledger):
    row = check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")), proof=lambda p, s, sess: {"unavailable": "the browser could not start (RuntimeError: no engine)"})
    assert row["state"] == SL.ACCEPTED and row["evidence"]["browser_proof"] == "did not run: the browser could not start (RuntimeError: no engine)"
    other = check("x", settings, ledger, Worker(lambda item: logged_in_page("x")))
    assert "browser_proof" not in other["evidence"]                                                                                          # only the platforms that use the proof say so
    wf = yaml.safe_load(Path(".github/workflows/sessions.yml").read_text(encoding="utf-8"))
    step = next(s for s in wf["jobs"]["sessions"]["steps"] if s.get("name", "").startswith("Install the browser the rendered-page proof uses"))
    assert "requirements-browser.txt" in step["run"] and "playwright install --with-deps chromium" in step["run"] and "inputs.what != 'list'" in step["if"]


def test_the_report_prints_every_verdict_of_the_rendered_page_proof_and_evidence_missing_fields_never_crash_it(monkeypatch, settings, ledger):
    """Sessions #40 and #41 saved every verdict and then died in the report printer: the proof's evidence has route, polls, reloaded, landed and fetched_with, and evidence_lines read ev['title'] directly. The Tests runner switches the real browser off, so nothing caught it."""
    from contentintel import collectors as C
    rows = []
    for state in ("ok", "login_wall", "challenge", "unknown"):
        monkeypatch.setattr(C, "session_state", lambda br, cfg, s=state: s)
        monkeypatch.setattr(C, "warning_seen", lambda br, cfg: "")

        @contextlib.contextmanager
        def opener(site, cfg, pacing, text, debug, headless=True):
            yield PageBrowser([])
        row = check("tiktok", settings, ledger, Worker(lambda item: logged_in_page("tiktok")),
                    proof=lambda p, s, sess, o=opener: SL.browser_proof(p, s, sess, opener=o, sleep=lambda x: None))
        assert row["evidence"]["route"] == SL.PROOF_ROUTE and "title" not in row["evidence"]                                                      # the evidence has exactly the shape that crashed the printer
        rows.append(row)
    cannot = check("instagram", settings, ledger, Worker(lambda item: logged_in_page("instagram")),
                   proof=lambda p, s, sess: SL.browser_proof(p, s, sess, opener=contextlib.contextmanager(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))))
    text = SL.format_report(rows + [cannot])
    assert text.count("look(s) at the same page") >= 4 and "landed on https://www.tiktok.com/" in text and "reloaded once" in text                         # the unknown verdict waited and reloaded
    assert [r["state"] for r in rows] == [SL.ACCEPTED, SL.REJECTED, SL.BLOCKED, SL.UNCONFIRMED]
    lines = SL.evidence_lines({"state": SL.REJECTED, "evidence": {"fetched_with": "scrapling worker"}})                                           # evidence missing every other field
    assert lines and "no title" in lines[0] and "cookies sent (names): none" in lines[1]
    assert SL.evidence_lines({"state": SL.ACCEPTED, "evidence": {"route": SL.PROOF_ROUTE, "polls": 2, "reloaded": False, "landed": "https://x/", "fetched_with": "browser (rendered page, stored cookies)", "browser_proof": "kept"}}) == [
        "      page: read with the browser (rendered page, stored cookies); 2 look(s) at the same page; landed on https://x/; kept"]


def test_a_cannot_check_500_gets_debug_evidence_and_one_second_attempt_without_the_session_and_a_challenge_gets_none(settings, ledger, tmp_path, monkeypatch):
    monkeypatch.setattr(SL, "DEBUG_DIR", tmp_path / "dbg")
    err = {"ok": False, "status": 500, "final_url": "https://www.facebook.com/", "html": "", "error": {}}
    worker = Worker(lambda item: err)
    row = check("facebook", settings, ledger, worker, now="2026-12-14T10:00:00Z")
    assert row["state"] == SL.CANNOT_CHECK and len(worker.jobs) == 2                                                          # the session read, then ONE read without it
    assert "cookies_env" in json.dumps(worker.jobs[0]) and "cookies_env" not in json.dumps(worker.jobs[1])
    ev = row["debug"]
    assert ev["status"] == 500 and ev["second_attempt_without_session"]["status"] == 500 and "NO session" in ev["why"] and ev["cannot_check_streak"] >= 1
    assert any(line.startswith("facebook debug: asked") for line in row["debug_lines"]) and (tmp_path / "dbg" / "facebook.json").is_file()
    report = SL.format_report([row])
    assert "facebook debug: why:" in report and "second attempt without the session: HTTP 500" in report
    blocked = {"ok": False, "status": 0, "html": "", "error": {"code": "PLATFORM_BLOCKED", "message": "x.com refused (a bot-check or challenge page was shown)"}}
    w2 = Worker(lambda item: blocked)
    row2 = check("x", settings, ledger, w2, now="2026-12-14T10:00:00Z")
    assert row2["state"] == SL.BLOCKED and len(w2.jobs) == 1 and "second_attempt_without_session" not in row2["debug"] and row2["debug"]["why"] == "no second attempt could be made"
