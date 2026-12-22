"""Customer reviews, and quotes that are word for word.

A brief may quote a customer only VERBATIM: never invented, never combined from two reviews, never polished (the DudeRobe rule: "Customer quotes must be verbatim from the Judge.me export; never invent or combine"). This module holds the
reviews and makes that rule exact:

* the store: data/<brand>/extras/reviews.json, filled from the brand's Judge.me EXPORT FILE (the complete route: Judge.me > Reviews > Export, uploaded to the repository) and/or from the PUBLIC widget Judge.me draws on each product page of
  the brand's own shop (a best-effort route: the first page of each product's reviews only). No email address or IP address is ever read or kept.
* the writer is shown a short list of reviews it may quote (5 star, the right product, a sentence or two long) and must copy a quote exactly and say which review it came from;
* the checks: a quote the writer attaches to a concept, and any quoted passage of four words or more anywhere in a concept's text, must be found, character for character (spacing and curly or straight quotes aside), inside ONE stored review.
  A quote that is not, or any quote when no review is stored at all, is an ERROR: the brief needs review.
"""
import csv
import hashlib
import io
import json
import re
from html.parser import HTMLParser
from pathlib import Path

MIN_QUOTE_WORDS = 4
MIN_QUOTE_CHARS = 12
PICK_MIN_CHARS, PICK_MAX_CHARS = 40, 320
SYNONYMS = {"body": ("body", "review", "content", "review_body", "text"), "title": ("title", "review_title", "headline"), "rating": ("rating", "stars", "score", "review_rating"),
            "date": ("review_date", "date", "created_at", "created", "reviewed_at"), "reviewer": ("reviewer_name", "name", "author", "reviewer", "customer_name"),
            "handle": ("product_handle", "handle", "product", "product_slug"), "source": ("source",)}
KEEP_NEVER = ("reviewer_email", "email", "ip_address", "ip")                       # read and thrown away unseen: nothing in this module ever stores them


def squash(text):
    """The text as it is COMPARED: spacing collapsed and curly quotes, apostrophes and dashes made plain. Case and every word and punctuation mark are kept: this is the whole of what 'verbatim' forgives."""
    t = str(text or "")
    for a, b in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2013", "-"), ("\u2014", "-"), ("\u00a0", " ")):
        t = t.replace(a, b)
    return " ".join(t.split())


def review_id(reviewer, date, body):
    return "RV-" + hashlib.sha1(f"{squash(reviewer)}|{str(date)[:10]}|{squash(body)}".encode("utf-8")).hexdigest()[:8]


def _stars(value):
    m = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return max(0, min(5, int(round(float(m.group(0)))))) if m else 0


_HEADER = re.compile(r"^\s*(?:customer\s+)?reviews?\b\W{0,3}\d(?:\.\d+)?\s+(?:out of 5|\d+\s+reviews?|based on|\d\s+\d\s+\d)", re.I)
_HEADER_WORDS = re.compile(r"(sort by|write a review|customer photos|based on \d+ reviews|most recent oldest|highest rated lowest rated|\d+ stars?, \d+ reviews?)", re.I)


def is_widget_header(body):
    """F22 2.2: the review widget's own header (\"CUSTOMER REVIEWS 4.70 out of 5 Based on 2479 reviews ... Sort by\", \"Reviews 4.74 19 reviews 5 4 3 2 stars ...\", \"Comfort Not comfortable Comfiest Thing Ever ...\") is not a customer's words. True when the text opens like the widget's heading, or carries two or more of the widget's own controls and labels."""
    t = squash(body)
    controls = {m.group(1).lower() for m in _HEADER_WORDS.finditer(t)}
    return bool(_HEADER.match(t)) or len(controls) >= 2


_FIT_END = r"(?:Runs small\s+True to size\s+(?:Runs large|Too large|Runs big|Runs long)|Runs small\s+True to size|Runs small|Runs large|Too large|Too small|Runs big|Runs short|Runs long|True to size)"
_LABELS = re.compile(r"\s*Comfort Not comfortable\b.{0,160}?\b" + _FIT_END + r"\s*", re.I)       # F23 2.5: the block may now also END at 'Runs small' or 'True to size' (a customer's own 'True to size' after 'Runs large' is still kept)


def strip_labels(body):
    """The widget's rating-scale labels (\"Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Runs large\") that the page puts before or after each review's own words: the customer's words are kept and the labels are not."""
    return " ".join(_LABELS.sub(" ", str(body or "")).split())


