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
PAGE_PARAMS = ("page", "p", "pagenumber", "page_number", "pageindex", "page_index", "pageno", "page_no", "pagenum", "page_num", "page[number]", "page[num]", "page[index]", "page[page]")
NEXT_KEYS = ("nexturl", "next_url", "next", "nextpage", "next_page", "next_link", "nextlink")
TOTAL_KEYS = ("total", "total_count", "totalcount", "total_entries", "total_results", "count", "reviews_count", "total_reviews")
MORE_BUTTON = re.compile(r"^\s*(see|show|load|view|read)\s+(more|all)(\s+(customer\s+)?reviews?)?\s*$|^\s*more\s+reviews\s*$", re.I)    # "SEE MORE REVIEWS" (Junip), "Load more", "Show more reviews", "Read all reviews", whatever the case
MAX_CLICKS = 60                      # a product with 600 reviews at 10 a click; the loop stops earlier when the button goes or a click brings nothing new
DOM_ADDRESS = "dom://the-rendered-page/"
GENERIC_REVIEW_BOXES = ("[id*='review' i]", "[class*='reviews' i]", "[data-reviews]", "[itemtype*='Review' i]")


def brand_review_boxes(root=None):
    """AUDIT-FIX L12: the review boxes a brand's own page uses (brands/<brand>/reviews.yaml `review_boxes:`), read at run time, in brand order and without repeats: a brand's own selector is tried first, exactly as before."""
    out = []
    for _slug, data in R.brand_review_settings(root).items():
        for sel in data.get("review_boxes") or []:
            if isinstance(sel, str) and sel.strip() and sel not in out:
                out.append(sel)
    return out


REVIEW_BOXES = tuple(brand_review_boxes()) + GENERIC_REVIEW_BOXES          # AUDIT-FIX L12: the brand selector came out of the code; the list the page is asked with is the same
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


def merge_answers(answers, best_url, handle="", source=""):
    """Every review the page's widget received from the SAME address (page 1, and each page a "SEE MORE REVIEWS" click asked for), once each: [reviews]. The address is compared without its page number, so page 2 and page 3 of one list are one list."""
    def stem(u):
        parts = urlparse(u)
        pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in PAGE_PARAMS and k.lower() not in ("after", "cursor", "offset", "starting_after", "page[after]", "page[offset]", "page[cursor]")]
        path = re.sub(r"/(page|pages|p)/\d+", "", parts.path)
        return (parts.scheme, (parts.hostname or "").lower(), path, tuple(sorted(pairs)))
    want, out, seen = stem(best_url), [], set()
    for url, text in answers:
        if stem(url) != want:
            continue
        for r in parse_generic(text, handle=handle, url=best_url, source=source):
            if r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
    return out


def claimed_total(answer):
    """The review count an answer says the product has (a total / count beside the list), or None: used to say "read 5 of 15" instead of calling a short read complete."""
    try:
        data = json.loads(answer)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for holder in (data, data.get("meta"), data.get("pagination"), data.get("paging")):
        if isinstance(holder, dict):
            for k, v in holder.items():
                if str(k).lower() in TOTAL_KEYS and isinstance(v, int) and not isinstance(v, bool):
                    return v
    return None


