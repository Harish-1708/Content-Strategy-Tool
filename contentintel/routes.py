"""Fallback routes per platform (F29 5.2). One platform, an ORDERED list of ways to read it; the first that returns something is used, every one that was tried is recorded, and when none returns anything the result SAYS so (ok False, with each route's reason): a read never silently returns nothing.

The two official-API routes are written here against the documented shapes and take their HTTP function as an argument, so they run under test without a network. Neither has been run live from this workspace (it cannot reach Google or Facebook):
  meta_ad_library_api   needs the secret META_AD_LIBRARY_TOKEN (a Facebook Graph API access token; the Ad Library API needs an identity-confirmed developer account) 
  youtube_uploads       needs the secret YOUTUBE_API_KEY (a Google Cloud API key with YouTube Data API v3 switched on; the free daily quota is 10,000 units, a channel's uploads list costs 1 unit a page)
Without its secret a route is reported as 'not set up' and the next route runs; it never asks for a refreshed cookie instead."""
import json
import os
import urllib.parse

GRAPH = "https://graph.facebook.com/v21.0/ads_archive"
YT = "https://www.googleapis.com/youtube/v3"
META_FIELDS = "id,page_id,page_name,ad_creation_time,ad_creative_bodies,ad_creative_link_titles,ad_snapshot_url,publisher_platforms"


def _json(get, url):
    status, body = get(url)
    if status != 200:
        raise RuntimeError(f"HTTP {status}: " + str(body)[:160].replace("\n", " "))
    return json.loads(body) if isinstance(body, (str, bytes)) else body


def meta_ad_library_api(get, token, term, country="US", limit=50):
    """Ads from the official Ad Library API: [{id, page, text, started, snapshot}]. Raises when the token is missing or the API refuses."""
    if not token:
        raise LookupError("not set up: META_AD_LIBRARY_TOKEN is not in the repository secrets")
    q = urllib.parse.urlencode({"search_terms": term, "ad_reached_countries": f'["{country}"]', "ad_active_status": "ALL", "fields": META_FIELDS, "limit": min(int(limit), 100), "access_token": token})
    data = _json(get, GRAPH + "?" + q)
    if "error" in data:
        raise RuntimeError("the Ad Library API refused: " + str((data["error"] or {}).get("message", ""))[:160])
    return [{"id": a.get("id"), "page": a.get("page_name"), "text": " ".join(a.get("ad_creative_bodies") or [])[:500], "started": a.get("ad_creation_time"), "snapshot": a.get("ad_snapshot_url")} for a in data.get("data", [])]


def youtube_uploads(get, key, channel_id, limit=50):
    """A channel's latest uploads from the official Data API: [{id, title, published}]. Raises when the key is missing or the API refuses."""
    if not key:
        raise LookupError("not set up: YOUTUBE_API_KEY is not in the repository secrets")
    ch = _json(get, f"{YT}/channels?part=contentDetails&id={urllib.parse.quote(channel_id)}&key={key}")
    items = ch.get("items") or []
    if not items:
        raise RuntimeError("the API knows no channel with that id")
    playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    data = _json(get, f"{YT}/playlistItems?part=snippet&maxResults={min(int(limit), 50)}&playlistId={playlist}&key={key}")
    return [{"id": (i.get("snippet", {}).get("resourceId") or {}).get("videoId"), "title": i.get("snippet", {}).get("title"), "published": i.get("snippet", {}).get("publishedAt")} for i in data.get("items", [])]


def read_with_fallback(platform, routes):
    """routes: [(name, zero-argument function returning a list)], best first. Returns {platform, ok, route, items, tried:[(name, outcome)], summary}. The summary line is meant to be printed in the run summary, always."""
    tried, items, used = [], [], ""
    for name, fn in routes:
        try:
            got = fn()
        except LookupError as exc:
            tried.append((name, str(exc)))
            continue
        except Exception as exc:                                                              # noqa: BLE001 - a failing route is recorded and the next one runs
            tried.append((name, f"failed: {exc.__class__.__name__}: {str(exc)[:120]}"))
            continue
        if got:
            tried.append((name, f"{len(got)} item(s)"))
            items, used = got, name
            break
        tried.append((name, "returned nothing"))
    ok = bool(used)
    steps = "; ".join(f"{n}: {o}" for n, o in tried) or "no route is configured"
    if ok:
        first = tried[0][0] == used
        summary = f"{platform}: read through {used}" + ("" if first else f" (a fallback: the earlier route(s) did not deliver: {steps})") + f": {len(items)} item(s)"
    else:
        summary = f"{platform}: NO ROUTE DELIVERED ANYTHING ({steps}); nothing was returned, and this is a failure, not an empty result"
    return {"platform": platform, "ok": ok, "route": used, "items": items, "tried": tried, "summary": summary}


def routes_for(platform, *, get, environ=None, apify=None, stored_session=None, **target):
    """The ordered routes for a platform: the official API first when its secret is present, then Apify, then a stored session (each only when the caller supplies it)."""
    env = environ if environ is not None else os.environ
    out = []
    if platform == "meta_ads":
        out.append(("Ad Library API", lambda: meta_ad_library_api(get, env.get("META_AD_LIBRARY_TOKEN", ""), target.get("term", ""), target.get("country", "US"))))
    if platform == "youtube":
        out.append(("YouTube Data API", lambda: youtube_uploads(get, env.get("YOUTUBE_API_KEY", ""), target.get("channel_id", ""))))
    if apify:
        out.append(("Apify", apify))
    if stored_session:
        out.append(("stored session", stored_session))
    return out
