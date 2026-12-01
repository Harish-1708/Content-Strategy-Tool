"""A brand's OWN TikTok, Instagram and YouTube accounts, found and CONFIRMED at run time when the brand's pages name none: nothing is hardcoded.

The same way the tool finds the brand's main official Facebook page (main_page.py): Serper searches for the brand on each platform, the accounts that come back are candidates (a post, a hashtag or an explore page is not an account), and a pool provider
(the job's own ranked lane account_verify_json, Claude last) is asked, for each candidate, whether it is the brand's real official account. A confirmed account is used only if it also passes a plain check the model cannot talk its way past:
its handle shares a word of four or more letters with the brand's name or website, or the search result itself names the brand's website. A candidate that is not confirmed, or does not pass that check, is REJECTED with its reason, and the run says what
it found and why it was rejected. Confirmed accounts are remembered for 30 days so the search is not repeated every run."""
import re

from . import footage_fetch as FF

SEARCHES = {"tiktok": ('"{name}" official TikTok', 'site:tiktok.com "{name}"'), "instagram": ('"{name}" official Instagram', 'site:instagram.com "{name}"'),
            "youtube": ('"{name}" official YouTube channel', 'site:youtube.com "{name}"')}
MAX_CANDIDATES_PER_PLATFORM = 4
CACHE_DAYS = 30

VERIFY_SYSTEM = (
    "You confirm which social media accounts are the OFFICIAL accounts of a brand. You are given the brand's name, its website and candidate accounts found by a web search (platform, profile address, the search result's title and snippet). "
    "A candidate is official ONLY if its title or snippet clearly shows it is this brand's own account: it names the brand or its website or its products. A fan page, a reseller, a news or review page, an account for a DIFFERENT brand with a similar name, or a "
    "regional account when the brand's main one is among the candidates is NOT official. If you cannot tell from what you are given, say it is not official: do not guess. "
    "Answer with JSON only: {\"verdicts\": [{\"url\": the exact profile address of a candidate, \"official\": true or false, \"reason\": one short sentence}]} with one verdict per candidate.")


def words_of(text):
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if len(w) >= 4}


def terms_of(brand):
    """The words that name the brand: its name, its slug and the first label of its website."""
    domain = str(getattr(brand, "domain", "") or "").lower().replace("www.", "")
    return words_of(f"{getattr(brand, 'name', '')} {getattr(brand, 'slug', '')} {domain.split('.')[0]}") | {re.sub(r"[^a-z0-9]", "", str(getattr(brand, "name", "")).lower())} - {""}


def plausible(brand, candidate):
    """(ok, why not): the plain check after the model's yes. The handle must share a word of four or more letters with the brand's name or website (a handle may be longer than the word, as in swoveralls_ or DEFISnacks), or the search result must
    name the brand's website."""
    terms = terms_of(brand)
    handle = re.sub(r"[^a-z0-9]", "", candidate["name"].lower().lstrip("@"))
    domain = str(getattr(brand, "domain", "") or "").lower().replace("www.", "")
    if any(t in handle or (len(handle) >= 6 and t.startswith(handle)) for t in terms if len(t) >= 4):
        return True, ""
    if domain and domain in f"{candidate.get('title', '')} {candidate.get('snippet', '')}".lower():
        return True, ""
    return False, f"its handle ({candidate['name']}) shares nothing with the brand's name or website and the result never names {domain or 'the website'}"


def candidates_from(results, platform):
    """The accounts of `platform` among search results, once each, with the title and snippet they came with."""
    seen, out = set(), []
    for r in results or []:
        url = str(r.get("url") or r.get("link") or "")
        for acc in FF.discover_accounts(url):
            key = (acc["platform"], acc["name"].lower())
            if acc["platform"] != platform or key in seen:
                continue
            seen.add(key)
            out.append({**acc, "title": str(r.get("title") or "")[:140], "snippet": str(r.get("snippet") or "")[:240]})
    return out[:MAX_CANDIDATES_PER_PLATFORM]


