"""FOLLOW-UP 65 item 5 (yaml-switch sweep): four switches in apify_gateway.yaml (prefetch_skip, require_route_reason, yield_throttle, query_cooldown_hours ...) sat in the file, said ON, and were never read by the loader: the owner could not turn them off.
This module proves, key by key, that a value written in a yaml file CHANGES what the code loads, and prints the effective values the run really uses.

HOW a key is proved read (never by its name appearing somewhere):
  1. LOADER: the yaml is loaded by the named loader(s) with the key's value changed (a flag flipped, a number moved inside its range, a text altered, a list extended); the loader's output must differ from the unchanged load.
  2. RAW_READS: keys the code reads straight from the parsed file instead of through a loader are listed below WITH the file that reads them; a test opens that file and checks the key and the yaml's name are both there.
A key that is neither is UNREAD: it is listed in the run's summary and by tests/test_followup65.py (which fails on any key not in the written-down EXPECTED_UNREAD list, so a new dead switch cannot be added silently).
`python -m contentintel.config_audit` prints the sweep; `effective_lines()` is printed by Collect (the Apify gateway's switches as the run really uses them)."""
from __future__ import annotations

import copy
import importlib
import json
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

LOADERS = {                                                                              # yaml file -> [(module, function)]: every loader that reads (part of) it
    "apify_gateway.yaml": [("contentintel.apify_gateway", "load_config")],
    "inspiration.yaml": [("contentintel.inspiration", "load_config")],
    "quality.yaml": [("contentintel.dupgate", "load_config"), ("contentintel.gap_matrix", "lane_config"), ("contentintel.quality", "load_config")],
    "concat.yaml": [("contentintel.concat_gate", "load_config")],
    "mpt.yaml": [("contentintel.mpt", "load_config")],
    "bakeoff.yaml": [("contentintel.bakeoff", "load_config"), ("contentintel.engines", "load_chain"), ("contentintel.engines", "completeness_cfg")],
    "observatory.yaml": [("contentintel.observatory.config", "load_settings")],
    "research.yaml": [("contentintel.collectors", "load_collector_settings"), ("contentintel.ideabank", "load_settings"), ("contentintel.research", "load_settings")],
    "claims_gate.yaml": [("contentintel.canon", "load_gate")],
    "browser.yaml": [("contentintel.browser", "load_browser_settings")],                  # FOLLOW-UP 67: the three files the first sweep named only by name
    "sheets.yaml": [("contentintel.config_audit", "_sheets_view")],
    "services_extra.yaml": [("contentintel.config_audit", "_services_extra_view")],
    "collect_methods.yaml": [("contentintel.config_audit", "_collect_methods_view")],
    "sources.yaml": [("contentintel.sources", "load_sources")],
    "ai_health.yaml": [("contentintel.ai.provider_health", "load_config")],
    "ai_eval_tasks.yaml": [("contentintel.ai.evaluate", "load_tasks")],
    "runner.yaml": [("contentintel.oracle_backup", "load_config")],
    "external_skills.yaml": [("contentintel.skills", "load_config")],
    "connections_extra.yaml": [("contentintel.connections", "load_declared")],
    "ai_lanes.yaml": [("contentintel.ai.lanes", "load_lanes"), ("contentintel.ai.lanes", "load_pool")],
    "ai_providers.yaml": [("contentintel.ai.registry", "load_registry")],
    "creative_plan.yaml": [("contentintel.creative_plan", "load")],
    "browser_accounts.yaml": [("contentintel.browser_accounts", "load")],
}

RAW_READS = {                                                                            # (yaml, dotted key) -> the file that reads it from the parsed yaml itself
    ("bakeoff.yaml", "speed_abs_seconds"): "contentintel/bakeoff.py",
    ("quality.yaml", "brief.hold_unverified_claims"): "contentintel/brief.py",
    ("quality.yaml", "duplicate_gate.rotation"): "contentintel/rotation.py",
    ("quality.yaml", "canon.auto_approve"): "contentintel/batch2_cli.py",
    ("services_extra.yaml", "purposes"): "contentintel/services.py",
    ("services_extra.yaml", "services"): "contentintel/services.py",
    ("research.yaml", "collectors.apify.reddit_hold"): "contentintel/apify.py",
    ("research.yaml", "collectors.apify.reddit_lane"): "contentintel/apify.py",
}

EXPECTED_UNREAD: dict[str, list[str]] = {}                                              # filled by the sweep's own result when it is reviewed; empty = every key proved


def _services_extra_view(path):
    """services_extra.yaml is read by services.load_declared, which REGISTERS what it reads (a global side effect), so the sweep cannot call it with changed values; its two keys are proved by name in RAW_READS instead."""
    return None


def _sheets_view(path):
    """What sheets.yaml decides: the spreadsheet id wired to each brand (slugs taken from the file itself)."""
    import yaml
    from . import sheets
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return sheets.load_sheet_config(path, list((raw.get("sheets") or {}).keys()))


def _collect_methods_view(path):
    """What collect_methods.yaml decides: the method chosen with no workflow input, and with each input."""
    from . import collect_primary
    return collect_primary.chosen_method(env={}, path=path)


def _leaves(d, path=()):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _leaves(v, path + (k,))
    else:
        yield path, d


def _set(d, path, value):
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value


