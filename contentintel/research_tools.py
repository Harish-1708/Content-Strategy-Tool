"""The commands and hooks behind Update 64's connections: audience voice (last30days), video facts and pace (yt-dlp, ffmpeg), pool candidates (OmniRoute's catalogue), licence-safe assets (Openverse) and motion formats.

Every command here is read-only towards the platforms: it reads public data, keeps evidence next to the brand's data (data/<brand>/extras/), prints what it did and what failed, and changes nothing
the owner has not switched on (each connection has its ON/OFF, route, version and secrets switches; contentintel/connections.py).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import connections as CONN
from . import contract as K
from . import motion_prompts as MOTION
from . import openverse as OPENVERSE
from . import apify as apify_mod
from . import apify_budget as apify_budget_mod
from . import motion_style as MSTYLE
from . import pace as PACE
from . import providers as providers_mod
from . import seed_judge as SJ
from . import poolcatalog as POOL
from . import services as SERVICES
from . import videometa as VMETA
from . import voice as VOICE
from .brands import list_brand_slugs, load_brand
from .store import Store

UA = "Mozilla/5.0 (compatible; content-strategy-tool; read-only research)"


def default_get(url, headers=None, timeout=25):
    """(status, text) of a public address. Never raises: a refusal or an outage is a status."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:                  # noqa: S310 - fixed public API addresses
            return resp.status, resp.read(3_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, ""


def default_post(url, data, timeout=25):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:                  # noqa: S310
            return resp.status, resp.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, ""


def add_parsers(sub, common):
    p = sub.add_parser("voice", help="audience voice: what people say about a topic, the brand or its competitors (last30days-skill, with the platform's own backup)")
    common(p)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--topic", action="append", default=[], help="a topic to ask about (repeat for several); default: the brand's biggest product categories and its name")
    p.add_argument("--mode", choices=VOICE.MODES, default="research", help="research (a topic), competitors (the brand's followed benchmark brands side by side) or discover (what is accelerating in a field)")
    p.add_argument("--peers", default="", help="competitors mode: comma-separated names (default: the brand's benchmark brands)")
    p.add_argument("--depth", choices=("quick", "deep"), default="quick")
    p.add_argument("--max-peers", type=int, default=6, help="competitors mode: how many benchmark brands to compare (the engine takes up to 6)")
    p.add_argument("--max-topics", type=int, default=5, help="research mode: how many of the brand's own topics to ask about when none is given")
    p.add_argument("--apify", action=argparse.BooleanOptionalAction, default=True, help="ON by default (research and competitors modes, needs APIFY_TOKEN; --no-apify switches it off): also ask Apify's TikTok and Instagram scrapers about each topic or competitor, within the voice allowance (60 items a month, 40 a workflow run in all; each call has a cost ceiling Apify enforces, 0.50 dollars for TikTok and 0.25 for Instagram) and never beyond the monthly Apify allowance in research.yaml (collectors.apify.monthly_items), which the Collect step and voice both draw from")
    p.add_argument("--cookie-reader", action=argparse.BooleanOptionalAction, default=True, help="ON by default (research and competitors modes): also read TikTok and Instagram pages through the stored login sessions (only after a live session check passed; --no-cookie-reader switches it off)")
    p.add_argument("--seed", action="store_true", help="discover mode: also add the discovered topics to the brand's auto seeds as Meta Ad Library keywords (only when auto seeds already exist)")
    p.add_argument("--dry-run", action="store_true", help="say what would be asked; ask nothing")

    p = sub.add_parser("analyze", help="video facts (yt-dlp) for an address, the comments' text, what is said in the video (transcription) and/or the pace of a video file (ffmpeg); prints and saves the analysis")
    common(p)
    p.add_argument("--url", default="")
    p.add_argument("--file", default="")
    p.add_argument("--brand", default="", help="keep the analysis under this brand (empty: data/_shared/analyses.json)")
    p.add_argument("--speech-language", default="", help="the language the speech is expected in (en, es...); empty: the video's own language, else English")
    p.add_argument("--speech", action=argparse.BooleanOptionalAction, default=True, help="ON by default: transcribe what is said in the video (needs the video downloaded)")
    p.add_argument("--comments", action="store_true")
    p.add_argument("--pace", action="store_true", help="with --url: download the video (about 720p at most) and measure how it moves; needs ffmpeg on the machine")

    p = sub.add_parser("analytics", help="GA4 and Search Console for each brand, read-only and only with access (otherwise NEEDS_INPUT, never a made-up number), plus public Serper rank checks")
    common(p)
    p.add_argument("--brand", default="all")

    p = sub.add_parser("apify-budget", help="print the money Apify says is left on each key (no Apify call is made that costs anything); says why when Apify's account endpoint cannot be read")
    common(p)

    p = sub.add_parser("pageid", help="try the four places a Facebook page id can be read from and say what each one gave (public pages only; nothing is changed)")
    common(p)
    p.add_argument("--url", required=True, help="the page's address, for example https://www.facebook.com/Chobani")
    p.add_argument("--name", default="", help="the brand's name (Chobani): lets the check tell a regional page (ChobaniAu, chobaniau) from the brand's own")
    p.add_argument("--cross-check", action="store_true", help="also list the numeric ids a search finds when an id was read from the page, to compare them (uses Serper searches)")

    p = sub.add_parser("pool", help="free AI capacity worth adding to the pool, read from OmniRoute's catalogue as data (changes nothing)")
    common(p)
    p.add_argument("--gateway-dir", default="")
    p.add_argument("--all-providers", action="store_true", help="also list candidates that ai/official_free_tiers.yaml does not confirm as the provider's own free tier (the default shows official free tiers only)")

    p = sub.add_parser("assets", help="licence-safe pictures or sounds for a query (Openverse, with Wikimedia Commons as the backup)")
    common(p)
    p.add_argument("--brand", default="")
    p.add_argument("--query", required=True)
    p.add_argument("--kind", choices=OPENVERSE.KINDS, default="images")
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--any-licence", action="store_true", help="lift Openverse's filter to licences that allow use in advertising (every result still shows its licence and credit line)")

    p = sub.add_parser("motion", help="motion formats close to a text, from the prompt library (inspiration only, authors credited)")
    common(p)
    p.add_argument("--query", required=True)
    p.add_argument("--category", default="")
    p.add_argument("--limit", type=int, default=3)


def _settings(args):
    try:
        return SERVICES.load_settings(None, getattr(args, "data_dir", "data"))
    except Exception:                                                              # noqa: BLE001 - a broken observatory.yaml never stops an unrelated command
        return None


def _peer_names(store, slug, limit=6):
    state = store.read_benchmarks(slug) or {}
    names = []
    for entry in (state.get("items") or {}).values():
        if isinstance(entry, dict) and entry.get("name") and entry.get("status", "resolved") in ("resolved", "ambiguous", "unresolved", ""):
            names.append(str(entry["name"]))
    return list(dict.fromkeys(names))[:limit]


def _brand_yaml(args, slug):
    import yaml
    path = Path(getattr(args, "brands_dir", "brands")) / slug / "research.yaml"
    try:
        return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}


def _seed_keywords(args, store, slug):
    """Short search phrases the brand already uses to find its market: the keywords in its own research.yaml, then the auto seeds' direct and adjacent keywords. These are what an audience says, unlike the shop's category labels."""
    ads = (_brand_yaml(args, slug).get("ads") or {})
    mine = [str(k) for k in (ads.get("keywords") or []) if isinstance(k, str)]
    seeds = store.read_auto_seeds(slug) or {}
    auto = [k for scope in ("direct", "adjacent") for k in ((seeds.get("keywords") or {}).get(scope) or [])]
    return list(dict.fromkeys([*mine, *auto]))


def _skipped_names(args, slug):
    """Benchmark brands the owner set to skip in research.yaml (ads.benchmark_pages: Name: skip): they are never asked about as competitors."""
    from . import benchmarks as bench
    pages = ((_brand_yaml(args, slug).get("ads") or {}).get("benchmark_pages")) or {}
    out = {bench.norm_name(n): str(n) for n, v in pages.items() if str(v).strip().lower() in bench.SKIP_WORDS} if isinstance(pages, dict) else {}
    from . import benchmark_check as _BC                                                       # ANSWERS-11: the benchmark checker's auto-skips (a wrong page: an agency, an ad platform's own page) are never asked about as competitors either
    if _BC.check_fit_on(getattr(args, "research_config", "research.yaml")):
        for key, (name, _why) in _BC.auto_skips(_BC.load_checks(getattr(args, "data_dir", "data"), slug)).items():
            out.setdefault(key, name)
    return out


