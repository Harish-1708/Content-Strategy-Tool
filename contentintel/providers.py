"""Search providers behind one small interface: Serper.dev, Tavily and SerpApi.

Each adapter turns a query into a list of Result objects and knows what a search costs in
credits. Network access goes through an injectable `http` function so tests never touch the
internet. API keys are never written into errors or logs.
"""
import json
import re
import time
from dataclasses import dataclass

import requests

RECENCY = ("day", "week", "month", "year")
_TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
_QUOTA_WORDS = ("not enough credits", "run out of searches", "out of searches", "usage limit",
                "quota", "exceeds your plan", "out of credits", "plan's set")


WORLDWIDE = ("worldwide", "all", "any", "global")


def search_country(country):
    """The two-letter code to send to a search service, or None for worldwide (no country is sent). Google itself has
    no 'worldwide' market: without a code its results lean towards its default market, so a truly wide search
    names several countries (one search each)."""
    if not country or str(country).strip().lower() in WORLDWIDE:
        return None
    return str(country).strip().lower()


class ProviderError(Exception):
    """A search failed; another provider may still answer."""


class ProviderConfigError(ProviderError):
    """Our own request cannot be accepted as it is configured. Nothing was run and nothing was spent; the provider is not at fault."""


class AuthError(ProviderError):
    """The key was rejected. Do not use this provider again in this run."""


class QuotaError(ProviderError):
    """The provider is out of credits. Do not use it again in this run."""


@dataclass(frozen=True)
class Result:
    rank: int
    title: str
    url: str
    snippet: str = ""
    date: str = None

    def to_dict(self):
        return {"rank": self.rank, "title": self.title, "url": self.url,
                "snippet": self.snippet, "date": self.date}


def default_http(method, url, *, params=None, json_body=None, headers=None, timeout=30):
    resp = requests.request(method, url, params=params, json=json_body, headers=headers,
                            timeout=timeout)
    try:
        body = resp.json()
    except ValueError:
        body = resp.text
    return resp.status_code, body, resp.headers.get("Retry-After")


def _shape(body):
    """What an answer contained, for diagnosing 'no results': key names with list lengths."""
    if not isinstance(body, dict):
        return type(body).__name__
    return ", ".join(f"{k} ({len(v)})" if isinstance(v, list) else k for k, v in body.items())


class Provider:
    name = ""
    label = ""
    env_var = ""
    kinds = ("web", "news")

    def __init__(self, api_key, http=None, sleep=None):
        self.api_key = api_key
        self.http = http or default_http
        self.sleep = sleep or time.sleep
        self.last_note = ""          # what the most recent answer contained (never the key)
        self.last_spent = None       # AUDIT-FIX L15: credits the most recent search really spent, when the provider knows it (None: its cost() is the truth)

    # -- shared plumbing ---------------------------------------------------------------
    def _clean(self, text):
        text = str(text)
        return text.replace(self.api_key, "***") if self.api_key else text

    def _call(self, method, url, *, params=None, json_body=None, headers=None, timeout=30, ok=(200,), stop=()):
        last = "no response"
        for attempt in range(3):
            try:
                status, body, retry_after = self.http(
                    method, url, params=params, json_body=json_body, headers=headers,
                    timeout=timeout)
            except Exception as exc:                      # network problem
                last = f"network error ({exc.__class__.__name__})"
                self.sleep(2 ** attempt)
                continue
            if status in ok:
                self.last_note = "response contained: " + _shape(body)
                return body
            text = body if isinstance(body, str) else json.dumps(body)
            low = text.lower()
            if status in (401, 403):
                raise AuthError(f"{self.label} rejected the API key (HTTP {status})")
            if status in (402, 432, 433) or any(w in low for w in _QUOTA_WORDS):
                raise QuotaError(f"{self.label} is out of credits (HTTP {status})")
            if status in stop:
                raise ProviderError(f"{self.label}: HTTP {status}: not repeated (repeating it could run, and charge for, the same job again)")
            if status == 429 or status >= 500:
                last = f"HTTP {status}"
                wait = int(retry_after) if str(retry_after or "").isdigit() else 2 ** attempt
                self.sleep(min(wait, 30))
                continue
            raise ProviderError(f"{self.label}: HTTP {status}: {self._clean(text)[:200]}")
        raise ProviderError(f"{self.label}: gave up after retries ({last})")

    # -- interface ---------------------------------------------------------------------
    def cost(self, kind="web", depth="basic"):
        return 1

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        raise NotImplementedError

    def remaining(self):
        """Credits the provider says are left, or None if it does not say."""
        return None


