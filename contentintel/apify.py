"""Apify: ready-made scrapers run on Apify's servers. An optional extra, off unless switched on in
research.yaml (collectors.apify.mode). Needs APIFY_TOKEN.

Two ways to run an actor, and the switch between them is the size of the ask:

* sync -- POST /v2/acts/{actor}/run-sync-get-dataset-items -- waits for the items in one call.
  Only for SMALL asks (max_items at most SYNC_MAX_ITEMS, 10): Apify enforces a hard 300-second
  ceiling on sync calls, and a big ask can outrun it. A small ask that answers in time is one
  HTTP call and nothing else changes for it.
* async -- POST /v2/acts/{actor}/runs returns a run ID at once (no 300-second cap); the run is
  then polled (GET /v2/actor-runs/{runId} every poll_interval seconds, at most max_wait) until
  SUCCEEDED/FAILED/TIMED-OUT, and the items are fetched from its dataset
  (GET /v2/datasets/{datasetId}/items). Anything bigger than a small ask goes this way, and so
  does any call that asks for mode="async" outright. mode="sync" forces the sync endpoint.

A 408 from a sync call means "not finished yet", never "failed": the run keeps going server-side.
When the 408 answer names the run, this client polls that run and fetches its dataset instead of
starting anything again. When it names no run, it raises ApifyRunUnfinished: the run may still be
going server-side, so the same ask must NOT be started again (that would run, and charge, twice).
A 408 never drops a key in ApifyPool (it is not a refusal) and never counts as a key failure.

A payload that names several targets (hashtags, profiles, searchQueries) is split into one call
per target, each carrying its own per-target count, instead of one big call; the items are merged
in order, capped at max_items, and a call stops being made once the cap is reached. Each split
call carries the same cost ceiling (maxTotalChargeUsd): the ceiling caps one call, and what a call
actually spends is per result, so splitting does not multiply the spend -- it only multiplies the
worst case, which the ceiling still bounds per call.

The clockworks TikTok actor's own date filter does not work on hashtags (live side-by-side test:
#booktok videos up to 3 years 8 months old came back), so when a date window is asked for
(since/until), this client filters by createTimeISO itself after the call. Rows with no readable
date are kept: their age cannot be proved, so dropping them would lose data on a guess.
"""
import json
import os
import re
import time
from datetime import date, datetime, timezone

from .providers import AuthError, Provider, ProviderConfigError, ProviderError, QuotaError

SYNC_MAX_ITEMS = 10          # a sync call is only for an ask this small; anything bigger starts async and is polled
DEFAULT_POLL_INTERVAL = 5    # seconds between status reads of an async run (Apify's own guidance: 5-10)
DEFAULT_MAX_WAIT = 900       # seconds an async run (or a 408 recovery) is waited for at most: 15 minutes, then it is reported unfinished
SPLIT_KEYS = ("hashtags", "profiles", "searchQueries")     # one target per call: a payload naming several is split on these
DATE_KEYS = ("createTimeISO", "createTime", "timestamp", "posted_at")
_TERMINAL = ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT")
_QUOTA_WORDS = ("not enough credits", "run out of searches", "out of searches", "usage limit",
                "quota", "exceeds your plan", "out of credits", "plan's set")



def cut_at_word(text, limit):
    """text unchanged when it fits; else cut at the last word boundary before the limit with an ellipsis, so a long last-error line never ends mid-word."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] not in " \t,;:.)" and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,;:") + " ..."


class ApifyRunUnfinished(ProviderError):
    """The actor run did not finish and its items could not be fetched -- but it may still be going
    server-side. Never start the same ask again on this error: that would run, and charge, twice.
    Never a reason to drop the key (ApifyPool only drops a key on a refusal or a 429)."""


class _Sync408(Exception):
    """A sync call answered 408: the run did not finish in time. Carries the answer's body, which
    may name the run that is still going."""

    def __init__(self, body):
        super().__init__("sync run did not finish in time")
        self.body = body


def _parse_date(value):
    """An ISO date/datetime, a date/datetime, or epoch seconds as an aware UTC datetime, or None when
    the value cannot be read as a date."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    return None


def _item_date(item):
    """When a result row was posted, from the first date field it carries that can be read, or None."""
    if not isinstance(item, dict):
        return None
    for key in DATE_KEYS:
        parsed = _parse_date(item.get(key))
        if parsed is not None:
            return parsed
    return None


def filter_by_create_time(items, since=None, until=None):
    """The rows whose posted date falls inside [since, until] (either end may be left out). Rows with
    no readable date are kept: their age cannot be proved. `since`/`until` take an ISO date or
    datetime, a date/datetime, or epoch seconds."""
    start = _parse_date(since) if since is not None else None
    end = _parse_date(until) if until is not None else None
    if start is not None and end is not None and start > end:
        raise ValueError(f"Apify: since ({since!r}) is after until ({until!r})")
    if start is None and end is None:
        return list(items or [])
    kept = []
    for item in items or []:
        posted = _item_date(item)
        if posted is None or ((start is None or posted >= start) and (end is None or posted <= end)):
            kept.append(item)
    return kept


def _run_id_from_body(body):
    """The run ID an Apify answer names, if it names one. Apify's public docs do not pin the shape
    of a 408 answer, so every shape seen in its error answers is tried: a data/run id, an id inside
    the error, and an id inside the error's message ("run ID: <id>"). None when nothing names one."""
    if isinstance(body, dict):
        for place in (body.get("data"), (body.get("error") or {}).get("data") if isinstance(body.get("error"), dict) else None):
            if isinstance(place, dict):
                for key in ("id", "runId"):
                    if isinstance(place.get(key), str) and place[key]:
                        return place[key]
        for key in ("id", "runId"):
            if isinstance(body.get(key), str) and body[key]:
                return body[key]
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            found = re.search(r"run ID: ([A-Za-z0-9_-]+)", error["message"])
            if found:
                return found.group(1)
    return None


def _apify_section(data):
    """The apify settings of research.yaml: they sit under collectors (collectors.apify), where the Collect workflow reads them; a top-level apify key is accepted too. (Reading only the top level made the hold impossible to lift: the file was never consulted and the default answered.)"""
    data = data or {}
    return (data.get("collectors") or {}).get("apify") or data.get("apify") or {}


def reddit_lane(path="research.yaml"):
    """How the voice engine uses Apify's Reddit actor: 'always' (every ask, so its quality can be seen), 'backup' (only after the public Reddit search failed; the DEFAULT since 2026-12-18) or 'off'. research.yaml apify.reddit_lane, default 'backup'."""
    try:
        import yaml
        raw = _apify_section(yaml.safe_load(open(path, encoding="utf-8"))).get("reddit_lane", "backup")
        if raw is False:                                                                 # YAML reads an unquoted off as false
            return "off"
        value = str(raw).strip().lower()
        return value if value in ("always", "backup", "off") else "backup"
    except Exception:                                                                    # noqa: BLE001 - no readable file: the documented default
        return "backup"


REDDIT_NO_LOGIN_ACTOR = "hyperbach/apify-reddit-api"                    # F26 2.1: trudax/reddit-scraper-lite v6 (2026-11-12) refuses a search without a login cookie, so it is no longer a no-login actor; this one documents that it runs logged out, search included
REDDIT_NO_LOGIN_BACKUPS = ("aolmo/reddit-lite",)                         # tried after it, in order (searches only inside a named community)


def reddit_fallback_actor(path="research.yaml"):
    """The Apify actor asked for Reddit when the stored session token is refused (expired): one that takes a search address and no login. research.yaml apify.reddit_fallback_actor; 'off' or false switches it off (returns ''). Default trudax/reddit-scraper-lite (the full trudax/reddit-scraper answered "Invalid input" live in Voice #49).
    Not proven live: Reddit through Apify is held by the owner, so this is only ever asked when the hold is lifted."""
    try:
        import yaml
        raw = _apify_section(yaml.safe_load(open(path, encoding="utf-8"))).get("reddit_fallback_actor", REDDIT_NO_LOGIN_ACTOR)
        if raw is False or str(raw).strip().lower() in ("off", "none", ""):
            return ""
        return str(raw).strip()
    except Exception:                                                                    # noqa: BLE001
        return REDDIT_NO_LOGIN_ACTOR


TOKEN_REFUSED = ("sessiontoken", "session token", "expired", "unauthorized", "unauthorised", "401", "403", "log in", "login")


def token_refused(text):
    """True when an actor failure reads like a refused or expired Reddit login rather than a quota or outage."""
    low = str(text).lower()
    return any(k in low for k in TOKEN_REFUSED)


