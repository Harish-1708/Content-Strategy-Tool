"""F26 2.5: an offer is never a fact the tool remembers. Discounts change (20%, 10%, 30%, more or less), so before a brief prints one the tool reads the brand's OWN site again, right then,
and the brief may state only an offer the site shows today. What it cannot verify it drops and says so as a rule ERROR (the brief then needs review and the copy may not state any offer).

How the fresh check works: read_site(domain) fetches the brand's home page, takes the visible text and lists every offer phrase it finds ("30% off sitewide", "40% off with 3+ robes", "Free pants with 2+ robes").
verify(offer, site) accepts an offer only when ONE site phrase carries every number the offer states (percentages, dollar amounts, '3+' conditions) (so "30% off orders over $128" fails when the site shows no $128 threshold).
When the site cannot be read (network, block, nothing recognisable) nothing is verified: the offer is dropped, never assumed."""
import re
import urllib.request

_STOP = r"(?:[^.!?<>\n]|(?<=\b[A-Za-z])\.)"     # a full stop ends a phrase, EXCEPT the one after a single letter ('U.S.', 'U.K.'): Brief #41 printed 'Free shipping on all U' for 'Free shipping on all U.S. orders'
OFFER_PATTERNS = (
    r"\d{1,2}\s*%\s*off\b" + _STOP + "{0,70}",
    r"\bbuy\s+\d+\s*,?\s*get\b" + _STOP + "{0,50}",
    r"\bfree\s+[a-z][a-z \-]{1,30}?\s+with\s+\d+\+?" + _STOP + "{0,30}",
    r"(?<![\w$])\$\d+(?:\.\d\d)?\s+off\b" + _STOP + "{0,50}",
    r"\bfree\s+(?:shipping|delivery)\b" + _STOP + "{0,40}",
)
_OFFER_RE = re.compile("|".join(f"(?:{p})" for p in OFFER_PATTERNS), re.I)


def _plain(html):
    """Visible text, one line per block element (div, p, li, br, headings ...): two offers in two blocks never run together into one phrase, and an inline tag (b, strong, span, a) does not split a phrase."""
    metas = re.findall(r'(?is)<meta\b[^>]*?(?:name|property)=["\'](?:description|og:description|og:title|twitter:description)["\'][^>]*?content=["\']([^"\']+)["\']', str(html or "")) + re.findall(r'(?is)<title[^>]*>(.*?)</title>', str(html or ""))     # a banner drawn by JavaScript is not in the text, but the page's own title and description often carry the offer
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", str(html or ""))
    html = ("\n".join(metas) + "\n" + html) if metas else html
    html = re.sub(r"(?i)</?(?:div|p|li|ul|ol|br|h[1-6]|section|article|header|footer|nav|tr|td|table|button|aside|main)\b[^>]*>", "\n", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#37;", "%")
    return "\n".join(" ".join(line.split()) for line in html.splitlines() if line.strip())


def parse_offers(html):
    """Every distinct offer phrase on the page, in page order, wording kept as the site writes it."""
    text = _plain(html)
    seen, out = set(), []
    for m in _OFFER_RE.finditer(text):                                                   # the patterns stop at a line end, so a phrase never crosses blocks
        phrase = " ".join(m.group(0).split()).strip(" ,;:-")
        key = phrase.lower()
        if key not in seen:
            seen.add(key)
            out.append(phrase)
    return out


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; KelsonOfferCheck/1.0)", "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=20) as resp:                                  # noqa: S310 - the brand's own public home page
        return resp.read(1_500_000).decode("utf-8", "replace")


ROUTE_NAMES = ("normal read", "engine chain", "page reader", "owner allows the runner")


