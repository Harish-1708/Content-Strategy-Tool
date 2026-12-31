"""FOLLOW-UP 53 (Muse brief): the quality and diversity layer of Collect, in the SECONDARY way, after the primary result is saved.

It LABELS and RANKS what is in a brand's Idea Bank; it never removes an item, never touches a person's decision, never reduces what the collectors
took in (the run prints the primary count before and after). Nothing in it knows a brand, a topic, a creator or a season: lanes come from where an item
was read, similarity from the words of the items themselves, themes from the words that dominate the surfaced set, exploration from the bank's own history.

Two scores stay separate on every item: relevance (can this brand use it: the Idea Bank score) and resonance (will it stop a viewer: the Inspiration
judge's score for AI scout items, the item's own idea score for the rest). The surfaced set is picked greedily (Maximal Marginal Relevance): the next item
is the one with the best blend of its own strength and its difference from what is already picked; diversity_lambda 1.0 gives pure score order."""
import re
from datetime import datetime
from pathlib import Path

import yaml

DEFAULTS = {"enabled": True, "diversity_lambda": 0.7, "surface_n": 30, "max_per_creator": 3, "max_lane_share": 0.6, "explore_share": 0.2, "wildcard_share": 0.15,
            "wildcard_min_resonance": 60, "old_days": 365, "old_penalty": 0.15, "duplicate_similarity": 0.8, "theme_share_warn": 0.4,
            "ai_min_resonance": 50, "ai_max_new_per_run": 20}
CONFIG = "quality.yaml"
STOP = set("this that with from your have they them what when will just like more than into over about their there which would could should been were also"
           "make made best most some very much many only really every other then these those here where while after before being does doing want need".split())
_WORD = re.compile(r"[a-z]{4,}")


def load_config(path=CONFIG):
    cfg = dict(DEFAULTS)
    try:
        given = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        given = {}
    for key, value in given.items():
        if key in DEFAULTS and isinstance(value, bool) == isinstance(DEFAULTS[key], bool) and isinstance(value, (bool, int, float)):
            cfg[key] = value
    cfg["diversity_lambda"] = min(1.0, max(0.0, float(cfg["diversity_lambda"])))
    return cfg


def lane_of(item):
    """Where the item came from, as a lane: read from the item's own platform and method, never from a list of names."""
    platform = str(item.get("platform") or "").lower()
    if item.get("lane"):
        return str(item["lane"])
    if platform == "meta_ads":
        return "competitor ad"
    if platform in ("tiktok", "instagram", "facebook"):
        return "creator post"
    if platform == "reddit":
        return "community voice"
    if platform == "youtube":
        return "video"
    if platform in ("web", "observatory"):
        return "web or competitor finding"
    return f"other ({platform or 'unknown'})"


def _tokens(item):
    text = " ".join(str(item.get(k) or "") for k in ("title", "text", "mechanism", "hook_line")).lower()
    return {w for w in _WORD.findall(text) if w not in STOP}


def similarity(a, b, ta, tb):
    union = ta | tb
    base = len(ta & tb) / len(union) if union else 0.0
    if a.get("technique") and a.get("technique") == b.get("technique") and lane_of(a) == lane_of(b):
        base += 0.15
    return min(1.0, base)


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def resonance_of(item):
    return _num(item.get("resonance_score")) if item.get("resonance_score") is not None else _num(item.get("idea"))


def strength(item, cfg, today):
    """The internal ranking strength, 0-1 (the two scores themselves stay visible and separate)."""
    rel = (_num(item.get("score")) or 0) / 100
    res = resonance_of(item)
    base = rel if res is None else 0.6 * rel + 0.4 * (res / 100)
    age = age_days(item, today)
    if age is not None and age > cfg["old_days"] and (res or 0) < 80:
        base -= cfg["old_penalty"]
    return max(0.0, base)


def age_days(item, today):
    try:
        return (datetime.strptime(today[:10], "%Y-%m-%d") - datetime.strptime(str(item.get("posted_at") or "")[:10], "%Y-%m-%d")).days
    except ValueError:
        return None


def mechanism_of(item):
    return " ".join(str(item.get("hook_type") or item.get("technique") or item.get("mechanism") or "untagged").split())[:40].lower()


def _gini_free_diversity(chosen, toks):
    pairs = [(i, j) for i in range(len(chosen)) for j in range(i + 1, len(chosen))]
    if not pairs:
        return 1.0
    return 1 - sum(similarity(chosen[i], chosen[j], toks[id(chosen[i])], toks[id(chosen[j])]) for i, j in pairs) / len(pairs)


