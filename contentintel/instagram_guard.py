"""ANSWERS L (1 Jan 2027, owner requirement): the rules every LOGGED-IN Instagram read now follows, in one place, so Collect, the Acceptance probe and the Sessions check cannot drift apart.

Why: on 1 Jan 2027 the Sessions check loaded Instagram at 9:05 IST from one GitHub address and was ACCEPTED; 14 minutes later the Acceptance run loaded it from a DIFFERENT GitHub address, three times and
then once more in its own sessions-check step, tried every capture and the saved-profile Continue click, and met the login page every time. One account seen from many addresses, many captures and many loads
in a few minutes is exactly what a platform refuses. So, for Instagram only (other platforms are unchanged):

1. Fixed address (designed now, used later): when the owner pins ONE address in the repository variable INSTAGRAM_FIXED_ADDRESS, a logged-in Instagram page is opened only from that address; an address that
   differs, or cannot be read, HOLDS the logged-in read (not failed, not a breakage; Apify and the public reads carry on). OWNER DECISION 1 Jan 2027: no fixed address exists yet, and the saved login must stay ON
   on GitHub's normal runners; so while the variable is EMPTY (or not one valid address) nothing is held: the read goes ahead from this runner's address and the log says so, with the address's hash.
   Addresses are never printed: only a short sha256 hash (first 10 hex characters) of each. browser.yaml instagram `fixed_address: true` (ON by default).
2. One capture: only the first configured capture is used in a run; at the first login wall or challenge the read stops (no Continue click, no second capture, no password). browser.yaml instagram `one_capture: true`.
3. One shared gap: the Sessions check asks read_gate first and records its load, so Sessions, Acceptance and Collect share one clock (min_hours_between_runs, 12, unchanged).
4. Owner override: INSTAGRAM_OWNER_OVERRIDE = yes/true (a workflow input, default no) lets ONE logged-in load happen inside the gap in that run (only the gap is skipped), loudly, recorded with override=true; a
   second load in the same run is refused even with it; a scheduled run ignores it.
5. ANSWERS M1 (Collect #141, 2 Jan 2027: after Instagram showed its login page, the video-saving step opened Instagram four more times with a saved login and yt-dlp presented an older capture; none of it
   went through the shared clock): ONE logged-in Instagram try per workflow run, across ALL its steps (owner confirmation 2 Jan 2027). Once a try in this run ended with anything but a logged-in page (a login
   page, a check, a hold), no later step or browser in the same run presents the saved login again (guard_open refuses it, whoever asks); the video step never presents the Instagram login at all (it reads
   videos logged out, and Apify carries Instagram). A later step of the same run sees the earlier try in the page log (same GITHUB_RUN_ID).
6. Telemetry: every logged-in attempt records the workflow, the capture's hash, the address's hash, the attempts in this run, whether Continue was clicked, the result and the hours since the last load. Never a raw value.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os

from . import read_gate as RG
from .browser import BrowserError

SITE = "instagram"
PIN_ENV = "INSTAGRAM_FIXED_ADDRESS"
OVERRIDE_ENV = "INSTAGRAM_OWNER_OVERRIDE"
ECHO_URL = "https://api.ipify.org"            # the same plain address echo service stealth.resolve_egress_ip already asks (no new service is added)
HELD = "held"

LOOKUP = None                                 # tests put a fake here: a callable that returns the address text (or None); runs leave it None and ask ECHO_URL
_CACHE = {}                                   # one lookup per run (per route): the address does not change in between
RUN = {"loads": 0, "override_used": False, "result": ""}    # logged-in Instagram loads opened by THIS process, whether the owner override was spent in it, and (ANSWERS M1) how this process's try ended
PAGE_LOG_PATH = "data/_shared/page_log.json"  # ANSWERS M1: where a later step of the same run finds the earlier try (store.read_page_log writes this file); tests point it elsewhere


class InstagramHeld(BrowserError):
    """A logged-in Instagram load that the rules above do not allow here: held, never a failure of the route."""


def short_hash(value):
    """The first 10 hex characters of sha256(value): enough to tell two values apart in a public log, never the value itself."""
    text = str(value or "").strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10] if text else "none"


def fixed_address_on(site_cfg):
    return bool((site_cfg or {}).get("fixed_address", True))                 # ON by default: the owner turns it off in browser.yaml


def one_capture_on(site_cfg):
    return bool((site_cfg or {}).get("one_capture", True))                   # ON by default


def pinned(environ=None):
    """(address, problem): the ONE pinned address, normalised, or None and why ('empty', 'list', 'not an address')."""
    environ = os.environ if environ is None else environ
    if PIN_ENV not in environ:                                               # a caller's own environment without the variable: the pin is the process's (the workflow sets it for the step)
        environ = os.environ
    raw = str(environ.get(PIN_ENV) or "").strip()
    if not raw:
        return None, "empty"
    if any(sep in raw for sep in (",", ";", " ", "\t", "\n")):
        return None, "list"
    try:
        return str(ipaddress.ip_address(raw)), ""
    except ValueError:
        return None, "not an address"


def _env(environ, name):
    """A run setting from the caller's environment, or the process's when the caller's has no such key (a run is one process; the workflow sets these for the step)."""
    return str((environ if name in environ else os.environ).get(name) or "").strip()


