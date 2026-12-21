"""Audience voice: what people actually say about a topic, brand or competitor, with the engagement that proves it.

The engine is last30days-skill (https://github.com/mvanhorn/last30days-skill, MIT licence, copyright 2026 Matt Van Horn), connected as it is: its own program, run from its own repository checkout
(connection `last30days`, contentintel/connections.py), reading Reddit (real upvote counts), Hacker News, YouTube, GitHub, Polymarket, Digg, Bluesky, dev.to and more without a key. The platform adds only
what a program run by a workflow needs: a query plan written here (so the engine needs no language model of its own), the owner's switches, a health score, and the answer in the platform's shape.

Three modes: research (one topic), competitors (several named peers side by side) and discover (what is accelerating in a field). The platform's own backup is a small Hacker News and Reddit reader
(below) that runs when the repository cannot, as the owner's route chooses. Everything comes back as `voice items`: {source, title, url, summary, engagement, published, cluster}; they are kept per brand in
data/<brand>/extras/voice.json and used four ways: as audience evidence when ideas are scored, as quotes in briefs, as seeds for further research, and in the competitor view.
Nothing is made up: an empty answer is an empty answer, and a source that failed is reported as failed, never as "nothing said".
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, quote_plus

from . import connections as CONN
from . import contract as K
from . import reddit_archive
from .apify import ApifyRunUnfinished, reddit_fallback_actor, reddit_held, reddit_lane, token_refused
from .safety import scrub

SCRIPT = Path("skills") / "last30days" / "scripts" / "last30days.py"
MODES = ("research", "competitors", "discover")
KEEP = 2000                      # items kept per brand
SUMMARY = 400
FAILED = {"rate-limited", "auth-failed", "unreachable", "timeout", "schema-drift", "error", "payment-required", "bot-check"}
# What the engine may read without any key; the owner's other keys (a GitHub token, a search key) are handed over only if the connection's secrets switch is on.
DEFAULT_SOURCES = ("reddit", "hackernews", "youtube", "github", "polymarket", "digg", "bluesky", "devto")
# Three lanes the engine runs through the ScrapeCreators service (100 free credits once, then paid from about 10 dollars a month). They are added to every query ONLY when the owner has set SCRAPECREATORS_API_KEY and the connection's secrets switch is on.
KEYED_LANES = ("tiktok", "instagram", "meta_ads")
SIGNALS = ("complaint", "praise", "question", "comparison")


def build_plan(topic, sources=None, intent="product"):
    """The JSON query plan the engine accepts with --plan: the topic itself, what people complain about, and what people compare it with. Written here so no language model is needed."""
    topic = " ".join(str(topic).split())[:120]
    srcs = list(sources or DEFAULT_SOURCES)
    return {"intent": intent, "freshness_mode": "balanced_recent", "cluster_mode": "topic", "subqueries": [
        {"label": "primary", "search_query": topic, "ranking_query": f"What are people saying about {topic} right now?", "sources": srcs, "weight": 1.0},
        {"label": "problems", "search_query": f"{topic} problem complaint regret returns", "ranking_query": f"What do people complain about or regret with {topic}?", "sources": [s for s in srcs if s in ("reddit", "youtube", "hackernews", "bluesky")] or srcs, "weight": 0.8},
        {"label": "choosing", "search_query": f"{topic} vs alternative worth it review", "ranking_query": f"What do people compare {topic} with, and what makes them choose?", "sources": [s for s in srcs if s in ("reddit", "youtube", "hackernews")] or srcs, "weight": 0.7}]}


def _engagement_total(eng):
    """One headline number for the engagement counters of a result (the biggest counter-like value; nothing is invented)."""
    if not isinstance(eng, dict):
        return 0
    nums = [v for k, v in eng.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and "ratio" not in k and v >= 0]
    return int(max(nums)) if nums else 0


def _item(source, title, url, summary, eng, published, cluster, topic, mode, entity=""):
    return {"source": str(source or "")[:30], "title": " ".join(str(title or "").split())[:200], "url": str(url or "")[:400], "summary": " ".join(str(summary or "").split())[:SUMMARY],
            "engagement": {k: v for k, v in (eng or {}).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}, "weight": _engagement_total(eng), "published": str(published or "")[:30],
            "cluster": str(cluster or "")[:120], "topic": topic, "mode": mode, "entity": entity}


def _from_report(report, topic, mode, entity=""):
    clusters = report.get("clusters") or []
    out = []
    for r in report.get("results") or []:
        if not isinstance(r, dict):
            continue
        idx = r.get("cluster")
        cl = clusters[idx].get("title", "") if isinstance(idx, int) and 0 <= idx < len(clusters) and isinstance(clusters[idx], dict) else ""
        out.append(_item(r.get("source"), r.get("title"), r.get("url") or r.get("candidate_id"), r.get("summary"), r.get("engagement"), r.get("published_at"), cl, topic, mode, entity))
    return out


def normalise(report, topic, mode="research"):
    """voice items from any of the engine's three JSON shapes: a research report, a comparison envelope (one report per entity) or a discovery export (topics that are accelerating)."""
    if not isinstance(report, dict):
        raise K.Failure(K.UPSTREAM_BROKEN, "last30days answered with something that is not a report")
    status = report.get("source_status") if isinstance(report.get("source_status"), dict) else {}
    if report.get("comparison") and isinstance(report.get("reports"), list):
        items, status = [], {}
        for entry in report["reports"]:
            if isinstance(entry, dict) and isinstance(entry.get("report"), dict):
                items += _from_report(entry["report"], topic, "competitors", str(entry.get("entity") or ""))
                for k, v in (entry["report"].get("source_status") or {}).items():
                    status[k] = v if status.get(k) in (None, "ok", "no-results") else status[k]
        return items, status
    if report.get("kind") == "discovery":
        items = []
        for r in report.get("results") or []:
            if isinstance(r, dict):
                title = r.get("topic") or r.get("title") or r.get("name") or r.get("headline") or ""
                eng = {k: v for k, v in r.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in ("rank",)}
                items.append(_item(",".join(map(str, r.get("sources") or [])) or r.get("source") or "discovery", title, r.get("url") or "", r.get("summary") or r.get("angle") or r.get("why") or "", eng, r.get("published_at") or "", "", topic or report.get("domain", ""), "discover"))
        return items, status
    return _from_report(report, topic, mode), status


SKIP_AFTER_FAILURE = ("youtube",)           # a source that failed in one ask is left out of the asks after it in the same run: YouTube failed on all 6 asks of Research tools #44, each time costing a call that could not work


def explain_youtube(text):
    """In words, why YouTube failed, from what the engine said: a real rate limit (HTTP 429) is a limit; a bot check is GitHub's address being refused. Neither is a broken route. '' when the text says nothing about YouTube."""
    parts = [p.strip() for p in re.split(r"\s*\|\s*|\n", str(text or "")) if "youtube" in p.lower()]
    if not parts:
        return ""
    low = " ".join(parts).lower()
    kind = ("a bot check: YouTube refuses GitHub's data-centre addresses (the route itself is not broken; cookies for yt-dlp or a YouTube Data API key would be the way through)" if re.search(r"sign in to confirm|not a bot|captcha|bot check", low)
            else "a real rate limit (HTTP 429): YouTube asked the runner to slow down" if re.search(r"429|too many requests|rate.?limit", low) else "an error the engine did not explain")
    return f"youtube failed because of {kind}; the engine said: {scrub(' | '.join(parts), 240)}"


def relabel_youtube(status, text):
    """YouTube's status, in the same words as the explanation: when the engine said YouTube refused the runner with a bot check, the status reads 'bot-check', not the engine's blanket 'rate-limited' (Voice #45 printed both, and they disagreed)."""
    if status.get("youtube") in FAILED and explain_youtube(text).startswith("youtube failed because of a bot check"):
        return {**status, "youtube": "bot-check"}
    return status


def failed_sources(status):
    return sorted(k for k, v in (status or {}).items() if v in FAILED)