def select(pool, cfg, today, lam=None):
    """The greedy MMR pick with the creator, lane share, exploration and wildcard rules. Returns the surfaced items in rank order."""
    lam = cfg["diversity_lambda"] if lam is None else lam
    toks = {id(i): _tokens(i) for i in pool}
    strong = {id(i): strength(i, cfg, today) for i in pool}
    n = min(cfg["surface_n"], len(pool))
    want_explore, want_wild = int(round(n * cfg["explore_share"])), int(round(n * cfg["wildcard_share"]))
    chosen, left = [], list(pool)
    creators = {}
    lanes, lane_cap = {}, max(1, int(n * cfg["max_lane_share"]))                       # ANSWERS K14 (31 Dec 2026, DudeRobe: creator posts were 19 of 30 = 63% against the 60% limit): a lane stops taking items once it holds its share

    def lane(c):
        return str(c.get("lane") or lane_of(c))

    def with_room(cands):
        """Candidates whose lane is under its share; when every candidate's lane is full (only one lane has anything left), all of them, so the set is still filled. Ranking only: nothing is removed from the bank."""
        room = [c for c in cands if lanes.get(lane(c), 0) < lane_cap]
        return room or cands

    def pick(candidates):
        best, best_val = None, None
        for c in candidates:
            sim = max((similarity(c, s, toks[id(c)], toks[id(s)]) for s in chosen), default=0.0)
            val = lam * strong[id(c)] - (1 - lam) * sim
            if best is None or val > best_val:
                best, best_val = c, val
        return best

    def allowed(c):
        handle = str(c.get("handle") or "").lower()
        return not handle or creators.get(handle, 0) < cfg["max_per_creator"]

    def take(c):
        chosen.append(c)
        left.remove(c)
        handle = str(c.get("handle") or "").lower()
        if handle:
            creators[handle] = creators.get(handle, 0) + 1
        lanes[lane(c)] = lanes.get(lane(c), 0) + 1

    for flag, quota in (("wildcard", want_wild), ("explore", want_explore)):          # reserved shares first: a bounded exploration, never zero while such items exist
        pool_flag = [c for c in left if c.get(flag) and (_num(c.get("score")) or 0) >= 0 and (flag != "wildcard" or (resonance_of(c) or 0) >= cfg["wildcard_min_resonance"])]
        for _ in range(quota):
            cands = [c for c in pool_flag if c in left and allowed(c)]
            if not cands:
                break
            take(pick(with_room(cands)))
    while len(chosen) < n:
        cands = [c for c in left if allowed(c)]
        if not cands:
            break
        take(pick(with_room(cands)))
    return chosen, toks


def top_themes(chosen, toks, own_words):
    counts = {}
    for item in chosen:
        for w in toks[id(item)] - own_words:
            counts[w] = counts.get(w, 0) + 1
    return sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:3]          # ties by the word itself, so the same data always prints the same line


