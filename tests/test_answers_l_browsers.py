"""ANSWERS L (1 Jan 2027, owner requirement): the browser choice when a workflow is started (auto, chrome, lightpanda, obscura, agent-browser), its effect on public pages (engines.py) and on
logged-in pages (logged_in_lanes.py), the one line per run, the per-engine proof record with 'not proven', and the `browser` box on every workflow that opens a browser. Fakes only: no real browser runs here."""
import json
import re
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF_DIR = ROOT / ".github" / "workflows"
OPTIONS = ["auto", "chrome", "lightpanda", "obscura", "agent-browser"]
BROWSER_WORKFLOWS = ("acceptance", "brief", "collect", "observatory", "request", "research-tools", "research", "stage-tools")
AUTO_CHAIN = ["agent_browser", "lightpanda", "chrome"]
COOKIES = json.dumps([{"name": "sessionid", "value": "made-up-value-1", "domain": ".example-social.test", "path": "/"}, {"name": "csrftoken", "value": "made-up-value-2", "domain": ".example-social.test", "path": "/"}])
PAGE = "<html><head><title>Made-up shop</title></head><body>" + " ".join(f"word{i}" for i in range(400)) + "</body></html>"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    from contentintel import engine_choice as EC, engines as EN, logged_in_lanes as LL
    monkeypatch.delenv("CONTENTINTEL_BROWSER", raising=False)
    del EC._ANNOUNCED[:]
    EN.STATS.clear()
    LL.STATS.clear()
    yield
    del EC._ANNOUNCED[:]
    LL.STATS.clear()


def _which(engine):
    cmd = str(engine.get("command") or "")
    for key, name in (("agent-browser-read", "agent_browser"), ("lightpanda", "lightpanda"), ("obscura", "obscura"), ("chrome-dump", "chrome")):
        if key in cmd:
            return name
    return cmd or "?"


def _fake_engines(monkeypatch, good=(), asked=None):
    """bakeoff.run_engine replaced: engines named in `good` give a real page, every other engine fails with its own made-up reason."""
    from contentintel import bakeoff

    def fake(engine, url, clock=None, runner=None):
        name = _which(engine)
        if asked is not None:
            asked.append(name)
        return (PAGE, 0.5, "") if name in good else (None, 0.3, f"{name} made-up failure")
    monkeypatch.setattr(bakeoff, "run_engine", fake)


def _chain(choice=None):
    from contentintel import engines as EN
    return EN.load_chain(str(ROOT / "bakeoff.yaml"), choice=choice)


# ---- B: the helper -----------------------------------------------------------------------------------------------------------------------------------

def test_the_choice_is_auto_by_default_and_an_unknown_value_is_auto_with_a_plain_line():
    from contentintel import engine_choice as EC
    assert EC.current({}) == ("auto", "")
    assert EC.current({"CONTENTINTEL_BROWSER": ""}) == ("auto", "")
    for v in OPTIONS:
        assert EC.current({"CONTENTINTEL_BROWSER": v}) == (v, "")
    assert EC.current({"CONTENTINTEL_BROWSER": "Agent_Browser"})[0] == "agent-browser"
    value, note = EC.current({"CONTENTINTEL_BROWSER": "netscape"})
    assert value == "auto" and "'netscape' is not one of auto, chrome, lightpanda, obscura, agent-browser, so auto is used" in note


# ---- B: public pages -----------------------------------------------------------------------------------------------------------------------------------

