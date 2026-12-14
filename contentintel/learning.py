"""Stage 6 learning machinery: results in, brand memory out, experiments judged, public engagement matched to ads.

Stage 6 learns from PUBLIC ENGAGEMENT (reactions, comments and shares on public posts, plus the public retention curve of a video), labelled a proxy everywhere it is shown. That is the live path, run by Collect and the Research tools. Nothing here names a brand, an angle or a product: every group name comes from the rows.

 1. Results intake (DORMANT PLUMBING, F27 2.11): the intake takes rows {ad, concept, angle, format, spend, impressions, clicks, purchases, revenue, date} from a CSV, kept per brand and never added twice. NO workflow runs it, no document asks for it and nobody is asked for an export: the owner decided Stage 6 learns from public engagement only.
    It is kept so that results from any source, if they ever exist, plug into the same brand memory and experiment judging below without a rebuild; the name of the action says so.
 2. Brand memory: rows grouped by angle / format / concept; a group is called a WINNER or a LOSER only when it has enough spend and impressions to say so, otherwise it is "too early" and says how much more is needed.
 3. Experiments: a plan (hypothesis, metric, variants, the sample each arm needs) and a verdict from a two-proportion test; never a winner declared on a small sample.
 4. Public engagement: each ad is matched to the organic post it came from where one exists (same Page, same words), own organic posts are listed with their reactions, comments and shares, and the COVERAGE (how many ads had a post) is stated.
    It is a proxy: reactions, comments and shares are resonance, not conversion, and a dark post (an ad that never existed as a Page post) has no public counterpart at all. Both limits are written into every report."""
import csv
import os
from pathlib import Path
import difflib
import io
import math
import re

LIMITS = ("Public engagement is a PROXY for resonance (reactions, comments, shares), not for conversion: a post people like is not necessarily a post that sold.",
          "A dark post (an ad shown only as an ad, never published on the Page) has no public post, so it cannot be matched: the coverage line says how many ads could be.")
MIN_SPEND = 100.0            # a group with less spend than this (in the export's currency) is "too early"
MIN_IMPRESSIONS = 5000
WIN_RATIO = 1.2              # a winner earns at least this much per unit of spend relative to the brand's overall
LOSE_RATIO = 0.8
MATCH_SIMILARITY = 0.8

_ALIASES = {"ad": ("ad name", "ad", "name", "creative", "ad_name"),
            "concept": ("concept", "creative concept", "idea"),
            "angle": ("angle", "messaging angle", "theme"),
            "format": ("format", "creative type", "ad format", "type"),
            "spend": ("amount spent (usd)", "amount spent", "spend", "cost"),
            "impressions": ("impressions",),
            "clicks": ("link clicks", "clicks", "clicks (all)"),
            "purchases": ("purchases", "results", "conversions"),
            "revenue": ("purchase conversion value", "purchases conversion value", "revenue", "conversion value"),
            "date": ("day", "date", "reporting starts"),
            "post_url": ("post url", "post link", "effective object story id", "post id")}


def _num(value):
    text = re.sub(r"[^\d.\-]", "", str(value or "").replace(",", ""))
    try:
        return float(text) if text not in ("", "-", ".") else 0.0
    except ValueError:
        return 0.0


def parse_results_csv(text):
    """(rows, skipped): an ads-manager export. A row needs an ad name and some spend or impressions; anything else is counted as skipped, never guessed."""
    reader = csv.DictReader(io.StringIO(text or ""))
    low = {name: name.strip().lower() for name in (reader.fieldnames or [])}
    pick = {}
    for key, names in _ALIASES.items():
        for original, lowered in low.items():
            if lowered in names:
                pick[key] = original
                break
    rows, skipped = [], 0
    for raw in reader:
        row = {k: (raw.get(pick[k]) or "").strip() if k in pick else "" for k in _ALIASES}
        for k in ("spend", "impressions", "clicks", "purchases", "revenue"):
            row[k] = _num(row[k])
        if not row["ad"] or (row["spend"] <= 0 and row["impressions"] <= 0):
            skipped += 1
            continue
        rows.append(row)
    return rows, skipped


def row_key(row):
    return "|".join(str(row.get(k, "")) for k in ("ad", "date", "spend", "impressions"))


def merge_results(existing, fresh):
    """(all rows, how many were new): the same ad on the same day with the same figures is never added twice."""
    have = {row_key(r) for r in existing}
    added = [r for r in fresh if row_key(r) not in have]
    return list(existing) + added, len(added)


def load(store, slug):
    return store.read_extra(slug, "learning") or {"results": [], "experiments": []}


def save(store, slug, data, now):
    data = dict(data)
    data["updated"] = now
    store.write_extra(slug, "learning", data)