DOM_SCRIPT = """(boxes) => {
  const out = [];
  const seen = new Set();
  const text = (e) => (e && (e.innerText || e.textContent) || '').replace(/\\s+/g, ' ').trim();
  for (const sel of boxes) {
    let roots = [];
    try { roots = Array.from(document.querySelectorAll(sel)); } catch (e) { continue; }
    for (const root of roots) {
      const cards = Array.from(root.querySelectorAll("[itemprop='review'], article, li, [class*='review-card' i], [class*='review_card' i], [class*='testimonial' i], [class*='review-item' i], [class*='review' i]"))
        .filter(c => !c.querySelector("[itemprop='review'], article, li, [class*='review-card' i], [class*='review_card' i], [class*='testimonial' i], [class*='review-item' i]"));
      for (const card of (cards.length ? cards : [root])) {
        const body = Array.from(card.querySelectorAll("[itemprop='reviewBody'], p, blockquote, [class*='body' i], [class*='content' i], [class*='text' i]")).map(text).sort((a, b) => b.length - a.length)[0] || '';
        if (body.length < 20 || seen.has(body)) continue;
        let rating = null;
        const meta = card.querySelector("[itemprop='ratingValue']");
        if (meta) rating = meta.getAttribute('content') || text(meta);
        if (!rating) { const el = card.querySelector("[aria-label*='star' i], [aria-label*='out of' i], [data-rating], [data-score]");
          if (el) rating = el.getAttribute('data-rating') || el.getAttribute('data-score') || (el.getAttribute('aria-label') || '').match(/[0-9.]+/); }
        if (rating && rating.join) rating = rating[0];
        if (!rating) { const stars = card.querySelectorAll("[class*='star' i]"); const full = Array.from(stars).filter(x => /fill|full|active|on\\b|checked/i.test(x.className && x.className.baseVal !== undefined ? x.className.baseVal : x.className)).length;
          if (full > 0 && full <= 5) rating = String(full); else if (stars.length === 5 || (card.textContent.match(/[★⭐]/g) || []).length) rating = String(Math.min(5, (card.textContent.match(/[★⭐]/g) || []).length || stars.length)); }
        if (!rating) continue;
        const who = text(card.querySelector("[itemprop='author'], [class*='author' i], [class*='name' i], strong, b"));
        const date = (card.querySelector('time') || {}).dateTime || text(card.querySelector("[class*='date' i]"));
        seen.add(body);
        out.push({body: body, rating: rating, author: who.slice(0, 60), date: date || ''});
      }
    }
  }
  return JSON.stringify({reviews: out});
}"""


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
    if url.startswith(DOM_ADDRESS):
        source = "the rendered product page itself (reviews written into the page, no app request)"
        return {"app": "the rendered page (embedded reviews)", "source": source, "first": url, "product": "", "id_source": "the page's own markup",
                "parse": lambda text, _h=handle, _u=url, _s=source: parse_generic(text, handle=_h, url=_u, source=_s), "next": lambda n, answer: None}
    source = f"{host} (found by watching the product page's own requests)"
    return {"app": f"{host} (found from the page)", "source": source, "first": url, "product": "", "id_source": "the page's own request",
            "parse": lambda text, _h=handle, _u=url, _s=source: parse_generic(text, handle=_h, url=_u, source=_s),
            "next": lambda n, answer, _u=url: next_address(_u, n, answer)}


def click_more(page, answers, max_clicks=MAX_CLICKS):
    """Press the "SEE MORE REVIEWS" / "Load more" / "Show more reviews" button (any case) until it is gone or a press brings no new answer: each press makes the widget ask for the next page, which `answers` records. Returns the clicks made."""
    clicks = 0
    while clicks < max_clicks:
        before = len(answers)
        target = None
        try:
            for loc in page.locator("button, a, [role='button']").all():
                try:
                    if loc.is_visible() and MORE_BUTTON.match((loc.inner_text(timeout=500) or "").strip()):
                        target = loc
                        break
                except Exception:                                                        # noqa: BLE001
                    continue
        except Exception:                                                                # noqa: BLE001
            return clicks
        if target is None:
            return clicks
        try:
            target.scroll_into_view_if_needed(timeout=2000)
            target.click(timeout=3000)
        except Exception:                                                                # noqa: BLE001
            return clicks
        clicks += 1
        page.wait_for_timeout(1500)
        if len(answers) == before:                                                       # the button did nothing new: one more look in case the answer was slow
            page.wait_for_timeout(1500)
            if len(answers) == before:
                return clicks
    return clicks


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
                for label in ("Reviews", "Customer reviews"):                                   # a tab that opens a lazy review list; a miss is fine
                    try:
                        loc = page.get_by_text(label, exact=True)
                        if loc.count() == 1:
                            loc.first.click(timeout=2000)
                            page.wait_for_timeout(1500)
                    except Exception:                                                    # noqa: BLE001
                        continue
                click_more(page, answers)
                try:                                                                     # reviews written into the page itself: read the rendered markup, as JSON rows the same parser reads
                    dom = page.evaluate(DOM_SCRIPT, list(tuple(brand_review_boxes()) + GENERIC_REVIEW_BOXES))          # AUDIT-FIX L12: the brand boxes read from brands/<brand>/reviews.yaml at run time, first
                    if dom and json.loads(dom).get("reviews"):
                        answers.append((DOM_ADDRESS + "#reviews", dom))
                except Exception:                                                        # noqa: BLE001
                    pass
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
