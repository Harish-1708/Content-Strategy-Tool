"""One sync run: fetch -> normalise -> completeness gate -> diff -> save.

A run that fails the gate never replaces the last good catalogue and never touches
the product registry, so a truncated feed cannot cause false removals.

Storage is deliberately frugal. A snapshot is kept only when real content changed;
a stock-only move updates latest.json; a run that finds nothing new writes only
last_checked.json (a few bytes). That keeps a daily schedule from bloating the repo.
"""
import collections
import uuid
from . import catalogue_archive as archive_mod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import diff as diff_mod
from .export import write_exports
from .gate import GateResult, check_completeness
from .normalize import catalogue_fingerprint, normalize_all
from . import contract
from .shopify_fetch import FetchError, fetch_products

SCHEMA_VERSION = 1
STALE_AFTER_HOURS = 48


class BaselineError(Exception):
    pass


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@dataclass
class SyncResult:
    brand: str
    state: str                      # ok | warn | blocked | needs_baseline
    gate: GateResult
    count: int
    events: list = field(default_factory=list)
    snapshot_path: str = None       # None when nothing new needed a snapshot
    pending_removals: list = field(default_factory=list)
    readiness: dict = field(default_factory=dict)
    needs_facts: list = field(default_factory=list)
    needs_facts_missing: dict = field(default_factory=dict)       # FOLLOW-UP 54: title -> the required facts that product lacks
    unknown_manual_handles: list = field(default_factory=list)
    fact_conflicts: list = field(default_factory=list)
    wrote: list = field(default_factory=list)       # what changed on disk this run
    archive: dict = field(default_factory=dict)     # FOLLOW-UP 58: archived / restored / refreshed product ids this sync
    auto_archived: list = field(default_factory=list)   # ANSWERS I8: products archived automatically this sync because the store no longer shows them (owner rule, 29 Dec 2026)


def _readiness_summary(records):
    counts = collections.Counter(r["readiness"]["state"] for r in records.values())
    needs = sorted(r["title"] for r in records.values()
                   if r["readiness"]["state"] == "needs_facts")
    return dict(counts), needs


def _blocked(brand, gate, now, store, meta, count):
    last = store.load_last_checked(brand.slug)
    store.log_failed(brand.slug, {
        "at": now, "count": count, "status": gate.status,
        "after_run": last["run_id"] if last else None,
        "reasons": gate.reasons, "source": {k: v for k, v in meta.items() if k != "fetched_at"}})
    return SyncResult(brand=brand.slug, state="blocked", gate=gate, count=count)


def _make_snapshot(brand, now, meta, gate_status, reasons, records):
    return {"schema_version": SCHEMA_VERSION, "brand": brand.slug, "fetched_at": now,
            "source": meta, "count": len(records),
            "gate": {"status": gate_status, "reasons": reasons}, "products": records}


def _record_check(store, slug, run_at, count, gate_status):
    """Mark a good run. The unique run_id lets a later failure say which good run it followed,
    even if two runs share the same second."""
    store.save_last_checked(slug, {"run_at": run_at, "run_id": uuid.uuid4().hex[:12],
                                   "count": count, "gate_status": gate_status})


def _stable_syncs(store, slug, count):
    """How many of the most recent syncs, counting back without a gap, came back with exactly `count` products (the failed ones are recorded in failed_runs.jsonl): a count that stays put is a settled count."""
    n = 0
    try:
        rows = [r for r in store.read_failed(slug) if r.get("status") != "baseline_reset"]
    except Exception:                                                                                                        # noqa: BLE001 - no record: nothing is stable yet
        return 0
    for row in reversed(rows):
        if row.get("count") == count:
            n += 1
        else:
            break
    return n


