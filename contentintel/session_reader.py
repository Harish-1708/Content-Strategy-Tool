"""FOLLOW-UP 68: the Voice cookie reader. TikTok and Instagram pages read WITH the owner's stored login session (the browser worker, the platform's own hosts only), turned into
audience-voice rows: who posted, the caption, the address, and the likes / comments / shares the page shows.

Written against pages the owner captured while logged in (2026-12-20): TikTok Explore (`[data-e2e=explore-item]` cards that hold an `a[href*="/video/"]`, the caption in the cover image's alt text, the likes in
`explore-card-like-container`), TikTok For You (`[data-e2e=feed-video]` with `like-count`, `comment-count`, `share-count`, `video-desc`, `cinema-creator-identity`) and Instagram's feed (an `article` with the
author's profile link, a `/p/` or `/reel/` link, a `<time datetime>`, and "Like N Comment N Repost N Share N" in its text; ads carry an `ads/ig_redirect` link and are never read as voice). A search-results page
and a hashtag grid were NOT in the capture: they are read with the same generic rule (every `a[href*="/video/"]`, `a[href^="/p/"]`, `a[href^="/reel/"]` with its cover image's alt text), and that rule is
printed as proof owed until a live run shows rows from them.

Gates (nothing here bypasses them): the platform's own session switch (services.stored_sessions.channels.<platform>, ON unless the owner turned it off), the stored secret, a live ACCEPTED check in the last 14 days
(session_live.SessionLedger.proved), a page limit per platform per run, and a stop for the run when a page looks like a login wall or a challenge (the session is never asked again that run). Pure parsing has no network."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import quote

from . import contract as K

MAX_PAGES_PER_PLATFORM = 3                       # pages read per platform in one Voice run (a person does not open dozens)
MAX_ROWS_PER_PAGE = 40
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "noscript", "svg", "template"}


class Node:
    __slots__ = ("tag", "attrs", "kids", "parent", "text")

    def __init__(self, tag, attrs=None, parent=None):
        self.tag, self.attrs, self.kids, self.parent, self.text = tag, dict(attrs or {}), [], parent, ""

    def walk(self):
        yield self
        for k in self.kids:
            if isinstance(k, Node):
                yield from k.walk()

    def all_text(self):
        out = []
        for k in self.kids:
            out.append(k.all_text() if isinstance(k, Node) else k)
        return " ".join(" ".join(out).split())

    def select(self, pred):
        return [n for n in self.walk() if pred(n)]

    def first(self, pred):
        return next((n for n in self.walk() if pred(n)), None)


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.kids.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(Node(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        if self.cur.tag not in SKIP_TEXT and data.strip():
            self.cur.kids.append(data)


def parse_html(html):
    b = _Builder()
    b.feed(html or "")
    return b.root


def number(text):
    """'681.6K' -> 681600, '1.2M' -> 1200000, '3,981' -> 3981, '' -> None."""
    m = re.search(r"(\d[\d,]*\.?\d*)\s*([KkMmBb]?)", str(text or ""))
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    n *= {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]
    return int(round(n))


def _e2e(n, *needles):
    v = n.attrs.get("data-e2e", "")
    return bool(v) and any(x in v for x in needles)


def _tt_caption(alt):
    alt = " ".join(str(alt or "").split())
    return re.split(r"\s+created by\s+", alt, maxsplit=1)[0].strip()


# ---- TikTok ----------------------------------------------------------------------------------------------------------------------------------------------

VIDEO_HREF = re.compile(r"(?:https?://(?:www\.)?tiktok\.com)?/@([\w.\-]+)/video/(\d+)")


def parse_tiktok(html):
    """Rows from a TikTok page: the grid (Explore, search, a hashtag, a profile) and the For You feed's visible video. Never raises on a layout it does not know: it returns what it could read."""
    root = parse_html(html)
    rows, seen = [], set()
    anchors = root.select(lambda n: n.tag == "a" and VIDEO_HREF.search(n.attrs.get("href", "")))
    for a in anchors:
        m = VIDEO_HREF.search(a.attrs["href"])
        vid = m.group(2)
        if vid in seen:
            continue
        seen.add(vid)
        box = a                                                                    # climb to the largest ancestor that still holds only this one video
        for _ in range(7):
            up = box.parent
            if up is None or up.tag == "root":
                break
            ids = {VIDEO_HREF.search(x.attrs["href"]).group(2) for x in up.select(lambda n: n.tag == "a" and VIDEO_HREF.search(n.attrs.get("href", "")))}
            if len(ids) > 1:
                break
            box = up
        img = box.first(lambda n: n.tag == "img" and n.attrs.get("alt"))
        desc = box.first(lambda n: _e2e(n, "desc-text", "video-desc", "search-card-desc"))
        caption = _tt_caption(img.attrs["alt"]) if img else ""
        caption = caption or (desc.all_text() if desc else "") or box.all_text()
        like_box = box.first(lambda n: _e2e(n, "like"))
        rows.append({"url": f"https://www.tiktok.com/@{m.group(1)}/video/{vid}", "title": caption[:120], "text": caption, "likes": number(like_box.all_text()) if like_box else None,
                     "details": f"@{m.group(1)}", "source": "tiktok", "posted_at": ""})
    feed = root.first(lambda n: _e2e(n, "feed-video"))
    if feed is not None:                                                           # For You: the video on screen (the page keeps one player's counters at a time)
        def val(*keys):
            n = root.first(lambda x: _e2e(x, *keys))
            return n.all_text() if n else ""
        creator = val("cinema-creator-identity").replace("Follow", "").strip().split(" ")[0] if val("cinema-creator-identity") else ""
        vid = feed.attrs.get("data-player-item-id", "")
        text = val("video-desc")
        if vid and text and vid not in seen:
            rows.append({"url": f"https://www.tiktok.com/@{creator}/video/{vid}" if creator else f"https://www.tiktok.com/video/{vid}", "title": text[:120], "text": text, "likes": number(val("like-count")),
                         "comments": number(val("comment-count")), "shares": number(val("share-count")), "details": f"@{creator}" if creator else "", "source": "tiktok", "posted_at": ""})
    return rows[:MAX_ROWS_PER_PAGE]


