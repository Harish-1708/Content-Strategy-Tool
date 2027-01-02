"""Stored login sessions in use (Update 50): prove, one platform at a time, that a platform really accepts its stored session from a runner, and read one logged-in page through the fallback chain.

Each platform is judged on its own and reported on its own line: X, Instagram, TikTok, Reddit, Facebook, LinkedIn, Xiaohongshu and Boss never share a result. A session is only ever used on that platform's own
hosts, through the Scrapling worker (which is handed the one named secret and nothing else), and a platform whose check has not passed recently is never read through its session by the chain.

What ACCEPTED means: the platform's own page, loaded with the stored session from this runner, showed a logged-in state. It does not mean every kind of read works (see each platform's `can`).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import contract as K
from . import session_chain as SC
from .apify import reddit_held
from . import sessions as S
from .safety import host_matches

PROVED_DAYS = 14                      # a passed check counts as live proof for this long
ACCEPTED, REJECTED, EXPIRED = "ACCEPTED", "REJECTED", "EXPIRED"
NOT_SET_UP, BAD_CAPTURE, OFF = "NOT SET UP", "BAD CAPTURE", "OFF"
CANNOT_CHECK, UNCONFIRMED, BLOCKED = "CANNOT CHECK", "UNCONFIRMED", "BLOCKED"
HELD = "HELD"                         # ANSWERS L (1 Jan 2027, owner requirement): Instagram was deliberately NOT opened (not the pinned address, or inside the shared gap): not a failure, learns nothing, keeps the proof
ORDER = (ACCEPTED, UNCONFIRMED, REJECTED, EXPIRED, BAD_CAPTURE, BLOCKED, CANNOT_CHECK, HELD, NOT_SET_UP, OFF)
OWNER_ACTION = (REJECTED, EXPIRED, BAD_CAPTURE)           # the states a person has to fix (a new capture): they turn a check run red, a missing secret does not
CLEARS_PROOF = (REJECTED, EXPIRED, BAD_CAPTURE, NOT_SET_UP)       # these states void an earlier proof; "cannot check", "blocked", "unconfirmed" and "off" learn nothing, so they keep it
WALL = re.compile(r"login page|log in|sign in", re.I)


def _now(now=""):
    return now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(text):
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---- what was found, kept between runs (no secret value is ever written) -------------------------------------------------------------------------------

REASON_LIMIT = 1500
AMBIGUOUS = ("no sign of being logged in", "the page came back empty")
ACCOUNT_CHECK_LANDING = re.compile(r"^https?://(?:[a-z0-9-]+\.)*(?:instagram\.com/(?:auth_platform/challengepicker|challenge(?:[/?#]|$)|accounts/suspended|(?:auth_platform/)?checkpoint)|facebook\.com/checkpoint)", re.I)


def account_check_landing(url):
    """AUDIT-FIX C13: True when the page the stored session landed on is the platform's own security check on the ACCOUNT (Instagram's challenge picker, /challenge/, /accounts/suspended, a checkpoint):
    only the owner can clear it. It was judged as a half-drawn page (UNCONFIRMED, 'check 1 of 3'). A page with no sign either way on the normal address is still judged as before."""
    return bool(ACCOUNT_CHECK_LANDING.match(str(url or "").strip()))


def account_check_reason(label, url):
    """AUDIT-FIX C13: what the owner has to do, in plain words."""
    return (f"{label} sent the stored session to its own security check on the account ({S._landed(url) or url}): the dummy account is held at a challenge only the owner can clear. "
            f"Sign in to the dummy account in an ordinary browser, clear the security check, then capture a new session with the Sessions workflow; the session was not judged further and the page is not asked again")
UNCONFIRMED_LIMIT = 3                                                                    # checks in a row with no sign either way before the session counts as refused
EVIDENCE_KEEP = ("fetched_with", "status", "landed", "title", "html_chars", "html_truncated", "text_chars", "visible_text_available", "logged_in_found", "logged_in_missing", "logged_in_text_found",
                 "logged_in_text_missing", "logged_out_in_text", "logged_out_only_in_code", "password_field", "login_word_in_address", "scripts", "body_ids", "noscript", "cookies_sent", "cookies_back",
                 "worker_error")


def compact_evidence(ev):
    """The evidence worth keeping with a verdict: how the page was read, what was found and missing, the counts. Never the page's words (text_starts is left out: the repository may be public)."""
    if not isinstance(ev, dict):
        return {}
    kept = {k: ev[k] for k in EVIDENCE_KEEP if k in ev}
    if "title" in kept:
        kept["title"] = str(kept["title"])[:200]
    return kept


class SessionLedger:
    """data/_shared/sessions_health.json: per platform the last result, why, when, and the day a live check last passed (empty when a later check voided it)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get("CONTENTINTEL_DATA_DIR", "data")) / "_shared" / "sessions_health.json"
        self.data = {}
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                self.data = {k: v for k, v in loaded.items() if k in S.PLATFORMS and isinstance(v, dict)} if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                self.data = {}

    def record(self, platform, state, reason, now, via="browser", evidence=None, expires_on="", days_left="", twscrape=None, secret="", checked=(), route_note=""):
        entry = self.data.setdefault(platform, {"state": "", "reason": "", "checked_at": "", "proved_on": ""})
        kept = ""
        if platform == KEEP_PROOF_PLATFORM and state == REJECTED and entry.get("proved_on"):
            # ANSWERS L (1 Jan 2027, owner requirement 5): Instagram's Sessions tab went blank after the 1 Jan rejection, though the check 14 minutes earlier had ACCEPTED the same capture from another
            # GitHub address. A rejection from one runner's address says nothing about the last proof, so the date stays; the reason says which address (a hash) and route refused it.
            kept = ("; this rejection is from this runner's address" + (f" and route ({route_note})" if route_note else "") + f"; the last proof, {str(entry['proved_on'])[:16]}"
                    + (f" through {entry.get('proved_via')}" if entry.get("proved_via") else "") + ", is KEPT: it is not live proof while this rejection stands")
            reason = f"{reason}{kept}"
            entry["proof_kept_after_rejection"] = True
        if state in CLEARS_PROOF and entry.get("proved_on") and entry.get("proved_secret") and checked and entry["proved_secret"] not in set(checked):
            kept = (f"; the proof of {str(entry['proved_on'])[:16]} from the secret {entry['proved_secret']} is KEPT: that secret was not checked in this run "
                    f"(only {', '.join(checked)}), so this verdict says nothing about it")          # ANSWERS H1 (Acceptance #67: its login check read only the older secret and wiped the newer capture's proof)
            reason = f"{reason}{kept}"
        entry.update(state=state, reason=" ".join(str(reason).split())[:REASON_LIMIT], checked_at=now, expires_on=expires_on or "", days_left=days_left, evidence=compact_evidence(evidence))
        entry["unconfirmed_streak"] = (entry.get("unconfirmed_streak", 0) + 1) if state == UNCONFIRMED else 0
        entry["cannot_check_streak"] = (entry.get("cannot_check_streak", 0) + 1) if state == CANNOT_CHECK else 0         # the password backup counts both kinds of "no sign"
        if isinstance(twscrape, dict):
            entry["twscrape"] = {"state": str(twscrape.get("state", "")), "detail": " ".join(str(twscrape.get("detail", "")).split())[:600]}
        else:
            entry.pop("twscrape", None)
        if state == ACCEPTED:
            entry["proved_on"], entry["proved_via"] = now, via
            entry["proved_secret"] = str(secret or "")                                       # ANSWERS H1: which secret was proved (a NAME, never a value)
            entry.pop("proof_kept_after_rejection", None)
            entry.pop("held", None)
        elif state in CLEARS_PROOF and not kept:
            entry["proved_on"], entry["proved_via"] = "", ""
            entry.pop("proved_secret", None)

    def proved_on(self, platform):
        return (self.data.get(platform) or {}).get("proved_on", "")

    def proved_via(self, platform):
        return (self.data.get(platform) or {}).get("proved_via", "browser") if self.proved_on(platform) else ""

    def proved(self, platform, now, via="browser"):
        """True only when a live check passed, the way asked about, within PROVED_DAYS and nothing since has voided it. The fallback chain reads through the BROWSER, so a session that was only
        proved through twscrape (a different route) is not proof for it."""
        entry = self.data.get(platform) or {}
        if entry.get("proof_kept_after_rejection"):     # ANSWERS L: a proof KEPT for the record after a rejection is shown, never used as live proof. REVIEW FIX: in EVERY later state (a later CANNOT CHECK, UNCONFIRMED or BLOCKED learns nothing and used to switch the kept proof back on as live proof); only a new ACCEPTED clears the mark
            return False
        then, here = _parse(self.proved_on(platform)), _parse(_now(now))
        return bool(then and here and timedelta(0) <= here - then <= timedelta(days=PROVED_DAYS) and self.proved_via(platform) == via)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


KEEP_PROOF_PLATFORM = "instagram"


def switched_on(settings, platform):
    """(True, '') or (False, why): the owner's master switch and the platform's own switch (both ON unless the owner turned them off)."""
    sec = (settings.get("services") or {}).get("stored_sessions") or {}
    if not sec.get("enabled", True):
        return False, "stored login sessions are switched off (services.stored_sessions.enabled)"
    if not (sec.get("channels") or {}).get(platform, True):
        return False, f"the {platform} session is switched off (services.stored_sessions.channels.{platform})"
    return True, ""


def _host_ok(platform, url):
    """ANSWERS K (wiring, safety.host_matches): the address must be http(s), carry no user name or password (`https://evil.test\\@www.instagram.com/x` goes to evil.test in a browser) and have the
    platform's host. An address typed without https:// is still accepted, as before."""
    text = str(url or "").strip()
    if "://" not in text:
        text = "https://" + text
    return host_matches(text, *S.PLATFORMS[platform]["hosts"])


# ---- one platform ---------------------------------------------------------------------------------------------------------------------------------

def _worker_page(platform, url, settings, contact, python, environ, runner, *, with_session, timeout=180, reading=False, wait_ms=None):
    """One address through the Scrapling worker, with the stored session or without it. Returns the worker's result for the address; raises K.Failure for what could not be done at all."""
    from .observatory import worker_client as wc
    adv = {"stealth": True, **(S.PLATFORMS[platform].get("adv") or {}), **((S.PLATFORMS[platform].get("read_adv") or {}) if reading else {})}      # a platform that draws its page after it has loaded is waited for
    if wait_ms:
        adv["wait"] = min(int(wait_ms), 15000)                                          # a longer wait than the platform's usual one, for a second try at a page that was only half drawn (the worker caps it at 15 seconds)
    env = dict(environ)
    if with_session and platform == INSTAGRAM:                                          # ANSWERS L (1 Jan 2027, owner requirement 1): the worker's logged-in Instagram reads (read, compare, the cookie reader) only from the ONE pinned address
        from . import instagram_guard as _igg
        _chk = _igg.check_address(environ, _instagram_site_cfg())
        if not _chk["allowed"]:
            raise K.Failure(K.NEED_SETUP, _chk["line"])
    if with_session:
        session = S.load(platform, environ)
        name, text = session.worker_env()
        adv["cookies_env"] = name
        env[name] = text                                                                 # the worker is handed this one named secret and nothing else of ours
    job = wc.build_job([{"url": url, "advanced": adv}], settings, contact)
    job["return_html"] = True
    job["retry"] = {"attempts": 1, "backoff_seconds": 0}                                  # one attempt: a challenge page is never asked for again with the same session
    got = wc.run_worker(job, python, timeout=timeout, environ=env, runner=runner)
    results = got.get("results") or []
    if not results:
        raise K.Failure(K.UPSTREAM_BROKEN, "the Scrapling worker returned nothing for the page")
    return results[0]


def _evidence(platform, res, session, plain):
    """What the page showed, from the worker's answer, with no secret: see sessions.page_evidence. Adds how it was fetched and the cookie NAMES sent and sent back."""
    err = res.get("error") or {}
    ev = S.page_evidence(platform, res.get("final_url") or "", res.get("html") or "", res.get("status") or 0, res.get("text") or "")
    ev.update(html_truncated=bool(res.get("html_truncated")), fetched_with=res.get("fetched_with") or ("plain HTTP" if plain else "browser"), cookies_sent=sorted(session.cookie_jar()), cookies_back=list(res.get("cookie_names_back") or []),
              worker_error=(f"{err.get('code')}: {' '.join(str(err.get('message')).split('Call log:')[0].split())}"[:300] if err else ""))
    return ev


CHALLENGE_WORDS = ("just a moment", "attention required", "cf-chl", "challenge-platform", "verify you are human", "enable javascript and cookies to continue", "captcha")


def looks_like_challenge(status, html, title=""):
    """A bot-check page (Cloudflare's 'Just a moment...' and the like) answered with a refusal status: the platform is blocking the runner, whatever the worker called it."""
    if int(status or 0) not in (401, 403, 429, 503):
        return False
    blob = (str(title) + " " + str(html or "")[:20000]).lower()
    return any(word in blob for word in CHALLENGE_WORDS)


