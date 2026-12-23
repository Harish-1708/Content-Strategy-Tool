"""ANSWERS-11 (owner decision 2026-12-22, D03): the benchmark / competitor page CHECKER.

Before a benchmark or competitor Page is followed (Ad Library, Facebook Page posts, the competitor peers, the Observatory's competitor discovery, the Idea Bank), it is checked for fit with the brand:
  1. cheap, deterministic signals first: a page whose name says agency / marketing / advertising / "for Business" (an agency, a marketing service or an ad platform's own page such as Meta for Business) is WRONG;
     a page whose name carries one of the brand's own catalogue words (snack, robe, overalls ...) fits as a direct rival;
  2. everything else is asked of the AI pool (its own ranked job lane benchmark_check_json in ai_lanes.yaml: free pool first, Claude last through the routed client), one batched call per brand.
A WRONG page is auto-skipped with its reason; an uncertain one is flagged for a person (printed, and in the Benchmarks tab's fit_check column); everything else is kept.
A benchmark from ANOTHER industry chosen for the quality of its advertising (Apple, Nike, Whirlpool in Defi Snacks' seeds) is a deliberate cross-industry benchmark: it is never skipped for being another industry.
The owner's own decisions in brands/<brand>/research.yaml (ads: benchmark_pages: Name: PAGE_ID or skip) always win and are never checked or changed.
Results are written at run time to data/<brand>/research/benchmark_checks.json (nothing is deleted from benchmarks.json). Owner switch: research.yaml collectors.benchmarks.check_fit (ON by default)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import benchmarks as bench

VERSION = 1
FILE = "benchmark_checks.json"
RECHECK_DAYS = 30
MAX_PER_CALL = 12
SKIP_KINDS = ("agency_or_service", "ad_platform", "not_a_brand")                 # the only kinds the AI may auto-skip; another industry is NEVER a reason
WRONG_WORDS = re.compile(r"(?<![a-z])(agency|agencies|marketing|advertising|media buying|digital media|seo|web design|web development|consulting|consultancy|consultants?|"
                         r"for business|business suite|ads manager|lead generation|growth hacking|ppc|social media management)(?![a-z])", re.I)
PLATFORMS = re.compile(r"^(meta|facebook|instagram|google|tiktok|pinterest|snapchat|youtube|linkedin|twitter|x|amazon|shopify)\s+(for business|business|ads|advertising|marketing|creative center|for creators)$", re.I)
STOP = {"the", "and", "with", "for", "from", "pack", "bundle", "gift", "card", "set", "box", "size", "kids", "mini", "new", "coming", "soon", "edition", "limited",
        "black", "white", "navy", "blue", "pink", "green", "grey", "gray", "red", "milk", "dark", "salt", "insurance", "melting", "variety", "sample",
        "your", "build", "free", "good", "something", "search", "second", "whole", "setup", "core", "light", "merch", "party", "house", "family", "couple", "flavor", "flavored",
        "thick", "youth", "personalization", "midnight", "forest", "garden", "heather", "sticker", "stripe", "rust", "naps", "athletic"}

SYSTEM = ("You check whether Facebook advertiser Pages are worth following as benchmarks for ONE brand's advertising research. Reply with ONLY a JSON object: one key per page key given, each "
          "{\"verdict\": \"keep\" | \"skip\" | \"uncertain\", \"kind\": \"direct\" | \"adjacent\" | \"cross_industry\" | \"agency_or_service\" | \"ad_platform\" | \"not_a_brand\" | \"unknown\", "
          "\"confidence\": 0.0-1.0, \"reason\": \"one short sentence\"}.\n"
          "keep: a consumer brand whose own ads are worth studying: a direct rival, a neighbouring category, OR a brand from ANY other industry known for the craft of its advertising "
          "(for a snack brand, Nike or Apple are valid cross_industry benchmarks: NEVER skip a page only because it is another industry).\n"
          "skip: ONLY when the page is not a consumer brand at all: a marketing or advertising agency, a marketing or ads service (agency_or_service), an advertising platform's own page "
          "such as 'Meta for Business' (ad_platform), or a page that is no brand (a person, a fan page, a local listing) (not_a_brand).\n"
          "uncertain: you cannot tell from the name and the brand profile. Do not invent facts.")
PROBE_USER = ("Brand: Probe Snacks (sells: chocolate superfood bites, protein shakes)\n\nPages:\n- p1: KIND Snacks\n- p2: Bitsmith Agency, LLC | Atlanta GA\n- p3: Meta for Business\n- p4: Nike")


def probe_score(out):
    """The pool-retest probe of this job (contentintel/ai/ranking.py): the snack rival is kept, the agency and Meta's own page are skipped, Nike (another industry) is NOT skipped."""
    got = parse_verdicts(out, {"p1", "p2", "p3", "p4"})
    want = {"p1": "keep", "p2": "skip", "p3": "skip"}
    right = sum(1 for k, v in want.items() if got.get(k, {}).get("verdict") == v)
    nike_ok = got.get("p4", {}).get("verdict") in ("keep", "uncertain")
    return round(0.15 * (len(got) == 4) + 0.6 * right / 3 + 0.25 * nike_ok, 3)


