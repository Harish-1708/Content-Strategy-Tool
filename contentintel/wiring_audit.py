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


def _calls_it(text, line_no, name):
    """CALL-SITE proof, not a mention: after the import line, the file must CALL something of the module (`module.func(...)`, or a symbol imported from it called as `func(...)`). An import that is never used is not wiring."""
    short = name.rsplit(".", 1)[-1]
    lines = text.splitlines()
    imported = re.findall(rf"from\s+[\w.]*\b{short}\s+import\s+([^#\n]+)", "\n".join(lines))
    syms = {x.strip().split(" as ")[-1].strip("() ") for chunk in imported for x in chunk.split(",") if x.strip()}
    alias = {m for m in re.findall(rf"import\s+[^#\n]*\b{short}\s+as\s+(\w+)", text)} | {short}
    body = "\n".join(l for i, l in enumerate(lines, 1) if i != line_no and not l.lstrip().startswith(("from ", "import ", "#")))
    if any(re.search(rf"\b{re.escape(a)}\.\w+", body) for a in alias):
        return True
    return any(sym and re.search(rf"\b{re.escape(sym)}\s*\(", body) for sym in syms)


def callers(name):
    """([(file, line)] live callers, [(file, line)] test-only callers) of one module (a dotted name for a subpackage module). A live caller IMPORTS it and CALLS something of it (call-site proof), or a workflow runs it with `python -m`."""
    short = name.rsplit(".", 1)[-1]
    sub = name.rsplit(".", 1)[0] if "." in name else ""
    pats = [re.compile(rf"(^|\s)from\s+(\.+|contentintel\.?)\s*import\s+[^#\n]*\b{short}\b"), re.compile(rf"(^|\s)from\s+(\.+|contentintel\.)(?:\w+\.)*{short}\s+import\b"), re.compile(rf"(^|\s)import\s+contentintel\.(?:\w+\.)*{short}\b"),
            re.compile(rf"-m\s+contentintel\.(?:\w+\.)*{short}\b"), re.compile(rf"\bimportlib\.import_module\(['\"]contentintel\.(?:\w+\.)*{short}"),
            re.compile(rf"__import__\(['\"]contentintel\.(?:\w+\.)*{short}['\"]"), re.compile(rf"['\"]contentintel\.(?:\w+\.)*{short}['\"]"), re.compile(rf"['\"]{short}\.py['\"]")]
    if sub:
        pats.append(re.compile(rf"(^|\s)from\s+(\.+|contentintel\.)?{re.escape(sub)}\s+import\s+[^#\n]*\b{short}\b"))
    found, test_only = [], []
    own = PKG.joinpath(*name.split(".")).with_suffix(".py")
    for path, is_test, text in _texts():
        if path == own or short not in text:                                                       # a file that does not even contain the name cannot call it
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in pats):
                if path.suffix == ".py" and "-m" not in line and "__import__" not in line and "'" + short not in line and '"' + short not in line and not _calls_it(text, n, name):
                    continue                                                              # an import that is never called is not a caller
                (test_only if is_test else found).append((str(path.relative_to(ROOT)), n))
                break
    return found, test_only


_TEXTS = []


def _texts():
    """Every file the audit reads, read ONCE: (path, is_test, text)."""
    if not _TEXTS:
        for path, is_test in [(p, False) for p in PKG.rglob("*.py") if "__pycache__" not in p.parts] + [(p, False) for p in (ROOT / ".github").rglob("*.yml")] + [(p, True) for p in (ROOT / "tests").rglob("*.py")]:
            try:
                _TEXTS.append((path, is_test, path.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    return _TEXTS


_DEF = re.compile(r"^def ([A-Za-z_]\w*)\(", re.M)


def dead_functions():
    """FOLLOW-UP 70 items 16/18: top-level functions of the package that nothing in the package or a workflow uses. [(module, function, 'TEST-ONLY' | 'UNUSED')]: a function only tests call is reported TEST-ONLY (it is not built)."""
    files = [p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts]
    body = {p: p.read_text(encoding="utf-8", errors="ignore") for p in files}
    wf = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in (ROOT / ".github").rglob("*.yml"))
    tests = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in (ROOT / "tests").rglob("*.py"))
    prod = "\n".join(body.values()) + "\n" + wf
    from collections import Counter
    word = re.compile(r"[A-Za-z_]\w*")
    prod_n, test_n = Counter(word.findall(prod)), set(word.findall(tests))
    out = []
    for p, text in sorted(body.items()):
        for m in _DEF.finditer(text):
            fn = m.group(1)
            if fn.startswith("__") or fn in ("main",):
                continue
            if prod_n[fn] - 1 > 0:                                                                   # minus its own def
                continue
            out.append((".".join(p.relative_to(PKG).with_suffix("").parts), fn, "TEST-ONLY" if fn in test_n else "UNUSED"))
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


def audit(data_dir=None):
    del _TEXTS[:]                                                                                  # the files are read once PER AUDIT (a test may point ROOT and PKG elsewhere)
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


def main(argv=None):
    rows, bad = audit()
    wired = sum(1 for r in rows if r[1] == "WIRED")
    print(f"wiring audit (audit vs live, subpackages included, call sites not mentions): {len(rows)} module(s): {wired} WIRED to a live caller, {len(bad)} TEST-ONLY or ORPHAN without an owner allow-list entry")
    for name, verdict, caller, ev in rows:
        if verdict != "WIRED" or name in FEATURE_TRACES:
            print(f"  {name} | {verdict} | caller {caller} | {ev}")
    dead = dead_functions()
    to = [d for d in dead if d[2] == "TEST-ONLY"]
    print(f"wiring audit (functions): {len(dead)} top-level function(s) are called by no production code or workflow: {len(to)} only tests call (NOT built), {len(dead) - len(to)} nothing calls")
    for mod, fn, kind in dead:
        print(f"  {kind} FUNCTION: {mod}.{fn}")
    for name in bad:
        print(f"  NOT WIRED: {name}: no module or workflow calls it (tests do not count). Wire it, delete it, or list it in wiring_allow.txt with a reason.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else []))
