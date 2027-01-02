"""Reddit as a Collect source (Follow-up 13 item 29: the owner lifted the hold on 2026-12-02).

What it collects: public Reddit posts about what each brand sells, from searches written in the brand's
research.yaml (social.reddit.searches, social.reddit.subreddits) or, when nothing is written, from the brand's own
ad keywords. The posts are saved as collected rows with source "reddit"; the Idea Bank then scores them like any other
social post, and every idea names its source.

Routes, in order, each failing into the next with a plain note (never an exception):
1. the Apify Reddit actor with the stored Reddit session's token (REDDIT_SESSION_B64; capped by the same Apify money
   caps as everything else: 25 cents a call, at most MAX_ACTOR_CALLS a run);
2. the public Reddit archive (reddit_archive.py): no login, no proxy, no Apify money.
The residential proxy stays on hold: nothing here asks for it. After one failed actor call the actor is left alone for
the rest of the run (it failed live in Voice #49 and Acceptance #30), so a broken actor costs one call, not forty.
"""
import re
import secrets

from . import collectors as C
from . import reddit_archive as archive

SOURCE = "reddit"
ACTOR = "trudax/reddit-scraper-lite"
PER_QUERY = 10
MAX_QUERIES = 4
MAX_ACTOR_CALLS = 3                    # per BRAND (F20 M17): a single count for the whole run let the first brand use all 3, so the next two brands never asked the actor and read 0 posts (Collect #86: DeFi used the 3 calls, DudeRobe and Swoveralls got the archive alone, which timed out, and the step exited 1)
ACTOR_CEILING_USD = 0.25
# v25 (F26 2.1): trudax/reddit-scraper-lite v6 (2026-11-12) answers "Invalid input" to a search unless it gets a Reddit login cookie (the reddit_session value; the page never mentions token_v2) and refuses the token we hold. The two actors below are the actors' own
# documented drop-ins that need NO login at all (their pages say so): tried in this order, only after the token actor refused, each under the same per-call money ceiling, then the public archive as before. No cookie is sent to them.
NO_LOGIN_ACTORS = ("hyperbach/apify-reddit-api", "aolmo/reddit-lite")


def no_login_payload(query, subreddit, n):
    """The input of the no-login actors: a search INSIDE a named community (logged-out search elsewhere is refused by Reddit to servers, the pages say), or, with no community, the query as a start URL search page is not supported, so a plain `searches` run."""
    payload = {"searches": [query], "searchPosts": True, "searchComments": False, "skipComments": True, "maxItems": n, "maxPostCount": n, "sort": "top"}
    if subreddit:
        payload["searchCommunityName"] = subreddit
    return payload


def queries_for(cfg, brand_name=""):
    """[(query, subreddit)] for one brand: its social.reddit.searches (each once, across all Reddit), then each of its social.reddit.subreddits with the brand's first search or its first ad keyword, then, when nothing is written, its ad keywords. At most MAX_QUERIES, each pair once."""
    reddit = cfg.get("reddit") or {}
    searches = [s for s in reddit.get("searches", []) if s]
    subs = [re.sub(r"^/?r/", "", s) for s in reddit.get("subreddits", []) if s]
    keywords = [k for k in (cfg.get("ads") or {}).get("keywords", []) if k]
    out = [(s, "") for s in searches]
    base = (searches or keywords or [brand_name])[0] if (searches or keywords or brand_name) else ""
    out += [(base, s) for s in subs if base]
    if not out:
        out = [(k, "") for k in keywords]
    if not out and brand_name:
        out = [(brand_name, "")]                                                              # F14 item 8: a brand with no searches and no ad keywords is still searched by its own name
    seen, kept = set(), []
    for pair in out:
        if pair not in seen:
            seen.add(pair)
            kept.append(pair)
    return kept[:MAX_QUERIES]