def check_fit_on(research_config="research.yaml"):
    """The owner switch collectors.benchmarks.check_fit in research.yaml (ON unless it is written false). Read here so the parts outside Collect (Facebook posts, research tools, discovery) follow the same switch."""
    try:
        import yaml
        data = yaml.safe_load(Path(research_config).read_text(encoding="utf-8")) or {}
        val = (((data.get("collectors") or {}).get("benchmarks") or {}).get("check_fit", True))
    except Exception:                                                                    # noqa: BLE001 - an unreadable file never switches the owner's feature off
        return True
    return val is not False


def _path(data_dir, slug):
    return Path(data_dir) / slug / "research" / FILE


def load_checks(data_dir, slug):
    try:
        doc = json.loads(_path(data_dir, slug).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) and isinstance(doc.get("items"), dict) else {"version": VERSION, "items": {}}
    except (OSError, ValueError):
        return {"version": VERSION, "items": {}}


def save_checks(data_dir, slug, checks):
    p = _path(data_dir, slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(checks, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")


def auto_skips(checks):
    """{norm key: (name, reason)} the checker set to skip."""
    return {k: (e.get("name", k), e.get("reason", "")) for k, e in (checks or {}).get("items", {}).items() if isinstance(e, dict) and e.get("verdict") == "skip"}


def skip_keys(manual, checks=None, use_checks=True):
    """ANSWERS-11 (N7): every name that must NOT be followed: the owner's `skip` in research.yaml plus, while the owner switch is on, the checker's auto-skips. Keys are bench.norm_name keys."""
    out = {bench.norm_name(n) for n, v in (manual or {}).items() if str(v).strip().lower() in bench.SKIP_WORDS}
    if use_checks:
        out |= set(auto_skips(checks))
    return out


def with_auto_skips(cfg, checks, use_checks=True):
    """A copy of a brand's collect config whose ads.benchmark_pages also carries the checker's auto-skips as `skip` (the owner's own entries are never overwritten), so every part that reads it honours them."""
    import copy
    if not use_checks or not auto_skips(checks):
        return cfg
    out = copy.deepcopy(cfg)
    pages = out.setdefault("ads", {}).setdefault("benchmark_pages", {}) or {}
    have = {bench.norm_name(n) for n in pages}
    for key, (name, _why) in auto_skips(checks).items():
        if key not in have:
            pages[name] = "skip"
    out["ads"]["benchmark_pages"] = pages
    return out


def catalogue_words(store, slug, brand_name=""):
    """The brand's own category words: from its catalogue (product types, titles, categories, families) and the generic words of its name (Defi Snacks -> snacks). Singular forms; the brand's own distinctive word is left out."""
    words = {}
    try:
        products = (store.load_latest(slug) or {}).get("products", {})
    except Exception:                                                                    # noqa: BLE001
        products = {}
    own = {w for w in re.findall(r"[a-z]+", str(brand_name).lower())[:1]}
    for r in products.values():
        for field_ in ("product_type", "category", "family", "title"):
            for w in re.findall(r"[a-z]{4,}", str(r.get(field_) or "").lower()):
                w = _sing(w)
                if w not in STOP and w not in own:
                    words[w] = words.get(w, 0) + 1
    base = {w for w, n in words.items() if n >= 2}
    base |= {_sing(w) for w in re.findall(r"[a-z]{4,}", str(brand_name).lower()) if w not in own and _sing(w) not in STOP}
    return base


def _sing(w):
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def rule_check(name, page_name, cat_words):
    """(verdict, kind, reason) from the page's own name: ('skip', ...) for an agency, marketing service or ad platform's own page; ('keep', 'direct', ...) when it carries one of the brand's catalogue words; ('ai', '', '') otherwise."""
    for text in (str(name or ""), str(page_name or "")):
        m = WRONG_WORDS.search(text)
        if m:
            return "skip", "agency_or_service", f"the page name says '{m.group(1)}': an agency, a marketing service or an ad platform's business page, not a brand whose ads are worth following"
        if PLATFORMS.match(text.split("|")[0].strip()):
            return "skip", "ad_platform", "an advertising platform's own page, not a brand"
    toks = {_sing(w) for w in re.findall(r"[a-z]{4,}", f"{name} {page_name}".lower())}
    hit = sorted(toks & set(cat_words))
    if hit:
        return "keep", "direct", f"the page name carries the brand's own catalogue word '{hit[0]}'"
    return "ai", "", ""


def parse_verdicts(out, keys):
    """{key: {verdict, kind, confidence, reason}} for the keys asked; anything unusable is left out (that page stays as it is: never skipped on a bad answer)."""
    if isinstance(out, str):
        try:
            out = json.loads(out)
        except ValueError:
            return {}
    if not isinstance(out, dict):
        return {}
    got = {}
    for k in keys:
        v = out.get(k)
        if isinstance(v, dict) and v.get("verdict") in ("keep", "skip", "uncertain"):
            try:
                conf = float(v.get("confidence", 0))
            except (TypeError, ValueError):
                conf = 0.0
            got[k] = {"verdict": v["verdict"], "kind": str(v.get("kind") or "unknown"), "confidence": max(0.0, min(1.0, conf)), "reason": str(v.get("reason") or "")[:200]}
    return got


def _age_days(at, now):
    return bench._age_days(at, now)


def run_check(brand, store, state, manual, judge, now, *, cat_words=None, profile="", dry_run=False):
    """Check every benchmark / competitor page of this brand that has no fresh verdict. Returns (checks, lines). `judge` is a routed client with json_task (free pool first, Claude last) or None.
    The owner's own pages and skips (manual) and the brand's own page are never checked. A page whose page id changed, or whose verdict is older than RECHECK_DAYS, is checked again; an AI answer that cannot be read changes nothing."""
    checks = load_checks(store.data_dir, brand.slug)
    items = checks.setdefault("items", {})
    manual_keys = {bench.norm_name(n) for n in (manual or {})}
    cat_words = catalogue_words(store, brand.slug, brand.name) if cat_words is None else cat_words
    lines, ask, changed, checkable = [], [], False, 0
    for key, e in sorted((state or {}).get("items", {}).items()):
        if not isinstance(e, dict) or e.get("kind") == "own" or key in manual_keys or e.get("status") not in ("resolved", "ambiguous"):
            continue
        checkable += 1
        prev = items.get(key) or {}
        fresh = prev and prev.get("page_id") == e.get("page_id", "") and _age_days(prev.get("checked_at"), now) < RECHECK_DAYS and prev.get("verdict") in ("keep", "skip", "review")
        if fresh:
            continue
        verdict, kind, reason = rule_check(e.get("name"), e.get("page_name"), cat_words)
        if verdict == "ai":
            ask.append((key, e))
            continue
        items[key] = {"name": e.get("name", key), "page_name": e.get("page_name", ""), "page_id": e.get("page_id", ""), "verdict": verdict, "kind": kind, "reason": reason, "by": "rules", "checked_at": now}
        changed = True
    for i in range(0, len(ask), MAX_PER_CALL):
        part = ask[i:i + MAX_PER_CALL]
        keys = {f"p{n + 1}": (key, e) for n, (key, e) in enumerate(part)}
        got, by = {}, ""
        if judge is not None:
            user = (f"Brand: {brand.name} (sells: {', '.join(sorted(cat_words)[:12]) or 'see profile'})\n" + (f"Profile: {profile[:600]}\n" if profile else "")
                    + "\nPages:\n" + "\n".join(f"- {k}: {e.get('name', '')}" + (f" | page name: {e.get('page_name')}" if e.get("page_name") and e.get("page_name") != e.get("name") else "") for k, (_key, e) in keys.items()))
            try:
                got = parse_verdicts(judge.json_task(SYSTEM, user, max_tokens=900), set(keys))
                by = "ai:" + str(getattr(judge, "last_route", "") or "benchmark_check_json")
            except Exception as exc:                                                        # noqa: BLE001 - no answer: nothing is skipped, the pages stay and are checked next run
                lines.append(f"benchmark check: {brand.slug}: the AI check could not answer ({exc.__class__.__name__}); {len(keys)} page(s) stay as they are and are checked next run")
        elif not dry_run:
            lines.append(f"benchmark check: {brand.slug}: no AI route for the check; {len(keys)} page(s) not checked yet (kept, never skipped without a check)")
        for k, (key, e) in keys.items():
            v = got.get(k)
            if not v:
                continue
            verdict = v["verdict"]
            if verdict == "skip" and (v["kind"] not in SKIP_KINDS or v["confidence"] < 0.8):
                verdict = "review"                                                            # another industry, or a doubtful skip: a person decides; it is never skipped just for being another industry
            elif verdict == "uncertain":
                verdict = "review"
            items[key] = {"name": e.get("name", key), "page_name": e.get("page_name", ""), "page_id": e.get("page_id", ""), "verdict": verdict, "kind": v["kind"], "confidence": v["confidence"],
                          "reason": v["reason"], "by": by, "checked_at": now}
            changed = True
    if changed and not dry_run:
        checks["version"] = VERSION
        save_checks(store.data_dir, brand.slug, checks)
    if checkable or items:
        lines += summary_lines(brand.slug, checks)                                            # nothing to check and nothing on record: nothing to say
    return checks, lines


def summary_lines(slug, checks):
    items = (checks or {}).get("items", {})
    skip = sorted((e.get("name", k), e.get("reason", "")) for k, e in items.items() if e.get("verdict") == "skip")
    review = sorted((e.get("name", k), e.get("reason", "")) for k, e in items.items() if e.get("verdict") == "review")
    keep = sum(1 for e in items.values() if e.get("verdict") == "keep")
    out = [f"benchmark check: {slug}: {keep} kept, {len(skip)} auto-skipped (wrong page), {len(review)} need you (uncertain); results in data/{slug}/research/{FILE}"]
    out += [f"  AUTO-SKIPPED {n}: {why}" for n, why in skip]
    out += [f"  NEEDS YOU   {n}: {why or 'the check could not tell'} (decide in brands/{slug}/research.yaml -> ads: benchmark_pages: {n}: PAGE_ID or skip)" for n, why in review]
    return out


def fit_cell(checks, key, manual=None):
    """The Benchmarks tab's fit_check cell for one benchmark: the owner's decision, or the checker's verdict and reason."""
    if manual and bench.norm_name(key) in {bench.norm_name(n) for n in manual}:
        return "decided by you in research.yaml"
    e = ((checks or {}).get("items") or {}).get(key)
    if not e:
        return ""
    label = {"keep": "kept", "skip": "AUTO-SKIPPED", "review": "NEEDS YOU"}.get(e.get("verdict"), e.get("verdict", ""))
    return f"{label}: {e.get('reason', '')}"[:300]


def with_fit_cells(rows, checks, manual=None):
    """The Benchmarks tab rows ({norm key: row}) with their fit_check cell added."""
    return {key: {**row, "fit_check": fit_cell(checks, key, manual)} for key, row in rows.items()}


def prescreen(data_dir="data", brands_dir="brands"):
    """The offline view: every brand's current benchmarks judged by the deterministic signals only (no AI). Returns markdown lines."""
    from .brands import list_brand_slugs, load_brand
    from .research import load_brand_research
    from .store import Store
    store = Store(data_dir)
    out = []
    for slug in list_brand_slugs(brands_dir):
        brand = load_brand(slug, brands_dir)
        try:
            manual = load_brand_research(brand, root=brands_dir)["collect"]["ads"]["benchmark_pages"]
        except Exception:                                                                    # noqa: BLE001
            manual = {}
        words = catalogue_words(store, slug, brand.name)
        state = bench.clean_state(store.read_benchmarks(slug))
        out.append(f"## {brand.name} ({slug})")
        out.append(f"Catalogue words used for the direct-rival signal: {', '.join(sorted(words)) or '(none)'}")
        out.append("")
        out.append("| Benchmark | Page name | Status | Owner's choice | Deterministic signal | What the checker would do |")
        out.append("|---|---|---|---|---|---|")
        mk = {bench.norm_name(n): v for n, v in manual.items()}
        for key, e in sorted(state["items"].items()):
            if e.get("kind") == "own":
                out.append(f"| {_cell(e['name'])} | {_cell(e.get('page_name', ''))} | {e['status']} | - | the brand's own page | never checked |")
                continue
            if key in mk:
                out.append(f"| {_cell(e['name'])} | {_cell(e.get('page_name', ''))} | {e['status']} | {mk[key]} | - | owner decided: never changed |")
                continue
            verdict, kind, reason = rule_check(e.get("name"), e.get("page_name"), words)
            act = {"skip": "AUTO-SKIP (wrong page)", "keep": "keep (direct rival)", "ai": "ask the AI pool (keep / skip only agency-platform-not-a-brand / else flag for you)"}[verdict]
            out.append(f"| {_cell(e['name'])} | {_cell(e.get('page_name', ''))} | {e['status']} | - | {reason or 'no signal from the name'} | {act} |")
        out.append("")
    return out


def _cell(text):
    return str(text or "").replace("|", "/")


def main(argv=None):
    """`python -m contentintel.benchmark_check [--prescreen]`: prints the stored checks of every brand, or the deterministic pre-screen (no AI, nothing written)."""
    import sys
    a = list(argv if argv is not None else sys.argv[1:])
    if "--prescreen" in a:
        print("\n".join(prescreen()))
        return 0
    from .brands import list_brand_slugs
    for slug in list_brand_slugs("brands"):
        print("\n".join(summary_lines(slug, load_checks("data", slug))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
