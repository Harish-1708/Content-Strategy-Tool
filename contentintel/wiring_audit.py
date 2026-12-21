"""FOLLOW-UP 60 item 10: AUDIT-VS-LIVE. The in-use audit was static (files exist). This one answers, for every module of the package, two questions and joins them:
  1. WIRED? Is there a live caller: another module of the package that imports it, or a workflow that runs `python -m contentintel.<module>`? (Imports from tests/ do not count: a module only tests call is
     reported TEST-ONLY.) The first caller is printed as file:line.
  2. LIVE? For the features that leave a trace in data/ when a live run used them, is that trace there, and from when? (FEATURE_TRACES below: file -> what wrote it.) No trace is not a failure: it says
     "no live evidence yet", which is what a feature that has not run on GitHub looks like.
Read-only; run by the In-use audit workflow; exit code 1 only for a TEST-ONLY module that is not on the owner's allow-list (wiring_allow.txt, one module per line with a reason after '#')."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "contentintel"
FEATURE_TRACES = {                                                                  # module -> (trace file under data/, what a live run writes there)
    "route_ladder": ("_shared/apify_runs.json", "every Apify read of a run (feature, actor, reason, asked, read)"),
    "yield_ledger": ("_shared/yield_ledger.json", "kept per asked, per source"),
    "embeddings": ("_shared/embeddings.json", "the cached text vectors and the token count"),
    "catalogue_archive": ("{brand}/archive.json", "products that left the feed"),
    "gap_matrix": ("{brand}/extras/decisions_cache.json", "the owner's Use/Skip read from the Sheet"),
    "method_rollup": ("{brand}/extras/decisions_cache.json", "the Decision column the Methods tab counts"),
    "inspiration": ("_shared/inspiration.json", "the references judged and kept"),
}


def _modules():
    """FOLLOW-UP 70 items 16 and 18: EVERY module of the package, subpackages included (ai/, observatory/): a dotted name like ai.router (the old audit globbed only the top-level files, so 40+ modules were never audited)."""
    return sorted(".".join(p.relative_to(PKG).with_suffix("").parts) for p in PKG.rglob("*.py") if p.stem != "__init__" and "__pycache__" not in p.parts)


_AST = {}


def _trees():
    """FOLLOW-UP 71 items 16/18: every production file PARSED once (ast), tests apart: {rel_path: (tree, is_test)}; a file that does not parse is skipped (and said by main)."""
    import ast
    if not _AST:
        for path, is_test in [(p, False) for p in PKG.rglob("*.py") if "__pycache__" not in p.parts] + [(p, True) for p in (ROOT / "tests").rglob("*.py")]:
            try:
                _AST[path] = (ast.parse(path.read_text(encoding="utf-8", errors="ignore")), is_test)
            except (SyntaxError, OSError, ValueError):
                continue
    return _AST


def _dotted(path):
    """contentintel/ai/router.py -> 'ai.router' (a module of the package) or '' for a file outside it."""
    try:
        return ".".join(path.relative_to(PKG).with_suffix("").parts)
    except ValueError:
        return ""


def _resolve(path, level, module):
    """The dotted package-module a `from <dots><module> import` points at, or None when it points outside the package."""
    here = _dotted(path).split(".")[:-1]
    if level:
        base = here[: len(here) - (level - 1)] if level - 1 <= len(here) else []
        return ".".join(base + ([module] if module else []))
    if module == "contentintel":
        return ""
    if module and module.startswith("contentintel."):
        return module[len("contentintel."):]
    return None


def _uses(path, tree, mods, lines=None):
    """What ONE file USES of the package, by AST: {(module, attr or None)} where attr None means 'the module itself is used' (called or read through an attribute). An import that nothing uses yields nothing."""
    import ast
    bind_mod, bind_sym, out = {}, {}, set()
    lines = {} if lines is None else lines
    short_files = {m.rsplit('.', 1)[-1] + '.py': m for m in mods}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = _resolve(path, node.level, node.module or "")
            if base is None:
                continue
            for a in node.names:
                full = (base + "." + a.name).strip(".")
                if full in mods:
                    bind_mod[a.asname or a.name] = full
                elif base in mods:
                    bind_sym[a.asname or a.name] = (base, a.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("contentintel."):
                    full = a.name[len("contentintel."):]
                    if full in mods:
                        bind_mod[a.asname or a.name.split(".")[-1]] = full
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bind_mod:
            out.add((bind_mod[node.value.id], node.attr))
            out.add((bind_mod[node.value.id], None))
            lines.setdefault(bind_mod[node.value.id], node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in bind_sym:
            out.add(bind_sym[node.id])
            out.add((bind_sym[node.id][0], None))
            lines.setdefault(bind_sym[node.id][0], node.lineno)
        elif isinstance(node, ast.Call):                                                              # importlib.import_module("contentintel.x") / __import__("contentintel.x")
            fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if fn in ("import_module", "__import__") and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.startswith("contentintel."):
                m = node.args[0].value[len("contentintel."):]
                if m in mods:
                    out.add((m, None))
                    lines.setdefault(m, node.lineno)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in short_files and _dotted(path) != short_files[node.value]:      # a script launched by its file name in its own environment (Path(...) / "x_twscrape_check.py")
            out.add((short_files[node.value], None))
            lines.setdefault(short_files[node.value], node.lineno)
        elif isinstance(node, (ast.List, ast.Tuple)):                                                 # ["python", "-m", "contentintel.x"]
            els = node.elts
            for k in range(len(els) - 1):
                a, b = els[k], els[k + 1]
                if isinstance(a, ast.Constant) and a.value == "-m" and isinstance(b, ast.Constant) and isinstance(b.value, str) and b.value.startswith("contentintel."):
                    m = b.value[len("contentintel."):]
                    if m in mods:
                        out.add((m, None))
                        lines.setdefault(m, node.lineno)
    return out


def _workflow_modules(mods):
    """Modules a workflow RUNS: `python -m contentintel.x` in a run: line (comment text is stripped first, so a mention in a comment is not a caller). {module: (file, line)}."""
    found = {}
    for p in sorted((ROOT / ".github").rglob("*.yml")):
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            code = re.sub(r"(^|\s)#.*$", "", line)
            for m in re.finditer(r"-m\s+contentintel\.([\w.]+)", code):
                if m.group(1) in mods:
                    found.setdefault(m.group(1), (str(p.relative_to(ROOT)), n))
    return found


_CACHE = {}


def _usage():
    """The whole call-site picture, computed ONCE per audit: {module: {'prod': [(file, line)], 'test': [(file, line)]}} and the used (module, attr) sets split into production and tests."""
    if _CACHE:
        return _CACHE
    trees = _trees()
    mods = set(_modules())
    prod_use, test_use = {}, {}
    first_prod, first_test = {}, {}
    for path, (tree, is_test) in trees.items():
        own = _dotted(path)
        lines = {}
        for m, attr in _uses(path, tree, mods, lines):
            if m == own:
                continue
            (test_use if is_test else prod_use).setdefault(m, set()).add(attr)
            (first_test if is_test else first_prod).setdefault(m, f"{path.relative_to(ROOT)}:{lines.get(m, 1)}")
    wf = _workflow_modules(mods)
    for m, (f, n) in wf.items():
        prod_use.setdefault(m, set()).add(None)
        first_prod[m] = f"{f}:{n}"
    _CACHE.update({"prod": prod_use, "test": test_use, "first_prod": first_prod, "first_test": first_test, "wf": wf})
    return _CACHE


def callers(name):
    """([(file, line)] live callers, [(file, line)] test-only callers) of one module by AST call-site proof: a production file that imports it AND uses it (a call, an attribute, a symbol passed on), or a workflow that runs `python -m contentintel.<module>` (comments and quoted mentions do not count)."""
    u = _usage()
    def where(table):
        w = table.get(name)
        return [(w.split(":")[0], int(w.split(":")[1]) if ":" in w else 1)] if w else []
    return where(u["first_prod"]) if name in u["prod"] else [], where(u["first_test"]) if name in u["test"] else []


_TEXTS = []
_DEFAULT_ALLOWED_DYNAMIC = ("main",)


def _all_defs():
    """Top-level functions, classes and class methods of every production module, by AST: [(module, qualified name, kind, simple name)]."""
    import ast
    out = []
    for path, (tree, is_test) in _trees().items():
        if is_test:
            continue
        mod = _dotted(path)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((mod, node.name, "FUNCTION", node.name))
            elif isinstance(node, ast.ClassDef):
                out.append((mod, node.name, "CLASS", node.name))
                bases = {getattr(b, "id", getattr(b, "attr", "")) for b in node.bases}
                hook = bool(bases & {"HTMLParser", "BaseHTTPRequestHandler", "Thread", "Enum", "JSONEncoder", "HTTPRedirectHandler"})          # methods the standard library calls by name (handle_starttag, do_GET, log_message, run)
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and not (hook and (sub.name.startswith(("handle_", "do_")) or sub.name in ("log_message", "run", "default", "redirect_request"))):
                        out.append((mod, f"{node.name}.{sub.name}", "METHOD", sub.name))
    return out


def _name_uses():
    """{simple name: (production uses, test uses)} counted from the AST (a Name load or an Attribute access anywhere), never from words in comments or strings. A definition is not a use. Used for METHODS (the type of the receiver is not known to a static read) and for the dynamic uses of any name."""
    import ast
    from collections import Counter
    prod, test = Counter(), Counter()
    for path, (tree, is_test) in _trees().items():
        c = test if is_test else prod
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                c[node.id] += 1
            elif isinstance(node, ast.Attribute):
                c[node.attr] += 1
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("getattr", "hasattr", "setattr") and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                c[node.args[1].value] += 1                                                         # getattr(obj, "name"): a real dynamic use
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    c[a.name] += 1                                                                    # `from .x import name as _alias`: the alias is used under another name, the import is the reference
            elif isinstance(node, ast.ClassDef):
                for b in node.bases:
                    if isinstance(b, ast.Name):
                        c[b.id] += 1
    wf = "\n".join(re.sub(r"(^|\s)#.*$", "", l) for p in (ROOT / ".github").rglob("*.yml") for l in p.read_text(encoding="utf-8", errors="ignore").splitlines())
    for w in re.findall(r"[A-Za-z_]\w*(?=\()", wf):                                                 # a function CALLED in a workflow's inline python: name(...)
        prod[w] += 1
    return prod, test


def _qualified_uses():
    """FOLLOW-UP 72 item 16: QUALIFIED use of module-level functions and classes, resolved by the AST to the module that DEFINES them. Returns (prod_cross, prod_inside, test_any): the (module, name) pairs reached from ANOTHER production module (an import of that name from that module, or `module.name`), the {(module, name): count} of uses inside the defining module itself (a use inside its own body is recursion, not a caller; the count is of uses OUTSIDE that body), and the pairs tests reach. Two modules that define a function of the same name no longer cover for each other (a bare name count did)."""
    import ast
    mods = set(_modules())
    cross, inside, tst = set(), {}, set()
    for path, (tree, is_test) in _trees().items():
        own = _dotted(path)
        tops = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        for m, attr in _uses(path, tree, mods):
            if attr and m != own:
                (tst if is_test else cross).add((m, attr))
        if own and not is_test:
            in_body = {}
            for name, fn in tops.items():
                in_body[name] = sum(1 for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id == name)
            total = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in tops:
                    total[node.id] = total.get(node.id, 0) + 1
            for name, t in total.items():
                inside[(own, name)] = t - in_body.get(name, 0)
    return cross, inside, tst


_DYN = {}


def _dynamic_names():
    """{name: n} used by getattr/hasattr/setattr("name") in production or called by name in a workflow's inline python."""
    import ast
    if not _DYN:
        _DYN["__init__"] = 0
        for path, (tree, is_test) in _trees().items():
            if is_test:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("getattr", "hasattr", "setattr") and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    _DYN[node.args[1].value] = _DYN.get(node.args[1].value, 0) + 1
        wf = "\n".join(re.sub(r"(^|\s)#.*$", "", l) for p in (ROOT / ".github").rglob("*.yml") for l in p.read_text(encoding="utf-8", errors="ignore").splitlines())
        for w in re.findall(r"[A-Za-z_]\w*(?=\()", wf):
            _DYN[w] = _DYN.get(w, 0) + 1
    return _DYN


