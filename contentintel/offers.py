"""F26 2.5: an offer is never a fact the tool remembers. Discounts change (20%, 10%, 30%, more or less), so before a brief prints one the tool reads the brand's OWN site again, right then,
and the brief may state only an offer the site shows today. What it cannot verify it drops and says so as a rule ERROR (the brief then needs review and the copy may not state any offer).

How the fresh check works: read_site(domain) fetches the brand's home page, takes the visible text and lists every offer phrase it finds ("30% off sitewide", "40% off with 3+ robes", "Free pants with 2+ robes").
verify(offer, site) accepts an offer only when ONE site phrase carries every number the offer states (percentages, dollar amounts, '3+' conditions) (so "30% off orders over $128" fails when the site shows no $128 threshold).
When the site cannot be read (network, block, nothing recognisable) nothing is verified: the offer is dropped, never assumed."""
import re
import urllib.request

OFFER_PATTERNS = (
    r"\d{1,2}\s*%\s*off\b[^.!?<>\n]{0,70}",
    r"\bbuy\s+\d+\s*,?\s*get\b[^.!?<>\n]{0,50}",
    r"\bfree\s+[a-z][a-z \-]{1,30}?\s+with\s+\d+\+?[^.!?<>\n]{0,30}",
    r"(?<![\w$])\$\d+(?:\.\d\d)?\s+off\b[^.!?<>\n]{0,50}",
    r"\bfree\s+(?:shipping|delivery)\b[^.!?<>\n]{0,40}",
)
_OFFER_RE = re.compile("|".join(f"(?:{p})" for p in OFFER_PATTERNS), re.I)


def _plain(html):
    """Visible text, one line per block element (div, p, li, br, headings ...): two offers in two blocks never run together into one phrase, and an inline tag (b, strong, span, a) does not split a phrase."""
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", str(html or ""))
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


def verify(offer, site):
    """(ok, site_phrase, reason). Every percentage and dollar amount of the offer must sit in ONE site phrase."""
    offer = " ".join(str(offer or "").split())
    if not offer:
        return True, "", ""
    if site.get("error") and not site.get("offers"):
        return False, "", f"the brand's site could not be checked right now ({site['error']})"
    needed = _numbers(offer, r"(\d+(?:\.\d\d)?)")                                           # every number the offer states (percent, dollars, '2+' conditions) must sit in ONE site phrase
    for phrase in site.get("offers") or []:
        if needed and needed <= _numbers(phrase, r"(\d+(?:\.\d\d)?)"):
            return True, phrase, ""
    if not needed:
        return False, "", f"the offer '{offer}' states no number, so it cannot be matched to anything on the site"
    shown = "; ".join(site.get("offers") or []) or "none"
    return False, "", f"the site's offers today are: {shown}. None of them carries every number in '{offer}' (a threshold such as 'over $128' must be on the site to be stated)"


def check(domain, offer, http=None, now=""):
    """{'offer': what may be printed ('' when not verified), 'verified': bool, 'site_phrase', 'reason', 'checked_at', 'site_offers'}."""
    offer = " ".join(str(offer or "").split())
    if not offer:
        return {"offer": "", "verified": True, "site_phrase": "", "reason": "", "checked_at": now, "site_offers": []}
    site = read_site(domain, http, now)
    ok, phrase, reason = verify(offer, site)
    return {"offer": offer if ok else "", "verified": ok, "site_phrase": phrase, "reason": reason, "checked_at": now, "site_offers": site.get("offers", [])}
