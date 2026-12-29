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
    # ANSWERS I12 (29 Dec 2026: the 10 'untraced' modules all have a live caller; their real data files were not the ones the audit looked for): the file each one's live run really leaves in data/
    "collectors": ("_shared/collector_health.json", "every Collect read's route health (Collect writes it through the store, so the audit could not see it from collectors.py)"),
    "voice": ("{brand}/extras/voice.json", "the brand's kept audience voice (written through the store's helper)"),
}
REPO_TRACES = {                                                                     # ANSWERS I12: module -> (trace file in the REPOSITORY, not under data/, what a live run writes there)
    "formulas": ("contentintel/data/formulas/VERSION.json", "which commit each formula file came from (Creative intelligence commits it)"),
}
ELSEWHERE_NAMES = {                                                                 # ANSWERS I12: files a module writes that never go to data/ BY DESIGN: their trace is the run's artifact or a temporary folder, so they are not counted as missing in data/
    "read-log.jsonl": "the run's debug artifact (debug/<site>/read-log.jsonl; both debug files of 28 Dec hold one)",
    "engine-proof.json": "the Stage tools engine-proof-debug artifact",
    "-network.json": "the Collect recon debug folder",
    "-page-data.json": "the Collect recon debug folder",
    "-props.json": "the rendered storyboard artifact (out/storyboard/, Batch 3 tools)",
    "-remotion-credits.json": "the rendered storyboard artifact (out/storyboard/, Batch 3 tools)",
    "-credits.json": "the rendered storyboard artifact (out/storyboard/, Batch 3 tools)",
    "plan.json": "a temporary folder deleted when the last30days read ends",
    "audio_minutes.json": "data/_shared, but only after a call to Groq Whisper; Cloudflare Whisper is first in the measured order, so no file until Groq is needed",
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


def _uses(path, tree, mods, lines=None, scan=None):
    """What ONE file USES of the package, by AST: {(module, attr or None)} where attr None means 'the module itself is used' (called or read through an attribute). An import that nothing uses yields nothing."""
    import ast
    bind_mod, bind_sym, out = {}, {}, set()
    lines = {} if lines is None else lines
    short_files = {m.rsplit('.', 1)[-1] + '.py': m for m in mods}
    chain = {}                                                                                      # FOLLOW-UP 76 item 16: SCOPE-AWARE binding. id(node) -> the functions that enclose it, innermost first. A name bound to one module in function A and to ANOTHER module in function B (observatory.social_profiles.build_reader vs review_sniff.build_reader in reviews_cli.py) is read in each scope against ITS OWN binding only; the old file-wide table credited both modules at every read.

    def _annotate(node, funcs):
        chain[id(node)] = funcs
        inner = (node,) + funcs if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) else funcs
        for ch in ast.iter_child_nodes(node):
            _annotate(ch, inner)

    _annotate(tree, ())

    def _scope_of(node):
        f = chain.get(id(node), ())
        return id(f[0]) if f else None

    def _bind(table, name, scope, value):
        table.setdefault(name, {}).setdefault(scope, set()).add(value)

    def _look(table, name, node):
        by_scope = table.get(name)
        if not by_scope:
            return ()
        for f in chain.get(id(node), ()):
            if id(f) in by_scope:
                return by_scope[id(f)]
        return by_scope.get(None, ())

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = _resolve(path, node.level, node.module or "")
            if base is None:
                continue
            for a in node.names:
                full = (base + "." + a.name).strip(".")
                if full in mods:
                    _bind(bind_mod, a.asname or a.name, _scope_of(node), full)
                elif base in mods:
                    _bind(bind_sym, a.asname or a.name, _scope_of(node), (base, a.name))
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("contentintel."):
                    full = a.name[len("contentintel."):]
                    if full in mods:
                        _bind(bind_mod, a.asname or a.name.split(".")[-1], _scope_of(node), full)
    for node in (ast.walk(tree) if scan is None else scan):                                           # FOLLOW-UP 73 item 16: `scan` limits the READING to one definition's nodes while the import bindings come from the whole file
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bind_mod:
            for bm in _look(bind_mod, node.value.id, node):
                out.add((bm, node.attr))
                out.add((bm, None))
                lines.setdefault(bm, node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in bind_mod:
            for bm in _look(bind_mod, node.id, node):                                                              # FOLLOW-UP 74 item 16: a module handed on as a VALUE (getattr(mod, "name"), a list of modules) is used too: its importer must show in the use graph
                out.add((bm, None))
                lines.setdefault(bm, node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in bind_sym:
            for bs in _look(bind_sym, node.id, node):
                out.add(bs)
                out.add((bs[0], None))
                lines.setdefault(bs[0], node.lineno)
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
    edges = {}                                                                               # FOLLOW-UP 74 item 16: importer -> modules it uses (production files only), for the reachability check below
    for path, (tree, is_test) in trees.items():
        own = _dotted(path)
        lines = {}
        for m, attr in _uses(path, tree, mods, lines):
            if m == own:
                continue
            if not is_test:
                edges.setdefault(own, set()).add(m)
            (test_use if is_test else prod_use).setdefault(m, set()).add(attr)
            (first_test if is_test else first_prod).setdefault(m, f"{path.relative_to(ROOT)}:{lines.get(m, 1)}")
    wf = _workflow_modules(mods)
    reach, todo = set(wf), list(wf)                                                         # a module counts as WIRED only if it is reachable from what a workflow runs: a module imported only by an ORPHAN module is itself an orphan (it was counted wired for being imported by dead code)
    while todo:
        for nxt in edges.get(todo.pop(), ()):
            if nxt not in reach:
                reach.add(nxt)
                todo.append(nxt)
    for m in list(prod_use):
        if m not in reach:
            prod_use.pop(m, None)
            first_prod.pop(m, None)
    for m, (f, n) in wf.items():
        prod_use.setdefault(m, set()).add(None)
        first_prod[m] = f"{f}:{n}"
    _CACHE.update({"reach": reach, "prod": prod_use, "test": test_use, "first_prod": first_prod, "first_test": first_test, "wf": wf})
    return _CACHE


def _sees(site_mod, m, imports):
    """FOLLOW-UP 76 item 16: can code in `site_mod` plausibly touch a class/function DEFINED in module `m`? Only when it is that module or the two are CONNECTED by imports (either direction: an object is built in one module and handed to another). A same-named method in a module with no import path to the site is NOT credited; a `self.name` read is narrowed further to the class family (see _live_sets)."""
    if site_mod == m:
        return True
    seen, todo = {site_mod}, [site_mod]                                                         # the import CLOSURE in both directions: the code that builds an object and the code it is handed to
    back = {}
    for a, bs in imports.items():
        for b in bs:
            back.setdefault(b, set()).add(a)
    while todo:
        cur = todo.pop()
        for nxt in list(imports.get(cur, ())) + list(back.get(cur, ())):
            if nxt == m:
                return True
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return False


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


def _enclosing_nodes(tree):
    """{enclosing key: [nodes]} of one file: a top-level function is (name), a METHOD is (Class.method), the rest of a class (decorators, class attributes) is (Class), and module-level code is None."""
    import ast
    out = {}
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[top.name] = list(ast.walk(top))
        elif isinstance(top, ast.ClassDef):
            out[top.name] = []
            for sub in top.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out[f"{top.name}.{sub.name}"] = list(ast.walk(sub))
                else:
                    out[top.name] += list(ast.walk(sub))
            out[top.name] += list(top.decorator_list) + [b for b in top.bases]
        else:
            out.setdefault(None, []).extend(ast.walk(top))
    return out


_GRAPH = {}


def _graph():
    """FOLLOW-UP 73 item 16: the whole production use graph, built once per audit. {'refs': {(mod, enclosing): set of used (mod, name) pairs}, 'attrs': {(mod, enclosing): set of attribute names read}, 'dyn': {(mod, enclosing): set of getattr names}, 'imports': {mod: set of modules it uses}}."""
    import ast
    if _GRAPH:
        return _GRAPH
    mods = set(_modules())
    refs, attrs, dyn, imports, selfattrs, otherattrs = {}, {}, {}, {}, {}, {}
    for path, (tree, is_test) in _trees().items():
        if is_test:
            continue
        own = _dotted(path)
        tops = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        for key, nodes in _enclosing_nodes(tree).items():
            k = (own, key)
            for m, attr in _uses(path, tree, mods, scan=nodes):
                if m != own:
                    imports.setdefault(own, set()).add(m)
                if attr and m != own:
                    refs.setdefault(k, set()).add((m, attr))
            for n in nodes:
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in tops and (key is None or n.id != str(key).split(".")[0]):
                    refs.setdefault(k, set()).add((own, n.id))                                   # a use of a sibling definition of the same module (a definition's own name inside itself is recursion, not use)
                if isinstance(n, ast.Attribute):
                    attrs.setdefault(k, set()).add(n.attr)
                    if not (isinstance(n.value, ast.Name) and n.value.id in ("self", "cls")):
                        otherattrs.setdefault(k, set()).add(n.attr)
                    if isinstance(n.value, ast.Name) and n.value.id in ("self", "cls"):
                        selfattrs.setdefault(k, set()).add(n.attr)                           # FOLLOW-UP 76 item 16: `self.name` / `cls.name` names a method of THIS class family, not of every class that has such a method
                elif isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("getattr", "hasattr", "setattr") and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str):
                    dyn.setdefault(k, set()).add(n.args[1].value)
                    attrs.setdefault(k, set()).add(n.args[1].value)
                    otherattrs.setdefault(k, set()).add(n.args[1].value)
                elif isinstance(n, ast.ImportFrom):
                    for a in n.names:
                        attrs.setdefault(k, set()).add(a.name)
                        otherattrs.setdefault(k, set()).add(a.name)
    _GRAPH.update({"refs": refs, "attrs": attrs, "dyn": dyn, "imports": imports, "selfattrs": selfattrs, "otherattrs": otherattrs})
    return _GRAPH


def _workflow_uses():
    """FOLLOW-UP 73 item 16: what a workflow's inline python USES, QUALIFIED: ({(module, name)}, {attribute names called as x.name(...)}). `from contentintel.x import a, b`, `contentintel.x.name(` and `from contentintel import x [as y]` then `y.name(` count; a bare word followed by a bracket anywhere in the file (a shell command, a word in a message) no longer does."""
    mods = set(_modules())
    pairs, attrs = set(), set()
    for p in (ROOT / ".github").rglob("*.yml"):
        text = "\n".join(re.sub(r"(^|\s)#.*$", "", l) for l in p.read_text(encoding="utf-8", errors="ignore").splitlines())
        for m in re.finditer(r"from\s+contentintel\.([\w.]+)\s+import\s+\(?([\w\s,]+)", text):
            if m.group(1) in mods:
                for nm in re.split(r"[\s,]+", m.group(2)):
                    if nm and nm != "as":
                        pairs.add((m.group(1), nm))
        for m in re.finditer(r"contentintel\.([\w.]+?)\.(\w+)\s*\(", text):
            if m.group(1) in mods:
                pairs.add((m.group(1), m.group(2)))
        for m in re.finditer(r"from\s+contentintel\s+import\s+([\w\s,]+)", text):
            for item in re.split(r"\s*,\s*", m.group(1).strip()):
                bits = item.split()
                if bits and bits[0] in mods:
                    alias = bits[2] if len(bits) >= 3 and bits[1] == "as" else bits[0]
                    for c in re.finditer(r"\b" + re.escape(alias) + r"\.(\w+)\s*\(", text):
                        pairs.add((bits[0], c.group(1)))
        for c in re.finditer(r"\.(\w+)\s*\(", text):
            attrs.add(c.group(1))
    return pairs, attrs


_BASES = {}


def _class_bases():
    """{(module, class): [base names]} of every production class, once per audit."""
    import ast
    key = (str(PKG), len(_trees()))                                                          # rebuilt whenever the tree set changes (a test points PKG at a tiny package)
    if _BASES.get("__key__") != key:
        _BASES.clear()
        _BASES["__key__"] = key
        for path, (tree, is_test) in _trees().items():
            if is_test:
                continue
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    _BASES[(_dotted(path), node.name)] = [getattr(b, "id", getattr(b, "attr", "")) for b in node.bases]
    return _BASES


def _family(m, c):
    """FOLLOW-UP 76 item 16: the class (module, name), every class it inherits from (resolved by name, its own module first) and every class that inherits from it."""
    bases = {k: v for k, v in _class_bases().items() if k != "__key__"}
    named = {}
    for (mm, cc) in bases:
        named.setdefault(cc, []).append((mm, cc))
    fam, todo = {(m, c)}, [(m, c)]
    while todo:
        cur = todo.pop()
        for b in bases.get(cur, ()):
            for cand in ([(cur[0], b)] if (cur[0], b) in bases else named.get(b, [])):
                if cand not in fam:
                    fam.add(cand)
                    todo.append(cand)
    todo = [(m, c)]
    while todo:
        cur = todo.pop()
        for key, bl in bases.items():
            if cur[1] in bl and key not in fam:
                fam.add(key)
                todo.append(key)
    return fam


def _live_sets():
    """FOLLOW-UP 73 item 16: reachability over the use graph. ROOTS are module-level code of every production module, what a workflow runs or imports, and the names the owner allows dynamically (main). A definition is LIVE when a live scope references it, QUALIFIED to its module: an import of that name from that module, `module.name`, a use inside the module, a getattr or a method attribute read made from live code. Returns (live defs {(mod, qual)}, graph)."""
    g = _graph()
    wf_pairs, wf_attrs = _workflow_uses()
    defs = {(m, q): (kind, simple) for m, q, kind, simple in _all_defs()}
    by_simple = {}
    for (m, q), (kind, simple) in defs.items():
        by_simple.setdefault(simple, []).append((m, q, kind))

    live, queue = set(), []
    pending = {}                                                                             # FOLLOW-UP 74 item 16: (module, class) -> methods a live scope READ by name before the class itself was found live; they become live only if the class does (a method of a class nothing uses is not used because another class has a method of the same name)

    def mark(key):
        if key in defs and key not in live:
            live.add(key)
            queue.append(key)
            for q2 in pending.pop(key, ()):
                mark((key[0], q2))

    def mark_method(m, q):
        cls = q.split(".")[0]
        if (m, cls) in live or (m, cls) not in defs:
            mark((m, q))
        else:
            pending.setdefault((m, cls), set()).add(q)

    family = _family

    def scope_reads(scope_key):
        site_mod, enclosing = scope_key
        for (m, name) in g["refs"].get(scope_key, ()):
            mark((m, name))
        cls = str(enclosing).split(".")[0] if enclosing and "." in str(enclosing) else (enclosing if (site_mod, enclosing) in defs and defs[(site_mod, enclosing)][0] == "CLASS" else None)
        for attr in g["selfattrs"].get(scope_key, ()):
            if cls is None:                                                                  # `cls`/`self` in a plain function is just a variable (a loop over classes): its receiver is unknown, so the import-evidence rule applies
                for m, q, kind in by_simple.get(attr, ()):
                    if kind == "METHOD" and _sees(site_mod, m, g["imports"]):
                        mark_method(m, q)
                continue
            fam = family(site_mod, cls)
            for m, q, kind in by_simple.get(attr, ()):
                if kind == "METHOD" and (m, q.split(".")[0]) in fam:                   # FOLLOW-UP 76 item 16: `self.name` credits the method of this class, its bases and its subclasses only
                    mark_method(m, q)
        for attr in g["otherattrs"].get(scope_key, ()):
            for m, q, kind in by_simple.get(attr, ()):
                if kind == "METHOD" and _sees(site_mod, m, g["imports"]):                                                         # the receiver's class is not known to a static read: a read of the name from LIVE code counts for the methods of LIVE classes (a class nothing uses keeps its methods dead), from dead code does not
                    mark_method(m, q)
        for name in g["dyn"].get(scope_key, ()):
            for m, q, kind in by_simple.get(name, ()):
                if kind == "METHOD":
                    if _sees(site_mod, m, g["imports"]):                                     # FOLLOW-UP 76 item 16: getattr(obj, "name") marks a METHOD only with import evidence, as for functions
                        mark_method(m, q)
                elif m == site_mod or m in g["imports"].get(site_mod, ()):                   # getattr(obj, "name") from LIVE code: a FUNCTION counts only when the site is in that module or imports it (a same-named function elsewhere is not it)
                    mark((m, q))

    scopes = set(g["refs"]) | set(g["attrs"]) | set(g["dyn"])
    ran = set(_usage().get("reach", ())) | {m for m, _n in wf_pairs}                      # FOLLOW-UP 76 item 16: module-level code runs at import, but only a module something RUNS or IMPORTS from live code is a root: the module-level code of an ORPHAN module (nothing live imports it) is not.
    for sk in scopes:
        if sk[1] is None and sk[0] in ran:
            scope_reads(sk)
    for (m, name) in wf_pairs:
        mark((m, name))
    wf_mods = {m for m, _n in wf_pairs}
    for attr in wf_attrs:
        for m, q, kind in by_simple.get(attr, ()):
            if kind == "METHOD" and m in wf_mods:                                           # FOLLOW-UP 74 item 16: a workflow's `.name(` marks a method only of a module that workflow imports from (a bare `.get(` in any workflow no longer keeps every `get` alive)
                mark_method(m, q)
    for simple in _DEFAULT_ALLOWED_DYNAMIC:
        for m, q, kind in by_simple.get(simple, ()):
            mark((m, q))
    for key, (kind, simple) in defs.items():
        if simple.startswith("__") or simple.startswith("test_"):
            mark(key)
    while queue:
        m, q = queue.pop()
        scope_reads((m, q))
        if "." not in q:                                                                     # a live CLASS: its dunder methods and the hook methods the standard library calls by name (handle_starttag, do_GET: not definitions here, so never marked) run with it
            for (m2, enc2) in scopes:
                if m2 == m and enc2 and str(enc2).startswith(q + ".") and (m2, enc2) not in defs:
                    scope_reads((m2, enc2))
            for (m2, q2) in list(defs):
                if m2 == m and q2.startswith(q + ".") and (defs[(m2, q2)][1].startswith("__")):
                    mark((m2, q2))
    return live, g


def dead_functions():
    """FOLLOW-UP 72 item 16 / 73 item 16: QUALIFIED, TRANSITIVE dead detection. A definition is used only when a LIVE scope reaches it (see _live_sets): a function used only by a dead function, or only by itself, is dead too. A dynamic getattr, a workflow's inline python (only a qualified import or call) and a method's attribute read count only when they are made from LIVE code (never from dead code, a test, a comment or a shell word). Returns [(module, qualified name, kind, 'TEST-ONLY' | 'UNUSED')]."""
    live, g = _live_sets()
    prod, test = _name_uses()
    cross, inside, qtest = _qualified_uses()
    out = []
    for mod, qual, kind, simple in _all_defs():
        if simple.startswith("__") or simple in _DEFAULT_ALLOWED_DYNAMIC or simple.startswith("test_"):
            continue
        if (mod, qual) in live:
            continue
        was_test = (q_test(qtest, mod, simple) if kind != "METHOD" else test[simple] > 0)
        out.append((mod, qual, kind, "TEST-ONLY" if was_test else "UNUSED"))
    return out


def q_test(qtest, mod, simple):
    return (mod, simple) in qtest


def transitive_dead(dead=None):
    """FOLLOW-UP 73 item 16: of the dead definitions, those whose ONLY users are other dead definitions: [(module, name, [the dead definitions that use it])]. They are covered by the owner's decision on the roots they hang from (one decision, not forty)."""
    dead = dead_functions() if dead is None else dead
    names = {(d[0], d[1]) for d in dead}
    g = _graph()
    users = {}
    for (m, enc), used in g["refs"].items():
        for target in used:
            if target in names and enc is not None and (m, enc) in names and (m, enc) != target:
                users.setdefault(target, set()).add(f"{m}.{enc}")
    simple_of = {(m, q): simple for m, q, kind, simple in _all_defs() if kind == "METHOD"}
    fn_of = {(m, q): simple for m, q, kind, simple in _all_defs() if kind == "FUNCTION"}
    for scope in set(g["otherattrs"]) | set(g["selfattrs"]) | set(g["dyn"]):                 # FOLLOW-UP 76 item 16: a dead scope USES a dead definition only with the same evidence the live graph asks for: `self.x` -> this class family; another receiver -> a method of a module connected to the reader by imports; getattr("x") -> a method OR a function of a connected module. No phantom users from a same-named method elsewhere.
        m, enc = scope
        reader = None if enc is None else ((m, enc) if (m, enc) in names else ((m, str(enc).split(".")[0]) if "." in str(enc) and (m, str(enc).split(".")[0]) in names else None))          # a hook method (do_GET) of a dead class is read by the class
        if reader is None:
            continue
        cls = str(enc).split(".")[0] if "." in str(enc) else (enc if (m, enc) in {(a, b.split(".")[0]) for (a, b) in simple_of} else None)
        fam = _family(m, cls) if cls else set()
        who = f"{reader[0]}.{reader[1]}"
        for target in names:
            if target == reader:
                continue
            if target in simple_of:
                nm = simple_of[target]
                hit = (nm in g["selfattrs"].get(scope, ()) and cls and (target[0], target[1].split(".")[0]) in fam) or ((nm in g["otherattrs"].get(scope, ()) or (cls is None and nm in g["selfattrs"].get(scope, ()))) and _sees(m, target[0], g["imports"])) or (nm in g["dyn"].get(scope, ()) and _sees(m, target[0], g["imports"]))
                if hit:
                    users.setdefault(target, set()).add(who)
            elif target in fn_of and fn_of[target] in g["dyn"].get(scope, ()) and (target[0] == m or target[0] in g["imports"].get(m, ())):
                users.setdefault(target, set()).add(who)
    out = []
    for target, who in sorted(users.items()):
        out.append((target[0], target[1], sorted(who)))
    return out


def covered(dead, okf=None):
    """FOLLOW-UP 73 item 16: the dead definitions the owner's decisions COVER: an allow-listed one, and one whose only users are covered dead definitions (it hangs from a decision already made: wiring or deleting the root decides it too). A definition used only by itself or by an undecided one is NOT covered. Returns the set of 'module.name'."""
    okf = allowed_functions() if okf is None else okf
    names = {f"{d[0]}.{d[1]}" for d in dead}
    users = {f"{t[0]}.{t[1]}": {u for u in t[2]} for t in transitive_dead(dead)}
    cov = {n for n in names if n in okf}
    changed = True
    while changed:
        changed = False
        for n in names - cov:
            u = users.get(n)
            if u and u <= cov:
                cov.add(n)
                changed = True
    return cov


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


def _write_targets(call, bound, locals_):
    """The data-file names ONE write call is aimed at: the names quoted in the call itself (its receiver chain and its arguments), the module-level names bound to a file name, and a local variable assigned a path that contains one (`p = d / "x.json"; p.write_text(..)`)."""
    import ast
    names = set()
    for n in ast.walk(call):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Za-z0-9_\-]+\.jsonl?", n.value) and not n.value.startswith(("test_", "tmp")):
            names.add(n.value)
        elif isinstance(n, ast.Name):
            if n.id in bound:
                names.add(bound[n.id])
            names |= locals_.get(n.id, set())
    return names


