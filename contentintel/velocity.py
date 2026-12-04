"""Trend velocity: how fast the activity around a brand's market is speeding up or slowing down (Follow-up 11 item 10).

It reads what the Observatory already keeps (the dated change events of the competitor sites a brand watches), counts them per week and measures:
 * velocity: the weekly change in the count (a least-squares slope over the weeks that exist), in events per week per week;
 * momentum: the latest two weeks against the two before them (a ratio; 1.0 = steady, above 1 = speeding up).
It works off whatever history exists now: with fewer than MIN_WEEKS weeks it says so and gives a neutral momentum score (0.5) instead of inventing a trend, and each reading says how many weeks it rests on, so it grows more trustworthy as history accumulates.
TimesFM (the forecast model) is NOT needed for this reading. It would add a forecast of the next weeks, which its own gate allows only with a series of at least 16 points (12 + 4 held out) and at least 5 series; this plain reading is what feeds the 20% momentum weight of opportunity scoring until then."""
import math
from datetime import datetime, timezone

MIN_WEEKS = 4
MAX_WEEKS = 26
WEEK = 7 * 86400


def _ts(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()
    except ValueError:
        return None


def weekly_counts(event_times, now, weeks=MAX_WEEKS):
    """[count per week], oldest first, covering the weeks from the first event to `now` (at most `weeks`); [] when there are no usable events."""
    end = _ts(now)
    stamps = sorted(t for t in (_ts(e) for e in event_times) if t is not None and end is not None and t <= end)
    if not stamps:
        return []
    span = min(weeks, int((end - stamps[0]) // WEEK) + 1)
    counts = [0] * span
    for t in stamps:
        idx = int((end - t) // WEEK)
        if idx < span:
            counts[span - 1 - idx] += 1
    return counts


def slope(values):
    n = len(values)
    if n < 2:
        return 0.0
    mx, my = (n - 1) / 2, sum(values) / n
    den = sum((i - mx) ** 2 for i in range(n))
    return sum((i - mx) * (v - my) for i, v in enumerate(values)) / den if den else 0.0


def reading(counts, min_weeks=MIN_WEEKS):
    """{weeks, enough, velocity, momentum, direction, score, note} for one weekly series."""
    weeks = len(counts)
    out = {"weeks": weeks, "enough": weeks >= min_weeks, "velocity": None, "momentum": None, "direction": "unknown", "score": 0.5}
    if weeks < min_weeks:
        out["note"] = f"only {weeks} week(s) of history: {min_weeks} are needed before a trend is read, so the momentum score stays neutral (0.5)"
        return out
    out["velocity"] = round(slope(counts), 3)
    recent, before = sum(counts[-2:]), sum(counts[-4:-2])
    out["momentum"] = round((recent + 1) / (before + 1), 3)                                  # +1 on both sides: a quiet series is not a division by zero or an infinite surge
    out["direction"] = "speeding up" if out["momentum"] >= 1.25 and out["velocity"] > 0 else "slowing down" if out["momentum"] <= 0.8 and out["velocity"] < 0 else "steady"
    out["score"] = round(1 / (1 + math.exp(-1.6 * math.log(out["momentum"]))), 3)           # 0.5 at a steady pace, towards 1 as it speeds up, towards 0 as it fades
    out["note"] = f"{out['direction']}: {recent} event(s) in the last 2 weeks against {before} in the 2 before, over {weeks} week(s) of history"
    return out


def brand_reading(store, slug, snaps, now):
    """(combined reading, {site name: reading}) for the brand's watched competitor sites."""
    from .observatory import report
    sites = list(report.read_brand_sites(store, slug)) + list(report.discovered_competitors(store, slug))
    seen, per_site, all_times = set(), {}, []
    for site in sites:
        if not site.get("id") or site["id"] in seen:
            continue
        seen.add(site["id"])
        times = [e["at"] for e in snaps.read_events(site["id"]) if e.get("type") not in ("baseline_recorded", "events_truncated") and e.get("at")]
        all_times += times
        per_site[site.get("name") or site["id"]] = reading(weekly_counts(times, now))
    total = reading(weekly_counts(all_times, now))
    total["sites"], total["events"] = len(per_site), len(all_times)                  # F15 item 18: "0 weeks" never said WHY: no watched sites, sites with no recorded events, or events older than the window
    return total, per_site


def add_parsers(sub, common):
    p = sub.add_parser("velocity", help="trend velocity and momentum of the activity on the competitor sites a brand watches, from the Observatory's own history (works on whatever history exists; says how many weeks it rests on)")
    common(p)
    p.add_argument("--brand", default="all")


def run_velocity(args, store, now):
    from .brands import list_brand_slugs
    from .observatory.snapshots import SnapshotStore
    snaps = SnapshotStore(args.data_dir)
    for slug in list_brand_slugs(args.brands_dir) if args.brand == "all" else [args.brand]:
        total, per_site = brand_reading(store, slug, snaps, now)
        print(f"{slug}: {total['note']} (momentum score {total['score']})")
        print(f"  read from {total.get('sites', 0)} watched site(s) and {total.get('events', 0)} recorded event(s)" + ("; no site is watched for this brand, so there is no history to read" if not total.get("sites") else "; the sites have no recorded events yet (the Observatory records one when a page changes)" if not total.get("events") else ""))
        for name, r in sorted(per_site.items()):
            print(f"  {name}: {r['note']}")
        store.write_extra(slug, "velocity", {"note": "weekly activity on the watched competitor sites: velocity (change per week) and momentum (last 2 weeks against the 2 before); the score is 0.5 until 4 weeks of history exist", "updated": now,
                                              "combined": total, "sites": per_site})
    return 0