def spent_credits(provider, cost):
    """AUDIT-FIX L15: the credits one finished search really spent: what the provider counted (Serper's retry without the region and date filters is a second credit), never less than its listed cost."""
    real = getattr(provider, "last_spent", None)
    return max(cost, real) if isinstance(real, (int, float)) and not isinstance(real, bool) else cost


class SerperDev(Provider):
    name = "serper_dev"
    label = "Serper.dev"
    env_var = "SERPER_API_KEY"
    base = "https://google.serper.dev"

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        body = {"q": query, "num": min(num, 10)}
        if search_country(country):
            body["gl"] = search_country(country)
        if recency:
            body["tbs"] = _TBS[recency]
        path = "/news" if kind == "news" else "/search"
        if getattr(self, "key_name", None) and not isinstance(self, SerperPool):
            _SERPER_ACTIVE.split, _SERPER_ACTIVE.last_key = {}, self.key_name                          # ANSWERS-4: a single key's credits are recorded under its own secret name
        headers = {"X-API-KEY": self.api_key, "Content-Type": "application/json"}
        self.last_spent = 0                                                                         # AUDIT-FIX L15: every answered POST costs one Serper credit, so the count is kept here and the ledger is charged what was really spent
        data = self._call("POST", self.base + path, json_body=body, headers=headers)
        self.last_spent = 1
        key = "news" if kind == "news" else "organic"
        items = [i for i in (data.get(key, []) if isinstance(data, dict) else []) if isinstance(i, dict) and i.get("link")]
        if not items and kind != "news" and (body.get("gl") or body.get("tbs")):                 # Acceptance #16: the web search answered with nothing usable while the news search with the same key worked: ask again without the region and date filters
            plain = {"q": query, "num": min(num, 10)}
            data = self._call("POST", self.base + path, json_body=plain, headers=headers)
            self.last_spent = 2                                                                     # AUDIT-FIX L15: the second ask is a second credit
            items = [i for i in (data.get(key, []) if isinstance(data, dict) else []) if isinstance(i, dict) and i.get("link")]
        if not items and kind != "news" and isinstance(data, dict):                                 # still no organic results: the other blocks of the answer that carry a link
            extra = []
            box = data.get("answerBox") if isinstance(data.get("answerBox"), dict) else {}
            if box.get("link"):
                extra.append({"title": box.get("title", ""), "link": box["link"], "snippet": box.get("snippet") or box.get("answer", "")})
            kg = data.get("knowledgeGraph") if isinstance(data.get("knowledgeGraph"), dict) else {}
            if kg.get("website"):
                extra.append({"title": kg.get("title", ""), "link": kg["website"], "snippet": kg.get("description", "")})
            for q in (data.get("peopleAlsoAsk") or [])[:3]:
                if isinstance(q, dict) and q.get("link"):
                    extra.append({"title": q.get("title") or q.get("question", ""), "link": q["link"], "snippet": q.get("snippet", "")})
            items = extra
            if not items:
                print(f"serper: the web search answered with no results (the answer held: {', '.join(sorted(data))[:120] or 'nothing'})")
        return [Result(rank=int(i.get("position") or n), title=i.get("title", ""),
                       url=i.get("link", ""), snippet=i.get("snippet", ""), date=i.get("date"))
                for n, i in enumerate(items, start=1)]


