"""FOLLOW-UP 52 (Harish, 2026-12-16): Collect works two ways and says so.

PRIMARY  = the proven collectors and fixed methods (browser, Apify actors, YouTube API, archive, web search): they run first, are saved first,
           and nothing the secondary does can reduce or replace what they found.
SECONDARY = the AI loop (the AI scout's angles, read by the same sources). It runs AFTER the primary result is on the disk, never stops the run,
           and every item it produces is labelled with its own method name.
This module only READS the saved data and prints the per-method result of ONE Collect run (what each way took in and kept, with the score
spread), and says in words why a way delivered little instead of leaving a quiet 0."""
import json
from pathlib import Path

PRIMARY, SECONDARY = "PRIMARY (collectors and fixed methods)", "SECONDARY (AI loop)"
KEEP_FROM = 30                                                                  # the fallback line when the Idea Bank's own setting cannot be read


def keep_from():
    """FOLLOW-UP 60 item 13 (KEEP_FROM): the line a score must reach to count as KEPT is the Idea Bank's own `min_relevance` (research.yaml > ideabank), the owner's control, not a number copied here
    (it was a fixed 30 while the bank's line is 50, so a way could show 'kept' items the bank would have refused). Falls back to KEEP_FROM when the setting cannot be read."""
    try:
        from . import ideabank as _ib
        return int(_ib.load_settings().min_relevance)
    except Exception:                                                               # noqa: BLE001 - a settings problem never stops the report
        return KEEP_FROM
BUCKETS = ((0, 10), (10, 20), (20, 30), (30, 40), (40, 60), (60, 101))


def way_of(method):
    """Which way an item came by, from its method label. AI-found items say 'AI' first (for example 'AI scout angle: ...')."""
    return SECONDARY if str(method or "").strip().lower().startswith("ai") else PRIMARY