def _asks_for_residential_proxy(node):
    """True when any part of an actor input names the RESIDENTIAL proxy group (in apifyProxyGroups, proxyGroups or a proxy 'type'), however deeply it is nested."""
    if isinstance(node, dict):
        for key, value in node.items():
            low = str(key).lower()
            if low in ("apifyproxygroups", "proxygroups") and any("residential" in str(g).lower() for g in (value if isinstance(value, (list, tuple)) else [value])):
                return True
            if low in ("proxytype", "type") and "residential" in str(value).lower():
                return True
            if _asks_for_residential_proxy(value):
                return True
    elif isinstance(node, (list, tuple)):
        return any(_asks_for_residential_proxy(v) for v in node)
    return False


def reddit_held(path="research.yaml"):
    """True while the owner has Reddit on hold (research.yaml apify.reddit_hold, default FALSE: Reddit through Apify is ON, owner 2026-11-27). Reddit refuses Apify's datacenter addresses and its residential proxy costs about 8 dollars a GB; true puts the hold back.
    AUDIT-FIX C30: an unreadable file falls back to the documented default (not held) with a warning line; it used to fail CLOSED and hold Reddit silently."""
    try:
        import yaml
        data = yaml.safe_load(open(path, encoding="utf-8")) or {}
        return bool(_apify_section(data).get("reddit_hold", False))
    except Exception as exc:                                                             # noqa: BLE001 - no readable file: the documented default (Reddit ON), said
        print(f"::warning::apify: {path} could not be read ({exc.__class__.__name__}), so apify.reddit_hold takes its default (false: Reddit through Apify stays ON)")
        return False


