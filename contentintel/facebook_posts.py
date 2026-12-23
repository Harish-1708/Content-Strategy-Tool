"""Facebook Page posts, collected the way Instagram posts are: from the brand's own Page and from the competitor Pages it follows.

Why: the Idea Bank had ads (Meta Ad Library), TikTok and Instagram, but a brand's and its competitors' ORGANIC Facebook posts were never read (Follow-up 11 item 45).

How, in order (each step says what it did; nothing is guessed):
 1. Pages: the brand's `social.facebook.pages` (research.yaml), its `ads.pages` addresses, and the benchmark brands whose Page the Ad Library already resolved (benchmarks.json).
 2. Browser: an ordinary Chromium that carries the dummy account's stored session (FACEBOOK_SESSION_B64: the same capture the Sessions workflow keeps), opens each Page, scrolls a little and keeps every JSON answer the page
    received; posts are read from that data by shape, and from the post links on the page when the data cannot be read. No login is ever typed, and a session Facebook does not accept stops the run for that site with a plain line.
 3. Apify (the backup, apify/facebook-posts-scraper) reads the same Pages when the browser could not, or when there is no stored session.
 4. The rows are saved as one collected record per Page (source "facebook"), each with its reactions, comments and shares attached, so the Idea Bank can score and use them like any other post.
Public posts only; nothing is posted, liked, followed or sent."""
import re
from urllib.parse import quote, urlparse

from . import collectors as C
from .browser import parse_json_text

SOURCE = "facebook"
ACTOR = "apify/facebook-posts-scraper"
PER_PAGE = 12
MAX_PAGES = 6
POST_LINK = re.compile(r"/(?:[\w.\-]+/)?(?:posts|videos|reel|reels|watch)/(?:pfbid\w+|\d+)|[?&](?:story_fbid|fbid)=\d+|/permalink\.php")
_ID_IN_LINK = re.compile(r"(?:posts|videos|reel|reels)/((?:pfbid)?\w+)|(?:story_fbid|fbid)=(\d+)|[?&]v=(\d+)")
LOGIN_WORDS = ("log in to facebook", "log into facebook", "you must log in", "create new account")


def page_url(item):
    """A Page address from a name, a handle or an address; '' when it is none of them."""
    text = str(item or "").strip()
    if not text:
        return ""
    if text.startswith("https://www.facebook.com/") or text.startswith("https://facebook.com/"):
        return text.split("?")[0].rstrip("/") if "profile.php" not in text else text
    if re.fullmatch(r"\d{6,}", text):
        return f"https://www.facebook.com/{text}"
    if re.fullmatch(r"[\w.\-]{3,}", text):
        return f"https://www.facebook.com/{quote(text)}"
    return ""


def pages_for(cfg, state=None, limit=MAX_PAGES):
    """[{url, name, role}]: configured Pages first, then the Ad Library's resolved benchmark Pages; the same Page never twice."""
    out, seen = [], set()

    def add(url, name, role):
        key = url.lower().rstrip("/")
        if url and key not in seen and len(out) < limit:
            seen.add(key)
            out.append({"url": url, "name": name, "role": role})
    for item in ((cfg.get("facebook") or {}).get("pages") or []):
        add(page_url(item), str(item)[:80], "configured")
    for item in ((cfg.get("ads") or {}).get("pages") or []):
        add(page_url(item), str(item)[:80], "own or followed")
    items = (state or {}).get("items") or {}
    from .benchmarks import SKIP_WORDS, norm_name
    skip = {norm_name(n) for n, v in (((cfg.get("ads") or {}).get("benchmark_pages")) or {}).items() if str(v).strip().lower() in SKIP_WORDS}          # ANSWERS-11 (N7): a page set to skip (by the owner, or auto-skipped by the benchmark checker) is never read here either; Collect #125 read Cotopaxi, Dollar Shave Club and Liquid Death for Swoveralls though they were set to skip
    for key, entry in items.items():
        if isinstance(entry, dict) and entry.get("status") == "resolved" and entry.get("page_id"):
            if skip and ({norm_name(key), norm_name(entry.get("name")), norm_name(entry.get("page_name"))} & skip):
                SKIPPED.append(str(entry.get("name") or key))
                continue
            add(page_url(str(entry["page_id"])), str(entry.get("name") or entry["page_id"]), "competitor")
    return out


