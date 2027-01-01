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


def _claude_led(lane, lanes_path=None):
    """ANSWERS H6: True for a lane that leads with Claude on purpose (ai_lanes.yaml claude_leads: true); every other lane keeps Claude LAST, whatever it measured."""
    try:
        import yaml
        path = Path(lanes_path) if lanes_path else Path(__file__).resolve().parents[2] / "ai_lanes.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return bool(((data.get("lanes") or data).get(lane) or {}).get("claude_leads"))
    except Exception:                                                                    # noqa: BLE001 - the report never stops a run
        return False


def claude_last(ranking, lane, lanes_path=None):
    """ANSWERS H6 (Collect #133, Acceptance #67 and Provider health #42 still printed "the measured order puts claude first" for framing_json, though the router calls Claude last): the measured order with
    Claude moved to the end, as the router uses it, and the 1-based place Claude was measured at (None when Claude was not ahead of a free route or the lane leads with Claude)."""
    ranking = list(ranking or [])
    if _claude_led(lane, lanes_path) or not any(r.get("provider") == "claude" for r in ranking[:-1]) or all(r.get("provider") == "claude" for r in ranking):
        return ranking, None
    place = next(i for i, r in enumerate(ranking) if r.get("provider") == "claude") + 1
    return [r for r in ranking if r.get("provider") != "claude"] + [r for r in ranking if r.get("provider") == "claude"], place


def job_lines(shared_dir, now):
    """['AI job <lane>: answered by <provider> (N of M calls) ...'] for every lane that was called today, best-used provider first."""
    usage = (_read(Path(shared_dir) / "ai_usage.json").get("days") or {}).get(str(now)[:10]) or {}
    ranks = _read(Path(shared_dir) / "ai_rankings.json")
    per, lane_fail = {}, {}
    for provider, b in usage.items():
        for lane, lb in (b.get("by_lane") or {}).items():
            per.setdefault(lane, {})[provider] = (int(lb.get("requests", 0)), int(b.get("failures", 0)), int(b.get("requests", 0)))
            if lane in (b.get("lane_failures") or {}):                              # ANSWERS H15: recorded since answers H; an older day has none, and its line stays as it was
                lane_fail.setdefault(lane, {})[provider] = int(b["lane_failures"][lane] or 0)
    out = []
    for lane in sorted(per):
        rows = sorted(per[lane].items(), key=lambda kv: -kv[1][0])
        total = sum(v[0] for _p, v in rows)
        top = rows[0]
        known = lane_fail.get(lane) or {}
        if known:                                                               # ANSWERS L5 (Brief #80 read "AI job storyboard_json: answered by ovh (34 of 78 call(s))" although ovh answered 0 of its 34): once failures are recorded, the headline names the provider that ANSWERED most
            top = sorted(rows, key=lambda kv: (-(kv[1][0] - known.get(kv[0], 0)), -kv[1][0]))[0]
        job = (ranks.get("jobs") or {}).get(lane) or {}
        used, measured_place = claude_last(job.get("ranking") or [], lane)
        order = [r.get("provider") for r in used]
        shown = [route_name(r) for r in used]                           # AUDIT-FIX L10: provider/model, so two models of one provider no longer read as a duplicate ("kilo > cloudflare > kilo")
        why = (f"first in the order measured {str(job.get('generated_at') or ranks.get('measured_at') or '')[:10]} (" + " > ".join(shown[:3]) + ")") if order and order[0] == top[0] \
            else ("the measured order puts " + str(order[0]) + " first, but it did not answer most calls (a fallback took over)" if order else "no measured order for this job: the seeded order is used")
        if measured_place:
            why += f"; the measured order ranked Claude {measured_place} of {len(used)}; Claude is kept LAST (owner rule), so this is the order used"          # ANSWERS H6
        fell = [f"{p} {v[0]}" for p, v in rows if p != top[0]]
        claude = per[lane].get("claude")
        answers = ("; calls answered (W09, ANSWERS H15): " + ", ".join(f"{p} {v[0] - known[p]} of {v[0]}" for p, v in rows if p in known)) if known else ""
        nobody = bool(known) and all(v[0] - known.get(p, 0) <= 0 for p, v in rows if p in known) and all(p in known for p, _v in rows)
        head = (f"NO provider answered ({total} call(s), none usable; most calls went to {rows[0][0]}, {rows[0][1][0]})" if nobody else f"answered by {top[0]} ({top[1][0]} of {total} call(s))")          # ANSWERS L5: a job nobody answered is said plainly, never credited to a provider
        out.append(f"AI job {lane}: {head}; why: {why}; others used: " + (", ".join(fell) if fell else "none") + answers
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