def test_auto_keeps_the_public_chain_exactly(monkeypatch):
    from contentintel import engines as EN
    for chain, _ in (_chain(), _chain("auto")):
        assert [n for n, _ in chain] == AUTO_CHAIN and not EN.is_forced(chain) and not any(e.get("forced") for _, e in chain)
    monkeypatch.setenv("CONTENTINTEL_BROWSER", "auto")
    assert [n for n, _ in _chain()[0]] == AUTO_CHAIN
    monkeypatch.setenv("CONTENTINTEL_BROWSER", "made-up-engine")                                     # an unknown value is auto too
    assert [n for n, _ in _chain()[0]] == AUTO_CHAIN
    asked = []
    _fake_engines(monkeypatch, good={"chrome"}, asked=asked)
    monkeypatch.setattr(EN, "completeness_cfg", lambda path=None: {"enabled": False})
    r = EN.read_page("https://shop.example.test/", _chain("auto")[0], 100)
    assert r["engine"] == "chrome" and r["fell_back"] and "forced" not in r and asked[0] == "agent_browser" and asked[-1] == "chrome"     # today's fall-back, unchanged


@pytest.mark.parametrize("value,engine", [("chrome", "chrome"), ("lightpanda", "lightpanda"), ("obscura", "obscura"), ("agent-browser", "agent_browser")])
def test_a_named_engine_is_forced_alone_and_a_failure_is_its_own_honest_result(monkeypatch, value, engine):
    from contentintel import engines as EN
    monkeypatch.setattr(EN, "BREAKER_ON", True)                                                     # the breaker is on as in a normal run: a forced engine must still be asked every time
    chain, floor = _chain(value)
    assert [n for n, _ in chain] == [engine] and EN.is_forced(chain)
    if engine == "obscura":
        assert "obscura fetch" in chain[0][1]["command"]                                           # out of the chain as NO-GO, but the owner can test it
    monkeypatch.setenv("CONTENTINTEL_BROWSER", value)
    assert [n for n, _ in _chain()[0]] == [engine]                                                   # read from the environment the workflow sets
    asked = []
    _fake_engines(monkeypatch, good=set(AUTO_CHAIN + ["obscura"]) - {engine}, asked=asked)          # every OTHER engine would answer: none of them may be used
    for _ in range(3):                                                                               # the breaker does not stop a forced engine: every page is asked of it
        r = EN.read_page("https://shop.example.test/p", chain, 100)
        assert r["engine"] == "" and r["html"] == "" and r.get("forced") is True and not r["fell_back"]
        assert [t["engine"] for t in r["tried"]] == [engine]
    assert set(asked) == {engine} and len(asked) >= 3
    text = EN.describe(r)
    assert text.startswith(f"not read: the browser choice forced {engine} only and it failed ({engine} made-up failure)") and "no other engine was tried" in text
    asked.clear()
    _fake_engines(monkeypatch, good={engine}, asked=asked)
    monkeypatch.setattr(EN, "completeness_cfg", lambda path=None: {"enabled": True, "ratio": 1.5, "min_gap": 100})
    ok = EN.read_page("https://shop.example.test/p", chain, 100)
    assert ok["engine"] == engine and asked == [engine] and "rule" not in ok                        # no completeness probe by another engine
    assert EN.describe(ok).startswith(f"read by {engine} in 0.5 s (forced by the browser choice")


def test_the_forced_engine_proof_reads_with_that_engine_alone(monkeypatch, tmp_path):
    from contentintel import engines as EN
    monkeypatch.setenv("CONTENTINTEL_BROWSER", "obscura")
    _fake_engines(monkeypatch, good={"chrome", "lightpanda"})
    said = []
    ok, _ = EN.run_proof(["https://a.example.test/", "https://b.example.test/"], str(ROOT / "bakeoff.yaml"), out=said.append, debug_dir=str(tmp_path))
    assert ok is False
    assert any(s == "engine-proof: obscura (forced by the browser choice): NOT PROVEN: read 0 of 2 page(s) on its own; nothing else was tried, so these numbers are obscura's alone" for s in said)
    assert not any("[forced obscura] chrome" in s or "[forced obscura] lightpanda" in s for s in said)
    _fake_engines(monkeypatch, good={"obscura"})
    said.clear()
    ok, _ = EN.run_proof(["https://a.example.test/"], str(ROOT / "bakeoff.yaml"), out=said.append, debug_dir=str(tmp_path))
    assert ok is True and any("obscura (forced by the browser choice): PROVEN: read 1 of 1" in s for s in said)