def run_sync(brand, store, *, raw_products=None, fetch_meta=None, fetcher=None,
             sitemap_handles=None, now=None, health=None):
    """Run one sync for `brand`. Supply raw_products (e.g. from a saved file) or let it fetch."""
    now = now or utc_now()
    if raw_products is None:
        try:
            fetched = (fetcher or fetch_products)(brand.domain)
        except FetchError as exc:
            if health is not None:
                err = contract.classify_exception(exc)
                health.observe("shopify_catalogue", "public_json", ok=False, code=err["code"], message=err["message"], now=now)
            gate = GateResult(status="fail", count=0, reasons=[
                {"level": "fail", "code": "fetch_error", "message": str(exc)}])
            return _blocked(brand, gate, now, store, {"source": "live"}, 0)
        raw_products, fetch_meta = fetched.products, fetched.meta()
        if health is not None:
            health.observe("shopify_catalogue", "public_json", ok=True, items=len(raw_products), now=now)
    meta = fetch_meta or {"source": "file", "terminal_empty_page": None}

    records, problems = normalize_all(raw_products, brand)
    latest = store.load_latest(brand.slug)
    baseline = store.load_baseline(brand.slug)
    prev_handles = {r["handle"] for r in (latest["products"].values() if latest else [])}
    gate = check_completeness(
        len(records), meta, cfg=brand.gate,
        reference_count=latest["count"] if latest else None,
        baseline_count=baseline["count"] if baseline else None,
        feed_handles=[r["handle"] for r in records.values()],
        sitemap_handles=sitemap_handles, problems=problems,
        removed_handles=sorted(prev_handles - {r["handle"] for r in records.values()}), stable_syncs=_stable_syncs(store, brand.slug, len(records)))

    if gate.status == "fail":
        return _blocked(brand, gate, now, store, meta, len(records))

    readiness, needs = _readiness_summary(records)
    handles = {r["handle"] for r in records.values()}
    unknown = sorted(h for h in brand.manual_facts if h not in handles)
    conflicts = [{"product": r["title"], **c} for r in records.values()
                 for c in r["fact_conflicts"]]
    common = dict(brand=brand.slug, count=len(records), readiness=readiness, needs_facts=needs,
                  needs_facts_missing={r["title"]: list(r["readiness"].get("missing_required") or []) for r in records.values() if r["readiness"]["state"] == "needs_facts"},
                  unknown_manual_handles=unknown, fact_conflicts=conflicts)
    snapshot = _make_snapshot(brand, now, meta, gate.status, gate.reasons, records)

    if gate.status == "unbaselined":
        wrote = []
        pending = store.load_pending(brand.slug)
        same = None
        if pending:
            old = store.load_snapshot(pending["snapshot"])
            if old and (catalogue_fingerprint(old["products"], False)
                        == catalogue_fingerprint(records, False)):
                same = pending["snapshot"]
        if same:
            path = same                                     # nothing new to keep
        else:
            path = str(store.save_snapshot(brand.slug, snapshot))
            store.save_pending(brand.slug, {"snapshot": path, "count": len(records),
                                            "created_at": now})
            wrote = ["snapshot", "pending"]
            gone = store.prune_snapshots(brand.slug, now)                                 # the first-save path prunes too (Follow-up 13 item 19): a catalogue waiting for its baseline can change again and again, and each change adds a file; pending.json's own snapshot is never removed
            if gone:
                wrote.append(f"pruned {len(gone)} old snapshot(s)")
        return SyncResult(state="needs_baseline", gate=gate, snapshot_path=path,
                          wrote=wrote, **common)

    prev = latest["products"] if latest else {}
    events, registry = diff_mod.diff_snapshots(
        prev, records, store.load_registry(brand.slug), now, initial=False)
    auto = auto_archive(registry, now) if auto_archive_on() else []                      # ANSWERS I8: only a complete, accepted fetch reaches this line, so a failed fetch can never archive anything
    wrote = []
    path = None
    content_changed = catalogue_fingerprint(prev, False) != catalogue_fingerprint(records, False)
    stock_changed = catalogue_fingerprint(prev, True) != catalogue_fingerprint(records, True)
    if content_changed:
        path = str(store.save_snapshot(brand.slug, snapshot))
        wrote.append("snapshot")
        gone = store.prune_snapshots(brand.slug, now)                                     # thin the old ones (never one that pending or baseline names)
        if gone:
            wrote.append(f"pruned {len(gone)} old snapshot(s)")
    if content_changed or stock_changed:
        store.promote_latest(brand.slug, snapshot)
        wrote.append("latest")
    elif latest and (latest.get("gate") or {}).get("status") == "warn" and (latest.get("gate") or {}) != snapshot["gate"]:
        store.promote_latest(brand.slug, {**latest, "gate": snapshot["gate"], "gate_checked_at": now})          # ANSWERS K10 (DeFi, 30 Dec: latest.json still said "Product count fell from 17 to 15" two clean syncs later): a stored WARNING is replaced by today's gate; the products stay as they were
        wrote.append("latest (gate refreshed)")
    if gate.accepted_drop:                                  # the store really has fewer products: the baseline follows it, on the record, with nobody having to confirm anything
        store.save_baseline(brand.slug, {"count": len(records), "confirmed_by": "automatic (the fetch was complete and the store's own data agrees)", "confirmed_at": now,
                                         "snapshot": path or (latest or {}).get("snapshot", ""), "previous_count": baseline["count"] if baseline else None})
        wrote.append("baseline")
    arch = archive_mod.update(store, brand.slug, prev, records, now, registry)                       # FOLLOW-UP 58: a product that left the feed is archived (never deleted); one that came back is restored
    if arch["archived"] or arch["restored"]:
        wrote.append(f"archive: {len(arch['archived'])} archived, {len(arch['restored'])} restored")
    if store.save_registry(brand.slug, registry):
        wrote.append("registry")
    if store.append_changes(brand.slug, now, events):
        wrote.append("changes")
    wrote.extend(f"export:{name}" for name in write_exports(store, brand.slug, records))
    _record_check(store, brand.slug, now, len(records), gate.status)
    return SyncResult(
        state="warn" if gate.status == "warn" else "ok", gate=gate, events=events,
        snapshot_path=path, pending_removals=diff_mod.pending_removals(registry),
        wrote=wrote, archive=arch, auto_archived=auto, **common)


