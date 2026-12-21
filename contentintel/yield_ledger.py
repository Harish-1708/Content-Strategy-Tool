"""FOLLOW-UP 58 (rotation by yield + cost per kept idea + low-yield throttle): what each source ASKED and what it KEPT, remembered across runs in the usage store, read back at the next ask.
Wired live: apify._ladder_run asks `throttle()` before every Apify read; Collect's method accounting calls `record()` after intake; rotation.py's plan asks `rank()` so sources that keep something go first.
Brand-agnostic: a source is whatever name the caller uses (feature/actor, platform, query label)."""
import json
import os
from pathlib import Path

_BOUND = {"dir": ""}


def bind(data_dir):
    """FOLLOW-UP 73 item 8: a caller that knows its data folder says so (method_accounting, rollup): the ledger then lives in <data_dir>/yield_ledger.json instead of a hard-coded 'data/'. In production data_dir IS 'data', so the file and its history are the same; the env override still wins."""
    _BOUND["dir"] = str(data_dir or "")


def _path():
    env = os.environ.get("CONTENTINTEL_YIELD_FILE")
    if env:
        return Path(env)
    return Path(_BOUND["dir"] or "data") / "yield_ledger.json"                 # read at every call so a test (or a run) can point it elsewhere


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


def _state_path():
    return _path().with_name("yield_throttle_state.json")


def _state():
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state):
    try:
        _state_path().parent.mkdir(parents=True, exist_ok=True)
        _state_path().write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def _low(source, min_runs):
    s = stats(source)
    return s["runs"] >= min_runs and s["yield"] is not None and s["yield"] < 0.30


def throttle(feature, actor, asked, floor=0.5, min_runs=3, lift_every=3):
    """(items, line). A source that kept (almost) nothing over its last runs is asked for fewer items: yield below 10% asks `floor` of the ask, below 30% the midpoint; never below `floor`, and only after `min_runs`
    of history. A source with no history, or a good yield, is asked for exactly what it asked (nothing the old behaviour did is restricted for a source that works).
    FOLLOW-UP 65 item 3b (Collect #120: six sources throttled at once, primary 1 taken / 0 kept): the throttle can never starve all intake. (1) SUSPENDED: when EVERY tracked source of the feature is under the 30% line, none is throttled (halving all of them
    would only guarantee the next run keeps nothing either). (2) LIFT: a source throttled `lift_every` times in a row is asked for its FULL ask once, to test whether it recovered; its next result decides (owner setting yield_lift_every, 0 = never lift). Every outcome is a printed line."""
    key = f"{feature}/{actor}"
    s = stats(key)
    if s["runs"] < min_runs or s["yield"] is None:
        return int(asked), ""
    y = s["yield"]
    factor = 1.0 if y >= 0.30 else ((1.0 + floor) / 2 if y >= 0.10 else floor)
    n = max(1, int(round(int(asked) * factor)))
    if n >= int(asked):
        _clear(key)
        return int(asked), ""
    tracked = [k for k in _load() if k.startswith(f"{feature}/")]
    if len(tracked) >= 2 and all(_low(k, min_runs) for k in tracked):
        return int(asked), f"yield throttle SUSPENDED: every one of the {len(tracked)} tracked source(s) of {feature} is under the 30% line, so throttling all of them would starve intake; {key} is asked the FULL {asked} item(s) (the throttle returns for a source once another recovers)"
    state = _state()
    row = state.setdefault(key, {"throttled_in_a_row": 0, "lifts": 0})
    if int(lift_every) > 0 and row["throttled_in_a_row"] >= int(lift_every):
        row["throttled_in_a_row"], row["lifts"] = 0, row["lifts"] + 1
        _save_state(state)
        return int(asked), f"yield throttle LIFT: {key} was throttled {int(lift_every)} times in a row ({s['kept']} kept of {s['asked']} asked over {s['runs']} run(s), {y:.0%}); this ask is the FULL {asked} item(s) to test whether it recovered (lift {row['lifts']}; owner setting yield_lift_every)"
    row["throttled_in_a_row"] += 1
    _save_state(state)
    return n, f"yield throttle: {key} kept {s['kept']} of {s['asked']} asked over {s['runs']} run(s) ({y:.0%}): asks {n} of {asked} items (floor {floor:.0%}, owner setting yield_floor; {row['throttled_in_a_row']} of {int(lift_every)} throttled asks before a full-ask lift)"


def _clear(key):
    state = _state()
    if key in state and state[key].get("throttled_in_a_row"):
        state[key]["throttled_in_a_row"] = 0
        _save_state(state)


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


def report_lines(sources=None):
    data = _load()
    names = sorted(data) if sources is None else [s for s in sources if s in data]
    out = []
    for n in names:
        s = stats(n)
        out.append(f"  yield {n}: {s['kept']} kept of {s['asked']} asked over {s['runs']} run(s)" + (f" = {s['yield']:.0%}" if s["yield"] is not None else "") + (f"; {s['items_per_kept']:.1f} paid items per kept idea" if s["items_per_kept"] else ""))
    return out