def _proxy(environ):
    return str(environ.get("STEALTH_PROXY_INSTAGRAM") or environ.get("STEALTH_PROXY_URL") or "").strip()


def _default_lookup(environ):
    """Ask the echo service for this runner's outgoing address, through the account's proxy when one is set (so it is the address Instagram would see). None when it cannot be read."""
    import urllib.request
    handlers = []
    proxy = _proxy(environ)
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    try:
        with urllib.request.build_opener(*handlers).open(ECHO_URL, timeout=10) as resp:
            return resp.read(200).decode("utf-8", "replace")
    except Exception:                                                        # noqa: BLE001 - an unreadable address holds the read, it never crashes the run
        return None


def current(environ=None, lookup=None):
    """This runner's outgoing address (normalised) or None when it cannot be read. Asked once per run and route."""
    environ = os.environ if environ is None else environ
    key = _proxy(environ) or "direct"
    if lookup is None and key in _CACHE:
        return _CACHE[key]
    fn = lookup or LOOKUP
    try:
        text = fn() if fn is not None else _default_lookup(environ)
    except Exception:                                                        # noqa: BLE001
        text = None
    try:
        found = str(ipaddress.ip_address(str(text or "").strip()))
    except ValueError:
        found = None
    if lookup is None and found:
        _CACHE[key] = found                                                  # a failed lookup is never kept: the next open asks again
    return found


def check_address(environ=None, site_cfg=None, lookup=None):
    """{'allowed', 'reason', 'line', 'pin_hash', 'here_hash'}: may a logged-in Instagram page be opened from this runner? One plain line says why; addresses appear only as short hashes."""
    environ = os.environ if environ is None else environ
    if site_cfg is not None and not fixed_address_on(site_cfg):
        here = current(environ, lookup)
        return {"allowed": True, "reason": "off", "pin_hash": "", "here_hash": short_hash(here),
                "line": "Instagram fixed address: the rule is switched off by the owner (browser.yaml instagram fixed_address: false), so the logged-in read goes ahead from any address"}
    pin, problem = pinned(environ)
    held = "Instagram logged-in read HELD (not failed, not a breakage): "
    after = "; Instagram was NOT opened logged in. Apify and the public reads carry on. "
    if problem:                                                              # OWNER DECISION 1 Jan 2027: no fixed address yet, the saved login stays ON: an empty (or badly set) pin holds nothing
        here = current(environ, lookup)
        why = (f"the repository variable {PIN_ENV} is empty (no fixed address exists yet)" if problem == "empty" else
               f"the repository variable {PIN_ENV} " + ("holds more than one address (a list), so it is not used" if problem == "list" else "is not an IPv4 or IPv6 address, so it is not used"))
        return {"allowed": True, "reason": "no pin" if problem == "empty" else "bad pin", "pin_hash": "none" if problem == "empty" else short_hash(environ.get(PIN_ENV)), "here_hash": short_hash(here),
                "line": f"Instagram fixed address: {why}; the saved login goes ahead from this runner's address (hash {short_hash(here) if here else 'not read'}), which GitHub changes between runs (owner decision 1 Jan 2027: "
                        f"the saved login stays ON on GitHub's runners). Once a fixed runner exists, put its ONE outgoing address in {PIN_ENV} and logged-in reads will run only from it."}
    here = current(environ, lookup)
    if here is None:
        return {"allowed": False, "reason": "unreadable", "pin_hash": short_hash(pin), "here_hash": "none",
                "line": held + f"this runner's outgoing address could not be read (the address echo service did not answer), so it cannot be compared with the pinned address (hash {short_hash(pin)})" + after + "Nothing to do unless it repeats: the next run asks again."}
    if here != pin:
        return {"allowed": False, "reason": "different", "pin_hash": short_hash(pin), "here_hash": short_hash(here),
                "line": held + f"this runner's outgoing address (hash {short_hash(here)}) is not the pinned address (hash {short_hash(pin)})" + after + "Owner: run it from the fixed runner or proxy, or correct the pinned address."}
    return {"allowed": True, "reason": "match", "pin_hash": short_hash(pin), "here_hash": short_hash(here),
            "line": f"Instagram fixed address: this runner's outgoing address matches the pinned address (hash {short_hash(here)}); the logged-in read may go ahead"}