def clean_detail(reviews):
    """F23 2.2: (reviews fit to quote, counts). Each count says only what its name says: `headers` (a widget header, or nothing left once the labels came off), `duplicates` (a second stored copy of the same words, merged), `labels` (a review whose scale-label block was
    really removed) and `whitespace` (a review whose only change was spacing). The old counters mixed these (Reviews #18 printed 345 'labels stripped' for DudeRobe where the true label count was 0)."""
    keep, counts = [], {"headers": 0, "duplicates": 0, "labels": 0, "whitespace": 0}
    for r in reviews:
        original = str(r.get("body", ""))
        body = strip_labels(original)
        changed = body != original.strip()
        if len(squash(body)) < 3 or is_widget_header(body):
            counts["headers"] += 1                                                  # a header, or nothing left once the labels are off
            continue
        if changed:
            counts["labels" if _LABELS.search(original) else "whitespace"] += 1
            r = dict(r, body=body, id=review_id(r.get("reviewer", ""), r.get("date", ""), body), was=r.get("was") or r.get("id"))   # same id a fresh read of the same words gets, so it is never added twice; `was` keeps old brief quotes checkable
        keep.append(r)
    seen, unique = set(), []
    for r in keep:                                                                  # two stored copies of one review (same words) become one
        if r["id"] in seen:
            counts["duplicates"] += 1
            continue
        seen.add(r["id"])
        unique.append(r)
    return unique, counts


def clean(reviews):
    """(reviews fit to quote, dropped, repaired): the old three-number form, kept for callers; dropped = headers + duplicates, repaired = label blocks + whitespace-only changes."""
    unique, c = clean_detail(reviews)
    return unique, c["headers"] + c["duplicates"], c["labels"] + c["whitespace"]


# F24 2.5: the stored counters of three brands were filled before the label blocks and the spacing-only changes were counted apart, so each printed the SUM as "label blocks removed". The true split was read from the stored
# reviews (labels / spacing only). Correcting the stored file is a rewrite only the owner orders: `reviews --action correct-counters` only SHOWS the change; `--confirm-rewrite` makes it.
# AUDIT-FIX L12: the per-brand values live in each brand's own folder now (brands/<brand>/reviews.yaml, `counter_correction:`), with the very same numbers; they are read at run time, so no brand is named in this code.
BRANDS_ROOT = Path(__file__).resolve().parent.parent / "brands"


def brand_review_settings(root=None):
    """AUDIT-FIX L12: {brand slug: the brand's reviews.yaml as a mapping} for every brand folder that has one (brands/<brand>/reviews.yaml). A file that cannot be read is said and left out."""
    import yaml
    base = Path(root) if root else BRANDS_ROOT
    out = {}
    for path in sorted(base.glob("*/reviews.yaml")) if base.is_dir() else []:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            print(f"reviews: {path} could not be read ({exc.__class__.__name__}); its brand's review settings are not used")
            continue
        if isinstance(data, dict):
            out[path.parent.name] = data
    return out


def counter_corrections(root=None):
    """AUDIT-FIX L12: {brand slug: {"was": {...}, "now": {...}}} from each brand's reviews.yaml `counter_correction:`."""
    out = {}
    for slug, data in brand_review_settings(root).items():
        fix = data.get("counter_correction")
        if isinstance(fix, dict) and isinstance(fix.get("was"), dict) and isinstance(fix.get("now"), dict):
            out[slug] = {"was": dict(fix["was"]), "now": dict(fix["now"])}
    return out


COUNTER_CORRECTIONS = counter_corrections()


def correct_counters(store, slug, now, confirm=False):
    """(line, changed). Only a counter that still holds exactly the wrong value is changed (so a counter that moved since is never overwritten), once (the stored file keeps `counters_corrected`), and only with confirm=True."""
    fix = counter_corrections().get(slug)                                                   # AUDIT-FIX L12: read from brands/<brand>/reviews.yaml when the command runs
    data = store.read_extra(slug, "reviews")
    if fix is None or not data:
        return f"{slug}: no counter correction is defined for this brand (nothing to do)", False
    if data.get("counters_corrected"):
        return f"{slug}: the counters were already corrected on {data['counters_corrected']['at']} (nothing to do)", False
    if any(data.get(k) != v for k, v in fix["was"].items()):
        return f"{slug}: the stored counter is {', '.join(f'{k}={data.get(k)}' for k in fix['was'])}, not the value this correction expects ({', '.join(f'{k}={v}' for k, v in fix['was'].items())}): it was not touched", False
    change = ", ".join(f"{k}: {data.get(k, 'absent')} -> {v}" for k, v in fix["now"].items())
    if not confirm:
        return f"{slug}: WOULD change {change} (no change made: add --confirm-rewrite / the confirm_rewrite input to make it)", False
    store.write_extra(slug, "reviews", dict(data, **fix["now"], counters_corrected={"at": now, "was": fix["was"], "now": fix["now"]}))
    return f"{slug}: counters corrected: {change}", True