DEBUG_DIR = Path("debug") / "session-debug"
CLASSES = (("login wall", ("log in", "sign in", "log into", "create new account")), ("checkpoint", ("checkpoint", "confirm your identity", "suspicious", "verify your account")),
           ("error page", ("something went wrong", "server error", "internal server error", "this page isn't available", "service unavailable", "bad gateway")))


def _page_class(status, html, title):
    """What the page the worker saw WAS, in plain words: an error page (5xx), a challenge, a checkpoint, a login wall, empty or a normal page."""
    blob = (str(title) + " " + str(html or "")[:30000]).lower()
    if int(status or 0) >= 500:
        return f"platform error page (HTTP {status})"
    if looks_like_challenge(status, html, title):
        return "bot-check / challenge page"
    if not html:
        return "empty answer (no page body)"
    for name, words in CLASSES:
        if any(w in blob for w in words):
            return name
    return "normal page with no login-wall, checkpoint or error marker"


def _redact(text, session):
    """The page sample with every cookie VALUE of the stored session removed (names stay): nothing secret is ever written."""
    out = str(text or "")
    try:
        values = [str(v) for v in session.cookie_jar().values() if v and len(str(v)) >= 6]
    except Exception:                                                                      # noqa: BLE001
        values = []
    for v in values:
        out = out.replace(v, "[REDACTED]")
    try:                                                                                   # ANSWERS-14: also every other cookie/token/session value, auth header and e-mail address in the sample
        from .debug_scrub import scrub_text
        out = scrub_text(out)
    except Exception:                                                                      # noqa: BLE001 - the workflow's scrub step runs again before the upload
        pass
    return out


def debug_evidence(platform, spec, res, session, streak, second=None):
    """FOLLOW-UP 32 RF13 (Facebook CANNOT CHECK 500 with no debug): everything that makes a CANNOT CHECK / BLOCKED diagnosable without guessing: the exact page asked for, the status and redirect chain, the worker/engine used, what the worker saw (title, class of page, markers), size, timing, the second attempt WITHOUT the session (is it the platform or the session?), a sanitised page sample on disk and the verdict on why. Names only for secrets."""
    html = res.get("html") or ""
    status = int(res.get("status") or 0)
    ev = {"url_requested": spec["check_url"], "final_url": res.get("final_url") or spec["check_url"], "status": status, "redirects": list(res.get("redirects") or res.get("redirect_chain") or []) or ([res.get("final_url")] if res.get("final_url") and res.get("final_url") != spec["check_url"] else []),
          "worker": res.get("fetched_with") or "Scrapling worker (stealth browser, stored session cookies by name)", "title": S.page_evidence(platform, res.get("final_url") or "", html, status, res.get("text") or "").get("title", ""),
          "page_class": _page_class(status, html, ""), "bytes": len(html.encode("utf-8", "ignore")), "elapsed_ms": res.get("elapsed_ms") or res.get("duration_ms"), "worker_error": str((res.get("error") or {}).get("message") or "")[:200].split("Call log:")[0].strip(),
          "cookies_sent_names": sorted(session.cookie_jar()) if session is not None else [], "cannot_check_streak": streak}
    if second is not None:
        s_html, s_status = second.get("html") or "", int(second.get("status") or 0)
        ev["second_attempt_without_session"] = {"route": "same worker, no stored session (is the platform itself answering?)", "status": s_status, "page_class": _page_class(s_status, s_html, ""), "bytes": len(s_html.encode("utf-8", "ignore"))}
        ev["why"] = ("the platform answers the same error to a visit with NO session as well, so this is the platform or this runner's address, not the stored session" if s_status == status and status >= 500 else
                     "the same page loads without the session (status %s) but failed with it: look at the session (a bad or half-expired capture)" % s_status if s_status and s_status < 400 else
                     "both attempts failed differently (with session %s, without %s): worker or network trouble, not judged" % (status, s_status))
    else:
        ev["why"] = "no second attempt could be made"
    ev["who_acts_next"] = ("nobody needs to act on the cookie: the platform answered an error even without it; the check repeats every Acceptance run" if "NO session" in ev["why"] else "Harish only if the without-session page loads and the session still fails; otherwise nothing: the check repeats next run")
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        sample = _redact(html, session)[:4000]
        (DEBUG_DIR / f"{platform}.html").write_text(sample, encoding="utf-8")
        from .debug_scrub import scrub_text                                                  # ANSWERS-14: the evidence file too (a final URL can carry a token)
        (DEBUG_DIR / f"{platform}.json").write_text(scrub_text(json.dumps(ev, indent=2, default=str)), encoding="utf-8")
        ev["artifact"] = f"{DEBUG_DIR}/{platform}.json and .html (the 'debug' artifact of this run; cookie values removed)"
    except OSError as exc:
        ev["artifact"] = f"could not be written ({exc.__class__.__name__})"
    return ev


def debug_lines(platform, ev):
    """The evidence as printed lines (names only)."""
    sec = ev.get("second_attempt_without_session") or {}
    return [f"{platform} debug: asked {ev['url_requested']} -> final {ev['final_url']}, HTTP {ev['status']}, redirects {ev['redirects'] or 'none'}, {ev['bytes']} bytes, via {ev['worker']}",
            f"{platform} debug: the worker saw: {ev['page_class']}; title '{str(ev['title'])[:80]}'; cookie names sent {', '.join(ev['cookies_sent_names']) or 'none'}; worker error '{ev['worker_error'] or 'none'}'",
            f"{platform} debug: second attempt without the session: HTTP {sec.get('status', 'n/a')}, {sec.get('page_class', 'not made')}",
            f"{platform} debug: why: {ev['why']}; who acts next: {ev['who_acts_next']}; cannot-check streak {ev['cannot_check_streak']}; evidence kept: {ev['artifact']}"]


TWSCRAPE_SCRIPT = Path(__file__).resolve().parent / "x_twscrape_check.py"


def twscrape_layer(session, environ, runner=subprocess.run, timeout=150):
    """The last resort for X when x.com shows the runner a bot-check: contentintel/x_twscrape_check.py in its own environment (TWSCRAPE_PYTHON). Returns {"state": accepted, rejected or unreachable,
    "detail": why}. Nothing is installed or run when the environment is not there: that is 'unreachable' with the reason. The program is handed only this one session's cookies."""
    python = (environ.get("TWSCRAPE_PYTHON") or "").strip()
    if not python or not Path(python).exists():
        return {"state": "unreachable", "detail": "the twscrape environment is not installed here (TWSCRAPE_PYTHON), so X's profile interface was not asked"}
    env = {"X_SESSION_COOKIES": json.dumps(session.cookie_jar(), separators=(",", ":")), "TWS_TELEMETRY": "0", "DO_NOT_TRACK": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "PATH": environ.get("PATH", "/usr/bin:/bin"), "HOME": environ.get("HOME", "/tmp")}
    try:
        done = runner([python, str(TWSCRAPE_SCRIPT)], env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"state": "unreachable", "detail": f"the twscrape check could not be run ({exc.__class__.__name__})"}
    lines = [ln for ln in (done.stdout or "").splitlines() if ln.strip().startswith("{")]
    try:
        got = json.loads(lines[-1])
        state, detail = str(got["state"]), str(got.get("detail", ""))[:600]
    except (IndexError, ValueError, KeyError):
        return {"state": "unreachable", "detail": f"the twscrape check gave no answer (exit {done.returncode})"}
    return {"state": state if state in ("accepted", "rejected", "unreachable") else "unreachable", "detail": detail}


PROOF_ROUTE = "rendered page, stored cookies"
EVIDENCE_DEFAULTS = {"fetched_with": "", "status": None, "landed": "", "title": "", "logged_in_found": [], "logged_in_missing": [], "logged_in_text_found": [], "logged_in_text_missing": [], "visible_text_available": False,
                     "logged_out_in_text": [], "logged_out_only_in_code": [], "cookies_sent": [], "cookies_back": [], "password_field": False, "login_word_in_address": "", "text_starts": "", "html_chars": 0, "scripts": 0, "noscript": 0, "body_ids": [], "worker_error": "", "browser_proof": ""}
BROWSER_PROOF = ("tiktok", "instagram")                      # platforms whose proof is the RENDERED page loaded with the stored cookies through the collectors' own browser (Acceptance read both that way: "login ok, 3 items"); the Scrapling worker's 3 second one-shot load kept giving half-drawn pages (TikTok) and a redirect loop (Instagram)
CONTINUE_CLICK_WORKER = ("facebook",)                       # ANSWERS I2: platforms judged by the worker whose refusal page is Meta's saved-profile page; the click runs in the collectors' own browser
PROOF_WAITS = (3, 3, 6, 9)                                   # seconds waited before each look at the SAME page: a half-drawn page is given time, a challenge page is never asked again


PROOF_SIGNS = ("logged_in_any", "login_wall_any", "signed_out_any", "challenge_any", "warning_any")


def _proof_look(platform, browser, site_cfg, ev, tag):
    """ANSWERS N12 (Harish, 23 Dec 2026: "if we had the debug file we can resolve it"): what the rendered page showed when the verdict was made, for the debug file, with no secret in it: the page title
    (scrubbed), where it landed (no query or fragment), which of browser.yaml's signs were on the page (selectors, never page text) and a picture through the browser's own screenshot, which blurs the
    account's name and picture first (ANSWERS-14). It never changes the verdict: any part that cannot be read is said and the rest goes on."""
    try:
        title = str(browser.page.title() or "")
    except Exception:                                                                    # noqa: BLE001
        title = ""
    try:
        from .debug_scrub import scrub_text
        title = scrub_text(title)
    except Exception:                                                                    # noqa: BLE001 - the workflow's scrub step runs again before the upload
        pass
    look = {"title": " ".join(title.split())[:120], "landed": S._landed(getattr(browser, "url", "") or "")}
    signs = {}
    for key in PROOF_SIGNS:
        found = []
        for sel in site_cfg.get(key) or []:
            try:
                if browser.exists([sel]):
                    found.append(sel)
            except Exception:                                                            # noqa: BLE001
                continue
        signs[key] = found
    look["signs_found"] = signs
    picture = ""
    logged_in = tag == "accepted" or bool(signs.get("logged_in_any"))                     # ANSWERS L2: a page that showed a logged-in state: no HTML kept, the picture pixelated as a whole
    shown = [s for s in signs.get("logged_in_any") or []]
    shot = getattr(browser, "screenshot", None)
    if callable(shot):
        try:
            if logged_in:
                name = f"sessions-check-{platform}-{tag}"
                try:
                    picture = shot(name, logged_in=True, signs=shown) or ""
                except TypeError:                                                        # a browser without the switch: the files it wrote are made private just below
                    picture = shot(name) or ""
            else:
                picture = shot(f"sessions-check-{platform}-{tag}") or ""
        except Exception:                                                                # noqa: BLE001
            picture = ""
    if logged_in:
        saved = bool(picture) and Path(picture).is_file()
        look["private"] = _privatise(browser, f"sessions-check-{platform}-{tag}", picture, shown)
        if saved and not Path(picture).is_file():
            picture = ""                                                                 # it could not be pixelated, so it was removed
    look["picture"] = (Path(picture).name + (" (pixelated as a whole: a logged-in page; its HTML was left out on purpose)" if logged_in else "")) if picture else "none (the picture could not be taken)"
    ev["look"] = look                                                                    # kept apart from the verdict's evidence: it goes to the debug file and the log, never into the saved sessions_health.json
    return ev


def _privatise(browser, name, picture, signs):
    """ANSWERS L2: whatever the browser wrote for a logged-in page is made private: the HTML removed (a note in its place), the picture pixelated as a whole. Never changes a verdict."""
    try:
        from .debug_scrub import privatise_logged_in_proof
        target = Path(picture) if picture and Path(picture).is_file() else (Path(str(browser.debug_dir)) / f"{name}.png" if getattr(browser, "debug_dir", None) else None)
        if target is None:
            return {"page": "no page was saved", "picture": "none"}
        return privatise_logged_in_proof(target, signs)
    except Exception as exc:                                                             # noqa: BLE001 - the workflow's scrub step leaves out any *-accepted.html before the upload as well
        return {"page": f"could not be made private here ({exc.__class__.__name__}); the scrub step before the upload leaves it out", "picture": "see the scrub step"}