AUTO_ARCHIVE_ENV = "CATALOGUE_AUTO_ARCHIVE"                                                  # ANSWERS I8: the owner's switch, ON unless set to off/false
AUTO_ARCHIVE_BY = "automatic: no longer shown in the store's feed (owner rule 29 Dec 2026: archive automatically, restore when it is shown again, never delete)"


def auto_archive_on():
    import os
    return os.environ.get(AUTO_ARCHIVE_ENV, "on").strip().lower() not in ("0", "off", "false", "no")


def auto_archive(registry, now):
    """ANSWERS I8 (owner decision, 29 Dec 2026, on Dino Navy: "Yes"): a product the store no longer shows is archived automatically, with no person's confirmation awaited; it is restored automatically the
    moment the store shows it again (diff_snapshots does that for every removed product), and it is never deleted. Changes the registry in place; returns [{product_id, title}] for what it archived now."""
    done = []
    for pid, entry in sorted((registry or {}).items()):
        if entry.get("presence") != "suspected_removed":
            continue
        entry["presence"] = "confirmed_removed"
        entry["confirmed_removed_at"] = now
        entry["confirmed_by"] = AUTO_ARCHIVE_BY
        done.append({"product_id": pid, "title": entry.get("title", "")})
    return done


def confirm_baseline(slug, store, confirmed_count, confirmed_by, now=None):
    """A person confirms the product count of the pending snapshot. Starts the baseline."""
    now = now or utc_now()
    if store.load_baseline(slug):
        raise BaselineError("A baseline is already confirmed. Reset it first, on purpose.")
    pending = store.load_pending(slug)
    if not pending:
        raise BaselineError("Nothing is waiting for confirmation. Run a sync first.")
    snapshot = store.load_snapshot(pending["snapshot"])
    if snapshot["count"] != int(confirmed_count):
        raise BaselineError(
            f"You confirmed {confirmed_count} products but the snapshot holds "
            f"{snapshot['count']}. Nothing was saved.")
    if not confirmed_by:
        raise BaselineError("Say who is confirming the baseline.")
    registry = store.load_registry(slug)
    prev = (store.load_latest(slug) or {}).get("products", {})
    events, registry = diff_mod.diff_snapshots(
        prev, snapshot["products"], registry, now, initial=not registry)
    store.save_registry(slug, registry)
    store.promote_latest(slug, snapshot)
    store.append_changes(slug, now, events)
    write_exports(store, slug, snapshot["products"])
    _record_check(store, slug, snapshot["fetched_at"], snapshot["count"], "pass")
    baseline = {"count": snapshot["count"], "confirmed_by": confirmed_by,
                "confirmed_at": now, "snapshot": pending["snapshot"]}
    store.save_baseline(slug, baseline)
    store.clear_pending(slug)
    return baseline, events


