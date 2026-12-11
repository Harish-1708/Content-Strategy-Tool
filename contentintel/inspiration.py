"""The INSPIRATION lane (Follow-up 16, N4): ideas from OUTSIDE the brand's own corner.
Collect and the Observatory look at the brand's industry and competitors, and the judge rejects anything that does not mention the brand: a 90s-Christmas POV montage with no robe in it would be dropped. This lane does the opposite:
it judges a reference on its creative MECHANISM (format, hook, structure, emotion, music feel, occasion), never on brand words, and then ADAPTS the mechanism to each brand.
Brand-agnostic by design: nothing here names a brand, an industry or an occasion. The brand is an INPUT of the adaptation (its name and what its catalogue sells), every brand folder is adapted in turn, and a new brand
needs no change. Sources, all configured in inspiration.yaml: the owner's inbox of shared references, the public Reddit archive for generic mechanism queries (free, no login), and the posts the brand filter set aside
(data/<brand>/extras/reddit_dropped.json: exactly the out-of-corner material). The adaptation extends the creative-intel adapt step (formulas.adapt_for): the same per-brand note, built from a mechanism instead of a formula."""
import hashlib
import json
import re
from pathlib import Path

import yaml

CONFIG = "inspiration.yaml"
SHARED = Path("_shared") / "inspiration.json"
KEEP = 80
DEFAULTS = {"enabled": True, "min_fit": 0.6, "per_query": 8, "max_judged": 24, "marketing_per_run": 70, "queries": [], "occasions": [], "inbox": []}

MECH_SYSTEM = ("You study short-form social creatives for their MECHANISM, not their subject. Given one reference (text, a description, or a link with the owner's note), say what makes it work in a way that could be reused "
               "by ANY brand: the format, the hook, the structure, the emotion, the feel of the music, and the occasions or seasons it fits. Ignore whether the subject relates to any particular brand; a nostalgia montage "
               "about holidays is a mechanism (a POV hook, a montage of small warm moments, one song) that works for gifts, summer, back-to-school and more. Answer JSON only: "
               '{"format": "...", "hook": "...", "structure": "...", "emotion": "...", "music_feel": "...", "occasions": ["..."], "fit": 0.0 to 1.0 for how reusable the mechanism is, "why": "one sentence"}')
MARKETING_SYSTEM = ("You are a senior marketing strategist judging a creative MECHANISM (not its subject) for any brand, from the point of view of the people who would watch it. Score three things from 0.0 to 1.0: "
                    "\"resonance\" (would real audiences connect with this: does it touch a feeling, a shared experience or a tension people recognise? Resonance counts fully even when the idea is not trending), "
                    "\"trend\" (is it riding something rising right now: use the public numbers given if any; if none are given say so in trend_basis and score only what you can know), and "
                    "\"originality\" (is it out of the box: a fresh angle rather than the format everybody already copies?). Judge the mechanism only; ignore whether the subject relates to any brand. Be strict: most references are ordinary. "
                    'Answer JSON only: {"resonance": 0.0, "trend": 0.0, "originality": 0.0, "trend_basis": "numbers used or none given", "why": "one sentence a marketer would say"}')
W_RESONANCE, W_ORIGINALITY, W_TREND = 0.55, 0.30, 0.15                      # resonance weighs most and trend least on purpose: an idea people connect with counts even when it is not trending
STRONG, TEST = 0.7, 0.5


def marketing_score(resonance, originality, trend):
    return round(W_RESONANCE * resonance + W_ORIGINALITY * originality + W_TREND * trend, 3)


def marketing_verdict(score):
    return "strong" if score >= STRONG else "worth testing" if score >= TEST else "weak"


def parse_marketing(raw):
    """{'resonance', 'trend', 'originality', 'score', 'verdict', 'trend_basis', 'why'} from the model's answer, or None. Every number comes from the model's answer; there is no default for a missing one."""
    if not isinstance(raw, dict):
        return None
    try:
        r, t, o = (max(0.0, min(1.0, float(raw[k]))) for k in ("resonance", "trend", "originality"))
    except (KeyError, TypeError, ValueError):
        return None
    score = marketing_score(r, o, t)
    return {"resonance": r, "trend": t, "originality": o, "score": score, "verdict": marketing_verdict(score), "trend_basis": str(raw.get("trend_basis", ""))[:120], "why": str(raw.get("why", ""))[:200]}


def judge_marketing(client, mech, ref):
    signals = ref.get("signals") or {}
    shown = ", ".join(f"{k} {v}" for k, v in signals.items() if v not in (None, "")) or "none given"
    user = (f"Mechanism: format {mech.get('format', '')}; hook {mech.get('hook', '')}; structure {mech.get('structure', '')}; emotion {mech.get('emotion', '')}; music {mech.get('music_feel', '')}; occasions {', '.join(mech.get('occasions') or [])}.\n"
            f"Reference (for understanding only): {ref.get('title', '')}\nPublic numbers: {shown}")
    try:
        return parse_marketing(client.json_task(MARKETING_SYSTEM, user, 400))
    except Exception:                                                                       # noqa: BLE001 - an unjudged item stays unjudged, never given a default score
        return None


