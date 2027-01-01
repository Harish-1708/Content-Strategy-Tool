"""FOLLOW-UP 56 (owner rule 2026-12-18): cookie and free routes first, Apify only on classified trouble. One planner for every platform, feature and method (the old primary AND the AI secondary).
Pure functions: nothing here fetches or spends. A caller asks `apify_allowed()` before any Apify call (the answer carries the reason code that is printed with the call),
and reports each outcome to a `Breaker` so a walled session is not hammered. Brand-agnostic: nothing in here names a brand, platform or query."""
import random

LADDER = ("bank", "official", "cookie", "alternate_cookie", "browser", "apify", "scrapecreators")        # the order every target is tried in; the first route that gives the required fields ends the walk
HEALTHY, DEGRADED, WALL, EXPIRED, RESTING, UNKNOWN = "HEALTHY", "DEGRADED", "WALL", "EXPIRED", "RESTING", "UNKNOWN"

# the ONLY reasons Apify may be called for; anything else (routine parallel, quality curiosity, AI convenience) is refused
TRIGGERS = ("COOKIE_EXPIRED", "LOGIN_WALL", "CHALLENGE", "RATE_LIMITED_AFTER_BACKOFF", "EMPTY_UNREADABLE", "ACCOUNT_RESTING", "NO_SESSION", "FIELD_MISSING", "TIME_BUDGET", "ROUTE_FAILED")          # ROUTE_FAILED: the lane's own browser/cookie route failed and the lane did not say how (a weaker label than the nine named ones; a lane should replace it with the exact one)


def classify(status=None, text="", rows=None, retries_done=0, max_retries=3, session=None):
    """The trouble a route ended in, or None when it is not trouble. 429 waits (backoff) and only becomes RATE_LIMITED_AFTER_BACKOFF once the retries are spent."""
    body = (text or "").lower()
    if session in (EXPIRED,):
        return "COOKIE_EXPIRED"
    if session == RESTING:
        return "ACCOUNT_RESTING"
    if session == UNKNOWN and status is None and rows is None and not text:
        return "NO_SESSION"
    if status == 429:
        return "RATE_LIMITED_AFTER_BACKOFF" if retries_done >= max_retries else None
    if status in (401,) or any(w in body for w in ("log in to continue", "login required", "sign in to continue", "login wall")):
        return "LOGIN_WALL"
    if status == 403 or any(w in body for w in ("captcha", "challenge", "verify you are human", "checkpoint")):
        return "CHALLENGE"
    if rows is not None and len(rows) == 0:
        return "EMPTY_UNREADABLE"
    return None


def backoff_seconds(attempt, retry_after=None, base=2.0, cap=120.0, rng=random.random):
    """Retry-After is honoured; otherwise exponential with jitter, capped. Attempt starts at 1."""
    if retry_after is not None:
        return float(min(cap, max(0.0, float(retry_after))))
    return min(cap, base * (2 ** (max(1, attempt) - 1))) * (0.5 + rng() / 2)


def apify_allowed(trigger, targets_after_dedupe, route_enabled=True):
    """(allowed, line). Apify needs a classified reason AND at least one target that is still unknown after the duplicate check; the line is printed with the call."""
    if trigger not in TRIGGERS:
        return False, f"route ladder: Apify NOT used: no classified trouble ({trigger or 'none'}); the cookie, free and browser routes answer first"
    if not route_enabled:
        return False, f"route ladder: Apify NOT used: switched off for this route ({trigger})"
    n = len(targets_after_dedupe or [])
    if n == 0:
        return False, f"route ladder: Apify NOT used: every target was already known after the duplicate check ({trigger}); nothing to fetch, nothing to spend"
    return True, f"route ladder: Apify used for {trigger}: {n} target(s) after the duplicate check"


class Breaker:
    """Per (site, session) circuit breaker for one run: after `limit` walls/challenges the session is stopped for the rest of the run (never hammered); the cooldown can be persisted by the caller."""
    def __init__(self, limit=2):
        self.limit, self.hits, self.open = limit, {}, set()

    def record(self, site, session, trouble):
        key = (site, session)
        if trouble in ("LOGIN_WALL", "CHALLENGE", "COOKIE_EXPIRED"):
            self.hits[key] = self.hits.get(key, 0) + 1
            if self.hits[key] >= self.limit:
                self.open.add(key)
        return key in self.open

    def allowed(self, site, session):
        return (site, session) not in self.open