# ---- B: logged-in pages ----------------------------------------------------------------------------------------------------------------------------------

class _FakeB:
    def __init__(self, name, fail_open=None):
        self.name, self.fail_open, self.opened = name, fail_open, []

    def open(self, url):
        if self.fail_open:
            raise self.fail_open
        self.opened.append(url)
        return "ok"

    def html(self):
        return "<html>" + "x" * 500 + "</html>"


def _opener(b=None, exc=None):
    @contextmanager
    def cm(*a, **k):
        if exc:
            raise exc
        yield b
    return cm


def _lanes_cfg(on=None):
    return {"enabled": True, "order": ["chrome", "lightpanda", "obscura"], "on": on or {"chrome": True, "lightpanda": True, "obscura": True}}


def _read(tmp_path, chrome, lanes, out, on=None):
    """One logged-in read through the ladder. lanes: {lane: _FakeB or exception}; returns (lane used or the exception, lanes that were started)."""
    from contentintel import logged_in_lanes as LL
    started = []

    def lane_opener(lane, *a, **k):
        started.append(lane)
        got = lanes.get(lane)
        return _opener(exc=got)() if isinstance(got, Exception) else _opener(got)()

    def chrome_opener():
        started.append("chrome")
        return _opener(exc=chrome)() if isinstance(chrome, Exception) else _opener(chrome)()
    try:
        with LL.open_logged_in("instagram", {}, {}, COOKIES, str(tmp_path), lanes_cfg=_lanes_cfg(on), chrome_opener=chrome_opener, lane_opener=lane_opener, evidence=tmp_path / "ev.json", out=out.append, now="2027-01-01T10:00Z") as b:
            b.open("https://www.example-social.test/made-up/")
            return b.lane, started
    except Exception as exc:                                                                         # noqa: BLE001 - the test looks at it
        return exc, started


def test_auto_keeps_the_logged_in_order_exactly(tmp_path):
    from contentintel.browser import BrowserError
    out = []
    used, started = _read(tmp_path, _FakeB("chrome", fail_open=BrowserError("could not open: made-up timeout")), {"lightpanda": _FakeB("lp"), "obscura": _FakeB("ob")}, out)
    assert used == "lightpanda" and started == ["chrome", "lightpanda"]                             # Chrome first, then the next lane, exactly as before
    assert any(s.startswith("browser choice: auto (public pages: agent_browser -> lightpanda -> chrome; logged-in pages: chrome -> lightpanda -> obscura)") for s in out)


@pytest.mark.parametrize("lane", ["chrome", "lightpanda", "obscura"])
def test_a_named_lane_reads_alone_and_no_other_lane_takes_over(tmp_path, monkeypatch, lane):
    from contentintel.browser import BrowserError, LoginWall
    monkeypatch.setenv("CONTENTINTEL_BROWSER", lane)
    out = []
    fakes = {"lightpanda": _FakeB("lp"), "obscura": _FakeB("ob")}
    used, started = _read(tmp_path, _FakeB("chrome"), fakes, out)
    assert used == lane and started == [lane]
    assert any(s == f"browser choice {lane}: instagram: logged-in pages are read with {lane} only (no other lane takes over, so this is {lane}'s own result; a login wall or a challenge still stops the read)" for s in out)
    broken = BrowserError("could not open: made-up timeout")                                          # the forced lane cannot open the page: nothing else reads
    used, started = _read(tmp_path, broken if lane == "chrome" else _FakeB("chrome"), {k: (broken if k == lane else v) for k, v in fakes.items()}, out)
    assert isinstance(used, BrowserError) and started == [lane]
    wall = LoginWall("made-up login wall")                                                            # a wall still stops the read at once
    chrome = _FakeB("chrome", fail_open=wall) if lane == "chrome" else _FakeB("chrome")
    lanes = {k: (_FakeB(k, fail_open=wall) if k == lane else v) for k, v in fakes.items()}
    used, started = _read(tmp_path, chrome, lanes, out)
    assert isinstance(used, LoginWall) and started == [lane]


