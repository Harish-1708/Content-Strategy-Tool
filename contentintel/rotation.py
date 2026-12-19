"""FOLLOW-UP 54: intake rotation. The same fixed slice (the first handles, hashtags, searches and pages) was read every run, so a Collect of 30 items kept meeting items already in the bank. Before the run the lists of each brand's
collect config are rotated by a per-brand offset kept in data/<brand>/extras/intake_rotation.json, and the offset moves on after the run, so the first tasks of the next run are NEW ones. Nothing is removed from any list; the order
is the only thing that changes, and the existing collect code is not touched (the rotated config is handed to it through its own `configs` argument). Switched off with quality.yaml duplicate_gate.rotation: false (ON by default)."""
from pathlib import Path

LISTS = (("tiktok", "hashtags"), ("tiktok", "profiles"), ("tiktok", "searches"), ("instagram", "hashtags"), ("reddit", "searches"), ("reddit", "subreddits"), ("youtube", "channels"), ("facebook", "pages"), ("ads", "keywords"))


YIELD_NOTES = []


def enabled(path=None):
    try:
        import yaml
        data = (yaml.safe_load(Path(path or Path(__file__).resolve().parent.parent / "quality.yaml").read_text(encoding="utf-8")) or {}).get("duplicate_gate") or {}
        return bool(data.get("rotation", True))
    except Exception:                                                                    # noqa: BLE001 - ON by default
        return True


def yield_tiers(slug, entries, min_runs=3):
    """FOLLOW-UP 58 (rotation BY YIELD): the entries of a list in three tiers, each keeping its rotated order: proven (kept at least 30% of what it asked over >= min_runs runs) first, unknown or middling next, and
    entries that kept NOTHING over >= min_runs runs last (deprioritised, never removed: the owner's list is untouched, only the order of reading changes). Returns (ordered entries, (proven, deprioritised))."""
    from . import yield_ledger as YL
    first, mid, last = [], [], []
    for e in entries:
        text = e if isinstance(e, str) else str((e or {}).get("name") or (e or {}).get("url") or (e or {}).get("handle") or (e or {}).get("query") or "")
        s = YL.stats_matching(f"route/{slug}/", text)
        if s["runs"] >= min_runs and s["yield"] is not None and s["yield"] >= 0.30:
            first.append(e)
        elif s["runs"] >= min_runs and s["kept"] == 0:
            last.append(e)
        else:
            mid.append(e)
    return first + mid + last, (len(first), len(last))


def rotate_lists(cfg, offset, slug=None):
    """(a copy of cfg with each list rotated left by `offset` (then ordered by yield when the brand has history), {path: (length, start index)}). Lists of 0 or 1 entry are left alone."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in cfg.items()}
    seen = {}
    for section, key in LISTS:
        items = list((out.get(section) or {}).get(key) or [])
        if len(items) > 1:
            n = offset % len(items)
            rotated = items[n:] + items[:n]
            if slug:
                rotated, (good, bad) = yield_tiers(slug, rotated)
                if good or bad:
                    YIELD_NOTES.append(f"rotation by yield: {slug}: {section}.{key}: {good} proven entr{'y' if good == 1 else 'ies'} read first, {bad} that kept nothing over their last runs read last (none removed)")
            out[section][key] = rotated
            seen[f"{section}.{key}"] = (len(items), n)
    return out, seen


def plan(store, slug, cfg, step=3):
    """(rotated cfg, line, next state). `step` is how far the start moves each run."""
    state = store.read_extra(slug, "intake_rotation") or {}
    offset = int(state.get("offset", 0) or 0)
    rotated, seen = rotate_lists(cfg, offset, slug)
    if not seen:
        return cfg, f"intake rotation: {slug}: no list long enough to rotate", state
    where = ", ".join(f"{k} starts at entry {i + 1} of {n}" for k, (n, i) in sorted(seen.items())) + ("; " + "; ".join(YIELD_NOTES) if YIELD_NOTES else "")
    del YIELD_NOTES[:]
    return rotated, f"intake rotation: {slug}: this run's slice is new ({where}); the start moves by {step} each run", {"offset": offset + step, "runs": int(state.get("runs", 0) or 0) + 1}


def advance(store, slug, state, now):
    if state:
        store.write_extra(slug, "intake_rotation", {**state, "last_run": now})
