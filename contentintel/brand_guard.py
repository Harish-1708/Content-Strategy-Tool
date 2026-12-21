"""Wrong-brand-data monitor (Follow-up 42 item 17): a brand's own output (briefs, idea bank) must never carry another brand's name or web address.

Brand-agnostic: the terms are read from every brands/<slug>/brand.yaml (the brand's name and domain), nothing is written in code. A file under data/<slug>/briefs or data/<slug>/ideabank that names ANOTHER brand is a finding.
The correction never deletes: each finding is written to data/<slug>/wrong_brand_flags.json (file, other brand, term, a snippet), so the owner and the next run can see and exclude it, and the run prints one line per finding.
`python -m contentintel.brand_guard` prints the lines and exits 1 on a finding."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FOLDERS = ("briefs", "ideabank", "extras", "research")                                        # FOLLOW-UP 70 item 4: also the brand's extras (voice, learning, stages, forecasts...) and research files, not only briefs and the idea bank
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


COUNTS = {"quarantined": 0, "applied": 0}                                                         # FOLLOW-UP 71 item 4: STRUCTURED counts set where each change happens (nothing is parsed back out of printed text)
SCANNED = {"files": 0}                                                                                  # FOLLOW-UP 70 item 4: how many files the last scan read (the summary line says it)


def scan(data_dir="data", brands_dir="brands"):
    """[(slug, file, other_brand, term, snippet)] for every file of a brand that names another brand. A term that the brand's own terms contain (a shared word) is never a finding."""
    terms = brand_terms(brands_dir)
    findings = []
    SCANNED["files"] = 0
    for slug in terms:
        own = [t.lower() for t in terms[slug]]
        for folder in FOLDERS:
            root = Path(data_dir) / slug / folder
            if not root.is_dir():
                continue
            for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in SUFFIXES and not p.name.startswith(("wrong_brand", "voice_set_aside")) and p.name not in (SIDE_FILE, "voice.json")):          # the monitor's own side files (what it moved aside, its flags and proposals) name the other brand on purpose; voice.json is judged by the ASKED TOPIC (fix), because a thread may mention another brand
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                SCANNED["files"] += 1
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


def names_other_brand(text, own_slug, brands_dir="brands", terms=None):
    """FOLLOW-UP 48: (other_slug, term) when `text` names ANOTHER brand of the agency by its name or domain (whole words, a term the own brand's terms contain is never a match), else None. Brand-agnostic: read from brands/*/brand.yaml."""
    terms = terms if terms is not None else brand_terms(brands_dir)
    own = [t.lower() for t in terms.get(own_slug, [])]
    for other, ts in terms.items():
        if other == own_slug:
            continue
        for t in ts:
            if any(o in t.lower() or t.lower() in o for o in own):                   # a shared word with the own brand's terms is never a match
                continue
            if _pattern(t).search(text or ""):
                return other, t
    return None


def quarantine_voice(slug, voice, brands_dir="brands", terms=None):
    """(kept voice, removed items): an audience-voice item whose TOPIC names another brand was asked for the wrong brand (an explicit topic given for all brands was asked for each; Research tools #1-#2 of December put 166 DudeRobe items in DeFi's voice and 17 in Swoveralls'). It is taken out of this brand's voice;
    the caller keeps the removed items in a side file, nothing is deleted. A mention inside an item's own title or text (a real thread naming a competitor) is NOT removed: only the topic that was asked decides."""
    if not isinstance(voice, dict):
        return voice, []
    keep, gone = [], []
    for it in voice.get("items", []) or []:
        hit = names_other_brand(str(it.get("topic") or ""), slug, brands_dir, terms)
        (gone if hit else keep).append(it)
    if not gone:
        return voice, []
    return {**voice, "items": keep}, gone


SIDE_FILE = "wrong_brand_removed.json"


