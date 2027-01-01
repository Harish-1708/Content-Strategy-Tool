"""ANSWERS I (29 Dec 2026, from the runs after the answers H upload and the owner's three decisions of 29 Dec). Every page, name, row and value here is made up.

I1  the saved-profile page's blue 'Continue' button, corrected from the debug files of Collect #134 and Acceptance #68 (its accessible name is 'Continue <name>'), and the log says which element was
    clicked and what the page showed after the click
I2  the Sessions check (and Acceptance) tries that Continue click for Instagram and Facebook before any REJECTED; a click that cannot happen keeps today's verdict
I3  the health run, the pool retest and the checks honour the owner's provider switches (Provider health #48 called groq after it was switched off)
I4  models whose own name says they read pictures may be measured for picture jobs (Pool retest #18)
I5  the rows named in the Brief's ideas box are checked in the pre-flight, in seconds (Brief #76)
I6  checks that ran out of time last time go last (Tests #1711)
I7  the files that catch a check run ON THEIR OWN first (Tests #1711: pytest ran them in folder order, so they were never first)
I8  a product the store no longer shows is archived automatically and restored when it is shown again (owner decision, 29 Dec)
I9  a blocked claim is checked against the store's own catalogue: kept when proven, dropped when not (owner decision on BR-0011, 29 Dec)
I10 rows with no brand are shown for review on every brand's Status tab, never filed under a brand (owner decision, 29 Dec)
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

from contentintel import browser as B

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "sabotage"))


# ---- I1 (corrected from the debug files of Collect #134 and Acceptance #68) -----------------------------------------------------------------------------------------------

import re
from html.parser import HTMLParser

FIXTURE = ROOT / "tests" / "fixtures" / "meta_saved_profile_page.html"


class _El:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.kids, self.own = tag, dict(attrs), parent, [], []

    def text(self):
        return " ".join([*self.own, *(k.text() for k in self.kids)]).strip()

    def name(self):
        return self.attrs.get("aria-label") or " ".join(self.text().split())


class _Tree(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.root = _El("root", {}, None)
        self.cur, self.all = self.root, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        el = _El(tag, attrs, self.cur)
        self.cur.kids.append(el)
        self.all.append(el)
        if tag not in ("input", "img", "br"):
            self.cur = el

    def handle_endtag(self, tag):
        if self.cur.parent is not None:
            self.cur = self.cur.parent

    def handle_data(self, data):
        if data.strip():
            self.cur.own.append(data.strip())


class _Found:
    def __init__(self, page, els):
        self.page, self.els = page, els

    def count(self):
        return len(self.els)

    @property
    def first(self):
        el, page = self.els[0], self.page
        return SimpleNamespace(click=lambda timeout=None: page.clicked(el), get_attribute=lambda n: el.attrs.get(n))


class HtmlPage:
    """A page answered from real HTML the way Playwright answers it: get_by_text matches an element's own text exactly, a role's accessible name is its aria-label (else its text), and the two
    attribute selectors the tool uses. A click is logged by the element's accessible name; `after` is the HTML the page shows once a button was clicked."""

    def __init__(self, html, after=None, url="https://www.instagram.example/"):
        self.tree, self.after, self.url, self.log, self.waited = _Tree(html), after, url, [], []

    def get_by_text(self, text, exact=False):
        return _Found(self, [e for e in self.tree.all if exact and text in e.own])

    def locator(self, selector):
        if selector == 'input[type="password"]':
            return _Found(self, [e for e in self.tree.all if e.tag == "input" and e.attrs.get("type") == "password"])
        m = re.fullmatch(r'\[role="button"\]\[aria-label(\^?)="([^"]*)"\]', selector)
        assert m, selector
        prefix, value = m.groups()
        return _Found(self, [e for e in self.tree.all if e.attrs.get("role") == "button" and (e.attrs.get("aria-label", "").startswith(value) if prefix else e.attrs.get("aria-label") == value)])

    def get_by_role(self, role, name="", exact=False):
        buttons = [e for e in self.tree.all if e.attrs.get("role") == role or (role == "button" and e.tag == "button")]
        if hasattr(name, "search"):
            return _Found(self, [e for e in buttons if name.search(e.name())])
        return _Found(self, [e for e in buttons if (e.name() == name if exact else name.lower() in e.name().lower())])

    def clicked(self, el):
        self.log.append(("clicked", el.name()))
        if self.after is not None:
            self.tree = _Tree(self.after)

    def wait_for_timeout(self, ms):
        self.waited.append(ms)


def _browser(page):
    b = B.PlaywrightBrowser.__new__(B.PlaywrightBrowser)
    b.page = page
    b.screenshot = lambda name: ""
    return b


PAGE = FIXTURE.read_text(encoding="utf-8")


def test_i1_on_the_real_page_structure_a_match_on_exactly_continue_finds_nothing_which_is_why_the_first_fix_was_wrong():
    page = HtmlPage(PAGE)
    assert page.get_by_role("button", name="Continue", exact=True).count() == 0                   # the accessible name is the whole label "Continue <name>"
    assert page.get_by_role("button", name=B._CONTINUE_NAME).count() == 1


def test_i1_the_saved_profiles_labelled_continue_button_is_clicked_and_never_the_heading_or_the_other_two():
    b = _browser(HtmlPage(PAGE))
    assert b.click_saved_profile("dummy.reader") is True
    assert b.page.log == [("clicked", "Continue dummy.reader")] and b.last_profile_click == "the 'Continue <saved name>' button"