def dead_functions():
    """FOLLOW-UP 72 item 16: QUALIFIED dead detection. A module-level function or class is used when production code reaches it BY ITS MODULE (an import of that name from that module, `module.name`, or a use inside the module outside its own body) or by a dynamic getattr/workflow call of its name; a bare word shared with another module's function no longer counts. A METHOD is judged by its name (the receiver's type is not known statically). [(module, qualified name, kind, 'TEST-ONLY' | 'UNUSED')]."""
    prod, test = _name_uses()
    cross, inside, qtest = _qualified_uses()
    dyn = _dynamic_names()
    out = []
    for mod, qual, kind, simple in _all_defs():
        if simple.startswith("__") or simple in _DEFAULT_ALLOWED_DYNAMIC or simple.startswith("test_"):
            continue
        if kind == "METHOD":
            used, was_test = prod[simple] > 0, test[simple] > 0
        else:
            q = (mod, simple)
            used = dyn.get(simple, 0) > 0 or q in cross or inside.get(q, 0) > 0
            was_test = q in qtest or test[simple] > 0
        if not used:
            out.append((mod, qual, kind, "TEST-ONLY" if was_test else "UNUSED"))
    return out


def allowed():
    try:
        return {l.split("#")[0].strip() for l in (ROOT / "wiring_allow.txt").read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip()}
    except OSError:
        return set()


