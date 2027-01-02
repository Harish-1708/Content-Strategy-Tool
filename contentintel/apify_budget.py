"""The Apify money, split per feature. FOLLOW-UP 65 item 2: the key count and the dollars are READ LIVE from the keys (set_live_pool, called by the run's account read); the numbers below (5 dollars a key, 4 or 5 keys) are only the FALLBACK used when no key could be read, and a run that used one prints
`!! PACING FALLBACK ... PARTLY` (pacing_lines). The table is the 4-key / 20 dollar example. The allowance is 5 dollars per working key a month: 4 working keys = 20 dollars, shared by EVERY feature that uses Apify. This file is where the split is written down and where every
cap in the tool comes from, so no number is a guess and no feature can eat the month. Each feature gets a share of the dollars, items = dollars / what one item costs, and a DAILY cap of four days' worth of its month, so even a
feature that runs every hour cannot use its whole month in two or three days. The per-run dollar caps (1 dollar for Collect: research.yaml max_cost_per_run_usd; 3 dollars for the voice lane) and the per-call cost ceilings
(0.25 dollars a call for page reads) stay as guardrails.

WHAT AN ITEM COSTS, read from the actor's own Apify page (2026-11-24; the highest listed price is used where a page says "from"):
  TikTok scraper (clockworks) 5.00 dollars per 1,000 = 0.005; TikTok comments (clockworks) 1.00 per 1,000 = 0.001;
  Reddit Scraper Lite (trudax/reddit-scraper-lite) 3.40 per 1,000 = 0.0034;
  X tweet scraper (khadinakbar/x-tweet-scraper) 0.002 a tweet until 2026-12-22, 0.0015 a tweet from 2026-12-23 (Apify's email: 2.00 to 1.50 per 1,000) PLUS a start fee per run that rises from 0.00005 to 0.0012 on 2026-12-23 (PRICE_CHANGES and START_FEE below; the free plan returns up to 50 tweets a run);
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
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

MONTH_USD_PER_KEY = 5.0                # FALLBACK ONLY (FOLLOW-UP 65 item 2): used when no key could be read; a live read (set_live_pool) replaces it with what the keys report
WORKING_KEYS = 5                       # FALLBACK ONLY: the key count the built-in Collect default and research.yaml carry when no key can be read; a live read replaces it
SHARES = {"collect": 0.30, "voice": 0.25, "sessions_read": 0.10, "reddit_backup": 0.07, "analyze_comments": 0.05, "x_read": 0.025, "linkedin_read": 0.025, "reserve": 0.18}
COST_PER_ITEM = {"collect": 0.005, "voice": 0.005, "sessions_read": 0.005, "reddit_backup": 0.0034, "analyze_comments": 0.001, "x_read": 0.002, "linkedin_read": 0.002}
COLLECT_RAISE = 700                                                                  # F22 (owner approved 2026-12-09): Collect may use 700 items (3.50 dollars at 0.005) more than its share, taken from the 3.60 dollar reserve, so December's blocked runs can finish
VOICE_IN_COUNTER = True                                                              # FOLLOW-UP 48 item 12: the shared counter (apify_items) counts Voice's reads too, and Voice also has its own 1000-item share, so Voice's reads were eating Collect's 1900 (Voice 504 of the counter's 1989 on 2026-12-14). The shared cap is therefore Collect's 1900 PLUS Voice's own share: Voice can never use more than its 1000, so it can never take Collect below 1900; the money is the same plan (Collect 9.50 + Voice 5.00 of 20.00)
_LIVE_POOL = {"keys": None, "usd": None}
_FALLBACK = {}                                                                         # what a fallback number decided in this process: {what: text}


def set_live_pool(keys, usd):
    """FOLLOW-UP 65 item 2: the keys whose billing cycle has not ended and the dollars they may spend this cycle (sum of their limits), as Apify reports them. Every plan/items/room/shared_items without an explicit key count follows it."""
    if int(keys) > 0 and float(usd) > 0:
        _LIVE_POOL.update({"keys": int(keys), "usd": float(usd)})
        _remember(int(keys), float(usd))


def _pool_file():
    return Path(os.environ.get("CONTENTINTEL_POOL_FILE") or "data/_shared/apify_pool_last.json")


def _remember(keys, usd):
    """FOLLOW-UP 67: the last pool a run really READ is kept (keys, dollars, day) so that a later run that cannot read any key plans with what Apify last said and not with the built-in 5 x 5 dollars."""
    try:
        _pool_file().parent.mkdir(parents=True, exist_ok=True)
        _pool_file().write_text(json.dumps({"keys": keys, "usd": usd, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d")}), encoding="utf-8")
    except OSError:
        pass


def last_known():
    """(keys, dollars, day) of the last live read, or None."""
    try:
        d = json.loads(_pool_file().read_text(encoding="utf-8"))
        if int(d["keys"]) > 0 and float(d["usd"]) > 0:
            return int(d["keys"]), float(d["usd"]), str(d.get("day") or "")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def live_keys():
    """The live key count (keys whose cycle has not ended), or 0 when no key has been read in this process."""
    return int(_LIVE_POOL["keys"] or 0)


def live_pool_from(readings, today=""):
    """(live key count, their monthly dollars) from per-key readings {'used','limit','ends'} or None: a key whose cycle has ended is not counted (its money lapsed); None readings are skipped. (0, 0.0) when nothing can be said."""
    day = str(today)[:10]
    live = [r for r in readings if isinstance(r, dict) and not (day and r.get("ends") and r["ends"] < day)]
    return len(live), round(sum(float(r["limit"]) for r in live), 2)


def _resolve(keys, legacy_default, what):
    """The key count to plan with: an explicit number as given, else the LIVE count, else the fallback default (said once in pacing_lines, counts as PARTLY)."""
    if keys is not None:
        return int(keys)
    if _LIVE_POOL["keys"]:
        return _LIVE_POOL["keys"]
    lk = last_known()
    if lk:
        _FALLBACK.setdefault(what, f"{what} used {lk[0]} key(s) holding ${lk[1]:.2f} from the LAST KNOWN live read of {lk[2]} (no built-in number decided)")
        return lk[0]
    _FALLBACK.setdefault(what, f"{what} used {legacy_default} key(s) x {MONTH_USD_PER_KEY:.2f} dollars from the fallback numbers in apify_budget.py")
    return legacy_default


def usd_per_key():
    """Dollars one key may spend in a cycle: the live pool's own average, else the fallback."""
    if _LIVE_POOL["keys"] and _LIVE_POOL["usd"]:
        return _LIVE_POOL["usd"] / _LIVE_POOL["keys"]
    lk = last_known()
    if lk:
        return lk[1] / lk[0]
    return MONTH_USD_PER_KEY