def reset_baseline(slug, store, by, now=None):
    """Deliberately retire the baseline. The next clean sync must be confirmed again."""
    now = now or utc_now()
    baseline = store.load_baseline(slug)
    if not baseline:
        raise BaselineError("There is no baseline to reset.")
    if not by:
        raise BaselineError("Say who is resetting the baseline.")
    store.log_failed(slug, {"at": now, "status": "baseline_reset", "by": by,
                            "previous_count": baseline["count"]})
    store.clear_baseline(slug)
    return baseline


def confirm_removed(slug, store, product_id, by, now=None):
    now = now or utc_now()
    if not by:
        raise ValueError("Say who is confirming the removal.")
    registry = diff_mod.confirm_removed(store.load_registry(slug), product_id, by, now)
    store.save_registry(slug, registry)
    return registry[str(product_id)]


def catalogue_state(slug, store, now=None, stale_after_hours=STALE_AFTER_HOURS):
    """Can generation use this brand's catalogue right now? Used by later phases."""
    now = now or utc_now()
    latest = store.load_latest(slug)
    baseline = store.load_baseline(slug)
    last = store.load_last_checked(slug)
    if latest is None or baseline is None or last is None:
        why = ("Baseline not confirmed." if latest is not None and baseline is None
               else "No confirmed baseline and good catalogue yet.")
        return {"usable": False, "reasons": [why], "last_good_run_at": None}
    run_at = last["run_at"]
    reasons = []
    usable = True
    failures = [f for f in store.read_failed(slug)
                if f.get("status") != "baseline_reset" and f.get("after_run") == last["run_id"]]
    if failures:
        usable = False
        reasons.append(f"The latest sync ({failures[-1]['at']}) failed; the last good "
                       f"sync ran at {run_at}.")
    age = (_parse(now) - _parse(run_at)).total_seconds() / 3600
    if age > stale_after_hours:
        reasons.append(f"The last good sync is {age:.0f} hours old (limit {stale_after_hours}).")
    if last.get("gate_status") == "warn":
        reasons.append("The last accepted sync carried warnings; check the report.")
    return {"usable": usable, "reasons": reasons, "last_good_run_at": run_at,
            "age_hours": round(age, 1), "product_count": last["count"]}


def _names(titles, limit=4):
    titles = sorted(titles)
    shown = ", ".join(titles[:limit])
    extra = len(titles) - limit
    return f"{shown} (+{extra} more)" if extra > 0 else shown


def describe_event(ev):
    detail = ev["details"]
    if ev["type"] == "changed":
        return f"changed: {', '.join(sorted(detail))}"
    if ev["type"] == "availability":
        parts = []
        if detail["variants_sold_out"]:
            parts.append("Sold out: " + _names(detail["variants_sold_out"]))
        if detail["variants_restocked"]:
            parts.append("Back in stock: " + _names(detail["variants_restocked"]))
        text = "; ".join(parts)
        head = {"sold_out": "Product sold out", "back_in_stock": "Product back in stock"}.get(
            detail.get("product"))
        return f"{head}. {text}" if head else text
    if ev["type"] == "returned":
        return f"returned (was {detail['was']})"
    return ev["type"].replace("_", " ")