# ---- Instagram -------------------------------------------------------------------------------------------------------------------------------------------

POST_HREF = re.compile(r"(?:https?://(?:www\.)?instagram\.com)?/(?:[\w.]+/)?(p|reel)/([\w\-]+)")
PROFILE_HREF = re.compile(r"^https?://(?:www\.)?instagram\.com/([\w.]+)/?(?:\?.*)?$")


def _ig_url(kind, code):
    return f"https://www.instagram.com/{kind}/{code}/"


def parse_instagram(html):
    """Rows from an Instagram page: feed posts (an `article`) and grid links (a hashtag or profile page). Sponsored posts (an ads/ig_redirect link, or 'Ad' beside the author) are never rows."""
    root = parse_html(html)
    rows, seen = [], set()
    for art in root.select(lambda n: n.tag == "article"):
        links = [n.attrs.get("href", "") for n in art.select(lambda x: x.tag == "a")]
        text = art.all_text()
        if any("ads/ig_redirect" in h for h in links) or re.search(r"^\S+\s+Ad\b", text):
            continue
        post = next((POST_HREF.search(h) for h in links if POST_HREF.search(h)), None)
        if not post:
            continue
        code = post.group(2)
        if code in seen:
            continue
        seen.add(code)
        author = next((PROFILE_HREF.match(h).group(1) for h in links if PROFILE_HREF.match(h)), "")
        when = art.first(lambda n: n.tag == "time" and n.attrs.get("datetime"))
        counts = {k: number(m.group(1)) for k, m in ((k, re.search(rf"\b{k}\s+([\d][\d,\.]*[KkMm]?)", text)) for k in ("Like", "Comment", "Repost", "Share")) if m}
        cap = re.split(r"\bSave\b", text, maxsplit=1)[-1].strip() if re.search(r"\bSave\b", text) else ""
        cap = re.sub(rf"^{re.escape(author)}\s*", "", cap).replace("See translation", "").strip() if author else cap
        photo = art.first(lambda n: n.tag == "img" and str(n.attrs.get("alt", "")).startswith(("Photo by", "Photo shared by")))
        caption = cap or (photo.attrs["alt"] if photo else "")
        rows.append({"url": _ig_url(post.group(1), code), "title": caption[:120], "text": caption, "likes": counts.get("Like"), "comments": counts.get("Comment"), "shares": counts.get("Share"),
                     "details": f"@{author}" if author else "", "source": "instagram", "posted_at": (when.attrs["datetime"] if when else "")})
    for a in root.select(lambda n: n.tag == "a" and POST_HREF.search(n.attrs.get("href", "")) and n.parent is not None):          # grid cells (a hashtag or a profile page): a link with a cover image
        m = POST_HREF.search(a.attrs["href"])
        code = m.group(2)
        if code in seen:
            continue
        img = a.first(lambda n: n.tag == "img" and n.attrs.get("alt"))
        if img is None:
            continue
        seen.add(code)
        rows.append({"url": _ig_url(m.group(1), code), "title": img.attrs["alt"][:120], "text": img.attrs["alt"], "likes": None, "details": "", "source": "instagram", "posted_at": ""})
    return rows[:MAX_ROWS_PER_PAGE]


def is_login_wall(html, title=""):
    """A page that asks for a login (an expired session): a password field, or 'log in' in the title, and no post on it."""
    low = str(html or "")[:200000].lower()
    return 'type="password"' in low or "type='password'" in low or bool(re.search(r"\b(log in|login|sign in)\b", str(title or "").lower()))


