"""FOLLOW-UP 63 item 6: the A/B pair for 'skip before spend'.

Pre-fetch skipping (a read for a page the Idea Bank already holds, and a search repeated within the cooldown after finding nothing new) has been ON since v58. This module makes it MEASURABLE:

  arm ON  = the default (apify_gateway.yaml prefetch_skip / query_cooldown_hours).
  arm OFF = the baseline: the Collect input `prefetch` = off sets CONTENTINTEL_PREFETCH=off, so nothing is skipped before spend (the behaviour before v58).

Each Collect records its arm, what it asked of Apify, what it read, what it skipped before spend and what the PRIMARY way kept (data/_shared/ab_prefetch.json). The 'Collect result by method' step then compares this run with
the last run of the OTHER arm and says NO PRIMARY REGRESSION or POSSIBLE PRIMARY REGRESSION. Nothing here changes what a run reads: it only counts and compares."""
import json
import os
from pathlib import Path

TOLERANCE = 0.8                    # the ON arm may keep up to 20% fewer primary items than the OFF arm (new content differs day to day) before it is called a possible regression
KEEP = 30


def arm(environ=None):
    env = environ if environ is not None else os.environ
    return "off" if str(env.get("CONTENTINTEL_PREFETCH", "")).strip().lower() in ("off", "0", "false", "no") else "on"


def _path(data_dir):
    return Path(data_dir) / "_shared" / "ab_prefetch.json"


def load(data_dir):
    try:
        rows = json.loads(_path(data_dir).read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def summarize(rows, since):
    """What this run's Apify reads show (rows are data/_shared/apify_runs.json entries with at >= since)."""
    mine = [r for r in rows if str(r.get("at") or "") >= str(since)]
    arms = [r.get("arm") for r in mine if r.get("arm")]
    sec = [r for r in mine if str(r.get("feature") or "") == "inspiration"]                  # the AI loop reads under the inspiration feature; everything else is the primary way
    pri = [r for r in mine if str(r.get("feature") or "") != "inspiration"]
    by = {"primary": {"targets": sum(int(r.get("skipped") or 0) for r in pri), "searches": sum(1 for r in pri if r.get("qskip"))},
          "secondary": {"targets": sum(int(r.get("skipped") or 0) for r in sec), "searches": sum(1 for r in sec if r.get("qskip"))}}
    return {"by_method": by, "calls": len(mine), "asked": sum(int(r.get("asked") or 0) for r in mine if r.get("allowed")), "read": sum(int(r.get("read") or 0) for r in mine),
            "skipped_targets": sum(int(r.get("skipped") or 0) for r in mine), "skipped_searches": sum(1 for r in mine if r.get("qskip")), "arm": (arms[-1] if arms else None)}


def verdict(cur, other):
    """(text, regression). cur / other: records with arm, primary_kept, primary_taken, asked, skipped_*. other may be None."""
    if not other:
        want = "off" if cur["arm"] == "on" else "on"
        return (f"A/B pre-fetch: no pair yet. This run is arm {cur['arm'].upper()}; dispatch Collect once with the input prefetch = {want} (same brand, same method, one at a time) and the next summary compares the two", False)
    on, off = (cur, other) if cur["arm"] == "on" else (other, cur)
    saved = on["skipped_targets"] + on["skipped_searches"]
    base = (f"A/B pre-fetch pair: ON ({on['day']}) kept {on['primary_kept']} of {on['primary_taken']} primary, asked Apify {on['asked']} item(s), skipped {saved} read(s) before spend; "
            f"OFF ({off['day']}) kept {off['primary_kept']} of {off['primary_taken']} primary, asked Apify {off['asked']} item(s)")
    if off["primary_kept"] > 0 and on["primary_kept"] < TOLERANCE * off["primary_kept"]:
        return base + f". !! POSSIBLE PRIMARY REGRESSION: the ON arm kept under {int(TOLERANCE * 100)}% of what the OFF arm kept; read the two route tables before trusting the skip", True
    return base + (f". NO PRIMARY REGRESSION (ON kept {on['primary_kept']} against OFF {off['primary_kept']}); the skip saved {max(0, off['asked'] - on['asked'])} Apify item(s) of asking" if off["asked"] else ". NO PRIMARY REGRESSION"), False


def finish(data_dir, totals, since, today, rows=None, prefs=None):
    """Called by the 'Collect result by method' step: record this run and return the printed lines."""
    from . import route_ladder as RL
    cur_rows = rows if rows is not None else RL.calls_since(data_dir, since)
    s = summarize(cur_rows, since)
    me = arm() if s["arm"] is None else s["arm"]
    from .two_way import PRIMARY
    primary = (totals or {}).get(PRIMARY) or [0, 0]
    if not isinstance(primary, (list, tuple)):
        primary = [0, 0]
    rec = {"since": str(since), "day": str(today), "arm": me, "primary_taken": int(primary[0]), "primary_kept": int(primary[1]), "asked": s["asked"], "read": s["read"],
           "skipped_targets": s["skipped_targets"], "skipped_searches": s["skipped_searches"]}
    hist = [h for h in load(data_dir) if h.get("since") != rec["since"]]
    other = next((h for h in reversed(hist) if h.get("arm") != me), None)
    hist.append(rec)
    try:
        p = _path(data_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(hist[-KEEP:], indent=1), encoding="utf-8")
    except OSError:
        pass
    text, _bad = verdict(rec, other)
    head = (f"A/B pre-fetch: this run is arm {me.upper()} ({'skip before spend ON: pages the Idea Bank holds and searches repeated within the cooldown are not paid for' if me == 'on' else 'BASELINE: nothing is skipped before spend'}); "
            f"{s['calls']} Apify read(s) recorded, {s['skipped_targets']} target(s) and {s['skipped_searches']} search(es) skipped before spend, primary kept {rec['primary_kept']} of {rec['primary_taken']}")
    bm = s["by_method"]
    per = (f"A/B pre-fetch: skipped before spend, per method: PRIMARY (collectors and fixed methods) {bm['primary']['targets']} target(s) + {bm['primary']['searches']} search(es); "
           f"SECONDARY (AI loop) {bm['secondary']['targets']} target(s) + {bm['secondary']['searches']} search(es)")
    return [head, per, text]
