"""FOLLOW-UP 54: intake rotation. The same fixed slice (the first handles, hashtags, searches and pages) was read every run, so a Collect of 30 items kept meeting items already in the bank. Before the run the lists of each brand's
collect config are rotated by a per-brand offset kept in data/<brand>/extras/intake_rotation.json, and the offset moves on after the run, so the first tasks of the next run are NEW ones. Nothing is removed from any list; the order
is the only thing that changes, and the existing collect code is not touched (the rotated config is handed to it through its own `configs` argument). Switched off with quality.yaml duplicate_gate.rotation: false (ON by default)."""
from pathlib import Path

LISTS = (("tiktok", "hashtags"), ("tiktok", "profiles"), ("tiktok", "searches"), ("instagram", "hashtags"), ("reddit", "searches"), ("reddit", "subreddits"), ("youtube", "channels"), ("facebook", "pages"), ("ads", "keywords"))


def enabled(path=None):
    try:
        import yaml
        data = (yaml.safe_load(Path(path or Path(__file__).resolve().parent.parent / "quality.yaml").read_text(encoding="utf-8")) or {}).get("duplicate_gate") or {}
        return bool(data.get("rotation", True))
    except Exception:                                                                    # noqa: BLE001 - ON by default
        return True


def rotate_lists(cfg, offset):
    """(a copy of cfg with each list rotated left by `offset`, {path: (length, start index)}). Lists of 0 or 1 entry are left alone."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in cfg.items()}
    seen = {}
    for section, key in LISTS:
        items = list((out.get(section) or {}).get(key) or [])
        if len(items) > 1:
            n = offset % len(items)
            out[section][key] = items[n:] + items[:n]
            seen[f"{section}.{key}"] = (len(items), n)
    return out, seen


def plan(store, slug, cfg, step=3):
    """(rotated cfg, line, next state). `step` is how far the start moves each run."""
    state = store.read_extra(slug, "intake_rotation") or {}
    offset = int(state.get("offset", 0) or 0)
    rotated, seen = rotate_lists(cfg, offset)
    if not seen:
        return cfg, f"intake rotation: {slug}: no list long enough to rotate", state
    where = ", ".join(f"{k} starts at entry {i + 1} of {n}" for k, (n, i) in sorted(seen.items()))
    return rotated, f"intake rotation: {slug}: this run's slice is new ({where}); the start moves by {step} each run", {"offset": offset + step, "runs": int(state.get("runs", 0) or 0) + 1}


def advance(store, slug, state, now):
    if state:
        store.write_extra(slug, "intake_rotation", {**state, "last_run": now})