def normalize_post(d, term=""):
    """One collected row from an actor row or an archive row, or None without an id or words."""
    if not isinstance(d, dict):
        return None
    url = str(d.get("url") or d.get("link") or d.get("permalink") or "")
    if url.startswith("/"):
        url = "https://www.reddit.com" + url
    kind = str(d.get("dataType") or d.get("record_type") or "post").strip().lower()
    if kind not in ("post", "posts", "t3", "submission", ""):                                      # v25: the no-login actors also return comment, community, user and summary ("target") rows: only posts are kept
        return None
    ident = re.sub(r"^t3_", "", str(d.get("id") or d.get("parsedId") or "").strip())
    if not ident:
        m = re.search(r"/comments/([a-z0-9]+)", url)
        ident = m.group(1) if m else ""
    title = str(d.get("title") or "").strip()
    text = str(d.get("body") or d.get("text") or d.get("selftext") or "").strip()
    if text in ("[removed]", "[deleted]"):
        text = ""
    if not ident or not (title or text):
        return None
    sub = str(d.get("subreddit") or d.get("communityName") or d.get("parsedCommunityName") or d.get("community") or "").strip()
    return C._row(SOURCE, ident, handle=re.sub(r"^r/", "", sub), title=title, text=text or title,
                  url=url if url.startswith("http") else f"https://www.reddit.com/comments/{ident}/",
                  posted_at=C._iso(d.get("createdAt") or d.get("created_utc") or d.get("createdAtISO") or d.get("created_at")),
                  likes=C._first_number(d.get("score"), d.get("upVotes")),
                  comments=C._first_number(d.get("numComments"), d.get("numberOfComments"), d.get("num_comments"), d.get("comments_total")),
                  found_via=term)


def _title_key(row):
    return re.sub(r"[^a-z0-9]+", " ", f"{row.get('handle', '')} {row.get('title', '')}".lower()).strip()


def _split_relevant(rows, query, brand_words):
    from . import voice as VOICE
    keep = [r for r in rows if VOICE.on_topic(r, query, brand_words)]
    return keep, [r for r in rows if r not in keep]


def _drop_repeats(rows, seen_titles):
    """The same post (same community and title) is kept once: PullPush returned one post four times under different ids. Returns (kept, how many were dropped)."""
    out, dropped = [], 0
    for r in rows:
        key = _title_key(r)
        if key in seen_titles:
            dropped += 1
            continue
        seen_titles.add(key)
        out.append(r)
    return out, dropped


def clean_saved(store, brand, now):
    """F15 item 3: what is ALREADY saved. Reddit rows that fail the relevance test, and repeats of a post, are taken out of data/<brand>/research/collected.jsonl and kept (with the reason) in data/<brand>/extras/reddit_dropped.json,
    so nothing is lost and nothing off-topic stays in the collected data. Returns (rows removed, a note)."""
    from . import voice as VOICE
    records = store.read_collected(brand.slug)
    mine = [r for r in records if r.get("source") == SOURCE]
    if not mine:
        return 0, ""
    words = tuple(VOICE.topic_words(getattr(brand, "name", "") or ""))
    seen, dropped, changed = set(), [], False
    for rec in records:
        if rec.get("source") != SOURCE:
            continue
        query = " ".join((rec.get("seeds") or {}).get("searches") or [])
        keep = []
        for item in rec.get("items", []):
            key = _title_key(item)
            if not VOICE.on_topic(item, query, words):
                dropped.append({"why": "off-topic", "query": query, "item": item})
            elif key in seen:
                dropped.append({"why": "repeat", "query": query, "item": item})
            else:
                seen.add(key)
                keep.append(item)
        if len(keep) != len(rec.get("items", [])):
            changed = True
            rec["items"] = keep
    if not dropped:
        return 0, ""
    store.write_extra(brand.slug, "reddit_dropped", {"at": now, "dropped": (store.read_extra(brand.slug, "reddit_dropped") or {}).get("dropped", []) + dropped})
    if changed:
        store.rewrite_collected(brand.slug, [r for r in records if r.get("items") or r.get("source") != SOURCE])
    return len(dropped), f"{brand.slug}: {len(dropped)} saved Reddit row(s) removed from the collected data (off-topic or repeated); they are kept, with the reason, in the Reddit dropped record"