def counter_line(slug, data):
    """One log line with the stored cleanup counters, each counting only what its name says (running totals kept in the store; 0 when nothing of that kind was ever found)."""
    g = lambda k: int(data.get(k) or 0)                                                # noqa: E731
    return (f"{slug}: review cleanup so far: {g('widget_header_dropped')} widget header(s) dropped, {g('duplicates_merged')} duplicate(s) merged, "
            f"{g('widget_labels_stripped')} review(s) with a scale-label block removed, {g('whitespace_only_changed')} review(s) whose only change was spacing; {len(data.get('reviews') or [])} review(s) held")


def make_review(body, *, rating=0, title="", reviewer="", date="", handle="", source="", url=""):
    body = str(body or "").strip()
    body = strip_labels(body)
    if not squash(body) or is_widget_header(body):
        return None
    return {"id": review_id(reviewer, date, body), "body": body, "title": squash(title)[:200], "rating": _stars(rating), "reviewer": squash(reviewer)[:80], "date": str(date or "")[:10],
            "handle": squash(handle)[:120], "source": source, "url": url}


def parse_export(text, source="judge.me export"):
    """The reviews in a Judge.me export (CSV, columns found by name, in any order). Returns (reviews, skipped): rows with no review text are skipped and counted. Emails and IP addresses are never read into a review."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        return [], 0
    names = {n.strip().lower(): n for n in reader.fieldnames}

    def col(key):
        for synonym in SYNONYMS[key]:
            if synonym in names:
                return names[synonym]
        return None
    cols = {k: col(k) for k in SYNONYMS}
    out, skipped = [], 0
    for row in reader:
        review = make_review(row.get(cols["body"]) if cols["body"] else "", rating=row.get(cols["rating"]) if cols["rating"] else 0, title=row.get(cols["title"]) if cols["title"] else "",
                             reviewer=row.get(cols["reviewer"]) if cols["reviewer"] else "", date=row.get(cols["date"]) if cols["date"] else "", handle=row.get(cols["handle"]) if cols["handle"] else "",
                             source=source)                                                          # the file's own 'source' column says where the customer wrote it (web, email...): the label here says where WE read it from
        if review is None:
            skipped += 1
        else:
            out.append(review)
    return out, skipped


class _Widget(HTMLParser):
    """Reads the reviews Judge.me writes into a product page: a block with class jdgm-rev holds a rating (data-score), an author, a timestamp (data-content), a title and a body."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.reviews, self.cur, self.field, self.depth = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "div" and "jdgm-rev" in classes:                                      # a review block (a wrapper that also carries the class is replaced by the first review inside it, so it never becomes a review itself)
            self.cur, self.depth = {"body": "", "title": "", "author": "", "date": "", "score": ""}, 1
            return
        if self.cur is None:
            return
        if tag == "div":
            self.depth += 1
        if "jdgm-rev__rating" in classes and a.get("data-score"):
            self.cur["score"] = a["data-score"]
        if "jdgm-rev__timestamp" in classes:
            self.cur["date"] = a.get("data-content") or a.get("datetime") or ""
        for cls, field in (("jdgm-rev__author", "author"), ("jdgm-rev__title", "title"), ("jdgm-rev__body", "body")):
            if cls in classes:
                self.field = field

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "div":
            self.depth -= 1
            self.field = None
            if self.depth <= 0:
                self.reviews.append(self.cur)
                self.cur, self.field = None, None

    def handle_data(self, data):
        if self.cur is not None and self.field:
            self.cur[self.field] += data + (" " if self.field == "body" and data.endswith(("\n",)) else "")