_DEAD_KEYS = []


def _dead_keys():
    """{(module, qualified name)} of the production definitions no live scope reaches (cached per audit)."""
    if not _DEAD_KEYS or _DEAD_KEYS[0][0] != (str(ROOT), str(PKG)):                              # recomputed when the audit points at another tree (a test's small package)
        live, _g = _live_sets()
        _DEAD_KEYS[:] = [((str(ROOT), str(PKG)), {k for k in ((m, q) for m, q, _kind, _s in _all_defs()) if k not in live})]
    return _DEAD_KEYS[0][1]


def _walk_live(scope, live_scope, exclude=None):
    """FOLLOW-UP 75 item 18, made real in 76: every node of a function that can RUN. Left out: the bodies of nested functions that are dead (an unused closure), the `exclude` function itself (a closure that only calls itself is not 'used'), statements under `if False` / `while 0`, statements after a return or raise, and a lambda that is not called on the spot (a lambda written and never called writes nothing)."""
    import ast
    _fn = (ast.FunctionDef, ast.AsyncFunctionDef)
    out = [scope]

    def exprs(st):
        stack = [st]
        while stack:
            n = stack.pop()
            out.append(n)
            for ch in ast.iter_child_nodes(n):
                if isinstance(ch, ast.stmt):
                    continue
                if isinstance(ch, ast.Lambda) and not (isinstance(n, ast.Call) and n.func is ch):
                    continue
                stack.append(ch)

    def block(stmts):
        for st in stmts:
            if isinstance(st, (ast.If, ast.While)) and isinstance(st.test, ast.Constant) and not st.test.value:
                block(getattr(st, "orelse", []))
                continue
            if isinstance(st, _fn):
                if st is exclude or live_scope.get(id(st), True) is False:
                    continue
                out.append(st)
                block(st.body)
                continue
            exprs(st)
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(st, field, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                    block(sub)
            for h in getattr(st, "handlers", []) or []:
                block(h.body)
            if isinstance(st, (ast.Return, ast.Raise)):
                return
    block(scope.body)
    return out


def _elsewhere(fn):
    """ANSWERS I12: True for a file name that is written outside data/ by design (ELSEWHERE_NAMES)."""
    return fn in ELSEWHERE_NAMES


def elsewhere_writers(rows):
    """ANSWERS I12: {module: [where...]} for the modules whose only written files go outside data/ by design (their trace is an artifact or a temporary folder)."""
    out = {}
    for r in rows:
        name = r[0]
        raw = _derived_trace_names_all(name)
        if raw and not (raw - set(ELSEWHERE_NAMES)) and name not in FEATURE_TRACES and name not in REPO_TRACES:
            out[name] = sorted({ELSEWHERE_NAMES[f] for f in raw})
    return out


def _derived_trace_names(name):
    """The data files a module writes that a live run leaves in data/ (ANSWERS I12: files written elsewhere by design are left out; see ELSEWHERE_NAMES)."""
    return {fn for fn in _derived_trace_names_all(name) if not _elsewhere(fn)}


def _derived_trace_names_all(name):
    """FOLLOW-UP 72 item 18 / 73 item 18: REAL WRITER ATTRIBUTION BY THE ACTUAL WRITE. A module is the writer of a .json/.jsonl file only when a call that WRITES (write_text, dump, open for writing, a save/write helper) is AIMED at that file name: the name is quoted in the write call itself, or in a module-level name or a local variable the call uses. A file name that merely sits in the same function as some write (a read of one file next to the write of another) is not attributed."""
    import ast
    path = PKG.joinpath(*name.split(".")).with_suffix(".py")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, SyntaxError, ValueError):
        return set()
    pat = re.compile(r"[A-Za-z0-9_\-]+\.jsonl?")
    bound = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and pat.fullmatch(node.value.value) and not node.value.value.startswith(("test_", "tmp")):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    bound[t.id] = node.value.value
    found = set()
    dead_defs = _dead_keys()                                                                  # FOLLOW-UP 74 item 18: a write inside a function nothing live calls makes NO claim that this module is a live writer (its file would be expected as live evidence of code that never runs)
    owner = {}
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner[id(top)] = top.name
        elif isinstance(top, ast.ClassDef):
            for sub_ in top.body:
                if isinstance(sub_, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    owner[id(sub_)] = f"{top.name}.{sub_.name}"
    _fn = (ast.FunctionDef, ast.AsyncFunctionDef)
    live_scope = {}                                                                           # FOLLOW-UP 75 item 18: NESTED writers (closures). A function defined inside another is live only when its enclosing function is live AND the enclosing function really uses it (calls it or hands it on); a closure nothing uses, or one inside a dead function, makes no claim of a live writer

    def _mark(node, parent_live):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _fn):
                if id(child) in owner:
                    live = (name, owner[id(child)]) not in dead_defs
                else:
                    used = any(isinstance(x, ast.Name) and x.id == child.name and isinstance(x.ctx, ast.Load) for x in _walk_live(node, live_scope, exclude=child)) if isinstance(node, _fn) else True
                    live = parent_live and used
                live_scope[id(child)] = live
                _mark(child, live)
            else:
                _mark(child, parent_live)
    for _round in range(3):                                                                   # a closure used only by a dead sibling needs the sibling decided first: a few rounds settle it
        _mark(tree, True)
    scopes = [n for n in ast.walk(tree) if isinstance(n, _fn) and live_scope.get(id(n), True)] + [tree]
    for sc in scopes:
        body_nodes = _walk_live(sc, live_scope) if sc is not tree else [n for top in tree.body if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in ast.walk(top)]
        locals_ = {}
        for n in body_nodes:                                                                  # local variables that hold a path containing a file name
            if isinstance(n, ast.Assign) and not any(isinstance(c, ast.Call) and (c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")) in ("loads", "load", "read_text", "read_bytes", "read", "readlines", "open") for c in ast.walk(n.value)):          # a variable that holds what a file CONTAINS is not a variable that holds where to write
                held = set()
                for c in ast.walk(n.value):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str) and pat.fullmatch(c.value) and not c.value.startswith(("test_", "tmp")):
                        held.add(c.value)
                    elif isinstance(c, ast.Name) and c.id in bound:
                        held.add(bound[c.id])
                if held:
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            locals_[t.id] = locals_.get(t.id, set()) | held
        for n in body_nodes:
            if _is_write_call(n):
                found |= _write_targets(n, bound, locals_)
    return found


TRACE_MAX_AGE_DAYS = 14                                                                     # FOLLOW-UP 73 item 18: a trace older than this is not LIVE evidence (the feature may have stopped writing)
_TRACE_SKIP_PARTS = ("tests", "test", "fixtures", "fixture", "tmp", "backup", "backups", "node_modules", ".git", "__pycache__", "sample", "samples", "example", "examples")


def _trace_path_ok(f, data):
    """FOLLOW-UP 73 item 18 (path proof): a same-named file under a test, fixture, backup or temporary folder, or buried more than four folders deep, is not the feature's trace."""
    rel = f.relative_to(data).parts
    return len(rel) <= 4 and not any(p.lower() in _TRACE_SKIP_PARTS or p.lower().startswith(("tmp", "bak")) for p in rel[:-1])


def _trace_schema(f):
    """FOLLOW-UP 73 item 18 (schema proof): (entries, why-not). A .json file must parse to a non-empty object or list that holds something (not only empty values); a .jsonl file must have every non-blank line parse as a JSON object. Garbage, a bare number or an empty shell is not a trace."""
    import json
    try:
        text = f.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return 0, "unreadable"
    if f.suffix == ".json":
        try:
            body = json.loads(text)
        except ValueError:
            return 0, "not valid JSON"
        if isinstance(body, dict):
            held = [v for v in body.values() if v not in (None, "", [], {}, 0, False)]
            if not held:
                return 0, "an object with only empty values"
            if not any(isinstance(v, (dict, list)) for v in held) and len(held) < 2:                # FOLLOW-UP 76 item 18: {"x": 1} is not a record store: it needs a record (an object or list) or at least two filled values
                return 0, "a thin object (no record inside, fewer than two filled values)"
            return len(body), ""
        if isinstance(body, list):
            if not body:
                return 0, "an empty list"
            if not any(isinstance(v, (dict, list)) for v in body) and len(body) < 2:
                return 0, "a thin list (no record inside, fewer than two values)"
            return len(body), ""
        return 0, "a bare value, not a record store"
    rows = [l for l in text.splitlines() if l.strip()]
    for l in rows:
        try:
            if not isinstance(json.loads(l), dict):
                return 0, "a line is not a JSON object"
        except ValueError:
            return 0, "a line is not valid JSON"
    return (len(rows), "") if rows else (0, "no lines")


def trace_status(name, data_dir=None, now=None, max_age_days=None):
    """FOLLOW-UP 73 item 18: ('TRACED' | 'STALE' | 'INVALID' | 'NONE', detail, (relative path, iso time, entries) or None). TRACED = the newest candidate file is at an accepted PATH, passes the SCHEMA proof and is FRESH (modified within `max_age_days`, default 14)."""
    import datetime as dt
    data = Path(data_dir or ROOT / "data")
    if not data.is_dir():
        return "NONE", "no data/ folder", None
    max_age = TRACE_MAX_AGE_DAYS if max_age_days is None else max_age_days
    now = now or dt.datetime.now(dt.timezone.utc)
    names = set()
    if name in FEATURE_TRACES:
        names.add(Path(FEATURE_TRACES[name][0]).name)
    names |= _derived_trace_names(name)
    cands = []
    for fn in names:
        for f in data.rglob(("*" + fn) if fn[:1] in "-_" else fn):                     # ANSWERS I12: a name built at run time ("<stem>_history.jsonl") is matched by its fixed end, not as a whole name
            if f.is_file() and f.stat().st_size >= 3 and _trace_path_ok(f, data):
                cands.append(f)
    if name in REPO_TRACES:                                                                     # ANSWERS I12: a trace the module keeps in the repository itself (not under data/)
        f = ROOT / REPO_TRACES[name][0]
        if f.is_file() and f.stat().st_size >= 3:
            n, why = _trace_schema(f)
            if not n:
                return "INVALID", f"{REPO_TRACES[name][0]}: {why}", None
            import datetime as _dt
            mt = _dt.datetime.fromtimestamp(f.stat().st_mtime, _dt.timezone.utc)
            row = (REPO_TRACES[name][0], mt.strftime("%Y-%m-%d %H:%MZ"), n)
            if now + dt.timedelta(minutes=10) < mt:
                return "INVALID", f"{row[0]} is dated in the future ({row[1]}): its age cannot be trusted", None
            if max_age < (now - mt).days:
                return "STALE", f"{row[0]} was last written {(now - mt).days} day(s) ago (older than {max_age})", row
            return "TRACED", "", row
    if not cands:
        return "NONE", "no file of the expected name at an accepted path", None
    cands.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    f = cands[0]                                                                                 # FOLLOW-UP 76 item 18: the NEWEST file is the one that speaks: an invalid newest file is INVALID, an older valid copy cannot stand in for it
    n, why = _trace_schema(f)
    if not n:
        return "INVALID", f"{f.relative_to(data)}: {why}", None
    mt = dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc)
    row = (str(f.relative_to(data)), mt.strftime("%Y-%m-%d %H:%MZ"), n)
    if mt > now + dt.timedelta(minutes=10):                                                      # dated in the future: its clock is wrong, so its age proves nothing
        return "INVALID", f"{row[0]} is dated in the future ({row[1]}): its age cannot be trusted", None
    if (now - mt).days > max_age:
        return "STALE", f"{row[0]} was last written {(now - mt).days} day(s) ago (older than {max_age})", row
    return "TRACED", "", row


