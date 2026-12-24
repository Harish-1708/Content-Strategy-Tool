"""Live acceptance: prove, from the machine that does the work, that each declared route really answers.

Unit tests prove the code handles an answer correctly; they cannot prove a platform still talks to GitHub's
servers. An acceptance run does: it makes one small, real call per route, records exactly what happened
(time, version, route, how many items, the error code), and feeds the result to the health ledger. A route is
trusted ("healthy") only after one has passed recently, for the route as it is declared now.

Each result is kept, failures included, in data/_shared/acceptance.jsonl. The idea of a ledger of real
per-action results, with failures kept, follows Agent-Reach's release-acceptance record (MIT; see
THIRD_PARTY_NOTICES.md).

A route that cannot run because a secret is missing is reported as skipped, not failed, and stays
unverified. A route that is resting after a block is not asked again.
"""
import os
import re
import time
from dataclasses import dataclass, field

from . import contract
from .contract import Failure
from .safety import scrub

KINDS = ("web", "news")
_NOT_RUN = ("skipped", "no login", "no key")          # the words check rows use when they could not even try


class Skipped(Exception):
    """A probe that could not run (a missing key, an exhausted cap): reported as skipped, never as failed."""


@dataclass
class Probe:
    source: str
    action: str
    route: str
    run: object = None          # () -> (items, detail); raises on failure
    skip: str = ""              # why it cannot run now (a missing secret), in plain words


@dataclass
class Context:
    """What the probes need. Each runner is a function; a missing one means the route cannot be checked on this machine."""
    registry: object
    collect_check: object = None      # (source, backend) -> a check_collectors row
    provider_check: object = None     # (provider name, kind) -> a check_providers row
    claude_check: object = None       # () -> detail
    catalogue_check: object = None    # () -> (items, detail)
    youtube_check: object = None      # () -> (items, detail), the yt-dlp route
    youtube_api_check: object = None  # () -> (items, detail), the official Data API route
    observatory_checks: dict = field(default_factory=dict)   # (source, route) -> () -> (items, detail), the competitor-site routes
    providers: tuple = ()             # provider names that have a key
    missing: dict = field(default_factory=dict)     # (source, route) -> reason


_OBSERVATORY_ACTIONS = {("reddit", "apify"): "read_apify", ("x_posts", "apify"): "read_apify", ("linkedin_posts", "apify"): "read_apify", ("x_posts", "public_search"): "read_public_search", ("linkedin_posts", "public_search"): "read_public_search", ("competitor_stores", "public_json"): "catalogue_walk", ("competitor_stores", "sitemap"): "read_sitemap", ("competitor_pages", "static_fetch"): "read_page",
                        ("competitor_pages", "feed"): "read_feed", ("competitor_pages", "reader"): "read_via_reader", ("competitor_pages", "social_profile"): "read_social_profile", ("reddit", "api"): "read_subreddit", ("reddit", "agent_reach"): "read_subreddit", ("agent_reach_research", "youtube"): "search_youtube"}


def row_result(row):
    """(items, detail) from a check row, or raise the failure it describes."""
    detail = str(row.get("detail") or row.get("problem") or "")
    if row.get("ok"):
        return int(row["items"] if "items" in row else row.get("count", 1)), detail
    if detail.startswith(_NOT_RUN):
        raise Skipped(detail)
    raise Failure(row.get("code") or contract.classify_message(detail) or contract.UPSTREAM_BROKEN, detail or "the check failed")


