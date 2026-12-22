"""`reviews`: fill and read the brands' customer-review stores (see reviews.py). import = the Judge.me export file (the complete route), collect = the Judge.me widget on each product page of the brand's own shop (the first page of
each product's reviews), status = what is stored. Nothing here writes to a brand's shop or Judge.me; no email address or IP address is read or kept."""
import time
from pathlib import Path

from .clip import clip as _clip
from . import review_sniff as SN
from . import reviews as R
from .brands import list_brand_slugs, load_brand


def add_parsers(sub, common):
    p = sub.add_parser("reviews", help="customer reviews kept word for word, so a brief can quote them and be checked: import the Judge.me export, collect from the product pages, or show what is stored")
    common(p)
    p.add_argument("--action", choices=["status", "import", "collect", "correct-counters"], default="status")
    p.add_argument("--confirm-rewrite", action="store_true", help="correct-counters: really rewrite the stored counters (without it the action only shows what it would change; the rewrite is for the owner to order)")
    p.add_argument("--brand", default="all")
    p.add_argument("--file", default="", help="import: the Judge.me export (CSV) in the repository; default imports/<brand>-judgeme-reviews.csv")
    p.add_argument("--max-products", type=int, default=0, help="collect: the most products to read per brand (0 = all of them)")
    p.add_argument("--pause", type=float, default=1.0, help="collect: seconds between two requests")
    p.add_argument("--per-page", type=int, default=10, help="collect: reviews asked of Judge.me per page")
    p.add_argument("--time-budget", type=int, default=150, help="collect: minutes after which no new product is started (the next run continues)")
    p.add_argument("--topup-days", type=int, default=28, help="collect: a product read in full is topped up again after this many days")
    p.add_argument("--force", action="store_true", help="collect: top up every product now, whatever the date")
    p.add_argument("--no-sniff", action="store_true", help="collect: do not open a product page in a browser to find the address its review widget calls (on by default; used only when no per-app reader answered)")


def _slugs(args):
    return list_brand_slugs(args.brands_dir) if args.brand == "all" else [args.brand]


STOP_AFTER_REFUSALS = 3              # a review app whose page address refuses this many products in a row, without ever answering one, is not asked again in this run (the other apps a page names still are)


def _days_between(old, new):
    from datetime import date
    try:
        return (date.fromisoformat(str(new)[:10]) - date.fromisoformat(str(old)[:10])).days
    except ValueError:
        return 10 ** 6


SNIFF_GIVE_UP = 8                   # products in a row whose page, watched in a browser (buttons pressed, rendered page read), held no reviews: the browser is not used again in this run. 3 was too few: a store whose first products are gift cards or samples with no reviews stopped the browser before it reached a product that has some; 8 costs at most ~3 minutes of wasted watching and any success resets the count


SITE_PAGES_DEFAULT = ("/", "/pages/reviews", "/pages/testimonials", "/pages/customer-reviews")      # pages that carry a brand's own review wall when no product page holds any


