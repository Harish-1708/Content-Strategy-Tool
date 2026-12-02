"""A reader that needs no review app's identifier: it watches what the product page itself asks for.

Why: on Swoveralls and DeFi Snacks the pages name several review apps but expose none of the identifiers (subscriber id, app key, store key) the per-app readers need, so every reader came back empty
(Reviews #6). A browser that opens the page and lets its scripts run sees the ONE address the real review widget calls, and that address, plain and public, can then be asked for every page of reviews.

What it does, in order:
 1. opens the product page in an ordinary browser (a public store page: no login, no cookies, no disguise), scrolls so a lazy widget loads, and records every JSON answer the page received;
 2. finds the answer that holds a list of reviews (a body text and a star rating in each row), whichever app sent it and whatever its keys are called;
 3. names the host it came from (so the run says which app really serves the reviews: the open question for these two stores);
 4. reads the next pages from the same address (a page number in it, or the answer's own next-address), plain HTTP, until a page holds nothing new.
Nothing is guessed: a page whose answers hold no reviews yields none and the run says what the page called. Reviews are kept word for word through the same make_review as every other reader."""
import json
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from . import reviews as R

BODY_KEYS = ("content", "body", "text", "review", "review_text", "reviewtext", "comment", "message", "description")
RATING_KEYS = ("rating", "score", "stars", "star_rating", "starrating", "reviewrating", "overall")
TITLE_KEYS = ("title", "headline", "subject", "summary")
DATE_KEYS = ("created_at", "createdat", "date", "submittedat", "submitted_at", "created", "published_at", "publishedat", "reviewdate", "review_date", "datecreated", "timestamp")
WHO_KEYS = ("reviewer", "author", "user", "customer", "name", "nickname", "displayname", "display_name", "reviewer_name", "authorname")
PAGE_PARAMS = ("page", "p", "pagenumber", "page_number", "pageindex", "page_index")
NEXT_KEYS = ("nexturl", "next_url", "next", "nextpage", "next_page")
MIN_BODY = 3


def _low(row):
    return {str(k).lower(): v for k, v in row.items()}


def _pick(low, keys):
    for k in keys:
        if k in low and low[k] not in (None, "", [], {}):
            return low[k]
    return None


def _who(value):
    if isinstance(value, dict):
        low = _low(value)
        return str(_pick(low, ("displayname", "display_name", "name", "nickname", "first_name", "firstname")) or "")
    return str(value or "")


def _is_review_row(row):
    if not isinstance(row, dict):
        return False
    low = _low(row)
    body, rating = _pick(low, BODY_KEYS), _pick(low, RATING_KEYS)
    return isinstance(body, str) and len(body.strip()) >= MIN_BODY and rating is not None and not isinstance(rating, (dict, list)) and bool(re.search(r"\d", str(rating)))


def find_rows(data, depth=0):
    """The longest list in the answer whose rows look like reviews (a body text AND a star rating), or []: nothing is accepted on a guess."""
    best = []
    if depth > 6:
        return best
    if isinstance(data, list):
        rows = [r for r in data if isinstance(r, dict)]
        if rows and sum(1 for r in rows if _is_review_row(r)) * 2 >= len(rows) and any(_is_review_row(r) for r in rows):
            best = [r for r in rows if _is_review_row(r)]
        for r in rows:
            sub = find_rows(r, depth + 1)
            if len(sub) > len(best):
                best = sub
    elif isinstance(data, dict):
        for v in data.values():
            if isinstance(v, (list, dict)):
                sub = find_rows(v, depth + 1)
                if len(sub) > len(best):
                    best = sub
    return best


def parse_generic(text, handle="", url="", source="the product page's own review requests"):
    """The reviews in one JSON answer, whatever app sent it ([] for anything that is not JSON or holds no review rows)."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    out = []
    for row in find_rows(data):
        low = _low(row)
        review = R.make_review(_pick(low, BODY_KEYS), rating=_pick(low, RATING_KEYS), title=_pick(low, TITLE_KEYS) if isinstance(_pick(low, TITLE_KEYS), str) else "",
                               reviewer=_who(_pick(low, WHO_KEYS)) or "A customer", date=str(_pick(low, DATE_KEYS) or ""), handle=handle, source=source, url=url)
        if review:
            out.append(review)
    return out


def host_of(url):
    return (urlparse(url).hostname or "").lower()


def best_answer(answers, own_host=""):
    """From [(url, text)] the answer with the most reviews: (url, text, rows) or None. A review list is rarely from the store's own host, but a store-hosted one counts too."""
    best = None
    for url, text in answers:
        rows = parse_generic(text)
        if rows and (best is None or len(rows) > best[2]):
            best = (url, text, len(rows))
    return best