def _read_with_actor(apify, token, query, subreddit, n):
    payload = {"searches": [query], "searchPosts": True, "searchComments": False, "skipComments": True,
               "maxItems": n, "maxPostCount": n, "sort": "top"}
    if subreddit:
        payload["searchCommunityName"] = subreddit
    if token:
        payload["sessionToken"] = token
    from . import route_ladder as _RLx
    _RLx.set_trigger("CHALLENGE")                                                      # FOLLOW-UP 58: public Reddit search is walled from the runner's datacenter network (403), so the logged-in-token read goes through the actor
    return apify.run(ACTOR, payload, max_items=n, max_cost_usd=ACTOR_CEILING_USD)


def _read_no_login(apify, query, subreddit, n, state=None, slug="", first_counted=True):
    """(raw rows, actor id, notes): the no-login actors in order; the first one that returns at least one post wins; the notes say what each refused. Raises the last error when every one failed.
    F27 2.6: every actor RUN counts against the brand's allowance in `state` (MAX_ACTOR_CALLS a brand), so the worst case is that many paid runs, not three per search; the community-only actor (aolmo) is asked only when a community is named
    or the first actor refused, never after the first actor simply found nothing."""
    notes, last = [], None
    for actor in NO_LOGIN_ACTORS:
        counted = first_counted and actor == NO_LOGIN_ACTORS[0]                     # the run the search was already admitted for
        if state is not None and not counted and state.get("calls_" + slug, 0) >= MAX_ACTOR_CALLS:
            notes.append(f"{actor} not asked: this brand's {MAX_ACTOR_CALLS} actor runs for this Collect are used")
            break
        if actor != NO_LOGIN_ACTORS[0] and last is None and not subreddit:
            notes.append(f"{actor} not asked: it searches only inside a named community and none is named")
            continue
        if state is not None and not counted:
            state["calls_" + slug] = state.get("calls_" + slug, 0) + 1
        try:
            from . import route_ladder as _RLx
            _RLx.set_trigger("CHALLENGE")                                                  # FOLLOW-UP 58: same wall as above: the no-login actors are the next route after the token read
            raw = apify.run(actor, no_login_payload(query, subreddit, n), max_items=n, max_cost_usd=ACTOR_CEILING_USD)
        except Exception as exc:                                                        # noqa: BLE001 - one actor's refusal is a note, then the next
            if exc.__class__.__name__ == "ProviderConfigError":                         # the month's shared cap said no: nothing was run or paid, so nothing is counted and the other actor is not tried
                if state is not None and not counted:
                    state["calls_" + slug] = state.get("calls_" + slug, 0) - 1
                raise
            last = exc
            notes.append(f"{actor} refused ({exc.__class__.__name__}: {str(exc)[:160]})")
            continue
        if any(normalize_post(d, query) for d in raw if isinstance(d, dict)):
            return raw, actor, notes
        notes.append(f"{actor} returned no usable post")
    if last is not None and all("refused" in x or "not asked" in x for x in notes):
        raise last
    return [], "", notes