# ---- ANSWERS-4: several Serper.dev keys (SERPER_API_KEY, _2, _3, _4), rotated like the Apify keys --------------------------------------
SERPER_KEY_NAMES = ("SERPER_API_KEY", "SERPER_API_KEY_2", "SERPER_API_KEY_3", "SERPER_API_KEY_4")      # ANSWERS-4: owner added keys 2-4 on 2026-12-22 (4 keys in all)
import threading as _threading
_SERPER_ACTIVE = _threading.local()                                                                    # ANSWERS-4: which key(s) the LAST Serper search of this thread spent its credits on, read by the ledger's charge


def serper_keys(env):
    """ANSWERS-4: [(secret name, key)] for every Serper.dev key set in `env`, in name order; the same key under two names counts once. Values are never printed."""
    out, seen = [], set()
    for n in SERPER_KEY_NAMES:
        k = str(env.get(n) or "").strip()
        if k and k not in seen:
            seen.add(k)
            out.append((n, k))
    return out


def serper_key_used(usage, month, names, name):
    """ANSWERS-4: (credits this month, credits over the key's lifetime) of ONE key. The shared count (serper_dev) is the truth; a key's own record is kept in usage['serper_keys']. The FIRST key is the remainder
    (shared count minus what the other keys recorded), so the credits counted before rotation existed stay on SERPER_API_KEY, where they were spent."""
    rec = (usage.get("serper_keys") or {}) if isinstance(usage, dict) else {}

    def own(n):
        r = rec.get(n) or {}
        return float((r.get("months") or {}).get(month, 0) or 0), float(r.get("lifetime", 0) or 0)
    first = SERPER_KEY_NAMES[0]
    if name != first:
        return own(name)
    tot_m = float(((usage.get("months") or {}).get(month) or {}).get("serper_dev", 0) or 0)
    tot_l = float((usage.get("lifetime") or {}).get("serper_dev", 0) or 0)
    others = [own(n) for n in set(SERPER_KEY_NAMES) | set(names or ()) | set(rec) if n != first]
    return max(0.0, tot_m - sum(o[0] for o in others)), max(0.0, tot_l - sum(o[1] for o in others))


def charge_serper_keys(usage, month, credits, day=None):
    """ANSWERS-4: put `credits` (already charged to the ONE shared serper_dev count) on the key(s) that really spent them in this thread's last search, with the day as first/last used. Never raises."""
    try:
        split = dict(getattr(_SERPER_ACTIVE, "split", None) or {})
        if not split or abs(sum(split.values()) - credits) > 1e-9:
            split = {getattr(_SERPER_ACTIVE, "last_key", None) or SERPER_KEY_NAMES[0]: credits}
        from datetime import datetime, timezone
        day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        keys = usage.setdefault("serper_keys", {})
        for n, c in split.items():
            if not c:
                continue
            r = keys.setdefault(n, {})
            m = r.setdefault("months", {})
            m[month] = round(float(m.get(month, 0) or 0) + c, 4)
            r["lifetime"] = round(float(r.get("lifetime", 0) or 0) + c, 4)
            r.setdefault("first", day)
            r["last"] = day
    except Exception:                                                                                  # noqa: BLE001 - a per-key record never stops a search being counted on the shared total
        pass


