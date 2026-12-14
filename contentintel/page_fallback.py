"""FOLLOW-UP 39 item 2: the last honest route for the older collectors (meta_ads, tiktok, instagram, ...): when the browser and Apify routes read NOTHING (not a login wall, not a challenge), the public page is read once more through the page reader (Jina) and only what its links give is kept
(address and title; numbers stay None, nothing invented). A login wall or a challenge is never worked around: the reader is not asked then, so this is a fallback and never a way past a refusal."""
import hashlib
import re
from urllib.parse import urlparse

_MD_LINK = re.compile(r"\[([^\]\n]{8,200})\]\((https?://[^)\s]+)\)")
_NAV = re.compile(r"^(log ?in|sign ?up|privacy|terms|help|about|cookies?|more|menu|home|download|get the app)\b", re.I)
MAX_URLS, MAX_ROWS = 3, 20


def _site(url):
    host = urlparse(str(url)).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def link_rows(source, page_url, text, limit=MAX_ROWS, row=None):
    """Rows from a reader's markdown: links on the same site (or its subdomains) with a readable title and a path; each once."""
    if row is None:
        from . import collectors as C
        row = C._row
    site, seen, rows = _site(page_url), set(), []
    for title, link in _MD_LINK.findall(str(text or "")):
        host = _site(link)
        path = urlparse(link).path.strip("/")
        if not host or not (host == site or host.endswith("." + site)) or not path or _NAV.match(title.strip()) or link in seen or link.rstrip("/") == str(page_url).rstrip("/"):
            continue
        seen.add(link)
        rows.append(row(source, hashlib.sha1(link.encode()).hexdigest()[:12], title=title.strip(), url=link, found_via="page_reader", details="read through the page reader: address and title only; likes, views and comments are not available on this route"))
        if len(rows) >= limit:
            break
    return rows


def read_task(task, reader, limit=MAX_ROWS):
    """(rows, steps) for a task that carries `urls` in its payload. `reader` is a function url -> text, or None (no key): said, never asked. A failed page is said and the next one is tried."""
    urls = [u for u in (task.payload.get("urls") or []) if str(u).startswith("http")][:MAX_URLS]
    if not urls:
        return [], ["no public page address in this task (nothing to read)"]
    if reader is None:
        return [], ["not tried: JINA_API_KEY is NOT SET in this run"]
    rows, steps = [], []
    for url in urls:
        try:
            got = link_rows(task.source, url, reader(url), limit - len(rows))
        except Exception as exc:                                                         # noqa: BLE001 - one page failing is said and the next is tried
            steps.append(f"{_site(url)}: failed: {exc.__class__.__name__}: {str(exc)[:80]}")
            continue
        steps.append(f"{_site(url)}: {len(got)} link row(s)")
        rows.extend(got)
        if len(rows) >= limit:
            break
    return rows, steps