def parse_widget(html, handle="", url="", source="judge.me widget on the product page"):
    """The reviews drawn into one product page by the Judge.me widget (the first page of them: the widget loads the rest with scripts). Returns reviews; an unreadable page gives none."""
    parser = _Widget()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:                                                                    # noqa: BLE001 - a page that will not parse gives no reviews, never a crash
        return []
    out = []
    for r in parser.reviews:
        review = make_review(r["body"], rating=r["score"], title=r["title"], reviewer=r["author"], date=r["date"], handle=handle, source=source, url=url)
        if review:
            out.append(review)
    return out


def load(store, slug):
    """The stored reviews WITHOUT any widget-header text that an earlier reader saved as a review (F22 2.2): it can never be picked or quoted, and the next save writes the cleaned list."""
    data = store.read_extra(slug, "reviews") or {"reviews": []}
    kept, c = clean_detail(data.get("reviews") or [])
    if any(c.values()):
        add = lambda key, n: int(data.get(key) or 0) + n                                  # noqa: E731
        data = dict(data, reviews=kept, widget_header_dropped=add("widget_header_dropped", c["headers"]), duplicates_merged=add("duplicates_merged", c["duplicates"]),
                    widget_labels_stripped=add("widget_labels_stripped", c["labels"]), whitespace_only_changed=add("whitespace_only_changed", c["whitespace"]))
    return data


def save(store, slug, reviews, now, collect=None, widget_dropped=0, labels_stripped=0, duplicates=0, whitespace=0):
    kept_marker = (store.read_extra(slug, "reviews") or {}).get("counters_corrected")             # FOLLOW-UP 32 (Reviews #22 dropped the block): the record of the one-time counter correction is carried through every rewrite, never lost
    store.write_extra(slug, "reviews", {**({"counters_corrected": kept_marker} if kept_marker else {}), "note": "customer reviews kept word for word, so a brief can quote them and be checked (never an email address or an IP address)", "updated": now,
                                        "sources": sorted({r.get("source", "") for r in reviews if r.get("source")}), "count": len(reviews), "collect": collect or {}, **({"widget_header_dropped": int(widget_dropped)} if widget_dropped else {}), **({"widget_labels_stripped": int(labels_stripped)} if labels_stripped else {}), **({"duplicates_merged": int(duplicates)} if duplicates else {}), **({"whitespace_only_changed": int(whitespace)} if whitespace else {}), "reviews": reviews})


def merge(store, slug, fresh, source, now, progress=None):
    """Add reviews to the brand's store (the same review is never added twice). `progress` ({handle: {...}}) is merged into the collection state kept beside them. Returns (added, total). The whole store is rewritten in one piece."""
    data = load(store, slug)
    have = {r["id"]: r for r in data.get("reviews", [])}
    added = 0
    for r in fresh:
        if r["id"] not in have:
            have[r["id"]] = r
            added += 1
    reviews = sorted(have.values(), key=lambda r: (r.get("date", ""), r["id"]), reverse=True)
    save(store, slug, reviews, now, {**(data.get("collect") or {}), **(progress or {})}, widget_dropped=data.get("widget_header_dropped", 0), labels_stripped=data.get("widget_labels_stripped", 0), duplicates=data.get("duplicates_merged", 0), whitespace=data.get("whitespace_only_changed", 0))
    return added, len(reviews)


# ---- reading ALL of a product's reviews: Judge.me draws five or ten on the page and loads the rest, page by page, from its own public address ----------------------------------------------------------

_SHOP = (re.compile(r"Shopify\.shop\s*=\s*[\"']([^\"']+)[\"']"), re.compile(r"data-shop-domain=[\"']([^\"']+)[\"']"), re.compile(r"[\"']shop_domain[\"']\s*[:=]\s*[\"']([^\"']+)[\"']"))
_PRODUCT_ID = (re.compile(r"class=[\"'][^\"']*jdgm-[^\"']*[\"'][^>]*data-id=[\"'](\d+)[\"']"), re.compile(r"data-id=[\"'](\d+)[\"'][^>]*class=[\"'][^\"']*jdgm-"), re.compile(r"jdgm-[^>]*data-product-id=[\"'](\d+)[\"']"))


_META_PRODUCT = (re.compile(r"ShopifyAnalytics\.meta\s*=\s*\{.{0,4000}?[\"']product[\"']\s*:\s*\{\s*[\"']id[\"']\s*:\s*(\d{6,})", re.S), re.compile(r"[\"']product[\"']\s*:\s*\{\s*[\"']id[\"']\s*:\s*(\d{6,})"),
                 re.compile(r"[\"']productId[\"']\s*:\s*[\"']?(\d{6,})"), re.compile(r"meta\.product\s*=\s*\{[^}]{0,200}?[\"']id[\"']\s*:\s*(\d{6,})"))
