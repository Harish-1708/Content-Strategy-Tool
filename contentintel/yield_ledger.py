"""FOLLOW-UP 58 (rotation by yield + cost per kept idea + low-yield throttle): what each source ASKED and what it KEPT, remembered across runs in the usage store, read back at the next ask.
Wired live: apify._ladder_run asks `throttle()` before every Apify read; Collect's method accounting calls `record()` after intake; rotation.py's plan asks `rank()` so sources that keep something go first.
Brand-agnostic: a source is whatever name the caller uses (feature/actor, platform, query label)."""
import json
import os
from pathlib import Path

def _path():
    return Path(os.environ.get("CONTENTINTEL_YIELD_FILE") or "data/yield_ledger.json")                 # read at every call so a test (or a run) can point it elsewhere


KEEP_RUNS = 12


def _load():
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data):
    try:
        _path().parent.mkdir(parents=True, exist_ok=True)
        _path().write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def record(source, asked, kept, new=None, spent_items=None, when=""):
    """One run's result for one source. `kept` = items that ended in the Idea Bank; `new` = not duplicates; `spent_items` = Apify items paid."""
    data = _load()
    rows = data.setdefault(str(source), [])
    rows.append({"asked": int(asked), "kept": int(kept), "new": int(kept if new is None else new), "spent": int(asked if spent_items is None else spent_items), "when": when})
    del rows[:-KEEP_RUNS]
    _save(data)


def stats(source):
    rows = _load().get(str(source)) or []
    asked = sum(r["asked"] for r in rows)
    kept = sum(r["kept"] for r in rows)
    spent = sum(r["spent"] for r in rows)
    return {"runs": len(rows), "asked": asked, "kept": kept, "yield": (kept / asked) if asked else None, "items_per_kept": (spent / kept) if kept else None}


def throttle(feature, actor, asked, floor=0.5, min_runs=3):
    """(items, line). A source that kept (almost) nothing over its last runs is asked for fewer items: yield below 10% asks `floor` of the ask, below 30% the midpoint; never below `floor`, and only after `min_runs`
    of history. A source with no history, or a good yield, is asked for exactly what it asked (nothing the old behaviour did is restricted for a source that works)."""
    s = stats(f"{feature}/{actor}")
    if s["runs"] < min_runs or s["yield"] is None:
        return int(asked), ""
    y = s["yield"]
    factor = 1.0 if y >= 0.30 else ((1.0 + floor) / 2 if y >= 0.10 else floor)
    n = max(1, int(round(int(asked) * factor)))
    if n >= int(asked):
        return int(asked), ""
    return n, f"yield throttle: {feature}/{actor} kept {s['kept']} of {s['asked']} asked over {s['runs']} run(s) ({y:.0%}): asks {n} of {asked} items (floor {floor:.0%}, owner setting yield_floor)"


def stats_matching(prefix, needle):
    """Stats pooled over every ledger key that starts with `prefix` and contains `needle` (case-insensitive): how a configured list entry (a hashtag, a search, a page) did, whatever route text the items carry."""
    needle = str(needle or "").strip().lower().lstrip("#@")
    runs = asked = kept = 0
    if not needle:
        return {"runs": 0, "asked": 0, "kept": 0, "yield": None}
    for key, rows in _load().items():
        if key.startswith(prefix) and needle in key.lower():
            runs += len(rows)
            asked += sum(r["asked"] for r in rows)
            kept += sum(r["kept"] for r in rows)
    return {"runs": runs, "asked": asked, "kept": kept, "yield": (kept / asked) if asked else None}


def rank(sources):
    """Sources ordered by what they keep (best yield first; sources with no history keep their given order, after the proven ones are not pushed behind unknown ones: unknown = neutral 0.5)."""
    def key(item):
        i, s = item
        y = stats(s)["yield"]
        return (-(0.5 if y is None else y), i)
    return [s for _, s in sorted(enumerate(sources), key=key)]


def report_lines(sources=None):
    data = _load()
    names = sorted(data) if sources is None else [s for s in sources if s in data]
    out = []
    for n in names:
        s = stats(n)
        out.append(f"  yield {n}: {s['kept']} kept of {s['asked']} asked over {s['runs']} run(s)" + (f" = {s['yield']:.0%}" if s["yield"] is not None else "") + (f"; {s['items_per_kept']:.1f} paid items per kept idea" if s["items_per_kept"] else ""))
    return out