def _totals(rows):
    t = {k: sum(r.get(k, 0.0) for r in rows) for k in ("spend", "impressions", "clicks", "purchases", "revenue")}
    t["roas"] = t["revenue"] / t["spend"] if t["spend"] > 0 else 0.0
    t["ctr"] = t["clicks"] / t["impressions"] if t["impressions"] > 0 else 0.0
    t["cpa"] = t["spend"] / t["purchases"] if t["purchases"] > 0 else None
    return t


def brand_memory(results, min_spend=MIN_SPEND, min_impressions=MIN_IMPRESSIONS):
    """What the results say, by dimension: [{dimension, name, ads, spend, roas, ctr, cpa, verdict, note}]. A verdict needs enough spend AND impressions; otherwise it is 'too early' with what is missing."""
    overall = _totals(results)
    out = []
    for dim in ("angle", "format", "concept"):
        groups = {}
        for r in results:
            name = (r.get(dim) or "").strip()
            if name:
                groups.setdefault(name, []).append(r)
        for name, rows in sorted(groups.items()):
            t = _totals(rows)
            entry = {"dimension": dim, "name": name, "ads": len({r["ad"] for r in rows}), "spend": round(t["spend"], 2), "roas": round(t["roas"], 2),
                     "ctr": round(t["ctr"], 4), "cpa": None if t["cpa"] is None else round(t["cpa"], 2)}
            if t["spend"] < min_spend or t["impressions"] < min_impressions:
                entry["verdict"] = "too early"
                entry["note"] = f"needs {max(0.0, min_spend - t['spend']):.0f} more spend and {max(0, int(min_impressions - t['impressions']))} more impressions before it can be judged"
            elif overall["roas"] > 0 and t["roas"] >= overall["roas"] * WIN_RATIO:
                entry["verdict"] = "winner"
                entry["note"] = f"returns {t['roas']:.2f} per unit spent against {overall['roas']:.2f} overall"
            elif t["roas"] <= overall["roas"] * LOSE_RATIO:
                entry["verdict"] = "loser"
                entry["note"] = f"returns {t['roas']:.2f} per unit spent against {overall['roas']:.2f} overall"
            else:
                entry["verdict"] = "in line"
                entry["note"] = f"returns {t['roas']:.2f} against {overall['roas']:.2f} overall: no clear difference"
            out.append(entry)
    return out


def memory_lines(memory):
    """The memory as plain lines a brief can read: winners and losers first, then what is still too early."""
    order = {"winner": 0, "loser": 1, "in line": 2, "too early": 3}
    return [f"{m['dimension']} '{m['name']}': {m['verdict']} ({m['ads']} ad(s), spend {m['spend']}): {m['note']}" for m in sorted(memory, key=lambda m: (order[m["verdict"]], m["dimension"], m["name"]))]


# ---------------------------------------------------------------------------------------
# experiments
# ---------------------------------------------------------------------------------------

# Skill #6 (ad-test-designer, aaron-marketing-skills at the pinned commit) is the METHOD: one variable per variant, a falsifiable hypothesis, baseline, minimum lift, alpha 0.05, power 0.8, no winner on a small sample.
# Its numbers come from its own stdlib script (scripts/connectors/experiment.py), which this tool's stage policy does not run (external_skills.yaml: the repository's scripts are not run), so the same two formulas are written here and
# held to the script's output by tests/test_followup14.py: p = 0.013112663265155922 for 60/3000 against 90/3000, and 21,109 per arm for a 2% baseline with a 0.4-point lift.
Z_ALPHA, Z_POWER = 1.959963984540054, 0.8416212335729143          # the exact two-sided 5% and 80%-power normal quantiles (1.96 and 0.84 were rounded and gave 21,085)