def called_hosts(answers, own_host=""):
    """The hosts the page got JSON from, other than the store itself: what the run prints when no reviews were found, so the real app can be named from the log."""
    seen = []
    for url, _text in answers:
        h = host_of(url)
        if h and h != own_host and h not in seen:
            seen.append(h)
    return seen[:8]


def next_address(url, n, answer):
    """The address of page n for a reader built on `url`: the answer's own next-address when it gives one, else the page number in the address; None when neither exists (one page only)."""
    try:
        data = json.loads(answer)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict):
        for holder in (data, data.get("pagination"), data.get("paging"), data.get("meta"), data.get("links")):
            if isinstance(holder, dict):
                for k, v in holder.items():
                    if str(k).lower() in NEXT_KEYS and isinstance(v, str) and v.strip():
                        return urljoin(url, v.strip())
    parts = urlparse(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    for i, (k, _v) in enumerate(pairs):
        if k.lower() in PAGE_PARAMS:
            pairs[i] = (k, str(n))
            return urlunparse(parts._replace(query=urlencode(pairs)))
    m = re.search(r"/(page|pages|p)/(\d+)(?=/|$)", parts.path)
    if m:
        return urlunparse(parts._replace(path=parts.path[:m.start(2)] + str(n) + parts.path[m.end(2):]))
    return None


def build_reader(url, host, handle):
    """A reader dict in the shape reviews_cli loops over (app, source, first, parse, next), for the address the page itself called."""
    source = f"{host} (found by watching the product page's own requests)"
    return {"app": f"{host} (found from the page)", "source": source, "first": url, "product": "", "id_source": "the page's own request",
            "parse": lambda text, _h=handle, _u=url, _s=source: parse_generic(text, handle=_h, url=_u, source=_s),
            "next": lambda n, answer, _u=url: next_address(_u, n, answer)}


def sniff_with_playwright(url, wait_seconds=6, scrolls=4, headless=True):
    """Open `url` in an ordinary Chromium and return [(address, body)] for every JSON answer it got (none when Playwright or the browser is not installed). Public page, no login, no cookies."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:                                                                    # noqa: BLE001 - no browser here: the caller says so
        return None
    answers = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless, args=["--no-sandbox"])
            try:
                page = browser.new_context(viewport={"width": 1366, "height": 900}, locale="en-US").new_page()
                page.set_default_timeout(30000)

                def on_response(response):
                    try:
                        if "json" not in (response.headers.get("content-type") or "").lower() and not response.url.lower().split("?")[0].endswith(".json"):
                            return
                        body = response.text()
                        if 0 < len(body) < 3_000_000:
                            answers.append((response.url, body))
                    except Exception:                                                    # noqa: BLE001 - images, redirects, a closed page
                        return
                page.on("response", on_response)
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(int(wait_seconds * 1000))
                for _ in range(scrolls):
                    page.mouse.wheel(0, 1800)
                    page.wait_for_timeout(1500)
                for label in ("Reviews", "Customer reviews", "Read all reviews", "Load more", "Show more reviews"):          # a tab or button that opens a lazy review list; a miss is fine
                    try:
                        loc = page.get_by_text(label, exact=True)
                        if loc.count() == 1:
                            loc.first.click(timeout=2000)
                            page.wait_for_timeout(1500)
                    except Exception:                                                    # noqa: BLE001
                        continue
            finally:
                browser.close()
    except Exception:                                                                    # noqa: BLE001 - a browser that cannot start is "nothing seen", said by the caller
        return answers or None
    return answers


def default_sniffer():
    """A callable(url) -> [(address, body)] | None, or None when Playwright is not installed (the run then says so and carries on)."""
    try:
        import importlib
        importlib.import_module("playwright.sync_api")
    except Exception:                                                                    # noqa: BLE001
        return None
    return sniff_with_playwright