def test_i1_the_one_profile_route_clicks_continue_when_the_label_carries_another_name_or_no_name_is_configured():
    other_label = PAGE.replace('aria-label="Continue dummy.reader"', 'aria-label="Continue Dummy Reader"')          # the label shows a display name, the heading the saved name
    b = _browser(HtmlPage(other_label))
    assert b.click_saved_profile("dummy.reader") is True and b.page.log == [("clicked", "Continue Dummy Reader")]
    assert b.last_profile_click == "the blue 'Continue' button of the one saved profile"
    b = _browser(HtmlPage(other_label))                                                           # Facebook: no name is configured
    assert b.click_saved_profile("") is True and b.page.log == [("clicked", "Continue Dummy Reader")]
    plain = PAGE.replace(' aria-label="Continue dummy.reader"', "")                              # a button with only the visible word
    b = _browser(HtmlPage(plain))
    assert b.click_saved_profile("") is True and b.page.log == [("clicked", "Continue")]


def test_i1_no_guess_two_profiles_another_profiles_page_or_a_continue_with_button():
    two = PAGE.replace("</div>\n</body>", '<div aria-label="Continue someone.else" role="button" tabindex="0"><span>Continue</span></div></div>\n</body>')
    b = _browser(HtmlPage(two))
    assert b.click_saved_profile("") is False and b.page.log == []                                # two Continue buttons and no name: nothing is clicked
    b = _browser(HtmlPage(two.replace('aria-label="Continue dummy.reader"', 'aria-label="Continue Dummy Reader"')))
    assert b.click_saved_profile("dummy.reader") is True and b.page.log == [("clicked", "dummy.reader")]          # with a name: the name row as before, never a guess between buttons
    b = _browser(HtmlPage(PAGE.replace("dummy.reader", "someone.else")))
    assert b.click_saved_profile("dummy.reader") is False and b.page.log == []                    # another saved profile: nothing is clicked
    google = PAGE.replace('aria-label="Continue dummy.reader"', 'aria-label="Continue with Google"').replace("<span>dummy.reader</span>", "<span>x</span>")
    b = _browser(HtmlPage(google))
    assert b.click_saved_profile("") is False and b.page.log == []
    for el in ("Use another profile", "Create new account"):
        assert all(name != el for _c, name in b.page.log)


def test_i1_the_log_names_the_element_and_what_the_page_showed_after_the_click_never_the_name(capsys):
    after = PAGE.replace("</body>", '<form><input type="password" name="password"></form></body>')
    b = _browser(HtmlPage(PAGE, after=after))
    b.click_saved_profile("dummy.reader")
    out = capsys.readouterr().out
    assert "saved profile: clicked the 'Continue <saved name>' button (ANSWERS I1)" in out
    assert "saved profile: after the click the page showed a password box" in out and "never types" in out and "dummy.reader" not in out
    assert b.page.waited == [5000] and b.last_profile_after.startswith("a password box")
    b = _browser(HtmlPage(PAGE, after=PAGE))
    b.click_saved_profile("dummy.reader")
    assert "after the click the page showed the same saved-profile page" in capsys.readouterr().out


def test_i1_in_collect_the_chain_still_clicks_once_and_reports_the_login_wall_when_the_site_still_refuses(monkeypatch):
    from contentintel import collectors as C
    import pytest
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "dummy_profile.1")                           # ANSWERS J12: the name comes only from the secret
    ig = {**B.load_browser_settings(str(ROOT / "browser.yaml"))["sites"]["instagram"], "one_capture": False}          # ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture with no Continue click; this proves the click for when the owner sets one_capture: false
    b = _browser(HtmlPage(PAGE.replace("dummy.reader", ig["saved_profile"]), after=PAGE.replace("dummy.reader", ig["saved_profile"])))
    b.open = lambda url: None
    b.wait = lambda s: None
    b.exists = lambda sels: any(s == "text=Use another profile" for s in sels)
    b.text = lambda sels: ""
    monkeypatch.setattr(C, "check_warning", lambda *a, **k: None)
    with pytest.raises(C.LoginWall):
        C.ensure_session(b, "instagram", ig, {"cookies": "x"})
    assert b.page.log == [("clicked", "Continue " + ig["saved_profile"])]


# ---- I2: the Continue click in the Sessions check (Instagram and Facebook) ---------------------------------------------------------------------------------------------------------

from contentintel import session_live as SL


class _ProofBrowser:
    """The collectors' browser as browser_proof sees it: the signs on the page, and the page after the saved profile's Continue was clicked."""

    def __init__(self, signs, after, clicks=True):
        self.signs, self.after_signs, self.clicks, self.url, self.page, self.shots, self.clicked = set(signs), set(after), clicks, "https://www.instagram.example/", SimpleNamespace(title=lambda: "Instagram"), [], []

    def open(self, url):
        pass

    def exists(self, selectors):
        return any(s in self.signs for s in selectors)

    def text(self, selectors):
        return ""

    def screenshot(self, name):
        self.shots.append(name)
        return ""

    def click_saved_profile(self, handle):
        self.clicked.append(handle)
        if self.clicks:
            self.signs = set(self.after_signs)
            self.last_profile_click, self.last_profile_after = "the 'Continue <saved name>' button", "a password box: the site asks for the password, which the tool never types"
        return self.clicks