def trace(name, data_dir=None):
    """(path, modified-iso) of the newest trace file the feature leaves in data/, or None."""
    spec = FEATURE_TRACES.get(name)
    data = Path(data_dir or ROOT / "data")
    if not spec:
        return None
    best = None
    for brand in ([p.name for p in data.iterdir() if p.is_dir() and not p.name.startswith("_")] if data.is_dir() else []) if "{brand}" in spec[0] else [""]:
        f = data / spec[0].replace("{brand}", brand)
        if f.is_file():
            m = f.stat().st_mtime
            if best is None or m > best[1]:
                best = (str(f.relative_to(data)), m)
    if not best:
        return None
    import datetime as dt
    return best[0], dt.datetime.fromtimestamp(best[1], dt.timezone.utc).strftime("%Y-%m-%d")


_WRITE_ATTRS = {"write_text", "write_bytes", "dump", "write", "replace", "rename", "writelines", "append_text"}


def _is_write_call(node):
    """A call that WRITES: .write_text/.dump/.write/.replace(...), open(..., 'w'/'a'/'x'), or a helper whose name says save, write, dump or append."""
    import ast
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
    if name in _WRITE_ATTRS or any(w in name.lower() for w in ("save", "write", "dump", "persist")):
        return True
    if name == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str) and any(c in node.args[1].value for c in "wax"):
        return True
    return False


