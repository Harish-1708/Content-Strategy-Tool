"""ANSWERS L (1 Jan 2027, owner requirements): Instagram's logged-in reads.

On 1 Jan 2027 the Sessions check loaded Instagram from one GitHub address and was ACCEPTED; 14 minutes later Acceptance loaded it from another address three times, then once more, tried every capture and the
saved-profile Continue click, and met the login page each time. The owner's six rules, proved here with made-up data only (documentation addresses, made-up cookie values, fake browsers):
1 fixed address, 2 one capture, 3 one shared gap, 4 owner override, 5 the last proof is kept after a rejection, 6 telemetry with hashes, never raw values.
"""
import base64
import inspect
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import acceptance as A
from contentintel import browser as B
from contentintel import cli
from contentintel import collectors as C
from contentintel import instagram_guard as IGG
from contentintel import read_gate as RG
from contentintel import services as SV
from contentintel import session_live as SL
from contentintel import stealth
from contentintel.store import Store

PIN = "203.0.113.10"            # documentation addresses (RFC 5737): never a real runner
OTHER = "198.51.100.23"
V6 = "2001:db8::42"
NOW = "2027-01-01T03:35:00Z"
RAW = "MADEUPCOOKIEVALUE-0042"
COOKIES = json.dumps([{"name": "sessionid", "value": RAW + "sid", "domain": ".instagram.com", "path": "/"}, {"name": "csrftoken", "value": RAW + "csrf", "domain": ".instagram.com", "path": "/"}])
ROOT = Path(__file__).resolve().parent.parent


def _fresh_run():
    """A new run (a new process): no cached address, no loads, no override spent."""
    IGG._CACHE.clear()
    IGG.RUN.update(loads=0, override_used=False)


def _pin(monkeypatch, pin=PIN, here=PIN):
    monkeypatch.setenv(IGG.PIN_ENV, pin)
    monkeypatch.setattr(IGG, "LOOKUP", (lambda: here) if not callable(here) else here)
    _fresh_run()


def _ig_cfg(**changes):
    return {**B.load_browser_settings(str(ROOT / "browser.yaml"))["sites"]["instagram"], **changes}


# ---- 1. the fixed address -------------------------------------------------------------------------------------------------------------------------------------

def test_an_empty_pin_holds_nothing_and_the_saved_login_reads_from_this_runner(monkeypatch):
    # OWNER DECISION 1 Jan 2027: no fixed address exists yet; the saved login stays ON on GitHub's runners, so an empty pin never holds the read
    _pin(monkeypatch, pin="")
    got = IGG.check_address()
    assert got["allowed"] is True and got["reason"] == "no pin"
    assert "INSTAGRAM_FIXED_ADDRESS is empty" in got["line"] and "the saved login goes ahead" in got["line"] and "HELD" not in got["line"] and PIN not in got["line"]
    assert f"hash {IGG.short_hash(PIN)}" in got["line"]                                          # this runner's address, as a hash only


def test_a_badly_set_pin_is_not_used_holds_nothing_and_is_never_printed(monkeypatch):
    _pin(monkeypatch, pin=f"{PIN},{OTHER}")
    got = IGG.check_address()
    assert got["allowed"] is True and got["reason"] == "bad pin" and "holds more than one address (a list), so it is not used" in got["line"] and f"{PIN}," not in got["line"] and OTHER not in got["line"]
    _pin(monkeypatch, pin="my-runner")
    got = IGG.check_address()
    assert got["allowed"] is True and "is not an IPv4 or IPv6 address" in got["line"]


def test_a_different_address_is_held_and_only_short_hashes_are_printed(monkeypatch):
    _pin(monkeypatch, here=OTHER)
    got = IGG.check_address()
    assert got["allowed"] is False and got["reason"] == "different"
    assert f"(hash {IGG.short_hash(OTHER)})" in got["line"] and f"(hash {IGG.short_hash(PIN)})" in got["line"] and PIN not in got["line"] and OTHER not in got["line"]
    assert len(IGG.short_hash(PIN)) == 10 and IGG.short_hash(PIN) != IGG.short_hash(OTHER)