def serper_key_lines(usage, month, caps, names, skipped=None, served=None):
    """ANSWERS-4: one line per Serper.dev key (NAME only): its credits this month against its own share, over its lifetime against its own cap, first/last day used, and whether this run skipped it;
    then the combined line (the cap that really stops searching). `caps` is research.yaml providers.serper_dev (PER KEY)."""
    names = list(names or ())
    if not names:
        return ["serper keys: no Serper.dev key is set in this run (SERPER_API_KEY .. SERPER_API_KEY_4)"]
    rec = (usage.get("serper_keys") or {}) if isinstance(usage, dict) else {}
    out = []
    for n in names:
        mu, lu = serper_key_used(usage, month, names, n)
        r = rec.get(n) or {}
        dates = f"first used {r['first']}, last used {r['last']}" if r.get("first") else ("counted before per-key records began" if n == SERPER_KEY_NAMES[0] and lu else "not used yet")
        life = "" if caps.lifetime_cap is None else f", lifetime {lu:g} of {caps.lifetime_cap:g}"
        state = f"; SKIPPED for the rest of this run ({(skipped or {})[n]})" if n in (skipped or {}) else ""
        this = f"; this run {served[n]:g}" if served and served.get(n) else ""
        out.append(f"serper key {n}: this month ({month}) {mu:g} of its {caps.monthly_cap:g} share{life}; {dates}{this}{state}")
    k = len(names)
    tot_m = float(((usage.get("months") or {}).get(month) or {}).get("serper_dev", 0) or 0)
    tot_l = float((usage.get("lifetime") or {}).get("serper_dev", 0) or 0)
    life = "" if caps.lifetime_cap is None else f", lifetime {tot_l:g} of {caps.lifetime_cap * k:g}"
    out.append(f"serper keys combined: {k} key(s); this month {tot_m:g} of {caps.monthly_cap * k:g}{life} (research.yaml providers.serper_dev is PER KEY and summed; a key past its own share borrows from the others, searching stops only at the combined cap or when every key is spent)")
    return out


_SERPER_POOLS = []                                                                                    # ANSWERS-4: the pools this process built, for the end-of-run per-key lines


class SerperPool(SerperDev):
    """ANSWERS-4: several Serper.dev keys behind ONE provider (name serper_dev, so every cap, ledger line and route is unchanged). Each search goes to a key with room under its OWN monthly share and lifetime cap (key order);
    when none has, a key with lifetime room left lends (borrowing: searching never pauses while the combined credit remains). A key that answers 'out of credits' or rejects the key is SKIPPED for the rest of the run and
    the next key answers the same search; only when every key is spent is a QuotaError raised (so a source breaker trips only then). Every credit is charged to the one shared count (a retry counts 2, AUDIT-FIX L15) and
    recorded on the key that spent it. Key NAMES only are ever printed."""

    def __init__(self, keys, http=None, sleep=None, say=print):
        self.keys = list(keys)                                                                         # [(name, key)]
        super().__init__(self.keys[0][1], http=http, sleep=sleep)
        self.say = say
        self.key_count = len(self.keys)
        self.skipped = {}                                                                              # name -> why, for the rest of this run
        self.served = {}                                                                               # name -> credits this run
        self.lent = set()
        self.usage_fn = None                                                                           # set by research (the live ledger's usage) so a key is chosen by its own room
        self.month = None
        self.key_caps = None                                                                           # research.yaml providers.serper_dev (per key)
        _SERPER_POOLS.append(self)

    def _clean(self, text):
        text = str(text)
        for _n, k in self.keys:
            text = text.replace(k, "***")
        return text

    def _order(self):
        live = [(n, k) for n, k in self.keys if n not in self.skipped]
        usage = self.usage_fn() if callable(self.usage_fn) else None
        caps = self.key_caps
        if not usage or caps is None:
            return live
        from datetime import datetime, timezone
        month = self.month or datetime.now(timezone.utc).strftime("%Y-%m")
        names = [n for n, _ in self.keys]
        own, lend = [], []
        for n, k in live:
            mu, lu = serper_key_used(usage, month, names, n)
            life_room = float("inf") if caps.lifetime_cap is None else caps.lifetime_cap - lu
            if life_room < 1:
                continue                                                                               # its own lifetime cap is reached: never asked (research.yaml keeps a little back on every key)
            (own if caps.monthly_cap - mu >= 1 else lend).append((life_room, n, k))
        lend.sort(key=lambda t: -t[0])
        for _room, n, _k in lend[:1]:
            if not own and n not in self.lent:
                self.lent.add(n)
                self.say(f"serper: every key has used its monthly share of {caps.monthly_cap:g}; {n} lends from its lifetime room (borrowing across keys; the combined cap still decides)")
        return [(n, k) for _r, n, k in own] + [(n, k) for _r, n, k in lend]

    def search(self, query, **kw):
        order = self._order()
        split = {}
        _SERPER_ACTIVE.split = split
        for n, k in order:
            self.api_key = k
            try:
                got = SerperDev.search(self, query, **kw)
            except (AuthError, QuotaError) as exc:
                spent = self.last_spent if isinstance(self.last_spent, (int, float)) and self.last_spent else 0
                if spent:
                    split[n] = split.get(n, 0) + spent
                self.skipped[n] = "out of credits" if isinstance(exc, QuotaError) else "key refused"
                rest = [m for m, _ in order if m not in self.skipped]
                self.say(f"serper: key {n} {self.skipped[n]} - skipped for the rest of this run; " + (f"the next key ({rest[0]}) answers" if rest else "no other key is left"))
                continue
            except ProviderError:
                spent = self.last_spent if isinstance(self.last_spent, (int, float)) and self.last_spent else 0
                if spent:
                    split[n] = split.get(n, 0) + spent
                self.last_spent = sum(split.values())
                _SERPER_ACTIVE.last_key = n
                raise
            split[n] = split.get(n, 0) + (self.last_spent or 0)
            self.served[n] = self.served.get(n, 0) + (self.last_spent or 0)
            self.last_spent = sum(split.values())
            _SERPER_ACTIVE.last_key = n
            return got
        self.last_spent = sum(split.values())
        why = "; ".join(f"{n}: {w}" for n, w in self.skipped.items()) or "no key has room under its own lifetime cap"
        raise QuotaError(f"{self.label}: every key is spent ({why})")