class Apify(Provider):
    name = "apify"
    label = "Apify"
    env_var = "APIFY_TOKEN"
    base = "https://api.apify.com/v2"

    def _auth(self):
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def _call_sync(self, actor, payload, *, max_items, max_cost_usd, timeout):
        """One sync call, with the shared provider's retry shape (a 429 or a server error is retried;
        a refusal is not). Returns the dataset items. Raises _Sync408 on HTTP 408 instead of failing:
        the run is still going server-side and the caller decides what to do with it."""
        url = f"{self.base}/acts/{actor.replace('/', '~')}/run-sync-get-dataset-items"
        params = {"timeout": timeout, "maxItems": max_items, "maxTotalChargeUsd": max_cost_usd}
        last = "no response"
        for attempt in range(3):
            try:
                status, body, retry_after = self.http(
                    "POST", url, params=params, json_body=payload, headers=self._auth(),
                    timeout=timeout + 30)
            except Exception as exc:                      # network problem
                last = f"network error ({exc.__class__.__name__})"
                self.sleep(2 ** attempt)
                continue
            if status in (200, 201):
                self.last_note = "response contained: " + (f"list of {len(body)}" if isinstance(body, list) else type(body).__name__)
                if not isinstance(body, list):
                    raise ProviderError(f"{self.label}: expected a list of items, got {type(body).__name__}")
                _REAL["sync"] = int(_REAL.get("sync") or 0) + 1                      # FOLLOW-UP 74 item 8: a synchronous read returns the items and NO run record, so Apify's own cost for it is never seen: the read is priced by estimate and SAYS so
                return body
            text = body if isinstance(body, str) else json.dumps(body)
            low = text.lower()
            if status in (401, 403):
                raise AuthError(f"{self.label} rejected the API key (HTTP {status})")
            if status in (402, 432, 433) or any(w in low for w in _QUOTA_WORDS):
                raise QuotaError(f"{self.label} is out of credits (HTTP {status})")
            if status == 408:
                raise _Sync408(body)
            if status == 429 or status >= 500:
                last = f"HTTP {status}"
                wait = int(retry_after) if str(retry_after or "").isdigit() else 2 ** attempt
                self.sleep(min(wait, 30))
                continue
            raise ProviderError(f"{self.label}: HTTP {status}: {self._clean(self._apify_reason(body, text))[:120]}" + self._why_run_failed(body))
        raise ProviderError(f"{self.label}: gave up after retries ({last})")

    def _why_run_failed(self, body):
        """' (the actor said: ...)': what the failed run's own status message says, read with one GET of the run the answer names. '' when no run is named or the read fails: a diagnostic, never a new failure."""
        text = body if isinstance(body, str) else json.dumps(body)
        run_id = _run_id_from_body(body) if isinstance(body, dict) else None
        if not run_id:
            found = re.search(r"run ID:? ?([A-Za-z0-9]{12,24})", text)
            run_id = found.group(1) if found else None
        if not run_id:
            return ""
        try:
            status, got, _retry = self.http("GET", f"{self.base}/actor-runs/{run_id}", params=None, json_body=None, headers=self._auth(), timeout=20)
            data = (got.get("data") if isinstance(got, dict) else None) or {}
            said = str(data.get("statusMessage") or "").strip()
            tail = self._log_tail(run_id) if str(data.get("status", "")) == "FAILED" or not said else ""
            if said:
                return f" (run {run_id} {data.get('status', '')}: the actor said: {self._clean(said)[:240]})" + (f" (last error in its log: {tail})" if tail else "")
            return f" (run {run_id}: the actor gave no status message" + (f"; last error in its log: {tail})" if tail else ")")
        except Exception:                                                                 # noqa: BLE001
            return f" (run {run_id}; its status message could not be read)"

    def _start_run(self, actor, payload, *, max_items, max_cost_usd, max_wait):
        """Start an async run and return its run record at once. One attempt only, never retried: a
        retry could start a second, billed run while the first is already going."""
        url = f"{self.base}/acts/{actor.replace('/', '~')}/runs"
        params = {"timeout": max_wait, "maxItems": max_items, "maxTotalChargeUsd": max_cost_usd}
        try:
            status, body, _retry = self.http("POST", url, params=params, json_body=payload,
                                             headers=self._auth(), timeout=30)
        except Exception as exc:                      # network problem: the run may have started anyway
            raise ProviderError(f"{self.label}: the run could not be started (network error ({exc.__class__.__name__})); "
                                "it may have started server-side, so do not start the same ask again without checking") from None
        if status in (200, 201):
            run = body.get("data", body) if isinstance(body, dict) else {}
            if not isinstance(run, dict) or not run.get("id"):
                raise ProviderError(f"{self.label}: the run started but Apify named no run ID")
            return run
        text = body if isinstance(body, str) else json.dumps(body)
        low = text.lower()
        if status in (401, 403):
            raise AuthError(f"{self.label} rejected the API key (HTTP {status})")
        if status in (402, 432, 433) or any(w in low for w in _QUOTA_WORDS):
            raise QuotaError(f"{self.label} is out of credits (HTTP {status})")
        raise ProviderError(f"{self.label}: HTTP {status}: {self._clean(self._apify_reason(body, text))[:240]}")

    @staticmethod
    def _apify_reason(body, text):
        """Apify's own explanation of a refusal when it gave one ({"error": {"type": ..., "message": ...}}), else the raw text: an HTTP 400 on its own tells nothing (Acceptance #22 and #23 showed only 'HTTP 400' for the Reddit actor)."""
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict) and (err.get("message") or err.get("type")):
            return f"{err.get('type') or 'error'}: {err.get('message') or ''}".strip()
        return text

    def _log_tail(self, run_id):
        """The most telling line of a failed run's own log (its last line mentioning an error, else its last line), read with one GET: Voice #45 and Acceptance #24 said only 'ended FAILED'. '' when the log cannot be read."""
        try:
            status, got, _retry = self.http("GET", f"{self.base}/actor-runs/{run_id}/log", params=None, json_body=None, headers=self._auth(), timeout=20)
        except Exception:                                                                 # noqa: BLE001 - a diagnostic, never a new failure
            return ""
        if status != 200 or not isinstance(got, str):
            return ""
        lines = [re.sub(r"^\S+\s+\S+\s+", "", ln.strip()) if re.match(r"^\d{4}-\d\d-\d\d", ln.strip()) else ln.strip() for ln in got.splitlines() if ln.strip()]
        errors = [ln for ln in lines if re.search(r"error|exception|failed|blocked|forbidden|denied|invalid|timeout", ln, re.I)]
        pick = (errors or lines or [""])[-1]
        return cut_at_word(self._clean(pick), 600)

    def _poll_run(self, run_id, *, poll_interval, max_wait):
        """The run record once its status is terminal (SUCCEEDED, FAILED, ABORTED or TIMED-OUT), or
        ApifyRunUnfinished when it is still going after max_wait: it may finish later, so the same
        ask must not be started again."""
        deadline = time.monotonic() + max_wait
        while True:
            body = self._call("GET", f"{self.base}/actor-runs/{run_id}", headers=self._auth(), ok=(200,), timeout=30)
            run = body.get("data", body) if isinstance(body, dict) else {}
            status = run.get("status") if isinstance(run, dict) else None
            if status == "SUCCEEDED":
                return run
            if status in ("FAILED", "ABORTED", "TIMED-OUT"):
                _note_run_cost(run)                                                          # FOLLOW-UP 73 item 8: a run that ended FAILED, ABORTED or TIMED-OUT may still have been charged
                said = cut_at_word(self._clean(str(run.get("statusMessage") or "").strip()), 300) if isinstance(run, dict) else ""
                tail = self._log_tail(run_id) if status == "FAILED" else ""
                raise ProviderError(f"{self.label}: the actor run {run_id} ended {status}"
                                    + (f": the actor said: {said}" if said else "") + (f" (last error in its log: {tail})" if tail else (" (it gave no reason)" if status == "FAILED" and not said else ""))
                                    + ("; asking again for fewer items may finish sooner" if status == "TIMED-OUT" else ""))
            if time.monotonic() >= deadline:
                raise ApifyRunUnfinished(f"{self.label}: the actor run {run_id} is still running after {max_wait:g} seconds; "
                                         "its items cannot be fetched yet and the run may still finish server-side -- "
                                         "do not start the same ask again or it would run, and charge, twice")
            self.sleep(poll_interval)

    def _fetch_dataset(self, run, *, max_items):
        """The dataset items of a finished run, at most max_items."""
        run_id = run.get("id") if isinstance(run, dict) else None
        dataset_id = run.get("defaultDatasetId") if isinstance(run, dict) else None
        _note_run_cost(run)                                                                  # FOLLOW-UP 73 item 8: ADDED to the read's real spend (a split or failover read makes several runs), never overwritten
        if dataset_id:
            url = f"{self.base}/datasets/{dataset_id}/items"
        elif run_id:
            url = f"{self.base}/actor-runs/{run_id}/dataset/items"
        else:
            raise ProviderError(f"{self.label}: the finished run named no dataset to read")
        body = self._call("GET", url, params={"limit": max_items, "offset": 0, "format": "json"},
                          headers=self._auth(), ok=(200,), timeout=30)
        if not isinstance(body, list):
            raise ProviderError(f"{self.label}: expected a list of items, got {type(body).__name__}")
        return body

    def _run_async(self, actor, payload, *, max_items, max_cost_usd, poll_interval, max_wait):
        """Start, poll until terminal, fetch the dataset."""
        run = self._start_run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, max_wait=max_wait)
        finished = self._poll_run(run["id"], poll_interval=poll_interval, max_wait=max_wait)
        return self._fetch_dataset(finished, max_items=max_items)

    def _run_sync_or_recover(self, actor, payload, *, max_items, max_cost_usd, timeout, poll_interval, max_wait):
        """One sync call; on a 408, poll the run that is still going (when its ID is known) and fetch
        its dataset instead of starting anything again."""
        try:
            return self._call_sync(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, timeout=timeout)
        except _Sync408 as timed_out:
            run_id = _run_id_from_body(timed_out.body)
            if run_id is None:
                raise ApifyRunUnfinished(
                    f"{self.label}: HTTP 408: the run did not finish within {timeout:g} seconds and Apify returned no run ID, "
                    "so its items cannot be fetched; the run may still be going server-side -- not repeated, and do not start "
                    "the same ask again or it would run, and charge, twice") from None
            finished = self._poll_run(run_id, poll_interval=poll_interval, max_wait=max_wait)
            return self._fetch_dataset(finished, max_items=max_items)

    def _run_one(self, actor, payload, *, max_items, max_cost_usd, timeout, mode, poll_interval, max_wait):
        """One call, sync or async as the mode and the size of the ask say. mode "auto" (the default)
        uses sync only for a small ask (max_items at most SYNC_MAX_ITEMS) and async for anything
        bigger; "sync" and "async" force one way."""
        if mode == "sync" or (mode == "auto" and max_items <= SYNC_MAX_ITEMS):
            got = self._run_sync_or_recover(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd,
                                            timeout=timeout, poll_interval=poll_interval, max_wait=max_wait)
        else:
            got = self._run_async(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd,
                                  poll_interval=poll_interval, max_wait=max_wait)
        try:
            from . import apify_budget as _AB
            _AB.record_call(actor, len(got) if isinstance(got, (list, tuple)) else 0, max_cost_usd)          # F28: the run's spend is printed at its end
        except Exception:                                                                    # noqa: BLE001 - counting never breaks a read
            pass
        return got

    def _split_payload(self, payload):
        """One payload per target: a payload naming several hashtags, profiles or search queries
        becomes one payload per target (each keeping the other fields, such as resultsPerPage).
        Anything else -- one target, no such list, or a payload that is not a dict -- is one call
        as it was. Meta Ads startUrls are never split: that scraper takes a list as one ask."""
        if not isinstance(payload, dict):
            return [payload]
        targets = [(key, item) for key in SPLIT_KEYS for item in (payload.get(key) or []) if isinstance(payload.get(key), list)]
        if len(targets) < 2:
            return [payload]
        rest = {k: v for k, v in payload.items() if k not in SPLIT_KEYS}
        return [{**rest, key: [item]} for key, item in targets]

    def _per_target_items(self, payload):
        """How many items one split call asks for: the payload's own per-target count
        (resultsPerPage / resultsLimit) when it names one, else the call's cap."""
        if isinstance(payload, dict):
            for key in ("resultsPerPage", "resultsLimit"):
                if isinstance(payload.get(key), (int, float)) and not isinstance(payload.get(key), bool) and payload[key] > 0:
                    return int(payload[key])
        return None

    items_read = 0                                                                        # F20: a single key counts what it read too (F19 M13 counted only a pool, so a one-key setup would have left the month's counter still)

    def run(self, actor, payload, **kwargs):
        """FOLLOW-UP 70 item 6: a raw single-key read goes through the SAME route ladder as the pool and the capped client (reason judged, breaker, pre-fetch skip, yield throttle, outcome classified): it can no longer bypass it. Inside the ladder's own
        call (the pool or the capped client already judged this read) it runs as before, so nothing is judged twice."""
        missing = [k for k in ("max_items", "max_cost_usd") if kwargs.get(k) is None]
        if missing:                                                                          # FOLLOW-UP 71 item 6: a read that does not declare its limits is REFUSED here, before anything is judged or started (it used to skip the ladder and then fail later inside the call)
            raise ProviderConfigError(f"{self.label}: the read of {actor} was refused: it did not declare {' and '.join(missing)}. Every Apify read must state its item limit and its cost ceiling; nothing was run and nothing was spent")
        if getattr(_LADDER, "active", False):
            got = self._run(actor, payload, **kwargs)
        else:
            rest = {k: v for k, v in kwargs.items() if k not in ("max_items", "max_cost_usd")}
            got = _ladder_run(lambda a, p, **k: self._run(a, p, **rest, **k), actor, payload, kwargs["max_items"], kwargs["max_cost_usd"])
        self.items_read = self.items_read + len(got or [])
        return got

    def _run(self, actor, payload, *, max_items, max_cost_usd, timeout=280, mode="auto", poll_interval=5,
             max_wait=900, since=None, until=None):
        """Run an actor and return its items, at most max_items, within the max_cost_usd ceiling
        Apify enforces per call. mode: "auto" (sync for a small ask, async above SYNC_MAX_ITEMS),
        "sync" or "async". poll_interval is the seconds between status reads of an async run;
        max_wait is the longest an async run (or a 408 recovery) is waited for. since/until filter
        the rows by their posted date afterwards (the actor's own date filter cannot be trusted on
        hashtags). Raises ApifyRunUnfinished, never a second run, when a run has not finished."""
        if mode not in ("auto", "sync", "async"):
            raise ValueError(f"{self.label}: mode must be auto, sync or async, got {mode!r}")
        if poll_interval is not None and poll_interval < 0:
            raise ValueError(f"{self.label}: poll_interval must not be negative, got {poll_interval!r}")
        if max_wait is not None and max_wait <= 0:
            raise ValueError(f"{self.label}: max_wait must be positive, got {max_wait!r}")
        poll_interval = DEFAULT_POLL_INTERVAL if poll_interval is None else poll_interval
        max_wait = DEFAULT_MAX_WAIT if max_wait is None else max_wait
        if _asks_for_residential_proxy(payload):                                       # F14 item 10: the standing rule "never a residential proxy" is enforced HERE, for every caller, not only where a caller happens to be careful
            raise ValueError(f"{self.label}: the request asks for Apify's residential proxy, which is held (about 8 dollars a GB would use the month's allowance in a day): no run was started")
        self.forget_usage()                                                          # the call is about to spend money: the next reading must be a fresh one
        try:
            merged, seen_ids = [], set()
            for single in self._split_payload(payload):
                if len(merged) >= max_items:
                    break                                                      # the cap is reached: no more calls, no more spend
                per_target = self._per_target_items(single)
                take = max_items if per_target is None else min(max_items, per_target)
                got = self._run_one(actor, single, max_items=take, max_cost_usd=max_cost_usd, timeout=timeout,
                                    mode=mode, poll_interval=poll_interval, max_wait=max_wait)
                for item in got:
                    if len(merged) >= max_items:
                        break
                    ident = item.get("id") if isinstance(item, dict) else None
                    if ident is not None:
                        if ident in seen_ids:
                            continue                                         # the same video under two targets is kept once
                        seen_ids.add(ident)
                    merged.append(item)
        except ProviderError as exc:
            if "max-total-charge-usd-below-minimum" in str(exc):
                found = re.search(r"minimum of \$([0-9]+(?:\.[0-9]+)?)", str(exc))
                minimum = f"${found.group(1)}" if found else "a higher amount"
                raise ProviderConfigError(
                    f"{self.label}: the cost ceiling for this run (${max_cost_usd:g}) is below the minimum this actor accepts ({minimum}). "
                    f"Nothing was run and nothing was spent. Using this actor needs a ceiling of at least {minimum} per run (that is the most one run can cost); "
                    "raise it only if you approve that spending") from None
            raise
        return filter_by_create_time(merged, since, until)

    def usage(self):
        """What Apify itself says about this key's month: {'used': dollars spent, 'limit': dollars allowed, 'ends': the day the cycle ends} from its account limits endpoint, or None when it cannot be read (the platform then
        relies on its item counters alone). Nothing carries over: Apify's allowance is per monthly cycle, and what is not spent lapses."""
        self.usage_error = ""
        cached = getattr(self, "_usage_cache", None)
        if cached is not None and time.monotonic() - cached[0] < 20:                      # a reading younger than 20 seconds is reused (one call asks about it twice); a call that spent money forgets it
            return cached[1]
        try:
            body = self._call("GET", f"{self.base}/users/me/limits", headers={"Authorization": f"Bearer {self.api_key}"}, ok=(200,))
        except ProviderError as exc:
            self.usage_error = f"{exc.__class__.__name__}: {self._clean(str(exc))[:160]}"
            return None
        data = body.get("data", body) if isinstance(body, dict) else {}
        used, limit = (data.get("current") or {}).get("monthlyUsageUsd"), (data.get("limits") or {}).get("maxMonthlyUsageUsd")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (used, limit)):
            seen = sorted(f"{k}.{j}" if isinstance(v, dict) and v else str(k) for k, v in (data if isinstance(data, dict) else {}).items() for j in (v if isinstance(v, dict) and v else [None]))
            self.usage_error = "Apify answered, but its reply has no monthlyUsageUsd / maxMonthlyUsageUsd numbers (fields seen: " + ", ".join(s.replace(".None", "") for s in seen)[:160] + ")"
            return None
        reading = {"used": float(used), "limit": float(limit), "ends": str((data.get("monthlyUsageCycle") or {}).get("endAt") or "")[:10]}
        self._usage_cache = (time.monotonic(), reading)
        return reading

    def forget_usage(self):
        self._usage_cache = None

    def identity(self):
        """FOLLOW-UP 44 section 10: which Apify ACCOUNT this key belongs to: {'username', 'email', 'error'} from Apify's own `users/me` (the key itself is never returned or printed). A reading that cannot be had says why and the other keys carry on."""
        cached = getattr(self, "_identity_cache", None)
        if cached is not None:
            return cached
        who = {"username": "", "email": "", "error": ""}
        try:
            body = self._call("GET", f"{self.base}/users/me", headers={"Authorization": f"Bearer {self.api_key}"}, ok=(200,))
            data = body.get("data", body) if isinstance(body, dict) else {}
            who["username"] = str((data or {}).get("username") or "")[:80]
            who["email"] = str((data or {}).get("email") or "")[:120]
            if not (who["username"] or who["email"]):
                who["error"] = "Apify answered, but its reply names no username or email"
        except Exception as exc:                                                       # noqa: BLE001 - an unreadable identity never stops the run
            who["error"] = f"{exc.__class__.__name__}: {self._clean(str(exc))[:100]}"
        self._identity_cache = who
        return who