def test_the_matching_address_reads_and_ipv6_is_compared_as_an_address(monkeypatch):
    _pin(monkeypatch)
    assert IGG.check_address()["allowed"] is True and IGG.check_address()["reason"] == "match"
    _pin(monkeypatch, pin=V6, here="2001:0db8:0000:0000:0000:0000:0000:0042")
    assert IGG.check_address()["allowed"] is True


def test_an_address_that_cannot_be_read_holds_the_read(monkeypatch):
    _pin(monkeypatch, here=lambda: None)
    got = IGG.check_address()
    assert got["allowed"] is False and got["reason"] == "unreadable" and "could not be read" in got["line"]

    def boom():
        raise OSError("no network")
    _pin(monkeypatch, here=boom)
    assert IGG.check_address()["reason"] == "unreadable"


def test_the_owner_can_switch_the_rule_off_and_both_switches_ship_on(monkeypatch):
    _pin(monkeypatch, pin="")
    assert IGG.check_address(site_cfg={"fixed_address": False})["allowed"] is True
    ig = B.load_browser_settings("browser.yaml")["sites"]["instagram"]
    assert ig["fixed_address"] is True and ig["one_capture"] is True and ig["min_hours_between_runs"] == 12          # the gap value is unchanged
    assert IGG.fixed_address_on({}) and IGG.one_capture_on({})                                                          # ON when the key is missing too


def test_the_address_is_asked_of_the_same_echo_service_the_stealth_layer_already_uses():
    assert IGG.ECHO_URL in inspect.getsource(stealth.resolve_egress_ip)


