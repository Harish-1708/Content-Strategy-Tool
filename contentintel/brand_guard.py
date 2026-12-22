"""Wrong-brand-data monitor (Follow-up 42 item 17): a brand's own output (briefs, idea bank) must never carry another brand's name or web address.

Brand-agnostic: the terms are read from every brands/<slug>/brand.yaml (the brand's name and domain), nothing is written in code. A file under data/<slug>/briefs or data/<slug>/ideabank that names ANOTHER brand is a finding.
The correction never deletes: each finding is written to data/<slug>/wrong_brand_flags.json (file, other brand, term, a snippet), so the owner and the next run can see and exclude it, and the run prints one line per finding.
`python -m contentintel.brand_guard` prints the lines and exits 1 on a finding."""
from __future__ import annotations

import json
import os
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
    del ALLOWED[:]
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
                            if folder in COMPETITOR_FOLDERS:                                    # AUDIT-FIX W06: in an analysis or search file, a mention that is plainly competitor context is reported as allowed, not as a wrong-brand row
                                m = _first_not_competitor(_pattern(t), text, f.suffix)
                                if m is None:
                                    first = _pattern(t).search(text)
                                    s = max(0, first.start() - 30)
                                    ALLOWED.append((slug, str(f.relative_to(data_dir)), other, t, " ".join(text[s:first.end() + 30].split())))
                                    break
                            s = max(0, m.start() - 30)
                            findings.append((slug, str(f.relative_to(data_dir)), other, t, " ".join(text[s:m.end() + 30].split())))
                            break
    return findings


# AUDIT-FIX W06: competitor context, defined narrowly. Only files in a brand's analysis and search folders (research/, extras/) qualify: briefs/ and ideabank/ are the brand's own output, where any other brand's name stays a finding.
# Inside those files a mention counts as competitor context only when EVERY mention of that brand in the file is either (1) in a search record (a .jsonl line) whose own `query` asks for competitors or rivals,
# or (2) in the same sentence as one of the words below, close before or just after the name ("Competitors like X and Y"). One mention outside that context keeps the whole file a finding. No brand name is written here: the brands come from brands/<slug>/brand.yaml.
COMPETITOR_FOLDERS = ("research", "extras")
_COMPETITOR_WORDS = re.compile(r"(?<![A-Za-z])(competitors?|competing|rivals?)(?![A-Za-z])", re.I)
_SENTENCE_END = re.compile(r"(\\n|[.!?\n\"])")
ALLOWED = []                                                                                           # AUDIT-FIX W06: (slug, file, other_brand, term, snippet) the last scan reported as an allowed competitor mention


def _same_sentence(text, start, end, before=90, after=40):
    """The text around a match, cut at the nearest sentence end on each side (a full stop, a line break, an escaped \\n in JSON, or a JSON quote)."""
    left = text[max(0, start - before):start]
    cut = [m.end() for m in _SENTENCE_END.finditer(left)]
    left = left[cut[-1]:] if cut else left
    right = text[end:end + after]
    m = _SENTENCE_END.search(right)
    return left + text[start:end] + (right[:m.start()] if m else right)


def _first_not_competitor(pattern, text, suffix):
    """AUDIT-FIX W06: the first mention that is NOT competitor context, or None when every mention is."""
    queries = {}
    if suffix == ".jsonl":
        pos = 0
        for line in text.split("\n"):
            try:
                rec = json.loads(line)
            except ValueError:
                rec = None
            if isinstance(rec, dict) and _COMPETITOR_WORDS.search(str(rec.get("query") or "")):
                queries[(pos, pos + len(line))] = True
            pos += len(line) + 1
    for m in pattern.finditer(text):
        if any(a <= m.start() < b for a, b in queries):
            continue
        if _COMPETITOR_WORDS.search(_same_sentence(text, m.start(), m.end())):
            continue
        return m
    return None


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


BACKUP_DIR_NAME = "brand-fix-backups"