def reconcile(asked, fetched, skipped_dup, blocked, failed, kept, rejected, dup):
    """The two identities every route table must satisfy; returns a list of problems (empty when the counts reconcile)."""
    problems = []
    if asked != fetched + skipped_dup + blocked + failed:
        problems.append(f"asked {asked} != fetched {fetched} + skipped_dup {skipped_dup} + blocked {blocked} + failed {failed}")
    if fetched != kept + rejected + dup:
        problems.append(f"fetched {fetched} != kept {kept} + rejected {rejected} + dup {dup}")
    return problems


def intake_line(way, read, taken, kept):
    """FOLLOW-UP 59 (identity 2 live): after Collect's intake, what the paid reads of one method became. `read` = Apify items read for it, `taken` = new items it put in the Idea Bank, `kept` = taken
    and scored high enough. rejected = taken - kept; dup (read, not new: already known or a repeat) = read - taken. Free routes can add items without a paid read, so taken may exceed read: then the
    surplus is said, not hidden. Returns (line, problems); the problems come from reconcile() identity 2 on the counts that are comparable (the paid part)."""
    paid_taken = min(taken, read)
    rejected = max(0, paid_taken - min(kept, paid_taken))
    kept_paid = min(kept, paid_taken)
    dup = max(0, read - paid_taken)
    problems = reconcile(read, read, 0, 0, 0, kept_paid, rejected, dup)
    free = max(0, taken - read)
    line = (f"  {way} intake reconcile: {read} paid item(s) read = {kept_paid} kept + {rejected} rejected + {dup} already known or repeated" + (f"; {free} more item(s) came from the free routes with no paid read" if free else "")
            + ("; BOTH IDENTITIES HOLD (identity 1 is the 'route reconcile' line of the Collect log)" if not problems else "; DO NOT RECONCILE: " + "; ".join(problems)))
    return line, problems


# ---- FOLLOW-UP 57: the ladder is called from the ONE place every Apify read passes (apify.CappedApify.run) -----------------------------------------------
# A lane declares WHY it is asking Apify (set_trigger) just before the call. Three kinds of answer are recorded and printed in the route table of the run's summary:
#   a classified trouble (TRIGGERS)                      -> allowed
#   an owner-chosen mode (OWNER_MODES: a person asked for it)  -> allowed, labelled
#   a declared reason that is neither                    -> REFUSED (the read is not made, the next route answers)
#   nothing declared (a lane not yet classified)         -> allowed, counted as UNCLASSIFIED and listed so it can be classified from live evidence (owner switch require_trigger refuses them too)
OWNER_MODES = ("OWNER_BACKEND", "OWNER_COMPARE", "ACCEPTANCE_PROBE", "NO_FREE_ROUTE", "OWNER_SPLIT")          # ANSWERS L (1 Jan 2027): OWNER_SPLIT = the owner's rule "Apify alongside the cookie": Instagram hashtags and discovery are read through Apify in the same run as the saved-login read of named profiles
CALLS = []
_CTX = {"trigger": None, "persist": False, "tried": [], "needs": None}
_REQUIRE = {"on": True}                      # FOLLOW-UP 58 (strict order): ON by default: an Apify read whose lane declares no reason is REFUSED, never silently allowed
BREAKER = None                                # one per run (reset_run): a walled actor is not hammered
KNOWN = set()                                 # canonical addresses the Idea Bank already holds: a read for one of them is skipped before any spend
SKIPPED = []                                  # (actor, address): targets skipped before spend, for the route table


def reset_run():
    global BREAKER
    del CALLS[:]
    del SKIPPED[:]
    KNOWN.clear()
    del QSKIPPED[:]
    del QDIRTY[:]                                  # a new run starts with nothing to persist
    # FOLLOW-UP 72 item 8: PROV is NOT cleared here: the item -> actor map belongs to the stored data (it is persisted and loaded by the later steps, which are other processes); a run's start must not erase what the reads of the same process just noted
    BREAKER = Breaker()
    _CTX["trigger"] = None
    _CTX["persist"] = False
    _CTX["needs"] = None                                                                       # FOLLOW-UP 76 item 6: a new run starts with no claim of the one before
    _CTX["tried"] = []
    from . import apify_gateway as _GWr
    _GWr.set_brand("")
    _GWr.reset_run()                                                                          # FOLLOW-UP 73 item 9: a production run starts with no gateway decisions of an earlier call in the same process (reset_run existed but nothing in production called it)