def probe_pending(domain, pending, get):
    """What the store itself says about each suspected removal: its own /products/<handle>.json answers 404 or 410 (gone from the store), 200 (still served: it only dropped out of the feed, for example sold out or hidden from the
    catalogue) or something else (unknown). {product_id: (word, status)}. A person still confirms a removal; this only tells which of the list are real. `get(url)` returns (status, text)."""
    out = {}
    for p in pending:
        handle = p.get("handle") or ""
        if not handle:
            out[p["product_id"]] = ("unknown", 0)
            continue
        status, _text = get(f"https://{domain}/products/{handle}.json")
        out[p["product_id"]] = (("gone from the store" if status in (404, 410) else "still served by the store (only missing from the feed)" if status == 200 else "unknown"), status)
    return out


# ANSWERS-10 (owner decision 2026-12-22, S12): a product is NEVER hard-deleted. Each product in the registry carries a catalogue status, with history:
#   available       in the store's feed with at least one variant for sale
#   out of stock    in the store's feed, nothing for sale
#   dormant         gone from the feed AND the store's own /products/<handle>.json answers 404/410 (or a person confirmed the removal in Catalogue admin)
#   missing from feed  gone from the feed but the store's own page still answers 200 (or could not be read): kept as a suspected removal, never dormant
# A product that comes back in the feed is restored to available / out of stock automatically; every change is kept in status_history.
STATUS_AVAILABLE, STATUS_OOS, STATUS_DORMANT, STATUS_MISSING = "available", "out of stock", "dormant", "missing from feed"
CATALOGUE_STATUS_ENV = "CATALOGUE_STATUS"                                                    # ANSWERS-10: owner switch, ON unless set to off/false
HISTORY_KEEP = 50


def catalogue_status_on():
    """ANSWERS-10: the owner's switch for recording the catalogue status (ON by default; CATALOGUE_STATUS=off turns it off: the registry is then left exactly as before)."""
    import os
    return os.environ.get(CATALOGUE_STATUS_ENV, "on").strip().lower() not in ("0", "off", "false", "no")


def update_catalogue_status(registry, records, probes, now):
    """ANSWERS-10: set each registry entry's catalogue_status (available / out of stock / dormant / missing from feed), status_since and status_history. Returns {product_id: (old, new, why)} for what changed.
    `records` are the products of the accepted feed ({id: record}), `probes` what the store's own pages said ({id: (word, http status)}, from probe_pending). Nothing is ever removed from the registry."""
    changed = {}
    probes = probes or {}
    for pid, e in (registry or {}).items():
        old = e.get("catalogue_status")
        rec = records.get(pid) if records else None
        if rec is not None:
            if old is None:
                continue                                                                        # a product that never left the feed is read as available / out of stock from the feed itself (catalogue_status_of): nothing is written, so a quiet sync still writes nothing
            new = STATUS_AVAILABLE if rec.get("in_stock") else STATUS_OOS
            why = "back in the store's feed (restored automatically)" if old in (STATUS_DORMANT, STATUS_MISSING) else "in the store's feed"
            if old in (STATUS_DORMANT, STATUS_MISSING):
                e["restored_at"] = now
        elif e.get("presence") == "confirmed_removed":
            new, why = (STATUS_DORMANT, "archived " + str(e.get("confirmed_by"))) if str(e.get("confirmed_by") or "").startswith("automatic:") else (STATUS_DORMANT, f"removal confirmed by {e.get('confirmed_by') or 'a person'} (Catalogue admin)")
        elif e.get("presence") == "suspected_removed":
            _word, code = probes.get(pid, ("", None))
            if code in (404, 410):
                new, why = STATUS_DORMANT, f"gone from the store's feed and the store's own page answers {code}"
            elif code == 200:
                new, why = STATUS_MISSING, "gone from the store's feed but the store's own page still opens (200): not dormant"
            elif old == STATUS_DORMANT:
                continue                                                                        # the page could not be read this time: a dormant product stays dormant (never flipped by a failed check)
            else:
                new, why = STATUS_MISSING, "gone from the store's feed; the store's own page could not be read" + (f" ({code})" if code else "")
        else:
            continue
        if new != old:
            e["catalogue_status"] = new
            e["status_since"] = now
            if new == STATUS_DORMANT:
                e["dormant_since"] = now
            e["status_history"] = (list(e.get("status_history") or []) + [{"status": new, "at": now, "why": why}])[-HISTORY_KEEP:]
            changed[pid] = (old, new, why)
    return changed


