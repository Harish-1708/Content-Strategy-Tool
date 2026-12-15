"""The Oracle backup runner (Follow-up 43 section 9): a free-tier VM that runs the SAME jobs as GitHub Actions when GitHub misses, queues too long, or fails a window, and gives the job back when GitHub is fine again.

Git and the Google Sheet / Drive stay the source of truth: the VM has no database of its own, it pulls the repository, runs the same command, and pushes the result like a workflow does. No runner runs a job twice for one window: a LEASE (data/_shared/runner_lease.json, pushed through Git, so a lost push race means the other runner holds it)
and a DONE record per window make a switch lose nothing and duplicate nothing. Owner controls are in runner.yaml (ON by default); secrets are named, never held (deploy/oracle/env.names). Nothing here calls Oracle: it reads GitHub's public run list and the repository files.
`python -m contentintel.oracle_backup` prints the readiness check; `steps` prints setup, switch and rollback; `decide JOB` prints whether the VM should take that job now; `lease ...` manages the lease."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

CONFIG = "runner.yaml"
LEASE = Path("data") / "_shared" / "runner_lease.json"
DEPLOY = Path("deploy") / "oracle"
DEPLOY_FILES = ("setup.sh", "takeover.sh", "rollback.sh", "contentintel-backup.service", "contentintel-backup.timer", "env.names")
DEFAULTS = {"enabled": True, "repo": "", "queue_minutes": 45, "grace_minutes": 90, "takeover_on_failure": True, "lease_minutes": 60, "keepalive_minutes": 30, "jobs": {}, "manual_only": {}, "not_seeded": {}}
RUNNER_VM = "oracle-vm"
RUNNER_GH = "github-actions"


def load_config(path=CONFIG):
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except OSError:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a mapping")
    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    cfg = {**DEFAULTS, **raw}
    cfg["enabled"] = cfg["enabled"] is not False
    cfg["takeover_on_failure"] = cfg["takeover_on_failure"] is not False
    for k in ("queue_minutes", "grace_minutes", "lease_minutes", "keepalive_minutes"):
        cfg[k] = max(1, int(cfg[k]))
    cfg["jobs"] = dict(cfg.get("jobs") or {})
    cfg["manual_only"] = dict(cfg.get("manual_only") or {})
    return cfg


def _t(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def window_of(job, now):
    """(start, end) of the window of `job` that contains `now`. Windows repeat every period_hours from the anchor; a `monthly: true` job opens on the anchor's day, hour and minute of each calendar month."""
    if job.get("monthly"):
        a, n = _t(job["anchor"]), _t(now)

        def opens(y, m):
            return datetime(y, m, min(a.day, 28), a.hour, a.minute, tzinfo=timezone.utc)
        y, m = n.year, n.month
        start = opens(y, m)
        if start > n:
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
            start = opens(y, m)
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        return start, opens(ny, nm)
    period = timedelta(hours=max(1, int(job["period_hours"])))
    anchor = _t(job["anchor"])
    n = int((_t(now) - anchor) // period)
    start = anchor + n * period
    return start, start + period


def window_key(name, job, now):
    return f"{name}@{window_of(job, now)[0].strftime('%Y-%m-%dT%H:%M:%SZ')}"


def decide(name, job, runs, lease, now, cfg):
    """(action, reason). action is 'take' (the VM should run this window), 'wait' (GitHub is on it), or 'skip' (done, held by another runner, or switched off). `runs` are GitHub's workflow runs for the job's workflow, newest first
    (status, conclusion, created_at). Rules: a window already DONE is skipped; a lease held by the other runner is respected; a successful GitHub run in the window means nothing to do; a run queued past queue_minutes, a run that failed or timed out
    (when takeover_on_failure), or a window with no run at all past grace_minutes is taken over."""
    if not cfg["enabled"]:
        return "skip", "the backup runner is switched off in runner.yaml (enabled: false)"
    start, end = window_of(job, now)
    key = window_key(name, job, now)
    if (lease.get("done") or {}).get(key):
        d = lease["done"][key]
        return "skip", f"{key} is already done by {d.get('by', '?')} at {d.get('at', '?')} (no second run)"
    held = lease.get("held") or {}
    if held.get("key") == key and held.get("by") != RUNNER_VM and _t(held.get("expires_at", "1970-01-01T00:00:00Z")) > _t(now):
        return "skip", f"{key} is leased by {held.get('by')} until {held.get('expires_at')}"
    mine = [r for r in runs if start <= _t(r["created_at"]) < end]
    if any(r.get("conclusion") == "success" for r in mine):
        return "skip", f"GitHub Actions already ran {key} successfully (the VM does nothing)"
    live = [r for r in mine if r.get("status") in ("queued", "in_progress", "waiting", "pending", "requested")]
    if live:
        age = (_t(now) - _t(live[0]["created_at"])).total_seconds() / 60
        if live[0].get("status") != "in_progress" and age > cfg["queue_minutes"]:
            return "take", f"GitHub queued {key} for {age:.0f} minutes (limit {cfg['queue_minutes']}): the VM takes it"
        return "wait", f"GitHub is on {key} ({live[0].get('status')}, {age:.0f} minutes since it was created)"
    bad = [r for r in mine if r.get("conclusion") in ("failure", "timed_out", "cancelled", "startup_failure")]
    if bad:
        if cfg["takeover_on_failure"]:
            return "take", f"GitHub's run of {key} ended '{bad[0]['conclusion']}': the VM tries the window once"
        return "skip", f"GitHub's run of {key} ended '{bad[0]['conclusion']}' and takeover_on_failure is off"
    late = (_t(now) - start).total_seconds() / 60
    if late > cfg["grace_minutes"]:
        return "take", f"GitHub has no run of {key}, {late:.0f} minutes after the window opened (grace {cfg['grace_minutes']}): the VM takes it"
    return "wait", f"{key} opened {late:.0f} minutes ago; GitHub has until {cfg['grace_minutes']} minutes"


def acquire(lease, name, job, runner, now, cfg):
    """(ok, lease). The lease for this window goes to `runner` when it is free, expired or already its own; a done window is never leased."""
    lease = json.loads(json.dumps(lease or {}))
    key = window_key(name, job, now)
    if (lease.get("done") or {}).get(key):
        return False, lease
    held = lease.get("held") or {}
    if held.get("key") == key and held.get("by") != runner and _t(held["expires_at"]) > _t(now):
        return False, lease
    lease["held"] = {"key": key, "by": runner, "at": str(now), "expires_at": (_t(now) + timedelta(minutes=cfg["lease_minutes"])).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return True, lease


def finish(lease, name, job, runner, now, ok):
    """Record the window as DONE by `runner` when the run succeeded (the lease is released either way). Only the last 60 done windows are kept."""
    lease = json.loads(json.dumps(lease or {}))
    key = window_key(name, job, now)
    if (lease.get("held") or {}).get("key") == key:
        lease["held"] = {}
    if ok:
        lease.setdefault("done", {})[key] = {"by": runner, "at": str(now)}
        lease["done"] = dict(sorted(lease["done"].items())[-60:])
    return lease


def fetch_runs(repo, workflow, get):
    """GitHub's public workflow-run list for one workflow file (no token: the repository is public). `get(url)` returns parsed JSON; an error is raised to the caller, which reports it."""
    data = get(f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?per_page=20")
    return [{"status": r.get("status"), "conclusion": r.get("conclusion"), "created_at": r.get("created_at")} for r in (data.get("workflow_runs") or [])]


def same_code(command, text):
    """True when the workflow runs the same thing: it runs `-m contentintel`, and every word and --flag of the command appears in it as a whole word (some workflows build their arguments in a shell array, so the words are checked anywhere in the file; the values a
    workflow takes from its inputs are not compared). A command with a word the workflow never uses is not the same code."""
    toks = re.sub(r"^python (?:-u )?-m contentintel\s*", "", command.strip()).split()
    if not toks or not re.search(r"-m contentintel\b", text):
        return False
    return all(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(t) + r"(?![A-Za-z0-9_-])", text) for t in toks)


def cron_matches(job, text):
    """(ok, detail): the workflow's first cron opens its window: same minute and hour as the anchor (an every-N-hours cron needs the period to be N), same weekday for a weekly cron, same day for a monthly one."""
    m = re.search(r"cron:\s*\"([^\"]+)\"", text or "")
    if not m:
        return False, "no cron in the workflow"
    f = m.group(1).split()
    if len(f) != 5:
        return False, f"cron {m.group(1)!r} is not five fields"
    a = _t(job["anchor"]) if job.get("anchor") else None
    if a is None:
        return False, "no anchor"
    mi, hr, dom, _mon, dow = f
    if not mi.isdigit() or int(mi) != a.minute:
        return False, f"cron minute {mi} differs from the anchor's {a.minute}"
    if hr.startswith("*/"):
        if int(hr[2:]) != int(job.get("period_hours", 0)) or a.hour % int(hr[2:]):
            return False, f"cron hour {hr} does not match period {job.get('period_hours')} and the anchor hour {a.hour}"
    elif not hr.isdigit() or int(hr) != a.hour:
        return False, f"cron hour {hr} differs from the anchor's {a.hour}"
    if dom.isdigit():
        if not job.get("monthly") or int(dom) != a.day:
            return False, f"cron day {dom} differs from the anchor's {a.day} or the job is not monthly"
    elif dow.isdigit():
        if int(dow) != (a.weekday() + 1) % 7 or int(job.get("period_hours", 0)) != 168:
            return False, f"cron weekday {dow} differs from the anchor's, or the period is not 168 h"
    elif int(job.get("period_hours", 0)) not in (24, int(hr[2:]) if hr.startswith("*/") else 24):
        return False, "a daily cron needs a 24 h period"
    return True, f"cron {m.group(1)!r} opens the window {a.strftime('%H:%M')} UTC"


def check(root=".", cfg=None):
    """[(name, ok, detail)] static readiness: the deploy files exist and hold no secret value, every job's workflow exists and runs the same command, the env file names secrets only, the controls are ON by default."""
    root = Path(root)
    cfg = cfg or load_config(root / CONFIG)
    rows = [("owner control: enabled by default", cfg["enabled"] is True and DEFAULTS["enabled"] is True, "runner.yaml enabled: true; code default True")]
    for f in DEPLOY_FILES:
        p = root / DEPLOY / f
        rows.append((f"deploy/oracle/{f} is present", p.is_file(), "found" if p.is_file() else "missing"))
    secret_like = re.compile(r"(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:KEY|TOKEN|PASSWORD|SECRET)=\S{8,})")
    leaks = [f for f in DEPLOY_FILES if (root / DEPLOY / f).is_file() and secret_like.search((root / DEPLOY / f).read_text(encoding="utf-8"))]
    rows.append(("no secret value in the deploy files (names only)", not leaks, "clean" if not leaks else "value-like text in " + ", ".join(leaks)))
    names = (root / DEPLOY / "env.names")
    nm = [x.strip() for x in names.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")] if names.is_file() else []
    rows.append(("env.names lists secret NAMES only", bool(nm) and all(re.fullmatch(r"[A-Z][A-Z0-9_]*", x) for x in nm), f"{len(nm)} name(s)"))
    secrets_needed = set()
    for name, job in cfg["jobs"].items():
        wf = root / ".github" / "workflows" / str(job.get("workflow", ""))
        text = wf.read_text(encoding="utf-8") if wf.is_file() else ""
        same = bool(text) and same_code(str(job.get("command", "")), text) and "workflow_dispatch" in text
        rows.append((f"job {name}: the workflow exists and runs the same command", same, f"{job.get('workflow')}: " + ("same command found" if same else "command not found in the workflow")))
        win = bool(job.get("anchor")) and (int(job.get("period_hours", 0)) > 0 or bool(job.get("monthly")))
        rows.append((f"job {name}: has a window (period and anchor)", win, ("monthly from " if job.get("monthly") else f"every {job.get('period_hours')} h from ") + str(job.get("anchor"))))
        ok_cron, why = cron_matches(job, text)
        rows.append((f"job {name}: the window matches the workflow's schedule", ok_cron, why))
        secrets_needed |= set(re.findall(r"secrets\.([A-Z][A-Z0-9_]*)", text))
    nm_set = set(nm)
    missing = sorted(secrets_needed - nm_set - {"GITHUB_TOKEN"})
    rows.append(("env.names lists every secret NAME the seeded workflows pass", not missing, f"{len(secrets_needed)} name(s) across {len(cfg['jobs'])} job(s)" if not missing else "missing: " + ", ".join(missing[:8])))
    for name, why in cfg["manual_only"].items():
        wf = root / ".github" / "workflows" / (name if name.endswith(".yml") else name + ".yml")
        text = wf.read_text(encoding="utf-8") if wf.is_file() else ""
        rows.append((f"manual-only {name}: exists and has no schedule (a person starts it, so it cannot be missed)", bool(text) and "schedule:" not in text and bool(str(why).strip()), str(why)[:90] if text else "workflow file missing"))
    scheduled = {p.name for p in (root / ".github" / "workflows").glob("*.yml") if "schedule:" in p.read_text(encoding="utf-8")}
    seeded = {str(j.get("workflow")) for j in cfg["jobs"].values()} | set(cfg.get("not_seeded", {}) or {})
    rows.append(("every scheduled workflow is seeded (nothing silently left out)", scheduled <= seeded, "all " + str(len(scheduled)) + " scheduled workflow(s) have a job" if scheduled <= seeded else "not seeded: " + ", ".join(sorted(scheduled - seeded))))
    sh = (root / DEPLOY / "takeover.sh")
    body = sh.read_text(encoding="utf-8") if sh.is_file() else ""
    rows.append(("takeover pushes through Git and leases before it runs (no double run)", "lease acquire" in body and "git push" in body and body.index("lease acquire") < body.index("git push"), "lease acquire before the run, git push after"))
    return rows


def steps():
    return [
        "ORACLE BACKUP RUNNER: SETUP (once; the only account step is Harish's)",
        "  A. Harish: create an Oracle Cloud Always Free account and one Always Free VM (Ubuntu). Oracle's own sign-up asks for a card to verify identity; the Always Free resources are not charged. If Harish does not want to give Oracle a card, stop here: nothing else in this list can run, and GitHub Actions carries on alone.",
        "  B. On the VM, as the default user: git clone the repository, then run: bash deploy/oracle/setup.sh (run it with bash: a file uploaded through the GitHub page does not keep its executable bit; installs Python and git, makes the environment file, installs the systemd timer). Nothing is bought; the free VM is the only machine.",
        "  C. Put the secrets in /etc/contentintel/env on the VM, by the NAMES listed in deploy/oracle/env.names (the same names as the GitHub secrets). Never paste a value anywhere else.",
        "  D. Add a deploy key or token for pushing to the repository on the VM (the same permission a workflow has: contents write). Name it in the environment file as listed.",
        "  E. Run python -m contentintel.oracle_backup on the VM: every row must say ok.",
        "ORACLE BACKUP RUNNER: SWITCH (automatic; nothing to press)",
        "  1. Every keepalive_minutes the timer runs takeover.sh: git pull, read GitHub's public run list, decide per job.",
        "  2. A window GitHub already ran, or that the other runner holds or finished, is skipped. A window GitHub missed, queued too long or failed is taken: the VM acquires the lease, pushes it (a lost push means GitHub or the other runner has it), runs the SAME command, pushes the data, records the window done.",
        "  3. Source of truth: the repository and the Google Sheet / Drive. The VM keeps nothing of its own.",
        "ORACLE BACKUP RUNNER: SWITCH ON / OFF (owner control)",
        "  ON  (the default): runner.yaml enabled: true. The VM's timer decides per job as above. OFF: set enabled: false in runner.yaml (commit it); every decision then prints 'switched off' and nothing is run. The VM can stay installed; GitHub Actions is unaffected either way.",
        "  Whether to create the VM and use it is Harish's later decision; the code, the seeded jobs and these steps are complete and ready to switch on.",
        "ORACLE BACKUP RUNNER: ROLLBACK",
        "  1. Set enabled: false in runner.yaml (or run deploy/oracle/rollback.sh on the VM, which stops the timer). GitHub Actions needs no change: it never stopped being the main runner.",
        "  2. Nothing to restore: each window is recorded done once, so switching back repeats nothing.",
        "ORACLE BACKUP RUNNER: KEEPALIVE",
        "  Oracle reclaims idle Always Free VMs; the timer's check (a few seconds of CPU every keepalive_minutes, no paid resource) keeps the VM in use, and the check prints a health line each time.",
    ]


def lines(root="."):
    rows = check(root)
    out = [f"oracle backup runner check: {sum(1 for r in rows if r[1])} of {len(rows)} pass"]
    out += [f"  {'ok  ' if ok else 'FAIL'} {name}: {detail}" for name, ok, detail in rows]
    out.append("  not live-proven: no Oracle account or VM exists yet (Harish's step A); the switch is proven here by the decision tests, not by a real GitHub outage")
    return out, all(r[1] for r in rows)


def _gh_get(url):
    import urllib.request
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "contentintel-backup"})
    with urllib.request.urlopen(req, timeout=20) as r:                      # noqa: S310 - the public GitHub API only
        return json.loads(r.read().decode("utf-8"))


def _repo(cfg):
    return cfg.get("repo") or os.environ.get("GITHUB_REPOSITORY", "")


def main(argv=None, get=_gh_get, now=None):
    a = list(argv if argv is not None else sys.argv[1:])
    cfg = load_config()
    now = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cmd = a[0] if a else "check"
    if cmd == "steps":
        print("\n".join(steps()))
        return 0
    if cmd == "check":
        out, ok = lines()
        print("\n".join(out))
        return 0 if ok else 1
    lease_path = Path(LEASE)
    lease = json.loads(lease_path.read_text(encoding="utf-8")) if lease_path.is_file() else {}
    if cmd == "decide" and len(a) > 1:
        name = a[1]
        job = cfg["jobs"].get(name)
        if not job:
            print(f"backup: no job named {name!r} in runner.yaml")
            return 2
        try:
            runs = fetch_runs(_repo(cfg), job["workflow"], get)
        except Exception as exc:                                                       # noqa: BLE001
            print(f"backup: GitHub's run list could not be read ({exc.__class__.__name__}); the VM does not guess, it waits")
            return 3
        action, why = decide(name, job, runs, lease, now, cfg)
        print(f"backup: {name}: {action}: {why}")
        return 0 if action == "take" else 10
    if cmd == "lease" and len(a) > 2:
        sub, name = a[1], a[2]
        job = cfg["jobs"].get(name)
        if not job:
            print(f"backup: no job named {name!r} in runner.yaml")
            return 2
        if sub == "acquire":
            ok, new = acquire(lease, name, job, RUNNER_VM, now, cfg)
        elif sub in ("done", "release"):
            ok, new = True, finish(lease, name, job, RUNNER_VM, now, sub == "done")
        else:
            print("backup: lease needs acquire, done or release")
            return 2
        if ok:
            lease_path.parent.mkdir(parents=True, exist_ok=True)
            lease_path.write_text(json.dumps(new, indent=1, sort_keys=True), encoding="utf-8")
        print(f"backup: lease {sub} {name}: {'ok' if ok else 'refused (held or done)'}")
        return 0 if ok else 11
    print("usage: python -m contentintel.oracle_backup [check | steps | decide JOB | lease acquire|done|release JOB]")
    return 2


if __name__ == "__main__":
    sys.exit(main())