def _items(data_dir, slug):
    try:
        bank = json.loads((Path(data_dir) / slug / "ideabank" / "items.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return list((bank.get("items") or {}).values())


def _score(item):
    try:
        return float(item.get("relevance") if item.get("relevance") is not None else item.get("score"))
    except (TypeError, ValueError):
        return None


def histogram(scores):
    cells = [f"{lo}-{hi - 1 if hi < 101 else 100}: {sum(1 for s in scores if lo <= s < hi)}" for lo, hi in BUCKETS]
    return ", ".join(cells)


RUN_BOUND = [False]                                                              # FOLLOW-UP 76 item 5: True once rollup() named the brands of this run: from then on an EMPTY brand list means NO brand is counted (never "all brands", which gave a false MISMATCH)
BRAND_ROWS, RUN_SLUGS = {}, []                                                   # FOLLOW-UP 74 item 5: way -> {brand: saved rows of this run}, and the brands the last rollup covered (kept apart from TRANSITIONS, whose shape other code compares)
TRANSITIONS = {}                                                                 # way -> {"rows": n, "below": n, "removed": n, "unscored": n}: measured by rollup() on the saved items of this run


def rollup(data_dir, slugs, since):
    """(lines, totals). `since` is the run's start time (ISO, UTC): an item counts as THIS run's when its added_at is not earlier."""
    from . import yield_ledger as _YLb
    _YLb.bind(data_dir)                                                                         # FOLLOW-UP 73 item 8: the per-route yield is recorded in this data folder
    lines, totals = [], {PRIMARY: [0, 0], SECONDARY: [0, 0]}
    TRANSITIONS.clear()
    BRAND_ROWS.clear()
    RUN_SLUGS[:] = [str(x) for x in slugs]
    RUN_BOUND[0] = True
    _line = keep_from()
    for slug in slugs:
        mine = [i for i in _items(data_dir, slug) if str(i.get("added_at") or "") >= since]
        by_way = {PRIMARY: [], SECONDARY: []}
        for it in mine:
            by_way[way_of(it.get("method"))].append(it)
        parts = []
        for way, rows in by_way.items():
            kept = [r for r in rows if r.get("state") != "removed" and (_score(r) or 0) >= _line]
            tr = TRANSITIONS.setdefault(way, {"rows": 0, "below": 0, "removed": 0, "unscored": 0})
            BRAND_ROWS.setdefault(way, {})[slug] = BRAND_ROWS.setdefault(way, {}).get(slug, 0) + len(rows)                    # FOLLOW-UP 74 item 5: rows per brand, so the source counter is compared brand by brand
            tr["rows"] += len(rows)                       # FOLLOW-UP 71 item 5: each transition is counted WHERE it happens (here, on the saved items), not assumed from taken minus kept
            tr["removed"] += sum(1 for r in rows if r.get("state") == "removed")
            tr["unscored"] += sum(1 for r in rows if r.get("state") != "removed" and _score(r) is None)
            tr["below"] += sum(1 for r in rows if r.get("state") != "removed" and _score(r) is not None and _score(r) < _line)
            totals[way][0] += len(rows)
            totals[way][1] += len(kept)
            names = {}
            for r in rows:
                key = " ".join(str(r.get("method") or "route not recorded").split()).split(" (found by:")[0][:70]
                names[key] = names.get(key, 0) + 1
            if way == PRIMARY:
                from . import yield_ledger as _YL
                for _k, _n in names.items():                                                  # FOLLOW-UP 58: what each route kept, remembered per brand for the rotation-by-yield order
                    _kn = sum(1 for r in kept if " ".join(str(r.get("method") or "route not recorded").split()).split(" (found by:")[0][:70] == _k)
                    _YL.record(f"route/{slug}/{_k}", asked=_n, kept=_kn, when=since)
            parts.append(f"{way}: {len(rows)} taken in, {len(kept)} kept" + (" [" + "; ".join(f"{k} {n}" for k, n in sorted(names.items(), key=lambda x: -x[1])[:4]) + "]" if rows else ""))
        scores = [s for s in (_score(i) for i in mine) if s is not None]
        lines.append(f"{slug}: " + " | ".join(parts) + (f" | score spread of the {len(scores)} scored: {histogram(scores)}" if scores else " | nothing scored this run"))
        if not by_way[PRIMARY]:
            lines.append(f"{slug}: PRIMARY THIN: no new item reached the Idea Bank from the collectors. Either every row they read was already in the catalogue (the Idea Bank skips known rows), or a source returned nothing (see the route lines above: no handles, no channel found, a login wall, or off-topic rows set aside).")
        elif not [r for r in by_way[PRIMARY] if (_score(r) or 0) >= _line]:
            lines.append(f"{slug}: PRIMARY TOOK IN {len(by_way[PRIMARY])} BUT KEPT 0: every one scored under {_line}; the score spread above shows whether the scorer was low across the board (a scorer problem: see the 'scoring second opinion' line) or the items were really off-topic.")
    p, s = totals[PRIMARY], totals[SECONDARY]
    head = (f"Collect by method: {PRIMARY}: {p[0]} taken in, {p[1]} kept; {SECONDARY}: {s[0]} taken in, {s[1]} kept; "
            f"the primary way's result was saved (committed) in its own step before the secondary loop started" )
    return [head] + lines, totals


def run_examples(data_dir, slugs, since, way, n=3):
    """FOLLOW-UP 64 item 2: titles of the best-scored kept items THIS run took in by one way (for the compare line)."""
    line = keep_from()
    rows = []
    for slug in slugs:
        for it in _items(data_dir, slug):
            if str(it.get("added_at") or "") >= since and way_of(it.get("method")) == way and it.get("state") != "removed" and (_score(it) or 0) >= line:
                rows.append((_score(it) or 0, f"{slug}: {it.get('title') or it.get('text') or it.get('url') or it.get('id')}"))
    return [r[1] for r in sorted(rows, key=lambda x: -x[0])[:n]]


def verdict(way, taken, kept, outcome):
    """FOLLOW-UP 58: one honest verdict per method, never blended: Failed (its step failed and it took nothing in), Partly (it ran but took in nothing, kept nothing, or its step did not finish), Passed."""
    out = str(outcome or "").lower()
    if out in ("failure", "cancelled", "skipped") and not taken:
        return f"{way.upper()}: Failed (step {out or 'unknown'}, nothing taken in)" if out != "skipped" else f"{way.upper()}: Not run (switched off for this run)"
    if not taken or not kept or out in ("failure", "cancelled"):
        return f"{way.upper()}: Partly ({taken} taken in, {kept} kept" + (f"; step {out}" if out in ("failure", "cancelled") else "") + ")"
    return f"{way.upper()}: Passed ({taken} taken in, {kept} kept)"


def zero_cause_lines(way, taken, kept, outcome, every_call, mine, data_dir=None, since=""):
    """FOLLOW-UP 67 (Collect #120: primary 1 taken / 0 kept, AI 0 / 0, Idea Bank +0): when a method took in nothing or kept nothing, the measured facts that can explain it are printed together under ONE heading, each with its number, so a zero is never bare. Only what the run measured is said; no cause is guessed."""
    extra = reconcile_lines(way, taken, kept, outcome, data_dir, since)                      # FOLLOW-UP 70 item 5: ALWAYS printed (a loss is named even when something was kept)
    if taken and kept:
        return extra
    from . import yield_ledger as YL
    refused = {}
    for c in mine:
        if not c.get("allowed"):
            refused[str(c.get("reason") or "no reason recorded")] = refused.get(str(c.get("reason") or "no reason recorded"), 0) + 1
    allowed = [c for c in mine if c.get("allowed")]
    state = YL._state()
    throttled = sorted(k for k, v in state.items() if v.get("throttled_in_a_row"))
    facts = [f"{len(mine)} Apify call(s) were logged for this way ({len(allowed)} allowed, {len(mine) - len(allowed)} refused" + (": " + ", ".join(f"{k} x {n}" for k, n in sorted(refused.items())) if refused else "") + ")",
             f"{sum(int(c.get('read') or 0) for c in allowed)} paid item(s) were read",
             f"{len(throttled)} source(s) are currently throttled by yield" + (": " + ", ".join(throttled[:8]) if throttled else ""),
             f"its workflow step ended '{outcome or 'not given'}'"]
    return extra + [f"  ZERO CAUSE ({way}: {taken} taken in, {kept} kept): " + "; ".join(facts) + ". If the calls and items are non-zero the sources answered and nothing new passed the Idea Bank (see PRIMARY THIN / KEPT 0 above); if they are zero, nothing was asked (throttle, switch or cap)."]


def _read_json(path):
    import json
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


_BROWSER_WORDS = ("browser", "scrapling", "session", "cookie", "login", "challenge", "chrome", "agent_browser")


def _browser_failures(data_dir, since):
    """FOLLOW-UP 72 item 5: failed reads of a browser, session or cookie route since the run started (the AI way's intake can look empty because the browser step before it failed)."""
    n = 0
    health = _read_json(Path(data_dir) / "_shared" / "collector_health.json").get("routes", {}) if data_dir else {}
    for key, entry in health.items():
        for h in (entry or {}).get("history", []):
            if str(h.get("at") or "") >= str(since or "") and not h.get("ok") and any(w in (key + " " + str(h.get("code") or "")).lower() for w in _BROWSER_WORDS):
                n += 1
    return n


def _lst(v):
    """FOLLOW-UP 76 item 5: a damaged container (a number, text, a mapping) is an empty list."""
    return v if isinstance(v, list) else []


def _num(v):
    """FOLLOW-UP 75 item 5: a counter that is not a number (a damaged file) counts as 0 and never stops the reconcile."""
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _at_or_after(at, since):
    """FOLLOW-UP 74 item 5: a stamp is this run's when it is not earlier than the run start, compared as TIMES (any ISO form, with or without Z or fractions), and as text only when one of them cannot be read."""
    from datetime import datetime, timezone

    def _t(v):
        try:
            d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
    a, b = _t(at), _t(since)
    return (a >= b) if (a is not None and b is not None) else (str(at or "") >= str(since or ""))


def _source_taken(way, data_dir, since, slugs=None):
    """FOLLOW-UP 73 item 5, corrected in 74: the number of ideas a way's intake STORED this run, from the intake's own counters, or None when it cannot be stated for the brands of THIS call.
    primary: `new` (the gate counts a stored-as-variation item in `new` AND in `ambiguous`: adding both counted it twice, a false MISMATCH whenever ambiguous > 0); AI: `added` (an ambiguous item is added too).
    Only the brands named in `slugs` count (a run of one brand is not compared with another brand's counter), a counter older than the run is ignored, and a brand that has saved rows but NO counter of this run makes
    the whole figure NOT MEASURED (a partial sum against all rows would be a false MISMATCH)."""
    if not data_dir:
        return None
    name, key = ("intake_gate_last.json", "new") if way == PRIMARY else ("secondary_intake_last.json", "added")
    doc = _read_json(Path(data_dir) / "_shared" / name)
    doc = doc if isinstance(doc, dict) else {}
    names = [str(x) for x in (slugs if slugs is not None else (RUN_SLUGS if RUN_BOUND[0] else sorted(doc)))] if (slugs is not None or RUN_BOUND[0]) else sorted(doc)
    rows_by = BRAND_ROWS.get(way, {})
    total, seen = 0, 0
    for slug in names:
        e = doc.get(slug)
        if isinstance(e, dict) and _at_or_after(e.get("at"), since) and isinstance(e.get("counts"), dict):
            seen += 1
            total += _num(e["counts"].get(key))                                                  # FOLLOW-UP 76 item 5: a damaged counter is 0, never a crash
        elif rows_by.get(slug, 0) > 0:
            return None                                                                         # rows exist for this brand and its own counter is missing or older than the run: not comparable
    return total if seen else None


def reconcile_lines(way, taken, kept, outcome, data_dir, since):
    """FOLLOW-UP 70 item 5 (Collect #120: primary 1 taken / 0 kept, AI 0/0, Idea Bank +0, a green run): read -> known or duplicate -> the brand's own -> over the max-new cap -> taken in -> below the keep line -> kept, with the counts adding up and every loss
    NAMED: known/reused rows, duplicate rejection (exact, near, same picture, same mechanism), own-brand rejection, the max-new-per-run limit, score rejection, an empty source, and failed reads of the browser, cookie or any source (the collector health ledger). The AI way
    is reported by its INTAKE and quality (what reached the Idea Bank and what the keep line took out), apart from whether the scout step itself succeeded."""
    out = []
    keep_line = keep_from()
    tr = TRANSITIONS.get(way)
    measured = tr is not None
    # FOLLOW-UP 72 item 5: every transition is COUNTED where it happens (rollup() on the saved items); nothing is derived as 'taken minus kept' and nothing is clamped. When rollup did not run the figures are NOT MEASURED and say so.
    below = int(tr["below"]) if measured else None
    removed_n = int(tr["removed"]) if measured else None
    unscored_n = int(tr["unscored"]) if measured else None
    rows_n = int(tr["rows"]) if measured else None
    src = _source_taken(way, data_dir, since)                                                       # FOLLOW-UP 73 item 5: taken counted AT ITS SOURCE (the duplicate gate's own counters of what it stored), independent of the saved rows and of the step's number
    remainder = (int(src) - rows_n) if (measured and src is not None) else None                    # what the gate says it stored against the saved rows found for this run: two independent counts, so a difference is a real loss; never taken-against-taken
    step_vs_src = None if src is None else int(taken) - int(src)
    _fmt = lambda v: "NOT MEASURED" if v is None else str(v)                                       # noqa: E731
    _rem = ("NOT MEASURED (" + ("the saved items were not counted in this call" if not measured else "the intake counters of this run were not recorded") + ")" if remainder is None else (f"{remainder} (the intake stored {src} at its source against {rows_n} saved row(s) found for this run)" + ("" if remainder == 0 else " !! MISMATCH: stored rows and the intake's own count differ")))
    if step_vs_src:
        _rem += f"; the step reported {taken} taken in but the intake stored {src} at its source (difference {step_vs_src}) !! MISMATCH"
    if way == PRIMARY and data_dir:
        gate = _read_json(Path(data_dir) / "_shared" / "intake_gate_last.json")
        tot = {}
        brands = 0
        gate = gate if isinstance(gate, dict) else {}
        for slug, entry in sorted(gate.items()):
            if RUN_BOUND[0] and str(slug) not in {str(x) for x in RUN_SLUGS}:                          # FOLLOW-UP 75 item 5: a run of some brands is not totalled with the counters other brands left in the same file
                continue
            if isinstance(entry, dict) and _at_or_after(entry.get("at"), since) and isinstance(entry.get("counts"), dict):          # FOLLOW-UP 75 item 5: compared as TIMES, like the source count (text comparison broke on a stamp with fractions or an offset)
                brands += 1
                for k, v in entry["counts"].items():
                    tot[k] = tot.get(k, 0) + _num(v)
        if brands:
            dup = sum(tot.get(k, 0) for k in ("known_id", "canonical_url", "exact_text", "near", "media", "mechanism"))
            named = dup + tot.get("own", 0) + tot.get("queued", 0) + tot.get("new", 0)
            gap = tot.get("read", 0) + tot.get("carried", 0) - named                                  # printed as it is, negative or not: no clamp
            out.append(f"  RECONCILE ({way}, {brands} brand(s)): read {tot.get('read', 0)} (+{tot.get('carried', 0)} carried in) -> already known or duplicate {dup} (known id {tot.get('known_id', 0)}, canonical address {tot.get('canonical_url', 0)}, exact text {tot.get('exact_text', 0)}, "
                       f"near {tot.get('near', 0)}, same picture {tot.get('media', 0)}, same mechanism {tot.get('mechanism', 0)}) -> the brand's own {tot.get('own', 0)} -> over the max-new-per-run limit {tot.get('queued', 0)} (carried to the next run) -> genuinely new {tot.get('new', 0)} "
                       f"({tot.get('ambiguous', 0)} of them stored-labelled as a variation) -> taken in {taken} -> scored below the keep line ({keep_line:g}) {_fmt(below)} -> removed {_fmt(removed_n)} -> not scored {_fmt(unscored_n)} -> kept {kept}; taken-in check: {_rem}" + f"; gate: read + carried minus every named layer = {gap}" + ("" if gap == 0 else (" (the gate counted more rows into its layers than it read: a row was counted by two layers)" if gap < 0 else " (rows the gate read that no named layer took: unexplained, not lost by this line's arithmetic)")))
        else:
            out.append(f"  RECONCILE ({way}): no brand's intake counters were recorded for this run (the Idea Bank step did not reach the duplicate gate), so the loss BEFORE the Idea Bank cannot be split: taken in {taken} -> below the keep line {_fmt(below)} -> removed {_fmt(removed_n)} -> not scored {_fmt(unscored_n)} -> kept {kept}; taken-in check: {_rem}")
    elif way == SECONDARY:
        _sec = _read_json(Path(data_dir) / "_shared" / "secondary_intake_last.json") if data_dir else {}
        _stot, _sb, _refs = {}, 0, 0
        _sec = _sec if isinstance(_sec, dict) else {}
        for _slug, _e in sorted(_sec.items()):
            if RUN_BOUND[0] and str(_slug) not in {str(x) for x in RUN_SLUGS}:
                continue
            if isinstance(_e, dict) and _at_or_after(_e.get("at"), since) and isinstance(_e.get("counts"), dict):
                _sb += 1
                _refs += _num(_e.get("refs"))
                for _k, _v in _e["counts"].items():
                    _stot[_k] = _stot.get(_k, 0) + _num(_v)
        if _sb:
            _insp = _read_json(Path(data_dir) / "_shared" / "inspiration.json") if data_dir else {}
            _items_i = [i for i in _lst(_insp.get("items") if isinstance(_insp, dict) else None) if isinstance(i, dict)]
            _since = str(since or "")
            _await_all = [i for i in _items_i if not i.get("marketing")]
            _await = sum(1 for i in _await_all if _at_or_after(i.get("found_at"), _since))          # FOLLOW-UP 76 item 5: dates compared as times             # FOLLOW-UP 73 item 5: only the items found THIS run explain this run's intake; older ones are named apart, never added in
            _await_old = len(_await_all) - _await
            _pend = len([q for q in (_insp.get("pending") or []) if isinstance(q, dict)]) if isinstance(_insp, dict) and isinstance(_insp.get("pending"), list) else 0          # FOLLOW-UP 75 item 5: only real entries are 'pending' (a damaged list is 0, not a crash)
            _aside = [a for a in _lst(_insp.get("set_aside") if isinstance(_insp, dict) else None) if isinstance(a, dict) and str(a.get("reason") or "").startswith(("not judged", "cut:"))]
            _never = sum(1 for a in _aside if _at_or_after(a.get("at") or a.get("found_at"), _since))
            _never_old = len(_aside) - _never
            _bf = _browser_failures(data_dir, since)
            out.append(f"  AI CAUSES ({way}, {_sb} brand(s), apart from the primary way): {_refs} reference(s) read -> already in the bank {_stot.get('already', 0)} -> not adapted for the brand {_stot.get('not_adapted', 0)} -> resonance below the line {_stot.get('below_resonance', 0)} "
                       f"-> same mechanism and angle {_stot.get('same_mechanism', 0)} -> reference reuse capped {_stot.get('reuse_capped', 0)} -> over the max-new-per-run limit {_stot.get('max_new_cut', 0)} (not examined) -> stored-labelled as a variation {_stot.get('ambiguous', 0)} "
                       f"-> genuinely new stored {_stot.get('added', 0)}; BEFORE the intake: browser, session or cookie failures this run {_bf}; the inspiration list's cap and time reserve left {_await} item(s) found this run awaiting judgment (+{_await_old} older), {_pend} kept on mechanism but cut by the clock (carried from earlier runs too), {_never} set aside this run as never judged or cut for size (+{_never_old} older)"
                       + (f"; EMPTY SOURCE: no reference was read for {_sb} brand(s)" if not _refs else ""))
        else:
            out.append(f"  AI CAUSES ({way}): no AI intake counters were recorded for this run (the scout step did not reach the intake), so the causes cannot be split from the primary way")
        out.append(f"  RECONCILE ({way}, AI intake and quality, apart from the scout step): the scout step ended '{outcome or 'not given'}' (that says the step ran, NOT that ideas arrived); intake: {taken} idea(s) reached the Idea Bank; {_fmt(below)} scored below the keep line ({keep_line:g}); {kept} kept")
    if way != PRIMARY:
        return out                                                                                 # FOLLOW-UP 72 item 5: the collector health ledger is one run-wide fact: printed once (with the primary way), the AI way's causes line carries only its browser/cookie count
    health = _read_json(Path(data_dir) / "_shared" / "collector_health.json").get("routes", {}) if data_dir else {}
    failed, empty, browser = {}, 0, 0
    for key, entry in health.items():
        for h in (entry or {}).get("history", []):                                                  # FOLLOW-UP 71 item 5: EVERY entry since this run started (it was only the last 5 per route: a route read many times hid its earlier failures)
            if str(h.get("at") or "") < str(since or ""):
                continue
            if not h.get("ok"):
                code = str(h.get("code") or "unclassified")
                failed[code] = failed.get(code, 0) + 1
                if any(w in (key + " " + code).lower() for w in _BROWSER_WORDS):
                    browser += 1
            elif int(h.get("items") or 0) == 0:
                empty += 1
    if failed or empty:
        out.append(f"  SOURCE FAILURES ({way}, this run, from the collector health ledger): {sum(failed.values())} failed read(s)" + (" (" + ", ".join(f"{k} x {n}" for k, n in sorted(failed.items())) + ")" if failed else "") + f", of which {browser} browser, session or cookie failure(s); {empty} read(s) that worked but returned an EMPTY source")
    return out


def actor_yield(data_dir, since):
    """FOLLOW-UP 71 item 8: {(way, actor): {"taken": n, "judged": n, "kept": n}} MEASURED on the saved items of this run that carry their source actor (stamped at intake). judged = scored; kept = scored at or above the keep line and not removed."""
    line = keep_from()
    out = {}
    base = Path(data_dir)
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if d.name.startswith("_") or not d.is_dir():
            continue
        for it in _items(data_dir, d.name):
            actor = str(it.get("source_actor") or "")
            if not actor or str(it.get("added_at") or "") < str(since or ""):
                continue
            row = out.setdefault((way_of(it.get("method")), actor), {"taken": 0, "judged": 0, "kept": 0})
            row["taken"] += 1
            s = _score(it)
            if s is not None:
                row["judged"] += 1
            if it.get("state") != "removed" and (s or 0) >= line:
                row["kept"] += 1
    return out


def method_accounting(data_dir, totals, since, env=None):
    """FOLLOW-UP 58 (Collect split order): per method, side by side and never blended: verdict, taken in, kept, paid Apify items and estimated dollars from this run's route table, cost per kept idea, and the cost ceiling
    check (owner setting cost_per_kept_ceiling_usd in apify_gateway.yaml: a method over it is said so, the other is not drained). Also writes each method's result into the yield ledger (rotation by yield)."""
    import os
    from . import apify_gateway as GW, route_ladder as RL, yield_ledger as YL
    env = os.environ if env is None else env
    YL.bind(data_dir)                                                                          # FOLLOW-UP 73 item 8: the ledger is written in THIS data folder, not a hard-coded one
    cfg = GW.load_config()
    ceiling = float(cfg.get("cost_per_kept_ceiling_usd", 1.0))
    RL.load_provenance(data_dir)
    measured = actor_yield(data_dir, since)
    every_call = RL.calls_since(data_dir, since)
    calls = [c for c in every_call if c.get("allowed")]
    paid = {PRIMARY: [c for c in calls if c["feature"] in ("collect",)], SECONDARY: [c for c in calls if c["feature"] in ("inspiration",)]}
    out = []
    for way, outcome in ((PRIMARY, env.get("PRIMARY_OUTCOME", "")), (SECONDARY, env.get("SECONDARY_OUTCOME", ""))):
        taken, kept = totals[way]
        items = sum(int(c.get("read") or 0) for c in paid[way])
        usd = sum(float(c.get("usd") or 0) for c in paid[way])
        per = (usd / kept) if kept else None
        YL.record(f"method/{way}", asked=max(taken, kept, items), kept=kept, spent_items=items, when=since)           # FOLLOW-UP 72 item 8: a method that PAID for items and took in none is a whole-method zero and is recorded as one (asked = what it read), never as an empty run
        over = (f"; OVER the owner's ceiling of ${ceiling:.2f} per kept idea (apify_gateway.yaml cost_per_kept_ceiling_usd): this method is asked for fewer paid items next run, the other method keeps its own reserve" if per is not None and per > ceiling else "")
        total_read = sum(int(c.get("read") or 0) for c in paid[way])
        no_evidence = (taken == 0 and kept == 0)                                          # FOLLOW-UP 67: a method that took in NOTHING says nothing about any one source: recording 0 kept against every actor made them all look dead, and the throttle then starved them (Collect #120)
        if no_evidence and paid[way]:
            out.append(f"  yield ledger: NOT recorded for the {len({c['actor'] for c in paid[way]})} paid source(s) of {way}: the method took in 0, so a 0 is not evidence against any one source (it would only teach the throttle to starve them)")
        have_measured = any(w == way for (w, _a) in measured)
        for actor in sorted({c["actor"] for c in paid[way]} if not no_evidence else ()):                              # each paid source: its OWN reads, taken, judged, kept (measured on items that carry the actor); only without any measured item is the method's kept apportioned, and the line says so
            got = sum(int(c.get("read") or 0) for c in paid[way] if c["actor"] == actor)
            usd_a = sum(float(c.get("usd") or 0) for c in paid[way] if c["actor"] == actor)
            m = measured.get((way, actor), {"taken": 0, "judged": 0, "kept": 0})
            attributable = any(v == actor for v in RL.PROV.values())                                      # FOLLOW-UP 72 item 8: this actor's items CAN carry their source: the saved map holds at least one of its items
            if have_measured and not attributable and not m["taken"] and got:
                out.append(f"  actor yield (NOT recorded): {actor}: read {got}, but no item in the saved provenance map names it, so a 0 here would be a false MEASURED zero (the map was not saved, or none of its rows reached the Idea Bank): the throttle is not taught from this run")
            elif have_measured:
                YL.record(f"{paid[way][0]['feature']}/{actor}", asked=got, kept=m["kept"], new=m["taken"], spent_items=got, when=since)
                out.append(f"  actor yield (MEASURED on its own items): {actor}: read {got}, taken in {m['taken']}, judged {m['judged']}, kept {m['kept']}, about ${usd_a:.3f}" + ("; ZERO TAKEN: this actor's reads gave nothing the Idea Bank took in (recorded as a measured 0 for the rotation)" if got and not m["taken"] else ""))
            elif total_read:
                out.append(f"  actor yield (APPORTIONED, NOT measured, NOT recorded in the yield ledger: no saved item of {way} carries its source actor yet): {actor}: read {got}, a kept share of about {int(round(kept * got / total_read))}; an apportioned number is a guess, so it never teaches the throttle")          # FOLLOW-UP 73 item 8
        out.append(verdict(way, taken, kept, outcome))
        out += zero_cause_lines(way, taken, kept, outcome, every_call, [c for c in every_call if c.get("feature") == ("collect" if way == PRIMARY else "inspiration")], data_dir=data_dir, since=since)
        out.append(RL.intake_line(way, items, taken, kept)[0])                              # FOLLOW-UP 59: identity 2 (read = kept + rejected + already known) printed per method
        _real_n = sum(1 for c in paid[way] if c.get("usd_real"))
        _sync_n = sum(1 for c in paid[way] if "synchronous read" in str(c.get("cost_basis") or ""))
        _fail_n = sum(1 for c in paid[way] if "FAILED" in str(c.get("cost_basis") or ""))          # FOLLOW-UP 76 item 8: the failed-read note is PRINTED in the run summary, not only saved
        out.append(f"  {way}: {items} paid Apify item(s), about ${usd:.3f} ({_real_n} of {len(paid[way])} read(s) priced by Apify's own reported run cost, the rest estimated at the listed price" + (f"; {_fail_n} read(s) FAILED: what Apify charged for them is not fully known (kept as 'at least' or the start fee only, never as zero)" if _fail_n else "") + (f"; {_sync_n} of those were synchronous reads, which return no run record, so Apify's own cost for them is never seen" if _sync_n else "") + ")" + (f", ${per:.3f} per kept idea" if per is not None else ", no kept idea to divide by") + over)
    reasons = {}
    for c in calls:
        reasons[c.get("reason")] = reasons.get(c.get("reason"), 0) + int(c.get("read") or 0)
    out.append("  Apify reads by reason this run: " + (", ".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])) if reasons else "none (the cookie, free and browser routes answered)"))
    out += GW.step_reconcile_lines(data_dir, since)                                        # FOLLOW-UP 73 item 9: the per-step cap account of the whole run, read from what each process persisted
    _fb = [x for x in GW.steps_since(data_dir, since) if x[1] == "FALLBACK"]
    if _fb:
        out.append(f"  RESULT PARTLY: {len(_fb)} gateway decision(s) of this run were made on the FALLBACK cap (no key could be read), so the run cannot be called Passed")
    out += optional_step_lines(env.get("OPTIONAL_STEPS", ""))
    return out


