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


# --- FOLLOW-UP 45 items 2 and 7: the engine chain as a route of the older collectors, in a MEASURED order per site, switching itself --------------------------------------------------------
import json as _json
from pathlib import Path as _Path

ROUTES = ("page_reader", "engine_chain")                                           # the default order before anything is measured
ORDER_FILE = "_shared/route_order.json"
_A_TAG = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"'#][^\"']*)[\"'][^>]*>(.*?)</a\s*>", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")


def _same_site(host, site):
    return host == site or host.endswith("." + site)


def html_link_rows(source, page_url, html, limit=MAX_ROWS, row=None):
    """Rows from a page's HTML (read by the engine chain): links on the same site with a readable title and a path; each once. Address and title only, numbers stay None."""
    from urllib.parse import urljoin
    if row is None:
        from . import collectors as C
        row = C._row
    site, seen, rows = _site(page_url), set(), []
    for href, inner in _A_TAG.findall(str(html or "")):
        title = " ".join(re.sub(r"&[a-z#0-9]+;", " ", _TAGS.sub(" ", inner)).split())
        link = urljoin(page_url, href.strip())
        host = _site(link)
        path = urlparse(link).path.strip("/")
        if len(title) < 8 or not link.startswith("http") or not host or not _same_site(host, site) or not path or _NAV.match(title) or link in seen or link.rstrip("/") == str(page_url).rstrip("/"):
            continue
        seen.add(link)
        rows.append(row(source, hashlib.sha1(link.encode()).hexdigest()[:12], title=title[:200], url=link, found_via="engine_chain", details="read through the engine chain (a fast engine first, Chrome last): address and title only; likes, views and comments are not available on this route"))
        if len(rows) >= limit:
            break
    return rows


def read_task_engines(task, engine_reader, limit=MAX_ROWS):
    """(rows, steps) like read_task, through the engine chain. `engine_reader` is url -> (html, how it went) or None (no chain here): said, never asked. Public pages only; a page that shows a check is a check, never worked around."""
    urls = [u for u in (task.payload.get("urls") or []) if str(u).startswith("http")][:MAX_URLS]
    if not urls:
        return [], ["no public page address in this task (nothing to read)"]
    if engine_reader is None:
        return [], ["not tried: no engine chain is set up in this run"]
    rows, steps = [], []
    for url in urls:
        try:
            html, how = engine_reader(url)
            got = html_link_rows(task.source, url, html, limit - len(rows)) if html else []
        except Exception as exc:                                                         # noqa: BLE001 - one page failing is said and the next is tried (engine chain)
            steps.append(f"{_site(url)}: failed: {exc.__class__.__name__}: {str(exc)[:80]}")
            continue
        steps.append(f"{_site(url)}: {len(got)} link row(s) ({how})")
        rows.extend(got)
        if len(rows) >= limit:
            break
    return rows, steps


def default_engine_reader(chain_path=None):
    """url -> (html, how): the bake-off's engine chain (agent-browser, Lightpanda, then Chrome automatically). None when the chain file cannot be read (said by the caller)."""
    from . import bakeoff, engines
    try:
        chain, min_words = engines.load_chain(chain_path or bakeoff.CONFIG_FILE)
    except Exception:                                                                    # noqa: BLE001
        return None

    def read(url):
        got = engines.read_page(url, chain, min_words)
        return got["html"], engines.describe(got)
    return read


def load_order(data_dir):
    p = _Path(data_dir) / ORDER_FILE
    try:
        data = _json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_order(data_dir, state):
    p = _Path(data_dir) / ORDER_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")


def route_order(state, source):
    """The fallback routes for `source`, best first, from what each delivered before (score = deliveries minus empty answers, most recent evidence counts; a tie keeps the default order). Returns (routes, line)."""
    rec = (state.get(source) or {}) if isinstance(state, dict) else {}
    score = {r: int((rec.get(r) or {}).get("delivered", 0)) - int((rec.get(r) or {}).get("empty", 0)) for r in ROUTES}
    order = sorted(ROUTES, key=lambda r: (-score[r], ROUTES.index(r)))
    seen = "; ".join(f"{r} delivered {int((rec.get(r) or {}).get('delivered', 0))}x, empty {int((rec.get(r) or {}).get('empty', 0))}x" for r in ROUTES)
    return order, f"fallback order for {source}: {' then '.join(order)} ({seen if any(rec.get(r) for r in ROUTES) else 'nothing measured yet: the default order'})"


def record_route(state, source, route, delivered, now=""):
    rec = state.setdefault(source, {})
    r = rec.setdefault(route, {"delivered": 0, "empty": 0, "last": ""})
    r["delivered" if delivered else "empty"] += 1
    r["last"] = str(now)[:10]
    return state
