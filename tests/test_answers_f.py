"""Update after Muse's runs of 23 Dec 2026 (the 'answers F' fixes): each test names the run that showed the problem.

N9   Tests #1699, #1700, #1702: the 12 main sabotage slices were never created in a full run.
N10  Stored login sessions #53 to #57: the check stopped at INSTAGRAM_LOGIN_SESSION even when Instagram refused it.
N11  Acceptance #64: Exa's free limit turned the run red as a breakage.
N12  Harish, 23 Dec: the Sessions check needs a debug file (no cookie, session value or password in it).
N13  Queue watch #26 and #28: the stall step stopped with no message.
N14  Pool retest #11: an "all" retest measured the same 11 of 27 jobs first every time.
E4   Acceptance #64: the no-login Reddit actors were refused by the route ladder (no reason declared).
"""
import base64
import contextlib
import datetime as dt
import json
import os
import subprocess
import sys
from argparse import Namespace
from datetime import datetime

import pytest
import yaml

from contentintel import contract as K
from contentintel import services as SV
from contentintel import session_live as SL
from contentintel import sessions as S
from conftest import ROOT

NOW = "2026-12-24T03:00:00Z"
VALUE = "SECRETCOOKIEVALUE0123456789"


def _epoch(date):
    return datetime.fromisoformat(date + "T00:00:00+00:00").timestamp()


def _ig_secret(expires, tag):
    cookies = [{"name": n, "value": f"{VALUE}{tag}{n}", "domain": ".instagram.com", "path": "/", "httpOnly": True, "secure": True, "expires": _epoch(expires)} for n in ("sessionid", "csrftoken")]
    return base64.b64encode(json.dumps({"cookies": cookies, "origins": []}).encode()).decode()


def _two_secrets():
    return {"INSTAGRAM_LOGIN_SESSION": _ig_secret("2027-12-22", "OLD"), "INSTAGRAM_SESSION_B64": _ig_secret("2027-12-23", "NEW")}


@pytest.fixture()
def settings(tmp_path):
    return SV.load_settings(None, str(tmp_path / "data"))


@pytest.fixture()
def ledger(tmp_path):
    return SL.SessionLedger(tmp_path / "sessions_health.json")


def _proof_by_expiry(verdicts, seen):
    """A rendered-page proof that answers by the capture's expiry date (the secret behind it), recording which captures it was asked about."""
    def proof(platform, spec, session):
        seen.append(session.expires_on())
        state = verdicts[session.expires_on()]
        reason = {"ACCEPTED": "the rendered Instagram page, loaded with the stored cookies, showed a logged-in state (check 1)",
                  "REJECTED": "the rendered Instagram page, loaded with the stored cookies, showed its login wall: the stored session was not accepted; capture a new one"}[state]
        return {"state": state, "reason": reason, "evidence": {"route": SL.PROOF_ROUTE, "polls": 1, "landed": "https://www.instagram.com/",
                                                              "look": {"title": "Instagram", "landed": "https://www.instagram.com/", "signs_found": {"logged_in_any": [] if state == "REJECTED" else ['svg[aria-label="Home"]']}, "picture": "x.png"}}}
    return proof


# ANSWERS L (1 Jan 2027, owner requirement 2): Instagram now uses ONE capture per run (browser.yaml instagram one_capture: true), which directly replaces N10's "check the next stored secret too".
# The N10 and N12 tests below keep proving that older route exactly as it was, for when the owner switches one_capture off; test_answers_l_instagram.py proves the new default (ON).
ONE_CAPTURE_OFF = {"one_capture": False, "min_hours_between_runs": 12}


def _check(settings, ledger, env, proof, tmp_path, monkeypatch, ig_site_cfg=None):
    monkeypatch.chdir(tmp_path)
    return SL.check_platform("instagram", settings, "c@example.com", sys.executable, environ=env, runner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("the worker must not be asked")),
                             now=NOW, ledger=ledger, proof=proof, ig_site_cfg=ig_site_cfg)


# ---- N10: the next stored secret is checked when the first is refused -----------------------------------------------------------------------------------------