def test_every_logged_in_instagram_browser_open_is_guarded_and_other_sites_are_not(monkeypatch):
    _pin(monkeypatch, here=OTHER)
    with pytest.raises(IGG.InstagramHeld, match="HELD"):
        IGG.guard_open("instagram", COOKIES, {})
    assert issubclass(IGG.InstagramHeld, B.BrowserError)
    assert IGG.guard_open("tiktok", COOKIES, {}) is None and IGG.guard_open("instagram", "", {}) is None
    monkeypatch.setattr(B, "_SHARED", SimpleNamespace(acquire=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no real browser in tests"))))          # never a real browser, even if the guard were gone
    with pytest.raises(IGG.InstagramHeld):
        with B.open_browser("instagram", {}, {}, COOKIES, "debug"):
            pass
    _pin(monkeypatch)
    IGG.guard_open("instagram", COOKIES, {})
    assert IGG.RUN["loads"] == 1


# ---- 1 in Collect ---------------------------------------------------------------------------------------------------------------------------------------------

def _collect(tmp_path, last=None):
    from test_update68 import _gap_world
    return _gap_world(tmp_path, last)


def test_collect_holds_instagram_from_another_address_opens_nothing_and_is_not_failed(tmp_path, monkeypatch, capsys):
    cfg, store, Cm, go, ig_world, statuses, swov = _collect(tmp_path)
    _pin(monkeypatch, here=OTHER)
    f = ig_world(cfg)
    result = go(store, tmp_path, swov, cfg, Cm.load_collector_settings("research.yaml"), f)
    assert statuses(result) == [("instagram", "skipped")] and f.browsers["instagram"].opened == []
    assert any("Instagram logged-in read HELD" in n for n in result.notes) and "instagram" not in result.problems_for
    assert "HELD" in capsys.readouterr().out


def test_collect_reads_from_the_pinned_address_and_records_hashes_only(tmp_path, monkeypatch):
    cfg, store, Cm, go, ig_world, statuses, swov = _collect(tmp_path)
    _pin(monkeypatch)
    monkeypatch.setenv("GITHUB_WORKFLOW", "Collect")
    f = ig_world(cfg)
    result = go(store, tmp_path, swov, cfg, Cm.load_collector_settings("research.yaml"), f)
    assert statuses(result) == [("instagram", "ran")] and f.browsers["instagram"].opened
    entry = store.read_page_log()["history"]["instagram"][-1]
    assert entry["workflow"] == "Collect" and entry["egress_hash"] == IGG.short_hash(PIN) and entry["continue_clicked"] is False and entry["override"] is False
    assert entry["capture_hash"] == IGG.short_hash(_collect_cookies()) and "hours_since_last" in entry and "attempts_in_run" in entry
    text = json.dumps(store.read_page_log())
    assert PIN not in text and "value" not in text


def _collect_cookies():
    from test_collectors import COOKIES as TC
    return TC


# ---- 1, 3 and 4 in Acceptance --------------------------------------------------------------------------------------------------------------------------------

def _acc(tmp_path, monkeypatch, reads):
    import test_stage1_wiring as W
    from test_read_gate import Args
    monkeypatch.setenv("INSTAGRAM_COOKIES", COOKIES)
    for name in ("INSTAGRAM_SESSION_B64", "INSTAGRAM_LOGIN_SESSION", "GITHUB_EVENT_NAME", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(C, "check_collectors", lambda *a, **k: reads.append(1) or [{"source": "instagram", "ok": True, "detail": "login ok, 3 items"}])
    monkeypatch.setattr(cli, "_BROWSER_FACTORY", lambda *a, **k: None)
    store = Store(tmp_path / "data")
    return store, (lambda now: cli._acceptance_context(Args, store, W.REG, now).collect_check("instagram", "browser"))


class _Health:
    def is_paused(self, *a):
        return None

    def route_hash(self, *a):
        return "h"

    def record_acceptance(self, rec):
        pass


def test_acceptance_holds_the_instagram_browser_row_and_the_run_is_not_red(tmp_path, monkeypatch):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch, here=OTHER)                                                                # a pinned address that is not this runner's: the design for later holds the read
    row = check(NOW)
    assert reads == [] and row["ok"] is False and row["detail"].startswith("skipped: HELD (not a route failure)")
    with pytest.raises(A.Skipped):
        A.row_result(row)
    results = A.run_acceptance([A.Probe("instagram", "read_hashtag", "browser", run=lambda: A.row_result(row))], health=_Health(), store=SimpleNamespace(append_acceptance=lambda r: None),
                               now=NOW, version="t", run_id="r")
    assert results[0]["status"] == "skipped" and A.verdict(results)["broken"] == []
    assert store.read_page_log().get("last", {}).get("instagram") is None                                                  # nothing opened, nothing recorded


def test_acceptance_reads_with_the_saved_login_when_no_address_is_pinned(tmp_path, monkeypatch):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch, pin="")
    row = check(NOW)
    assert reads == [1] and row["ok"] is True


def test_acceptance_reads_from_the_pinned_address_and_records_telemetry(tmp_path, monkeypatch):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch)
    monkeypatch.setenv("GITHUB_WORKFLOW", "Acceptance")
    row = check(NOW)
    assert reads == [1] and row["ok"] is True
    entry = store.read_page_log()["history"]["instagram"][-1]
    assert entry["by"] == "acceptance" and entry["workflow"] == "Acceptance" and entry["capture_hash"] == IGG.short_hash(COOKIES) and entry["egress_hash"] == IGG.short_hash(PIN)
    assert entry["result"] == RG.OK and entry["override"] is False and entry["hours_since_last"] is None
    assert RAW not in json.dumps(store.read_page_log()) and PIN not in json.dumps(store.read_page_log())


def _sessions_ok(store, at):
    log = store.read_page_log()
    RG.record(log, "instagram", at, by="Sessions check", state=RG.OK, pages=1, detail="Sessions check: ACCEPTED: the rendered Instagram page showed a logged-in state")
    store.write_page_log(log)


def test_acceptance_reuses_the_sessions_result_inside_the_gap_instead_of_opening_instagram(tmp_path, monkeypatch):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch)
    _sessions_ok(store, "2027-01-01T03:21:00Z")
    row = check(NOW)
    assert reads == [] and row["ok"] is True and "proven by Sessions check's read at 03:21 UTC" in row["detail"] and "inside the 12 hour gap" in row["detail"]


def test_the_owner_override_allows_exactly_one_load_inside_the_gap_and_a_second_is_refused(tmp_path, monkeypatch, capsys):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch)
    _sessions_ok(store, "2027-01-01T03:21:00Z")
    monkeypatch.setenv(IGG.OVERRIDE_ENV, "yes")
    monkeypatch.setenv("GITHUB_RUN_ID", "9001")
    row = check(NOW)
    assert reads == [1] and row["ok"] is True
    out = capsys.readouterr().out
    assert "::warning::OWNER OVERRIDE" in out and "Only the gap is skipped" in out
    entry = store.read_page_log()["history"]["instagram"][-1]
    assert entry["override"] is True and entry["run_id"] == "9001" and entry["hours_since_last"] == 0.2
    again = check("2027-01-01T03:45:00Z")
    assert reads == [1] and "REFUSED for a second load" in capsys.readouterr().out and "not read again" in again["detail"]
    _fresh_run()                                                                                                           # a later step of the same workflow run (a new process): the page log remembers
    check("2027-01-01T03:50:00Z")
    assert reads == [1] and "REFUSED for a second load" in capsys.readouterr().out