def _opener(browser):
    class M:
        def __enter__(self):
            return browser

        def __exit__(self, *a):
            return False
    return lambda *a, **k: M()


def _session():
    return SimpleNamespace(browser_cookies_json=lambda: '[{"name": "sessionid", "value": "x", "domain": ".instagram.example", "path": "/"}]')


def _ig_proof(browser, cfg_path=None):
    spec = {"label": "Instagram"}
    return SL.browser_proof("instagram", spec, _session(), cfg_path=str(cfg_path or ROOT / "browser.yaml"), opener=_opener(browser), sleep=lambda s: None)


def _one_capture_off(tmp_path):
    """ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture with no Continue click; the I2 tests prove the click for when the owner sets one_capture: false."""
    path = tmp_path / "browser.yaml"
    path.write_text((ROOT / "browser.yaml").read_text(encoding="utf-8").replace("    one_capture: true\n", "    one_capture: false\n"), encoding="utf-8")
    return path


def test_i2_instagram_the_sessions_check_tries_continue_before_any_rejected_and_says_what_followed(monkeypatch, tmp_path):
    monkeypatch.setenv(SL.CONTINUE_CLICK_ENV, "1")
    off = _one_capture_off(tmp_path)
    wall = {"text=Use another profile"}
    b = _ProofBrowser(wall, {'a[href="/direct/inbox/"]'})
    got = _ig_proof(b, off)
    assert got["state"] == SL.ACCEPTED and "was clicked" in got["reason"] and "no password typed" in got["reason"] and len(b.clicked) == 1
    b = _ProofBrowser(wall, wall)
    got = _ig_proof(b, off)
    assert got["state"] == SL.REJECTED and "the 'Continue <saved name>' button was clicked and the site then showed its login page again" in got["reason"] and len(b.clicked) == 1
    att = SL._proof_attempt("INSTAGRAM_LOGIN_SESSION", None, got)
    line = " ".join(SL.proof_debug_lines("instagram", [att]))
    assert "instagram debug 1: instagram Continue click: clicked the 'Continue <saved name>' button; after the click the page showed a password box" in line


def test_i2_instagram_a_click_that_cannot_happen_keeps_todays_verdict(monkeypatch, tmp_path):
    off = _one_capture_off(tmp_path)
    wall = {"text=Use another profile"}
    b = _ProofBrowser(wall, wall, clicks=False)
    got = _ig_proof(b, off)
    assert got["state"] == SL.REJECTED and "Continue button was not found on the page, so nothing was clicked" in got["reason"]
    monkeypatch.setenv(SL.CONTINUE_CLICK_ENV, "0")
    b = _ProofBrowser(wall, {'a[href="/direct/inbox/"]'})
    got = _ig_proof(b, off)
    assert got["state"] == SL.REJECTED and b.clicked == [] and got["reason"].endswith("showed its login wall: the stored session was not accepted; capture a new one")