_WIDGET_ID = (("widget", re.compile(r"<[^>]*class=[\"'][^\"']*jdgm-review-widget[^\"']*[\"'][^>]*data-id=[\"'](\d+)[\"']|<[^>]*data-id=[\"'](\d+)[\"'][^>]*class=[\"'][^\"']*jdgm-review-widget")),
              ("preview badge", re.compile(r"<[^>]*class=[\"'][^\"']*jdgm-prev-badge[^\"']*[\"'][^>]*data-id=[\"'](\d+)[\"']|<[^>]*data-id=[\"'](\d+)[\"'][^>]*class=[\"'][^\"']*jdgm-prev-badge")),
              ("any Judge.me element", _PRODUCT_ID[0]), ("any Judge.me element", _PRODUCT_ID[1]), ("any Judge.me element", _PRODUCT_ID[2]))


def page_product_id(html):
    """The Shopify product number the page says it is about (its own analytics block), or ''. Judge.me's product number IS the Shopify product number."""
    return next((m.group(1) for rx in _META_PRODUCT for m in [rx.search(html or "")] if m), "")


def shop_info(html):
    """{'shop': 'x.myshopify.com', 'product_id': '123', 'id_source': ...} as far as the product page says; a missing piece is ''. The product number is the page's OWN product (its analytics block), else the main review widget's, else a preview badge's:
    taking the first Judge.me element on the page could name ANOTHER product (a featured or recommended one), which made eight DudeRobe products return the same 998 reviews (Reviews #1)."""
    html = html or ""
    shop = next((m.group(1) for rx in _SHOP for m in [rx.search(html)] if m), "")
    own = page_product_id(html)
    if own:
        return {"shop": shop, "product_id": own, "id_source": "the page's own product number"}
    for label, rx in _WIDGET_ID:
        m = rx.search(html)
        if m:
            return {"shop": shop, "product_id": next(g for g in m.groups() if g), "id_source": f"the {label}'s product number"}
    return {"shop": shop, "product_id": "", "id_source": ""}


def page_url(shop, product_id, page, per_page=10):
    return (f"https://judge.me/reviews/reviews_for_widget?url={shop}&shop_domain={shop}&platform=shopify&page={page}&per_page={per_page}&product_id={product_id}")


def parse_page(text, handle="", url=""):
    """The reviews in one answer of Judge.me's page address: a JSON object whose html holds the reviews (or the html itself). Returns reviews; nothing readable gives none."""
    import json as _json
    body = str(text or "").strip()
    html = body
    if body.startswith("{"):
        try:
            data = _json.loads(body)
        except ValueError:
            return []
        html = str(data.get("html") or data.get("reviews_html") or data.get("review_html") or "") if isinstance(data, dict) else ""
    return parse_widget(html, handle=handle, url=url, source="judge.me widget (all review pages)")


def pick_for_prompt(reviews, handles=(), limit=8):
    """The reviews the writer may quote: five star, a sentence or two long, the brief's products first, newest first. Deterministic."""
    want = set(handles)
    ok = [r for r in reviews if r.get("rating", 0) >= 5 and PICK_MIN_CHARS <= len(squash(r["body"])) <= PICK_MAX_CHARS]
    ok.sort(key=lambda r: (0 if (r.get("handle") in want) else 1, [-ord(c) for c in r.get("date", "")], r["id"]))
    return ok[:limit]


def prompt_block(picked):
    if not picked:
        return ""
    lines = [f'- {r["id"]}: "{squash(r["body"])}" ({r["reviewer"] or "a customer"}, {r["date"] or "no date"}, {r["rating"]} stars)' for r in picked]
    return ("Customer reviews you may quote. A quote must be copied from ONE review exactly as written: never edited, shortened inside a sentence, corrected, polished or joined to another review, and no other customer words may be "
            "put in quotation marks. To use one, set the concept's \"quote\" to {\"review_id\": \"RV-...\", \"text\": \"the exact words\"}:\n" + "\n".join(lines))


def quoted_passages(text):
    """The passages a text puts in double quotation marks that are long enough to be a customer's words (four words or more)."""
    t = str(text or "")
    found = re.findall(r'"([^"]{%d,})"' % MIN_QUOTE_CHARS, squash(t))
    return [p for p in found if len(p.split()) >= MIN_QUOTE_WORDS]