def browser_proof(platform, spec, session, *, cfg_path="browser.yaml", opener=None, sleep=None):
    """Judge a stored session by the login markers on the rendered home page, loaded WITH the stored cookies in a real browser (the collectors' own `open_browser` and `session_state`, the markers listed in browser.yaml).
    Returns None when this proof cannot be made here (no markers for the platform, no cookies, no browser engine): the caller then uses the older route. Otherwise {'state', 'reason', 'evidence'} with state ACCEPTED (markers of a
    logged-in page), REJECTED (the login wall), BLOCKED (a challenge or an account warning: never retried, never judged), UNCONFIRMED (nothing either way after waiting and one reload) or CANNOT CHECK (the page did not open).
    Only the logged-in markers of a page loaded with the stored session count: the public-profile read and the Apify lane are not our cookies and can never prove a session."""
    import time
    from . import browser as B
    from . import collectors as C
    if opener is None and os.environ.get("CONTENTINTEL_SESSIONS_BROWSER_PROOF", "1") == "0":           # the Tests runner switches the real browser off; a run of the tool leaves it on (the default)
        return None
    sleep = sleep or time.sleep
    try:
        cfg = B.load_browser_settings(cfg_path)
    except Exception:                                                                    # noqa: BLE001
        return None
    site_cfg = (cfg.get("sites") or {}).get(platform)
    cookies_text = session.browser_cookies_json() if session is not None else ""                           # the STORED SESSION's own cookies (the *_SESSION_B64 secret): it is a different capture from the collectors' *_COOKIES secret, so a logged-in Acceptance login says nothing about it
    if not site_cfg or not site_cfg.get("logged_in_any") or not site_cfg.get("home") or not cookies_text.strip():
        return None
    ev = {"route": PROOF_ROUTE, "polls": 0, "reloaded": False}

    def looked(state, reason):                                                           # ANSWERS N12: every verdict carries what the page showed (title, landing, signs found, a masked picture); names and selectors only
        _proof_look(platform, browser, site_cfg, ev, state.lower().replace(" ", "-"))
        return {"state": state, "reason": reason, "evidence": ev}
    try:
        manager = (opener or B.open_browser)(platform, cfg, B.site_pacing(cfg, platform), cookies_text, "debug/sessions-proof", headless=True)
        browser = manager.__enter__()
    except Exception as exc:                                                             # noqa: BLE001 - no browser engine here: the older route answers, and the row says the proof could not run
        return {"unavailable": f"the browser could not start ({type(exc).__name__}: {str(exc)[:120]})"}
    try:
        try:
            browser.open(site_cfg["home"])
        except Exception as exc:                                                         # noqa: BLE001 - the page did not open (a redirect loop, a refused connection)
            return looked(CANNOT_CHECK, f"the browser could not open {spec['label']}'s home page ({str(exc)[:200]}); nothing was judged, this is not the platform's answer about the session")
        for attempt, wait in enumerate(PROOF_WAITS):
            sleep(wait)
            ev["polls"] = attempt + 1
            ev["landed"] = str(getattr(browser, "url", "") or "")[:200]
            if account_check_landing(getattr(browser, "url", "")):                        # AUDIT-FIX C13: the account's own security check needs the owner, it is not a half-drawn page
                return looked(REJECTED, account_check_reason(spec["label"], getattr(browser, "url", "")))
            warning = C.warning_seen(browser, site_cfg)
            if warning:
                return looked(BLOCKED, f"{spec['label']} is showing a warning to the account ({warning}); the session was not judged and the page is not asked again")
            state = C.session_state(browser, site_cfg)
            if state == "challenge":                                                     # a challenge page is never asked for again with the same session
                return looked(BLOCKED, f"{spec['label']} showed a bot-check or challenge page to this runner, so the session itself could not be judged (not asked again); this is the platform blocking the runner, not a bad session")
            if state == "ok":
                return looked(ACCEPTED, f"the rendered {spec['label']} page, loaded with the stored cookies, showed a logged-in state (check {ev['polls']})")
            if state == "login_wall":
                tried = continue_click(platform, browser, site_cfg, ev, sleep, lambda b: C.session_state(b, site_cfg))          # ANSWERS I2: the saved profile's blue Continue is tried before any REJECTED
                if tried and tried["state"] == "ok":
                    return looked(ACCEPTED, f"the rendered {spec['label']} page, loaded with the stored cookies, showed the saved-profile page; {tried['said']} and the site let it in (no password typed)")
                if tried and tried["state"] == "challenge":
                    return looked(BLOCKED, f"{spec['label']} showed its saved-profile page; {tried['said']} and the site then showed a security check: the owner clears it (the session was not judged)")
                return looked(REJECTED, f"the rendered {spec['label']} page, loaded with the stored cookies, showed its login wall" + (f"; {tried['said']}" if tried else "") + ": the stored session was not accepted; capture a new one")
            if attempt == len(PROOF_WAITS) - 2 and not ev["reloaded"]:                   # a half-drawn page: one reload, then the last look
                try:
                    browser.open(site_cfg["home"])
                    ev["reloaded"] = True
                except Exception:                                                        # noqa: BLE001
                    break
        return looked(UNCONFIRMED, "no sign of being logged in was found on the rendered page after waiting and one reload (it gave no logged-out sign either)")
    finally:
        try:
            manager.__exit__(None, None, None)
        except Exception:                                                                # noqa: BLE001
            pass


CONTINUE_CLICK_ENV = "CONTENTINTEL_SESSIONS_CONTINUE_CLICK"                     # ANSWERS I2: ON by default; "0" switches the saved-profile Continue click off in the Sessions check (and in Acceptance, which runs it)
FACEBOOK_SITE = {"home": "https://www.facebook.com/", "saved_profile": ""}            # ANSWERS I2: Facebook's check keeps the Scrapling worker's verdict; only its saved-profile page is opened in the collectors' own browser. No name: the one-profile route


def continue_click(platform, browser, site_cfg, ev, sleep, judge):
    """ANSWERS I2 (Muse, 29 Dec: 'no new capture until blue Continue is tried and still refused with evidence'): on the saved-profile page, click the ONE saved profile's blue Continue once (browser.click_saved_profile:
    never 'Use another profile', never 'Create new account', never a password), wait, and judge the page again. Returns None when the click is switched off or this browser cannot click, else
    {'state': 'ok' | 'login_wall' | 'challenge' | 'unknown' | 'not_clicked', 'said': words for the verdict}. ev['continue_click'] keeps what happened for the debug file and the log (names never)."""
    from . import instagram_guard as _igg
    if platform == _igg.SITE and _igg.one_capture_on(site_cfg):                          # ANSWERS L (1 Jan 2027, owner requirement 2): at Instagram's first login page the check stops; no Continue click
        ev["continue_click"] = {"tried": False, "why": "one capture per run (browser.yaml instagram one_capture: true): after Instagram's first login page nothing more is tried"}
        return None
    if os.environ.get(CONTINUE_CLICK_ENV, "1") == "0":
        ev["continue_click"] = {"tried": False, "why": f"switched off by the owner ({CONTINUE_CLICK_ENV}=0)"}
        return None
    click = getattr(browser, "click_saved_profile", None)
    if not callable(click):
        return None
    try:
        clicked = bool(click(str(site_cfg.get("saved_profile") or "")))
    except Exception:                                                                    # noqa: BLE001 - a failed click keeps today's verdict
        clicked = False
    if not clicked:
        ev["continue_click"] = {"tried": True, "clicked": "nothing (the saved profile's Continue button was not found on the page)"}
        return {"state": "not_clicked", "said": "the saved profile's Continue button was not found on the page, so nothing was clicked"}
    try:
        sleep(6)
        after = judge(browser)
    except Exception:                                                                    # noqa: BLE001
        after = "unknown"
    what = str(getattr(browser, "last_profile_click", "") or "the saved profile's Continue button")
    seen = str(getattr(browser, "last_profile_after", "") or "")
    ev["continue_click"] = {"tried": True, "clicked": what, "after": seen or "not looked at", "state_after": after}
    words = {"ok": "a logged-in page", "login_wall": "its login page again", "challenge": "a security check", "unknown": "no clear sign either way"}.get(after, after)
    return {"state": after, "said": f"{what} was clicked and the site then showed {words}" + (f" ({seen})" if seen and after != "ok" else "")}


def facebook_continue_check(platform, spec, session, *, cfg_path="browser.yaml", opener=None, sleep=None):
    """ANSWERS I2: Facebook's stored session was refused by the worker's read (its own Meta saved-profile 'Continue' page, Harish's screenshot of 29 Dec). Before that REJECTED stands, the same page is
    opened in the collectors' own browser with the SAME stored cookies and the one saved profile's blue Continue is clicked once (no password, no other button). Returns None when it cannot be tried here
    (switched off, Tests, no browser, no cookies): the worker's verdict then stands exactly as before; else {'state', 'said', 'evidence'}."""
    import time
    from . import browser as B
    if os.environ.get(CONTINUE_CLICK_ENV, "1") == "0":
        return {"state": "off", "said": f"the Continue click is switched off ({CONTINUE_CLICK_ENV}=0)", "evidence": {}}
    if opener is None and os.environ.get("CONTENTINTEL_SESSIONS_BROWSER_PROOF", "1") == "0":
        return None
    sleep = sleep or time.sleep
    cookies_text = session.browser_cookies_json() if session is not None else ""
    if not cookies_text.strip():
        return None
    try:
        cfg = B.load_browser_settings(cfg_path)
    except Exception:                                                                    # noqa: BLE001
        return None
    site_cfg = {**FACEBOOK_SITE, **((cfg.get("sites") or {}).get(platform) or {})}
    ev = {"route": "rendered page, stored cookies, saved-profile Continue click"}
    try:
        manager = (opener or B.open_browser)(platform, cfg, dict(cfg.get("pacing") or {}), cookies_text, "debug/sessions-proof", headless=True)
        browser = manager.__enter__()
    except Exception as exc:                                                             # noqa: BLE001
        return {"state": "cannot", "said": f"the Continue click could not be tried (the browser could not start: {type(exc).__name__})", "evidence": ev}
    try:
        try:
            browser.open(site_cfg["home"])
            sleep(6)
        except Exception as exc:                                                         # noqa: BLE001
            return {"state": "cannot", "said": f"the Continue click could not be tried (the page did not open: {str(exc)[:120]})", "evidence": ev}

        def judge(b):
            url = str(getattr(b, "url", "") or "")
            if account_check_landing(url):
                return "challenge"
            ok, _why = S.check_logged_in(platform, url, b.html() if callable(getattr(b, "html", None)) else "", 200)
            return "ok" if ok else "login_wall"
        if judge(browser) == "ok":
            return {"state": "ok", "said": "the rendered page, loaded with the same stored cookies, was already logged in (nothing needed clicking)", "evidence": ev}
        tried = continue_click(platform, browser, site_cfg, ev, sleep, judge)
        name = f"sessions-check-{platform}-after-continue"
        if tried and tried.get("state") == "ok":                                             # ANSWERS L2: the Continue click let it in: a logged-in page, so no HTML and a pixelated picture
            try:
                try:
                    pic = browser.screenshot(name, logged_in=True, signs=["the site let the saved profile in"]) or ""
                except TypeError:
                    pic = browser.screenshot(name) or ""
            except Exception:                                                            # noqa: BLE001
                pic = ""
            ev["private"] = _privatise(browser, name, pic, ["the site let the saved profile in"])
        else:
            try:
                browser.screenshot(name)
            except Exception:                                                            # noqa: BLE001
                pass
        if tried is None:
            return {"state": "cannot", "said": "the Continue click could not be tried (this browser cannot click)", "evidence": ev}
        return {**tried, "evidence": ev}
    finally:
        try:
            manager.__exit__(None, None, None)
        except Exception:                                                                # noqa: BLE001
            pass


def continue_click_lines(platform, ev):
    """The log line of the Continue click (ANSWERS I2), the proof the next Sessions and Acceptance runs print."""
    cc = (ev or {}).get("continue_click")
    if not cc:
        return []
    if not cc.get("tried"):
        return [f"{platform} Continue click: not tried ({cc.get('why', '')})"]
    return [f"{platform} Continue click: clicked {cc.get('clicked')}" + (f"; after the click the page showed {cc.get('after')}" if cc.get("after") else "") + (f"; then judged: {cc.get('state_after')}" if cc.get("state_after") else "")]


SESSIONS_DEBUG_DIR = Path("debug") / "sessions-check"
_ATTEMPT_KEEP = ("polls", "reloaded")


def _proof_attempt(secret, session, got):
    """ANSWERS N12: one rendered-page check, for the debug file and the log: the secret's NAME, the verdict, the capture's expiry, the cookie NAMES it holds and what the page showed. Never a value."""
    ev = got.get("evidence") or {}
    try:
        names = sorted(session.names())
    except Exception:                                                                    # noqa: BLE001
        names = []
    try:
        expires = session.expires_on()
    except Exception:                                                                    # noqa: BLE001
        expires = ""
    return {"secret_name": secret or "unnamed", "state": got.get("state", ""), "reason": " ".join(str(got.get("reason", "")).split())[:300], "expires_on": expires, "cookie_names": names,
            **{k: ev[k] for k in _ATTEMPT_KEEP if k in ev}, **(ev.get("look") or {"landed": ev.get("landed", "")} if ("look" in ev or "landed" in ev) else {}),
            **({"continue_click": ev["continue_click"]} if ev.get("continue_click") else {})}