def test_n10_a_refused_login_session_falls_back_to_the_newer_capture_and_the_verdict_names_both(settings, ledger, tmp_path, monkeypatch):
    seen = []
    row = _check(settings, ledger, _two_secrets(), _proof_by_expiry({"2027-12-22": "REJECTED", "2027-12-23": "ACCEPTED"}, seen), tmp_path, monkeypatch, ig_site_cfg=ONE_CAPTURE_OFF)
    assert seen == ["2027-12-22", "2027-12-23"]                                                                 # the first secret first, then the next one
    assert row["state"] == SL.ACCEPTED and row["expires_on"] == "2027-12-23" and row["from_secret"] == "INSTAGRAM_SESSION_B64"
    assert "INSTAGRAM_LOGIN_SESSION was REJECTED" in row["reason"] and "INSTAGRAM_SESSION_B64, was checked and the platform accepted it" in row["reason"]
    assert "[session read from the secret INSTAGRAM_SESSION_B64]" in row["reason"]
    saved = ledger.data["instagram"]
    assert saved["state"] == SL.ACCEPTED and saved["expires_on"] == "2027-12-23" and saved["proved_on"] == NOW
    assert "look" not in saved["evidence"]                                                                      # the page look goes to the debug file, never into the saved (public) record


def test_n10_both_refused_stays_rejected_and_says_the_second_was_checked_too(settings, ledger, tmp_path, monkeypatch):
    seen = []
    row = _check(settings, ledger, _two_secrets(), _proof_by_expiry({"2027-12-22": "REJECTED", "2027-12-23": "REJECTED"}, seen), tmp_path, monkeypatch, ig_site_cfg=ONE_CAPTURE_OFF)
    assert seen == ["2027-12-22", "2027-12-23"] and row["state"] == SL.REJECTED and row["from_secret"] == "INSTAGRAM_LOGIN_SESSION"
    assert "the next stored secret was checked as well: INSTAGRAM_SESSION_B64 was REJECTED too" in row["reason"]


def test_n10_an_accepted_first_session_is_not_checked_twice_and_a_single_secret_is_unchanged(settings, ledger, tmp_path, monkeypatch):
    seen = []
    row = _check(settings, ledger, _two_secrets(), _proof_by_expiry({"2027-12-22": "ACCEPTED", "2027-12-23": "ACCEPTED"}, seen), tmp_path, monkeypatch)
    assert seen == ["2027-12-22"] and row["state"] == SL.ACCEPTED and row["from_secret"] == "INSTAGRAM_LOGIN_SESSION"
    seen2 = []
    only = {"INSTAGRAM_SESSION_B64": _ig_secret("2027-12-23", "NEW")}
    row2 = _check(settings, ledger, only, _proof_by_expiry({"2027-12-23": "REJECTED"}, seen2), tmp_path, monkeypatch)
    assert seen2 == ["2027-12-23"] and row2["state"] == SL.REJECTED and "next stored secret" not in row2["reason"]


def test_n10_load_all_lists_every_set_secret_in_order_and_load_itself_is_unchanged():
    env = {**_two_secrets(), "INSTAGRAM_LOGIN_SESSION": base64.b64encode(b"not json").decode()}
    got = S.load_all("instagram", env, NOW)
    assert [n for n, _ in got] == ["INSTAGRAM_LOGIN_SESSION", "INSTAGRAM_SESSION_B64"]
    assert isinstance(got[0][1], K.Failure) and isinstance(got[1][1], S.Session)
    assert S.load("instagram", env, NOW).from_secret == "INSTAGRAM_SESSION_B64"                                # the collectors' loader: the first usable one, as before
    assert S.load("instagram", _two_secrets(), NOW).from_secret == "INSTAGRAM_LOGIN_SESSION"


# ---- N12: the debug file ---------------------------------------------------------------------------------------------------------------------------------------

class _Page:
    def __init__(self, title):
        self._title = title

    def title(self):
        return self._title


class _Browser:
    """A rendered page with a title, an address with a query, some of browser.yaml's Instagram signs, and a screenshot that writes a picture like the real one."""
    def __init__(self, tmp_path, title, present):
        self.page, self.url, self.present, self.dir, self.opened, self.shots = _Page(title), "https://www.instagram.com/?next=%2F&token=abc", set(present), tmp_path / "debug" / "sessions-proof", [], []

    def open(self, url):
        self.opened.append(url)

    def exists(self, selectors):
        return any(s in self.present for s in selectors)

    def text(self, selectors):
        return ""

    def screenshot(self, name):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.shots.append(name)
        (self.dir / f"{name}.png").write_bytes(b"png")
        return str(self.dir / f"{name}.png")