def build_serper(env, http=None, sleep=None):
    """ANSWERS-4: None with no key; the plain Serper.dev provider with one key; a SerperPool with more (the same key twice counts once)."""
    keys = serper_keys(env)
    if not keys:
        return None
    if len(keys) == 1:
        p = SerperDev(keys[0][1], http=http, sleep=sleep)
        p.key_name = keys[0][0]
        return p
    return SerperPool(keys, http=http, sleep=sleep)


def print_serper_keys(store=None, caps=None, month=None):
    """ANSWERS-4: the per-key lines, printed when the run ends, only when a Serper key pool was built in this process (a run that never searched prints nothing)."""
    if not any(p.served or p.skipped for p in _SERPER_POOLS):
        return []                                                                                      # a pool that never searched in this run prints nothing
    try:
        from datetime import datetime, timezone
        month = month or datetime.now(timezone.utc).strftime("%Y-%m")
        if store is None:
            from .store import Store
            store = Store("data")
        if caps is None:
            from . import research as _R
            caps = _R._caps_from("research.yaml")["serper_dev"]
        pool = _SERPER_POOLS[-1]
        skipped, served = {}, {}
        for p in _SERPER_POOLS:
            skipped.update(p.skipped)
            for n, c in p.served.items():
                served[n] = served.get(n, 0) + c
        lines = serper_key_lines(store.load_usage(), month, caps, [n for n, _ in pool.keys], skipped, served)
    except Exception as exc:                                                                           # noqa: BLE001 - a report line never fails a run
        lines = [f"serper keys: could not be read ({exc.__class__.__name__})"]
    for ln in lines:
        print(ln)
    return lines


class Tavily(Provider):
    name = "tavily"
    label = "Tavily"
    env_var = "TAVILY_API_KEY"
    base = "https://api.tavily.com"

    def cost(self, kind="web", depth="basic"):
        return 2 if depth == "advanced" else 1

    def _auth(self):
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        body = {"query": query, "max_results": min(num, 20),
                "search_depth": "advanced" if depth == "advanced" else "basic",
                "topic": "news" if kind == "news" else "general"}
        if recency:
            body["time_range"] = recency
        data = self._call("POST", self.base + "/search", json_body=body, headers=self._auth())
        items = data.get("results", []) if isinstance(data, dict) else []
        return [Result(rank=n, title=i.get("title", ""), url=i.get("url", ""),
                       snippet=i.get("content", ""), date=i.get("published_date"))
                for n, i in enumerate(items, start=1) if i.get("url")]

    def remaining(self):
        data = self._call("GET", self.base + "/usage", headers=self._auth())
        if not isinstance(data, dict):
            return None
        key, acct = data.get("key") or {}, data.get("account") or {}
        if key.get("limit") is not None and key.get("usage") is not None:
            return key["limit"] - key["usage"]
        if acct.get("plan_limit") is not None and acct.get("plan_usage") is not None:
            return acct["plan_limit"] - acct["plan_usage"]
        return None