def plan_experiment(name, hypothesis, metric, variants, baseline_rate, minimum_lift=0.2):
    """A plan: the sample each arm needs to see a relative lift of `minimum_lift` over `baseline_rate` (80% power, 5% significance, the usual two-proportion approximation)."""
    if len(variants) < 2 or len(set(variants)) != len(variants):
        raise ValueError("an experiment needs at least two different variants")
    if not 0 < baseline_rate < 1:
        raise ValueError("baseline_rate must be between 0 and 1 (for example 0.02 for a 2% conversion rate)")
    p1, p2 = baseline_rate, min(0.999, baseline_rate * (1 + minimum_lift))
    pbar = (p1 + p2) / 2
    n = ((Z_ALPHA * math.sqrt(2 * pbar * (1 - pbar)) + Z_POWER * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2) / ((p2 - p1) ** 2)
    return {"name": name, "hypothesis": hypothesis, "metric": metric, "variants": list(variants), "baseline_rate": baseline_rate,
            "minimum_lift": minimum_lift, "per_arm": int(math.ceil(n)), "status": "planned"}


def _p_value(z):
    return math.erfc(abs(z) / math.sqrt(2))


def evaluate_experiment(plan, counts):
    """counts: {variant: (events, trials)}. Returns {verdict, detail, arms}: 'winner', 'no difference yet' or 'needs more data'; a winner needs every arm to have reached the planned sample AND p < 0.05 against the best other arm."""
    arms = {v: counts.get(v, (0, 0)) for v in plan["variants"]}
    rate = {v: (e / t if t else 0.0) for v, (e, t) in arms.items()}
    short = [v for v, (_e, t) in arms.items() if t < plan["per_arm"]]
    ranked = sorted(arms, key=lambda v: -rate[v])
    top, nxt = ranked[0], ranked[1]
    (e1, n1), (e2, n2) = arms[top], arms[nxt]
    p = None
    if n1 and n2:
        pool = (e1 + e2) / (n1 + n2)
        se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2))
        p = _p_value((rate[top] - rate[nxt]) / se) if se > 0 else 1.0
    if short:
        return {"verdict": "needs more data", "p_value": p, "arms": rate, "detail": f"{', '.join(short)} has not reached the planned {plan['per_arm']} per arm yet: no winner is declared on a small sample"}
    if p is not None and p < 0.05:
        return {"verdict": "winner", "winner": top, "p_value": round(p, 4), "arms": rate, "detail": f"{top} beat {nxt} ({rate[top]:.2%} against {rate[nxt]:.2%}, p={p:.3f})"}
    return {"verdict": "no difference yet", "p_value": None if p is None else round(p, 4), "arms": rate, "detail": f"{top} leads {nxt} but the gap is within chance (p={p:.3f}); keep running or call it a tie"}


# ---------------------------------------------------------------------------------------
# public engagement
# ---------------------------------------------------------------------------------------

def _norm(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()).split())


def _page_keys(row):
    """The names a Page goes by, compared as plain letters and digits: an ad says 'DEFI Snacks' or a Page id, a TikTok post says 'defisnacks_' (F17 item 24: 0 of 839, 736 and 1202 ads matched because 'defisnacks_' never equals 'Defi Snacks')."""
    keys = set()
    for k in ("page_id", "handle", "page_name", "advertiser", "author"):
        v = re.sub(r"[^a-z0-9]+", "", str(row.get(k) or "").lower())
        if v:
            keys.add(v)
    return keys


def _same_page(ad, post):
    return bool(_page_keys(ad) & _page_keys(post))


WORD_OVERLAP = 0.6       # share of the shorter text's distinctive words (4+ letters) that the other text also has
MIN_SHARED_WORDS = 4


def _words(text):
    return {w for w in _norm(text).split() if len(w) >= 4}