def note_route(name):
    """FOLLOW-UP 71 item 6: a route that was REALLY tried before Apify (cache, free, cookie, alternate, browser) is noted by the code that tried it; the Apify read that follows carries the list, and the route table prints it with the final route. Nothing is noted that was not tried."""
    if name and name not in _CTX["tried"]:
        _CTX["tried"].append(name)


def set_trigger(code, persist=False, needs=None):
    """FOLLOW-UP 58 (sticky-trigger fix): a reason belongs to ONE read unless the lane makes many reads in a loop (persist=True) and then ends the lane with end_lane(). After the read the reason is cleared,
    so the next lane can never inherit it: a lane that declares nothing is counted UNCLASSIFIED (and refused while require_trigger is on)."""
    _CTX["trigger"] = code
    _CTX["persist"] = bool(persist)
    _CTX["needs"] = needs                                                                    # FOLLOW-UP 73 item 6: a cheaper route this reason CLAIMS was tried ("cookie"): judge_call refuses the Apify read when that route was never noted as tried


def end_lane():
    _CTX["trigger"] = None
    _CTX["persist"] = False
    _CTX["needs"] = None
    _CTX["tried"] = []


def start_read():
    """FOLLOW-UP 73 item 6: a lane that makes many reads under one persistent reason starts each read with NO routes tried; the cookie ask of the TikTok read is never shown on the Reddit read that follows."""
    _CTX["tried"] = []
    _CTX["needs"] = None


def require_trigger(on=True):
    _REQUIRE["on"] = bool(on)


def judge_call(feature, actor, asked):
    """(allowed, line). Called before an Apify read; records the decision either way."""
    trigger = _CTX["trigger"]
    need = _CTX.get("needs")
    missing = [n for n in ((need,) if isinstance(need, str) else tuple(need or ())) if n and n not in _CTX["tried"]]          # FOLLOW-UP 74 item 6: ANY cheaper route a reason claims (cookie, archive, free search, browser), one or several, must have been recorded for THIS read
    if missing and trigger in TRIGGERS:
        need = " and ".join(missing)
        ok, line = False, f"route ladder: Apify NOT used by {feature} ({actor}): the reason '{trigger}' claims the {need} route was tried first, but no {need} read was recorded for this read: the cheaper route is asked before Apify"
    elif trigger in TRIGGERS:
        ok, line = True, f"route ladder: Apify used by {feature} ({actor}) for {trigger}"
    elif trigger in OWNER_MODES:
        ok, line = True, f"route ladder: Apify used by {feature} ({actor}) as an owner choice or a platform with no free route ({trigger})"
    elif trigger is None:
        ok = not _REQUIRE["on"]
        line = f"route ladder: Apify {'used' if ok else 'NOT used'} by {feature} ({actor}): the lane declared no reason (UNCLASSIFIED)"
    else:
        ok, line = False, f"route ladder: Apify NOT used by {feature} ({actor}): '{trigger}' is not a classified trouble; the cookie, free and browser routes answer"
    CALLS.append({"feature": feature, "actor": actor, "asked": int(asked), "trigger": trigger or "UNCLASSIFIED", "allowed": ok, "got": 0, "failed": 0, "skipped": 0, "outcome": "", "tried": list(_CTX["tried"]), "final": "apify" if ok else "refused (the next route answers)"})
    if ok:                                                                             # FOLLOW-UP 75 item 6 + 76: what an ANSWERED read CLAIMED and tried belongs to that read, in every lane; a REFUSED read keeps its claim, so an immediate retry cannot slip past the cheaper-first rule
        _CTX["needs"] = None
        _CTX["tried"] = []
    if not _CTX["persist"]:
        _CTX["trigger"] = None                                                         # one reason, one read                                                             # FOLLOW-UP 72 item 6: and the routes tried belong to THIS read only; the next read starts with none (a cookie ask for one brand was shown on every later read)
    return ok, line


