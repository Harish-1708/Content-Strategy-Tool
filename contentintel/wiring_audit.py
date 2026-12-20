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
    return sorted(p.stem for p in PKG.glob("*.py") if p.stem != "__init__")


def callers(name):
    """[(file, line)] of the live callers of one module: imports in other package modules, and workflow lines that run it."""
    pats = [re.compile(rf"(^|\s)from\s+(\.+|contentintel\.?)\s*import\s+[^#\n]*\b{name}\b"), re.compile(rf"(^|\s)from\s+(\.+|contentintel\.){name}\s+import\b"), re.compile(rf"\b{name}\.py\b"),
            re.compile(rf"(^|\s)import\s+contentintel\.{name}\b"), re.compile(rf"python\s+-m\s+contentintel\.{name}\b"), re.compile(rf"\bimportlib\.import_module\(['\"]contentintel\.{name}")]
    found, test_only = [], []
    scan = [(p, False) for p in PKG.rglob("*.py")] + [(p, False) for p in (ROOT / ".github").rglob("*.yml")] + [(p, True) for p in (ROOT / "tests").rglob("*.py")]
    for path, is_test in scan:
        if path.stem == name and path.parent == PKG:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in pats):
                (test_only if is_test else found).append((str(path.relative_to(ROOT)), n))
                break
    return found, test_only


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
    print(f"wiring audit (audit vs live): {len(rows)} module(s): {wired} WIRED to a live caller, {len(bad)} TEST-ONLY or ORPHAN without an owner allow-list entry")
    for name, verdict, caller, ev in rows:
        if verdict != "WIRED" or name in FEATURE_TRACES:
            print(f"  {name} | {verdict} | caller {caller} | {ev}")
    for name in bad:
        print(f"  NOT WIRED: {name}: no module or workflow calls it (tests do not count). Wire it, delete it, or list it in wiring_allow.txt with a reason.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else []))