def override(environ=None):
    """(on, line): the owner override for this run. Never on by default; ignored (with a line) in a scheduled run."""
    environ = os.environ if environ is None else environ
    asked = _env(environ, OVERRIDE_ENV).lower() in ("yes", "true")
    if not asked:
        return False, ""
    if _env(environ, "GITHUB_EVENT_NAME") == "schedule":
        return False, f"Instagram owner override IGNORED: {OVERRIDE_ENV} is set but this run was started by the schedule; the override only counts in a run the owner starts by hand"
    return True, ""


def override_spent(page_log, environ=None):
    """True when the override already allowed a load in this run (this process, or an earlier step of the same workflow run, as the page log records)."""
    environ = os.environ if environ is None else environ
    if RUN["override_used"]:
        return True
    run_id = _env(environ, "GITHUB_RUN_ID")
    hist = ((page_log or {}).get("history") or {}).get(SITE) or []
    return bool(run_id) and any(h.get("override") and str(h.get("run_id") or "") == run_id for h in hist if isinstance(h, dict))


def gap_decision(page_log, site_cfg, now, environ=None):
    """(action, outcome, override_used, lines): read_gate.decide, plus the owner override. Inside the gap the override allows ONE load (only the gap is skipped: the day's page cap still holds)."""
    environ = os.environ if environ is None else environ
    action, outcome = RG.decide(page_log, SITE, site_cfg, now)
    if action != "reuse":
        return action, outcome, False, []
    on, line = override(environ)
    lines = [line] if line else []
    if not on:
        return action, outcome, False, lines
    if override_spent(page_log, environ):
        lines.append("Instagram owner override: REFUSED for a second load: the override already allowed one logged-in Instagram load in this run, and only one is ever allowed; Instagram is not opened again")
        return action, outcome, False, lines
    again, got = RG.decide(page_log, SITE, {**site_cfg, "min_hours_between_runs": None}, now)
    if again != "read":
        return again, got, False, lines
    lines.append(f"::warning::OWNER OVERRIDE: {OVERRIDE_ENV} is on, so ONE logged-in Instagram load is made inside the {site_cfg.get('min_hours_between_runs'):g} hour gap in this run. Only the gap is skipped: "
                 "the fixed address and one capture rules still hold, a second load is refused, and the load is recorded with override=true. Leave the override at 'no' for every other run.")
    return "read", None, True, lines


def mark_override_used():
    RUN["override_used"] = True


def hours_since_last(page_log, now):
    last = ((page_log or {}).get("last") or {}).get(SITE)
    gone = RG._hours_since(last, now) if last else None
    return round(gone, 1) if gone is not None else None