def _fb_check(tmp_path, continue_check):
    import base64
    from contentintel import services as SV
    from contentintel import sessions as S
    spec = S.PLATFORMS["facebook"]
    cookies = [{"name": n, "value": "V" * 20, "domain": ".facebook.com", "path": "/", "httpOnly": True, "secure": True, "expires": 1830000000} for n in spec["required"]]
    env = {spec["secret"]: base64.b64encode(json.dumps({"cookies": cookies, "origins": []}).encode()).decode()}

    def worker(argv, env=None, **kw):
        import subprocess
        job = json.loads(Path(argv[-2]).read_text(encoding="utf-8"))
        page = {"ok": False, "status": 200, "final_url": spec["login_url"], "html": f"<html>{spec['logged_out'][0]} " + "x " * 150 + "</html>", "text": "",
                "error": {"code": "UPSTREAM_BROKEN", "message": f"{spec['check_url']} shows only a login page"}}
        Path(argv[-1]).write_text(json.dumps({"ok": True, "results": [page for _ in job["items"]]}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")
    settings = SV.load_settings(None, str(tmp_path / "data"))
    return SL.check_platform("facebook", settings, "owner@example.com", sys.executable, environ=env, runner=worker, now="2026-12-29T06:00:00Z", ledger=None, continue_check=continue_check)


def test_i2_facebook_no_rejected_before_the_continue_click_and_a_click_that_lets_it_in_is_accepted(tmp_path):
    seen = []
    ok = lambda p, spec, session: seen.append(p) or {"state": "ok", "said": "the blue 'Continue' button of the one saved profile was clicked and the site then showed a logged-in page", "evidence": {"continue_click": {"tried": True, "clicked": "the blue 'Continue' button of the one saved profile", "state_after": "ok"}}}
    row = _fb_check(tmp_path, ok)
    assert seen == ["facebook"] and row["state"] == SL.ACCEPTED and "one Continue click (no password typed)" in row["reason"]
    assert row["debug_lines"] == ["facebook Continue click: clicked the blue 'Continue' button of the one saved profile; then judged: ok"]
    refused = lambda p, spec, session: {"state": "login_wall", "said": "the blue 'Continue' button of the one saved profile was clicked and the site then showed its login page again (a password box)", "evidence": {}}
    row = _fb_check(tmp_path, refused)
    assert row["state"] == SL.REJECTED and "was clicked and the site then showed its login page again" in row["reason"] and "capture a new one" in row["reason"]


def test_i2_facebook_when_the_click_cannot_be_tried_the_verdict_is_exactly_todays(tmp_path, monkeypatch):
    before = _fb_check(tmp_path, lambda p, spec, session: None)
    assert before["state"] == SL.REJECTED and "Continue" not in before["reason"]
    row = _fb_check(tmp_path, None)                                                               # the Tests runner switches the real browser off: the default check stays out of the way
    assert row["state"] == SL.REJECTED and row["reason"] == before["reason"]


def test_i2_facebook_check_in_the_collectors_browser_clicks_the_one_saved_profile_and_judges_by_the_same_markers(monkeypatch):
    from contentintel import sessions as S
    logged_in = "<html>" + S.PLATFORMS["facebook"]["logged_in"][0] + " home " + "feed item " * 40 + "</html>"

    class FbBrowser:
        url = "https://www.facebook.com/"

        def __init__(self, lets_in):
            self.lets_in, self.clicked, self.shots, self.state = lets_in, [], [], "chooser"

        def open(self, url):
            pass

        def html(self):
            return logged_in if self.state == "in" else "<html>Use another profile Create new account Log in to Facebook " + "x " * 120 + "</html>"

        def screenshot(self, name):
            self.shots.append(name)

        def click_saved_profile(self, handle):
            self.clicked.append(handle)
            self.state = "in" if self.lets_in else "chooser"
            self.last_profile_click = "the blue 'Continue' button of the one saved profile"
            return True
    sess = SimpleNamespace(browser_cookies_json=lambda: '[{"name": "c_user", "value": "1", "domain": ".facebook.com", "path": "/"}]')
    for lets_in, want in ((True, "ok"), (False, "login_wall")):
        b = FbBrowser(lets_in)
        got = SL.facebook_continue_check("facebook", {"label": "Facebook"}, sess, cfg_path=str(ROOT / "browser.yaml"), opener=_opener(b), sleep=lambda s: None)
        assert got["state"] == want and b.clicked == [""] and b.shots == ["sessions-check-facebook-after-continue"]          # no name configured: the one-profile route
    monkeypatch.setenv(SL.CONTINUE_CLICK_ENV, "0")
    assert SL.facebook_continue_check("facebook", {"label": "Facebook"}, sess, opener=_opener(FbBrowser(True)), sleep=lambda s: None)["state"] == "off"


# ---- I3 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_i3_a_provider_the_owner_switched_off_is_never_routed_and_says_why():
    from contentintel.ai import registry as R
    reg = R.load_registry(str(ROOT / "ai_providers.yaml"))
    pid = next(p for p, prov in reg.providers.items() if prov.enabled and not prov.retired)
    import dataclasses
    off = dataclasses.replace(reg, owner_off=frozenset({pid}))
    ok, why = off.eligibility(pid, "public")
    assert ok is False and why == f"switched off by the owner (services.ai_gateway.channels.{pid})"
    assert reg.eligibility(pid, "public")[1] != why                                                # nothing switched off: unchanged


def test_i3_the_switches_are_read_from_the_controls_file_the_sheet_writes(tmp_path):
    from contentintel.ai import commands as AC
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "controls.json").write_text(json.dumps({"values": {"services.ai_gateway.channels.groq": False}, "history": []}))
    assert AC.owner_switched_off(tmp_path) == frozenset({"groq"})
    (tmp_path / "_shared" / "controls.json").write_text(json.dumps({"values": {}, "history": []}))
    assert AC.owner_switched_off(tmp_path) == frozenset()


def test_i3_every_live_ai_command_but_the_connection_test_applies_them():
    src = (ROOT / "contentintel" / "ai" / "commands.py").read_text(encoding="utf-8")
    body = src.split("def build_stack(", 1)[1].split("\ndef ", 1)[0]
    assert 'if mode == "live" and getattr(args, "action", "") != "connect":' in body and "owner_off=frozenset(off)" in body
    assert 'notes.append(f"SKIPPED: {pid}: switched off by the owner' in src                      # the provider table reads DISABLED: switched off by the owner


# ---- I4 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_i4_a_model_named_as_a_vision_model_may_be_measured_for_pictures():
    from contentintel.ai import provider_health as PH
    for mid in ("Qwen2.5-VL-72B-Instruct", "glm-4.6v-flash", "nvidia/nemotron-3.5-super-vl:free", "llama-3.2-11b-vision-instruct"):
        assert PH.sees_pictures(mid) and "vision" in PH.R_model(mid).capabilities, mid
    for mid in ("gpt-oss-20b", "Qwen3.5-9B", "Olala-v1.0-mini-7A1B", "DeepSeek-V4.1-Flash-1017", "gemma-4-26b-a4b"):
        assert not PH.sees_pictures(mid) and PH.R_model(mid).capabilities == ("text",), mid


def test_i4_the_kilo_vl_model_is_listed_as_reading_pictures():
    prov = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))["providers"]["kilo"]
    model = next(m for m in prov["models"] if m["id"] == "nvidia/nemotron-3.5-super-vl:free")
    assert model["capabilities"] == ["text", "vision"]


