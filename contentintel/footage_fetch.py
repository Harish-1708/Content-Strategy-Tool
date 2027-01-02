"""The brand's OWN public videos, fetched into its Footage folder automatically, so clips arrive both ways: your team uploads them, and the tool brings in what the brand has already posted.

Where the accounts come from: `own_accounts` in brands/<slug>/brand.yaml when you list them (profile addresses on TikTok, Instagram or YouTube), otherwise the social links found on the brand's own home page (the footer links every shop has).
What it does each run (Footage workflow, every Monday, before the scan): lists each account's newest posts with yt-dlp (listing only, nothing downloaded), skips every post it has already brought in, and downloads up to `max_new` new ones per brand (default 6, so the run stays small and
polite), one at a time with a pause between, each saved as one file into  <Idea Bank folder> / <Brand> / Footage / own-public / <platform> /  in Google Drive. What it brought in is recorded in data/<brand>/extras/footage_fetch.json, so a post is never fetched twice.
It uses the same video route the Idea Bank uses (yt-dlp, then the logged-in browser when the platform refuses yt-dlp). A platform that refuses (Instagram needs a login, YouTube may bot-check GitHub's addresses, TikTok may block a profile listing) is reported with the reason and left for the next run.
Only the brand's own public posts. Nothing is posted, liked or followed."""
import re
import shutil
import tempfile
import time
from pathlib import Path

_HOST = r"(?<![A-Za-z0-9.-])(?:https?:)?(?://)?(?:www\.|m\.)?"
_END = r"/?(?=[\"'\s<>?#&\\,)\]]|$)"
PLATFORMS = {"instagram": re.compile(_HOST + r"instagram\.com/([A-Za-z0-9_.]{2,30})" + _END),
             "tiktok": re.compile(_HOST + r"tiktok\.com/@([A-Za-z0-9_.]{2,30})" + _END),
             "youtube": re.compile(_HOST + r"youtube\.com/(@[A-Za-z0-9_.-]{2,40}|channel/[A-Za-z0-9_-]{10,40}|c/[A-Za-z0-9_.-]{2,40}|user/[A-Za-z0-9_.-]{2,40})" + _END)}
EXTRA_PAGES = ("/pages/contact", "/pages/contact-us", "/pages/about-us", "/pages/about", "/pages/faq")          # tried when the home page names no account (a footer drawn by scripts, or a page behind a redirect)
NOT_ACCOUNTS = {"p", "reel", "reels", "explore", "accounts", "about", "stories", "tv", "share", "sharer", "intent"}
MAX_NEW_DEFAULT = 6
LIST_LIMIT = 12
VIDEO_TIMEOUT = 240


def profile_url(platform, name):
    return {"instagram": f"https://www.instagram.com/{name}/", "tiktok": f"https://www.tiktok.com/@{name}", "youtube": f"https://www.youtube.com/{name}"}[platform]


def discover_accounts(html):
    """The brand's own accounts named by social links in a page: [{'platform', 'name', 'url'}], each once. Share and post addresses are not accounts."""
    found, seen = [], set()
    text = str(html or "").replace("\\/", "/").replace("&amp;", "&").replace("&#x2F;", "/")                  # links written escaped inside a script's JSON (https:\/\/...) or HTML-encoded are links too
    for platform, rx in PLATFORMS.items():
        for m in rx.finditer(text):
            name = m.group(1)
            if name.lower() in NOT_ACCOUNTS or (platform, name.lower()) in seen:
                continue
            seen.add((platform, name.lower()))
            found.append({"platform": platform, "name": name, "url": profile_url(platform, name)})
    return found


def configured_accounts(brand_raw):
    """The `own_accounts` list of brand.yaml (profile addresses), as account records; anything that is not a TikTok, Instagram or YouTube profile address is ignored."""
    out = []
    for url in (brand_raw or {}).get("own_accounts") or []:
        found = discover_accounts(str(url))
        out += found[:1]
    return out


def _whole(text, limit=600):
    """A failure's own words, cut only at a word and only past 600 characters (Footage #7 cut yt-dlp's message at 200 characters, mid-sentence: "Confirm you are on the)")."""
    from .apify import cut_at_word
    return cut_at_word(str(text or "").strip(), limit)


INSTAGRAM_POST = re.compile(r"/(reel|p|tv)/([A-Za-z0-9_-]{5,})")