def test_the_override_is_ignored_in_a_scheduled_run_and_is_never_on_by_default(tmp_path, monkeypatch, capsys):
    reads = []
    store, check = _acc(tmp_path, monkeypatch, reads)
    _pin(monkeypatch)
    _sessions_ok(store, "2027-01-01T03:21:00Z")
    check(NOW)
    assert reads == [] and "OWNER OVERRIDE" not in capsys.readouterr().out                                              # not set: nothing
    assert IGG.override({IGG.OVERRIDE_ENV: "no"}) == (False, "") and IGG.override({}) == (False, "")
    monkeypatch.setenv(IGG.OVERRIDE_ENV, "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    check(NOW)
    assert reads == [] and "Instagram owner override IGNORED" in capsys.readouterr().out


# ---- 2. one capture --------------------------------------------------------------------------------------------------------------------------------------------

class WallBrowser:
    """Instagram's login page, whatever is tried: it records every click, cookie swap and typed word."""
    identity = None

    def __init__(self, cfg):
        self.present, self.url = set(cfg["login_wall_any"]), "https://www.instagram.com/"
        self.opened, self.profile_clicks, self.swaps, self.typed, self.shots = [], [], [], [], []

    def open(self, url):
        self.opened.append(url)

    def wait(self, s):
        pass

    def exists(self, selectors):
        return any(s in self.present for s in selectors)

    def text(self, selectors):
        return ""

    def screenshot(self, name):
        self.shots.append(name)

    def click_saved_profile(self, handle):
        self.profile_clicks.append(handle)
        return True

    def swap_cookies(self, cookies):
        self.swaps.append(cookies)

    def type_text(self, selectors, text):
        self.typed.append(text)
        return True

    def click(self, selectors):
        return True


def _creds():
    return {"cookies": COOKIES, "cookies_from": "INSTAGRAM_LOGIN_SESSION", "cookies_alt": COOKIES.replace("0042", "0043"), "cookies_alt_from": "INSTAGRAM_SESSION_B64",
            "cookies_alt2": COOKIES.replace("0042", "0044"), "cookies_alt2_from": "INSTAGRAM_COOKIES", "username": "made_up_user", "password": "made-up-pass"}


def test_one_capture_stops_at_the_first_login_wall_no_continue_no_second_capture_no_password(capsys):
    cfg = _ig_cfg(saved_profile="made_up_profile", password_fallback="when_cookies_fail")
    b, creds = WallBrowser(cfg), _creds()
    with pytest.raises(B.LoginWall) as got:
        C.ensure_session(b, "instagram", cfg, creds)
    assert b.profile_clicks == [] and b.swaps == [] and b.typed == [] and b.opened == [cfg["home"]]
    msg = str(got.value)
    assert "One capture per run" in msg and "INSTAGRAM_SESSION_B64, INSTAGRAM_COOKIES were not tried (kept as offline backups)" in msg and "Continue click was not tried" in msg
    assert "stopped here: one capture per run" in capsys.readouterr().out and creds["_continue_clicked"] is False


def test_with_one_capture_switched_off_the_older_chain_still_runs():
    cfg = _ig_cfg(saved_profile="made_up_profile", one_capture=False)
    b = WallBrowser(cfg)
    with pytest.raises(B.LoginWall):
        C.ensure_session(b, "instagram", cfg, _creds())
    assert b.profile_clicks == ["made_up_profile"] and len(b.swaps) == 2


def test_a_challenge_still_stops_at_once():
    cfg = _ig_cfg()
    b = WallBrowser(cfg)
    b.present = {cfg["challenge_any"][0]}
    with pytest.raises(B.Challenge):
        C.ensure_session(b, "instagram", cfg, _creds())
    assert b.swaps == [] and b.profile_clicks == []


def _secret(tag):
    exp = datetime.fromisoformat("2027-12-22T00:00:00+00:00").timestamp()
    cookies = [{"name": n, "value": f"{RAW}{tag}{n}", "domain": ".instagram.com", "path": "/", "httpOnly": True, "secure": True, "expires": exp} for n in ("sessionid", "csrftoken")]
    return base64.b64encode(json.dumps({"cookies": cookies, "origins": []}).encode()).decode()


def _two():
    return {"INSTAGRAM_LOGIN_SESSION": _secret("A"), "INSTAGRAM_SESSION_B64": _secret("B")}


def _proof(state, calls):
    def proof(platform, spec, session):
        calls.append(session.from_secret)
        words = {"ACCEPTED": "the rendered Instagram page, loaded with the stored cookies, showed a logged-in state (check 1)",
                 "REJECTED": "the rendered Instagram page, loaded with the stored cookies, showed its login wall: the stored session was not accepted; capture a new one"}[state]
        return {"state": state, "reason": words, "evidence": {"route": SL.PROOF_ROUTE, "polls": 1, "landed": "https://www.instagram.com/"}}
    return proof


def _sessions(tmp_path, env, proof, now=NOW, shared_gap=True, cfg=None):
    ledger = SL.SessionLedger(tmp_path / "data" / "_shared" / "sessions_health.json")
    settings = SV.load_settings(None, str(tmp_path / "data"))
    row = SL.check_platform("instagram", settings, "c@example.com", sys.executable, environ=env, runner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("the worker must not be asked")),
                            now=now, ledger=ledger, proof=proof, shared_gap=shared_gap, ig_site_cfg=cfg if cfg is not None else _ig_cfg())
    ledger.save()
    return row, ledger