class ExternalLast30Days:
    """last30days run as itself: `python skills/last30days/scripts/last30days.py <topic> --emit json --plan <file>` inside its own checkout, in an environment that holds only what the connection declares."""

    def __init__(self, settings, *, root=None, environ=None, runner=subprocess.run, python=None, timeout=420):
        self.settings, self.runner, self.timeout = settings, runner, timeout
        self.root = (Path(root) if root else CONN.external_dir() / "last30days").resolve()          # absolute: the engine is started INSIDE this folder, so a relative script path would be looked for there a second time
        self.environ = environ if environ is not None else {}
        self.python = python or sys.executable
        self.engine_notes = ""                     # what the engine said about sources that failed, even when other sources answered
        self.sc_out_of_credits = False             # ScrapeCreators answered 402 'payment required': its credits are spent
        self.engine_summary = ""                   # its own account of the run: research quality, bonus sources (TikTok, Instagram) that were unavailable or returned nothing
        self.skipped = set()                       # sources left out of the rest of this run because they failed (SKIP_AFTER_FAILURE)
        self.last_error = ""                       # why the repository's own route failed on the last call, in words (the platform's backup answers; this is what the run reports)

    def command(self, topic, mode, plan_path, peers=(), depth="quick"):
        script = str(self.root / SCRIPT)
        if mode == "discover":
            cmd = [self.python, script, "--discover", topic or "", "--discover-shallow", "--emit", "json"]
        else:
            query = f"{topic} vs " + " vs ".join(peers) if mode == "competitors" and peers else topic
            cmd = [self.python, script, query, "--emit", "json", "--plan", str(plan_path), "--no-browser-cookies"]
            if mode == "competitors" and peers:
                cmd += ["--competitors-list", ",".join(peers)]
        return cmd + [f"--{depth}"] if depth in ("quick", "deep") and mode != "discover" else cmd

    def run(self, topic, mode="research", peers=(), depth="quick"):
        self.last_error = self.engine_notes = self.engine_summary = ""
        self.sc_out_of_credits = False
        try:
            return self._run(topic, mode, peers, depth)
        except K.Failure as exc:
            self.last_error = f"{exc.code}: {exc.message}"
            raise

    def _run(self, topic, mode, peers, depth):
        if not (self.root / SCRIPT).is_file():
            raise K.Failure(K.NEED_SETUP, "last30days is not installed here (run the connections install action)")
        env = CONN.external_env(self.settings, "last30days", self.environ)
        with tempfile.TemporaryDirectory(prefix="l30-") as tmp:
            env["HOME"], env["LAST30DAYS_MEMORY_DIR"], env["XDG_CONFIG_HOME"] = tmp, "", tmp         # nothing is saved outside this folder; the engine's own config is never read
            plan = Path(tmp) / "plan.json"
            lanes = tuple(s for s in DEFAULT_SOURCES + (KEYED_LANES if env.get("SCRAPECREATORS_API_KEY") else ()) if s not in self.skipped)          # env holds the key only if the owner allows it; a source that failed earlier in this run is left out
            if "meta_ads" in lanes:                                                                         # the engine runs Meta Ads only when it is also opted in (a key alone is not enough)
                env["INCLUDE_SOURCES"] = "meta_ads"
            plan.write_text(json.dumps(build_plan(topic, lanes)), encoding="utf-8")
            cmd = self.command(topic, mode, plan, peers, depth)
            try:
                done = self.runner(cmd, capture_output=True, text=True, timeout=self.timeout, env=env, cwd=str(self.root))
            except subprocess.TimeoutExpired:
                raise K.Failure(K.TIMEOUT, f"last30days did not finish within {self.timeout} seconds") from None
            except OSError as exc:
                raise K.Failure(K.NEED_SETUP, f"last30days could not start ({exc.__class__.__name__})") from None
        stderr_lines = [ln.strip() for ln in (done.stderr or "").splitlines() if ln.strip()]
        keep = ("research quality", "bonus source", "missing", "returned 0", "returned no", "no results", "unavailable", "skipped", "credit", "payment", "402", "not configured", "rate limit", "errored", "failed")
        self.engine_summary = scrub(" | ".join(ln for ln in stderr_lines if any(w in ln.lower() for w in keep))[:500], 500)     # read BEFORE the exit code is judged: a hard failure keeps the engine's account too
        self.sc_out_of_credits = bool(re.search(r"(scrapecreators|\bSC\b)[^\n]*(402|payment required)|payment required", done.stderr or "", re.I))
        if done.returncode != 0:
            raise K.Failure(K.UPSTREAM_BROKEN, f"last30days stopped ({done.returncode}): {scrub((done.stderr or '')[-300:], 300)}")
        engine_notes = " | ".join(ln.strip() for ln in (done.stderr or "").splitlines() if ln.strip() and any(w in ln.lower() for w in ("failed", "missing", "blocked", "error", "refused", "denied", "forbidden", "sign in", "not a bot", "401", "403", "429")))[-400:]
        self.engine_notes = scrub(engine_notes, 400)
        text = (done.stdout or "").strip()
        start = text.find("{")
        try:
            report = json.loads(text[start:]) if start >= 0 else None
        except ValueError:
            report = None
        if report is None:
            raise K.Failure(K.UPSTREAM_BROKEN, "last30days printed no JSON report")
        items, status = normalise(report, topic, mode)
        status = relabel_youtube(status, f"{self.engine_notes} | {self.engine_summary}")
        self.skipped |= {s for s in SKIP_AFTER_FAILURE if status.get(s) in FAILED}
        bad = failed_sources(status)
        if not items and bad and len(bad) == len(status):
            raise K.Failure(K.UPSTREAM_BROKEN, "every source last30days tried failed: " + ", ".join(f"{k} {status[k]}" for k in bad)
                            + (f". The engine said: {scrub(engine_notes, 400)}" if engine_notes else ""))
        return items, status


class BuiltinVoice:
    """The platform's own backup: Hacker News (its public search) and Reddit (its public search), each a plain read with the engagement the site shows. `get(url)` returns (status, text)."""
    HN = "https://hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=15&numericFilters=created_at_i>{since}"
    REDDIT = "https://www.reddit.com/search.json?q={q}&sort=top&t=month&limit=20"

    def __init__(self, get, now_epoch):
        self.get, self.now = get, now_epoch

    def _json(self, url):
        status, text = self.get(url)
        if status == 429:
            raise K.Failure(K.RATE_LIMITED, "the site asked us to slow down")
        if status in (401, 403):
            raise K.Failure(K.PLATFORM_BLOCKED, f"the site refused this address (HTTP {status})")
        if status != 200:
            raise K.Failure(K.UPSTREAM_BROKEN, f"HTTP {status}")
        try:
            return json.loads(text)
        except ValueError:
            raise K.Failure(K.UPSTREAM_BROKEN, "the answer was not JSON") from None

    def run(self, topic, mode="research", peers=(), depth="quick"):
        if mode == "discover":
            raise K.Failure(K.BAD_INPUT, "the backup reader cannot discover trending topics (that needs last30days)")
        items, status = [], {}
        for entity in ((topic,) + tuple(peers) if mode == "competitors" else (topic,)):
            q = quote_plus(entity)
            try:
                for hit in (self._json(self.HN.format(q=q, since=int(self.now) - 30 * 86400)).get("hits") or []):
                    items.append(_item("hackernews", hit.get("title"), hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}", "",
                                       {"points": hit.get("points") or 0, "num_comments": hit.get("num_comments") or 0}, str(hit.get("created_at") or "")[:10], "", topic, mode, entity if mode == "competitors" else ""))
                status["hackernews"] = "ok"
            except K.Failure as exc:
                status["hackernews"] = "rate-limited" if exc.code == K.RATE_LIMITED else "unreachable"
            try:
                for child in ((self._json(self.REDDIT.format(q=q)).get("data") or {}).get("children") or []):
                    d = child.get("data") or {}
                    items.append(_item("reddit", d.get("title"), "https://www.reddit.com" + str(d.get("permalink") or ""), d.get("selftext"),
                                       {"score": d.get("score") or 0, "num_comments": d.get("num_comments") or 0}, "", d.get("subreddit_name_prefixed") or "", topic, mode, entity if mode == "competitors" else ""))
                status["reddit"] = "ok"
            except K.Failure as exc:
                status["reddit"] = "rate-limited" if exc.code == K.RATE_LIMITED else "auth-failed" if exc.code == K.PLATFORM_BLOCKED else "unreachable"
                if exc.code in (K.PLATFORM_BLOCKED, K.RATE_LIMITED, K.UPSTREAM_BROKEN):
                    # F16 N10: "auth-failed" here is Reddit's public search refusing a datacentre address (HTTP 403), NOT the stored session (this reader never uses it; the session is for the Apify actor).
                    # The free public archive needs no login and no address of ours: asked instead, so the status reads ok through the archive.
                    rows, _said = reddit_archive.search(entity, 15, http=getattr(self, "archive_http", None))
                    posts = [r for r in rows if on_topic(r, topic if mode != "competitors" else entity)]
                    for r in posts:
                        items.append(_item("reddit", r.get("title"), r.get("url"), r.get("body"), {"score": r.get("score") or 0, "num_comments": r.get("numComments") or 0}, str(r.get("createdAt") or "")[:10],
                                           r.get("subreddit") and "r/" + r["subreddit"] or "", topic, mode, entity if mode == "competitors" else ""))
                    if posts:
                        status["reddit"] = "ok (public archive: the site's own search refused this address)"
        if not items and all(v != "ok" for v in status.values()):
            raise K.Failure(K.UPSTREAM_BROKEN, "the backup reader could not reach Hacker News or Reddit")
        return items, status