INSTAGRAM_PAGE_WHY = {
    "locked": "Instagram showed its ACCOUNT-LOCKED recovery screen (\"We locked your account\"): the stored login is locked until its owner recovers the account; nothing was read and the session must not be presented again until then",
    "challenge": "Instagram showed a security check (challenge): nothing was read and the session must not be presented again until the check is cleared",
    "login_wall": "Instagram showed its login page: the stored session was not accepted",
    "private": "the profile is private or its posts are hidden from this login",
    "not_found": "Instagram says this profile does not exist",
}


def page_state(body, final_url=""):
    """What an Instagram page is, from its text and address: locked, challenge, login_wall, private, not_found or '' (a normal profile). Follow-up 13 item 2: the account-locked screen holds no 'log in' words, so Footage #8 called it 'private, empty, or not loaded'."""
    text = " ".join(str(body or "").lower().split())
    url = str(final_url or "").lower()
    if any(w in text for w in ("we locked your account", "choose a way to recover", "your account has been locked", "locked your account to protect")):
        return "locked"
    if "/challenge" in url or any(w in text for w in ("confirm it's you", "confirm its you", "suspicious login attempt", "we detected unusual activity", "security check", "enter the code we sent", "checkpoint")):
        return "challenge"
    if "/accounts/login" in url or "log in" in text or "log into instagram" in text or "sign up for instagram" in text:
        return "login_wall"
    if "this account is private" in text or "this account is private." in text:
        return "private"
    if "sorry, this page isn't available" in text or "page isn't available" in text:
        return "not_found"
    return ""


def instagram_post_links(account, cookie_text, limit=LIST_LIMIT, launcher=None):
    """(posts, reason): the newest post and reel links on an Instagram profile, read by an ordinary Chromium that carries the same login session the collectors use.

    Why (Footage #6 and #7): yt-dlp's Instagram PROFILE listing answers "Unable to extract data" even with the login session handed over, while single posts and reels download with that session. So the profile is read here, in a browser, for its post links, and yt-dlp is
    only asked for each single post. `launcher` is for tests: a callable(profile_url) -> (links, page_text, final_url)."""
    from .browser import parse_cookies
    if launcher is None:
        if not (cookie_text or "").strip():
            return [], "no Instagram session is set, so the profile cannot be read in a browser"
        try:
            from playwright.sync_api import sync_playwright
        except Exception:                                                                    # noqa: BLE001
            return [], "no browser is installed in this run"
        try:
            cookies = [{"name": c["name"], "value": c["value"], "domain": c["domain"], "path": c.get("path", "/"), "secure": bool(c.get("secure")),
                        **({"expires": int(c["expires"])} if c.get("expires", 0) and int(c["expires"]) > 0 else {})} for c in parse_cookies(cookie_text)]
        except Exception as exc:                                                              # noqa: BLE001
            return [], f"the Instagram session could not be read ({exc.__class__.__name__})"

        def launcher(url):                                                                   # noqa: E306
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
                try:
                    context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="en-US")
                    context.add_cookies(cookies)
                    page = context.new_page()
                    page.set_default_timeout(30000)
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_timeout(5000)
                    for _ in range(2):
                        page.mouse.wheel(0, 1500)
                        page.wait_for_timeout(1500)
                    links = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                    return links, page.inner_text("body")[:3000], page.url
                finally:
                    browser.close()
    try:
        links, body, final = launcher(account["url"])
    except Exception as exc:                                                                  # noqa: BLE001 - a failed read is said, never raised
        return [], f"the browser could not read the profile ({exc.__class__.__name__}: {_whole(exc, 200)})"
    state = page_state(body, final)
    has_posts = any(INSTAGRAM_POST.search(str(h)) for h in links)
    if state in ("locked", "challenge") or "/accounts/login" in (final or "") or (state == "login_wall" and not has_posts):
        return [], INSTAGRAM_PAGE_WHY[state] + _page_quote(body)
    posts, seen = [], set()
    for kind_first in ("reel", "p", "tv"):                                                    # reels first: they are the videos
        for href in links:
            m = INSTAGRAM_POST.search(str(href))
            if m and m.group(1) == kind_first and m.group(2) not in seen:
                seen.add(m.group(2))
                posts.append({"id": m.group(2), "url": f"https://www.instagram.com/{m.group(1)}/{m.group(2)}/", "title": "", "seconds": None})
    if not posts:
        why = INSTAGRAM_PAGE_WHY.get(state) or "the profile page held no post or reel links (private, empty, or not loaded)"
        return [], why + _page_quote(body)
    return posts[:limit], ""