def trace_content(name, data_dir=None, now=None):
    """(relative path, modified iso, entries) of the newest FRESH, schema-valid data file the module leaves, at an accepted path; None when there is none (a stale, invalid or misplaced file is not a trace)."""
    status, _why, row = trace_status(name, data_dir, now)
    return row if status == "TRACED" else None


def trace_counts(rows, data_dir=None):
    """FOLLOW-UP 72 item 18: (traced, untraced, measured). `measured` is False when this checkout has no data/ folder: then nothing can be said about traces (NOT MEASURED), and it is never read as 'all traced'."""
    claimed = [r[0] for r in rows if r[0] in FEATURE_TRACES or r[0] in REPO_TRACES or _derived_trace_names(r[0])]
    traced = [n for n in claimed if trace_content(n, data_dir)]
    return traced, [n for n in claimed if n not in traced], (Path(data_dir or ROOT / "data")).is_dir()


def trace_summary(rows, data_dir=None):
    """One line: how many modules that WRITE a data file have a real trace (content, not only a file date) in data/, and which have none yet. Read-only."""
    claimed = [r[0] for r in rows if r[0] in FEATURE_TRACES or r[0] in REPO_TRACES or _derived_trace_names(r[0])]
    traced = [n for n in claimed if trace_content(n, data_dir)]
    untraced = [n for n in claimed if n not in traced]
    kinds = {}
    for n in untraced:
        k = trace_status(n, data_dir)[0]
        kinds.setdefault(k, []).append(n)
    detail = "; ".join(f"{k}: {', '.join(v[:12])}" for k, v in sorted(kinds.items()) if k in ("STALE", "INVALID"))
    return (f"wiring audit (live traces: path, schema and freshness proved, content counted): {len(traced)} traced, {len(untraced)} untraced of {len(claimed)} module(s) that write a data file ({len(FEATURE_TRACES)} registered explicitly, the rest registered from their own source); "
            f"untraced: {', '.join(untraced[:40]) or 'none'}" + (f" [{detail}]" if detail else "")
            + ("; written outside data/ by design (not counted): " + "; ".join(f"{m} ({', '.join(w)})" for m, w in sorted(elsewhere_writers(rows).items())) if elsewhere_writers(rows) else "") + (" (no data/ folder in this checkout: the live runs supply the traces)" if not (Path(data_dir or ROOT / 'data')).is_dir() else ""))


