"""FOLLOW-UP 52 (Harish, 2026-12-16): Reddit is read SUBREDDIT-FIRST, with the brand's topic words, and an AI judge keeps only what is really about the brand's topic.
The tool finds the subreddits itself (no manual list): (a) the ones the brand's research.yaml already names, (b) the ones its earlier Reddit reads proved useful (kept posts per subreddit,
remembered in extras/reddit_subs.json), (c) a few the pool model names from the brand's own products and searches. A named subreddit is only REMEMBERED when it returned on-topic posts."""
import re

MAX_NEW_SUBS = 4                                                   # subreddits asked per brand per run (owner control: social.reddit.discover_subs, 0 switches it off; ON by default)
JUDGE_BATCH = 12
SUBS_SYSTEM = ("You name subreddits (communities on Reddit) where people talk about the kind of product below. Reply with JSON only: {\"subreddits\": [\"name\", ...]} with at most 6 names, "
               "no r/ prefix, real communities only; if you are not sure a community exists, leave it out.")
JUDGE_SYSTEM = ("You judge Reddit posts for a brand. For each numbered post say whether it is really about the brand's topic (the product category, its use, its buyers or the problem it solves), "
                "not just sharing a word with it. Reply with JSON only: {\"on_topic\": [numbers of the posts that are on topic]}.")


def _clean_sub(name):
    return re.sub(r"[^A-Za-z0-9_]", "", re.sub(r"^/?r/", "", str(name or "").strip()))[:30]


def load_memory(store, slug):
    try:
        data = store.read_extra(slug, "reddit_subs")
    except Exception:                                              # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def save_memory(store, slug, memory):
    try:
        store.write_extra(slug, "reddit_subs", memory)
    except Exception:                                              # noqa: BLE001 - memory is best effort
        pass


def remembered(memory, limit):
    """Subreddits ranked by how many on-topic posts they gave, those that only ever gave off-topic posts left out."""
    rows = [(s, v) for s, v in memory.items() if isinstance(v, dict) and v.get("kept", 0) > 0]
    rows.sort(key=lambda sv: (-sv[1].get("kept", 0), sv[1].get("dropped", 0)))
    return [s for s, _v in rows[:limit]]


def ai_subreddits(client, brand_name, topics):
    if client is None:
        return [], "no pool model was available to name subreddits"
    user = f"Brand: {brand_name}\nWhat it sells / searches people make: {'; '.join(t for t in topics if t)[:400]}"
    try:
        raw = client.json_task(SUBS_SYSTEM, user, 300)
    except Exception as exc:                                       # noqa: BLE001
        return [], f"the subreddit step failed ({exc.__class__.__name__}: {str(exc)[:80]})"
    names = [_clean_sub(n) for n in ((raw or {}).get("subreddits") or [])] if isinstance(raw, dict) else []
    return [n for n in dict.fromkeys(names) if n][:6], ""


def plan(cfg, memory, written, client, brand_name, topics):
    """(pairs, line): subreddit-first (topic, subreddit) pairs, the first two topics in each, plus the line that says where each subreddit came from."""
    limit = int(((cfg.get("reddit") or {}).get("discover_subs", MAX_NEW_SUBS)) or 0)
    if limit <= 0:
        return [], "reddit discovery: switched off (social.reddit.discover_subs: 0)"
    have = {_clean_sub(s).lower() for s in written}
    mem = [s for s in remembered(memory, limit) if s.lower() not in have]
    ai, said = ([], "") if len(mem) >= limit else ai_subreddits(client, brand_name, topics)
    ai = [s for s in ai if s.lower() not in have and s.lower() not in {m.lower() for m in mem}]
    chosen = (mem + ai)[:limit]
    pairs = [(t, s) for s in chosen for t in [x for x in topics if x][:2]]
    return pairs, (f"reddit discovery: subreddits asked first: {', '.join('r/' + s for s in chosen) or 'none'} "
                   f"({len(mem)} remembered from earlier reads that gave on-topic posts, {len(ai)} named by the pool model{('; ' + said) if said else ''}); topic words {', '.join(repr(t) for t in topics[:2])}")


def note_result(memory, sub, kept, dropped, now):
    if not sub:
        return
    row = memory.setdefault(sub, {"kept": 0, "dropped": 0})
    row["kept"] += kept
    row["dropped"] += dropped
    row["last"] = now[:10]


def judge(client, brand_name, topics, rows):
    """(kept_rows, line). One model call per batch of posts that already passed the word filter; the answer only REMOVES posts it says are off topic. A failed call keeps every post (nothing is lost to an outage)."""
    if client is None or not rows:
        return rows, "reddit judge: not run (" + ("no pool model" if client is None else "no posts") + ")"
    keep, removed, failed = [], 0, 0
    for i in range(0, len(rows), JUDGE_BATCH):
        batch = rows[i:i + JUDGE_BATCH]
        user = f"Brand: {brand_name}\nTopic: {'; '.join(t for t in topics if t)[:300]}\n\nPosts:\n" + "\n".join(f"{n}. {str(r.get('title') or '')[:110]} | {str(r.get('text') or r.get('body') or '')[:140]}" for n, r in enumerate(batch, 1))
        try:
            raw = client.json_task(JUDGE_SYSTEM, user, 300)
            ok = {int(x) for x in (raw or {}).get("on_topic", [])} if isinstance(raw, dict) else None
        except Exception:                                          # noqa: BLE001
            ok = None
        if ok is None:
            failed += 1
            keep.extend(batch)
            continue
        for n, r in enumerate(batch, 1):
            if n in ok:
                keep.append(r)
            else:
                removed += 1
    return keep, f"reddit judge: {len(rows)} post(s) judged, {removed} set aside as not really about the topic" + (f"; {failed} batch(es) could not be judged and kept everything" if failed else "")