def find_quote(passage, reviews):
    """The stored review a passage comes from, word for word, or None. A passage must sit inside ONE review's text (or its title): two reviews never join."""
    needle = squash(passage).strip(' .,"')
    if len(needle) < MIN_QUOTE_CHARS:
        return None
    for r in reviews:
        if needle in squash(r["body"]) or needle in r.get("title", ""):
            return r
    return None


QUOTE_FIELDS = ("hook", "alt_hook", "script", "visual_direction", "cta")


def check_quotes(brief, reviews):
    """Findings {where, rule, severity, message} for every customer quote in a brief. Each concept's structured quote must name a stored review and match it exactly; every quoted passage in its texts must come from one stored review."""
    findings = []
    by_id = {r["id"]: r for r in reviews}
    by_id.update({r["was"]: r for r in reviews if r.get("was") and r["was"] not in by_id})
    for n, c in enumerate(brief.get("concepts", []), start=1):
        label = f"concept {n} ({c.get('name', '')})"
        q = c.get("quote") or {}
        if q.get("text"):
            r = by_id.get(q.get("review_id"))
            if r is None:
                findings.append({"where": f"{label} quote", "rule": "quote_unknown_review", "severity": "error", "message": f"the quote names {q.get('review_id') or 'no review'}, which is not a stored review: a quote must come from a real review"})
            elif not squash(q["text"]).strip(' .,"') or (squash(q["text"]).strip(' .,"') not in squash(r["body"]) and squash(q["text"]).strip(' .,"') not in squash(r.get("title", ""))):          # AUDIT-FIX L01: the title is compared squashed like the body, and a quote that strips to nothing is never 'word for word' (an empty string is inside every text)
                findings.append({"where": f"{label} quote", "rule": "quote_not_verbatim", "severity": "error", "message": f"the quote is not word for word in review {r['id']} (never edited, shortened inside a sentence or combined): \"{squash(q['text'])[:100]}\""})
        for field in QUOTE_FIELDS:
            for passage in quoted_passages(c.get(field)):
                if not reviews:
                    findings.append({"where": f"{label} {field.replace('_', ' ')}", "rule": "quote_unverifiable", "severity": "error", "message": f"\"{passage[:80]}\" is a customer quote but no review is stored for this brand, so it cannot be verified: never invent a quote (collect the reviews first)"})
                elif find_quote(passage, reviews) is None:
                    findings.append({"where": f"{label} {field.replace('_', ' ')}", "rule": "quote_not_verbatim", "severity": "error", "message": f"\"{passage[:80]}\" is not word for word in any one stored review: never invent, combine or polish a quote"})
    return findings


def attribution(review):
    """The line under a quote: who said it, when, where and how many stars."""
    return f"{review['reviewer'] or 'a customer'}, {review['date'] or 'no date'} ({review.get('source') or 'review'}, {review['rating']} stars, {review['id']})"


# ---- which review app a shop uses, and readers for the ones with a public address ------------------------------------------------------------------------------------------------------------------------

APP_MARKERS = (("Judge.me", ("jdgm", "judge.me")), ("Okendo", ("okendo", "oke-widget", "okereviews")), ("Yotpo", ("yotpo",)), ("Stamped", ("stamped.io", "stamped-main-widget", "stamped-reviews")), ("Loox", ("loox.io", "loox-reviews", "loox-rating")),
               ("Junip", ("juniphq", "junip.co")), ("Reviews.io", ("reviews.io", "reviewsio")), ("Trustpilot", ("trustpilot",)), ("Fera", ("fera.ai",)), ("Ali Reviews", ("alireviews", "ali-reviews")), ("Rivyo", ("rivyo",)),
               ("Shopify Product Reviews", ("shopify-product-reviews", "spr-reviews", "spr-badge")), ("Growave", ("growave",)), ("Kudobuzz", ("kudobuzz",)), ("Opinew", ("opinew",)), ("Ryviu", ("ryviu",)), ("Trustoo", ("trustoo",)),
               ("Lipscore", ("lipscore",)), ("Air Reviews", ("airreviews", "air-reviews")))


def apps_in(html):
    """The review apps a product page's own HTML names (script addresses and widget class names are in the page even when the reviews are drawn later by scripts). In marker order."""
    lower = str(html or "").lower()
    return [name for name, marks in APP_MARKERS if any(m in lower for m in marks)]