def test_a_named_lane_the_owner_switched_off_is_not_used(tmp_path, monkeypatch):
    from contentintel.browser import BrowserError
    monkeypatch.setenv("CONTENTINTEL_BROWSER", "obscura")
    used, started = _read(tmp_path, _FakeB("chrome"), {"obscura": _FakeB("ob")}, [], on={"chrome": True, "lightpanda": True, "obscura": False})
    assert isinstance(used, BrowserError) and "switched off by the owner" in str(used) and started == []


def test_agent_browser_has_no_logged_in_lane_so_the_auto_order_reads_and_the_log_says_so(tmp_path, monkeypatch):
    from contentintel.browser import BrowserError
    monkeypatch.setenv("CONTENTINTEL_BROWSER", "agent-browser")
    out = []
    used, started = _read(tmp_path, _FakeB("chrome", fail_open=BrowserError("could not open: made-up")), {"lightpanda": _FakeB("lp"), "obscura": _FakeB("ob")}, out)
    assert used == "lightpanda" and started == ["chrome", "lightpanda"]
    assert any("browser choice agent-browser: instagram: agent-browser has no logged-in lane in this build" in s and "(chrome -> lightpanda -> obscura)" in s for s in out)
    assert any(s.startswith("browser choice: agent-browser (public pages: agent_browser; logged-in pages: chrome -> lightpanda -> obscura)") for s in out)


def test_the_choice_line_is_printed_once_per_run(monkeypatch):
    from contentintel import engine_choice as EC
    said = []
    monkeypatch.chdir(ROOT)
    assert EC.announce(out=said.append, environ={"CONTENTINTEL_BROWSER": "lightpanda"}) is True
    assert EC.announce(out=said.append, environ={"CONTENTINTEL_BROWSER": "chrome"}) is False
    assert said == ["browser choice: lightpanda (public pages: lightpanda; logged-in pages: lightpanda)"]


# ---- C: the per-engine proof record and 'not proven' -----------------------------------------------------------------------------------------------------

def test_each_engine_record_has_kind_site_result_seconds_reason_and_zero_answers_is_not_proven(monkeypatch, tmp_path):
    from contentintel import engines as EN, logged_in_lanes as LL
    from contentintel.browser import BrowserError
    _fake_engines(monkeypatch, good={"lightpanda"})
    monkeypatch.setattr(EN, "completeness_cfg", lambda path=None: {"enabled": False})
    chain = _chain("auto")[0]
    EN.read_page("https://shop.example.test/a?x=1", chain, 100)
    ab, lp = EN.STATS["agent_browser"], EN.STATS["lightpanda"]
    assert ab["kind"] == "public" and ab["last_site"] == "shop.example.test" and ab["last_result"] == "failed" and ab["seconds"] > 0 and "made-up failure" in ab["last_why"]
    assert lp["last_result"] == "answered" and lp["seconds"] == 0.5
    line = EN.stats_lines(chain)[0]
    assert "agent_browser: asked 1, answered 0, failed 1" in line and "[not proven: 0 answered reads]" in line and "lightpanda: asked 1, answered 1, failed 0" in line and "[proven: 1 answered read(s)]" in line
    assert "working" not in line
    out = []
    _read(tmp_path, _FakeB("chrome", fail_open=BrowserError("could not open: made-up")), {"lightpanda": _FakeB("lp")}, out)
    ch = LL.STATS["chrome"]
    assert ch["kind"] == "logged-in" and ch["last_site"] == "instagram" and ch["last_result"] == "failed" and "made-up" in ch["last_reason"] and "seconds" in ch
    lines = LL.lines()
    assert any(s.startswith("logged-in lane chrome: attempted 1, answered 0, failed 1") and s.endswith("[not proven: 0 answered reads]") for s in lines)
    assert any(s.startswith("logged-in lane lightpanda: attempted 1, answered 1") and s.endswith("[proven: 1 answered read(s)]") for s in lines)
    ev = json.loads((tmp_path / "ev.json").read_text())["lanes"]
    assert ev["chrome"]["status"] == "not proven" and ev["chrome"]["kind"] == "logged-in" and ev["chrome"]["last_site"] == "instagram" and ev["chrome"]["last_result"] == "failed" and "seconds" in ev["chrome"]
    assert ev["lightpanda"]["status"] == "proven" and ev["lightpanda"]["last_result"] == "answered"


