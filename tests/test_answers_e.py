"""ANSWERS-E (23 Dec 2026, from Muse's runs): E1 Instagram's newer saved-account page, E2 a Pool retest that runs into its limit keeps what it measured, E3 no Apify account e-mail in a public log,
E4 the Reddit-through-Apify failure says what every route answered first. Every page and value here is made up."""
from pathlib import Path

import pytest
import yaml

from contentintel import browser as B
from contentintel import collectors as C

ROOT = Path(__file__).resolve().parent.parent
WF_DIR = ROOT / ".github" / "workflows"
IG = {**B.load_browser_settings(str(ROOT / "browser.yaml"))["sites"]["instagram"], "saved_profile": "dummy_profile.1"}          # ANSWERS J12: the name comes only from the secret; a made-up one here


# ---- E1: the saved-account ('Continue' / 'Use another profile') page is the login page, and its Continue button is the saved profile's row ---------------------------------------

class _Page:
    """Answers `exists` for the selectors it holds; the saved-profile click is recorded."""

    def __init__(self, present, after=()):
        self.present, self.after, self.url, self.clicked, self.shots = set(present), set(after), "https://www.instagram.example/", [], []

    def open(self, url):
        self.url = url

    def wait(self, seconds):
        pass

    def exists(self, selectors):
        return any(s in self.present for s in selectors)

    def text(self, selectors):
        return ""

    def screenshot(self, name):
        self.shots.append(name)

    def click_saved_profile(self, handle):
        self.clicked.append(handle)
        self.present = set(self.after)
        return True


def test_e1_the_saved_account_page_reads_as_the_login_page_even_beside_signed_in_links():
    assert "text=Use another profile" in IG["signed_out_any"]
    assert C.session_state(_Page({"text=Use another profile"}), IG) == "login_wall"
    assert C.session_state(_Page({"text=Use another profile", IG["logged_in_any"][0]}), IG) == "login_wall"          # signed-out markers win, as for 'Log into Instagram'
    assert C.session_state(_Page({IG["logged_in_any"][0]}), IG) == "ok" and C.session_state(_Page(set()), IG) == "unknown"          # nothing else changed


def test_e1_on_that_page_the_one_saved_profile_is_clicked_once_and_the_run_reads_logged_in(capsys):
    ig = {**IG, "one_capture": False}          # ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture with no Continue click; this proves the click for when the owner sets one_capture: false
    page = _Page({"text=Use another profile"}, after={IG["logged_in_any"][0]})
    creds = {"cookies": "x"}
    assert C.ensure_session(page, "instagram", ig, creds) == "ok"
    assert page.clicked == [IG["saved_profile"]] and creds["_profile_tried"] is True
    assert "clicked, the site let it in" in capsys.readouterr().out and not page.shots
    stays = _Page({"text=Use another profile"}, after={"text=Use another profile"})
    with pytest.raises(C.LoginWall):
        C.ensure_session(stays, "instagram", ig, {"cookies": "x"})
    assert stays.clicked == [IG["saved_profile"]] and stays.shots == ["login-wall-instagram"]                       # one click only; then the login wall is reported, never a password


class _Loc:
    def __init__(self, n, log, what):
        self.n, self.log, self.what = n, log, what

    def count(self):
        return self.n

    @property
    def first(self):
        return type("F", (), {"click": lambda _s, timeout=None: self.log.append(("clicked", self.what))})()


class _PwPage:
    def __init__(self, names, buttons):
        self.names, self.buttons, self.log = names, buttons, []

    def get_by_text(self, text, exact=False):
        self.log.append(("text", text, exact))
        return _Loc(self.names.count(text) if exact else 0, self.log, "name")

    def locator(self, selector):
        self.log.append(("locator", selector))
        return _Loc(self.buttons.count(selector), self.log, "button")


def test_e1_the_continue_button_carrying_exactly_the_saved_name_is_clicked_not_the_heading():
    b = B.PlaywrightBrowser.__new__(B.PlaywrightBrowser)
    button = '[role="button"][aria-label="Continue dummy.reader"]'
    b.page = _PwPage(["dummy.reader"], [button])
    assert b.click_saved_profile("dummy.reader") is True and ("clicked", "button") in b.page.log and ("clicked", "name") not in b.page.log
    b.page = _PwPage(["dummy.reader"], [])                                                       # the older chooser: the row with the name is clicked, as before
    assert b.click_saved_profile("dummy.reader") is True and ("clicked", "name") in b.page.log
    b.page = _PwPage(["dummy.reader"], [button, button])                                         # two such buttons: the name row, never a guess between buttons
    assert b.click_saved_profile("dummy.reader") is True and ("clicked", "button") not in b.page.log
    b.page = _PwPage(["someone.else"], ['[role="button"][aria-label="Continue someone.else"]'])     # another saved profile: nothing is clicked
    assert b.click_saved_profile("dummy.reader") is False and not any(x[0] == "clicked" for x in b.page.log)