def pacing_lines():
    """FOLLOW-UP 65 item 2: one line saying where the pacing numbers (monthly dollars, keys, Voice's daily share) came from: LIVE, or `!! PACING FALLBACK ... PARTLY` when a fallback number decided anything. [] when nothing used either."""
    if _LIVE_POOL["keys"]:
        p = plan(None)
        return [f"apify pacing: LIVE: {_LIVE_POOL['keys']} key(s) whose cycle has not ended hold ${_LIVE_POOL['usd']:.2f} a month, so Voice may read {p['voice']['per_day']} item(s) a day and {p['voice']['items']} a month, Collect's share is {p['collect']['items']} a month, the reserve ${p['reserve']['usd']:.2f} (no fixed 5 dollars a key or 4 or 5 keys is assumed)"]
    if _FALLBACK:
        return ["apify pacing: !! PACING FALLBACK, counts as PARTLY and never as Passed: no key could be read in this run, so " + "; ".join(sorted(_FALLBACK.values())) + (f" (the last real read is the stand-in; a key that lapsed since {last_known()[2]} is NOT reflected)" if last_known() else f" (configured fallback: {WORKING_KEYS} key(s) x {MONTH_USD_PER_KEY:.2f} dollars; a lapsed key or a different key count is NOT reflected)")]
    return []


def raise_for(keys):
    """FOLLOW-UP 55: Collect's approved raise (700 items for four keys) grows with the keys in the same proportion: 175 a key, so five keys ($25) give 875 and the shared cap 3625 (2900 x 25 / 20)."""
    return int(round(COLLECT_RAISE * (usd_per_key() * int(keys)) / 20.0))                  # FOLLOW-UP 65: scales with the DOLLARS the keys hold (20 dollars = the original 700), not a fixed count per key


def shared_items(keys=None):
    """The month's shared Apify counter cap: Collect's share plus its approved raise, plus Voice's own share (Voice's reads are counted in the same counter)."""
    keys = _resolve(keys, WORKING_KEYS, "the shared item cap")
    return items("collect", keys) + raise_for(keys) + items("voice", keys)


DAY_FACTOR = 4                                                                       # a feature may use at most this many days' worth of its month in one day