KEY_NAMES = ("APIFY_TOKEN", "APIFY_TOKEN_2", "APIFY_TOKEN_3", "APIFY_TOKEN_4", "APIFY_TOKEN_5")           # FOLLOW-UP 55: the fifth key (owner decision 2026-12-18: 5 keys x $5 = $25 a month)


def _retry_after(exc):
    import re as _re
    m = _re.search(r"retry[- ]after[^0-9]{0,6}(\d+)", str(exc), _re.I)
    return int(m.group(1)) if m else None


import threading as _threading
_LADDER = _threading.local()                                                                 # FOLLOW-UP 70 item 6: set while the ladder's own read runs (a read inside it is not judged a second time)


class _RealState:
    """FOLLOW-UP 74 item 8: the real-spend counters of the read IN PROGRESS, one set per THREAD (Inspiration judges and adapts side by side: a shared dict let one thread's runs be added to another thread's read). Dict-like for the code and the tests that use it."""
    def __init__(self):
        self._tl = _threading.local()

    def _d(self):
        d = getattr(self._tl, "d", None)
        if d is None:
            d = self._tl.d = {"usd": None, "runs": 0, "missing": 0, "sync": 0}
        return d

    def __getitem__(self, k):
        return self._d()[k]

    def __setitem__(self, k, v):
        self._d()[k] = v

    def get(self, k, default=None):
        return self._d().get(k, default)

    def update(self, other):
        self._d().update(other)

    def clear(self):
        self._d().clear()
        self._d().update({"usd": None, "runs": 0, "missing": 0, "sync": 0})


_REAL = _RealState()                                                                      # the last finished run's own reported cost (set by _fetch_dataset, taken by _ladder_run)


def _note_run_cost(run):
    """FOLLOW-UP 73 item 8: add one finished run's own reported cost (usageTotalUsd) to the read in progress. A read can make several runs (a failover to another key, a split read, a failed run that was still charged): each is ADDED. A run record with no cost leaves the read 'missing' (priced by the estimate as a whole, never half real)."""
    _REAL["runs"] = int(_REAL.get("runs") or 0) + 1
    try:
        v = float(run["usageTotalUsd"]) if isinstance(run, dict) and run.get("usageTotalUsd") is not None else None
    except (TypeError, ValueError):
        v = None
    if v is None or v != v or v < 0:
        _REAL["missing"] = int(_REAL.get("missing") or 0) + 1
    else:
        _REAL["usd"] = float(_REAL.get("usd") or 0.0) + v


def _real_usd_for(got):
    """The read's real spend, or None when it must be estimated: no run reported a cost, a run's cost was missing, or the reported total is 0 while items came back (a not-yet-aggregated usage figure is a stale false zero, not a free read)."""
    if not int(_REAL.get("runs") or 0) or int(_REAL.get("missing") or 0) or _REAL.get("usd") is None:
        return None
    if float(_REAL["usd"]) <= 0 and got:
        return None
    return float(_REAL["usd"])