def build_probes(ctx, wanted=None):
    """One probe per enabled route that has something to check, in the order of sources.yaml."""
    probes = []
    for src in ctx.registry.sources.values():
        if src.status == "planned" or (wanted and src.id not in wanted):
            continue
        for rt in src.enabled_routes():
            key = (src.id, rt.name)
            skip = ctx.missing.get(key, "")
            if src.id in ("meta_ads", "tiktok", "instagram", "deep_research") and rt.name in ("browser", "apify"):
                backend = "apify" if rt.name == "apify" else "browser"
                if src.id in PARKED:
                    skip = PARKED[src.id]                                                       # follow-up 30 4.4: parked by Harish's decision: not run, not asked for, not a failure
                elif ctx.collect_check is None:
                    skip = skip or "no collection check on this machine"
                probes.append(Probe(src.id, "check", rt.name, None if skip else (lambda s=src.id, b=backend: row_result(ctx.collect_check(s, b))), skip))
            elif src.id == "web_search":
                for kind in KINDS:
                    missing = ("Agent-Reach search is off here: set AGENT_REACH_SEARCH=on (the workflows set it)" if rt.name.startswith("agent_reach")
                               else "no API key for this service")
                    reason = skip or ("" if rt.name in ctx.providers else missing)
                    if ctx.provider_check is None:
                        reason = reason or "no search check on this machine"
                    probes.append(Probe(src.id, f"search_{kind}", rt.name, None if reason else
                                        (lambda n=rt.name, k=kind: row_result(ctx.provider_check(n, k))), reason))
            elif src.id == "shopify_catalogue":
                skip = skip or ("" if ctx.catalogue_check else "no brand catalogue to try")
                probes.append(Probe(src.id, "fetch_page", rt.name, None if skip else ctx.catalogue_check, skip))
            elif src.id == "youtube_public" and rt.name == "data_api":
                skip = skip or ("" if ctx.youtube_api_check else "no key: set YOUTUBE_API_KEY")
                probes.append(Probe(src.id, "video_details", rt.name, None if skip else ctx.youtube_api_check, skip))
            elif src.id == "youtube_public":
                skip = skip or ("" if ctx.youtube_check else "no yt-dlp on this machine")
                probes.append(Probe(src.id, "metadata", rt.name, None if skip else ctx.youtube_check, skip))
            elif src.id in ("competitor_stores", "competitor_pages", "reddit", "agent_reach_research", "x_posts", "linkedin_posts"):
                action = _OBSERVATORY_ACTIONS.get(key, "check")
                fn = ctx.observatory_checks.get(key)
                skip = skip or ("" if fn else ("no key: set APIFY_TOKEN" if rt.name == "apify" else "no key: set SERPER_API_KEY" if rt.name == "public_search" else "no contact address or no brand website: set OBSERVATORY_CONTACT"))
                probes.append(Probe(src.id, action, rt.name, None if skip else fn, skip))
            elif src.id == "claude":
                skip = skip or ("" if ctx.claude_check else "no ANTHROPIC_API_KEY")
                probes.append(Probe(src.id, "check", rt.name, None if skip else (lambda: (1, str(ctx.claude_check()))), skip))
    return probes


def _clause_cut(text, limit):
    """A live message kept to `limit` characters, cut at the end of a clause and never in the middle of a word (scrub() cuts at the character)."""
    from .read_gate import _tidy
    return _tidy(text, limit)


# Follow-up 30 4.4 (2026-12-13): Gemini deep research is PARKED by Harish's decision. Acceptance does not run it, does not ask for cookies and does not count a login wall as a failure; the job is covered by the free pool.
PARKED = {"deep_research": "parked by Harish's decision (2026-12-13): Gemini is not asked for cookies and its login wall is not treated as a failure; the job is covered by the free provider pool"}