def plan(keys=None):
    """{feature: {usd, items, per_day}} for the number of working keys (the LIVE count when none is given); the reserve has dollars only."""
    keys = _resolve(keys, 4, "the month plan")
    total = usd_per_key() * max(1, int(keys))
    out = {}
    for feature, share in SHARES.items():
        usd = round(total * share, 2)
        if feature in COST_PER_ITEM:
            items = int(usd / COST_PER_ITEM[feature])
            out[feature] = {"usd": usd, "items": items, "per_day": max(10, math.ceil(items / 30 * DAY_FACTOR))}
        else:
            out[feature] = {"usd": usd, "items": 0, "per_day": 0}
    return out


def items(feature, keys=None):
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


def room(feature, ledger, day, keys=None):
    """Items this feature may still read now: what is left of its month and of its day."""
    p = plan(keys)[feature]
    return max(0, min(p["items"] - ledger.month_used(counter(feature)), p["per_day"] - day_used(ledger, counter(feature), day)))


def charge(feature, ledger, day, n):
    """Count n items against the feature's month and day, and against the shared Apify counter."""
    ledger.charge(counter(feature), n)
    ledger.charge("apify_items", n)
    charge_day(ledger, counter(feature), day, n)


def report(keys=None):
    keys = _resolve(keys, 4, "the money plan")
    p = plan(keys)
    lines = [f"Apify money plan for {keys} key(s): {usd_per_key() * keys:.2f} dollars a month, the 3 dollar per-run cap stays"]
    for f, v in p.items():
        lines.append(f"  {f}: {v['usd']:.2f} dollars" + (f" = {v['items']} items a month at most {COST_PER_ITEM[f]} each, {v['per_day']} a day at most" if v["items"] else " kept in reserve"))
    return lines


# ---- FOLLOW-UP 65 item 2 / 3d: ONE per-key reconciliation (Collect #120 printed "$20.00 left in total" next to account lines that added up to $10, and "1 account(s) have no money left" next to two lines at $0) --------------
SMALLEST_CALL_USD = 0.25                                                                 # the pool never makes a call smaller than this (apify.MIN_CALL_USD): below it a key has no money for any call


def pool_rows(readings, today="", accounts=None):
    """[{name, account, state, limit, raw_left, counted}] for every key: `readings` is {key name: reading dict | 'no secret' | 'could not be read (...)' | None}. A key counts for its money only while its cycle has not ended (an ended cycle's reading is stale: counted 0);
    an unset secret or an unreadable key counts 0 and says why. `today` '' = no key is treated as ended (callers that carry no date)."""
    day = str(today)[:10]
    rows = []
    for name, r in readings.items():
        account = (accounts or {}).get(name) or ""
        if isinstance(r, dict):
            raw = max(0.0, float(r["limit"]) - float(r["used"]))
            ended = bool(day and r.get("ends") and r["ends"] < day)
            rows.append({"name": name, "account": account, "state": "ended" if ended else "counted", "limit": float(r["limit"]), "raw_left": raw, "counted": 0.0 if ended else raw, "ends": r.get("ends") or ""})
        else:
            rows.append({"name": name, "account": account, "state": "no_secret" if r == "no secret" else "unreadable", "limit": 0.0, "raw_left": 0.0, "counted": 0.0, "ends": "", "why": "" if r in (None, "no secret") else str(r)})
    return rows


