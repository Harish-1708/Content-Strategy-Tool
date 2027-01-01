"""Stage 11: the search fallback. When the tool's own search (Serper) fails or has no key, a self-hosted SearXNG-compatible metasearch (RustXNG) can answer instead. It is OFF until its address is set
(RUSTXNG_URL, the owner's own host: nothing public is built in), it only ever reads public search results, and it returns the same {url, title} shape, so every caller (the story-bank refresh, the claim check, the
foundation) can use it without change. Its answer is a fallback, never a replacement: the primary is always asked first."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request


def searx_search(base_url, query, *, opener=None, limit=10):
    """The results of one query from a SearXNG-compatible endpoint (JSON format), as [{url, title}]. Raises on any problem so the caller can say why."""
    base = base_url.rstrip("/")
    if not base.startswith(("https://", "http://")):
        raise ValueError("the search fallback address must start with https:// or http://")
    url = f"{base}/search?{urllib.parse.urlencode({'q': query, 'format': 'json'})}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "KelsonResearchBot/1.0"})
    with (opener or urllib.request.urlopen)(req, timeout=20) as resp:                         # noqa: S310 - the owner's own configured host
        data = json.loads(resp.read().decode("utf-8", "replace"))
    return [{"url": r["url"], "title": r.get("title", "")} for r in (data.get("results") or []) if isinstance(r, dict) and r.get("url")][:limit]


def with_fallback(primary, base_url, *, notes=None, searcher=searx_search):
    """A search function that asks `primary` first and, if it is missing, fails or finds nothing, asks the fallback at `base_url`. With no base_url the primary is returned as it is."""
    if not base_url:
        return primary

    def search(query):
        if primary is not None:
            try:
                got = primary(query)
                if got:
                    return got
            except Exception as exc:                                                        # noqa: BLE001 - the primary failed: say so, then the fallback
                if notes is not None:
                    notes.append(f"search: the primary search failed ({type(exc).__name__}); the fallback was asked")
        try:
            return searcher(base_url, query)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            if notes is not None:
                notes.append(f"search: the fallback failed too ({type(exc).__name__})")
            return []
    return search


def configured(environ=None):
    return (environ if environ is not None else os.environ).get("RUSTXNG_URL", "").strip()


def ordered(providers, *, notes=None, say=print, num=10):
    """ANSWERS L5 (1 Jan 2027, Brief #80: the story-bank refresh asked ONLY Serper; Serper was at its cap, so all 12 searches failed with CapReached and not one page was read, while Tavily and SerpApi
    still had room and answered in Acceptance #74): one search function over `providers` ([(name, provider)] in the owner's order, research.yaml routing.web), each already wrapped in its own credit cap.
    The first provider that answers without an error ends the query (an empty answer too, so no second provider's credits are spent on it); one that is at its cap, out of credits or refuses its key is skipped for the REST of this run (it is not asked again for every query) and the next one is asked, with
    one plain line saying so; a provider that only failed this once is still asked next time. It returns the same [{url, title}] shape. With every provider used up it raises the last error, so the caller
    still counts and names the failure exactly as before. With no provider it returns None (no search in this run, as before)."""
    chain = [(str(n), p) for n, p in (providers or []) if p is not None]
    if not chain:
        return None
    from .providers import AuthError, QuotaError
    spent = {}

    def search(query):
        last = None
        for name, prov in chain:
            if name in spent:
                continue
            try:
                got = prov.search(query, num=num)
            except (QuotaError, AuthError) as exc:                                          # CapReached is a QuotaError: at its cap, nothing was asked
                spent[name] = type(exc).__name__
                last = exc
                line = f"search: {name} cannot answer in this run ({type(exc).__name__}: {str(exc)[:160]}); the next search provider in research.yaml's order is asked instead"
                if notes is not None:
                    notes.append(line)
                if say:
                    say(line)
                continue
            except Exception as exc:                                                        # noqa: BLE001 - one failed search: the next provider answers this query, this one is asked again next time
                last = exc
                continue
            return [{"url": r.url, "title": r.title} for r in (got or []) if getattr(r, "url", "")]          # an answer, even an empty one, ends the query: no second provider's credits are spent on it
        if last is not None:
            raise last
        return []
    search.spent = spent
    return search