def _mutations(value):
    """Values that differ from `value` and stay inside what a loader accepts (a flag flipped, a fraction halved, a number moved, a text changed, a list extended)."""
    if isinstance(value, bool):
        return [not value]
    if isinstance(value, int):
        return [value + 7, max(0, value - 1) if value else 3]
    if isinstance(value, float):
        return [value / 2 if 0 < value <= 1 else value + 0.07, 0.5]
    if value is None:
        return ["zz"]
    if isinstance(value, str):
        return [value + "x"]
    if isinstance(value, list):
        if value and isinstance(value[0], dict):                                         # a list of records (the Apify keys, the inspiration inbox): one more record, every text in it changed
            extra = {k: (v + "x" if isinstance(v, str) else v) for k, v in value[0].items()}
            return [value + [extra]]
        return [value + ["zz-new"]]
    return []


def _norm(obj):
    try:
        return json.dumps(obj, sort_keys=True, default=lambda o: getattr(o, "__dict__", str(o)))
    except (TypeError, ValueError):
        return repr(obj)


def _load(loader, path):
    try:
        return _norm(loader(path))
    except Exception as exc:                                                             # noqa: BLE001 - an error IS a different output (the loader noticed the change)
        return "ERR:" + type(exc).__name__


def sweep(root=ROOT, only=None):
    """{yaml file: {'keys': n, 'proved': [...], 'raw': [...], 'unread': [...]}} by changing every leaf and loading again (all loaders of the file; a key counts when ANY of them changes)."""
    root = Path(root)
    out = {}
    for fname, loaders_spec in LOADERS.items():
        if only and fname not in only:
            continue
        path = root / fname
        if not path.is_file():
            continue
        loaders = [getattr(importlib.import_module(m), f) for m, f in loaders_spec]
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        base = [_load(ld, str(path)) for ld in loaders]
        again = [_load(ld, str(path)) for ld in loaders]
        keep = [i for i, (a, b) in enumerate(zip(base, again)) if a == b]                 # a loader whose own two loads differ (an object address in its output) cannot prove anything: it is left out and said
        loaders, base = [loaders[i] for i in keep], [base[i] for i in keep]
        if not loaders:
            out[fname] = {"keys": len(list(_leaves(raw))), "proved": [], "raw": [], "unread": [], "note": "no stable loader output to compare: not swept"}
            continue
        proved, rawread, unread = [], [], []
        for key_path, value in _leaves(raw):
            dotted = ".".join(map(str, key_path))
            hit = False
            for new in _mutations(value):
                doc = copy.deepcopy(raw)
                _set(doc, key_path, new)
                with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as t:
                    yaml.safe_dump(doc, t)
                    name = t.name
                try:
                    if any(_load(ld, name) != b for ld, b in zip(loaders, base)):
                        hit = True
                        break
                finally:
                    Path(name).unlink(missing_ok=True)
            if hit:
                proved.append(dotted)
            elif (fname, dotted) in RAW_READS:
                rawread.append(dotted)
            else:
                unread.append(dotted)
        out[fname] = {"keys": len(proved) + len(rawread) + len(unread), "proved": proved, "raw": rawread, "unread": unread}
    return out


def raw_read_problems(root=ROOT):
    """Every RAW_READS entry must name a file that really holds the key's last word and the yaml's name."""
    bad = []
    for (fname, dotted), source in RAW_READS.items():
        text = (Path(root) / source).read_text(encoding="utf-8")
        if dotted.split(".")[-1] not in text or fname not in text:
            bad.append(f"{fname}:{dotted} is not read in {source}")
    return bad


def summary_lines(result=None, root=ROOT):
    result = result if result is not None else sweep(root)
    lines = []
    for fname, r in sorted(result.items()):
        line = f"config sweep {fname}: {r['keys']} key(s): {len(r['proved'])} proved read by a loader, {len(r['raw'])} read from the parsed file by a named module"
        if r["unread"]:
            line += f"; !! {len(r['unread'])} NOT READ by any code: {', '.join(r['unread'][:12])}" + (" ..." if len(r["unread"]) > 12 else "")
        lines.append(line)
    return lines


def effective_lines(cfg=None):
    """The Apify gateway's switches as THIS run uses them (after the yaml and the environment were applied), one line, so an owner can see at once what is ON and what the numbers are."""
    from . import apify_gateway as GW
    cfg = cfg or GW.load_config()
    keys = ("enabled", "live_total", "prefetch_skip", "query_cooldown_hours", "require_route_reason", "yield_throttle", "yield_floor", "yield_min_runs", "yield_lift_every", "cost_per_kept_ceiling_usd", "lend_fraction", "borrow_cap_per_run", "total", "items_per_usd")
    return ["apify gateway settings in effect (apify_gateway.yaml, then CONTENTINTEL_PREFETCH): " + ", ".join(f"{k}={cfg.get(k)}" for k in keys)]


def verdict_line(result, problems):
    files = len(result)
    keys = sum(r["keys"] for r in result.values())
    proved = sum(len(r["proved"]) for r in result.values())
    raw = sum(len(r["raw"]) for r in result.values())
    unread = sum(len(r["unread"]) for r in result.values())
    ok = not unread and not problems
    return (f"CONFIG AUDIT RESULT: {'PASSED' if ok else 'FAILED'}: {files} yaml file(s) checked, {keys} key(s): {proved} proved read by a loader (changing it changed what the loader decided), {raw} read from the parsed file by a named module, "
            f"{unread} NOT READ by any code; {len(problems)} raw-read claim(s) that the named module does not support" + ("" if ok else " (the build must not claim these settings work until they are wired)"))


def main():
    result = sweep()
    problems = raw_read_problems()                                                      # FOLLOW-UP 70 item 14: a RAW_READS claim that the named module does not back up fails the audit too
    print(verdict_line(result, problems))
    for line in summary_lines(result):
        print(line)
    for line in problems:
        print(f"config sweep: !! {line}")
    return 1 if (any(r["unread"] for r in result.values()) or problems) else 0


if __name__ == "__main__":
    raise SystemExit(main())
