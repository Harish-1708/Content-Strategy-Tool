"""Observatory discoveries become Idea Bank items (Follow-up 11 item 8).

The flow used to run one way only (Idea Bank -> Observatory). Now what the Observatory found for a brand comes back as sourced items, through the same two tiers the discovery seeds use (seed_judge.py):
 * competitor candidates it noticed (status candidate or monitoring) and the notable or major changes it saw on the competitor sites it watches (a launch, a price move, a new offer);
 * tier 1, priority: the item shares a word (four letters or more) with the brand's own terms, read from the brand's own files at run time: kept at once, no model asked;
 * tier 2: every other item is judged by a pool model (the job's own ranked lane, backups behind the first choice, 2 small calls a run, answers cached 30 days, never Claude): yes keeps it, no drops it;
 * no word list in the code. An item the pool could not judge is left for the next run, never assumed useful.
Each kept item is saved as a collected record (source "observatory"), so the Idea Bank takes it in like any other post and scores it."""
from . import collectors as C
from . import seed_judge as SJ

SOURCE = "observatory"
EVENT_SEVERITIES = ("major", "notable")
SKIP_TYPES = ("baseline_recorded", "events_truncated")


def items_for(store, slug, snaps, now, days=14):
    """[{key, title, summary, url, at, handle, what}]: what the Observatory found for the brand lately."""
    from .observatory import report
    out = []
    book = report.read_discovery(store, slug)
    for c in book["candidates"]:
        if c.get("status") not in ("candidate", "monitoring"):
            continue
        out.append({"key": f"candidate:{c['key']}", "title": f"Competitor noticed: {c.get('name') or c['key']}", "summary": "; ".join(str(r) for r in (c.get("reasons") or [])[:3]),
                    "url": ("https://" + str(c["domain"]).split("//")[-1]) if c.get("domain") else "", "at": c.get("first_seen") or now, "handle": c.get("name") or "", "what": "competitor"})
    sites = list(report.read_brand_sites(store, slug)) + list(report.discovered_competitors(store, slug))
    seen = set()
    for site in sites:
        if site.get("id") in seen or not site.get("id"):
            continue
        seen.add(site["id"])
        for ev in report.recent_events(snaps, [site["id"]], now, days):
            if ev.get("severity") not in EVENT_SEVERITIES or ev.get("type") in SKIP_TYPES:
                continue
            out.append({"key": f"event:{ev['event_id']}", "title": f"{site.get('name') or site['id']}: {ev.get('summary', '')}"[:200], "summary": str(ev.get("summary", "")),
                        "url": report._where(ev) or (f"https://{site['domain']}" if site.get("domain") else ""), "at": ev.get("at", now), "handle": site.get("name") or site["id"], "what": str(ev.get("type", "change"))})
    out += hot_items(store, slug, now, days)
    return out


def _age_days(at, now):
    from . import seed_judge as _sj
    return _sj._days(at, now)


def hot_items(store, slug, now, days=14):
    """F27 (7 item 12): what the research channels (v2ex, bilibili, youtube and github searches through Agent-Reach) saved as collected records used to wait there for ever: no step judged them. They are findings now, so the same two tiers
    (a word of the brand's own terms = priority; otherwise the pool judge; never Claude) decide which become Idea Bank items, and the ones older than the window are recorded as aged out (aged_out) instead of piling up unjudged."""
    out = []
    for rec in store.read_collected(slug):
        if rec.get("source") != "agent_reach_research" or _age_days(rec.get("at", ""), now) > days:
            continue
        for it in rec.get("items", []):
            if it.get("item_id") and (it.get("title") or it.get("text")):
                out.append({"key": f"hot:{str(it['item_id']).replace(':', '-')}", "title": f"{it.get('details') or 'research channel'}: {str(it.get('title') or it.get('text'))[:160]}", "summary": str(it.get("text") or "")[:300],
                            "url": it.get("url", ""), "at": rec.get("at", now), "handle": it.get("handle") or "", "what": str(it.get("details") or "research channel hot item")})
    return out


def aged_out(store, slug, snaps, now, days=14):
    """[{key, title, at}] the notable or major findings that are OLDER than the window and so never reach the judge (F27 2.8): they are recorded with the reason instead of silently falling out of sight."""
    inside = {i["key"] for i in items_for(store, slug, snaps, now, days)}
    return [{"key": i["key"], "title": i["title"], "at": i["at"], "reason": f"older than the {days}-day window of the bring-in step, so it was not judged: run observatory-ideas with --days {max(days * 4, 60)} to bring it in"}
            for i in items_for(store, slug, snaps, now, 3650) if i["key"] not in inside]


def waiting_count(store, slug, snaps, now, days=14):
    """How many of what the Observatory found lately the Idea Bank does not hold yet (F20 M15): the findings the next Collect's bring-in step will look at."""
    known = {i.get("item_id") for rec in store.read_collected(slug) for i in rec.get("items", [])}
    return sum(1 for it in items_for(store, slug, snaps, now, days) if f"{SOURCE}:{it['key'].replace(':', '-')}" not in known)


