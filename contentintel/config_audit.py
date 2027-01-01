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
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

LOADERS = {                                                                              # yaml file -> [(module, function)]: every loader that reads (part of) it
    "apify_gateway.yaml": [("contentintel.apify_gateway", "load_config"), ("contentintel.apify_platforms", "load_config"), ("contentintel.instagram_mix", "load_config")],          # ANSWERS L: the per-platform caps and the Instagram mix
    "inspiration.yaml": [("contentintel.inspiration", "load_config")],
    "quality.yaml": [("contentintel.dupgate", "load_config"), ("contentintel.gap_matrix", "lane_config"), ("contentintel.quality", "load_config"), ("contentintel.idea_decisions", "load_config")],          # ANSWERS-5: idea_auto_decide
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
    ("quality.yaml", "brief.ready_needs_reviewer_pass"): "contentintel/brief.py",            # AUDIT-FIX C11
    ("quality.yaml", "brief.ready_needs_model_core_fields"): "contentintel/brief.py",        # AUDIT-FIX C11
    ("quality.yaml", "duplicate_gate.rotation"): "contentintel/rotation.py",
    ("quality.yaml", "canon.auto_approve"): "contentintel/batch2_cli.py",
        ("research.yaml", "collectors.apify.reddit_hold"): "contentintel/apify.py",
    ("research.yaml", "collectors.apify.reddit_lane"): "contentintel/apify.py",
}

EXPECTED_UNREAD: dict[str, list[str]] = {}                                              # filled by the sweep's own result when it is reviewed; empty = every key proved


_SCALARS = (dict, list, set, tuple, str, int, float, bool, type(None))


def _transitive(modules):
    """FOLLOW-UP 73 item 14: the named loader modules AND every other contentintel module already loaded (a loader registers into the modules it imports: the gate, the ladder, the ledgers), so what a loader leaves behind is found and put back wherever it landed, not only in its own module."""
    seen, out = set(), []
    for m in list(modules) + [v for k, v in list(sys.modules.items()) if k.startswith("contentintel") and v is not None and hasattr(v, "__dict__")]:
        if id(m) not in seen and m is not sys.modules.get(__name__):
            seen.add(id(m))
            out.append(m)
    return out


def _snapshot(modules):
    import copy
    return [(m, {k: copy.deepcopy(v) for k, v in vars(m).items() if isinstance(v, _SCALARS) and not k.startswith("__")}) for m in modules]


def _restore(saved):
    for module, snap in saved:
        for k, v in snap.items():
            cur = getattr(module, k, None)
            if isinstance(v, (tuple, str, int, float, bool)) or v is None or cur is None or type(cur) is not type(v):
                setattr(module, k, v)                                                           # an immutable value (or a rebound one) is put back by name
            elif isinstance(cur, dict):
                cur.clear(); cur.update(v)
            elif isinstance(cur, list):
                cur[:] = v
            else:
                cur.clear(); cur.update(v)
        for k in [k for k, v in vars(module).items() if isinstance(v, _SCALARS) and not k.startswith("__") and k not in snap]:
            delattr(module, k)                                                                  # a module-level value the loader CREATED is removed again


def _isolated(modules, call):
    """FOLLOW-UP 71 item 14 / 72 item 14: run a PRODUCTION loader (or a whole sweep of one file) that REGISTERS what it reads (a global side effect) without leaving anything behind. COMPLETE restoration: every module-level value of the named
    modules (dict, list, set, tuple AND text, numbers, flags, None) is copied first and put back exactly (a value the loader created is removed), and the process environment is restored as well."""
    import os
    saved = _snapshot(_transitive(modules))
    env = dict(os.environ)
    before = set(sys.modules)
    try:
        return call()
    finally:
        _restore(saved)
        for name in sorted((n for n in set(sys.modules) - before if n.startswith("contentintel.")), reverse=True):          # FOLLOW-UP 74 item 14: a contentintel module a loader imported for the FIRST time during the call was not in the snapshot, so whatever it registered stayed: it is removed again (a later import gives it fresh)
            sys.modules.pop(name, None)
            parent, _dot, child = name.rpartition(".")
            if parent in sys.modules and hasattr(sys.modules[parent], child):
                try:
                    delattr(sys.modules[parent], child)
                except AttributeError:
                    pass
        os.environ.clear()
        os.environ.update(env)


