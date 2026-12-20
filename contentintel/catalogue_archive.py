"""FOLLOW-UP 58: the catalogue ARCHIVE. A product that is no longer in the store's feed is never hard-deleted: its last full record moves to data/<brand>/archive.json (with when it was last seen and archived). If it comes back in a later
sync it is RESTORED automatically (taken out of the archive, back in the live catalogue with whatever fields changed refreshed from the feed, the change listed). Only a complete, accepted fetch archives or restores anything: a blocked
or failed fetch changes nothing, so a bad fetch can never empty the catalogue. Called from sync.run_sync on every sync."""
from .store import _atomic_write, _read


def _fp(rec):
    import json
    keep = {k: v for k, v in rec.items() if k not in ("inventory", "stock", "fetched_at")}
    return json.dumps(keep, sort_keys=True, default=str)


def update(store, slug, prev_products, records, now, registry=None):
    """Returns {archived: [ids], restored: [ids], refreshed: [ids], total: n, names: {id: title}} and writes archive.json when anything changed."""
    path = store.dir(slug) / "archive.json"
    archive = _read(path, default={}) or {}
    out = {"archived": [], "restored": [], "refreshed": [], "total": 0, "names": {}}
    now_ids = {str(k) for k in records}
    for pid, rec in (prev_products or {}).items():
        pid = str(pid)
        if pid not in now_ids and pid not in archive:
            archive[pid] = {"record": rec, "archived_at": now, "last_seen": (rec or {}).get("fetched_at", ""), "title": (rec or {}).get("title", "")}
            out["archived"].append(pid)
            out["names"][pid] = (rec or {}).get("title", "")
    for pid, entry in (registry or {}).items():                                              # FOLLOW-UP 60 item 14: a SUSPECTED removal (already in the registry, no longer in the last snapshot) is archived too, from its last record
        pid = str(pid)
        if pid in now_ids or pid in archive or entry.get("presence") not in ("suspected_removed", "confirmed_removed"):
            continue
        rec = entry.get("last_record") or {"title": entry.get("title", ""), "handle": entry.get("handle", "")}
        archive[pid] = {"record": rec, "archived_at": now, "last_seen": rec.get("fetched_at", ""), "title": entry.get("title", "") or rec.get("title", ""), "reason": entry.get("presence")}
        out["archived"].append(pid)
        out["names"][pid] = archive[pid]["title"]
    for pid, rec in records.items():
        pid = str(pid)
        if pid in archive:
            old = archive.pop(pid)
            out["restored"].append(pid)
            out["names"][pid] = rec.get("title", "")
            if _fp(old.get("record") or {}) != _fp(rec):
                out["refreshed"].append(pid)
    out["total"] = len(archive)
    if out["archived"] or out["restored"]:
        _atomic_write(path, archive)
    return out


def line(slug, res):
    """The line the sync prints: archived and restored counts, never a silent change."""
    if not res:
        return ""
    return (f"catalogue archive: {slug}: archived {len(res['archived'])} (no longer in the store's feed: kept, never deleted), restored {len(res['restored'])} (back in the feed: "
            f"{len(res['refreshed'])} with changed fields refreshed); {res['total']} product(s) in the archive now"
            + ("; archived: " + ", ".join(res["names"].get(i, i) for i in res["archived"][:8]) if res["archived"] else "")
            + ("; restored: " + ", ".join(res["names"].get(i, i) for i in res["restored"][:8]) if res["restored"] else ""))