SKIPPED = []                                                                                      # ANSWERS-11 (N7): the pages the last pages_for() left out because they are set to skip (said in the run's notes)


def _count(value):
    """A reaction, comment or share count from a number, a {count: n}/{total_count: n} object or a '1.2K' text; None when absent."""
    if isinstance(value, dict):
        for key in ("count", "total_count", "totalCount"):
            if key in value:
                return _count(value[key])
        return None
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.fullmatch(r"\s*([\d.,]+)\s*([kKmM]?)\s*", str(value))
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return int(n * {"": 1, "k": 1000, "m": 1000000}[m.group(2).lower()])


def _text_of(d):
    for key in ("message", "text", "story", "description"):
        value = d.get(key)
        if isinstance(value, dict):
            value = value.get("text")
        if isinstance(value, str) and value.strip():
            return value
    return ""


def normalize_post(d, page=None):
    """One Facebook post row from a page-data or Apify object, or None when it has no post id or no words/pictures to learn from."""
    if not isinstance(d, dict):
        return None
    ident = C._get(d, "post_id", "postId", "legacy_story_hideable_id", "id")
    url = C._get(d, "postUrl", "permalink_url", "wwwURL", "url", "topLevelUrl")
    if not ident and isinstance(url, str):
        m = _ID_IN_LINK.search(url)
        ident = next((g for g in m.groups() if g), None) if m else None
    if not ident:
        return None
    text = _text_of(d)
    media = d.get("media") if isinstance(d.get("media"), list) else []
    picture = C._get(d, "full_picture", "image", "thumbnail") or (C._get(media[0], "thumbnail", "photo_image", "image") if media and isinstance(media[0], dict) else "")
    if isinstance(picture, dict):
        picture = picture.get("uri") or picture.get("url") or ""
    if not text and not picture:
        return None
    author = d.get("author") if isinstance(d.get("author"), dict) else {}
    owner = d.get("pageName") or d.get("page_name") or author.get("name") or ""
    if not owner and page:
        owner = page.get("name", "")
    reactions = C._first_number(_count(d.get("reaction_count")), _count(d.get("reactions")), _count(d.get("likes")), _count(d.get("likesCount")), _count(d.get("i18n_reaction_count")))
    comments = C._first_number(_count(d.get("comment_count")), _count(d.get("comments")), _count(d.get("commentsCount")))
    shares = C._first_number(_count(d.get("share_count")), _count(d.get("shares")), _count(d.get("sharesCount")))
    views = C._first_number(_count(d.get("viewsCount")), _count(d.get("video_view_count")), _count(d.get("playCount")))
    if not isinstance(url, str) or not url.startswith("http"):
        url = (page or {}).get("url", "").rstrip("/") + f"/posts/{ident}" if page else ""
    return C._row(SOURCE, str(ident), handle=str(owner or ""), text=text, url=url.split("?")[0] if "story_fbid" not in url else url,
                  posted_at=C._iso(C._get(d, "time", "timestamp", "creation_time", "created_time")),
                  likes=reactions, comments=comments, shares=shares, views=views, media_url=str(picture or ""),
                  found_via=(page or {}).get("role", ""))


def _is_post(d):
    if not isinstance(d, dict):
        return False
    has_id = bool(C._get(d, "post_id", "postId", "legacy_story_hideable_id"))
    has_words = bool(_text_of(d))
    has_signal = any(k in d for k in ("reaction_count", "comment_count", "share_count", "likes", "likesCount", "i18n_reaction_count", "feedback"))
    return has_id and (has_words or has_signal) or (bool(C._get(d, "postId", "postUrl")) and has_words)


