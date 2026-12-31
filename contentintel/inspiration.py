"""The INSPIRATION lane (Follow-up 16, N4): ideas from OUTSIDE the brand's own corner.
Collect and the Observatory look at the brand's industry and competitors, and the judge rejects anything that does not mention the brand: a 90s-Christmas POV montage with no robe in it would be dropped. This lane does the opposite:
it judges a reference on its creative MECHANISM (format, hook, structure, emotion, music feel, occasion), never on brand words, and then ADAPTS the mechanism to each brand.
Brand-agnostic by design: nothing here names a brand, an industry or an occasion. The brand is an INPUT of the adaptation (its name and what its catalogue sells), every brand folder is adapted in turn, and a new brand
needs no change. Sources, all configured in inspiration.yaml: the owner's inbox of shared references, the public Reddit archive for generic mechanism queries (free, no login), and the posts the brand filter set aside
(data/<brand>/extras/reddit_dropped.json: exactly the out-of-corner material). The adaptation extends the creative-intel adapt step (formulas.adapt_for): the same per-brand note, built from a mechanism instead of a formula."""
import time
import hashlib
from collections import Counter
import json
import math
import re
from pathlib import Path

import yaml

CONFIG = "inspiration.yaml"
SHARED = Path("_shared") / "inspiration.json"
KEEP = 80
DEFAULTS = {"enabled": True, "min_fit": 0.6, "per_query": 8, "max_judged": 24, "marketing_per_run": 96, "resume_per_run": 0, "reject_below": 0.5, "min_resonance": 0.5, "require_creative": True, "regather_days": 30, "queries": [], "occasions": [], "inbox": [], "tune": {"enabled": True, "min": 0.45, "max": 0.60, "step": 0.02, "min_evidence": 20, "regret_rate_up": 0.25, "min_judged": 8}, "youtube_queries_per_run": 5, "youtube_per_query": 6, "web_queries_per_run": 2, "web_per_query": 5, "web_sites": ["", "tiktok.com", "instagram.com"],
            "max_minutes": 22, "find_minutes": 8, "scout_reserve_minutes": 3, "parallel_judges": 4, "scout_enabled": True, "scout_angles": 6, "scout_queries_per_angle": 2, "scout_max_queries": 24, "scout_max_rounds": 2, "scout_follow_per_round": 4, "scout_per_query": 5, "scout_deadline_seconds": 240,
            "scout_refresh_days": 7, "scout_drop_after": 3, "scout_recent_runs": 5, "scout_max_tokens": 1800, "scout_extra_judged": 24,
            "topup_min_fresh": 12, "topup_passes": 3, "youtube_daily_unit_cap": 2000, "source_breaker": True}       # AUDIT-FIX C10: the YouTube lane's daily units (Inspiration, the scout, the YouTube collector), saved per Pacific day in data/_shared/youtube_quota.json; AUDIT-FIX C06: source_breaker
MARKETING_VERSION = 2                                                                # F27 2.3: a judgment made by an older prompt is made again (the first one gave 0.8 resonance to 77 of 80 references)
BATCH = 8                                                                            # references judged side by side in ONE call, so the model has to rank them against each other

MECH_SYSTEM = ("You study short-form social creatives for their MECHANISM, not their subject. Given one reference (text, a description, or a link with the owner's note), say what makes it work in a way that could be reused "
               "by ANY brand: the format, the hook, the structure, the emotion, the feel of the music, and the occasions or seasons it fits. Ignore whether the subject relates to any particular brand; a nostalgia montage "
               "about holidays is a mechanism (a POV hook, a montage of small warm moments, one song) that works for gifts, summer, back-to-school and more. Answer JSON only: "
               '{"format": "...", "hook": "...", "structure": "...", "emotion": "...", "music_feel": "...", "occasions": ["..."], "fit": 0.0 to 1.0 for how reusable the mechanism is, "why": "one sentence"}')
MARKETING_SYSTEM = ("You are a senior marketing strategist judging whether a creative MECHANISM is worth testing in ads and social content, from the point of view of the end audiences named below. Be strict: most references are ordinary, and many are not creative mechanisms at all. "
                    "Answer: \"creative\" (true only if it is a repeatable creative format, hook or structure a marketer could reuse in an ad or a branded post; false for a personal story, a news item, a question, a rant, a plain discussion or a joke with no reusable shape), "
                    "\"resonance\" 0.0 to 1.0 (would the end audiences below actually stop, feel something and react: a shared experience, a tension, a want they recognise. 0.2 = they would scroll past, 0.5 = decent, 0.8 = rare. Counts fully even when the idea is not trending), "
                    "\"originality\" 0.0 to 1.0 (out of the box: a fresh angle rather than the format everybody copies), and \"trend\" 0.0 to 1.0 only if public numbers are given (otherwise null: do not guess). "
                    'Answer JSON only: {"creative": true, "resonance": 0.0, "originality": 0.0, "trend": null, "trend_basis": "numbers used or none given", "why": "one sentence a marketer would say"}')
MARKETING_BATCH_SYSTEM = (MARKETING_SYSTEM.split(" Answer: ")[0] + " You are given several references at once. Score EACH ONE on its own against the scale above (F28 R3: no ranking and no quota, so the spread of scores is the model's honest reading and not an instruction: if all eight are weak, score all eight weak, and if all eight are strong, score all eight strong; put the reason in \"why\"). Per reference answer: \"creative\" (true only for a reusable creative format, hook or structure; false for a personal story, news, a question, a rant or a plain discussion), "
                          "\"resonance\", \"originality\" (0.0 to 1.0) and \"trend\" (0.0 to 1.0 only when public numbers are given for that reference, otherwise null), \"trend_basis\" and \"why\" (one sentence). "
                          'Answer JSON only: {"items": [{"n": 1, "creative": true, "resonance": 0.0, "originality": 0.0, "trend": null, "trend_basis": "none given", "why": "..."}]} with one entry per reference, numbered as given.')
W_RESONANCE, W_ORIGINALITY, W_TREND = 0.55, 0.30, 0.15                      # resonance weighs most and trend least on purpose: an idea people connect with counts even when it is not trending
STRONG, TEST = 0.7, 0.5


def marketing_score(resonance, originality, trend=None):
    """Weighted score. With no trend (no public numbers behind it) trend is NOT scored: the other two are scaled to fill the whole range."""
    if trend is None:
        return round((W_RESONANCE * resonance + W_ORIGINALITY * originality) / (W_RESONANCE + W_ORIGINALITY), 3)
    return round(W_RESONANCE * resonance + W_ORIGINALITY * originality + W_TREND * trend, 3)


def marketing_verdict(score):
    return "strong" if score >= STRONG else "worth testing" if score >= TEST else "weak"


def parse_marketing(raw, has_numbers=True):
    """{'resonance', 'trend', 'originality', 'score', 'verdict', 'creative', 'trend_basis', 'why', 'v'} from the model's answer, or None. Every number comes from the model's answer; there is no default for a missing one. Without public numbers trend is not scored."""
    if not isinstance(raw, dict):
        return None
    try:
        r, o = (max(0.0, min(1.0, float(raw[k]))) for k in ("resonance", "originality"))
        t = max(0.0, min(1.0, float(raw["trend"]))) if has_numbers and raw.get("trend") is not None else None
        if has_numbers and "trend" not in raw:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    creative = raw.get("creative")
    creative = creative if isinstance(creative, bool) else None
    score = marketing_score(r, o, t)
    basis = str(raw.get("trend_basis", ""))[:120] if t is not None else "no public numbers: trend not scored"
    return {"resonance": r, "trend": t, "originality": o, "score": score, "verdict": marketing_verdict(score), "creative": creative, "trend_basis": basis, "why": str(raw.get("why", ""))[:200], "v": MARKETING_VERSION}


def rejection(market, cfg):
    """'' when the reference stays, else the plain reason it is set aside (recorded with it, never silent)."""
    if not market:
        return ""
    if cfg.get("require_creative", True) and market.get("creative") is False:
        return "not a creative mechanism a marketer could reuse (a personal story, news, a question or a plain discussion)"
    if market["resonance"] < float(cfg.get("min_resonance", 0.5)):
        return f"resonance {market['resonance']:.2f} is below the {float(cfg.get('min_resonance', 0.5)):.2f} line: the end audiences would scroll past it"
    if market["score"] < float(cfg.get("reject_below", 0.5)):
        return f"marketing score {market['score']:.2f} is below the {float(cfg.get('reject_below', 0.5)):.2f} line"
    return ""


def _numbers(ref):
    signals = ref.get("signals") or {}
    return ", ".join(f"{k} {v}" for k, v in signals.items() if v not in (None, "", 0)) or ""


def _mech_text(mech):
    return f"format {mech.get('format', '')}; hook {mech.get('hook', '')}; structure {mech.get('structure', '')}; emotion {mech.get('emotion', '')}; music {mech.get('music_feel', '')}; occasions {', '.join(mech.get('occasions') or [])}"


def audiences_text(brands):
    """The end audiences the lane works for, from the brand folders (brand-agnostic): who buys what."""
    rows = [f"- people who buy {b.get('name', '')}" + (f" ({b['sells'][:120]})" if b.get("sells") else "") for b in brands or []]
    return "End audiences:\n" + "\n".join(rows) if rows else "End audiences: general social-media viewers"


