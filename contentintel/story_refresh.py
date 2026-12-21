"""The story-bank refresh: public-source research that keeps the claims ledger current WITHOUT ever deleting or rewriting anything.

The rules (the owner's, and enforced by the code, not by good intentions):
  * Old facts are protected. The registry is append-only: this module can only ADD events. A verified claim is never touched, and the owner's Decision and Notes columns are never written by it.
  * A new fact enters ONLY as an UNVERIFIED claim, with its source address, the date it was read and the exact sentence it rests on. Nothing is auto-verified and nothing becomes canon.
  * If new research disagrees with a claim already in the ledger, BOTH stay: the new one is added as CONFLICTED and linked to the old one, for the owner to decide. The tool never resolves it.
  * Every fact is checked before it goes in: it needs a source address, an exact quotation that really is in the page the tool fetched (checked by the code, not by a model), and a reviewer that
    reads only the fact and the quotation must confirm it. A fact without a source, with a quotation not found in the page, or that the reviewer cannot confirm does not go in (it is counted and named).
The watchlist for the first refresh is the brand's own Gaps (its claims seed). Searching uses the tool's Serper search; the extraction and the review go through the tool's routed AI client.
"""
import json
import re
from pathlib import Path
import time
from . import canon as C

BASE_QUERIES = ("{name} award", "{name} featured in", "{name} press coverage", "{name} funding", "{name} revenue sales", "{name} reviews customers", "{name} founder interview")
SKIP_HOSTS = ("facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "youtube.com", "pinterest.com", "reddit.com", "linkedin.com", "threads.net", "bsky.app", "snapchat.com", "discord.com",
              "whatsapp.com", "t.me", "tumblr.com", "mastodon.social")      # social pages are read by the collectors, not as story-bank sources
EXTRACT_SYSTEM = ("You extract checkable facts about ONE brand from the text of a web page. Reply with JSON only: "
                  '{"facts": [{"fact": "<one plain sentence>", "quote": "<the EXACT sentence copied from the page that supports it>", "category": "award|press|ranking|figure|customer|origin|health|other"}]}. '
                  "Only facts about the named brand. Never invent, round, merge or paraphrase a number. If the page says nothing checkable about the brand, reply {\"facts\": []}.")
RELATION_SYSTEM = ('Pairs of statements about the same brand. For EACH pair reply with JSON only: {"relations": [{"i": 0, "relation": "same|contradicts|unrelated"}, ...]} with one entry per pair, i being the pair number. same = they state the '
                   "same fact (wording or rounding may differ). contradicts = they cannot both be true (for example two different values for the same thing: a year, a price, a count, a ranking). unrelated = they are about different "
                   "things, even if both contain numbers. When in doubt, answer unrelated.")
PAIRS_PER_CALL = 20
REVIEW_SYSTEM = ('You are a strict reviewer. For each item you get a fact about a brand and the exact quotation it rests on. Reply with JSON only: {"verdicts": [{"i": <number>, "supported": true|false, "about_brand": true|false}]}. '
                 "supported is true only if the quotation, read on its own, clearly states the fact (same numbers, same names). about_brand is true only if the quotation is about the named brand, not about another company.")


