"""FOLLOW-UP 36 (collectors + matrix recount): the integration matrix counted from the file itself, never quoted from memory ('119/6' must not be quoted).
Counts the rows by status, and checks that every Connected row names a code file that exists and a test file that exists; the result is one line printed in the Acceptance summary every run."""
import re
from pathlib import Path

MATRIX = Path("docs/platform/integration-matrix.md")


def count(root=".", path=None):
    """{'rows', 'Connected', 'Not applicable', 'Not connected', 'missing_code', 'missing_tests'} from the matrix table."""
    root = Path(root)
    text = (root / (path or MATRIX)).read_text(encoding="utf-8")
    out = {"rows": 0, "Connected": 0, "Not applicable": 0, "Not connected": 0, "missing_code": [], "missing_tests": []}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6 or cells[2] not in ("Connected", "Not applicable", "Not connected"):
            continue
        out["rows"] += 1
        out[cells[2]] += 1
        if cells[2] == "Connected":
            for where, key in ((cells[3], "missing_code"), (cells[4], "missing_tests")):
                for ref in re.findall(r"[\w./-]+\.py", where):
                    if not (root / ref).exists():
                        out[key].append(ref)
    return out


def line(root="."):
    try:
        c = count(root)
    except OSError as exc:
        return f"  matrix recount: the matrix file could not be read ({exc.__class__.__name__}); no figure is quoted"
    bad = len(c["missing_code"]) + len(c["missing_tests"])
    return (f"  matrix recount (from docs/platform/integration-matrix.md, counted now): {c['rows']} rows: {c['Connected']} Connected, {c['Not applicable']} Not applicable, {c['Not connected']} Not connected; "
            f"{'every Connected row names code and tests that exist' if not bad else str(bad) + ' named file(s) do not exist: ' + ', '.join(sorted(set(c['missing_code'] + c['missing_tests']))[:6])}")