def _side_add(data_dir, slug, kind, rows):
    p = Path(data_dir) / slug / "extras" / SIDE_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    doc.setdefault(kind, []).extend(rows)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def fix(data_dir="data", brands_dir="brands"):
    """FOLLOW-UP 48 (owner, 2026-12-15: fix it properly, not just flag): (1) every brand's audience voice (extras/voice.json): items whose topic names another brand are moved out, (2) every idea-bank item whose `people_say` names another brand has that one line cleared. Both originals are kept in data/<slug>/extras/wrong_brand_removed.json
    (outside the folders the monitor scans), and voice.json keeps a .before-brand-fix copy: nothing is lost. Idempotent: a clean store changes nothing. Returns the report lines."""
    terms = brand_terms(brands_dir)
    out = []
    for slug in terms:
        vp = Path(data_dir) / slug / "extras" / "voice.json"
        if vp.is_file():
            try:
                voice = json.loads(vp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                voice = None
            if isinstance(voice, dict):
                kept_voice, gone = quarantine_voice(slug, voice, brands_dir, terms)
                if gone:
                    Path(str(vp) + ".before-brand-fix").write_text(vp.read_text(encoding="utf-8"), encoding="utf-8")
                    _side_add(data_dir, slug, "voice_items", gone)
                    vp.write_text(json.dumps(kept_voice, ensure_ascii=False, indent=1), encoding="utf-8")
                    COUNTS["quarantined"] += len(gone)
                    by = {}
                    for it in gone:
                        by[names_other_brand(str(it.get("topic") or ""), slug, brands_dir, terms)[0]] = by.get(names_other_brand(str(it.get("topic") or ""), slug, brands_dir, terms)[0], 0) + 1
                    out.append(f"brand-fix: {slug}: {len(gone)} audience-voice item(s) asked for another brand moved out of extras/voice.json ({', '.join(f'{n} for {o}' for o, n in sorted(by.items()))}); kept in extras/{SIDE_FILE}")
        ip = Path(data_dir) / slug / "ideabank" / "items.json"
        if ip.is_file():
            try:
                bank = json.loads(ip.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                bank = None
            items = (bank or {}).get("items") if isinstance(bank, dict) else None
            if isinstance(items, dict):
                cleared = []
                for iid, it in items.items():
                    say = str(it.get("people_say") or "")
                    if say and names_other_brand(say, slug, brands_dir, terms):
                        cleared.append({"id": iid, "people_say": say})
                        it["people_say"] = ""
                if cleared:
                    Path(str(ip) + ".before-brand-fix").write_text(ip.read_text(encoding="utf-8"), encoding="utf-8")
                    _side_add(data_dir, slug, "people_say", cleared)
                    ip.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")
                    COUNTS["quarantined"] += len(cleared)
                    out.append(f"brand-fix: {slug}: {len(cleared)} idea-bank `people_say` line(s) naming another brand cleared; kept in extras/{SIDE_FILE}")
    return out or ["brand-fix: nothing to fix: no brand's audience voice or idea bank carries another brand's topic or words"]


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
                COUNTS["applied"] += 1
                changed = True
                continue
            Path(str(f) + ".before-brand-fix").write_text(text, encoding="utf-8")
            f.write_text(new, encoding="utf-8")
            r["decision"] = "applied"
            COUNTS["applied"] += 1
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


def summary_line(brands, scanned, found, quarantined, applied, pending):
    """FOLLOW-UP 70 item 4: the one line a scheduled run is read by."""
    return (f"wrong-brand monitor SUMMARY: {brands} brand(s) scanned over {scanned} file(s); {found} foreign or wrong-brand row(s) found" + (" (proposals written, nothing deleted)" if found else " (none)")
            + f"; {quarantined} quarantined by the fix this run; approved proposals: {applied} applied, {pending} still waiting for your decision")


def _pending(data_dir):
    n = 0
    for path in Path(data_dir).glob(f"*/{PROPOSALS}"):
        try:
            n += sum(1 for r in json.loads(path.read_text(encoding="utf-8")).get("proposals", []) if r.get("decision") == "pending")
        except (OSError, ValueError):
            continue
    return n


def run(data_dir="data", brands_dir="brands", fix_it=False, apply=False, write=False):
    """FOLLOW-UP 71 item 4: the whole monitor as ONE call that returns STRUCTURED counts (a dict), never text to parse: {'brands', 'files', 'found', 'quarantined', 'applied', 'pending', 'lines', 'findings'}.
    FOLLOW-UP 73 item 4: the DEFAULT call is READ-ONLY (fix_it=False, apply=False, write=False): it scans and counts and changes nothing. Rows move only with fix_it, the owner's approved proposals apply only with apply, and the flags and proposal files are written only with write: each an explicit act. What the live workflows (Collect, Brief, Sheets, Sync) and the audit use."""
    COUNTS["quarantined"] = COUNTS["applied"] = 0
    lines_out = []
    if apply:
        lines_out += apply_approved(data_dir, brands_dir)                                           # the owner's own approval is the act; nothing else writes here
    if fix_it:
        lines_out += fix(data_dir, brands_dir)
    fnd = scan(data_dir, brands_dir)
    _kept = kept(data_dir)
    fnd = [f for f in fnd if (f[0], f[1], f[3]) not in _kept]                                      # a finding the person decided to keep is not raised again
    if write:
        correct(fnd, data_dir)
        propose(fnd, data_dir, brands_dir)
    lines_out += lines(fnd, brands_dir)
    return {"brands": len(brand_terms(brands_dir)), "files": SCANNED["files"], "found": len(fnd), "quarantined": COUNTS["quarantined"], "applied": COUNTS["applied"], "pending": _pending(data_dir),
            "lines": lines_out, "findings": fnd}


def live_check_line(where, data_dir="data", brands_dir="brands"):
    """FOLLOW-UP 71 item 4: the READ-ONLY guard inside a live run (Collect, Brief, Sheets, Sync): one line that says what it scanned and found; it changes nothing and never stops the run (a guard that cannot run says so)."""
    try:
        r = run(data_dir, brands_dir, fix_it=False, apply=False, write=False)
    except Exception as exc:                                                                       # noqa: BLE001 - a guard that cannot run says so; it never blocks the run
        return f"wrong-brand monitor ({where}, read-only): NOT RUN: {exc.__class__.__name__}: {str(exc)[:120]}"
    return (f"wrong-brand monitor ({where}, read-only) SUMMARY: {r['brands']} brand(s) scanned over {r['files']} file(s); {r['found']} foreign or wrong-brand row(s) found"
            + (" (the daily monitor writes proposals; nothing was changed here)" if r["found"] else " (none)") + f"; {r['pending']} proposal(s) waiting for your decision")


def main(argv=None):
    a = list(argv if argv is not None else sys.argv[1:])
    autofix = "--fix" in a                                                                       # FOLLOW-UP 72 item 4: moving rows aside is an explicit act (--fix); the default run only scans and writes proposals, it never rewrites data (the daily schedule used to mutate by default)
    apply = "--apply-approved" in a
    readonly = "--read-only" in a
    propose_flag = "--propose" in a                                                              # FOLLOW-UP 73 item 4: writing the flag and proposal files is its own explicit act (--propose); --fix does it too
    a = [x for x in a if x not in ("--fix", "--no-fix", "--apply-approved", "--read-only", "--propose")]
    if a and a[0].startswith("--"):
        print("usage: python -m contentintel.brand_guard [data_dir [brands_dir]] | --apply-approved [data_dir [brands_dir]] (also --propose to write the proposals, --fix to move wrong-brand rows aside, --read-only)")
        return 2
    data_dir = a[0] if a else "data"
    brands_dir = a[1] if len(a) > 1 else "brands"
    r = run(data_dir, brands_dir, fix_it=autofix and not readonly, apply=apply and not readonly, write=(autofix or propose_flag) and not readonly)          # FOLLOW-UP 73 item 4: the flags and proposals are written only with --fix; a scheduled run (--apply-approved alone) never creates or empties one
    for line in r["lines"]:
        print(line)
    print(summary_line(r["brands"], r["files"], r["found"], r["quarantined"], r["applied"], r["pending"]))
    if r["found"] and not readonly and not (autofix or propose_flag):
        print(f"brand-fix: {r['found']} finding(s) counted; NO proposal or flag was written (a default run changes nothing): run it by hand with write_proposals ticked (--propose) to write the proposals, or move_rows (--fix) to also move the rows")
    elif r["found"] and not readonly:
        print(f"brand-fix: {r['found']} proposal(s) written to data/<brand>/{PROPOSALS} as pending: set decision to apply or keep in GitHub's editor, then run the monitor with --apply-approved (nothing is rewritten until then)")
    return 1 if r["found"] else 0


if __name__ == "__main__":
    sys.exit(main())