def _services_extra_view(path):
    """What services_extra.yaml decides, read by the PRODUCTION loader (services.load_declared) itself, inside _isolated so the global registry is put back exactly as it was: the names it registered, what it noted, and the registry's own entries for them."""
    from . import services

    def run():
        before = {c["key"] for c in services.CONTROLS}
        notes_before = len(services.NOTES)
        done = services.load_declared(str(path))
        return {"registered": done, "notes": list(services.NOTES[notes_before:]), "new_controls": sorted({c["key"] for c in services.CONTROLS} - before),
                "controls": len(services.CONTROLS), "purposes": list(services.OC.PURPOSES)}
    return _isolated([services, services.OC], run)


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


_OWN_VIEWS = {"_sheets_view": _sheets_view, "_services_extra_view": _services_extra_view, "_collect_methods_view": _collect_methods_view}          # this module's own views, named directly (not by a string)


def _leaves(d, path=()):
    """Every value of the file: a text, number or flag is one leaf; a LIST is a leaf of its own (extended by one entry) AND each of its entries is a leaf (FOLLOW-UP 72 item 14: 'the list is read' did not prove that its entries are, so each entry is changed and loaded again)."""
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _leaves(v, path + (k,))
    elif isinstance(d, list):
        yield path, d
        picks = range(len(d))          # FOLLOW-UP 74 item 14: EVERY entry of a list (the first-three/middle/last sample of v70 let entry 3 of a long list go unproved): the entries of a list share one reading code, and sweeping all of a 400-entry list costs minutes
        for i in picks:
            yield from _leaves(d[i], path + (i,))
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
        loaders = [(_OWN_VIEWS[f] if (m == __name__ and f in _OWN_VIEWS) else getattr(importlib.import_module(m), f)) for m, f in loaders_spec]
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        modules = [importlib.import_module(m) for m, _f in loaders_spec if m != __name__]
        out[fname] = _isolated(modules, lambda: _sweep_file(fname, path, loaders, raw))                  # the whole file's sweep leaves no global behind
    return out


def _sweep_file(fname, path, loaders, raw):
    if True:
        base = [_load(ld, str(path)) for ld in loaders]
        again = [_load(ld, str(path)) for ld in loaders]
        names = [getattr(ld, "__name__", str(ld)) for ld in loaders]
        keep = [i for i, (a, b) in enumerate(zip(base, again)) if a == b]                 # a loader whose own two loads differ (an object address in its output) cannot prove anything
        unstable = [names[i] for i in range(len(loaders)) if i not in keep]
        empty_idx = [i for i in keep if base[i] in ("{}", "[]", "null", "None", "\"\"") or str(base[i]).startswith("ERR:")]          # FOLLOW-UP 73 item 14: by POSITION, not by function name (two loaders both called load_config were dropped together, one for the other's fault)
        empty = [names[i] for i in empty_idx]          # FOLLOW-UP 72 item 14: a loader that gives NOTHING (or fails) on the unchanged file proves nothing
        problems = ([f"loader {n} is UNSTABLE: two loads of the unchanged file differ, so it cannot prove any key" for n in unstable]
                    + [f"loader {n} returns nothing (or raises) on the unchanged file, so it cannot prove any key" for n in empty])
        loaders, base = [loaders[i] for i in keep if i not in empty_idx], [base[i] for i in keep if i not in empty_idx]
        if not loaders:
            return {"keys": len(list(_leaves(raw))), "proved": [], "raw": [], "unread": [], "problems": problems or ["no loader produced output"], "note": "no stable loader output to compare: NOT swept (and this FAILS the audit)"}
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
        return {"keys": len(proved) + len(rawread) + len(unread), "proved": proved, "raw": rawread, "unread": unread, "problems": problems}