ADAPT_SYSTEM = ("Adapt a creative MECHANISM to one brand. Keep the structure, the emotion and the music feel; replace the subject with moments from the brand's own world and products. Never copy the reference, never state a fact "
                "about the brand that is not given. Answer JSON only: "
                '{"concept": "a short name", "hook": "the opening line", "moments": ["3 to 6 short moments"], "music_feel": "...", "cta": "...", "claims_needed": ["any claim that would need verifying"]}')


def load_config(path=CONFIG):
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except OSError:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a mapping")
    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    cfg = {**DEFAULTS, **raw}
    cfg["enabled"] = cfg["enabled"] is not False
    cfg["min_fit"] = max(0.0, min(1.0, float(cfg["min_fit"])))
    for key in ("queries", "occasions", "inbox"):
        cfg[key] = list(cfg[key] or [])
    return cfg


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()[:90]


def gather(cfg, data_dir, brand_slugs, archive_search, now_year=""):
    """[{id, source, title, text, url}] the references to judge, freshest sources first: the owner's inbox, then archive posts for each configured mechanism query (and each occasion), then posts any brand's filter set aside.
    Read on every run: nothing is cached, so the lane follows what is current."""
    out, seen = [], set()

    def add(source, title, text, url="", signals=None):
        k = _key(title or text)
        if k and k not in seen:
            seen.add(k)
            out.append({"id": f"{source}-{hashlib.sha1(k.encode()).hexdigest()[:8]}", "source": source, "title": str(title or "")[:160], "text": str(text or "")[:900], "url": url,
                        "signals": {a: b for a, b in (signals or {}).items() if b not in (None, "")}})
    for ref in cfg["inbox"]:
        if isinstance(ref, str):
            ref = {"url": ref}
        add("inbox", ref.get("title") or ref.get("note") or ref.get("url"), ref.get("note", "") + " " + ref.get("text", ""), ref.get("url", ""))
    queries = list(cfg["queries"]) + [f"{o} nostalgia montage" for o in cfg["occasions"]] + [f"{o} POV" for o in cfg["occasions"]]
    notes = []
    for q in queries:
        rows, said = archive_search(q, cfg["per_query"])
        notes.append(said)
        for r in rows:
            add("archive", r.get("title"), r.get("body"), r.get("url", ""), {"upvotes": r.get("score") or r.get("upVotes"), "comments": r.get("num_comments") or r.get("numberOfComments"), "posted": str(r.get("created_utc") or r.get("createdAt") or "")[:10]})
    for slug in brand_slugs:
        try:
            dropped = json.loads((Path(data_dir) / slug / "extras" / "reddit_dropped.json").read_text(encoding="utf-8")).get("dropped", [])
        except (OSError, ValueError):
            continue
        for d in dropped[-20:]:
            it = d.get("item") or {}
            if d.get("why") == "off-topic":
                add("set-aside", it.get("title"), it.get("text") or it.get("body"), it.get("url", ""))
    return out[:cfg["max_judged"] * 2], notes


def parse_mechanism(raw):
    if not isinstance(raw, dict):
        return None
    try:
        fit = float(raw.get("fit"))
    except (TypeError, ValueError):
        return None
    if not (raw.get("format") or raw.get("hook") or raw.get("structure")):
        return None
    return {"format": str(raw.get("format", ""))[:120], "hook": str(raw.get("hook", ""))[:160], "structure": str(raw.get("structure", ""))[:200], "emotion": str(raw.get("emotion", ""))[:80],
            "music_feel": str(raw.get("music_feel", ""))[:80], "occasions": [str(o)[:40] for o in (raw.get("occasions") or [])][:8], "fit": max(0.0, min(1.0, fit)), "why": str(raw.get("why", ""))[:200]}


def brand_input(slug, data_dir, brands_dir="brands"):
    """What the adaptation is given about a brand: its name and what its catalogue sells. Nothing else is assumed."""
    from .brands import load_brand
    try:
        name = load_brand(slug, brands_dir).name
    except Exception:                                                                       # noqa: BLE001
        name = slug
    try:
        data = json.loads((Path(data_dir) / slug / "catalogue" / "products.json").read_text(encoding="utf-8"))
        titles = [str(p.get("title", "")) for p in (data.values() if isinstance(data, dict) else data) if isinstance(p, dict) and not p.get("excluded")][:8]
    except (OSError, ValueError):
        titles = []
    return {"slug": slug, "name": name, "sells": ", ".join(t for t in titles if t)}