def test_an_old_lane_record_without_the_new_fields_still_counts():
    from contentintel import logged_in_lanes as LL
    LL.STATS["lightpanda"] = {"attempted": 2, "answered": 0, "failed": 2, "streak": 2, "last_reason": "timeout", "last_site": "x"}
    LL.note("lightpanda", "tiktok", False, "made-up", 1.25)
    assert LL.STATS["lightpanda"]["attempted"] == 3 and LL.STATS["lightpanda"]["seconds"] == 1.25 and LL.STATS["lightpanda"]["kind"] == "logged-in"
    assert LL.lines()[0].endswith("[not proven: 0 answered reads]")


# ---- A: the workflows ----------------------------------------------------------------------------------------------------------------------------------

def _wf(name):
    return yaml.safe_load((WF_DIR / f"{name}.yml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", BROWSER_WORKFLOWS)
def test_every_browser_workflow_has_the_browser_box_and_passes_it_to_the_python_steps(name):
    wf = _wf(name)
    on = wf[True]
    box = on["workflow_dispatch"]["inputs"]["browser"]
    assert box["type"] == "choice" and box["options"] == OPTIONS and box["default"] == "auto" and box.get("required") is False
    assert len(on["workflow_dispatch"]["inputs"]) <= 25                                              # GitHub's limit for workflow_dispatch inputs (this repo already runs workflows with 18 and 23)
    assert wf["env"]["CONTENTINTEL_BROWSER"] == "${{ inputs.browser || 'auto' }}"                    # workflow level: every job and step gets it; a run with no box (schedule) gets auto
    python_steps = [s for job in wf["jobs"].values() for s in job.get("steps", []) if re.search(r"\bpython\b", str(s.get("run", "")))]
    assert python_steps
    for job in wf["jobs"].values():                                                                  # nothing below overrides it
        assert "CONTENTINTEL_BROWSER" not in (job.get("env") or {})
        for s in job.get("steps", []):
            assert "CONTENTINTEL_BROWSER" not in (s.get("env") or {})
            assert "env -i" not in str(s.get("run", ""))


def test_a_scheduled_run_has_no_box_so_it_stays_auto():
    from contentintel import engine_choice as EC
    scheduled = [n for n in BROWSER_WORKFLOWS if "schedule" in _wf(n)[True]]
    assert scheduled                                                                                  # collect, observatory, acceptance, research run on a schedule
    for name in scheduled:
        expr = _wf(name)["env"]["CONTENTINTEL_BROWSER"]
        inputs = {}                                                                                   # GitHub gives a scheduled run no inputs
        value = inputs.get("browser") or "auto" if expr == "${{ inputs.browser || 'auto' }}" else None
        assert value == "auto"
    assert EC.current({})[0] == "auto" and [n for n, _ in _chain()[0]] == AUTO_CHAIN


def test_the_observatory_worker_gets_the_choice():
    from contentintel.observatory import worker_client as WC
    env = WC.worker_environment({"items": []}, environ={"CONTENTINTEL_BROWSER": "lightpanda", "PATH": "/usr/bin", "MADE_UP_API_KEY": "x"})
    assert env["CONTENTINTEL_BROWSER"] == "lightpanda" and "MADE_UP_API_KEY" not in env
