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
# truth: a browser that is ON in the yaml but has no reader here is "ON but not wired yet". ANSWERS-18 (22 Dec 2026): Lightpanda and Obscura now have a stored-session reader (logged_in_lanes.py), and each lane's live evidence is printed.
SESSION_READERS = {
    "agent-browser": ("contentintel/agent_browser_trial.py", "run_trial"),          # the logged-in trial: the stored session handed over as a storage-state file
    "chrome": ("contentintel/browser.py", "open_browser"),                         # the Collect browser step: Playwright Chromium with the stored cookies
    "lightpanda": ("contentintel/logged_in_lanes.py", "open_lane_browser"),         # ANSWERS-18: the Collect browser step's backup lane (lightpanda serve + CDP, the same stored session and identity)
    "obscura": ("contentintel/logged_in_lanes.py", "open_lane_browser"),            # ANSWERS-18: the second backup lane (obscura serve + CDP, never its stealth flag)
}
LANE_IDS = {"lightpanda": "lightpanda", "obscura": "obscura", "chrome": "chrome"}    # ANSWERS-18: the browsers whose live evidence the Collect lanes write (data/_shared/logged_in_lanes.json)


def evidence_line(browser_id, evidence=None):
    """ANSWERS-18: what live runs have shown for a logged-in lane: attempted / answered / failed with the last reason, or that no run has asked it yet (never a pass from the code alone)."""
    lane = LANE_IDS.get(browser_id)
    if not lane:
        return ""
    if evidence is None:
        from . import logged_in_lanes as LL
        evidence = LL.read_evidence()
    rec = (evidence or {}).get(lane)
    if not rec:
        return (f"browser accounts evidence: {browser_id}: no live run has asked this lane yet (Chrome read every logged-in page, or no Collect run since it was wired): built, NOT proven live"
                if lane != "chrome" else f"browser accounts evidence: {browser_id}: no lane counts recorded yet")
    proven = int(rec.get("answered", 0)) > 0
    return (f"browser accounts evidence: {browser_id}: attempted {rec.get('attempted', 0)}, answered {rec.get('answered', 0)}, failed {rec.get('failed', 0)}" + (f" (last reason: {str(rec.get('last_reason'))[:120]})" if rec.get("failed") else "")
            + f"; last {rec.get('last_at', '?')}: " + ("PROVEN live (it read at least one logged-in page)" if proven else "NOT proven live (it was asked but has not read a page)"))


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
    for x in cfg.get("browsers") or []:                                                    # ANSWERS-18: honest per-lane evidence from live runs
        ev = evidence_line(x.get("id"))
        if ev:
            print(ev)
    res = check(cfg, text)
    for ok, what in res:
        print(f"browser accounts check: {'PASS' if ok else 'FAIL'}: {what}")
    unwired = [x.get("id") for x in cfg.get("browsers") or [] if x.get("dummy_accounts") and not wiring(x.get("id"))[0]]
    print(f"browser accounts: {sum(ok for ok, _ in res)} of {len(res)} checks pass" + (f" (on the yaml record; logged-in lanes ON but not wired yet: {', '.join(unwired)})" if unwired else ""))          # AUDIT-FIX C27
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
