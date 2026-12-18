"""FOLLOW-UP 56 (owner rule 2026-12-18): cookie and free routes first, Apify only on classified trouble. One planner for every platform, feature and method (the old primary AND the AI secondary).
Pure functions: nothing here fetches or spends. A caller asks `plan()` for the order of routes, asks `apify_allowed()` before any Apify call (the answer carries the reason code that is printed with the call),
and reports each outcome to a `Breaker` so a walled session is not hammered. Brand-agnostic: nothing in here names a brand, platform or query."""
import random

LADDER = ("bank", "official", "cookie", "alternate_cookie", "browser", "apify", "scrapecreators")        # the order every target is tried in; the first route that gives the required fields ends the walk
HEALTHY, DEGRADED, WALL, EXPIRED, RESTING, UNKNOWN = "HEALTHY", "DEGRADED", "WALL", "EXPIRED", "RESTING", "UNKNOWN"

# the ONLY reasons Apify may be called for; anything else (routine parallel, quality curiosity, AI convenience) is refused
TRIGGERS = ("COOKIE_EXPIRED", "LOGIN_WALL", "CHALLENGE", "RATE_LIMITED_AFTER_BACKOFF", "EMPTY_UNREADABLE", "ACCOUNT_RESTING", "NO_SESSION", "FIELD_MISSING", "TIME_BUDGET")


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


def plan(targets, known_ids, session_state=None, apify_trigger=None):
    """For each target (dict with 'id' and optional 'url'): skip the known ones (bank or already seen this run: no fetch, no spend), order the rest by the ladder.
    Returns ({'skip': [...], 'fetch': [{target, routes}]}, line). A session that is a WALL, EXPIRED or RESTING drops the cookie rungs; Apify stays last and only with a trigger."""
    state = session_state or UNKNOWN
    skip, fetch = [], []
    seen = set(known_ids or ())
    for t in targets:
        key = t.get("id") or t.get("url")
        if key in seen:
            skip.append(t)
            continue
        seen.add(key)
        routes = [r for r in LADDER if r != "bank"]
        if state in (WALL, EXPIRED, RESTING):
            routes = [r for r in routes if r not in ("cookie", "alternate_cookie")]
        if apify_trigger not in TRIGGERS:
            routes = [r for r in routes if r != "apify"]
        fetch.append({"target": t, "routes": routes})
    return {"skip": skip, "fetch": fetch}, f"route ladder: {len(targets)} target(s): {len(skip)} already known (no fetch, no spend), {len(fetch)} to fetch; session {state}; Apify {'allowed for ' + apify_trigger if apify_trigger in TRIGGERS else 'not allowed (no trouble)'}"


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
