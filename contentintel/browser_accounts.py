"""FOLLOW-UP 47 section 13: the dummy-account decision for ALL four browsers and the readiness lines for the logged-in trials and the password-backup proof.

Reads browser_accounts.yaml only: calls nothing, spends nothing, prints no secret. Run by the In-use audit (python -m contentintel.browser_accounts). The trial for agent-browser already exists (agent_browser_trial.py); this file records that
Lightpanda, Obscura and Chrome use the same dummy accounts under the same limits, names each route and its proof line, and names the exact event the password-backup proof needs. check() fails if any of the four browsers is missing or
switched off (owner's decision: all four, ON), if a route or proof line is empty, or if a secret value appears."""
from __future__ import annotations

import sys
from pathlib import Path

CONFIG = "browser_accounts.yaml"
FOUR = ("agent-browser", "lightpanda", "obscura", "chrome")


def load(path=CONFIG):
    import yaml
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def check(cfg, text=""):
    b = {x.get("id"): x for x in cfg.get("browsers") or []}
    p = cfg.get("password_backup_proof") or {}
    return [
        (sorted(b) == sorted(FOUR), "all four browsers are listed: agent-browser, Lightpanda, Obscura and Chrome"),
        (all(x.get("dummy_accounts") is True for x in b.values()) and len(b) == 4, "each of the four may use the dummy accounts (owner's decision of 2026-12-15, ON)"),
        (all(str(x.get(k) or "").strip() for x in b.values() for k in ("logged_in_route", "proof_line", "needs")), "each browser has a logged-in route, a proof line and what it needs"),
        (all(str(p.get(k) or "").strip() for k in ("route", "proof_line", "needed_event", "never")), "the password-backup proof has its route, proof line, the exact event it needs and its limits"),
        (str((cfg.get("decision") or {}).get("date")) == "2026-12-15", "the decision is recorded with its date: no decision pending"),
        (not any(w in text.lower() for w in ("password:", "cookie=", "sessionid", "token:")), "no password, cookie or token value in the file"),
    ]


def lines(cfg):
    d = cfg.get("decision") or {}
    out = [f"browser accounts: decision {d.get('date')}: {d.get('text')}"]
    for x in cfg.get("browsers") or []:
        out.append(f"browser account {x['id']}: dummy accounts {'ON' if x.get('dummy_accounts') else 'OFF'}; route: {x['logged_in_route']}; needs: {x['needs']}; the run must print: {x['proof_line']}; status: built route, not yet proven live")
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
    res = check(cfg, text)
    for ok, what in res:
        print(f"browser accounts check: {'PASS' if ok else 'FAIL'}: {what}")
    print(f"browser accounts: {sum(ok for ok, _ in res)} of {len(res)} checks pass")
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