def _page_quote(body):
    """ANSWERS J11 (data/defi_snacks/extras/footage_fetch.json kept the saved-profile login page's text, with the account's name, in a public repo): the page's own words for a failure reason, never from a
    page that shows a saved account (the "Use another profile" page), and with every account name the debug scrub knows replaced."""
    text = " ".join((body or "").split())
    if not text:
        return ""
    if re.search(r"Use another profile", text, re.I):
        return " (the page was the saved-profile login page; its words are not kept, because it shows the account's name)"
    from .debug_scrub import scrub_text
    return f' (the page said: "{_whole(scrub_text(text), 160)}")'


def list_posts(account, runner, limit=LIST_LIMIT, timeout=120):
    """(posts, reason): the account's newest posts as [{'id', 'url', 'title', 'seconds'}], by yt-dlp's listing (nothing downloaded). `reason` says why when nothing could be listed."""
    import json
    try:
        done = runner(["yt-dlp", "--flat-playlist", "--dump-json", "--quiet", "--no-warnings", "--playlist-end", str(limit), "--socket-timeout", "20", account["url"]], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return [], "yt-dlp is not installed"
    except Exception as exc:                                                              # noqa: BLE001 - a hang or crash of the lister is reported, never raised
        return [], f"the listing failed ({exc.__class__.__name__})"
    posts = []
    for line in (done.stdout or "").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        vid = str(row.get("id") or "")
        url = row.get("webpage_url") or row.get("url") or ""
        if vid and url.startswith("http"):
            posts.append({"id": vid, "url": url, "title": str(row.get("title") or "")[:80], "seconds": row.get("duration")})
    if not posts:
        last = [ln for ln in (done.stderr or "").strip().splitlines() if ln.strip()]
        return [], (_whole(last[-1]) if last else "yt-dlp listed no posts")
    return posts, ""


def safe_name(platform, post):
    slug = re.sub(r"[^a-z0-9]+", "-", post["title"].lower()).strip("-")[:40]
    return f"{platform}-{post['id']}" + (f"-{slug}" if slug else "") + ".mp4"


def load(store, slug):
    return store.read_extra(slug, "footage_fetch") or {"fetched": {}, "accounts": [], "failures": []}


def _age_days(then, now):
    from datetime import date
    try:
        return (date.fromisoformat(str(now)[:10]) - date.fromisoformat(str(then)[:10])).days
    except ValueError:
        return 10 ** 6


def fetch_brand(brand, brand_raw, store, drive, now, *, run_list, download, get, sleep=time.sleep, max_new=MAX_NEW_DEFAULT, max_mb=200, pause=8.0, find_accounts=None, no_search_why="", limited=None, list_instagram=None, list_instagram_apify=None):
    """Fetch what is new for one brand. Returns (lines to print, number of clips brought in). `find_accounts(brand)` -> account_find's result is the last resort when the brand's own file and pages name no account: a search and a pool reviewer find and confirm them."""
    from . import account_find as AF
    limited = limited if limited is not None else set()                                   # platforms that answered 'rate limited' earlier in this run (shared by the brands): left alone for the rest of it
    ledger = load(store, brand.slug)
    accounts = configured_accounts(brand_raw)
    source = "listed in brand.yaml (own_accounts)"
    looked = []
    if not accounts and getattr(brand, "domain", ""):
        for path in ("/",) + EXTRA_PAGES:
            try:
                status, html = get(f"https://{brand.domain}{path}")
            except Exception as exc:                                                       # noqa: BLE001
                status, html = 0, ""
                looked.append(f"{path} ({exc.__class__.__name__})")
                continue
            looked.append(f"{path} ({status})")
            accounts = discover_accounts(html) if status == 200 else []
            if accounts:
                break
        source = "found in the social links of the brand's " + ("home page" if looked[-1].startswith("/ ") else f"page {looked[-1].split(' ')[0]}")
    lines = []
    search_lines = []
    if not accounts:
        cached = ledger.get("found_accounts") or {}
        fresh = _age_days(cached.get("at", ""), now) < (AF.CACHE_DAYS if cached.get("accounts") else 7) if cached else False
        if fresh:
            accounts = [a for a in cached.get("accounts", []) if a.get("platform") and a.get("name")]
            source = f"found by search and confirmed by a reviewer on {str(cached['at'])[:10]} (remembered)"
            search_lines = [f"rejected {r['platform']} {r['url']}: {r['why']}" for r in cached.get("rejected", [])] if not accounts else []
        elif find_accounts is not None:
            result = find_accounts(brand)
            accounts = result["accounts"]
            search_lines = AF.describe(result)
            ledger["found_accounts"] = {"at": now, "accounts": [{k: a[k] for k in ("platform", "name", "url", "reason") if k in a} for a in accounts], "rejected": result["rejected"]}
            source = f"found by searching for the brand ({result['searches']} search(es)) and confirmed one by one by a reviewer"
        else:
            search_lines = [f"no search was made: {no_search_why or 'no search or AI reviewer is available to this run'}"]
    if not accounts:
        ledger["updated"] = now
        store.write_extra(brand.slug, "footage_fetch", ledger)
        return ([f"{brand.slug}: no own accounts to fetch from: none are listed as own_accounts in brands/{brand.slug}/brand.yaml and no social link was found on " + (", ".join(looked) or "the shop") + "."]
                + [f"{brand.slug}:   {ln}" for ln in search_lines]
                + [f"{brand.slug}: nothing verified as the brand's own account, so none is used. To bring this brand's own videos in, add its profile addresses to brands/{brand.slug}/brand.yaml, for example   own_accounts: [\"https://www.tiktok.com/@{brand.slug}\", \"https://www.instagram.com/{brand.slug}/\"]"]), 0
    lines.append(f"{brand.slug}: own accounts {source}: " + ", ".join(f"{a['platform']} {a['name']}" for a in accounts))
    lines += [f"{brand.slug}:   {ln}" for ln in search_lines]
    folder = drive.footage_folder(brand.name)
    brought, failures = 0, []
    for account in accounts:
        if brought >= max_new:
            lines.append(f"{brand.slug}: stopped at {max_new} new clip(s) for this run; the next run continues")
            break
        if account["platform"] in limited:
            lines.append(f"{brand.slug}: {account['platform']} {account['name']}: left for the next run ({account['platform']} already answered 'rate limited' in this run)")
            continue
        posts, why = [], ""
        if account["platform"] == "instagram" and list_instagram is not None:
            posts, browser_why = list_instagram(account)
            if not posts and ("LOCKED" in browser_why or "security check" in browser_why):        # a locked or challenged account is left completely alone for the rest of the run: no download, no listing, no second presentation of the session
                limited.add("instagram")
                failures.append({"account": f"instagram {account['name']}", "at": now, "why": browser_why})
                lines.append(f"{brand.slug}: instagram {account['name']}: nothing listed ({browser_why}); Instagram is left alone for the rest of this run")
                continue
            apify_why = ""
            if not posts and list_instagram_apify is not None:
                posts, apify_why = list_instagram_apify(account)
            if not posts:
                posts, ytdlp_why = list_posts(account, run_list)
                why = f"the browser read: {browser_why}; " + (f"Apify's profile read: {apify_why}; " if apify_why else "") + f"yt-dlp's listing: {ytdlp_why}" if not posts else ""
        else:
            posts, why = list_posts(account, run_list)
        if not posts and ("429" in why or "rate" in why.lower()):
            limited.add(account["platform"])
        if not posts:
            failures.append({"account": f"{account['platform']} {account['name']}", "at": now, "why": why})
            lines.append(f"{brand.slug}: {account['platform']} {account['name']}: nothing listed ({why})")
            continue
        new = [p for p in posts if f"{account['platform']}:{p['id']}" not in ledger["fetched"]]
        lines.append(f"{brand.slug}: {account['platform']} {account['name']}: {len(posts)} recent post(s), {len(new)} not fetched yet")
        parent = None
        for post in new:
            if brought >= max_new:
                break
            tmp = tempfile.mkdtemp(prefix="footage-")
            try:
                path, reason = download(post["url"], tmp, None, max_mb, VIDEO_TIMEOUT)
                if not path:
                    if "429" in str(reason) or "rate-limit" in str(reason).lower() or "rate limit" in str(reason).lower():
                        limited.add(account["platform"])
                        lines.append(f"{brand.slug}:   {account['platform']} answered 'rate limited' (429): the rest of its posts are left for the next run")
                        failures.append({"account": f"{account['platform']} {account['name']}", "post": post["id"], "at": now, "why": _whole(reason)})
                        break
                    failures.append({"account": f"{account['platform']} {account['name']}", "post": post["id"], "at": now, "why": _whole(reason)})
                    lines.append(f"{brand.slug}:   {account['platform']} {post['id']}: not fetched ({str(reason)[:140]})")
                    continue
                if parent is None:
                    parent = drive.ensure_folder(drive.ensure_folder(folder, "own-public"), account["platform"])
                name = safe_name(account["platform"], post)
                data = Path(path).read_bytes()
                drive.upload(parent, name, data, "video/mp4")
                ledger["fetched"][f"{account['platform']}:{post['id']}"] = {"name": name, "at": now, "seconds": post.get("seconds"), "url": post["url"], "size_mb": round(len(data) / 1_000_000, 1)}
                brought += 1
                lines.append(f"{brand.slug}:   {account['platform']} {post['id']}: saved as {name} ({round(len(data) / 1_000_000, 1)} MB)")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            sleep(pause)
    ledger["accounts"] = [f"{a['platform']}:{a['name']}" for a in accounts]
    for a in accounts:
        a.setdefault("url", profile_url(a["platform"], a["name"]))
    ledger["failures"] = (failures + ledger.get("failures", []))[:30]
    ledger["updated"] = now
    store.write_extra(brand.slug, "footage_fetch", ledger)
    lines.append(f"{brand.slug}: brought in {brought} new clip(s); {len(ledger['fetched'])} fetched in all" + (f"; {len(failures)} refused or failed (reasons above)" if failures else ""))
    return lines, brought


def guarded_instagram_lister(store, now, cookie_text, site_cfg, *, health_path="data/_shared/sessions_health.json", launcher=None, reader=None):
    """The Instagram profile reader behind the same safeguards Collect and Acceptance use (Follow-up 13 items 1 and 2).

    v11 gave Footage a browser read of every Instagram profile on every run, with no gap and no look at the Sessions verdict; Footage #8 ran 14.4 hours after the Sessions check had said REJECTED for Instagram, and the account
    was found locked at Acceptance #29 two hours later. Now a profile is read only when (1) the last Sessions check for Instagram did not say REJECTED (no verdict at all is allowed: it was never checked), (2) the shared read gate (read_gate.decide: the
    12 hour gap and the daily page cap) allows a read, and (3) nothing in this run has already found the account locked or challenged. Every read is written to the page log, so Collect and Acceptance count it. Returns lister(account) -> (posts, reason)."""
    import json
    from pathlib import Path
    from . import read_gate as RG
    reader = reader or instagram_post_links
    mem = {"gate": None, "pages": 0, "stop": ""}
    PROFILE_CAP = int(site_cfg.get("max_profiles_per_run", 3) or 3)       # F14 item 41: at most this many profiles are opened in one run (the daily page cap also counts them)

    def verdict():
        try:
            return str((json.loads(Path(health_path).read_text(encoding="utf-8")).get("instagram") or {}).get("state") or "")
        except (OSError, ValueError):
            return ""

    def lister(account):
        if mem["stop"]:
            return [], mem["stop"]
        if mem["gate"] is None:
            state = verdict()
            page_log = store.read_page_log()
            action, outcome = RG.decide(page_log, "instagram", site_cfg, now)
            if state in ("REJECTED", "EXPIRED"):                                   # F14 item 41: an EXPIRED verdict is as final as a REJECTED one: the dead session is not presented again
                mem["gate"] = "stop"
                mem["stop"] = f"the last Sessions check said Instagram {state} the stored session, so the session was not presented in a browser (refresh INSTAGRAM_SESSION_B64 in the Sessions workflow)"
            elif action != "read":
                mem["gate"] = "stop"
                mem["stop"] = f"careful mode: Instagram was last read at {str((outcome or {}).get('at', ''))[11:16] or '?'} UTC by {(outcome or {}).get('by', 'an earlier run')} ({'inside the ' + format(site_cfg.get('min_hours_between_runs'), 'g') + ' hour gap' if action == 'reuse' else 'the day page cap is used'}), so the profile was not read in a browser this run"
            else:
                mem["gate"] = "read"
            if mem["gate"] == "stop":
                return [], mem["stop"]
        if mem["pages"] >= PROFILE_CAP:
            return [], f"careful mode: {PROFILE_CAP} Instagram profile(s) were already opened in this run (the per-run profile cap), so '{account}' waits for the next run"
        cap = site_cfg.get("max_pages_per_day")
        page_log = store.read_page_log()
        used_today = ((page_log.get("days") or {}).get(str(now)[:10]) or {}).get("instagram", 0)
        if cap and used_today >= cap:                                         # F15 item 5: the day's page cap is checked before EVERY profile (it was decided once per run, so 3 profiles could pass a cap of 4 that Collect and Acceptance had already used)
            mem["stop"] = f"careful mode: Instagram's {cap} page(s) for today are used ({used_today} read), so '{account}' and the profiles after it wait for tomorrow"
            return [], mem["stop"]
        from . import instagram_guard as IGG
        if str(cookie_text or "").strip():
            try:
                chk = IGG.guard_open("instagram", cookie_text, site_cfg)                   # ANSWERS M1 (owner rule 2 Jan 2027): the same backstop as every other logged-in Instagram load: fixed address, and one try per run
            except IGG.InstagramHeld as exc:
                mem["stop"] = str(exc)
                return [], mem["stop"]
        else:
            chk = None
        posts, why = reader(account, cookie_text, launcher=launcher) if launcher else reader(account, cookie_text)
        mem["pages"] += 1
        page_log = store.read_page_log()
        outcome_state = RG.OK if posts else RG.classify(why) if why else RG.ERROR
        if not posts and ("LOCKED" in why or "security check" in why):
            outcome_state = RG.WARNING if "LOCKED" in why else RG.CHALLENGE
            mem["stop"] = why
        if outcome_state in (RG.LOGIN_WALL, RG.CHALLENGE, RG.WARNING) and not mem["stop"]:
            mem["stop"] = f"Instagram showed {outcome_state.replace('_', ' ')} to this run's one logged-in try ({why or 'no detail'}), so no other profile is opened and the downloads carry no Instagram login (one try per run)"          # ANSWERS M1
        extra = None
        if chk is not None:
            IGG.mark_result(outcome_state)                                                 # ANSWERS M1: a later load in this run (or a later step of it) knows how the try ended
            extra = IGG.telemetry(None, capture_value=cookie_text, egress_hash=chk.get("here_hash", ""), result=outcome_state, hours_since=IGG.hours_since_last(page_log, now))
        RG.record(page_log, "instagram", now, by="footage", state=outcome_state, pages=1, detail=why or f"{len(posts)} post link(s)", extra=extra)
        store.write_page_log(page_log)
        return posts, why

    lister.stopped = lambda: bool(mem["stop"])                                   # True once the gate, a REJECTED verdict or a lock stopped the browser reads: downloads then carry no Instagram login either
    return lister


def apify_instagram_lister(apify, limit=LIST_LIMIT, max_accounts=3, ceiling_usd=0.25):
    """Post links from Apify's Instagram scraper (no login session is presented, so no account is put at risk): lister(account) -> (posts, reason). At most max_accounts profiles per run, one call each, never retried. Unproven live (Follow-up 13 item 2): the answer's shape is read defensively and a surprise is a plain reason, not an error."""
    used = {"n": 0}

    def lister(account):
        if apify is None:
            return [], "no APIFY_TOKEN"
        if used["n"] >= max_accounts:
            return [], f"Apify's profile read is limited to {max_accounts} profile(s) a run"
        used["n"] += 1
        try:
            from . import route_ladder as _RLx
            _RLx.set_trigger("NO_FREE_ROUTE")                                              # FOLLOW-UP 58: the footage profile listing has no free reader here (the cookie reader is the open build)
            raw = apify.run("apify/instagram-scraper", {"directUrls": [account["url"]], "resultsType": "posts", "resultsLimit": limit}, max_items=limit, max_cost_usd=ceiling_usd)
        except Exception as exc:                                                              # noqa: BLE001
            return [], f"{exc.__class__.__name__}: {_whole(exc, 240)}"
        posts, seen = [], set()
        for row in raw if isinstance(raw, list) else []:
            m = INSTAGRAM_POST.search(str((row or {}).get("url") or "")) if isinstance(row, dict) else None
            if m and m.group(2) not in seen:
                seen.add(m.group(2))
                posts.append({"id": m.group(2), "url": f"https://www.instagram.com/{m.group(1)}/{m.group(2)}/", "title": "", "seconds": None})
        return (posts[:limit], "") if posts else ([], "Apify returned no post links for the profile")

    return lister