def test_n12_every_proof_verdict_records_title_landing_signs_and_a_picture(tmp_path, monkeypatch):
    from contentintel import collectors as C
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(C, "warning_seen", lambda br, cfg: "")
    monkeypatch.setattr(C, "session_state", lambda br, cfg: "login_wall")
    br = _Browser(tmp_path, "Instagram", {'input[name="username"]', 'a[href="/accounts/login/"]'})

    @contextlib.contextmanager
    def opener(site, cfg, pacing, text, debug, headless=True):
        yield br
    session = S.load("instagram", _two_secrets(), NOW)
    got = SL.browser_proof("instagram", S.PLATFORMS["instagram"], session, opener=opener, sleep=lambda s: None)
    look = got["evidence"]["look"]
    assert got["state"] == SL.REJECTED and look["title"] == "Instagram" and look["landed"] == "https://www.instagram.com/"           # no query: nothing that could be a token
    assert look["signs_found"]["login_wall_any"] == ['input[name="username"]', 'a[href="/accounts/login/"]'] and look["signs_found"]["logged_in_any"] == []
    assert look["picture"] == "sessions-check-instagram-rejected.png" and br.shots == ["sessions-check-instagram-rejected"]


def test_n12_the_debug_file_names_secrets_and_cookies_but_never_holds_a_value(settings, ledger, tmp_path, monkeypatch):
    row = _check(settings, ledger, _two_secrets(), _proof_by_expiry({"2027-12-22": "REJECTED", "2027-12-23": "ACCEPTED"}, []), tmp_path, monkeypatch, ig_site_cfg=ONE_CAPTURE_OFF)
    path = tmp_path / "debug" / "sessions-check" / "instagram.json"
    text = path.read_text(encoding="utf-8")
    body = json.loads(text)
    assert body["verdict"] == SL.ACCEPTED and [c["secret_name"] for c in body["checks"]] == ["INSTAGRAM_LOGIN_SESSION", "INSTAGRAM_SESSION_B64"]
    assert [c["state"] for c in body["checks"]] == ["REJECTED", "ACCEPTED"] and [c["expires_on"] for c in body["checks"]] == ["2027-12-22", "2027-12-23"]
    assert body["checks"][0]["cookie_names"] == ["csrftoken", "sessionid"] and body["checks"][1]["title"] == "Instagram"
    assert VALUE not in text and "OLDsessionid" not in text and "NEWcsrftoken" not in text                         # names only
    report = SL.format_report([row])
    assert "instagram debug 1: secret INSTAGRAM_LOGIN_SESSION: REJECTED; capture expires 2027-12-22; cookie names csrftoken, sessionid" in report
    assert "instagram debug 2: landed on https://www.instagram.com/; title 'Instagram'" in report and "debug/sessions-check/instagram.json" in report
    assert VALUE not in report