def _ladder_run(call, actor, payload, max_items, max_cost_usd):
    """FOLLOW-UP 58: the route ladder WALKED on every Apify read (called by ApifyPool.run and by CappedApify.run for a single key): judge the reason (refuse an undeclared or non-trouble one), the circuit
    breaker, the pre-fetch skip of targets the bank already holds, the yield throttle, then the read, then classify the outcome (wall / challenge / empty) for the breaker and the route table."""
    from . import apify_gateway as _GW, route_ladder as RL
    cfg = _GW.load_config()
    RL.require_trigger(bool(cfg.get("require_route_reason", True)) and os.environ.get("CONTENTINTEL_ROUTE_REASON", "").lower() != "off")          # the env switch is for tests of OTHER things; production never sets it
    probe = RL._CTX.get("trigger") == "ACCEPTANCE_PROBE"                                       # FOLLOW-UP 70 item 6: an owner-requested probe proves the route, so the same-search cooldown never skips it
    try:
        _c = float(max_cost_usd)
    except (TypeError, ValueError):
        _c = 0.0
    if not _c > 0:                                                                                 # FOLLOW-UP 73 item 6: no ceiling (0, negative, NaN, not a number) = refused, here too (the pool reaches this function without the wrapper)
        raise ProviderConfigError(f"the read of {actor} was refused: max_cost_usd is {max_cost_usd!r}; a read needs a ceiling above zero and nothing was spent")
    if int(max_items or 0) <= 0:                                                                 # FOLLOW-UP 72 item 6: a read of nothing is never judged, never started, never paid for (max_items=0 used to mean 'no limit' further down)
        raise ProviderConfigError(f"the read of {actor} was refused: max_items is {max_items}; nothing was run and nothing was spent")
    ok, line = RL.judge_call(_GW.active() or "unassigned", actor, max_items)
    if not ok:
        raise ProviderConfigError(line)
    okb, lineb = RL.gate(actor)
    if not okb:
        RL.CALLS[-1]["allowed"] = False
        raise ProviderConfigError(lineb)
    payload2, asked, skipped, line2 = RL.prefetch(actor, payload, max_items, enabled=bool(cfg.get("prefetch_skip", True)))
    if skipped:
        RL.CALLS[-1]["tried"] = list(RL.CALLS[-1].get("tried") or []) + (["cache"] if "cache" not in (RL.CALLS[-1].get("tried") or []) else [])      # FOLLOW-UP 72 item 6: 'cache' is shown only for a read where the bank really held a target
    if payload2 is None:
        RL.CALLS[-1]["allowed"] = False
        raise ProviderConfigError(line2)
    import datetime as _dt
    _q_skip, _q_line = RL.query_skip(actor, payload, float(cfg.get("query_cooldown_hours", 20)), _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if _q_skip and not probe:                                                                              # FOLLOW-UP 60 item 1: the same search, read recently with nothing new, is not paid for again
        RL.CALLS[-1]["allowed"] = False
        RL.CALLS[-1]["tried"] = list(RL.CALLS[-1].get("tried") or []) + ([] if "cache" in (RL.CALLS[-1].get("tried") or []) else ["cache"])
        RL.CALLS[-1]["qskip"] = True                                                         # FOLLOW-UP 63 item 6: counted by the A/B pre-fetch comparison
        raise ProviderConfigError(_q_line)
    _e_skip, _e_line = RL.empty_start_skip(actor, _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), calls=RL.CALLS[:-1]) if probe else (False, "")          # FOLLOW-UP 76: ONLY an owner probe is skipped for a likely-empty start; a Collect read of the same actor is never blocked by it
    if _e_skip:                                                                                            # FOLLOW-UP 75: an actor with an expensive START is not started again right after an empty run (the probe included: it says NOT TESTED)
        RL.CALLS[-1]["allowed"] = False
        RL.CALLS[-1]["qskip"] = True
        raise ProviderConfigError(_e_line)
    if cfg.get("yield_throttle", True):
        from . import yield_ledger as _YL
        asked, _yline = _YL.throttle(_GW.active() or "unassigned", actor, asked, floor=float(cfg.get("yield_floor", 0.5)), min_runs=int(cfg.get("yield_min_runs", 3)), lift_every=int(cfg.get("yield_lift_every", 3)))
        if _yline:
            print(_yline)                                                                    # FOLLOW-UP 65 item 3b: a throttle, a lift or a suspension is SAID (it used to act silently)
    try:                                                                                     # ANSWERS L (1 Jan 2027, owner requirement): the owner's per-platform monthly caps (Instagram $6, TikTok $6, ... reserve $3), checked before any spend
        from . import apify_platforms as _AP
        _pd = _AP.check(actor, _GW.active() or "", asked, calls=RL.CALLS[:-1] if _AP.bound() else None)          # this read itself is the last call recorded: it is not counted against itself
    except Exception:                                                                        # noqa: BLE001 - a check that cannot decide never stops a read the gateway already allowed
        _pd = None
    if _pd is not None:
        if _pd.line:
            print(_pd.line)
        if not _pd.ok:
            RL.CALLS[-1]["allowed"] = False
            raise ProviderConfigError(_pd.line)
        asked = min(int(asked), int(_pd.allowed))
    was = getattr(_LADDER, "active", False)
    _LADDER.active = True
    _REAL.update({"usd": None, "runs": 0, "missing": 0, "sync": 0})
    try:
        got = call(actor, payload2, max_items=asked, max_cost_usd=max_cost_usd)
    except Exception as exc:                                                                 # noqa: BLE001 - classified and re-raised unchanged
        _fu = _real_usd_for([])
        RL.note_real_usd(_fu)                                                                # FOLLOW-UP 73 item 8: a failed run that was still charged is spend too
        if _fu is None:                                                                      # FOLLOW-UP 75 item 8 + 76: a read that FAILED carries its own note and its known part: what it cost is never silently counted as zero
            _pk = _REAL.get("usd")
            if _pk is not None and float(_pk) > 0:
                RL.note_partial_usd(float(_pk))                                              # some runs of this read DID report a cost: that part is kept (as at least), not thrown away
            RL.note_cost_basis("the read FAILED: Apify returned no complete run cost, so what it was charged is not known" + (f" (at least ${float(_pk):.4f} was reported by the runs that finished)" if _pk is not None and float(_pk) > 0 else " (counted as the start fee only)") + ("; a synchronous attempt returns no run record at all" if int(_REAL.get("sync") or 0) else ""))
        RL.after(exc=exc)
        raise
    finally:
        _LADDER.active = was
    RL.note_result(len(got or []))
    _ru = _real_usd_for(got)
    RL.note_real_usd(_ru)
    if _ru is None:
        RL.note_cost_basis("estimated at the listed price: a synchronous read returns no run record, so Apify's own cost was not seen" if int(_REAL.get("sync") or 0) and not int(_REAL.get("runs") or 0) else "estimated at the listed price: the run record carried no usable cost")
    RL.note_items(actor, got)                                                               # FOLLOW-UP 71 item 8: which actor returned which item
    RL.after(got=got)
    RL.query_note(actor, payload, got, _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return got


class ApifyPool:
    """Several Apify keys, tried in order, for FAILOVER only: when a key is rejected (401/403) or has no credit left (402/429), the next key answers and the first is not asked again in this run. It is not a way to
    multiply the free allowance: the item allowances in research.yaml and the voice lane are counted for Apify as a whole, whichever key served a call. A refusal that another key cannot cure (our own cost ceiling,
    a timeout, a failed actor) is raised at once. A run that has not finished (ApifyRunUnfinished: a 408 with no run ID, or a poll that ran out of waiting time) is also raised at once and drops no key: the run may
    still be going server-side, so no other key starts it again. `events` says, in words, which key was dropped and why (never the key)."""
    name = "apify"
    label = "Apify"
    env_var = "APIFY_TOKEN"

    def __init__(self, tokens):
        self.clients = [Apify(t) for t in tokens]
        self.dropped = {}
        self.served = {}
        self.events = []
        self.items_read = 0                                                               # F19 M13: every item any call returned, so a step that does not keep its own count (Facebook Pages, Reddit posts, footage) can still be charged to the month

    def usages(self):
        """One usage reading per key (None where unreadable), in key order."""
        return [c.usage() if hasattr(c, "usage") else None for c in self.clients]

    def _order(self):
        """[(index, client)]: keys with no money left first (skipped at once, nothing spent, their note is said), then the key whose cycle ends SOONEST (what a key does not spend lapses, so the one about to lapse is spent first); a key with no readable end date, or with an unreadable usage, keeps its place after the dated ones, in key order.
        Failover is unchanged: a refused or empty key still moves on to the next."""
        def ends(pair):
            reading = pair[1].usage() if hasattr(pair[1], "usage") else None
            if reading and reading["limit"] - reading["used"] < 0.25:
                return (0, "", pair[0])                                                   # no money left: skipped without spending, first, so its "has $x left" note is still said as before
            return (1, reading["ends"], pair[0]) if reading and reading.get("ends") else (2, "", pair[0])
        return sorted(enumerate(self.clients), key=ends)

    def _note(self, text):
        if text not in self.events:                                                       # the events are the run's only record: each is said once
            self.events.append(text)

    def run(self, actor, payload, *, max_items, max_cost_usd, timeout=280, **kwargs):
        return _ladder_run(lambda a, p, **k: self._run_pool(a, p, timeout=timeout, **kwargs, **k), actor, payload, max_items, max_cost_usd)

    def _run_pool(self, actor, payload, *, max_items, max_cost_usd, timeout=280, **kwargs):
        last, short, retried = None, False, False
        for i, client in self._order():
            if i in self.dropped:
                continue
            later = any(j > i and j not in self.dropped for j in range(len(self.clients)))
            reading = client.usage() if hasattr(client, "usage") else None
            floor = min(max_cost_usd, 0.25)                                               # Apify returns partial results up to what is left: only a key below the smallest ceiling we ever use is skipped
            if reading is not None and reading["limit"] - reading["used"] < floor:
                short = True                                                              # skipped for THIS call only, never dropped for the run: a later call re-reads it
                self._note(f"Apify key {i + 1} of {len(self.clients)} has ${max(0.0, reading['limit'] - reading['used']):.2f} left, less than the ${floor:g} the smallest call needs; " + ("the next key is used" if later else "no other key is left"))
                continue
            try:
                got = client.run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, **kwargs,
                                 **({} if timeout == 280 else {"timeout": timeout}))
                if hasattr(client, "forget_usage"):
                    client.forget_usage()                                                 # the call spent money: the next reading is a fresh one
                self.items_read += len(got or [])
                self.served[i] = self.served.get(i, 0) + len(got or [])                  # FOLLOW-UP 54: which key served how many items, for the per-key line
                return got
            except (AuthError, QuotaError) as exc:
                self.dropped[i] = exc.__class__.__name__
                self._note(f"Apify key {i + 1} of {len(self.clients)} was refused ({exc.__class__.__name__}); " + ("the next key answers instead" if later else "no other key is left"))
                last = exc
            except ProviderConfigError:
                raise
            except ProviderError as exc:
                if not later and not retried:
                    retried = True
                    from . import route_ladder as _RL
                    import time as _t
                    _t.sleep(_RL.backoff_seconds(1, retry_after=_retry_after(exc), cap=20.0))     # FOLLOW-UP 58: the LAST key rate-limited: wait (Retry-After honoured, else jittered backoff, capped) and ask once more before giving up
                    try:
                        got = client.run(actor, payload, max_items=max_items, max_cost_usd=max_cost_usd, **kwargs, **({} if timeout == 280 else {"timeout": timeout}))
                        self.items_read += len(got or [])
                        self.served[i] = self.served.get(i, 0) + len(got or [])
                        return got
                    except ProviderError:
                        pass
                if "429" not in str(exc):                                                 # a plain 429 (after the provider's own retries) is a rate or credit limit: the next key may answer
                    raise
                self.dropped[i] = "RateLimited"
                self._note(f"Apify key {i + 1} of {len(self.clients)} was rate-limited (HTTP 429); " + ("the next key answers instead" if later else "no other key is left"))
                last = QuotaError(f"{self.label}: HTTP 429")
        if last is not None:
            raise type(last)(f"{self.label}: every key was refused ({'; '.join(self.events)})") from None
        if short:
            raise QuotaError(f"{self.label}: no key has enough money left ({'; '.join(self.events)})")
        raise AuthError(f"{self.label}: no key is available")