def run(bank, slug, brand_name, since, today, cfg):
    """Label and rank one brand's Idea Bank. Returns (report lines, warnings). Items are only ever given labels (lane, age note, cluster, rank, explore)."""
    lines, warns = [], []
    kept = [i for i in bank["items"].values() if i.get("state") == "kept" and i.get("score") is not None]
    if not kept:
        return [f"quality layer: {slug}: no kept item in the Idea Bank yet, nothing to rank"], warns
    history = {str(i.get("handle") or "").lower() for i in bank["items"].values() if i.get("state") == "kept" and str(i.get("added_at") or "") < since}
    for it in kept:
        it["lane"] = it.get("lane") or lane_of(it)
        handle = str(it.get("handle") or "").lower()
        it["explore"] = bool(it.get("explore")) or (bool(handle) and handle not in history and str(it.get("added_at") or "") >= since)
        age = age_days(it, today)
        it["age_note"] = f"old ({str(it.get('posted_at'))[:4]}): needs high resonance to surface" if age is not None and age > cfg["old_days"] else ""
        it.pop("cluster_of", None)
        it.pop("surface_rank", None)
    toks = {id(i): _tokens(i) for i in kept}
    ranked = sorted(kept, key=lambda i: -strength(i, cfg, today))
    reps, linked = [], 0
    for it in ranked:                                                                       # near-copies are linked to the strongest copy; nothing is removed
        home = next((r for r in reps if similarity(it, r, toks[id(it)], toks[id(r)]) >= cfg["duplicate_similarity"]), None)
        if home is None:
            reps.append(it)
        else:
            it["cluster_of"] = home["id"]
            linked += 1
    clusters = len({i["cluster_of"] for i in kept if i.get("cluster_of")})
    chosen, toks_r = select(reps, cfg, today)
    for rank, it in enumerate(chosen, start=1):
        it["surface_rank"] = rank
    pure, _ = select(reps, cfg, today, lam=1.0)
    div_now, div_pure = _gini_free_diversity(chosen, toks_r), _gini_free_diversity(pure, toks_r)

    def mix(key):
        out = {}
        for it in chosen:
            out[key(it)] = out.get(key(it), 0) + 1
        return ", ".join(f"{k} {v}" for k, v in sorted(out.items(), key=lambda x: -x[1])[:5])
    n = len(chosen)
    creators = {}
    for it in chosen:
        creators[str(it.get("handle") or "unknown")] = creators.get(str(it.get("handle") or "unknown"), 0) + 1
    top_creator = max(creators.items(), key=lambda x: x[1])
    lane_counts = {}
    for it in chosen:
        lane_counts[it["lane"]] = lane_counts.get(it["lane"], 0) + 1
    top_lane = max(lane_counts.items(), key=lambda x: x[1])
    ex, ex_kept = [i for i in bank["items"].values() if i.get("explore") and str(i.get("added_at") or "") >= since], 0
    ex_kept = sum(1 for i in ex if i.get("state") == "kept")
    exploit = [i for i in bank["items"].values() if not i.get("explore") and str(i.get("added_at") or "") >= since]
    ex_rate = f"{ex_kept} of {len(ex)}" if ex else "none this run"
    xp_rate = f"{sum(1 for i in exploit if i.get('state') == 'kept')} of {len(exploit)}" if exploit else "none this run"
    wild = sum(1 for i in chosen if i.get("wildcard"))
    old = sum(1 for i in kept if i.get("age_note"))
    lines.append(f"quality layer: {slug}: surfaced {n} of {len(kept)} kept (lambda {cfg['diversity_lambda']}); lanes: {mix(lambda i: i['lane'])}; mechanisms: {mix(mechanism_of)}; "
                 f"creator concentration: top creator '{top_creator[0]}' is {top_creator[1]} of {n}; intra-list diversity {div_now:.2f} (pure score order would give {div_pure:.2f}); "
                 f"duplicate clusters {clusters} ({linked} near-copies linked, none removed); old items labelled {old}; wildcards surfaced {wild}; "
                 f"exploration kept {ex_rate} vs exploit kept {xp_rate} (items added this run)")
    own = {v for w in re.findall(r"[a-z]{4,}", brand_name.lower()) for v in (w, w.rstrip("s"), w + "s")}          # FOLLOW-UP 55 (Collect #110 warned that 'snack' was in 12 of 30 items for Defi Snacks): the brand's own name words count in the singular and the plural, so its own product word is never a "theme"
    themes = top_themes(chosen, toks_r, own)
    for word, count in themes:
        if n >= 5 and count / n >= cfg["theme_share_warn"]:
            warns.append(f"{slug}: one theme dominates the surfaced set: '{word}' is in {count} of {n} items ({100 * count // n}%, limit {int(cfg['theme_share_warn'] * 100)}%)")
    if n >= 5 and top_lane[1] / n > cfg["max_lane_share"]:
        warns.append(f"{slug}: one lane dominates the surfaced set: '{top_lane[0]}' is {top_lane[1]} of {n} ({100 * top_lane[1] // n}%, limit {int(cfg['max_lane_share'] * 100)}%)")
    if n >= 5 and top_creator[1] / n > 0.5:
        warns.append(f"{slug}: one creator dominates the surfaced set: '{top_creator[0]}' is {top_creator[1]} of {n}")
    if not wild and not any(i.get("wildcard") for i in kept):
        lines.append(f"quality layer: {slug}: no wildcard qualified (no AI scout item with resonance of at least {cfg['wildcard_min_resonance']} and relevance under the keep line was in the bank)")
    return lines, warns


def breadth(refs):
    """(line, warning) for the references an Inspiration run kept: which sources they came from and which words dominate. '' when nothing was kept."""
    if not refs:
        return "", ""
    toks = {id(i): _tokens({"title": i.get("title"), "text": (i.get("mechanism") or {}).get("why") if isinstance(i.get("mechanism"), dict) else ""}) for i in refs}
    themes = top_themes(refs, toks, set())
    srcs = {}
    for i in refs:
        key = str(i.get("source") or "unknown")
        srcs[key] = srcs.get(key, 0) + 1
    line = (f"inspiration breadth: {len(refs)} kept reference(s) this run; sources: " + ", ".join(f"{k} {v}" for k, v in sorted(srcs.items(), key=lambda x: -x[1]))
            + "; most common words: " + ", ".join(f"'{w}' in {c}" for w, c in themes))
    warn = ""
    if len(refs) >= 4 and themes and themes[0][1] / len(refs) >= 0.6:
        warn = f"one theme dominates this run's kept references: '{themes[0][0]}' is in {themes[0][1]} of {len(refs)}"
    return line, warn