def test_n12_the_sessions_workflow_scrubs_and_uploads_the_debug_file_after_the_check():
    wf = yaml.safe_load((ROOT / ".github/workflows/sessions.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["sessions"]["steps"]
    names = [s.get("name", "") for s in steps]
    run_at = names.index("Stored login sessions")
    scrub_at = next(i for i, n in enumerate(names) if n.startswith("Scrub the Sessions check's pictures"))
    keep_at = next(i for i, n in enumerate(names) if n.startswith("Keep the Sessions check's debug file"))
    assert run_at < scrub_at < keep_at
    scrub, keep = steps[scrub_at], steps[keep_at]
    assert scrub["if"] == "always()" and "python -m contentintel.debug_scrub debug" in scrub["run"]
    assert scrub["env"]["INSTAGRAM_LOGIN_SESSION"] == "${{ secrets.INSTAGRAM_LOGIN_SESSION }}" and scrub["env"]["INSTAGRAM_SESSION_B64"] == "${{ secrets.INSTAGRAM_SESSION_B64 }}"          # their VALUES are removed from every sample
    assert keep["if"] == "always()" and keep["uses"].startswith("actions/upload-artifact@") and keep["with"]["name"] == "debug" and keep["with"]["path"] == "debug"
    assert "debug" not in open(ROOT / ".github/workflows/sessions.yml", encoding="utf-8").read().split("Save what was found")[1].split("git commit")[0].split("for f in")[1].split(";")[0]          # the save step commits only its two data files


# ---- E4: each no-login Reddit read declares its reason to the route ladder ---------------------------------------------------------------------------------

class _LadderPool:
    """An Apify client that asks the REAL route ladder before every read, as the real client does, with the owner's require_trigger ON."""
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def run(self, actor, payload, max_items=0, max_cost_usd=0):
        from contentintel import route_ladder as RL
        ok, line = RL.judge_call("acceptance", actor, max_items)
        self.asked.append((actor, ok))
        if not ok:
            raise RuntimeError(line)
        got = self.answers.get(actor)
        if isinstance(got, Exception):
            raise got
        return got or []


def test_e4_the_no_login_actors_are_allowed_by_the_ladder_after_the_token_actor_refuses(monkeypatch):
    from contentintel import reddit_posts as RP
    from contentintel import route_ladder as RL
    monkeypatch.setattr("contentintel.voice.reddit_session_tokens", lambda e: ["tok1"])
    monkeypatch.setattr("contentintel.voice.reddit_refreshed_token", lambda e, http=None: ("", "no new token"))
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    RL.end_lane()
    RL.require_trigger(True)
    try:
        post = {"record_type": "post", "id": "t3_p1", "title": "robes thread", "body": "good robe body text", "community": "robes", "url": "https://www.reddit.com/r/robes/comments/p1/x/", "score": 5}
        first_alt = RP.NO_LOGIN_ACTORS[0]
        pool = _LadderPool({SL.APIFY_PAGE_ACTORS["reddit"][0]: RuntimeError("Apify: HTTP 400: the actor said: Invalid input - sessionToken has expired."), first_alt: [post]})
        rows = SL.apify_rows("reddit", "https://www.reddit.com/r/robes/", pool, environ={})
    finally:
        RL.require_trigger(False)
        RL.end_lane()
    assert pool.asked[0] == (SL.APIFY_PAGE_ACTORS["reddit"][0], True) and (first_alt, True) in pool.asked            # the ladder let the no-login read through (Acceptance #64: refused as UNCLASSIFIED)
    assert rows and rows[0]["actor"] == first_alt and "read through the no-login actor" in rows[0]["note"]


# ---- N11: a provider's free limit is a spent quota, not a breakage -----------------------------------------------------------------------------------------------

def test_n11_exas_free_limit_is_listed_as_spent_and_a_real_failure_still_turns_the_run_red():
    from contentintel import acceptance as AC
    exa = {"status": "failed", "source": "web_search", "route": "exa_mcp", "code": K.RATE_LIMITED, "detail": "Exa (free hosted search): its free limit was reached"}
    broken = {"status": "failed", "source": "reddit", "route": "apify", "code": K.UPSTREAM_BROKEN, "detail": "every Reddit route through Apify failed"}
    plain_429 = {"status": "failed", "source": "web_search", "route": "tavily", "code": K.RATE_LIMITED, "detail": "the provider answered 429 too many requests"}
    v = AC.verdict([exa, broken, plain_429])
    assert v["spent"] == [exa] and v["broken"] == [broken, plain_429]
    assert AC.classify_failure(K.RATE_LIMITED, exa["detail"]).startswith("QUOTA")
    lines = AC.verdict_lines([exa])
    assert lines[0].startswith("  verdict: 0 real breakage(s)") and "web_search/exa_mcp (RATE_LIMITED)" in lines[1]


# ---- N9: the main sabotage slices are created, and their absence is said -----------------------------------------------------------------------------------------

def test_n9_the_main_slices_setting_is_a_plain_number_and_the_total_says_when_the_job_never_existed(tmp_path):
    wf = yaml.safe_load((ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))
    main = wf["jobs"]["sabotage-full-main"]
    assert main["strategy"]["max-parallel"] == "${{ fromJSON(format('{0}', inputs.slices_at_once || 8)) }}" and len(main["strategy"]["matrix"]["chunk"]) == 12
    total = wf["jobs"]["sabotage-full-total"]
    step = next(s for s in total["steps"] if s.get("name") == "GRAND TOTAL of the main slices")
    assert step["env"]["MAIN_RESULT"] == "${{ needs.sabotage-full-main.result }}"
    script = step["run"].split("<<'PY'")[1].split("\n", 1)[1].split("\n          PY")[0]
    script = "\n".join(line[10:] if line.startswith("          ") else line for line in script.splitlines())
    (tmp_path / "slices").mkdir()
    (tmp_path / "obs-slices").mkdir()
    r = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env={**os.environ, "MAIN_RESULT": ""}, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "MAIN JOB NOT CREATED: GitHub did not create the sabotage-full-main job" in r.stdout and "UNKNOWN, not zero" in r.stdout
    (tmp_path / "slices" / "a").mkdir()
    (tmp_path / "slices" / "a" / "slice.json").write_text(json.dumps({"slice": "1/12", "tried": 3, "caught": 3, "started": True}))
    r2 = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env={**os.environ, "MAIN_RESULT": "success"}, capture_output=True, text=True, timeout=30)
    assert "MAIN JOB NOT CREATED" not in r2.stdout and "1 of 12 slice(s) reported" in r2.stdout


# ---- N13: the Queue watch's stall step never stops silently --------------------------------------------------------------------------------------------------------

def _stall_step(tmp_path, running, queued, minutes_old=90, jobs=2):
    """The REAL stall step, run the way GitHub runs it (bash -e), with a fake gh."""
    wf = yaml.safe_load((ROOT / ".github/workflows/queue-watch.yml").read_text())
    step = next(s for s in wf["jobs"]["watch"]["steps"] if s.get("name", "").startswith("Name what every waiting run"))
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "gh").write_text("#!/usr/bin/env python3\nimport sys\na=' '.join(sys.argv[1:])\n"
                             f"running={running!r}\nqueued={queued!r}\njobs={jobs!r}\nold={old!r}\n"
                             "if 'status=in_progress' in a and '.id' in a and '@tsv' not in a:\n    print('\\n'.join(str(i+1) for i in range(len(running))))\n"
                             "elif 'status=in_progress' in a:\n    print('\\n'.join(f'{n}\\t{i+1}\\tworkflow_dispatch\\tmain' for i,n in enumerate(running)))\n"
                             "elif '/jobs' in a:\n    print(jobs)\n"
                             "elif 'status=queued' in a:\n    print('\\n'.join(f'{900+i}\\t{n}\\t{50+i}\\tschedule\\t{old}\\tmain' for i,n in enumerate(queued)))\n")
    (fake / "gh").chmod(0o755)
    rt = tmp_path / "rt"
    rt.mkdir()
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "RUNNER_TEMP": str(rt), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "REPO": "o/r", "GH_TOKEN": "x"}
    r = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def test_n13_queue_watch_28_collect_waiting_behind_pool_retest_gets_its_holder_verdict_under_bash_e(tmp_path):
    rc, out = _stall_step(tmp_path / "a", ["Pool retest", "Queue watch"], ["Collect"])
    assert rc == 0, out
    assert "runner load: " in out and "STALLED: Collect #50" in out and "HOLDER FOUND: it waits behind Pool retest #1" in out          # Queue watch #28 stopped right after 'runner load'