class SerpApi(Provider):
    name = "serpapi"
    label = "SerpApi"
    env_var = "SERPAPI_API_KEY"
    base = "https://serpapi.com"

    def _interpret(self, data):
        """SerpApi reports problems inside a 200 response."""
        if isinstance(data, dict) and data.get("error"):
            message = str(data["error"])
            low = message.lower()
            if "run out of searches" in low or "out of searches" in low:
                raise QuotaError(f"{self.label} is out of searches")
            if "invalid api key" in low:
                raise AuthError(f"{self.label} rejected the API key")
            if "hasn't returned any results" in low or "no results" in low:
                self.last_note = "SerpApi said: " + self._clean(message)[:90]
                return {}
            raise ProviderError(f"{self.label}: {self._clean(message)[:200]}")
        return data if isinstance(data, dict) else {}

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        params = {"engine": "google", "q": query, "num": min(num, 10), "api_key": self.api_key}
        if kind == "news":
            params["tbm"] = "nws"
        if search_country(country):
            params["gl"] = search_country(country)
        if recency:
            params["tbs"] = _TBS[recency]
        data = self._interpret(self._call("GET", self.base + "/search.json", params=params))
        items = data.get("news_results" if kind == "news" else "organic_results", [])
        return [Result(rank=int(i.get("position") or n), title=i.get("title", ""),
                       url=i.get("link", ""), snippet=i.get("snippet", ""), date=i.get("date"))
                for n, i in enumerate(items, start=1) if i.get("link")]

    def remaining(self):
        data = self._interpret(self._call("GET", self.base + "/account",
                                          params={"api_key": self.api_key}))
        for key in ("total_searches_left", "plan_searches_left"):
            if data.get(key) is not None:
                return data[key]
        return None


_EXA_LIMIT = re.compile(r"\b429\b|rate[ _-]?limit|too many requests|\bquota\b|(?:usage|request|daily|monthly|free)[ _-]+limit|(?:out of|insufficient|exhausted).{0,20}credits?", re.I)


def parse_exa_blocks(text):
    """Exa's hosted search answers in blocks: Title:, URL:, Published:, Author:, then the text. Returns [Result]."""
    results = []
    for block in re.split(r"\n(?=Title: )", "\n" + str(text or "").strip()):
        block = block.strip()
        if not block.startswith("Title:"):
            continue
        fields, body = {}, []
        for line in block.splitlines():
            m = re.match(r"^(Title|URL|Published|Author):\s*(.*)$", line)
            if m and not body:
                fields[m.group(1).lower()] = m.group(2).strip()
            elif line.strip() not in ("Highlights:", "Text:"):
                body.append(line)
        if fields.get("url"):
            published = fields.get("published")
            results.append(Result(rank=len(results) + 1, title=fields.get("title", ""), url=fields["url"], snippet=" ".join(" ".join(body).split())[:300],
                                  date=None if published in (None, "", "N/A") else published))
    return results