def posts_in_data(responses, page=None):
    """Post rows found anywhere in the JSON answers a Page's own scripts received, by shape."""
    found = {}
    for response in responses:
        for d in C._walk(response):
            if _is_post(d):
                row = normalize_post(d, page)
                if row:
                    C._merge(found, row)
    return found


def posts_in_links(links, page=None):
    """The post links on the page, when its data could not be read: one row each (address and the link's own words)."""
    found = {}
    for link in links or []:
        href = str(link.get("href", ""))
        if not POST_LINK.search(href):
            continue
        m = _ID_IN_LINK.search(href)
        ident = next((g for g in m.groups() if g), None) if m else None
        if not ident:
            continue
        row = C._row(SOURCE, ident, handle=(page or {}).get("name", ""), url=href.split("?")[0] if "story_fbid" not in href else href,
                     text=link.get("text", ""), found_via=(page or {}).get("role", ""))
        found.setdefault(row["item_id"], row)
    return found


def logged_out(text, url=""):
    low = (text or "").lower()
    return "/login" in (url or "") or any(w in low for w in LOGIN_WORDS)


def read_pages_with_browser(pages, state_dict, per_page=PER_PAGE, scrolls=3, wait_seconds=5, launcher=None):
    """(rows, notes): each Page opened in an ordinary Chromium carrying the stored session. `launcher` is for tests: a callable(page_url) -> (responses, links, body_text, final_url)."""
    notes, rows = [], []
    if launcher is None:
        try:
            from playwright.sync_api import sync_playwright
        except Exception:                                                                    # noqa: BLE001
            return [], ["no browser is installed in this run"]
        pw_cm = sync_playwright()
        pw = pw_cm.__enter__()
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(storage_state=state_dict, viewport={"width": 1366, "height": 900}, locale="en-US")

        def launcher(url):                                                                   # noqa: E306
            answers = []
            page = context.new_page()
            page.set_default_timeout(30000)

            def on_response(response):
                try:
                    if "json" in (response.headers.get("content-type") or "").lower() or "graphql" in response.url:
                        answers.append(response.text())
                except Exception:                                                            # noqa: BLE001
                    return
            page.on("response", on_response)
            try:
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(int(wait_seconds * 1000))
                for _ in range(scrolls):
                    page.mouse.wheel(0, 1600)
                    page.wait_for_timeout(2000)
                links = page.eval_on_selector_all("a[href]", "els => els.map(e => ({href: e.href, text: (e.innerText || '').slice(0, 300)}))")
                return [d for text in answers for d in parse_json_text(text)], links, page.inner_text("body")[:4000], page.url
            finally:
                page.close()
        closer = lambda: (browser.close(), pw_cm.__exit__(None, None, None))                 # noqa: E731
    else:
        closer = lambda: None                                                                # noqa: E731
    try:
        for page in pages:
            try:
                responses, links, body, final = launcher(page["url"])
            except Exception as exc:                                                         # noqa: BLE001 - one Page failing never stops the others
                notes.append(f"{page['name']}: the browser could not read it ({type(exc).__name__})")
                continue
            if logged_out(body, final):
                notes.append("Facebook did not accept the stored session (it showed the login page): refresh FACEBOOK_SESSION_B64 with the Sessions workflow; the remaining Pages were not opened")
                break
            found = posts_in_data(responses, page)
            from_json = len(found)
            for k, v in posts_in_links(links, page).items():
                found.setdefault(k, v)
            got = list(found.values())[:per_page]
            notes.append(f"{page['name']}: {len(got)} post(s) ({from_json} from the page's data, {len(got) - min(from_json, len(got))} from its links)")
            for row in got:
                rows.append((page, row))
    finally:
        closer()
    return rows, notes


def apify_input(pages, per_page=PER_PAGE):
    return {"startUrls": [{"url": p["url"]} for p in pages], "resultsLimit": per_page}