# ---- I5 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _preflight(monkeypatch, ideas, decisions):
    from contentintel import cli
    bank = {"items": {"IB-0001": {"id": "IB-0001", "state": "kept", "score": 7}, "IB-0002": {"id": "IB-0002", "state": "removed", "removed_reason": "from a brand you chose to skip"}}, "next": 3}
    monkeypatch.setattr(cli.sheets_mod, "fetch_decisions", lambda *a, **k: decisions)
    store = SimpleNamespace(read_ideabank=lambda slug: bank)
    args = SimpleNamespace(include_maybe=False, request="", ideas=ideas, propose=3)
    return cli._brief_preflight(args, store, SimpleNamespace(slug="brandx"), "{}", {})


def test_i5_a_named_row_that_cannot_be_used_stops_the_brief_in_the_pre_flight(monkeypatch, capsys):
    decisions = {"IB-0001": {"decision": "Use"}, "IB-0002": {"decision": "Use"}}
    assert _preflight(monkeypatch, "IB-0002", decisions) == 1
    out = capsys.readouterr().out
    assert "IB-0002 was removed from the Idea Bank" in out and "STOPPED before anything was spent: none of the Idea Bank rows named in the ideas box can be used" in out
    assert _preflight(monkeypatch, "IB-0001", decisions) == 0 and "1 of 1 used (IB-0001)" in capsys.readouterr().out
    assert _preflight(monkeypatch, "", decisions) == 0                                             # a blank box: every approved row, as before


def test_i5_the_workflow_passes_the_ideas_box_to_the_pre_flight():
    wf = yaml.safe_load((ROOT / ".github/workflows/brief.yml").read_text(encoding="utf-8"))
    step = next(s for s in wf["jobs"]["brief"]["steps"] if str(s.get("name", "")).startswith("Pre-flight"))
    assert step["env"]["PRE_IDEAS"] == "${{ inputs.ideas }}" and 'pre+=(--ideas "$PRE_IDEAS")' in step["run"]


# ---- I6 / I7 -------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_i6_checks_that_ran_out_of_time_go_last_and_none_is_dropped(tmp_path):
    import run_sabotage as RS
    queue = [("a", 1), ("b", 2), ("c", 3), ("d", 4)]
    got = RS.slow_last(queue, {"a", "c"}, {"c": "tests/x.py"})                                    # c has a known catcher: not demoted
    assert got == [("b", 2), ("c", 3), ("d", 4), ("a", 1)] and sorted(got) == sorted(queue)
    path = tmp_path / "slow_checks.json"
    path.write_text(json.dumps(["a", 3, "c"]))
    assert RS.load_slow_checks(path) == ["a", "c"] and RS.load_slow_checks(tmp_path / "none.json") == []
    RS.write_slow_checks([("a", "TIMEOUT", "", ""), ("b", "CAUGHT", "", ""), ("c", "SURVIVED", "", "")], tmp_path / "out" / "slice.json")
    assert json.loads((tmp_path / "out" / "slow_checks.json").read_text()) == {"timeout": ["a"], "caught": ["b"]}


def test_i6_the_runner_and_the_catch_map_job_use_the_list():
    src = (ROOT / "tests/sabotage/run_sabotage.py").read_text(encoding="utf-8")
    assert "    queue = slow_last(queue, slow, CATCH_MAP)" in src and 'write_slow_checks(results, os.environ.get("SABOTAGE_SLICE_JSON"))' in src
    wf = (ROOT / ".github/workflows/sabotage-catch-map.yml").read_text(encoding="utf-8")
    assert 'slow -= {x for x in data.get("caught") or []' in wf and "slow -= set(merged)" in wf and "git add tests/sabotage/slow_checks.json" in wf
    assert all(isinstance(x, str) for x in json.loads((ROOT / "tests/sabotage/slow_checks.json").read_text()))


def test_i7_the_catching_file_runs_on_its_own_first_so_the_folder_order_cannot_bury_it(tmp_path, monkeypatch):
    import run_sabotage as RS
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n")
    (tmp_path / "tests" / "test_z.py").write_text("def test_z():\n    assert 0\n")
    monkeypatch.delenv("SABOTAGE_TESTS", raising=False)
    monkeypatch.setattr(RS, "related_tests", lambda workdir, rel: [])
    monkeypatch.setattr(RS, "word_tests", lambda workdir, old: [])
    monkeypatch.setitem(RS.CATCH_MAP, "m1", "tests/test_z.py")
    code, tail = RS.run_tests(tmp_path, "contentintel/x.py", mid="m1")                            # a REAL pytest: the old single call ran test_a first ('1 failed, 1 passed')
    assert code != 0 and tail.startswith("1 failed in") and RS.LAST_OUTPUT["m1"] == "tests/test_z.py"


def test_i7_the_whole_suite_runs_only_when_the_first_files_miss_and_in_the_time_left(monkeypatch, tmp_path):
    import run_sabotage as RS
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw["timeout"]))
        return SimpleNamespace(returncode=0 if len(calls) == 1 else 1, stdout="FAILED tests/test_q.py::t - x\n1 failed", stderr="")
    monkeypatch.setattr(RS.subprocess, "run", fake)
    monkeypatch.setattr(RS, "first_tests", lambda *a: ["tests/test_p.py"])
    monkeypatch.delenv("SABOTAGE_TESTS", raising=False)
    code, _tail = RS.run_tests(tmp_path, "contentintel/x.py", timeout=1800, mid="m2")
    assert code == 1 and calls[0][0][-1] == "tests/test_p.py" and "tests" not in calls[0][0] and calls[1][0][-1] == "tests" and 60 <= calls[1][1] <= 1800
    calls.clear()
    monkeypatch.setattr(RS, "first_tests", lambda *a: [])
    RS.run_tests(tmp_path, timeout=3600)                                                          # the clean copy: one whole-suite run, as before
    assert len(calls) == 1 and calls[0][0][-1] == "tests" and calls[0][1] == 3600