def actor_discover(seeds, apify, tokens, *, per_query=10, max_queries=2):
    """(items, note) F20 N10: the Reddit fix that does not wait for a browser or a password. When the discover engine's own Reddit read is refused (a datacentre address gets HTTP 403) AND the public archive had nothing, the SAME Apify Reddit
    actor that Collect's Reddit step uses (proven live in Collect #86: it returned 21 posts with the stored session) is asked for the brand's market phrases, with the stored session's token (REDDIT_SESSION_B64: cookies, never a password). It is
    held under the month's shared Apify item cap (a capped pool raises when the cap is used up and the note says so), asks at most `max_queries` phrases a brand and keeps only posts about the phrase (the same whole-word test)."""
    from . import reddit_posts as RP
    items, said = [], []
    if apify is None:
        return [], "the Reddit actor was not asked: no APIFY_TOKEN"
    for phrase in list(seeds)[:max_queries]:
        try:
            raw = RP._read_with_actor(apify, tokens[0] if tokens else "", phrase, "", per_query)
        except Exception as exc:                                                                  # noqa: BLE001 - a refusal, the cap or an outage is a note, never a failed discover run
            said.append(f"the Reddit actor was not available for {phrase!r} ({exc.__class__.__name__}: {str(exc)[:160]})")
            break
        for r in (RP.normalize_post(d, phrase) for d in raw if isinstance(d, dict)):
            if r and on_topic(r, phrase):
                items.append(_item("reddit", r.get("title"), r.get("url"), r.get("text"), {"score": r.get("likes") or 0, "num_comments": r.get("comments") or 0}, str(r.get("posted_at") or "")[:10],
                                   r.get("handle") and "r/" + r["handle"] or "", phrase, "discover", ""))
        said.append(f"{phrase!r}: {len(raw)} read")
    return items, "Reddit actor with the stored session: " + (", ".join(said) or "no phrase to ask") + f"; {len(items)} on-topic post(s)"


def archive_discover(seeds, *, per_query=10, http=None, max_queries=3):
    """(items, note) F17 N10: Reddit posts for the brand's own market phrases from the free public archive (no login, no address of ours), used when the discover engine reports its Reddit read as FAILED
    (Voice discover #65: 'reddit auth-failed' for all three brands, reported by the last30days engine itself: the earlier fallback sat in the backup reader, which never runs when the engine answers).
    Only a post that is about the phrase is kept (the same whole-word test as every other Reddit path)."""
    items, said = [], []
    for phrase in list(seeds)[:max_queries]:
        rows, note = reddit_archive.search(phrase, per_query, http=http)
        said.append(note)
        for r in rows:
            if on_topic(r, phrase):
                items.append(_item("reddit", r.get("title"), r.get("url"), r.get("body"), {"score": r.get("score") or 0, "num_comments": r.get("numComments") or 0}, str(r.get("createdAt") or "")[:10],
                                   r.get("subreddit") and "r/" + r["subreddit"] or "", phrase, "discover", ""))
    return items, f"public archive: {len(items)} on-topic post(s) from {min(len(seeds), max_queries)} phrase(s)"


def gather(settings, topic, *, mode="research", peers=(), depth="quick", now="", external=None, builtin=None, ledger=None):
    """(items, source status, which route answered). The owner's route and switch decide the order (contentintel/connections.py); a failed route is recorded and the other is tried."""
    if mode not in MODES:
        raise K.Failure(K.BAD_INPUT, f"mode must be one of {', '.join(MODES)}")
    (items, status), which = CONN.run_connection(settings, "last30days", (lambda: external.run(topic, mode, peers, depth)) if external else None,
                                                 (lambda: builtin.run(topic, mode, peers, depth)) if builtin else None, now=now, ledger=ledger)
    return items, status, which


def canonical_url(url):
    """F28 R6: ONE address per thread. A Reddit thread is its comments id whatever the host (www, old, np, mobile), path tail, query or trailing slash; any other address loses its scheme, 'www.', query, fragment and trailing slash. '' stays ''. (Discover #85/#86 counted three old Swoveralls threads as new because the same thread arrived under another spelling of its address.)"""
    u = str(url or "").strip()
    if not u:
        return ""
    m = re.search(r"reddit\.com/(?:r/[^/]+/)?comments/([a-z0-9]+)", u, re.I) or re.search(r"redd\.it/([a-z0-9]+)", u, re.I)
    if m:
        return "reddit:" + m.group(1).lower()
    u = re.sub(r"^https?://(?:www\.|m\.)?", "", u, flags=re.I)
    return re.sub(r"\?[^#]*", "", u).rstrip("/").lower()                                  # the query goes, the fragment stays (a TikTok comment is video#c-id: two comments under one video are two items)


def merge(existing, items, now):
    """Add voice items to a brand's kept voice (data/<brand>/extras/voice.json): the same address is kept once with the larger engagement; the most engaged KEEP items stay."""
    def key_of(i):
        return f"{i.get('entity', '')}|" + (canonical_url(i.get("url")) or f"{i['source']}:{i['title']}")      # the same thread under two competitors is kept for each of them; the same thread under two spellings of its address is ONE

    by_url = {}
    collapsed = 0
    for i in (existing or {}).get("items", []):                                               # F28 R6: stored copies of one thread under different spellings of its address collapse to ONE (the earliest first_seen, the larger weight)
        k = key_of(i)
        if k in by_url:
            keep, other = (by_url[k], i) if by_url[k].get("weight", 0) >= i.get("weight", 0) else (i, by_url[k])
            keep["first_seen"] = min(str(keep.get("first_seen") or other.get("first_seen") or ""), str(other.get("first_seen") or keep.get("first_seen") or ""))
            keep["last_seen"] = max(str(keep.get("last_seen") or ""), str(other.get("last_seen") or ""))
            by_url[k] = keep
            collapsed += 1
        else:
            by_url[k] = i
    fresh = 0
    for it in items:
        key = key_of(it)
        old = by_url.get(key)
        if old is None:
            fresh += 1
            by_url[key] = dict(it, first_seen=now, last_seen=now)
        else:
            old.update(last_seen=now)
            if it["weight"] > old.get("weight", 0):
                old.update(engagement=it["engagement"], weight=it["weight"])
    ordered = sorted(by_url.values(), key=lambda i: (-i.get("weight", 0), i.get("title", "")))
    kept = ordered[:KEEP]
    prev = (existing or {}).get("merge_stats") or {}
    stats = {"run": now, "collapsed": collapsed + (prev.get("collapsed", 0) if prev.get("run") == now else 0), "cut": len(ordered) - len(kept) + (prev.get("cut", 0) if prev.get("run") == now else 0),
             "fresh": fresh + (prev.get("fresh", 0) if prev.get("run") == now else 0), "start": prev.get("start") if prev.get("run") == now else len((existing or {}).get("items", []))}
    return {"updated": now, "items": kept, "merge_stats": stats}, fresh      # F29: what the run removed and why travels with the saved voice, and the summary prints it


def removal_line(slug, voice):
    """'<brand>: voice count A -> B ...': every item the run removed, by reason, so a count that falls is always explained (F29). 'other' must be 0: anything else means an item left for a reason this line does not know, and it is said loudly."""
    st = (voice or {}).get("merge_stats") or {}
    if not st:
        return ""
    after = len((voice or {}).get("items", []))
    other = st["start"] + st["fresh"] - st["collapsed"] - st["cut"] - after
    return (f"{slug}: voice count {st['start']} -> {after}: +{st['fresh']} new, -{st['collapsed']} stored duplicate(s) collapsed (the same thread under another address spelling; the earliest first-seen and the larger engagement kept), "
            f"-{st['cut']} cut over the {KEEP}-item cap (lowest engagement first), -{other} unexplained" + ("" if other == 0 else " (THIS SHOULD BE 0: something else removed items)"))


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]{4,}", str(text).lower())}


def evidence_for(voice, text, limit=2):
    """The kept voice items that share the most words with `text` (an idea, a topic): [] when nothing really overlaps (two shared words at least)."""
    want = _words(text)
    scored = []
    for it in (voice or {}).get("items", []):
        common = want & _words(f"{it.get('title', '')} {it.get('summary', '')}")
        if len(common) >= 2:
            scored.append((len(common), it.get("weight", 0), it))
    return [it for _, _, it in sorted(scored, key=lambda t: (-t[0], -t[1]))[:limit]]