def apify_usage_line(lane, led):
    """The one line that ends a voice run's Apify account: what the month holds and, when every ask was refused, that no call was made at all."""
    return (f"Apify usage after this run: voice {led.month_used('voice_apify_items'):g}/{lane.monthly} items this month, all Apify use {led.month_used('apify_items'):g}/{lane.shared_cap} (this run read {lane.spent_this_run}"
            + ("; no call was made: every ask was refused, see the notes above" if not lane.attempted else "") + ")."
            + (f" OVER THE SHARED CAP by {led.month_used('apify_items') - lane.shared_cap:g} item(s): a read went past the cap (an actor may return more than it was asked for); nothing more is asked this month until the cap is raised or the month turns, and Collect's own share is not touched." if led.month_used("apify_items") > lane.shared_cap else ""))


def _own_brand_jobs(jobs, slug, args, say):
    """FOLLOW-UP 48 (root cause of DudeRobe in DeFi's and Swoveralls' audience voice): `--topic DudeRobe` given with several brands was asked for EVERY brand. A topic, or a competitor name, that names another brand of the agency is now asked only for that brand; the others skip it and say so."""
    from . import brand_guard as BG
    terms = BG.brand_terms(getattr(args, "brands_dir", "brands"))
    out = []
    for topic, peers in jobs:
        hit = BG.names_other_brand(topic, slug, terms=terms) if topic else None
        if hit:
            say(f"{slug}: {topic!r} names another brand ({hit[0]}): not asked for this brand (a topic that names a brand is asked only for that brand)")
            continue
        bad = [(p, BG.names_other_brand(p, slug, terms=terms)) for p in peers]
        if any(h for _p, h in bad):
            say(f"{slug}: left out of the competitors because they are another brand of the agency: {', '.join(p for p, h in bad if h)}")
            peers = tuple(p for p, h in bad if not h)
        out.append((topic, peers))
    return out


def _quarantine_wrong_brand(kept, slug, args, store, say):
    """The same rule at save time: nothing asked for another brand is saved as this brand's audience voice (the originals go to extras/wrong_brand_removed.json)."""
    from . import brand_guard as BG
    new, gone = BG.quarantine_voice(slug, kept, getattr(args, "brands_dir", "brands"))
    if gone:
        old = store.read_extra(slug, "wrong_brand_removed") or {}
        old.setdefault("voice_items", []).extend(gone)
        store.write_extra(slug, "wrong_brand_removed", old)
        say(f"{slug}: {len(gone)} audience-voice item(s) were asked for another brand and are not saved as this brand's voice (kept in extras/wrong_brand_removed.json)")
    return new, gone