def parse(platform, html):
    return {"tiktok": parse_tiktok, "instagram": parse_instagram}[platform](html)


# ---- what to read ----------------------------------------------------------------------------------------------------------------------------------------

def page_url(platform, topic):
    """The one address read for a topic: TikTok's search page, or Instagram's hashtag page (Instagram's keyword search is script-only and is not read)."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", str(topic or "")) if w]
    if not words:
        return ""
    if platform == "tiktok":
        return "https://www.tiktok.com/search?q=" + quote(" ".join(words))
    return "https://www.instagram.com/explore/tags/" + "".join(words).lower() + "/"


class CookieReader:
    """One per Voice run. `run(topic, entity)` -> (voice items, note lines). Every refusal says why; a skipped platform is a line, never silence."""

    def __init__(self, settings, environ, runner, now, ledger, *, contact="", python="", worker_page=None, topic_filter=None, platforms=("tiktok", "instagram")):
        self.settings, self.environ, self.runner, self.now, self.ledger = settings, environ, runner, now, ledger
        self.contact, self.python = contact, python
        self.worker_page = worker_page
        self.topic_filter = topic_filter
        self.platforms = platforms
        self.pages, self.stopped, self.announced = {p: 0 for p in platforms}, {}, set()
        self.outcome = {}                                                                                # platform -> the trigger the LAST ask ended in ("" = it read posts)
        self.outcome_for = {}                                                                            # FOLLOW-UP 73 item 1: (platform, entity) -> the trigger THAT peer's ask ended in: one competitor's login wall no longer decides another competitor's Apify read
        self.summary = {p: {"asked": 0, "read": 0, "posts": 0, "trouble": {}} for p in platforms}

    def apify_trigger(self, platform, entity=None):
        """FOLLOW-UP 70 item 1: what Apify may do for this platform after the stored-session route. "" = the session route read posts (Apify NOT asked); a name from route_ladder.TRIGGERS = classified trouble
        (Apify may be asked, for that reason); "NO_FREE_ROUTE" = the owner has the session route switched off, so Apify is the only route (as before this reader existed)."""
        if entity is not None and (platform, entity) in self.outcome_for:
            return self.outcome_for[(platform, entity)]                                                   # this peer's own cookie outcome
        if entity is not None and self.outcome_for and any(k[0] == platform for k in self.outcome_for):
            return "NO_SESSION"                                                                          # this peer was never asked through the session route: Apify is its only route, with that reason (never another peer's outcome)
        return self.outcome.get(platform, "NO_FREE_ROUTE")

    def _note_outcome(self, platform, trigger, posts=0, entity=""):
        self.outcome[platform] = trigger
        self.outcome_for[(platform, entity)] = trigger
        sm = self.summary[platform]
        sm["asked"] += 1
        if trigger:
            sm["trouble"][trigger] = sm["trouble"].get(trigger, 0) + 1
        else:
            sm["read"] += 1
            sm["posts"] += posts

    def begin_brand(self, brands_left):
        """FOLLOW-UP 72 item 1: a brand starts. Its summary counts only ITS asks (the run's totals were reprinted under every brand) and its stored-session page load is bounded: the pages still free this run are shared between the brands still to
        come, so the first brand's competitors cannot use the whole run's allowance (the competitor asks of the other brands then fell to the Apify route with a page-limit reason)."""
        import copy
        self._since = copy.deepcopy(self.summary)
        self._start = dict(self.pages)
        left = max(1, int(brands_left))
        self._brand_cap = {p: (-(-(MAX_PAGES_PER_PLATFORM - self.pages[p]) // left) if MAX_PAGES_PER_PLATFORM > self.pages[p] else 0) for p in self.platforms}

    _since = None
    _start = None
    _brand_cap = None

    def summary_lines(self):
        """One line per platform at the end of the Voice run: cookie route attempted first, how many asks read posts, the classified trouble, and the Apify decision that followed."""
        out = []
        for p in self.platforms:
            sm = self.summary[p]
            if self._since is not None:                                                                   # this brand's asks only
                was = self._since[p]
                sm = {"asked": sm["asked"] - was["asked"], "read": sm["read"] - was["read"], "posts": sm["posts"] - was["posts"],
                      "trouble": {k: v - was["trouble"].get(k, 0) for k, v in sm["trouble"].items() if v - was["trouble"].get(k, 0) > 0}}
            if not sm["asked"]:
                continue
            trouble = ", ".join(f"{k} x{v}" for k, v in sorted(sm["trouble"].items())) or "none"
            out.append(f"voice cookie route {p}: tried FIRST for {sm['asked']} ask(s); {sm['read']} read posts ({sm['posts']} post(s) kept on topic); classified trouble: {trouble}; Apify {'asked only for the trouble asks' if sm['trouble'] else 'not needed'}")
        import copy
        self._since = copy.deepcopy(self.summary)                                                         # FOLLOW-UP 73 item 1: printed once; a second print shows only what happened after it (no cumulative reprint)
        return out

    def _gate(self, platform):
        from . import session_live as SL
        from . import sessions as S
        on, why = SL.switched_on(self.settings, platform)
        if not on:
            return why
        if not self.contact:
            return "no contact address (OBSERVATORY_CONTACT): the browser worker is not started without one"
        try:
            S.load(platform, self.environ)
        except Exception:                                                                                # noqa: BLE001 - a missing or unreadable secret is a reason, not a crash
            return f"no stored {platform} session in this run ({S.PLATFORMS[platform]['secret']} is not set or cannot be read)"
        if self.ledger is None or not self.ledger.proved(platform, self.now):
            return f"no live proof yet for {platform}: run the sessions check first (a session is only used after the platform accepted it in the last {SL.PROVED_DAYS} days)"
        if platform in self.stopped:
            return f"stopped for this run: {self.stopped[platform]}"
        if self.pages[platform] >= MAX_PAGES_PER_PLATFORM:
            return f"the page limit for this run ({MAX_PAGES_PER_PLATFORM} per platform) is reached"
        if self._brand_cap is not None and self.pages[platform] - self._start[platform] >= self._brand_cap[platform]:
            return f"the page limit for this brand ({self._brand_cap[platform]} of the run's {MAX_PAGES_PER_PLATFORM} per platform, shared with the brands still to come) is reached"
        return ""

    def _gate_trigger(self, platform, why):
        if "switched off" in why:
            return "NO_FREE_ROUTE"                                                                       # the owner turned the session route off: Apify is the only route, as before
        if "stopped for this run" in why:
            return self.stopped_class.get(platform, "ROUTE_FAILED")
        if "page limit" in why:
            return "TIME_BUDGET"
        return "NO_SESSION"                                                                              # no contact, no stored secret or no live proof yet

    stopped_class = {}

    def run(self, topic, entity=""):
        from . import session_live as SL
        from . import voice as VOICE
        items, notes = [], []
        for platform in self.platforms:
            url = page_url(platform, topic)
            if not url:
                continue
            why = self._gate(platform)
            if why:
                self._note_outcome(platform, self._gate_trigger(platform, why), entity=entity)
                if (platform, why) not in self.announced:
                    self.announced.add((platform, why))
                    notes.append(f"voice cookie reader {platform}: skipped: {why}")
                continue
            self.pages[platform] += 1
            try:
                res = (self.worker_page or SL._worker_page)(platform, url, self.settings, self.contact, self.python, self.environ, self.runner, with_session=True, reading=True)
            except K.Failure as exc:
                self.stopped[platform] = f"{exc.code}: {exc.message}"[:160]
                self.stopped_class = {**self.stopped_class, platform: "ROUTE_FAILED"}
                self._note_outcome(platform, "ROUTE_FAILED", entity=entity)
                notes.append(f"voice cookie reader {platform}: {url}: NOT READ ({self.stopped[platform]}); not asked again this run")
                continue
            html = str(res.get("html") or "")
            title = str(res.get("title") or "")
            rows = parse(platform, html)
            if not res.get("ok") or SL.looks_like_challenge(res.get("status"), html, title) or (not rows and is_login_wall(html, title)):
                self.stopped[platform] = "the page was a login wall, a challenge or an error: the session is left alone for the rest of this run"
                trig = "CHALLENGE" if SL.looks_like_challenge(res.get("status"), html, title) else ("LOGIN_WALL" if is_login_wall(html, title) else "ROUTE_FAILED")
                self.stopped_class = {**self.stopped_class, platform: trig}
                self._note_outcome(platform, trig, entity=entity)
                notes.append(f"voice cookie reader {platform}: {url}: NOT READ ({self.stopped[platform]})")
                continue
            keep = [r for r in rows if (self.topic_filter or VOICE.on_topic)(r, topic)]
            made = [it for it in (VOICE._row_item(r, platform, topic, mode="session") for r in keep) if it]
            for it in made:
                it["entity"] = entity
            items += made
            self._note_outcome(platform, "" if made else ("FIELD_MISSING" if (html and not rows) else "EMPTY_UNREADABLE"), len(made), entity=entity)
            line = f"voice cookie reader {platform}: read {url} through the stored session: {len(html)} characters, {len(rows)} post(s) found, {len(keep)} on topic {topic!r}, {len(made)} added"
            if html and not rows:
                line += " (!! PARTLY: the page came back but no post could be read from it: the layout may differ from the 2026-12-20 capture; the selectors are in session_reader.py)"
            notes.append(line)
        return items, notes