def prompt_lines(voice, limit=5):
    """The most engaged things people said, as short lines for a scoring or brief prompt. '' when nothing is kept."""
    top = sorted((voice or {}).get("items", []), key=lambda i: -i.get("weight", 0))[:limit]
    return "\n".join(f"- ({i['source']}, {i['weight']} engagement) {i['title']}" + (f": {i['summary'][:160]}" if i.get("summary") else "") for i in top if i.get("title"))


GENERIC_LABELS = {"core", "merch", "kids", "bottoms", "bottom", "tops", "top", "apparel", "clothing", "clothes", "wear", "other", "accessories", "gift", "gifts", "sale", "new", "bundle", "bundles", "all", "default", "uncategorised", "uncategorized"}


def _brand_vocab(latest):
    """The words the brand's OWN data uses: product titles, families and types. Nothing is hardcoded to a brand."""
    words = set()
    cats = {}
    for p in (latest.get("products") or {}).values():
        if isinstance(p, dict) and not p.get("excluded"):
            for field in ("title", "family", "type", "name"):
                words.update(w for w in re.findall(r"[a-z]{4,}", str(p.get(field) or "").lower()))
            if p.get("category"):
                cats.setdefault(str(p["category"]).lower(), []).append(str(p.get("family") or p.get("title") or ""))
    return words, cats


def usable_term(term):
    """FOLLOW-UP 54 (Voice #101 searched for '...' as a term): a search term needs at least two letters or digits in a row; punctuation-only or one-character terms are rejected."""
    return bool(re.search(r"[^\W_]{2,}", str(term or "")))


def corrected_terms(label, family_names, judge=None):
    """What to search for INSTEAD of a generic category label: the model proposes shopper-search terms from the brand's own product names (best measured provider, Claude last); with no usable answer the product family names themselves are used. Returns (terms, how)."""
    names = [n for n in dict.fromkeys(str(n).strip() for n in family_names) if n][:6]
    if judge is not None and names:
        try:
            got = judge().json_task("You turn a shop's generic category label into 2 or 3 specific phrases a real shopper would type into a search box, using ONLY the shop's own product names given. Never return the label itself. Answer JSON only: {\"terms\": [\"...\"]}",
                                    f"Label: {label}\nProduct names: {'; '.join(names)}", 200)
            terms = [str(t).strip() for t in (got or {}).get("terms", []) if usable_term(t) and str(t).strip().lower() != str(label).lower()][:3]
            if terms:
                return terms, "the model, from the brand's own product names"
        except Exception:                                                                    # noqa: BLE001 - the fallback below stands
            pass
    return [n for n in names if usable_term(n)][:3], "the brand's own product family names (no usable model answer)"


def monitor(voice, latest, judge=None):
    """The quality monitor (follow-up 30 4.3), brand-agnostic: expected = what the brand's own data is about; got = what the stored voice holds. A stored item collected under a RETIRED generic label (a shop category like 'bottoms', which finds unrelated things such as a film) is dropped, a suggested topic that is only such a label word is dropped, and corrected terms are derived from the brand's own products and kept for the next search. Returns (voice, lines). Never silent: a clean bank says so."""
    vocab, cats = _brand_vocab(latest or {})
    generic = {c for c in cats if c in GENERIC_LABELS}
    items = list((voice or {}).get("items", []))
    drop, kept_items = {}, []
    for it in items:
        label = str(it.get("topic") or "").lower()
        if label in GENERIC_LABELS:
            drop[label] = drop.get(label, 0) + 1
        else:
            kept_items.append(it)
    voice = dict(voice or {})
    voice["items"] = kept_items
    corrected = {}
    for label in sorted(set(drop) | generic):
        terms, how = corrected_terms(label, cats.get(label) or [], judge)
        if terms:
            corrected[label] = (terms, how)
    lines = []
    if drop:
        lines.append("voice quality monitor: got " + ", ".join(f"{n} stored item(s) found under the generic label '{k}'" for k, n in sorted(drop.items())) + f", expected items about the brand's own products; dropped {sum(drop.values())} (a category label finds unrelated things)")
    else:
        lines.append("voice quality monitor: expected items found through specific topics; got 0 items under a generic category label: nothing to drop")
    for label, (terms, how) in sorted(corrected.items()):
        lines.append(f"voice quality monitor: corrected search term(s) for '{label}': {', '.join(terms)} (from {how}); used from the next search, re-checked then")
    lines = list(dict.fromkeys(lines))                                                                # FOLLOW-UP 54: the same correction line is printed once (Voice #101 printed 'kids' twice)
    fresh = list(dict.fromkeys(t for terms, _h in corrected.values() for t in terms if usable_term(t)))[:6]
    previous = [str(t) for t in ((voice or {}).get("corrected_terms") or [])]
    voice["corrected_terms"] = fresh or previous[:6]                                                  # FOLLOW-UP 31 RF6: terms already corrected stay in use when this run found nothing new to correct (they were wiped before)
    lines.append("voice quality monitor: corrected search terms in use: " + (", ".join(voice["corrected_terms"]) + (" (new this run)" if fresh else " (kept from an earlier run)") if voice["corrected_terms"] else "none (the brand's own category names are already specific)"))
    bad_words = {w for g in (generic | {g for g in GENERIC_LABELS}) for w in [g] if w not in vocab}
    keep_topics, off = [], []
    for t in (voice.get("seed_topics") or []):
        words = set(re.findall(r"[a-z]{3,}", str(t).lower()))
        (off if words & bad_words and not (words & vocab) else keep_topics).append(t)
    if off:
        lines.append(f"voice quality monitor: {len(off)} suggested topic(s) dropped as off-topic (they hinge on a generic label word the brand's own products never use): " + "; ".join(str(o)[:60] for o in off))
    voice["seed_topics"] = keep_topics
    generic_left = sum(1 for it in voice.get("items", []) if str(it.get("topic") or "").lower() in GENERIC_LABELS) + sum(1 for t in keep_topics if set(re.findall(r"[a-z]{3,}", str(t).lower())) & bad_words and not set(re.findall(r"[a-z]{3,}", str(t).lower())) & vocab)
    lines.append(f"voice quality monitor: final check: {generic_left} stored item(s) or suggested topic(s) still hinge on a generic category label (expected 0)" + ("" if not generic_left else ": NEEDS ATTENTION"))
    return voice, lines


def topics_for(brand, store, extra=(), limit=5, seeds=()):
    """Topics to ask about for a brand, from its own catalogue (its biggest product categories) and its name: nothing is hardcoded to a brand."""
    latest = store.load_latest(brand.slug) or {}
    cats = {}
    for p in (latest.get("products") or {}).values():
        if isinstance(p, dict) and not p.get("excluded") and p.get("category"):
            cats[p["category"]] = cats.get(p["category"], 0) + 1
    labels = [c for c, _ in sorted(cats.items(), key=lambda kv: -kv[1]) if c and len(c) >= 4 and c.lower() not in GENERIC_LABELS]
    room = max(1, int(limit) - len(extra) - 1)
    # what people search for beats the shop's own category labels ('core', 'merch', 'kids' say nothing to an audience): the brand's seed keywords first, then real category names
    corrected = list((store.read_extra(brand.slug, "voice") or {}).get("corrected_terms") or []) if hasattr(store, "read_extra") else []          # the quality monitor's replacement terms for retired generic labels
    out = list(dict.fromkeys([*(str(s).strip() for s in seeds if str(s).strip()), *corrected, *labels]))[:room]
    return list(dict.fromkeys([*extra, *out, brand.name]))


def seed_topics(voice, limit=5):
    """Topics worth asking about next, taken from what people were already discussing: the most engaged cluster headlines (a suggestion for the owner; nothing is added to research.yaml by itself)."""
    best = {}
    for it in (voice or {}).get("items", []):
        head = it.get("cluster") or it.get("title") or ""
        if head and it.get("weight", 0) > best.get(head, 0):
            best[head] = it["weight"]
    return [h for h, _ in sorted(best.items(), key=lambda kv: -kv[1])[:limit]]


def by_entity(voice):
    """{entity: [number of items, total engagement]} for the competitors-mode items, so brands can be compared by how much people talk about each."""
    out = {}
    for it in (voice or {}).get("items", []):
        if it.get("entity"):
            n = out.setdefault(it["entity"], [0, 0])
            n[0] += 1
            n[1] += it.get("weight", 0)
    return out


