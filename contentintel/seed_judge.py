"""The two-tier filter for discovery seeds (the trending lane of `voice --mode discover`, which feeds the seed suggestions).

Tier 1, priority: an item that shares a word (four letters or more) with the brand's OWN terms (its name, research keywords, topics, product terms, competitors: all read from the brand's own files at run time) is kept at once. No model is asked.
Tier 2: every other item is judged by a pool model through its own ranked lane (`seed_judge_json`, the lane's chain is the ranked list with backups behind the first choice): could this topic help the brand's marketing? Yes -> it joins the
list, marked 'judged'; no -> it is dropped. There is no word list anywhere in this file: the brand's terms are the only brand knowledge the judge is given.

It is built to share the pool, not drain it. The judge is asked at most CALLS_PER_RUN times a run (one batch of up to ITEMS_PER_CALL topics each, a few hundred tokens), every answer is remembered for CACHE_DAYS days so
a topic is never judged twice, a month's calls are counted and capped, and there is NO fallback to Claude for this job: when the pool has no answer the items stay unjudged (dropped for this run, never assumed useful, never cached, asked
again next time). The router's own pacing, rests and shared usage ledger apply to the call exactly as they do to every other feature.
"""
CALLS_PER_RUN = 6                                               # F16 N9: was 2 (Voice #59, #63, #64 left 7 to 8 of 10 topics unjudged per brand); one call is one batch of ITEMS_PER_CALL topics on the free pool, so 6 covers 3 brands x 10 topics with room to spare
ITEMS_PER_CALL = 12
CACHE_DAYS = 30
CACHE_MAX = 300
MONTH_CALL_CAP = 120                                            # Voice discover's own allowance on its OWN counter: raised from 60 (F27: Voice discover #84 on 11 December had used all 60, so 6 topics per brand went unjudged); no other feature draws on this counter
COUNTER = "seed_judge_calls"
# F26 2.17: the Observatory's findings have their OWN counter and allowance, so clearing the 204 waiting findings cannot use up the Voice judge's 60 (and the Voice judge cannot use up the Observatory's). 204 findings = 17 batches of 12; a partial answer is asked once more,
# so 34 calls is the worst case for the whole backlog; 12 calls a run per brand covers 144 findings per brand per run; 80 a month leaves room for what the Observatory finds afterwards. Small calls (a few hundred tokens each) on the free pool's own ranked lane.
OBS_COUNTER = "observatory_judge_calls"
OBS_MONTH_CALL_CAP = 80
OBS_CALLS_PER_RUN = 12

MIN_FIT = 0.6                                                   # F28 R6: a yes needs a fit of at least this AND a named connection
SYSTEM = ("You help a marketing team decide which trending topics could be useful to ONE brand. Be STRICT: most topics are not useful. For each numbered topic say whether a marketer for this brand could turn it into content, an angle or a search idea "
          "that reaches the brand's audience. Say yes only when you can NAME a concrete connection to what the brand sells, who it sells to or the interests of that audience (write it in \"connection\", a few words); if you cannot name one, answer false. "
          "Say no for unrelated news, politics, technology, sport, adult content, a word that only happens to match (a topic that uses a brand's word in another sense) and general chatter. \"fit\" is 0.0 to 1.0 (0.5 = a stretch, 0.8 = clearly useful). "
          "Answer ONLY with JSON: {\"verdicts\": [{\"i\": 0, \"could_help\": true or false, \"fit\": 0.0, \"connection\": \"...\"}]} with one entry per topic and no other text.")


def key_of(item):
    return " ".join(str(item.get("title") or item.get("topic") or "").lower().split())[:160]


def brand_context(slug, terms):
    """What the judge is told about the brand: only what the brand's own files say (its terms)."""
    seen, out = set(), []
    for t in terms:
        t = " ".join(str(t).split())
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return f"Brand: {slug}. Its own terms (what it is called, sells and researches): " + "; ".join(out[:24])


def _days(a, b):
    from datetime import datetime
    try:
        return (datetime.strptime(str(b)[:10], "%Y-%m-%d") - datetime.strptime(str(a)[:10], "%Y-%m-%d")).days
    except ValueError:
        return 10 ** 6


EXPIRED = {}                                                                                  # slug -> how many old-format yes verdicts the last load expired


def firm_yes(v):
    """A stored YES counts only when it carries a fit at or above the line and a named connection (F29: yes verdicts written before the strict judge had neither, and passed as yes)."""
    return not v.get("yes") or (float(v.get("fit", 0) or 0) >= MIN_FIT and bool(str(v.get("connection") or "").strip()))


def load_cache(store, slug, now):
    data = store.read_extra(slug, "seed_judgments") or {}
    live = {k: v for k, v in (data.get("verdicts") or {}).items() if isinstance(v, dict) and "yes" in v and _days(v.get("at", ""), now) <= CACHE_DAYS}
    firm = {k: v for k, v in live.items() if firm_yes(v)}
    EXPIRED[slug] = len(live) - len(firm)                                                     # an old-format yes is expired, so that topic is judged again under the strict rule; an old NO stays (a no needs no connection)
    return firm


def save_cache(store, slug, cache):
    keep = dict(sorted(cache.items(), key=lambda kv: kv[1].get("at", ""), reverse=True)[:CACHE_MAX])
    store.write_extra(slug, "seed_judgments", {"note": "what the pool judge said about each discovered topic (could it help this brand), kept 30 days so a topic is never judged twice", "verdicts": keep})


