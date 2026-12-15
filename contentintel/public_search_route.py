"""FOLLOW-UP 45 item 11: the SECOND honest route for X and LinkedIn. Both were read only through Apify; this route asks the public web search (the tool's own Serper key) for what each platform shows publicly
about ONE account or company page: result titles, links and short snippets (access type search_snippet, never the page, never counts, no login, no stealth). A snippet is a pointer a person can follow, not a full read of the timeline.
The search function is passed in, so this module reaches nothing itself."""
from __future__ import annotations

import re
from urllib.parse import urlparse

HOSTS = {"x": ("x.com", "twitter.com"), "linkedin": ("linkedin.com",)}


def target_of(platform, url):
    """The account handle (X) or the company slug (LinkedIn) named by a public profile URL, else ''."""
    path = [p for p in urlparse(str(url)).path.split("/") if p]
    if platform == "x":
        return path[0].lstrip("@") if path and re.fullmatch(r"[A-Za-z0-9_]{1,15}", path[0].lstrip("@")) else ""
    if platform == "linkedin":
        return path[1] if len(path) >= 2 and path[0] == "company" and re.fullmatch(r"[A-Za-z0-9._%-]{1,100}", path[1]) else ""
    return ""


def query_for(platform, target):
    if platform == "x":
        return f"site:x.com/{target}"
    if platform == "linkedin":
        return f"site:linkedin.com/company/{target}"
    raise ValueError(f"the public search route covers X and LinkedIn only, not {platform}")


def _on_target(platform, target, url):
    u = urlparse(str(url))
    host = (u.hostname or "").lower().removeprefix("www.")
    if not any(host == h or host.endswith("." + h) for h in HOSTS.get(platform, ())):
        return False
    first = [p for p in u.path.split("/") if p]
    if platform == "x":
        return bool(first) and first[0].lstrip("@").lower() == target.lower()
    return len(first) >= 2 and first[0] == "company" and first[1].lower() == target.lower()


def read(platform, url, search, limit=10):
    """[{title, url, snippet, access_type}] the public search shows for the account at `url`; only results that sit on that account's own pages are kept. `search(query)` returns objects or dicts with title, url (or link) and snippet.
    Raises ValueError when the URL names no account, so the probe says it plainly."""
    target = target_of(platform, url)
    if not target:
        raise ValueError(f"{url} does not name one {platform} account or company page")
    rows = []
    for r in search(query_for(platform, target)) or []:
        get = (lambda k, r=r: r.get(k) if isinstance(r, dict) else getattr(r, k, ""))
        link = get("url") or get("link") or ""
        if link and _on_target(platform, target, link):
            rows.append({"title": str(get("title") or "")[:160], "url": link, "snippet": str(get("snippet") or "")[:300], "access_type": "search_snippet"})
    return rows[:limit]


def check(platform, url, search):
    """(items, detail) for the Acceptance probe."""
    rows = read(platform, url, search)
    if not rows:
        return 0, f"{platform}: the public search answered but showed no page of {target_of(platform, url)} itself (search_snippet route, no login)"
    return len(rows), f"{platform}: the public search showed {len(rows)} page(s) of {target_of(platform, url)} as snippets (first: {rows[0]['url']}); titles and snippets only, never counts"