def note_real_usd(usd):
    """FOLLOW-UP 72 item 8: the cost Apify itself reported for the read just made (None when the run record did not carry one)."""
    if CALLS and usd is not None:
        CALLS[-1]["real_usd"] = float(usd)


def note_partial_usd(usd):
    """FOLLOW-UP 76 item 8: the part of a FAILED read's cost that Apify did report (the real cost is at least this)."""
    if CALLS and usd is not None:
        CALLS[-1]["partial_usd"] = float(usd)


def row_cost(c, day):
    """FOLLOW-UP 76 item 8: (usd, is_real, kind) of one call for the saved ledger. Real when Apify reported it; a FAILED read keeps the part that was reported (kind 'at least') or, with none, the start fee only (kind 'start fee only'): never a silent 0. Otherwise items x the DATED listed price plus the DATED start fee for a read that really started (FOLLOW-UP 76: the saved row used the old price and no fee)."""
    from . import apify_budget as AB
    actor = str(c["actor"])
    if c.get("real_usd") is not None:
        return round(float(c["real_usd"]), 4), True, ""
    fee = AB.start_fee(actor, day) if (c.get("allowed") and not c.get("qskip") and not (int(c.get("skipped", 0)) and not c.get("got") and not c.get("failed"))) else 0.0
    if c.get("partial_usd") is not None:
        return round(max(float(c["partial_usd"]), 0.0), 6), False, "at least"
    if c.get("failed") and not c.get("got"):
        return round(fee, 6), False, "start fee only"
    return round(int(c["got"]) * AB.item_price(actor, day) + fee, 6), False, ""


def note_cost_basis(text):
    """FOLLOW-UP 74 item 8: WHY the last read was priced by estimate (a synchronous read has no run record), kept with the call and written to the run table."""
    if CALLS:
        CALLS[-1]["cost_basis"] = str(text)


def note_result(got):
    if CALLS:
        CALLS[-1]["got"] = int(got)


PROV = {}                                                                         # canonical address / id -> the Apify actor that returned it (FOLLOW-UP 71 item 8: item-level provenance)
_PROV_KEYS = ("url", "webVideoUrl", "postUrl", "permalink", "inputUrl", "videoUrl", "link")
_PROV_IDS = ("id", "shortCode", "postId", "adArchiveID", "ad_archive_id")


def _prov_keys(row):
    if not isinstance(row, dict):
        return []
    keys = []
    for k in _PROV_KEYS:
        v = row.get(k)
        if isinstance(v, str) and v.startswith("http"):
            keys.append("u:" + _addr(v))
    for k in _PROV_IDS:
        v = row.get(k)
        if v not in (None, "") and not isinstance(v, (dict, list)):
            keys.append("i:" + str(v))
    return keys


def note_items(actor, got):
    """Called after every allowed Apify read: remembers which actor returned which item (by address and by id), so the item saved from it carries its source actor and the per-actor yield is MEASURED, not apportioned."""
    for row in got or []:
        for k in _prov_keys(row):
            PROV[k] = str(actor)


def actor_for(row, data_dir=""):
    """The actor that returned this row (a normalised row or a raw one), from this process or from the persisted provenance file; "" when it is not known."""
    for k in _prov_keys(row) + (["u:" + _addr(row.get("url"))] if isinstance(row, dict) and isinstance(row.get("url"), str) else []):
        if k in PROV:
            return PROV[k]
    sid = str((row or {}).get("source_item_id") or "") if isinstance(row, dict) else ""
    for cand in ((sid, sid.split(":", 1)[1]) if ":" in sid else (sid,)):
        if cand and ("i:" + cand) in PROV:
            return PROV["i:" + cand]
    return ""


# ---- FOLLOW-UP 58: the ladder is WALKED live (the pieces below are called from apify.py on every read; nothing here is test-only) ---------------------------------------------------------
URL_KEYS = ("directUrls", "postURLs", "postUrls", "videoUrls", "urls", "startUrls")          # payload keys that name specific pages to read (a target already in the bank is skipped before any spend)


def _addr(u):
    """The bank's own canonical address (dupgate.canonical_url), so a page is 'known' exactly when the Idea Bank's duplicate gate would call it the same address."""
    if isinstance(u, dict):
        u = u.get("url") or ""
    from .dupgate import canonical_url
    return canonical_url(u)


