"""The Apify money, split per feature. The allowance is 5 dollars per working key a month: 4 working keys = 20 dollars, shared by EVERY feature that uses Apify. This file is where the split is written down and where every
cap in the tool comes from, so no number is a guess and no feature can eat the month. Each feature gets a share of the dollars, items = dollars / what one item costs, and a DAILY cap of four days' worth of its month, so even a
feature that runs every hour cannot use its whole month in two or three days. The per-run dollar caps (1 dollar for Collect: research.yaml max_cost_per_run_usd; 3 dollars for the voice lane) and the per-call cost ceilings
(0.25 dollars a call for page reads) stay as guardrails.

WHAT AN ITEM COSTS, read from the actor's own Apify page (2026-11-24; the highest listed price is used where a page says "from"):
  TikTok scraper (clockworks) 5.00 dollars per 1,000 = 0.005; TikTok comments (clockworks) 1.00 per 1,000 = 0.001;
  Reddit Scraper Lite (trudax/reddit-scraper-lite) 3.40 per 1,000 = 0.0034;
  X tweet scraper (khadinakbar/x-tweet-scraper) 0.002 a tweet (its page: 1.84 to 2.00 per 1,000; the free plan returns up to 50 tweets a run);
  LinkedIn company posts (harvestapi/linkedin-company-posts) 2.00 per 1,000 = 0.002 (its pricing page; "from 1.50").
STILL AN ASSUMPTION, NOT READ: Instagram and the sessions page reader (0.005 an item).

                          share   dollars (20)   items a month   items a day (at most)
  collect (Collect)        30%     6.00           1200            160
  voice                    25%     5.00           1000            134
  sessions_read            10%     2.00            400             54     (was 15%, 3.00, 600: 1.00 moved to X and LinkedIn)
  reddit_backup             7%     1.40            411             55     (cost read: 0.0034, was assumed 0.004)
  analyze_comments          5%     1.00           1000            134
  x_read                  2.5%     0.50            250             34     (new)
  linkedin_read           2.5%     0.50            250             34     (new)
  reserve (future)         18%     3.60            -               -
  (items = dollars / cost; the daily number = items / 30 x 4, rounded up; the shares add to 100%, the dollars to 20.00)

With fewer working keys everything scales down with the keys (5 dollars each). The numbers below are computed, never typed in twice."""
import math

MONTH_USD_PER_KEY = 5.0
WORKING_KEYS = 5                       # the keys that work today (key 3 was checked and replaced on 2026-11-23): the built-in Collect default and research.yaml follow it
SHARES = {"collect": 0.30, "voice": 0.25, "sessions_read": 0.10, "reddit_backup": 0.07, "analyze_comments": 0.05, "x_read": 0.025, "linkedin_read": 0.025, "reserve": 0.18}
COST_PER_ITEM = {"collect": 0.005, "voice": 0.005, "sessions_read": 0.005, "reddit_backup": 0.0034, "analyze_comments": 0.001, "x_read": 0.002, "linkedin_read": 0.002}
COLLECT_RAISE = 700                                                                  # F22 (owner approved 2026-12-09): Collect may use 700 items (3.50 dollars at 0.005) more than its share, taken from the 3.60 dollar reserve, so December's blocked runs can finish
VOICE_IN_COUNTER = True                                                              # FOLLOW-UP 48 item 12: the shared counter (apify_items) counts Voice's reads too, and Voice also has its own 1000-item share, so Voice's reads were eating Collect's 1900 (Voice 504 of the counter's 1989 on 2026-12-14). The shared cap is therefore Collect's 1900 PLUS Voice's own share: Voice can never use more than its 1000, so it can never take Collect below 1900; the money is the same plan (Collect 9.50 + Voice 5.00 of 20.00)
def raise_for(keys):
    """FOLLOW-UP 55: Collect's approved raise (700 items for four keys) grows with the keys in the same proportion: 175 a key, so five keys ($25) give 875 and the shared cap 3625 (2900 x 25 / 20)."""
    return COLLECT_RAISE * int(keys) // 4


def shared_items(keys=None):
    """The month's shared Apify counter cap: Collect's share plus its approved raise, plus Voice's own share (Voice's reads are counted in the same counter)."""
    keys = WORKING_KEYS if keys is None else keys
    return items("collect", keys) + raise_for(keys) + items("voice", keys)


DAY_FACTOR = 4                                                                       # a feature may use at most this many days' worth of its month in one day


def plan(keys=4):
    """{feature: {usd, items, per_day}} for the number of working keys; the reserve has dollars only."""
    total = MONTH_USD_PER_KEY * max(1, int(keys))
    out = {}
    for feature, share in SHARES.items():
        usd = round(total * share, 2)
        if feature in COST_PER_ITEM:
            items = int(usd / COST_PER_ITEM[feature])
            out[feature] = {"usd": usd, "items": items, "per_day": max(10, math.ceil(items / 30 * DAY_FACTOR))}
        else:
            out[feature] = {"usd": usd, "items": 0, "per_day": 0}
    return out


def items(feature, keys=4):
    return plan(keys)[feature]["items"]