def _code_strings(tree):
    """The text constants that are CODE (a call argument, a subscript, a comparison), not a docstring or a comment."""
    import ast
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant):
            docs.add(id(node.body[0].value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


_YAML_LOADS = ("safe_load", "load", "full_load")


def _flow_facts(tree):
    """FOLLOW-UP 76 item 14: what the module's code really does with a loaded yaml, read from the syntax tree with REAL links, not word matching.
    A value has a ROOT: "Y" (it came out of a yaml/json load call) or ("P", function, index) (the index-th parameter of a function). Its chains are (root, keys): `cfg.get("a").get("b")` is (root, ("a", "b")); a simple variable carries its chain, and a variable that is assigned something else LOSES it (a reassigned name proves nothing). A call to a function of this module returns what that function returns (a summary), so `x = section(cfg)` carries the chain through the helper. Only code that can RUN counts: statements under `if False`, after a return or raise, arguments of print(), and private functions nothing reachable refers to are left out.
    Returns (reads, passes, reachable): reads = {(unit, root, keys)}, passes = {(unit, root, keys, callee, index)} where the callee's parameter number `index` receives that chain."""
    import ast
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    params = {name: [a.arg for a in (f.args.posonlyargs + f.args.args)] for name, f in funcs.items()}
    units = {"<module>": tree}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            units[n.name if n.name not in units else f"{n.name}@{n.lineno}"] = n

    def live(node):
        """the statements of a unit that can run, in source order (nested functions are their own units)"""
        out = []

        def block(stmts):
            for st in stmts:
                if isinstance(st, ast.If) and isinstance(st.test, ast.Constant) and not st.test.value:
                    block(st.orelse)
                    continue
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                out.append(st)
                for field in ("body", "orelse", "finalbody"):
                    sub = getattr(st, field, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                        block(sub)
                for h in getattr(st, "handlers", []) or []:
                    block(h.body)
                if isinstance(st, (ast.Return, ast.Raise)):
                    return
        block(node.body)
        return out

    def exprs(stmt):
        """the expression nodes of one statement (nested statements are visited as statements of their own), without print() arguments"""
        stack, got = [stmt], []
        while stack:
            n = stack.pop()
            got.append(n)
            for ch in ast.iter_child_nodes(n):
                if isinstance(ch, (ast.stmt, ast.Lambda)):
                    continue
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print" and ch is not n.func:
                    continue
                stack.append(ch)
        return got

    summaries = {}                                                                             # function -> {(root, keys)} it returns

    def chains_of(node, env):
        if isinstance(node, ast.Name):
            return set(env.get(node.id, ()))
        if isinstance(node, ast.BoolOp):
            return set().union(*[chains_of(v, env) for v in node.values])
        if isinstance(node, ast.IfExp):
            return chains_of(node.body, env) | chains_of(node.orelse, env)
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr in _YAML_LOADS and isinstance(f.value, ast.Name) and f.value.id in ("yaml", "json"):
                return {("Y", ())}
            if isinstance(f, ast.Attribute) and f.attr in ("get", "pop", "setdefault") and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                return {(r, k + (node.args[0].value,)) for r, k in chains_of(f.value, env)}
            if isinstance(f, ast.Name) and f.id in funcs:
                out = set()
                for r, k in summaries.get(f.id, ()):
                    if isinstance(r, tuple) and r[0] == "P" and r[1] == f.id:
                        a = node.args[r[2]] if r[2] < len(node.args) else None
                        if a is not None:
                            out |= {(r2, k2 + k) for r2, k2 in chains_of(a, env)}
                    elif r == "Y":
                        out.add((r, k))
                return out
            return set()
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            return {(r, k + (node.slice.value,)) for r, k in chains_of(node.value, env)}
        return set()

    def run_unit(name, node, record):
        env = {}
        if name != "<module>":
            ps = [a.arg for a in (node.args.posonlyargs + node.args.args)]
            for idx, pn in enumerate(ps):
                if pn not in ("self", "cls"):
                    env[pn] = {(("P", node.name, idx), ())}
        returns = set()
        for st in live(node):
            for e in exprs(st):
                if isinstance(e, ast.Call):
                    for r, k in chains_of(e, env):
                        record("read", name, r, k)
                    if isinstance(e.func, ast.Name) and e.func.id in funcs:
                        g = e.func.id
                        for idx, a in enumerate(e.args):
                            for r, k in chains_of(a, env):
                                record("pass", name, r, k, g, idx)
                        for kw in e.keywords:
                            if kw.arg in params.get(g, []):
                                for r, k in chains_of(kw.value, env):
                                    record("pass", name, r, k, g, params[g].index(kw.arg))
                elif isinstance(e, ast.Subscript):
                    for r, k in chains_of(e, env):
                        record("read", name, r, k)
                elif isinstance(e, ast.Compare) and isinstance(e.left, ast.Constant) and isinstance(e.left.value, str) and any(isinstance(o, (ast.In, ast.NotIn)) for o in e.ops) and e.comparators:
                    for r, k in chains_of(e.comparators[0], env):
                        record("read", name, r, k + (e.left.value,))
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                got = chains_of(st.value, env)
                if got:
                    env[st.targets[0].id] = got
                else:
                    env.pop(st.targets[0].id, None)                                            # reassigned to something that is not a chain: the name proves nothing any more
            elif isinstance(st, ast.Assign):
                for t in st.targets:
                    for nn in ast.walk(t):
                        if isinstance(nn, ast.Name):
                            env.pop(nn.id, None)
            if isinstance(st, ast.Return) and st.value is not None:
                returns |= chains_of(st.value, env)
        return returns

    for _ in range(3):                                                                         # summaries settle in a few rounds (helpers calling helpers)
        for fname_, fnode in funcs.items():
            summaries[fname_] = run_unit(fname_, fnode, lambda *a: None)
    reads, passes = set(), set()

    def record(kind, unit, r, k, g=None, idx=None):
        if kind == "read":
            reads.add((unit, r, k))
        else:
            passes.add((unit, r, k, g, idx))
    for uname, unode in units.items():
        run_unit(uname, unode, record)
    # reachability: the module's own code and every PUBLIC function are roots; a private function counts only when a reachable unit names it
    names_in = {}
    for uname, unode in units.items():
        names_in[uname] = {n.id for n in ast.walk(unode) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} | {n.attr for n in ast.walk(unode) if isinstance(n, ast.Attribute)}
    reach = {"<module>"} | {u for u in units if u != "<module>" and not u.split("@")[0].startswith("_")}
    changed = True
    while changed:
        changed = False
        for u in list(reach):
            for nm in names_in.get(u, ()):
                if nm in units and nm not in reach:
                    reach.add(nm)
                    changed = True
    reads = {x for x in reads if x[0] in reach}
    passes = {x for x in passes if x[0] in reach}
    return reads, passes, reach


def _flow_proves(tree, parts):
    """FOLLOW-UP 76 item 14: the dotted path is READ, with every hop linked: a read of exactly these keys out of a loaded yaml; or the first keys are read out of the load and HANDED to a function of this module as an argument, and THAT function (through its own parameter, again exactly, again through further helpers) reads the rest, in this order. Unrelated variables, dead or unreachable code, print() arguments, reassigned names and keys read in the wrong order prove nothing."""
    reads, passes, _reach = _flow_facts(tree)
    want = tuple(parts)

    def in_func(g, idx, rest, depth):
        if not rest or depth > 6:
            return False
        root = ("P", g, idx)
        if any(r == root and k == rest for _u, r, k in reads):
            return True
        return any(r == root and k == rest[:len(k)] and len(k) < len(rest) and in_func(h, m, rest[len(k):], depth + 1) for _u, r, k, h, m in passes)
    if any(r == "Y" and k == want for _u, r, k in reads):
        return True
    return any(r == "Y" and k == want[:len(k)] and len(k) < len(want) and in_func(h, m, want[len(k):], 1) for _u, r, k, h, m in passes)


def raw_read_problems(root=ROOT):
    """FOLLOW-UP 72 item 14: a RAW_READS claim is proved from the module's SYNTAX TREE, not by finding words in its text: the named file must (1) have the yaml's file name as a code constant (not a comment or docstring) and (2) read the key's last
    word out of a mapping (.get, a subscript or an `in` test). A comment that mentions the key, or a docstring, no longer proves anything."""
    import ast
    bad = []
    for (fname, dotted), source in RAW_READS.items():
        try:
            tree = ast.parse((Path(root) / source).read_text(encoding="utf-8"))
        except (OSError, SyntaxError) as exc:
            bad.append(f"{fname}:{dotted}: {source} cannot be read as code ({exc.__class__.__name__})")
            continue
        parts = dotted.split(".")
        if not any(c == fname or c.endswith("/" + fname) for c in _code_strings(tree)):          # FOLLOW-UP 73 item 14: the EXACT name as a code constant (a longer name that merely contains it, 'old_quality.yaml.bak', proves nothing)
            bad.append(f"{fname}:{dotted} is not read in {source}: the yaml's name is not a code constant there")
        elif not _flow_proves(tree, parts):
            bad.append(f"{fname}:{dotted} is not read in {source}: the path {'.'.join(parts)} is not read as an ORDERED chain of keys (.get or [] out of one another, directly or through a variable) anywhere in its code; every word must be read in that order, not only found")
    return bad


NOT_AUDITED = {}                                                                         # root-level yaml the sweep does not load key by key: name -> the reason and where it is covered (none today: all 23 are swept)


def coverage_problems(root=ROOT):
    """FOLLOW-UP 71 item 14: a yaml file the sweep does not know is NOT a pass. A *.yaml in the repository root that has no loader entry (and no written reason in NOT_AUDITED) is a NEW file nobody proved read; a LOADERS file that is missing is a deleted or renamed one. Both fail the audit."""
    root = Path(root)
    present = {p.name for p in root.glob("*.yaml")}
    out = [f"{n} is a yaml file with NO loader entry in config_audit.LOADERS: its keys were never proved read (add it, or list it in NOT_AUDITED with the reason)" for n in sorted(present - set(LOADERS) - set(NOT_AUDITED))]
    out += [f"{n} is listed in config_audit.LOADERS but the file is missing: it was deleted or renamed and the sweep skipped it" for n in sorted(set(LOADERS) - present)]
    return out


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
    problems = list(problems) + [f"{f}: {p}" for f, r in sorted(result.items()) for p in r.get("problems", [])]          # an unstable or empty loader is a PROBLEM, not a skipped file
    ok = not unread and not problems
    return (f"CONFIG AUDIT RESULT: {'PASSED' if ok else 'FAILED'}: {files} yaml file(s) checked, {keys} key(s): {proved} proved read by a loader (changing it changed what the loader decided), {raw} read from the parsed file by a named module, "
            f"{unread} NOT READ by any code; {len(problems)} raw-read claim(s) that the named module does not support" + ("" if ok else " (the build must not claim these settings work until they are wired)"))


def main():
    result = sweep()
    problems = raw_read_problems() + coverage_problems()                                # FOLLOW-UP 70/71 item 14: a RAW_READS claim that the named module does not back up, and a yaml file the sweep does not cover, fail the audit too
    print(verdict_line(result, problems))
    for line in summary_lines(result):
        print(line)
    problems = problems + [f"{f}: {p}" for f, r in sorted(result.items()) for p in r.get("problems", [])]
    for line in problems:
        print(f"config sweep: !! {line}")
    return 1 if (any(r["unread"] for r in result.values()) or problems) else 0


if __name__ == "__main__":
    raise SystemExit(main())