def test_the_sessions_check_tries_one_capture_and_says_the_other_was_not_tried(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []
    row, _ = _sessions(tmp_path, _two(), _proof("REJECTED", calls))
    assert calls == ["INSTAGRAM_LOGIN_SESSION"] and row["state"] == SL.REJECTED
    assert [(a["secret_name"], a["state"]) for a in row["proof_attempts"]] == [("INSTAGRAM_LOGIN_SESSION", "REJECTED"), ("INSTAGRAM_SESSION_B64", "NOT TRIED")]
    assert "INSTAGRAM_SESSION_B64 were NOT tried: one capture per run" in row["reason"]


def test_the_sessions_continue_click_is_not_tried_after_instagrams_first_login_page():
    ev, clicks = {}, []
    browser = SimpleNamespace(click_saved_profile=lambda *a: clicks.append(a) or True)
    assert SL.continue_click("instagram", browser, _ig_cfg(), ev, lambda s: None, lambda b: "ok") is None
    assert clicks == [] and ev["continue_click"]["tried"] is False and "one capture per run" in ev["continue_click"]["why"]
    assert "Continue click: not tried (one capture per run" in SL.continue_click_lines("instagram", ev)[0]


# ---- 1 and 3 in the Sessions check -----------------------------------------------------------------------------------------------------------------------------

def test_the_sessions_check_is_held_from_another_address_keeps_the_proof_and_is_not_red(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []
    _sessions(tmp_path, _two(), _proof("ACCEPTED", calls), now="2026-12-31T10:00:00Z")
    _pin(monkeypatch, here=OTHER)
    row, ledger = _sessions(tmp_path, _two(), _proof("ACCEPTED", calls))
    assert calls == ["INSTAGRAM_LOGIN_SESSION"] and row["state"] == SL.HELD and SL.exit_code([row]) == 0
    assert row["proved_on"] == "2026-12-31T10:00:00Z" and ledger.data["instagram"]["state"] == SL.ACCEPTED
    tab = SL.sessions_rows(SL.SessionLedger(ledger.path))["instagram"]
    assert tab["state"] == SL.HELD and "HELD" in tab["reason"] and tab["proved_on"] == "2026-12-31T10:00:00Z"
    assert any("HELD" in ln for ln in SL.format_report([row]).splitlines())


def test_the_sessions_check_records_its_load_in_the_shared_page_log_and_is_held_inside_the_gap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_WORKFLOW", "Stored login sessions")
    calls = []
    env = _two()
    row, ledger = _sessions(tmp_path, env, _proof("ACCEPTED", calls))
    log = Store(tmp_path / "data").read_page_log()
    entry = log["outcomes"]["instagram"]
    assert row["state"] == SL.ACCEPTED and log["last"]["instagram"] == NOW and entry["by"] == "Sessions check" and entry["state"] == RG.OK and log["days"][NOW[:10]]["instagram"] == 1
    assert entry["workflow"] == "Stored login sessions" and entry["capture_hash"] == IGG.short_hash(env["INSTAGRAM_LOGIN_SESSION"]) and entry["egress_hash"] == IGG.short_hash(PIN)
    assert ledger.data["instagram"]["attempts"][-1]["capture_hash"] == entry["capture_hash"]
    later, _ = _sessions(tmp_path, env, _proof("REJECTED", calls), now="2027-01-01T04:00:00Z")
    assert calls == ["INSTAGRAM_LOGIN_SESSION"] and later["state"] == SL.HELD and "the last recorded load: proven by Sessions check's read at 03:35 UTC" in later["reason"]
    assert Store(tmp_path / "data").read_page_log()["last"]["instagram"] == NOW                                          # the held check did not move the clock
    text = json.dumps(Store(tmp_path / "data").read_page_log()) + ledger.path.read_text(encoding="utf-8")
    assert RAW not in text and PIN not in text and env["INSTAGRAM_LOGIN_SESSION"] not in text


def test_the_sessions_check_waits_for_an_acceptance_read_made_minutes_before(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = Store(tmp_path / "data")
    log = store.read_page_log()
    RG.record(log, "instagram", "2027-01-01T03:49:00Z", by="acceptance", state=RG.LOGIN_WALL, pages=1, detail="instagram: the site showed its login page")
    store.write_page_log(log)
    calls = []
    row, _ = _sessions(tmp_path, _two(), _proof("ACCEPTED", calls), now="2027-01-01T03:55:00Z")
    assert calls == [] and row["state"] == SL.HELD and "acceptance's read at 03:49 UTC" in row["reason"] and "login wall" in row["reason"]


def test_check_all_turns_the_shared_gap_on():
    assert inspect.signature(SL.check_all).parameters["shared_gap"].default is True


def test_the_override_lets_the_sessions_check_load_once_inside_the_gap_and_is_recorded(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    calls = []
    _sessions(tmp_path, _two(), _proof("ACCEPTED", calls))
    env = {**_two(), IGG.OVERRIDE_ENV: "yes", "GITHUB_RUN_ID": "4242"}
    row, _ = _sessions(tmp_path, env, _proof("ACCEPTED", calls), now="2027-01-01T04:00:00Z")
    assert len(calls) == 2 and row["state"] == SL.ACCEPTED and any("OWNER OVERRIDE" in ln for ln in row["guard_lines"])
    assert Store(tmp_path / "data").read_page_log()["history"]["instagram"][-1]["override"] is True
    second, _ = _sessions(tmp_path, env, _proof("ACCEPTED", calls), now="2027-01-01T04:05:00Z")
    assert len(calls) == 2 and second["state"] == SL.HELD and any("REFUSED for a second load" in ln for ln in second["guard_lines"])
    _fresh_run()
    scheduled, _ = _sessions(tmp_path, {**env, "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ID": "5555"}, _proof("ACCEPTED", calls), now="2027-01-01T04:10:00Z")
    assert len(calls) == 2 and scheduled["state"] == SL.HELD and any("IGNORED" in ln for ln in scheduled["guard_lines"])


# ---- 5. the last proof is kept ---------------------------------------------------------------------------------------------------------------------------------

def test_a_rejection_keeps_the_last_proof_says_the_address_hash_and_route_and_is_not_live_proof(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []
    _sessions(tmp_path, _two(), _proof("ACCEPTED", calls), now="2026-12-31T10:00:00Z")
    row, ledger = _sessions(tmp_path, _two(), _proof("REJECTED", calls))
    assert row["state"] == SL.REJECTED and row["proved_on"] == "2026-12-31T10:00:00Z" and ledger.proved_via("instagram") == "browser"
    assert f"address hash {IGG.short_hash(PIN)}" in row["reason"] and SL.PROOF_ROUTE in row["reason"] and "the last proof, 2026-12-31T10:00 through browser, is KEPT" in row["reason"]
    assert not ledger.proved("instagram", NOW) and SL.sessions_rows(ledger)["instagram"]["proved_on"] == "2026-12-31T10:00:00Z"
    again, ledger = _sessions(tmp_path, _two(), _proof("ACCEPTED", calls), now="2027-01-01T16:00:00Z")
    assert again["proved_on"] == "2027-01-01T16:00:00Z" and ledger.proved("instagram", "2027-01-01T16:30:00Z") and "proof_kept_after_rejection" not in ledger.data["instagram"]


def test_other_platforms_still_clear_their_proof_on_a_rejection(tmp_path):
    led = SL.SessionLedger(tmp_path / "s.json")
    led.record("tiktok", SL.ACCEPTED, "in", "2026-12-31T10:00:00Z")
    led.record("tiktok", SL.REJECTED, "wall", "2027-01-01T10:00:00Z")
    assert led.proved_on("tiktok") == ""


# ---- 6. telemetry ---------------------------------------------------------------------------------------------------------------------------------------------

def test_telemetry_holds_hashes_and_counts_and_never_a_raw_value(monkeypatch):
    _pin(monkeypatch)
    IGG.RUN["loads"] = 2
    t = IGG.telemetry({"GITHUB_WORKFLOW": "Acceptance", "GITHUB_RUN_ID": "7"}, capture_value=COOKIES, egress_hash=IGG.short_hash(PIN), continue_clicked=False, result=RG.LOGIN_WALL, hours_since=0.2)
    assert t == {"workflow": "Acceptance", "run_id": "7", "capture_hash": IGG.short_hash(COOKIES), "egress_hash": IGG.short_hash(PIN), "attempts_in_run": 2, "continue_clicked": False,
                 "result": RG.LOGIN_WALL, "hours_since_last": 0.2, "override": False}
    assert RAW not in json.dumps(t) and PIN not in json.dumps(t)
    log = {}
    RG.record(log, "instagram", NOW, by="acceptance", state=RG.LOGIN_WALL, pages=1, detail="x", extra=t)
    assert log["history"]["instagram"][-1]["capture_hash"] == IGG.short_hash(COOKIES) and log["outcomes"]["instagram"]["by"] == "acceptance"


# ---- 4. the workflows ------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["sessions.yml", "acceptance.yml", "collect.yml"])
def test_the_workflows_that_read_instagram_logged_in_have_the_override_input_default_no_and_pass_the_pin(name):
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    inp = wf[True]["workflow_dispatch"]["inputs"]["instagram_owner_override"]
    assert inp["type"] == "choice" and inp["options"] == ["no", "yes"] and inp["default"] == "no"
    steps = [s for job in wf["jobs"].values() for s in job.get("steps") or [] if "INSTAGRAM_LOGIN_SESSION" in (s.get("env") or {})]
    assert steps
    for s in steps:
        assert s["env"]["INSTAGRAM_FIXED_ADDRESS"] == "${{ vars.INSTAGRAM_FIXED_ADDRESS }}" and s["env"]["INSTAGRAM_OWNER_OVERRIDE"] == "${{ inputs.instagram_owner_override || 'no' }}"


def test_the_sessions_workflow_saves_the_shared_page_log():
    text = (ROOT / ".github" / "workflows" / "sessions.yml").read_text(encoding="utf-8")
    assert "git add -f data/_shared/page_log.json" in text.split("Save what was found")[1].split("git commit")[0]


def test_the_other_logged_in_instagram_reads_are_held_too_worker_reads_and_the_agent_browser_trial(tmp_path, monkeypatch):
    from contentintel import agent_browser_trial as ABT
    from contentintel import contract as K
    _pin(monkeypatch, here=OTHER)
    never = lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing may be started"))          # noqa: E731
    with pytest.raises(K.Failure, match="HELD"):
        SL._worker_page("instagram", "https://www.instagram.com/", {}, "c@example.com", sys.executable, {**_two()}, never, with_session=True)
    entry = ABT.run_trial(Store(tmp_path / "data"), NOW, "instagram", "https://www.instagram.com/", COOKIES, _ig_cfg(), runner=never,
                          health_path=str(tmp_path / "none.json"), log_path=str(tmp_path / "trial.json"))
    assert entry["state"] == "NOT RUN" and "HELD" in entry["note"]