class Exa(Provider):
    """Exa's search API (an API key; new accounts get free credits and the free tier renews monthly; when credits end it answers 402 and stops)."""
    name = "exa"
    label = "Exa"
    env_var = "EXA_API_KEY"
    base = "https://api.exa.ai"

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        body = {"query": query, "numResults": min(num, 10), "type": "auto"}          # no page contents are requested: they are billed separately
        if kind == "news":
            body["category"] = "news"
        if recency:
            from datetime import datetime, timedelta, timezone
            days = {"day": 1, "week": 7, "month": 30, "year": 365}[recency]
            body["startPublishedDate"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        data = self._call("POST", self.base + "/search", json_body=body, headers={"x-api-key": self.api_key, "Content-Type": "application/json"})
        items = data.get("results", []) if isinstance(data, dict) else []
        return [Result(rank=n, title=i.get("title") or "", url=i.get("url", ""), snippet=" ".join(str(i.get("text") or i.get("summary") or "").split())[:300],
                       date=i.get("publishedDate")) for n, i in enumerate(items, start=1) if i.get("url")]


def _mcp_messages(raw):
    """Every JSON message in an MCP answer, last first: the lines of a server-sent-event stream ('data: {...}', with or without the space), a bare JSON body, or several JSON objects one after another. An answer in none of these shapes gives none."""
    text = str(raw or "").strip().lstrip("\ufeff")
    candidates = [ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("data:")]
    candidates += [text] + [ln.strip() for ln in text.splitlines() if ln.strip().startswith("{")]
    out = []
    for c in reversed(candidates):
        try:
            obj = json.loads(c)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


class ExaMcp(Provider):
    """Exa's free hosted search (no key; third-party service, public queries only). Ideas and the answer format follow Agent-Reach's web channel."""
    name = "exa_mcp"
    label = "Exa (free hosted search)"
    env_var = "EXA_MCP"                 # no key: set EXA_MCP=on (the workflows do) to use it, like any other provider's secret being present
    base = "https://mcp.exa.ai/mcp"

    def _clean(self, text):
        return str(text)                # there is no secret to hide, and "on" must not be replaced inside ordinary words

    def _read_answer(self, raw):
        """The JSON-RPC message of an answer (the one that carries a result or an error), or a ProviderError that says what the answer looked like: Acceptance #22 and #23 only said 'the answer could not be read'."""
        for obj in _mcp_messages(raw):
            if "result" in obj or "error" in obj:
                return obj
        began = " ".join(str(raw)[:140].split())
        raise ProviderError(f"{self.label}: the answer could not be read ({len(str(raw))} characters, it began: {began!r})") from None

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "web_search_exa", "arguments": {"query": query, "numResults": min(num, 10)}}}
        raw = self._call("POST", self.base, json_body=body, headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        msg = raw
        if isinstance(raw, str):
            msg = self._read_answer(raw)
        if not isinstance(msg, dict):
            raise ProviderError(f"{self.label}: unexpected answer")
        if msg.get("error"):
            text = str((msg["error"] or {}).get("message", msg["error"]))
            if _EXA_LIMIT.search(text):
                raise QuotaError(f"{self.label}: its free limit was reached ({self._clean(text)[:120]})")
            raise ProviderError(f"{self.label}: {self._clean(text)[:200]}")
        result = msg.get("result") or {}
        text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        if result.get("isError"):
            if _EXA_LIMIT.search(text):
                raise QuotaError(f"{self.label}: its free limit was reached")
            raise ProviderError(f"{self.label}: {self._clean(text)[:200]}")
        found = parse_exa_blocks(text)
        if not found:
            raise ProviderError(f"{self.label}: returned nothing that could be read as search results")
        return found[:num]


class AgentReachSearch(Provider):
    """Search on one Agent-Reach channel offered to general research like any other search provider. Reddit goes through OpenCLI and a browser a person has logged in to, on a machine the owner controls, so it
    is built only when AGENT_REACH_SEARCH is on and the run is not on a hosted runner. YouTube goes through yt-dlp, which needs no login, so it is built wherever AGENT_REACH_SEARCH is on (YouTube may bot-check a
    data-centre address; that is reported, not worked around). Keyless: there is no secret to hide."""
    channel = ""
    needs_browser = True                 # Reddit goes through OpenCLI and a logged-in browser; YouTube (yt-dlp) does not
    env_var = "AGENT_REACH_SEARCH"
    kinds = ("web",)

    def __init__(self, api_key="on", http=None, sleep=None, cli=None):
        super().__init__(api_key, http=http, sleep=sleep)
        self.cli = cli

    @classmethod
    def unavailable_reason(cls, env, which=None):
        """Why this channel cannot run on this machine, in plain words ('' when it can). The browser-based channel needs OpenCLI installed (and, if the owner turned that guard on, not a hosted runner)."""
        if not cls.needs_browser:
            return ""
        import shutil

        from . import agent_reach_instagram as AR
        if AR.hosted_runner(env):
            return f"cannot run on a GitHub-hosted runner: it needs OpenCLI and a browser logged in to {AR.site_name(cls.channel)}, which must stay on a machine you control"
        if not (which or shutil.which)(env.get("OPENCLI_BIN", "opencli")):
            return f"cannot run: OpenCLI is not installed on this machine (it needs a browser logged in to {AR.site_name(cls.channel)}, on a machine you control)"
        return ""

    def _clean(self, text):
        return str(text)

    def search(self, query, *, kind="web", num=10, country=None, recency=None, depth="basic"):
        import os

        from . import agent_reach_instagram as AR
        from . import contract as K
        if self.cli is not None:
            cli = self.cli
        elif self.channel == "youtube":                                  # Agent-Reach's YouTube channel is yt-dlp
            from .ytdlp_youtube import YtDlpYouTube
            cli = YtDlpYouTube()
        else:
            cli = AR.OpenCLI(os.environ.get("OPENCLI_BIN", "opencli"), site=self.channel, environ=os.environ)
        try:
            rows = AR.rows_from(cli.call(["search", query, "--limit", num]))
        except K.Failure as exc:
            cls = AuthError if exc.code == K.NEED_LOGIN else ProviderError
            raise cls(f"{self.label}: {exc.code}: {exc}") from None
        out = []
        for raw in rows[:num]:
            url = str(AR._pick(raw, "url", "link", "webpage_url") or "")
            title = str(AR._pick(raw, "title", "name", "text") or "")
            if url.startswith("http") and (title or url):
                out.append(Result(rank=len(out) + 1, title=title[:200], url=url, snippet=str(AR._pick(raw, "description", "content", "selftext", "body", "text") or "")[:400]))
        self.last_note = f"{len(out)} result(s) through {self.channel}"
        return out


class AgentReachReddit(AgentReachSearch):
    name, label, channel = "agent_reach_reddit", "Reddit search (Agent-Reach)", "reddit"


class AgentReachYouTube(AgentReachSearch):
    name, label, channel = "agent_reach_youtube", "YouTube search (Agent-Reach, yt-dlp)", "youtube"
    needs_browser = False


PROVIDER_CLASSES = (SerperDev, Tavily, SerpApi, Exa, ExaMcp, AgentReachReddit, AgentReachYouTube)
PROVIDER_NAMES = tuple(c.name for c in PROVIDER_CLASSES)


def agent_reach_search_missing(env, built, which=None):
    """{('web_search', name): the true reason} for an Agent-Reach search provider the owner opted in to that cannot run here, so an acceptance run skips it with that reason instead of failing it."""
    out = {}
    for cls in PROVIDER_CLASSES:
        if issubclass(cls, AgentReachSearch) and cls.name not in built and (env.get(cls.env_var) or "").strip().lower() in ("on", "1", "true", "yes"):
            reason = cls.unavailable_reason(env, which)
            if reason:
                out[("web_search", cls.name)] = reason
    return out


def build_providers(env, http=None, sleep=None, which=None):
    """Providers whose API key is present in `env` (a mapping such as os.environ). An Agent-Reach channel is built only when the owner opted in AND it can run here (the browser-based one needs OpenCLI)."""
    found = {}
    for cls in PROVIDER_CLASSES:
        key = (env.get(cls.env_var) or "").strip()
        if cls is SerperDev:
            pool = build_serper(env, http=http, sleep=sleep)                                          # ANSWERS-4: every Serper key set (SERPER_API_KEY .. _4) behind the one serper_dev provider
            if pool is not None:
                found[cls.name] = pool
            continue
        if issubclass(cls, AgentReachSearch):
            if key.lower() in ("on", "1", "true", "yes") and not cls.unavailable_reason(env, which):
                found[cls.name] = cls(key, http=http, sleep=sleep)
        elif key:
            found[cls.name] = cls(key, http=http, sleep=sleep)
    return found