def pool_reconcile_lines(rows):
    """The per-key rows, the ONE total they add up to, and the no-money count by key AND by account, all from the same rows, so no two lines can disagree. The total is asserted against the rows (a mismatch is printed as MISMATCH, never hidden)."""
    out = ["apify pool reconcile: every figure here is added up from these per-key rows (a key counts only while its billing cycle has not ended)"]
    for r in rows:
        who = ""                                                                                  # ANSWERS J13 (owner decision 30 Dec 2026): the public log shows the key number only, never the Apify account's user name
        if r["state"] == "counted":
            out.append(f"  {r['name']}{who}: ${r['counted']:.2f} left of ${r['limit']:.2f}; cycle ends {r['ends'] or 'unknown'}; COUNTED")
        elif r["state"] == "ended":
            out.append(f"  {r['name']}{who}: cycle ended {r['ends']}: the reading (${r['raw_left']:.2f} left) is stale, COUNTED AS $0.00")
        elif r["state"] == "no_secret":
            out.append(f"  {r['name']}{who}: its secret is not set in this run: NOT COUNTED ($0.00)")
        else:
            out.append(f"  {r['name']}{who}: could not be read{(' (' + r['why'][:80] + ')') if r.get('why') else ''}: NOT COUNTED ($0.00)")
    counted = [r for r in rows if r["state"] == "counted"]
    total = round(sum(r["counted"] for r in rows), 2)
    check = round(sum(r["counted"] for r in counted), 2)
    accounts = {r["account"] or r["name"] for r in counted}
    out.append("  total counted: " + (" + ".join(f"${r['counted']:.2f}" for r in counted) or "$0.00") + f" = ${total:.2f} on {len(counted)} key(s) / {len(accounts)} account(s)" + ("" if total == check else f"; MISMATCH with the rows (${check:.2f})")
               + (f"; not counted: {len(rows) - len(counted)} key(s) (" + ", ".join(f"{r['name']} {r['state'].replace('_', ' ')}" for r in rows if r["state"] != "counted") + ")" if len(rows) != len(counted) else ""))
    if rows and all(r["state"] in ("no_secret", "unreadable") for r in rows):          # ANSWERS M10 (Collect #141's method step had no Apify secret and said all 5 keys had no money, right after the Collect step read $12.80 left)
        out.append(f"  keys with no money to spend: NOT KNOWN in this step: none of the {len(rows)} key(s) could be read here (no secret set in this step, or Apify did not answer), so no key is called empty; the step that read the keys gives the live figures")
        return out
    dry = [r for r in rows if r["counted"] < SMALLEST_CALL_USD]
    dry_accounts = {r["account"] or r["name"] for r in dry}
    out.append(f"  keys with no money to spend (under ${SMALLEST_CALL_USD:.2f}, counting not-counted keys): {len(dry)} key(s) on {len(dry_accounts)} account(s)" + (": " + ", ".join(r["name"] + "" for r in dry) if dry else ""))
    return out


# ---- F28: what one run spent (printed at the end of every run that called Apify) ----------------------------------------------------------------------------------------
ACTOR_COST = {"clockworks/tiktok-scraper": 0.005, "clockworks/tiktok-comments-scraper": 0.001, "trudax/reddit-scraper-lite": 0.0034, "khadinakbar/x-tweet-scraper": 0.002,
              "harvestapi/linkedin-company-posts": 0.002}                     # per item, from the actor pages listed above; any other actor is priced at the 0.005 assumption and says so
# FOLLOW-UP 75: prices that change on a DATE (Apify's email, effective 2026-12-23): the X tweet scraper's tweet price falls from 2.00 to 1.50 per 1,000 (Free and Bronze; the highest listed tier is used because the plan is not known here) and its start fee rises from 0.00005 to 0.0012 a RUN, so an empty run costs more.
PRICE_CHANGES = {"khadinakbar/x-tweet-scraper": [("2026-12-23", 0.0015)]}                # (first day, dollars per item)
START_FEE = {"khadinakbar/x-tweet-scraper": [("0000-00-00", 0.00005), ("2026-12-23", 0.0012)]}                # (first day, dollars per run)


def _dated(table, actor, day, default):
    value = default
    for first, v in sorted(table.get(str(actor), [])):
        if str(day) >= first:
            value = v
    return value


def item_price(actor, day=None):
    """Dollars per item for this actor on this day (the listed price, changed on its date); 0.005 for an actor with no listed price."""
    day = day or __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
    return _dated(PRICE_CHANGES, actor, day, ACTOR_COST.get(str(actor), 0.005))


def start_fee(actor, day=None):
    """Dollars an actor charges to START a run (0 for an actor with none listed), by day: an empty run still costs this."""
    day = day or __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
    return _dated(START_FEE, actor, day, 0.0)


LEDGER = []


def record_call(actor, items, max_cost_usd=None, day=None):
    """One Apify call: its actor, the items it returned and the ceiling it was given (Apify itself stops a call at that ceiling). The estimate is items x the price of that day plus the actor's start fee."""
    price = item_price(actor, day)
    fee = start_fee(actor, day)
    LEDGER.append({"actor": str(actor), "items": int(items or 0), "estimate_usd": round(int(items or 0) * price + fee, 6), "ceiling_usd": max_cost_usd, "priced": str(actor) in ACTOR_COST, "start_fee_usd": fee})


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
    out.append("apify spend this run: this is an ESTIMATE and a FLOOR: it counts items x the listed price (plus the start fee of an actor that lists one: the X tweet scraper); compute units and other actors' start fees are not in it, so the real bill can be higher (the Apify console is the truth; the ledger ran about 4 to 5 cents a call under it on measured runs). Do not read it as a ceiling")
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