# ---- I8 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _rec(pid, title):
    return {"product_id": pid, "title": title, "handle": title.lower().replace(" ", "-"), "content_hash": "h" + pid, "in_stock": True, "variants": [], "status": "active", "flags": [], "excluded": False,
            "category": "", "family": "", "readiness": {"state": "ready"}, "tags": [], "facts": {}, "images": [], "option_names": [], "body_text": ""}


def test_i8_a_product_the_store_no_longer_shows_is_archived_automatically_and_comes_back_by_itself(monkeypatch):
    from contentintel import diff as D
    from contentintel import sync as S
    monkeypatch.delenv("CATALOGUE_AUTO_ARCHIVE", raising=False)
    prev = {"1": _rec("1", "Model Navy"), "2": _rec("2", "Model Grey")}
    _events, reg = D.diff_snapshots({}, prev, {}, "2026-12-01T00:00:00Z", initial=True)
    _events, reg = D.diff_snapshots(prev, {"2": prev["2"]}, reg, "2026-12-02T00:00:00Z")
    assert reg["1"]["presence"] == "suspected_removed"
    done = S.auto_archive(reg, "2026-12-02T00:00:00Z") if S.auto_archive_on() else []
    assert done == [{"product_id": "1", "title": "Model Navy"}] and reg["1"]["presence"] == "confirmed_removed" and reg["1"]["confirmed_by"].startswith("automatic:")
    assert D.pending_removals(reg) == []                                                           # nothing waits for a person
    changed = S.update_catalogue_status(reg, {"2": prev["2"]}, {}, "2026-12-02T00:00:00Z")
    assert changed["1"][1] == "dormant" and changed["1"][2].startswith("archived automatic: no longer shown")
    events, reg = D.diff_snapshots({"2": prev["2"]}, prev, reg, "2026-12-03T00:00:00Z")           # shown again: restored, nothing was ever deleted
    assert reg["1"]["presence"] == "present" and any(e["type"] == "returned" for e in events) and set(reg) == {"1", "2"}


def test_i8_the_switch_and_the_report_line(monkeypatch):
    from contentintel import sync as S
    monkeypatch.setenv("CATALOGUE_AUTO_ARCHIVE", "off")
    assert S.auto_archive_on() is False
    monkeypatch.delenv("CATALOGUE_AUTO_ARCHIVE")
    assert S.auto_archive_on() is True                                                             # ON by default
    res = S.SyncResult(brand="b", state="ok", gate=SimpleNamespace(status="pass", reasons=[], count=1), count=1, auto_archived=[{"product_id": "9", "title": "Model Navy"}])
    assert "archived automatically: Model Navy (id 9): the store no longer shows it; kept, never deleted, restored automatically if it is shown again" in S.format_report(res, None, "2026-12-03T00:00:00Z", {})
    assert "auto = auto_archive(registry, now) if auto_archive_on() else []" in (ROOT / "contentintel/sync.py").read_text(encoding="utf-8")


# ---- I9 ------------------------------------------------------------------------------------------------------------------------------------------------------------------

PRODUCTS = {"model": {"title": "Model - Navy", "product_type": "Overalls", "body_text": "A soft blend of 95% organic cotton, 5% spandex.", "tags": [], "variants": [{"options": {"Color": "Navy", "Size": "M"}, "price": 89.0}, {"options": {"Color": "Midnight Black"}, "price": 89.0}]}}


def test_i9_a_claim_is_proven_only_when_every_figure_and_name_is_in_the_catalogue():
    from contentintel import brief as BR
    ok, why = BR.catalogue_supports("Brandx are overalls in Navy and Midnight Black at $89, with 95% cotton, 5% spandex.", PRODUCTS, ["Brandx"])
    assert ok and "$89" in why
    assert BR.catalogue_supports("Brandx cost $9 and are 15% wool.", PRODUCTS, ["Brandx"]) == (False, "the store's own catalogue does not show $9, 15%")
    assert BR.catalogue_supports("Brandx were seen on Shark Tank.", PRODUCTS, ["Brandx"])[0] is False
    assert BR.catalogue_supports("They are comfy.", PRODUCTS)[0] is False                         # nothing to check: dropped, never kept on a guess
    assert BR.catalogue_supports("In Navy at $89.", {})[0] is False


class _Reg:
    def __init__(self, blocked):
        self.blocked = blocked

    def gate(self, text):
        return {"findings": [{"result": "BLOCKED", "sentence": s, "claim": "cl-1", "why": "the ledger says conflicted"} for s in self.blocked if s in text]}