def build_apify(environ):
    """None with no key; the plain client with one; an ApifyPool with more (APIFY_TOKEN, APIFY_TOKEN_2 ... APIFY_TOKEN_5: the same key twice counts once)."""
    tokens = list(dict.fromkeys(t for t in ((environ.get(n) or "").strip() for n in KEY_NAMES) if t))
    if not tokens:
        return None
    return Apify(tokens[0]) if len(tokens) == 1 else ApifyPool(tokens)


ALLOWANCE_TOLERANCE_USD = 0.05      # FOLLOW-UP 62 item 2: no fixed dollar allowance or key count is written here any more: the expected allowance is what the keys themselves report (their median), the total is the sum of what they report; nothing carried forward; a reading that differs is SAID, never acted on


HIDE_EMAIL_ENV = "APIFY_HIDE_ACCOUNT_EMAIL"          # ANSWERS-E3: owner switch (repository variable), ON unless set to false


def hide_email(environ=None):
    """ANSWERS-E3 (Collect #126, 23 Dec 2026): the run logs of a public repository can be read by anyone signed in to GitHub, and the bounds lines printed each Apify account's e-mail address. It is hidden
    unless the owner sets APIFY_HIDE_ACCOUNT_EMAIL to false; the account's Apify user name still names it."""
    env = os.environ if environ is None else environ
    return str(env.get(HIDE_EMAIL_ENV, "true")).strip().lower() not in ("false", "0", "no", "off")


def identity_text(who, environ=None):
    """The account part of a bounds line: 'account <username>' (ANSWERS-E3: the e-mail address only when the owner turned hiding off) or the plain reason it could not be read (never the key)."""
    if not who:
        return "account: not asked"
    if who.get("error"):
        return f"account: could not be read ({who['error']})"
    if not hide_email(environ):                                                                    # the owner set APIFY_HIDE_ACCOUNT_EMAIL to false: the account is named, as before
        return "account " + ", ".join(x for x in (who.get("username"), who.get("email")) if x)
    return ""                                                                                     # ANSWERS J13 (owner decision 30 Dec 2026): by default the key number only; the account's user name and e-mail are not printed in the public log


def _who(identities, n):
    """' (account ...)' for key n when identities were read for this report; nothing when the caller asked for none."""
    text = "" if identities is None else identity_text(identities[n - 1] if n - 1 < len(identities) else None)
    return f" ({text})" if text else ""


MIN_CALL_USD = 0.25                                                                      # the smallest call the pool will make (ApifyPool.run floor): a key with less than this left has no money for any call


def bounds_lines(readings, today="", identities=None):
    """FOLLOW-UP 38 item 12: the allowance bounds checked against what Apify itself reports, every run. One line per key (its allowance against the expected $5, the days until its cycle ends, and whether it is the next to lapse: spend it first), and one for the total against $20.
    A key whose reported end date has already passed is called stale, not spent. Nothing here changes a cap or spends anything."""
    from datetime import date
    try:
        now = date.fromisoformat(str(today)[:10]) if today else date.today()
    except ValueError:
        now = date.today()
    lines, live = [], [(n, r) for n, r in enumerate(readings, 1) if r is not None]
    import statistics
    typical = statistics.median([r["limit"] for _n, r in live]) if live else 0.0                       # FOLLOW-UP 62 item 2: 'expected' is what the readable keys typically report, not a number written in code
    soonest = min((r["ends"] for _n, r in live if r.get("ends") and r["limit"] - r["used"] >= MIN_CALL_USD), default="")
    for n, r in enumerate(readings, 1):
        if r is None:
            lines.append(f"  apify bounds key {n}{_who(identities, n)}: usage could not be read: no bound can be checked for this key (explicit)")
            continue
        within = abs(r["limit"] - typical) <= ALLOWANCE_TOLERANCE_USD
        try:
            days = (date.fromisoformat(r["ends"]) - now).days if r.get("ends") else None
        except ValueError:
            days = None
        when = "no cycle end date reported" if days is None else f"cycle ends {r['ends']} ({days} day(s))" if days >= 0 else f"cycle end {r['ends']} is already past: the reading is stale, nothing is spent on it until Apify reports a new cycle"
        left = r["limit"] - r["used"]
        spent_first = (" ; next to lapse with money left: spent first" if soonest and r.get("ends") == soonest and left >= MIN_CALL_USD
                       else f" ; ${max(0.0, left):.2f} is below the ${MIN_CALL_USD:.2f} smallest call: nothing is spent on this key" if left < MIN_CALL_USD else "")
        lines.append(f"  apify bounds key {n}{_who(identities, n)}: allowance ${r['limit']:.2f} against the typical ${typical:.2f} of the keys read: " + ("within bounds" if within else "DIFFERENT (said only: no cap was changed)") + f"; ${max(0.0, r['limit'] - r['used']):.2f} left; {when}{spent_first}")
    total = sum(r["limit"] for _n, r in live)
    expected = typical * max(1, len(readings))                                            # FOLLOW-UP 62 item 2: the total expected follows the keys' own typical allowance and the number of keys given to this run
    lines.append(f"  apify bounds total: ${total:.2f} across {len(live)} readable key(s) against the expected ${expected:.2f} for {len(readings)} key(s): " + ("within bounds" if len(live) == len(readings) and abs(total - expected) <= len(readings) * ALLOWANCE_TOLERANCE_USD else "not comparable or different (said only)"))
    return lines


def cap_vs_dollars_lines(known, left):
    """FOLLOW-UP 59 (the 3625-vs-$25 reconcile line): the item cap against the money, per key and in total, and the order the keys are spent in. The item cap is the gateway's `total` (5 keys x 725);
    priced at the highest item price it is worth less than the $25 the keys hold, so the CAP binds first and the dollars are the outer fence. A key with money is never paused: the soonest-lapsing key with
    money is used first and the next takes over (see ApifyPool); the run stops only when the total is spent. Read-only: it reads the config and the readings, spends nothing."""
    try:
        from . import apify_gateway as GW
        cap = int(GW.load_config().get("total", 0) or 0)
    except Exception:                                                                              # noqa: BLE001 - a report line never stops a run
        return []
    limit = sum(r["limit"] for r in known)
    order = sorted((r for r in known if r.get("ends") and r["limit"] - r["used"] >= MIN_CALL_USD), key=lambda r: r["ends"])
    first = f"; spent first: the key whose cycle ends {order[0]['ends']}, then the next soonest, none paused while it has money" if order else ""
    return [f"  reconcile cap vs money: item cap {cap} = {len(known)} key(s) x {cap // max(1, len(known))}; at the highest item price ($0.005) that is ${cap * 0.005:.2f} of the ${limit:.2f} the keys hold, ${left:.2f} still unspent{first}"]