def proof_debug_lines(platform, attempts):
    """The debug file's contents as log lines (names, dates, the landing page, the title and the signs found only)."""
    out = []
    for n, a in enumerate(attempts, 1):
        signs = a.get("signs_found") or {}
        seen = "; ".join(f"{k}: {', '.join(v)}" for k, v in signs.items() if v) or "none of browser.yaml's signs"
        out.append(f"{platform} debug {n}: secret {a['secret_name']}: {a['state']}; capture expires {a.get('expires_on') or 'unknown'}; cookie names {', '.join(a.get('cookie_names') or []) or 'none'}")
        if "landed" in a or "title" in a:
            out.append(f"{platform} debug {n}: landed on {a.get('landed') or 'no address'}; title '{a.get('title') or ''}'; {a.get('polls', 0)} look(s){'; reloaded once' if a.get('reloaded') else ''}; signs on the page: {seen}; picture {a.get('picture') or 'none'}")
        out.extend(f"{platform} debug {n}: {line}" for line in continue_click_lines(platform, a))
    return out


def _write_proof_debug(platform, got, attempts):
    """ANSWERS N12: debug/sessions-check/<platform>.json, uploaded as the run's 'debug' artifact after the workflow's scrub step. Scrubbed here too; names, dates, addresses without a query and selectors only."""
    try:
        from .debug_scrub import scrub_text
        SESSIONS_DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        body = {"platform": platform, "verdict": got.get("state", ""), "why": " ".join(str(got.get("reason", "")).split()), "checks": attempts,
                "note": "the secrets are named (secret_name), never shown; cookie VALUES, passwords and session values are never written; pictures are taken with the account's name and picture blurred"}
        path = SESSIONS_DEBUG_DIR / f"{platform}.json"
        path.write_text(scrub_text(json.dumps(body, indent=2, default=str)), encoding="utf-8")
        return f"{platform} debug: written to {path} (the run's 'debug' artifact, scrubbed before upload)"
    except Exception as exc:                                                             # noqa: BLE001 - a debug file never changes the verdict
        return f"{platform} debug: the debug file could not be written ({exc.__class__.__name__})"


def check_platform(platform, settings, contact, python, *, environ=None, runner=subprocess.run, now="", ledger=None, offline=False, proof=None, continue_check=None, ig_site_cfg=None, shared_gap=False):
    """One platform's result as a dict: state (ACCEPTED, REJECTED, EXPIRED, BAD CAPTURE, CANNOT CHECK, UNCONFIRMED, NOT SET UP or OFF), why, expiry and the day it was last proved.
    `offline` makes no request (status only). Never raises."""
    environ = os.environ if environ is None else environ
    now = _now(now)
    spec = S.PLATFORMS[platform]
    row = {"platform": platform, "label": spec["label"], "secret": spec["secret"], "can": spec["can"], "lifetime": spec["lifetime"], "state": "", "reason": "", "expires_on": "", "days_left": "", "proved_on": ""}

    ig = {}                                                                              # ANSWERS L: Instagram's gate for this check (address verdict, shared page log, override), set below

    def done(state, reason, record=True, via="browser"):
        if row.get("from_secret") and state not in (OFF, NOT_SET_UP):
            reason = f"{reason} [session read from the secret {row['from_secret']}]"              # F24 2.7: which secret the checked session came from (a NAME, never a value): the login session or the older capture
        row.update(state=state, reason=reason, via=via)
        if ig and record and not offline and state in LOADED_STATES and (row.get("evidence") or row.get("proof_attempts")) and not ig.get("recorded"):
            _instagram_record(ig, row, state, reason, now, environ, ledger)                  # ANSWERS L (owner requirements 3 and 6): this load goes on the clock Acceptance and Collect share, with its telemetry
        if ledger is not None:
            if record and not offline:
                checked = [a.get("secret_name") for a in row.get("proof_attempts") or [] if a.get("secret_name") and a.get("state") not in ("NOT USABLE", "NOT CHECKED", "NOT TRIED")] or ([row["from_secret"]] if row.get("from_secret") else [])
                ledger.record(platform, state, reason, now, via=via, evidence=row.get("evidence"), expires_on=row.get("expires_on", ""), days_left=row.get("days_left", ""), twscrape=row.get("twscrape"),
                              route_note=(f"address hash {ig['chk'].get('here_hash')}, {(row.get('evidence') or {}).get('fetched_with') or PROOF_ROUTE}" if ig.get("chk") else ""),          # ANSWERS L (owner requirement 5)
                              secret=row.get("from_secret", ""), checked=checked)          # ANSWERS H1
                if ig.get("telemetry"):
                    _att = ledger.data.setdefault(platform, {}).setdefault("attempts", [])
                    _att.append(ig["telemetry"])
                    del _att[:-10]
                row["reason"] = ledger.data.get(platform, {}).get("reason", row["reason"]) if ledger.data.get(platform) else row["reason"]
            elif state == HELD and not offline:
                ledger.data.setdefault(platform, {"state": "", "reason": "", "checked_at": "", "proved_on": ""})["held"] = {"at": now, "why": " ".join(str(reason).split())[:REASON_LIMIT]}
            row["proved_on"], row["proved_via"] = ledger.proved_on(platform), ledger.proved_via(platform)
        return row

    on, why = switched_on(settings, platform)
    if not on:
        return done(OFF, why, record=False)
    try:
        session = S.load(platform, environ, now)
    except K.Failure as exc:
        text = str(exc)
        if "is not set" in text:
            return done(NOT_SET_UP, f"add the secret {spec['secret']} (capture one by hand: docs/platform/session-capture-guide.md)")
        return done(EXPIRED if exc.code == K.NEED_LOGIN else BAD_CAPTURE, text)
    row.update(expires_on=session.expires_on(), days_left="" if session.days_left() is None else session.days_left(), from_secret=str(getattr(session, "from_secret", "") or ""))
    if offline:
        proof = f"proved live on {ledger.proved_on(platform)[:10]}" if ledger is not None and ledger.proved(platform, now) else "not yet proved against the live site"
        return done("PRESENT", f"stored session present and not expired; {proof}", record=False)
    if platform == INSTAGRAM:                                                            # ANSWERS L (1 Jan 2027, owner requirements 1, 3 and 4): the pinned address, then the shared gap (with the owner override), before Instagram is opened
        held = _instagram_gate(ig, row, environ, now, ledger if shared_gap else None, ig_site_cfg)
        if held:
            return done(HELD, held, record=False)
    unavailable = ""
    if platform in BROWSER_PROOF:
        got = (proof or browser_proof)(platform, spec, session)
        if got is not None and "unavailable" in got:                                      # no browser engine in this run: the older route answers, and the evidence says the rendered-page proof did not run
            unavailable = got["unavailable"]
            got = None
        else:
            unavailable = ""
        if got is not None:
            attempts = [_proof_attempt(row["from_secret"], session, got)]
            if got["state"] in (REJECTED, BLOCKED) and platform == INSTAGRAM and ig.get("one_capture"):
                # ANSWERS L (owner requirement 2): Instagram uses ONE capture per run: the next stored secret is NOT tried after the first login wall or challenge; it stays an offline backup, and the log says so
                _untried = [name for name, _other in S.load_all(platform, environ, now) if name != row["from_secret"]]
                for name in _untried:
                    attempts.append({"secret_name": name, "state": "NOT TRIED", "reason": "one capture per run (browser.yaml instagram one_capture: true): kept as an offline backup, not loaded after the first refusal"})
                if _untried:
                    got = {**got, "reason": f"{got['reason']}; the other stored secret(s) {', '.join(_untried)} were NOT tried: one capture per run (browser.yaml instagram one_capture), they stay offline backups"}
            elif got["state"] == REJECTED:                                                  # ANSWERS N10: the first stored session was refused by the platform's own page: the next SET secret is checked too, so a newer capture is never ignored
                first = f"{row['from_secret'] or 'the first secret'} was REJECTED ({' '.join(str(got['reason']).split())[:140]})"
                others = []
                for name, other in S.load_all(platform, environ, now):
                    if name == row["from_secret"]:
                        continue
                    if isinstance(other, K.Failure):
                        attempts.append({"secret_name": name, "state": "NOT USABLE", "reason": " ".join(str(other).split())[:300]})
                        others.append(f"{name} could not be used ({str(other)[:120]})")
                        continue
                    nxt = (proof or browser_proof)(platform, spec, other)
                    if nxt is None or "unavailable" in nxt or "state" not in nxt:
                        attempts.append({"secret_name": name, "state": "NOT CHECKED", "reason": str((nxt or {}).get("unavailable") or "the rendered-page proof could not run")[:300]})
                        others.append(f"{name} could not be checked")
                        continue
                    attempts.append(_proof_attempt(name, other, nxt))
                    if nxt["state"] == ACCEPTED:
                        session, got = other, {**nxt, "reason": f"{nxt['reason']}; {first}, so the next stored secret, {name}, was checked and the platform accepted it: put the same capture in {row['from_secret']} too, or remove {row['from_secret']}, so every reader uses the working one"}
                        row.update(expires_on=other.expires_on(), days_left="" if other.days_left() is None else other.days_left(), from_secret=name)
                        others = []
                        break
                    others.append(f"{name} was {nxt['state']} too ({' '.join(str(nxt['reason']).split())[:120]})")
                if others:
                    got = {**got, "reason": f"{got['reason']}; the next stored secret was checked as well: {'; '.join(others)}"}
            row["proof_attempts"] = attempts
            row["debug_lines"] = proof_debug_lines(platform, attempts) + [_write_proof_debug(platform, got, attempts)]
            row["evidence"] = {**got.get("evidence", {}), "fetched_with": "browser (rendered page, stored cookies)"}
            if got["state"] == UNCONFIRMED:
                return _ambiguous(done, ledger, platform, got["reason"])
            if got["state"] != CANNOT_CHECK:
                return done(got["state"], got["reason"])
            unavailable = "the rendered-page proof could not open the page (" + str(got["reason"])[:160] + "), so the worker read below gives the evidence"
    def _with_debug(result_row):
        """Attach the debug evidence (and one second attempt WITHOUT the session) to a state that judged nothing."""
        try:
            second = None
            try:
                if result_row.get("state") == CANNOT_CHECK:                                 # a BLOCKED (challenge) page is never asked for again; a page that could not be read is tried once more WITHOUT the session
                    second = _worker_page(platform, spec["check_url"], settings, contact, python, environ, runner, with_session=False, timeout=120)
            except Exception:                                                              # noqa: BLE001 - the second attempt is evidence only
                second = None
            streak = int(((ledger.data.get(platform) or {}).get("cannot_check_streak", 1) or 1)) if ledger is not None else 1
            ev = debug_evidence(platform, spec, res, session, streak, second)
            result_row["debug"] = ev
            result_row["debug_lines"] = debug_lines(platform, ev)
        except Exception as exc:                                                           # noqa: BLE001 - a debug failure never changes the verdict
            result_row["debug_lines"] = [f"{platform} debug: evidence could not be gathered ({exc.__class__.__name__}: {str(exc)[:120]})"]
        return result_row

    try:
        res = _worker_page(platform, spec["check_url"], settings, contact, python, environ, runner, with_session=True)
    except K.Failure as exc:
        return done(CANNOT_CHECK, f"the check could not be made here: {exc}")
    html, final, status = res.get("html") or "", res.get("final_url") or spec["check_url"], int(res.get("status") or 0)
    plain = bool(res.get("browser_note"))
    why_plain = f"the browser could not be used here ({res.get('browser_error') or 'no reason was given'})"
    err = res.get("error") or {}
    row["evidence"] = {**_evidence(platform, res, session, plain), **({"browser_proof": "did not run: " + unavailable} if platform in BROWSER_PROOF and unavailable else {})}
    if account_check_landing(res.get("final_url") or ""):                                    # AUDIT-FIX C13: landed on the account's own security check: the owner clears it and captures a new session
        return done(REJECTED, account_check_reason(spec["label"], res.get("final_url")))
    refused = "err_http_response_code_failure" in str(err.get("message", "")).lower()                  # the browser's own words for a platform that answers an automated visit with an error status
    if err and err.get("code") != "PLATFORM_BLOCKED" and not refused and not WALL.search(str(err.get("message", ""))) and int(status or 0) not in (401, 403) and not looks_like_challenge(status, html, row["evidence"]["title"]):
        return _with_debug(done(CANNOT_CHECK, f"the Scrapling worker could not read the page cleanly ({humanise_error(err.get('code'), err.get('message', ''), platform)}), so nothing was judged; this is not the platform's answer"))
    if err.get("code") == "PLATFORM_BLOCKED" or refused or looks_like_challenge(status, html, row["evidence"]["title"]):
        blocked = ((f"{spec['label']}: {humanise_error(err.get('code'), err.get('message', ''), platform)}, so the session itself could not be judged" if refused else
                    f"{spec['label']} showed a bot-check or challenge page to this runner, so the session itself could not be judged")
                   + (f"; and {why_plain}" if plain else "") + ". This is the platform blocking the runner, not a bad session")
        if platform == "x":                                                              # the approved last resort: ask X's own profile interface, with the two cookies already stored
            layered = twscrape_layer(session, environ, runner)
            row["twscrape"] = layered
            via = "checked through twscrape because x.com's web page showed the runner a challenge"
            if layered["state"] == "accepted":
                return done(ACCEPTED, f"{layered['detail']} ({via}; so the browser read of x.com is not proved)", via="twscrape")
            if layered["state"] == "rejected":
                return done(REJECTED, f"{layered['detail']} ({via})")
            blocked += f". The last-resort twscrape check could not judge it either: {layered['detail']}"
            if "403" in layered["detail"]:
                blocked += ". X has answered 403 to this runner's address on both routes (its web page and its profile interface) and has also accepted it (the check of 14 Nov 2026 reached x.com/home logged in), so it is intermittent: when it blocks, its session cannot be proved from GitHub's servers and only a different network address would change that"
        return _with_debug(done(BLOCKED, blocked))
    if not html:
        if status in (401, 403):
            return done(REJECTED, f"the site answered {status}: either it refused the session or it blocked this runner; capture a new session, and if it repeats the platform blocks runners")
        return _with_debug(done(CANNOT_CHECK, f"the page could not be read ({err.get('code') or status or 'no answer'}): {err.get('message') or 'no page came back'}"))
    ok, reason = S.check_logged_in(platform, final, html, status or 200, text=res.get("text"))
    if ok:
        return done(ACCEPTED, "the platform's own page showed a logged-in state" + (f" (read over plain HTTP because {why_plain})" if plain else ""))
    if plain:
        return done(UNCONFIRMED, f"{reason}; but the page was read over plain HTTP because {why_plain}, and this site may only show its logged-in state in a browser")
    if reason.startswith(AMBIGUOUS):                                                      # nothing says logged in, and nothing says logged out either: an error page, a half-drawn page, an empty one
        return _ambiguous(done, ledger, platform, reason)
    if platform in CONTINUE_CLICK_WORKER:                                                  # ANSWERS I2: no REJECTED before the saved profile's blue Continue was tried; anything that stops the click keeps today's verdict
        tried = (continue_check or facebook_continue_check)(platform, spec, session)
        if tried is not None:
            ev = tried.get("evidence") or {}
            row["evidence"] = {**row.get("evidence", {}), "continue_click": ev.get("continue_click") or {"tried": False, "why": tried.get("said", "")}}
            row["debug_lines"] = continue_click_lines(platform, {"continue_click": row["evidence"]["continue_click"]}) or [f"{platform} Continue click: {tried.get('said', '')}"]
            if tried.get("state") == "ok":
                return done(ACCEPTED, f"the worker's read showed the saved-profile page; in the collectors' own browser with the same stored cookies {tried['said']}, so the stored session works with one Continue click (no password typed)")
            if tried.get("state") == "challenge":
                return done(BLOCKED, f"{reason}; {tried['said']}: the owner clears the security check (the session was not judged)")
            return done(REJECTED, f"{reason}; {tried['said']}: the stored session was not accepted; capture a new one")
    return done(REJECTED, f"{reason}: the stored session was not accepted; capture a new one")