def optional_step_lines(text):
    """FOLLOW-UP 65 item 3c (Collect #120: the Reddit step FAILED with exit 1 and the run still said Success): `text` is 'Step name=outcome;Step name=outcome' from the workflow (steps that continue on error). A failed or cancelled one is printed as
    OPTIONAL STEP FAILED with a ::warning, and the run counts as PARTLY, never Passed. Nothing is hidden when all of them ran: one line lists their outcomes."""
    rows = [tuple(x.strip() for x in part.split("=", 1)) for part in str(text or "").split(";") if "=" in part]
    if not rows:
        return []
    bad = [(n, o) for n, o in rows if o.lower() in ("failure", "cancelled")]
    out = ["optional steps: " + ", ".join(f"{n} {o or 'unknown'}" for n, o in rows)]
    for n, o in bad:
        out.append(f"  OPTIONAL STEP FAILED: {n} ({o}): the run is still green because this step is allowed to fail, so this Collect counts as PARTLY and never as Passed; the reason is in that step's own section above")
        out.append(f"::warning title=Optional step failed::{n} ended with {o}: this run is PARTLY, not Passed")
    if bad:
        out.append(f"  RESULT PARTLY: {len(bad)} optional step(s) failed: " + ", ".join(n for n, _o in bad))
    return out