class RouteReader:
    """Follow-up 30 4.1: an offer page that answers 403 (or a check page) is tried by a measured chain of HONEST routes, in this order, switching on its own:
    1. the normal read (this tool's own plain identity, KelsonOfferCheck/1.0); 2. the engine chain (agent-browser, then Lightpanda, then Chrome: real engines, each announcing itself as what it is);
    3. a page reader (Jina Reader, when the JINA_API_KEY secret is set: it is a service that fetches pages for you under its own name); 4. the owner allows the runner (only the site's owner can do this: it is
    recorded as the way out when 1-3 all fail). A disguised second browser identity (pretending to be another client to get past a block) is NOT a route: it is not built, by design.
    Every attempt (route, result, why it switched) lands in `attempts`; `winner` is the route that read the page (later pages go straight to it). Nothing here prints an offer: an offer is only ever printed after verify()."""

    def __init__(self, normal=None, engine=None, reader=None, jina_key=None):
        self.normal, self.engine, self.reader = normal or _get, engine or _engine_read, reader or _jina_read
        self.jina_key = jina_key
        self.attempts, self.winner = [], ""

    def _log(self, url, route, ok, why=""):
        self.attempts.append({"url": url, "route": route, "ok": bool(ok), "why": str(why)[:160]})

    def __call__(self, url):
        order = [self.winner] if self.winner else []
        order += [r for r in ROUTE_NAMES[:3] if r not in order]
        last = ""
        for route in order:
            try:
                if route == "normal read":
                    html = self.normal(url)
                elif route == "engine chain":
                    html = self.engine(url)
                else:
                    html = self.reader(url, self.jina_key) if self.jina_key is not None else self.reader(url, _jina_key())
            except Exception as exc:                                                       # noqa: BLE001 - a refused or failed route is recorded and the next one is tried
                last = f"{type(exc).__name__}: {str(exc)[:100]}"
                self._log(url, route, False, last)
                continue
            if _is_check_page(html):
                last = "the page shows a check page, not the shop"
                self._log(url, route, False, last)
                continue
            if not parse_offers(html) and len(_plain(html).split()) < 60:
                last = "the route returned almost no text"
                self._log(url, route, False, last)
                continue
            self._log(url, route, True)
            self.winner = route
            return html
        self._log(url, "owner allows the runner", False, "only the site's owner can allow the runner (all other routes failed: " + (last or "nothing was read") + ")")
        raise OfferReadError("; ".join(f"{a['route']}: {a['why'] or 'ok'}" for a in self.attempts if a["url"] == url and not a["ok"]))

    def lines(self):
        out = [f"offer read: page reader (Jina): JINA_API_KEY is {'SET' if _jina_key() else 'NOT SET'} (name only; it is the third route and is used when the normal read and the engines did not deliver)"]
        for a in self.attempts:
            out.append(f"offer read: {a['route']} {'read the page' if a['ok'] else 'did not (' + a['why'] + '), switching' if a['route'] != 'owner allows the runner' else 'is the only way left (' + a['why'] + ')'} [{a['url']}]")
        return out


class OfferReadError(Exception):
    pass


def _is_check_page(html):
    low = (html or "")[:6000].lower()
    return any(k in low for k in ("just a moment", "verify you are human", "attention required", "access denied", "are you a robot", "enable javascript and cookies"))


def _jina_key():
    import os
    return os.environ.get("JINA_API_KEY", "")


def _jina_read(url, key):
    """The page reader: r.jina.ai returns the page as text. Used only when the JINA_API_KEY secret exists; with no key this route says so and is skipped."""
    if not key:
        raise OfferReadError("not configured: no JINA_API_KEY secret (route skipped, nothing was sent)")
    req = urllib.request.Request("https://r.jina.ai/" + url, headers={"Authorization": f"Bearer {key}", "Accept": "text/plain", "User-Agent": "KelsonOfferCheck/1.0"})
    with urllib.request.urlopen(req, timeout=40) as resp:                                  # noqa: S310 - the brand's own public page through the page reader
        return resp.read(1_500_000).decode("utf-8", "replace")