INSTAGRAM = "instagram"
LOADED_STATES = (ACCEPTED, REJECTED, BLOCKED, UNCONFIRMED, CANNOT_CHECK)          # the verdicts that followed a real page load (CANNOT CHECK only when evidence says a page was asked for)


def _instagram_site_cfg(given=None, cfg_path="browser.yaml"):
    if given is not None:
        return given
    try:
        from . import browser as B
        return (B.load_browser_settings(cfg_path).get("sites") or {}).get(INSTAGRAM) or {}
    except Exception:                                                                    # noqa: BLE001 - no settings: the rules keep their defaults (both ON), no gap is known
        return {}


class _PageLogFile:
    """The shared page log (read_gate.py) at a given path, read and written exactly as store.Store does it (same keys, two weeks of days kept)."""

    def __init__(self, path):
        self.path = Path(path)

    def read_page_log(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        return {k: (data.get(k) if isinstance(data.get(k), dict) else {}) for k in ("days", "cursor", "last", "outcomes", "history")}

    def write_page_log(self, data):
        keep = sorted(data.get("days", {}))[-14:]
        body = {"days": {d: data["days"][d] for d in keep}, "cursor": data.get("cursor", {}), "last": data.get("last", {}), "outcomes": data.get("outcomes", {}), "history": data.get("history", {})}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.path)


def _instagram_gate(ig, row, environ, now, ledger, site_cfg=None):
    """ANSWERS L (1 Jan 2027, owner requirements 1, 3 and 4): the Sessions check for Instagram (a) opens Instagram logged in only from the owner's ONE pinned address, and (b) asks the shared read gate first,
    so Sessions, Acceptance and Collect keep ONE clock: inside the gap it does not open Instagram and reports the last recorded load instead (the owner override allows one load in a run started by hand).
    Returns the HELD reason, or '' when the load may go ahead (then `ig` holds what the record after the load needs)."""
    from . import instagram_guard as IGG
    from . import read_gate as RG
    cfg = _instagram_site_cfg(site_cfg)
    chk = IGG.check_address(environ, cfg)
    ig.update(chk=chk, cfg=cfg, one_capture=IGG.one_capture_on(cfg), lines=[chk["line"]])
    row["guard_lines"] = ig["lines"]
    if not chk["allowed"]:
        return chk["line"]
    if ledger is None:                                                                   # a single check outside check_all (the password backup's own check, older tests): only the address rule applies;
        return ""                                                                        # check_all, which every Sessions run and Acceptance's sessions-check step use, turns the shared gap on
    store = _PageLogFile(Path(ledger.path).parent / "page_log.json")                    # beside sessions_health.json: data/_shared/page_log.json in a run, the same file Collect and Acceptance use
    page_log = store.read_page_log()
    action, outcome, override_used, lines = IGG.gap_decision(page_log, cfg, now, environ)
    ig["lines"].extend(lines)
    if action != "read":
        said = RG.reuse_row(INSTAGRAM, action, outcome, cfg, now, newer_proof=ledger.proved_on(INSTAGRAM))["detail"]
        return (f"Instagram was NOT opened by the Sessions check: Sessions, Acceptance and Collect share one clock (min_hours_between_runs {cfg.get('min_hours_between_runs')}, max_pages_per_day {cfg.get('max_pages_per_day')}); "
                f"the last recorded load: {said}. Nothing to do: it is checked after the gap (or once, by hand, with the owner override)")
    if override_used:
        IGG.mark_override_used()
    ig.update(store=store, page_log=page_log, override=override_used, hours_since=IGG.hours_since_last(page_log, now))
    return ""


def _instagram_record(ig, row, state, reason, now, environ, ledger):
    """ANSWERS L (owner requirements 3 and 6): record the Sessions check's Instagram load in the shared page log (by "Sessions check"), with its telemetry: hashes and counts, never a raw value."""
    from . import instagram_guard as IGG
    from . import read_gate as RG
    ig["recorded"] = True
    if "page_log" not in ig:
        return
    rg_state = {ACCEPTED: RG.OK, REJECTED: RG.LOGIN_WALL}.get(state) or (RG.WARNING if state == BLOCKED and "warning" in str(reason).lower() else RG.CHALLENGE if state == BLOCKED else RG.ERROR)
    cc = (row.get("evidence") or {}).get("continue_click") or next((a.get("continue_click") for a in row.get("proof_attempts") or [] if a.get("continue_click")), None) or {}
    IGG.mark_result(rg_state)                                                                           # ANSWERS M1: one logged-in Instagram try per run, across all steps
    tele = IGG.telemetry(environ, capture_value=environ.get(str(row.get("from_secret") or "")) or "", egress_hash=ig["chk"].get("here_hash", ""), continue_clicked=bool(cc.get("tried") and cc.get("clicked") and not str(cc.get("clicked")).startswith("nothing")),
                         result=rg_state, hours_since=ig.get("hours_since"), override_used=ig.get("override", False))
    ig["telemetry"] = tele
    RG.record(ig["page_log"], INSTAGRAM, now, by="Sessions check", state=rg_state, pages=1, detail=f"Sessions check: {state}: {reason}", extra=tele)
    try:
        ig["store"].write_page_log(ig["page_log"])
    except OSError as exc:
        ig["lines"].append(f"Instagram: the shared page log could not be written ({exc.__class__.__name__}); the gap may not count this load")


def _ambiguous(done, ledger, platform, reason):
    """No sign either way. Counted as doubt, not refusal, for UNCONFIRMED_LIMIT checks in a row; after that REJECTED, and it STAYS rejected while the page still gives no sign (the next check used to restart the count at 1, so a later check
    overwrote REJECTED with UNCONFIRMED: Sessions #39 said REJECTED and Acceptance #19, running the same check, said UNCONFIRMED 1 of 3). Only a clear logged-in page (ACCEPTED), a clear login wall or a new capture changes it."""
    entry = (ledger.data.get(platform) or {}) if ledger is not None else {}
    if entry.get("state") == REJECTED and str(entry.get("reason", "")).startswith(("no sign of being logged in was found", "still no sign of being logged in")):
        return done(REJECTED, f"still no sign of being logged in ({reason}); the earlier refusal stands until a check shows a logged-in page or a new session is captured")
    streak = (entry.get("unconfirmed_streak", 0) + 1) if ledger is not None else 1
    if streak < UNCONFIRMED_LIMIT:
        return done(UNCONFIRMED, f"the page gave no sign of being logged in or logged out (it may be an error or a half-drawn page), so it is not counted as a refusal and the proof is kept; "
                                 f"it is looked at again on the next check, and after {UNCONFIRMED_LIMIT} such checks in a row it is treated as refused (this is check {streak})")
    return done(REJECTED, f"no sign of being logged in was found on {streak} checks in a row (any doubt counts as not logged in): the stored session was not accepted; capture a new one")


def check_all(settings, contact, python, *, platforms=None, environ=None, runner=subprocess.run, now="", ledger=None, offline=False, shared_gap=True):
    """Every requested platform, each on its own and in the same order every time. Saves the ledger when it makes requests.
    ANSWERS L (1 Jan 2027, owner requirement 3): `shared_gap` (ON) makes Instagram's check ask the shared read gate first and record its load, so Sessions, Acceptance and Collect keep one clock."""
    platforms = list(platforms or S.PLATFORMS)
    rows = [check_platform(p, settings, contact, python, environ=environ, runner=runner, now=now, ledger=ledger, offline=offline, shared_gap=shared_gap) for p in platforms]
    if ledger is not None and not offline:
        ledger.save()
    return rows


def evidence_lines(r):
    """What the page showed, in a few indented lines (none when no page was loaded). An ACCEPTED platform gets one line; every other one gets the full evidence, because that is the one to diagnose."""
    ev = r.get("evidence")
    if not ev:
        return []
    if ev.get("route") == PROOF_ROUTE:                                                    # the rendered-page proof records what it did (looks, reload, landing page), not a fetched page's headers: Sessions #40 and #41 died here with KeyError 'title' AFTER every verdict was saved
        looks = int(ev.get("polls", 0) or 0)
        return [f"      page: read with the {ev.get('fetched_with') or 'browser (rendered page, stored cookies)'}; {looks} look(s) at the same page" + ("; reloaded once" if ev.get("reloaded") else "") + f"; landed on {ev.get('landed') or 'no address'}"
                + (f"; {ev['browser_proof']}" if ev.get("browser_proof") else "")]
    ev = {**EVIDENCE_DEFAULTS, **ev}                                                      # any evidence that lacks a field is still printed, never a crash in the report after the verdicts were saved
    shown = f"read with the {ev['fetched_with']}; HTTP {ev['status'] or 'no answer'}; landed on {ev['landed'] or 'no address'}; title '{ev['title']}'" if ev["title"] else \
            f"read with the {ev['fetched_with']}; HTTP {ev['status'] or 'no answer'}; landed on {ev['landed'] or 'no address'}; no title"
    found = ev["logged_in_found"]
    markers = f"logged-in markers found: {', '.join(found)}" if found else f"logged-in markers found: none of {len(ev['logged_in_missing'])} ({', '.join(ev['logged_in_missing'])})"
    if ev["logged_in_text_found"] or ev["logged_in_text_missing"]:
        in_text = ev["logged_in_text_found"]
        markers += "; " + (f"logged-in words in the visible text: {', '.join(in_text)}" if in_text else f"logged-in words in the visible text: none of {len(ev['logged_in_text_missing'])} ({', '.join(ev['logged_in_text_missing'])})")
    if r["state"] == ACCEPTED:
        return [f"      page: {shown}; {markers}"]
    if ev["visible_text_available"]:
        out_words = f"logged-out wording in the visible text: {', '.join(ev['logged_out_in_text']) or 'none'}" + (f"; only in the page's code (not counted): {', '.join(ev['logged_out_only_in_code'])}" if ev["logged_out_only_in_code"] else "")
    else:
        out_words = "no visible text was available, so the logged-out wording was not judged" + (f"; in the page's code (not counted): {', '.join(ev['logged_out_only_in_code'])}" if ev["logged_out_only_in_code"] else "")
    lines = [f"      page: {shown}",
             f"      cookies sent (names): {', '.join(ev['cookies_sent']) or 'none'}; the platform sent back (names): {', '.join(ev['cookies_back']) or 'none'}",
             f"      {markers}; {out_words}; password field on the page: {'yes' if ev['password_field'] else 'no'}"
             + (f"; login or challenge word in the address: {ev['login_word_in_address']}" if ev["login_word_in_address"] else "")]
    if ev["text_starts"]:
        lines.append(f"      visible text starts: '{ev['text_starts']}'")
    else:
        lines.append(f"      page code: {ev['html_chars']} characters{' (cut at the limit: the rest was not searched)' if ev.get('html_truncated') else ''}, {ev['scripts']} script tags" + (f", element ids: {', '.join(ev['body_ids'])}" if ev["body_ids"] else ", no element ids")
                     + (f"; the no-script note says: '{ev['noscript']}'" if ev["noscript"] else "; no no-script note"))
    if ev["worker_error"] and ev["worker_error"][:120] not in " ".join(str(r.get("reason") or "").split()):          # said once: not again when the verdict already carries it
        lines.append(f"      the worker said: {ev['worker_error']}")
    tw = r.get("twscrape")
    if tw:
        lines.append(f"      last-resort twscrape check: {tw['state']}: {tw['detail']}")
    return lines