def budget_report(client, today=""):
    """(lines to print, dollars left in all keys or None). The remaining Apify money in this monthly cycle, per key and in total, as Apify itself reports it; every month is its own budget and nothing is carried forward."""
    readings = client.usages() if hasattr(client, "usages") else [client.usage() if hasattr(client, "usage") else None]
    known = [r for r in readings if r is not None]
    lines = []
    clients = getattr(client, "clients", [client])
    for n, r in enumerate(readings, 1):
        why = getattr(clients[n - 1], "usage_error", "") if n - 1 < len(clients) else ""
        lines.append(f"  key {n}: " + (f"${r['used']:.2f} of ${r['limit']:.2f} used" + (f", cycle ends {r['ends']}" if r["ends"] else "") if r is not None else "usage could not be read" + (f" ({why})" if why else "")))
    if not known:
        return ["Apify budget: Apify did not report the money left, so only the item counters guard the spending (the item allowances still apply):"] + lines, None
    from . import apify_budget as _AB
    day = str(today)[:10]
    live_known = [r for r in known if not (day and r.get("ends") and r["ends"] < day)]            # FOLLOW-UP 65 item 3d: with a date, a key whose cycle has ended is not money (its reading is stale); without one nothing is excluded (as before)
    left = sum(max(0.0, r["limit"] - r["used"]) for r in live_known)
    _AB.set_live_pool(*_AB.live_pool_from(known, day))                                              # the pacing numbers follow what the keys hold
    try:
        from . import apify_platforms as _AP
        _AP.note_readings(readings)                                                                 # ANSWERS L: the per-platform reconciliation line adds up the same readings (this report's lines are unchanged)
    except Exception:                                                                               # noqa: BLE001
        pass
    lines = lines + bounds_lines(readings, identities=[c.identity() if hasattr(c, "identity") else None for c in clients])
    ends = {r["ends"] for r in known if r["ends"]}
    different = "; the keys' cycles end on different days (see each key), so this total is not one window" if len(ends) > 1 else ""
    stale = f"; {len(known) - len(live_known)} key(s) with an ended cycle are NOT counted (stale reading)" if len(live_known) != len(known) else ""
    recon = _AB.pool_reconcile_lines(_AB.pool_rows({f"key {n}": r if r is not None else "could not be read" for n, r in enumerate(readings, 1)}, day)) if day else []
    return [f"Apify budget this cycle (each key's allowance is per monthly cycle and nothing carries forward): ${left:.2f} left of ${sum(r['limit'] for r in live_known):.2f} across {len(live_known)} key(s){different}{stale}"] + lines + cap_vs_dollars_lines(live_known, left) + recon, left


def cycle_start(ends):
    """The first day of a key's billing cycle from the day it ends (a monthly cycle: one month earlier, the day clamped to the month's length). '' when the date cannot be read."""
    from calendar import monthrange
    from datetime import date
    try:
        y, m, d = (int(x) for x in str(ends)[:10].split("-"))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        return date(y, m, min(d, monthrange(y, m)[1])).isoformat()
    except (ValueError, TypeError):
        return ""


def _next_starts(readings, history_start):
    """[(key number, the first cycle start on or after the history's start)]: a key whose CURRENT cycle began before the history did counts from its next cycle (its `ends` date)."""
    out = []
    for i, r in enumerate((x for x in readings if x is not None), 1):
        if not r.get("ends"):
            continue
        start = cycle_start(r["ends"])
        out.append((i, start if (history_start and start and start >= history_start) else str(r["ends"])[:10]))
    return out


def first_countable_date(readings, history_start):
    """The first day a day-by-day window can be counted (F26 2.6): the LATEST of every key's first cycle start that is not before the history's start. '' when no key states its cycle."""
    days = [d for _, d in _next_starts(readings, history_start)]
    return max(days) if days else ""


def reconcile_lines(readings, daily, today, price=0.005):
    """F24 2.6: what the item counters can and cannot say about what Apify billed. The counters are ONE shared figure per calendar month; each key is billed on its own cycle (the cycles end on different days), so the billed total and the counters cover different periods and are NOT compared directly.
    What can be said: items counted since the earliest cycle start, priced at the highest item price (0.005), are a CEILING for the money those items can have cost; Apify's billed total above that ceiling means something other than counted items was billed (start fees, compute, proxies) or the counters missed items. Billed total at or under the ceiling is consistent, nothing more.
    Needs the day-by-day history (it starts with this version): while it does not reach the earliest cycle start the line says how far it does reach."""
    known = [r for r in readings if r is not None and r.get("ends")]
    if not known:
        return ["  reconcile: Apify gave no cycle dates, so no window can be drawn"]
    starts = sorted(cycle_start(r["ends"]) for r in known if cycle_start(r["ends"]))
    if not starts:
        return ["  reconcile: the cycle dates could not be read"]
    earliest = starts[0]
    billed = sum(r["used"] for r in readings if r is not None)
    lines = ["  reconcile: the counters are one shared figure per calendar month; the keys' billing cycles start " + ", ".join(f"key {i}: {cycle_start(r['ends'])}" for i, r in enumerate((x for x in readings if x is not None), 1) if r.get("ends"))
             + ", so the billed total and the monthly counters cover different periods and are not compared as they are"]
    if not daily or min(daily) > earliest:
        first = first_countable_date(readings, min(daily) if daily else "")
        lines.append("  reconcile: the day-by-day item history " + (f"starts {min(daily)}" if daily else "is empty (it begins with this version)") + f", AFTER the earliest cycle start ({earliest}), and it only ever grows forward from its start, so that start can never be reached backwards. "
                     + (f"The window can first be counted by the first run on or after {first}: from then on every key's current cycle began after the history did" if first else "The window can first be counted once every key has begun a cycle after the history started")
                     + (f" ({'; '.join(f'key {i}: next cycle starts {d}' for i, d in _next_starts(readings, min(daily) if daily else ''))})" if first else ""))
        return lines
    items = sum(v for day, v in daily.items() if earliest <= day <= today)
    ceiling = items * price
    keys_read = sum(1 for r in readings if r is not None)
    items_ceiling = items * price
    verdict = "consistent (the billed total is at or under the ceiling, allowing a cent of rounding for each key's reading)" if billed <= items_ceiling + 0.005 * keys_read else "OVER the ceiling: something other than counted items was billed (start fees, compute, proxies), or the counters missed items"
    lines.append(f"  reconcile: {items:g} item(s) counted from {earliest} to {today}, priced at the highest item price ({price}) = ${ceiling:.2f} at most; Apify billed ${billed:.2f} across the keys' cycles: {verdict}")
    return lines


def delta_lines(readings, previous, lifetime_items, today, price=0.005):
    """F24 2.6: the comparison that stays meaningful on staggered cycles: Apify's billed total NOW against the reading the last apify-budget run stored (`previous` = {'at', 'used': [per key], 'items': lifetime item counter then}), and the items counted in between. A key whose billed figure went DOWN renewed its cycle in between, so that interval cannot be compared (said, not guessed).
    Items counted in between, at the highest item price, are a ceiling for what they can have cost; billed above it means something other than counted items was billed (start fees, compute, proxies) or the counters missed items. Billed at or under the ceiling is consistent, nothing more."""
    now_used = [None if r is None else float(r["used"]) for r in readings]
    if not previous or not previous.get("used"):
        return ["  reconcile (since the last reading): no earlier reading is stored yet; this run stores one, the next apify-budget run compares against it"]
    before = previous["used"]
    if len(before) != len(now_used):
        return [f"  reconcile (since the last reading, {previous.get('at', '?')}): the number of keys changed ({len(before)} -> {len(now_used)}), so the interval is not compared"]
    renewed = [i for i, (a, b) in enumerate(zip(before, now_used), 1) if a is not None and b is not None and b < a - 0.005]
    unread = [i for i, (a, b) in enumerate(zip(before, now_used), 1) if a is None or b is None]
    if renewed:
        return [f"  reconcile (since the last reading, {previous.get('at', '?')}): key(s) {', '.join(map(str, renewed))} renewed their cycle in between (billed went down), so the interval cannot be compared; the next run compares from this reading"]
    if unread:
        return [f"  reconcile (since the last reading, {previous.get('at', '?')}): key(s) {', '.join(map(str, unread))} could not be read, so the interval is not compared"]
    billed = round(sum(b - a for a, b in zip(before, now_used)), 2)
    items = max(0.0, float(lifetime_items) - float(previous.get("items") or 0))
    ceiling = items * price
    delta_tol = 0.005 * 2 * len(now_used)                                                      # both readings are given to the cent: each can be half a cent off, so the difference of two readings per key can be a cent off
    verdict = "consistent (billed is at or under the ceiling, allowing the half cent each reading can be off by)" if billed <= items * price + delta_tol else "OVER the ceiling: something other than counted items was billed (start fees, compute, proxies), or the counters missed items"
    return [f"  reconcile (since the last reading, {previous.get('at', '?')}): Apify billed +${billed:.2f}; the counters added {items:g} item(s), at the highest item price ({price}) = ${ceiling:.3f} at most (readings are to the cent): {verdict}"]