def inspiration_line(data_dir, since):
    """What the secondary loop (the Inspiration step) produced in this run, read from its saved record."""
    try:
        rec = json.loads((Path(data_dir) / "_shared" / "inspiration.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"{SECONDARY}: no Inspiration record was saved by this run (the loop did not run or could not save)"
    fresh = str(rec.get("updated_at") or "") >= since
    return (f"{SECONDARY}: the AI scout and Inspiration step {'saved a record in this run' if fresh else 'did NOT save a new record in this run (its record is from ' + str(rec.get('updated_at') or 'unknown') + ')'}: "
            f"{len(rec.get('items') or [])} proposal(s) in the list, {rec.get('judged_this_run', 0)} judged this run, {len(rec.get('set_aside') or [])} set aside")


def apify_cap_line(usage, month, cap=None, today=""):
    """FOLLOW-UP 53 (Voice #99, Acceptance #54): when the month's shared Apify allowance is used up, SAY it loudly in the Collect summary, so a thin result or a skipped route reads as 'cap reached', never as a quiet failure. Credits reset monthly; keys stay."""
    from . import apify_budget as AB
    src = "configured"
    if cap is None and today:                                                                # FOLLOW-UP 64 item 5: the summary line follows the LIVE cap (no key count or dollar total is assumed)
        from . import apify_gateway as GW
        cap, src = GW.effective_cap(AB.shared_items(), usage, month, today)
    cap = cap or AB.shared_items()
    used = (usage.get("months", {}).get(month, {}) or {}).get("apify_items", 0)
    if cap is not None and src == "configured" and today:
        return (f"APIFY CAP (FALLBACK, PARTLY: no key could be read, so this is the configured number, not the live one): {used:g} of {cap} items used in {month}" + (" and the CONFIGURED cap is reached; check the keys before believing Apify is paused" if used >= cap else f" ({cap - used:g} left)"))
    if used >= cap:
        return f"APIFY CAP REACHED: {used:g} of {cap} items used in {month} (shared by Collect and Voice); Apify routes are paused until the month resets, so Apify-only sources (Reddit, X, LinkedIn reads) are expected to be thin or skipped; the browser, API and archive routes carry on"
    return f"Apify allowance {month}: {used:g} of {cap} items used ({cap - used:g} left)"


def apify_gateway_lines(usage, month, today, cap=None, serving=None, readings=None):
    """FOLLOW-UP 54: the gateway's account printed with the cap line: month to date by feature against its reserve, the surplus left, and one line per key (account, lapse date, items served)."""
    from . import apify_gateway as GW, apify_budget as AB, config_audit as _CA
    cfg = GW.load_config()
    total = cap or GW.effective_cap(AB.shared_items(), usage, month, today, cfg)[0]                  # FOLLOW-UP 65 item 2: the LIVE cap when the keys can be read (the pacing numbers follow it), else the fallback
    return (GW.report_lines(usage, month, today, cfg, total) + GW.key_lines(cfg, today, serving, readings) + GW.cap_proof_lines(cfg, usage, month, today)
            + [GW.fallback_label_line(cfg, GW.live_total(cfg, usage, month, today) if cfg.get("enabled", True) else None)]
            + [GW.pool_reconcile_line()] + GW.step_reconcile_lines()
            + GW.live_lines(cfg, today, GW.live_readings(cfg)) + AB.pacing_lines() + _CA.effective_lines(cfg))                  # FOLLOW-UP 61 item 8: live per-key balance and cycle end, every Collect