def _derived_trace_names(name):
    """FOLLOW-UP 72 item 18: REAL WRITER ATTRIBUTION. A module is the writer of a .json/.jsonl file only when that file name is quoted in a function (or at module level) that also WRITES (write_text, dump, open for writing, a save/write helper). A file name quoted only where the module READS it (another module's output) no longer makes it a writer. The old rule counted every quoted name, so readers were audited as writers. {file name}."""
    import ast
    path = PKG.joinpath(*name.split(".")).with_suffix(".py")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, SyntaxError, ValueError):
        return set()
    consts = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"[A-Za-z0-9_\-]+\.jsonl?", node.value) and not node.value.startswith(("test_", "tmp")):
            consts[node.value] = node.value
    if not consts:
        return set()
    # module-level string constants (FILE = "x.json") are bound to a name that a writing function then uses
    bound = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value in consts:
            for t in node.targets:
                if isinstance(t, ast.Name):
                    bound[t.id] = node.value.value
    found = set()
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [tree]
    for sc in scopes:
        body_nodes = list(ast.walk(sc)) if sc is not tree else [n for top in tree.body if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in ast.walk(top)]
        if not any(_is_write_call(n) for n in body_nodes):
            continue
        for n in body_nodes:
            if isinstance(n, ast.Constant) and n.value in consts:
                found.add(n.value)
            elif isinstance(n, ast.Name) and n.id in bound:
                found.add(bound[n.id])
    return found