def judge_marketing(client, mech, ref, audiences=""):
    shown = _numbers(ref)
    user = (f"{audiences}\nMechanism: {_mech_text(mech)}.\nReference (for understanding only): {ref.get('title', '')}\nPublic numbers: {shown or 'none given'}")
    try:
        return parse_marketing(client.json_task(MARKETING_SYSTEM, user, 400), has_numbers=bool(shown))
    except Exception:                                                                       # noqa: BLE001 - an unjudged item stays unjudged, never given a default score
        return None


def judge_many(client, entries, audiences=""):
    """{id: marketing or None} for entries [(id, mech, ref)], BATCH at a time, each group judged side by side so the scores spread; a reference the group answer skipped is asked once on its own."""
    out = {}
    for i in range(0, len(entries), BATCH):
        group = entries[i:i + BATCH]
        body = "\n\n".join(f"{n}. Mechanism: {_mech_text(m)}.\n   Reference: {r.get('title', '')}\n   Public numbers: {_numbers(r) or 'none given'}" for n, (_id, m, r) in enumerate(group, 1))
        got = {}
        try:
            raw = client.json_task(MARKETING_BATCH_SYSTEM, f"{audiences}\n\n{body}", 200 * len(group) + 200)
            for row in (raw.get("items") if isinstance(raw, dict) else None) or []:
                try:
                    n = int(row.get("n"))
                except (AttributeError, TypeError, ValueError):
                    continue
                if 1 <= n <= len(group):
                    got[n] = parse_marketing(row, has_numbers=bool(_numbers(group[n - 1][2])))
        except Exception:                                                                   # noqa: BLE001 - the group is asked one by one below
            got = {}
        for n, (key, mech, ref) in enumerate(group, 1):
            out[key] = got.get(n) or judge_marketing(client, mech, ref, audiences)
    return out


