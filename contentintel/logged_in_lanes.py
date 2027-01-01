"""ANSWERS-18 (owner decision 22 Dec 2026, answers.md item 18; replaces AUDIT-FIX C27's "ON but not wired yet"): Lightpanda and Obscura as LOGGED-IN LANES, with honest per-lane evidence.

What a lane is: the same stored cookie session the Chrome lane reads with (the Collect browser step: cli._real_factory -> browser.open_browser), handed to another browser engine. Each lane starts the engine's
own local CDP server (`lightpanda serve`, `obscura serve`; never Obscura's stealth flag), connects to it with Playwright, gives the context the account's pinned identity EXACTLY as the Chrome lane's plain
path does (stealth.resolve_identity: user agent, viewport, timezone, locale, proxy), adds the stored cookies, and wraps the page in the same PlaywrightBrowser with the same human pacing (human.py), the same
per-read log (stealth.ReadLog) and the same warm-up (warmup.py). Nothing new is added to the owner's stealth layer: no new fingerprint, disguise or evasion technique exists here, and none is built.

The order (browser_accounts.yaml `logged_in_lanes.order`, owner setting; default chrome, lightpanda, obscura): Chrome stays FIRST because it is the lane that reads logged-in pages today; Lightpanda and Obscura are the
BACKUP lanes. A lane takes over when the lane before it cannot start, cannot hold the stored session, or cannot open a page. It never takes over after a login wall, a challenge or an account warning (the same
session is never shown to a second engine after a wall), and a lane that failed twice in this run is not asked again in this run. A logged-out read (no cookies: the public Meta Ads library) is untouched.
Owner switches: `logged_in_lanes.enabled` (master, ON) and each browser's `dummy_accounts` in browser_accounts.yaml (ON). Evidence per lane (attempted / answered / failed, with the last reason) is printed
and kept in data/_shared/logged_in_lanes.json, which the In-use audit reads (browser_accounts.py).

DUMMY-ACCOUNT RISK, said plainly: every extra engine that opens a page with the dummy account's session is one more client the platform sees for the SAME account. A platform that compares clients can flag the
account (security check, checkpoint), and one flagged dummy account stops the logged-in reads of all three brands. The rules above keep the extra reads to the cases where Chrome could not read at all."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import browser as browser_mod
from .browser import AccountWarning, BrowserError, Challenge, LoginWall

LANES = ("chrome", "lightpanda", "obscura")
DEFAULT_ORDER = ("chrome", "lightpanda", "obscura")
EVIDENCE = Path("data") / "_shared" / "logged_in_lanes.json"
SKIP_AFTER = 2
SERVERS = {                                                                                     # engine -> (binary, argv after the binary; {port} is replaced). Public CLI of each engine; Obscura's stealth flag is NEVER passed
    "lightpanda": ("lightpanda", ["serve", "--host", "127.0.0.1", "--port", "{port}"]),
    "obscura": ("obscura", ["serve", "--port", "{port}"]),
}
STATS = {}                                                                                      # lane -> {"attempted", "answered", "failed", "streak", "last_reason", "last_site", "kind", "last_result", "seconds", "last_seconds"}


def _stat(lane):
    s = STATS.setdefault(lane, {"attempted": 0, "answered": 0, "failed": 0, "streak": 0, "last_reason": "", "last_site": ""})
    for k, v in (("kind", "logged-in"), ("last_result", ""), ("seconds", 0.0), ("last_seconds", 0.0)):                 # ANSWERS L (owner requirement): the per-lane proof record: task kind, platform, result, seconds, failure reason
        s.setdefault(k, v)
    return s


def note(lane, site, ok, reason="", seconds=0.0):
    s = _stat(lane)
    s["attempted"] += 1
    s["last_site"] = site
    s["last_result"] = "answered" if ok else "failed"
    s["last_seconds"] = round(float(seconds or 0), 2)
    s["seconds"] = round(float(s.get("seconds") or 0) + float(seconds or 0), 2)
    if ok:
        s["answered"] += 1
        s["streak"] = 0
    else:
        s["failed"] += 1
        s["streak"] += 1
        s["last_reason"] = str(reason)[:200]


def config(path="browser_accounts.yaml"):
    """{'enabled': bool, 'order': [...], 'on': {lane: bool}} from browser_accounts.yaml: the master switch, the order, and each browser's own dummy_accounts switch. Unreadable file: Chrome only (as before this lane existed)."""
    try:
        from . import browser_accounts as BA
        cfg = BA.load(path)
    except Exception:                                                                           # noqa: BLE001 - no file: the Chrome lane exactly as before
        return {"enabled": False, "order": ["chrome"], "on": {"chrome": True}, "why": f"{path} could not be read: Chrome only"}
    sec = cfg.get("logged_in_lanes") or {}
    on = {str(b.get("id")).replace("-", "_"): bool(b.get("dummy_accounts")) for b in cfg.get("browsers") or []}
    order = [str(x) for x in (sec.get("order") or DEFAULT_ORDER) if str(x) in LANES]
    if "chrome" not in order:
        order.append("chrome")                                                                  # Chrome is never left out: a page is never left unread because a backup lane failed
    return {"enabled": bool(sec.get("enabled", True)), "order": order, "on": {lane: on.get(lane, lane == "chrome") for lane in LANES}, "why": ""}


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_port(port, seconds, proc):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