def comment_items(bank_items, limit_per_video=8):
    """What viewers wrote under the videos the platform has already read (the top comments yt-dlp returned for each saved or collected video): the audience's own words, with the likes each comment got, from the very
    platforms the brand is about (TikTok, Instagram, YouTube...). Needs no key and no extra reading: the comments are already in the Idea Bank items' video facts. Returns voice items."""
    out = []
    for item in (bank_items or {}).values():
        meta = item.get("video_meta") or {}
        for c in (meta.get("top_comments") or [])[:limit_per_video]:
            text = " ".join(str(c.get("text") or "").split())
            if len(text) < 8:
                continue
            likes = int(c.get("likes") or 0)
            tag = hashlib.md5(text.encode("utf-8")).hexdigest()[:8]                       # one address per comment, so two comments under one video are two items
            out.append(_item(f"{item.get('platform', 'video')} comment", text, f"{item.get('url', '')}#c-{tag}", item.get("title", ""), {"likes": likes}, meta.get("posted", ""),
                             str(item.get("title") or "")[:80], item.get("topic") or "", "comments"))
    return out


def _row_item(row, source, topic, mode="apify"):
    """A collected-style row (a TikTok or Instagram post, a Reddit post) as a voice item: the caption or title and the engagement it got."""
    text = " ".join(str(row.get("text") or row.get("title") or "").split())
    if len(text) < 8:
        return None
    eng = {k: row[k] for k in ("likes", "comments", "shares", "views") if isinstance(row.get(k), (int, float)) and not isinstance(row.get(k), bool)}
    return _item(source, row.get("title") or text[:120], row.get("url", ""), text, eng, row.get("posted_at", ""), row.get("details", ""), topic, mode)


