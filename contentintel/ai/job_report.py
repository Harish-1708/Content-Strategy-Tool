"""One line per AI job for the run summary (F29 5.3): which provider answered it, why that provider (the measured order it came from), and what fell back.

Read from two files the platform already keeps: data/_shared/ai_usage.json (every call: provider, lane, ok or failed) and data/_shared/ai_rankings.json (the order the retest or the daily health run measured, with its date). Nothing is invented: a job with no calls today is not listed, and a job with no measured order says its order is the seeded one."""
import json
from pathlib import Path


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def route_name(rank):
    """AUDIT-FIX L10: one entry of a measured order as provider/model (the provider alone when the entry names no model)."""
    provider, model = str(rank.get("provider") or ""), str(rank.get("model") or "")
    return f"{provider}/{model}" if model else provider


def job_lines(shared_dir, now):
    """['AI job <lane>: answered by <provider> (N of M calls) ...'] for every lane that was called today, best-used provider first."""
    usage = (_read(Path(shared_dir) / "ai_usage.json").get("days") or {}).get(str(now)[:10]) or {}
    ranks = _read(Path(shared_dir) / "ai_rankings.json")
    per = {}
    for provider, b in usage.items():
        for lane, lb in (b.get("by_lane") or {}).items():
            per.setdefault(lane, {})[provider] = (int(lb.get("requests", 0)), int(b.get("failures", 0)), int(b.get("requests", 0)))
    out = []
    for lane in sorted(per):
        rows = sorted(per[lane].items(), key=lambda kv: -kv[1][0])
        total = sum(v[0] for _p, v in rows)
        top = rows[0]
        job = (ranks.get("jobs") or {}).get(lane) or {}
        order = [r.get("provider") for r in job.get("ranking") or []]
        shown = [route_name(r) for r in job.get("ranking") or []]                           # AUDIT-FIX L10: provider/model, so two models of one provider no longer read as a duplicate ("kilo > cloudflare > kilo")
        why = (f"first in the order measured {str(job.get('generated_at') or ranks.get('measured_at') or '')[:10]} (" + " > ".join(shown[:3]) + ")") if order and order[0] == top[0] \
            else ("the measured order puts " + str(order[0]) + " first, but it did not answer most calls (a fallback took over)" if order else "no measured order for this job: the seeded order is used")
        fell = [f"{p} {v[0]}" for p, v in rows[1:]]
        claude = per[lane].get("claude")
        out.append(f"AI job {lane}: answered by {top[0]} ({top[1][0]} of {total} call(s)); why: {why}; others used: " + (", ".join(fell) if fell else "none")
                   + (f"; Claude (the last resort, or the lane's own lead): {claude[0]} call(s)" if claude else "; Claude: not used"))
    return out


def closing_line(shared_dir, now):
    """FOLLOW-UP 42 item 17: one closing line, so Claude's share is read at a glance: how many jobs were called today and in which of them Claude answered. '' when no job was called."""
    usage = (_read(Path(shared_dir) / "ai_usage.json").get("days") or {}).get(str(now)[:10]) or {}
    per = {}
    for provider, b in usage.items():
        for lane, lb in (b.get("by_lane") or {}).items():
            per.setdefault(lane, {})[provider] = int(lb.get("requests", 0))
    if not per:
        return ""
    used = sorted(l for l in per if per[l].get("claude"))
    return f"AI jobs: {len(per)} job(s) called today; Claude was used in {len(used)}" + (f" ({', '.join(used)})" if used else "") + "; every other job was answered by the free pool (lanes that lead with Claude by design are listed in the lanes audit)"


def print_jobs(shared_dir=None, now=""):
    if not shared_dir:
        return
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    block = job_lines(shared_dir, now)
    closing = closing_line(shared_dir, now)
    # FOLLOW-UP 54 (Catalogue #147 printed the block twice, Observatory #74 three times): one run, one block. The same block already printed by an earlier step of this run is not printed again (the count is read
    # from the saved usage file each time, so nothing was ever counted twice; only the printing repeated).
    import hashlib
    import os
    import tempfile
    digest = hashlib.sha256("\n".join(block + [closing]).encode()).hexdigest()[:16]
    marker = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / f"ai_jobs_printed_{os.environ.get('GITHUB_RUN_ID', 'local')}_{os.environ.get('GITHUB_JOB', 'job')}.txt"
    try:
        if not os.environ.get("GITHUB_RUN_ID"):                                                  # outside a workflow run there is no 'earlier step': always print
            raise OSError("not in a workflow run")
        if marker.exists() and marker.read_text(encoding="utf-8").strip() == digest:
            print("AI jobs: unchanged since the block printed earlier in this run (not repeated)")
            return
        marker.write_text(digest, encoding="utf-8")
    except OSError:
        pass
    for line in block:
        print(line)
    if closing:
        print(closing)