def collect_brand(brand, cfg, store, now, run_id, *, apify=None, tokens=(), archive_http=None, per_query=PER_QUERY, actor_state=None, client=None):
    """(saved_new, notes) for one brand. Nothing to search for: a plain line saying what to add. `actor_state` is shared by all brands of one run, so one broken actor call stops the actor for the whole run."""
    from . import apify_gateway as _GWb
    _GWb.set_brand(getattr(brand, "slug", "") or "")                                       # FOLLOW-UP 71 item 6: the breaker is scoped by site + this brand's session
    pairs = queries_for(cfg, getattr(brand, "name", "") or brand.slug)
    from . import reddit_discovery as RD                                          # FOLLOW-UP 52: subreddit-first, topic words, tool-found subreddits, AI judge
    memory = RD.load_memory(store, brand.slug)
    reddit_cfg = cfg.get("reddit") or {}
    topics = [x for x in (list(reddit_cfg.get("searches") or []) + list((cfg.get("ads") or {}).get("keywords") or []))][:4] or [getattr(brand, "name", "") or brand.slug]
    disc_pairs, disc_line = RD.plan(cfg, memory, reddit_cfg.get("subreddits") or [], client, getattr(brand, "name", "") or brand.slug, topics)
    if disc_pairs:
        seen_pairs = set()
        pairs = [p for p in disc_pairs + pairs if not (p in seen_pairs or seen_pairs.add(p))][:MAX_QUERIES + len(disc_pairs)]          # the discovered (topic, subreddit) pairs go FIRST
    if not pairs:
        return 0, [f"{brand.slug}: no Reddit searches: add social.reddit.searches (and social.reddit.subreddits) to its research.yaml"]
    known = {i.get("item_id") for rec in store.read_collected(brand.slug) for i in rec.get("items", [])}
    notes, new, total, via_used, saved_records, read = [disc_line], 0, 0, set(), 0, 0
    seen_titles = {_title_key(i) for rec in store.read_collected(brand.slug) if rec.get("source") == SOURCE for i in rec.get("items", [])}
    state = actor_state if actor_state is not None else {}
    for query, sub in pairs:
        rows, via = [], ""
        if apify is not None and not state.get("dead") and state.get("calls_" + brand.slug, 0) < MAX_ACTOR_CALLS:
            state["calls_" + brand.slug] = state.get("calls_" + brand.slug, 0) + 1
            try:
                if state.get("token_actor_dead"):                                         # the token actor already failed this run: go straight to the lane that answered, no second wasted call
                    raise RuntimeError(f"the token actor was not asked again: earlier in this run it {state.get('token_actor_why') or 'did not answer'}")          # ANSWERS M4: the real reason, not 'refused' (Collect #141 said refused for an 'Invalid input' answer)
                raw = _read_with_actor(apify, tokens[0] if tokens else "", query, sub, per_query)
                rows = [r for r in (normalize_post(d, query) for d in raw if isinstance(d, dict)) if r]
                via = "apify"
                notes.append(f"{brand.slug}: the Reddit actor returned {len(raw)} item(s) for {query!r}{' in r/' + sub if sub else ''}, {len(rows)} usable")
            except Exception as exc:                                                    # noqa: BLE001 - a refusal or an outage is a note, then the no-login actors, then the archive
                token_ran = not state.get("token_actor_dead")                           # F27 2.6: when the token actor really ran for this search, the no-login run after it is a second paid run and is counted
                if token_ran:                                                           # ANSWERS M4: say what the token actor really answered (the trudax actor answers "Invalid input" to a search without the login cookie it asks for)
                    state["token_actor_why"] = ("rejected the request as 'Invalid input' (the actor asks for a Reddit login cookie we do not send)" if "Invalid input" in str(exc)
                                                else f"failed ({exc.__class__.__name__}: {str(exc)[:120]})")
                notes.append(f"{brand.slug}: the Reddit actor failed ({exc.__class__.__name__}: {str(exc)[:300]})")
                try:
                    raw, used, said_n = _read_no_login(apify, query, sub, per_query, state, brand.slug, first_counted=not token_ran) if not state.get("no_login_dead") else ([], "", [])
                except Exception as exc2:                                               # noqa: BLE001
                    raw, used, said_n = [], "", [f"every no-login actor failed ({exc2.__class__.__name__}: {str(exc2)[:200]})"]
                    state["no_login_dead"] = True
                notes.extend(f"{brand.slug}: {x}" for x in said_n)
                rows = [r for r in (normalize_post(d, query) for d in raw if isinstance(d, dict)) if r]
                if rows:
                    via = "apify-no-login"
                    state["lane"] = used
                    state["token_actor_dead"] = True
                    notes.append(f"{brand.slug}: the no-login actor {used} returned {len(raw)} item(s) for {query!r}{' in r/' + sub if sub else ''}, {len(rows)} usable")
                elif state.get("no_login_dead") or (any("refused" in x for x in said_n) and all("refused" in x or "not asked" in x for x in said_n)):          # ANSWERS G N19 (+ review): only actors that REFUSED stop the actors for the run; a brand using up its own actor runs ("not asked") does not
                    state["dead"] = True
                    state["dead_why"] = f"{brand.slug}'s search {query!r} found every Reddit actor refusing"
                    notes.append(f"{brand.slug}: the Reddit actors are left alone for the rest of this run and the public archive is used")
                else:                                                                   # ANSWERS G N19 (Collect #132): an actor that answered with no usable post works; one empty search no longer stops the actors for the next brands
                    if any("returned no usable post" in x for x in said_n):
                        notes.append(f"{brand.slug}: the Reddit actors answered but found no usable post for {query!r}{' in r/' + sub if sub else ''}: the public archive is tried for this search, and the actors stay on for the next search and the next brands")
                    else:                                                           # review of G: this brand's own actor runs are used up; that says nothing about the actors, so later brands are still asked
                        notes.append(f"{brand.slug}: the Reddit actors were not asked again for {query!r}{' in r/' + sub if sub else ''}: this brand's actor runs for this Collect are used; the public archive is tried for this search, and the actors stay on for the next brands")
        elif apify is not None and state.get("dead") and not state.get("said_dead_" + brand.slug):          # ANSWERS G N19: the brand is told why the actors were not asked (Collect #132 said nothing for Swoveralls)
            state["said_dead_" + brand.slug] = True
            notes.append(f"{brand.slug}: the Reddit actors were not asked for this brand: they were stopped earlier in this run ({state.get('dead_why') or 'every actor refused'}); the public archive is the only route left")
        elif apify is None and not state.get("said_no_apify"):
            state["said_no_apify"] = True
            notes.append("no APIFY_TOKEN: the Reddit actor was not used; the public archive is the only route")
        if not rows:
            found, said = archive.search(query, per_query, subreddit=sub, http=archive_http)
            rows = [r for r in (normalize_post(d, query) for d in found) if r]
            via = "archive"
            notes.append(f"{brand.slug}: {said}{' in r/' + sub if sub else ''}")
        from . import voice as VOICE
        brand_words = tuple(VOICE.topic_words(getattr(brand, "name", "") or ""))
        before = len(rows)
        read += before                                                                  # F17 N11: posts that were READ, before the relevance filter
        _before_filter = len(rows)
        rows, off_topic = _split_relevant(rows, query, brand_words)                       # F15 item 3: the same relevance test as Voice, on EVERY route (actor or archive) and in this lane
        if client is not None and rows:
            rows, judge_line = RD.judge(client, getattr(brand, "name", "") or brand.slug, topics, rows)          # FOLLOW-UP 52: the AI judge removes posts that only share a word with the topic
            notes.append(f"{brand.slug}: {judge_line}")
        RD.note_result(memory, sub, len(rows), _before_filter - len(rows), now)
        rows, repeats = _drop_repeats(rows, seen_titles)
        if off_topic or repeats:
            notes.append(f"{brand.slug}: {before} post(s) for {query!r}: {len(off_topic)} off-topic dropped" + (f" (e.g. {'; '.join(r['title'][:50] for r in off_topic[:2])})" if off_topic else "") + (f", {repeats} repeated post(s) dropped" if repeats else ""))
        fresh = [r for r in rows if r["item_id"] not in known]
        known.update(r["item_id"] for r in rows)
        total += len(rows)
        new += len(fresh)
        via_used.add(via)
        if rows:
            saved_records += 1
            store.append_collected(brand.slug, {"at": now, "run": run_id, "source": SOURCE, "key": C._key(SOURCE, [query, sub]),
                                                "seeds": {"searches": [query], "subreddits": [sub] if sub else []}, "via": via,
                                                "from_site_data": len(rows), "from_links": 0, "items": rows})
    if apify is not None:                                                               # F21 M17: the per-brand allowance is shown every run, so a run where the cap fires first still says how many calls each brand made
        notes.append(f"{brand.slug}: Reddit actor calls this run: {state.get('calls_' + brand.slug, 0)} of {MAX_ACTOR_CALLS} (the allowance is per brand, not shared)")
    RD.save_memory(store, brand.slug, memory)
    notes.append(f"{brand.slug}: {read} post(s) were read before the relevance filter")
    notes.append(f"{brand.slug}: {total} Reddit post(s) kept from {len(pairs)} search(es) and saved as {saved_records} record(s); {new} of them new to the store")           # F15 item 16: one wording for "kept", "saved" and "new", all counted from what was written
    return new, notes