def telemetry(environ=None, *, capture_value="", egress_hash="", continue_clicked=False, result="", hours_since=None, override_used=False):
    """One logged-in attempt, for the page log and the sessions record: hashes and counts only, never a raw value."""
    environ = os.environ if environ is None else environ
    return {"workflow": _env(environ, "GITHUB_WORKFLOW") or "not a workflow run", "run_id": _env(environ, "GITHUB_RUN_ID"), "capture_hash": short_hash(capture_value),
            "egress_hash": egress_hash or "none", "attempts_in_run": RUN["loads"], "continue_clicked": bool(continue_clicked), "result": str(result or ""), "hours_since_last": hours_since,
            "override": bool(override_used)}


def mark_result(result):
    """ANSWERS M1: how this process's logged-in Instagram try ended ('ok', 'login_wall', 'challenge', 'held', ...). Anything but 'ok' stops every later logged-in Instagram load in the run."""
    RUN["result"] = str(result or "")


def _page_log_at(path):
    import json
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run_try(page_log=None, environ=None):
    """ANSWERS M1: (tried, result, line) for THIS workflow run's logged-in Instagram try, from this process and from the page log (an earlier step of the same run, same GITHUB_RUN_ID)."""
    environ = os.environ if environ is None else environ
    if RUN["result"]:
        return True, RUN["result"], f"this step's logged-in Instagram try already ended ({RUN['result'].replace('_', ' ')})"
    run_id = _env(environ, "GITHUB_RUN_ID")
    if not run_id:
        return False, "", ""
    page_log = _page_log_at(PAGE_LOG_PATH) if page_log is None else page_log
    hist = ((page_log or {}).get("history") or {}).get(SITE) or []
    mine = [h for h in hist if isinstance(h, dict) and str(h.get("run_id") or "") == run_id]
    if not mine:
        return False, "", ""
    last = mine[-1]
    state = str(last.get("state") or last.get("result") or "unknown")
    return True, state, f"an earlier step of this run ({last.get('workflow') or last.get('by') or 'a step'}, {str(last.get('at', ''))[11:16] or '?'} UTC) already made this run's logged-in Instagram try ({state.replace('_', ' ')})"


def one_try_refusal(page_log=None, environ=None):
    """ANSWERS M1: the line that REFUSES another logged-in Instagram load in this run (empty when none is refused): the run's one try already ended with anything but a logged-in page."""
    tried, state, line = run_try(page_log, environ)
    if not tried or state == RG.OK:
        return ""
    return (f"Instagram logged-in load REFUSED (one try per run, owner rule 2 Jan 2027): {line}, so the saved login is not presented again in this run by any step; "
            "Apify and the logged-out reads carry Instagram. Nothing to do: the next run tries again after the gap.")


def video_login_line():
    """ANSWERS M1: the one line the video step prints: it never presents the Instagram login."""
    return ("Instagram videos: read WITHOUT the saved login (one logged-in Instagram try per run, across all steps, owner rule 2 Jan 2027: the main read is that try); "
            "a video Instagram refuses logged out keeps its cover picture, and Apify carries Instagram. TikTok videos are unchanged.")


def guard_open(site, cookies_text, site_cfg=None, environ=None):
    """Called where a browser is opened WITH cookies (browser.open_browser, logged_in_lanes.open_logged_in): the last line of defence for every logged-in Instagram load, whoever asks for it.
    Raises InstagramHeld when the address is not the pinned one; counts the load otherwise (the telemetry's attempts in this run). Other sites, and Instagram without cookies, pass.
    The gap and the owner override are decided by the callers (gap_decision), before they ask for a browser."""
    if site != SITE or not str(cookies_text or "").strip():
        return None
    environ = os.environ if environ is None else environ
    refused = one_try_refusal(None, environ)                                  # ANSWERS M1: the run's one try already met a login page, a check or a hold: no step opens it again
    if refused:
        raise InstagramHeld(refused)
    chk = check_address(environ, site_cfg)
    if not chk["allowed"]:
        raise InstagramHeld(chk["line"])
    RUN["loads"] += 1
    return chk