def set_known(addresses):
    """The Idea Bank's canonical addresses for this run (Collect loads them once): read targets already known are skipped before any Apify spend."""
    KNOWN.clear()
    KNOWN.update(a for a in (_addr(x) for x in (addresses or ())) if a)
    return len(KNOWN)


def prefetch(actor, payload, asked, enabled=True):
    """(payload, asked, skipped, line). Called BEFORE an Apify read, after judge_call: drops every target the bank already holds (no fetch, no spend); when every target is known the read is refused
    with the apify_allowed() line. Reads that name no specific page (a search, a hashtag) pass unchanged: there is nothing to know before the fetch."""
    if not enabled or not KNOWN or not isinstance(payload, dict):
        return payload, asked, 0, ""
    out, skipped, total = dict(payload), [], 0
    for key in URL_KEYS:
        lst = payload.get(key)
        if isinstance(lst, list) and lst:
            keep = []
            for u in lst:
                total += 1
                if _addr(u) in KNOWN:
                    skipped.append(_addr(u))
                else:
                    keep.append(u)
            out[key] = keep
    if not skipped:
        return payload, asked, 0, ""
    kept = total - len(skipped)
    for a in skipped:
        SKIPPED.append((actor, a))
    if CALLS:
        CALLS[-1]["skipped"] = len(skipped)
    _ok, line = apify_allowed("ROUTE_FAILED", ["x"] * kept)
    if kept <= 0:
        return None, 0, len(skipped), line
    per = max(1, int(asked) // max(1, total))
    return out, max(1, min(int(asked), per * kept)), len(skipped), f"route ladder: {len(skipped)} of {total} target(s) already in the Idea Bank: skipped before any spend"


# ---- FOLLOW-UP 60 item 1: the QUERY MEMORY: a search or hashtag read names no page, so it cannot be skipped by address. What can be known before paying is how the SAME query did last time. -------------------
QMEM = {}                                    # query key -> {"at": iso, "read": n, "new": n_not_known}; loaded once per run by load_query_memory, saved by persist_query_memory
QSKIPPED = []                                # (actor, query key, hours since, new found): searches skipped before spend, for the route table
QDIRTY = []


def _qkey(actor, payload):
    """A stable key for one search/hashtag read: the actor plus the payload without its size limits. None for a read that names specific pages (those are skipped by address in prefetch)."""
    import json
    if not isinstance(payload, dict) or any(isinstance(payload.get(k), list) and payload.get(k) for k in URL_KEYS):
        return None
    body = {k: v for k, v in payload.items() if not str(k).lower().startswith(("max", "limit", "result", "proxy", "download", "add"))}
    return actor + "|" + json.dumps(body, sort_keys=True, default=str)[:400] if body else None


def load_query_memory(data_dir="data"):
    import json
    from pathlib import Path
    QMEM.clear()
    try:
        QMEM.update(json.loads((Path(data_dir) / "_shared" / "query_memory.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return len(QMEM)


def persist_query_memory(data_dir="data"):
    """Writes the query memory (only when this run changed it). Entries older than 60 days are dropped so the file stays small. Called from cli.main's finally, next to persist()."""
    import json
    from pathlib import Path
    if not QDIRTY:
        return 0
    path = Path(data_dir) / "_shared" / "query_memory.json"
    cut = (__import__("datetime").datetime.now(__import__("datetime").timezone.utc) - __import__("datetime").timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    keep = {k: v for k, v in QMEM.items() if str(v.get("at", "")) >= cut}
    try:
        from .store import _write_text
        _write_text(path, json.dumps(keep, indent=1, sort_keys=True))                         # AUDIT-FIX L13: atomic (temporary file, then moved into place)
    except OSError:
        return 0
    return len(keep)


def _hours_since(iso, now_iso):
    import datetime as dt
    try:
        a = dt.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
        b = dt.datetime.strptime(now_iso, "%Y-%m-%dT%H:%M:%SZ")
        return (b - a).total_seconds() / 3600.0
    except (TypeError, ValueError):
        return None


def empty_start_skip(actor, now_iso, *, data_dir=None, hours=12.0, fee_floor=0.001, calls=None):
    """FOLLOW-UP 75 (the X tweet scraper's start fee rose 24 times on 2026-12-23): (skip, line) for an actor whose START fee is at least `fee_floor` dollars TODAY and whose last run (this run, or the saved route table) read NOTHING within `hours`: another start would most likely pay the fee for nothing.
    An actor with a cheap start, or whose last run read something, or with no history, is never skipped. A skip is SAID and is never a route failure."""
    from . import apify_budget as AB
    fee = AB.start_fee(actor, str(now_iso)[:10])
    if fee < fee_floor:
        return False, ""
    from pathlib import Path
    rows = [dict(c) for c in (CALLS if calls is None else calls) if c.get("actor") == actor and c.get("allowed") and "got" in c]
    try:
        import json as _json
        from . import yield_ledger as _YL
        base = Path(data_dir) if data_dir else Path(_YL._BOUND["dir"] or "data")
        saved = _json.loads((base / "_shared" / "apify_runs.json").read_text(encoding="utf-8"))
        rows = [r for r in saved if isinstance(r, dict) and r.get("actor") == actor and r.get("allowed") and r.get("at")] + [dict(r, at=now_iso, read=r.get("got")) for r in rows]
    except (OSError, ValueError, ImportError):
        rows = [dict(r, at=now_iso, read=r.get("got")) for r in rows]
    if not rows:
        return False, ""
    last = rows[-1]
    read = last.get("read", last.get("got"))
    hrs = _hours_since(last.get("at", ""), now_iso)
    if read is None or int(read or 0) > 0 or hrs is None or hrs >= float(hours):
        return False, ""
    return True, f"route ladder: the last run of {actor} read nothing {hrs:.1f} h ago and a start now costs {fee:.4f} dollars before a single item (the fee rose on 2026-12-23): not started again yet (NOT TESTED / skipped, not a route failure); it is asked again after {hours:g} hours or when something else changed"


def query_skip(actor, payload, cooldown_hours, now_iso):
    """(skip, line): a search/hashtag read whose LAST read (within `cooldown_hours`) found nothing new for the bank is not paid for again yet: the same query, asked again soon, returns the same posts.
    A query never read before, one that found something new last time, or one older than the cooldown is read as usual. cooldown_hours 0 switches it off (apify_gateway.yaml query_cooldown_hours)."""
    key = _qkey(actor, payload)
    if not key or not cooldown_hours or not QMEM:
        return False, ""
    last = QMEM.get(key)
    if not last:
        return False, ""
    hrs = _hours_since(last.get("at", ""), now_iso)
    if hrs is None or hrs >= float(cooldown_hours) or int(last.get("new", 1)) > 0:
        return False, ""
    QSKIPPED.append((actor, key, round(hrs, 1), int(last.get("new", 0))))
    return True, f"route ladder: the same search for {actor} was read {hrs:.1f} h ago and found {last.get('new', 0)} new post(s) of {last.get('read', 0)}: skipped before any spend (it is asked again after {cooldown_hours} h; apify_gateway.yaml query_cooldown_hours)"


def query_note(actor, payload, got, now_iso):
    """After a search/hashtag read: remember when it was read, how many posts came back and how many of them the Idea Bank did NOT already hold."""
    key = _qkey(actor, payload)
    if not key or got is None:
        return
    rows = list(got or [])
    new = 0
    for r in rows:
        u = r.get("url") or r.get("postUrl") or r.get("webVideoUrl") or r.get("inputUrl") if isinstance(r, dict) else None
        if not u or _addr(u) not in KNOWN:
            new += 1
    QMEM[key] = {"at": now_iso, "read": len(rows), "new": new}
    QDIRTY.append(key)


SITES = ("tiktok", "instagram", "facebook", "reddit", "youtube", "twitter", "linkedin", "pinterest", "google")


def site_of(actor):
    """FOLLOW-UP 70 item 6: the breaker is scoped by SITE (the platform the actor reads), not by actor name, so a wall on one TikTok actor also stops the other TikTok actors this run while Instagram or Reddit keep going. An actor naming no known site is its own site."""
    low = str(actor).lower()
    for name in SITES:
        if name in low:
            return name
    return low


def session_of():
    """The session scope: the brand (feature) the read is made for, so one brand's expired session does not stop another brand's reads."""
    from . import apify_gateway as _GW
    return "apify:" + str(_GW.active() or "unassigned") + ":" + str(_GW.active_brand() or "all-brands")


def gate(actor):
    """(allowed, line): the circuit breaker. An actor that hit walls/challenges twice this run is not asked again (never hammered)."""
    if BREAKER is not None and not BREAKER.allowed(site_of(actor), session_of()):
        return False, f"route ladder: Apify NOT used for {actor}: the circuit breaker is open for {site_of(actor)} / {session_of()} (two walls or challenges already this run)"
    return True, ""


def after(exc=None, got=None):
    """Called after every Apify read: classify the outcome (a wall/challenge/empty read), tell the breaker, and record it for the route table and the count reconciliation."""
    if not CALLS:
        return None
    c = CALLS[-1]
    status = None
    text = str(exc) if exc is not None else ""
    for code in (401, 403, 429):
        if f"{code}" in text:
            status = code
    trouble = classify(status=status, text=text, rows=None if exc is not None else list(got or []), retries_done=99)
    if exc is not None:
        c["failed"] = 1
    c["outcome"] = trouble or ("ok" if got else "")
    if BREAKER is not None and trouble:
        BREAKER.record(site_of(c["actor"]), session_of(), trouble)
    return trouble


def _qskip_lines():
    """The per-lane count of searches skipped before spend by the query memory (printed under the route table)."""
    if not QSKIPPED:
        return ["route ladder: 0 search(es) skipped before spend by the query memory this run"]
    lanes = {}
    for actor, _k, _h, _n in QSKIPPED:
        lanes[actor] = lanes.get(actor, 0) + 1
    return [f"route ladder: {len(QSKIPPED)} search(es) skipped before spend by the query memory (same query, nothing new last time): " + ", ".join(f"{a} x{n}" for a, n in sorted(lanes.items()))]


def _order_line():
    """FOLLOW-UP 61 item 5: the order rule, proven in every summary: cookie, free and browser routes first, Apify only for a classified trouble; the counts say how it went."""
    trouble = sum(1 for c in CALLS if c["allowed"] and c["trigger"] in TRIGGERS)
    owner = sum(1 for c in CALLS if c["allowed"] and c["trigger"] in OWNER_MODES)
    refused = sum(1 for c in CALLS if not c["allowed"])
    unclass = sum(1 for c in CALLS if c["trigger"] == "UNCLASSIFIED")
    return (f"route order: cookie, free and browser routes first, Apify only on a classified trouble ({'ENFORCED' if _REQUIRE['on'] else 'NOT enforced: require_trigger is off'}): "
            f"{len(CALLS)} Apify read(s) this run = {trouble} after a classified trouble + {owner} you asked for + {refused} refused + {unclass} unclassified")


def table_lines():
    """The route table for the summary: one row per (feature, actor, reason) with calls, items asked and read, then the count of reads with no declared reason."""
    if not CALLS:
        return ["route table: no Apify read was made this run (the cookie, free and browser routes answered)", _order_line()] + _qskip_lines()
    rows = {}
    for c in CALLS:
        k = (c["feature"], c["actor"], c["trigger"], c["allowed"], ">".join(c.get("tried") or []) or "none declared", c.get("final", "apify"))
        r = rows.setdefault(k, [0, 0, 0])
        r[0] += 1
        r[1] += c["asked"]
        r[2] += c["got"]
    lines = ["route table (Apify reads this run: feature | actor | reason | routes tried before | final route | calls | asked | read):"]
    for (feature, actor, trigger, allowed, tried, final), (n, asked, got) in sorted(rows.items()):
        lines.append(f"  {feature} | {actor} | {trigger}{'' if allowed else ' (REFUSED)'} | tried: {tried} | final: {final} | {n} | {asked} | {got}")
    asked = sum(c["asked"] for c in CALLS)
    fetched = sum(c["got"] for c in CALLS if c["allowed"] and not c["failed"])
    skipped = sum(c.get("skipped", 0) for c in CALLS)
    blocked = sum(c["asked"] for c in CALLS if not c["allowed"])
    failed = sum(c["asked"] for c in CALLS if c["allowed"] and c["failed"])
    short = max(0, asked - blocked - failed - fetched)                                      # items asked but not returned by an allowed read (an actor may return fewer than the ceiling)
    lines.append(f"route reconcile: asked {asked} = read {fetched} + returned-fewer {short} + refused {blocked} + failed {failed}; {skipped} target(s) skipped before spend (already in the bank); " + ("walls: " + ", ".join(sorted({f"{c['actor']}:{c['outcome']}" for c in CALLS if c.get("outcome") not in ("", "ok")})) if any(c.get("outcome") not in ("", "ok") for c in CALLS) else "no wall or challenge seen"))
    un = sum(1 for c in CALLS if c["trigger"] == "UNCLASSIFIED")
    if un:
        lines.append(f"route table: {un} Apify read(s) came from a lane that declares no reason yet (UNCLASSIFIED): classify each from the route table of a live run")
    lines.append(_order_line())
    return lines + _qskip_lines()


def persist(data_dir="data", at=""):
    """FOLLOW-UP 58: the run's Apify reads (feature, actor, reason, asked, read, estimated dollars) are appended to data/_shared/apify_runs.json, so the NEXT workflow step (Collect result by method) and the yield
    ledger can print cost per kept idea per method. Called from cli.main's finally; a run with no Apify read writes nothing."""
    import json
    from pathlib import Path
    if not CALLS:
        return 0
    path = Path(data_dir) / "_shared" / "apify_runs.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    for c in CALLS:
        old.append({"at": at, "feature": c["feature"], "actor": c["actor"], "reason": c["trigger"], "allowed": c["allowed"], "asked": c["asked"], "read": c["got"], "skipped": int(c.get("skipped", 0)), "qskip": bool(c.get("qskip")), "arm": __import__("contentintel.ab_prefetch", fromlist=["arm"]).arm(), "usd": row_cost(c, str(at)[:10])[0], "usd_real": c.get("real_usd") is not None, "usd_kind": row_cost(c, str(at)[:10])[2], "failed": int(c.get("failed") or 0), "cost_basis": str(c.get("cost_basis") or ""), "platform": __import__("contentintel.apify_platforms", fromlist=["platform_of"]).platform_of(c["actor"], c["feature"])})          # ANSWERS L: the platform each read is charged to (the owner's per-platform caps)
    del old[:-2000]
    try:
        from .store import _write_text
        _write_text(path, json.dumps(old, indent=1))                                           # AUDIT-FIX L13: atomic (temporary file, then moved into place)
    except OSError:
        return 0
    try:                                                                                          # FOLLOW-UP 71 item 8: the item -> actor map is kept for the later steps (Collect result by method runs in another process); newest 20000 entries
        ppath = Path(data_dir) / "_shared" / "apify_provenance.json"
        try:
            prov = json.loads(ppath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prov = {}
        prov = prov if isinstance(prov, dict) else {}
        prov.update(PROV)
        if len(prov) > 20000:
            prov = dict(list(prov.items())[-20000:])
        from .store import _write_text as _wt
        _wt(ppath, json.dumps(prov))                                                           # AUDIT-FIX L13: atomic (temporary file, then moved into place)
    except OSError:
        pass
    return len(CALLS)


def load_provenance(data_dir):
    """Merges the persisted item -> actor map into this process (the Collect result step runs apart from the reads)."""
    import json
    from pathlib import Path
    try:
        got = json.loads((Path(data_dir) / "_shared" / "apify_provenance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if isinstance(got, dict):
        for k, v in got.items():
            PROV.setdefault(str(k), str(v))
        return len(got)
    return 0


def calls_since(data_dir, since):
    import json
    from pathlib import Path
    try:
        rows = json.loads((Path(data_dir) / "_shared" / "apify_runs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if str(r.get("at") or "") >= since]


def voice_reddit_trigger(status, lane):
    """Why Voice asks Apify for Reddit: the free search's own failure, or the owner's compare mode."""
    if lane == "always":
        return "OWNER_COMPARE"
    state = str((status or {}).get("reddit") or "")
    return {"rate-limited": "RATE_LIMITED_AFTER_BACKOFF", "auth-failed": "LOGIN_WALL", "bot-check": "CHALLENGE", "payment-required": "NO_SESSION"}.get(state, "EMPTY_UNREADABLE" if state else None)