ADAPT_SYSTEM = ("Adapt a creative MECHANISM to one brand. Keep the structure, the emotion and the music feel; replace the subject with moments from the brand's own world and products. Never copy the reference, never state a fact "
                "about the brand that is not given. Write the brand's name exactly as given, letter for letter. List in claims_needed every product claim you used. Answer JSON only: "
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
    cfg["web_sites"] = [str(x or "").strip() for x in (cfg.get("web_sites") if cfg.get("web_sites") is not None else [""])]
    return cfg


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()[:90]


def youtube_queries(cfg, day_number):
    """The mechanism and occasion queries asked of YouTube in THIS run: a rotating window over all of them (so the keywords are fresh each day and cover the whole list over time), `youtube_queries_per_run` of them. Derived from the same
    configured queries as the archive, never a list of its own. Returns (queries, 'k of n, window starting at i')."""
    allq = list(cfg["queries"]) + [f"{o} nostalgia montage" for o in cfg["occasions"]] + [f"{o} POV" for o in cfg["occasions"]]
    n, k = len(allq), max(0, int(cfg.get("youtube_queries_per_run", 0)))
    if not n or not k:
        return [], "0 of 0 (no query or the YouTube source is set to 0)"
    k = min(k, n)
    start = (int(day_number) * k) % n
    return [allq[(start + t) % n] for t in range(k)], f"{k} of {n}, window starting at {start}"


_SOURCE_OF_SITE = {"": "web", "tiktok.com": "tiktok", "instagram.com": "instagram"}


def web_queries(cfg, day_number):
    """(query, site, source) triples asked of the web search in THIS run: a rotating window of `web_queries_per_run` of the configured mechanism/occasion queries (a different window from the YouTube one), each asked once per
    configured site ('' = the open web, 'tiktok.com', 'instagram.com': a `site:` search, so only public pages the search engine already lists are read). Nothing here logs in or opens a post."""
    allq = list(cfg["queries"]) + [f"{o} nostalgia montage" for o in cfg["occasions"]] + [f"{o} POV" for o in cfg["occasions"]]
    n, k = len(allq), max(0, int(cfg.get("web_queries_per_run", 0)))
    if not n or not k:
        return [], "0 queries (none configured or the web source is set to 0)"
    k = min(k, n)
    start = (int(day_number) * k + 3) % n
    qs = [allq[(start + t) % n] for t in range(k)]
    sites = cfg.get("web_sites") or [""]
    return [(q, site, _SOURCE_OF_SITE.get(site, "web")) for q in qs for site in sites], f"{k} of {n} queries x {len(sites)} site(s), window starting at {start}"


def gather(cfg, data_dir, brand_slugs, archive_search, now_year="", youtube_search=None, day_number=0, web_search=None, breaker=None, deadline=None, asked=None, clock=time.monotonic):
    """[{id, source, title, text, url}] the references to judge, freshest sources first: the owner's inbox, then archive posts for each configured mechanism query (and each occasion), then posts any brand's filter set aside.
    Read on every run: nothing is cached, so the lane follows what is current.
    AUDIT-FIX C06: `breaker` (a SourceBreaker shared by the whole run) stops asking a source that cannot answer for the rest of the run. AUDIT-FIX C08: `asked` (a set kept by the caller for the whole run) holds the archive
    queries already asked; a top-up pass asks only the ones not asked yet, from a rotating start. AUDIT-FIX C09: no new query is started after `deadline` (a time.monotonic() value). AUDIT-FIX C07: the list handed on is a
    fair mix of the sources (fair_cut), not the archive rows first."""
    out, seen = [], set()
    asked = asked if asked is not None else set()
    _late = Counter()

    def _past():
        return deadline is not None and clock() > deadline

    def _shut(source):
        return breaker is not None and breaker.is_open(source)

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
    notes, retries, retry_ok = [], 0, 0
    if not asked:
        to_ask = list(queries)                                                                   # the first pass of a run asks every query, as before
    else:                                                                                        # AUDIT-FIX C08: a top-up pass asks only what this run has not asked yet, from a start that rotates with the pass
        left = [q for q in queries if q not in asked]
        start = int(day_number) % len(left) if left else 0
        to_ask = left[start:] + left[:start]
        notes.append(f"inspiration: archive: {len(queries) - len(left)} of {len(queries)} quer{'y was' if len(queries) - len(left) == 1 else 'ies were'} already asked in this run and {'are' if len(queries) - len(left) != 1 else 'is'} not asked again; this pass asks {len(left)}"
                     + ("" if left else " (the next YouTube and web windows still are)"))
    for q in to_ask:
        if _past():
            _late["archive"] += 1
            continue
        if _shut("archive"):
            continue
        asked.add(q)
        rows, said = archive_search(q, cfg["per_query"])
        if breaker is not None:
            breaker.answered("archive") if rows else breaker.failed("archive", said=said)
        if not rows and any(w in str(said).lower() for w in ("timed out", "timeout", "unavailable", "503", "502", "504")) and not (breaker is not None and "archive" in breaker.opened):   # F29: a query that timed out is asked once more before it is given up, and what it cost is said
            rows2, said2 = archive_search(q, cfg["per_query"])
            if breaker is not None:
                breaker.answered("archive") if rows2 else breaker.failed("archive", said=said2)
            retries += 1
            retry_ok += 1 if rows2 else 0
            notes.append(f"inspiration: the archive query {q!r} failed ({said}); asked once more: " + (f"{len(rows2)} row(s) came back" if rows2 else f"still nothing ({said2}); it is skipped this run and the other queries' references are kept"))
            rows, said = rows2, said2
        notes.append(said)
        for r in rows:
            add("archive", r.get("title"), r.get("body"), r.get("url", ""), {"upvotes": r.get("score") or r.get("upVotes"), "comments": r.get("numComments") or r.get("num_comments") or r.get("numberOfComments"), "posted": str(r.get("createdAt") or r.get("created_utc") or "")[:10], "community": r.get("subreddit")})          # F27 2.3: the archive rows say numComments and createdAt: the old keys never matched, which is why trend had no numbers
    yq, window = youtube_queries(cfg, day_number)
    yt_said = []
    if youtube_search is None:
        yt_said.append("inspiration: YouTube source: not used this run (no YouTube API key or search given)")
    else:
        for q in yq:
            if _past():
                _late["youtube"] += 1
                continue
            if _shut("youtube"):
                continue
            try:
                rows, said = youtube_search(q, cfg.get("youtube_per_query", 6))
                breaker.answered("youtube") if breaker is not None else None
            except Exception as exc:                                                       # noqa: BLE001 - a failed query is said and the others go on
                rows, said = [], f"failed: {exc.__class__.__name__}: {str(exc)[:80]}"
                breaker.failed("youtube", exc) if breaker is not None else None
            yt_said.append(f"inspiration: YouTube query {q!r}: {len(rows)} row(s)" + (f" ({said})" if said else ""))
            for r in rows:
                add("youtube", r.get("title"), r.get("description_line") or r.get("text"), r.get("url", ""), {"views": r.get("views"), "likes": r.get("likes"), "comments": r.get("comments"), "posted": str(r.get("published_at") or "")[:10]})
        yt_said.append(f"inspiration: YouTube source: {len(yq)} quer{'y' if len(yq) == 1 else 'ies'} asked ({window}); duplicates are dropped before judging")
    wq, wwindow = web_queries(cfg, day_number)
    web_said = []
    if web_search is None:
        web_said.append("inspiration: web source (open web, TikTok, Instagram through public search): not used this run (no SERPER_API_KEY or search given)")
    else:
        got_by = Counter()
        for q, site, source in wq:
            if _past():
                _late["web"] += 1
                continue
            if _shut("web"):
                continue
            try:
                rows, said = web_search(q, site, cfg.get("web_per_query", 5))
                breaker.answered("web") if breaker is not None else None
            except Exception as exc:                                                       # noqa: BLE001 - a failed search is said and the others go on
                rows, said = [], f"failed: {exc.__class__.__name__}: {str(exc)[:80]}"
                breaker.failed("web", exc) if breaker is not None else None
            got_by[source] += len(rows)
            web_said.append(f"inspiration: web query {q!r} on {site or 'the open web'}: {len(rows)} row(s)" + (f" ({said})" if said else ""))
            for r in rows:
                add(source, r.get("title"), r.get("snippet"), r.get("url", ""), {"posted": str(r.get("date") or "")[:10]})
        web_said.append(f"inspiration: web source: {len(wq)} search(es) asked ({wwindow}); rows by source: " + (", ".join(f"{k} {v}" for k, v in sorted(got_by.items())) or "none") + "; duplicates are dropped before judging")
    for slug in brand_slugs:
        try:
            dropped = json.loads((Path(data_dir) / slug / "extras" / "reddit_dropped.json").read_text(encoding="utf-8")).get("dropped", [])
        except (OSError, ValueError):
            continue
        for d in dropped[-20:]:
            it = d.get("item") or {}
            if d.get("why") == "off-topic":
                add("set-aside", it.get("title"), it.get("text") or it.get("body"), it.get("url", ""))
    by_source = Counter(r["source"] for r in out)
    notes.append(f"inspiration: archive query retry: {retries} timed-out quer{'y' if retries == 1 else 'ies'} asked once more, {retry_ok} answered" if retries else "inspiration: archive query retry: 0 (no query timed out this run)")
    notes.extend(yt_said)
    notes.extend(web_said)
    by_source = Counter(r["source"] for r in out)
    notes.append("inspiration: where the candidates came from: " + (", ".join(f"{n} from {src}" for src, n in sorted(by_source.items())) or "nowhere (0 gathered)") + f"; {len(queries)} cross-industry mechanism/occasion quer{'y' if len(queries) == 1 else 'ies'} asked, {len(cfg['inbox'])} owner-inbox reference(s), {len(brand_slugs)} brand(s) checked for set-aside posts")
    if _late:
        notes.append("inspiration: finding-stage time limit: no new query was started after the gathering's minutes (find_minutes less scout_reserve_minutes): " + ", ".join(f"{n} {src} quer{'y' if n == 1 else 'ies'} not asked" for src, n in sorted(_late.items())) + "; the scout and the judging keep their time")
    handed = fair_cut(out, cfg["max_judged"] * 2)                                                # AUDIT-FIX C07: a fair mix of the sources, not the archive rows first
    if len(handed) < len(out):
        notes.append(f"inspiration: handed on after the fair cut: {len(handed)} of {len(out)} (one from each source in turn, the newest first in each): " + ", ".join(f"{n} from {src}" for src, n in sorted(Counter(r["source"] for r in handed).items())) + "; the rest is gathered again at a later run")
    return handed, notes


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


_STOP = {"with", "that", "this", "from", "your", "have", "more", "made", "best", "free", "most", "than", "they", "them", "their", "into", "only", "every", "ever"}


def _words(text):
    import re
    return [w for w in re.findall(r"[a-z0-9']+", str(text).lower()) if len(w) >= 4 and w not in _STOP]


def _norm_words(words):
    """Words as a person reads them: lower case, curly quotes straight, edge punctuation and a possessive 's dropped (FOLLOW-UP 44: 'Brand.' or 'Brand\'s' is the name written right, not a misspelling)."""
    import re
    out = []
    for w in words:
        w = str(w).lower().replace("\u2019", "'").replace("\u2018", "'")
        w = re.sub(r"('s|s')$", "", w.strip(".-'&,;:!?\"()"))
        w = w.strip(".-'&,;:!?\"()")
        if w:
            out.append(w)
    return out


def misspelt_brand(text, name):
    """A near-miss of the brand's name inside `text` (one extra or changed letter), else ''. The name must be written exactly as the brand's own record has it (F29); punctuation around it, a closing quote and a possessive 's do not count as a different spelling."""
    import difflib
    import re
    want = _norm_words(str(name).split())
    if not want:
        return ""
    toks = re.findall(r"[A-Za-z0-9'\u2019&.-]+", str(text))
    n = len(want)
    target = " ".join(want)
    for i in range(0, max(0, len(toks) - n + 1)):
        raw = toks[i:i + n]
        seen = " ".join(_norm_words(raw))
        if len(_norm_words(raw)) == n and seen != target and difflib.SequenceMatcher(None, seen, target).ratio() >= 0.85:
            return " ".join(raw)
    return ""


def claim_supported(claim, evidence):
    """True when every content word of the claim is in the brand's own evidence (its catalogue titles and its approved claims): a claim the brand never made is not supported (F29)."""
    ev = " ".join(_words(evidence))
    need = _words(claim)
    return bool(need) and all(w[:5] in ev for w in need)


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
    try:
        approved = [str(c.get("text") or c.get("claim") or c.get("statement") or "") if isinstance(c, dict) else str(c) for c in load_brand(slug, brands_dir).claims]
    except Exception:                                                                       # noqa: BLE001
        approved = []
    return {"slug": slug, "name": name, "sells": ", ".join(t for t in titles if t), "evidence": ", ".join(t for t in titles if t) + " " + " ".join(approved)}


def adapt(client, mech, ref, brand):
    user = (f"Mechanism: format {mech['format']}; hook {mech['hook']}; structure {mech['structure']}; emotion {mech['emotion']}; music {mech['music_feel']}.\n"
            f"Reference (for understanding only, never copy): {ref['title']}\nBrand: {brand['name']}\nIt sells: {brand['sells'] or 'not known'}")
    try:
        got = client.json_task(ADAPT_SYSTEM, user, 700)
    except Exception as exc:                                                                 # noqa: BLE001 - one failed adaptation must not stop the others
        return None, f"{brand['slug']}: {exc.__class__.__name__}"
    if not isinstance(got, dict) or not (got.get("hook") or got.get("concept")):
        return None, f"{brand['slug']}: no usable adaptation"
    out = {"concept": str(got.get("concept", ""))[:80], "hook": str(got.get("hook", ""))[:160], "moments": [str(m)[:120] for m in (got.get("moments") or [])][:6], "music_feel": str(got.get("music_feel", ""))[:80],
           "cta": str(got.get("cta", ""))[:100], "claims_needed": [str(c)[:100] for c in (got.get("claims_needed") or [])][:4], "status": "proposal: nothing here is canon, posted or sent"}
    wrong = misspelt_brand(" ".join([out["concept"], out["hook"], out["cta"]] + out["moments"]), brand["name"])
    if wrong:                                                                                # F29: the brand's name must be exact
        return None, f"{brand['slug']}: the adaptation wrote the brand as '{wrong}' instead of '{brand['name']}'"
    evidence = brand.get("evidence") or brand.get("sells") or ""
    unsupported = [c for c in out["claims_needed"] if not claim_supported(c, evidence)]
    if unsupported:                                                                          # F29: no product claim may be invented: one the brand's catalogue or approved claims do not support blocks the adaptation
        return None, f"{brand['slug']}: claim(s) not verifiable from the brand's catalogue or approved claims: " + "; ".join(unsupported)
    return out, ""


SET_ASIDE_KEEP = 300


def _unique_aside(new, stay):
    """This run's set-asides first, then the earlier ones that are still set aside (not gathered again yet): ONE entry per reference id, so a reference that was gathered again and set aside again appears once (F29)."""
    out, seen = [], set()
    for a in list(new) + list(stay):
        k = a.get("id") or a.get("url")
        if k in seen:
            continue
        seen.add(k)
        out.append(a)
    return out


def _aside(entry, reason, now, market=None):
    return {"id": entry.get("id", ""), "title": str(entry.get("title", ""))[:160], "url": entry.get("url", ""), "source": entry.get("source", ""), "set_aside_at": now, "reason": reason[:200],
            **({"marketing": {k: market.get(k) for k in ("score", "resonance", "originality", "creative", "verdict")}} if market else {})}


NOT_A_VERDICT = ("not judged",)                                                              # set aside for a MISSING answer: not a judgment of the reference, so it is gathered again at once


def regatherable(aside, cfg, now):
    """True when a set-aside reference may be gathered and judged again: at once when it was never judged (no answer), else after `regather_days` (inspiration.yaml, default 30). A reference cut only for the list's size keeps its judgment and is re-judged after that interval."""
    reason = str(aside.get("reason") or "")
    if reason.startswith(NOT_A_VERDICT):
        return True
    try:
        from datetime import datetime
        then = datetime.fromisoformat(str(aside.get("set_aside_at") or "").replace("Z", "+00:00"))
        here = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        return (here - then).days >= int(cfg.get("regather_days", 30))
    except (ValueError, TypeError):
        return False


def summary_counts(record):
    """The counts the run prints, taken from the SAME record that is saved (F28 R3), so a printed number can never differ from the saved file."""
    items, aside = record.get("items", []), record.get("set_aside", [])
    judged = sum(1 for i in items if i.get("marketing"))
    groups = {}
    for a in aside:
        r = str(a.get("reason") or "")
        g = ("not a creative mechanism" if r.startswith("not a creative") else "resonance below the line" if r.startswith("resonance") else "marketing score below the line" if r.startswith("marketing score")
             else "mechanism fit below the line" if r.startswith("mechanism fit") else "cut for the list's size" if r.startswith("cut:") else "never judged" if r.startswith("not judged") else "other")
        groups[g] = groups.get(g, 0) + 1
    return {"in_list": len(items), "judged": judged, "awaiting_judgment": len(items) - judged, "set_aside": len(aside), "set_aside_by_reason": groups, "judged_this_run": record.get("judged_this_run", 0)}



PENDING_CAP = 1000                                                                           # FOLLOW-UP 72 item 10: the most kept-on-mechanism references one record carries to the next run; going over it is said, never silent


KNOWN_SOURCES = ("reddit", "youtube", "web", "tiktok", "instagram", "archive", "inbox", "set-aside")          # FOLLOW-UP 67: every source name this code gathers from; a stored item with any other source name was not produced by it
SOURCES_SHOWN = ("reddit", "youtube", "web", "tiktok", "instagram", "archive")           # a source with nothing at all is still named, with its exact reason, so a 0 is never silent


def source_lines(record, gathered=None, said=None):
    """FOLLOW-UP 39 item 1: per source, counted FROM THE SAVED RECORD: how many were kept (judged on marketing / awaiting), how many set aside and why, and for a source with 0 kept the exact reason.
    `gathered` is {source: rows gathered this run}; `said` is {source: why nothing was gathered} (no key, no search, a failed query). Never a bare zero."""
    gathered, said = dict(gathered or {}), dict(said or {})
    items, aside = record.get("items", []), record.get("set_aside", [])
    names = list(SOURCES_SHOWN) + sorted({str(x.get("source", "")) for x in items + aside if x.get("source")} - set(SOURCES_SHOWN))
    out = []
    for s in names:
        kept = [i for i in items if i.get("source") == s]
        away = [a for a in aside if a.get("source") == s]
        if not (kept or away or gathered.get(s) or said.get(s)) and s not in ("youtube", "web", "tiktok", "instagram"):
            continue
        judged = sum(1 for i in kept if i.get("marketing")) + sum(1 for a in away if a.get("marketing"))
        reasons = {}
        for a in away:
            r = str(a.get("reason") or "")
            g = ("not a creative mechanism" if r.startswith("not a creative") else "resonance below the line" if r.startswith("resonance") else "marketing score below the line" if r.startswith("marketing score")
                 else "mechanism fit below the line" if r.startswith("mechanism fit") else "cut for the list's size" if r.startswith("cut:") else "never judged" if r.startswith("not judged") else "other")
            reasons[g] = reasons.get(g, 0) + 1
        mech = sum(1 for i in kept if i.get("mechanism"))
        adapted = sum(1 for i in kept if i.get("adapted"))
        line = (f"inspiration: !! FOREIGN SOURCE NAME '{s}' (not one of this code's sources: {', '.join(KNOWN_SOURCES)}; stored items of an older or other tool): " if s not in KNOWN_SOURCES else "") + f"inspiration: source {s}: gathered this run {gathered.get(s, 0)}; in the list {len(kept)} (mechanism {mech}, adapted for brands {adapted}); judged on marketing {judged}; set aside {len(away)}" + (" (" + ", ".join(f"{n} x {r}" for r, n in sorted(reasons.items(), key=lambda kv: -kv[1])) + ")" if reasons else "")
        if not kept:
            why = said.get(s) or ("nothing was gathered from it this run and none is stored" if not gathered.get(s) and not away else "all " + str(len(away)) + " stored set aside (" + ", ".join(sorted(reasons)) + ")" if away and not gathered.get(s) else "gathered " + str(gathered.get(s, 0)) + " but none survived the mechanism and marketing lines: see the set-aside reasons")
            line += f"; 0 kept because: {why}"
        out.append(line)
    _foreign = [n for n in names if n not in KNOWN_SOURCES]
    if _foreign:                                                                      # FOLLOW-UP 67 (Collect #120: per-brand lines kashmir/india/world/tech/sports/film): these are STORED items whose source is not one this code gathers from (the saved prabhat-era bank); named once, flagged, never deleted
        _n = sum(1 for x in items + aside if str(x.get("source") or "") in _foreign)
        out.append(f"inspiration: BRAND/SOURCE GUARD: {_n} stored item(s) carry the source name(s) {', '.join(_foreign)}, which are neither a brand of brands/ nor a source this code gathers from. They are not counted as brands anywhere, nothing is deleted, and they are a PARTLY note until the owner removes them from the record (data/_shared/inspiration.json) or says to keep them")
    return out


def _quantiles(values):
    v = sorted(values)
    pick = lambda q: v[min(len(v) - 1, int(round(q * (len(v) - 1))))]            # noqa: E731
    return {"n": len(v), "min": v[0], "p25": pick(.25), "median": pick(.5), "p75": pick(.75), "max": v[-1]}


def tune_line(previous, cfg, scores, watch_survived, watch_regret, kept_n, judged_n, now):
    """Follow-up 30 4.2: the 0.5 line is the STARTING line, and it is measured and self-tuning inside stated bounds (tune.min..tune.max, at most tune.step a run).
    Evidence: the score spread of this run, and what kept references later do: those that were kept NEAR the line (within 0.1) are watched; one that is later set aside by a stricter re-judgment is a regret, one that is still in the list is a survivor.
    Rules (only when tune.min_evidence watched references have an outcome): regret rate >= tune.regret_rate_up raises the line one step; no regret at all while the run keeps fewer than 15% of what it judged lowers it one step (never below min), because the evidence shows the line is stricter than the quality needs. The brand-name and claims checks and the resonance line are NOT touched.
    Returns (new_line, tuning record, [lines]); the old line, the new line and why are printed every run."""
    t = cfg.get("tune") or {}
    old = float((previous or {}).get("line", cfg.get("reject_below", 0.5)))
    lo, hi, step = float(t.get("min", .45)), float(t.get("max", .60)), float(t.get("step", .02))
    survived = int((previous or {}).get("survived", 0)) + watch_survived
    regret = int((previous or {}).get("regret", 0)) + watch_regret
    n_out = survived + regret
    new, why = old, f"kept as it is: {n_out} of the {int(t.get('min_evidence', 20))} outcomes needed so far ({survived} kept near the line still in the list, {regret} later set aside)"
    if t.get("enabled", True) is not False and n_out >= int(t.get("min_evidence", 20)):
        rate = regret / n_out
        if rate >= float(t.get("regret_rate_up", .25)) and old < hi:
            new, why = min(hi, round(old + step, 2)), f"raised: {regret} of {n_out} references kept near the line were later set aside ({rate:.0%}), so the line was too loose"
        elif regret == 0 and judged_n and kept_n / judged_n < .15 and old > lo and judged_n < int(t.get("min_judged", 8)):
            why = (f"kept as it is: this run judged only {judged_n} (kept {kept_n}), fewer than the {int(t.get('min_judged', 8))} needed before one run may lower the line (sample-size guard: "
                   f"a handful of references says nothing about the line); {n_out} outcomes on file, none a regret")
        elif regret == 0 and judged_n and kept_n / judged_n < .15 and old > lo:
            new, why = max(lo, round(old - step, 2)), f"lowered: none of {n_out} references kept near the line was later set aside and only {kept_n} of {judged_n} judged were kept, so the line was stricter than the quality needs (never below {lo:.2f})"
        else:
            why = f"kept as it is: {regret} of {n_out} kept near the line were later set aside ({rate:.0%}), inside the {float(t.get('regret_rate_up', .25)):.0%} band"
        if new != old:
            survived = regret = 0                                                      # a move starts a fresh count: the evidence is for the OLD line
    elif t.get("enabled", True) is False:
        why = "self-tuning is switched off in the config: the line stays"
    spread = _quantiles(scores) if scores else {}
    hist = list((previous or {}).get("history") or [])[-29:] + [{"at": now, "line": new, "old": old, "spread": spread, "kept": kept_n, "judged": judged_n}]
    rec = {"line": new, "start": float(cfg.get("reject_below", .5)), "bounds": [lo, hi], "survived": survived, "regret": regret, "history": hist}
    sp = (f"score spread this run: {spread['n']} scored, min {spread['min']:.2f}, 25% {spread['p25']:.2f}, median {spread['median']:.2f}, 75% {spread['p75']:.2f}, max {spread['max']:.2f}" if spread else "score spread this run: none (nothing was scored)")
    return new, rec, [f"inspiration: keep line (self-tuning, bounds {lo:.2f} to {hi:.2f}, starting line {rec['start']:.2f}): old {old:.2f}, new {new:.2f}, why: {why}; {sp}"]


# ---------------------------------------------------------------------------------------------------------------
# AUDIT-FIX C06 / C07 / C09: the run-level helpers (source breaker, fair cut, live progress lines, bounded parallel calls, the time budget)
# ---------------------------------------------------------------------------------------------------------------

_BREAKER_LABEL = {"web": "serper (open web, TikTok, Instagram)", "youtube": "youtube", "archive": "reddit archive"}
_HARD_WORDS = ("out of credits", "quota", "daily limit", "rejected the api key", "no credits left")
_TIMEOUT_WORDS = ("timed out", "timeout", "could not be reached (timeouterror)")


class SourceBreaker:
    """AUDIT-FIX C06: one per run, shared by the first gather, the top-up passes and the AI scout. A source that cannot answer for the rest of the run (Serper out of credits or its key refused, the YouTube daily budget
    reached, or `timeouts` timeouts in a row from the same source) is asked no more in this run: one line says so once, and the other sources go on. Owner switch: source_breaker in inspiration.yaml (ON by default;
    false = every query is still asked, as before)."""

    def __init__(self, enabled=True, say=print, timeouts=2):
        self.enabled, self.say, self.limit = enabled is not False, say, max(1, int(timeouts))
        self.opened, self.skipped, self._streak = {}, Counter(), Counter()

    def is_open(self, source):
        """True when `source` is switched off for the rest of this run (and the skip is counted)."""
        if source in self.opened:
            self.skipped[source] += 1
            return True
        return False

    def answered(self, source):
        self._streak[source] = 0

    def failed(self, source, exc=None, said=""):
        """Count one failure of `source`: an exception, or a source's own failure note. True when the source is now switched off for the rest of the run."""
        text = (f"{exc.__class__.__name__}: {exc}" if exc is not None else str(said or "")).strip()
        low = text.lower()
        hard = exc is not None and (exc.__class__.__name__ in ("QuotaError", "AuthError", "CapReached") or getattr(exc, "budget", False) is True or any(w in low for w in _HARD_WORDS))
        timeout = isinstance(exc, TimeoutError) or any(w in low for w in _TIMEOUT_WORDS)
        if hard:
            return self._open(source, text)
        if timeout:
            self._streak[source] += 1
            if self._streak[source] >= self.limit:
                return self._open(source, f"{self._streak[source]} timeouts in a row ({text[:100]})")
            return False
        self._streak[source] = 0
        return False

    def _open(self, source, why):
        if not self.enabled or source in self.opened:
            return source in self.opened
        self.opened[source] = why[:160]
        self.say(f"{_BREAKER_LABEL.get(source, source)}: {why[:160]} - skipped for the rest of this run (the other sources go on; owner switch source_breaker in inspiration.yaml)")
        return True

    def summary(self):
        """One line for the run log: which sources were switched off and how many asks that saved (empty when none was)."""
        if not self.opened:
            return ""
        return "inspiration: source breaker: " + "; ".join(f"{_BREAKER_LABEL.get(s, s)} switched off ({why[:80]}), {self.skipped[s]} later ask(s) not made" for s, why in self.opened.items())


def _posted_key(ref):
    """The reference's posted day when it is a real ISO date (YYYY-MM-DD), else '' (an unknown date sorts after the dated ones)."""
    d = str((ref.get("signals") or {}).get("posted") or "")[:10]
    return d if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else ""


def fair_cut(refs, limit):
    """AUDIT-FIX C07: at most `limit` references, one from each source in turn (round-robin, sources in the order they first appear), the newest first inside each source (an undated one keeps its place after the dated
    ones), so the archive's hundred rows can no longer crowd out YouTube, the web, TikTok, Instagram and the set-aside posts before judging. Under the limit nothing is cut."""
    if len(refs) <= limit:
        return list(refs)
    groups = {}
    for r in refs:
        groups.setdefault(str(r.get("source") or ""), []).append(r)
    for g in groups.values():
        g.sort(key=_posted_key, reverse=True)                                                   # stable: the same day (or no date) keeps the gathered order
    return balanced([r for g in groups.values() for r in g], limit)


class SayLines(list):
    """AUDIT-FIX C09: the run's progress lines, each printed (through `say`) the moment it is added, so a step killed by the job limit still shows how far the judging got; the list itself is returned as before."""

    def __init__(self, say=None):
        super().__init__()
        self.say = say

    def append(self, line):
        super().append(line)
        if self.say is not None:
            self.say(line)

    def insert(self, index, line):
        super().insert(index, line)
        if self.say is not None:
            self.say(line)

    def extend(self, more):
        for line in more:
            self.append(line)

    def __iadd__(self, more):
        self.extend(more)
        return self


CALL_GRACE_SECONDS = 60                                                                            # AUDIT-FIX C09: what a model call already running at the time limit may still use before it is abandoned
STEP_MARGIN_MINUTES = 5                                                                             # AUDIT-FIX C09: kept free below the workflow step's own limit (the save and the report run in it)
_LATE = object()


def bounded_map(fn, items, workers, deadline, clock=time.monotonic):
    """AUDIT-FIX C09: fn over items, at most `workers` at a time, in the items' order, waiting no later than `deadline` (a time.monotonic() value). Returns (results, late): a call still running at the deadline is
    abandoned (its daemon thread can no longer hold the save or the end of the process) and its result is the marker _LATE; a call not yet started then is not started. An exception from fn is raised as map() would.
    It takes the place of the ThreadPoolExecutor used here before: an executor waits for every call it started (and joins its threads at exit), so ONE hung model call held the whole run past its limit."""
    import queue
    import threading
    items = list(items)
    if not items:
        return [], 0
    results, todo, lock, done = [_LATE] * len(items), queue.Queue(), threading.Lock(), threading.Event()
    left, stop = [len(items)], [False]
    for i in range(len(items)):
        todo.put(i)

    def worker():
        while not stop[0]:
            try:
                i = todo.get_nowait()
            except queue.Empty:
                return
            try:
                got = fn(items[i])
            except BaseException as exc:                                                       # noqa: BLE001 - raised again in the caller's thread
                got = _Raised(exc)
            with lock:
                results[i] = got
                left[0] -= 1
                if left[0] == 0:
                    done.set()
    for _ in range(max(1, min(int(workers or 1), len(items)))):
        threading.Thread(target=worker, daemon=True).start()
    done.wait(timeout=max(0.0, float(deadline) - clock()))
    with lock:
        stop[0] = True
        out = list(results)
    for r in out:
        if isinstance(r, _Raised):
            raise r.exc
    return out, sum(1 for r in out if r is _LATE)


class _Raised:
    def __init__(self, exc):
        self.exc = exc


def budget_minutes(cfg, environ):
    """AUDIT-FIX C09: (minutes, line): the whole-run limit actually used. It is max_minutes from inspiration.yaml, lowered when the workflow step that runs it says its own limit (CONTENTINTEL_STEP_MINUTES) and that limit
    minus STEP_MARGIN_MINUTES is smaller, so the save and the report always have their minutes before the step is killed. Never raised above max_minutes."""
    configured = max(1.0, float(cfg.get("max_minutes", 22) or 22))
    raw = str((environ or {}).get("CONTENTINTEL_STEP_MINUTES") or "").strip()
    try:
        step = float(raw) if raw else None
    except ValueError:
        step = None
    if step is None or step <= 0:
        return configured, f"inspiration: time budget {configured:g} minute(s) (max_minutes in inspiration.yaml; the workflow step's own limit is not given here)"
    used = max(1.0, min(configured, step - STEP_MARGIN_MINUTES))
    return used, (f"inspiration: time budget {used:g} minute(s): the workflow step's limit is {step:g}, {STEP_MARGIN_MINUTES} kept free for the save and the report, max_minutes {configured:g}"
                  + (" (lowered to keep that margin)" if used < configured else ""))


def find_deadline(cfg, t0):
    """AUDIT-FIX C09: the time.monotonic() moment after which the gathering (first pass and top-ups) starts no new query: the finding stage's minutes less the scout's reserved ones."""
    return t0 + max(1.0, float(cfg.get("find_minutes", 8) or 8) - float(cfg.get("scout_reserve_minutes", 3) or 0)) * 60


def balanced(refs, limit):
    """The first `limit` references taking one from each source in turn (sources in the order they first appear, each source's own order kept), so a source gathered first cannot use the whole judging allowance. With one source it is simply the first `limit`."""
    groups = {}
    for r in refs:
        groups.setdefault(str(r.get("source") or ""), []).append(r)
    out, rounds = [], 0
    while len(out) < limit and any(groups.values()):
        for g in list(groups.values()):
            if g and len(out) < limit:
                out.append(g.pop(0))
        rounds += 1
    return out


def run(cfg, client, refs, brands, now, *, previous=None, checkpoint=None, say=None):
    """The saved record: each reference judged on mechanism (kept at `min_fit` or more), then on marketing (resonance, originality, trend with real numbers or not at all), and only then adapted for EVERY brand.
    A reference below the reject line is SET ASIDE with its reason recorded (never silently kept, never silently lost). Returns (record, lines).
    AUDIT-FIX C09: with `say` (print, from the command) every line is printed the moment it is written; a model call still running CALL_GRACE_SECONDS after the time limit is abandoned, so the save always runs."""
    lines, kept, judged = SayLines(say), [], 0
    previous = previous or {}
    cfg = dict(cfg)
    if (cfg.get("tune") or {}).get("enabled", True) is not False and (previous.get("tuning") or {}).get("line") is not None:
        cfg["reject_below"] = float(previous["tuning"]["line"])                                    # the line this run judges by is the one the evidence of the earlier runs set
    gone = [a for a in (previous.get("set_aside") or []) if isinstance(a, dict)]
    stay = [a for a in gone if not regatherable(a, cfg, now)]                                  # F28 R3: a set-aside reference is not gathered again for `regather_days` (30); one that was never judged (no answer) is gathered again at once
    earlier = {i.get("id") for i in previous.get("items", [])} | {i.get("url") for i in previous.get("items", []) if i.get("url")} | {a.get("id") for a in stay} | {a.get("url") for a in stay if a.get("url")}
    fresh = [r for r in refs if r["id"] not in earlier and not (r.get("url") and r["url"] in earlier)]
    _pend_raw = [q for q in (previous.get("pending") or [])]
    _pend_ok, _pend_dup, _pend_seen, _pend_urls = [], 0, set(), set()
    for q in _pend_raw:                                                                           # FOLLOW-UP 73 item 10, completed in 74: EVERY field the resume uses is checked and rebuilt (id, source, title, text, url must be text; the mechanism goes through parse_mechanism), a malformed entry is skipped and counted (never a crash), and a duplicate by id OR by address is counted once
        try:
            if not (isinstance(q, dict) and isinstance(q.get("ref"), dict) and isinstance(q.get("mech"), dict)):
                continue
            _r0, _fit = q["ref"], q["mech"].get("fit")
            if any(_r0.get(k) is not None and not isinstance(_r0.get(k), str) for k in ("id", "source", "title", "text", "url")):
                continue
            _rid = (_r0.get("id") or "").strip()
            if not _rid or isinstance(_fit, bool) or not isinstance(_fit, (int, float)) or _fit != _fit or _fit in (float("inf"), float("-inf")) or not 0.0 <= float(_fit) <= 1.0:
                continue
            if not any((_r0.get(k) or "").strip() for k in ("title", "url", "text")):
                continue
            _mech = parse_mechanism(q["mech"])
            if _mech is None:
                continue
            _ref = {**_r0, "id": _rid, "source": (_r0.get("source") or "pending").strip() or "pending", "title": _r0.get("title") or "", "text": _r0.get("text") or "", "url": (_r0.get("url") or "").strip(),
                    "signals": {str(_k): _v for _k, _v in (_r0.get("signals") if isinstance(_r0.get("signals"), dict) else {}).items() if (isinstance(_v, str) or (isinstance(_v, (int, float)) and not isinstance(_v, bool) and math.isfinite(_v) and _v >= 0))}}          # FOLLOW-UP 75 item 10: the signals of a resumed reference are rebuilt too (a list or a nested value would break the numbers line)
        except Exception:                                                                         # noqa: BLE001 - a malformed saved entry is skipped, never a stop of the whole run
            continue
        _pend_ok.append({**q, "ref": _ref, "mech": _mech})
    pend_all = [q for q in _pend_ok if q["ref"]["id"] not in earlier and not (q["ref"].get("url") and q["ref"]["url"] in earlier) and float(q["mech"]["fit"]) >= cfg["min_fit"]]          # FOLLOW-UP 71 item 10 + 73: resumed WITHOUT a second mechanism call; FOLLOW-UP 75 item 10: the filter comes FIRST and twins are removed AFTER it, so a twin that fails the filter can never use up the address of the one that passes
    pend = []
    for q in pend_all:
        if q["ref"]["id"] in _pend_seen or (q["ref"].get("url") and q["ref"]["url"] in _pend_urls):
            _pend_dup += 1
            _pend_seen.add(q["ref"]["id"])                                                     # FOLLOW-UP 76 item 10: twins are a CLOSURE: what a removed twin was called is a twin of the next one too (A~B by address, B~C by id: C is A's twin as well)
            if q["ref"].get("url"):
                _pend_urls.add(q["ref"]["url"])
            continue
        _pend_seen.add(q["ref"]["id"])
        if q["ref"].get("url"):
            _pend_urls.add(q["ref"]["url"])
        pend.append(q)
    _pend_ids, _pend_addr = {q["ref"]["id"] for q in pend}, {q["ref"]["url"] for q in pend if q["ref"].get("url")}
    fresh = [r for r in fresh if r["id"] not in _pend_ids and not (r.get("url") and r["url"] in _pend_addr)]                  # FOLLOW-UP 74 item 10: a fresh reference with the address of a resumed one is the same reference
    todo = balanced(fresh, cfg["max_judged"])                                                    # FOLLOW-UP 51 (Inspiration #16: the 24 judged were all YouTube while web 10, TikTok 8 and Instagram 5 were never judged): each source gets its turn
    aside_new = []
    audiences = audiences_text(brands)
    lines.append(f"inspiration: {len(refs)} reference(s) gathered; {len(refs) - len(fresh)} already kept" + (" or set aside" if gone else "") + f" in an earlier run (skipped); {len(fresh) - len(todo)} over this run's limit of {cfg['max_judged']} (not judged now, gathered again next run); {len(todo)} judged now")
    acct = {"no_answer": 0, "fit_aside": 0, "market_aside": 0, "claims_aside": 0, "time_cut": 0}                  # FOLLOW-UP 50 D7: every reference judged this run ends in exactly one of these, so the three counts printed below always add up
    _end = time.monotonic() + max(1.0, float(cfg.get("max_minutes", 22) or 22)) * 60                  # FOLLOW-UP 55 (Inspiration #20 ran past its 30-minute job cap and was cancelled with nothing saved): the run stops STARTING new work after max_minutes, keeps what it has and says what is left
    _hard = _end + CALL_GRACE_SECONDS                                                             # AUDIT-FIX C09: and no call already running is waited for past this moment
    _late_said = [0]

    def _said_late(stage, n):
        """AUDIT-FIX C09: one line per stage for calls abandoned at the hard limit."""
        if n:
            _late_said[0] += n
            lines.append(f"inspiration: TIME LIMIT: {n} {stage} call(s) were still running {CALL_GRACE_SECONDS} s after the {cfg.get('max_minutes', 22)}-minute limit and were abandoned; what they were judging is gathered again next run, everything finished is saved")
    cut_at = None
    import threading as _th
    _par, _plock = {}, _th.Lock()

    def _T(stage, fn):
        """FOLLOW-UP 67: times every call of one stage and counts how many ran at the same moment (the parallel proof line)."""
        st = _par.setdefault(stage, {"calls": 0, "sum": 0.0, "peak": 0, "live": 0, "wall": 0.0})

        def run(*a, **k):
            with _plock:
                st["live"] += 1
                st["peak"] = max(st["peak"], st["live"])
            t0 = time.monotonic()
            try:
                return fn(*a, **k)
            finally:
                with _plock:
                    st["live"] -= 1
                    st["calls"] += 1
                    st["sum"] += time.monotonic() - t0
        return run

    def _wall(stage, t0):
        _par.setdefault(stage, {"calls": 0, "sum": 0.0, "peak": 0, "live": 0, "wall": 0.0})["wall"] += time.monotonic() - t0
    workers = max(1, int(cfg.get("parallel_judges", 4) or 1))                                    # FOLLOW-UP 60 item 5: bounded parallel judging (ON: 4 at a time; 1 = one by one, the owner sets it in inspiration.yaml); the pool client is thread-safe
    lines.append(f"inspiration: judging {len(todo)} reference(s) on mechanism, up to {workers} at a time")

    def _mech_of(ref):
        try:
            return parse_mechanism(client.json_task(MECH_SYSTEM, f"Reference ({ref['source']}): {ref['title']}\n{ref['text']}\n{ref['url']}", 500)), None
        except Exception as exc:                                                              # noqa: BLE001
            return None, exc

    def _answers():
        """(ref, mech, error) in the original order; the clock is checked before every group of `workers` calls, so a run still stops starting new work on time."""
        nonlocal cut_at
        for g in range(0, len(todo), workers):
            if time.monotonic() > _end:
                cut_at = todo[g]["id"]
                return
            group = todo[g:g + workers]
            _t0 = time.monotonic()
            got, late = bounded_map(_T("mechanism judging", _mech_of), group, workers, _hard)        # AUDIT-FIX C09: the group is waited for until the hard limit at most (one by one when workers is 1)
            _wall("mechanism judging", _t0)
            for ref, r in zip(group, got):
                m, e = (None, TimeoutError("still running at the time limit")) if r is _LATE else r
                yield ref, m, e
            if late:
                cut_at = cut_at or group[0]["id"]
                _said_late("mechanism judging", late)
                return

    _resume_cap = max(1, int(cfg.get("resume_per_run") or cfg["max_judged"]))                        # ANSWERS K7 (Collect #137: 438 resumed + 48 new went to the marketing judge in one 12-minute run, the clock cut all 486 and 0 were kept)
    pend, _waiting = pend[:_resume_cap], pend[_resume_cap:]
    kept.extend((q["ref"], q["mech"]) for q in pend)
    resumed = len(pend)
    carry_over = [(q["ref"], q["mech"]) for q in _waiting]                                         # ANSWERS K7: the rest wait in the pending list for the next runs, still not judged on mechanism again
    if _waiting:
        lines.append(f"inspiration: {len(_waiting)} more pending reference(s) wait for the next run(s): at most {_resume_cap} are resumed a run (owner setting resume_per_run), so the marketing judge can finish what it starts")                                                                              # FOLLOW-UP 72 item 10: kept on mechanism but cut by the clock BEFORE their marketing judgment: carried to the next run (they used to be dropped from the record with the cut)
    if len(_pend_raw) != len(_pend_ok) or _pend_dup:
        lines.append(f"inspiration: {len(_pend_raw) - len(_pend_ok) + _pend_dup} of the {len(_pend_raw)} pending reference(s) saved by an earlier run were not usable (no reference or title, no mechanism verdict with a finite fit between 0 and 1" + (f", {_pend_dup} saved twice" if _pend_dup else "") + ") and are ignored; they are gathered again if still on the web")
    if len(_pend_ok) - len(pend_all) > 0:
        lines.append(f"inspiration: {len(_pend_ok) - len(pend_all)} pending reference(s) were already kept or set aside since they were saved (or fall under this run's fit line): not resumed")
    if pend:
        lines.append(f"inspiration: {len(pend)} reference(s) judged kept on mechanism by an earlier run are resumed (not judged on mechanism again)")
    items = []
    marks = {}                                                                                    # the marketing marks, filled below; the checkpoint reads it as it is NOW

    def _ckpt(why):
        """FOLLOW-UP 61 item 4: everything judged so far is saved NOW (the caller merges it into the shared record), so a cancelled run or the job limit loses nothing and the next run resumes (judged references are skipped as already kept or set aside)."""
        if checkpoint is None:
            return
        try:
            lines.append(f"inspiration: checkpoint ({why}): {len(items)} kept so far and {len(aside_new)} set aside saved; {judged} judged on mechanism, {acct['time_cut']} cut by the time limit")
            _done = {i["id"] for i in items} | {a.get("id") for a in aside_new if isinstance(a, dict)}
            _progress = {"gathered": len(refs), "judged_on_mechanism": judged, "mechanism_kept": len(kept), "marketing_kept": sum(1 for r, _m in kept if r["id"] in marks and not rejection(marks.get(r["id"]), cfg)), "adapted": len(items),
                         "pending": _pending_rows(_done)}
            try:
                checkpoint(items, aside_new, progress=_progress)
            except TypeError:                                                                    # a checkpoint that takes no progress (an older caller or a test double) is called as it always was
                checkpoint(items, aside_new)
        except Exception as exc:                                                                 # noqa: BLE001 - a failed checkpoint never stops the judging
            lines.append(f"inspiration: checkpoint ({why}) failed ({exc.__class__.__name__}); the full save at the end still runs")
    _cap_said = [False]

    def _pending_rows(_done):
        rows = [{"ref": r, "mech": m} for r, m in carry_over + kept if r["id"] not in _done]
        seen_ids, out = set(), []
        for q in rows:                                                                           # the same reference may be in both lists
            if q["ref"]["id"] not in seen_ids:
                seen_ids.add(q["ref"]["id"])
                out.append(q)
        if len(out) > PENDING_CAP:
            if not _cap_said[0]:                                                                  # FOLLOW-UP 73 item 10: said ONCE per run, not at every checkpoint
                _cap_said[0] = True
                lines.append(f"inspiration: {len(out) - PENDING_CAP} pending reference(s) beyond the carry limit of {PENDING_CAP} are NOT carried (they are gathered and judged again): a stated limit, not a silent one")
            out = out[:PENDING_CAP]
        return out
    _sinceck = [0]
    for ref, mech, _err in _answers():
        if _err is not None:
            lines.append(f"inspiration: {ref['id']}: not judged ({_err.__class__.__name__})")
            continue
        judged += 1
        _sinceck[0] += 1
        if _sinceck[0] >= workers:                                                                # FOLLOW-UP 70 item 10: a checkpoint DURING mechanism judging (everything judged so far is saved), not only after it; AUDIT-FIX C09: after every group of `workers` verdicts (it was every max(6, 3 x workers): a run killed early saved nothing)
            _sinceck[0] = 0
            _ckpt("during mechanism judging")
        if not mech:
            acct["no_answer"] += 1
            lines.append(f"inspiration: {ref['id']}: no usable answer")
        elif mech["fit"] < cfg["min_fit"]:
            lines.append(f"inspiration: {ref['id']}: mechanism fit {mech['fit']:.2f}, below {cfg['min_fit']:.2f}: set aside ({mech['why'][:80]})")
            acct["fit_aside"] += 1
            aside_new.append(_aside(ref, f"mechanism fit {mech['fit']:.2f} is below the {cfg['min_fit']:.2f} line", now))
        else:
            kept.append((ref, mech))
    marks.clear()
    _batch = [(ref["id"], mech, ref) for ref, mech in kept]
    for _k in range(0, len(_batch), BATCH * workers):                                            # FOLLOW-UP 58 (Inspiration #23 ran 27 minutes and the step was killed with an empty summary): the marketing judgment is checked against the whole-run clock BEFORE each batch too
        if time.monotonic() > _end:
            cut_at = cut_at or "marketing judgment"
            lines.append(f"inspiration: TIME LIMIT reached before the marketing judgment of {len(_batch) - _k} reference(s): they are not saved this run and are gathered again next run")
            _first = {b[0] for b in _batch[:_k]}
            carry_over.extend((r, m) for r, m in kept if r["id"] not in _first)                  # FOLLOW-UP 72 item 10: NOT dropped: the next run resumes them without judging them on mechanism again
            kept = [(r, m) for r, m in kept if r["id"] in _first]
            acct["time_cut"] += len(_batch) - _k                                                  # FOLLOW-UP 60 item 2: judged on mechanism, cut by the clock before the marketing judgment: counted, not lost
            break
        _subs = [_batch[_j:_j + BATCH] for _j in range(_k, min(len(_batch), _k + BATCH * workers), BATCH)]
        _t0 = time.monotonic()
        _jm = _T("marketing judging", lambda _s: judge_many(client, _s, audiences))
        _got, _late_n = bounded_map(_jm, _subs, workers if len(_subs) > 1 else 1, _hard)          # FOLLOW-UP 60 item 5: up to `workers` marketing batches at a time; AUDIT-FIX C09: waited for until the hard limit at most
        _wall("marketing judging", _t0)
        _said_late("marketing judging", _late_n)
        for _g in _got:
            marks.update(_g if _g is not _LATE else {})                                         # the marketing judgment comes BEFORE the adaptation: a reference that is set aside is never adapted (no pool spend on it)
        _ckpt("during marketing judging")                                                       # FOLLOW-UP 70 item 10 / 72 item 10: and after every group of marketing batches, with THIS group's marks already counted (the checkpoint ran before they were stored, so marketing_kept lagged one group behind)
    _ckpt("after judging on mechanism and marketing, before adapting")
    _adapted = {}                                                                                  # FOLLOW-UP 65 item 3e (Collect #120: the 30-minute limit hit during judging/adapting): ref id -> [(got, miss) per brand], computed `workers` references at a time
    lines.append(f"inspiration: adapting {len(kept)} reference(s) for {len(brands)} brand(s), up to {workers} adaptation call(s) at a time (owner setting parallel_judges; the whole-run clock and the checkpoints still apply)")

    _late_refs = set()                                                                            # AUDIT-FIX C09: references whose adaptation was still running at the hard limit

    def _adapt_ahead(_from):
        _group = [(r, m) for r, m in kept[_from:_from + workers] if r["id"] not in _adapted and not rejection(marks.get(r["id"]), cfg)]
        _tasks = [(r, m, b) for r, m in _group for b in brands]
        if not _tasks:
            return
        _t0 = time.monotonic()
        _ad = _T("adaptation", lambda t: adapt(client, t[1], t[0], t[2]))
        _out, _late_n = bounded_map(_ad, _tasks, workers if len(_tasks) > 1 else 1, _hard)         # AUDIT-FIX C09: waited for until the hard limit at most
        _wall("adaptation", _t0)
        _said_late("adaptation", _late_n)
        for (r, _m, _b), res in zip(_tasks, _out):
            if res is _LATE:
                _late_refs.add(r["id"])
            _adapted.setdefault(r["id"], []).append(res)
    for _pos, (ref, mech) in enumerate(kept):
        if time.monotonic() > _end:                                                              # FOLLOW-UP 58: the adaptation (one call per brand per reference) is the slow part: it stops starting new work at the limit, everything adapted so far is kept and saved
            cut_at = cut_at or ref["id"]
            lines.append(f"inspiration: TIME LIMIT reached during adaptation at {ref['id']}: the rest are not saved this run and are gathered again next run")
            acct["time_cut"] += len(kept) - _pos                                                  # FOLLOW-UP 60 item 2: counted in the accounting line below
            _ckpt("time limit")
            break
        market = marks.get(ref["id"])
        reason = rejection(market, cfg)
        if reason:
            acct["market_aside"] += 1
            aside_new.append(_aside(ref, reason, now, market))
            lines.append(f"inspiration: {ref['id']} set aside: {reason}")
            continue
        per_brand, why = {}, []
        if ref["id"] not in _adapted:
            _adapt_ahead(_pos)                                                                      # the next `workers` references are adapted side by side (the clock was checked just above)
        if ref["id"] in _late_refs:                                                                 # AUDIT-FIX C09: its adaptation did not finish by the hard limit: a time cut, like the one above (kept on mechanism, carried to the next run)
            cut_at = cut_at or ref["id"]
            lines.append(f"inspiration: TIME LIMIT reached during adaptation at {ref['id']}: the rest are not saved this run and are gathered again next run")
            acct["time_cut"] += len(kept) - _pos
            _ckpt("time limit, a call still running")
            break
        for b, (got, miss) in zip(brands, _adapted.get(ref["id"]) or [adapt(client, mech, ref, b) for b in brands]):
            if got:
                per_brand[b["slug"]] = got
            else:
                why.append(miss)
        if not per_brand and why:                                                           # F29: nothing survived the brand-name and claims check: the reference is set aside with the reasons, never kept as an empty proposal
            acct["claims_aside"] += 1
            aside_new.append(_aside(ref, "no adaptation survived the brand-name and claims check: " + " | ".join(why)[:140], now))
            lines.append(f"inspiration: {ref['id']} set aside: no adaptation survived the brand-name and claims check ({'; '.join(why)[:200]})")
            continue
        items.append({"id": ref["id"], "source": ref["source"], "title": ref["title"], "url": ref["url"], "found_at": now, "mechanism": mech, "adapted": per_brand, "not_adapted": why, "signals": ref.get("signals") or {}, **({"marketing": market} if market else {})})
        if len(items) % 3 == 0:
            _ckpt(f"after {len(items)} adapted")
        lines.append(f"inspiration: {ref['id']} ({ref['source']}): {mech['format'][:50]} / {mech['hook'][:60]}: fit {mech['fit']:.2f}, adapted for {len(per_brand)} of {len(brands)} brand(s)")
    old = [i for i in previous.get("items", []) if i.get("id") not in {x["id"] for x in items}]
    if cut_at:
        lines.insert(0, f"inspiration: TIME LIMIT: stopped starting new work after {cfg.get('max_minutes', 22)} minute(s) (at {cut_at}); everything judged so far is kept and saved, the rest waits for the next run and nothing is lost")
    need = [i for i in old if i.get("mechanism") and (i.get("marketing") or {}).get("v") != MARKETING_VERSION]            # the stored ones get the (new) marketing judgment too, up to marketing_per_run a run
    need = need[:int(cfg.get("marketing_per_run", 96))]
    if need:
        again = {}
        for _k in range(0, len(need), BATCH):
            if time.monotonic() > _end:
                cut_at = cut_at or "stored marketing judgment"
                need = need[:_k]
                break
            _part, _late_n = bounded_map(lambda _chunk: judge_many(client, _chunk, audiences), [[(i["id"], i["mechanism"], {"title": i.get("title", ""), "signals": i.get("signals") or {}}) for i in need[_k:_k + BATCH]]], 1, _hard)          # AUDIT-FIX C09: waited for until the hard limit at most
            if _late_n:
                _said_late("stored marketing judgment", _late_n)
                cut_at = cut_at or "stored marketing judgment"
                need = need[:_k]
                break
            again.update(_part[0])
        for it in need:
            got = again.get(it["id"])
            if got:
                it["marketing"] = got
        lines.append(f"inspiration: marketing judgment run on {len(need)} stored reference(s): " + ", ".join(f"{k} {n}" for k, n in sorted(__import__('collections').Counter(i["marketing"]["verdict"] for i in need if i.get("marketing")).items())))
    kept_old, stored_aside_ids = [], set()
    for it in old:
        reason = rejection(it.get("marketing") if (it.get("marketing") or {}).get("v") == MARKETING_VERSION else None, cfg)
        if reason:
            aside_new.append(_aside(it, reason, now, it.get("marketing")))
            stored_aside_ids.add(it["id"])
            lines.append(f"inspiration: {it['id']} (stored) set aside: {reason}")
        else:
            kept_old.append(it)
    old = kept_old
    for it in items:
        if it.get("marketing"):
            lines.append(f"inspiration: {it['id']} marketing: {it['marketing']['verdict']} ({it['marketing']['score']:.2f}: resonance {it['marketing']['resonance']:.2f}, originality {it['marketing']['originality']:.2f}, {'trend ' + format(it['marketing']['trend'], '.2f') if it['marketing']['trend'] is not None else 'trend not scored'}): {it['marketing']['why'][:100]}")
    pool = items + old
    judged_pool = sorted([i for i in pool if i.get("marketing")], key=lambda i: -i["marketing"]["score"])
    unjudged = [i for i in pool if not i.get("marketing")]                                    # never dropped just because the judge failed: kept after the judged ones (up to 20) and judged on a later run
    kept_all = judged_pool[:KEEP] + unjudged[:20]
    for i in judged_pool[KEEP:]:
        aside_new.append(_aside(i, f"cut: ranked {judged_pool.index(i) + 1} of {len(judged_pool)}, below the {KEEP}-reference line (kept judged; looked at again after {cfg.get('regather_days', 30)} days)", now, i.get("marketing")))
    for i in unjudged[20:]:
        aside_new.append(_aside(i, "not judged (the marketing judge gave no answer) and over the 20 unjudged references the list holds; it is gathered again at the next run", now))
    scores = [i["marketing"]["score"] for i in kept_all if i.get("marketing")] + [a["marketing"]["score"] for a in aside_new if a.get("marketing")]
    if scores:
        edges = [(0, .3), (.3, .5), (.5, .6), (.6, .7), (.7, 1.01)]
        lines.append("inspiration: marketing score spread (the whole kept list of " + str(len(kept_all)) + " plus this run's " + str(len(aside_new)) + " set aside, " + str(len(scores)) + " scored in all; this run judged " + str(judged) + "): " + ", ".join(f"{lo:.1f}-{min(hi, 1):.1f}: {sum(1 for x in scores if lo <= x < hi)}" for lo, hi in edges))
    watch = set((previous.get("tuning") or {}).get("watch") or [])
    in_list = {i["id"] for i in kept_all}
    stored_set_aside = stored_aside_ids
    watch_regret = len([w for w in watch if w in stored_set_aside and w not in in_list])
    watch_survived = len([w for w in watch if w in in_list])
    judged_scores = [i["marketing"]["score"] for i in items if i.get("marketing")] + [a["marketing"]["score"] for a in aside_new if a.get("marketing") and a.get("id") in {r["id"] for r in todo}]
    new_line, tuning, tune_lines = tune_line(previous.get("tuning"), cfg, judged_scores, watch_survived, watch_regret, len(items), len(judged_scores), now)
    tuning["watch"] = [i["id"] for i in kept_all if i.get("marketing") and i["marketing"]["score"] < new_line + 0.1][:200]
    lines += tune_lines
    lines.append(f"inspiration: accounting: {judged} judged on mechanism{(f' + {resumed} resumed from an earlier run' + chr(39) + 's pending list') if resumed else ''} = {acct['no_answer']} with no usable answer (not saved; gathered again next run) + {acct['fit_aside']} set aside on mechanism fit + {acct['market_aside']} set aside by the marketing judge + {acct['claims_aside']} set aside by the brand-name and claims check + {acct['time_cut']} cut by the time limit (kept on mechanism and carried to the next run) + {len(items)} kept; "
                 f"the self-tuning line counts only the references the marketing judge scored ({len(judged_scores)}), and the new set-aside entries saved are {len(aside_new)} (they also include stored references set aside again this run)" + ("" if judged + resumed == sum(acct.values()) + len(items) else f"; MISMATCH: {judged + resumed - sum(acct.values()) - len(items)} reference(s) are unaccounted for"))
    refused_adapt = sum(1 for a in aside_new if str(a.get("reason", "")).startswith("no adaptation survived"))
    refused_scored = sum(1 for a in aside_new if "score" in str(a.get("reason", "")) or "resonance" in str(a.get("reason", "")))
    refused_creative = sum(1 for a in aside_new if "not a creative mechanism" in str(a.get("reason", "")))
    lines.append(f"inspiration: rejections this run: {refused_adapt} by the brand-name/claims check, {refused_scored} by the score/resonance line, {refused_creative} as not a creative mechanism" + (" (0 means the check ran and found nothing to refuse)" if not (refused_adapt or refused_scored or refused_creative) else ""))
    top = sorted([i for i in kept_all if i.get("marketing")], key=lambda i: -i["marketing"]["score"])[:4]
    lines.append("inspiration: top 4 of the kept list: " + ("; ".join(f"{i['marketing']['score']:.2f} {i.get('mechanism', {}).get('format', '')[:40] or i.get('title', '')[:40]} ({i.get('source', '?')})" for i in top) if top else "none (no kept reference has a marketing score yet)"))
    if aside_new:
        reasons = __import__("collections").Counter(a["reason"].split(" is below")[0].split(" (")[0][:60] for a in aside_new)
        lines.append(f"inspiration: {len(aside_new)} reference(s) set aside with the reason recorded (this run; {len(reasons)} reason group(s), all shown, adding up to {sum(reasons.values())}): " + "; ".join(f"{n} x {r}" for r, n in reasons.most_common()))
    for _stage, _st in _par.items():                                                          # FOLLOW-UP 67: the parallel PROOF, measured in this run: calls, wall time against the time the same calls would take one at a time, and the most that ran at once
        if _st["calls"]:
            lines.append(f"inspiration parallel proof: {_stage}: {_st['calls']} call(s), {_st['wall']:.1f}s on the clock against {_st['sum']:.1f}s if one at a time ({(_st['sum'] / _st['wall']) if _st['wall'] > 0 else 1.0:.1f}x), at most {_st['peak']} at once (owner setting parallel_judges = {workers})")
    record = {"note": "PROPOSALS only: ideas from outside the brands' own corner, judged on mechanism and on marketing, and adapted per brand; nothing is canon, posted or sent", "updated_at": now, "judged_this_run": judged,
              "marketing_judged": sum(1 for i in kept_all if i.get("marketing")), "marketing_version": MARKETING_VERSION, "reject_line": {k: cfg.get(k) for k in ("reject_below", "min_resonance", "require_creative", "min_fit")}, "tuning": tuning,
              "items": kept_all, "set_aside": _unique_aside(aside_new, stay + [a for a in gone if a not in stay and a.get("id") not in {r["id"] for r in todo}])[:SET_ASIDE_KEEP]}
    _fin = {i["id"] for i in items} | {a.get("id") for a in aside_new if isinstance(a, dict)}
    record["pending"] = _pending_rows(_fin)       # FOLLOW-UP 71 item 10: kept on mechanism but cut by the clock before adaptation: carried to the next run, which does NOT judge them on mechanism again
    c = summary_counts(record)                                                           # F28 R3: every figure below is counted FROM THE RECORD that is saved, never from a running tally
    lines.append(f"inspiration: {c['judged_this_run']} reference(s) judged on mechanism this run, {len(items)} new one(s) kept, {c['in_list']} in the list ({c['judged']} judged on marketing + {c['awaiting_judgment']} awaiting judgment; the list holds up to {KEEP} judged and 20 awaiting), "
                 f"{c['set_aside']} set aside in all: " + ("; ".join(f"{n} x {r}" for r, n in sorted(c["set_aside_by_reason"].items(), key=lambda kv: -kv[1])) or "none") + f"; {len(brands)} brand(s) adapted for each")
    return record, lines