def site_review_pages(brands_dir, slug):
    """(configured, [paths]): brand.yaml's review_pages (pages of the shop that hold reviews written into the page itself, such as DeFi's #defi-reviews wall) when it names some, else the defaults (used only when the products gave no review at all)."""
    import yaml
    try:
        raw = yaml.safe_load(open(Path(brands_dir) / slug / "brand.yaml", encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        raw = {}
    named = [str(x) for x in (raw.get("review_pages") or []) if str(x).startswith("/")]
    return bool(named), (named or list(SITE_PAGES_DEFAULT))


def _site_pages_pass(slug, brand, args, store, now, sniff, stats):
    """Follow-up 13 item 3c: DeFi's reviews ("REAL PEOPLE. REAL RESULTS.", section #defi-reviews) are written into a page of the shop, not into any product page, so reading products found 0 of them. After the products, the shop's review pages are opened in the browser and the rendered page is read through the same parser. Only for a brand whose review_pages names pages, or whose products gave no review at all."""
    if sniff is None:
        return stats
    configured, paths = site_review_pages(args.brands_dir, slug)
    stored_from_products = [r for r in R.load(store, slug).get("reviews", []) if not str(r.get("handle", "")).startswith("site:")]
    if not configured and stored_from_products:
        return stats
    for path in paths:
        handle = "site:" + path
        url = f"https://{brand.domain}{path}"
        try:
            answers = sniff(url)
        except Exception as exc:                                                                     # noqa: BLE001 - a diagnostic, never a failure
            stats["notes"].append(f"{handle}: the browser could not open it ({exc.__class__.__name__})")
            continue
        best = SN.best_answer(answers or [], brand.domain)
        if not best:
            stats["notes"].append(f"{handle}: no review list in the rendered page or its requests")
            continue
        addr, first_text, _count = best
        reader = SN.build_reader(addr, SN.host_of(addr), handle)
        rows = reader["parse"](first_text) if addr.startswith(SN.DOM_ADDRESS) else (SN.merge_answers(answers, addr, handle=handle, source=reader["source"]) or reader["parse"](first_text))
        for r in rows:
            r["handle"], r["source"] = handle, reader["source"]
        added, _total = R.merge(store, slug, rows, reader["source"], now,
                                progress={handle: {"complete": True, "pages": 1, "found": len({r["id"] for r in rows}), "note": f"the shop page {path} holds its reviews in the page itself", "read_at": now, "topup_at": now, "app": reader["app"], "product_id": "", "id_source": "", "shared_with": ""}})
        stats["found"] += len({r["id"] for r in rows})
        stats["new"] += added
        stats["notes"].append(f"{handle}: {len(rows)} review(s) read from the rendered shop page, {added} new")
    return stats


def collect_brand(slug, args, store, now, get, sleep, clock, sniff=None):
    """Read the brand's reviews from the public review apps, ALL of them. Each product page names the review app(s) the shop uses (Judge.me, Okendo, Yotpo ...); every reader that fits is TRIED in turn until one answers with reviews (naming
    an app does not say which one holds them), then that app's own public pages are read one after another until an empty page or a page with nothing new to this run: there is no page limit, the data ends the reading (the run's time
    limit is the safety net: a run that reaches it is continued by the next one). A product already read in full is only topped up (newest pages until one holds nothing new) and only when its last top-up is older than --topup-days.
    A product page that answers 404 is a product the store no longer has: it is recorded as gone, not retried every run. Progress is saved after every product. Returns 1 when nothing at all could be read."""
    brand = load_brand(slug, args.brands_dir)
    latest = store.load_latest(slug) or {}
    handles = sorted({p["handle"] for p in (latest.get("products") or {}).values() if isinstance(p, dict) and p.get("handle")})
    if args.max_products > 0:
        handles = handles[:args.max_products]
    if not handles or not brand.domain:
        print(f"{slug}: no product pages to read (no catalogue yet, or the brand has no shop address)")
        return 0
    data = R.load(store, slug)
    state = dict(data.get("collect") or {})
    off = sorted(h for h, e in state.items() if h not in set(handles) and isinstance(e, dict) and not e.get("gone"))              # F21 item 23: held from earlier runs, no longer in the catalogue: these are not visited again, and the run says so
    stale = [h for h in off if not state[h].get("complete") and not state[h].get("retired")]
    if stale:                                                                                                                   # an early stop at the retired 600-page limit (or any other stop) on a product the store no longer lists: the product's reviews are held under the product that was read first (a store-wide set), so nothing is lost; the note stops saying the read is pending
        R.merge(store, slug, [], "", now, progress={h: dict(state[h], retired=True, note=f"no longer in the catalogue: not read again (the earlier stop '{str(state[h].get('note', ''))[:60]}' no longer applies); its reviews stay held") for h in stale})
        state = dict(R.load(store, slug).get("collect") or {})
    if off:
        print(f"{slug}: {len(off)} product(s) hold reviews from earlier runs but are no longer in the catalogue, so they are not visited again: " + ", ".join(off[:8]) + (f" and {len(off) - 8} more" if len(off) > 8 else "") + (f" ({len(stale)} of them had stopped short and are now marked retired, not pending)" if stale else ""))

    def needs(handle):
        entry = state.get(handle) or {}
        return not entry.get("complete") or args.force or _days_between(entry.get("topup_at", ""), now) >= args.topup_days
    todo = todo_order([h for h in handles if needs(h)], state)                                                                    # products never read in full come first, the one with the LARGEST unread remainder first (FOLLOW-UP 76 item 20: the next run RESUMES what a time limit or a ceiling left)
    if not todo:
        newest = max((e.get("topup_at", "") for e in state.values()), default="")
        print(f"{slug}: up to date: all {len(handles)} product(s) were read in full and topped up on {newest[:10] or 'an earlier run'}; the next top-up is due {args.topup_days} days after that")
        return 0
    sniff_all = sniff                                                                                    # the browser as handed in: the shop pages (DeFi) are opened with it even after the product pages made the run give up on it
    deadline = clock() + max(1, args.time_budget) * 60
    stats = {"products": 0, "pages": 0, "found": 0, "new": 0, "complete": 0, "gone": 0, "notes": []}
    seen_in_run, app_counts = {}, {}                                                                   # review id -> the product it was first read from in THIS run; how many products name each review app
    sniff_misses, sniff_seen = 0, []                                                                   # products in a row the browser found no review list on; the hosts those pages called (named in the run's notes)
    refusals, worked, dead = {}, set(), set()                                                          # per review app: refusals in a row, apps that have answered, apps given up on in this run
    for handle in todo:
        if clock() > deadline:
            stats["notes"].append(f"stopped at the time limit ({args.time_budget} minutes) with {len(todo) - stats['products']} product(s) still to read: the next run continues from there")
            break
        url = f"https://{brand.domain}/products/{handle}"
        status, html = get(url)
        sleep(max(0.0, args.pause))
        if status in (404, 410):
            probe_status, _probe = get(f"https://{brand.domain}/products/{handle}.json")                                    # the store's own product data: the page address alone is not proof that the store dropped the product
            sleep(max(0.0, args.pause))
            if probe_status not in (404, 410):                                                                              # only a second 404/410 is proof: a 200 (still listed), a 500 or a 429 (the store was busy) leaves the product alone
                stats["notes"].append(f"{handle}: the product page answered {status} but the store's own product data answered {probe_status or 'nothing'} (not 404 or 410): not marked gone, asked again next run")
                continue
            R.merge(store, slug, [], "", now, progress={handle: {"complete": True, "gone": True, "pages": 0, "found": 0, "read_at": now, "topup_at": now, "app": "", "product_id": "", "id_source": "", "shared_with": "",
                                                                  "note": f"the product page answered {status} and the store's own product data answered {probe_status}: the store no longer has this product (the catalogue copy is older than the store)"}})
            state[handle] = R.load(store, slug)["collect"][handle]
            stats["gone"] += 1
            stats["notes"].append(f"{handle}: gone from the store (the page answered {status})")
            continue
        if status != 200 or not html:
            stats["notes"].append(f"{handle}: the product page answered {status or 'nothing'}")
            continue
        known = {r["id"] for r in R.load(store, slug).get("reviews", [])}
        first_reading = not (state.get(handle) or {}).get("complete")
        found = R.parse_widget(html, handle=handle, url=url)
        readers, apps = R.readers_for(html, handle, url, args.per_page)
        for app in apps:
            app_counts[app] = app_counts.get(app, 0) + 1
        pages, complete, note, shared_with = 0, False, "", ""
        chosen, tried = None, []
        gaps = R.reader_gaps(html, apps, readers)
        for reader in readers:
            app = reader["app"]
            if app in dead:
                tried.append(f"{app}: not asked (it refused {STOP_AFTER_REFUSALS} products in a row in this run)")
                continue
            st, text = get(reader["first"])
            sleep(max(0.0, args.pause))
            if st != 200:
                refusals[app] = refusals.get(app, 0) + 1
                if refusals[app] >= STOP_AFTER_REFUSALS and app not in worked:
                    dead.add(app)
                    stats["notes"].append(f"{app}'s page address refused {STOP_AFTER_REFUSALS} products in a row without answering one, so it is not asked again in this run (the other apps the pages name still are)")
                tried.append(f"{app}'s page address answered {st or 'nothing'} on page 1")
                continue
            first = reader["parse"](text)
            if not first:
                tried.append(f"{app}: its first page holds no reviews for this product")
                continue
            refusals[app] = 0
            worked.add(app)
            chosen, answer, got = reader, text, first
            break
        sniff_note = ""
        browser_ran = False                                                                                  # set only when the browser was really used for THIS product
        if not chosen and sniff is not None and html:                                                      # no per-app reader answered: watch what the page itself asks for (review_sniff.py), whichever app serves the reviews
            answers = sniff(url)
            browser_ran = answers is not None
            if answers is None:
                stats["notes"].append("no browser is installed in this run, so the page's own review requests could not be watched (the Reviews workflow installs one)")
                sniff = None
                sniff_all = None                                                                         # no browser at all: the shop pages cannot be opened either
            else:
                best = SN.best_answer(answers, brand.domain)
                if best:
                    addr, first_text, _count = best
                    reader = SN.build_reader(addr, SN.host_of(addr), handle)
                    got = reader["parse"](first_text)
                    if not addr.startswith(SN.DOM_ADDRESS):                                        # every page the "SEE MORE REVIEWS" presses made the widget ask for, once each
                        merged = SN.merge_answers(answers, addr, handle=handle, source=reader["source"])
                        if len(merged) > len(got):
                            got = merged
                            reader["next"] = lambda n, answer: None                                # the browser already asked for the later pages itself
                            stats["notes"].append(f"{handle}: pressing the page's more-reviews button gave {len(merged)} reviews (the first answer held {len(SN.parse_generic(first_text))})")
                        total = SN.claimed_total(first_text)
                        if total and total > len(got):
                            stats["notes"].append(f"{handle}: the review app says {total} reviews, {len(got)} were read from the page")
                    chosen, answer = reader, first_text
                    if reader["app"] not in worked:
                        stats["notes"].append(f"the reviews on {handle} come from {SN.host_of(addr)} (found by watching the page's own requests)")
                    worked.add(reader["app"])
                    sniff_misses = 0
                else:
                    sniff_misses += 1
                    hosts = SN.called_hosts(answers, brand.domain)
                    for h in hosts:
                        if h not in sniff_seen:
                            sniff_seen.append(h)
                    sniff_note = "watched in a browser, the page called " + (", ".join(hosts) if hosts else "no other host") + " and none of its JSON answers held a list of reviews"
                    if sniff_misses >= SNIFF_GIVE_UP:
                        stats["notes"].append(f"the browser found no review list on {SNIFF_GIVE_UP} products in a row, so it is not used again for products in this run (the shop's own review pages are still opened); hosts the pages called: " + (", ".join(sniff_seen) or "none"))
                        sniff = None
        first_claim = SN.claimed_total(answer) if (chosen and answer) else None                              # the app's stated total is read from the FIRST page (the last page's text may hold none)
        last_claim = first_claim                                                                           # FOLLOW-UP 74 item 20: ONE total for the whole product: the app's NEWEST stated one (the default-order loop below moves it), used by the unread remainder AND by the completeness check, so the two can never disagree
        known_for_handle = {r["id"] for r in R.load(store, slug).get("reviews", []) if r.get("handle") == handle}
        if chosen:
            reader, n = chosen, 1
            first_page_ids = {r["id"] for r in got}                                                  # the default order's first page: a sort or filter route that gives the SAME first page ignored its parameter
            end_reason, last_claim = "", first_claim                                                  # FOLLOW-UP 73 item 20: WHY the default order stopped (the sort and star routes are triggered by this, not by words in the note), and the newest total the app stated
            repeat_pages, page_sigs = 0, set()                                                       # FOLLOW-UP 71 item 20: pages that gave nothing new in a row, and the id-sets of the pages already read (a page whose set was read before means the app is LOOPING)
            while True:
                for r in got:
                    r["handle"], r["source"] = handle, reader["source"]
                found += got
                pages += 1
                fresh = [r for r in got if r["id"] not in seen_in_run]
                _sig = hash(tuple(sorted(r["id"] for r in got)))                                       # a stable fingerprint of the page's review ids: the SAME page again is a loop, not progress
                _looping = _sig in page_sigs
                page_sigs.add(_sig)
                _own_repeat = bool(got) and not fresh and all(seen_in_run.get(r["id"]) == handle for r in got if r["id"] in seen_in_run)
                if not fresh and _own_repeat and not _looping and repeat_pages < REPEAT_PATIENCE and clock() <= deadline:
                    repeat_pages += 1                                                                # this product's own page had only reviews already read (Judge.me repeats some at about page 100): keep paging a few more pages before giving up, a later page may be new
                    fresh = ["continue"]
                elif fresh:
                    repeat_pages = 0
                if not fresh:                                                                        # nothing this page gave is new to THIS run: the same reviews come back (a store-wide set shared by the products, or an address that ignores the page)
                    owner = next((seen_in_run[r["id"]] for r in got if r["id"] in seen_in_run), handle)
                    shared_with = owner if owner != handle else ""
                    end_reason = "shared" if owner != handle else "repeat"
                    complete = True
                    note = (f"gives the same reviews as {owner} (a store-wide set, not this product's own): stopped after page {n}" if owner != handle else f"page {n} repeated reviews already read from this product: stopped" + (f" (after {repeat_pages} more page(s) past the first repeat, and the app then gave {'a page it had already given' if _looping else 'nothing new'})" if repeat_pages else ""))
                    break
                for r in fresh:
                    if isinstance(r, dict):
                        seen_in_run[r["id"]] = handle
                if not first_reading and all(r["id"] in known for r in got) and (len({k for k in known_for_handle}) > len(got) or (first_claim and first_claim <= len(known_for_handle))):
                    end_reason = "caught_up"
                    complete = True                                                                  # a top-up has caught up with what is stored: only when MORE than this one page is stored for the product, or the app's stated total is already stored (F14 item 3: DudeRobe products stored 10 once, every top-up saw "page 1 all known" and never read page 2, so "10 of 342" stayed)
                    break
                if clock() > deadline:
                    end_reason = "time"
                    note = f"stopped at the run's time limit after page {n}: the next run continues"
                    break
                address = reader["next"](n + 1, answer)
                if not address:
                    end_reason = "nonext"
                    complete = True                                                                  # the app named no further page
                    break
                n += 1
                st, answer = get(address)
                sleep(max(0.0, args.pause))
                if st != 200:
                    end_reason = "http"
                    note = f"{reader['app']}'s page address answered {st or 'nothing'} on page {n}"
                    break
                _restated = SN.claimed_total(answer)
                if _restated and _restated != last_claim:                                            # the app CORRECTED its total on a later page: the remainder is judged against the newest figure, and the change is said
                    stats["notes"].append(f"{handle}: Judge.me restated its total on page {n}: {_restated} (the first page said {last_claim or 'none'}); the unread remainder uses {_restated}")
                    last_claim = _restated
                got = reader["parse"](answer)
                if not got:
                    end_reason = "empty"
                    complete = True                                                                  # an empty page: that was the last one
                    break
            held_now = len({r["id"] for r in found} | known_for_handle)
            _claim = last_claim or first_claim
            if reader["app"] == "Judge.me" and _claim and _claim > held_now and end_reason in ("repeat", "nonext", "empty"):          # FOLLOW-UP 73 item 20: triggered by WHY the default order stopped (it repeated, named no further page, or gave an empty page) while reviews are still unread; not by a phrase in a note, and never after a time limit, an HTTP error or a store-wide shared set
                # F19 item 23(a): the review app stops giving NEW reviews at about page 100 of its default order (indoorcamo: 1014 of 2467, page 101 repeated). Other sort orders reach other reviews: each is tried, a few
                # pages first; one that gives nothing new is dropped at once, and what each gave is said. UNPROVEN live: the sort names are Judge.me's widget options and no run has used them.
                _held0 = len({r["id"] for r in found} | known_for_handle)
                _per = max(1, int(getattr(args, "per_page", 0) or 10))
                dry_limit = dry_patience(_held0, _per)                                              # FOLLOW-UP 72 item 20: NOT a flat 3 dry pages: a route that starts inside what is already held (page 1 .. page ~held/per) is all dry by design; only a run of dry pages LONGER than the held part is evidence that the route has nothing new (Reviews #23: indoorcamo 1081 of 2532 held, page 101 repeated: the unread part starts near page 100)
                default_first_ids = first_page_ids
                for kind, order in [("sort_by", o) for o in SORT_ORDERS] + [("rating", s) for s in RATING_FILTERS]:
                    gained, dry, page2 = 0, 0, 0
                    route_first_ids = None
                    while page2 < MAX_SORT_PAGES and clock() <= deadline:
                        page2 += 1
                        base = reader["next"](page2, answer) if page2 > 1 else reader["first"]
                        if not base:
                            break
                        st2, ans2 = get(base + f"&{kind}={order}")
                        sleep(max(0.0, args.pause))
                        if st2 != 200:
                            stats["notes"].append(f"{handle}: {'sort order' if kind == 'sort_by' else 'star filter'} {order!r} answered {st2 or 'nothing'} on page {page2}")
                            break
                        more = reader["parse"](ans2)
                        if not more:
                            break
                        if page2 == 1:
                            route_first_ids = {r["id"] for r in more}
                            if route_first_ids == default_first_ids:
                                break                                                                 # the app ignored the parameter: every later page would be the default order again, so the route is dropped at once (no dry-page waiting)
                        for r in more:
                            r["handle"], r["source"] = handle, reader["source"]
                        new2 = [r for r in more if r["id"] not in seen_in_run and r["id"] not in known_for_handle]
                        for r in new2:
                            seen_in_run[r["id"]] = handle
                        found += new2
                        gained += len(new2)
                        pages += 1
                        dry = 0 if new2 else dry + 1
                        if dry >= dry_limit:
                            break
                    if page2 >= MAX_SORT_PAGES:                                                                   # FOLLOW-UP 74 item 20: the ceiling is ALWAYS said when a route reaches it (not only when its last page still gave something): a route that stopped there did not end on its own
                        _still = gained > 0 and dry == 0
                        stats["notes"].append(f"{handle}: the route {kind}={order} reached the ceiling of {MAX_SORT_PAGES} pages" + (" while it was STILL giving new reviews: its later pages were NOT read this run (the next run goes on); this is a ceiling, not the end of the reviews" if _still else f" ({gained} new review(s) from it, the last pages gave nothing new): reaching the ceiling is not proof that the route has no more, it only says the run stopped there"))
                    _ignored = bool(route_first_ids) and route_first_ids == default_first_ids
                    stats["notes"].append(f"{handle}: {'sort order' if kind == 'sort_by' else 'star filter'} {order!r} gave {gained} more review(s) in {page2} page(s)" + (f"; its FIRST page is the same reviews as the default order's first page: the app seems to IGNORE the parameter {kind}= (the name is UNPROVEN: no captured Judge.me request in this repository uses it)" if _ignored else f"; the parameter name {kind}= stays UNPROVEN live: no captured Judge.me request in this repository uses it, so {gained} new review(s) is this run's evidence only") + (f"; stopped after {dry} dry page(s) in a row (more than the {_held0} held review(s) span)" if dry >= dry_limit else ""))
                    if len({r['id'] for r in found} | known_for_handle) >= _claim:
                        break
                held_now = len({r["id"] for r in found} | known_for_handle)
                note += f"; other sort orders were tried: {held_now} held now of the app's {_claim} (star filters were tried too: the parameters are UNPROVEN live)"
            _claim = last_claim or first_claim
            if reader["app"] == "Judge.me" and not _claim:
                stats["notes"].append(f"{handle}: Judge.me stated no total on the first page: UNREAD REMAINDER UNKNOWN ({len({r['id'] for r in found} | known_for_handle)} held now)")
            if reader["app"] == "Judge.me" and _claim:                                                # FOLLOW-UP 71 item 20 / 73: the exact unread remainder of this product, against the app's NEWEST stated total, said every time, never only when a ceiling was hit
                _held = len({r["id"] for r in found} | known_for_handle)
                stats["notes"].append(f"{handle}: Judge.me states {_claim} review(s); {_held} held now; UNREAD REMAINDER {max(0, _claim - _held)}" + ("" if _claim > _held else " (all read)"))
        elif readers:
            refused = any(("answered" in t) or ("not asked" in t) for t in tried)
            complete = not refused                                                                   # an app that refused is tried again next run; apps that simply hold no reviews are not
            note = "; ".join(tried + gaps + ([sniff_note] if sniff_note else [])) + ("" if refused else ": this product has no reviews in the app")
        elif apps:
            complete = True
            hints = "; ".join(f"{a}: " + (", ".join(h) if h else "no script or link names it") for a, h in R.app_hints(html, apps).items())
            note = (f"the review app on this page is {', '.join(apps)}: " + ("; ".join(gaps) + "; " if gaps else "there is no reader for it yet; ") + f"only the reviews drawn into the page itself were kept. {sniff_note + ". " if sniff_note else ""}What the page shows of it: {hints}")
        else:
            complete = True
            note = "no review app was named in this product page's HTML (a plain read cannot see reviews that scripts draw after the page loads, nor a store with no reviews)" + (f"; {sniff_note}" if sniff_note else "")
        # Follow-up 13 item 3b: six Swoveralls products (a sample sale, a personalisation add-on, two beanies, a hat, a patch set) were retried on every run and never "read in full": no app held a review list for them in any run. A product that no reader and no browser
        # watch has found a single review on, on this run and on the run before, is recorded as read in full with no reviews (the next top-up, days later, looks once more), so the run says plainly which products hold none instead of calling them unread forever.
        attempts = (state.get(handle) or {}).get("attempts", 0) + 1 if (not chosen and not found) else 0
        if not chosen and not found and not complete and attempts >= 2:
            complete = True
            note = (note + "; " if note else "") + f"read on {attempts} runs and no review was found by any reader or in the browser: recorded as holding no reviews yet (looked at again at the next top-up)"
        # Follow-up 13 item 3: the button loop used to be reachable ONLY when no per-app reader answered, so a product served by the app's own API (30 Swoveralls products, 15 reviews each, "stopped after page 1") never met the browser and its
        # "SEE MORE REVIEWS" button. Now a product whose app reader stopped at one full page, or whose set is shared store-wide, is also watched in the browser, and the browser's own pages replace the short read when they hold more.
        if chosen and sniff is not None and html and not (state.get(handle) or {}).get("browser_checked") or (chosen and sniff is not None and html and args.force):
            distinct = {r["id"] for r in found}
            if shared_with or (pages <= 1 and len(distinct) >= 10):
                answers = sniff(url)
                browser_ran = browser_ran or answers is not None
                if answers:
                    best = SN.best_answer(answers, brand.domain)
                    if best:
                        addr, first_text, _count = best
                        b_reader = SN.build_reader(addr, SN.host_of(addr), handle)
                        merged = SN.merge_answers(answers, addr, handle=handle, source=b_reader["source"]) if not addr.startswith(SN.DOM_ADDRESS) else b_reader["parse"](first_text)
                        if len({r["id"] for r in merged}) > len(distinct) or (shared_with and merged):
                            stats["notes"].append(f"{handle}: the app's own address gave {len(distinct)} review(s){' (a store-wide set)' if shared_with else ''}; watching the page in a browser and pressing its more-reviews button gave {len(merged)}: the browser's reviews are kept")
                            found, shared_with, complete, note = [dict(r, handle=handle, source=b_reader["source"]) for r in merged], "", True, ""
                            pages = max(pages, 2)
                            claimed = SN.claimed_total(first_text)
                            if claimed:
                                answer = first_text
                elif answers is None:
                    sniff = None
                    sniff_all = None
        claimed = (last_claim or first_claim or (SN.claimed_total(answer) if (chosen and answer) else None)) if chosen else None
        claim_owner = stats.setdefault("claim_owner", {}).setdefault(claimed, handle) if claimed else handle
        if claimed and claim_owner != handle and claimed >= 100 and complete:                       # F17 item 23: luxury-mens-hooded-bathrobe and the-hef were told 2466, the same number indoorcamo was: one store-wide count shown for several products is not their own total
            note = (note + "; " if note else "") + f"the app's total ({claimed}) is the same one it gave {claim_owner}: a store-wide count, not this product's own, so it is not held against this product"
            claimed = None
        if claimed:
            stats["claimed"] = stats.get("claimed", 0) + 1
            have = len({r["id"] for r in found} | known_for_handle)                          # F17 item 23: what is HELD for the product, not only what this run's page read (a top-up reads page 1 = 10; pants held 338 of 342, shorts 283 of 287, and were reported "10 read" and never complete)
            text_less = max(3, claimed // 50)                                                # the app also counts star-only ratings with no text, which make_review drops (no body = nothing to quote): a gap this small is those, said so in the note
            if claimed > have and claimed - have <= text_less and complete:                  # only a read that ended on its own (last page, or caught up): a stop for time or an error is never excused
                note = (note + "; " if note else "") + f"{have} reviews with text are held of the app's {claimed} (the other {claimed - have} are ratings with no text, which are not kept)"
            elif claimed > have:
                stats.setdefault("short", []).append(f"{handle} ({have} read of {claimed})")
                complete = False if not shared_with else complete
                note = (note + "; " if note else "") + f"the review app says {claimed} reviews, {have} were read"
                if complete:
                    stats["notes"].append(f"{handle}: the review app says {claimed} reviews, {have} were read" + (" (a store-wide set shared by the products)" if shared_with else ""))          # F14 item 3: printed even when the product is called complete
        for r in found:
            seen_in_run.setdefault(r["id"], handle)
        added, total = R.merge(store, slug, found, "judge.me widget (all review pages)" if not chosen else chosen["source"], now,
                               progress={handle: {"complete": complete, "pages": pages, "found": len({r["id"] for r in found}), "note": note, "read_at": now, "topup_at": now if complete else (state.get(handle) or {}).get("topup_at", ""),
                                                  "app": (chosen or {}).get("app") or (apps[0] if apps else ""), "product_id": (chosen or {}).get("product", ""), "id_source": (chosen or {}).get("id_source", ""), "shared_with": shared_with, "attempts": attempts, "browser_checked": bool(browser_ran or (state.get(handle) or {}).get("browser_checked")) or bool((state.get(handle) or {}).get("browser_checked")), "claimed_total": claimed or 0}})
        state[handle] = R.load(store, slug)["collect"][handle]
        stats.setdefault("ledger", []).append({"handle": handle, "held": len({r["id"] for r in found} | known_for_handle), "claimed": claimed, "read": len({r["id"] for r in found}), "pages": pages, "complete": bool(complete),
                                               "app": (chosen or {}).get("app") or (apps[0] if apps else ""), "note": note,
                                               "claimed_total": claimed or 0, "tolerance": max(3, claimed // 50) if claimed else 0,
                                               "browser_checked": bool(browser_ran or (state.get(handle) or {}).get("browser_checked"))})
        stats["products"] += 1
        stats["pages"] += pages
        stats["found"] += len({r["id"] for r in found})
        stats["new"] += added
        stats["complete"] += 1 if complete else 0
        if note and not complete:
            stats["notes"].append(f"{handle}: {note}")
    stats = _site_pages_pass(slug, brand, args, store, now, sniff_all, stats)
    total_now = len(R.load(store, slug).get("reviews", []))
    collect = R.load(store, slug).get("collect", {})
    left = len(todo) - stats["products"] - stats["gone"]                                                                    # F21 item 23: 'read 54 of 59' meant 54 read + 5 gone; the line now says which of the rest were gone and which were not reached
    print(f"{slug}: read {stats['products']} of {len(todo)} product(s)" + (" (" + ", ".join(x for x in (f"{stats['gone']} gone from the store" if stats["gone"] else "", f"{left} not reached" if left else "") if x) + ")" if stats["gone"] or left else "") + f" ({stats['pages']} page(s) of reviews), found {stats['found']} review(s), {stats['new']} new; the store holds {total_now}; "
          f"{stats['complete']} of {stats['products']} product(s) read in full; review app(s) named by the product pages: " + (", ".join(f"{a} {c}" for a, c in sorted(app_counts.items(), key=lambda x: -x[1])) or "none")
          + (f"; app(s) that gave the reviews: {', '.join(sorted(worked))}" if worked else "")
          + (f"; hosts the product pages called when watched in a browser (none held a review list): {', '.join(sniff_seen)}" if sniff_seen else "")
          + (f"; the review app stated a total for {stats['claimed']} product(s), {len(stats.get('short', []))} read short of it" + (": " + ", ".join(stats["short"][:12]) + (f" and {len(stats['short']) - 12} more" if len(stats["short"]) > 12 else "") if stats.get("short") else "") if stats.get("claimed") else "; no review app stated a total for any product (nothing to compare the reads with)")
          + (f"; {sum(1 for e in collect.values() if e.get('shared_with'))} product(s) share a store-wide set of reviews" if any(e.get("shared_with") for e in collect.values()) else "")
          + ("".join(f"\n{slug}:   {n}" for n in notes_to_print(stats["notes"])))
          + accounting_lines(slug, stats.get("ledger") or []))
    print(R.counter_line(slug, R.load(store, slug)))                                                                       # F23 2.2: the cleanup counters in the run log (Reviews #18 printed none)
    unread = unread_total(stats.get("ledger") or [])
    roll = {"slug": slug, "products": stats["products"], "of": len(todo), "pages": stats["pages"], "found": stats["found"], "new": stats["new"], "held": total_now, "full": stats["complete"],
            "short": len(stats.get("short", [])), "unread": unread}
    ROLLUP.append(roll)                                                                                                        # UPDATE 127 (v74): the one-line RESULT of this brand and, at the end of the run, of all brands together
    print(rollup_line(roll))
    return 1 if stats["products"] == 0 and stats["notes"] and not stats["gone"] else 0


def dry_patience(held, per_page):
    """FOLLOW-UP 72 item 20: how many dry pages IN A ROW a sort or star route may give before it is dropped: never fewer than 3, and never fewer than the number of pages the already-held reviews span (+1): a route that begins inside the held part is dry for that long and still has the unread part ahead of it."""
    return max(3, -(-int(held) // max(1, int(per_page))) + 1)


REPEAT_PATIENCE = 5                                                      # FOLLOW-UP 71 item 20: pages past the first all-repeat page that are still tried before the default order is called finished
RATING_FILTERS = (5, 4, 3, 2, 1)                                         # FOLLOW-UP 71 item 20: the star filter of Judge.me's widget, a third route after the default order and the sort orders (UNPROVEN live: no run has used it)
NOTES_SHOWN = 10


def todo_order(handles, state):
    """FOLLOW-UP 76 item 20: the order products are read in. A product never read in full comes before one that was; among those not read in full the one with the LARGEST unread remainder (the app's stated total minus what is held, from the last run's saved state) comes first, so a run stopped by its time limit or a ceiling is RESUMED where it left off, biggest gap first. Ties keep the catalogue order."""
    def key(h):
        e = state.get(h) or {}
        if e.get("complete"):
            return (1, 0)
        try:
            gap = max(0, int(e.get("claimed_total") or 0) - int(e.get("found") or 0))
        except (TypeError, ValueError):
            gap = 0
        return (0, -gap)
    return sorted(handles, key=key)


def notes_to_print(notes, limit=None):
    """FOLLOW-UP 75 item 20, tightened in 76: the run line shows the first NOTES_SHOWN notes, but a VITAL note (it names a ceiling, an unread remainder or the time limit; matched WITHOUT regard to capital letters, so the restated-total note 'the unread remainder uses ...' counts) is never cut off by that limit. Vital notes cannot flood the line either: identical ones are printed once, and at most twice the limit of them are shown. Everything not shown is COUNTED in a final line, never dropped silently."""
    limit = NOTES_SHOWN if limit is None else int(limit)
    key = ("ceiling", "unread remainder", "time limit")
    seen, uniq = set(), []
    for n in notes:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    vital = [n for n in uniq if any(k in str(n).lower() for k in key)][:2 * limit]
    rest = [n for n in uniq if n not in vital]
    shown = vital + rest[:max(0, limit - len(vital))]
    hidden = len(notes) - len(shown)
    return shown + ([f"... and {hidden} more note(s) not printed here (counted, not dropped silently; {len(notes) - len(uniq)} of them were exact repeats)"] if hidden > 0 else [])


SORT_ORDERS = ("lowest_rating", "highest_rating", "oldest")       # Judge.me's widget sort options tried after the default order stops at its page ceiling (F19 item 23(a); unproven live)
MAX_SORT_PAGES = 110


def accounting_lines(slug, ledger, limit=200):
    """F18 item 23: one line per product that was visited, the ones with a problem first (not read in full, nothing found, or short of the review app's own total), each naming the product: what is HELD, what the app STATED, what THIS run read, the pages, and the review app that answered. A product nobody could read says so by name."""
    if not ledger:
        return ""
    def problem(e):
        return (not e["complete"]) or e["read"] == 0 or bool(e["claimed"] and e["claimed"] > e["held"])
    rows = sorted(ledger, key=lambda e: (not problem(e), e["handle"]))
    lines = [f"\n{slug}: review accounting, {sum(1 for e in ledger if problem(e))} of {len(ledger)} product(s) need attention (one line each; the ones that need none follow):"]
    for e in rows[:limit]:
        lines.append(f"\n{slug}:   {e['handle']}: held {e['held']}, the app stated {e['claimed'] if e['claimed'] else 'no total'}, this run read {e['read']} on {e['pages']} page(s), "
                     + ("read in full" if e["complete"] else "NOT read in full") + f", app: {e['app'] or 'none answered'}" + (f" ({_clip(e['note'], 400)})" if e["note"] and problem(e) else "")
                     + f" [claimed_total={e.get('claimed_total', e['claimed'] or 0)}, browser_checked={bool(e.get('browser_checked', False))}, tolerance={e.get('tolerance', 0)}]")
    if len(rows) > limit:
        lines.append(f"\n{slug}:   and {len(rows) - limit} more product(s)")
    return "".join(lines)


ROLLUP = []                                                          # UPDATE 127 (v74): one dict per brand read in this run (reset by run_reviews)


def unread_total(ledger):
    """UPDATE 127 (v74): the reviews the review apps say a brand has and the run does not hold: per product the app's stated total minus what is held, never below zero; a product with no stated total adds nothing."""
    return sum(max(0, int(e["claimed"]) - int(e["held"])) for e in ledger if e.get("claimed"))


def rollup_line(r):
    """UPDATE 127 (v74, Reviews #26: the RESULT block showed only DeFi Snacks' product lines because every per-product line ends in 'tolerance=0', which the RESULT filter reads as a count, so DudeRobe's and Swoveralls' results never reached it):
    ONE line per brand that starts with the word RESULT, so the block always shows it, with the same figures for every brand: products read of all, pages, reviews found, new, held in the store, products read in full, products short of the review app's own total, and the reviews still unread."""
    return (f"RESULT reviews {r['slug']}: {r['products']} of {r['of']} product(s) read, {r['pages']} page(s), {r['found']} review(s) found, {r['new']} new, the store holds {r['held']}; "
            f"{r['full']} of {r['products']} product(s) read in full; {r['short']} product(s) short of the review app's own total; {r['unread']} review(s) still unread (the apps' stated totals minus what is held)")


def combined_rollup_line(rolls):
    """UPDATE 127 (v74): the same figures added up over every brand read in the run, naming the brands, so a run of all brands ends with one line that covers them all."""
    tot = {k: sum(r[k] for r in rolls) for k in ("products", "of", "pages", "found", "new", "held", "full", "short", "unread")}
    return (f"RESULT reviews all brands ({len(rolls)}: {', '.join(r['slug'] for r in rolls)}): {tot['products']} of {tot['of']} product(s) read, {tot['pages']} page(s), {tot['found']} review(s) found, {tot['new']} new, the stores hold {tot['held']}; "
            f"{tot['full']} of {tot['products']} product(s) read in full; {tot['short']} product(s) short of the review app's own total; {tot['unread']} review(s) still unread")


def run_reviews(args, store, now, get=None, sleep=time.sleep, clock=time.monotonic, sniff=None):
    if get is None:
        from .research_tools import default_get
        get = lambda url: default_get(url, headers={"Accept": "text/html,application/xhtml+xml"}, timeout=30)          # noqa: E731
    if sniff == "auto":                                                                                  # the command line asks for the browser; a caller that passes nothing (the tests) never starts one
        sniff = None if getattr(args, "no_sniff", False) else SN.default_sniffer()
        if sniff is None and not getattr(args, "no_sniff", False):
            print("reviews: no browser is installed in this run, so a product page whose review app no reader fits cannot be watched for its own review requests")
    worst = 0
    ROLLUP.clear()
    for slug in _slugs(args):
        if args.action == "status":
            data = R.load(store, slug)
            reviews = data.get("reviews", [])
            five = [r for r in reviews if r.get("rating", 0) >= 5]
            by_source = {}
            for r in reviews:
                by_source[r.get("source") or "unknown"] = by_source.get(r.get("source") or "unknown", 0) + 1
            progress = data.get("collect") or {}
            print(f"{slug}: " + (f"{sum(1 for e in progress.values() if e.get('complete'))} of {len(progress)} product(s) read in full; " if progress else "") + f"{len(reviews)} review(s) stored, {len(five)} of them five star, newest {max((r.get('date', '') for r in reviews), default='none') or 'none'}; by source: "
                  + (", ".join(f"{k} {v}" for k, v in sorted(by_source.items())) or "none") + ("" if reviews else "; a brief cannot quote a customer for this brand until reviews are imported or collected"))
        elif args.action == "correct-counters":
            line, _changed = R.correct_counters(store, slug, now, confirm=bool(getattr(args, "confirm_rewrite", False)))
            print(line)
        elif args.action == "import":
            path = Path(args.file or f"imports/{slug}-judgeme-reviews.csv")
            if not path.is_file():
                print(f"{slug}: no export file at {path}: upload the Judge.me export there (Judge.me > Reviews > Export) or name another file")
                worst = 1
                continue
            reviews, skipped = R.parse_export(path.read_text(encoding="utf-8", errors="replace"))
            added, total = R.merge(store, slug, reviews, "judge.me export", now)
            print(f"{slug}: read {len(reviews)} review(s) from {path} ({skipped} row(s) had no review text), {added} new; the store holds {total}")
            if not reviews:
                worst = 1
        else:
            worst = max(worst, collect_brand(slug, args, store, now, get, sleep, clock, sniff))
    if len(ROLLUP) > 1:
        print(combined_rollup_line(ROLLUP))                                                                                    # UPDATE 127 (v74): only when more than one brand was read: one brand's own line is already its total
    return worst