_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_OKE_SUB = (re.compile(r"<meta[^>]+name=[\"']oke:subscriber_id[\"'][^>]+content=[\"'](" + _UUID + r")[\"']"), re.compile(r"<meta[^>]+content=[\"'](" + _UUID + r")[\"'][^>]+name=[\"']oke:subscriber_id[\"']"), re.compile(r"[\"']subscriberId[\"']\s*:\s*[\"'](" + _UUID + r")[\"']"), re.compile(r"data-oke-[a-z-]*subscriber[a-z-]*=[\"'](" + _UUID + r")[\"']"), re.compile(r"okendo[^\"'\s]{0,60}?(" + _UUID + ")"))
_OKE_PRODUCT = (re.compile(r"data-oke-reviews-product-id=[\"'](shopify-\d+)[\"']"), re.compile(r"[\"'](shopify-\d{6,})[\"']"))
_YOTPO_KEY = re.compile(r"yotpo\.com/(?:v1/loader/|v1/widget/)?([A-Za-z0-9]{30,})(?:/|[\"'?])")
_YOTPO_PID = (re.compile(r"data-yotpo-product-id=[\"'](\d+)[\"']"), re.compile(r"data-product-id=[\"'](\d+)[\"'][^>]*yotpo|yotpo[^>]*data-product-id=[\"'](\d+)[\"']"))


def _first(rxs, html):
    for rx in rxs:
        m = rx.search(html or "")
        if m:
            return next(g for g in m.groups() if g)
    return ""


def parse_okendo(text, handle="", url=""):
    """Reviews and the address of the next page from one answer of Okendo's public reviews address."""
    import json as _json
    try:
        data = _json.loads(str(text or "") or "{}")
    except ValueError:
        return [], ""
    if not isinstance(data, dict):
        return [], ""
    out = []
    for r in data.get("reviews") or []:
        if not isinstance(r, dict):
            continue
        who = (r.get("reviewer") or {}).get("displayName") if isinstance(r.get("reviewer"), dict) else ""
        review = make_review(r.get("body"), rating=r.get("rating"), title=r.get("title"), reviewer=who or "", date=r.get("dateCreated"), handle=handle, source="okendo reviews address", url=url)
        if review:
            out.append(review)
    nxt = str(data.get("nextUrl") or "")
    return out, ("https://api.okendo.io/v1" + nxt if nxt.startswith("/") else nxt)


def parse_yotpo(text, handle="", url=""):
    import json as _json
    try:
        data = _json.loads(str(text or "") or "{}")
    except ValueError:
        return []
    resp = data.get("response") if isinstance(data, dict) else None
    out = []
    for r in (resp or {}).get("reviews") or []:
        if not isinstance(r, dict):
            continue
        who = (r.get("user") or {}).get("display_name") if isinstance(r.get("user"), dict) else ""
        review = make_review(r.get("content"), rating=r.get("score"), title=r.get("title"), reviewer=who or "", date=r.get("created_at"), handle=handle, source="yotpo reviews address", url=url)
        if review:
            out.append(review)
    return out


def parse_yotpo_v3(text, handle="", url=""):
    """Reviews from Yotpo's newer storefront answer: {"reviews": [{id, title, content, score, createdAt, user: {displayName}}], "pagination": {...}}."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    rows = data.get("reviews") if isinstance(data, dict) else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        body = " ".join(str(row.get("content") or "").split())
        who = ((row.get("user") or {}).get("displayName") if isinstance(row.get("user"), dict) else "") or "A customer"
        when = str(row.get("createdAt") or row.get("created_at") or "")[:10]
        if body:
            out.append({"id": review_id(who, when, body), "who": who, "date": when, "title": " ".join(str(row.get("title") or "").split()), "body": body, "rating": int(row.get("score") or 0), "handle": handle, "url": url, "source": "yotpo storefront address"})
    return out


def app_hints(html, apps):
    """What the page itself shows of each review app that has no reader, or whose reader could not be built: the first few script or link addresses naming it (host and path only), so a missing reader can be written from evidence."""
    out = {}
    for app in apps:
        word = app.split()[0].lower().replace(".", "")
        found = []
        for m in re.finditer(r"(?:src|href)=[\"']([^\"']*" + re.escape(word) + r"[^\"']*)[\"']", str(html or ""), re.I):
            addr = re.sub(r"^https?:", "", m.group(1)).split("?")[0][:110]
            if addr not in found:
                found.append(addr)
        out[app] = found[:3]
    return out


def reader_gaps(html, apps, readers):
    """Why a named review app with a reader in the code got none for THIS page: the identifier the reader needs is not in the page's HTML (nothing is asked then, and the note says what was missing)."""
    have = {r["app"] for r in readers}
    gaps = []
    if "Okendo" in apps and "Okendo" not in have:
        gaps.append("Okendo is named but its subscriber id is not in the page's HTML" if not _first(_OKE_SUB, html) else "Okendo is named but its product id is not in the page's HTML")
    if "Yotpo" in apps and not any(a.startswith("Yotpo") for a in have):
        gaps.append("Yotpo is named but its app key is not in the page's HTML" if not _YOTPO_KEY.search(str(html or "")) else "Yotpo is named but its product id is not in the page's HTML")
    if "Judge.me" in apps and "Judge.me" not in have:
        gaps.append("Judge.me is named but the shop or product number is not in the page's HTML")
    return gaps