def catalogue_status_of(entry, record=None):
    """ANSWERS-10: a product's catalogue status: the one recorded in the registry, else (a product that never left the feed) available / out of stock from its feed record."""
    st = (entry or {}).get("catalogue_status")
    if st:
        return st
    if record is not None:
        return STATUS_AVAILABLE if record.get("in_stock") else STATUS_OOS
    presence = (entry or {}).get("presence")
    return STATUS_MISSING if presence == "suspected_removed" else STATUS_DORMANT if presence == "confirmed_removed" else ""


def record_catalogue_status(store, slug, result, probes, now):
    """ANSWERS-10: after an ACCEPTED sync (ok / warn), save each product's catalogue status in data/<brand>/registry.json and return the lines the run prints. A blocked or unbaselined sync changes nothing (a bad fetch never marks a product dormant)."""
    if not catalogue_status_on():
        return [f"catalogue status: {slug}: OFF by the owner (CATALOGUE_STATUS=off): not recorded"]
    if result.state not in ("ok", "warn"):
        return [f"catalogue status: {slug}: not updated: this sync was {result.state} (only an accepted sync changes a product's status)"]
    registry = store.load_registry(slug)
    records = (store.load_latest(slug) or {}).get("products", {})
    changed = update_catalogue_status(registry, records, probes, now)
    if changed:
        store.save_registry(slug, registry)
    tally = collections.Counter(catalogue_status_of(e, records.get(pid)) or "unset" for pid, e in registry.items())
    out = [f"catalogue status: {slug}: " + ", ".join(f"{tally.get(k, 0)} {k}" for k in (STATUS_AVAILABLE, STATUS_OOS, STATUS_DORMANT, STATUS_MISSING))
           + f"; {len(changed)} changed this sync (archive status: dormant, missing or restored); {sum(1 for ev in (getattr(result, 'events', None) or []) if ev.get('type') == 'new')} new to the catalogue this sync"
           + "; stock changes are listed under the changes below; nothing is ever deleted (a product that returns is restored automatically)"]          # ANSWERS K9 (Catalogue sync #201 printed "0 changed this sync" right above "4 new"): the count says what it counts; ANSWERS K REVIEW: the new products are the ones the report lists as "new" (this sync's events), because the run's own time and the time passed here are two different clock readings
    told = sorted(changed.items())
    for pid, (old, new, why) in told[:40]:
        out.append(f"  status: {registry[pid].get('title', pid)} (id {pid}): {old or 'unset'} -> {new}: {why}")
    if len(told) > 40:
        out.append(f"  ... and {len(told) - 40} more status change(s)")
    return out


def _days_since(stamp, now):
    try:
        a = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(now).replace("Z", "+00:00")) if now else datetime.now(timezone.utc)
        return max(0, (b - a).days)
    except (ValueError, TypeError):
        return None