def add_parsers(sub, common):
    p = sub.add_parser("reddit", help="collect public Reddit posts about what each brand sells into the collected store (the Idea Bank then scores them): the Apify Reddit actor with the stored session first, the public archive after it; no login is hidden and no proxy is bought")
    common(p)
    p.add_argument("--brand", default="all")
    p.add_argument("--all", dest="all_brands", action="store_true", help="every brand (the same as --brand all)")
    p.add_argument("--per-query", type=int, default=PER_QUERY, help="the most posts kept per search")


def run_reddit(args, store, now, environ=None, apify=None, archive_http=None):
    """Exit code 0 when every brand was read or had nothing configured, 1 when a brand had searches but no post could be READ (posts read and all dropped by the relevance filter is exit 0)."""
    import os
    from . import research as research_mod
    from .apify import build_apify, reddit_held
    from .brands import list_brand_slugs, load_brand
    from .voice import reddit_session_tokens
    environ = os.environ if environ is None else environ
    if reddit_held():
        print("reddit: on hold (research.yaml apify.reddit_hold is true): nothing was collected")
        return 0
    if apify is None:
        apify = build_apify(environ)
    from .apify import capped
    from .research_tools import _collect_apify_cap
    raw_pool = apify
    apify = capped(raw_pool, store, now, _collect_apify_cap(args), "collect")                                  # F20 M16: this read counts against the month's shared cap too
    tokens = reddit_session_tokens(environ)
    print("reddit: " + (f"{len(tokens)} stored session token(s) are tried first" if tokens else "no stored Reddit session (REDDIT_SESSION_B64) holds a usable cookie; the actor is asked without a sessionToken and may refuse; the public archive follows"))
    actor_state = {}
    worst, run_id, unread = 0, secrets.token_hex(4), []
    every = args.brand == "all" or getattr(args, "all_brands", False)
    for slug in list_brand_slugs(args.brands_dir) if every else [args.brand]:
        brand = load_brand(slug, args.brands_dir)
        cfg = research_mod.load_brand_research(brand, root=args.brands_dir)["collect"]
        try:
            from . import cli as CLI
            _client = CLI._voice_analyze_client(args, store)                           # the pool-only lane that names subreddits and judges posts (never Claude)
        except Exception:                                                              # noqa: BLE001 - without a pool model the word filter alone stands
            _client = None
        new, notes = collect_brand(brand, cfg, store, now, run_id, apify=apify, tokens=tokens, archive_http=archive_http, per_query=args.per_query, actor_state=actor_state, client=_client)
        removed, clean_note = clean_saved(store, brand, now)
        if clean_note:
            notes.append(clean_note)
        for line in notes:
            print(f"reddit: {line}")
        if any(n.startswith(f"{slug}: 0 Reddit post(s)") for n in notes) and any(n == f"{slug}: 0 post(s) were read before the relevance filter" for n in notes):
            worst = 1
            unread.append(slug)                                                       # F17 N11: the step fails only when NOTHING could be read; reading posts and keeping none (the filter dropped them all) is the filter working, not a failure (it made every Collect show '1 error')
    from .apify import settle_items
    line = settle_items(raw_pool, store, now, 0, "the Reddit posts")
    if line:
        print(f"reddit: {line}")
    if worst:                                                                          # F20 M17: a step that exits 1 says why, in its own log
        print(f"reddit: EXIT 1 because no post could be READ for: {', '.join(unread)} (neither the Apify actor nor the public archive returned any; see the lines above for what each said, for example an archive timeout or the Apify cap). "
              "Reading posts and then keeping none (the relevance filter dropped them all) is exit 0, not this.")
    return worst