def test_e1_the_sessions_check_calls_that_page_rejected_not_unconfirmed():
    from contentintel import session_live as SL

    class _Mgr:
        def __init__(self, page):
            self.page = page

        def __enter__(self):
            return self.page

        def __exit__(self, *a):
            return False
    page = _Page({"text=Use another profile"})
    session = type("S", (), {"browser_cookies_json": lambda self: '[{"name": "sessionid", "value": "x"}]'})()
    got = SL.browser_proof("instagram", {"label": "Instagram"}, session, cfg_path=str(ROOT / "browser.yaml"), opener=lambda *a, **k: _Mgr(page), sleep=lambda s: None)
    assert got["state"] == SL.REJECTED and "login wall" in got["reason"]


# ---- E2: the Pool retest stops starting jobs at its budget and writes each job the moment it is measured -------------------------------------------------------------------

class _Router:
    registry = None

    def _routes(self, lane):
        return [{"provider": "p1", "model": "m1"}]

    def run_route(self, name, route, **kw):
        return {"status": "ok", "output": "fine"}


def _suite(monkeypatch, rk, names):
    monkeypatch.setattr(rk, "probes", lambda: {n: [("system", "user", lambda out: 1.0)] for n in names})


def test_e2_no_new_job_starts_after_the_budget_and_each_job_is_handed_on_when_done(monkeypatch):
    from contentintel.ai import ranking as rk
    names = ["job_a", "job_b", "job_c"]
    _suite(monkeypatch, rk, names)
    ticks = iter([0, 50, 120, 999])
    done, said = [], []
    report = rk.run_ranking(_Router(), {n: {} for n in names}, names, now="2026-12-23T00:00:00Z", runs=1, deadline=100, clock=lambda: next(ticks), on_job=lambda n, e: done.append((n, bool(e["ranking"]))), progress=said.append)
    assert list(report) == ["job_a", "job_b"] and done == [("job_a", True), ("job_b", True)]
    assert any("time budget reached: 1 job(s) not started this run (job_c)" in s for s in said)
    assert list(rk.run_ranking(_Router(), {n: {} for n in names}, names, now="x", runs=1)) == names                  # no budget: every job, as before


def test_e2_the_rank_command_writes_the_order_after_each_job_so_a_stop_keeps_it(monkeypatch, tmp_path, capsys):
    import json
    from types import SimpleNamespace
    from contentintel.ai import commands as AC, ranking as rk
    names = ["job_a", "job_b"]
    monkeypatch.setattr(rk, "JOBS", tuple(names))
    _suite(monkeypatch, rk, names)
    seen = []

    def fake_save_state(*a, **k):
        path = tmp_path / "_shared" / rk.RANKINGS_FILE
        seen.append(sorted(json.loads(path.read_text())["jobs"]) if path.is_file() else [])
    monkeypatch.setattr(AC, "save_state", fake_save_state)
    real = rk.run_ranking

    def stop_after_first(*a, **k):                                                              # the run is stopped right after the first job (a cancel or a time limit)
        def on_job(n, e):
            k["on_job"](n, e)
            raise SystemExit("stopped")
        return real(*a, **{**k, "on_job": on_job})
    monkeypatch.setattr(rk, "run_ranking", stop_after_first)
    args = SimpleNamespace(jobs="all", only="", runs=1, apply=True, budget_minutes=0)
    store = SimpleNamespace(data_dir=str(tmp_path))
    with pytest.raises(SystemExit):
        AC._rank(args, {n: {} for n in names}, _Router(), None, None, None, store, "2026-12-23T00:00:00Z", "live", [])
    data = json.loads((tmp_path / "_shared" / rk.RANKINGS_FILE).read_text())
    assert list(data["jobs"]) == ["job_a"] and "job_a" in data["jobs_retest"]                          # what was measured before the stop is on disk
    assert "job_a: measured order written now (1 of 2 job(s) done)" in capsys.readouterr().out


def test_e2_the_workflow_budget_and_step_limit_end_before_the_jobs_limit():
    doc = yaml.safe_load((WF_DIR / "pool-retest.yml").read_text(encoding="utf-8"))
    job = doc["jobs"]["retest"]
    step = next(s for s in job["steps"] if s.get("name") == "Measure each job's providers")
    budget = float(step["run"].split("--budget-minutes ")[1].split(")")[0].split()[0])
    assert budget < step["timeout-minutes"] < job["timeout-minutes"]
    assert budget <= step["timeout-minutes"] - 30                                                      # room for the job that is running when the budget is reached
    save = next(s for s in job["steps"] if s.get("name") == "Save the measured order")
    assert save["if"] == "always() && inputs.apply"


def test_e2_the_cli_takes_the_budget():
    from contentintel import cli
    args = cli.build_parser().parse_args(["ai", "rank", "--budget-minutes", "290"])
    assert args.budget_minutes == 290 and cli.build_parser().parse_args(["ai", "rank"]).budget_minutes == 0


# ---- E3: no Apify account e-mail address in a public run log -----------------------------------------------------------------------------------------------------------