def fair_share(per_run, spent, brands_left):
    """FOLLOW-UP 51: how many items the brand being read may use out of what is left of the run: an equal share of the remainder among the brands still to come (at least 1), so the last brand is never left with nothing."""
    return max(1, (per_run - spent) // max(1, brands_left))


class ApifyVoice:
    """An extra lane: Apify's ready-made TikTok and Instagram scrapers, asked about a topic (research mode) or about each competitor (competitors mode; the brand itself is not asked there, and the run's allowance is split between the competitors only). It is ON by default in voice (--no-apify or the workflow's
    apify box switches it off) and needs APIFY_TOKEN. It reads only within its OWN monthly allowance (voice_apify_items, default 60), 40 items in a whole workflow run, and never beyond the monthly Apify allowance the Collect step
    uses (collectors.apify.monthly_items): both counters are charged for what was read. Each Apify call carries a cost ceiling that Apify enforces by stopping the call: 0.50 dollars for TikTok (its actor refuses anything lower;
    measured live) and 0.25 for Instagram (which returned 27 usable items for it). In one call TikTok asks for half of what is left to read and Instagram for the rest, so a call whose ceiling stops it early returns what the
    money bought. `apify` is the platform's Apify provider; `ledger` is research.Ledger; `shared_cap` is the monthly items Collect may use. Each source is asked about one
    topic (one search query / one hashtag) per call, never one big call for several. A big ask runs asynchronously inside the Apify client (started, then polled); a run that has
    not finished is never started twice, so the retry below only fires for a run that is over (timed-out), never for one that may still be going."""
    ACTORS = {"tiktok": "clockworks/tiktok-scraper", "instagram": "apify/instagram-hashtag-scraper", "reddit": "trudax/reddit-scraper-lite"}
    CEILINGS = {"tiktok": 0.50, "instagram": 0.25, "reddit": 0.25}                      # the least each actor accepts per call
    HARD_CEILING = 1.00                                                   # whatever an override says, a call can never be allowed more than this

    def __init__(self, apify, ledger, *, per_run=40, monthly=60, shared_cap=100, max_cost_usd=None, normalize=None, budget_fn=None, run_usd_cap=3.0, day="", keys=4, daily=None, reddit_tokens=()):
        self.apify, self.ledger = apify, ledger
        self.reddit_tokens = [t for t in dict.fromkeys(str(x) for x in reddit_tokens) if t]                  # the stored Reddit session's own cookie values the actor asks for (sessionToken), tried in order; never printed
        self.day, self.keys, self.daily = day, keys, daily                                      # with a day, the lane also keeps to its daily share of the month (apify_budget): no feature uses its month in two or three days
        self.per_run, self.monthly, self.shared_cap = (max(1, min(300, int(per_run))), max(1, min(2000, int(monthly))), max(0, min(10000, int(shared_cap))))          # clamped here too, not only by the caller
        self.budget_fn = budget_fn                                           # () -> dollars Apify says are left across all keys, or None when unknown
        self.max_cost = None if max_cost_usd is None else max(0.0, float(max_cost_usd))
        self.run_usd_cap = max(0.25, min(10.0, float(run_usd_cap)))               # the most one workflow run may COMMIT (the sum of the ceilings of its calls): items are capped, but many small calls would otherwise add up in money
        self.committed_usd = 0.0
        self.reddit_fallback_tried = False                                  # the no-login actor is asked at most once per run: it failed live twice in Voice #49
        self.archive_http = None                                              # tests pass a fake; None = the real HTTPS call
        self.reddit_token_expired = False                                    # the stored Reddit session was refused in this run: the no-login actor is used for the rest of it
        self.reddit_free_read = False
        self.reddit_used = 0                                                 # posts the Reddit backups read in this run (capped at a share of the run's allowance)
        self.brand_words = ()                                               # extra whole words that make a Reddit post on-topic (the brand's own names)
        self.reddit_failures = 0                                             # Reddit calls that failed in a row in this run: at REDDIT_BREAKER the actor is left alone
        self.asks_made = 0
        self.attempted = 0                                                   # calls actually made to Apify (an ask that every source refused makes none)
        self.normalize = normalize
        self.spent_this_run = 0
        self.brand_cap = None                                                # FOLLOW-UP 51 (Voice #97: DeFi and DudeRobe used 157 of 160 items, Swoveralls, last, got none): the brand being read may use only its fair share of what is left of the run; what it leaves unused rolls on to the next brand

    def _hide(self, text):
        """The text with any Reddit session token it echoes replaced, so a failure line can never carry one."""
        for token in self.reddit_tokens:
            text = text.replace(token, "[session token]")
        return text

    def ceiling(self, source):
        """The cost ceiling for a call: the actor's own minimum, or an override clamped between that minimum and the hard ceiling (an override cannot go below what the actor accepts, nor above 1 dollar)."""
        low = self.CEILINGS[source]
        if self.max_cost is None:
            return low
        return min(self.HARD_CEILING, max(low, float(self.max_cost)))

    def day_room(self):
        from . import apify_budget as AB
        cap = self.daily if self.daily is not None else AB.plan(self.keys)["voice"]["per_day"]
        if not self.day or cap == 0:                                         # no day known, or the owner set the daily share to 0 (= no daily limit)
            return 10 ** 9
        return max(0, cap - AB.day_used(self.ledger, "voice_apify_items", self.day))

    def _cap(self):
        """FOLLOW-UP 64 item 5: the month's shared item cap, LIVE when the keys can be read (else the configured shared_cap): Voice is never held to a smaller configured number while a live key has credit."""
        from . import apify_gateway as _gw
        try:
            return _gw.effective_cap(self.shared_cap, self.ledger.usage, self.ledger.month, self.day or f"{self.ledger.month}-01")[0]
        except Exception:                                                                  # noqa: BLE001 - an unreadable live cap falls back to the configured one
            return self.shared_cap

    def shared_room(self):
        """Items left under the month's shared Apify counter (all Apify use, Collect and Voice together)."""
        from . import apify_gateway as _gw                                                # FOLLOW-UP 54: Voice's own reserve, then the surplus; Collect cannot take it
        _gw.set_feature("voice")
        hard = max(0, int(self._cap() - self.ledger.month_used("apify_items")))
        d = _gw.preflight("voice", hard, self.ledger.usage, self.ledger.month, self.day or f"{self.ledger.month}-01", None, self.shared_cap, record=False)          # FOLLOW-UP 74 item 9: a room question is not a read: no step
        return min(hard, d.allowed)

    def room(self):
        return max(0, min(self.day_room(), self.per_run - self.spent_this_run, (self.brand_cap - self.spent_this_run) if self.brand_cap is not None else self.per_run, self.monthly - self.ledger.month_used("voice_apify_items"), self._cap() - self.ledger.month_used("apify_items")))

    def _no_login_reddit(self, topic, n, exc, notes):
        """When the Reddit actor call failed, say why in plain words and try the routes that need no login: (1) the no-login actor once per run after ANY failure of the logged-in actor (a refused or expired token, 'Invalid input', a failed run, an outage; apify.reddit_fallback_actor); (2) the public Reddit archive (reddit_archive.py: no login, no proxy, no Apify money). None when nothing answered (the other brands and sources carry on).
        Follow-up 13 item 4: Voice #49's fallback failed with 'Invalid input' and Acceptance #30's with 'run-failed': both Trudax actors default to Apify's residential proxy (on hold), so the archive is asked next instead of the same actor again."""
        self.reddit_free_read = False
        expired = token_refused(exc) and (bool(self.reddit_tokens) or "sessiontoken" in str(exc).lower())
        actor = reddit_fallback_actor() if (self.reddit_tokens or reddit_fallback_actor() != self.ACTORS["reddit"]) else ""                                       # F15 item 11: asked once per run after ANY failure of the logged-in actor (a refused token, "Invalid input", a run that failed, an outage), not only an expired token
        if expired:
            self.reddit_token_expired = True
            notes.append(f"reddit: the stored Reddit session token was refused ({self._hide(scrub(str(exc), 120))}); it has probably expired: refresh REDDIT_SESSION_B64 in the Sessions workflow. Every other source and brand is still tried"
                         + (f"; asking the no-login actor {actor} once instead" if actor else "; no no-login actor is configured"))
        else:
            notes.append(f"reddit: the Reddit actor failed ({self._hide(scrub(str(exc), 160))}); the public Reddit archive is asked instead")
        if actor and self.committed_usd + self.ceiling("reddit") <= self.run_usd_cap and not self.reddit_fallback_tried:
            self.reddit_fallback_tried = True
            from .apify import REDDIT_NO_LOGIN_BACKUPS
            for alt in [actor] + [a for a in REDDIT_NO_LOGIN_BACKUPS if a != actor]:       # F26: the configured no-login actor, then its backups, each under the same call ceiling
                try:
                    raw = self.apify.run(alt, {"searches": [topic], "searchPosts": True, "searchComments": False, "skipComments": True, "maxItems": n, "maxPostCount": n, "sort": "top"}, max_items=n, max_cost_usd=self.ceiling("reddit"))
                    notes.append(f"reddit: the no-login actor {alt} returned {len(raw)} post(s) for {topic!r}")
                    if raw:
                        return raw
                except Exception as exc2:                                         # noqa: BLE001
                    notes.append(f"reddit: the no-login actor {alt} failed too: {exc2.__class__.__name__}: {self._hide(scrub(str(exc2), 300))}")
            notes.append("reddit: asking the public Reddit archive")
        rows, said = reddit_archive.search(topic, n, http=self.archive_http)
        notes.append(f"reddit: {said}")
        self.reddit_free_read = bool(rows)                                           # FOLLOW-UP 49 item 2: these rows came from the free public archive: nothing is charged for them
        return rows or None

    def _relevant_reddit(self, rows, topic, notes):
        """Only the posts that are about the topic; the rest is dropped and counted (communities named), never kept as a 'backup item'."""
        rows = [r for r in (rows or []) if isinstance(r, dict)]
        kept = [r for r in rows if on_topic(r, topic, self.brand_words)]
        dropped = [r for r in rows if r not in kept]
        if dropped:
            names = []
            for r in dropped:
                c = str(r.get("communityName") or r.get("parsedCommunityName") or r.get("subreddit") or "").strip()
                if c and c not in names:
                    names.append(c)
            notes.append(f"reddit: {len(dropped)} of {len(rows)} post(s) for {topic!r} were off-topic and dropped" + (f" ({', '.join(names[:4])}{', ...' if len(names) > 4 else ''})" if names else ""))
        return kept

    def _archive_instead(self, topic, notes, items):
        """F15 item 4: the free public archive for a Reddit ask the ACTOR could not make (no allowance, the run's money cap, the best key's balance, or an open breaker). It costs no Apify money, so none of those stop it; only the
        Reddit share (per ask and per run) does. Returns how many posts were added."""
        room = min(REDDIT_PER_ASK, max(0, max(REDDIT_PER_ASK, self.per_run // REDDIT_RUN_SHARE) - self.reddit_used))
        if room < 1:
            notes.append(f"reddit: the public archive was not asked for {topic!r} (this run already read its share of Reddit posts)")
            return 0
        rows, said = reddit_archive.search(topic, room, http=self.archive_http)
        notes.append(f"reddit: {said}")
        raw = self._relevant_reddit(rows, topic, notes)[:room]
        if raw:                                                                            # FOLLOW-UP 49 item 2: the free archive costs no Apify money, so it is charged to NEITHER the Reddit share NOR the shared counter (it used to eat Collect's and Voice's cap)
            self.reddit_used += len(raw)
            self.spent_this_run += len(raw)                                                # F16 item 4: archive posts count against the run's allowance, as the old breaker branch did
            items += self._reddit_items(raw, topic)
        return len(raw)

    def _reddit_items(self, raw, topic):
        return [_item("reddit", r.get("title"), r.get("url") or r.get("link") or "", r.get("body") or r.get("text") or "", {"score": r.get("upVotes") or r.get("score") or 0, "num_comments": r.get("numberOfComments") or r.get("numComments") or 0}, "", "", topic, "research", "")
                for r in raw if isinstance(r, dict) and (r.get("title") or r.get("body"))]

    reddit_trigger = "EMPTY_UNREADABLE"
    gateway_from_reserve = 0                                             # FOLLOW-UP 72 item 9: what the gateway's decision for the current ask took from Voice's own reserve (the rest is a borrow)
    gateway_allowed = 0
    cookie_first = None                                                  # FOLLOW-UP 70 item 1: a callable platform -> "" (the cookie route answered, do not ask Apify) or a classified trouble; None = no cookie reader this run (Apify as before)

    def run(self, topic, share=None, entity="", reddit_backup=False):
        """(items, notes). `share` limits the items this one ask may read (competitors mode splits the run's allowance between the competitors; the brand itself is not asked). Raises nothing: a refusal or a missing allowance is a note."""
        items, notes = [], []
        self.asks_made += 1
        tag = re.sub(r"[^a-z0-9]", "", topic.lower())
        budget = self.room() if share is None else min(self.room(), int(share))
        read_here = 0
        from . import apify_budget as AB
        for source in ("tiktok", "instagram") + (("reddit",) if reddit_backup else ()):          # Reddit only as the BACKUP: when the public Reddit search failed in this ask
            n = min(self.room(), budget - read_here)
            from . import route_ladder as RL                                                  # FOLLOW-UP 57: say WHY Apify is asked, per source: Reddit = the free search failed (or the owner's compare mode); TikTok and Instagram have no free reader in this engine
            RL.start_read()
            RL.set_trigger(self.reddit_trigger if source == "reddit" else "NO_FREE_ROUTE", persist=True)
            if source in ("tiktok", "instagram") and self.cookie_first is not None:                  # FOLLOW-UP 70 item 1: the stored-session route is asked FIRST; Apify only on its classified trouble
                trig = self.cookie_first(source, entity)
                if not trig:
                    notes.append(f"apify {source} for {topic!r}: NOT asked: the stored-session route read it first and answered with posts; Apify is only the backup on a classified trouble (login wall, challenge, layout failure, empty or blocked read, no usable session)")
                    continue
                if trig not in ("NO_FREE_ROUTE", "NO_SESSION"):                                   # FOLLOW-UP 74 item 6: a peer never asked (NO_SESSION) or a session route the owner switched off (NO_FREE_ROUTE) made NO cookie ask: nothing is recorded as tried
                    RL.note_route("cookie")                                                       # FOLLOW-UP 73 item 6: the cookie ask WAS made (cookie_first just answered); the ladder records it so the Apify read that follows carries it and passes the cheaper-first check
                RL.set_trigger(trig, persist=True, needs="cookie" if trig not in ("NO_FREE_ROUTE", "NO_SESSION") else None)          # FOLLOW-UP 73 item 6: a trouble the cookie route ended in needs a recorded cookie ask
                notes.append(f"apify {source} for {topic!r}: asked because the stored-session route ended in {trig}")
            if source == "reddit" and reddit_held():
                notes.append(f"apify reddit for {topic!r}: not asked (Reddit through Apify is on hold by the owner's decision: its residential proxy costs about 8 dollars a GB)")
                read_here += self._archive_instead(topic, notes, items)                        # F16 item 4: the hold is about APIFY money; the free archive costs none, so it is still asked
                continue
            if source == "reddit":
                n = min(AB.room("reddit_backup", self.ledger, self.day or "0", self.keys), REDDIT_PER_ASK, self.per_run - self.spent_this_run, max(0, max(REDDIT_PER_ASK, self.per_run // REDDIT_RUN_SHARE) - self.reddit_used), self.shared_room())          # FOLLOW-UP 48 item 12: a Reddit ask is never larger than what is left of the month's shared counter (Research tools #91/#92 asked 10 with 7 and 1 left)
            if source == "tiktok":
                n = n // 2 if budget >= 2 else 0
            if n < 1:
                notes.append(f"apify {source} for {topic!r}: no allowance left (this ask {budget}, this run {self.spent_this_run}/{self.per_run}, voice this month {self.ledger.month_used('voice_apify_items'):g}/{self.monthly}, "
                             f"Apify this month {self.ledger.month_used('apify_items'):g}/{self.shared_cap})")
                if source == "reddit":
                    read_here += self._archive_instead(topic, notes, items)
                continue
            if source == "instagram" and not tag:                                   # decided before any money is looked at: nothing to ask, nothing to read
                notes.append(f"apify instagram for {topic!r}: not asked (the topic has no letters or digits to make a hashtag from)")
                continue
            if self.committed_usd + self.ceiling(source) > self.run_usd_cap:
                notes.append(f"apify {source} for {topic!r}: not asked (this run has already committed ${self.committed_usd:.2f} of its ${self.run_usd_cap:.2f} spending cap; a call's ceiling is what it can cost at most)")
                if source == "reddit":
                    read_here += self._archive_instead(topic, notes, items)
                continue
            left = self.budget_fn() if self.budget_fn is not None else None          # the best single key's money: a call runs on ONE key
            if left is not None and left < self.ceiling(source):
                notes.append(f"apify {source} for {topic!r}: not asked (Apify reports ${left:.2f} left on the best key this cycle, less than this call's ${self.ceiling(source):g} ceiling)")
                if source == "reddit":
                    read_here += self._archive_instead(topic, notes, items)
                continue

            def payload_for(count, alt=False, token=""):
                if source == "reddit":
                    extra = {"sessionToken": token} if token else {}                  # the actor wants a logged-in Reddit session for searches (Voice #47: "searches require a sessionToken" in both forms)
                    if alt:                                                          # the same search as a search address, the form the actor's own page uses
                        return {"startUrls": [{"url": f"https://www.reddit.com/search/?q={quote(topic)}&sort=top"}], "maxItems": count, "maxPostCount": count, "skipComments": True, **extra}
                    return {"searches": [topic], "searchPosts": True, "searchComments": False, "maxItems": count, "sort": "top", **extra}
                return {"searchQueries": [topic], "resultsPerPage": count} if source == "tiktok" else {"hashtags": [tag], "resultsType": "posts", "resultsLimit": count}
            if source == "reddit" and self.reddit_failures >= REDDIT_BREAKER:
                notes.append(f"apify reddit for {topic!r}: not asked (the Reddit actor already failed {self.reddit_failures} times in this run, so it is left alone for the rest of it); the public Reddit archive is still asked")
                read_here += self._archive_instead(topic, notes, items)                       # F14 item 5, F15 item 4
                continue
            self.attempted += 1
            calls = 1
            refused = False
            self.committed_usd += self.ceiling(source)
            try:
                try:
                    raw = self.apify.run(self.ACTORS[source], payload_for(n, token=(self.reddit_tokens[0] if self.reddit_tokens else "")), max_items=n, max_cost_usd=self.ceiling(source))
                except Exception as exc:                                          # noqa: BLE001 - one retry: an actor run that timed out on Apify's side (a smaller ask finishes sooner), or a Reddit refusal of the input (HTTP 400: the other form of the same search)
                    if source == "reddit" and ("HTTP 400" in str(exc) or "sessionToken" in str(exc) or "Invalid input" in str(exc)) and self.committed_usd + self.ceiling(source) <= self.run_usd_cap:
                        notes.append(f"apify reddit for {topic!r}: the search form was refused ({self._hide(scrub(str(exc), 160))}); asking once more as a search address")
                        refused = True                                            # a call Apify refused at the door cost nothing: only the second call's ceiling stays committed
                        raw = self.apify.run(self.ACTORS[source], payload_for(n, alt=True, token=(self.reddit_tokens[1] if len(self.reddit_tokens) > 1 else self.reddit_tokens[0] if self.reddit_tokens else "")), max_items=n, max_cost_usd=self.ceiling(source))
                    else:
                        if "timed-out" not in str(exc).lower() or isinstance(exc, ApifyRunUnfinished) or n < 2:
                            raise                                                   # an unfinished run may still be going server-side: starting it again would run, and charge, twice
                        n = n // 2
                        if self.committed_usd + self.ceiling(source) > self.run_usd_cap:
                            notes.append(f"apify {source} for {topic!r}: the actor run timed out and a second try would pass this run's ${self.run_usd_cap:.2f} spending cap, so it was not made")
                            raise
                        self.committed_usd += self.ceiling(source)
                        calls += 1
                        notes.append(f"apify {source} for {topic!r}: the actor run timed out on Apify's side; asking once more for {n}")
                        raw = self.apify.run(self.ACTORS[source], payload_for(n), max_items=n, max_cost_usd=self.ceiling(source))
            except Exception as exc:                                              # noqa: BLE001 - a provider's refusal, quota or outage is reported, never raised
                raw = self._no_login_reddit(topic, n, exc, notes) if source == "reddit" else None
                if raw is not None:
                    raw = self._relevant_reddit(raw, topic, notes)
                    self.reddit_failures = 0
                    if not self.reddit_free_read:                                  # a no-login ACTOR read is paid and counted; the free archive's rows are not
                        AB.charge("reddit_backup", self.ledger, self.day or "0", len(raw))
                    self.reddit_used += len(raw)
                    self.spent_this_run += len(raw)
                    read_here += len(raw)
                    items += self._reddit_items(raw, topic)
                    continue
                self.committed_usd -= calls * self.ceiling(source)                # a call that returned nothing is not money spent: its ceiling is given back, so a failing actor cannot eat the whole run's cap and block the asks after it
                if source == "reddit":
                    self.reddit_failures += 1
                notes.append(f"apify {source} for {topic!r}: {exc.__class__.__name__}: {self._hide(scrub(str(exc), 520))}" + (" (nothing was charged: the call returned no items)" if source == "reddit" else ""))
                if source == "reddit":                                                      # a failed ask still says what was attempted and spent, like the TikTok and Instagram lines
                    notes.append(f"apify reddit quality for {topic!r}: asked for {n}, 0 read, 0 usable, $0.00 spent (ceiling ${self.ceiling(source):g} a call, {'2 calls made' if refused else '1 call made'}, none charged); 0 post(s)")
                continue
            if source == "reddit":
                self.reddit_failures = 0
            if source == "reddit":
                AB.charge("reddit_backup", self.ledger, self.day or "0", len(raw))
            else:
                self.ledger.charge("apify_items", len(raw))
                self.ledger.charge("voice_apify_items", len(raw))
                if self.day:
                    AB.charge_day(self.ledger, "voice_apify_items", self.day, len(raw))
            self.spent_this_run += len(raw)
            read_here += len(raw)
            if source == "reddit":
                rows, bad = [{"title": r.get("title") or "", "text": r.get("body") or r.get("text") or "", "url": r.get("url") or r.get("link") or "", "likes": r.get("upVotes") or r.get("score"),
                              "comments": r.get("numberOfComments") or r.get("numComments"), "posted_at": r.get("createdAt") or ""} for r in self._relevant_reddit(raw, topic, notes)], 0      # F15 item 3: the actor's own answer is filtered too (DeFi's came back with Burger King and AITA posts)
            else:
                rows, bad = self.normalize(source, raw) if self.normalize else ([], len(raw))
            got = [i for i in (_row_item(r, f"apify {source}", topic) for r in rows) if i]
            for it in got:
                if entity:
                    it["entity"], it["mode"] = entity, "competitors"
            items += got
            notes.append(f"apify {source} for {topic!r}: asked for {n}, {len(raw)} item(s) read within a {self.ceiling(source):g} dollar ceiling, {len(got)} usable" + (f", {bad} unreadable" if bad else ""))
            if source == "reddit":
                notes.append(f"apify reddit quality for {topic!r}: asked for {n}, {len(raw)} read, {len(got)} usable, at most ${calls * self.ceiling(source):.2f} spent (ceiling ${self.ceiling(source):g} a call, {calls} call(s) charged" + (", after the first form was refused" if refused else "") + f"); {reddit_quality(raw)}")
        return items, notes


REDDIT_TOKEN_COOKIES = ("reddit_session", "token_v2")        # the cookies of a logged-in Reddit session the Apify actor can take as its sessionToken, in the order they are tried


def reddit_session_tokens(environ):
    """The sessionToken candidates held in the stored Reddit session (the REDDIT_SESSION_B64 secret the Sessions check already accepts): the values of its reddit_session and token_v2 cookies, [] when it is not set or holds neither.
    Only the values are returned (never printed: every failure line is scrubbed); nothing new has to be pasted."""
    raw = (environ.get("REDDIT_SESSION_B64") or "").strip()
    if not raw:
        return []
    try:
        from .sessions import decode_session
        cookies = decode_session(raw).get("cookies") or []
    except Exception:                                                                                  # noqa: BLE001 - an unreadable session is simply "no token": the Sessions check names the problem
        return []
    out = []
    for name in REDDIT_TOKEN_COOKIES:
        for c in cookies:
            if c.get("name") == name and "reddit.com" in str(c.get("domain", "")) and str(c.get("value", "")).strip():
                out.append(str(c["value"]).strip())
                break
    import time
    now = time.time()
    dead = [t for t in out if (_jwt_exp(t) or now + 1) < now]                                         # F25 2.5: a token whose OWN expiry claim has passed is tried last (offline check; nothing is dropped)
    return [t for t in out if t not in dead] + dead


def _jwt_exp(token):
    """The expiry (epoch seconds) a token states about itself in its own claims, or None when it is not a token with a readable `exp`. Only the claims are read: nothing is sent anywhere and no value is returned or printed."""
    try:
        import base64
        part = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8", "replace"))
        return int(claims["exp"])
    except Exception:                                                                                  # noqa: BLE001 - not a token, or no exp claim: simply unknown
        return None


def reddit_token_report(environ, now_epoch=None):
    """F25 item 2.5: what each stored Reddit cookie says about its own expiry, without any value: ['token_v2 expired 2026-12-10 09:12 UTC (its own claim)', 'reddit_session: no expiry claim readable']."""
    import time
    from datetime import datetime, timezone
    raw = (environ.get("REDDIT_SESSION_B64") or "").strip()
    if not raw:
        return []
    try:
        from .sessions import decode_session
        cookies = decode_session(raw).get("cookies") or []
    except Exception:                                                                                  # noqa: BLE001
        return []
    now_epoch = time.time() if now_epoch is None else now_epoch
    out = []
    for name in REDDIT_TOKEN_COOKIES:
        for c in cookies:
            if c.get("name") == name and "reddit.com" in str(c.get("domain", "")) and str(c.get("value", "")).strip():
                exp = _jwt_exp(c["value"])
                when = datetime.fromtimestamp(exp, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if exp else ""
                out.append(f"{name}: " + (f"{'expired' if exp < now_epoch else 'valid until'} {when} (its own claim)" if exp else "no expiry claim readable"))
                break
    return out


REDDIT_REFRESH_URL = "https://www.reddit.com/"


def reddit_refreshed_token(environ, http=None):
    """F25 item 2.5: a fresh token_v2 asked of Reddit with the STORED session (the same thing a browser does when it opens reddit.com with its cookies; Reddit answers with a new token_v2 cookie). Returns (token, reason): the token, "" when none could be had and why.
    Nothing is stored (the secret is never rewritten: the new token lives for this run only) and nothing is printed. Unproven on a runner until a run shows it; a data-centre address may be refused (HTTP 403), which is then the reason."""
    import urllib.error
    import urllib.request
    raw = (environ.get("REDDIT_SESSION_B64") or "").strip()
    if not raw:
        return "", "no stored Reddit session"
    try:
        from .sessions import decode_session
        cookies = decode_session(raw).get("cookies") or []
    except Exception:                                                                                  # noqa: BLE001
        return "", "the stored Reddit session could not be read"
    jar = "; ".join(f"{c['name']}={c['value']}" for c in cookies if "reddit.com" in str(c.get("domain", "")) and c.get("name") and c.get("value") is not None)
    if "reddit_session=" not in jar:
        return "", "the stored session holds no reddit_session cookie to refresh from"
    request = urllib.request.Request(REDDIT_REFRESH_URL, headers={"Cookie": jar, "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36", "Accept": "text/html"})
    try:
        with (http or urllib.request.urlopen)(request, timeout=20) as response:
            headers = response.headers.get_all("Set-Cookie") if hasattr(response.headers, "get_all") else []
    except urllib.error.HTTPError as exc:
        return "", f"Reddit answered HTTP {exc.code} to the refresh request"
    except Exception as exc:                                                                           # noqa: BLE001
        return "", f"the refresh request failed ({type(exc).__name__})"
    for line in headers or []:
        m = re.match(r"\s*token_v2=([^;]+)", str(line))
        if m and m.group(1).strip():
            return m.group(1).strip(), ""
    return "", "Reddit's answer carried no new token_v2 cookie (the session may be signed out, or Reddit gave a challenge page)"


REDDIT_BREAKER = 2                           # a Reddit actor that fails this many times in a row is not asked again in the same run
REDDIT_PER_ASK = 10                          # Voice #58: one off-topic haul used the whole run's allowance (160/160): a Reddit backup ask reads at most this many posts
REDDIT_RUN_SHARE = 4                         # ... and Reddit backups together use at most 1/REDDIT_RUN_SHARE of the run's allowance, so one brand's haul can never zero the other brands' asks


def topic_words(topic):
    """The words of a topic that a post must mention (whole words, 3+ letters, lower case)."""
    return [w for w in re.findall(r"[a-z0-9]+", str(topic or "").lower()) if len(w) >= 3]


def on_topic(row, topic, extra=()):
    """Whether a Reddit post is about the topic: a brand word (`extra`) appears as a WHOLE word in its title, text or community, or at least half of the topic's words do (rounded up: 1 of 1, 1 of 2, 2 of 3, 2 of 4).
    F15 item 3: one generic word was enough before ("snack" let a Starbucks post through a 'healthy chocolate snack' search); Voice #58 was r/HermanCainAward for an overalls search."""
    text = " ".join(str(row.get(k) or "") for k in ("title", "body", "text", "parsedCommunityName", "handle")).lower()
    words = set(re.findall(r"[a-z0-9]+", text))
    seen = lambda w: w in words or (w.endswith("s") and w[:-1] in words) or (w + "s") in words           # noqa: E731
    if any(seen(w) for w in extra):
        return True
    mine = list(topic_words(topic))
    return bool(mine) and sum(1 for w in mine if seen(w)) >= -(-len(mine) // 2)


def reddit_wanted(status, lane=None):
    """Whether this ask also uses Apify's Reddit actor: on every ask ('always'), only after the public Reddit search failed ('backup'), or never ('off')."""
    lane = lane or reddit_lane()
    return lane == "always" or (lane == "backup" and status.get("reddit") in FAILED)


def reddit_quality(raw):
    """One line on what Apify's Reddit actor returned, so its quality can be judged from a run: how many posts, how many carry a score, a comment count, text and a community, and which communities."""
    rows = [r for r in raw if isinstance(r, dict)]
    have = lambda *keys: sum(1 for r in rows if any(r.get(k) not in (None, "") for k in keys))          # noqa: E731
    communities = []
    for r in rows:
        c = str(r.get("communityName") or r.get("parsedCommunityName") or r.get("subreddit") or "").strip()
        if c and c not in communities:
            communities.append(c)
    return (f"{len(rows)} post(s): {have('upVotes', 'score')} with a score, {have('numberOfComments', 'numComments')} with a comment count, {have('body', 'text')} with text, {have('communityName', 'parsedCommunityName', 'subreddit')} with a community"
            + (f" ({', '.join(communities[:5])}{', ...' if len(communities) > 5 else ''})" if communities else ""))


def reddit_items(rows, limit=300):
    """Reddit posts the platform already collected (Actions > Observatory > reddit, by the official API once approved or by the stored dummy-account session through Agent-Reach), as voice items with their score and comments."""
    out = []
    for r in (rows.values() if isinstance(rows, dict) else rows or []):
        if isinstance(r, dict) and r.get("source") == "reddit" and (r.get("title") or r.get("text")):
            item = _row_item(dict(r, text=" ".join(x for x in (str(r.get("title") or ""), str(r.get("text") or "")) if x)), "reddit", r.get("details", ""), "collected")
            if item:
                item["engagement"] = {"score": r.get("likes") or 0, "num_comments": r.get("comments") or 0}
                item["via"] = r.get("found_via") or next((q for q in (str(r.get("queries") or "").split(" | ")) if q in ("api", "agent_reach")), "")          # collected rows keep the route among their 'queries'
                item["weight"] = _engagement_total(item["engagement"])
                out.append(item)
    return sorted(out, key=lambda i: -i["weight"])[:limit]
