"""FOLLOW-UP 47 section 13: the dummy-account decision for ALL four browsers and the readiness lines for the logged-in trials and the password-backup proof.

Reads browser_accounts.yaml only: calls nothing, spends nothing, prints no secret. Run by the In-use audit (python -m contentintel.browser_accounts). The trial for agent-browser already exists (agent_browser_trial.py); this file records that
Lightpanda, Obscura and Chrome use the same dummy accounts under the same limits, names each route and its proof line, and names the exact event the password-backup proof needs. check() fails if any of the four browsers is missing or
switched off (owner's decision: all four, ON), if a route or proof line is empty, or if a secret value appears."""
from __future__ import annotations

import sys
from pathlib import Path

CONFIG = "browser_accounts.yaml"
FOUR = ("agent-browser", "lightpanda", "obscura", "chrome")
# AUDIT-FIX C27: the code that really reads a page WITH a stored cookie session, per browser (file, function). The yaml records the owner's decision (all four ON); this map records what is BUILT, so the audit says the
# truth: a browser that is ON in the yaml but has no reader here is "ON but not wired yet". Lightpanda and Obscura are read only through engines.py, which reads public pages and never loads a cookie session.
SESSION_READERS = {
    "agent-browser": ("contentintel/agent_browser_trial.py", "run_trial"),          # the logged-in trial: the stored session handed over as a storage-state file
    "chrome": ("contentintel/browser.py", "open_browser"),                         # the Collect browser step: Playwright Chromium with the stored cookies
}


def load(path=CONFIG):
    import yaml
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def check(cfg, text=""):
    b = {x.get("id"): x for x in cfg.get("browsers") or []}
    p = cfg.get("password_backup_proof") or {}
    return [
        (sorted(b) == sorted(FOUR), "all four browsers are listed: agent-browser, Lightpanda, Obscura and Chrome"),
        (all(x.get("dummy_accounts") is True for x in b.values()) and len(b) == 4, f"each of the four may use the dummy accounts (owner's decision of {(cfg.get('decision') or {}).get('date')}, ON)"),          # AUDIT-FIX L14: the date as the yaml records it
        (all(str(x.get(k) or "").strip() for x in b.values() for k in ("logged_in_route", "proof_line", "needs")), "each browser has a logged-in route, a proof line and what it needs"),
        (all(str(p.get(k) or "").strip() for k in ("route", "proof_line", "needed_event", "never")), "the password-backup proof has its route, proof line, the exact event it needs and its limits"),
        (_decision_recorded(cfg), "the decision is recorded with its date: no decision pending"),
        (not any(w in text.lower() for w in ("password:", "cookie=", "sessionid", "token:")), "no password, cookie or token value in the file"),
    ]


def _decision_recorded(cfg):
    """AUDIT-FIX L14: the decision date is read from the yaml (it was hard-coded as '2026-12-15' here, so a new decision with a new date would have failed the check): a real calendar date and a decision text."""
    from datetime import date
    d = cfg.get("decision") or {}
    try:
        date.fromisoformat(str(d.get("date") or "").strip())
    except ValueError:
        return False
    return bool(str(d.get("text") or "").strip())


def wiring(browser_id, root="."):
    """AUDIT-FIX C27: (wired, where-or-why) for one browser: wired only when the code that reads a page with a stored session for it exists (SESSION_READERS, checked in the source), never on the yaml alone."""
    reader = SESSION_READERS.get(browser_id)
    if not reader:
        return False, f"no stored-session reader for {browser_id}"
    path, func = reader
    try:
        found = f"def {func}(" in (Path(root) / path).read_text(encoding="utf-8")
    except OSError:
        found = False
    return (True, f"{path} {func}") if found else (False, f"no stored-session reader for {browser_id} ({path} {func} was not found)")


def wiring_lines(cfg, root="."):
    """AUDIT-FIX C27: one line per browser that is ON in the yaml: wired (where), or 'ON but not wired yet'; plus a warning and a count when any is not wired. Exit code unchanged (the yaml record is right; the gap is a build gap)."""
    out, unwired, on = [], [], 0
    for x in cfg.get("browsers") or []:
        if not x.get("dummy_accounts"):
            continue
        on += 1
        ok, where = wiring(x.get("id"), root)
        if ok:
            out.append(f"browser accounts wiring: {x['id']}: wired: a page is read with the stored session by {where}")
        else:
            unwired.append(x["id"])
            out.append(f"browser accounts wiring: {x['id']}: ON but not wired yet ({where}): the yaml switch is on, but no code reads a page with the stored session through it, so its route cannot be proven")
    if unwired:
        out.append(f"::warning title=Browser accounts: lanes not wired::{', '.join(unwired)}: ON in browser_accounts.yaml but not wired yet (no stored-session reader in the code); the checks below pass on the yaml record only, not on a working lane")
    out.append(f"browser accounts wiring: {on - len(unwired)} of {on} logged-in lanes that are ON are wired" + (f"; ON but not wired yet: {', '.join(unwired)}" if unwired else ""))
    return out


def lines(cfg):
    d = cfg.get("decision") or {}
    out = [f"browser accounts: decision {d.get('date')}: {d.get('text')}"]
    for x in cfg.get("browsers") or []:
        wired, why = wiring(x.get("id"))
        status = "built route, not yet proven live" if wired else f"ON but not wired yet ({why}), so not yet proven live"          # AUDIT-FIX C27: a route named in the yaml is not a built route
        out.append(f"browser account {x['id']}: dummy accounts {'ON' if x.get('dummy_accounts') else 'OFF'}; route: {x['logged_in_route']}; needs: {x['needs']}; the run must print: {x['proof_line']}; status: {status}")
    p = cfg.get("password_backup_proof") or {}
    out.append(f"password backup proof: route: {p.get('route')}; the run must print: {p.get('proof_line')}; status: built, not yet proven (it needs {p.get('needed_event')}); limits: {p.get('never')}")
    return out


def main(argv=None):
    path = (argv or sys.argv[1:] or [CONFIG])[0]
    try:
        cfg = load(path)
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"browser accounts: the file could not be read ({exc.__class__.__name__})")
        return 1
    for ln in lines(cfg):
        print(ln)
    for ln in wiring_lines(cfg):
        print(ln)
    res = check(cfg, text)
    for ok, what in res:
        print(f"browser accounts check: {'PASS' if ok else 'FAIL'}: {what}")
    unwired = [x.get("id") for x in cfg.get("browsers") or [] if x.get("dummy_accounts") and not wiring(x.get("id"))[0]]
    print(f"browser accounts: {sum(ok for ok, _ in res)} of {len(res)} checks pass" + (f" (on the yaml record; logged-in lanes ON but not wired yet: {', '.join(unwired)})" if unwired else ""))          # AUDIT-FIX C27
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