def _engine_read(url):
    """The engine chain (agent-browser -> Lightpanda -> Chrome) reads the page; raises when no engine could."""
    from . import engines
    chain, min_words = engines.load_chain()
    got = engines.read_page(url, chain, min_words)
    if not got.get("html"):
        raise OfferReadError(engines.describe(got))
    return got["html"]


def read_site(domain, http=None, now=""):
    """{'checked_at', 'url', 'offers': [...], 'error': ''}: the brand's home page read right now; never raises."""
    domain = re.sub(r"^https?://", "", str(domain or "").strip()).strip("/")
    url = f"https://{domain}/"
    out = {"checked_at": now, "url": url, "offers": [], "error": ""}
    if not domain:
        out["error"] = "the brand has no domain to read"
        return out
    try:
        out["offers"] = parse_offers((http or _get)(url))
    except Exception as exc:                                                               # noqa: BLE001 - an unreadable site is a verdict ("not verified"), not a crash
        out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    if not out["offers"] and not out["error"]:
        out["error"] = "no offer wording was found on the page"
    return out


def _numbers(text, pattern):
    return {re.sub(r"[^\d.]", "", m) for m in re.findall(pattern, str(text or ""))}


_STOP = {"a", "an", "the", "on", "your", "all", "any", "of", "to", "and", "or", "for", "off", "when", "you", "our", "this", "that", "is", "are", "at", "in", "from", "orders", "order", "items", "item", "sitewide", "everything", "storewide", "site", "wide", "entire", "store"}
_CONDITION_WORDS = {"with", "over", "above", "minimum", "min", "spend", "spending", "first", "new", "customers", "customer", "code", "subscribers", "subscriber", "members", "member", "email", "newsletter", "select", "selected", "some", "bundle", "bundles", "only", "if", "when", "buy", "plus", "more", "least", "than", "under", "below", "excludes", "except", "exclusions"}
_UNIT = re.compile(r"(\d+(?:\.\d\d)?)\s*(%|\+)?")


def _main_and_conditions(text):
    """(main amounts, conditions): the first percentage or dollar amount of an offer is its MAIN amount; every other number ('3+', 'over $128') and every restricting word ('with', 'over', 'first order', 'code', 'bundle'...) is a CONDITION."""
    t = " ".join(str(text or "").lower().split())
    t = re.sub(r"\b(?:no|without|not|zero)\s+(?:\w+\s+){0,2}?(?:code|codes|minimum|min|spend|exclusions)\b(?:\s+(?:needed|required|necessary))?", " ", t)           # 'no code needed', 'no minimum spend' state that there is NO condition
    main = []
    m = re.search(r"(\d+(?:\.\d\d)?)\s*%|\$\s*(\d+(?:\.\d\d)?)", t)
    if m:
        main = [(m.group(1) or m.group(2)) + ("%" if m.group(1) else "$")]            # F28 R4: the unit is part of the amount: 30% and $30 are different offers
    nums = [re.sub(r"[^\d.]", "", x) for x in re.findall(r"\d+(?:\.\d\d)?", t)]
    rest = list(nums)
    for x in main:
        if x[:-1] in rest:
            rest.remove(x[:-1])
    words = {w for w in re.findall(r"[a-z]+", t) if w in _CONDITION_WORDS}
    return main, {f"#{x}" for x in rest} | words


_FILLER = {"offer", "offers", "deal", "deals", "special", "sale", "limited", "time", "now", "today", "only", "no", "not", "example", "enjoy", "get", "save", "extra", "plus"}


def _content_words(text):
    """The SUBJECT words of an offer ('robes', 'pants', 'christmas'): not the amount, not the condition words, not the label before a colon ('Offer:'), not filler ('deal', 'today')."""
    t = re.sub(r"^[^:]{0,30}:\s*", "", str(text or "").lower())
    t = re.sub(r"\b(?:no|without|not|zero)\s+(?:\w+\s+){0,2}?(?:code|codes|minimum|min|spend|exclusions)\b(?:\s+(?:needed|required|necessary))?", " ", t)           # 'no code needed' states that there is NO condition: its words are not subject words
    return {w for w in re.findall(r"[a-z]+", t) if w not in _STOP and w not in _CONDITION_WORDS and w not in _FILLER and len(w) > 1}


