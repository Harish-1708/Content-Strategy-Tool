"""Command line: python -m contentintel <command>.

Exit codes: 0 ok or warn, 1 error, 2 sync blocked, 3 baseline needs confirmation.
"""
import argparse
import copy
import dataclasses
import json
import secrets
import sys
from pathlib import Path
import os

from . import acceptance as acceptance_mod
from . import autoseeds as autoseeds_mod
from . import browser as browser_mod
from . import apify as apify_mod
from . import batch2_cli as batch2_mod
from . import stage_cli as stage_mod
from . import batch3_cli as batch3_mod
from . import intel_cli as intel_mod
from . import read_gate as read_gate_mod
from . import instagram_guard as instagram_guard_mod
from . import reviews_cli as reviews_mod
from . import facebook_posts as facebook_mod
from . import reddit_posts as reddit_mod
from . import agent_browser_trial as abtrial_mod
from . import learning as learning_mod
from . import velocity as velocity_mod
from . import observatory_ideas as obs_ideas_mod
from . import footage_cli as footage_mod
from . import footage_fetch as footage_fetch_mod
from .claude_client import Claude
from .contract import Failure, classify_message
from . import contract as contract_mod
from . import brief as brief_mod
from . import collectors as collectors_mod
from . import drive as drive_mod
from . import ideabank as ib_mod
from . import planner as planner_mod
from . import rules as rules_mod
from . import docs_archive as docs_mod
from . import evidence as evidence_mod
from . import health as health_mod
from . import providers as providers_mod
from . import research as research_mod
from . import research_tools as tools_mod
from . import sheets as sheets_mod
from . import sources as sources_mod
from . import sync as sync_mod
from . import videofetch as videofetch_mod
from .brands import BrandError, list_brand_slugs, load_brand
from .shopify_fetch import FetchError, fetch_sitemap_handles
from .store import Store, StoreError

EXIT = {"ok": 0, "warn": 0, "blocked": 2, "needs_baseline": 3}


def _common(p):
    p.add_argument("--data-dir", default="data")
    p.add_argument("--brands-dir", default="brands")
    p.add_argument("--sources-config", default=sources_mod.DEFAULT_PATH, help="the declared sources (sources.yaml)")