def test_i9_a_proven_blocked_claim_stays_and_an_unproven_one_is_dropped():
    from contentintel import brief as BR
    good, bad = "Brandx overalls come in Navy at $89.", "Brandx won an award in 2019."
    brief = {"key_message": f"{good} {bad}", "concepts": []}
    notes = BR.hold_unverified_claims(brief, _Reg([good, bad]), True, products=PRODUCTS, brand_words=["Brandx"])
    assert good in brief["key_message"] and bad not in brief["key_message"]
    assert brief["claims_checked"][0]["sentence"] == good and brief["held_claims"][0]["sentence"] == bad and "dropped (owner rule 29 Dec 2026)" in brief["held_claims"][0]["why"]
    assert any("checked against the store's own catalogue and kept" in n for n in notes) and any("blocked claim dropped from the brief" in n for n in notes)
    assert [v for v in BR.gate_violations(brief, _Reg([good, bad])) if v["severity"] == "error"] == []          # the kept one is not blocked again; the dropped one is gone


def test_i9_without_a_catalogue_the_old_rule_stands():
    from contentintel import brief as BR
    brief = {"key_message": "Brandx won an award in 2019.", "concepts": []}
    BR.hold_unverified_claims(brief, _Reg(["Brandx won an award in 2019."]), True)
    assert brief["key_message"] == "Brandx won an award in 2019." and BR.gate_violations(brief, _Reg(["Brandx won an award in 2019."]))[0]["severity"] == "error"


# ---- I10 -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_i10_rows_with_no_brand_are_listed_for_review_and_never_filed_under_a_brand(tmp_path):
    from contentintel import sheets as SH
    assert SH.shared_rows_review(tmp_path) == ""
    area = tmp_path / "_shared" / "agent_reach"
    area.mkdir(parents=True)
    items = [{"handle": f"Channel {n}", "title": f"Video {n}", "url": f"https://video.example/{n}"} for n in range(7)]
    (area / "collected.jsonl").write_text(json.dumps({"items": items}) + "\n")
    line = SH.shared_rows_review(tmp_path)
    assert line.startswith("7 waiting for your review (agent_reach 7): Channel 0: Video 0; ") and "; ..." in line and "none is filed under a brand by itself" in line
    assert (area / "collected.jsonl").read_text() == json.dumps({"items": items}) + "\n"           # read only


def test_i10_the_status_tab_carries_the_row():
    src = (ROOT / "contentintel/sheets.py").read_text(encoding="utf-8")
    assert '["Rows with no brand", shared_rows_review(store.data_dir) or 0],' in src.split("def _status_rows(", 1)[1].split("\ndef ", 1)[0]


# ---- I12: the 10 modules the wiring audit called untraced; I13: the 6 functions nothing used -------------------------------------------------------------------------------

UNTRACED_28_DEC = ("batch2_cli", "browser", "collectors", "engines", "formulas", "openmontage", "remotion_render", "storyboard_render", "transcribe", "voice")
REMOVED_29_DEC = (("seo_port", "dumps"), ("agent_reach_remote", "dumps"), ("offers", "_numbers"), ("dup_judge", "dump"), ("youtube_collect", "utc_now"), ("sessions", "Session._key_names"))


_AUDIT = []


def _audit_rows():
    from contentintel import wiring_audit as W
    if not _AUDIT:                                                                              # one audit for these tests (it parses every file of the package)
        for c in (W._CACHE, W._AST, W._GRAPH):
            c.clear()
        _AUDIT.append(W.audit()[0])
    return W, _AUDIT[0]


def test_i12_all_ten_modules_have_a_live_caller_so_none_is_removed():
    W, rows = _audit_rows()
    got = {r[0]: r for r in rows}
    for name in UNTRACED_28_DEC:
        assert got[name][1] == "WIRED" and got[name][2] != "-", name


def test_i12_each_module_is_looked_for_where_its_live_run_really_writes():
    W, rows = _audit_rows()
    away = W.elsewhere_writers(rows)
    assert set(away) == {"browser", "engines", "remotion_render", "storyboard_render", "transcribe"}
    assert "debug artifact" in " ".join(away["browser"]) and "Groq Whisper" in " ".join(away["transcribe"])
    assert W.FEATURE_TRACES["collectors"][0] == "_shared/collector_health.json" and W.FEATURE_TRACES["voice"][0] == "{brand}/extras/voice.json"
    assert W.REPO_TRACES["formulas"][0] == "contentintel/data/formulas/VERSION.json"
    claimed = {r[0] for r in rows if r[0] in W.FEATURE_TRACES or r[0] in W.REPO_TRACES or W._derived_trace_names(r[0])}
    assert not claimed & set(away) and {"batch2_cli", "collectors", "formulas", "openmontage", "voice"} <= claimed


def test_i12_a_file_named_at_run_time_is_found_by_its_fixed_end(tmp_path):
    import datetime as dt
    W, _rows = _audit_rows()
    data = tmp_path / "data"
    (data / "brand" / "extras").mkdir(parents=True)
    (data / "brand" / "extras" / "openmontage_run_history.jsonl").write_text('{"brief": "BR-1"}\n{"brief": "BR-2"}\n', encoding="utf-8")
    state, why, row = W.trace_status("openmontage", data, now=dt.datetime.now(dt.timezone.utc))
    assert state == "TRACED" and row[0].endswith("openmontage_run_history.jsonl")
    assert W.trace_status("openmontage", tmp_path / "empty-but-there", now=dt.datetime.now(dt.timezone.utc))[0] == "NONE"