def reader_for(html, handle, url, per_page=10):
    """(the first reader that fits, apps) - see readers_for."""
    readers, apps = readers_for(html, handle, url, per_page)
    return (readers[0] if readers else None), apps


def readers_for(html, handle, url, per_page=10):
    """([readers], apps): every way to read this product's reviews that fits what the page NAMES, in the order the page names the apps, and the review apps the page names. A reader is {'app', 'product', 'id_source', 'source', 'first' (address),
    'next'(n, last answer) -> address or '', 'parse'(answer) -> reviews}. Judge.me, Okendo and Yotpo have public addresses for a product's reviews; the others are only named. A reader is offered ONLY for an app the page names: every Shopify page
    carries its own product number, so a Judge.me address could be built for any shop (it was, and answered 404 for shops that use Okendo and Yotpo). Several apps are often named on one page: the caller tries the readers in turn."""
    apps = apps_in(html)
    out = {}
    info = shop_info(html)
    if info["shop"] and info["product_id"]:                                          # built for any Shopify page; it is OFFERED only when the page names Judge.me (the filter on `apps` at the end)
        out["Judge.me"] = {"app": "Judge.me", "product": info["product_id"], "id_source": info["id_source"], "source": "judge.me widget (all review pages)", "first": page_url(info["shop"], info["product_id"], 1, per_page),
                "next": lambda n, last, s=info["shop"], p=info["product_id"]: page_url(s, p, n, per_page), "parse": lambda text: parse_page(text, handle, url)}
    sub, product = _first(_OKE_SUB, html), _first(_OKE_PRODUCT, html) or (f"shopify-{page_product_id(html)}" if page_product_id(html) else "")
    if "Okendo" in apps and sub and product:
        state = {"next": ""}

        def parse(text):
            got, state["next"] = parse_okendo(text, handle, url)
            return got
        out["Okendo"] = {"app": "Okendo", "product": product, "id_source": "the page's Okendo product", "source": "okendo reviews address", "first": f"https://api.okendo.io/v1/stores/{sub}/products/{product}/reviews?limit=25&orderBy=date+desc",
                         "next": lambda n, last: state["next"], "parse": parse}
    key, pid = _first((_YOTPO_KEY,), html), _first(_YOTPO_PID, html) or page_product_id(html)
    if "Yotpo" in apps and key and pid:
        out["Yotpo (new widget)"] = {"app": "Yotpo (new widget)", "product": pid, "id_source": "the page's Yotpo product", "source": "yotpo storefront address", "first": f"https://api-cdn.yotpo.com/v3/storefront/store/{key}/product/{pid}/reviews?page=1&perPage=100",
                                     "next": lambda n, last, k=key, p=pid: f"https://api-cdn.yotpo.com/v3/storefront/store/{k}/product/{p}/reviews?page={n}&perPage=100", "parse": lambda text: parse_yotpo_v3(text, handle, url)}
        out["Yotpo"] = {"app": "Yotpo", "product": pid, "id_source": "the page's Yotpo product", "source": "yotpo reviews address", "first": f"https://api-cdn.yotpo.com/v1/widget/{key}/products/{pid}/reviews.json?per_page={per_page}&page=1",
                        "next": lambda n, last, k=key, p=pid: f"https://api-cdn.yotpo.com/v1/widget/{k}/products/{p}/reviews.json?per_page={per_page}&page={n}", "parse": lambda text: parse_yotpo(text, handle, url)}
    return [out[k] for a in apps for k in ((a, f"{a} (new widget)") if a == "Yotpo" else (a,)) if k in out], apps