def run_acceptance(probes, *, health, store, now, version, run_id, clock=time.monotonic, platform=None):
    """Run each probe once. Returns one result per probe; passed and failed ones are written to the ledger and the health ledger."""
    platform = platform or ("github-actions" if os.environ.get("GITHUB_ACTIONS") else "other")
    results = []
    for p in probes:
        base = {"source": p.source, "action": p.action, "route": p.route, "items": 0, "code": "", "detail": "", "elapsed_ms": 0}
        rest = health.is_paused(p.source, p.route, now)
        if p.skip or rest:
            results.append({**base, "status": "skipped", "detail": p.skip or rest["message"]})
            continue
        t0 = clock()
        try:
            items, detail = p.run()
            if items < 1:
                raise Failure(contract.UPSTREAM_BROKEN, "answered, but nothing usable came back")
            passed, code, message = True, "", detail
        except Skipped as why:
            results.append({**base, "status": "skipped", "detail": str(why)})
            continue
        except Exception as exc:        # a probe may fail in any way; the failure is the finding
            err = contract.classify_exception(exc)
            items, passed, code, message = 0, False, err["code"], err["message"]
        ms = int((clock() - t0) * 1000)
        record = {"at": now, "run": run_id, "source": p.source, "action": p.action, "route": p.route, "items": items, "passed": passed,
                  "code": code, "message": _clause_cut(scrub(message, 5000), 700), "elapsed_ms": ms, "version": version,
                  "route_hash": health.route_hash(p.source, p.route), "platform": platform}
        health.record_acceptance(record)
        store.append_acceptance(record)
        results.append({**base, "status": "passed" if passed else "failed", "items": items, "code": code, "detail": record["message"],
                        "elapsed_ms": ms})
    return results


READER_NAMES = {("competitor_pages", "reader"): " [Jina Reader]"}


def classify_failure(code, detail):
    """FOLLOW-UP 31 RF13: WHY a route failed and WHO acts, in plain words: a quota resets by itself, a rate limit resets by itself, a missing session is Harish's call, a refused key or permission needs Harish. Never a cookie refresh on a theory."""
    text = f"{code} {detail}".lower()
    if "quota" in text or "quotaexceeded" in text or "credits" in text or "402" in text or "monthly cap" in text or "over the cap" in text or "over cap" in text or "free limit" in text or "daily limit" in text or "monthly limit" in text:          # ANSWERS N11
        return "QUOTA: it resets by itself (daily) or needs credits; nothing is refreshed, the route is tried again next run"
    if "429" in text or "rate limit" in text or "too many" in text:
        return "RATE LIMIT: it clears by itself; the route is tried again next run, nothing is refreshed"
    if "no " in text and "session" in text or "not set up" in text or "not saved" in text or "login" in text:
        return "MISSING SESSION: Harish's call (his cookie or session, GitHub Secrets only); nothing is refreshed here"
    if "401" in text or "403" in text or "forbidden" in text or "permission" in text or "api key" in text:
        return "PERMISSION: the key or its permission needs Harish; nothing is retried round it"
    return "UNCLASSIFIED: see the detail; not a quota, rate limit, session or permission"


PARKED_SITES_LINE = ("  Boss and Xiaohongshu: PARKED (no setup possible on a hosted runner): they are read only through OpenCLI in a browser a person has logged in to, on a machine you control, so they are not run, no login or cookie is asked for, and they are not a failure; "
                     "they are set up only when Harish provides that machine, and until then nothing is claimed for them")
GEMINI_LINE = "  Gemini deep research: PARKED by Harish's decision (2026-12-13): not run, no cookie asked for, not a failure; the free provider pool covers the job"


def secret_lines(environ=None):
    """FOLLOW-UP 32: which of the secrets the routes use are SET, by NAME only (never a value), and the one that is closed for good."""
    env = os.environ if environ is None else environ
    state = lambda name: "SET" if str(env.get(name) or "").strip() else "NOT SET"                   # noqa: E731
    return [f"  Secrets in use (names only): YOUTUBE_API_KEY {state('YOUTUBE_API_KEY')} (the official YouTube route); JINA_API_KEY {state('JINA_API_KEY')} (the page-reader route of the offer chain); PIXABAY_API_KEY {state('PIXABAY_API_KEY')} (stock footage)",
            "  META_AD_LIBRARY_TOKEN: closed for good by Harish's decision (2026-12-14): the Meta Ad Library is read through the alternative routes only, never asked for"]