def test_i12_a_trace_kept_in_the_repository_is_checked_there_and_must_hold_a_record(tmp_path, monkeypatch):
    import datetime as dt
    W, _rows = _audit_rows()
    (tmp_path / "data").mkdir()
    (tmp_path / "v").mkdir()
    monkeypatch.setitem(W.REPO_TRACES, "formulas", (str(tmp_path / "v" / "VERSION.json"), "x"))          # an absolute path stands in for the repository's own file
    (tmp_path / "v" / "VERSION.json").write_text('{"checked_at": "2026-12-28", "files": {"a": "1"}}', encoding="utf-8")
    now = dt.datetime.now(dt.timezone.utc)
    assert W.trace_status("formulas", tmp_path / "data", now=now)[0] == "TRACED"
    (tmp_path / "v" / "VERSION.json").write_text('{"checked_at": ""}', encoding="utf-8")                  # an empty shell is not a trace
    assert W.trace_status("formulas", tmp_path / "data", now=now)[0] == "INVALID"


def test_i12_the_summary_names_what_is_kept_outside_data_and_what_still_has_no_trace(tmp_path):
    W, rows = _audit_rows()
    line = W.trace_summary(rows, tmp_path)
    assert "written outside data/ by design (not counted): browser" in line and "untraced: " in line


def test_i13_the_six_functions_nothing_used_are_gone_and_the_allow_list_has_no_stale_entry():
    import importlib
    W, _rows = _audit_rows()
    for mod, qual in REMOVED_29_DEC:
        m = importlib.import_module(f"contentintel.{mod}")
        obj = m
        for part in qual.split("."):
            obj = getattr(obj, part, None)
        assert obj is None, f"{mod}.{qual}"
    dead = W.dead_functions()
    assert not any((d[0], d[1]) in REMOVED_29_DEC for d in dead)
    assert W.allow_list_problems(dead) == []
    left = sorted(f"{d[0]}.{d[1]}" for d in dead if d[3] != "TEST-ONLY")                          # 8 'nothing uses' on 28 Dec; the 2 kept are called by test-only code (services.unregister_purpose, the ai.smoke group)
    assert left == []                                                                            # ANSWERS K FINAL (31 Dec 2026): observatory.config.unregister_purpose was deleted with services.unregister_purpose (owner-approved). ANSWERS K (31 Dec 2026): the ai.smoke group is wired (its live call is now a plain import the audit sees)


# ---- I14 (the check of the developer's review, 29 Dec 2026): a saved-profile page whose account name is not recognised is never uploaded ------------------------------------

def _debug_page(tmp_path, html, mask):
    d = tmp_path / "debug" / "sessions-proof"
    d.mkdir(parents=True)
    (d / "page.html").write_text(html, encoding="utf-8")
    (d / "page.png").write_bytes(b"\\x89PNG fake")
    (d / "page.mask.json").write_text(json.dumps(mask), encoding="utf-8")
    return d


def test_i14_the_names_of_every_shape_are_found_on_the_continue_button():
    from contentintel.debug_scrub import account_names
    for name in ("Jane Doe", "Mary Ann Lee", "J. R. Smith", "Zoe Muller-Ortiz", "Lea Durand", "Ana Silva", "Li Xiaolong"):
        html = f'<div aria-label="Continue {name}" role="button"><span>Continue</span></div><span>{name}</span><div>Use another profile</div>'
        assert name in account_names(html, environ={}), name
    for name in ("Jos\\u00e9 \\u00c1lvarez", "\\u674e\\u5c0f\\u9f99", "\\u0410\\u043d\\u043d\\u0430 \\u041f\\u0435\\u0442\\u0440\\u043e\\u0432\\u0430"):          # accents, Chinese, Russian
        html = f'<div aria-label="Continue {name}" role="button"><span>Continue</span></div>'
        assert name in account_names(html, environ={}), name


def test_i14_a_saved_profile_page_with_no_recognised_name_leaves_out_its_picture_and_its_text(tmp_path):
    from contentintel.debug_scrub import scrub_tree
    unnamed = '<span>Jo</span><div aria-label="Continue" role="button">Continue</div><div aria-label="Use another profile" role="button">Use another profile</div>'
    d = _debug_page(tmp_path, unnamed, {"masking": "on", "account_names_found": 0, "masked_elements": 2, "still_visible": 0})          # only the picture was blurred: the name was not found
    lines = []
    counts = scrub_tree(tmp_path / "debug", environ={}, out=lines.append)
    assert not (d / "page.png").exists() and not (d / "page.html").exists()
    assert counts["account_pictures_left_out"] == 1 and "whose account name was not recognised" in lines[0]


def test_i14_a_recognised_and_blurred_saved_profile_page_and_any_other_page_are_kept_as_before(tmp_path):
    from contentintel.debug_scrub import scrub_tree
    named = '<span>Jane Doe</span><div aria-label="Continue Jane Doe" role="button">Continue</div><div>Use another profile</div>'
    d = _debug_page(tmp_path, named, {"masking": "on", "account_names_found": 1, "masked_elements": 3, "still_visible": 0})
    scrub_tree(tmp_path / "debug", environ={}, out=lambda *_: None)
    assert (d / "page.png").exists() and "Jane Doe" not in (d / "page.html").read_text(encoding="utf-8")
    other = tmp_path / "other"
    o = _debug_page(other, "<html><p>Meta Ads library, no results</p></html>", {"masking": "off"})
    scrub_tree(other / "debug", environ={}, out=lambda *_: None)
    assert (o / "page.png").exists() and (o / "page.html").exists()