def _backup_path(f, data_dir):
    """AUDIT-FIX D02: where the copy of a file is kept before Brand fix changes it. It used to be <file>.before-brand-fix NEXT TO the file, inside data/, so every later `git add -f data` committed
    3-4 MB copies into the repository. The copy now goes to brand-fix-backups/<the same path under data>.before-brand-fix, BESIDE the data folder (outside every path a save step adds; the folder is
    in .gitignore), where it exists for the whole run; the Brand fix workflow keeps it as a run artifact. BRAND_FIX_BACKUP_DIR names another folder. The parent folder is created."""
    root = Path(os.environ.get("BRAND_FIX_BACKUP_DIR") or (Path(data_dir).resolve().parent / BACKUP_DIR_NAME))
    try:
        rel = Path(f).resolve().relative_to(Path(data_dir).resolve())
    except ValueError:
        rel = Path(Path(f).name)
    out = root / (str(rel) + ".before-brand-fix")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def fix(data_dir="data", brands_dir="brands"):
    """FOLLOW-UP 48 (owner, 2026-12-15: fix it properly, not just flag): (1) every brand's audience voice (extras/voice.json): items whose topic names another brand are moved out, (2) every idea-bank item whose `people_say` names another brand has that one line cleared. Both originals are kept in data/<slug>/extras/wrong_brand_removed.json
    (outside the folders the monitor scans), and voice.json keeps a .before-brand-fix copy (AUDIT-FIX D02: in brand-fix-backups/ beside data/, see _backup_path): nothing is lost. Idempotent: a clean store changes nothing. Returns the report lines."""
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
                    _backup_path(vp, data_dir).write_text(vp.read_text(encoding="utf-8"), encoding="utf-8")          # AUDIT-FIX D02: outside data/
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
                    _backup_path(ip, data_dir).write_text(ip.read_text(encoding="utf-8"), encoding="utf-8")          # AUDIT-FIX D02: outside data/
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
            _backup_path(f, data_dir).write_text(text, encoding="utf-8")
            f.write_text(new, encoding="utf-8")
            r["decision"] = "applied"
            COUNTS["applied"] += 1
            changed = True
            out.append(f"brand-fix: {slug}: {r['file']}: {n} mention(s) of {r['term']!r} replaced by {r['replace_with']!r}; the original is kept as {_backup_path(f, data_dir)} (outside data/, kept as this run's artifact)")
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
    allowed = list(ALLOWED)
    _kept = kept(data_dir)
    fnd = [f for f in fnd if (f[0], f[1], f[3]) not in _kept]                                      # a finding the person decided to keep is not raised again
    _known = recorded(data_dir)                                                                     # AUDIT-FIX W06: read BEFORE this run writes anything, so a finding first recorded by this very run still counts as new
    new = [f for f in fnd if (f[0], f[1], f[3]) not in _known]
    if write:
        correct(fnd, data_dir)
        propose(fnd, data_dir, brands_dir)
    lines_out += lines(fnd, brands_dir)
    lines_out += new_lines(fnd, new, allowed)
    return {"brands": len(brand_terms(brands_dir)), "files": SCANNED["files"], "found": len(fnd), "quarantined": COUNTS["quarantined"], "applied": COUNTS["applied"], "pending": _pending(data_dir),
            "lines": lines_out, "findings": fnd, "new": len(new), "new_findings": new, "allowed": allowed}


def recorded(data_dir="data"):
    """AUDIT-FIX W06: {(slug, file, term)} the monitor already RECORDED: every row of data/<slug>/wrong_brand_proposals.json (pending, apply, applied; keep is excluded earlier) and of data/<slug>/wrong_brand_flags.json.
    These are the last results written by Brand fix (write_proposals / move_rows). A finding that is not in them is NEW. Read only: nothing is written here."""
    out = set()
    for name, key in ((PROPOSALS, "proposals"), ("wrong_brand_flags.json", "flagged")):
        for path in Path(data_dir).glob(f"*/{name}"):
            try:
                for r in json.loads(path.read_text(encoding="utf-8")).get(key, []):
                    if isinstance(r, dict) and r.get("file") and r.get("term"):
                        out.add((path.parent.name, r["file"], r["term"]))
            except (OSError, ValueError, AttributeError):
                continue
    return out


def new_lines(findings, new, allowed):
    """AUDIT-FIX W06: the added lines: which findings are NEW against the last recorded result, which are already recorded, and which mentions were allowed as competitor context. Every finding is still printed by lines() above."""
    out = [f"wrong-brand monitor: {len(new)} of {len(findings)} finding(s) NEW (not yet in data/<brand>/{PROPOSALS} or wrong_brand_flags.json)"]
    for slug, f, other, t, _snip in new:
        out.append(f"wrong-brand NEW: {slug}: {f} names {other} ({t!r})")
    if len(findings) > len(new):
        out.append(f"::warning::wrong-brand monitor: {len(findings) - len(new)} finding(s) already recorded and waiting for your apply/keep decision in data/<brand>/{PROPOSALS} (known, so they do not turn the read-only monitor red)")
    for slug, f, other, t, snip in allowed:
        out.append(f"competitor mention (allowed): {slug}: {f} names {other} ({t!r}) in competitor context: ...{snip}...")
    return out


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
    new_only = readonly or os.environ.get("BRAND_GUARD_NEW_ONLY", "").strip().lower() == "true"          # AUDIT-FIX W06: the read-only monitor (In-use audit) and the scheduled Brand fix (env set in brand-fix.yml) turn red only on a NEW finding; a plain call keeps exit 1 on any finding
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
    if new_only:
        print(f"wrong-brand monitor: exit is red only for a NEW finding (read-only or BRAND_GUARD_NEW_ONLY): {r['new']} new, {r['found'] - r['new']} already recorded")
        return 1 if r["new"] else 0
    return 1 if r["found"] else 0


if __name__ == "__main__":
    sys.exit(main())