def verify(offer, site):
    """(ok, site_phrase, reason). The offer is verified only when ONE site phrase carries the SAME main amount, the SAME conditions (every number and restricting word: 'with 3+ robes', 'over $128', 'first order', 'code') and, for an offer with no number at all ('free shipping'),
    the same wording. A plain '40% off' is NOT verified by '40% off with 3+ robes': the site's condition would be dropped from the ad. 'sitewide', 'everything' and 'storewide' are the same scope."""
    offer = " ".join(str(offer or "").split())
    if not offer:
        return True, "", ""
    if site.get("error") and not site.get("offers"):
        return False, "", f"the brand's site could not be checked right now ({site['error']})"
    o_main, o_cond = _main_and_conditions(offer)
    o_words = _content_words(offer)
    site_words = {c for ph in site.get("offers") or [] if _main_and_conditions(ph)[0] == o_main for c in _main_and_conditions(ph)[1]}          # F29 5.5: an extra condition word must come from a statement that carries the SAME main amount: a word from an unrelated offer ('free shipping over $75') can no longer vouch for it
    near = []
    for phrase in site.get("offers") or []:
        p_main, p_cond = _main_and_conditions(phrase)
        if o_main != p_main:
            continue
        if o_main:
            missing = o_words - _content_words(phrase)
            if missing:                                                                    # F28 R4: '30% off robes' is NOT verified by '30% off pants': the offer's own subject words must be on the site's phrase
                near.append(f"'{phrase}' (has the same amount but not the words {', '.join(sorted(missing))})")
                continue
            if p_cond <= o_cond and all(not c.startswith("#") and c in site_words for c in o_cond - p_cond):
                return True, phrase, ""                                                    # F28 R4: nothing the site restricts is dropped; an extra WORD the site states elsewhere does not false-reject (an extra number would)
            near.append(f"'{phrase}' (its conditions: {', '.join(sorted(p_cond)) or 'none'}; yours: {', '.join(sorted(o_cond)) or 'none'})")
        elif o_words and o_words <= _content_words(phrase) and o_cond == p_cond:                 # no number at all ('free shipping'): the offer's own words must all be on the site, with the same conditions
            return True, phrase, ""
    shown = "; ".join(site.get("offers") or []) or "none"
    if near:
        return False, "", f"the site's offers today are: {shown}. The one with the same amount carries different conditions than '{offer}': " + "; ".join(near) + ". State the offer exactly with the site's conditions, or leave the conditions out of the claim only if the site shows it without them"
    return False, "", f"the site's offers today are: {shown}. None of them matches '{offer}' (the amount, every condition such as 'over $128' or 'with 3+ robes', and for an offer with no number the wording must all be on the site)"


_GENERIC_OFFER_WORDS = frozenset({"week", "weekend", "today", "now", "tonight", "this", "only", "limited", "time", "sale", "ends", "hurry", "shop", "your", "all", "site", "store"})    # words that name WHEN or HOW BROADLY, never a product: the site may carry them when the ask does not