def test_n13_a_stalled_run_with_no_holder_gets_its_verdict_under_bash_e(tmp_path):
    rc, out = _stall_step(tmp_path / "b", ["Tests", "Queue watch"], ["Collect"])
    assert rc == 0, out
    assert "STALLED: Collect #50" in out and "NO LOCK HOLDER among the 2 run(s) in progress" in out


def test_n13_a_waiting_run_with_no_workflow_file_does_not_stop_the_step(tmp_path):
    rc, out = _stall_step(tmp_path / "c", ["Pool retest"], ["Copilot code review"])
    assert rc == 0, out
    assert "STALLED: Copilot code review #50" in out and "group none" in out


# ---- N14: an "all" Pool retest measures the stalest jobs first -------------------------------------------------------------------------------------------------------

def test_n14_oldest_first_puts_never_measured_jobs_first_then_the_oldest():
    from contentintel.ai import ranking as rk
    prev = {"jobs_retest": {"a": {"measured_at": "2026-12-23T20:00:00Z"}, "c": {"measured_at": "2026-12-01T00:00:00Z"}}}
    assert rk.oldest_first(["a", "b", "c", "d"], prev) == ["b", "d", "c", "a"]
    assert rk.oldest_first(["a", "b"], {}) == ["a", "b"] and rk.oldest_first(["a", "b"], {"jobs_retest": "bad"}) == ["a", "b"]