def adapt(client, mech, ref, brand):
    user = (f"Mechanism: format {mech['format']}; hook {mech['hook']}; structure {mech['structure']}; emotion {mech['emotion']}; music {mech['music_feel']}.\n"
            f"Reference (for understanding only, never copy): {ref['title']}\nBrand: {brand['name']}\nIt sells: {brand['sells'] or 'not known'}")
    try:
        got = client.json_task(ADAPT_SYSTEM, user, 700)
    except Exception as exc:                                                                 # noqa: BLE001 - one failed adaptation must not stop the others
        return None, f"{brand['slug']}: {exc.__class__.__name__}"
    if not isinstance(got, dict) or not (got.get("hook") or got.get("concept")):
        return None, f"{brand['slug']}: no usable adaptation"
    return {"concept": str(got.get("concept", ""))[:80], "hook": str(got.get("hook", ""))[:160], "moments": [str(m)[:120] for m in (got.get("moments") or [])][:6], "music_feel": str(got.get("music_feel", ""))[:80],
            "cta": str(got.get("cta", ""))[:100], "claims_needed": [str(c)[:100] for c in (got.get("claims_needed") or [])][:4], "status": "proposal: nothing here is canon, posted or sent"}, ""


def run(cfg, client, refs, brands, now, *, previous=None):
    """The saved record: each reference judged on mechanism (kept at `min_fit` or more), then adapted for EVERY brand. Returns (record, lines)."""
    lines, kept, judged = [], [], 0
    earlier = {i.get("id") for i in (previous or {}).get("items", [])} | {i.get("url") for i in (previous or {}).get("items", []) if i.get("url")}
    fresh = [r for r in refs if r["id"] not in earlier and not (r.get("url") and r["url"] in earlier)]
    todo = fresh[:cfg["max_judged"]]
    lines.append(f"inspiration: {len(refs)} reference(s) gathered; {len(refs) - len(fresh)} already kept in an earlier run (skipped); {len(fresh) - len(todo)} over this run's limit of {cfg['max_judged']} (not judged now, gathered again next run); {len(todo)} judged now")
    for ref in todo:
        try:
            mech = parse_mechanism(client.json_task(MECH_SYSTEM, f"Reference ({ref['source']}): {ref['title']}\n{ref['text']}\n{ref['url']}", 500))
        except Exception as exc:                                                              # noqa: BLE001
            lines.append(f"inspiration: {ref['id']}: not judged ({exc.__class__.__name__})")
            continue
        judged += 1
        if not mech:
            lines.append(f"inspiration: {ref['id']}: no usable answer")
        elif mech["fit"] < cfg["min_fit"]:
            lines.append(f"inspiration: {ref['id']}: mechanism fit {mech['fit']:.2f}, below {cfg['min_fit']:.2f}: set aside ({mech['why'][:80]})")
        else:
            kept.append((ref, mech))
    items = []
    for ref, mech in kept:
        per_brand, why = {}, []
        for b in brands:
            got, miss = adapt(client, mech, ref, b)
            if got:
                per_brand[b["slug"]] = got
            else:
                why.append(miss)
        market = judge_marketing(client, mech, ref)
        items.append({"id": ref["id"], "source": ref["source"], "title": ref["title"], "url": ref["url"], "found_at": now, "mechanism": mech, "adapted": per_brand, "not_adapted": why, "signals": ref.get("signals") or {}, **({"marketing": market} if market else {})})
        lines.append(f"inspiration: {ref['id']} ({ref['source']}): {mech['format'][:50]} / {mech['hook'][:60]}: fit {mech['fit']:.2f}, adapted for {len(per_brand)} of {len(brands)} brand(s)")
    old = [i for i in (previous or {}).get("items", []) if i.get("id") not in {x["id"] for x in items}]
    budget = int(cfg.get("marketing_per_run", 70))
    done = 0
    for it in old:                                                                  # F26 N4: the references already stored get the marketing judgment too (those without one, up to marketing_per_run a run)
        if "marketing" not in it and done < budget and it.get("mechanism"):
            done += 1
            got = judge_marketing(client, it["mechanism"], {"title": it.get("title", ""), "signals": it.get("signals") or {}})
            if got:
                it["marketing"] = got
    if done:
        lines.append(f"inspiration: marketing judgment run on {done} stored reference(s): " + ", ".join(f"{k} {n}" for k, n in sorted(__import__('collections').Counter(i["marketing"]["verdict"] for i in old if i.get("marketing")).items())))
    for it in items:
        if it.get("marketing"):
            lines.append(f"inspiration: {it['id']} marketing: {it['marketing']['verdict']} ({it['marketing']['score']:.2f}: resonance {it['marketing']['resonance']:.2f}, originality {it['marketing']['originality']:.2f}, trend {it['marketing']['trend']:.2f}): {it['marketing']['why'][:100]}")
    ranked = sorted(items + old, key=lambda i: -(i.get("marketing") or {}).get("score", -1))
    items, old = [i for i in ranked if i in items], [i for i in ranked if i in old]
    record = {"note": "PROPOSALS only: ideas from outside the brands' own corner, judged on mechanism and adapted per brand; nothing is canon, posted or sent", "updated_at": now, "judged": judged, "items": (items + old)[:KEEP]}
    lines.append(f"inspiration: {judged} reference(s) judged on mechanism, {len(items)} kept, {len(brands)} brand(s) adapted for each")
    return record, lines