def format_report(rows, offline=False, discovery=""):
    """One line per platform and a count line; what ACCEPTED does and does not mean. Under each platform that was really checked, what its page showed."""
    width = max(len(r["label"]) for r in rows) if rows else 10
    head = "Stored login sessions: no request was made, each platform shows what is stored" if offline else "Stored login sessions: each platform is judged on its own, live"
    lines = [head + " (a missing secret is not a failure; an expired, refused or unusable one needs a new capture):"]
    for r in rows:
        left = "" if r["days_left"] == "" else (" (less than a day left)" if r["days_left"] == 0 else f" ({r['days_left']} day(s) left)")
        expiry = f"; expires {r['expires_on']}{left}" if r["expires_on"] else ""
        proof = f"; last proved {r['proved_on'][:10]}" + (f" (through {r['proved_via']}, not the browser)" if r.get("proved_via") == "twscrape" else "") if r.get("proved_on") else ""
        _ev = evidence_lines(r) if not offline else []
        _checked = "" if offline else "; checked in this run: " + ("yes (the verdict is from the page read just now)" if _ev else f"no (shown from what is stored; last proved {str(r.get('proved_on') or 'never')[:16] or 'never'})")          # FOLLOW-UP 34 §12.2: one truth per session, never merged with another run's check
        lines.append(f"  {r['label']:<{width}}  {r['state']:<12} {r['reason']}{expiry}{proof}{_checked}")
        if not offline:
            lines.extend(_ev)
            lines.extend("      " + gl for gl in (r.get("guard_lines") or []))                      # ANSWERS L: the fixed-address verdict, the shared gap and the owner override, in plain words (hashes, never an address)
            lines.extend("      " + dl for dl in (r.get("debug_lines") or []))                      # FOLLOW-UP 32 RF13: the full debug evidence of a state that judged nothing
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    order = [s for s in ("PRESENT", *ORDER) if counts.get(s)]
    lines.append("  " + ", ".join(f"{counts[s]} {s}" for s in order) if order else "  no platform")
    if discovery:
        lines.append(f"  If a session fails, a read falls back to discovery (the search layer, no login): {discovery}")
    if not offline:
        lines.append("  ACCEPTED means the platform's own page showed a logged-in state for the stored session from this runner. It does not mean every kind of read works: see each platform's limits in docs/platform/session-capture-guide.md.")
    return "\n".join(lines)


def exit_code(rows):
    """1 when a platform that HAS a stored session needs a new capture (a person has to act); 0 otherwise. A secret that is not set, a platform switched off, or a check that could not be made here never turns a run red."""
    return 1 if any(r["state"] in OWNER_ACTION for r in rows) else 0


# ---- one logged-in page through the fallback chain ------------------------------------------------------------------------------------------------

DATA_URI = re.compile(r"data:[\w/+.\-]+;base64,[A-Za-z0-9+/=]{20,}")
LONG_TOKEN = re.compile(r"\S{200,}")
MIN_READABLE_CHARS, MIN_READABLE_WORDS = 80, 12


def clean_text(text):
    """A page's text for the log and the corpus: image data and long unbroken tokens (the junk a script shell leaves) are replaced by a short note, so they are never printed or counted as content."""
    text = DATA_URI.sub("[image]", str(text or ""))
    return LONG_TOKEN.sub("[data]", text)


def readable(text):
    """True when there is real text to read: enough characters and enough words made of letters. A script shell that is only a title, an icon name and an image is not."""
    words = [w for w in str(text).split() if any(c.isalpha() for c in w) and len(w) <= 30]
    return len(str(text).strip()) >= MIN_READABLE_CHARS and len(words) >= MIN_READABLE_WORDS


def humanise_error(code, message, platform=""):
    """A worker error in plain words, keeping the original at the end. The browser's own wording (net::ERR_...) means little to a reader. Only LinkedIn is named for status 999: it is what LinkedIn does,
    and saying it about another platform would be a guess."""
    raw = " ".join(str(message or "").split("Call log:")[0].split())
    low = raw.lower()
    if "err_http_response_code_failure" in low:
        plain = "the platform answered the browser with an error status instead of a page, which is its own refusal of an automated visit" + (" (LinkedIn does this with status 999)" if platform == "linkedin" else " (the browser does not say which status)")
    elif "timeout" in low and ("goto" in low or "exceeded" in low):
        plain = "the page did not finish loading in time"
    elif "net::err_" in low:
        plain = "a network error stopped the page from loading"
    else:
        return f"{code}: {raw}"[:300]
    return f"{plain} ({code}: {raw[:150]})"


CHALLENGE_TEXT = ("drag the puzzle piece", "verify you are human", "performing security verification", "just a moment", "captcha", "access denied", "are you a robot", "unusual traffic")
CHALLENGE_STARTS = ("verification an unexpected error", "verification ", "an unexpected error occurred. please try again")
WHY_NOT_CONTENT = {"script shell": "a script shell, an icon or an image", "challenge page": "a bot-check or puzzle page, not content", "too little": "too little to be a page", "empty": "no text came back"}


def judge_content(text):
    """What a read really returned: (quality, detail). 'real text' only when there is enough of it; otherwise 'script shell' (a title, an icon name, an image), 'challenge page' (a bot-check or puzzle),
    'too little' or 'empty'. The size of what came back is not the test: twenty thousand characters of image data is a script shell."""
    clean = " ".join(clean_text(text).split())
    if not clean:
        return "empty", WHY_NOT_CONTENT["empty"]
    low = clean.lower()
    if any(low.startswith(start) or start in low[:200] for start in CHALLENGE_STARTS):          # TikTok's verification page ("Verification An unexpected error occurred. Please try again. ...", monitoring #36) is longer than 600 characters once its footer is counted, but it starts like this
        return "challenge page", WHY_NOT_CONTENT["challenge page"]
    if len(clean) < 600 and any(word in low for word in CHALLENGE_TEXT):
        return "challenge page", WHY_NOT_CONTENT["challenge page"]
    if readable(clean):
        words = sum(1 for w in clean.split() if any(c.isalpha() for c in w) and len(w) <= 30)
        return "real text", f"{len(clean)} characters, {words} words"
    return ("script shell" if ("[image]" in clean or "[data]" in clean) else "too little"), WHY_NOT_CONTENT["script shell" if ("[image]" in clean or "[data]" in clean) else "too little"]


def _rows_from(res, route):
    text = clean_text(res.get("text") or res.get("markdown") or "")
    quality, _ = judge_content(text)
    if text.strip() and quality != "real text":
        raise K.Failure(K.UPSTREAM_BROKEN, f"the page came back with no readable text ({len(text.strip())} characters: {WHY_NOT_CONTENT[quality]})")
    return [{"url": res.get("url"), "final_url": res.get("final_url"), "title": res.get("title") or "", "text": text, "chars": len(text), "route": route, "quality": quality}] if text.strip() else []


def _failure_from(res, platform=""):
    err = res.get("error") or {}
    message = err.get("message") or "the page could not be read"
    code = {"NEED_SETUP": K.NEED_SETUP, "NEED_LOGIN": K.NEED_LOGIN, "RATE_LIMITED": K.RATE_LIMITED, "PLATFORM_BLOCKED": K.PLATFORM_BLOCKED, "NOT_FOUND": K.NOT_FOUND, "BAD_INPUT": K.BAD_INPUT}.get(err.get("code"), K.UPSTREAM_BROKEN)
    if WALL.search(message):
        return K.Failure(K.NEED_LOGIN, message)
    return K.Failure(code, humanise_error(err.get("code") or "no answer", message, platform))


def _read_once(platform, url, settings, contact, python, environ, runner, with_session):
    """One read through the worker, summarised: did it work, how much text, the title, where it landed, the first words, or why it failed. Never raises."""
    try:
        res = _worker_page(platform, url, settings, contact, python, environ, runner, with_session=with_session, reading=True)
    except K.Failure as exc:
        return {"ok": False, "chars": 0, "words": set(), "title": "", "landed": "", "starts": "", "error": str(exc)}
    text = " ".join(clean_text(res.get("text") or "").split())
    err = res.get("error") or {}
    worked = bool(res.get("ok"))
    quality = judge_content(text)[0] if worked else ""
    if worked and quality != "real text":
        worked, error = False, f"UPSTREAM_BROKEN: the page came back with no readable text ({len(text)} characters: {WHY_NOT_CONTENT[quality]})"
    else:
        error = "" if worked else humanise_error(err.get("code") or "no answer", err.get("message") or "no page came back", platform)
    return {"ok": worked, "chars": len(text), "words": set(text.lower().split()), "title": str(res.get("title") or ""), "landed": S._landed(res.get("final_url") or ""), "starts": text[:300], "error": error, "quality": quality}


def compare_page(platform, url, settings, contact, python, *, environ=None, runner=subprocess.run, now="", ledger=None):
    """The same address read twice, once with no login and once through the stored session (only when the owner has it on and a live check passed), so the question 'what does the session add?' has an
    answer in characters and in words the public read did not show. One attempt each. The address must be on the platform's own hosts. Returns {"public", "session", "verdict"}."""
    environ = os.environ if environ is None else environ
    now = _now(now)
    if platform not in S.PLATFORMS:
        raise K.Failure(K.BAD_INPUT, f"no stored-session platform called {platform!r}; the platforms are {', '.join(S.PLATFORMS)}")
    if not _host_ok(platform, url):
        raise K.Failure(K.BAD_INPUT, f"{url} is not on {', '.join(S.PLATFORMS[platform]['hosts'])}: a stored session is never sent to another site")
    public = _read_once(platform, url, settings, contact, python, environ, runner, False)
    on, why = switched_on(settings, platform)
    if not on:
        session = {"used": False, "reason": why}
    elif ledger is None or not ledger.proved(platform, now):
        session = {"used": False, "reason": f"no live proof yet for {platform}: run the sessions check first (a session is only used after the platform accepted it in the last {PROVED_DAYS} days)"}
    else:
        session = {"used": True, **_read_once(platform, url, settings, contact, python, environ, runner, True)}
    if not session["used"]:
        verdict = "only the public read was made: " + session["reason"] if public["ok"] else "the public read failed and the session was not used: " + session["reason"]
    elif public["ok"] and session["ok"]:
        new_words = len(session["words"] - public["words"])
        if session["chars"] > public["chars"] * 1.2 and new_words >= 20:
            verdict = f"the session adds content: {session['chars'] - public['chars']} more characters and {new_words} words the public read did not show"
        else:
            verdict = f"the session adds little or nothing here: {session['chars']} characters against {public['chars']} in public, {new_words} words not in the public read"
    elif session["ok"]:
        verdict = "only the session read works: the public read failed (" + public["error"] + ")"
    elif public["ok"]:
        verdict = "the public read works and the session read failed (" + session["error"] + "): the session adds nothing here"
    else:
        verdict = "neither read works (public: " + public["error"] + "; session: " + session["error"] + ")"
    return {"public": public, "session": session, "verdict": verdict}


MAX_READS = 200