def parse(out, n, detail=None):
    """{index: True|False} for the topics the answer covers; a topic it does not cover, or covers unclearly, is absent (never assumed yes)."""
    verdicts = {}
    rows = out.get("verdicts") if isinstance(out, dict) else None
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and isinstance(row.get("i"), int) and 0 <= row["i"] < n and isinstance(row.get("could_help"), bool):
            yes = row["could_help"]
            if yes and ("fit" in row or "connection" in row):                                  # F28 R6: a yes with a fit under the line, or with no named connection, is a no (an answer with neither field is read as before)
                try:
                    fit = float(row.get("fit", 1.0))
                except (TypeError, ValueError):
                    fit = 0.0
                yes = fit >= MIN_FIT and bool(str(row.get("connection") or "").strip())
            if detail is not None and ("fit" in row or "connection" in row):
                try:
                    detail[row["i"]] = {"fit": round(float(row.get("fit", 0.0)), 2), "connection": str(row.get("connection") or "")[:120]}
                except (TypeError, ValueError):
                    detail[row["i"]] = {"fit": 0.0, "connection": str(row.get("connection") or "")[:120]}
            verdicts[row["i"]] = yes
    return verdicts


def judge_batch(judge, context, items, detail=None):
    """One call: {index: bool} for the items (may be partial). Raises whatever the client raises."""
    lines = [f"{i}. {str(it.get('title') or it.get('topic') or '')[:140]}" for i, it in enumerate(items)]
    return parse(judge.json_task(SYSTEM, context + "\n\nTopics:\n" + "\n".join(lines), 600), len(items), detail)


def run(slug, items, terms, lane_ok, judge_for, cache, now, *, calls_left, usage=None, counter=COUNTER, cap=None, per_run=None):
    """Split discovered items that are not about the brand into the two tiers.
    lane_ok(item, terms) -> bool is the shared-word test (tier 1). judge_for() -> a client or None, called only when tier 2 has something left to ask. `calls_left` is a one-item list shared by every topic of a run, so the per-run
    limit holds across topics; `usage` is the research ledger (month counters). `cache` is updated in place with the new verdicts.
    Returns {'priority': [...], 'judged': [...], 'dropped': n, 'unjudged': n, 'cached': n, 'calls': n, 'why': ''}."""
    cap = MONTH_CALL_CAP if cap is None else cap
    per_run = CALLS_PER_RUN if per_run is None else per_run
    out = {"priority": [], "judged": [], "dropped": 0, "unjudged": 0, "cached": 0, "calls": 0, "why": "", "judge": "", "new_yes": 0, "new_no": 0, "retried": 0, "retry_answered": 0}
    rest = []
    for it in items:
        (out["priority"] if lane_ok(it, terms) else rest).append(it)
    waiting = []
    for it in rest:
        known = cache.get(key_of(it))
        if known is None:
            waiting.append(it)
            continue
        out["cached"] += 1
        if known["yes"]:
            out["judged"].append(it)
        else:
            out["dropped"] += 1
    if not waiting:
        return out
    if usage is not None and usage.month_used(counter) >= cap:
        out["unjudged"], out["why"] = len(waiting), f"this month's limit of {cap} judge calls was used"
        return out
    if calls_left[0] <= 0:
        out["unjudged"], out["why"] = len(waiting), f"this run's limit of {per_run} judge call(s) was used"
        return out
    judge = judge_for()
    if judge is None:
        out["unjudged"], out["why"] = len(waiting), "no pool model is available to judge them"
        return out
    context = brand_context(slug, terms)
    for start in range(0, len(waiting), ITEMS_PER_CALL):
        if calls_left[0] <= 0 or (usage is not None and usage.month_used(counter) >= cap):
            out["unjudged"] += len(waiting) - start
            out["why"] = f"this run's limit of {per_run} judge call(s) (or the month's limit of {cap}) was used"
            break
        chunk = waiting[start:start + ITEMS_PER_CALL]
        calls_left[0] -= 1
        out["calls"] += 1
        if usage is not None:
            usage.charge(counter, 1)
        try:
            detail = {}
            verdicts = judge_batch(judge, context, chunk, detail)
            out["judge"] = str(getattr(judge, "last_route", "") or "") or out["judge"]                  # F14 item 13: the summary names who judged (provider/model, or claude)
        except Exception as exc:                                                            # noqa: BLE001
            out["unjudged"] += len(waiting) - start
            out["why"] = f"the pool had no answer ({type(exc).__name__}: {str(exc)[:100]})"
            break
        missing = [i for i in range(len(chunk)) if i not in verdicts]
        if missing and calls_left[0] > 0 and (usage is None or usage.month_used(counter) < cap):      # F18 N9: a model that answered for only some of a batch (Voice #66: 13 of 18 for one brand) is asked ONCE more for just the ones it skipped
            calls_left[0] -= 1
            out["calls"] += 1
            if usage is not None:
                usage.charge(counter, 1)
            try:
                d2 = {}
                again = judge_batch(judge, context, [chunk[i] for i in missing], d2)
                for j, i in enumerate(missing):
                    if j in again:
                        verdicts[i] = again[j]
                        if j in d2:
                            detail[i] = d2[j]
                        out["retry_answered"] += 1
                out["retried"] += len(missing)
            except Exception:                                                               # noqa: BLE001 - the retry is a bonus
                pass
        for i, it in enumerate(chunk):
            if i not in verdicts:
                out["unjudged"] += 1
                continue
            cache[key_of(it)] = {"yes": verdicts[i], "at": str(now)[:10], **(detail.get(i) or {})}
            if verdicts[i]:
                out["judged"].append(it)
                out["new_yes"] += 1
            else:
                out["dropped"] += 1
                out["new_no"] += 1
    return out