def test_e3_the_bounds_line_names_the_account_without_its_e_mail_unless_the_owner_turns_hiding_off():
    from contentintel import apify as A
    who = {"username": "acct_one", "email": "someone@example.com", "error": ""}
    assert A.identity_text(who, environ={}) == ""                                                  # ANSWERS J13 (owner decision 30 Dec 2026): by default the key number alone names it
    assert A.identity_text(who, environ={"APIFY_HIDE_ACCOUNT_EMAIL": "true"}) == ""
    assert A.identity_text(who, environ={"APIFY_HIDE_ACCOUNT_EMAIL": "false"}) == "account acct_one, someone@example.com"          # the owner's switch still names it when set to false
    assert A.identity_text({"username": "", "email": "someone@example.com", "error": ""}, environ={}) == ""
    assert A.identity_text({"username": "", "email": "", "error": "401"}, environ={}) == "account: could not be read (401)"


def test_e3_every_workflow_that_reads_apify_keys_passes_the_switch_on_by_default():
    import re
    for wf in sorted(WF_DIR.glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        steps = [s for j in (yaml.safe_load(text).get("jobs") or {}).values() for s in (j.get("steps") or [])]
        for step in steps:
            env = step.get("env") or {}
            if "APIFY_TOKEN_5" in env:
                assert env.get("APIFY_HIDE_ACCOUNT_EMAIL") == "${{ vars.APIFY_HIDE_ACCOUNT_EMAIL || 'true' }}", f"{wf.name}: {step.get('name')}"
        assert not re.search(r"APIFY_HIDE_ACCOUNT_EMAIL: .*'false'", text)


# ---- E4: a Reddit-through-Apify failure says first what every route answered -----------------------------------------------------------------------------------------

class _Pool:
    def __init__(self, answers):
        self.answers = answers

    def run(self, actor, payload, max_items=0, max_cost_usd=0):
        got = self.answers.get(actor)
        if isinstance(got, Exception):
            raise got
        return got or []


def test_e4_the_failure_leads_with_each_routes_answer_so_the_record_keeps_it(monkeypatch):
    from contentintel import session_live as SL
    from contentintel import acceptance as AC
    monkeypatch.setattr("contentintel.voice.reddit_session_tokens", lambda e: ["tok1", "tok2"])
    monkeypatch.setattr("contentintel.voice.reddit_refreshed_token", lambda e, http=None: ("", "Reddit's answer carried no new token_v2 cookie " + "x" * 300))
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    long_error = "Apify: HTTP 400: run-failed: Actor run did not succeed (run ID: R1, status: FAILED). (run R1 FAILED: the actor said: Invalid input - sessionToken has expired.) " + "detail " * 60
    pool = _Pool({SL.APIFY_PAGE_ACTORS["reddit"][0]: RuntimeError(long_error), "hyperbach/apify-reddit-api": RuntimeError("Apify: HTTP 402: not enough credit"), "aolmo/reddit-lite": []})
    with pytest.raises(Exception) as got:
        SL.apify_rows("reddit", "https://www.reddit.com/r/robes/", pool, environ={})
    msg = str(got.value)
    assert msg.startswith("every Reddit route through Apify failed: the token actor (trudax/reddit-scraper-lite) said 'Invalid input - sessionToken has expired.' for 2 stored session token(s)")
    kept = AC._clause_cut(msg, 700)
    assert "hyperbach/apify-reddit-api: RuntimeError: Apify: HTTP 402: not enough credit" in kept and "aolmo/reddit-lite: no usable post" in kept          # both no-login answers survive the 700-character record


def test_e4_other_platforms_and_a_read_that_works_are_unchanged(monkeypatch):
    from contentintel import session_live as SL
    monkeypatch.setattr("contentintel.voice.reddit_session_tokens", lambda e: ["tok1"])
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    post = {"record_type": "post", "id": "t3_p1", "title": "robes thread", "body": "good robe body text", "community": "robes", "url": "https://www.reddit.com/r/robes/comments/p1/x/", "score": 5}
    rows = SL.apify_rows("reddit", "https://www.reddit.com/r/robes/", _Pool({SL.APIFY_PAGE_ACTORS["reddit"][0]: [post]}), environ={})
    assert rows and rows[0]["actor"] == SL.APIFY_PAGE_ACTORS["reddit"][0]
    with pytest.raises(Exception) as got:
        SL.apify_rows("x", "https://x.com/acme", _Pool({SL.APIFY_PAGE_ACTORS["x"][0]: RuntimeError("Apify: HTTP 500")}), environ={})
    assert str(got.value).startswith("Apify could not read the page (") and "every Reddit route" not in str(got.value)


def test_e2_the_rank_command_turns_the_budget_into_a_deadline(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from contentintel.ai import commands as AC, ranking as rk
    seen = []
    monkeypatch.setattr(rk, "run_ranking", lambda *a, **k: seen.append(k["deadline"]) or {})
    monkeypatch.setattr(AC, "save_state", lambda *a, **k: None)
    store = SimpleNamespace(data_dir=str(tmp_path))
    for minutes in (290, 0):
        AC._rank(SimpleNamespace(jobs="all", only="", runs=1, apply=False, budget_minutes=minutes), {}, None, None, None, None, store, "now", "live", [])
    assert seen[0] is not None and seen[1] is None