def parse(raw, candidates):
    """{profile address: (official, reason)} from the reviewer's answer; anything it did not answer for a candidate is 'not confirmed'."""
    known = {c["url"].lower().rstrip("/"): c["url"] for c in candidates}
    out = {}
    verdicts = raw.get("verdicts") if isinstance(raw, dict) else None
    for v in verdicts if isinstance(verdicts, list) else []:
        if not isinstance(v, dict):
            continue
        url = known.get(str(v.get("url") or "").strip().lower().rstrip("/").replace("http://", "https://"))
        if url and url not in out:
            out[url] = (v.get("official") is True, " ".join(str(v.get("reason") or "").split())[:200])
    return out


def find_accounts(brand, search, review, platforms=("tiktok", "instagram", "youtube")):
    """Search, then confirm. `search(query)` -> results [{url, title, snippet}]; `review(brand, candidates)` -> the reviewer's JSON answer. Returns {'accounts': [...confirmed], 'rejected': [{platform, name, url, why}], 'searches': n, 'errors': [...]}."""
    accounts, rejected, errors, searches = [], [], [], 0
    for platform in platforms:
        pool = []
        for template in SEARCHES[platform]:
            searches += 1
            try:
                pool += candidates_from(search(template.format(name=brand.name)), platform)
            except Exception as exc:                                                           # noqa: BLE001 - a search that fails is reported, never raised
                errors.append(f"{platform} search: {exc.__class__.__name__}: {str(exc)[:100]}")
        seen, cands = set(), []
        for c in pool:
            if c["url"] not in seen:
                seen.add(c["url"])
                cands.append(c)
        cands = cands[:MAX_CANDIDATES_PER_PLATFORM]
        if not cands:
            continue
        try:
            verdicts = parse(review(brand, cands), cands)
        except Exception as exc:                                                               # noqa: BLE001
            errors.append(f"{platform} confirmation: {exc.__class__.__name__}: {str(exc)[:100]}")
            verdicts = {}
        confirmed = []
        for c in cands:
            official, why = verdicts.get(c["url"], (False, "the reviewer gave no verdict for it"))
            ok, plain = plausible(brand, c) if official else (False, "")
            if official and ok:
                confirmed.append({**c, "reason": why})
            else:
                rejected.append({"platform": platform, "name": c["name"], "url": c["url"], "why": (plain or why or "the reviewer did not confirm it as the brand's own account")})
        accounts += confirmed[:1]                                                              # one account per platform: the first confirmed result, which is the one the search ranked highest
        rejected += [{"platform": platform, "name": c["name"], "url": c["url"], "why": "another account on this platform was confirmed first"} for c in confirmed[1:]]
    return {"accounts": accounts, "rejected": rejected, "searches": searches, "errors": errors}


def make_review(claude):
    """review(brand, candidates) through a Claude-like client with json_task (the routed client: the pool's ranked lane for this job first)."""
    def review(brand, candidates):
        listing = "\n".join(f"- {c['platform']} | {c['url']} | title: {c['title']} | snippet: {c['snippet']}" for c in candidates)
        return claude.json_task(VERIFY_SYSTEM, f"Brand: {brand.name}\nWebsite: {getattr(brand, 'domain', '')}\nCandidates:\n{listing}", max_tokens=700)
    return review


def describe(result):
    """The run's account of what the search found: the confirmed accounts with the reviewer's reason, and each rejected candidate with why."""
    lines = []
    for a in result["accounts"]:
        lines.append(f"confirmed as the brand's own {a['platform']} account: {a['url']} ({a.get('reason') or 'the reviewer confirmed it'})")
    for r in result["rejected"]:
        lines.append(f"rejected {r['platform']} {r['url']}: {r['why']}")
    for e in result["errors"]:
        lines.append(f"problem: {e}")
    return lines