def format_results(results, environ=None):
    lines = ["Acceptance: one small live call per route (passed routes become healthy; skipped ones stay unverified)", GEMINI_LINE, *secret_lines(environ)]
    for r in results:
        label = f"{r['source']} / {r['route']} / {r['action']}"
        label += READER_NAMES.get((r["source"], r["route"]), "")                           # F17 item 20: the route is called `reader` in every line, so a search for 'jina' never found it although it ran and passed in #32 and #33
        tail = (f"{r['items']} item(s) in {r['elapsed_ms']} ms" if r["status"] == "passed"
                else f"{r['code']}: {r['detail']}" if r["status"] == "failed" else r["detail"])
        lines.append(f"  {label:<52} {r['status'].upper():<8} {tail}"[:230])
        if r["status"] == "failed":
            lines.append(f"      why and who acts: {classify_failure(r.get('code', ''), r.get('detail', ''))}")
        elif r["status"] == "skipped":                                                                # FOLLOW-UP 32: a skip is classified too (Apify cap, no credits, no session), never a bare 'skipped'
            kind = classify_failure("", r.get("detail", ""))
            if not kind.startswith("UNCLASSIFIED"):
                lines.append(f"      why skipped and who acts: {kind}")
    passed = sum(r["status"] == "passed" for r in results)
    failed = sum(r["status"] == "failed" for r in results)
    lines.append(f"  {passed} passed, {failed} failed, {len(results) - passed - failed} skipped")
    capped_out = [r for r in results if r["status"] == "skipped" and "cap-blocked" in str(r.get("detail"))]
    if capped_out:                                                                        # FOLLOW-UP 54: a cap skip is never a fail and never hidden inside a green
        lines.append(f"  Apify routes NOT TESTED this month: cap ({len(capped_out)}: " + ", ".join(f"{r['source']}/{r['route']}" for r in capped_out) + "); these are not failures, the route is simply unproven until the cap allows a read")
    lines += verdict_lines(results)                                                         # AUDIT-FIX W16: a spent quota or cap and a route the owner parked are listed under their own headings and do not turn the run red by themselves
    lines += denominator_lines(results)
    lines += checked_lines(results)
    lines += fallback_lines(results)
    lines.append(PARKED_SITES_LINE)
    from . import matrix_count
    lines.append(matrix_count.line("."))
    return "\n".join(lines)


def checked_lines(results):
    """FOLLOW-UP 46 item 11: one line per route that says whether THIS run asked it ('checked in this run: yes' for a passed or failed route, 'no' for a skipped one, with the reason): a skipped route's health is only what an earlier run proved, never what this run saw.
    Counted from the results; nothing is judged."""
    out = ["  checked in this run (route by route):"]
    for r in results:
        asked = r["status"] in ("passed", "failed")
        out.append(f"    {r['source']}/{r['route']}: checked in this run: " + ("yes" if asked else "no") + (f" ({r['status']})" if asked else f" (skipped: {str(r.get('detail') or 'no reason given')[:90]}; its health is whatever an earlier run proved)"))
    return out


def fallback_lines(results):
    """FOLLOW-UP 40 item 11: for each source with a failed or skipped route, which OTHER routes the same run listed for it and what each did, or the plain statement that no second route exists. Nothing is worked around: a second route is only another honest route
    (never a disguised identity, never a login the owner has not given); this line only reports what is configured and how it did."""
    by = {}
    for r in results:
        by.setdefault(r["source"], []).append(r)
    out = []
    for source, rows in by.items():
        bad = [r for r in rows if r["status"] in ("failed", "skipped")]
        if not bad:
            continue
        for b in bad:
            others = [r for r in rows if r is not b]
            if source in PARKED:                                                                   # FOLLOW-UP 46 item 19: the parked source says what covers its job, instead of 'no second route'
                out.append(f"  fallback for {source}/{b['route']} ({b['status']}): PARKED by decision, not a gap: the free provider pool covers the job (Reddit and the other web sources are read by their own routes listed above); {PARKED[source][:110]}")
            elif not others:
                out.append(f"  fallback for {source}/{b['route']} ({b['status']}): no second route is configured for this source: it is read only through this route, so while it {b['status']} the source is unread (explicit; no evasion, no disguised identity is used or planned)")
            else:
                out.append(f"  fallback for {source}/{b['route']} ({b['status']}): other route(s) in this run: " + ", ".join(f"{o['route']} {o['status'].upper()}" for o in others) + (" (the source is still read)" if any(o["status"] == "passed" for o in others) else " (none passed: the source is unread)"))
    return out or ["  fallbacks: no route failed or was skipped in this run (explicit zero)"]


