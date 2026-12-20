"""FOLLOW-UP 64 item 2 (audit item 25): a printed compare line against the PREVIOUS run of the same workflow, so the regression check is evidence in the summary and not a hand comparison.

Each Collect (per method), Inspiration and Brief run records what it kept (count and a few examples) in data/_shared/run_compare.json, keyed by workflow and scope (the brand input, or 'all'), and prints one line per
metric: kept now against kept before, taken now against taken before, examples of both, and a plain verdict. A lower count is not automatically wrong (new content differs from day to day): the verdict says DOWN
and the examples let a person judge. Nothing here changes what a run does; a file that cannot be read or written only costs the line."""
import json
from pathlib import Path

DOWN_BELOW = 0.8                   # kept under this share of the previous run's kept count is called DOWN
KEEP = 60


def _path(data_dir):
    return Path(data_dir) / "_shared" / "run_compare.json"


def load(data_dir):
    try:
        rows = json.loads(_path(data_dir).read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _clip(x, n=60):
    s = " ".join(str(x or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def verdict(now, before):
    if before is None:
        return "no earlier run recorded: this run is the baseline for the next one"
    kn, kb = int(now["kept"]), int(before["kept"])
    if kb == 0:
        return "SAME OR BETTER (the earlier run kept nothing)" if kn >= 0 else ""
    if kn >= DOWN_BELOW * kb:
        return f"SAME OR BETTER ({kn} against {kb})"
    return f"DOWN BY {round(100 * (kb - kn) / kb)}% ({kn} against {kb}): read the examples before trusting this run; new content differs from day to day, so a drop is a question, not a verdict"


def compare(data_dir, workflow, scope, key, day, metrics, write=True):
    """metrics: {name: {'taken': int, 'kept': int, 'examples': [str]}}. Returns the printed lines (one per metric) and records this run (once per key)."""
    scope = str(scope or "all")
    hist = [h for h in load(data_dir) if not (h.get("workflow") == workflow and h.get("scope") == scope and h.get("key") == str(key))]
    prev = next((h for h in reversed(hist) if h.get("workflow") == workflow and h.get("scope") == scope), None)
    lines = []
    for name, m in metrics.items():
        now = {"taken": int(m.get("taken", 0)), "kept": int(m.get("kept", 0)), "examples": [_clip(e) for e in (m.get("examples") or [])[:3]]}
        before = ((prev or {}).get("metrics") or {}).get(name)
        label = f"{workflow} {name}".strip()
        if before is None:
            lines.append(f"compare vs previous {label} run ({scope}): {verdict(now, None)}; kept {now['kept']} of {now['taken']}; examples now: " + (" | ".join(now["examples"]) or "none"))
            continue
        lines.append(f"compare vs previous {label} run ({scope}, {prev.get('day', '?')}): kept {now['kept']} of {now['taken']} now against {before['kept']} of {before['taken']} before; {verdict(now, before)}; "
                     f"examples now: {' | '.join(now['examples']) or 'none'}; before: {' | '.join(before.get('examples') or []) or 'none'}")
    if write:
        hist.append({"workflow": workflow, "scope": scope, "key": str(key), "day": str(day), "metrics": {n: {"taken": int(m.get("taken", 0)), "kept": int(m.get("kept", 0)), "examples": [_clip(e) for e in (m.get("examples") or [])[:3]]} for n, m in metrics.items()}})
        try:
            p = _path(data_dir)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(hist[-KEEP:], indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return lines