class ReadLog:
    """data/_shared/sessions_reads.json: the last MAX_READS reads and compares, newest last, so they outlive the run logs: what was asked (the address without any query), which route answered, the
    verdict, how much real text came back and what kind of content it was. The first words are kept for a read with no login (and for discovery); never for a read through a stored session."""

    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get("CONTENTINTEL_DATA_DIR", "data")) / "_shared" / "sessions_reads.json"
        self.items = []
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                self.items = [i for i in loaded if isinstance(i, dict)][-MAX_READS:] if isinstance(loaded, list) else []
            except (OSError, ValueError):
                self.items = []

    def add(self, entry, now):
        self.items = (self.items + [{"at": now, **entry}])[-MAX_READS:]

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_entry(platform, url, result):
    """The stored record of one read: the route that answered (or none), why nothing did, the quality of what came back and the trail of routes tried."""
    row = result.rows[0] if result.rows else {}
    by_session = result.route == "session"
    quality = row.get("quality") or ("snippets about the address, not the page" if result.route == "discovery" else "")
    if row.get("left_out"):
        quality += f"; {len(row['left_out'])} result(s) about a different account ({', '.join(row['left_out'])}) left out"
    return {"kind": "read", "platform": platform, "url": S._landed(url), "route": result.route or "none", "skipped": bool(result.skipped), "reason": " ".join(str(result.reason).split())[:300],
            "quality": quality, "chars": int(row.get("chars") or 0), "title": str(row.get("title") or "")[:200], "landed": S._landed(row.get("final_url") or ""),
            "starts": "" if by_session else " ".join(str(row.get("text") or "").split())[:200], "trail": [[n, o, " ".join(str(d).split())[:200]] for n, o, d in result.trail]}


def compare_entry(platform, url, got):
    """The stored record of one compare: the verdict, and for each of the two reads whether it worked, how much real text, what kind, where it landed, why not."""
    def part(p, words):
        out = {"ok": bool(p.get("ok")), "chars": int(p.get("chars") or 0), "quality": str(p.get("quality") or ""), "title": str(p.get("title") or "")[:200], "landed": str(p.get("landed") or ""),
               "error": " ".join(str(p.get("error") or "").split())[:300]}
        if words:
            out["starts"] = " ".join(str(p.get("starts") or "").split())[:200]
        return out
    session = got["session"]
    return {"kind": "compare", "platform": platform, "url": S._landed(url), "verdict": " ".join(str(got["verdict"]).split())[:600], "public": part(got["public"], True),
            "session": ({"used": True, **part(session, False)} if session.get("used") else {"used": False, "reason": " ".join(str(session.get("reason", "")).split())[:300]})}


SESSIONS_TAB, SESSION_READS_TAB = "Sessions", "Session Reads"
SESSIONS_COLUMNS = ["platform", "label", "state", "reason", "checked_at", "proved_on", "proved_via", "expires_on", "days_left", "landed", "http_status", "fetched_with", "html_chars", "text_chars",
                    "logged_in_markers_found", "logged_in_markers_missing", "logged_out_wording", "password_field", "worker_error", "twscrape"]
READS_COLUMNS = ["read_id", "at", "kind", "platform", "url", "route", "quality", "chars", "title", "landed", "verdict", "public_chars", "public_quality", "session_used", "session_chars",
                 "session_quality", "starts", "reason"]


def sessions_rows(ledger):
    """One row per platform for the Sessions tab, from the tool's own record (sessions_health.json): the verdict, the whole reason, the dates and the evidence, readable at a glance. A platform that has never
    been checked says so. Never a cookie value; the page's words are not in the record."""
    rows = {}
    for platform, spec in S.PLATFORMS.items():
        got = ledger.data.get(platform) or {}
        held = got.get("held") or {}
        if held and str(held.get("at", "")) >= str(got.get("checked_at", "")):              # ANSWERS L: the last check HELD Instagram (not opened): say so, with the last real verdict, and keep the proof date
            got = {**got, "state": HELD, "reason": f"{held.get('why', '')} (last real check: {got.get('state') or 'none'} at {str(got.get('checked_at') or 'never')[:16]}: {got.get('reason') or ''})"}
        ev = got.get("evidence") or {}
        tw = got.get("twscrape") or {}
        rows[platform] = {
            "platform": platform, "label": spec["label"], "state": got.get("state") or "NOT CHECKED", "reason": got.get("reason") or "no check has been run for this platform yet",
            "checked_at": got.get("checked_at", ""), "proved_on": got.get("proved_on", ""), "proved_via": got.get("proved_via", "") if got.get("proved_on") else "",
            "expires_on": got.get("expires_on", ""), "days_left": got.get("days_left", ""), "landed": ev.get("landed", ""), "http_status": ev.get("status", ""), "fetched_with": ev.get("fetched_with", ""),
            "html_chars": ev.get("html_chars", ""), "text_chars": ev.get("text_chars", ""),
            "logged_in_markers_found": ", ".join(list(ev.get("logged_in_found") or []) + list(ev.get("logged_in_text_found") or [])),
            "logged_in_markers_missing": ", ".join(list(ev.get("logged_in_missing") or []) + list(ev.get("logged_in_text_missing") or [])),
            "logged_out_wording": ", ".join(ev.get("logged_out_in_text") or []), "password_field": ("yes" if ev.get("password_field") else "no") if ev else "",
            "worker_error": ev.get("worker_error", ""), "twscrape": (f"{tw.get('state', '')}: {tw.get('detail', '')}" if tw else "")}
    return rows


def read_id(entry):
    """A stable key for one stored read or compare: when, what and where. The same entry always gets the same key, so a sheet row is updated, not repeated."""
    stamp = hashlib.sha1(f"{entry.get('url', '')}".encode("utf-8")).hexdigest()[:6]
    return f"{entry.get('at', '')}|{entry.get('platform', '')}|{entry.get('kind', '')}|{stamp}"


def reads_rows(reads):
    """One row per stored read or compare for the Session Reads tab, newest last, from sessions_reads.json."""
    rows = {}
    for entry in reads.items:
        key = read_id(entry)
        pub, ses = entry.get("public") or {}, entry.get("session") or {}
        trail = " | ".join(f"{n}: {o}" + (f" ({d})" if d else "") for n, o, d in (entry.get("trail") or []))
        rows[key] = {
            "read_id": key, "at": entry.get("at", ""), "kind": entry.get("kind", ""), "platform": entry.get("platform", ""), "url": entry.get("url", ""), "route": entry.get("route", ""),
            "quality": entry.get("quality", ""), "chars": entry.get("chars", "") if entry.get("kind") == "read" else "", "title": entry.get("title", "") or pub.get("title", ""),
            "landed": entry.get("landed", "") or pub.get("landed", ""), "verdict": entry.get("verdict", ""), "public_chars": pub.get("chars", ""), "public_quality": pub.get("quality", ""),
            "session_used": ("yes" if ses.get("used") else "no") if entry.get("kind") == "compare" else "", "session_chars": ses.get("chars", "") if ses.get("used") else "",
            "session_quality": ses.get("quality", "") if ses.get("used") else "", "starts": entry.get("starts", "") or pub.get("starts", ""),
            "reason": entry.get("reason", "") or trail or ses.get("reason", "") or ses.get("error", "")}
    return rows


def sheet_tabs(ledger, reads):
    """The two Sheets tabs that mirror the tool's own record: Sessions (one row per platform) and Session Reads (every stored read and compare). A tab is offered only when its record has something in it,
    so a sheet gains no empty tab before the first check. The JSON files stay the record; the sheet is the readable copy."""
    tabs = []
    if ledger.data:
        tabs.append({"title": SESSIONS_TAB, "columns": SESSIONS_COLUMNS, "rows_by_key": sessions_rows(ledger), "key_col": "platform", "starter_manual": []})
    if reads.items:
        tabs.append({"title": SESSION_READS_TAB, "columns": READS_COLUMNS, "rows_by_key": reads_rows(reads), "key_col": "read_id", "starter_manual": []})
    return tabs


SEARCH_ORDER = ("serper_dev", "tavily", "serpapi", "exa", "exa_mcp")                 # the discovery layer's providers, in the order they are tried (the first one that has a key is asked): the ones that return snippets come first, because Exa's search here asks for titles and links only (page text is billed separately)


def discovery_providers(environ):
    """[(name, provider)] for the search providers that have a key in `environ`, in SEARCH_ORDER."""
    from . import providers as P
    built = P.build_providers(environ)
    return [(name, built[name]) for name in SEARCH_ORDER if name in built]


def discovery_status(environ):
    """One sentence for the log: whether the discovery fallback can run here, and through which provider."""
    try:
        names = [n for n, _ in discovery_providers(environ)]
    except Exception:
        names = []
    return (f"available here, through {names[0]}" + (f" (then {', '.join(names[1:])})" if len(names) > 1 else "")) if names else \
        "not available in this run: no search key (EXA_API_KEY, SERPER_API_KEY or TAVILY_API_KEY) is passed to it"


def _query_for(url):
    """The address as words a search engine understands: the site's name as it is, then the path's words."""
    text = re.sub(r"^https?://(www\.)?", "", str(url).split("?")[0].split("#")[0].lower())
    host, _, path = text.partition("/")
    return " ".join([host, *re.sub(r"[/_\-.]+", " ", path).split()])[:120]


NOT_ACCOUNTS = frozenset({"p", "reel", "reels", "tv", "explore", "stories", "hashtag", "tags", "tag", "video", "watch", "status", "i", "in", "company", "school", "posts", "groups", "pages", "r", "user", "search", "channel", "c", "feed", "web", "share", "photo", "photos", "events", "marketplace", "login", "accounts", "directory", "locations", "popular", "settings", "intent", "hashtags", "topics", "discover", "music", "place", "t", "u", "@"})


def _account_of(url):
    """(host, account) of an address whose first path word names an account (instagram.com/name, tiktok.com/@name, x.com/name), else (host, ''). Words like /reel/ or /explore/ are not accounts."""
    text = re.sub(r"^https?://(www\.)?", "", str(url or "").split("?")[0].split("#")[0].lower())
    host, _, path = text.partition("/")
    first = path.split("/")[0].lstrip("@").strip()
    return host, ("" if not first or first in NOT_ACCOUNTS else first)


def _other_account(target, found):
    """The other account's name (as @name) when a search result is a profile of a DIFFERENT account on the same site as the address that was asked for (swoveralls_ when swoveralls was asked for), else ''.
    A result on another site, or about a post or a page, is not judged here. Accounts are compared exactly: a near match is a different account."""
    t_host, t_account = _account_of(target)
    f_host, f_account = _account_of(found)
    return f"@{f_account}" if t_account and f_account and f_host == t_host and f_account != t_account else ""


def discovery_rows(url, environ, providers=None, store=None):
    """The discovery fallback: ONE search about the address through the first search provider that has a key. These are titles and snippets from the search layer, not the page itself, and no login is used."""
    from . import providers as P
    found = providers if providers is not None else discovery_providers(environ)
    if not found:
        raise K.Failure(K.NEED_SETUP, "no search key is passed to this run (EXA_API_KEY, SERPER_API_KEY or TAVILY_API_KEY), so the discovery fallback has nothing to ask")
    name, provider = found[0]
    # AUDIT-FIX C05 (round 2): a Serper search here (the sessions read chain's discovery step and the social-profile search) is checked against and charged to the shared Serper cap
    # (research.yaml providers.serper_dev, data/_shared/research_usage.json) like every other Serper search; no room under the cap is a QuotaError, said below as RATE_LIMITED. Other services are unchanged.
    from . import research as research_mod
    if store is None and isinstance(provider, P.SerperDev):
        from .store import Store
        store = Store((environ or {}).get("CONTENTINTEL_DATA_DIR") or "data")
    provider = research_mod.counted(provider, store, "sessions discovery fallback")
    try:
        results = provider.search(_query_for(url), kind="web", num=5)
    except P.AuthError as exc:
        raise K.Failure(K.NEED_SETUP, str(exc)) from None
    except P.QuotaError as exc:
        raise K.Failure(K.RATE_LIMITED, str(exc)) from None
    except P.ProviderError as exc:
        raise K.Failure(K.UPSTREAM_BROKEN, str(exc)) from None
    rows = [{"url": r.url, "final_url": r.url, "title": r.title, "text": r.snippet or "", "chars": len(r.snippet or ""), "route": "discovery", "provider": name} for r in results if r.snippet or r.title]
    kept, left_out = [], []
    for row in rows:
        other = _other_account(url, row["url"])
        (left_out.append(other) if other else kept.append(row))
    if not kept and left_out:
        raise K.Failure(K.NOT_FOUND, f"the search found only a different account ({', '.join(sorted(set(left_out)))}) for {url}: an account with a similar name is never used in its place")
    if kept and left_out:
        kept[0]["left_out"] = sorted(set(left_out))                   # said in the stored record and the log: these results were about a different account
    return kept