def format_report(result, probes=None, now="", registry=None):
    g = result.gate
    lines = [f"Brand: {result.brand}", f"Catalogue sync: {result.state.upper()}",
             f"Products: {result.count} | Gate: {g.status}"]
    for r in g.reasons:
        lines.append(f"  [{r['level']}] {r['message']}")
    if result.state == "needs_baseline":
        lines.append(f"ACTION: a person must confirm the product count ({result.count}) "
                     f"(Actions > Catalogue admin > confirm-baseline) before generation is allowed.")
    if result.state == "blocked":
        lines.append("Generation blocked. The previous good catalogue was kept.")
    if result.state in ("ok", "warn"):
        lines.append("Saved: " + (", ".join(result.wrote) if result.wrote
                                  else "nothing new (no changes found)"))
    if result.events:
        lines.append("Changes since the last good sync:")
        by_type = collections.Counter(e["type"] for e in result.events)
        lines.append("  " + ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in sorted(by_type.items())))
        for ev in result.events[:25]:
            lines.append(f"  - {ev['title']}: {describe_event(ev)}")
        if len(result.events) > 25:
            lines.append(f"  ... and {len(result.events) - 25} more")
    for p in getattr(result, "auto_archived", None) or []:                                     # ANSWERS I8: said every time it happens, never silent
        lines.append(f"archived automatically: {p['title']} (id {p['product_id']}): the store no longer shows it; kept, never deleted, restored automatically if it is shown again (owner rule 29 Dec 2026; {AUTO_ARCHIVE_ENV}=off turns this off)")
    if getattr(result, "auto_archived", None):                                                   # ANSWERS J7 (Catalogue sync #199: 14 'archived automatically' lines, then 'archived 0' in the summary): both counts, each said for what it is
        lines.append(f"archived automatically this sync: {len(result.auto_archived)} product(s) (their status moved from suspected to removed; the archive file already kept them, so the archive line below counts only products new to that file)")
    if getattr(result, "archive", None) is not None and result.state in ("ok", "warn"):
        lines.append(archive_mod.line(result.brand, result.archive) or "catalogue archive: nothing archived or restored this sync")
    dormant = [p for p in result.pending_removals if ((registry or {}).get(p["product_id"]) or {}).get("catalogue_status") == STATUS_DORMANT]          # ANSWERS-10: a product already recorded as dormant is not listed again every sync
    if dormant:
        lines.append(f"Dormant products: {len(dormant)} (gone from the store's feed and the store's own page; status recorded as dormant in the registry and the sheet's Products tab; kept, never deleted; restored automatically if they return)")
    if any(p not in dormant for p in result.pending_removals):
        lines.append("Suspected removals awaiting confirmation:")
        for p in [p for p in result.pending_removals if p not in dormant]:
            said = (probes or {}).get(p["product_id"])
            age = _days_since(p["suspected_since"], now)
            lines.append(f"  - {p['title']} (id {p['product_id']}, since {p['suspected_since']}" + (f", waiting {age} day(s)" if age is not None else "") + ")" + (f": the store's own page says {said[0]}" + (f" ({said[1]})" if said[1] else "") if said else ""))
        if probes:
            tally = collections.Counter(w for _pid, (w, _s) in probes.items() if _pid not in {p["product_id"] for p in dormant})          # ANSWERS-10: dormant ones are counted in their own line above
            lines.append("  The store's own pages say: " + ", ".join(f"{n} {w}" for w, n in sorted(tally.items())) + ". " + ("A product the store no longer shows is archived automatically at the next sync (owner rule 29 Dec 2026; kept, never deleted)." if auto_archive_on() else "Only a person confirms a removal (Catalogue admin > confirm-removed), because CATALOGUE_AUTO_ARCHIVE is off."))
        oldest = max((_days_since(p["suspected_since"], now) or 0 for p in result.pending_removals if p not in dormant), default=0)
        lines.append(f"  Oldest suspected removal has waited {oldest} day(s). If nobody confirms, NOTHING is deleted: the product stays in the catalogue history, marked as suspected, and this list repeats every sync until a person confirms or restores it.")
    if result.readiness:
        lines.append("Product readiness: " + ", ".join(
            f"{n} {s.replace('_', ' ')}" for s, n in sorted(result.readiness.items())))
    for title in result.needs_facts:
        missing = (getattr(result, "needs_facts_missing", {}) or {}).get(title) or []
        lines.append(f"  needs facts: {title}" + (f" (missing: {', '.join(missing)})" if missing else ""))
    for handle in result.unknown_manual_handles:
        lines.append(f"  WARNING: manual facts name an unknown product handle: {handle}")
    for c in result.fact_conflicts:
        lines.append(f"  WARNING: {c['product']}: manual '{c['fact']}' differs from the website")
    return "\n".join(lines)