def run_voice(args, store, now, *, get=default_get, runner=subprocess.run, environ=None, clock=None, judge=None, actor_pool=None, analyze=None):
    import os
    import time
    from . import research as research_mod
    environ = dict(os.environ) if environ is None else environ
    settings = _settings(args)
    if settings is None:
        print("Audience voice skipped: observatory.yaml could not be read.")
        return 0
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    if not slugs or slugs == [None]:
        print("Error: choose --brand NAME or --all")
        return 1
    judge_calls_by = {}                                                                   # F17 item 19: one allowance per brand (a shared one let the first brand starve the rest); the monthly counter still caps the total
    handed = [n for n in CONN.CONNECTIONS["last30days"]["secrets"] if n in CONN.external_env(settings, "last30days", environ)]
    print("Keys the engine is given (names only, never values): " + (", ".join(handed) if handed else "none")
          + f". SCRAPECREATORS_API_KEY is {'set in this run' if environ.get('SCRAPECREATORS_API_KEY') else 'NOT set in this run'}"
          + (" and is handed to the engine: when the engine answers (research and competitors modes), TikTok, Instagram and Meta Ads are asked too. Each keyed query spends ScrapeCreators credits (100 free, once): try one topic first." if "SCRAPECREATORS_API_KEY" in handed else "; those three lanes are off (owner decision 2026-12-16: ScrapeCreators is not used, cookies are the main route; tick use_scrapecreators to hand the key over again)."))
    external = VOICE.ExternalLast30Days(settings, environ=environ, runner=runner)
    builtin = VOICE.BuiltinVoice(get, (clock or time.time)())
    worst = 0
    cookie_reader = None
    if getattr(args, "cookie_reader", True) and args.mode in ("research", "competitors", "discover") and not args.dry_run:                   # FOLLOW-UP 68: the stored-session reader for TikTok and Instagram (ON; every gate prints its reason)
        from . import session_live as _SL, session_reader as _SR
        cookie_reader = _SR.CookieReader(settings, environ, runner, now, _SL.SessionLedger(), contact=(environ.get("OBSERVATORY_CONTACT") or ((settings.get("politeness") or {}).get("contact") or "")).strip(), python=environ.get("SCRAPLING_PYTHON", ""))
    apify_all = _apify_lane(args, store, now, environ, slugs) if args.apify and args.mode in ("research", "competitors") and not args.dry_run else (None, None)          # ONE lane for the whole run: the per-run allowance is shared by every brand under --all
    for n_slug, slug in enumerate(slugs):
        brand = load_brand(slug, args.brands_dir)
        from . import apify_gateway as _GWb
        _GWb.set_brand(slug)                                                                   # FOLLOW-UP 71 item 6: the breaker's session scope is this brand
        if args.mode == "discover":
            jobs = [("", ())] if not args.topic else [(t, ()) for t in args.topic]
        elif args.mode == "competitors":
            skipped = _skipped_names(args, slug)
            from . import benchmarks as bench
            listed = tuple(x.strip() for x in args.peers.split(",") if x.strip())
            pool = listed or tuple(_peer_names(store, slug, 50))
            peers = tuple(n for n in pool if bench.norm_name(n) not in skipped and bench.norm_name(n) != bench.norm_name(brand.name))
            peers = peers if listed else peers[:max(1, args.max_peers)]
            dropped = [n for n in listed if n not in peers]
            if dropped:
                print(f"{slug}: not asked about (the brand itself, or set to skip in research.yaml; remove it from benchmark_pages skip to ask): {', '.join(dropped)}")
            jobs = [(brand.name, peers)] if peers else []
            if peers:
                print(f"{slug}: competitors asked about: {', '.join(peers)}" + (f" (left out because you set them to skip: {', '.join(sorted(skipped.values()))})" if skipped and not listed else ""))
            if not peers:
                print(f"{slug}: competitors mode needs peers: none were given and the brand has no benchmark brands yet")
        else:
            jobs = [(t, ()) for t in (args.topic or VOICE.topics_for(brand, store, limit=args.max_topics, seeds=_seed_keywords(args, store, slug)))]
        jobs = _own_brand_jobs(jobs, slug, args, print)                              # FOLLOW-UP 48: a topic or competitor that names ANOTHER brand is asked only for that brand
        if args.dry_run:
            for topic, peers in jobs:
                print(f"{slug}: would ask {args.mode} about {topic or 'trending topics'!r}" + (f" against {', '.join(peers)}" if peers else ""))
            continue
        kept = store.read_extra(slug, "voice") or {}
        total_new = 0
        judge_cache = SJ.load_cache(store, slug, now) if args.mode == "discover" else {}
        if args.mode == "discover" and not SJ.EXPIRED.get(slug):
            print(f"{slug}: seed judge: 0 stored YES verdict(s) expired this run (every stored yes already carries a fit and a named connection); {len(judge_cache)} verdict(s) still stored", flush=True)
        if args.mode == "discover" and SJ.EXPIRED.get(slug):
            print(f"{slug}: seed judge: {SJ.EXPIRED[slug]} stored YES verdict(s) from before the strict judge carried no fit or named connection, so they expired and those topics are judged again (stored NO verdicts stay); {len(judge_cache)} verdict(s) still stand")
        judge_usage = research_mod.Ledger(store.load_usage(), now[:7]) if args.mode == "discover" else None
        trending_lane = list((kept or {}).get("trending", [])) if isinstance(kept, dict) else []          # the small capped lane of trending topics (never audience voice)
        run_entities = {}
        cookie_done = set()
        if cookie_reader is not None:
            cookie_reader.begin_brand(len(slugs) - n_slug)                                  # FOLLOW-UP 72 item 1: this brand's own counts and its share of the stored-session page load
        apify_lane, ledger = apify_all if args.mode in ("research", "competitors") and args.apify else (None, None)
        for topic, peers in jobs:
            discover_seeds = (_seed_keywords(args, store, slug) or VOICE.topics_for(brand, store, limit=3)) if args.mode == "discover" else []          # F27 2.2: DeFi and DudeRobe had NO seed phrase, so their Reddit discover asked nothing ('no phrase to ask'): the brand's own catalogue topics and name are the fallback
            if cookie_reader is not None:                                                  # FOLLOW-UP 71 item 1: the stored-session route is asked FIRST for every mode (research, competitors AND discover, which has no Apify lane), before the engine gather and the merge; Apify runs after, only on the classified trouble
                _asks = [(topic, "")] if args.mode == "research" else ([(p, p) for p in peers] if args.mode == "competitors" else [(sd, "") for sd in discover_seeds])
                for _ask, _entity in _asks:
                    kept, fresh_c = _cookie_ask(cookie_reader, slug, _ask, _entity, kept, now, run_entities, cookie_done)
                    total_new += fresh_c
            try:
                items, status, which = VOICE.gather(settings, topic, mode=args.mode, peers=peers, depth=args.depth, now=now, external=external, builtin=builtin)
            except K.Failure as exc:
                worst = max(worst, 0)
                print(f"{slug}: {args.mode} {topic or 'trending'!r}: {exc.code}: {exc.message}" + (f" (the last30days engine had also failed: {external.last_error})" if external.last_error else ""))
                items, status, which = [], {}, "none"                                  # the Apify lane still runs below: one reader failing does not silence the other
            if args.mode == "discover" and status.get("reddit") in VOICE.FAILED:                # F17 N10: the engine's own Reddit read failed: the free public archive is asked for the brand's market phrases, and the line says so
                got, note = VOICE.archive_discover(discover_seeds, http=getattr(builtin, "archive_http", None))
                items = list(items) + got
                status = {**status, "reddit": f"{status['reddit']} -> {note}" if got else f"{status['reddit']} (the public archive had nothing on-topic either)"}
                print(f"{slug}: discover: Reddit read failed ({status['reddit'].split(' ->')[0]}); {note}")
                if not got and getattr(args, "apify", True) is not False:                          # F20 N10: the archive found nothing: the Reddit actor with the stored session is the next route
                    from . import route_ladder as _RLd
                    if VOICE.reddit_held():                                                        # FOLLOW-UP 72 item 1: the owner's hold on Reddit through Apify binds the discover lane too (it used to bypass it)
                        print(f"{slug}: discover: the Reddit actor was not asked (Reddit through Apify is on hold by the owner's decision); the free public archive was the answer")
                else:
                    _RLd = None
                if _RLd is not None and not got and not VOICE.reddit_held():
                    _RLd.note_route("archive")                                                     # the free routes really tried before the actor
                    _RLd.set_trigger(_RLd.voice_reddit_trigger({"reddit": str(status.get("reddit") or "").split(" ")[0]}, VOICE.reddit_lane()) or "EMPTY_UNREADABLE", needs=("archive",))          # FOLLOW-UP 74 item 6: the reason claims the free archive was asked first; the ladder checks that note
                    from . import apify as AP2
                    raw_pool = AP2.build_apify(environ if environ is not None else os.environ) if actor_pool is None else actor_pool
                    pool = AP2.capped(raw_pool, store, now, _collect_apify_cap(args), "voice")
                    try:
                        got2, note2 = VOICE.actor_discover(discover_seeds, pool, VOICE.reddit_session_tokens(environ if environ is not None else os.environ))
                    finally:
                        _RLd.end_lane()
                    items = list(items) + got2
                    spent = AP2.settle_items(raw_pool, store, now, 0, "the Reddit actor in discover")
                    print(f"{slug}: discover: {note2}" + (f"; {spent}" if spent else ""))
                    if got2:
                        status = {**status, "reddit": f"{status['reddit'].split(' ->')[0]} -> {note2}"}
            to_merge = items
            if args.mode == "discover":                                   # only what is about THIS brand's world is saved as audience voice; the rest feeds a small capped trending lane (topics for the seed suggestions), never the voice
                from . import assets_find as AF2
                terms = AF2.terms_from_files(getattr(args, "brands_dir", "brands"), slug, store, include_competitors=True)
                to_merge, other = _split_discover(items, terms)
                other_all = len(other)
                two = SJ.run(slug, other, terms, _lane_ok, judge or (lambda: None), judge_cache, now, calls_left=judge_calls_by.setdefault(slug, [SJ.CALLS_PER_RUN]), usage=judge_usage)          # tier 1: shares a word with the brand's own terms (priority, no model); tier 2: a pool model judges whether the rest could help the brand
                if two["calls"]:
                    store.save_usage(judge_usage.usage)                                   # spent is spent: saved before anything else can fail
                    SJ.save_cache(store, slug, judge_cache)
                print(f"{slug}: {len(to_merge)} discovered item(s) are about this brand's world and were saved; of the {other_all} that are not: {len(two['priority'])} share a word with the brand's own terms (priority), {len(two['judged'])} were judged useful to the brand by a pool model ({two['cached']} from earlier judgments), {two['dropped']} were judged not useful and dropped, {two['unjudged']} could not be judged this run" + (f" ({two['why']})" if two["why"] else "") + f"; {two['calls']} judge call(s)" + (f" (judge: {two['judge']})" if two.get("judge") else "")
                      + (f"; judged NOW (new verdicts saved): {two['new_yes'] + two['new_no']} ({two['new_yes']} yes, {two['new_no']} no)" if (two["new_yes"] + two["new_no"]) else "")
                      + f"; asked once more for {two.get('retried', 0)} topic(s) the first answer skipped: {two.get('retry_answered', 0)} answered" + ("" if two["calls"] else " (no judge call was made this run: the allowance or the month's judge limit was used, so nothing was skipped to ask again)") + f"; the lane keeps at most {TRENDING_CAP}, topics only, never audience voice")
                yes_n = sum(1 for v in judge_cache.values() if isinstance(v, dict) and v.get("yes"))
                print(f"{slug}: seed judge yes-rate: {yes_n} yes of {len(judge_cache)} stored verdict(s) ({round(100 * yes_n / len(judge_cache)) if judge_cache else 0}%); new this run: {two['new_yes']} yes, {two['new_no']} no; examples judged yes: "
                      + ("; ".join(str(o.get("title") or o.get("topic") or "")[:60] for o in two["judged"][:3]) or "none this run"), flush=True)
                tier_of = {SJ.key_of(o): "priority" for o in two["priority"]} | {SJ.key_of(o): "judged" for o in two["judged"]}
                other = two["priority"] + two["judged"]
                trending_lane = [x for x in trending_lane if x.get("tier") == "judged" or _lane_ok(x, terms)]          # an old lane is cleaned by the same rule (what the judge said yes to earlier stays)
                scored_other = VOICE.merge({"items": []}, other, now)[0].get("items", [])                  # the same weighting and clustering as the voice, so the seed suggestions rank the trending items the way they always did
                keep_other = [{"title": o.get("title", ""), "url": o.get("url", ""), "source": o.get("source", ""), "weight": o.get("weight", 0), "cluster": o.get("cluster", ""), "at": now, "tier": tier_of.get(SJ.key_of(o), "priority")} for o in scored_other]
                seen_t = {(x.get("url") or x.get("title")) for x in keep_other}
                trending_lane = (keep_other + [x for x in trending_lane if (x.get("url") or x.get("title")) not in seen_t])[:TRENDING_CAP]
            kept, fresh = VOICE.merge(kept, to_merge, now)
            total_new += fresh
            if args.mode == "discover":
                print(f"{slug}: discover save: {len(items)} item(s) came in; {len(to_merge)} are about this brand's world: {fresh} NEW to the voice and {len(to_merge) - fresh} already in it (not saved twice); the rest went to the trending lane or were dropped, as the line above says")          # F27 2.2: what landed, in one line
            for it in items:
                run_entities[it.get("entity") or ""] = run_entities.get(it.get("entity") or "", 0) + 1
            if apify_lane is not None:
                if len(slugs) > 1:
                    apify_lane.brand_cap = apify_lane.spent_this_run + VOICE.fair_share(apify_lane.per_run, apify_lane.spent_this_run, len(slugs) - n_slug)
                    print(f"{slug}: Apify voice fair share: this brand may read up to {apify_lane.brand_cap - apify_lane.spent_this_run} of the run's remaining {apify_lane.per_run - apify_lane.spent_this_run} item(s) ({len(slugs) - n_slug} brand(s) left, so the last brand is not starved); what it leaves unused goes to the next brand")
                asks = [(topic, "")] if args.mode == "research" else [(p, p) for p in peers]                # competitors: each competitor, never the brand itself (research mode covers the brand)
                for idx, (ask, entity) in enumerate(asks):
                    share = None if args.mode == "research" else max(2, apify_lane.room() // (len(asks) - idx))          # what is left is split between the competitors still to ask: nothing is stranded when one reads less
                    apify_lane.brand_words = tuple(VOICE.topic_words(brand.name))                  # a Reddit post that names the brand is on-topic whatever the search words were
                    from . import route_ladder as _RL
                    apify_lane.reddit_trigger = _RL.voice_reddit_trigger(status, VOICE.reddit_lane()) or "EMPTY_UNREADABLE"
                    if cookie_reader is not None:                                                  # the cookie asks already ran before the gather above; Apify below runs only on the classified trouble they recorded
                        apify_lane.cookie_first = cookie_reader.apify_trigger
                    gate_blocked = False
                    try:                                                                           # FOLLOW-UP 71 item 9 / 72 item 9: every Voice read gets its own gateway decision (own reserve, the SHARED surplus room, what other features lend) and it is ENFORCED: the read is cut to what the gateway allows, the borrow is recorded, and a decision that cannot be made means NO read (fail closed)
                        from . import apify_gateway as _GWv
                        _GWv.set_feature("voice")
                        _dec = _GWv.preflight("voice", int(share or apify_lane.room() or 0), ledger.usage, now[:7], now[:10])
                        print(f"{slug}: {_dec.line}")
                        gate_blocked = bool(_dec.blocked)
                        if not gate_blocked:
                            share = min(int(share or apify_lane.room() or 0), int(_dec.allowed))
                            apify_lane.gateway_from_reserve = int(_dec.from_reserve)
                            apify_lane.gateway_allowed = int(_dec.allowed)
                    except Exception as _exc:                                                      # noqa: BLE001 - fail closed
                        print(f"{slug}: apify gateway decision for this Voice read could not be made ({type(_exc).__name__}): the read is NOT made (a gateway that cannot decide does not let money be spent)")
                        gate_blocked = True
                    if gate_blocked:
                        print(f"{slug}: Apify NOT asked for {ask!r}: the gateway has no room for the voice feature (the cookie, free and browser routes answered)")
                        continue
                    _before = apify_lane.spent_this_run
                    try:
                        extra, notes = apify_lane.run(ask, share=share, entity=entity, reddit_backup=VOICE.reddit_wanted(status))          # Reddit's Apify actor: research.yaml apify.reddit_lane (always by default; backup = only when the public search failed)
                    finally:
                        _RL.end_lane()                                                             # FOLLOW-UP 58: Voice's per-source reasons end with the ask: nothing leaks into the next lane
                        _read_now = apify_lane.spent_this_run - _before
                        if _read_now > apify_lane.gateway_from_reserve:
                            _GWv.note_borrow("voice", _read_now - apify_lane.gateway_from_reserve)       # FOLLOW-UP 72 item 9: what was read beyond Voice's own reserve is a BORROW and is counted against the per-run borrow cap
                    store.save_usage(ledger.usage)                                         # saved after every ask: spent is spent, whatever happens next
                    for note in notes:
                        print(f"{slug}: {note}")
                    if extra:
                        kept, fresh_a = VOICE.merge(kept, extra, now)
                        total_new += fresh_a
                        for it in extra:
                            run_entities[it.get("entity") or ""] = run_entities.get(it.get("entity") or "", 0) + 1
            if cookie_reader is not None:                                                                  # FOLLOW-UP 68/70/71: the cookie asks ran first (above); the per-platform outcome lines are printed once the ask is over
                for line in cookie_reader.summary_lines():
                    print(f"{slug}: {line}")
            if which not in ("builtin", "none") and external.engine_notes and VOICE.failed_sources(status):
                print(f"{slug}: some sources failed; the engine said: {external.engine_notes}")
            if which not in ("builtin", "none") and status.get("youtube") in VOICE.FAILED:
                print(f"{slug}: " + (VOICE.explain_youtube(external.engine_notes + " | " + external.engine_summary) or "youtube failed (the engine gave no reason)") + ("; it is left out of the asks after this one in this run" if "youtube" in getattr(external, "skipped", ()) else ""))
            if which not in ("builtin", "none") and external.engine_summary and "SCRAPECREATORS_API_KEY" in handed:
                print(f"{slug}: the engine's own account of the keyed lanes: {external.engine_summary}")
            if external.sc_out_of_credits and "SCRAPECREATORS_API_KEY" in handed:
                print(f"{slug}: ScrapeCreators answered 'payment required' (HTTP 402): its credits are spent, so the keyed lanes return nothing until credits are added; check the balance on its dashboard.")
            if which == "builtin" and external.last_error:
                print(f"{slug}: the last30days engine could not answer ({external.last_error}); the platform's own reader answered instead")
            bad = VOICE.failed_sources(status)
            if which == "none":
                continue
            print(f"{slug}: {args.mode} {topic or 'trending'!r}: {len(items)} item(s) from {which} ({fresh} new)" + (f"; sources that FAILED (not 'nothing said'): {', '.join(bad)}" if bad else "")
                  + "; " + ", ".join(f"{k} {v}" for k, v in sorted(status.items())))
        if args.mode == "competitors" and jobs:
            asked = jobs[0][1]
            print(f"{slug}: this run, items per competitor: " + "; ".join(f"{p}: {run_entities.get(p, 0)}" for p in asked) + f"; the brand itself: {run_entities.get('', 0) + run_entities.get(jobs[0][0], 0)}")
        if args.mode != "discover":
            from .collectors import collected_rows
            posts = VOICE.reddit_items(collected_rows(store.read_collected(slug) or []))
            if posts:
                kept, fresh_r = VOICE.merge(kept, posts, now)
                total_new += fresh_r
                via = {}
                for p in posts:
                    via[p.get("via") or "unknown"] = via.get(p.get("via") or "unknown", 0) + 1
                names = {"api": "official Reddit API", "agent_reach": "stored session through Agent-Reach", "unknown": "route not recorded"}
                print(f"{slug}: {len(posts)} Reddit post(s) the platform already collected were added to the voice ({fresh_r} new); read through: " + ", ".join(f"{names.get(k, k)} {v}" for k, v in sorted(via.items())))
            else:
                print(f"{slug}: no Reddit posts are collected yet: Reddit refuses the runner's public read, so add social.reddit.searches (and social.reddit.subreddits) for this brand in research.yaml and run Collect (the Reddit source uses the Apify actor and the public archive), or run Actions > Observatory > reddit; the next voice run adds the posts")
            comments = VOICE.comment_items((store.read_ideabank(slug) or {}).get("items"))
            if comments:
                kept, fresh_c = VOICE.merge(kept, comments, now)
                total_new += fresh_c
                print(f"{slug}: {len(comments)} viewer comment(s) from videos already read were added to the voice ({fresh_c} new): the audience's own words, with their likes")
        if jobs or args.mode != "discover":
            kept, _wrong = _quarantine_wrong_brand(kept, slug, args, store, print)
            if trending_lane:
                kept["trending"] = trending_lane                                       # the merges above build a new voice file: the capped trending lane is put back
            store.write_extra(slug, "voice", kept)
            if kept.get("merge_stats"):
                print(VOICE.removal_line(slug, kept))
            top = VOICE.prompt_lines(kept, 3)
            kept["seed_topics"] = VOICE.seed_topics({"items": list(kept.get("items", [])) + list(kept.get("trending", []))})          # the saved voice AND the small trending lane
            kept, monitor_lines = VOICE.monitor(kept, store.load_latest(slug) or {}, analyze or judge)            # follow-up 30 4.3: expected vs got, retired labels dropped, corrected terms kept, said every run
            for line in monitor_lines:
                print(f"{slug}: {line}")
            store.write_extra(slug, "voice", kept)
            if args.seed and args.mode == "discover":
                print(f"{slug}: " + seed_auto_seeds(store, slug, kept["seed_topics"]))
            ents = VOICE.by_entity(kept)
            if ents:
                print(f"{slug}: talk about each competitor: " + "; ".join(f"{e}: {n} item(s), {w:,} engagement" for e, (n, w) in sorted(ents.items(), key=lambda kv: -kv[1][1])))
            if kept["seed_topics"]:
                print(f"{slug}: topics people are discussing (suggested next research topics): " + "; ".join(kept["seed_topics"]))
            print(f"{slug}: audience voice now holds {len(kept.get('items', []))} item(s), {total_new} new this run." + (f"\n  Strongest in the saved voice (these are stored items, not only this run's):\n{top}" if top else ""))
    if apify_all[0] is not None and apify_all[0].asks_made:                              # once per run, after every brand, and only when something was asked
        lane, led = apify_all
        print(apify_usage_line(lane, led))
        from . import two_way as _tw
        for _l in _tw.apify_gateway_lines(led.usage, led.month, str(getattr(lane, 'day', '') or led.month + '-01'), lane.shared_cap):
            print(_l)
        for event in getattr(lane.apify, "events", []):
            print(f"Apify keys: {event}")
    return worst


def _collect_apify_cap(args, slugs=()):
    """The monthly Apify items the owner configured shared by the Collect step and Voice together (the month's one shared cap): collectors.apify.monthly_items in research.yaml (the file Collect itself reads, one allowance for every brand). The built-in default only when the file cannot be read."""
    from . import collectors as COL
    try:
        return COL.load_collector_settings(getattr(args, "research_config", None) or "research.yaml").apify_monthly_items
    except Exception:                                                                  # noqa: BLE001 - an unreadable file falls back to the default
        return COL.DEFAULT_COLLECTORS["apify"]["monthly_items"]


def _env_number(environ, name, default, low, high, cast):
    """An override from the environment, kept inside [low, high]; a missing or unreadable value is the default. An override can tighten or loosen the lane only within these bounds."""
    raw = (environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = cast(raw)
    except ValueError:
        return default
    return cast(min(high, max(low, value)))


def _cookie_ask(reader, slug, ask, entity, kept, now, run_entities, done):
    """FOLLOW-UP 70 item 1: one ask through the stored-session reader, once per (ask, entity); its items are merged into the voice and its lines printed. Returns (kept, new items)."""
    if (ask, entity) in done:
        return kept, 0
    done.add((ask, entity))
    # FOLLOW-UP 74 item 6: no lane-level "cookie tried" note here any more: it stayed on the ladder for every later read of the lane (a discover read, another peer) whether or not that read was asked through the session; the Voice lane notes it per read (voice.py)
    extra_c, notes_c = reader.run(ask, entity)
    for note in notes_c:
        print(f"{slug}: {note}")
    if not extra_c:
        return kept, 0
    kept, fresh = VOICE.merge(kept, extra_c, now)
    for it in extra_c:
        run_entities[it.get("entity") or ""] = run_entities.get(it.get("entity") or "", 0) + 1
    return kept, fresh


def _apify_lane(args, store, now, environ, slugs=()):
    """(the Apify voice lane, the usage ledger) or (None, None) with the reason printed. The lane exists only when the owner asked for it in this run and APIFY_TOKEN is set."""
    client = apify_mod.build_apify(environ)
    if client is None:
        print("Apify lane skipped: APIFY_TOKEN is not set in this run.")
        return None, None
    from . import collectors as COL
    from . import research as research_mod
    ledger = research_mod.Ledger(store.load_usage(), now[:7])
    shared = _collect_apify_cap(args, slugs)
    cost = _env_number(environ, "CONTENTINTEL_VOICE_APIFY_COST", None, 0.0, VOICE.ApifyVoice.HARD_CEILING, float)
    keys = len(getattr(client, "clients", [client]))                                                   # the keys SET; replaced below by the keys that were READ and whose cycle has not ended
    lines, left = apify_mod.budget_report(client, now[:10])
    for line in lines:
        print(line)
    keys = apify_budget_mod.live_keys() or keys                                                         # FOLLOW-UP 65 item 2: the item limits follow the LIVE keys (and the dollars they hold), not the number of secrets set
    for line in apify_budget_mod.pacing_lines() or [f"apify pacing: !! PACING FALLBACK, counts as PARTLY: no key could be read, so the {keys} key(s) SET are assumed to hold {apify_budget_mod.MONTH_USD_PER_KEY:.2f} dollars each"]:
        print(line)

    def budget_fn():                                                                                   # re-read before each call (a transient failure at set-up no longer switches the guard off for the run); the best single key, since a call runs on one key
        return apify_mod.best_key_left(client)
    lane = VOICE.ApifyVoice(client, ledger, per_run=_env_number(environ, "CONTENTINTEL_VOICE_APIFY_PER_RUN", 40 * keys, 1, 300, int), monthly=_env_number(environ, "CONTENTINTEL_VOICE_APIFY_MONTHLY", apify_budget_mod.items("voice", keys), 1, 2000, int),
                            shared_cap=shared, max_cost_usd=cost, normalize=COL.normalize_items, budget_fn=budget_fn, run_usd_cap=_env_number(environ, "CONTENTINTEL_VOICE_APIFY_RUN_USD", 3.0, 0.25, 10.0, float), day=now[:10], keys=keys, daily=_env_number(environ, "CONTENTINTEL_VOICE_APIFY_DAILY", apify_budget_mod.plan(keys)["voice"]["per_day"], 0, 1000, int), reddit_tokens=VOICE.reddit_session_tokens(environ))
    print("Reddit through Apify: " + (f"a stored Reddit session is passed to the actor as its sessionToken ({len(lane.reddit_tokens)} candidate(s))" if lane.reddit_tokens else "no stored Reddit session (REDDIT_SESSION_B64) holds a reddit_session or token_v2 cookie, so the actor is asked without a sessionToken and will refuse searches"))
    for env_name, attr in (("CONTENTINTEL_VOICE_APIFY_PER_RUN", "per_run"), ("CONTENTINTEL_VOICE_APIFY_MONTHLY", "monthly")):      # an override outside the lane's bounds is changed: say so
        raw = (environ.get(env_name) or "").strip()
        if raw.isdigit() and int(raw) != getattr(lane, attr):
            print(f"Note: {env_name}={raw} is outside what the lane allows (1 to {300 if attr == 'per_run' else 2000}); {getattr(lane, attr)} is used.")
    print(f"Apify lane ON for this run (switch off with --no-apify): at most {lane.per_run} items in this whole run, {lane.monthly} a month for voice (used so far this month: {ledger.month_used('voice_apify_items'):g}), "
          f"and never beyond the month's shared Apify cap of {shared} (Collect and Voice together) (used: {ledger.month_used('apify_items'):g}); each call has a cost ceiling Apify enforces: {lane.ceiling('tiktok'):g} dollars for TikTok, {lane.ceiling('instagram'):g} for Instagram.")
    return lane, ledger


def run_analytics(args, store, now, *, environ=None, search=None, fetch=None):
    """GA4 and Search Console per brand (read-only, only with access) and the public Serper ranks. A source without access is reported as such and has NO numbers: the report is saved with its needs_input lines for the skills that need the stores' own data."""
    from . import analytics as AN
    environ = dict(os.environ if environ is None else environ)
    slugs = list_brand_slugs(args.brands_dir) if args.brand in ("", "all") else [args.brand]
    if search is None:
        from . import research as _R
        serper = _R.counted(providers_mod.build_providers(environ).get("serper_dev"), store, "analytics rank check", config_path=getattr(args, "research_config", None) or "research.yaml")          # AUDIT-FIX C05: charged to the shared Serper cap
        search = (lambda query: [{"url": r.url, "title": r.title} for r in serper.search(query, num=10)]) if serper is not None else None
    for slug in slugs:
        report = AN.build_report(args.brands_dir, slug, environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", ""), search=search, fetch=fetch)
        for name, label in (("ga4", "GA4"), ("search_console", "Search Console")):
            part = report[name]
            print(f"{slug}: {label}: {part['status']}" + (f" ({part['reason']})" if part["reason"] else f", {len(part['rows'] or [])} row(s)"))
        for r in report["serper_ranks"]:
            print(f"{slug}: public signal (Serper): '{r['keyword']}': " + (f"position {r['position']} ({r['url']})" if r["position"] else "not in the first results"))
        for line in report["needs_input"]:
            print(f"{slug}: {line}")
        store.write_extra(slug, "analytics", {**report, "at": now})
    return 0


def run_apify_budget(args, *, environ=None):
    """Prove, on the machine that runs it, what Apify itself reports: dollars used and allowed per key, in total, and the day each cycle ends. Spends nothing. Exit 0 when at least one key was read, 1 when none was (the item counters still guard the spending)."""
    environ = dict(os.environ if environ is None else environ)
    client = apify_mod.build_apify(environ)
    if client is None:
        print("Apify budget: no Apify key is set in this run (APIFY_TOKEN, APIFY_TOKEN_2, APIFY_TOKEN_3, APIFY_TOKEN_4).")
        return 1
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines, left = apify_mod.budget_report(client, today)
    for line in lines:
        print(line)
    for line in apify_budget_mod.pacing_lines():
        print(line)
    try:
        store = Store(args.data_dir)
        readings = client.usages() if hasattr(client, "usages") else [client.usage() if hasattr(client, "usage") else None]
        usage = store.load_usage()
        for line in apify_mod.delta_lines(readings, usage.get("apify_billed_last"), (usage.get("lifetime") or {}).get("apify_items", 0), today) + apify_mod.reconcile_lines(readings, usage.get("apify_daily") or {}, today):
            print(line)
        usage["apify_billed_last"] = {"at": today, "used": [None if r is None else round(float(r["used"]), 4) for r in readings], "items": (usage.get("lifetime") or {}).get("apify_items", 0)}
        store.save_usage(usage)                                                      # the Research tools workflow commits data/_shared: the next run compares against this reading
    except Exception as exc:                                                         # noqa: BLE001 - the reconciliation is an extra: it never turns a good budget read into a failure
        print(f"  reconcile: not done ({type(exc).__name__}: {str(exc)[:120]})")
    print("Item counters (this calendar month, always applied): " + _usage_summary(args))
    return 0 if left is not None else 1


def _usage_summary(args):
    from . import research as research_mod
    store = Store(args.data_dir)
    led = research_mod.Ledger(store.load_usage(), datetime.now(timezone.utc).strftime("%Y-%m"))
    return f"all Apify use {led.month_used('apify_items'):g}, voice {led.month_used('voice_apify_items'):g}"


def run_pageid(args, *, get=default_get, search=None, environ=None):
    """Read a Facebook page's id from each of the four places the finder tries, and say what each answered. Public addresses only; a login page or a refusal is reported, never worked around."""
    from . import main_page as MP
    url = args.url.strip()
    numeric = re.search(r"facebook\.com/profile\.php\?id=(\d{6,})", url)
    if numeric:
        print(f"The address already carries the page id: {numeric.group(1)} (nothing to read; no page was asked)")
        return 0
    if not MP.slug_of(url):
        print("Error: that is not a facebook.com page address")
        return 1
    name = " ".join(str(getattr(args, "name", "") or "").split())
    if name and ("://" in name or "/" in name or len(name) > 60 or len(name.split()) > 4):
        print(f"The brand name {name[:40]!r} does not look like a name (a web address or a long phrase): it is ignored. Put just the brand's name, for example Chobani, in the topic box.")
        name = ""
    if not name:
        print("No brand name was given: only the unambiguous signs of a regional page are checked (a region after a separator, an upper-case or Capitalised region ending). Put the brand's name in the topic box for the exact check.")
    region = MP.regional_hint(MP.slug_of(url), name)
    if region:
        print(f"WARNING: the address looks like a regional page ({region}). Its id belongs to that region, not to the brand's main page: do not use it for the main page.")
    found = ""
    for address in MP.page_id_addresses(url):
        status, text = get(address, {"Accept": "text/html"})
        page_id = MP.read_page_id(text) if status == 200 else ""
        host = address.split("/")[2] + ("/plugins" if "/plugins/page.php" in address else "")
        print(f"  {host}: HTTP {status}, {len(text):,} characters, " + (f"PAGE ID {page_id}" if page_id else ("a login page" if "log in" in text.lower()[:20000] or "login" in text.lower()[:3000] else "no page id in it")))
        found = found or page_id
    if not found or getattr(args, "cross_check", False):                           # --cross-check also lists the search's candidates when an id WAS read, to compare them
        if search is None:
            from . import research as _R
            serper = _R.counted(providers_mod.build_providers(dict(os.environ if environ is None else environ)).get("serper_dev"), Store(getattr(args, "data_dir", None) or "data"), "page id search",
                                config_path=getattr(args, "research_config", None) or "research.yaml")          # AUDIT-FIX C05: charged to the shared Serper cap
            search = (lambda query: [{"url": r.url, "title": r.title, "snippet": r.snippet} for r in serper.search(query, num=10)]) if serper is not None else None
        if search is None:
            print("Search for the numeric id: not tried (SERPER_API_KEY is not set in this run)")
        else:
            name = name or MP.slug_of(url)
            results = []
            for query in MP.ID_SEARCHES:
                try:
                    results += list(search(query.format(name=name)) or [])
                except Exception as exc:                                              # noqa: BLE001 - a failed search is reported
                    print(f"Search for the numeric id: failed ({type(exc).__name__})")
                    break
            cands = MP.id_candidates(results)
            print(f"Search for the numeric id of '{name}': {len(cands)} candidate id(s) found in search results (the Collect step's reviewer confirms which, if any, is this page)")
            for c in cands[:8]:
                print(f"  id {c['id']} from {c['url']} | {c['title'][:80]}")
    print(f"Result for {url}: " + (f"page id {found}" + (f" (a REGIONAL page: {region})" if region else "") if found else "no page id could be read from any of the four places (the Collect finder searches for the id itself and its reviewer confirms it)"))
    return 0


def seed_auto_seeds(store, slug, topics, limit=5):
    """Add discovered topics to the brand's auto seeds as Meta Ad Library keywords (cross-industry scope: ideas from what is accelerating). Opt-in (voice --seed); only when auto seeds already exist; short generic phrases only
    (1 to 4 words, no brand names beyond what the seeds already allow, no # or @); they last until the seeds are next refreshed. Returns what was done, in words."""
    import re
    seeds = store.read_auto_seeds(slug)
    if not isinstance(seeds, dict) or not isinstance(seeds.get("keywords"), dict):
        return "no auto seeds exist yet, so nothing was added (run Collect with mode 'seeds' first); the topics stay in the voice file as suggestions"
    pool = seeds["keywords"].setdefault("cross_industry", [])
    added = []
    for topic in topics:
        phrase = " ".join(re.sub(r"[#@]", "", str(topic)).lower().split()[:4])
        if phrase and len(phrase) <= 60 and phrase not in {p.lower() for p in pool} and len(added) < limit:
            pool.append(phrase)
            added.append(phrase)
    if added:
        store.write_auto_seeds(slug, seeds)
    return ("added to the auto seeds as Meta Ad Library keywords: " + "; ".join(added)) if added else "every discovered topic was already a seed"


def run_analyze(args, now="", *, runner=subprocess.run, store=None, environ=None, apify=None, post=None, loader=None):
    if not (args.url or args.file):
        print("Error: give --url and/or --file")
        return 1
    env = dict(os.environ) if environ is None else environ
    record = {"url": args.url or args.file, "at": now, "routes": {}}
    facts = {}
    if args.url:
        print("Video facts route: yt-dlp (python -m yt_dlp --dump-single-json, nothing is downloaded for the facts)")
        try:
            facts = VMETA.fetch(args.url, run=runner, comments=args.comments)
            print("Video facts: " + json.dumps(facts, ensure_ascii=False, indent=1))
            record["facts"], record["routes"]["facts"] = facts, "yt-dlp"
        except K.Failure as exc:
            print(f"Video facts: {exc.code}: {exc.message}")
            record["routes"]["facts"] = f"yt-dlp failed: {exc.code}"
    if args.url and getattr(args, "comments", False):
        comments = list(facts.get("top_comments") or [])
        if comments:
            record["routes"]["comments"] = "yt-dlp"
            print(f"Comments route: yt-dlp ({len(comments)} comment text(s))")
        else:
            counted = facts.get("comments")
            print(f"Comments route: yt-dlp gave {'a count of ' + str(counted) if counted else 'no comments'} but no comment text for this site; trying the Apify comments route")
            client = apify if apify is not None else apify_mod.build_apify(env)
            usage = None
            if client is not None and store is not None:
                from . import research as research_mod
                usage = research_mod.Ledger(store.load_usage(), (now or "0000-00-00")[:7])
                if apify_budget_mod.room("analyze_comments", usage, (now or "0000-00-00")[:10]) < 20:
                    print("Comments: no comment text captured: this month's (or today's) share of the Apify money for comments is used up")
                    record["routes"]["comments"] = "none: budget share used"
                    client = None
            if client is None:
                print("Comments: no comment text captured: yt-dlp does not read this site's comment text and no Apify key (APIFY_TOKEN) is set in this run")
                record["routes"]["comments"] = "none: no Apify key"
            else:
                try:
                    comments = VMETA.comments_via_apify(args.url, client)
                    if usage is not None:
                        apify_budget_mod.charge("analyze_comments", usage, (now or "0000-00-00")[:10], max(1, len(comments)))
                        store.save_usage(usage.usage)
                    record["routes"]["comments"] = "apify (" + VMETA.TIKTOK_COMMENTS_ACTOR + ", at most 20 comments, call cost ceiling 0.5 dollars)"
                    print(f"Comments route: Apify {VMETA.TIKTOK_COMMENTS_ACTOR} (at most 20 comments, call cost ceiling 0.5 dollars): {len(comments)} comment text(s)")
                except K.Failure as exc:
                    print(f"Comments: no comment text captured: {exc.message}")
                    record["routes"]["comments"] = f"apify failed: {exc.code}"
        if comments:
            record["comments"] = comments
            for c in comments[:10]:
                print(f"  - ({c['likes']} likes) {c['text'][:200]}")
    import tempfile
    code = 0
    with tempfile.TemporaryDirectory(prefix="pace-") as tmp:                         # the downloaded video is deleted when this block ends, whatever happens
        path = args.file
        want_speech = bool(getattr(args, "speech", True))
        if args.url and (getattr(args, "pace", False) or want_speech) and not path:
            print("Download route: yt-dlp (the video, about 720p at most, into a temporary folder that is deleted afterwards)")
            try:
                path = VMETA.fetch_file(args.url, tmp, run=runner)
                record["routes"]["download"] = "yt-dlp"
            except K.Failure as exc:
                print(f"Download: the video could not be downloaded by yt-dlp: {exc.code}: {exc.message}")
                record["routes"]["download"] = f"yt-dlp failed: {exc.code}"
        if path and getattr(args, "pace", False):
            try:
                profile = PACE.analyse(path, runner)
                print("Pace: " + PACE.describe(profile))
                print(json.dumps({k: v for k, v in profile.items() if k != "cut_times"}, indent=1))
                record["pace"] = {k: v for k, v in profile.items() if k != "cut_times"}
            except PACE.PaceError as exc:
                print(f"Pace: not measured: {exc}")
            try:                                                                    # the Motion Score and the Style Fingerprint (motion_style.py): how much it moves and how it looks
                style = MSTYLE.analyse(path, runner)
                print("Style: " + MSTYLE.describe(style))
                print(json.dumps(style, indent=1))
                record["style"] = style
            except (MSTYLE.StyleError, OSError, AttributeError, TypeError, ValueError) as exc:
                print(f"Style: not measured: {exc}")
        if path and want_speech:
            lang = (getattr(args, "speech_language", "") or facts.get("language") or "en")           # the language the speech is expected in: the owner's setting, else the video's own, else English (every brand here is English): a transcript in another script is thrown away
            record["speech"] = _speech(path, tmp, runner, env, post, loader, getattr(args, "data_dir", "data"), lang)
    if store is not None:
        _save_analysis(store, getattr(args, "brand", "") or "_shared", record)
    return code


TRENDING_CAP = 12


def _split_discover(items, terms):
    """(on_brand, trending): the discovered items that have a link AND mention the brand's world (at least half the words of one of its terms: the name, the research keywords and topics, the product terms, the competitors) are the
    audience voice that is SAVED; the rest are about other things (or cannot be opened). The terms come from the brand's own files (assets_find.terms_from_files), never from a list in the code."""
    from . import assets_find as AF
    mine, other = [], []
    for it in items:
        url = str(it.get("url") or "").strip()
        text = {"title": f"{it.get('title', '')} {it.get('summary', '')}"}
        about = any(AF.words(term) and AF.relevance(text, term) >= 0.5 for term in terms)
        (mine if about and url.startswith("http") else other).append(it)                 # saved only when about the brand AND openable: an item with no link can still suggest a topic, never be voice
    return mine, other


def _lane_ok(item, terms):
    """True when a discovered or lane item shares at least one word (four letters or more) with the brand's own terms (name, research keywords, topics, product terms, competitors). No link is needed: the lane holds topics for the seed suggestions, never audience voice (voice still needs a link)."""
    from . import assets_find as AF
    want = {w for t in terms for w in AF.words(t) if len(w) >= 4}
    return bool(want & set(AF.words(f"{item.get('title', '')} {item.get('summary', '')}")))


def _speech(path, tmp, runner, env, post, loader, data_dir, language="en"):
    """What is said in the video: the audio is made sendable with ffmpeg and the transcription backends are tried in their measured order (Groq, Cloudflare, Faster-Whisper, VibeVoice). Printed and returned."""
    from . import transcribe as TR
    try:
        out = TR.transcribe(path, workdir=tmp, which=(lambda name: name) if runner is not subprocess.run else None, language=language, backends=TR.order(Path(data_dir) / "_shared"), shared_dir=Path(data_dir) / "_shared", key=TR.env_key(env), post=post, loader=loader, cloudflare=TR.env_cloudflare(env), vibevoice=TR.env_vibevoice(env), runner=runner)
    except Exception as exc:                                                                 # noqa: BLE001 - a transcript that cannot be made is reported, never a crash
        why = getattr(exc, "message", str(exc))
        print(f"Speech: not captured: {why}")
        return {"captured": False, "why": apify_mod.cut_at_word(why, 600)}
    print(f"Speech route: {out['backend']} ({out['seconds']} s)" + (f" [audio {out['audio_minutes']} min, {out['audio_minutes_how']}]" if out.get("audio_minutes_how") else "") + (f" after: {'; '.join(f'{b}: {w[:60]}' for b, w in out['tried'])}" if out["tried"] else "") + f": {out['text'][:600]}")
    return {"captured": True, "backend": out["backend"], "language": out["language"], "text": out["text"][:6000], "tried": out["tried"]}


def _save_analysis(store, slug, record):
    """Keep the analysis in the repository (data/<brand or _shared>/extras/analyses.json), newest first, one per address, so it is not lost with the run's log."""
    shared = slug == "_shared"
    kept = (store.read_shared("analyses") if shared else store.read_extra(slug, "analyses")) or {}
    items = [i for i in kept.get("items", []) if i.get("url") != record["url"]]
    items.insert(0, record)
    body = {"note": "video analyses: facts, comment text, speech and pace, with the route each came by", "items": items[:100]}
    (store.write_shared("analyses", body) if shared else store.write_extra(slug, "analyses", body))
    print("Analysis saved: " + ("data/_shared/analyses.json" if shared else f"data/{slug}/extras/analyses.json") + f" ({len(items)} kept)")
    print("Saved record, in one line (what the file now holds; if any other line of this run's log or any summary of it differs, the file is the record): " + record_digest(record))


def record_digest(record):
    """One line made from the record that was just saved, never from anything else: address, uploader, posted, length, size, likes, comments, views, cuts and shots, Motion Score, comments captured, speech. Follow-up 13 item 9: Analyze #57's summary and its saved entry disagreed on nearly every number; the saved entry is the record, and this line says what it holds so a summary can be checked against it in one look."""
    facts, pace = record.get("facts") or {}, record.get("pace") or {}
    style = record.get("style") or {}
    size = f"{pace.get('width')}x{pace.get('height')}" if pace.get("width") else "size not measured"
    speech = record.get("speech") or {}
    return (f"{record.get('url')} | uploader {facts.get('uploader', 'unknown')} | posted {facts.get('posted', 'unknown')} | {facts.get('duration_s', pace.get('duration_s', '?'))} s | {size} | "
            f"likes {facts.get('likes', '?')} | comments {facts.get('comments', '?')} | views {facts.get('views', '?')} | "
            + (f"{pace.get('cuts')} cut(s) in {pace.get('shots')} shot(s), average shot {pace.get('avg_shot_s')} s" if pace else "pace not measured")
            + f" | Motion Score {style.get('motion_score', 'not measured')} | {len(record.get('comments') or [])} comment text(s) captured | speech "
            + ("captured via " + str(speech.get("backend")) if speech.get("captured") else "not captured"))


def run_pool(args, *, gateway_dir=None):
    import yaml
    providers = {}
    p = Path("ai_providers.yaml")
    if p.is_file():
        providers = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("providers") or {}
    entries, where = POOL.read(CONN.external_dir() / "omniroute_catalog")
    gw = POOL.gateway_platforms(gateway_dir or getattr(args, "gateway_dir", "") or None)
    if not entries:
        print("Pool candidates: " + where)
        return 0
    groups = POOL.mark(POOL.candidates(entries, providers, gw), POOL.load_official(), POOL.load_cleared())
    if not getattr(args, "all_providers", False):
        groups = POOL.official_only(groups)                                                  # official free tiers only, by default: the owner's file says which are the provider's own
    print("\n".join(POOL.render(groups, where)))
    print("Nothing was changed. To add a provider, approve it in ai_providers.yaml (and give the gateway its key); the catalogue is a researched list, not a promise.")
    return 0


def resolve_asset_brand(brand, query, brands_dir="brands"):
    """The brand slug whose own terms widen an asset search: the named brand when it is one, otherwise (brand empty or 'all') the brand whose slug, name or shop name the topic is. '' when none."""
    from .brands import list_brand_slugs
    slugs = list_brand_slugs(brands_dir)
    if brand and brand in slugs:
        return brand
    q = re.sub(r"[^a-z0-9]", "", str(query or "").lower())
    for slug in slugs:
        try:
            b = load_brand(slug, brands_dir)
        except Exception:                                                                    # noqa: BLE001
            continue
        names = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in (slug, getattr(b, "name", ""), str(getattr(b, "domain", "")).split(".")[0]) if x}
        if q and q in names:
            return slug
    return ""


def run_assets(args, store, now, *, get=default_get, post=default_post, environ=None):
    import os
    environ = dict(os.environ) if environ is None else environ
    settings = _settings(args)
    use = True
    if settings is not None and "openverse" in settings.get("services", {}):          # a settings file that predates the service leaves it on, as every new switch is
        use = SERVICES.allowed(settings, "openverse", "brief")[0]
    bearer = OPENVERSE.token(post, environ.get("OPENVERSE_CLIENT_ID", ""), environ.get("OPENVERSE_CLIENT_SECRET", "")) if use else ""
    if not args.query.strip():
        print("Assets: the topic is empty, so nothing was searched (an empty topic used to fetch random pictures and save them)")
        return 1
    from . import assets_find as AF
    brand, research = None, None
    slug_for_terms = resolve_asset_brand(args.brand, args.query, getattr(args, "brands_dir", "brands"))               # F19 item 30: brand "all" (Assets #69) is not a brand, so no term was derived and only the bare name was tried
    if slug_for_terms:
        try:
            brand = load_brand(slug_for_terms, getattr(args, "brands_dir", "brands"))
            import yaml
            rp = Path(getattr(args, "brands_dir", "brands")) / slug_for_terms / "research.yaml"
            research = yaml.safe_load(rp.read_text(encoding="utf-8")) if rp.is_file() else None
        except Exception:                                                                    # noqa: BLE001 - a brand that cannot be read only means no derived queries
            brand = None
    if slug_for_terms and slug_for_terms != (args.brand or ""):
        print(f"Assets: brand {args.brand!r} names no single brand; the topic {args.query!r} is the name of {slug_for_terms!r}, so that brand's own terms, shop and the Pixabay fallback are used")
    elif not brand:
        print(f"Assets: no single brand is named (brand {args.brand!r}), so only the topic itself is searched: no product terms, no brand shop, no competitor names are tried")
    found, report = AF.find_usable(get, args.query, args.kind, brand=brand, store=store, research=research, limit=args.limit, bearer=bearer, use_openverse=use, licence_ok_for_ads=not args.any_licence, pixabay_key=(environ.get("PIXABAY_API_KEY") or "").strip())
    which = next((t_["source"] for t_ in reversed(report["tried"]) if t_["kept"]), "nothing")
    for line in AF.report_lines(report):
        print(line)
    if not found:
        print(f"Assets: none usable found for {args.query!r} ({len(report['tried'])} search(es) tried); nothing was saved.")
        return 0
    print(f"Assets: {len(found)} {args.kind} result(s) from {which} for {args.query!r}" + (f" (found through {report['used']!r}, after the query itself gave nothing usable)" if report["used"] != args.query else "") + f" ({'a token' if bearer else 'anonymous'}):")
    for a in found:
        print(f"  - {a['title']} [{a['license'].upper()}] {a['page'] or a['url']} | credit: {OPENVERSE.credit_line(a)[:160]}")
    save_to = args.brand if args.brand and args.brand != "all" else (slug_for_terms or "")                   # F21 item 30: Assets #73 ran with brand "all", found 8 usable pictures from the brand site and saved none, because only an explicit brand saved; a topic that names one brand now saves for it
    if save_to and found:
        if save_to != args.brand:
            print(f"Assets: brand {args.brand!r} is not a single brand; the pictures are kept for {save_to!r}, the brand the topic names")
        kept = store.read_extra(save_to, "assets") or {"assets": []}
        terms = AF.brand_terms(brand, store, research) if brand is not None else [save_to.replace("_", " ")]       # old junk is taken out whenever the list is written, even when the brand file cannot be loaded (then by the brand's name)
        if terms:
            kept["assets"], removed = AF.clean_saved(kept["assets"], terms)
            if removed:
                print(f"Cleaned {len(removed)} saved asset(s) that are not this brand's: " + "; ".join(str(a.get("title") or a.get("url"))[:40] for a in removed[:6]))
        known = {a["url"] for a in kept["assets"]}
        kept["assets"] = ([dict(a, query=args.query, found_at=now) for a in found if a["url"] not in known] + kept["assets"])[:60]
        store.write_extra(save_to, "assets", kept)
        print(f"Kept for {save_to}: briefs can point the creative team to these (data/{save_to}/extras/assets.json).")
    return 0


def run_motion(args):
    entries, where = MOTION.read(CONN.external_dir() / "opus_video_prompts")
    found = MOTION.search(entries, args.query, args.limit, args.category)
    print(f"Motion formats from {where} ({len(entries)} prompts; categories: {', '.join(f'{k} {v}' for k, v in list(MOTION.categories(entries).items())[:5])}):")
    for e in found:
        print("  - " + MOTION.line(e))
    if not found:
        print("  nothing close enough (two shared words are needed; nothing is forced)")
    return 0


def ideabank_hooks(args, store, *, environ=None, runner=subprocess.run):
    """(video_facts, pace_fn, motion_entries) for the Idea Bank run, each None when switched off or not possible here: the owner's yt_dlp connection, ffmpeg on the machine, and the owner's opus_video_prompts connection."""
    import os
    import tempfile
    from . import videofetch
    environ = dict(os.environ) if environ is None else environ
    settings = _settings(args)
    on = settings is None or CONN.decide(settings, "yt_dlp")["on"]
    facts = None
    if on and (shutil.which("yt-dlp") or _has_module("yt_dlp")):
        followers = VMETA.followers_index(getattr(args, "data_dir", "data"))

        def read_facts(items, ids):
            with tempfile.TemporaryDirectory() as tmp:
                jar = videofetch.cookie_file([environ.get("TIKTOK_COOKIES")], Path(tmp) / "cookies.txt")          # ANSWERS M1 (Collect #141): the video facts never present an Instagram login (one logged-in Instagram try per run, across all steps); TikTok unchanged
                return VMETA.enrich_items(items, ids, run=runner, followers=followers, cookies=jar, now=_now(), limit=int(environ.get("CONTENTINTEL_VIDEO_FACTS_LIMIT") or 40))
        facts = read_facts
    pace = (lambda path: PACE.analyse(path, runner)) if shutil.which("ffmpeg") and shutil.which("ffprobe") else None
    motion = None
    if settings is None or CONN.decide(settings, "opus_video_prompts")["on"]:
        try:
            motion = MOTION.read(CONN.external_dir() / "opus_video_prompts")[0] or None
        except Exception:                                                          # noqa: BLE001 - a missing or damaged library only means no motion formats
            motion = None
    return facts, pace, motion


def _has_module(name):
    import importlib.util
    return importlib.util.find_spec(name) is not None


def _now():
    from . import sync as sync_mod
    return sync_mod.utc_now()


if __name__ == "__main__":                                                            # pragma: no cover
    sys.exit("run this through: python -m contentintel")