def build_parser():
    parser = argparse.ArgumentParser(prog="contentintel")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sync", help="fetch a brand catalogue and check it")
    _common(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--from-file", help="use a saved products.json instead of fetching")
    p.add_argument("--sitemap-file", help="saved sitemap handles (one per line) for the cross-check")
    p.add_argument("--sitemap", action="store_true", help="cross-check against the live sitemap")

    p = sub.add_parser("confirm-baseline", help="a person confirms the product count")
    _common(p)
    p.add_argument("--brand", required=True)
    p.add_argument("--count", required=True, type=int)
    p.add_argument("--by", required=True)

    p = sub.add_parser("reset-baseline", help="retire the baseline on purpose")
    _common(p)
    p.add_argument("--brand", required=True)
    p.add_argument("--by", required=True)

    p = sub.add_parser("confirm-removed", help="confirm a suspected product removal")
    _common(p)
    p.add_argument("--brand", required=True)
    p.add_argument("--product-id", required=True)
    p.add_argument("--by", required=True)

    p = sub.add_parser("sheets", help="update each brand's Google Sheet from the catalogue data")
    _common(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    p.add_argument("--sheets-config", default="sheets.yaml")

    p = sub.add_parser("docs", help="add each new Deep Research report to the Google Doc, one tab per report")
    _common(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--check", action="store_true", help="prove the Doc can be written (adds a test tab and removes it)")
    p.add_argument("--dry-run", action="store_true", help="show which tabs would be added; write nothing")

    p = sub.add_parser("ideabank", help="take new sourced items into each brand's Idea Bank: score them and save their files in Drive")
    _common(p)
    p.add_argument("--research-config", default="research.yaml")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--check", action="store_true", help="prove the Drive folder can be written (makes a test folder and removes it)")
    p.add_argument("--dry-run", action="store_true", help="say how many items would be added; change nothing")
    p.add_argument("--sheets-config", default="sheets.yaml", help="ideabank: where the brand's sheet is, to read the Rejected tab's Rescue marks and your Decisions")
    p.add_argument("--debug-dir", default="debug")
    p.add_argument("--browser-config", default="browser.yaml", help="ideabank: the browser settings, used to fetch a TikTok or Instagram video through the login when yt-dlp is refused")
    p.add_argument("--audit", action="store_true", help="download every saved file back from Drive and check it again (whole, readable, right type)")

    p = sub.add_parser("request", help="advanced mode: plan a request in your own words, then run it")
    _common(p)
    p.add_argument("action", choices=["plan", "run"])
    p.add_argument("--brand", required=True)
    p.add_argument("--research-config", default="research.yaml")
    p.add_argument("--browser-config", default="browser.yaml")
    p.add_argument("--sheets-config", default="sheets.yaml", help="run: where the brand's sheet is, to protect the rows you approved and read your rescues")
    p.add_argument("--debug-dir", default="debug")
    p.add_argument("--text", default="", help="plan: what you want, in your own words")
    p.add_argument("--tools", choices=["auto", "manual"], default="auto", help="plan: let Claude choose the tools, or choose them yourself")
    p.add_argument("--allow", default="", help="plan, with --tools manual: the tools allowed, comma separated (" + ", ".join(planner_mod.TOOLS) + ")")
    p.add_argument("--region", default="", help="plan: worldwide (the default) or a two-letter country code")
    p.add_argument("--apify-extra", action="store_true", help="plan: run Apify beside the browser for this request")
    p.add_argument("--formats", default="", help="plan: the kinds of content to look for, comma separated: " + ", ".join(planner_mod.FORMATS)
                   + " (words such as posts, reels, creators and AI content are understood)")
    p.add_argument("--request", default="", help="run: the request id, for example RQ-0001")
    p.add_argument("--changes", default="", help="run: changes to make to the plan before it runs")

    p = sub.add_parser("brief", help="write a creative brief from the Idea Bank rows marked Use")
    _common(p)
    p.add_argument("--brand", required=True)
    p.add_argument("--brief", default="", help="the rules folder name under briefs/, for example swoveralls-new-audience (not needed with --relabel)")
    p.add_argument("--ask", default="", help="what the brief is for, in your own words")
    p.add_argument("--request", default="", help="only use items found by this request")
    p.add_argument("--include-maybe", action="store_true", help="also use rows marked Maybe")
    p.add_argument("--ideas", default="", help="only these Idea Bank rows, for example IB-1017 or 'IB-1017, IB-1020' (each must be approved; blank uses every approved row)")          # ANSWERS H8
    p.add_argument("--kind", choices=["video", "static", "carousel", "cuts"], default="", help="what the concepts are: video (the default), static images for a designer, carousels of cards, or cuts (edits of the footage inventory); a revision keeps its brief's kind")
    p.add_argument("--for", dest="for_person", default="", help="who the brief is for (shown at the top of the document)")
    p.add_argument("--offer", default="", help="the ONE offer for this brief, as the brand's own site states it today (the tool reads the site fresh and prints the offer only when the site shows every number in it; otherwise it is dropped and reported as an error); blank means no offer is stated")
    p.add_argument("--revise", default="", help="revise a saved brief (for example BR-0001) that needs review: the checks' and the reviewer's problems are fixed, each round saved as a new brief that says which one it revises")
    p.add_argument("--rounds", type=int, default=2, help="with --revise: at most this many rounds, stopping as soon as a brief is ready")
    p.add_argument("--preflight", action="store_true", help="FOLLOW-UP 52: only check, in seconds, that at least one Idea Bank row is approved (Use); if none is, say exactly what to do and list the best-scored rows as labelled PROPOSALS (never approved by the tool)")
    p.add_argument("--propose", type=int, default=8, help="with --preflight: how many proposals to list when nothing is approved")
    p.add_argument("--relabel", action="store_true", help="give every saved brief that has no framing record one, worked out by code from its own words (no model call, the text is not changed)")
    p.add_argument("--research-config", default="research.yaml")
    p.add_argument("--sheets-config", default="sheets.yaml")
    p.add_argument("--briefs-dir", default="briefs")

    p = sub.add_parser("research", help="search the web for each brand, within your credit caps")
    _common(p)
    group = p.add_mutually_exclusive_group(required=False)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--check-providers", action="store_true",
                   help="prove each service works with one web and one news search (a few credits)")
    p.add_argument("--providers", default="",
                   help="comma-separated subset of serper_dev, tavily, serpapi (default: all with a key)")
    p.add_argument("--dry-run", action="store_true",
                   help="show the plan and which provider would take each query; spend nothing")
    p.add_argument("--max-queries", type=int, default=0, help="override the per-run limit")
    p.add_argument("--region", default="", help="worldwide or a two-letter country code, for this run only")
    p.add_argument("--compare", action="store_true",
                   help="run each of the first few searches on EVERY chosen service and compare")
    p.add_argument("--compare-queries", type=int, default=0,
                   help="how many searches compare mode may run on every service (default 5)")
    p.add_argument("--research-config", default="research.yaml")

    p = sub.add_parser("collect", help="collect competitor ads, social posts and deep research with a browser")
    _common(p)
    group = p.add_mutually_exclusive_group(required=False)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--sources", default="",
                   help="comma-separated: meta_ads, tiktok, instagram, deep_research "
                        "(default: the first three; Deep Research takes 10+ minutes and uses the account's quota, so name it)")
    p.add_argument("--dry-run", action="store_true", help="show the plan; open no browser")
    p.add_argument("--check", action="store_true",
                   help="open each site, confirm the login, and collect a handful of items")
    p.add_argument("--recon", action="store_true",
                   help="save pictures, page HTML and data samples from each site, for tuning browser.yaml")
    p.add_argument("--seeds", action="store_true",
                   help="write (or refresh) each brand's auto seeds with Claude and print them, without collecting")
    p.add_argument("--test-deep-research", action="store_true",
                   help="run ONE real, short Deep Research report to prove the whole path (takes 10+ minutes)")
    p.add_argument("--region", default="", help="worldwide or a two-letter country code for the ad searches, for this run only")
    p.add_argument("--rest", default="",
                   help="rest these accounts now (instagram, tiktok, gemini), without opening them: use it when a warning was seen on the site")
    p.add_argument("--rest-days", type=int, default=0, help="how many days --rest lasts (0: the setting for each site)")
    p.add_argument("--find-pages", action="store_true",
                   help="look now, with Serper and a reviewer, for the main Facebook page of every benchmark brand the Ad Library could not settle; nothing is collected")
    p.add_argument("--fresh", action="store_true",
                   help="collect again now, ignoring what was collected in the last days (the item caps still apply; a source that refuses falls back as before)")
    p.add_argument("--ignore-cooldown", action="store_true",
                   help="use accounts that are resting after a warning (do this only once you have dealt with the warning)")
    p.add_argument("--backend", choices=collectors_mod.BACKENDS, default="auto",
                   help="browser, apify, fallback (browser first, Apify if it fails), extra (both, merged), or auto (as research.yaml says)")
    p.add_argument("--research-config", default="research.yaml")
    p.add_argument("--browser-config", default="browser.yaml")
    p.add_argument("--debug-dir", default="debug")

    tools_mod.add_parsers(sub, _common)
    batch2_mod.add_parsers(sub, _common)
    stage_mod.add_parsers(sub, _common)
    batch3_mod.add_parsers(sub, _common)
    intel_mod.add_parsers(sub, _common)
    reviews_mod.add_parsers(sub, _common)
    facebook_mod.add_parsers(sub, _common)
    reddit_mod.add_parsers(sub, _common)
    abtrial_mod.add_parsers(sub, _common)
    learning_mod.add_parsers(sub, _common)
    velocity_mod.add_parsers(sub, _common)
    obs_ideas_mod.add_parsers(sub, _common)
    footage_mod.add_parsers(sub, _common)

    p = sub.add_parser("health", help="show how each source and route is doing, and which ones have earned trust")
    _common(p)
    p.add_argument("--json", action="store_true", help="print the rows as JSON")
    p.add_argument("--matrix", action="store_true", help="print what each source is, how it is reached and what it can and cannot give")
    p.add_argument("--clear", default="", help="say a problem is dealt with: SOURCE or SOURCE|ROUTE; its rest period is removed")
    p.add_argument("--browser-config", default="browser.yaml")

    p = sub.add_parser("acceptance", help="one small live call per route, from this machine, recorded in the acceptance ledger")
    _common(p)
    p.add_argument("--only", default="", help="comma-separated source names (default: every source with something to check)")
    p.add_argument("--plan", action="store_true", help="show what would be checked and what is missing; make no call")
    p.add_argument("--brand", default="", help="the brand whose catalogue is tried (default: the first one)")
    p.add_argument("--research-config", default="research.yaml")
    p.add_argument("--browser-config", default="browser.yaml")
    p.add_argument("--debug-dir", default="debug")

    p = sub.add_parser("evidence", help="show, check or export the shared evidence records built from what was collected")
    _common(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--brand")
    group.add_argument("--all", action="store_true")
    p.add_argument("--check", action="store_true", help="validate every record and its honesty rules; exit 1 on a problem")
    p.add_argument("--export", default="", help="write the records as JSON lines to this file")

    p = sub.add_parser("observatory", help="the research observatory: plan, monitor, report, history, prune, status (competitor stores, sitemaps, feeds and pages, read politely)")
    _common(p)
    p.add_argument("--browser-config", default="browser.yaml")
    try:
        from .observatory import commands as _obs_commands            # the arguments live with the command; a missing folder is reported when the command is used
        _obs_commands.add_arguments(p)
    except ImportError:
        p.add_argument("action")
        p.add_argument("rest", nargs="*")

    p = sub.add_parser("ai", help="the AI layer: plan, providers, usage, review, ask, check, eval, smoke, catalog (mock unless --live; catalog reads each provider's own model list and changes nothing)")
    _common(p)
    p.add_argument("action", choices=["plan", "providers", "usage", "review", "ask", "check", "eval", "smoke", "catalog", "rank", "connect", "health", "gateway"])          # ANSWERS-15: gateway = the build step's probe and fallback choice
    p.add_argument("--gateway-step", default="probe", choices=["probe", "fallback-ref"], help="gateway: probe the built FreeLLMAPI (and remember it as last known good when it passes), or print the build to fall back to")
    p.add_argument("--gateway-source", default="latest", help="gateway probe: which build this is (latest or fallback), for the version line")
    p.add_argument("--providers-config", default="ai_providers.yaml")
    p.add_argument("--health-config", default="ai_health.yaml", help="health: the owner's settings of the daily provider health run")
    p.add_argument("--message-file", default="", help="health: write a one-line summary here (the workflow uses it as the commit message)")
    p.add_argument("--lanes-config", default="ai_lanes.yaml")
    p.add_argument("--tasks-config", default="ai_eval_tasks.yaml")
    p.add_argument("--browser-config", default="browser.yaml")
    p.add_argument("--live", action="store_true", help="make real calls with real credentials (default: a scripted mock; no network, no spend)")
    p.add_argument("--data-class", default="public", choices=["public", "internal", "restricted"])
    p.add_argument("--all", action="store_true", help="providers: include the ones that are off")
    p.add_argument("--lane", default="", help="ask: the lane")
    p.add_argument("--text", default="", help="ask: the instruction")
    p.add_argument("--only", default="", help="check/eval: comma-separated providers")
    p.add_argument("--include-claude", action="store_true", help="eval: also run the Claude routes (they cost money)")
    p.add_argument("--jobs", default="all", help="rank: comma-separated jobs (foundation_json, story_extract_json, story_review_json, conflict_check_json) or all")
    p.add_argument("--runs", type=int, default=2, help="rank: runs of each probe per route")
    p.add_argument("--budget-minutes", type=float, default=0, help="rank: stop starting new jobs after this many minutes (0 = no budget); every job measured so far is written as soon as it is done (ANSWERS-E2)")
    p.add_argument("--apply", action="store_true", help="rank: write the measured order to data/_shared/ai_rankings.json (the order every later run uses)")
    p.add_argument("--strict", action="store_true", help="check: exit 1 on an external provider problem too")
    p.add_argument("--approve", default="", help="review: approve this item id")
    p.add_argument("--reject", default="", help="review: reject this item id")
    p.add_argument("--by", default="", help="review: who decided")
    p.add_argument("--note", default="", help="review: why")
    p.add_argument("--pile", action="store_true", help="review: print the review pile in numbers and set aside older duplicate items about one subject (nothing is deleted or decided)")
    p.add_argument("--correct-reasons", action="store_true", help="review: show the stale 'this lane requires human review' reasons on decided items and what they should read (changes nothing unless --confirm-rewrite)")
    p.add_argument("--confirm-rewrite", action="store_true", help="review --correct-reasons: really rewrite those reasons (OFF by default: only the owner orders it)")
    p.add_argument("--gateway-dir", default="gateway-src", help="the built, pinned gateway")
    p.add_argument("--workdir", default="ai-work", help="scratch folder for the gateway database and log")

    p = sub.add_parser("status", help="can generation use this catalogue right now?")
    _common(p)
    p.add_argument("--brand", required=True)
    return parser


def _sitemap_line(slug, domain, handles):
    """ANSWERS-20 (L04): one line on what the store's sitemap gave the cross-check. An EMPTY sitemap is said with its cause and is never evidence: the gate only warns (sitemap_empty), it never accepts a product-count drop from it and never marks a product removed from it."""
    from .shopify_fetch import LAST_SITEMAP as _LS
    info = _LS if _LS.get("domain") == domain else {}
    files = f" from {info['product_files']} product sitemap file(s)" if info.get("product_files") else ""
    if handles:
        return f"Sitemap cross-check: {slug}: {len(handles)} product address(es) read{files} of {domain}; compared with the feed by the gate"
    return (f"Sitemap cross-check: {slug}: EMPTY: {domain}'s sitemap listed no product" + (f" ({info['empty_why']})" if info.get("empty_why") else "")
            + "; NOT used as evidence: no drop is accepted and no product is marked removed because of it (the feed and the store's own product pages decide)")


def _sync_one(args, slug, store):
    brand = load_brand(slug, args.brands_dir)
    from . import brand_guard as _BG                                                          # FOLLOW-UP 71 item 4: the read-only wrong-brand guard inside Sync (nothing is changed)
    print(_BG.live_check_line("Sync " + slug, store.data_dir, args.brands_dir))
    raw = None
    if args.from_file:
        with open(args.from_file, encoding="utf-8") as fh:
            data = json.load(fh)
        raw = data["products"] if isinstance(data, dict) else data
    handles = None
    if args.sitemap_file:
        with open(args.sitemap_file, encoding="utf-8") as fh:
            handles = [line.strip() for line in fh if line.strip()]
    elif args.sitemap and raw is None:
        try:
            handles = fetch_sitemap_handles(brand.domain)
        except FetchError as exc:
            print(f"Sitemap cross-check skipped: {exc}")
        else:
            print(_sitemap_line(slug, brand.domain, handles))                                       # ANSWERS-20: the sitemap's own result is printed every sync (it was silent when it worked)
    registry, ledger = _health(args, store)
    result = sync_mod.run_sync(brand, store, raw_products=raw, sitemap_handles=handles, health=ledger)
    _save_health(ledger, store, args)
    probes = None
    if result.pending_removals:                                                                    # ask the store itself which of the suspected removals are real (Sync #118 listed 18 and 14 that read like variants)
        from .research_tools import default_get
        probes = sync_mod.probe_pending(brand.domain, result.pending_removals, lambda u: default_get(u, headers={"Accept": "application/json"}, timeout=20))
    for _line in sync_mod.record_catalogue_status(store, slug, result, probes, sync_mod.utc_now()):          # ANSWERS-10: available / out of stock / dormant / missing from feed, with history; never deletes a product
        print(_line)
    print(sync_mod.format_report(result, probes, sync_mod.utc_now(), store.load_registry(slug)))
    if result.state == "warn":
        print(f"::warning::{slug}: sync finished with warnings")
    return EXIT[result.state]


def _sheets(args, store):
    key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    brands = [load_brand(slug, args.brands_dir) for slug in slugs]
    if not key.strip():
        print("Google Sheets update skipped: the GOOGLE_SERVICE_ACCOUNT_JSON secret is not set.")
        print("::warning::Google Sheets update skipped: GOOGLE_SERVICE_ACCOUNT_JSON is not set")
        return 0
    config = sheets_mod.load_sheet_config(args.sheets_config, set(list_brand_slugs(args.brands_dir)))
    _, ledger = _health(args, store)
    health_rows = ledger.rows(sync_mod.utc_now()) if ledger is not None else None
    results = sheets_mod.run_sheets(
        brands, store, key_json=key, config=config, now=sync_mod.utc_now(), health_rows=health_rows,
        share_emails=sheets_mod.parse_emails(os.environ.get("SHEET_SHARE_EMAIL", "")),
        folder_id=sheets_mod.parse_folder_id(os.environ.get("SHEET_FOLDER_ID", "")),
        dry_run=args.dry_run, connect_fn=sheets_mod.connect)
    worst = 0
    for slug, report, error in results:
        if error:
            worst = 1
            print(f"{slug}: FAILED. {error}")
            print(f"::error::{slug}: Google Sheets update failed")
        else:
            print("\n".join(report.lines()))
            if not args.dry_run:
                print(_sync_approvals(next(b for b in brands if b.slug == slug), store, args))
    return worst


def _sync_approvals(brand, store, args):
    """Write the Use and Maybe marks the sheet holds into the repository's Idea Bank (each item's `approved`), so the repository agrees with the sheet right after a sheet update instead of waiting for the next Idea Bank run.
    The sheet stays the source of truth at brief time (a brief reads it live); this only keeps the saved flag from lagging behind it. Never stops the sheet update."""
    try:
        marked, note = _decided(brand, store, args)
        if marked is None:
            return note or f"{brand.slug}: approvals not synced (the sheet could not be read)"
        bank = ib_mod.normalise_bank(store.read_ideabank(brand.slug))
        approved, changed = set(marked), 0
        for idea_id, item in bank["items"].items():
            want = idea_id in approved and ib_mod.state_of(item) == "kept"
            if bool(item.get("approved")) != want:
                item["approved"], changed = want, changed + 1
        if changed:
            store.write_ideabank(brand.slug, bank)
        return f"{brand.slug}: approvals synced from the sheet: {changed} item(s) changed, {sum(1 for i in bank['items'].values() if i.get('approved'))} approved now"
    except Exception as exc:                                                              # noqa: BLE001 - the sheet update itself already succeeded
        return f"{brand.slug}: approvals not synced ({exc.__class__.__name__}: {str(exc)[:100]})"


_DOCS_CONNECT = None            # tests replace this; None means a real connection to Google
_DRIVE_CONNECT = None           # likewise for Google Drive
_HTTP_GET = None                # likewise for downloading pictures and videos; None means requests.get
_SHEETS_CONNECT = None          # likewise for reading the Idea Bank decisions


def _claude(settings, model=None):
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    return Claude(key, model=model or settings.claude_model, max_tokens=settings.claude_max_tokens,
                  prompt_max_tokens=settings.claude_prompt_max_tokens) if key else None


def _secondary_reader(args):
    """The second reader of Meta Ad Library pages (facebook-ads-library-mcp's parser), or None when the owner has switched the connection off or the settings cannot be read."""
    from . import adlibrary_secondary as second_mod
    settings = _hub_settings(args)
    return second_mod.make_reader(settings, collectors_mod._row) if settings is not None else None


def _hub_settings(args):
    """The platform's shared-service settings (observatory.yaml plus the owner's control changes), or None when they cannot be read: a broken observatory.yaml must never stop an unrelated command."""
    try:
        from . import services
        return services.load_settings(None, getattr(args, "data_dir", "data"))
    except Exception:                                   # noqa: BLE001
        return None


def _job_client(client, job):
    """The routed client asking the lane that is ranked for ONE job (the brief); any other client is returned as it is."""
    return client.for_job(job) if callable(getattr(client, "for_job", None)) else client


def _picture_judge(args, store):
    """FOLLOW-UP 70 item 7: the duplicate judge for the picture-hash layer (same free-pool lane as the AI-scout gate: duplicate_judge, never Claude). None when no pool route is configured: ambiguous pictures are then kept and labelled for a person."""
    try:
        from . import dup_judge as _DJ
        _jc = _routed(_NoClaude(), "autoseeds", args, store)
        _jc = _jc.for_job("duplicate_judge") if callable(getattr(_jc, "for_job", None)) else None
        return _DJ.make_judge(_jc, report={}) if _jc is not None else None
    except Exception:                                                                        # noqa: BLE001 - no judge: ambiguous pairs are stored and labelled, as before
        return None


def _routed(claude, purpose, args, store):
    """The module's Claude client, or an adapter that tries the AI Gateway first when the owner routed this purpose there (services.ai_gateway.routes.<purpose> = gateway_first). Unchanged by default."""
    hub = _hub_settings(args) if claude is not None else None
    if hub is None:
        return claude
    from . import services

    def stack():
        _, ledger = _health(args, store)
        router, _usage, _review, side, stack_notes, finish = services.ai_stack(store, ledger, os.environ, settings=hub)
        if not any(name != "claude" for name in getattr(router, "clients", {})):          # no free provider has a credential here: nothing to try first, Claude answers as it always did (and nothing is written)
            if side is not None:
                side.stop()
            why = "; ".join(str(n) for n in stack_notes if str(n).startswith(("APPLICATION", "SKIPPED"))) or "no free provider has a credential in this run"
            raise services.GatewayUnavailable(why)                                            # said out loud: a run never silently falls back to Claude
        return router, finish

    def ledger():                                                                             # AUDIT-FIX C03: when the gateway does not start, Claude's own calls still meet the dollar caps and are recorded in the same ledger
        from .ai import registry as _reg, usage as _usage
        return _usage.UsageLedger(Path(store.data_dir) / "_shared" / "ai_usage.json"), _reg.load_registry("ai_providers.yaml")
    return services.ai_client(hub, purpose, claude, stack_factory=stack, now_fn=sync_mod.utc_now, ledger_factory=ledger)


class _NoClaude:
    """The inner client of the seed judge: it never answers. The judge's lane is the pool only; when the pool has no answer the topics stay unjudged instead of using up Claude's cap on a nice-to-have."""
    model = "none"

    def json_task(self, system, user, max_tokens=None):
        raise RuntimeError("the pool had no answer and the seed judge never falls back to Claude")


def _seed_judge_client(args, store):
    """The routed client for the seed judge (route 'autoseeds', the job's own ranked lane seed_judge_json), or None when the owner has not routed that purpose to the gateway."""
    client = _routed(_NoClaude(), "autoseeds", args, store)
    return client.for_job("seed_judge") if callable(getattr(client, "for_job", None)) else None


def _voice_analyze_client(args, store):
    """The routed client for the voice quality monitor's term correction (its own ranked lane voice_analyze_json, pool only, never Claude), or None when the owner has not routed that purpose to the gateway."""
    client = _routed(_NoClaude(), "autoseeds", args, store)
    return client.for_job("voice_analyze") if callable(getattr(client, "for_job", None)) else None


def _print_apify_budget(apify, backend, out=print, today=None):
    """The money Apify says is left, before any Apify call of this run: printed whenever Apify can be used (not for a browser-only run). FOLLOW-UP 65 item 3d: with today's date (UTC unless given) a key whose cycle has ended is not counted as money, and the per-key reconciliation is printed."""
    if apify is not None and backend != "browser":
        import datetime as _dt
        for line in apify_budget_lines(apify, today if today is not None else _dt.datetime.now(_dt.timezone.utc).date().isoformat()):
            out(line)


def _catalogue_slug(brand_arg, slugs):
    """The brand whose public catalogue the acceptance check tries: the one asked for, or the first brand when the run is for all of them ('all' is not a brand: there is no brands/all/brand.yaml)."""
    return brand_arg if brand_arg and brand_arg != "all" else (slugs or [""])[0]


def _account_finder(args, store):
    """(find_accounts(brand) or None, why not): the last resort of the footage fetch when a brand's file and pages name no own account. Serper searches for the brand on each platform; the job's own routed AI client (the pool's ranked lane
    account_verify_json first, Claude last) confirms each candidate is the brand's real official account (account_find.py). None, with the reason, when there is no Serper search or no AI client: the run then says so."""
    from . import account_find as AF
    try:
        serper = _counted_serper(_search_providers(args, "discovery").get("serper_dev"), args, store, "account finder")          # AUDIT-FIX C05: charged to the shared Serper cap
        if serper is None:
            return None, "no Serper search is available to this run (SERPER_API_KEY is not set in this workflow, or search is switched off for discovery)"
        csettings = collectors_mod.load_collector_settings(getattr(args, "research_config", "research.yaml"))
        claude = _job_client(_routed(_claude(csettings), "idea_bank", args, store), "account_verify")
    except Exception as exc:                                                                 # noqa: BLE001 - never stops the fetch: the run says why there was no search
        return None, f"the search and reviewer could not be set up ({exc.__class__.__name__}: {str(exc)[:120]})"
    if claude is None or not hasattr(claude, "json_task"):
        return None, "no AI reviewer is available to confirm an account (the pool has no credential here and ANTHROPIC_API_KEY is not set)"

    def search(query):
        return [{"url": r.url, "title": r.title, "snippet": r.snippet} for r in serper.search(query, num=10)]
    review = AF.make_review(claude)
    return (lambda brand: AF.find_accounts(brand, search, review)), ""


def _counted_serper(serper, args, store, feature):
    """AUDIT-FIX C05: a Serper provider that one of the commands below uses directly (outside Research's own loop), wrapped so each of its searches is checked against and charged to the shared Serper cap
    (research.yaml providers.serper_dev, data/_shared/research_usage.json). None stays None; a provider that is not the real Serper.dev is returned as it is."""
    if store is None:
        from .store import Store
        store = Store(getattr(args, "data_dir", None) or "data")
    return research_mod.counted(serper, store, feature, config_path=getattr(args, "research_config", None) or "research.yaml")


def _search_providers(args, purpose):
    """The search providers a purpose may use, under the owner's switches (services.search). If the settings cannot be read the providers are built as they always were."""
    hub = _hub_settings(args)
    if hub is None:
        return providers_mod.build_providers(os.environ)
    from . import services
    return services.search_providers(hub, purpose, os.environ)


def _brand_drive_folders(brands_dir="brands"):
    """{brand name: Drive folder id} for every brand whose brand.yaml names one (drive_folder_id): the images go into THAT folder, the same way as the other brands' folders."""
    import yaml
    out = {}
    for path in sorted(Path(brands_dir).glob("*/brand.yaml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        fid = drive_mod.parse_folder_id(str(raw.get("drive_folder_id") or ""))
        if fid and raw.get("name"):
            out[str(raw["name"])] = fid
    return out


def _drive():
    """A Drive client for the Idea Bank folder, or None (with the reason) when the secrets are not set."""
    key, raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", ""), os.environ.get("IDEA_BANK_FOLDER_ID", "")
    folder = drive_mod.parse_folder_id(raw)
    if not folder or not key.strip():
        return None, "IDEA_BANK_FOLDER_ID" if not folder else "GOOGLE_SERVICE_ACCOUNT_JSON"
    session, email = (_DRIVE_CONNECT or drive_mod.connect)(key)
    client = drive_mod.DriveClient(session, folder, email)
    client.brand_folders = _brand_drive_folders()
    return client, ""


def _page_finder(claude, args):
    return _page_finder_status(claude, args)[0]


def _page_finder_status(claude, args):
    """(finder, why not). The finder for a benchmark brand the Ad Library could not settle: Serper to search, the routed AI client to confirm the main official Facebook page, a plain page read for its id. None, with the
    reason, when there is no Serper search (no key, or switched off for discovery) or no AI client: the benchmark is then left for a person, as before, and the run SAYS so."""
    serper = _counted_serper(_search_providers(args, "discovery").get("serper_dev"), args, None, "benchmark page finder")          # under the owner's search switches, like every other search; AUDIT-FIX C05: charged to the shared Serper cap
    if serper is None:
        return None, "no Serper search is available to this run (SERPER_API_KEY is not set in this workflow, or search is switched off for discovery)"
    if claude is None or not hasattr(claude, "json_task"):
        return None, "no AI client is available to confirm the page (ANTHROPIC_API_KEY is not set here)"
    getter = _get()

    def get_html(url):
        # First the tool says what it is: the same honest identity Research tools > pageid sends, which Facebook answered with the public page that carries the id (1.2 million characters for Hu Kitchen and Dude Wipes).
        return getter(url, headers={"User-Agent": "Mozilla/5.0 (compatible; content-strategy-tool; read-only research)", "Accept": "text/html", "Accept-Language": "en-US,en;q=0.9"}, timeout=25).text

    def get_html_as_browser(url):
        # The earlier identity, kept as a second try only: it is what read the ids that Collect #61 followed (Defi Snacks, Magic Spoon, Chobani, DudeRobe, Snuggie), so nothing that worked is lost.
        return getter(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}, timeout=20).text
    get_html.alt = get_html_as_browser
    from . import main_page
    return main_page.make_finder(serper, claude, get_html), ""


def _get():
    if _HTTP_GET is not None:
        return _HTTP_GET
    import requests
    return requests.get


_VIDEO_RUNNER = None                  # tests put a fake here


def _video_browser_factory(args):
    """The logged-in browser as a second route to a post's video, if there is a login to use (None if not)."""
    path = getattr(args, "browser_config", None)
    if not path:
        return None
    try:
        browser_cfg = browser_mod.load_browser_settings(path)
        creds = _site_creds(browser_cfg, os.environ)
    except Exception:                                                     # no browser settings: yt-dlp alone is still tried
        return None
    if not (creds.get("tiktok") or {}).get("cookies"):                  # ANSWERS M1: only TikTok may use its login here; the Instagram login is never presented by the video step (one try per run)
        return None

    def factory(site):
        if site == instagram_guard_mod.SITE:
            raise browser_mod.BrowserError("the saved Instagram login is not presented by the video step (one logged-in Instagram try per run, across all steps, owner rule 2 Jan 2027); the cover picture is kept")
        return (_BROWSER_FACTORY or _real_factory)(browser_cfg, creds, getattr(args, "debug_dir", None) or "debug")(site)
    return factory


def _ad_browser_factory(args):
    """The browser, for fetching a fresh picture or video link from a Meta ad's own Ad Library page (None if its settings cannot be read)."""
    path = getattr(args, "browser_config", None)
    if not path:
        return None
    try:
        browser_cfg = browser_mod.load_browser_settings(path)
        creds = _site_creds(browser_cfg, os.environ)
    except Exception:
        return None
    return lambda site: (_BROWSER_FACTORY or _real_factory)(browser_cfg, creds, getattr(args, "debug_dir", None) or "debug")(site)


def _video_runner(args=None):
    """The function that fetches a post's real video: yt-dlp first, then the logged-in browser if the platform refuses yt-dlp. None when
    neither is available (the cover picture is kept)."""
    if _VIDEO_RUNNER is not None:
        return _VIDEO_RUNNER
    import shutil
    ytdlp = videofetch_mod.ytdlp_download if shutil.which("yt-dlp") else None
    factory = _video_browser_factory(args) if args is not None else None
    return videofetch_mod.layered_runner(factory=factory, ytdlp=ytdlp) if (ytdlp or factory) else None


def _read_sheet(what, reader, brand, store, args):
    """(what the sheet says, a note). Never an error that stops the run: the sheet may not be set up yet, or Google may hiccup. A mistake in this
    program (a missing option, a wrong call) is NOT hidden: it is raised, so it shows in the first run and in the tests."""
    key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not key or getattr(args, "dry_run", False):
        return None, ""
    try:
        config = sheets_mod.load_sheet_config(args.sheets_config, set(list_brand_slugs(args.brands_dir)))
        if not sheets_mod.has_spreadsheet(brand, store, config):          # nothing to read, and reading must never create a spreadsheet
            return None, ""
        return reader(brand, store, key_json=key, config=config, share_emails=[], folder_id=None, connect_fn=_SHEETS_CONNECT or sheets_mod.connect), ""
    except (AttributeError, TypeError, NameError):
        raise
    except Exception as exc:
        return None, f"{brand.slug}: {what} could not be read ({exc.__class__.__name__}: {str(exc)[:100]})"


def _rescues(brand, store, args):
    """(ids a person marked Use or Maybe on the Rejected tab, a note)."""
    got, note = _read_sheet("the Rejected tab (for rescues)", sheets_mod.fetch_rescues, brand, store, args)
    return got or [], note


def _decided(brand, store, args):
    """(ids a person marked Use or Maybe on the Idea Bank tab, a note): the tool never removes what a person has approved. None, not an empty list,
    when the sheet could not be read: 'nobody is approved' and 'we do not know' are different, and only the first may lift a protection."""
    got, note = _read_sheet("your Decisions", sheets_mod.fetch_decisions, brand, store, args)
    return (None if got is None else sorted(i for i, d in got.items() if d.get("decision") in ("use", "maybe"))), note


def _cookie_secrets():
    """The cookies the video step may hand to yt-dlp. ANSWERS M1 (Collect #141, 2 Jan 2027: yt-dlp presented INSTAGRAM_COOKIES, an older capture, after the run's one try had met Instagram's login page):
    Instagram gets NONE (one logged-in Instagram try per run, across all steps, owner rule 2 Jan 2027: the main read is that try; videos are read logged out, Apify carries Instagram). TikTok is unchanged."""
    if os.environ.get("INSTAGRAM_COOKIES") and not _RUN.get("ig_video_line_said"):
        print(instagram_guard_mod.video_login_line())
        _RUN["ig_video_line_said"] = True
    return {"instagram": "", "tiktok": os.environ.get("TIKTOK_COOKIES", "")}


def _skipped_brands(brand, brands_dir):
    """The brand names the owner marked `skip` under ads.benchmark_pages in the brand's research.yaml, plus (ANSWERS-11) the pages the benchmark checker auto-skipped while its owner switch is on."""
    pages = research_mod.load_brand_research(brand, root=brands_dir)["collect"]["ads"]["benchmark_pages"]
    return [name for name, value in pages.items() if value == "skip"] + _auto_skipped(brand, pages)


def _auto_skipped(brand, pages):
    """ANSWERS-11: the benchmark checker's auto-skips for this brand (data/<brand>/research/benchmark_checks.json of this command's data folder), while research.yaml collectors.benchmarks.check_fit is on."""
    from . import benchmark_check as _BC
    if not _BC.check_fit_on(_RUN.get("research_config") or "research.yaml"):
        return []
    have = {n for n, v in pages.items() if v == "skip"}
    return [name for name, _why in _BC.auto_skips(_BC.load_checks(_RUN.get("data_dir") or "data", brand.slug)).values() if name not in have]


def _ideabank(args, store):
    settings = ib_mod.load_settings(args.research_config)
    csettings = collectors_mod.load_collector_settings(args.research_config)
    drive, missing = _drive()
    if args.check:
        if drive is None:
            print(f"Idea Bank Drive check skipped: the {missing} secret is not set.")
            return 0
        facts = drive.check()
        if facts["left_behind"]:
            print(f"Idea Bank Drive works: the folder '{facts['name']}' is in a Shared Drive and a test folder could be made in it, but the "
                  f"test folder could not be removed ({facts['left_behind']}) Delete the folder called '{drive_mod.TEST_FOLDER}' by hand. "
                  f"Saving files is not affected, because the tool never deletes anything. Shared with {drive.email}.")
        else:
            print(f"Idea Bank Drive works: the folder '{facts['name']}' is in a Shared Drive, and a test folder was made and removed. "
                  f"Shared with {drive.email}.")
        return 0
    if not settings.enabled:
        print("The Idea Bank is switched off (ideabank.enabled in research.yaml).")
        return 0
    if not (args.all or args.brand):
        print("Error: choose --brand NAME, --all or --check")
        return 1
    if drive is None:
        print(f"Files will not be saved in Drive: the {missing} secret is not set.")
    now = sync_mod.utc_now()
    claude = _routed(_claude(csettings), "idea_bank", args, store)
    budget = ib_mod.ClaudeBudget(store, now, settings.claude_monthly_calls) if claude else None
    _RUN["claude_budget"] = budget or ib_mod.ClaudeBudget(store, now, settings.claude_monthly_calls)          # ANSWERS-13: the allowance lines are printed when the run ends
    registry, ledger = _health(args, store)
    video_facts, pace_fn, motion_entries = tools_mod.ideabank_hooks(args, store)
    for slug in list_brand_slugs(args.brands_dir) if args.all else [args.brand]:
        brand = load_brand(slug, args.brands_dir)
        rescues, note = _rescues(brand, store, args)
        protected, note2 = _decided(brand, store, args)
        _, lines = ib_mod.run_ideabank(brand, store, settings=settings, now=now, claude=claude, drive=drive, get=_get(),
                                       dry_run=args.dry_run, budget=budget, skip_brands=_skipped_brands(brand, args.brands_dir),
                                       audit=args.audit, video_runner=_video_runner(args), cookies=_cookie_secrets(), rescues=rescues, protected=protected,
                                       browser_factory=_ad_browser_factory(args), health=ledger, video_facts=video_facts, pace_fn=pace_fn, motion_entries=motion_entries, picture_judge=_picture_judge(args, store))
        if not args.dry_run:
            lines = list(lines) + _auto_decide(brand, store, args, claude, budget, now)               # ANSWERS-5: the AI decides open rows only at high confidence; printed in the Idea Bank summary
        print("\n".join([n for n in (note, note2) if n] + lines))
    _save_health(ledger, store, args)
    return 0


def _auto_decide(brand, store, args, claude, budget, now):
    """ANSWERS-5: the Idea Bank tab's owner columns (Decided by, AI reason) and the AI auto-decide (quality.yaml idea_auto_decide, ON by default). The free pool first (its own ranked lane,
    idea_decide_json, through the Idea Bank's routed client), Claude last under the monthly allowance. Returns the lines for the Idea Bank summary; a sheet that cannot be reached is said, never an
    error that stops the run."""
    if not os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip():
        return [f"{brand.slug}: AI auto-decide: skipped: the GOOGLE_SERVICE_ACCOUNT_JSON secret is not set, so the Idea Bank tab cannot be read"]
    got, note = _read_sheet("the Idea Bank tab (AI auto-decide)", lambda b, s, **kw: sheets_mod.auto_decide_ideas(b, s, client=claude, budget=budget, now=now, **kw), brand, store, args)
    return list(got or []) + ([note] if note else [])


def _request(args, store):
    brand = load_brand(args.brand, args.brands_dir)
    settings = ib_mod.load_settings(args.research_config)
    csettings = collectors_mod.load_collector_settings(args.research_config)
    now = sync_mod.utc_now()
    claude = _routed(_claude(csettings), "planning", args, store)
    budget = ib_mod.ClaudeBudget(store, now, settings.claude_monthly_calls)
    _RUN["claude_budget"] = budget                                                                   # ANSWERS-13
    context = ib_mod.brand_context(brand, store)
    try:
        if args.action == "plan":
            region = collectors_mod.ads_country(args.region, "--region") if args.region.strip() else "ALL"
            region = "worldwide" if region == "ALL" else region.lower()
            ticked = [t.strip() for t in args.allow.split(",") if t.strip()]
            request = planner_mod.plan_request(store, brand, claude, budget, settings, text=args.text, mode=args.tools, ticked=ticked,
                                               region=region, now=now, apify_extra=args.apify_extra, context=context,
                                               formats=args.formats)
            print("\n".join(planner_mod.render_plan(request, planner_mod.estimate(request["plan"], settings))))
            print(f"\nNothing has been searched yet. To run it as it is: run mode of the Request workflow with request id {request['id']}. "
                  "To change it first, put what you want changed in the changes box.")
            return 0
        request = store.read_request(brand.slug, args.request)
        if request is None:
            print(f"Error: there is no request {args.request or '(none given)'} for {brand.slug}")
            return 1
        request = planner_mod.revise_request(store, brand, request, claude, budget, settings, changes=args.changes, now=now, context=context)
        if args.changes.strip():
            print("The plan after your changes:")
            print("\n".join(planner_mod.render_plan(request, planner_mod.estimate(request["plan"], settings))))
        return _run_request(args, store, brand, request, settings, csettings, claude, budget, now)
    except (planner_mod.PlanError, drive_mod.DriveError) as exc:
        print(f"Error: {exc}")
        return 1


def _prime_known(args, store, brands):
    """FOLLOW-UP 58 (dedupe before spend, wired live): hand the route ladder every address the brands' Idea Banks already hold, so an Apify read that names a specific page the bank has is skipped before any
    spend. A bank that cannot be read leaves the set empty (nothing is skipped: the old behaviour). Prints one line."""
    from . import route_ladder as RL
    from . import dupgate as DG
    addrs = []
    for b in brands:
        try:
            bank = store.read_ideabank(b.slug) or {}
        except Exception:                                                                  # noqa: BLE001 - an unreadable bank skips nothing
            continue
        for it in (bank.get("items") or {}).values():
            for k in ("url", "source_url", "canonical_url", "link"):
                u = it.get(k) if isinstance(it, dict) else None
                if u:
                    addrs.append(DG.canonical_url(u))
    n = RL.set_known(addrs)
    qn = RL.load_query_memory("data")                                                      # FOLLOW-UP 60 item 1: what each search/hashtag read found last time
    print(f"route ladder: query memory holds {qn} earlier search/hashtag read(s); one asked again within the cooldown after finding nothing new is skipped before any spend (apify_gateway.yaml query_cooldown_hours)")
    from . import ab_prefetch as _AB
    from . import apify_gateway as _GWc
    _c = _GWc.load_config()
    print(f"route ladder: {n} address(es) already in the Idea Bank are known before any Apify spend (reads for those pages are skipped; switch prefetch_skip in apify_gateway.yaml)")
    print(f"route ladder: pre-fetch arm {_AB.arm().upper()} (prefetch_skip {'on' if _c.get('prefetch_skip') else 'OFF'}, search cooldown {_c.get('query_cooldown_hours')} h; the Collect input prefetch = off runs the baseline arm for the A/B pair)")
    return n


def _collect_reserve(settings, store):
    """FOLLOW-UP 54: the Collect step reads its Apify allowance from `apify_monthly_items - used`. The gateway lowers that ceiling to what Collect may spend now (its own reserve, then the surplus), so the
    existing Collect code stays exactly as it was and still cannot take another feature's reserve. Prints the gateway's line. Switched off with apify_gateway.yaml gateway.enabled: false."""
    from . import apify_gateway as GW
    cfg = GW.load_config()
    if not cfg["enabled"]:
        return settings
    now = sync_mod.utc_now()
    usage = store.load_usage()
    used = research_mod.Ledger(usage, now[:7]).month_used("apify_items")
    GW.set_feature("collect")
    cap, _src = GW.effective_cap(settings.apify_monthly_items, usage, now[:7], now[:10], cfg)          # FOLLOW-UP 64 item 5: the ask follows the LIVE cap, not the configured number (which could be lower than what the live keys hold)
    d = GW.preflight("collect", max(0, cap - int(used)), usage, now[:7], now[:10], cfg, settings.apify_monthly_items, record=False)          # FOLLOW-UP 74 item 9: the planning ask is not a read
    print(d.line)
    return dataclasses.replace(settings, apify_monthly_items=int(used) + int(d.allowed))


def _run_request(args, store, brand, request, settings, csettings, claude, budget, now):
    rsettings = dataclasses.replace(research_mod.load_settings(args.research_config), region_override=research_mod._country(request["region"], "region"))
    browser_cfg = browser_mod.load_browser_settings(args.browser_config)
    creds = _site_creds(browser_cfg, os.environ)
    apify = apify_mod.build_apify(os.environ)
    factory = (_BROWSER_FACTORY or _real_factory)(browser_cfg, creds, args.debug_dir)
    drive, missing = _drive()
    started = now

    def collect_runner(cfg_raw, sources):
        cfg = collectors_mod.parse_collect_config(cfg_raw, f"{brand.slug} request {request['id']}")
        backend = "extra" if request["apify_extra"] and apify else collectors_mod.effective_backend("auto", csettings)
        result = collectors_mod.run_collect(
            [brand], store, browser_factory=factory, creds=creds, settings=dataclasses.replace(csettings, benchmarks_enabled=False, auto_enabled=False),
            browser_cfg=browser_cfg, ledger_cls=research_mod.Ledger, sources=sources, now=now, run_id=secrets.token_hex(4),
            configs={brand.slug: cfg}, root=args.brands_dir, apify=apify, claude=claude, backend=backend)
        return [f"{r.source} {r.status}: {r.detail}"[:160] for r in result.brands.get(brand.slug, [])]

    def research_runner(queries):
        providers = _search_providers(args, "general_research")
        if not providers:
            raise RuntimeError("no search API key is set (TAVILY_API_KEY, SERPER_API_KEY, SERPAPI_API_KEY)")
        base = copy.deepcopy(research_mod.load_brand_research(brand, args.brands_dir))
        base["queries"] = [{"q": q} for q in queries]
        base["auto"] = {"brand": False, "competitors": False, "topics": False}
        result = research_mod.run_research([brand], store, providers=providers, settings=rsettings, now=now, configs={brand.slug: base},
                                           root=args.brands_dir)
        rep = result.brands[brand.slug]
        return [f"{len(queries)} searches planned, {len(rep.failed)} failed"]

    def ideabank_runner(req, queries):
        web = planner_mod.web_sources_for(research_mod.research_sources(store.read_searches(brand.slug)), queries) if queries else None
        rescues, note = _rescues(brand, store, args)
        protected, note2 = _decided(brand, store, args)
        new_items, lines = ib_mod.run_ideabank(brand, store, settings=settings, now=now, claude=claude, drive=drive, get=_get(),
                                   request={"id": req["id"], "region": req["region"], "occasion": req.get("occasion", ""), "text": req["text"],
                                            "formats": req.get("formats") or []},
                                   web_sources=web, budget=budget if claude else None, since=started,
                                   skip_brands=_skipped_brands(brand, args.brands_dir), video_runner=_video_runner(args), cookies=_cookie_secrets(),
                                   rescues=rescues, protected=protected, browser_factory=_ad_browser_factory(args), picture_judge=_picture_judge(args, store))
        return new_items, [n for n in (note, note2) if n] + lines

    done = planner_mod.execute_request(store, brand, request, now=now, collect_runner=collect_runner, research_runner=research_runner,
                                       ideabank_runner=ideabank_runner)
    print(f"Request {done['id']} finished: {done['status']}")
    print("\n".join(done["run"]["notes"]))
    print(f"{len(done['run']['items_added'])} item(s) are now in the Idea Bank. Run the Sheets update, review the Idea Bank tab, "
          "mark the rows you want as Use, then run the Brief workflow.")
    return 0 if done["status"] in ("done", "partial") else 1


def _brief_preflight(args, store, brand, key, config):
    """FOLLOW-UP 52 (Brief #51 DeFi: 241 decisions all blank, nothing marked Use; the run spent 5 minutes on the story bank and then failed in 3 seconds): the approval check comes FIRST and takes seconds. With nothing approved it says exactly what to do and lists the best-scored rows as PROPOSALS: a proposal is never an approval, only a person's Use in the Decision column is."""
    decisions = sheets_mod.fetch_decisions(
        brand, store, key_json=key, config=config, share_emails=sheets_mod.parse_emails(os.environ.get("SHEET_SHARE_EMAIL", "")),
        folder_id=sheets_mod.parse_folder_id(os.environ.get("SHEET_FOLDER_ID", "")), connect_fn=_SHEETS_CONNECT or sheets_mod.connect)
    bank = store.read_ideabank(brand.slug)
    approved = brief_mod.approved_items(bank, decisions, bool(getattr(args, "include_maybe", False)), getattr(args, "request", "") or "")
    marked = sum(1 for d in decisions.values() if brief_mod.normalise_decision((d or {}).get("decision")))
    print(f"{brand.slug}: brief pre-flight: {len(approved)} approved (Use) Idea Bank item(s); {marked} of {len(bank['items'])} row(s) carry any decision")
    from . import idea_decisions as _IDS
    print(_IDS.approved_by_line(brand.slug, decisions, [i["id"] for i in approved]))          # ANSWERS-5: an AI's Use is labelled as the AI's, never passed off as a person's
    named_ids = brief_mod.parse_idea_ids(getattr(args, "ideas", "") or "")
    if approved and named_ids:                                                              # ANSWERS I5 (Brief #76, 29 Dec 2026: the named row was checked only after 7.5 minutes of story refresh): the rows named in the ideas box are checked here, in seconds
        named = brief_mod.approved_items(bank, decisions, bool(getattr(args, "include_maybe", False)), getattr(args, "request", "") or "", named_ids)
        print(f"{brand.slug}: brief pre-flight: " + brief_mod.named_ideas_note(bank, decisions, named_ids, named, bool(getattr(args, "include_maybe", False))))
        if not named:
            print(f"{brand.slug}: brief pre-flight: STOPPED before anything was spent: none of the Idea Bank rows named in the ideas box can be used (see the line above). Name a row marked Use, or leave the ideas box blank to use every approved row ({len(approved)} now).")
            return 1
        approved = named
    if approved:
        print(f"{brand.slug}: brief pre-flight: OK, the brief can be written from {len(approved)} item(s): " + ", ".join(i["id"] for i in approved[:8]) + (" ..." if len(approved) > 8 else ""))
        return 0
    open_rows = [i for k, i in bank["items"].items() if ib_mod.state_of(i) == "kept" and not brief_mod.normalise_decision((decisions.get(k) or {}).get("decision"))]
    open_rows.sort(key=lambda i: -float(i.get("score") or 0))
    print(f"{brand.slug}: brief pre-flight: STOPPED before anything was spent: no Idea Bank item is approved. Open the Idea Bank tab, set the Decision column to Use on the rows you want the brief built from, run the Update Google Sheets workflow (or wait for it), then run Brief again.")
    print(f"{brand.slug}: WHAT TO DO IN THE SHEET: in the {brand.slug} sheet's Idea Bank tab, set Decision = Use on AT LEAST ONE row (Maybe counts only when the run asks for include_maybe); a proposal below is never an approval")          # AUDIT-FIX W18: the one sheet action, in plain words
    print(f"{brand.slug}: PROPOSALS (labelled; none of them is approved, the tool never approves for you): the {min(len(open_rows), max(1, args.propose))} best-scored undecided kept row(s) to start from:")
    for i in open_rows[:max(1, args.propose)]:
        print(f"  PROPOSED {i['id']}  score {i.get('score')}  {i.get('platform', '')}  {str(i.get('title') or i.get('text') or '')[:70]}  {i.get('url', '')}")
    if not open_rows:
        print(f"{brand.slug}: there is no kept, undecided row either: run Collect (and Inspiration) first so there is something to approve.")
    return 1


def _brief(args, store):
    brand = load_brand(args.brand, args.brands_dir)
    from . import brand_guard as _BG                                                          # FOLLOW-UP 71 item 4: the read-only wrong-brand guard inside Brief (nothing is changed)
    print(_BG.live_check_line("Brief", store.data_dir, args.brands_dir))
    for bid, decision, per in brief_mod.relabel_stored(store, brand.slug):                   # F28: every brief run first gives the older briefs their framing record (derived by code from their own words, text unchanged)
        print(f"{brand.slug}: {bid}: framing recorded afterwards from its own words: {decision} ({', '.join(per)})")
    if (os.environ.get("ANTHROPIC_API_KEY") or "").strip():                                  # F29: the older briefs are then DECIDED by the model from their own evidence (the free pool first, Claude last), in this same run: no full brief is needed for it to take effect
        try:
            settings0 = ib_mod.load_settings(args.research_config)
            csettings0 = collectors_mod.load_collector_settings(args.research_config)
            client0 = _job_client(_routed(_claude(csettings0, settings0.brief_models[0]), "brief", args, store), "framing")           # FOLLOW-UP 31 RF1/RF3: the framing question is a short yes/no-style classification: it has its OWN ranked lane (framing_json), not the long-brief lane that timed out 13 times
            brief_mod.redecide_stored(store, brand.slug, brand.name, client0, say=lambda line: print(line, flush=True))
        except Exception as exc:                                                              # noqa: BLE001 - the code-derived labels stand
            print(f"{brand.slug}: framing re-decide skipped: {exc.__class__.__name__}: {str(exc)[:120]}")
    if getattr(args, "relabel", False):
        return 0
    if not args.brief:
        print("Error: say which rules folder to use (--brief)")
        return 1
    _resolved, _note = rules_mod.resolve_rules(args.briefs_dir, args.brief, brand.slug)
    if _note:
        print(f"{brand.slug}: {_note}")
        args.brief = _resolved
    else:
        print(f"{brand.slug}: rules: briefs/{args.brief}/rules.yaml, the folder you named (no default needed)")
    try:                                                                                    # FOLLOW-UP 60 item 12 (Brief #65 had no CANON STATE line): the canon the brief will use, stated before it is written
        from . import batch2_cli as _b2, canon as _canon
        _b2._auto_canon(_canon.Registry(store.data_dir, brand.slug), brand.slug, sync_mod.utc_now())
    except Exception as exc:                                                                # noqa: BLE001 - a status line never stops a brief
        print(f"{brand.slug}: CANON STATE not read ({exc.__class__.__name__}: {str(exc)[:100]})")
    path = Path(args.briefs_dir) / args.brief / "rules.yaml"
    if not path.is_file():
        found = rules_mod.rules_folders_for(Path(args.briefs_dir), brand.slug)                  # FOLLOW-UP 33 §1.4 (Brief #39 stopped after 8 minutes: the rules folder named was 'duderobe', the real one is 'duderobe-swipe-to-robe')
        print(f"Error: there is no rules file {path}. The rules folder(s) for {brand.slug}: " + (", ".join(found) if found else "none") + ". Re-run with the 'brief' input set to one of them (rules belong to one brief, so none is substituted)")
        return 1
    ruleset = rules_mod.load_ruleset(path)
    if ruleset.brand != brand.slug:
        print(f"Error: the brief '{args.brief}' belongs to {ruleset.brand}, not {brand.slug}")
        return 1
    settings = ib_mod.load_settings(args.research_config)
    csettings = collectors_mod.load_collector_settings(args.research_config)
    key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        print("Error: writing a brief needs the ANTHROPIC_API_KEY secret")
        return 1
    if not key.strip():
        print("Error: the approved rows are read from the Google Sheet, so the GOOGLE_SERVICE_ACCOUNT_JSON secret is needed")
        return 1
    now = sync_mod.utc_now()
    config = sheets_mod.load_sheet_config(args.sheets_config, set(list_brand_slugs(args.brands_dir)))
    if getattr(args, "preflight", False):
        return _brief_preflight(args, store, brand, key, config)
    try:                                                                                    # ANSWERS-8: canon decisions made in the sheet since the last Sheets update count in THIS brief
        for line in sheets_mod.read_canon_live(brand, store, key_json=key, config=config, share_emails=sheets_mod.parse_emails(os.environ.get("SHEET_SHARE_EMAIL", "")),
                                               folder_id=sheets_mod.parse_folder_id(os.environ.get("SHEET_FOLDER_ID", "")), connect_fn=_SHEETS_CONNECT or sheets_mod.connect, now=now):
            print(line)
        from . import canon as _canon_live
        print(_canon_live.Registry(store.data_dir, brand.slug).version_line(brand.slug))
    except Exception as exc:                                                                # noqa: BLE001 - the registry as last saved is used, and that is said
        print(f"{brand.slug}: canon NOT read live from the sheet ({exc.__class__.__name__}: {str(exc)[:100]}); the canon as last saved in data/{brand.slug}/registry is used")
    try:
        decisions = sheets_mod.fetch_decisions(
            brand, store, key_json=key, config=config, share_emails=sheets_mod.parse_emails(os.environ.get("SHEET_SHARE_EMAIL", "")),
            folder_id=sheets_mod.parse_folder_id(os.environ.get("SHEET_FOLDER_ID", "")), connect_fn=_SHEETS_CONNECT or sheets_mod.connect)
        drive, missing = _drive()
        if drive is None:
            print(f"Pictures will not be placed in the brief and the file will not be saved in Drive: the {missing} secret is not set.")
        previous = None
        if args.revise:
            previous = next((r for r in store.list_briefs(brand.slug) if r["id"] == args.revise.strip()), None)
            if previous is None or not previous.get("content"):
                print(f"Error: {'there is no brief ' + args.revise if previous is None else args.revise + ' has no saved content (briefs made before Update 73 v4 kept none)'}: make it again")
                return 1
            if previous.get("brief") != args.brief:
                print(f"Error: {args.revise} was made under the rules '{previous.get('brief')}', not '{args.brief}'")
                return 1
            args.ask = args.ask or previous["ask"]
        budget = ib_mod.ClaudeBudget(store, now, settings.claude_monthly_calls)
        _RUN["claude_budget"] = budget                                                               # ANSWERS-13
        record = None
        for round_no in range(1, (max(1, args.rounds) if previous else 1) + 1):
            record = brief_mod.make_brief(
                brand, store, brief_name=args.brief, ask=args.ask, ruleset=ruleset, decisions=decisions,
                claude_for=lambda model: _job_client(_routed(_claude(csettings, model), "brief", args, store), "brief"), settings=settings,
                budget=budget, now=now, drive=drive,
                include_maybe=args.include_maybe, request_id=args.request.strip(), revise_of=previous, kind=args.kind, for_person=args.for_person, offer=args.offer,
                idea_ids=brief_mod.parse_idea_ids(getattr(args, "ideas", "")))          # ANSWERS H8
            if previous:
                print(f"Revision round {round_no}: {previous['id']} -> {record['id']} ({record['status']})")
            if record["status"] == "ready" or not previous:
                break
            previous = record
    except (brief_mod.BriefError, drive_mod.DriveError, sheets_mod.SheetsError) as exc:
        print(f"Error: {exc}")
        return 1
    print(f"Brief {record['id']} ({record['status']}): {record['title']}")
    print(_brief_summary_line(record))
    for _l in _brief_compare_lines(store, brand, record):                                 # FOLLOW-UP 64 item 2: concepts kept now against the previous brief of this brand, with examples
        print(f"  {_l}")
    variety = brief_mod.diversity_line(record.get("content") or {})
    if variety:
        print(f"  {variety}")
    print(f"  saved in the repository as data/{brand.slug}/briefs/{record['id']}.docx" + (f" and in Drive: {record['drive_link']}" if record["drive_link"] else ""))
    for note in record["notes"]:
        print(f"  note: {note}")
    for v in record["violations"]:
        print(f"  {v['severity']}: {v['where']}: {v['message']}")
    return 0


def _brief_compare_lines(store, brand, record):
    """FOLLOW-UP 64 item 2 (audit item 25): the compare-vs-previous line of a brief (kept concepts and examples against the previous brief of this brand). A compare line never fails a brief."""
    try:
        from . import run_compare as _RC
        cs = (record.get("content") or {}).get("concepts", [])
        return _RC.compare(store.data_dir, "brief", brand.slug, record["id"], str(record.get("created_at", ""))[:10] or sync_mod.utc_now()[:10],
                           {"concepts": {"taken": len(record.get("items", [])), "kept": len(cs), "examples": [str(x.get("title") or x.get("name") or x.get("hook") or "concept") if isinstance(x, dict) else str(x) for x in cs]}})
    except Exception:                                                                         # noqa: BLE001
        return []


def _brief_summary_line(record):
    """The run's one-line summary of a brief: how many approved items it was built from, how many its concepts used and which were not, the problems left, who wrote it and the reviewer's verdict."""
    used_ids = set(record.get("used_items", []))
    unused = [i for i in record["items"] if i not in used_ids]
    used_n = len([i for i in record["items"] if i in used_ids])                                  # F14 item 14: "used" counts only items of the approved list, so used + not used always equals the items
    return (f"  built from {len(record['items'])} approved item(s), {used_n} of them used by the {len((record.get('content') or {}).get('concepts', []))} concept(s)"
            + (f" (not used: {', '.join(unused)}: the writer takes the items its concepts need, up to the concept limit)" if unused else "")
            + f"; {brief_mod.checks_text(record)}; written by {record.get('built_by', record['models'][0])}"
            + (f"; revision {record['revision']} of {record['revision_of']}" if record.get("revision_of") else ""))


def _docs(args, store):
    key, raw_id = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", ""), os.environ.get("DEEP_RESEARCH_DOC_ID", "")
    doc_id = docs_mod.parse_doc_id(raw_id)
    if not doc_id or not key.strip():
        missing = "DEEP_RESEARCH_DOC_ID" if not doc_id else "GOOGLE_SERVICE_ACCOUNT_JSON"
        print(f"Google Doc archive skipped: the {missing} secret is not set.")
        print(f"::notice::Google Doc archive skipped: {missing} is not set")
        return 0
    session, email = (_DOCS_CONNECT or docs_mod.connect)(key)
    client = docs_mod.DocClient(session, doc_id, email)
    if args.check:
        facts = client.check()
        print(f"Google Doc archive works: '{facts['title']}' has {facts['tabs']} tab(s); a test tab was added and removed. "
              f"Shared with {email}.")
        return 0
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    lines, added, failed = docs_mod.archive_reports(store, slugs, client, sync_mod.utc_now(), dry_run=args.dry_run)
    print("\n".join(lines))
    if failed:
        print(f"::error::{failed} Deep Research report(s) could not be added to the Google Doc; they will be tried again next run")
        return 1
    return 0


def _research(args, store):
    settings = research_mod.load_settings(args.research_config)
    if args.region.strip():
        settings = dataclasses.replace(settings, region_override=research_mod._country(args.region, "--region"))
    wanted = [n.strip() for n in args.providers.split(",") if n.strip()]
    unknown = [n for n in wanted if n not in providers_mod.PROVIDER_NAMES]
    if unknown:
        print(f"Error: unknown provider {', '.join(unknown)} "
              f"(choose from {', '.join(providers_mod.PROVIDER_NAMES)})")
        return 1
    available = _search_providers(args, "general_research")
    for name in wanted:
        if name not in available:
            print(f"::warning::{name} was asked for but its API key is not set; leaving it out")
    providers = {n: p for n, p in available.items() if not wanted or n in wanted}
    if not providers:
        print("Research skipped: no search API key is set (TAVILY_API_KEY, SERPER_API_KEY, "
              "SERPAPI_API_KEY).")
        print("::warning::Research skipped: no search API key is set")
        return 0
    if args.check_providers:
        rows = research_mod.check_providers(providers, store, settings, sync_mod.utc_now())
        print(research_mod.format_check_report(rows))
        for r in rows:
            if not r["ok"] and not r["problem"].startswith("skipped"):
                print(f"::error::{r['provider']} {r['kind']} search failed: {r['problem']}")
        return 0 if all(r["ok"] or r["problem"].startswith("skipped") for r in rows) else 1
    if not (args.all or args.brand):
        print("Error: choose --brand NAME, --all, or --check-providers")
        return 1
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    brands = [load_brand(slug, args.brands_dir) for slug in slugs]
    registry, ledger = _health(args, store)
    result = research_mod.run_research(
        brands, store, providers=providers, settings=settings, now=sync_mod.utc_now(),
        dry_run=args.dry_run, max_queries=args.max_queries or None, root=args.brands_dir,
        compare=args.compare, compare_limit=args.compare_queries or None, health=ledger)
    _save_health(ledger, store, args)
    if args.compare and len(providers) < 2:
        print("::warning::Compare mode needs at least two services; running normally")
    print(research_mod.format_research_report(result))
    for name in result.notes_with_problems:
        print(f"::error::{name}: the API key was rejected. Check the repository secret.")
    for slug, rep in result.brands.items():
        if rep.failed:
            print(f"::error::{slug}: {len(rep.failed)} searches failed")
        if rep.skipped or rep.deferred:
            print(f"::warning::{slug}: {len(rep.skipped)} searches skipped for credits, "
                  f"{len(rep.deferred)} left for the next run")
    return 1 if result.problems else 0


_BROWSER_FACTORY = None       # tests replace this; None means a real Chromium through Playwright


def _shared_capture(site, env):
    """(cookie JSON, secret name) of the STORED SESSION capture for a site that has one (<PLATFORM>_SESSION_B64, the one the sessions check proves), or (None, ""). One fresh export then serves the sessions check and the
    collectors: Collect #73 hit Instagram's login wall with INSTAGRAM_COOKIES while the sessions check had INSTAGRAM_SESSION_B64 alive, because they were two different captures."""
    from datetime import datetime, timezone
    from . import sessions as sessions_mod
    spec = sessions_mod.PLATFORMS.get(site)
    if not spec or not (env.get(spec["secret"]) or "").strip():
        return None, ""
    try:
        session = sessions_mod.load(site, env, datetime.now(timezone.utc).isoformat())
        return session.browser_cookies_json(), spec["secret"]
    except Exception:                                                                    # noqa: BLE001 - an unusable or expired capture: the site's own cookies secret is used as before
        return None, ""


LOGIN_SESSION_SECRET = "INSTAGRAM_LOGIN_SESSION"


def footage_cookie_texts(env):
    """([instagram, tiktok, youtube cookie texts], notes): the cookies yt-dlp is handed for the Footage route.

    Footage #6 failed on all three brands with "Unable to extract data" while Instagram reads passed the same day: the route handed yt-dlp only the OLD INSTAGRAM_COOKIES capture, not the session the collectors actually
    get in with. Now Instagram uses the same order as the collectors (the login session, then the stored session capture, then INSTAGRAM_COOKIES) and TikTok prefers its stored capture; ONE capture per site, never two
    sessionids in one cookie file. The notes name which secret each site's cookies came from (never a value)."""
    notes, texts = [], []
    login, why = _login_session(env)
    if why:
        notes.append(why)
    chain = [(LOGIN_SESSION_SECRET, login)] if login else []
    for site in ("instagram", "tiktok"):
        shared, name = _shared_capture(site, env)
        own = (env.get({"instagram": "INSTAGRAM_COOKIES", "tiktok": "TIKTOK_COOKIES"}[site]) or "").strip()
        options = (chain if site == "instagram" else []) + ([(name, shared)] if shared else []) + ([({"instagram": "INSTAGRAM_COOKIES", "tiktok": "TIKTOK_COOKIES"}[site], own)] if own else [])
        if options:
            texts.append(options[0][1])
            notes.append(f"{site} cookies for yt-dlp: {options[0][0]}" + (f" (then {', '.join(n for n, _ in options[1:])} not used: one capture per site)" if len(options) > 1 else ""))
        else:
            texts.append("")
            notes.append(f"{site}: no cookies are set, so yt-dlp goes without (Instagram refuses a client with none)")
    youtube = (env.get("YOUTUBE_COOKIES") or "").strip()
    texts.append(youtube)
    return texts, notes


def _login_session(env):
    """(cookies as a JSON list, why not): the new Instagram login-session secret. It may hold the cookie export a browser extension gives (a JSON list), a Playwright storage state (a JSON object with "cookies"), or the base64 of either; only instagram.com
    cookies are kept and it must carry a sessionid. (None, '') when the secret is not set; (None, reason) when it is set but unusable, so the run can say so."""
    import base64
    raw = (env.get(LOGIN_SESSION_SECRET) or "").strip()
    if not raw:
        return None, ""
    data = None
    for text in (raw, None):
        try:
            data = json.loads(text if text is not None else base64.b64decode(raw, validate=False).decode("utf-8"))
            break
        except (ValueError, UnicodeDecodeError):
            continue
    cookies = data.get("cookies") if isinstance(data, dict) else data
    if not isinstance(cookies, list):
        return None, f"{LOGIN_SESSION_SECRET} is set but is not a cookie export (a JSON list), a storage state (a JSON object with cookies) or the base64 of one"
    kept = [c for c in cookies if isinstance(c, dict) and "instagram.com" in str(c.get("domain", ""))]
    if not any(c.get("name") == "sessionid" and str(c.get("value") or "").strip() for c in kept):
        return None, f"{LOGIN_SESSION_SECRET} is set but holds no instagram.com sessionid cookie (export it from a browser that is logged in to Instagram)"
    return json.dumps(kept), ""


def _site_creds(browser_cfg, env):
    """Each site's cookies / username / password, read from the secrets named in browser.yaml. For a site that also has a stored session capture, that capture is the cookies (see _shared_capture), and `cookies_from` names it."""
    creds = {site: {k: ((env.get(name) or "").strip() or None) for k, name in cfg.get("secrets", {}).items()}
             for site, cfg in browser_cfg["sites"].items()}
    for site, entry in creds.items():
        if "cookies" in browser_cfg["sites"][site].get("secrets", {}):
            shared, name = _shared_capture(site, env)
            if shared:
                own, own_name = entry.get("cookies"), browser_cfg["sites"][site]["secrets"]["cookies"]
                entry["cookies"], entry["cookies_from"] = shared, name
                if own and own.strip() != shared.strip():                          # the site's own cookies secret stays as the fallback when the stored session capture meets the login wall
                    entry["cookies_alt"], entry["cookies_alt_from"] = own, own_name
    if "instagram" in creds:                                                              # the chain: the new login session first, then (in ensure_session) the saved-profile click, then the existing captures
        entry = creds["instagram"]
        login, why = _login_session(env)
        if why:
            entry["login_session_problem"] = why
        if login:
            existing = []
            if entry.get("cookies"):
                existing.append((entry.get("cookies_from") or browser_cfg["sites"]["instagram"]["secrets"].get("cookies", "INSTAGRAM_COOKIES"), entry["cookies"]))
            if entry.get("cookies_alt"):
                existing.append((entry["cookies_alt_from"], entry["cookies_alt"]))
            for k in ("cookies_alt", "cookies_alt_from", "cookies_alt2", "cookies_alt2_from"):
                entry.pop(k, None)
            entry["cookies"], entry["cookies_from"] = login, LOGIN_SESSION_SECRET
            for i, (nm, tx) in enumerate(existing[:2]):
                entry["cookies_alt" + ("" if i == 0 else "2")], entry["cookies_alt" + ("" if i == 0 else "2") + "_from"] = tx, nm
    return creds


def _real_factory(browser_cfg, creds, debug_dir):
    from . import logged_in_lanes as LANES                                                  # ANSWERS-18: a logged-in site gets the lane ladder (Chrome first as before, Lightpanda and Obscura as backup lanes); a logged-out one is exactly the Chrome lane

    def factory(site):
        return LANES.open_logged_in(site, browser_cfg["sites"][site], browser_mod.site_pacing(browser_cfg, site),
                                        creds[site].get("cookies") or "", debug_dir, human=browser_cfg.get("human"))
    return factory


EXTRA_SECRETS = (LOGIN_SESSION_SECRET, "ANTHROPIC_API_KEY", "APIFY_TOKEN", "APIFY_TOKEN_2", "APIFY_TOKEN_3", "APIFY_TOKEN_4", "APIFY_TOKEN_5", "SERPER_API_KEY") + ("SERPER_API_KEY_2", "SERPER_API_KEY_3", "SERPER_API_KEY_4")          # ANSWERS-4: the 3 Serper keys the owner added (names only; set / not set)


def _secrets_status(browser_cfg, env):
    """(name, set or not set) for every secret the collectors can use. Never the values."""
    names = [n for cfg in browser_cfg["sites"].values() for n in cfg.get("secrets", {}).values()] + list(EXTRA_SECRETS)
    return [(n, "set" if (env.get(n) or "").strip() else "not set") for n in names]


def _without_resting(wanted, store, now):
    """Check and Recon touch the account, so a resting one is left alone and the report says so."""
    resting = collectors_mod.active_cooldowns(store.read_cooldowns(), now)
    for source in wanted:
        entry = resting.get(collectors_mod.SITE_OF[source])
        if entry:
            print(f"  {source}: skipped: resting until {entry['until'][:10]} after an account warning "
                  f"({str(entry.get('reason', ''))[:100]}); add --ignore-cooldown once you have dealt with it")
    return [s for s in wanted if collectors_mod.SITE_OF[s] not in resting]


def _collect(args, store):
    settings = collectors_mod.load_collector_settings(args.research_config)
    if args.rest.strip():                                   # nothing is opened: only the memory of the rest is written
        print("\n".join(collectors_mod.rest_by_hand(store, args.rest, sync_mod.utc_now(), args.rest_days, settings)))
        return 0
    browser_cfg = browser_mod.load_browser_settings(args.browser_config)
    wanted = [n.strip() for n in args.sources.split(",") if n.strip()] or list(collectors_mod.BROWSER_SOURCES)
    wanted = [n for n in wanted if n != "youtube"] or ([] if args.sources.strip() == "youtube" else list(collectors_mod.BROWSER_SOURCES))     # youtube is its own collector (contentintel/youtube_collect.py), run after these
    unknown = [n for n in wanted if n not in collectors_mod.SOURCES]
    if unknown:
        print(f"Error: unknown source {', '.join(unknown)} (choose from {', '.join(collectors_mod.SOURCES)})")
        return 1
    creds = _site_creds(browser_cfg, os.environ)
    claude_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    apify = apify_mod.build_apify(os.environ)
    plain = Claude(claude_key, model=settings.claude_model, max_tokens=settings.claude_max_tokens, prompt_max_tokens=settings.claude_prompt_max_tokens) if claude_key else None
    if plain is not None:                                  # each purpose has its own switch: seed words are one, the deep check of a research report is another
        plain.for_purpose = lambda purpose: _routed(plain, purpose, args, store)
    claude = _routed(plain, "autoseeds", args, store)
    backend = collectors_mod.effective_backend(args.backend, settings)
    _print_apify_budget(apify, backend)
    if not args.find_pages and not args.dry_run and not args.seeds and not args.check and not args.recon and not args.test_deep_research:
        print("Benchmark page finder: " + ("ON (Serper search, then a reviewer through our AI tools confirms the main official page)" if _page_finder_status(claude, args)[0] else "OFF: " + _page_finder_status(claude, args)[1]))
    print("Secrets this run can see (names only; values are never shown):")
    for name, state in _secrets_status(browser_cfg, os.environ):
        print(f"  {name:<22} {state}")
    print(f"Backend for ads and social: {backend}\n")

    def usable(source):
        site = collectors_mod.SITE_OF[source]
        browser_ok = collectors_mod.has_access(browser_cfg["sites"][site], creds[site])
        if source in collectors_mod.BROWSER_SOURCES and backend == "apify":
            return apify is not None
        if source in collectors_mod.BROWSER_SOURCES and backend in ("fallback", "extra"):
            return browser_ok or apify is not None
        return browser_ok

    make = _BROWSER_FACTORY or _real_factory
    factory = make(browser_cfg, creds, args.debug_dir)
    now = sync_mod.utc_now()
    if args.seeds:
        ledger = research_mod.Ledger(store.load_usage(), now[:7])
        slugs = [args.brand] if args.brand else list_brand_slugs(args.brands_dir)
        for slug in slugs:
            brand = load_brand(slug, args.brands_dir)
            result = autoseeds_mod.ensure_auto_seeds(brand, store, claude, settings, ledger, now, False, force=True)
            print(autoseeds_mod.format_seeds(slug, result))
            if result.seeds is not None:
                print(collectors_mod.format_benchmark_status(brand, store, result.seeds, settings, now, args.brands_dir))
            print()
        return 0
    if args.test_deep_research:
        outcome = collectors_mod.run_deep_research_test(factory, creds, browser_cfg, settings, store, research_mod.Ledger,
                                                        now, claude, args.debug_dir)
        print(f"Deep Research test: {'OK' if outcome['ok'] else 'FAILED'}: {outcome['detail']}")
        if not outcome["ok"] and not outcome["detail"].startswith("no login"):
            print(f"::error::Deep Research test failed: {outcome['detail']}")
            return 1
        return 0
    if args.find_pages:
        finder, why = _page_finder_status(claude, args)
        print("Benchmark page finder: " + ("ON (Serper search, then a reviewer through our AI tools confirms the main official page, then the page id is read from the page)" if finder else f"OFF: {why}"))
        ledger = research_mod.Ledger(store.load_usage(), now[:7])
        from . import benchmarks as bench_mod
        from . import main_page as main_page_mod
        from .research import load_brand_research
        for slug in [args.brand] if args.brand else list_brand_slugs(args.brands_dir):
            brand = load_brand(slug, args.brands_dir)
            cfg = load_brand_research(brand, args.brands_dir)["collect"]
            state, lines = bench_mod.clean_state(store.read_benchmarks(slug)), []
            if finder is not None:
                state, lines = main_page_mod.heal_benchmarks(state, cfg["ads"].get("benchmark_pages"), finder, now, 10)
                if lines:
                    store.write_benchmarks(slug, state)
            print(f"--- {slug}: benchmark pages looked for ---")
            print("\n".join(lines) if lines else ("nothing was looked for: every benchmark is settled, decided by you, or the finder is off" if finder is not None else "nothing was looked for: the finder is off"))
            seeds = autoseeds_mod.ensure_auto_seeds(brand, store, claude, settings, ledger, now, False)
            if seeds.seeds is not None:
                print(collectors_mod.format_benchmark_status(brand, store, seeds.seeds, settings, now, args.brands_dir))
            print()
        if finder is None:
            print(f"::warning::The benchmark page finder is off: {why}")
        return 0
    if args.fresh and not args.dry_run:
        print("Fresh run: what was collected in the last days is NOT reused; every source is asked again now (the item caps still apply).")
    if args.ignore_cooldown and not args.dry_run:
        freed = collectors_mod.clear_cooldowns(store, now)
        print(f"{freed} resting account(s) will be used again: you said the warning has been dealt with.")
    if args.recon or args.check:
        wanted = _without_resting(wanted, store, now)
    if args.recon:
        lines = collectors_mod.recon(factory, creds, browser_cfg, wanted, args.debug_dir)
        print("\n".join(lines))
        for line in lines:
            if "nothing readable" in line:
                print(f"::warning::Recon read nothing from {line.split(':')[0].strip()}: open the debug artifact")
        return 0
    if args.check:
        rows = collectors_mod.check_collectors(factory, creds, settings, browser_cfg, store, research_mod.Ledger, now,
                                               wanted, apify=apify, claude=claude, backend=backend)
        print(collectors_mod.format_check_collectors(rows))
        bad = [r for r in rows if not r["ok"] and not r["detail"].startswith(("skipped", "no login", "no key"))]
        for r in bad:
            print(f"::error::{r['source']} check failed: {r['detail']}")
        return 1 if bad else 0
    if wanted and not [s for s in wanted if usable(s)]:
        print("Collection skipped: no login or key is set for any chosen source.")
        for s in wanted:
            site = collectors_mod.SITE_OF[s]
            print(f"  {s}: " + ("no key: set APIFY_TOKEN" if backend == "apify" and s in collectors_mod.BROWSER_SOURCES
                                else collectors_mod.missing_access_message(browser_cfg["sites"][site])))
        print("::warning::Collection skipped: no login or key is set")
        return 0
    if not (args.all or args.brand):
        print("Error: choose --brand NAME, --all, --check, --recon, --seeds or --test-deep-research")
        return 1
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    brands = [load_brand(slug, args.brands_dir) for slug in slugs]
    registry, health_ledger = _health(args, store)
    from . import page_fallback as _pf
    _order_state = _pf.load_order(store.data_dir)                                      # FOLLOW-UP 45 items 2 and 7: the measured fallback order per site (page reader / engine chain), read here, updated by the run, saved after it
    _engine_reader = (lambda: None if os.environ.get("CONTENTINTEL_NO_ENGINE_CHAIN") else _pf.default_engine_reader())
    _rot_cfgs, _rot_states = {}, {}
    if not args.dry_run:
        from . import rotation as _rot
        if _rot.enabled():
            for _b in brands:
                try:
                    _cfg, _line, _st = _rot.plan(store, _b.slug, research_mod.load_brand_research(_b, args.brands_dir)["collect"])
                except Exception as _exc:                                              # noqa: BLE001 - a rotation that cannot be planned leaves the config as it is
                    print(f"intake rotation: {_b.slug}: not applied ({_exc.__class__.__name__}: {str(_exc)[:100]})")
                    continue
                print(_line)
                _rot_cfgs[_b.slug], _rot_states[_b.slug] = _cfg, _st
    settings = _collect_reserve(settings, store)                                          # FOLLOW-UP 54: Collect spends its own reserve (and the surplus), never Voice's or Acceptance's
    from . import route_ladder as _RL                                                      # FOLLOW-UP 57: why the primary may ask Apify at all: fallback = after its own browser route failed; apify/extra = the owner's research.yaml choice
    _RL.set_trigger({"fallback": "ROUTE_FAILED", "apify": "OWNER_BACKEND", "extra": "OWNER_COMPARE"}.get(backend), persist=True)
    _prime_known(args, store, brands)                                                      # FOLLOW-UP 58: the bank's addresses, so a read for a page it already holds is skipped before any spend
    try:
        result = collectors_mod.run_collect(
            brands, store, browser_factory=factory, creds=creds, settings=settings, browser_cfg=browser_cfg,
            ledger_cls=research_mod.Ledger, sources=wanted, now=now, run_id=secrets.token_hex(4),
            dry_run=args.dry_run, root=args.brands_dir, apify=apify, claude=claude, backend=backend,
            region=args.region.strip() or None, health=health_ledger, registry=registry, fresh=bool(args.fresh), page_finder=_page_finder(claude, args), ignore_gap=bool(args.ignore_cooldown),
            secondary=_secondary_reader(args), page_reader=__import__("contentintel.youtube_collect", fromlist=["x"]).default_page_reader(os.environ),
            engine_reader=_engine_reader(), order_state=_order_state, configs=(_rot_cfgs or None))
    finally:
        _RL.end_lane()                                                                     # FOLLOW-UP 58: the primary's reason ends with the primary: the next lane can never inherit it
    for _slug, _st in _rot_states.items():
        _rot.advance(store, _slug, _st, now)                                         # FOLLOW-UP 54: the slice moves on only after a run that read
    _save_health(health_ledger, store, args)
    ledger = None if args.dry_run else research_mod.Ledger(store.load_usage(), now[:7])
    if not args.dry_run and _order_state:
        try:
            _pf.save_order(store.data_dir, _order_state)
        except OSError as exc:                                                         # noqa: BLE001 - the order is a help; a failed save is said, never a stop
            print(f"fallback order: could not be saved ({exc.__class__.__name__})")
    print(collectors_mod.format_collect_report(result, settings, ledger))
    if "youtube" in (args.sources or "youtube") or not args.sources.strip():                 # FOLLOW-UP 37 item 2: YouTube is on by default (official route, then the page reader); a --sources list that leaves it out leaves it out
        from . import offers as offers_mod
        from . import youtube_collect as yt_mod
        from .research import load_brand_research
        env = os.environ
        for line in yt_mod.run(brands, store, env=env, now=now, run_id=secrets.token_hex(4), configs={b.slug: load_brand_research(b, args.brands_dir)["collect"] for b in brands},
                               get_home=offers_mod._get, api=yt_mod.default_api(env, store.data_dir, now), page_reader=yt_mod.default_page_reader(env), dry_run=bool(args.dry_run)):
            print(line)
    for name in result.problems_for:
        print(f"::error::{name}: the login did not work. Re-export the dummy account's cookies (see browser.yaml)."
              if name != "apify" else "::error::apify: the token was rejected. Check the APIFY_TOKEN secret.")
    for site, message in result.needs_you.items():
        print(f"::warning::{site}: needs you, this source was skipped and the run carries on: {message[:300]}")
    for slug, reports in result.brands.items():
        failed = [r for r in reports if r.status == "failed"]
        if failed:
            print(f"::error::{slug}: {len(failed)} collection tasks failed")
    return 1 if result.problems else 0


def _route_extra(browser_cfg):
    """What a route depends on besides its declaration: for a browser route, the site settings (so a changed selector means a new check)."""
    def extra(source, route):
        site = collectors_mod.SITE_OF.get(source)
        if browser_cfg and route == "browser" and site in (browser_cfg.get("sites") or {}):
            return browser_cfg["sites"][site]
        return None
    return extra


def _health(args, store):
    """(declared sources, health ledger). Both are None, with a warning, when sources.yaml is missing: collection never stops for it."""
    path = getattr(args, "sources_config", sources_mod.DEFAULT_PATH)
    if not Path(path).is_file():
        print(f"::warning::{path} was not found, so collector health is not recorded this run.")
        return None, None
    registry = sources_mod.load_sources(path)
    try:
        browser_cfg = browser_mod.load_browser_settings(getattr(args, "browser_config", "browser.yaml"))
    except (browser_mod.BrowserError, OSError):
        browser_cfg = None
    extra = _route_extra(browser_cfg)
    ledger = health_mod.HealthLedger.load(store, registry, hash_for=lambda source, route: sources_mod.route_hash(registry, source, route, extra(source, route)))
    return registry, ledger


def _save_health(ledger, store, args):
    if ledger is not None and not getattr(args, "dry_run", False):
        ledger.save(store)


def _health_cmd(args, store):
    registry, ledger = _health(args, store)
    if ledger is None:
        return 1
    now = sync_mod.utc_now()
    if args.clear:
        source, _, route = args.clear.partition("|")
        if source.strip() not in registry.sources:
            print(f"Error: {source.strip()!r} is not a declared source (choose from {', '.join(registry.sources)})")
            return 1
        cleared = ledger.clear(source.strip(), route.strip() or None)
        ledger.save(store)
        print(f"Removed the rest period and failure run of {cleared} route(s) of {source.strip()}.")
        return 0
    rows = ledger.rows(now)
    if args.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    elif args.matrix:
        print(health_mod.format_matrix(registry, rows))
    else:
        print(health_mod.format_report(rows))
    return 0


def _evidence_cmd(args, store):
    registry = sources_mod.load_sources(args.sources_config)
    now = sync_mod.utc_now()
    slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
    everything, bad = [], 0
    for slug in slugs:
        records = evidence_mod.build_all(store, slug, registry, now)
        everything += records
        print(f"=== {slug}: {len(records)} evidence record(s) ===")
        stats = evidence_mod.summary(records)
        for key in ("by_source", "by_tier", "by_access_type", "by_completeness"):
            print(f"  {key.replace('by_', 'by ').replace('_', ' ')}: " + (", ".join(f"{k} {v}" for k, v in stats[key].items()) or "none"))
        print(f"  stale: {stats['stale']}, in duplicate clusters: {stats['in_duplicate_clusters']}")
        if args.check:
            for rec in records:
                problems = evidence_mod.validate_evidence(rec, registry, now)
                if problems:
                    bad += 1
                    print(f"  PROBLEM {rec['identity']['item_id']}: " + "; ".join(problems))
    if args.export:
        Path(args.export).write_text(evidence_mod.export_jsonl(everything), encoding="utf-8")
        print(f"Wrote {len(everything)} record(s) to {args.export}")
    if args.check:
        print(f"Evidence check: {len(everything) - bad} of {len(everything)} record(s) keep the contract and its honesty rules.")
    return 1 if bad else 0


_YTDLP_RUNNER = None            # tests replace this; None means a real yt-dlp
_FOOTAGE_LISTER = None          # likewise for the footage fetch's listing of an account's posts
YOUTUBE_PROBE = "https://www.youtube.com/watch?v=jNQXAC9IVRw"       # the first YouTube video ever uploaded: public, short, will not vanish


def _youtube_probe():
    """(1, what was read) for a public YouTube video's details, or raise the failure. Proves yt-dlp can reach YouTube from this machine."""
    import subprocess
    import sys
    run = _YTDLP_RUNNER or subprocess.run
    try:
        done = run([sys.executable, "-m", "yt_dlp", "--skip-download", "--dump-json", "--no-playlist", "--no-warnings", YOUTUBE_PROBE],
                   capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise Failure(contract_mod.TIMEOUT, "yt-dlp did not answer in 120 seconds") from None
    except FileNotFoundError:
        raise Failure(contract_mod.NEED_SETUP, "yt-dlp is not installed") from None
    if done.returncode != 0:
        last = (str(done.stderr or "").strip().splitlines() or ["yt-dlp failed"])[-1]
        raise Failure(classify_message(last) or contract_mod.UPSTREAM_BROKEN, last)
    try:
        title = str(json.loads(done.stdout).get("title") or "")
    except ValueError:
        raise Failure(contract_mod.UPSTREAM_BROKEN, "yt-dlp answered with something that is not JSON") from None
    if not title:
        raise Failure(contract_mod.UPSTREAM_BROKEN, "yt-dlp answered without a title")
    return 1, f"read the details of a public video ({title[:40]})"


_YT_API_GET = None             # tests replace this; None means the real network
YOUTUBE_PROBE_ID = "jNQXAC9IVRw"


def _youtube_api_probe(key):
    """(1, what was read) for one public video through YouTube's official Data API, or raise the failure with its real code.
    A video lookup costs 1 unit of the free 10,000 a day. The key is never put in a message."""
    import requests
    get = _YT_API_GET or requests.get
    try:
        resp = get("https://www.googleapis.com/youtube/v3/videos", params={"part": "snippet,statistics", "id": YOUTUBE_PROBE_ID, "key": key}, timeout=30)
    except requests.exceptions.Timeout:
        raise Failure(contract_mod.TIMEOUT, "YouTube's Data API did not answer in 30 seconds") from None
    except requests.exceptions.RequestException as exc:
        raise Failure(contract_mod.UPSTREAM_BROKEN, f"network error ({exc.__class__.__name__})") from None
    try:
        body = resp.json()
    except ValueError:
        body = {}
    error = body.get("error") or {} if isinstance(body, dict) else {}
    reason = ((error.get("errors") or [{}])[0].get("reason") or "").strip()
    message = " ".join(str(error.get("message", "")).split())[:160]
    if resp.status_code == 200 and isinstance(body, dict) and body.get("items"):
        item = body["items"][0]
        views = (item.get("statistics") or {}).get("viewCount", "?")
        return 1, f"read the public details of a video ({str(item.get('snippet', {}).get('title', ''))[:40]}; {views} views)"
    if resp.status_code == 200:
        raise Failure(contract_mod.UPSTREAM_BROKEN, "the Data API answered but returned no video")
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"):
        raise Failure(contract_mod.RATE_LIMITED, f"the free daily quota is used up ({reason}); it resets at midnight Pacific time")
    if resp.status_code == 400 and reason in ("keyInvalid", "badRequest") or "API key not valid" in message:
        raise Failure(contract_mod.NEED_SETUP, "YouTube rejected the API key: check the YOUTUBE_API_KEY secret")
    if resp.status_code == 403:
        raise Failure(contract_mod.NEED_SETUP, f"the key cannot use the YouTube Data API v3 ({reason or 'forbidden'}): enable that API for the key's project and check the key's restrictions. {message}")
    if resp.status_code == 404:
        raise Failure(contract_mod.NOT_FOUND, "the test video was not found")
    if resp.status_code >= 500:
        raise Failure(contract_mod.UPSTREAM_BROKEN, f"the Data API answered {resp.status_code}")
    raise Failure(contract_mod.BAD_INPUT, f"the Data API refused the request ({resp.status_code} {reason}). {message}")


def _observatory_checks(args, now):
    """The competitor-route checks, proved on the first brand's own site. A missing folder, a brand without a site or a settings mistake means they cannot be checked here."""
    try:
        from .observatory import acceptance_checks as obs_checks
        from .observatory import config as obs_config
    except ImportError:
        return {}
    try:
        from . import services as _services
        settings = _services.load_settings(None, getattr(args, "data_dir", "data"))
        slug = args.brand or (list_brand_slugs(args.brands_dir) or [""])[0]
        contact = (os.environ.get("OBSERVATORY_CONTACT") or settings["politeness"]["contact"]).strip()
        others = []
        for other in list_brand_slugs(args.brands_dir):
            if other != slug:
                try:
                    others.append(load_brand(other, args.brands_dir).domain)
                except BrandError:
                    pass
        checks = obs_checks.make_checks(load_brand(slug, args.brands_dir).domain if slug else "", settings, contact, now, other_domains=[d for d in others if d])
        checks.update(obs_checks.reddit_checks(settings, contact))
        checks.update(obs_checks.agent_reach_checks(settings, contact, now))
        return checks
    except (BrandError, obs_config.ObservatoryConfigError):
        return {}


NO_APIFY_KEY = "no key: set APIFY_TOKEN (none of " + ", ".join(apify_mod.KEY_NAMES) + " is set in this step: the skip is about the environment of the step, not about a probe)"


def _acceptance_context(args, store, registry, now):
    from .shopify_fetch import fetch_products
    settings = collectors_mod.load_collector_settings(args.research_config)
    rsettings = research_mod.load_settings(args.research_config)
    browser_cfg = browser_mod.load_browser_settings(args.browser_config)
    creds = _site_creds(browser_cfg, os.environ)
    claude_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    apify = apify_mod.build_apify(os.environ)
    claude = _claude(settings) if claude_key else None
    providers = providers_mod.build_providers(os.environ)
    ctx = acceptance_mod.Context(registry=registry, providers=tuple(sorted(providers)))
    for source in ("meta_ads", "tiktok", "instagram", "deep_research"):
        site = collectors_mod.SITE_OF[source]
        if not collectors_mod.has_access(browser_cfg["sites"][site], creds.get(site, {})):
            ctx.missing[(source, "browser")] = collectors_mod.missing_access_message(browser_cfg["sites"][site])
        if apify is None:
            ctx.missing[(source, "apify")] = NO_APIFY_KEY
    ctx.missing.update(providers_mod.agent_reach_search_missing(os.environ, providers))               # an opted-in Agent-Reach search that cannot run here is skipped with its true reason
    from . import agent_reach_instagram as ar_probe
    if ar_probe.hosted_runner():
        ctx.missing[("instagram", "agent_reach")] = "cannot run on a GitHub-hosted runner: it needs a browser logged in to Instagram, which must stay on a machine you control"
    elif not ar_probe.OpenCLI(os.environ.get("OPENCLI_BIN", "opencli")).available():
        ctx.missing[("instagram", "agent_reach")] = "cannot run: OpenCLI is not installed on this machine"
    state = {}

    def collect_check(source, backend):
        if backend == "agent_reach":                         # OpenCLI in a logged-in browser: only on a machine that has both, never on a hosted runner
            from . import agent_reach_instagram as ar_mod
            return {"source": source, **ar_mod.check_row(ar_mod.OpenCLI(os.environ.get("OPENCLI_BIN", "opencli")), os.environ.get("INSTAGRAM_CHECK_HANDLE", "instagram"))}
        site = collectors_mod.SITE_OF[source]
        site_cfg = browser_cfg["sites"][site]
        careful = backend == "browser" and bool(site_cfg.get("min_hours_between_runs"))
        page_log = store.read_page_log() if careful else None
        ig = backend == "browser" and site == instagram_guard_mod.SITE and bool((creds.get(site) or {}).get("cookies"))
        ig_chk, ig_override = None, False
        if ig:                                                                                      # ANSWERS L (1 Jan 2027, owner requirement 1): only from the owner's ONE pinned address; otherwise HELD, a skip that never turns Acceptance red
            ig_chk = instagram_guard_mod.check_address(os.environ, site_cfg)
            print(ig_chk["line"])
            if not ig_chk["allowed"]:
                return {"source": source, "ok": False, "detail": "skipped: HELD (not a route failure): " + ig_chk["line"]}
        if careful:                                                                                 # the one gate Collect uses too: inside the gap Acceptance reports from the last read instead of reading again
            if ig:                                                                                  # ANSWERS L (owner requirements 3 and 4): the clock the Sessions check now shares too, plus the owner's one-load override
                action, outcome, ig_override, _lines = instagram_guard_mod.gap_decision(page_log, site_cfg, now, os.environ)
                for _line in _lines:
                    print(_line)
                if ig_override:
                    instagram_guard_mod.mark_override_used()
            else:
                action, outcome = read_gate_mod.decide(page_log, site, site_cfg, now)
            if action != "read":
                try:                                                                              # ANSWERS G N22: the Sessions check's last proof of this site's stored session, so a login wall older than a newer capture is not reported as the new capture failing
                    from . import session_live as _SLg
                    _proof = _SLg.SessionLedger(Path(store.data_dir) / "_shared" / "sessions_health.json").proved_on(site)
                except Exception:                                                                 # noqa: BLE001 - no ledger is no proof, never a crash
                    _proof = ""
                return read_gate_mod.reuse_row(source, action, outcome, site_cfg, now, newer_proof=_proof)
        if "factory" not in state:
            state["factory"] = (_BROWSER_FACTORY or _real_factory)(browser_cfg, creds, args.debug_dir)
        rows = collectors_mod.check_collectors(state["factory"], creds, settings, browser_cfg, store, research_mod.Ledger, now, [source],
                                               apify=apify, claude=None, backend=backend)
        row = next(r for r in rows if r["source"] == source)
        if careful:                                                                                 # this read is recorded like Collect's: the gap counts from it and Collect then waits its turn
            _state = read_gate_mod.OK if row.get("ok") else read_gate_mod.classify(row.get("detail"))
            _extra = None
            if ig:                                                                                  # ANSWERS L (owner requirement 6): hashes and counts only, never a raw value
                _sc = creds.get(site) or {}
                instagram_guard_mod.mark_result(_state)                                             # ANSWERS M1: one logged-in Instagram try per run: a wall here stops every later logged-in load in the run
                _extra = instagram_guard_mod.telemetry(os.environ, capture_value=os.environ.get(str(_sc.get("cookies_from") or "")) or _sc.get("cookies") or "", egress_hash=(ig_chk or {}).get("here_hash", ""),
                                                       continue_clicked=_sc.get("_continue_clicked", False), result=_state, hours_since=instagram_guard_mod.hours_since_last(page_log, now), override_used=ig_override)
            read_gate_mod.record(page_log, site, now, by="acceptance", state=_state, pages=1, detail=row.get("detail", ""), extra=_extra)
            store.write_page_log(page_log)
        return row

    cache = {}

    def provider_check(name, kind):
        if name not in cache:                      # one pass asks the service both kinds of question: do not pay for it twice
            cache[name] = research_mod.check_providers({name: providers[name]}, store, rsettings, now)
        return next(r for r in cache[name] if r["kind"] == kind)

    def claude_check():
        claude.check()
        return f"key accepted; {claude.model} answered"

    def catalogue_check():
        slug = _catalogue_slug(args.brand, list_brand_slugs(args.brands_dir))
        if not slug:
            raise Failure(contract_mod.BAD_INPUT, "there is no brand to try the catalogue of")
        found = fetch_products(load_brand(slug, args.brands_dir).domain, max_pages=1, delay=0)
        return len(found.products), f"{slug}: read {len(found.products)} products from the first page of the public feed"

    ctx.observatory_checks = _observatory_checks(args, now)
    def _acc_apify_read(p, u):
        """FOLLOW-UP 49 item 1: the Acceptance probe of an Apify route is held to the month's shared cap like every other ask (it read 1 item with the cap used up, and was never counted): refused at the cap, counted in the shared counter when it reads."""
        # (contract import not needed: the cap block is a Skipped, not a Failure)
        from . import apify_gateway as _gw
        _gw.set_feature("acceptance")
        from . import route_ladder as _RL2
        _RL2.set_trigger("ACCEPTANCE_PROBE")                                           # FOLLOW-UP 57: an Acceptance probe of an Apify route is an owner-requested test, labelled as such in the route table
        _usage = store.load_usage()
        used = research_mod.Ledger(_usage, now[:7]).month_used("apify_items")
        _d = _gw.preflight("acceptance", 1, _usage, now[:7], now[:10], None, settings.apify_monthly_items)
        if _gw.effective_cap(settings.apify_monthly_items, _usage, now[:7], now[:10])[0] - used < 1 or _d.blocked:                       # FOLLOW-UP 54: a cap block is NOT TESTED, never a failed route (it was counted as a failure in Acceptance #55)
            raise acceptance_mod.Skipped(f"skipped: NOT TESTED, cap-blocked (not a route failure): {_d.line}")
        _skip, _sline = _RL2.empty_start_skip({"x": "khadinakbar/x-tweet-scraper"}.get(p, ""), now, data_dir=getattr(args, "data_dir", None))              # FOLLOW-UP 75: an Acceptance probe of an actor with a costly START is not run right after an empty run: NOT TESTED, never a route failure
        if _skip:
            raise acceptance_mod.Skipped(f"skipped: NOT TESTED (not a route failure): {_sline}")
        before = int(getattr(apify, "items_read", 0) or 0)
        try:
            return _sl.apify_rows(p, u, apify)
        finally:
            apify_mod.settle_items(apify, store, now, before, f"the {p} Acceptance probe")
    from . import session_live as _sl                                           # the three Apify read routes (Reddit, X, LinkedIn): one real read of a public page each, 25 cents at most, proven live like the Collect ones
    for src, platform, url in (("reddit", "reddit", "https://www.reddit.com/r/overalls/"), ("x_posts", "x", "https://x.com/NASA"), ("linkedin_posts", "linkedin", "https://www.linkedin.com/company/nasa/")):
        if apify is None:
            ctx.missing[(src, "apify")] = NO_APIFY_KEY
        elif src == "reddit" and _sl.reddit_held():
            ctx.missing[(src, "apify")] = "on hold by the owner's decision (Apify's Reddit needs a residential proxy, about 8 dollars a GB, which would use the 20 dollar month up too fast; research.yaml apify.reddit_hold)"
        else:
            ctx.observatory_checks[(src, "apify")] = (lambda p=platform, u=url: (lambda rows: (len(rows), f"{p}: Apify read {len(rows)} item(s) of {u} ({rows[0]['actor']})" + (f"; {rows[0]['note']}" if rows[0].get("note") else "")) if rows else (0, "the actor ran but returned nothing"))(_acc_apify_read(p, u)))
    try:                                                         # FOLLOW-UP 45 item 11: the second honest route for X and LinkedIn, the public web search (snippets only)
        from . import public_search_route as _ps
        _serper = _counted_serper(_search_providers(args, "discovery").get("serper_dev"), args, store, "public-search probe")          # AUDIT-FIX C05: charged to the shared Serper cap
        for src, (platform, url) in {"x_posts": ("x", "https://x.com/NASA"), "linkedin_posts": ("linkedin", "https://www.linkedin.com/company/nasa/")}.items():
            if _serper is None:
                ctx.missing[(src, "public_search")] = "no key: set SERPER_API_KEY (or search is switched off for discovery)"
            else:
                ctx.observatory_checks[(src, "public_search")] = (lambda p=platform, u=url: _ps.check(p, u, lambda q: _serper.search(q, num=10)))
    except Exception as exc:                                     # noqa: BLE001 - a search that cannot be set up is a missing route, never a stop
        for src in ("x_posts", "linkedin_posts"):
            ctx.missing.setdefault((src, "public_search"), f"the public search could not be set up ({exc.__class__.__name__}: {str(exc)[:100]})")
    try:                                                         # why a Reddit route cannot be checked here, in plain words (never a failure)
        from .observatory import acceptance_checks as _oc
        from .observatory import config as _ocfg
        from . import services as _services2
        _s = _services2.load_settings(None, getattr(args, "data_dir", "data"))
        _contact = (os.environ.get("OBSERVATORY_CONTACT") or _s["politeness"]["contact"]).strip()
        for key, reason in {**_oc.reddit_missing(_s, _contact), **_oc.agent_reach_missing(_s, _contact)}.items():
            ctx.missing.setdefault(key, reason)
    except (ImportError, _ocfg.ObservatoryConfigError):
        pass
    ctx.collect_check, ctx.provider_check = collect_check, provider_check
    ctx.claude_check = claude_check if claude is not None else None
    ctx.catalogue_check = catalogue_check
    ctx.youtube_check = _youtube_probe
    yt_key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    ctx.youtube_api_check = (lambda: _youtube_api_probe(yt_key)) if yt_key else None
    return ctx


OFFICIAL_ROUTE_PROBE_CHANNEL = "UC_x5XG1OV2P6uZZ5FSM9Ttw"                                           # Google for Developers: a public channel used only to prove the official-API route reads


def _official_route_line():
    """The official-API route of contentintel/routes.py walked once with its fall-back bookkeeping (read_with_fallback): the line says which route answered or exactly why none did. Never raises."""
    from . import routes as routes_mod
    import requests

    def get(url):
        r = requests.get(url, timeout=30)
        return r.status_code, r.text
    try:
        out = routes_mod.read_with_fallback("youtube", routes_mod.routes_for("youtube", get=get, channel_id=OFFICIAL_ROUTE_PROBE_CHANNEL))
        return "official-API route (routes.py): " + out["summary"]
    except Exception as exc:                                                                         # noqa: BLE001 - a status line never fails the acceptance run
        return f"official-API route (routes.py): not read ({exc.__class__.__name__})"


def _acceptance_cmd(args, store):
    registry, ledger = _health(args, store)
    if ledger is None:
        return 1
    now = sync_mod.utc_now()
    wanted = {n.strip() for n in args.only.split(",") if n.strip()}
    unknown = sorted(wanted - set(registry.sources))
    if unknown:
        print(f"Error: unknown source {', '.join(unknown)} (choose from {', '.join(registry.sources)})")
        return 1
    ctx = _acceptance_context(args, store, registry, now)
    probes = acceptance_mod.build_probes(ctx, wanted or None)
    if args.plan:
        print("Acceptance plan (no call is made):")
        for p in probes:
            print(f"  {p.source} / {p.route} / {p.action}: " + ((p.skip if p.skip.startswith("cannot run") else f"cannot run: {p.skip}") if p.skip else "will run"))
        return 0
    version = (os.environ.get("GITHUB_SHA") or "dev")[:12]
    results = acceptance_mod.run_acceptance(probes, health=ledger, store=store, now=now, version=version, run_id=secrets.token_hex(4))
    ledger.save(store)
    print(acceptance_mod.format_results(results))
    print(_official_route_line())                                                                    # FOLLOW-UP 61 item 6: contentintel/routes.py now has a live caller (it was only called by tests)
    failed = [r for r in results if r["status"] == "failed"]
    split = acceptance_mod.verdict(results)                                                          # AUDIT-FIX W16: only a real breakage turns the run red; a spent quota or cap and a parked route are warnings with their own heading
    for r in failed:
        red = r in split["broken"]
        print(f"::{'error' if red else 'warning'}::{r['source']} / {r['route']} failed acceptance ({r['code']}): {r['detail']}" + ("" if red else " (" + ("a spent quota or cap" if r in split["spent"] else "parked by the owner") + ": listed on its own, it does not turn the run red)"))
    failed = split["broken"]
    return 1 if failed else 0


def _registry_search_chain(args, store):
    """ANSWERS L5 (1 Jan 2027, owner: Brief #80 had more than one cause): [(name, provider)] for the story-bank refresh, the claim check and the foundation: every search provider the owner's switches allow
    for discovery, in research.yaml's own web order (serper_dev, tavily, serpapi, ... by default), each wrapped in ITS OWN credit cap from research.yaml (AUDIT-FIX C05's shared ledger), so a provider at its
    cap is never asked and the next one answers. It used to be Serper alone: at Serper's cap all 12 searches failed although Tavily and SerpApi had room."""
    found = _search_providers(args, "discovery") or {}
    config = getattr(args, "research_config", None) or "research.yaml"
    try:
        order = list(research_mod.load_settings(config).routing.get("web") or [])
    except Exception:                                                                  # noqa: BLE001 - an unreadable research.yaml keeps the built-in order
        order = list(research_mod.DEFAULTS["routing"]["web"])
    if store is None:
        from .store import Store
        store = Store(getattr(args, "data_dir", None) or "data")
    chain = []
    for name in order:
        if name == "serper_dev":
            prov = _counted_serper(found.get("serper_dev"), args, store, "canon / foundation search")          # AUDIT-FIX C05: charged to the shared Serper cap (every Serper key set)
        else:
            prov = found.get(name)
            prov = research_mod.CountedSearch(prov, store, "canon / foundation search", config_path=config) if prov is not None and not isinstance(prov, research_mod.CountedSearch) else prov          # its own cap, research.yaml providers.<name>
        if prov is not None:
            chain.append((name, prov))
    return chain


def _registry_clients(args, store):
    """(claude, search, get) for `canon --action refresh` and `foundation`: the routed AI client (free gateway first, Claude within its caps), Serper search under the owner's search switches, and a plain
    page fetch that says honestly what it is. Any of the three is None when it is not available in this run."""
    csettings = collectors_mod.load_collector_settings(getattr(args, "research_config", "research.yaml"))
    claude = _routed(_claude(csettings), "foundation", args, store)
    from . import search_fallback as SF
    try:
        search = SF.ordered(_registry_search_chain(args, store))                       # ANSWERS L5 (Brief #80: Serper at its cap failed all 12 story-bank searches): research.yaml's web order, each under its own cap
    except Exception:                                                                  # noqa: BLE001 - no search settings: no search
        search = None
    search = SF.with_fallback(search, SF.configured())                                  # RUSTXNG_URL (the owner's own metasearch host) answers when Serper cannot; unset, nothing changes
    getter = _get()

    def get(url):
        reply = getter(url, headers={"User-Agent": "Mozilla/5.0 (compatible; content-strategy-tool; read-only research)", "Accept": "text/html"}, timeout=25)
        if isinstance(reply, tuple):
            return reply[1] if reply[0] == 200 else None
        return reply.text if getattr(reply, "status_code", 0) == 200 else None
    return claude, search, get


def apify_budget_lines(apify, today=""):
    """The Apify budget lines for a run that may spend Apify money (empty with no key)."""
    return apify_mod.budget_report(apify, today)[0] if apify is not None else []


_RUN = {}


def main(argv=None):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(line_buffering=True)                                                   # FOLLOW-UP 56 (Inspiration #21 was cancelled and its summary was EMPTY): piped output is block-buffered, so a cancelled run lost everything it had printed. Every line is written the moment it is printed
        except (AttributeError, ValueError):
            pass
    from . import apify_budget as _apify_budget
    _RUN.clear()
    del _apify_budget.LEDGER[:]                                                              # F28: this run's Apify spend starts at zero and is printed when the run ends
    del providers_mod._SERPER_POOLS[:]                                                       # ANSWERS-4: this run's Serper key lines start empty too
    from . import route_ladder as _RL
    _RL.reset_run()
    try:
        return _main(argv)
    finally:
        _apify_budget.print_spend()
        try:
            _cb = _RUN.get("claude_budget")
            if _cb is not None:                                                              # ANSWERS-13: Idea Bank, Request and Brief print the Claude allowance used and left (calls and dollars) and which limit, if any, stopped Claude
                for _line in _cb.lines():
                    print(_line)
        except Exception:                                                                    # noqa: BLE001 - a report line never fails a run
            pass
        try:
            providers_mod.print_serper_keys(Store(_RUN.get("data_dir") or "data"))                         # ANSWERS-4: per-Serper-key usage and dates, printed when a key pool searched in this run
        except Exception:                                                                    # noqa: BLE001 - a report line never fails a run
            pass
        try:
            from . import dupgate as _DG
            for _line in _DG.finish_embeddings():                                            # FOLLOW-UP 58: the embedding provider, cache use and token balance of this run
                print(_line)
        except Exception:                                                                    # noqa: BLE001 - a report line never fails a run
            pass
        try:
            if (argv or sys.argv[1:] or [''])[0] == 'collect':                                # FOLLOW-UP 59 (Collect #116 showed no prime/yield/throttle line): the evidence lines are printed on EVERY Collect, also when nothing was read from Apify
                from . import yield_ledger as _YL
                _yl = _YL.report_lines()
                print(f"yield ledger (kept per asked, per source; a source under {int(100 * 0.3)}% after 3 runs is throttled): " + (f"{len(_yl)} source(s) tracked" if _yl else "no history yet, so nothing is throttled"))
                for _l in _yl[:12]:
                    print(_l)
            _RL.persist_query_memory(_RUN.get("data_dir") or "data")
            from . import engines as _EN
            from . import logged_in_lanes as _LLs
            if _EN.STATS or _LLs.STATS or (argv or sys.argv[1:] or [''])[0] in ("collect", "brief", "intel", "offer", "sync", "acceptance", "request", "footage", "research", "observatory"):
                from . import engine_choice as _ECs
                _ECs.announce()                                                              # ANSWERS L (owner requirement): one line per run: the browser choice and what it meant for public and logged-in pages (once; a logged-in read may have said it already)
            if _EN.STATS or (argv or sys.argv[1:] or [''])[0] in ("collect", "brief", "intel", "offer", "sync"):
                for _l in _EN.stats_lines(_EN.load_chain()[0]):                              # FOLLOW-UP 60 item 9 / 61 item 1: the engine-order counter, printed by every command that can read a page (also when none was read)
                    print(_l)
            if (argv or sys.argv[1:] or [''])[0] in ("collect", "acceptance"):
                from . import apify_platforms as _APr
                for _l in _APr.reconcile_lines(sync_mod.utc_now()[:10], _RUN.get("data_dir") or "data"):          # ANSWERS L (owner requirement): the $25 plan against the live pool, spent/cap per platform, cost per kept item; printed BEFORE this process's reads are saved, so none is counted twice
                    print(_l)
            from . import apify_gateway as _GWs
            _GWs.persist_steps(_RUN.get("data_dir") or "data", sync_mod.utc_now())                                    # FOLLOW-UP 73 item 9: the gateway decisions of this process, for the Collect result step (another process)
            if _RL.CALLS:
                _RL.persist(_RUN.get("data_dir") or "data", sync_mod.utc_now())                                       # FOLLOW-UP 58: kept for the 'Collect result by method' step and the cost-per-kept line
            for _line in _RL.table_lines() if (_RL.CALLS or (argv or sys.argv[1:] or [''])[0] == 'collect') else ():                              # FOLLOW-UP 57: the route table of the run: every Apify read, its reason and its result (a run with no Apify read prints nothing here)
                print(_line)
        except Exception:                                                                    # noqa: BLE001 - a report line never fails a run
            pass
        try:                                                                                 # F29 5.3: per AI job today, who answered, why, what fell back
            from .ai import job_report as _job_report
            _job_report.print_jobs(str(Path(_RUN["data_dir"]) / "_shared") if _RUN.get("data_dir") else None)
        except Exception:                                                                    # noqa: BLE001 - a report line never fails a run
            pass
        from . import apify_platforms as _APu
        _APu.unbind()                                                                        # ANSWERS L: the per-platform caps apply inside a command run only
        _APu._READINGS["rows"] = []


def _main(argv=None):
    args = build_parser().parse_args(argv)
    _RUN["data_dir"] = args.data_dir
    _RUN["research_config"] = getattr(args, "research_config", "research.yaml")                  # ANSWERS-11: the owner switch collectors.benchmarks.check_fit is read from this command's research file
    from . import yield_ledger as _YLbind
    _YLbind.bind(args.data_dir)                                                                 # FOLLOW-UP 74 item 8: the throttle (apify._ladder_run), the CLI's ledger report and the method accounting all read ONE ledger: the one in THIS command's data folder
    from . import apify_platforms as _APbind
    _APbind.bind(args.data_dir)                                                                 # ANSWERS L (1 Jan 2027, owner requirement): every Apify read of this command is checked against the owner's per-platform monthly caps, with the spend saved in THIS data folder
    store = Store(args.data_dir)
    try:
        if args.cmd == "sync":
            slugs = list_brand_slugs(args.brands_dir) if args.all else [args.brand]
            if args.all and args.from_file:
                print("--from-file needs a single --brand")
                return 1
            worst = 0
            for slug in slugs:
                print(f"=== {slug} ===")
                worst = max(worst, _sync_one(args, slug, store))
                print()
            return worst
        if args.cmd == "confirm-baseline":
            baseline, _ = sync_mod.confirm_baseline(args.brand, store, args.count, args.by)
            print(f"Baseline confirmed: {baseline['count']} products by {baseline['confirmed_by']}.")
            return 0
        if args.cmd == "reset-baseline":
            old = sync_mod.reset_baseline(args.brand, store, args.by)
            print(f"Baseline of {old['count']} products retired. The next clean sync needs confirming.")
            return 0
        if args.cmd == "confirm-removed":
            entry = sync_mod.confirm_removed(args.brand, store, args.product_id, args.by)
            print(f"Removal confirmed for {entry['title']}.")
            return 0
        if args.cmd == "sheets":
            return _sheets(args, store)
        if args.cmd == "docs":
            return _docs(args, store)
        if args.cmd == "ideabank":
            return _ideabank(args, store)
        if args.cmd == "request":
            return _request(args, store)
        if args.cmd == "brief":
            return _brief(args, store)
        if args.cmd == "research":
            return _research(args, store)
        if args.cmd == "collect":
            return _collect(args, store)
        if args.cmd == "ai":
            try:
                from .ai import commands as ai_commands          # loaded only here: the AI layer can never stop collection or research
            except ImportError as exc:
                print("APPLICATION problem: the AI layer's files are missing or incomplete (" + str(exc) + "). "
                      "Check that the folder contentintel/ai/ has all 14 files from update 36 (see docs/ai/setup-instructions.md, 'Checking the upload').")
                return 1
            args.mock = not args.live
            _, ledger = _health(args, store)
            if ledger is None:
                print("Error: sources.yaml is needed (the AI layer records provider health in the same ledger)")
                return 1
            if args.action == "ask" and not (args.lane and args.text):
                print("Error: ask needs --lane and --text")
                return 1
            return ai_commands.run_ai(args, store, ledger, sync_mod.utc_now())
        if args.cmd == "observatory":
            try:
                from .observatory import commands as obs_commands        # loaded only here: the observatory can never stop collection, research or the sheets
            except ImportError as exc:
                print("APPLICATION problem: the observatory's files are missing or incomplete (" + str(exc) + "). Check that the folder contentintel/observatory/ was uploaded "
                      "in full (see docs/observatory/README.md, 'Checking the upload').")
                return 1
            _, ledger = _health(args, store)
            if ledger is None:
                print("Error: sources.yaml is needed (the observatory records collector health in the same ledger)")
                return 1
            code = obs_commands.run(args, store, ledger, sync_mod.utc_now())
            _save_health(ledger, store, args)
            return code
        if args.cmd == "voice":
            return tools_mod.run_voice(args, store, sync_mod.utc_now(), judge=lambda: _seed_judge_client(args, store), analyze=lambda: _voice_analyze_client(args, store))
        if args.cmd == "analyze":
            return tools_mod.run_analyze(args, sync_mod.utc_now(), store=store)
        if args.cmd == "skills":
            return batch2_mod.run_skills(args, store, sync_mod.utc_now())
        if args.cmd == "stage":
            return stage_mod.run_stage(args, store, sync_mod.utc_now())
        if args.cmd == "batch3":
            return batch3_mod.run_batch3(args, store, sync_mod.utc_now())
        if args.cmd == "intel":
            return intel_mod.run_intel(args, store, sync_mod.utc_now())
        if args.cmd == "observatory-ideas":
            return obs_ideas_mod.run_observatory_ideas(args, store, sync_mod.utc_now(), judge=lambda: _seed_judge_client(args, store))
        if args.cmd == "velocity":
            return velocity_mod.run_velocity(args, store, sync_mod.utc_now())
        if args.cmd == "learn":
            return learning_mod.run_learn(args, store, sync_mod.utc_now())
        if args.cmd == "facebook":
            return facebook_mod.run_facebook(args, store, sync_mod.utc_now())
        if args.cmd == "reddit":
            return reddit_mod.run_reddit(args, store, sync_mod.utc_now())
        if args.cmd == "agent-browser-trial":
            return abtrial_mod.run_cli(args, store, sync_mod.utc_now())
        if args.cmd == "reviews":
            return reviews_mod.run_reviews(args, store, sync_mod.utc_now(), sniff="auto")
        if args.cmd == "footage":
            drive, missing = _drive() if args.action != "status" else (None, "")
            deps = None
            _footage_raw = apify_mod.build_apify(os.environ) if args.action in ("fetch", "fetch_and_scan") else None
            from .research_tools import _collect_apify_cap
            _footage_apify = apify_mod.capped(_footage_raw, store, sync_mod.utc_now(), _collect_apify_cap(args), "collect")          # F20 M16: the footage listing counts against the month's shared cap too
            if args.action in ("fetch", "fetch_and_scan"):
                finder, no_search_why = _account_finder(args, store)
                import shutil
                import subprocess
                from . import research_tools as _rt
                from . import videofetch as _vf
                import tempfile as _tf
                jar = None
                texts, cookie_notes = footage_cookie_texts(os.environ)
                for line in cookie_notes:
                    print(f"footage: {line}")
                if any((t or "").strip() for t in texts):                                  # the cookies the other tools already hold, as the file yt-dlp reads: Instagram and YouTube refuse a client with none (429, 'Sign in to confirm you're not a bot')
                    jar = str(Path(_tf.mkdtemp(prefix="footage-cookies-")) / "cookies.txt")
                    _vf.cookie_file(texts, Path(jar))
                base = _video_runner(None) or (lambda *a, **k: (None, "yt-dlp is not installed"))
                ig_lister = footage_fetch_mod.guarded_instagram_lister(store, sync_mod.utc_now(), texts[0], browser_mod.load_browser_settings(getattr(args, "browser_config", "browser.yaml"))["sites"]["instagram"])
                deps = {"run_list": _FOOTAGE_LISTER or subprocess.run, "download": (lambda url, dest, cookies, max_mb, timeout: base(url, dest, None if ("instagram.com" in url and ig_lister.stopped()) else jar, max_mb, timeout)),
                        "get": lambda url: _rt.default_get(url, headers={"Accept": "text/html,application/xhtml+xml"}, timeout=30), "find_accounts": finder, "no_search_why": no_search_why,
                        "list_instagram": ig_lister,
                        "list_instagram_apify": footage_fetch_mod.apify_instagram_lister(_footage_apify)} if (shutil.which("yt-dlp") or _FOOTAGE_LISTER) else {"run_list": subprocess.run, "download": lambda *a, **k: (None, "yt-dlp is not installed"), "get": lambda url: (0, ""), "find_accounts": finder, "no_search_why": no_search_why}
            code = footage_mod.run_footage(args, store, sync_mod.utc_now(), drive=drive, missing=missing, fetch_deps=deps)
            settled = apify_mod.settle_items(_footage_raw, store, sync_mod.utc_now(), 0, "the footage Instagram listing")     # F19 M13: spent money moves the month's counter
            if settled:
                print(f"footage: {settled}")
            return code
        if args.cmd == "canon":
            return batch2_mod.run_canon(args, store, sync_mod.utc_now(), clients=lambda: _registry_clients(args, store))
        if args.cmd == "analytics":
            return tools_mod.run_analytics(args, store, sync_mod.utc_now())
        if args.cmd == "apify-budget":
            return tools_mod.run_apify_budget(args)
        if args.cmd == "pageid":
            return tools_mod.run_pageid(args)
        if args.cmd == "pool":
            return tools_mod.run_pool(args)
        if args.cmd == "assets":
            return tools_mod.run_assets(args, store, sync_mod.utc_now())
        if args.cmd == "motion":
            return tools_mod.run_motion(args)
        if args.cmd == "health":
            return _health_cmd(args, store)
        if args.cmd == "acceptance":
            return _acceptance_cmd(args, store)
        if args.cmd == "evidence":
            return _evidence_cmd(args, store)
        if args.cmd == "status":
            state = sync_mod.catalogue_state(args.brand, store)
            print(json.dumps(state, indent=1))
            return 0 if state["usable"] else 2
    except (BrandError, StoreError, sync_mod.BaselineError, FetchError, sheets_mod.SheetsError,
            docs_mod.DocsError, ib_mod.IdeaBankError, rules_mod.RuleError, drive_mod.DriveError, planner_mod.PlanError, brief_mod.BriefError, research_mod.ResearchError, collectors_mod.CollectError, browser_mod.BrowserError, KeyError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    return 1


if __name__ == "__main__":                                  # `python -m contentintel.cli ...` used to import the file and exit 0 doing nothing: a silent success is worse than a failure
    sys.exit(main())