def best_key_left(client):
    """Dollars left on the single key with the most (a call runs on ONE key, so this, not the total, is what a call can spend), or None when Apify does not say."""
    readings = client.usages() if hasattr(client, "usages") else [client.usage() if hasattr(client, "usage") else None]
    known = [max(0.0, r["limit"] - r["used"]) for r in readings if r is not None]
    return max(known) if known else None


_PASSTHROUGH_METHODS = frozenset({"close", "usage_note", "describe"})                      # FOLLOW-UP 73 item 6: harmless helpers only; a paid read is never on this list


class CappedApify:
    """F20 M16: the month's shared Apify item cap held in front of a pool that has no cap of its own. FOLLOW-UP 54: every read now names its FEATURE (apify_gateway): the feature
    spends its own monthly reserve first and borrows only from the shared surplus, so Collect cannot take Voice's or Acceptance's items. The hard total is still checked first."""

    def __init__(self, inner, used, cap, feature=None, usage=None, month="", today="", cap_source=None, configured_cap=None):
        from . import apify_gateway as GW
        self._inner, self._used, self.cap, self._spent = inner, float(used), int(cap), 0
        self.cap_source = cap_source                                                      # AUDIT-FIX C04: "live" (the cap the keys hold) or "configured" (no key could be read); None when built directly
        self._configured_cap = int(cap if configured_cap is None else configured_cap)     # AUDIT-FIX C04: the gateway still gets the CONFIGURED number (it labels it as the fallback and substitutes the live cap itself)
        self.feature = GW.canonical(feature)                                              # an unknown or missing feature is refused here, before any read can be asked
        self._usage, self._month, self._today, self.lines = usage, month, today, []
        GW.set_feature(self.feature)

    def __getattr__(self, name):
        """FOLLOW-UP 73 item 6: DATA of the wrapped pool (a count, a last error) passes through; a METHOD does not: `capped.run_actor(...)`, `capped.call(...)` and the like would reach a paid read around the cap, the gateway and the route ladder. Only `run` is a read, and `run` is defined above."""
        val = getattr(self._inner, name)
        if callable(val) and name not in _PASSTHROUGH_METHODS:
            raise ProviderConfigError(f"the Apify method {name!r} is not a capped read: only run() goes through the shared cap, the gateway and the route ladder; nothing was asked")
        return val

    def _decision(self, ask, record=True):
        from . import apify_gateway as GW
        if self._usage is None:
            return None
        usage = {"months": {self._month: dict(self._usage.get("months", {}).get(self._month, {}))}}
        usage["months"][self._month]["apify_items"] = self._used + self._spent
        usage["months"][self._month][f"apify_feat_{self.feature}_items"] = GW.feature_used(self._usage, self._month, self.feature) + self._spent
        extra = {} if record else {"record": False}                                        # a recording decision keeps the long-standing call shape; only a room query says it is not a read
        return GW.preflight(self.feature, ask, usage, self._month, self._today or f"{self._month}-01", None, self._configured_cap, **extra)

    def room(self):
        hard = max(0, int(self.cap - self._used - self._spent))
        d = self._decision(hard, record=False)                                           # FOLLOW-UP 74 item 9: asking how much ROOM is left is not a read: it adds no gateway step
        return hard if d is None else min(hard, d.allowed)

    def run(self, actor, payload, max_items=None, **kw):
        from . import apify_gateway as GW
        hard = max(0, int(self.cap - self._used - self._spent))
        if hard <= 0:
            raise ProviderConfigError(f"the month's shared Apify item cap is used up ({self._used + self._spent:g} of {self.cap}){cap_source_label(self.cap_source)}: no Apify read was made; the next route answers instead")
        if max_items is None or kw.get("max_cost_usd") is None:                              # FOLLOW-UP 72 item 6: no invented limit (it used to take the whole remaining cap and $1): a read states both, or it is refused here
            raise ProviderConfigError(f"the read of {actor} was refused: it did not declare {'max_items' if max_items is None else 'max_cost_usd'}; the shared cap is not a limit a read may take by default; nothing was run and nothing was spent")
        try:
            _cost = float(kw.get("max_cost_usd"))
        except (TypeError, ValueError):
            _cost = 0.0
        if not _cost > 0:                                                                      # FOLLOW-UP 73 item 6: a cost ceiling of 0, below 0 or not a number is no ceiling at all (NaN compares false too): refused, nothing spent
            raise ProviderConfigError(f"the read of {actor} was refused: max_cost_usd is {kw.get('max_cost_usd')!r}; a read needs a ceiling above zero and nothing was spent")
        if int(max_items) <= 0:                                                              # max_items=0 asks for nothing: it must never reach the actor (0 was read as 'no limit' and spent the whole remaining cap)
            raise ProviderConfigError(f"the read of {actor} was refused: max_items is {max_items}; a read of nothing is never started and nothing was spent")
        ask = int(max_items)
        d = self._decision(ask)
        allowed = hard if d is None else min(hard, d.allowed)
        if d is not None:
            self.lines.append(d.line)
        if allowed <= 0:
            raise ProviderConfigError(f"{d.line}")
        GW.set_feature(self.feature)
        if hasattr(self._inner, "_run_pool"):
            got = self._inner.run(actor, payload, max_items=min(ask, allowed), **kw)            # the pool walks the route ladder itself
        else:
            kw2 = dict(kw)
            cost = kw2.pop("max_cost_usd")                                                     # a single key: the same ladder walk here, so one key is judged exactly like five (the ceiling was checked above, never invented)
            got = _ladder_run(lambda a, p, **k: self._inner.run(a, p, **k, **kw2), actor, payload, min(ask, allowed), cost)
        n = len(got or [])
        self._spent += n
        if d is not None and n > d.from_reserve:
            GW.note_borrow(self.feature, n - d.from_reserve)
        return got


def cap_source_label(source):
    """AUDIT-FIX C04: which cap a hard check used, said in its line."""
    if source == "live":
        return " (the LIVE cap the keys hold)"
    if source == "configured":
        return " (the CONFIGURED cap: no Apify key could be read, so it is only the fallback)"
    return ""


def capped(apify, store, now, cap, feature):
    """The pool wrapped in the shared monthly cap and the feature's own reserve, or None when there is no pool. `feature` is mandatory (apify_gateway.FEATURES).
    AUDIT-FIX C04: `cap` is the CONFIGURED number; the hard check uses the LIVE cap the keys hold when they could be read (the configured one only as the fallback), like Collect's main loop already did.
    Reddit, Facebook Pages, footage and Voice reads were refused at the configured 3625 while the live keys held 5916."""
    if apify is None:
        return None
    from .research import Ledger
    from . import apify_gateway as GW
    usage = store.load_usage()
    try:
        cfg = GW.load_config()
        eff, src = GW.effective_cap(cap, usage, now[:7], now[:10], cfg) if cfg.get("enabled", True) else (int(cap), "configured")
    except Exception as exc:                                                               # noqa: BLE001 - an unreadable gateway file keeps the configured cap, said
        eff, src = int(cap), "configured"
        print(f"apify cap for {feature}: the gateway settings could not be read ({exc.__class__.__name__}); the configured cap stands")
    print(f"apify cap for {feature}: {eff} item(s){cap_source_label(src)}" + (f"; the configured {int(cap)} is only the fallback" if src == "live" else ""))
    return CappedApify(apify, Ledger(usage, now[:7]).month_used("apify_items"), eff, feature, usage, now[:7], now[:10], cap_source=src, configured_cap=cap)


def settle_items(apify, store, now, already=0, label="this step", feature=None):
    """F19 M13: charge the items an Apify pool read since `already` to the month's shared Apify counter (apify_items). The Collect step counted its own Meta Ads and TikTok reads, but the Facebook Pages, the Reddit posts and the
    footage reads spent real money and never moved the counter (Collect #85 spent $0.68 and the counter stayed at 1187/1200). Returns the line to print, or '' when nothing was read. A client without a count (a test double) charges nothing."""
    n = int(getattr(apify, "items_read", 0) or 0) - int(already)
    if n <= 0:
        return ""
    from .research import Ledger
    from . import apify_gateway as GW
    if feature:
        GW.set_feature(feature)
    ledger = Ledger(store.load_usage(), now[:7])
    ledger.charge("apify_items", n)
    store.save_usage(ledger.usage)
    return f"Apify items: {label} read {n}; the month's Apify counter is now {ledger.month_used('apify_items'):g}"