def test_n14_the_rank_command_uses_that_order_only_for_all(tmp_path, monkeypatch):
    from contentintel.ai import commands as AC
    from contentintel.ai import ranking as rk
    shared = tmp_path / "_shared"
    shared.mkdir()
    measured = {n: {"measured_at": "2026-12-23T20:00:00Z", "ranking": [{"provider": "p"}]} for n in rk.JOBS[:11]}
    (shared / rk.RANKINGS_FILE).write_text(json.dumps({"jobs": {}, "jobs_retest": measured}))
    asked = []
    monkeypatch.setattr(rk, "run_ranking", lambda router, lanes, jobs, **kw: asked.append(list(jobs)) or {})
    monkeypatch.setattr(rk, "format_report", lambda report: "")
    monkeypatch.setattr(AC, "save_state", lambda *a, **k: None)
    store = Namespace(data_dir=str(tmp_path))
    for jobs in ("", "all"):
        AC._rank(Namespace(jobs=jobs, runs=1, only="", apply=False, budget_minutes=0), {}, None, None, None, None, store, NOW, "live", [])
    AC._rank(Namespace(jobs=f"{rk.JOBS[0]},{rk.JOBS[20]}", runs=1, only="", apply=False, budget_minutes=0), {}, None, None, None, None, store, NOW, "live", [])
    assert asked[0] == asked[1] == list(rk.JOBS[11:]) + list(rk.JOBS[:11])                                         # the 16 never measured first (Pool retest #11 left them out)
    assert asked[2] == [rk.JOBS[0], rk.JOBS[20]]                                                                   # a list the owner gives keeps its order


# ---- N17: a fallback route that is not declared in sources.yaml no longer stops Collect ----------------------------------------------------------------------

def test_n17_collect_131_page_reader_rows_are_saved_with_the_real_registry_and_health_ledger(tmp_path, swov, monkeypatch):
    """Collect #131 (24 Dec 2026): the browser and Apify delivered nothing for meta_ads, the page reader delivered rows, and saving them raised
    "SourcesError: meta_ads has no route 'page_reader' in sources.yaml", which stopped the whole Collect step. The older test passed no registry, so it never reached that lookup."""
    import test_apify_backend as TA
    import test_collectors as TC
    from contentintel import collectors as COLL
    from contentintel import health as H
    from contentintel import research as RES
    from contentintel import sources as SRC
    from dataclasses import replace
    from contentintel import browser as B
    from contentintel.store import Store
    from stage1_helpers import registry as shipped_registry
    monkeypatch.chdir(ROOT)
    cfg = B.load_browser_settings("browser.yaml")
    collector_settings = replace(COLL.load_collector_settings("does-not-exist.yaml"), benchmarks_enabled=False)
    store = Store(tmp_path / "data")
    reg = shipped_registry(tmp_path)
    with pytest.raises(SRC.SourcesError):
        reg.route("meta_ads", "page_reader")                                                     # the route really is undeclared, as on GitHub
    led = H.HealthLedger({}, reg)
    TA.write_research(tmp_path, swov, {"track_own_brand": False, **TA.ONE})

    def reader(url):
        return "[A creative ad worth saving](https://www.facebook.com/ads/library/?id=99) [Another good one here](https://www.facebook.com/ads/library/?id=100)"
    result = COLL.run_collect([swov], store, browser_factory=TC.world(cfg, meta={}), creds=TA.CREDS, settings=collector_settings, browser_cfg=cfg, ledger_cls=RES.Ledger, sources=["meta_ads"], now=TA.NOW,
                              run_id="run1", root=str(tmp_path / "brands"), apify=None, backend="browser", page_reader=reader, health=led, registry=reg)
    line = [n for n in result.notes if n.startswith("collector routes: meta_ads")][0]
    assert "page_reader: 2 item(s)" in line
    saved = [r for r in store.read_collected(swov.slug) if r.get("via") == "page_reader"]
    assert len(saved) == 1 and len(saved[0]["items"]) == 2
    prov = saved[0]["provenance"]
    assert prov["route"] == "page_reader" and prov["access_tier"] == "unknown" and "fallback route 'page_reader' (not declared for meta_ads in sources.yaml" in prov["source_health"]