def trace_content(name, data_dir=None):
    """(relative path, modified iso, entries) of the newest data file the module leaves, with its CONTENT counted (a file that exists but is empty is not a trace); None when there is none."""
    import json
    data = Path(data_dir or ROOT / "data")
    if not data.is_dir():
        return None
    names = set()
    if name in FEATURE_TRACES:
        names.add(Path(FEATURE_TRACES[name][0]).name)
    names |= _derived_trace_names(name)
    best = None
    for fn in names:
        for f in data.rglob(fn):
            try:
                if not f.is_file() or f.stat().st_size < 3:
                    continue
                body = json.loads(f.read_text(encoding="utf-8")) if f.suffix == ".json" else [l for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
            except (OSError, ValueError):
                continue
            n = len(body) if isinstance(body, (list, dict)) else 1
            if n and (best is None or f.stat().st_mtime > best[3]):
                best = (str(f.relative_to(data)), None, n, f.stat().st_mtime)
    if not best:
        return None
    import datetime as dt
    return best[0], dt.datetime.fromtimestamp(best[3], dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ"), best[2]


def trace_counts(rows, data_dir=None):
    """FOLLOW-UP 72 item 18: (traced, untraced, measured). `measured` is False when this checkout has no data/ folder: then nothing can be said about traces (NOT MEASURED), and it is never read as 'all traced'."""
    claimed = [r[0] for r in rows if r[0] in FEATURE_TRACES or _derived_trace_names(r[0])]
    traced = [n for n in claimed if trace_content(n, data_dir)]
    return traced, [n for n in claimed if n not in traced], (Path(data_dir or ROOT / "data")).is_dir()


def trace_summary(rows, data_dir=None):
    """One line: how many modules that WRITE a data file have a real trace (content, not only a file date) in data/, and which have none yet. Read-only."""
    claimed = [r[0] for r in rows if r[0] in FEATURE_TRACES or _derived_trace_names(r[0])]
    traced = [n for n in claimed if trace_content(n, data_dir)]
    untraced = [n for n in claimed if n not in traced]
    return (f"wiring audit (live traces, content checked): {len(traced)} traced, {len(untraced)} untraced of {len(claimed)} module(s) that write a data file ({len(FEATURE_TRACES)} registered explicitly, the rest registered from their own source); "
            f"untraced: {', '.join(untraced[:40]) or 'none'}" + (" (no data/ folder in this checkout: the live runs supply the traces)" if not (Path(data_dir or ROOT / 'data')).is_dir() else ""))


def audit(data_dir=None):
    _AST.clear(); _CACHE.clear(); _DYN.clear(); del _TEXTS[:]                                                    # the files are parsed once PER AUDIT (a test may point ROOT and PKG elsewhere)
    rows, bad = [], []
    ok_test = allowed()
    for name in _modules():
        live, tests = callers(name)
        if live:
            verdict = "WIRED"
        elif tests:
            verdict = "TEST-ONLY" if name not in ok_test else "TEST-ONLY (allowed by the owner)"
            if name not in ok_test:
                bad.append(name)
        else:
            verdict = "ORPHAN" if name not in ok_test else "ORPHAN (allowed by the owner)"
            if name not in ok_test and name not in ("__main__",):
                bad.append(name)
        t = trace(name, data_dir) if name in FEATURE_TRACES else None
        rows.append((name, verdict, f"{live[0][0]}:{live[0][1]}" if live else "-", (f"live evidence: {t[0]} ({t[1]})" if t else ("no live evidence yet" if name in FEATURE_TRACES else "no trace file by design"))))
    return rows, bad


def _function_entries():
    """FOLLOW-UP 72 item 16: every `function: module.name  # ... (owner: X ...) [expires: YYYY-MM-DD]` line of wiring_allow.txt: {name: (owner or '', expiry or '')}."""
    out = {}
    try:
        text = (ROOT / "wiring_allow.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for l in text:
        if not l.startswith("function:"):
            continue
        head, _, note = l.partition("#")
        o = re.search(r"owner:\s*([\w.-]+)", note)
        e = re.search(r"expires:\s*(\d{4}-\d{2}-\d{2})", note)
        out[head.split(":", 1)[1].strip()] = (o.group(1) if o else "", e.group(1) if e else "")
    return out


def allowed_functions():
    """wiring_allow.txt lines of the form `function: module.name  # owner, reason [expires: date]` keep a TEST-ONLY/UNUSED definition on the list and make the verdict PARTLY (never green)."""
    return set(_function_entries())


def allow_list_problems(dead, today=None):
    """FOLLOW-UP 72 item 16: what is wrong with the allow-list itself: an entry with no owner, no expiry or an EXPIRED one (the owner must decide again), and a STALE entry (it names a definition that is no longer dead, or no longer exists: remove the line). [str]."""
    import datetime as dt
    today = today or dt.date.today().isoformat()
    names = {f"{d[0]}.{d[1]}" for d in dead}
    probs = []
    for name, (owner, exp) in sorted(_function_entries().items()):
        if not owner:
            probs.append(f"{name}: no owner on its allow-list line")
        if not exp:
            probs.append(f"{name}: no expiry on its allow-list line (add [expires: YYYY-MM-DD])")
        elif exp < today:
            probs.append(f"{name}: its allow-list entry EXPIRED on {exp}: wire it, delete it, or renew it with a new date (the owner decides)")
        if name not in names:
            probs.append(f"{name}: STALE allow-list entry: it is no longer an unused or test-only definition (wired, renamed or deleted): remove the line")
    return probs


def main(argv=None):
    rows, bad = audit()
    wired = sum(1 for r in rows if r[1] == "WIRED")
    print(f"wiring audit (audit vs live, subpackages included, AST call sites, not mentions): {len(rows)} module(s): {wired} WIRED to a live caller, {len(bad)} TEST-ONLY or ORPHAN without an owner allow-list entry")
    for name, verdict, caller, ev in rows:
        if verdict != "WIRED" or name in FEATURE_TRACES:
            print(f"  {name} | {verdict} | caller {caller} | {ev}")
    dead = dead_functions()
    okf = allowed_functions()
    unlisted = [d for d in dead if f"{d[0]}.{d[1]}" not in okf]
    to = [d for d in dead if d[3] == "TEST-ONLY"]
    print(f"wiring audit (functions, classes and methods): {len(dead)} definition(s) are used by no production code or workflow: {len(to)} only tests use (NOT built), {len(dead) - len(to)} nothing uses; {len(dead) - len(unlisted)} of them are on the owner's allow list")
    for mod, qual, kind, how in dead:
        print(f"  {how} {kind}: {mod}.{qual}" + ("  (allowed by the owner)" if f"{mod}.{qual}" in okf else ""))
    for name in bad:
        print(f"  NOT WIRED: {name}: no module or workflow calls it (tests do not count). Wire it, delete it, or list it in wiring_allow.txt with a reason.")
    probs = allow_list_problems(dead)
    for pr in probs:
        print(f"  ALLOW-LIST: {pr}")
    tr = trace_summary(rows)
    print(tr)
    if bad or unlisted or probs:
        print(f"wiring audit RESULT: FAILED: {len(bad)} module(s) and {len(unlisted)} definition(s) that production never uses and the owner has not allowed (wire them, delete them, or list them in wiring_allow.txt with owner and expiry), and {len(probs)} problem(s) with the allow-list itself (expired, stale, no owner or no expiry)")
        return 1
    traced, untraced, measured = trace_counts(rows)
    if measured and untraced:
        print(f"::warning::wiring audit PARTLY: {len(untraced)} module(s) that write a data file have NO live trace (content) in data/: {', '.join(untraced[:12])}")
    if dead:
        print(f"::warning::wiring audit PARTLY: {len(dead)} definition(s) are NOT built ({len(to)} only tests use, {len(dead) - len(to)} nothing uses); each is owner-allowed with an unexpired date")
        print(f"wiring audit RESULT: PARTLY: every module is wired, but {len(dead)} owner-allowed definition(s) ({len(to)} test-only, {len(dead) - len(to)} unused) are NOT built and each carries an owner and an expiry date{(f"; also {len(untraced)} module(s) that write a data file have no live trace" if measured and untraced else "")}: not green until they are wired or deleted; an expired or stale entry turns this into FAILED")
        return 0
    if not measured:
        print("wiring audit RESULT: PARTLY: every module is wired and every definition is used, but this checkout has no data/ folder, so the live traces are NOT MEASURED")
        return 0
    if untraced:
        print(f"wiring audit RESULT: PARTLY: every module is wired and every definition is used, but {len(untraced)} of {len(traced) + len(untraced)} module(s) that write a data file have no live trace (a wired feature that never wrote its file on GitHub is not proven): not green until each has a trace")
        return 0
    print("wiring audit RESULT: PASSED: every module is wired and every function, class and method is used by production code or a workflow")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else []))