def row_of(item, tier):
    return C._row(SOURCE, item["key"].replace(":", "-"), handle=item["handle"], title=item["title"], text=item["summary"] or item["title"], url=item["url"],
                  posted_at=item["at"], details=f"{item['what']} (Observatory; {tier})", found_via=tier)


def bring_in(store, brand, snaps, now, run_id, terms, lane_ok, judge_for, usage=None, calls_left=None, days=14):
    """(rows saved, lines): the two tiers applied to what the Observatory found, then one collected record with the kept rows (the ones the store already holds are not saved again)."""
    items = items_for(store, brand.slug, snaps, now, days)
    if not items:
        return 0, [f"{brand.slug}: the Observatory has nothing new to bring in (no competitor candidates or notable changes yet); judge allowance: 0 of this brand's {SJ.OBS_CALLS_PER_RUN} call(s) used (the allowance is per brand, not shared)"]
    cache = SJ.load_cache(store, brand.slug, now)
    calls_left = calls_left if calls_left is not None else [SJ.OBS_CALLS_PER_RUN]
    two = SJ.run(brand.slug, items, terms, lane_ok, judge_for, cache, now, calls_left=calls_left, usage=usage, counter=SJ.OBS_COUNTER, cap=SJ.OBS_MONTH_CALL_CAP, per_run=SJ.OBS_CALLS_PER_RUN)
    SJ.save_cache(store, brand.slug, cache)
    known = {i.get("item_id") for rec in store.read_collected(brand.slug) for i in rec.get("items", [])}
    rows = [row_of(i, "priority") for i in two["priority"]] + [row_of(i, "judged") for i in two["judged"]]
    fresh = [r for r in rows if r["item_id"] not in known]
    if fresh:
        store.append_collected(brand.slug, {"at": now, "run": run_id, "source": SOURCE, "key": C._key(SOURCE, ["observatory"]), "seeds": {"observatory": len(items)},
                                            "via": "observatory", "from_site_data": len(fresh), "from_links": 0, "items": fresh})
    line = (f"{brand.slug}: {len(items)} Observatory finding(s): {len(two['priority'])} priority (shares a word with the brand's own terms), {len(two['judged'])} judged useful by the pool, "
            f"{two['dropped']} dropped, {two['unjudged']} left for the next run" + (f"; {len(rows) - len(fresh)} of the kept ones were already in the Idea Bank and are not saved again (by design: one item per finding)" if len(rows) > len(fresh) else "") + (f" ({two['why']})" if two["why"] else "") + (f"; judge: {two['judge']}" if two.get("judge") else "") + f"; judge allowance: {two['calls']} of this brand's {SJ.OBS_CALLS_PER_RUN} call(s) used (the allowance is per brand, not shared)" + f"; {len(fresh)} new item(s) saved for the Idea Bank")
    return len(fresh), [line]


def add_parsers(sub, common):
    p = sub.add_parser("observatory-ideas", help="bring what the Observatory found (competitor candidates, notable changes on watched sites) into the Idea Bank as items, through the two-tier rule (brand-word match = priority, the rest judged by a pool model)")
    common(p)
    p.add_argument("--brand", default="all")
    p.add_argument("--days", type=int, default=14, help="how far back to look for changes")


def run_observatory_ideas(args, store, now, judge=None):
    import secrets
    from . import assets_find as AF
    from . import research as research_mod
    from .brands import list_brand_slugs, load_brand
    from .observatory.snapshots import SnapshotStore
    from .research_tools import _lane_ok
    snaps = SnapshotStore(args.data_dir)
    usage = research_mod.Ledger(store.load_usage(), now[:7])
    run_id, total = secrets.token_hex(4), 0
    allowance = {}                                                                          # F17 item 19: ONE allowance PER BRAND. A single list shared by all three let the first brand use every call, so the others brought in 0 findings that run (Collect #81)
    for slug in list_brand_slugs(args.brands_dir) if args.brand == "all" else [args.brand]:
        brand = load_brand(slug, args.brands_dir)
        terms = AF.terms_from_files(args.brands_dir, slug, store, include_competitors=True)
        added, lines = bring_in(store, brand, snaps, now, run_id, terms, _lane_ok, judge or (lambda: None), usage=usage, calls_left=allowance.setdefault(slug, [SJ.OBS_CALLS_PER_RUN]), days=args.days)
        total += added
        for line in lines:
            print(line)
        old_ones = aged_out(store, slug, snaps, now, args.days)
        if old_ones:
            kept = (store.read_extra(slug, "observatory_aged_out") or {}).get("items", [])
            have = {x.get("key") for x in kept}
            merged = (kept + [x for x in old_ones if x["key"] not in have])[-300:]
            store.write_extra(slug, "observatory_aged_out", {"note": "findings older than the bring-in window: recorded here with the reason, never silently dropped", "items": merged})
            print(f"{slug}: {len(old_ones)} finding(s) are older than the {args.days}-day window and were NOT judged; they are recorded in extras/observatory_aged_out.json with the reason (widen --days to bring them in)")
    store.save_usage(usage.usage)                                                          # spent is spent: judge calls counted against the month
    return 0