def _reddit_payload(url, n):
    """F17 item 12: the actor input that WORKS live. Collect #83 got 10 usable posts per query with the `searches` shape (reddit_posts._read_with_actor); the `startUrls` shape this probe used made the actor run FAIL (Acceptance #32 and #33: 'HTTP 400 run-failed'). A community address is read as a search inside that community."""
    import re
    m = re.search(r"reddit\.com/r/([A-Za-z0-9_]+)", str(url))
    sub = m.group(1) if m else ""
    payload = {"searches": [sub or "reddit"], "searchPosts": True, "searchComments": False, "skipComments": True, "maxItems": n, "maxPostCount": n, "sort": "top"}
    if sub:
        payload["searchCommunityName"] = sub
    return payload


APIFY_PAGE_ACTORS = {"instagram": ("apify/instagram-scraper", lambda url, n: {"directUrls": [url], "resultsType": "posts", "resultsLimit": n}),
                     "tiktok": ("clockworks/tiktok-scraper", lambda url, n: {"postURLs": [url], "resultsPerPage": n}),
                     "reddit": ("trudax/reddit-scraper-lite", lambda url, n: _reddit_payload(url, n)),
                     "x": ("khadinakbar/x-tweet-scraper", lambda url, n: {"handles": [_x_handle(url)], "maxTweetsPerQuery": n}),
                     "linkedin": ("harvestapi/linkedin-company-posts", lambda url, n: {"targetUrls": [url], "maxPosts": n}),
                     "default": ("apify/website-content-crawler", lambda url, n: {"startUrls": [{"url": url}], "maxCrawlPages": 1, "maxCrawlDepth": 0})}
APIFY_FEATURE = {"reddit": "reddit_backup", "x": "x_read", "linkedin": "linkedin_read"}              # which share of the 20 dollar month a platform's page reads are counted against (the others: sessions_read)


def _x_handle(url):
    """The account name in an x.com or twitter.com address (a profile or one of its tweets); '' when there is none."""
    import re
    m = re.match(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})(?:[/?#]|$)", str(url))
    return m.group(1) if m and m.group(1).lower() not in ("home", "search", "explore", "i", "intent", "share") else ""
APIFY_PAGE_CEILING = 0.25                                                                   # dollars one page read may cost, enforced by Apify


def apify_rows(platform, url, client, usage=None, now="", keys=None, environ=None):
    """The page through Apify's own infrastructure: public content only, no login, no risk to our account (Instagram refuses a GitHub runner's visit, Apify's servers are not refused). It cannot prove the
    session or read what only a logged-in person sees. One call, at most one item, 25 cents, counted against the share of the Apify month that belongs to the platform read (sessions read, X read or LinkedIn read, apify_budget)."""
    from . import apify_budget as AB
    day = (now or "0000-00-00")[:10]
    feature = APIFY_FEATURE.get(platform, "sessions_read")
    if usage is not None and AB.room(feature, usage, day, keys) < 1:
        raise K.Failure(K.RATE_LIMITED, f"the {feature.replace('_', '-')} share of this month's Apify money (or today's share of it) is used up")
    actor, payload_of = APIFY_PAGE_ACTORS.get(platform, APIFY_PAGE_ACTORS["default"])
    if platform == "reddit" and reddit_held():
        raise K.Failure(K.NEED_SETUP, "Reddit through Apify is on hold by the owner's decision (Apify's Reddit needs a residential proxy, about 8 dollars a GB, which would use the 20 dollar month up too fast; research.yaml apify.reddit_hold)")
    if platform == "x" and not _x_handle(url):
        raise K.Failure(K.BAD_INPUT, f"{url} is not an X profile or tweet address: the X actor reads an account's recent tweets")
    if platform == "linkedin" and "/company/" not in str(url):
        raise K.Failure(K.BAD_INPUT, f"{url} is not a LinkedIn company page: the actor reads a company page's public posts (a person's profile needs a login)")
    count = 1                                                                                # F24 2.3: the size was never the cause of Acceptance #37's HTTP 400 (the actor said: "Invalid input - searches require a sessionToken"); it is back at one item
    tokens = []
    if platform == "reddit":
        from . import voice as VOICE
        tokens = VOICE.reddit_session_tokens(os.environ if environ is None else environ)           # the stored Reddit session's own cookie values, as Collect passes them (never printed)
        if not tokens:
            raise K.Failure(K.NEED_SETUP, "the Reddit actor needs a logged-in session's token (sessionToken) and REDDIT_SESSION_B64 is not set or holds neither a reddit_session nor a token_v2 cookie: run Actions > Sessions > capture for Reddit")
    items, last = None, None
    for token in (tokens or [""]):                                                          # Collect's order: the first token, then the next when the actor refuses it
        payload = payload_of(url, count)
        if token:
            payload["sessionToken"] = token
        try:
            from . import route_ladder as _RLx
            _RLx.set_trigger("ACCEPTANCE_PROBE")                                             # FOLLOW-UP 58: the session-live check of an Apify route is an owner-requested Acceptance probe
            items = client.run(actor, payload, max_items=count, max_cost_usd=APIFY_PAGE_CEILING)
            last = None
            break
        except Exception as exc:                                                             # noqa: BLE001
            last = (type(exc).__name__, str(exc).replace(token, "[token]") if token else str(exc))
            if not (tokens and ("HTTP 400" in str(exc) or "sessionToken" in str(exc) or "Invalid input" in str(exc))):
                break
    refreshed_note = ""
    session_state = "accepted by the token actor" if (platform == "reddit" and tokens and last is None) else ""                # F27 2.6: the read may pass through a no-login actor, so the stored session's own health is reported on its own
    if last is not None and tokens and "expired" in last[1].lower() and platform == "reddit":          # F25 2.5: the stored tokens are dead but the stored SESSION is not: ask Reddit for a fresh token with it, once, for this run only
        from . import voice as VOICE
        fresh, why = VOICE.reddit_refreshed_token(os.environ if environ is None else environ)
        if fresh and fresh not in tokens:
            payload = payload_of(url, count)
            payload["sessionToken"] = fresh
            try:
                from . import route_ladder as _RLx
                _RLx.set_trigger("ACCEPTANCE_PROBE")
                items = client.run(actor, payload, max_items=count, max_cost_usd=APIFY_PAGE_CEILING)
                last, refreshed_note = None, " (read with a token refreshed from the stored session)"
            except Exception as exc:                                                         # noqa: BLE001
                last = (type(exc).__name__, str(exc).replace(fresh, "[token]"))
                refreshed_note = " (and a token refreshed from the stored session was refused too)"
        else:
            refreshed_note = f" (a refresh from the stored session was tried: {why or 'it gave back the same token'})"
    no_login = []                                                                                      # ANSWERS-E4: what each no-login actor answered, said FIRST in a failure (see below)
    if last is not None and platform == "reddit":                                                      # v25 (F26 2.1): the token actor refused every token: the documented no-login actors read the same public page without any login
        from . import reddit_posts as RP
        sub_m = __import__("re").search(r"reddit\.com/r/([A-Za-z0-9_]+)", str(url))
        tried = no_login
        for alt in RP.NO_LOGIN_ACTORS:
            try:
                from . import route_ladder as _RLx
                _RLx.set_trigger("ACCEPTANCE_PROBE")                                         # ANSWERS N-E4 (Acceptance #64, 23 Dec 2026): a reason belongs to ONE read, so each no-login read declares its own; without it the ladder refused both no-login actors as UNCLASSIFIED
                items = client.run(alt, RP.no_login_payload((sub_m.group(1) if sub_m else "reddit"), sub_m.group(1) if sub_m else "", count), max_items=count, max_cost_usd=APIFY_PAGE_CEILING)
            except Exception as exc:                                                         # noqa: BLE001
                tried.append(f"{alt}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            if any(RP.normalize_post(d) for d in (items or []) if isinstance(d, dict)):
                actor, refreshed_note = alt, f" (the token actor refused: {last[1][:120]}; read through the no-login actor {alt})"
                session_state = "REFUSED by the token actor (it needs a fresh reddit_session: re-capture Reddit in Sessions when the Reddit lines in Collect stop being read by the token actor and you want it back); the read above did not need it"
                last = None
                break
            tried.append(f"{alt}: no usable post")
        else:
            refreshed_note += " (the no-login actors failed too: " + "; ".join(tried) + ")"
            session_state = "REFUSED by the token actor, and the no-login actors failed too"
    if last is not None:
        from . import voice as VOICE2
        claims = VOICE2.reddit_token_report(os.environ if environ is None else environ) if platform == "reddit" else []
        lead = ""
        if platform == "reddit":                                                                        # ANSWERS-E4 (Acceptance #62, 22 Dec 2026): the record keeps about 700 characters, and the token actor's long error used them all, so whether
            import re as _re                                                                            # the no-login actors were tried, and what they said, was cut off. The verdict of every route now comes first, each in a few words.
            said = _re.search(r"the actor said: ([^)]{0,120})", last[1])
            lead = (f"every Reddit route through Apify failed: the token actor ({actor}) said '{(said.group(1) if said else last[1][:120]).strip()}'"
                    + (f" for {len(tokens)} stored session token(s)" if tokens else "")
                    + ("; the no-login actors: " + "; ".join(t[:140] for t in no_login) if no_login else "; no no-login actor was tried") + ". Details: ")
        raise K.Failure(K.UPSTREAM_BROKEN, lead + f"Apify could not read the page ({actor}): {last[0]}: {last[1][:400]}" + (f" (tried {len(tokens)} stored session token(s))" if tokens else "") + refreshed_note + (f"; the stored cookies say: {'; '.join(claims)}" if claims else "")) from None
    if usage is not None:
        AB.charge(feature, usage, day, max(1, len(items or [])))
    if platform == "reddit" and not session_state:
        session_state = "not tried (no stored Reddit session)" if not tokens else ""
    if session_state:
        refreshed_note += f" [stored session for the token actor: {session_state}]"
    rows = []
    for it in (items or [])[:1]:
        if not isinstance(it, dict):
            continue
        text = " ".join(str(it.get(k) or "") for k in ("text", "caption", "markdown", "description", "bio", "biography", "fullName", "title", "content", "postContent", "body", "selftext") if it.get(k)).strip()
        if text:
            rows.append({"url": url, "final_url": str(it.get("url") or it.get("inputUrl") or url), "title": str(it.get("title") or it.get("fullName") or "")[:140], "text": text[:4000], "chars": len(text), "route": "apify", "actor": actor, **({"note": refreshed_note.strip(" ()")} if refreshed_note else {})})
    return rows


def read_page(platform, url, settings, contact, python, *, environ=None, runner=subprocess.run, now="", ledger=None, log=None, providers=None, apify=None, usage=None):
    """Read one address of the platform: the plain reader first, then the stored session (only on the platform's own hosts, only while the owner has it on and a live check passed in the last
    PROVED_DAYS), then discovery (the search layer: no login, snippets about the address rather than the page), then an honest skip. One attempt each, no retry loop. Returns the chain's result; its
    rows say which route answered."""
    environ = os.environ if environ is None else environ
    now = _now(now)
    if platform not in S.PLATFORMS:
        raise K.Failure(K.BAD_INPUT, f"no stored-session platform called {platform!r}; the platforms are {', '.join(S.PLATFORMS)}")
    if not _host_ok(platform, url):
        raise K.Failure(K.BAD_INPUT, f"{url} is not on {', '.join(S.PLATFORMS[platform]['hosts'])}: a stored session is never sent to another site")
    on, why = switched_on(settings, platform)

    def primary():
        res = _worker_page(platform, url, settings, contact, python, environ, runner, with_session=False, reading=True)
        if not res.get("ok"):
            raise _failure_from(res, platform)
        return _rows_from(res, "primary")

    def session():
        res = _worker_page(platform, url, settings, contact, python, environ, runner, with_session=True, reading=True)
        if not res.get("ok"):
            raise _failure_from(res, platform)
        return _rows_from(res, "session")

    proved = ledger.proved(platform, now) if ledger is not None else False
    off = "" if on and proved else (why if not on else f"no live proof yet for {platform}: run the sessions check first (a session is only used after the platform accepted it in the last {PROVED_DAYS} days)")
    def discovery():
        return discovery_rows(url, environ, providers)

    from . import apify as apify_mod
    client = apify if apify is not None else apify_mod.build_apify(environ)

    def apify_step():
        return apify_rows(platform, url, client, usage, now)
    steps = [SC.Step("primary", primary), SC.Step("session", session, enabled=on and proved, off_reason=off),
             SC.Step("apify", apify_step, enabled=client is not None, off_reason="no APIFY_TOKEN is passed to this run: Apify's own servers read the public page when the runner is refused"),
             SC.Step("discovery", discovery)]                                                # ADDITIONAL: the browser, the session and the search layer are all still there, in their order
    return SC.run_chain(f"{platform} page", steps, log=log)