def audit(data_dir=None):
    _AST.clear(); _CACHE.clear(); _GRAPH.clear(); del _TEXTS[:]; del _DEAD_KEYS[:]                                                    # the files are parsed once PER AUDIT (a test may point ROOT and PKG elsewhere)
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
    import os as _os
    partly_fails = "--partly-fails" in (argv or []) or _os.environ.get("WIRING_PARTLY_FAILS", "").strip().lower() in ("1", "true", "yes", "on")
    partly_code = 1 if partly_fails else 0                                                       # FOLLOW-UP 74 item 15: the owner may decide that PARTLY fails this audit (flag --partly-fails, or workflow input partly_fails); until then it stays exit 0 (the line says PARTLY, the job is green), which is Harish's open decision
    rows, bad = audit()
    wired = sum(1 for r in rows if r[1] == "WIRED")
    print(f"wiring audit (audit vs live, subpackages included, AST call sites, not mentions): {len(rows)} module(s): {wired} WIRED to a live caller, {len(bad)} TEST-ONLY or ORPHAN without an owner allow-list entry")
    for name, verdict, caller, ev in rows:
        if verdict != "WIRED" or name in FEATURE_TRACES:
            print(f"  {name} | {verdict} | caller {caller} | {ev}")
    dead = dead_functions()
    okf = allowed_functions()
    cov = covered(dead, okf)
    unlisted = [d for d in dead if f"{d[0]}.{d[1]}" not in cov]
    to = [d for d in dead if d[3] == "TEST-ONLY"]
    print(f"wiring audit (functions, classes and methods): {len(dead)} definition(s) are used by no production code or workflow: {len(to)} only tests use (NOT built), {len(dead) - len(to)} nothing uses; {sum(1 for d in dead if f'{d[0]}.{d[1]}' in okf)} of them are on the owner's allow list, {len(dead) - len(unlisted) - sum(1 for d in dead if f'{d[0]}.{d[1]}' in okf)} more hang only from allow-listed ones (covered by that decision)")
    _td = {(t[0], t[1]): t[2] for t in transitive_dead(dead)}
    for mod, qual, kind, how in dead:
        print(f"  {how} {kind}: {mod}.{qual}" + ("  (allowed by the owner)" if f"{mod}.{qual}" in okf else (f"  (used only by dead code: {', '.join(_td.get((mod, qual), [])[:3])}; covered by the decision on that)" if f"{mod}.{qual}" in cov else "")))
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
        return partly_code
    if not measured:
        print("wiring audit RESULT: PARTLY: every module is wired and every definition is used, but this checkout has no data/ folder, so the live traces are NOT MEASURED")
        return partly_code
    if untraced:
        print(f"wiring audit RESULT: PARTLY: every module is wired and every definition is used, but {len(untraced)} of {len(traced) + len(untraced)} module(s) that write a data file have no live trace (a wired feature that never wrote its file on GitHub is not proven): not green until each has a trace")
        return partly_code
    print("wiring audit RESULT: PASSED: every module is wired and every function, class and method is used by production code or a workflow")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else []))