def read_pages_with_apify(apify, pages, per_page=PER_PAGE, max_cost=1.0):
    """(rows, notes): the Pages read by the Apify actor. Pages are matched back by the post's own page name or address; a post of an unknown Page keeps the first Page's role."""
    notes = []
    try:
        from . import route_ladder as _RLx
        _RLx.set_trigger("NO_FREE_ROUTE")                                                     # FOLLOW-UP 58: Facebook Pages have no free reader in this tool: the owner-labelled reason (a cookie reader is the open build, see the answer file)
        items = apify.run(ACTOR, apify_input(pages, per_page), max_items=per_page * len(pages), max_cost_usd=max_cost)
    except Exception as exc:                                                                 # noqa: BLE001 - the reason is printed, never raised past a Page read
        return [], [f"Apify could not read the Pages: {str(exc)[:200]}"]
    rows = []
    for item in items or []:
        role = pages[0]
        for p in pages:
            slug = urlparse(p["url"]).path.strip("/").lower()
            if slug and slug in str(item.get("pageUrl") or item.get("url") or item.get("facebookUrl") or "").lower():
                role = p
                break
        row = normalize_post(item, role)
        if row:
            rows.append((role, row))
    notes.append(f"Apify read {len(rows)} post(s) from {len(pages)} Page(s)")
    return rows, notes


def collect_brand(brand, cfg, state, store, now, run_id, *, state_dict=None, apify=None, backend="auto", launcher=None, per_page=PER_PAGE):
    """Read the brand's Pages and save the posts. Returns (saved_new, notes). Nothing configured or resolved: a plain line saying what to add."""
    from . import apify_gateway as _GWb
    _GWb.set_brand(getattr(brand, "slug", "") or "")                                       # FOLLOW-UP 71 item 6: the breaker is scoped by site + this brand's session
    del SKIPPED[:]
    pages = pages_for(cfg, state)
    skipped_now = list(SKIPPED)
    if not pages:
        return 0, [f"{brand.slug}: no Facebook Pages to read: add pages under social.facebook.pages in its research.yaml (or run Collect with the Ad Library, which resolves the competitor Pages)"]
    notes, got = [], []
    if skipped_now:
        notes.append(f"{brand.slug}: skipped (set to skip in research.yaml or by the benchmark checker): {', '.join(skipped_now)}")          # ANSWERS-11 (N7)
    if backend in ("auto", "browser") and (state_dict is not None or launcher is not None):
        got, more = read_pages_with_browser(pages, state_dict, per_page, launcher=launcher)
        notes += more
    elif backend in ("auto", "browser"):
        notes.append("no stored Facebook session (FACEBOOK_SESSION_B64 is not set)")
    if not got and backend in ("auto", "apify"):
        if apify is None:
            notes.append("no APIFY_TOKEN, so the backup reader was not used")
        else:
            got, more = read_pages_with_apify(apify, pages, per_page)
            notes += more
    stored = store.read_collected(brand.slug)
    known = {i.get("item_id") for rec in stored for i in rec.get("items", [])}
    by_page, new = {}, 0
    for page, row in got:
        by_page.setdefault(page["url"], (page, []))[1].append(row)
    refreshed = _refresh_known_counts(stored, [r for _p, r in got if r["item_id"] in known], now)     # AUDIT-FIX D01: a post already stored gets its counts updated where it is, never stored again
    if refreshed:
        store.rewrite_collected(brand.slug, stored)
    for url, (page, rows) in by_page.items():
        fresh = [r for r in rows if r["item_id"] not in known]
        new += len(fresh)
        known.update(r["item_id"] for r in rows)
        store.append_collected(brand.slug, {"at": now, "run": run_id, "source": SOURCE, "key": C._key(SOURCE, [url]), "seeds": {"pages": [url]},
                                            "via": "apify" if any("Apify" in n for n in notes) and not state_dict else "browser",
                                            "from_site_data": len(rows), "from_links": 0, "items": fresh, "already_stored": len(rows) - len(fresh)})     # AUDIT-FIX D01: only the NEW posts are stored (the record is still the visit)
    notes.append(f"{brand.slug}: {len(got)} Facebook post(s) read from {len(by_page)} Page(s), {new} new" + (f"; {refreshed} already-stored post(s) had their counts updated in place (not stored again)" if refreshed else ""))
    return new, notes