def _norm(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9$%#.' ]+", " ", (text or "").lower())).strip()


def page_text(html, limit=30000):
    """The readable text of a page (scripts and styles dropped, tags removed), cut at `limit` characters."""
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def quote_in_page(quote, text):
    """True only when the quotation really is in the page text (compared without case, punctuation spacing or line breaks). A quotation shorter than 25 characters is not accepted: it proves nothing."""
    q = _norm(quote)
    return len(q) >= 25 and q in _norm(text)


def watch_queries(name, seed_titles, limit):
    """The searches of one refresh: the standing questions about the brand, then one per Gap on its watchlist, at most `limit`."""
    out = [q.format(name=name) for q in BASE_QUERIES]
    for title in seed_titles:
        key = C.claim_key(title)
        if key and len(key.split()) <= 8:
            out.append(f"{name} {key}")
    seen, unique = set(), []
    for q in out:
        if q.lower() not in seen:
            seen.add(q.lower())
            unique.append(q)
    return unique[:limit]


def _numbers(text):
    return set(re.findall(r"\$\s?\d[\d,.]*\s?[kmb]?|\d[\d,.]*\s?(?:%|million|billion|k\b)|\b\d{4,}\b", (text or "").lower()))


def _content_words(text, name, gate):
    brand = set(C._words(name))
    return {w for w in C._words(text) if w not in brand and w not in set(gate["generic_words"]) and len(w) >= 3}


def related(reg, name, fact, category=""):
    """The claims in the ledger that are about the same THING as the fact: they share at least two content words with it (the brand's own name and common words do not count), or a distinctive word of the
    claim's name. At most three, the closest first."""
    gate = reg.gate_settings
    mine = _content_words(fact, name, gate)
    scored = []
    for claim in reg.state()["claims"].values():
        theirs = _content_words(claim["text"] + " " + (claim.get("reason") or ""), name, gate)
        shared = mine & theirs
        anchors = mine & {w for w in C._anchors(claim, gate) if w not in set(C._words(name))}
        if len(shared) >= 2 or anchors:
            scored.append((len(shared) + 2 * len(anchors), claim))
    scored.sort(key=lambda x: -x[0])
    chosen = [c for _score, c in scored[:3]]
    if len(chosen) < 3 and _numbers(fact):                                             # a figure may be about the same thing in other words (sold / sales): the same kind of claim with numbers goes to the reviewer too
        for claim in reg.state()["claims"].values():
            if len(chosen) >= 3:
                break
            if claim not in chosen and claim["category"] == category and _numbers(claim["text"] + " " + (claim.get("reason") or "")):
                chosen.append(claim)
    return chosen


def redact(text):
    """An error text with anything that looks like a key or token removed (even a short one) and any `sk-...` style secret."""
    text = re.sub(r"(?i)(bearer\s+|key[=: ]+|token[=: ]+|secret[=: ]+|password[=: ]+)[^\s,;\"')]{3,}", r"\1[hidden]", str(text))
    return re.sub(r"\b(sk|pk|rk|xox[a-z]|ghp|gho|AKIA)[-_A-Za-z0-9]{8,}", "[hidden]", text)


def _why(exc):
    """The kind of error and its message, short, with any key or token removed."""
    return f"{type(exc).__name__}: {redact(exc)[:240]}"


def for_job(claude, job):
    """The client for one job's ranked lane when the client is the routed one; any other client (plain Claude, a test's) is returned as it is."""
    return claude.for_job(job) if callable(getattr(claude, "for_job", None)) else claude


def classify_pairs(claude, name, pairs, *, report=None, fallback="unrelated", max_calls=None):
    """One relation per pair ((existing text, new text)), asked in batches of PAIRS_PER_CALL pairs per model call: 'same', 'contradicts' or 'unrelated'. A call that fails or is not allowed by the call limit, and a pair the
    answer leaves out, get `fallback` (the refresh: unrelated, so no false conflict; the re-check: contradicts, so the owner still decides)."""
    out = [fallback] * len(pairs)
    claude = for_job(claude, "conflict_check")
    for start in range(0, len(pairs), PAIRS_PER_CALL):
        if report is not None and max_calls and report["calls"] >= max_calls:
            report["notes"].append(f"the call limit of {max_calls} was reached: {len(pairs) - start} pair(s) were not compared (treated as {fallback})")
            report["compare_failed"] = report.get("compare_failed", 0) + 1
            break
        chunk = pairs[start:start + PAIRS_PER_CALL]
        body = "\n".join(f"PAIR {i}:\n  A (already in the ledger): {a}\n  B (new): {b}" for i, (a, b) in enumerate(chunk))
        try:
            if report is not None:
                report["calls"] += 1
            answer = (claude.json_task(RELATION_SYSTEM, f"Brand: {name}\n{body}", 100 + 40 * len(chunk)) or {}).get("relations") or []
        except Exception as exc:                                                       # noqa: BLE001 - no answer: the fallback, and it is named
            if report is not None:
                report["errors"] += 1
                report["compare_failed"] = report.get("compare_failed", 0) + 1
                report["notes"].append(f"{len(chunk)} pair(s) could not be compared ({_why(exc)}): treated as {fallback}")
            continue
        got = set()
        for item in answer if isinstance(answer, list) else []:
            i = item.get("i") if isinstance(item, dict) else None
            if isinstance(i, int) and 0 <= i < len(chunk) and item.get("relation") in ("same", "contradicts", "unrelated"):
                out[start + i] = item["relation"]
                got.add(i)
        if report is not None and len(got) < len(chunk):                                  # FOLLOW-UP 72 item 12: an INCOMPLETE answer (pairs left out, or a malformed one) is not a finished comparison: the left-out pairs fell back to 'unrelated', which could hide a real conflict, so the caller must retry the page instead of marking it read
            report["compare_failed"] = report.get("compare_failed", 0) + 1
            report["notes"].append(f"the conflict check answered {len(got)} of {len(chunk)} pair(s): the others were NOT compared (treated as {fallback}); the page is retried")
    return out


def _duplicate_of(reg, name, fact, category):
    """The id of a claim that says the same thing in almost the same words with the same numbers (no model needed), or None."""
    words, mine = C._words(fact), _numbers(fact)
    for claim in related(reg, name, fact, category):
        if C._share(words, claim) >= 0.8 and (not mine or mine <= _numbers(claim["text"] + " " + (claim.get("reason") or ""))):
            return claim["id"]
    return None


def compare_many(reg, facts, *, name="", claude=None, report=None, max_calls=None):
    """For each (fact, category): ('duplicate'|'conflict'|'new', [existing claim ids]). A duplicate is decided without any model. A conflict needs the claims to be about the same thing AND a reviewer to say the two
    statements cannot both be true: two facts that both contain numbers are NOT a conflict. All the pairs of all the facts go to the reviewer together (PAIRS_PER_CALL pairs per call). Without a reviewer nothing is
    called a conflict, so the owner is never asked to decide something that is not one."""
    results, pairs = [None] * len(facts), []
    for i, (fact, category) in enumerate(facts):
        dup = _duplicate_of(reg, name, fact, category)
        if dup:
            results[i] = ("duplicate", [dup])
            continue
        pairs.extend((i, claim) for claim in related(reg, name, fact, category))
    relations = {}
    if pairs and claude is not None:
        answers = classify_pairs(claude, name, [(c["text"] + " " + (c.get("reason") or ""), facts[i][0]) for i, c in pairs], report=report, fallback="unrelated", max_calls=max_calls)
        for (i, claim), relation in zip(pairs, answers):
            relations.setdefault(i, []).append((claim["id"], relation))
    for i in range(len(facts)):
        if results[i] is not None:
            continue
        items = relations.get(i, [])
        same = next((cid for cid, relation in items if relation == "same"), None)
        if same:
            results[i] = ("duplicate", [same])
            continue
        ids = [cid for cid, relation in items if relation == "contradicts"]
        results[i] = ("conflict", ids) if ids else ("new", [])
    return results


def compare(reg, fact, category, *, name="", claude=None, report=None):
    return compare_many(reg, [(fact, category)], name=name, claude=claude, report=report)[0]


def _retry_path(reg):
    path = getattr(reg, "path", None)                                                             # a registry without a file (a test double) keeps no retry list
    return Path(path).parent / "refresh_retry.json" if path else None


def _retry_load(reg):
    """FOLLOW-UP 70 item 12: {url: {reason, attempts, last}}: the pages whose extraction or review failed for a TRANSIENT reason; they are NOT marked as read and are tried again first on the next refresh."""
    try:
        got = json.loads(_retry_path(reg).read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError, TypeError):
        return {}
    if not isinstance(got, dict):
        return {}
    clean = {}
    for url, e in got.items():                                                                   # FOLLOW-UP 71 item 12: a malformed entry (not a record, no reason, a text for the attempts) is repaired or dropped, never allowed to crash the refresh
        if not isinstance(url, str) or not url.startswith("http"):
            continue
        e = e if isinstance(e, dict) else {}
        try:
            n = max(0, int(e.get("attempts", 0)))
        except (TypeError, ValueError):
            n = 0
        clean[url] = {"reason": str(e.get("reason") or "an earlier transient failure")[:160], "attempts": n, "last": str(e.get("last") or "")}
    return clean


def _note_retry(reg, retry, url, reason, now, report):
    entry = retry.get(url) or {"attempts": 0}
    retry[url] = {"reason": str(reason)[:160], "attempts": int(entry.get("attempts", 0)) + 1, "last": now}
    _retry_save(reg, retry, report)
    report["retry_failed"] = report.get("retry_failed", 0) + 1


def _retry_save(reg, data, report=None):
    """True when the list is on disk (or the registry keeps none). FOLLOW-UP 73 item 12: a failed write is SAID (in the report and on the log): the pages on the list would otherwise be read again next run without anyone knowing why."""
    try:
        path = _retry_path(reg)
        if path is None:
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")                                                 # FOLLOW-UP 72 item 12: written whole to a temporary file and moved into place, so a cut run leaves the old list or the new one, never half of it
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError as exc:                                                                       # the retry list is a help: a failed write never stops the refresh, but it is never silent either
        if report is not None:
            report["retry_save_failed"] = report.get("retry_save_failed", 0) + 1
            if report["retry_save_failed"] == 1:
                report.setdefault("notes", []).append(f"the retry list could not be saved ({type(exc).__name__}): the pages on it are NOT remembered, so they may be read again at the next refresh")
                print(f"story refresh: !! the retry list could not be saved ({type(exc).__name__}); the failed pages are not remembered")
        return False


RETRY_MAX_ATTEMPTS = 4                                                                           # FOLLOW-UP 72 item 12: a page that failed this many times is given up (marked read, said) instead of being asked for again for ever
RETRY_BACKOFF_HOURS = (0, 6, 24, 72)                                                             # waiting before attempt 2, 3, 4 (after the 1st, 2nd, 3rd failure)
RETRY_EXPIRY_DAYS = 30                                                                           # an entry untouched for this long is dropped (the page can be found again by a search)


def _ts(text):
    import datetime as _dt
    try:
        return _dt.datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return None


def retry_due(retry, now):
    """(due urls, waiting [(url, hours left)], expired urls, exhausted urls) from the retry list at `now`: the backoff, the attempt cap and the expiry are decided HERE, in one place."""
    due, waiting, expired, exhausted = [], [], [], []
    t_now = _ts(now)
    for url in sorted(retry):
        e = retry[url]
        last = _ts(e.get("last"))
        n = int(e.get("attempts", 0))
        if t_now is not None and last is not None and (t_now - last).days >= RETRY_EXPIRY_DAYS and n >= 2:          # FOLLOW-UP 73 item 12: an entry that has failed ONCE and never been tried again is not expired (no refresh has had the chance to retry it); only one retried and still failing, then idle, is dropped
            expired.append(url)
        elif n >= RETRY_MAX_ATTEMPTS:
            exhausted.append(url)
        elif t_now is not None and last is not None and n >= 1:
            wait = RETRY_BACKOFF_HOURS[min(n, len(RETRY_BACKOFF_HOURS)) - 1]
            left = wait - (t_now - last).total_seconds() / 3600
            (waiting if left > 0 else due).append((url, left) if left > 0 else url)
        else:
            due.append(url)
    return due, waiting, expired, exhausted


def _short(text, limit):
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."


def run(reg, name, seed_titles, *, search, get, claude, now, max_queries=12, max_pages=12, max_new=20, max_calls=None, today=None, max_seconds=420, clock=time.monotonic):
    """One refresh for one brand. Returns a report dict. `search(query)` -> [{url,title}], `get(url)` -> page html or None, `claude.json_task(system, user)` -> dict.
    Everything it writes is appended to the registry; nothing is ever removed or changed. `errors` counts every search, fetch, extraction, review or comparison that failed, so a refresh in which nothing
    worked can be told from one that found nothing."""
    today = today or now[:10]
    seen = reg.refresh_seen()
    report = {"queries": 0, "pages": 0, "pages_ok": 0, "facts_seen": 0, "added": 0, "conflicts": 0, "duplicates": 0, "rejected": [], "calls": 0, "errors": 0, "notes": []}
    out_of_calls = False
    print(f"story refresh: checkpoint: {len(seen)} page(s) from earlier refreshes are already read and are skipped; every page is marked read the moment it is handled, so a cut or cancelled run resumes here", flush=True)      # FOLLOW-UP 60 item 11
    candidates, urls_this_run = [], set()
    started = clock()
    over = lambda: bool(max_seconds) and clock() - started >= max_seconds            # noqa: E731  FOLLOW-UP 51 (Brief #49: this step ran 10 minutes with NO line printed and was cut): a time budget checked before every search and page, and a progress line for each, so the log says where the time went
    timed_out = False
    for query in watch_queries(name, seed_titles, max_queries):
        if over():
            timed_out = True
            break
        print(f"story refresh: search {report['queries'] + 1}: {query[:70]} ({clock() - started:.0f}s in)", flush=True)
        report["queries"] += 1
        try:
            results = search(query) or []
        except Exception as exc:                                                       # noqa: BLE001 - one failed search never stops the refresh
            report["errors"] += 1
            report["notes"].append(f"search '{query}' failed ({type(exc).__name__})")
            continue
        for r in results[:8]:
            url = (r.get("url") or "").strip()
            host = re.sub(r"^https?://(www\.)?", "", url.lower()).split("/")[0]
            if not url.startswith("http") or url in seen or url in urls_this_run or any(host == h or host.endswith("." + h) for h in SKIP_HOSTS):
                continue
            urls_this_run.add(url)
            candidates.append((url, r.get("title") or ""))
    retry = _retry_load(reg)
    _fixed = False
    for _u, _e in retry.items():
        if _ts(_e.get("last")) is None and int(_e.get("attempts", 0)) >= 1:                      # FOLLOW-UP 73 item 12: an entry whose time cannot be read used to be 'due now' for ever (no backoff at all); its backoff starts now
            _e["last"] = now
            _fixed = True
    if _fixed:
        _retry_save(reg, retry, report)
    _due, _waiting, _expired, _exhausted = retry_due({u: e for u, e in retry.items() if u not in seen}, now)
    for _u in _expired:                                                                          # FOLLOW-UP 72 item 12: expiry: dropped from the list (a search may find the page again)
        retry.pop(_u, None)
    seen = set(seen)
    for _u in _exhausted:                                                                        # the cap: given up, marked read so it is not asked for again, and said
        retry.pop(_u, None)
        reg.record_sources([_u], now)
        seen.add(_u)                                                                            # FOLLOW-UP 74 item 12: and the search results already gathered this run drop it too (they were filtered before it was given up)
        report["notes"].append(f"{_u}: given up after {RETRY_MAX_ATTEMPTS} failed attempts: marked read (it is not asked for again)")
    if _expired or _exhausted:
        _retry_save(reg, retry, report)
        print(f"story refresh: retry list: {len(_expired)} entr(y/ies) expired after {RETRY_EXPIRY_DAYS} days, {len(_exhausted)} page(s) given up after {RETRY_MAX_ATTEMPTS} failed attempts")
    if _waiting:
        print("story refresh: retry list: " + str(len(_waiting)) + " page(s) are waiting out their backoff: " + "; ".join(f"{u[:50]} ({h:.0f} h left)" for u, h in _waiting[:5]))
    due = [(u, "") for u in _due]
    candidates = due + [c for c in candidates if c[0] not in retry and c[0] not in seen]          # FOLLOW-UP 74 item 12: ALWAYS: a page waiting out its backoff is not asked for again by a search that found it (this used to apply only when some other page was due), and a page given up is never asked for again
    if due:                                                            # the pages that failed for a transient reason last time go first
        print(f"story refresh: retry list: {len(due)} page(s) failed last time for a transient reason (extraction or reviewer) and are tried again first: " + "; ".join(f"{u[:60]} ({retry[u]['reason'][:50]}, attempt {retry[u]['attempts'] + 1})" for u, _t in due[:4]), flush=True)
    report["retry_tried"], report["retry_done"], report["retry_failed"] = 0, 0, 0                      # retry_tried counts the pages that were really ATTEMPTED (a cap or the time budget can stop the loop before a due page is reached)
    due_urls = {u for u, _t in due}
    capped = False
    for url, title in candidates[:max_pages]:
        if over():
            timed_out = True
            break
        print(f"story refresh: page {report['pages'] + 1}: {url[:90]} ({clock() - started:.0f}s in)", flush=True)
        if capped:
            break                                                                                   # no more pages are fetched, extracted or reviewed: no more AI calls are spent
        if max_calls and report["calls"] + 2 > max_calls:                                           # a page needs at least an extraction and a review
            out_of_calls = True
            break
        if url in due_urls:
            report["retry_tried"] += 1
        try:
            html = get(url)
        except Exception as exc:                                                       # noqa: BLE001
            report["errors"] += 1
            report["notes"].append(f"{url}: could not be fetched ({type(exc).__name__}); NOT marked as read: it is on the retry list for the next refresh")
            _note_retry(reg, retry, url, f"the page could not be fetched ({type(exc).__name__})", now, report)          # FOLLOW-UP 71 item 12: a fetch failure is a transient failure too
            continue
        report["pages"] += 1
        record = True
        try:
            if not str(html or "").strip():                                              # FOLLOW-UP 72 item 12: an EMPTY answer is a failed fetch (a timeout, a blocked page), not a page with nothing to say: it is retried, never marked read
                report["errors"] += 1
                report["notes"].append(f"{url}: the fetch returned nothing; NOT marked as read: it is on the retry list for the next refresh")
                record = False
                _note_retry(reg, retry, url, "the fetch returned an empty page", now, report)
                continue
            text = page_text(html)
            if len(text) < 200:                                                          # FOLLOW-UP 73 item 12: a page with almost no text (a script shell, a block page, a cookie wall) is a failed read, not a page that says nothing about the brand: retried, never marked read
                report["errors"] += 1
                report["notes"].append(f"{url}: the page had almost no text ({len(text)} characters), which is a failed read and not a page about nothing; NOT marked as read: it is on the retry list for the next refresh")
                record = False
                _note_retry(reg, retry, url, f"the page had almost no text ({len(text)} characters)", now, report)
                continue
            if _norm(name) not in _norm(text):
                report["rejected"].append(f"{url}: the page does not mention {name}")
                report["pages_ok"] += 1
                continue
            try:
                report["calls"] += 1
                facts = (for_job(claude, "story_extract").json_task(EXTRACT_SYSTEM, f"Brand: {name}\nPage address: {url}\nPage text:\n{text}", 1500) or {}).get("facts") or []
            except Exception as exc:                                                   # noqa: BLE001 - an AI failure is named, never fatal
                report["errors"] += 1
                report["notes"].append(f"{url}: the extraction failed ({_why(exc)}); NOT marked as read: it is on the retry list for the next refresh")
                record = False
                _note_retry(reg, retry, url, f"the extraction failed ({_why(exc)})", now, report)
                continue
            checked = []
            for f in facts[:10] if isinstance(facts, list) else []:
                report["facts_seen"] += 1
                fact, quote = str((f or {}).get("fact") or "").strip(), str((f or {}).get("quote") or "").strip()
                cat = (f or {}).get("category") if (f or {}).get("category") in C.CATEGORIES else "other"
                if not fact or not quote:
                    report["rejected"].append(f"{url}: a fact without a quotation was dropped")
                elif not quote_in_page(quote, text):
                    report["rejected"].append(f"{url}: the quotation is not in the page, so \"{fact[:60]}\" was dropped")
                elif _norm(name) not in _norm(quote) and _norm(name) not in _norm(fact):
                    report["rejected"].append(f"{url}: neither the fact nor its quotation names {name}: \"{fact[:60]}\" was dropped")
                else:
                    checked.append((fact, quote, cat))
            if not checked:
                report["pages_ok"] += 1
                continue
            try:
                report["calls"] += 1
                items = "\n".join(f"{i}. FACT: {fact}\n   QUOTATION: {quote}" for i, (fact, quote, _c) in enumerate(checked))
                verdicts = (for_job(claude, "story_review").json_task(REVIEW_SYSTEM, f"Brand: {name}\nSource: {url}\n{items}", 800) or {}).get("verdicts") or []
            except Exception as exc:                                                   # noqa: BLE001 - no reviewer, no entry
                report["errors"] += 1
                report["notes"].append(f"{url}: the reviewer could not be asked ({_why(exc)}), so nothing from this page was added; NOT marked as read: it is on the retry list for the next refresh")
                record = False
                _note_retry(reg, retry, url, f"the reviewer could not be asked ({_why(exc)})", now, report)
                continue
            report["pages_ok"] += 1
            ok = {v.get("i") for v in verdicts if isinstance(v, dict) and v.get("supported") is True and v.get("about_brand") is True}
            confirmed = [(fact, quote, cat) for i, (fact, quote, cat) in enumerate(checked) if i in ok]
            for i, (fact, quote, cat) in enumerate(checked):
                if i not in ok:
                    report["rejected"].append(f"{url}: the reviewer did not confirm \"{fact[:60]}\"")
            _cf = report.get("compare_failed", 0)
            verdicts_for = compare_many(reg, [(fact, cat) for fact, _q, cat in confirmed], name=name, claude=claude, report=report, max_calls=max_calls)          # every pair of the page goes to the reviewer together
            if report.get("compare_failed", 0) > _cf:                                  # FOLLOW-UP 71 item 12: the conflict check did not finish for this page (the reviewer failed or the call limit stopped it): nothing is added from it as "unrelated", and it is NOT marked as read
                report["notes"].append(f"{url}: the conflict check could not be finished, so nothing from this page was added; NOT marked as read: it is on the retry list for the next refresh")
                record = False
                _note_retry(reg, retry, url, "the conflict check could not be finished", now, report)
                continue
            for (fact, quote, cat), (kind, existing) in zip(confirmed, verdicts_for):
                if report["added"] + report["conflicts"] >= max_new:
                    capped, record = True, False                                         # this page was not finished: it is NOT marked as read, so the next refresh takes it again
                    break
                if kind != "duplicate" and _duplicate_of(reg, name, fact, cat):          # the same fact twice on one page
                    kind = "duplicate"
                reason = f"read {today}: \"{_short(quote, 1000)}\""
                if kind == "duplicate":
                    report["duplicates"] += 1
                elif kind == "conflict":
                    reg.add_conflict(_short(fact, 400), cat, url, reason + " (cannot both be true with " + ", ".join(existing) + ")", existing, now)
                    report["conflicts"] += 1
                else:
                    reg.add_claim(_short(fact, 400), cat, "unverified", url, reason, C.TOOL, now)
                    report["added"] += 1
        except BaseException:
            record = False                                                             # a page that crashed the run half-way is NOT marked as read; the pages handled before it are
            raise
        finally:
            if record:
                if url in retry:                                                                     # a retried page that was handled this time leaves the retry list
                    retry.pop(url, None)
                    _retry_save(reg, retry, report)
                    report["retry_done"] = report.get("retry_done", 0) + 1
                reg.record_sources([url], now)                                             # recorded as soon as the page was handled: an exception later cannot make the next refresh read it again
    if timed_out:
        report["notes"].append(f"the time budget of {max_seconds} s for one refresh was reached ({clock() - started:.0f} s used): the searches and pages not yet read are left for the next refresh (the step itself is cut at 10 minutes)")
    if out_of_calls:
        report["notes"].append(f"the limit of {max_calls} model calls for one refresh was reached: the pages not yet read are left for the next refresh")
    if capped:
        report["notes"].append(f"the limit of {max_new} new entries for one refresh was reached: the rest (the facts not yet added and the pages not yet read) is left for the next refresh, and no more AI calls were spent")
    return report