def _word_overlap(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb or len(wa & wb) < MIN_SHARED_WORDS:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def own_page_keys(slug, brands_dir="brands"):
    """The keys the brand's own Page can carry: its slug and its name, lower-cased with no spaces or punctuation (read from the brand's own file, nothing named here)."""
    keys = {re.sub(r"[^a-z0-9]+", "", str(slug).lower())}
    try:
        from .brands import load_brand
        keys.add(re.sub(r"[^a-z0-9]+", "", load_brand(slug, brands_dir).name.lower()))
    except Exception:                                                                    # noqa: BLE001 - the slug alone is enough
        pass
    return {k for k in keys if k}


def page_signal(ads, posts, min_posts=3, own_keys=()):
    """F18 item 24: what public engagement exists when no ad repeats a post's words. Per Page that has both ads and at least `min_posts` collected posts with a reaction count: the median reactions, comments and shares of its posts, and its ads. It is a PAGE-level signal, labelled as such, never counted as a matched ad."""
    import statistics
    by_page = {}
    for post in posts:
        if post.get("likes") is None:
            continue
        for key in _page_keys(post):
            by_page.setdefault(key, []).append(post)
    out, seen = [], set()
    own = {str(k) for k in own_keys if k}
    keys = [k for ad in ads for k in _page_keys(ad)] + [k for k in by_page if k in own]               # F27 7.8: the brand's OWN Page is always measured, even when none of its posts was matched to an ad
    for key in keys:
        group = by_page.get(key) or []
        if len(group) >= min_posts and key not in seen:
            seen.add(key)
            n_ads = sum(1 for a in ads if key in _page_keys(a))
            out.append({"page": key, "posts": len(group), "ads": n_ads, "own": key in own,
                        "median_reactions": statistics.median(p.get("likes") or 0 for p in group),
                        "median_comments": statistics.median(p.get("comments") or 0 for p in group),
                        "median_shares": statistics.median(p.get("shares") or 0 for p in group),
                        "median_engagement": statistics.median((p.get("likes") or 0) + 2 * (p.get("comments") or 0) + 3 * (p.get("shares") or 0) for p in group)})    # a comment says more than a reaction and a share more than a comment: 1 : 2 : 3, a stated weighting
    return sorted(out, key=lambda r: -r["median_reactions"])


def match_ads_to_posts(ads, posts):
    """([{ad, post, score, basis}], coverage): an ad matches the Page post whose words it carries: the ad's own link is the post's address (basis "link"), same Page and text similarity >= 0.8 ("text"), or same Page and a shared set of
    distinctive words ("words", F18 item 24)."""
    matches = []
    for ad in ads:
        found = None
        for post in posts:
            if ad.get("url") and ad["url"] == post.get("url"):
                found = (post, 1.0, "link")
                break
        if found is None:
            best_text, best_words = (None, 0.0), (None, 0.0)
            for post in posts:
                if not _same_page(ad, post) or not _norm(ad.get("text")) or not _norm(post.get("text")):
                    continue
                ratio = difflib.SequenceMatcher(None, _norm(ad["text"]), _norm(post["text"])).ratio()
                if ratio > best_text[1]:
                    best_text = (post, ratio)
                overlap = _word_overlap(ad["text"], post["text"])
                if overlap > best_words[1]:
                    best_words = (post, overlap)
            if best_text[0] is not None and best_text[1] >= MATCH_SIMILARITY:
                found = (best_text[0], best_text[1], "text")
            elif best_words[0] is not None and best_words[1] >= WORD_OVERLAP:
                found = (best_words[0], best_words[1], "words")
        if found:
            post, score, basis = found
            matches.append({"ad": ad["item_id"], "post": post["item_id"], "score": round(score, 2), "basis": basis,
                            "reactions": post.get("likes"), "comments": post.get("comments"), "shares": post.get("shares")})
    coverage = {"ads": len(ads), "matched": len(matches), "share": round(len(matches) / len(ads), 2) if ads else 0.0}
    return matches, coverage


def engagement_report(ads, posts, own_handles=()):
    """Plain lines: the coverage first (with the two limits), then own organic posts by engagement. Engagement = reactions + comments + shares, reported as it is, never scaled into a conversion figure."""
    matches, cov = match_ads_to_posts(ads, posts)
    lines = [f"Public engagement matched to {cov['matched']} of {cov['ads']} ad(s) ({cov['share']:.0%} coverage); a proxy only."]
    same = sum(1 for a in ads if any(_same_page(a, p) for p in posts))
    if cov["ads"] and not cov["matched"]:                                           # F17 item 24: the 0% is explained from the data, not left as a bare number
        lines.append(f"Why: {same} of the {cov['ads']} ad(s) come from a Page that also has a collected post, but no ad repeats the words of a post (an ad is paid copy, a post is the Page's own caption), so there was nothing to carry a post's reactions to an ad.")
    page = page_signal(ads, posts)
    if page:
        lines.append(f"Page-level signal (not a per-ad match): {len(page)} Page(s) have both ads and 3+ collected posts; " + "; ".join(f"{r['page']}: {r['posts']} posts, median {r['median_reactions']:g} reactions / {r['median_comments']:g} comments / {r['median_shares']:g} shares, {r['ads']} ad(s)" for r in page[:5]))
    elif cov["ads"]:
        lines.append("Page-level signal: no Page has both ads and 3+ collected posts that carry reaction counts, so there is nothing to learn from yet")
    lines += list(LIMITS)
    own = [p for p in posts if str(p.get("handle") or "").lower() in {h.lower() for h in own_handles}] if own_handles else []
    for post in sorted(own, key=lambda p: -((p.get("likes") or 0) + (p.get("comments") or 0) + (p.get("shares") or 0)))[:10]:
        lines.append(f"own post {post['item_id']}: {post.get('likes') or 0} reactions, {post.get('comments') or 0} comments, {post.get('shares') or 0} shares")
    return lines, matches, cov


# ---------------------------------------------------------------------------------------
# command
# ---------------------------------------------------------------------------------------

PROXY_LABEL = "PUBLIC-ENGAGEMENT PROXY (reactions, comments and shares on public posts, weighted 1:2:3 in the engagement score; not adjusted for how big a Page's audience is): it says what people react to, NOT what sold; no Ads Manager export is used or needed"


def public_learning(store, slug):
    """F26 items 8, 14, 18: Stage 6 learning built ONLY on public signal, labelled as the proxy it is. Per-ad matching stays STRICT (link, near-identical text, or 4+ shared distinctive words on the same Page); when that is too thin (it is, today) nothing is invented:
    the lesson comes from the page-level baselines (the brand's own Page against the Pages of the others it is compared with) and from the retention read. Returns {'label', 'per_ad', 'own', 'others', 'retention', 'lines'}; lines are empty when there is no signal at all."""
    eng = store.read_extra(slug, "engagement") or {}
    ret = store.read_extra(slug, "youtube_retention") or {}
    key = re.sub(r"[^a-z0-9]+", "", str(slug).lower())
    pages = [p for p in eng.get("page_level") or [] if isinstance(p, dict)]
    own = next((p for p in pages if p.get("own")), None) or next((p for p in pages if p.get("page") == key or key.startswith(str(p.get("page"))) or str(p.get("page")).startswith(key)), None)
    others = [p for p in pages if p is not own]
    ads, matched = int(eng.get("ads") or 0), int(eng.get("matched") or 0)
    per_ad = {"ads": ads, "matched": matched, "share": round(matched / ads, 4) if ads else 0.0, "thin": ads == 0 or matched / ads < 0.05}
    lines = []
    if per_ad["thin"] and ads:
        lines.append(f"Per-ad matching is too thin to learn from ({matched} of {ads} ads matched by the strict rules; nothing loose is used): the lesson below comes from page-level baselines instead.")
    if own and others:
        top = max(others, key=lambda p: p.get("median_reactions") or 0)
        mine, theirs = own.get("median_reactions") or 0, top.get("median_reactions") or 0
        verdict = ("above" if mine > theirs else "below" if mine < theirs else "level with")
        lines.append(f"Own Page ({own['page']}, {own['posts']} posts): median {mine:g} reactions / {own.get('median_comments') or 0:g} comments / {own.get('median_shares') or 0:g} shares; the strongest compared Page ({top['page']}, {top['posts']} posts) has a median of {theirs:g} reactions, so the own Page sits {verdict} it.")
        if own.get("median_engagement") is not None and top.get("median_engagement") is not None:
            lines.append(f"Weighted engagement per post (reactions + 2 x comments + 3 x shares, the median): own Page {own['median_engagement']:g} against {top['median_engagement']:g} for the strongest compared Page.")
        lines.append("Lesson (a proxy): " + ("keep what the own posts already do; their typical reaction is at or above the compared Pages." if mine >= theirs else "the compared Pages get more reactions per post: study their post format and caption shape before the next concepts."))
    elif own:
        lines.append(f"Own Page ({own['page']}, {own['posts']} posts): median {own.get('median_reactions') or 0:g} reactions / {own.get('median_comments') or 0:g} comments; no other Page has 3+ posts to compare against yet.")
    elif others:
        lines.append("No own-Page baseline yet (the brand's Page has fewer than 3 collected posts with counts); compared Pages: " + "; ".join(f"{p['page']} median {p.get('median_reactions') or 0:g} reactions" for p in others[:3]))
    retention = {}
    if ret.get("first_third") is not None and ret.get("last_third") is not None:
        retention = {"first_third": ret["first_third"], "mid_third": ret.get("mid_third"), "last_third": ret["last_third"], "peak_at": ret.get("peak_at"), "kind": ret.get("kind", "")}
        weakest = min(("opening", ret["first_third"]), ("middle", ret.get("mid_third") if ret.get("mid_third") is not None else 1.0), ("end", ret["last_third"]), key=lambda x: x[1])
        lines.append(f"Retention read (one public video, 'Most replayed' graph, relative replay interest): opening {ret['first_third']:.0%}, middle {ret.get('mid_third') or 0:.0%}, end {ret['last_third']:.0%} of the peak; the weakest stretch is the {weakest[0]}" + ("; the hook is where to work." if weakest[0] == "opening" else "."))
    return {"label": PROXY_LABEL, "per_ad": per_ad, "own": own or {}, "others": others, "retention": retention, "lines": lines}


def public_learning_block(store, slug):
    """The few lines a brief writer is given ('' when there is no signal): direction only, labelled as a proxy, with no number to be stated in copy."""
    got = public_learning(store, slug)
    if not got["lines"]:
        return ""
    return "What the brand's own public engagement says (" + PROXY_LABEL.split(" (")[0] + "; use as direction only, state no number from it in the brief):\n" + "\n".join("- " + x for x in got["lines"])


def sample_rows():
    """Invented figures that exercise every verdict (used by `learn --action sample` and the tests; never stored)."""
    base = {"concept": "", "format": "video", "clicks": 0.0, "date": "2026-01-01", "post_url": ""}
    rows = [dict(base, ad="A1", angle="proof", format="video", spend=400.0, impressions=40000.0, clicks=800.0, purchases=20.0, revenue=1600.0),
            dict(base, ad="A2", angle="proof", format="image", spend=300.0, impressions=30000.0, clicks=500.0, purchases=12.0, revenue=1100.0),
            dict(base, ad="B1", angle="comfort", format="video", spend=400.0, impressions=45000.0, clicks=450.0, purchases=6.0, revenue=420.0),
            dict(base, ad="C1", angle="gift", format="image", spend=40.0, impressions=2000.0, clicks=20.0, purchases=1.0, revenue=60.0),
            dict(base, ad="D1", angle="price", format="video", spend=300.0, impressions=30000.0, clicks=450.0, purchases=9.0, revenue=800.0)]
    return rows


def add_parsers(sub, common):
    p = sub.add_parser("learn", help="Stage 6 learning from PUBLIC engagement (engagement, retention, public); memory shows winners and losers when results rows exist; 'sample' runs it on invented figures; 'import' is dormant plumbing that no workflow runs")
    common(p)
    p.add_argument("--action", choices=["import", "memory", "engagement", "retention", "public", "sample"], default="memory")
    p.add_argument("--brand", default="")
    p.add_argument("--file", default="", help="retention: YouTube Studio's audience-retention CSV (import, dormant: a results CSV from any source)")
    p.add_argument("--url", default="", help="retention: a public YouTube video URL; reads yt-dlp's open-source 'Most replayed' graph instead of a Studio CSV")
    p.add_argument("--seconds", type=float, default=0.0, help="retention: the video's length in seconds (so the hook is read at 5 s)")


def run_learn(args, store, now):
    from pathlib import Path
    if args.action == "sample":
        rows = sample_rows()
        for line in memory_lines(brand_memory(rows)):
            print(line)
        plan = plan_experiment("sample", "proof beats comfort", "purchase rate", ["proof", "comfort"], 0.02)
        print(f"experiment plan: {plan['per_arm']} per arm to see a 20% lift over 2%")
        print("experiment verdict:", evaluate_experiment(plan, {"proof": (60, 2000), "comfort": (40, 2000)})["verdict"], "(too few per arm)")
        return 0
    if not args.brand:
        print("learn: name a brand with --brand")
        return 1
    if args.brand == "all":                                                      # the Collect workflow's engagement step: every brand, saved
        from .brands import list_brand_slugs
        import copy
        code = 0
        for slug in list_brand_slugs(args.brands_dir):
            sub = copy.copy(args)
            sub.brand = slug
            code = max(code, run_learn(sub, store, now))
        return code
    data = load(store, args.brand)
    if args.action == "import":
        path = Path(args.file or f"imports/{args.brand}-ad-results.csv")
        if not path.is_file():
            print(f"{args.brand}: no results file at {path}. The results intake is dormant plumbing: nothing asks for it and no export is needed (Stage 6 learns from public engagement: learn --action engagement / retention / public)")
            return 1
        rows, skipped = parse_results_csv(path.read_text(encoding="utf-8", errors="replace"))
        data["results"], added = merge_results(data.get("results", []), rows)
        save(store, args.brand, data, now)
        print(f"{args.brand}: read {len(rows)} result row(s) from {path} ({skipped} skipped: no ad name or no spend), {added} new; the store holds {len(data['results'])}")
        return 0 if rows else 1
    if args.action == "public":                                                      # F26: Stage 6 on public signal only, saved for the briefs
        got = public_learning(store, args.brand)
        print(f"{args.brand}: {got['label']}")
        for line in got["lines"] or ["no public signal is stored yet: run learn --action engagement (and retention) first"]:
            print(f"{args.brand}: {line}")
        if got["lines"]:
            store.write_extra(args.brand, "learning_public", dict(got, at=now))
            print(f"{args.brand}: saved to data/{args.brand}/extras/learning_public.json")
        return 0 if got["lines"] else 1
    if args.action == "memory":
        if not data.get("results"):
            print(f"{args.brand}: no results imported yet, so nothing has been learned (learn --action import)")
            return 0
        for line in memory_lines(brand_memory(data["results"])):
            print(f"{args.brand}: {line}")
        return 0
    if args.action == "retention":                                                  # F17 item 33: the retention reader (Stage 6): an uploaded Studio CSV, no login
        from . import youtube_lint
        path = Path(args.file or f"imports/{args.brand}-youtube-retention.csv")
        if getattr(args, "url", "") and not args.file:                              # open-source route: yt-dlp's Most replayed graph, no Studio export
            from .ytdlp_youtube import YtDlpYouTube
            jar, how = youtube_cookie_file(os.environ.get("YOUTUBE_COOKIES", ""))
            print(f"{args.brand}: retention: {how}")
            try:
                got = youtube_lint.read_heatmap(YtDlpYouTube(cookies=jar).info(args.url), getattr(args, "seconds", 0.0))
            except Exception as exc:                                                 # noqa: BLE001  a refusal is reported, never worked around
                print(f"{args.brand}: retention: yt-dlp could not read {args.url}: {str(exc)[:200]}")
                said = " ".join(str(getattr(exc, "detail", "") or "").split())
                if said:
                    print(f"{args.brand}: retention: yt-dlp's own message (secrets scrubbed): {said[:1500]}")       # F23 2.6: the short line above is a summary; this is what yt-dlp really said
                if re.search(r"requested format is not available", said, re.I):
                    print(f"{args.brand}: retention: this is a FORMAT message, not a missing video and not (on this evidence) a session problem: this read asks yt-dlp for the video's metadata only (the Most-replayed graph) and yt-dlp's own format step found no playable format to match. "
                          "Nothing was re-tried and no route round it was used.")
                elif jar and re.search(r"no longer valid|rotated|sign in", said, re.I):
                    print(f"{args.brand}: retention: the session was sent but YouTube still refused. A likely cause (not proven here) is that YouTube rotated the session: one exported from a normal browser tab can be rotated within minutes; a copy exported from a PRIVATE window (sign in, open youtube.com/robots.txt, export, close the window) lasts longer. "
                          "No route around the refusal is tried.")
                if jar or said:
                    print(f"{args.brand}: retention: the Studio CSV route (learn --action retention --file <export>) needs no session and reads the same retention data.")
                return 1
            finally:
                if jar:
                    try:
                        os.remove(jar)                                               # the session file never outlives the read
                        os.rmdir(os.path.dirname(jar))                               # F23 2.5: and neither does the empty yt-cookies-* folder that held it
                    except OSError:
                        pass
            for line in got["lines"]:
                print(f"{args.brand}: {line}")
            if got.get("points", 0) >= 3:
                store.write_extra(args.brand, "youtube_retention", dict({k: v for k, v in got.items() if k != "lines"}, at=now, file=args.url, lines=got["lines"]))
            print(f"{args.brand}: retention: " + (f"saved to data/{args.brand}/extras/youtube_retention.json" if got.get("points", 0) >= 3 else "nothing saved (fewer than 3 points)") + "; this tool writes no chart image files (no retention_out folder), so there is no output path to be denied")
            return 0 if got.get("points", 0) >= 3 else 1
        if not path.is_file():
            print(f"{args.brand}: no retention export at {path}: in YouTube Studio open the video > Analytics > Engagement > Audience retention > download the CSV, and upload it there or name another file")
            return 1
        got = youtube_lint.read_retention(path.read_text(encoding="utf-8", errors="replace"), getattr(args, "seconds", 0.0))
        for line in got["lines"]:
            print(f"{args.brand}: {line}")
        if got.get("points", 0) >= 3:
            store.write_extra(args.brand, "youtube_retention", dict({k: v for k, v in got.items() if k != "lines"}, at=now, file=path.name, lines=got["lines"]))
        return 0 if got.get("points", 0) >= 3 else 1
    collected = [i for rec in store.read_collected(args.brand) for i in rec.get("items", [])]
    ads = [i for i in collected if i.get("source") == "meta_ads"]
    posts = [i for i in collected if i.get("source") in ("facebook", "instagram", "tiktok")]
    lines, matches, cov = engagement_report(ads, posts)
    before_eng = store.read_extra(args.brand, "engagement") or {}                       # FOLLOW-UP 36: kept so the per-brand Stage 6 line can say before and after
    before_lesson = (store.read_extra(args.brand, "learning_public") or {}).get("lines") or []
    own_keys = own_page_keys(args.brand, getattr(args, "brands_dir", "brands"))
    page_level = page_signal(ads, posts, own_keys=own_keys)
    for line in lines:
        print(f"{args.brand}: {line}")
    store.write_extra(args.brand, "engagement", {"at": now, "ads": cov.get("ads"), "matched": cov.get("matched"), "share": cov.get("share"), "by_basis": dict(__import__("collections").Counter(m.get("basis", "text") for m in matches)), "page_level": page_level[:40], "own_keys": sorted(own_keys), "lines": lines[:40]})
    print(f"{args.brand}: saved to data/{args.brand}/extras/engagement.json")
    pub = public_learning(store, args.brand)                                          # F26: the public-signal lesson is refreshed with every engagement run
    for line in pub["lines"]:
        print(f"{args.brand}: {line}")
    for line in stage6_lines(args.brand, before_eng, cov, matches, posts, page_level, before_lesson, pub["lines"]) + [observatory_ideabank_line(store, args.brand)]:
        print(line)
    if pub["lines"]:
        store.write_extra(args.brand, "learning_public", dict(pub, at=now))
    return 0


def observatory_ideabank_line(store, slug):
    """FOLLOW-UP 37 item 5: how many Idea Bank items came from the Observatory (source_item_id 'observatory:...') and where they stand: kept, removed (judged not useful), anything else. Counted from the saved Idea Bank file now, with an explicit zero."""
    import json as _json
    path = Path(store.data_dir) / slug / "ideabank" / "items.json"
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"{slug}: Stage 6 Observatory to Idea Bank: no Idea Bank file yet ({slug}/ideabank/items.json): 0 Observatory items (explicit zero)"
    items = data.get("items", []) if isinstance(data, dict) else []
    items = list(items.values()) if isinstance(items, dict) else list(items)
    mine = [i for i in items if isinstance(i, dict) and str(i.get("source_item_id", "")).startswith("observatory:")]
    states = {}
    for i in mine:
        states[i.get("state") or "no state"] = states.get(i.get("state") or "no state", 0) + 1
    return (f"{slug}: Stage 6 Observatory to Idea Bank: {len(mine)} of {len(items)} Idea Bank item(s) came from the Observatory (" + (", ".join(f"{k} {v}" for k, v in sorted(states.items())) if mine else "0: explicit zero") + ")")


def stage6_lines(slug, before, cov, matches, posts, page_level, before_lesson, after_lesson):
    """FOLLOW-UP 36 §3.8: the per-brand Stage 6 line, printed on every Collect with explicit zeros: coverage before and after, how the matches were made, the public posts it had to match against, the Pages compared, and whether what learning says changed.
    Public engagement only (a proxy); nothing here is an Ads Manager, GA4, Search Console or store figure."""
    by_source = {}
    for post in posts:
        by_source[post.get("source", "?")] = by_source.get(post.get("source", "?"), 0) + 1
    bases = {}
    for m in matches:
        bases[m.get("basis", "text")] = bases.get(m.get("basis", "text"), 0) + 1
    b_ads, b_matched = before.get("ads"), before.get("matched")
    was = f"{b_matched} of {b_ads} ads matched at {str(before.get('at', ''))[:10]}" if b_ads is not None else "no earlier engagement run saved"
    ads, matched = int(cov.get("ads") or 0), int(cov.get("matched") or 0)
    delta = (matched - int(b_matched)) if b_matched is not None else None
    own = sum(1 for p in page_level if isinstance(p, dict) and p.get("own"))
    return [f"{slug}: Stage 6 (public engagement, a proxy): coverage before: {was}; after: {matched} of {ads} ads matched" + (f" ({delta:+d})" if delta is not None else "") + f"; matched by {', '.join(f'{k} {v}' for k, v in sorted(bases.items())) or 'no basis (0 matched)'}",
            f"{slug}: Stage 6 signal: {len(posts)} public post(s) to match against ({', '.join(f'{k} {v}' for k, v in sorted(by_source.items())) or 'none: 0 from facebook, instagram, tiktok'}); {len(page_level)} Page(s) compared, own Page found: {'yes' if own else 'no'}",
            f"{slug}: Stage 6 what learning changed: " + ("no lesson lines before or after (explicit zero)" if not before_lesson and not after_lesson else "the lesson lines are the same as the last run" if before_lesson == after_lesson else f"the lesson changed ({len(before_lesson)} line(s) before, {len(after_lesson)} now)")]


def youtube_cookie_file(text, path=None):
    """(path of a Netscape cookie file or None, one plain line saying what was done). The YOUTUBE_COOKIES secret may be a browser-export JSON list (the same kind as INSTAGRAM_COOKIES) or a Netscape cookies.txt. Cookie values are never printed; only the count and the names of the cookie domains."""
    import tempfile
    from .videofetch import cookie_file
    text = (text or "").strip()
    if not text:
        return None, "YOUTUBE_COOKIES is not set, so yt-dlp reads as a signed-out visitor (a hosted runner is often bot-checked)"
    target = path or os.path.join(tempfile.mkdtemp(prefix="yt-cookies-"), "cookies.txt")
    if text.startswith("# Netscape") or text.startswith("# HTTP Cookie"):
        rows = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#") and len(ln.split("\t")) >= 7]
        if not rows:
            return None, "YOUTUBE_COOKIES is a cookies.txt with no cookie lines, so yt-dlp reads signed out"
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        os.chmod(target, 0o600)
        domains = sorted({ln.split("\t")[0].lstrip(".") for ln in rows})
        return target, f"using the YOUTUBE_COOKIES session ({len(rows)} cookie(s) for {', '.join(domains[:4])}; values are never printed)"
    made = cookie_file([text], target)
    if not made:
        return None, "YOUTUBE_COOKIES is set but is neither a browser-export JSON list nor a cookies.txt, so yt-dlp reads signed out"
    os.chmod(made, 0o600)
    names = {ln.split("\t")[5] for ln in open(made, encoding="utf-8") if "\t" in ln}
    signed = bool(names & {"SID", "__Secure-1PSID", "__Secure-3PSID", "SAPISID", "LOGIN_INFO"})
    return made, f"using the YOUTUBE_COOKIES session ({len(names)} cookie(s); values are never printed)" + ("" if signed else "; WARNING: none of them is a Google sign-in cookie (SID, __Secure-3PSID, SAPISID, LOGIN_INFO), so this is probably not a signed-in export")
