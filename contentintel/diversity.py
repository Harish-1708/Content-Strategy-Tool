"""FOLLOW-UP 56 section 6: the kept set is chosen as a PORTFOLIO, not item by item. Greedy MMR: value = quality - similarity penalty to what is already chosen + bonus for a cell nobody has yet.
Items are dicts with 'id', 'score' (0..1), and optional 'tags' (mechanism/emotion/occasion/format words), 'creator', 'platform', 'lane', 'text'. Brand-agnostic: tags come from the data, nothing is named here."""
import re

CAPS = ("creator", "platform", "lane")


def _words(item):
    tags = {str(t).lower() for t in (item.get("tags") or [])}
    text = {w for w in re.findall(r"[a-z]{4,}", str(item.get("text") or "").lower())}
    return tags | text


def similarity(a, b):
    """Jaccard over tags and text words, plus 0.25 each for the same creator / platform (capped at 1)."""
    wa, wb = _words(a), _words(b)
    base = (len(wa & wb) / len(wa | wb)) if (wa | wb) else 0.0
    extra = 0.25 * ((a.get("creator") and a.get("creator") == b.get("creator")) + (a.get("platform") and a.get("platform") == b.get("platform")))
    return min(1.0, base + extra)


def select(items, k, lam=0.35, bonus=0.15, caps=None, filled_cells=()):
    """(chosen, notes). `caps` is {'creator': 2, 'platform': 12, 'lane': 10}: no field value may hold more than that many chosen slots. A candidate whose tag-cell is not in `filled_cells` and not yet chosen gets the gap bonus."""
    caps = caps or {}
    pool = sorted(items, key=lambda i: (-float(i.get("score", 0)), str(i.get("id"))))
    chosen, notes, counts = [], [], {}
    cells = set(filled_cells)
    while pool and len(chosen) < k:
        best, best_v = None, None
        for it in pool:
            if any(caps.get(f) and counts.get((f, it.get(f)), 0) >= caps[f] for f in CAPS if it.get(f)):
                continue
            pen = max((similarity(it, c) for c in chosen), default=0.0)
            cell = tuple(sorted(str(t).lower() for t in (it.get("tags") or [])))
            gap = bonus if cell and cell not in cells else 0.0
            v = float(it.get("score", 0)) - lam * pen + gap
            if best is None or v > best_v:
                best, best_v = it, v
        if best is None:
            notes.append(f"diversity: {len(pool)} candidate(s) left but every one is over a cap (creator/platform/lane); stopped at {len(chosen)}")
            break
        pool.remove(best)
        chosen.append(best)
        for f in CAPS:
            if best.get(f):
                counts[(f, best.get(f))] = counts.get((f, best.get(f)), 0) + 1
        cells.add(tuple(sorted(str(t).lower() for t in (best.get("tags") or []))))
    return chosen, notes


def report(chosen, own_words=(), top_share=0.4):
    """Plain lines: distinct creators/platforms/lanes/tags, and a warning for any tag, platform or lane holding more than `top_share` of the chosen set. Words that are the brand's own name never count as a theme."""
    lines = [f"diversity: {len(chosen)} chosen; " + ", ".join(f"{len({i.get(f) for i in chosen if i.get(f)})} {f}(s)" for f in CAPS)
             + f"; {len({str(t).lower() for i in chosen for t in (i.get('tags') or [])})} distinct tag(s)"]
    own = {w.lower() for w in own_words}
    n = max(1, len(chosen))
    for f in CAPS:
        tally = {}
        for i in chosen:
            if i.get(f):
                tally[i[f]] = tally.get(i[f], 0) + 1
        for value, c in sorted(tally.items(), key=lambda kv: -kv[1]):
            if c / n > top_share and n >= 5:
                lines.append(f"diversity WARNING: {f} '{value}' holds {c} of {n} ({100 * c // n}%, limit {int(top_share * 100)}%)")
    tags = {}
    for i in chosen:
        for t in {str(x).lower() for x in (i.get("tags") or [])} - own:
            tags[t] = tags.get(t, 0) + 1
    for t, c in sorted(tags.items(), key=lambda kv: -kv[1]):
        if c / n > top_share and n >= 5:
            lines.append(f"diversity WARNING: theme '{t}' is in {c} of {n} ({100 * c // n}%, limit {int(top_share * 100)}%)")
    return lines