def adopt(offer, site):
    """FOLLOW-UP 31 RF12 (Brief #32): an asked offer that is NOT verified word for word, but whose MAIN AMOUNT the site itself states ('50% off 2+ robes' asked; the site says '50% off 2+'), is not a reason to fail the whole brief:
    the brief uses the SITE's own phrase, exactly as the site shows it (so its conditions stay bound to the same statement), and says so. Returns (site_phrase, page it came from) or ('', ''). Never invents: only a phrase read from the site is ever returned,
    and an offer with no number ('free shipping') is never adopted (there is no amount to tie it to)."""
    o_main, _o_cond = _main_and_conditions(" ".join(str(offer or "").split()))
    if not o_main:
        return "", ""
    o_words = _content_words(offer)
    best = None
    for phrase in site.get("offers") or []:
        if _main_and_conditions(phrase)[0] != o_main:
            continue
        if (_content_words(phrase) - o_words - _GENERIC_OFFER_WORDS) or _main_and_conditions(phrase)[1] != _main_and_conditions(offer)[1]:       # the site's phrase names something the ask does not ('30% off pants' for '30% off robes') or restricts differently ('over $128'): a DIFFERENT subject or condition is never swapped in
            continue
        missing = len(o_words - _content_words(phrase))
        if best is None or missing < best[0]:
            best = (missing, phrase)
    if best is None:
        return "", ""
    return best[1], (site.get("came_from") or {}).get(best[1].lower(), site.get("url", ""))


EXTRA_PAGES = ("/collections/all", "/collections", "/pages/sale", "/products")


def read_more(domain, site, http=None, now=""):
    """F27 2.9: when the home page does not show the offer, the brand's collection and sale pages are read too (up to four more, plain GET, the brand's own host only) and their offers are added, each marked with the page it came from."""
    domain = re.sub(r"^https?://", "", str(domain or "").strip()).strip("/")
    pages, offers = [site.get("url", "")], list(site.get("offers") or [])
    came_from = {x.lower(): site.get("url", "") for x in offers}
    for path in EXTRA_PAGES:
        url = f"https://{domain}{path}"
        try:
            found = parse_offers((http or _get)(url))
        except Exception:                                                                    # noqa: BLE001 - a page that is not there is simply not a source
            continue
        pages.append(url)
        for phrase in found:
            if phrase.lower() not in {x.lower() for x in offers}:
                offers.append(phrase)
                came_from[phrase.lower()] = url                                           # F28 R4: each phrase says which page it came from
    return {**site, "offers": offers, "pages_read": pages, "came_from": came_from, "error": "" if offers else site.get("error", "")}


def check(domain, offer, http=None, now=""):
    """{'offer': what may be printed ('' when not verified), 'verified': bool, 'site_phrase', 'reason', 'checked_at', 'site_offers', 'pages_read'}."""
    offer = " ".join(str(offer or "").split())
    if not offer:
        return {"offer": "", "verified": True, "site_phrase": "", "reason": "", "checked_at": now, "site_offers": [], "pages_read": []}
    routes = None if http is not None else RouteReader()                                     # follow-up 30 4.1: the measured chain of honest routes (a test or caller may pass its own reader)
    http = http or routes
    site = read_site(domain, http, now)
    ok, phrase, reason = verify(offer, site)
    if not ok:
        site = read_more(domain, site, http, now)                                            # the home page did not settle it: the collection and sale pages are read as well
        ok, phrase, reason = verify(offer, site)
    adopted = ""
    if not ok:
        adopted, adopted_from = adopt(offer, site)
        if adopted:
            ok, phrase = True, adopted
            reason = f"the asked offer '{offer}' is not on the site word for word, so the brief uses the site's own phrase for the same amount: '{adopted}' (from {adopted_from or 'the home page'}); the site's wording and conditions are kept exactly"
    attempts = routes.attempts if routes is not None else []
    if routes is not None and not ok and not any(a["ok"] for a in attempts):
        reason = (reason + " " if reason else "") + "Every read route failed, so the offer is left blank for review (never guessed)."
    return {"attempts": attempts, "attempt_lines": routes.lines() if routes is not None else [], "adopted": bool(adopted), "offer": (adopted or offer) if ok else "", "verified": ok, "site_phrase": phrase, "reason": reason, "checked_at": now, "site_offers": site.get("offers", []), "pages_read": site.get("pages_read") or [site.get("url", "")],
            "site_phrase_page": (site.get("came_from") or {}).get(phrase.lower(), site.get("url", "")) if ok and phrase else ""}