def counter(feature):
    return f"apify_{feature}_items"


def day_used(ledger, name, day):
    return ledger.usage.get("days", {}).get(day, {}).get(name, 0)


def charge_day(ledger, name, day, n):
    days = ledger.usage.setdefault("days", {})
    today = days.setdefault(day, {})
    today[name] = round(today.get(name, 0) + n, 4)
    for old in sorted(days)[:-3]:                                                    # only the last three days are kept
        del days[old]


def room(feature, ledger, day, keys=4):
    """Items this feature may still read now: what is left of its month and of its day."""
    p = plan(keys)[feature]
    return max(0, min(p["items"] - ledger.month_used(counter(feature)), p["per_day"] - day_used(ledger, counter(feature), day)))


def charge(feature, ledger, day, n):
    """Count n items against the feature's month and day, and against the shared Apify counter."""
    ledger.charge(counter(feature), n)
    ledger.charge("apify_items", n)
    charge_day(ledger, counter(feature), day, n)


def report(keys=4):
    p = plan(keys)
    lines = [f"Apify money plan for {keys} key(s): {MONTH_USD_PER_KEY * keys:.2f} dollars a month, the 3 dollar per-run cap stays"]
    for f, v in p.items():
        lines.append(f"  {f}: {v['usd']:.2f} dollars" + (f" = {v['items']} items a month at most {COST_PER_ITEM[f]} each, {v['per_day']} a day at most" if v["items"] else " kept in reserve"))
    return lines


# ---- F28: what one run spent (printed at the end of every run that called Apify) ----------------------------------------------------------------------------------------
ACTOR_COST = {"clockworks/tiktok-scraper": 0.005, "clockworks/tiktok-comments-scraper": 0.001, "trudax/reddit-scraper-lite": 0.0034, "khadinakbar/x-tweet-scraper": 0.002,
              "harvestapi/linkedin-company-posts": 0.002}                     # per item, from the actor pages listed above; any other actor is priced at the 0.005 assumption and says so
LEDGER = []


def record_call(actor, items, max_cost_usd=None):
    """One Apify call: its actor, the items it returned and the ceiling it was given (Apify itself stops a call at that ceiling)."""
    price = ACTOR_COST.get(str(actor), 0.005)
    LEDGER.append({"actor": str(actor), "items": int(items or 0), "estimate_usd": round(int(items or 0) * price, 4), "ceiling_usd": max_cost_usd, "priced": str(actor) in ACTOR_COST})


def spend_lines(ledger=None):
    """['apify spend this run: ...'] : calls, items, an estimate (items x the listed price) and the sum of the per-call ceilings, per actor and in all. [] when Apify was not called."""
    rows = LEDGER if ledger is None else ledger
    if not rows:
        return []
    by = {}
    for r in rows:
        a = by.setdefault(r["actor"], {"calls": 0, "items": 0, "usd": 0.0, "priced": r["priced"]})
        a["calls"] += 1
        a["items"] += r["items"]
        a["usd"] += r["estimate_usd"]
    total = round(sum(r["estimate_usd"] for r in rows), 4)
    ceilings = round(sum(float(r["ceiling_usd"] or 0) for r in rows), 2)
    out = [f"apify spend this run: about {total:.4f} dollars for {sum(r['items'] for r in rows)} item(s) in {len(rows)} call(s) (items x the listed price; the calls' own ceilings add up to {ceilings:.2f} dollars, so this run cannot have spent more than that)"]
    out.append("apify spend this run: this is an ESTIMATE and a FLOOR: it counts items x the listed price only; actor start fees and compute units are not in it, so the real bill can be higher (the Apify console is the truth; the ledger ran about 4 to 5 cents a call under it on measured runs). Do not read it as a ceiling")
    out += [f"apify spend this run:   {actor}: {a['calls']} call(s), {a['items']} item(s), about {a['usd']:.4f} dollars" + ("" if a["priced"] else " (price ASSUMED at 0.005 an item)") for actor, a in sorted(by.items())]
    return out


def key_lines(environ=None, build=None, report=None):
    """FOLLOW-UP 31 RF9: what is LEFT on every Apify key, printed right under the run's spend line (a read of Apify's own account endpoint: it costs nothing). Never fails a run: when it cannot be read the line says why."""
    import os
    try:
        if build is None or report is None:
            from . import apify as _apify
            build, report = build or _apify.build_apify, report or _apify.budget_report
        client = build(environ if environ is not None else os.environ)
        if client is None:
            return ["apify per-key remaining: no Apify key is set in this run"]
        lines, _left = report(client)
        return ["apify per-key remaining: " + ln.strip() for ln in lines]
    except Exception as exc:                                                              # noqa: BLE001 - a report line never fails a run
        return [f"apify per-key remaining: could not be read ({exc.__class__.__name__}: {str(exc)[:100]})"]


def print_spend():
    lines = spend_lines()
    for line in lines:
        print(line)
    if lines:                                                                             # Apify was called in this run: the money left per key is shown with the spend
        for line in key_lines():
            print(line)
