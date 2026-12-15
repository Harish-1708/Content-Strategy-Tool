"""FOLLOW-UP 47 items 14 and 15: the per-row ledger of the older rows, printed one line per row with its evidence or its exact gate (python -m contentintel.rows_ledger; run by the In-use audit).
Reads docs/rows-ledger.yaml only. A row is closed, built (live proof owed), gated (an exact event, date or data) or standing (a standing rule decides); a row with no evidence or no gate fails the check."""
from __future__ import annotations

import sys
from pathlib import Path

LEDGER = "docs/rows-ledger.yaml"
KINDS = ("closed", "built", "gated", "standing")
REQUIRED_IDS = ("RF4", "RF9", "RF12", "RF13b", "2", "4", "5", "11", "15", "31", "32", "N11", "M6", "M16", "P4a", "P4e", "Part 4 item 5", "Part 4 item 9", "7.3", "7.4", "7.8", "7.10", "7.11", "TimesFM")


def load(path=LEDGER):
    import yaml
    return (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("rows") or []


def check(rows):
    ids = [str(r.get("id")) for r in rows]
    return [
        (all(i in ids for i in REQUIRED_IDS), "every row named in Follow-up 47 is in the ledger"),
        (len(ids) == len(set(ids)), "no row appears twice"),
        (all(r.get("kind") in KINDS for r in rows), "every row has a kind: closed, built, gated or standing"),
        (all(str(r.get(k) or "").strip() for r in rows for k in ("what", "evidence", "gate")), "every row has its evidence and its gate (or 'none')"),
        (all(str(r.get("gate")) != "none" for r in rows if r.get("kind") in ("built", "gated")), "a built or gated row names the exact event, date or data it waits for"),
    ]


def lines(rows):
    n = {k: sum(1 for r in rows if r.get("kind") == k) for k in KINDS}
    out = [f"rows ledger: {len(rows)} rows: {n['closed']} closed, {n['built']} built (live proof owed), {n['gated']} gated on an exact event/date/data, {n['standing']} decided by a standing rule"]
    for r in rows:
        out.append(f"row {r['id']}: {r['kind'].upper()}: {r['what']}: evidence: {r['evidence']}: waits for: {r['gate']}")
    return out


def main(argv=None):
    path = (argv or sys.argv[1:] or [LEDGER])[0]
    try:
        rows = load(path)
    except (OSError, ValueError) as exc:
        print(f"rows ledger: the file could not be read ({exc.__class__.__name__})")
        return 1
    for ln in lines(rows):
        print(ln)
    res = check(rows)
    for ok, what in res:
        print(f"rows ledger check: {'PASS' if ok else 'FAIL'}: {what}")
    print(f"rows ledger: {sum(ok for ok, _ in res)} of {len(res)} checks pass")
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