@contextmanager
def open_lane_browser(lane, site, cfg, pacing, cookies_text, debug_dir, human=None, identities_path=None, *, popen=subprocess.Popen, playwright_start=None, which=shutil.which, wait=_wait_port):
    """A logged-in PlaywrightBrowser through Lightpanda or Obscura with the stored session (see the module text). Raises BrowserError with the exact reason when the engine is not installed, its server does not
    start, Playwright cannot connect, the account's pinned identity cannot be set, or the session is not held; nothing is opened on the platform before all of that has worked."""
    if lane not in SERVERS:
        raise BrowserError(f"{lane} is not a logged-in lane")
    binary, args = SERVERS[lane]
    path = which(binary)
    if not path:
        raise BrowserError(f"{lane} is not installed on this runner (install-engines.sh installs it; the next lane is used)")
    cookies = browser_mod.parse_cookies(cookies_text)
    if not cookies:
        raise BrowserError(f"{lane}: no stored session to read with (a logged-in lane needs the cookie session)")
    from . import instagram_guard as _igg                  # ANSWERS L (1 Jan 2027, owner requirement): a backup lane opens a logged-in Instagram page only from the ONE pinned address too
    _igg.guard_open(site, cookies_text, cfg if isinstance(cfg, dict) and "sites" not in cfg else (cfg.get("sites") or {}).get(site))
    port = _free_port()
    from . import bakeoff as bakeoff_mod
    env = {**bakeoff_mod.outside_tool_env(), "LIGHTPANDA_DISABLE_TELEMETRY": "true"}             # the engine process gets no secret (AUDIT-FIX W15); the session reaches it only through the CDP cookie call below
    try:
        proc = popen([path] + [a.replace("{port}", str(port)) for a in args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    except OSError as exc:
        raise BrowserError(f"{lane}: its server could not be started ({exc.__class__.__name__}: {str(exc)[:120]})") from exc
    browser = context = None
    acquired = False
    browser_obj = None
    try:
        if not wait(port, 20, proc):
            err = ""
            try:
                err = (proc.stderr.read() or b"").decode("utf-8", "replace")[-200:] if proc.stderr and proc.poll() is not None else ""
            except Exception:                                                                    # noqa: BLE001
                err = ""
            raise BrowserError(f"{lane}: its CDP server did not open port {port} within 20 s" + (f" ({' '.join(err.split())})" if err else ""))
        pw = browser_mod._SHARED.acquire(playwright_start or browser_mod._start_playwright)
        acquired = True
        last = None
        for endpoint in (f"ws://127.0.0.1:{port}", f"http://127.0.0.1:{port}"):
            try:
                browser = pw.chromium.connect_over_cdp(endpoint)
                break
            except Exception as exc:                                                             # noqa: BLE001 - the next endpoint form, then a clear reason
                last = exc
        if browser is None:
            raise BrowserError(f"{lane}: Playwright could not connect to its CDP server ({browser_mod._short(last)})")
        stealth_cfg = cfg.get("stealth")
        identity = None
        if stealth_cfg and stealth_cfg.get("enabled"):                                           # the owner's stealth layer, used exactly as the Chrome lane's plain path uses it (browser.open_browser)
            from . import stealth as stealth_mod
            identity = stealth_mod.resolve_identity(site, stealth_cfg, identities_path=identities_path)
        try:
            if identity is not None:
                context = browser.new_context(viewport={"width": identity["viewport"][0], "height": identity["viewport"][1]}, user_agent=identity["user_agent"], timezone_id=identity["timezone_id"],
                                              locale=identity["locale"], proxy=identity["proxy"])
            else:
                context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="en-US", user_agent=browser_mod._UA, timezone_id="America/New_York")
        except Exception as exc:                                                                 # noqa: BLE001 - never read with a different identity than the Chrome lane: the lane is not used
            raise BrowserError(f"{lane}: the account's pinned identity could not be set on this engine ({browser_mod._short(exc)}); not used, so the session is never shown with another identity") from exc
        try:
            context.add_cookies(cookies)
            held = {c.get("name") for c in (context.cookies() or [])}
        except Exception as exc:                                                                 # noqa: BLE001
            raise BrowserError(f"{lane}: could not hold the stored session ({browser_mod._short(exc)})") from exc
        wanted = {c.get("name") for c in cookies}
        if not wanted <= held:
            raise BrowserError(f"{lane}: could not hold the stored session: {len(wanted & held)} of {len(wanted)} cookie(s) kept by the engine; not used (a half-held session is never shown to the platform)")
        page = context.new_page()
        page.set_default_timeout(30000)
        person = browser_mod.person_for(cookies, human, viewport=identity["viewport"] if identity is not None else None)
        if identity is not None:
            identity["engine"] = lane
        browser_obj = browser_mod.PlaywrightBrowser(page, Path(debug_dir) / site, pacing, cfg.get("json_url_hints", []), human=person)
        browser_obj.identity = identity
        browser_obj.lane = lane
        if stealth_cfg is None or stealth_cfg.get("log_reads", True):
            from . import stealth as stealth_mod
            proxy = stealth_mod.proxy_host(identity.get("proxy")) if identity else None
            browser_obj.read_log = stealth_mod.ReadLog(site, lane, identity, egress_ip=stealth_mod.resolve_egress_ip(page, key=proxy or "direct"), xvfb_status=None)
        try:
            from . import warmup as warmup_mod
            warmup_mod.warm_up(browser_obj, cfg)
        except Exception:                                                                        # noqa: BLE001 - the warm-up never fails a read (as in the Chrome lane)
            pass
        yield browser_obj
    finally:
        if browser_obj is not None:
            browser_obj.finish_read_log()
        for closer in (context, browser):
            try:
                if closer is not None:
                    closer.close()
            except Exception:                                                                    # noqa: BLE001
                pass
        if acquired:
            browser_mod._SHARED.release()
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:                                                                        # noqa: BLE001
            try:
                proc.kill()
            except Exception:                                                                    # noqa: BLE001
                pass


class LaneLadder:
    """The browser a collector gets for a logged-in site: the first lane that starts, and the next lane when a page cannot be opened (never after a wall). Every other call goes to the lane in use."""

    def __init__(self, site, order, openers, stack, out=print):
        object.__setattr__(self, "_site", site)
        object.__setattr__(self, "_left", list(order))
        object.__setattr__(self, "_openers", openers)
        object.__setattr__(self, "_stack", stack)
        object.__setattr__(self, "_out", out)
        object.__setattr__(self, "_current", None)
        object.__setattr__(self, "lane", "")
        object.__setattr__(self, "reasons", [])

    def start(self):
        while self._left:
            lane = self._left.pop(0)
            s = STATS.get(lane) or {"streak": 0, "last_reason": ""}
            if lane != "chrome" and s["streak"] >= SKIP_AFTER:
                self.reasons.append(f"{lane}: not asked: it failed {s['streak']} times in a row in this run ({s['last_reason'][:80]})")
                continue
            try:
                cur = self._stack.enter_context(self._openers[lane]())
            except LoginWall:
                raise
            except Exception as exc:                                                             # noqa: BLE001 - a lane that cannot start is a reason, and the next lane is tried
                reason = str(exc)[:200]
                note(lane, self._site, False, reason)
                self.reasons.append(f"{lane}: {reason}")
                self._out(f"logged-in lane {lane}: {self._site}: NOT USED: {reason}; the next lane is tried")
                continue
            object.__setattr__(self, "_current", cur)
            object.__setattr__(self, "lane", lane)
            return True
        return False

    def open(self, url):
        while True:
            t0 = time.monotonic()
            try:
                got = self._current.open(url)
            except (LoginWall, Challenge, AccountWarning) as exc:                               # a wall: the same session is never shown to another engine (one page, then stop at a wall)
                note(self.lane, self._site, False, f"wall: {exc}", time.monotonic() - t0)
                raise
            except BrowserError as exc:
                note(self.lane, self._site, False, str(exc), time.monotonic() - t0)
                self._out(f"logged-in lane {self.lane}: {self._site}: could not open the page ({str(exc)[:120]}); the next lane is tried")
                if not self.start():
                    raise BrowserError(f"{exc} (no other logged-in lane could take over: {'; '.join(self.reasons) or 'none left'})") from exc
                continue
            note(self.lane, self._site, True, "", time.monotonic() - t0)
            if self.lane != "chrome":
                try:
                    chars = len(self._current.html() or "")
                except Exception:                                                                # noqa: BLE001
                    chars = 0
                self._out(f"engine {self.lane}: {self._site}: read with the stored session, {chars} chars")          # the proof line browser_accounts.yaml names for this lane
            return got

    @property
    def __class__(self):                                                                            # the collectors and their checks see the lane's own browser class (isinstance(browser, PlaywrightBrowser) stays true)
        return type(object.__getattribute__(self, "_current"))

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_current"), name)

    def __setattr__(self, name, value):
        setattr(self._current, name, value)


@contextmanager
def open_logged_in(site, cfg, pacing, cookies_text, debug_dir, human=None, *, lanes_cfg=None, chrome_opener=None, lane_opener=None, out=print, evidence=EVIDENCE, now=None):
    """The Collect browser for one site. No cookies, or the lanes switched off: exactly the Chrome lane as before. Otherwise the ladder of lanes (see the module text)."""
    chrome = chrome_opener or (lambda: browser_mod.open_browser(site, cfg, pacing, cookies_text, debug_dir, human=human))
    lc = lanes_cfg if lanes_cfg is not None else config()
    from . import engine_choice as EC
    choice, _unknown = EC.current()
    forced = EC.logged_in_lane(choice)
    if str(cookies_text or "").strip() and not lc.get("enabled") and forced and forced != "chrome":        # ANSWERS L: the owner's master switch wins over a one-run choice: said plainly, and Chrome reads as before
        out(f"browser choice {choice}: {site}: the logged-in lanes are switched off (browser_accounts.yaml logged_in_lanes.enabled: false), so logged-in pages are read with Chrome as before; switch the lanes on there to test {choice}")
    if not str(cookies_text or "").strip() or not lc.get("enabled"):                                 # logged out (no session), or the owner switched the lanes off: the Chrome lane exactly as before (its own cookie checks included)
        with chrome() as b:
            yield b
        return
    EC.announce(out=out, lanes_cfg=lc)                                                             # ANSWERS L: the browser-choice line, once per run
    opener = lane_opener or open_lane_browser
    openers = {"chrome": chrome}
    for lane in ("lightpanda", "obscura"):
        openers[lane] = (lambda lane=lane: opener(lane, site, cfg, pacing, cookies_text, debug_dir, human=human))
    order = [lane for lane in lc["order"] if lc["on"].get(lane, lane == "chrome")]
    off = [lane for lane in lc["order"] if lane not in order]
    if off:
        out(f"logged-in lanes: {site}: switched off by the owner (browser_accounts.yaml dummy_accounts): {', '.join(off)}")
    if choice == "agent-browser":                                                                  # ANSWERS L (owner requirement): no unsafe lane is invented: the auto order reads, and the run says why
        out(f"browser choice agent-browser: {site}: " + EC.NO_AB_LANE + f" ({' -> '.join(order)})")
    elif forced:                                                                                   # ANSWERS L: the owner picked one lane for this run: only that lane reads (no other lane takes over), every wall rule unchanged
        if forced not in order:
            raise BrowserError(f"browser choice {forced}: {site} was not read because the {forced} lane is switched off by the owner (browser_accounts.yaml dummy_accounts: false); switch it on there, or start the run with browser auto")
        order = [forced]
        out(f"browser choice {forced}: {site}: logged-in pages are read with {forced} only (no other lane takes over, so this is {forced}'s own result; a login wall or a challenge still stops the read)")
    with ExitStack() as stack:
        ladder = LaneLadder(site, order, openers, stack, out=out)
        try:
            if not ladder.start():
                first = ladder.reasons[0].split(": ", 1)[-1] if ladder.reasons else f"no logged-in lane could start for {site}"
                raise BrowserError(f"{first} (no backup logged-in lane could start for {site} either: {'; '.join(ladder.reasons[1:]) or 'none switched on'})")          # the Chrome lane's own reason first, as before
            yield ladder
        finally:
            for ln in lines():
                out(f"{ln} (this run so far, after {site})")
            save_evidence(evidence, now=now)


def lines():
    """The per-lane evidence of this run, one line per lane that was asked."""
    out = []
    for lane in LANES:
        s = STATS.get(lane)
        if s:
            out.append(f"logged-in lane {lane}: attempted {s['attempted']}, answered {s['answered']}, failed {s['failed']}" + (f" (last reason: {s['last_reason'][:120]})" if s["failed"] else "")
                       + f"; logged-in pages, {float(s.get('seconds') or 0):.1f} s in all" + (f", last {s.get('last_result') or '?'} on {s.get('last_site')}" if s.get("last_site") else "")
                       + (f" [proven: {s['answered']} answered read(s)]" if int(s.get("answered") or 0) > 0 else " [not proven: 0 answered reads]"))          # ANSWERS L (owner requirement): a lane with no answered read is 'not proven', never 'working')
    return out


def save_evidence(path=EVIDENCE, now=None):
    """Add this run's counts to the evidence file (cumulative per lane, the last reason kept). Never fails a run."""
    if not any(s.get("attempted") for s in STATS.values()):
        return                                                                                   # nothing was asked of any lane: nothing to record
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        doc = {}
    lanes = doc.get("lanes") if isinstance(doc.get("lanes"), dict) else {}
    seen = doc.get("_run_counted") if isinstance(doc.get("_run_counted"), dict) else {}
    run_key = os.environ.get("GITHUB_RUN_ID", "local")
    for lane, s in STATS.items():
        rec = lanes.setdefault(lane, {"attempted": 0, "answered": 0, "failed": 0, "last_reason": "", "last_at": ""})
        before = (seen.get(run_key) or {}).get(lane, {"attempted": 0, "answered": 0, "failed": 0})          # the same run saving twice (two sites) adds only what is new since its last save
        for k in ("attempted", "answered", "failed"):
            rec[k] = int(rec.get(k, 0)) + int(s[k]) - int(before.get(k, 0))
        rec["seconds"] = round(float(rec.get("seconds") or 0) + float(s.get("seconds") or 0) - float(before.get("seconds") or 0), 2)          # ANSWERS L: the proof record: kind, platform, result, seconds, reason, proven or not
        rec["kind"] = "logged-in"
        if s.get("last_site"):
            rec["last_site"] = s["last_site"]
        if s.get("last_result"):
            rec["last_result"] = s["last_result"]
        rec["status"] = "proven" if int(rec.get("answered") or 0) > 0 else "not proven"
        if s["last_reason"]:
            rec["last_reason"] = s["last_reason"]
        rec["last_at"] = now or time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())
    seen = {run_key: {lane: {**{k: s[k] for k in ("attempted", "answered", "failed")}, "seconds": float(s.get("seconds") or 0)} for lane, s in STATS.items()}}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"lanes": lanes, "_run_counted": seen, "updated_at": now or time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())}, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def read_evidence(path=EVIDENCE):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return doc.get("lanes") if isinstance(doc.get("lanes"), dict) else {}
    except (OSError, ValueError):
        return {}
