"""THE LOGGED-IN TRIAL OF agent-browser (stage 10, the part the public bake-off leaves out).

agent-browser opens ONE page of ONE site with the stored cookie session, under the same limits as every other read of a careful account: the Sessions verdict must not say REJECTED, the shared gap and the daily page
cap (read_gate) must allow a read, a trial reads at most `pages` pages (default 1), and every read is written to the shared page log, so Collect, Acceptance and Footage count it. A page that shows a login wall,
a challenge or a lock STOPS the trial (no second attempt, no retry). No stealth, no puzzle solving. The result is a READ LOG (data/_shared/agent_browser_trial.json): what was asked, what the gate said, what the
page showed, never the cookie values.
The cookie session is handed over as a storage-state file written to a temporary path and removed afterwards. agent-browser's exact commands for loading it are NOT verified here (its documentation was not readable
from the build environment): the trial first logs the output of `agent-browser state --help`, then tries `agent-browser state load <file>`; a failure is a result in the log, not a crash."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import bakeoff as bakeoff_mod
from . import browser as browser_mod
from . import read_gate as RG

WALL_WORDS = ("log in", "login", "sign in", "security check", "confirm it's you", "suspicious", "temporarily locked")


def storage_state(cookie_text):
    """The Playwright storage-state JSON for the cookie session (cookies only)."""
    return json.dumps({"cookies": browser_mod.parse_cookies(cookie_text), "origins": []})


def run_trial(store, now, site, url, cookie_text, site_cfg, *, pages=1, runner=subprocess.run, health_path="data/_shared/sessions_health.json", log_path="data/_shared/agent_browser_trial.json"):
    """The trial; returns the log entry. `runner` is subprocess.run (a fake in the tests)."""
    entry = {"at": now, "site": site, "url": url, "gate": "", "steps": [], "state": "", "html_chars": 0, "note": ""}

    def finish(state, note):
        entry["state"], entry["note"] = state, note
        path = Path(log_path)
        try:
            log = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            log = {}
        log.setdefault("runs", []).insert(0, entry)
        del log["runs"][20:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(log, indent=1, ensure_ascii=False), encoding="utf-8")
        return entry

    try:
        verdict = str((json.loads(Path(health_path).read_text(encoding="utf-8")).get(site) or {}).get("state") or "")
    except (OSError, ValueError):
        verdict = ""
    if verdict == "REJECTED":
        entry["gate"] = "stopped: the last Sessions check said " + site + " REJECTED the stored session"
        return finish("NOT RUN", entry["gate"])
    page_log = store.read_page_log()
    action, outcome = RG.decide(page_log, site, site_cfg, now)
    if action != "read":
        entry["gate"] = f"stopped: the shared gate says {action} (last read {str((outcome or {}).get('at', ''))[:16]} by {(outcome or {}).get('by', 'an earlier run')})"
        return finish("NOT RUN", entry["gate"])
    entry["gate"] = "allowed"
    if not (cookie_text or "").strip():
        return finish("NOT RUN", "no cookie session is set for " + site)
    if site == "instagram":                                                              # ANSWERS L (1 Jan 2027, owner requirement 1): a logged-in Instagram page only from the owner's ONE pinned address
        from . import instagram_guard as _igg
        _chk = _igg.check_address(None, site_cfg)
        if not _chk["allowed"]:
            entry["gate"] = _chk["line"]
            return finish("NOT RUN", _chk["line"])
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    try:
        tmp.write(storage_state(cookie_text))
        tmp.close()

        def run(*args, timeout=90):
            try:
                extra = {"env": bakeoff_mod.outside_tool_env()} if runner is subprocess.run else {}          # AUDIT-FIX W15: agent-browser (npm, newest release) gets no secret in its environment; the session reaches it only as the state file above
                done = runner(["agent-browser", *args], capture_output=True, text=True, timeout=timeout, **extra)
                out = ((done.stdout or "") + (done.stderr or "")).strip()
                entry["steps"].append({"cmd": "agent-browser " + " ".join(a if a != tmp.name else "<state file>" for a in args), "code": done.returncode, "out_chars": len(out)})
                return done.returncode, out
            except (OSError, subprocess.SubprocessError) as exc:
                entry["steps"].append({"cmd": "agent-browser " + " ".join(args), "code": -1, "error": str(exc)[:120]})
                return -1, ""

        _c, helptext = run("state", "--help", timeout=30)
        entry["state_help"] = helptext[:600]
        code, out = run("state", "load", tmp.name)
        if code != 0:
            return finish("FAILED", "agent-browser could not load the cookie session: " + out[:200])
        code, out = run("open", url)
        if code != 0:
            return finish("FAILED", "agent-browser could not open the page: " + out[:200])
        code, html = run("get", "html", "html")
        run("close", timeout=30)
        entry["html_chars"] = len(html)
        low = html.lower()
        wall = next((w for w in WALL_WORDS if w in low[:6000]), "") if len(html) < 60000 else ""
        state = RG.LOGIN_WALL if wall else RG.OK if len(html) > 2000 else RG.ERROR
        page_log = store.read_page_log()
        RG.record(page_log, site, now, by="agent-browser trial", state=state, pages=1, detail=(f"page showed {wall!r}" if wall else f"{len(html)} characters of page"))
        store.write_page_log(page_log)
        return finish("LOGIN WALL" if wall else "READ" if state == RG.OK else "THIN", (f"the page asked for a login or check ({wall}): the trial stopped; no retry" if wall else f"read {len(html)} characters with the session"))
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def add_parsers(sub, common):
    p = sub.add_parser("agent-browser-trial", help="the logged-in trial of agent-browser: one page, under the shared gap, page cap and Sessions verdict, with a read log")
    common(p)
    p.add_argument("--site", default="instagram", choices=["instagram", "tiktok", "facebook"])
    p.add_argument("--url", required=True)


def run_cli(args, store, now, environ=None):
    environ = environ if environ is not None else os.environ
    sites = browser_mod.load_browser_settings(getattr(args, "browser_config", "browser.yaml"))["sites"]
    secret = {"instagram": "INSTAGRAM_COOKIES", "tiktok": "TIKTOK_COOKIES", "facebook": "FACEBOOK_COOKIES"}[args.site]
    from . import cli as cli_mod
    cookie_text, _name = cli_mod._shared_capture(args.site, environ)                  # the stored session capture the Sessions check proves, as every other read uses
    cookie_text = cookie_text or environ.get(secret) or ""
    entry = run_trial(store, now, args.site, args.url, cookie_text, sites.get(args.site, {}))
    print(f"agent-browser-trial: {args.site}: {entry['state']}: {entry['note']} (gate: {entry['gate']})")
    for s in entry["steps"]:
        print(f"agent-browser-trial:   {s['cmd']} -> exit {s.get('code')}")
    return 0 if entry["state"] in ("READ", "NOT RUN") else 1
