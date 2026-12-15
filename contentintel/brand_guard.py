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


PROPOSALS = "wrong_brand_proposals.json"


def _own_name(brands_dir, slug):
    return _read_brand(Path(brands_dir) / slug / "brand.yaml").get("name", "")


def propose(findings, data_dir="data", brands_dir="brands"):
    """FOLLOW-UP 46 item 17: the SAFE correction, gated by a person. For every flagged file a proposal is written to data/<slug>/wrong_brand_proposals.json: the file, the other brand's term, the brand's own name that would replace it and a `decision` that starts as "pending".
    Nothing is rewritten here. A person edits the decision in GitHub's editor: "apply" (it is the wrong brand: rewrite) or "keep" (it is a real competitor or inspiration mention: leave the file as it is and stop flagging it). Earlier decisions are kept when the next run proposes again. Returns the paths written."""
    by = {}
    for slug, f, other, t, snip in findings:
        by.setdefault(slug, []).append((f, other, t, snip))
    written = []
    for slug in sorted(set(by) | {p.parent.name for p in Path(data_dir).glob(f"*/{PROPOSALS}")}):
        path = Path(data_dir) / slug / PROPOSALS
        try:
            old = {(r["file"], r["term"]): r for r in json.loads(path.read_text(encoding="utf-8")).get("proposals", [])}
        except (OSError, ValueError, AttributeError):
            old = {}
        rows = []
        for f, other, t, snip in by.get(slug, []):
            prev = old.get((f, t), {})
            rows.append({"file": f, "names_brand": other, "term": t, "replace_with": _own_name(brands_dir, slug), "snippet": snip, "decision": prev.get("decision", "pending") if prev.get("decision") in ("pending", "apply", "keep", "applied") else "pending"})
        for (f, t), r in old.items():                                                                       # a decided file that no longer shows up as a finding stays on record (applied / keep)
            if r.get("decision") in ("keep", "applied") and not any(x["file"] == f and x["term"] == t for x in rows):
                rows.append(r)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"note": "set decision to apply (wrong brand: the file is rewritten, a copy of the original is kept next to it) or keep (a real competitor or inspiration mention: the file is left alone and no longer flagged)", "proposals": rows}, indent=2), encoding="utf-8")
        written.append(str(path))
    return written


def apply_approved(data_dir="data", brands_dir="brands"):
    """Rewrite ONLY the proposals a person set to "apply": the other brand's term is replaced by the brand's own name (whole words, case kept as the brand's own name), a copy of the original is kept as <file>.before-brand-fix, and the proposal becomes "applied".
    "pending" and "keep" are never touched, a missing replacement name or file is said and skipped. Returns the report lines."""
    out = []
    for path in sorted(Path(data_dir).glob(f"*/{PROPOSALS}")):
        slug = path.parent.name
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out.append(f"brand-fix: {slug}: the proposals file could not be read; nothing changed")
            continue
        changed = False
        for r in doc.get("proposals", []):
            if r.get("decision") != "apply":
                continue
            f = Path(data_dir) / r["file"]
            if not r.get("replace_with"):
                out.append(f"brand-fix: {slug}: {r['file']}: no own brand name to put in place of {r['term']!r}; skipped")
                continue
            try:
                text = f.read_text(encoding="utf-8")
            except OSError:
                out.append(f"brand-fix: {slug}: {r['file']}: the file could not be read; skipped")
                continue
            new, n = _pattern(r["term"]).subn(r["replace_with"], text)
            if not n:
                out.append(f"brand-fix: {slug}: {r['file']}: {r['term']!r} is no longer in the file; marked applied")
                r["decision"] = "applied"
                changed = True
                continue
            Path(str(f) + ".before-brand-fix").write_text(text, encoding="utf-8")
            f.write_text(new, encoding="utf-8")
            r["decision"] = "applied"
            changed = True
            out.append(f"brand-fix: {slug}: {r['file']}: {n} mention(s) of {r['term']!r} replaced by {r['replace_with']!r}; the original is kept as {f.name}.before-brand-fix")
        if changed:
            path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return out or ["brand-fix: no proposal is set to apply (pending and keep are never touched)"]


def kept(data_dir="data"):
    """{(slug, file, term)} the person decided to keep: those findings are not raised again."""
    out = set()
    for path in Path(data_dir).glob(f"*/{PROPOSALS}"):
        try:
            for r in json.loads(path.read_text(encoding="utf-8")).get("proposals", []):
                if r.get("decision") == "keep":
                    out.add((path.parent.name, r["file"], r["term"]))
        except (OSError, ValueError):
            continue
    return out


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
    if "--apply-approved" in a:
        a = [x for x in a if x != "--apply-approved"]
        data_dir = a[0] if a else "data"
        brands_dir = a[1] if len(a) > 1 else "brands"
        for line in apply_approved(data_dir, brands_dir):
            print(line)
    elif a and a[0].startswith("--"):
        print("usage: python -m contentintel.brand_guard [data_dir [brands_dir]] | --apply-approved [data_dir [brands_dir]]")
        return 2
    fnd = scan(data_dir, brands_dir)
    _kept = kept(data_dir)
    fnd = [f for f in fnd if (f[0], f[1], f[3]) not in _kept]                                      # a finding the person decided to keep is not raised again
    correct(fnd, data_dir)
    propose(fnd, data_dir, brands_dir)
    for line in lines(fnd, brands_dir):
        print(line)
    if fnd:
        print(f"brand-fix: {len(fnd)} proposal(s) written to data/<brand>/{PROPOSALS} as pending: set decision to apply or keep in GitHub's editor, then run the monitor with --apply-approved (nothing is rewritten until then)")
    return 1 if fnd else 0


if __name__ == "__main__":
    sys.exit(main())