COUNT_FIELDS = ("likes", "comments", "shares", "views")


def _refresh_known_counts(stored, rows, now):
    """AUDIT-FIX D01: the same Page posts were stored again on every Collect (about 312 copies of a post per Page). Each re-read post now updates the reactions, comments, shares and views of the
    record that already holds it (the newest copy when older runs left several), and that copy says when its counts were last read. Returns how many stored posts changed."""
    latest = {r["item_id"]: r for r in rows}
    where = {}
    for rec in stored:
        if rec.get("source") != SOURCE:
            continue
        for item in rec.get("items", []):
            if item.get("item_id") in latest:
                where[item["item_id"]] = item                                              # the newest copy wins (records are in the order they were written)
    changed = 0
    for item_id, item in where.items():
        row = latest[item_id]
        diff = {k: row[k] for k in COUNT_FIELDS if row.get(k) is not None and row.get(k) != item.get(k)}
        if diff:
            item.update(diff)
            item["counts_read_at"] = now
            changed += 1
    return changed


def add_parsers(sub, common):
    p = sub.add_parser("facebook", help="read the brand's own and its competitors' public Facebook Page posts into the collected store (the Idea Bank then scores them); the browser carries the stored FACEBOOK_SESSION_B64, Apify is the backup")
    common(p)
    p.add_argument("--brand", default="all")
    p.add_argument("--all", dest="all_brands", action="store_true", help="every brand (the same as --brand all; kept so an older workflow line still works)")
    p.add_argument("--backend", choices=["auto", "browser", "apify"], default="auto")
    p.add_argument("--per-page", type=int, default=PER_PAGE, help="the most posts kept per Page")


def run_facebook(args, store, now, environ=None, launcher=None, apify=None):
    """Exit code 0 when every brand was read or had nothing configured, 1 when a brand had Pages but no post could be read."""
    import os
    import secrets
    from . import benchmarks as bench
    from . import research as research_mod
    from . import sessions as sessions_mod
    from .apify import build_apify
    from .brands import list_brand_slugs, load_brand
    environ = os.environ if environ is None else environ
    state_dict, why = None, ""
    raw = (environ.get("FACEBOOK_SESSION_B64") or "").strip()
    if raw:
        try:
            state_dict = sessions_mod.decode_session(raw)
        except sessions_mod.SessionProblem as exc:
            why = f"FACEBOOK_SESSION_B64 could not be used: {exc}"
    if apify is None:
        apify = build_apify(environ)
    from .apify import capped
    from .research_tools import _collect_apify_cap
    raw_pool = apify
    apify = capped(raw_pool, store, now, _collect_apify_cap(args), "collect")                                  # F20 M16: this read counts against the month's shared cap too
    if why:
        print(f"facebook: {why}")
    worst, run_id = 0, secrets.token_hex(4)
    every = args.brand == "all" or getattr(args, "all_brands", False)
    for slug in list_brand_slugs(args.brands_dir) if every else [args.brand]:
        brand = load_brand(slug, args.brands_dir)
        cfg = research_mod.load_brand_research(brand, root=args.brands_dir)["collect"]
        state = bench.clean_state(store.read_benchmarks(slug))
        from . import benchmark_check as _BC
        cfg = _BC.with_auto_skips(cfg, _BC.load_checks(store.data_dir, slug), _BC.check_fit_on(getattr(args, "research_config", "research.yaml")))          # ANSWERS-11: the checker's auto-skips are honoured here too (owner switch collectors.benchmarks.check_fit)
        new, notes = collect_brand(brand, cfg, state, store, now, run_id, state_dict=state_dict, apify=apify, backend=args.backend, launcher=launcher, per_page=args.per_page)
        for line in notes:
            print(f"facebook: {line}")
        if any(n.startswith(f"{slug}: 0 Facebook post(s)") for n in notes):
            worst = 1
    from .apify import settle_items
    line = settle_items(raw_pool, store, now, 0, "the Facebook Pages")
    if line:
        print(f"facebook: {line}")
    return worst
