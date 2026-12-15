"""Wrong-brand-data monitor (Follow-up 42 item 17): a brand's own output (briefs, idea bank) must never carry another brand's name or web address.

Brand-agnostic: the terms are read from every brands/<slug>/brand.yaml (the brand's name and domain), nothing is written in code. A file under data/<slug>/briefs or data/<slug>/ideabank that names ANOTHER brand is a finding.
The correction never deletes: each finding is written to data/<slug>/wrong_brand_flags.json (file, other brand, term, a snippet), so the owner and the next run can see and exclude it, and the run prints one line per finding.
`python -m contentintel.brand_guard` prints the lines and exits 1 on a finding."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FOLDERS = ("briefs", "ideabank")
SUFFIXES = (".json", ".md", ".txt", ".csv", ".jsonl")
MIN_TERM = 4


def _read_brand(path):
    out = {}
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            m = re.match(r"^(name|domain):\s*(.+?)\s*$", line)
            if m:
                out[m.group(1)] = m.group(2).strip("\"'")
    except OSError:
        pass
    return out


def brand_terms(brands_dir="brands"):
    """{slug: [terms]}: the brand's name and its domain (with and without the ending). Terms shorter than four letters are left out: they would match ordinary words."""
    terms = {}
    base = Path(brands_dir)
    if not base.is_dir():
        return terms
    for d in sorted(p for p in base.iterdir() if (p / "brand.yaml").is_file()):
        b = _read_brand(d / "brand.yaml")
        mine = {b.get("name", ""), b.get("domain", "")}
        if b.get("domain"):
            mine.add(b["domain"].split(".")[0])
        terms[d.name] = sorted(t for t in mine if len(t) >= MIN_TERM)
    return terms


def _pattern(term):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.I)


def scan(data_dir="data", brands_dir="brands"):
    """[(slug, file, other_brand, term, snippet)] for every file of a brand that names another brand. A term that the brand's own terms contain (a shared word) is never a finding."""
    terms = brand_terms(brands_dir)
    findings = []
    for slug in terms:
        own = [t.lower() for t in terms[slug]]
        for folder in FOLDERS:
            root = Path(data_dir) / slug / folder
            if not root.is_dir():
                continue
            for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in SUFFIXES):
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for other, ts in terms.items():
                    if other == slug:
                        continue
                    for t in ts:
                        if any(t.lower() in o or o in t.lower() for o in own):
                            continue
                        m = _pattern(t).search(text)
                        if m:
                            s = max(0, m.start() - 30)
                            findings.append((slug, str(f.relative_to(data_dir)), other, t, " ".join(text[s:m.end() + 30].split())))
                            break
    return findings


def correct(findings, data_dir="data"):
    """Write each brand's findings to data/<slug>/wrong_brand_flags.json (replaced every run, so a fixed file drops out). Nothing is deleted. Returns the paths written."""
    by = {}
    for slug, f, other, t, snip in findings:
        by.setdefault(slug, []).append({"file": f, "names_brand": other, "term": t, "snippet": snip})
    written = []
    for slug, rows in by.items():
        p = Path(data_dir) / slug / "wrong_brand_flags.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"flagged": rows}, indent=2), encoding="utf-8")
        written.append(str(p))
    for old in Path(data_dir).glob("*/wrong_brand_flags.json"):                 # a brand whose files are now clean drops out: its earlier flags are emptied, not left behind
        if old.parent.name not in by:
            old.write_text(json.dumps({"flagged": []}, indent=2), encoding="utf-8")
    return written


def lines(findings, brands_dir="brands"):
    n = len(brand_terms(brands_dir))
    out = [f"wrong-brand monitor: {len(findings)} file(s) of {n} brand(s) name another brand"]
    for slug, f, other, t, snip in findings:
        out.append(f"wrong-brand: {slug}: {f} names {other} ({t!r}): ...{snip}...")
    return out


def main(argv=None):
    a = list(argv if argv is not None else sys.argv[1:])
    data_dir = a[0] if a else "data"
    brands_dir = a[1] if len(a) > 1 else "brands"
    fnd = scan(data_dir, brands_dir)
    correct(fnd, data_dir)
    for line in lines(fnd, brands_dir):
        print(line)
    return 1 if fnd else 0


if __name__ == "__main__":
    sys.exit(main())