def denominator_lines(results):
    """FOLLOW-UP 36 RF13b: the denominator named check by check. 'N of M' is never left as a bare number: the routes in each group are listed by name, a skip is not counted as a pass, and a route that did not run in this run is
    said not to be proved by it (a stored verdict is not a check made now)."""
    groups = {"passed": [], "failed": [], "skipped": []}
    for r in results:
        groups.setdefault(r["status"], []).append(f"{r['source']}/{r['route']}")
    out = [f"  denominator: {len(results)} route check(s) were listed in this run:"]
    for status in ("passed", "failed", "skipped"):
        names = groups.get(status, [])
        out.append(f"    {status} ({len(names)}): " + (", ".join(names) if names else "none (explicit zero)"))
    out.append("  a skipped route is NOT a pass and not proof of a fallback: it was not asked in this run, so its health is whatever an earlier run proved (see the last-proved time on its own line)")
    return out


# AUDIT-FIX W16 (Acceptance was red in 16 of 25 runs, mostly for an Apify month cap that was spent): a FAILED route is sorted into one of three groups. Only a real breakage turns the run red; a quota or cap that
# is spent (it resets by itself or needs credits) and a route the owner parked (switched off, or a channel the owner chose not to set up) are listed under their own headings. Every line printed before is still printed.
_SPENT_WORDS = re.compile(r"quota|credits|\bcap\b|cap-blocked|over the cap|over cap|402|budget|free limit|daily limit|monthly limit|usage limit", re.I)          # ANSWERS N11 (Acceptance #64): "Exa (free hosted search): its free limit was reached" is a spent allowance that resets by itself, not a breakage
_PARKED_WORDS = re.compile(r"\bparked\b|switched off|owner switch|turned off by|off by the owner|off by (?:harish's |the owner's )?decision|chose not to set", re.I)


def verdict(results):
    """{'broken': [...], 'spent': [...], 'parked': [...]}: the FAILED routes, sorted. 'spent' = RATE_LIMITED whose message names a quota, a cap, credits or a budget (QuotaError lands here too);
    'parked' = a source in PARKED, or a failure whose message says the owner switched or parked it; everything else is 'broken' and turns the run red."""
    out = {"broken": [], "spent": [], "parked": []}
    for r in results:
        if r.get("status") != "failed":
            continue
        detail = str(r.get("detail") or "")
        if r.get("source") in PARKED or _PARKED_WORDS.search(detail):
            out["parked"].append(r)
        elif r.get("code") == contract.RATE_LIMITED and _SPENT_WORDS.search(f"{detail} {r.get('code', '')}"):
            out["spent"].append(r)
        else:
            out["broken"].append(r)
    return out


def verdict_lines(results):
    """The three headings of the run's verdict (AUDIT-FIX W16), each with an explicit zero."""
    v = verdict(results)
    names = lambda rows: ", ".join(f"{r['source']}/{r['route']} ({r.get('code') or 'no code'})" for r in rows) or "none (explicit zero)"          # noqa: E731
    return [f"  verdict: {len(v['broken'])} real breakage(s) turn this run red: {names(v['broken'])}",
            f"  SPENT QUOTA OR CAP ({len(v['spent'])}; listed on their own, they do not turn the run red by themselves: each resets by itself or needs credits, and the route is tried again next run): {names(v['spent'])}",
            f"  PARKED BY THE OWNER ({len(v['parked'])}; switched off or not set up by the owner's choice, not a failure of the route): {names(v['parked'])}"]
