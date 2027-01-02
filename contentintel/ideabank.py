"""The Idea Bank: everything sourced that is worth a person's review, scored and summarised, waiting for a decision.

Every ad, social post or web result a run collects can become a row here with an id (IB-0001, IB-0002, ...). The tool fills in
the columns it owns (what it is, its numbers, a relevance score, a summary, how the brand could use it, any risk) and saves the
item's pictures and videos in the brand's Shared Drive folder, in a folder named like the row (IB-0001 - topic). The sheet row
holds the link to that folder. A person then fills in the Decision column (Use, Maybe or Skip); only rows marked Use go into a brief,
and the brief reads the saved files, so nothing has to be searched for again.

Nothing in the bank is ever deleted by the tool, and a row is never created twice for the same source item.
"""
import time
import hashlib
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .collectors import collected_rows
from . import mediacheck
from . import motion_prompts as MOTION
from . import pace as PACE
from . import videometa as VMETA
from . import voice as VOICE
from .drive import DriveError, DriveMismatch, folder_url, item_folder_name, safe_name
from . import contract
from .safety import is_public_url
from .videofetch import classify_failure, cookie_file, platform_of, video_page
from .export import price_range
from .providers import ProviderError

KINDS = {"meta_ads": "ad", "instagram": "social post", "tiktok": "social post", "facebook": "social post", "reddit": "social post", "observatory": "competitor finding", "web": "web result"}
DECISION_USE = {"use", "yes", "y", "approved", "approve", "✓", "✔", "✅"}
DECISION_MAYBE = {"maybe", "?", "unsure"}
DECISION_SKIP = {"skip", "no", "n", "reject", "rejected", "pass"}
ASSET_TRIES = 3
TEXT_LIMIT = 500
SCORE_FIELDS = ("relevance", "topic", "summary", "how_to_use", "risk")


class IdeaBankError(Exception):
    pass


@dataclass(frozen=True)
class IdeaBankSettings:
    enabled: bool = True
    sources: tuple = ("meta_ads", "instagram", "tiktok", "facebook", "reddit", "observatory")
    max_new_per_run: int = 60
    score_batch: int = 8
    max_scoring_calls: int = 30
    score_suspect_min_batch: int = 5          # FOLLOW-UP 51 owner controls (ON by default): a scored batch of at least this many ...
    score_suspect_below: int = 30             # ... with this share (percent) scoring under this relevance ...
    score_suspect_share: int = 75             # ... gets ONE second opinion from a different provider
    brief_hook_repair_percent: int = 25       # share of one brief's time budget the hook-repair step may use (percent)
    brief_hook_call_seconds: int = 240        # the longest ONE hook-repair model call may run
    brief_writer_percent: int = 60            # FOLLOW-UP 53 (Brief #53: the writer used 1590 s and the revision was given up at 350 s): the FIRST draft may use at most this share of one brief's time budget (percent), so the review and revision always keep time
    max_scoring_seconds: int = 1500         # F18 M7 / F19 N12: a brand's scoring stops after this long (25 min; it was 15): Collect #85 scored 57 to 65 items per brand in 900 s while 60 new items arrived per brand, so the pile (99/115/9) could never shrink; three brands still cannot add up to hours; what is left waits for the next run, most interesting first
    save_assets: bool = True
    save_videos: bool = True
    image_max_mb: int = 15
    video_max_mb: int = 80
    claude_monthly_calls: int = 600                                                       # ANSWERS-13b: owner approved 600 a month (was 300) on 2026-12-22
    min_relevance: int = 50
    fetch_videos: bool = True
    max_per_technique: int = 2
    refresh_links: bool = True
    link_refreshes_per_run: int = 10
    vision: bool = True
    vision_calls_per_run: int = 3
    vision_batch: int = 4
    enrich_calls_per_run: int = 4
    enrich_batch: int = 10
    cover_lookups_per_run: int = 20
    video_fetches_per_run: int = 12
    video_timeout_seconds: int = 150
    skip_own_brand: bool = True
    # planner (request mode)
    plan_max_keywords: int = 6
    plan_max_hashtags: int = 6
    plan_max_queries: int = 8
    plan_max_questions: int = 2
    plan_max_pages: int = 4
    # briefs
    brief_models: tuple = ("claude-sonnet-5-5",)
    brief_max_concepts: int = 8
    brief_max_calls: int = 12
    brief_repair_passes: int = 3                       # F24 2.1: repair passes for rule and claim errors (stops at no error left, a pass that makes it worse, or the call limit)
    brief_auto_revisions: int = 2                      # F24 2.1: automatic revisions when the checks or the reviewer still reject the brief (0 = leave it to a person)
    brief_images_per_item: int = 1
    brief_single_reference_max_concepts: int = 2         # FOLLOW-UP 57 (BR-0025: ONE approved item was the base of 3 of 3 concepts): when only one approved item exists the brief keeps at most this many concepts (owner-tunable; 0 = no cap), because variety cannot be proven from one reference
    brief_budget_minutes: int = 35                     # F27 2.4: the wall-clock budget of ONE brief (every model call in it); Brief #23 took 57 minutes of free-pool calls and was cancelled by the 1-hour job limit the moment it finished. 0 = no budget
    extra: dict = field(default_factory=dict)


_IDEABANK_KEYS = {"enabled", "sources", "max_new_per_run", "score_batch", "max_scoring_calls", "max_scoring_seconds", "save_assets", "save_videos",
                  "brief_budget_minutes", "image_max_mb", "video_max_mb", "claude_monthly_calls", "min_relevance", "skip_own_brand", "fetch_videos", "video_fetches_per_run", "video_timeout_seconds", "max_per_technique", "refresh_links", "link_refreshes_per_run", "vision", "vision_calls_per_run", "vision_batch",
                    "enrich_calls_per_run", "enrich_batch", "cover_lookups_per_run", "score_suspect_min_batch", "score_suspect_below", "score_suspect_share", "brief_hook_repair_percent", "brief_hook_call_seconds", "brief_writer_percent"}
_PLANNER_KEYS = {"max_keywords", "max_hashtags", "max_queries", "max_questions", "max_pages"}
_BRIEF_KEYS = {"models", "max_concepts", "max_calls", "images_per_item", "repair_passes", "auto_revisions"}
_SOURCES = ("meta_ads", "instagram", "tiktok", "facebook", "reddit", "observatory")


def _whole(value, where, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise IdeaBankError(f"{where} must be a whole number of at least {minimum}, got {value!r}")
    return value


def _flag(value, where):
    if not isinstance(value, bool):
        raise IdeaBankError(f"{where} must be true or false, got {value!r}")
    return value


def _only(given, allowed, where):
    if not isinstance(given, dict):
        raise IdeaBankError(f"{where} must be name: value pairs")
    extra = sorted(set(given) - set(allowed))
    if extra:
        raise IdeaBankError(f"{where}: unknown {', '.join(map(repr, extra))} (allowed: {', '.join(sorted(allowed))})")
    return given


def load_settings(path="research.yaml"):
    """The ideabank, planner and brief sections of research.yaml (every one optional)."""
    data = {}
    path = Path(path)
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    bank = _only(data.get("ideabank") or {}, _IDEABANK_KEYS, "research.yaml ideabank")
    planner = _only(data.get("planner") or {}, _PLANNER_KEYS, "research.yaml planner")
    brief = _only(data.get("brief") or {}, _BRIEF_KEYS, "research.yaml brief")
    base = IdeaBankSettings()
    kw = {}
    if "enabled" in bank:
        kw["enabled"] = _flag(bank["enabled"], "ideabank.enabled")
    if "sources" in bank:
        srcs = bank["sources"]
        if not isinstance(srcs, list) or not srcs or any(s not in _SOURCES for s in srcs):
            raise IdeaBankError(f"ideabank.sources must be a list of: {', '.join(_SOURCES)}")
        kw["sources"] = tuple(dict.fromkeys(srcs))
    for key, minimum in (("max_new_per_run", 1), ("score_batch", 1), ("max_scoring_calls", 0), ("max_scoring_seconds", 0), ("video_fetches_per_run", 0), ("video_timeout_seconds", 10), ("max_per_technique", 0), ("link_refreshes_per_run", 0), ("vision_calls_per_run", 0), ("vision_batch", 1),
                           ("enrich_calls_per_run", 0), ("enrich_batch", 1), ("cover_lookups_per_run", 0), ("image_max_mb", 1), ("video_max_mb", 1),
                         ("claude_monthly_calls", 0), ("score_suspect_min_batch", 1), ("score_suspect_below", 1), ("score_suspect_share", 1), ("brief_hook_repair_percent", 1), ("brief_hook_call_seconds", 10), ("brief_writer_percent", 10)):
        if key in bank:
            kw[key] = _whole(bank[key], f"ideabank.{key}", minimum)
    if "min_relevance" in bank:
        kw["min_relevance"] = _whole(bank["min_relevance"], "ideabank.min_relevance", 0)
        if kw["min_relevance"] > 100:
            raise IdeaBankError(f"ideabank.min_relevance must be between 0 and 100, got {bank['min_relevance']!r}")
    for key in ("save_assets", "save_videos", "skip_own_brand", "fetch_videos", "vision", "refresh_links"):
        if key in bank:
            kw[key] = _flag(bank[key], f"ideabank.{key}")
    for key in _PLANNER_KEYS:
        if key in planner:
            kw[f"plan_{key}"] = _whole(planner[key], f"planner.{key}", 1)
    if "models" in brief:
        models = brief["models"]
        if not isinstance(models, list) or not models or any(not isinstance(m, str) or not m.strip() for m in models):
            raise IdeaBankError("brief.models must be a list of model names, for example [claude-sonnet-5-5]")
        kw["brief_models"] = tuple(dict.fromkeys(m.strip() for m in models))
    for key, minimum in (("max_concepts", 1), ("max_calls", 1), ("images_per_item", 0), ("repair_passes", 1), ("auto_revisions", 0)):
        if key in brief:
            kw[f"brief_{key}"] = _whole(brief[key], f"brief.{key}", minimum)
    return IdeaBankSettings(**{**base.__dict__, **kw})


# ---------------------------------------------------------------------------------------------------------------------
# a shared budget for Claude calls (scoring, planning, reviewing, briefs)
# ---------------------------------------------------------------------------------------------------------------------

def _stop_why(budget):
    """ANSWERS-13: the plain line for a Claude stop: which limit hit first (the call allowance or a dollar cap)."""
    why = getattr(budget, "stop_reason", lambda: "")()
    return why or f"the monthly Claude limit ({getattr(budget, 'cap', '?')} calls) is reached"


def _stop_tail(budget):
    """ANSWERS-13: the same line, worded to follow 'the monthly ' (the daily dollar cap is said as such)."""
    why = _stop_why(budget)
    return why[len("the monthly "):] if why.startswith("the monthly ") else "Claude limits leave room, but " + why


class ClaudeBudget:
    """Claude calls made by these features in a calendar month, counted in data/_shared/claude_usage.json."""

    REGISTRY_PATH = "ai_providers.yaml"                                                   # ANSWERS-13: where the dollar caps (budgets.monthly_usd / daily_usd) are read

    def __init__(self, store, now, monthly_cap):
        self.store, self.month, self.cap = store, now[:7], monthly_cap
        self.now = now
        usage = store.read_claude_usage()
        self.used = int(usage.get(self.month, 0)) if isinstance(usage.get(self.month, 0), int) else 0

    def dollars(self):
        """ANSWERS-13: (spent this month, monthly cap, spent today, daily cap) in dollars, read from the AI usage ledger (data/_shared/ai_usage.json) and ai_providers.yaml budgets; None when either cannot be read."""
        try:
            from pathlib import Path as _P
            from .ai import registry as _reg
            from .ai import usage as _usage
            data_dir = getattr(self.store, "data_dir", None)
            if data_dir is None:
                return None
            led = _usage.UsageLedger(_P(data_dir) / "_shared" / "ai_usage.json")
            reg = _reg.load_registry(self.REGISTRY_PATH)
            return float(led.spend(self.now, month=True)), float(reg.monthly_usd), float(led.spend(self.now)), float(reg.daily_usd)
        except Exception:                                                                 # noqa: BLE001 - the call count still holds when the dollar figures cannot be read
            return None

    def dollar_stop(self):
        """ANSWERS-13: the dollar cap that is reached ('' when none is): the monthly cap first, then the daily one."""
        d = self.dollars()
        if not d:
            return ""
        spent_m, cap_m, spent_d, cap_d = d
        if cap_m > 0 and spent_m >= cap_m:
            return f"the monthly Claude dollar cap (${cap_m:.2f}, ai_providers.yaml budgets.monthly_usd) is reached: ${spent_m:.2f} spent this month"
        if cap_d > 0 and spent_d >= cap_d:
            return f"the daily Claude dollar cap (${cap_d:.2f}, ai_providers.yaml budgets.daily_usd) is reached: ${spent_d:.2f} spent today"
        return ""

    def stop_reason(self):
        """ANSWERS-13: why no Claude call is allowed now, in one plain line (whichever limit hit first), or ''."""
        if self.cap - self.used <= 0:
            return f"the monthly Claude limit ({self.cap} calls) is reached"                    # the call allowance (research.yaml ideabank.claude_monthly_calls); the wording the summaries always used
        return self.dollar_stop()

    def lines(self):
        """ANSWERS-13: the allowance line for a summary: calls and dollars, used and left, and which limit stops Claude when it runs out."""
        out = [f"Claude allowance this month ({self.month}): calls {self.used} of {self.cap} used, {max(0, self.cap - self.used)} left (research.yaml ideabank.claude_monthly_calls)"]
        d = self.dollars()
        if d:
            spent_m, cap_m, spent_d, cap_d = d
            out.append(f"Claude dollars: ${spent_m:.2f} of ${cap_m:.2f} this month, ${max(0.0, cap_m - spent_m):.2f} left; ${spent_d:.2f} of ${cap_d:.2f} today (ai_providers.yaml budgets)")
        else:
            out.append("Claude dollars: could not be read in this run (the call allowance above still applies; the router still refuses a call that would cross the dollar caps)")
        why = self.stop_reason()
        out.append(f"Claude STOPPED: {why}; the free pool keeps answering and nothing more is charged to Claude" if why
                   else "Claude allowance: both limits have room; whichever runs out first stops Claude cleanly with its own line (the free pool keeps answering)")
        return out

    @property
    def left(self):
        if self.dollar_stop():                                                            # ANSWERS-13: the dollar cap stops Claude too, whichever limit hits first
            return 0
        return max(0, self.cap - self.used)

    def give_back(self, n=1):
        """F20 N12: a call counted before it was made turned out to be answered by the free pool, not by Claude: it is not a Claude call, so it comes off the month's Claude count again."""
        self.used = max(0, self.used - n)
        usage = self.store.read_claude_usage()
        usage[self.month] = self.used
        self.store.write_claude_usage(dict(usage))

    def take(self, n=1):
        """True and counted if `n` calls are still allowed this month; False (and nothing counted) otherwise."""
        if n > self.left:
            return False
        self.used += n
        usage = self.store.read_claude_usage()
        usage[self.month] = self.used
        self.store.write_claude_usage(usage)
        return True


# ---------------------------------------------------------------------------------------------------------------------
# intake
# ---------------------------------------------------------------------------------------------------------------------

def _clip(text, limit=TEXT_LIMIT):
    return " ".join(str(text or "").split())[:limit]


def _metrics(row):
    keys = ("likes", "comments", "shares", "views", "saves", "reach", "days_running", "variants", "engagement_pct")
    out = {k: row.get(k) for k in keys if row.get(k) not in (None, "")}
    if row.get("signal"):
        out["signal"] = row["signal"]
    return out


def _media_format(details):
    """Meta's own label for an ad (IMAGE, VIDEO, CAROUSEL...) from the details text of a collected ad, or ''."""
    found = re.search(r"format:\s*([A-Za-z_]+)", str(details or ""))
    return found.group(1).upper() if found else ""


def method_label(source, row=None, item=None):
    """FOLLOW-UP 50 D1 (Harish): every Idea Bank item says plainly HOW it was found, with the method's own name: 'collector: tiktok via apify:clockworks/tiktok-scraper (search: #superfood)', 'AI scout angle: ...', 'web search', 'archive'. Never empty."""
    row = row or {}
    explicit = " ".join(str(row.get("method") or (item or {}).get("method") or "").split())
    if explicit:
        return explicit[:200]
    if source == "web":
        return "web search (Research tab result)"
    via = " ".join(str(row.get("via") or "").split())
    q = " ".join(str(row.get("queries") or "").split())[:60]
    return f"collector: {source}" + (f" via {via}" if via else " (route not recorded)") + (f" (found by: {q})" if q else "")


def _new_item(idea_id, source, source_item_id, row, now, request):
    return {"id": idea_id, "method": method_label(source, row), "source_item_id": source_item_id, "kind": KINDS.get(source, "web result"), "platform": source,
            "handle": _clip(row.get("handle"), 80), "title": _clip(row.get("title"), 200), "text": _clip(row.get("text")),
            "url": row.get("url") or "", "posted_at": row.get("posted_at") or "", "metrics": _metrics(row),
            "media_url": row.get("media_url") or "", "page_id": row.get("page_id") or "", "region": (request or {}).get("region", ""),
            "request_id": (request or {}).get("id", ""), "occasion": (request or {}).get("occasion", ""), "added_at": now,
            "topic": "", "relevance": None, "score": None, "summary": "", "how_to_use": "", "risk": "", "scored_at": "", "model": "",
            "drive_folder_id": "", "drive_folder_url": "", "assets": [], "asset_note": "", "asset_tries": 0,
            "state": "new", "removed_reason": "", "duplicate_of": "", "removal_note": "", "fingerprint": "",
            "fit": None, "idea": None, "mechanism": "", "concept": "", "generic": False, "category": "", "scoring_version": 0,
            "format": "", "media_format": _media_format(row.get("details")), "video_tries": 0, "video_note": "", "video_status": "", "technique": "", "hook_line": "", "first_test": "", "audience": "", "channel": "",
            "visual_hook": "", "look": "", "visual_quality": "", "visual_tries": 0, "media_role": "", "rescued": False, "approved": False, "link_refreshes": 0,
            "source_actor": _source_actor(row, source_item_id)} | _slides_field(row)          # AUDIT-FIX S03: the carousel's slides, only when the collector found them


def _slides_field(row):
    """AUDIT-FIX S03: {"media_urls": [...]} when the collector found every slide of a carousel (two or more), else {} (an item without slides keeps exactly its old fields)."""
    urls = [u for u in (row.get("media_urls") or []) if isinstance(u, str) and u.startswith("https://")] if isinstance(row, dict) else []
    return {"media_urls": urls[:MAX_SLIDES]} if len(urls) >= 2 else {}


def _source_actor(row, source_item_id):
    """FOLLOW-UP 71 item 8: the Apify actor that returned this row ("" when it came by another route): carried through intake and scoring, so the yield of each actor is measured on its own items."""
    try:
        from . import route_ladder as _RL
        return _RL.actor_for({**(row if isinstance(row, dict) else {}), "source_item_id": source_item_id})
    except Exception:                                                                             # noqa: BLE001 - provenance never stops an intake
        return ""


def _interest(row):
    """A sort key: the items most worth a place first (a performance signal, then reach, then how long an ad ran)."""
    def num(key):
        value = row.get(key)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    return (1 if row.get("signal") else 0, num("views") + num("likes") * 10, num("days_running"))


def state_of(item):
    """'kept' (scored and relevant: shown and used), 'removed' (a copy, the brand's own, or not relevant), or 'new' (not scored yet)."""
    if item.get("state") in ("kept", "removed", "new"):
        return item["state"]
    return "kept" if item.get("score") is not None else "new"


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def fingerprint(item):
    """What makes two items the same idea, whatever their ids: an ad is its text (or headline, if the text is short), a web result is
    its address, a social post is its account plus its words. An item with nothing to compare is never merged with another."""
    body, head = _norm(item["text"]), _norm(item["title"])
    if item["kind"] == "ad":
        base = body if len(body) >= 20 else head
    elif item["kind"] == "web result":
        base = re.sub(r"^https?://(www\.)?", "", str(item["url"] or "").lower()).split("#")[0].split("?")[0].rstrip("/")
    else:
        base = f"{_norm(item['handle'])}|{body or head}" if (body or head) else ""
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16] if base else ""


def pick_original(items):
    """The item to keep out of copies of one idea: the longest-running ad, else the oldest post, else the first one added."""
    return min(items, key=lambda i: (-(i["metrics"].get("days_running") or 0), i["posted_at"] or "9999", i["id"]))


def normalise_bank(bank):
    """Give every item the fields newer code needs. Older banks had no state, page id or fingerprint."""
    for item in bank["items"].values():
        item["state"] = state_of(item)
        for key, default in (("page_id", ""), ("removed_reason", ""), ("duplicate_of", ""), ("removal_note", ""), ("fit", None), ("idea", None),
                             ("mechanism", ""), ("concept", ""), ("generic", False), ("category", ""), ("format", ""), ("media_format", ""), ("video_tries", 0), ("video_note", ""), ("video_status", ""),
                           ("technique", ""), ("hook_line", ""), ("first_test", ""), ("audience", ""), ("channel", ""), ("visual_hook", ""), ("look", ""), ("visual_quality", ""), ("visual_tries", 0), ("media_role", ""), ("rescued", False), ("approved", False), ("link_refreshes", 0)):
            item.setdefault(key, default)
        item.setdefault("scoring_version", 1 if item.get("score") is not None else 0)       # scored before the concept-first rubric = version 1
        for asset in item["assets"]:                    # files saved before they were checked: what they are is known, that they are whole is not
            asset.setdefault("kind", "image")
            asset.setdefault("source", "cover" if item["platform"] in COVER_PLATFORMS and asset["kind"] == "image" else "media")
            asset.setdefault("verified", False)
        if not item.get("fingerprint"):
            item["fingerprint"] = fingerprint(item)
    return bank


def own_names(brand):
    """The spellings of the brand's own name: 'swoveralls', 'defi snacks' and the same without the space."""
    raw = {_norm(brand.name), _norm(brand.slug), _norm(str(brand.domain).split(".")[0])}
    return {n for n in raw | {n.replace(" ", "") for n in raw} if len(n) >= 4}


def own_reason(brand, own_pages, item):
    """Why this item is the brand's own content (so it is not an idea to take from someone else), or ''."""
    names = own_names(brand)
    handle = _norm(item["handle"]).replace(" ", "")
    if handle and any(n.replace(" ", "") in handle for n in names):
        return "it comes from the brand's own account"
    if item.get("page_id") and item["page_id"] in set(own_pages):
        return "it comes from the brand's own Meta page"
    domain = str(brand.domain or "").lower()
    if domain and domain in str(item["url"] or "").lower():
        return "it is a page on the brand's own site"
    blob = f" {_norm(item['title'])} {_norm(item['text'])} "
    if any(f" {n} " in blob for n in names):
        return "it names the brand itself"
    return ""


def own_page_ids(store, slug):
    state = store.read_benchmarks(slug) or {}
    return [p.get("page_id") for p in state.get("pages", []) if p.get("kind") == "own" and p.get("page_id")]


from . import dupgate as DG  # noqa: E402


def _gate_cfg():
    return DG.load_config(str(Path(__file__).resolve().parent.parent / "quality.yaml"))


def _remember_gate(store, slug, counts, queued_size, max_new, now):
    """The duplicate gate's counters of this brand's intake, kept in data/_shared/intake_gate_last.json (read by two_way.zero_cause_lines). Never stops the run."""
    import json as _json
    try:
        path = Path(store.data_dir) / "_shared" / "intake_gate_last.json"
        try:
            doc = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        doc[slug] = {"at": now, "counts": dict(counts), "carry_over_waiting": int(queued_size or 0), "max_new_per_run": int(max_new)}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
    except Exception:                                                                              # noqa: BLE001 - a help for the summary, never a stop
        pass


def _judged_verdict(verdict, draft, gate, judge, gate_counts):
    """FOLLOW-UP 72 item 7: ONE rule for every intake. An AMBIGUOUS match (short text, near overlap, similar meaning) and an EMBEDDING match (even at 0.93 or more) go to the duplicate judge; 'same' is a duplicate, 'different' is a genuine variation,
    and an unanswered or missing judge leaves the pair STORED AND LABELLED for a person: a meaning match alone never rejects an item (a similarity score cannot tell a copy from a creator who made a different video on the same idea)."""
    embedding = verdict.kind in ("exact", "near") and "embedding" in str(verdict.layer)
    if not (verdict.kind == "ambiguous" or embedding) or verdict.original not in gate.items:
        return verdict
    _same = None
    if judge is not None:
        gate_counts["judged"] = gate_counts.get("judged", 0) + 1
        try:
            _same = judge(draft, gate.items[verdict.original])
        except Exception:                                                                  # noqa: BLE001 - an unanswered judge leaves the pair stored and labelled
            _same = None
    if _same is True:
        return DG.Verdict("near", "near-duplicate", verdict.original, verdict.similarity, "the duplicate judge said: same creative")
    if _same is False:
        gate_counts["variation"] = gate_counts.get("variation", 0) + 1
        return DG.Verdict("new", "", verdict.original, verdict.similarity, "the duplicate judge said: a different execution, a genuine variation")
    if embedding:                                                                          # no judge answer: not rejected on the score alone
        gate_counts["unjudged_embedding"] = gate_counts.get("unjudged_embedding", 0) + 1
        return DG.Verdict("ambiguous", verdict.layer, verdict.original, verdict.similarity, "same meaning by the embedding, but no judge answered: stored and labelled, not rejected")
    return verdict


def _gate_new(skipped):
    return skipped.setdefault("gate", DG.new_counts())


def intake_collected(bank, records, settings, now, request=None, since="", brand=None, own_pages=(), skipped=None, judge=None):
    """Add the collected ads and posts that are not yet in the bank. Returns the new ids, newest sourced first.
    Items of the brand's own are left out, and so are copies: of an item already in the bank (whatever its state, so a removed copy
    never comes back) and of each other (the original is kept). `skipped` is filled with how many of each were left out."""
    skipped = skipped if skipped is not None else {}
    skipped.setdefault("own", 0)
    skipped.setdefault("duplicate", 0)
    skipped.setdefault("refreshed", 0)
    known = {item["source_item_id"] for item in bank["items"].values()}
    seen = {item["fingerprint"] for item in bank["items"].values() if item.get("fingerprint")}
    rows = collected_rows([r for r in records if r.get("at", "") >= since])
    by_source = {item["source_item_id"]: item for item in bank["items"].values()}
    for iid, row in rows.items():                # an ad collected again has a fresh picture link: use it for an item that has no file yet
        item = by_source.get(iid)
        if item and item["state"] != "removed" and not item["assets"] and row.get("media_url") and row["media_url"] != item["media_url"]:
            item.update({"media_url": row["media_url"], "asset_tries": 0, "asset_note": ""})
            skipped["refreshed"] += 1
        if item and item["state"] != "removed" and _slides_field(row) and _slides_field(row)["media_urls"] != item.get("media_urls") and missing_slides(item, _slides_field(row)["media_urls"]):
            item.update({"media_urls": _slides_field(row)["media_urls"], "slide_tries": 0})          # AUDIT-FIX S03: a carousel collected again brings fresh links for the slides not saved yet
    gate_counts = _gate_new(skipped)
    gate_cfg = _gate_cfg()
    gate = DG.Gate(bank, gate_cfg)
    drafts = []
    carried = list(bank.get("carry_over") or []) if gate_cfg["enabled"] and gate_cfg["carry_over"] else []
    for iid, row in rows.items():
        if row["source"] not in settings.sources:
            continue
        gate_counts["read"] += 1
        if iid in known:
            gate_counts["known_id"] += 1                                                 # FOLLOW-UP 54: a known id was skipped silently before; now it is counted and its fresher signal is merged
            orig = by_source.get(iid)
            if orig is not None and gate_cfg["merge_signal"]:
                DG.merge_signal(orig, {"metrics": _metrics(row)}, now, "collected again")
            continue
        draft = _new_item("", row["source"], iid, row, now, request)
        if brand is not None and settings.skip_own_brand and own_reason(brand, own_pages, draft):
            skipped["own"] += 1
            gate_counts["own"] += 1
            continue
        draft["fingerprint"] = fingerprint(draft)
        drafts.append((iid, row, draft))
    groups = {}
    for entry in drafts:
        groups.setdefault(entry[2]["fingerprint"] or f"unique:{entry[0]}", []).append(entry)
    fresh = []
    for fp, group in groups.items():
        skipped["duplicate"] += len(group) - 1
        if fp in seen:
            skipped["duplicate"] += 1
            continue
        fresh.append(min(group, key=lambda e: (-(e[2]["metrics"].get("days_running") or 0), e[2]["posted_at"] or "9999")))
    fresh.sort(key=lambda e: (e[1].get("last_seen") or "", _interest(e[1])), reverse=True)
    # FOLLOW-UP 54: the carried-over items of the last run come first (they were over the cap then), then the layered gate judges every candidate against this brand's bank
    for old in reversed(carried):
        fresh.insert(0, (old.get("source_item_id", ""), {"last_seen": ""}, old))
        gate_counts["carried"] += 1
    bank["carry_over"] = []
    new, queue = [], []
    for iid, row, draft in fresh:
        verdict = _judged_verdict(gate.classify(draft), draft, gate, judge, gate_counts)           # FOLLOW-UP 72 item 7
        if verdict.kind in ("exact", "near"):
            DG.count(gate_counts, verdict)
            skipped["duplicate"] += 1
            original = gate.items.get(verdict.original)
            if original is not None and gate_cfg["merge_signal"]:
                DG.merge_signal(original, draft, now, "collected again")
            continue
        if len(new) >= settings.max_new_per_run:
            queue.append(draft)
            gate_counts["queued"] += 1
            continue
        if verdict.kind == "ambiguous":
            DG.label(draft, verdict)
        DG.count(gate_counts, verdict)
        idea_id = f"IB-{bank['next']:04d}"
        bank["next"] += 1
        draft["id"] = idea_id
        bank["items"][idea_id] = draft
        gate.register(draft)
        new.append(idea_id)
    if gate_cfg["enabled"] and gate_cfg["carry_over"] and queue:
        bank["carry_over"] = queue                                                      # a named queue, taken first next run, never dropped
    skipped["carry_over_size"] = len(queue)
    return new


def intake_web(bank, sources, settings, now, request=None, brand=None, own_pages=(), skipped=None, judge=None):
    """Add web results (articles, TikTok and Instagram pages found by search) that are not yet in the bank, leaving out the brand's own
    pages and copies of items already there. `sources` is the Research tab's rows:
    {source_id: {title, url, snippet, published, domain, ...}}."""
    skipped = skipped if skipped is not None else {}
    skipped.setdefault("own", 0)
    skipped.setdefault("duplicate", 0)
    known = {item["source_item_id"] for item in bank["items"].values()}
    seen = {item["fingerprint"] for item in bank["items"].values() if item.get("fingerprint")}
    new = []
    gate_counts = _gate_new(skipped)
    gate_cfg = _gate_cfg()
    gate = DG.Gate(bank, gate_cfg)
    by_source = {item["source_item_id"]: item for item in bank["items"].values()}
    for sid, row in sources.items():
        key = f"web:{sid}"
        if not row.get("url"):
            continue
        gate_counts["read"] += 1
        if key in known:
            gate_counts["known_id"] += 1
            if by_source.get(key) is not None and gate_cfg["merge_signal"]:
                DG.merge_signal(by_source[key], {}, now, "found again by search")
            continue
        if len(new) >= settings.max_new_per_run:
            gate_counts["queued"] += 1
            continue
        item = _new_item("", "web", key, {"title": row.get("title"), "text": row.get("snippet"), "url": row.get("url"),
                                           "posted_at": row.get("published"), "handle": row.get("domain")}, now, request)
        if brand is not None and settings.skip_own_brand and own_reason(brand, own_pages, item):
            skipped["own"] += 1
            gate_counts["own"] += 1
            continue
        item["fingerprint"] = fingerprint(item)
        if item["fingerprint"] in seen:
            skipped["duplicate"] += 1
            gate_counts["exact_text"] += 1
            continue
        verdict = _judged_verdict(gate.classify(item), item, gate, judge, gate_counts)             # FOLLOW-UP 72 item 7: the web intake judges ambiguous and embedding matches too (it never did)
        if verdict.kind in ("exact", "near"):
            DG.count(gate_counts, verdict)
            skipped["duplicate"] += 1
            if gate.items.get(verdict.original) is not None and gate_cfg["merge_signal"]:
                DG.merge_signal(gate.items[verdict.original], item, now, "found again by search")
            continue
        if verdict.kind == "ambiguous":
            DG.label(item, verdict)
        DG.count(gate_counts, verdict)
        idea_id = f"IB-{bank['next']:04d}"
        bank["next"] += 1
        item["id"] = idea_id
        bank["items"][idea_id] = item
        gate.register(item)
        seen.add(item["fingerprint"])
        new.append(idea_id)
    return new


# ---------------------------------------------------------------------------------------------------------------------
# files in Drive
# ---------------------------------------------------------------------------------------------------------------------

class AssetSkip(Exception):
    """A file that was not saved, and why (worded for the sheet)."""


_EXT = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif",
        "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov"}


def fetch_media_checked(get, url, settings):
    """Download one picture or video and prove it is whole. Returns (bytes, MediaCheck) or raises AssetSkip with the reason.
    The real type comes from the bytes, not from what the server said. A download that is interrupted or arrives short is tried once more,
    because a dropped connection is common and the second attempt usually works."""
    if not str(url).startswith("https://"):
        raise AssetSkip("no https address for the file")
    if not is_public_url(url):
        raise AssetSkip("not a public web address, so it was not opened")
    last = ""
    for attempt in (1, 2):
        try:
            resp = get(url, timeout=60, stream=True, headers={"User-Agent": "Mozilla/5.0"})
        except Exception as exc:                                    # network trouble of any kind is a reason, not a crash
            raise AssetSkip(f"could not be downloaded ({exc.__class__.__name__})") from exc
        if resp.status_code >= 400:
            raise AssetSkip(f"the site answered {resp.status_code} (the link may have expired)")
        mime = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        hinted = "image" if mime.startswith("image/") else "video" if mime.startswith("video/") else ""
        if not hinted or mime not in _EXT:
            raise AssetSkip(f"not a picture or video ({mime or 'unknown type'})")
        if hinted == "video" and not settings.save_videos:
            raise AssetSkip("a video, and saving videos is switched off")
        limit = (settings.video_max_mb if hinted == "video" else settings.image_max_mb) * 1024 * 1024
        declared = resp.headers.get("Content-Length")
        declared = int(declared) if declared and declared.isdigit() else None
        if declared and declared > limit:
            raise AssetSkip(f"a {hinted} bigger than {limit // (1024 * 1024)} MB")
        try:
            data = b"".join(resp.iter_content(1024 * 256)) if hasattr(resp, "iter_content") else resp.content
        except Exception as exc:                                    # a connection that drops half way through the body
            last = f"the download was interrupted ({exc.__class__.__name__})"
            continue
        if len(data) > limit:
            raise AssetSkip(f"a {hinted} bigger than {limit // (1024 * 1024)} MB")
        check = mediacheck.check_media(data, declared_length=declared)
        short = [p for p in check.problems if "cut short" in p]
        if short and attempt == 1:
            last = short[0]
            continue
        break
    else:
        raise AssetSkip(last)
    if check.problems:
        raise AssetSkip("; ".join(check.problems))
    if check.kind == "video" and not settings.save_videos:
        raise AssetSkip("a video, and saving videos is switched off")
    return data, check


def _parse_time(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def link_expiry(url):
    """When a Meta picture or video link stops working, read from its `oe=` part (hexadecimal seconds), or None if it has none.
    These links last only hours or days, so a file can only be saved soon after the ad was collected."""
    found = re.search(r"[?&]oe=([0-9a-fA-F]{8})(?:&|$)", str(url or ""))
    if not found:
        return None
    try:
        return datetime.fromtimestamp(int(found.group(1), 16), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def link_expires_soon(item, now, days=3):
    """ANSWERS H14 (S03: Swoveralls IB-1187 was taken in on 8 Dec, its Instagram picture link stopped working on 10 Dec, and it was only scored on 12 Dec, so no file was ever saved; a file is saved only
    for a scored, kept item): True for an item with no saved file whose picture link (Meta's and Instagram's links carry their end in `oe=`) ends within `days` days of now (and has not ended yet). An item with no end date is not soon."""
    if item.get("assets") or not item.get("media_url"):
        return False
    ends, clock = link_expiry(item["media_url"]), _parse_time(now)
    return bool(ends and clock and clock < ends <= clock + timedelta(days=days))          # a link already dead is not helped by scoring it first


def needs_assets(item):
    """Only items that were judged relevant get a folder: nothing is saved for an item that is waiting to be scored or has been removed."""
    return state_of(item) == "kept" and bool(item["media_url"]) and not item["assets"] and item["asset_tries"] < ASSET_TRIES


COVER_PLATFORMS = ("tiktok", "instagram")
MAX_SLIDES = 20             # AUDIT-FIX S03: at most this many slides of one carousel are saved (Instagram's own limit)


def _slide_name_prefix(idea_id, n):
    return f"{idea_id}-slide{n:02d}-"


def missing_slides(item, urls=None):
    """AUDIT-FIX S03: [(slide number, address)] of the carousel's slides after the first that have no saved file yet (the first slide is the item's own media_url file)."""
    urls = list(urls if urls is not None else item.get("media_urls") or [])[:MAX_SLIDES]
    names = [a.get("name", "") for a in item.get("assets") or []]
    return [(n, u) for n, u in enumerate(urls, 1) if n > 1 and not any(x.startswith(_slide_name_prefix(item.get("id", ""), n)) for x in names)]


def needs_slides(item):
    """AUDIT-FIX S03: a kept carousel whose first file is saved but some other slides are not, and not given up on (the same tries as a first file)."""
    return (state_of(item) == "kept" and bool(item.get("assets")) and len(item.get("media_urls") or []) >= 2 and bool(missing_slides(item))
            and item.get("slide_tries", 0) < ASSET_TRIES)


def save_slides(item, idea_id, brand_name, drive, get, settings, cache, clock, lines):
    """AUDIT-FIX S03: save every other slide of a carousel in the item's own Drive folder, numbered (<id>-slide02-image.jpg ...), each checked before and after the upload exactly like the first file.
    A slide whose link expired or could not be fetched is said, never a crash; Drive trouble stops the run as it does for the first file. Returns how many slides were saved now."""
    todo = missing_slides(item)
    if not todo:
        return 0
    item["slide_tries"] = item.get("slide_tries", 0) + 1
    have = {a.get("sha256") for a in item["assets"] if a.get("sha256")}
    got, why = 0, []
    for n, url in todo:
        ends = link_expiry(url)
        if ends is not None and ends <= clock:
            why.append(f"slide {n}: the link expired on {ends:%Y-%m-%d}")
            continue
        try:
            data, check = fetch_media_checked(get, url, settings)
        except AssetSkip as exc:
            why.append(f"slide {n}: {exc}")
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in have:                                                                   # the same file as a slide already saved (a resized copy of the cover): nothing new to keep
            why.append(f"slide {n}: the very same file as a slide already saved")
            continue
        folder = _ensure_item_folder(item, brand_name, drive, cache)
        name = f"{_slide_name_prefix(idea_id, n)}{check.kind}.{check.ext}"
        file_id, md5 = _upload_verified(drive, folder, name, data, check.mime)
        item.update({"drive_folder_id": folder, "drive_folder_url": folder_url(folder)})
        _record(item, name, file_id, md5, data, check, "slide")
        have.add(digest)
        got += 1
    total = len((item.get("media_urls") or [])[:MAX_SLIDES])
    done = total - len(missing_slides(item))
    item["asset_note"] = f"carousel: {done} of {total} slides saved" + (f" ({'; '.join(why)[:300]})" if why else "")
    lines.append(f"{idea_id}: carousel: {got} more slide(s) saved, {done} of {total} in its folder" + (f"; not saved: {'; '.join(why)[:300]}" if why else ""))
    return got


def _ensure_item_folder(item, brand_name, drive, cache):
    cache["brand"] = cache.get("brand") or drive.brand_folder(brand_name)
    if not item["topic"]:
        item["topic"] = safe_name(item["title"] or item["handle"] or item["kind"], 40)
    return item["drive_folder_id"] or drive.item_folder(cache["brand"], item["id"], item["topic"])


def _upload_verified(drive, folder, name, data, mime):
    """Put a file in Drive and prove Drive holds exactly these bytes. A copy that does not match is moved to the trash and sent once more.
    Returns (file id, md5)."""
    existing = drive.list_files(folder)
    for attempt in (1, 2):
        file_id = existing.get(name) if attempt == 1 else None
        if not file_id:
            file_id = drive.upload(folder, name, data, mime)
        try:
            return file_id, drive.verify(file_id, data)
        except DriveMismatch as exc:
            try:
                drive.trash(file_id)
            except DriveError:
                pass
            if attempt == 2:
                raise DriveError(f"the copy in Drive did not match the download, even on a second try ({exc})") from exc


def _record(item, name, file_id, md5, data, check, source):
    item["assets"].append({"name": name, "drive_id": file_id, "kind": check.kind, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                           "md5": md5, "width": check.width, "height": check.height, "duration": round(check.duration, 1), "source": source,
                           "verified": True})


def save_assets(bank, ids, brand_name, drive, get, settings, brand_folder=None, now=None, judge=None, media_cfg=None):
    """Save the picture or video of each given item in its own Drive folder, and note the folder on the item.
    Every file is checked before it is uploaded (it must be whole, readable and not blank) and again after (Drive must hold exactly the
    bytes that were sent). A file that is byte for byte the same as one already saved for another kept item is not saved again: that item is
    a copy and is removed. Returns (saved, lines). An item with nothing to save gets no folder."""
    lines, saved, expired = [], 0, 0
    stats = {"hashed": 0, "twins": 0, "judged": 0, "removed": 0, "waiting": 0}
    clock = _parse_time(now) or datetime.now(timezone.utc)
    cache = {"brand": brand_folder}
    hashes = {a["sha256"]: i for i, it in bank["items"].items() if state_of(it) == "kept" for a in it["assets"] if a.get("sha256")}
    for idea_id in ids:
        item = bank["items"][idea_id]
        if not needs_assets(item):
            if needs_slides(item):                                                           # AUDIT-FIX S03: the first slide is saved, the others are not yet
                save_slides(item, idea_id, brand_name, drive, get, settings, cache, clock, lines)
            continue
        ends = link_expiry(item["media_url"])
        if ends and ends <= clock:               # not tried and not counted as a try: a fresh link from a new collection starts again
            item["asset_note"] = f"the link expired on {ends:%Y-%m-%d}; the file is saved if the ad is collected again"
            expired += 1
            continue
        item["asset_tries"] += 1
        try:
            data, check = fetch_media_checked(get, item["media_url"], settings)
        except AssetSkip as exc:
            item["asset_note"] = str(exc)
            lines.append(f"{idea_id}: no file saved: {exc}")
            continue
        digest = hashlib.sha256(data).hexdigest()
        twin = hashes.get(digest)
        if twin and twin != idea_id and _remove(item, f"a copy of {twin} (the very same file)", twin):          # a rescued item is never removed
            lines.append(f"{idea_id}: removed, it is a copy of {twin} (the very same file)")
            continue
        removed = _picture_twin(bank, idea_id, item, data, check, judge, media_cfg, lines, stats)          # FOLLOW-UP 70 item 7: the live picture-hash producer and its judge route
        if removed:
            continue
        try:
            folder = _ensure_item_folder(item, brand_name, drive, cache)
            name = f"{idea_id}-{check.kind}.{check.ext}"
            file_id, md5 = _upload_verified(drive, folder, name, data, check.mime)
        except DriveError as exc:
            item["asset_note"] = f"not saved in Drive: {exc}"
            lines.append(f"{idea_id}: not saved in Drive: {exc}")
            raise
        cover = item.get("media_role") == "cover" or (item["platform"] in COVER_PLATFORMS and check.kind == "image")
        item.update({"drive_folder_id": folder, "drive_folder_url": folder_url(folder), "asset_note": ""})
        _record(item, name, file_id, md5, data, check, "cover" if cover else "media")
        hashes[digest] = idea_id
        saved += 1
        if needs_slides(item):                                                               # AUDIT-FIX S03: then every other slide of a carousel, in the same folder
            save_slides(item, idea_id, brand_name, drive, get, settings, cache, clock, lines)
    if expired:
        lines.append(f"{expired} item(s): the picture or video link has expired (Meta's links last only hours or days), so no file was saved; "
                     "it is saved if the ad is collected again")
    if media_cfg is not None:                                                                   # FOLLOW-UP 71 item 7: the live caller passes the quality settings, and then the layer's counts are ALWAYS printed, zero included (it printed only when something was hashed and the settings were passed: silence could not be told from "not wired")
        lines.append(f"picture hash (duplicate layer 3, live): {stats['hashed']} picture(s) hashed as they were saved -> {stats['twins']} looked like a picture already in the bank -> "
                     f"{stats['judged']} sent to the duplicate judge -> {stats["removed"]} dropped as the same creative -> {stats['waiting']} kept and labelled for a person")
    return saved, lines


def _picture_twin(bank, idea_id, item, data, check, judge, media_cfg, lines, stats):
    """FOLLOW-UP 70 item 7: hash the saved picture (kept on the item as `phash`, so Gate.classify layer 3 can compare later items with it), look for a kept item with a hash within `media_hamming`, and send an AMBIGUOUS pair to the
    duplicate judge. True only when the judge says it is the same creative AND the item may be removed (a rescued item is never removed); an undecided pair is kept and labelled `asset_note` for a person."""
    if check.kind != "image":
        return False
    h = DG.phash_bytes(data)
    if not h:
        return False
    item["phash"] = h
    stats["hashed"] += 1
    cfg = media_cfg or DG.DEFAULTS
    best, dist = None, 65
    for oid, other in bank["items"].items():
        if oid == idea_id or state_of(other) != "kept" or not other.get("phash"):
            continue
        d = DG.hamming(h, other["phash"])
        if d < dist:
            best, dist = oid, d
    if best is None or dist > cfg.get("media_hamming_ambiguous", 10):
        return False
    stats["twins"] += 1
    verdict = None
    if judge is not None:
        stats["judged"] += 1
        try:
            verdict = judge(item, bank["items"][best])
        except Exception:                                                                    # noqa: BLE001 - an unanswered judge leaves the pair for a person
            verdict = None
    if verdict is True and _remove(item, f"the same picture as {best} (hash distance {dist}; the duplicate judge agreed it is the same creative)", best):
        stats["removed"] += 1
        lines.append(f"{idea_id}: removed, the same creative as {best} (picture hash distance {dist}, duplicate judge agreed)")
        return True
    stats["waiting"] += 1
    item["asset_note"] = f"looks like the picture of {best} (hash distance {dist}); " + ("the duplicate judge did not call it the same creative" if verdict is False else "no judge answer: for a person")
    return False


def needs_link_refresh(item, settings, clock):
    """A kept Meta ad with no saved file whose picture or video link has expired (or was refused): Meta's links last hours or days, but the ad
    itself is often still shown in the Ad Library, and its page has a fresh link. Tried at most twice."""
    if not settings.refresh_links or settings.link_refreshes_per_run <= 0:
        return False
    if (state_of(item) != "kept" or item["platform"] != "meta_ads" or item["assets"] or not item["media_url"]
            or not str(item["url"]).startswith("https://www.facebook.com/ads/library/") or item.get("link_refreshes", 0) >= 2):
        return False
    ends = link_expiry(item["media_url"])
    note = item.get("asset_note", "")
    return bool((ends and ends <= clock) or "expired" in note or "the site answered 4" in note)


def refresh_meta_links(bank, factory, settings, now):
    """Open the Ad Library page of each such ad in the browser and take the fresh picture or video link from its data. Returns (refreshed, lines)."""
    clock = _parse_time(now) or datetime.now(timezone.utc)
    todo = [it for it in bank["items"].values() if needs_link_refresh(it, settings, clock)]
    if not todo:
        return 0, []
    if factory is None:
        return 0, [f"{len(todo)} Meta ad(s) have an expired picture or video link: no browser is available to fetch a fresh one"]
    from .collectors import _page_data, extract_json_items                       # imported here: collectors does not know the Idea Bank
    found = 0
    try:
        with factory("meta_ads") as browser:
            for item in todo[:settings.link_refreshes_per_run]:
                item["link_refreshes"] = item.get("link_refreshes", 0) + 1
                try:
                    browser.open(item["url"])
                    row = extract_json_items("meta_ads", _page_data(browser)).get(item["source_item_id"])
                except Exception as exc:                                         # a page that will not load is a reason, not a crash
                    item["asset_note"] = f"the link expired and the Ad Library page could not be opened ({exc.__class__.__name__}: {str(exc)[:100]})"
                    continue
                if row and row.get("media_url") and row["media_url"] != item["media_url"]:
                    item.update({"media_url": row["media_url"], "asset_note": "", "asset_tries": 0})
                    found += 1
                else:
                    item["asset_note"] = "the link expired and the ad is no longer shown in the Ad Library"
    except Exception as exc:
        return found, [f"Meta ad links not refreshed: the browser could not start ({exc.__class__.__name__}: {str(exc)[:120]})"]
    lines = [f"{found} Meta ad picture or video link(s) refreshed from the Ad Library, so their files can be saved"] if found else []
    left = len(todo) - min(len(todo), settings.link_refreshes_per_run)
    if left:
        lines.append(f"{left} more expired Meta link(s) wait for the next run (limit {settings.link_refreshes_per_run} a run)")
    if todo and not found:
        lines.append(f"{len(todo) - left} expired Meta ad(s) could not be refreshed: they are no longer shown in the Ad Library")
    return found, lines


def post_is_carousel(item):
    return item.get("media_format") == "CAROUSEL" or item.get("format") == "carousel"


def _slides_label(item, assets):
    """AUDIT-FIX S03: 'carousel: all N slides saved' or 'carousel: K of N slides saved, the other slides were not', counted from the slide files really saved (the first slide is the item's own file); '' when no slide was saved."""
    slides = sum(1 for a in assets if a.get("source") == "slide")
    total = len((item.get("media_urls") or [])[:MAX_SLIDES])
    if not slides or total < 2:
        return ""
    return f"carousel: all {total} slides saved" if slides + 1 >= total else f"carousel: {slides + 1} of {total} slides saved, the other slides were not"


def preview_label(item):
    """What a person looking at the sheet will really find in Drive, in plain words, worked out from the files that are there (not from the
    last download attempt):
      a full video, checked  |  a cover only because the video could not be downloaded  |  a post that simply has no video (an image, or the
      first slide of a carousel)  |  an image ad  |  nothing saved because the link expired or is unavailable."""
    assets = item.get("assets") or []
    status = item.get("video_status", "")
    video = next((a for a in assets if a.get("kind") == "video"), None)
    first = video or (assets[0] if assets else None)
    size = f"{first['width']}x{first['height']}" if first and first.get("width") else ""
    if video:
        label = f"video saved and checked ({video.get('duration', 0):.0f}s, {size})" if size else "video saved and checked"
    elif first:
        if status == "none":
            label = "carousel: first slide saved, the other slides were not" if post_is_carousel(item) else (
                f"image post saved ({size}), it has no video" if size else "image post saved, it has no video")
        elif first.get("source") == "cover":
            why = {"blocked": "the platform refused the download", "gone": "the post is no longer available"}.get(status, item.get("video_note") or "")
            label = ("cover image only: the video could not be downloaded" + (f" ({why})" if why else "")) if status in ("blocked", "gone", "failed") \
                else "cover image only: the video has not been fetched yet"
        elif post_is_carousel(item):
            label = "carousel: first slide saved, the other slides were not"
        else:
            label = f"image saved ({size})" if size else "image saved"
    else:
        note = item.get("asset_note", "")
        if "expired" in note:
            return "no saved media: the original link expired"
        if note:
            return "no saved media: the original link is unavailable"
        return "no saved media: original link only"
    label = _slides_label(item, assets) or label                                             # AUDIT-FIX S03: a carousel whose other slides were saved says how many are in Drive
    if first.get("kind") == "image" and first.get("width") and min(first["width"], first.get("height") or first["width"]) < mediacheck.LOW_RES_SIDE:
        label += " - low resolution"
    if any(not a.get("verified") for a in assets):
        label += " - not yet checked"
    return label


def audit_files(bank, drive):
    """Download every saved file back from Drive and check it again, as a person opening it would find it. A file that is broken, cut short
    or missing is removed from the item (and the item is queued to be saved again if its link still works); a file with the wrong ending
    (a picture saved as .jpg that is really a .png) is renamed; what is learnt about each file is written back. Returns summary lines."""
    counts = {"checked": 0, "good": 0, "renamed": 0, "broken": 0, "missing": 0, "low": 0}
    problems = []
    for item in bank["items"].values():
        if not item["assets"]:
            continue
        keep = []
        for asset in item["assets"]:
            counts["checked"] += 1
            try:
                data = drive.download(asset["drive_id"])
            except DriveError as exc:
                counts["missing"] += 1
                problems.append(f"{item['id']}: {asset['name']} is missing or unreadable in Drive ({exc})")
                continue
            check = mediacheck.check_media(data, declared_length=asset.get("bytes"))
            if check.problems:
                counts["broken"] += 1
                problems.append(f"{item['id']}: {asset['name']} is broken ({'; '.join(check.problems)})")
                try:
                    drive.trash(asset["drive_id"])
                except DriveError:
                    pass
                continue
            if not mediacheck.extension_matches(asset["name"], check):
                new = mediacheck.corrected_name(asset["name"], check)
                try:
                    drive.rename(asset["drive_id"], new)
                    asset["name"] = new
                    counts["renamed"] += 1
                except DriveError as exc:
                    problems.append(f"{item['id']}: {asset['name']} is really a .{check.ext} file but could not be renamed ({exc})")
            asset.update({"kind": check.kind, "bytes": len(data), "width": check.width, "height": check.height, "duration": round(check.duration, 1),
                          "sha256": hashlib.sha256(data).hexdigest(), "md5": hashlib.md5(data).hexdigest(), "verified": True})
            counts["low"] += 1 if check.low_resolution else 0
            counts["good"] += 1
            keep.append(asset)
        lost = len(keep) != len(item["assets"])
        item["assets"] = keep
        if any(a["kind"] == "video" for a in keep):
            item["video_status"] = "saved"                  # what is in Drive decides, not what was last attempted
        elif item.get("video_status") == "saved":
            item["video_status"] = ""
        if lost:
            item["asset_tries"] = 0                         # asked again next time, if the link still works
            item["asset_note"] = "audit: a saved file was broken or missing and was removed; it is saved again if the link still works"
    covers = sum(1 for it in bank["items"].values() if it["assets"] and not any(a["kind"] == "video" for a in it["assets"])
                 and all(a.get("source") == "cover" for a in it["assets"]))
    lines = [f"audit: {counts['checked']} saved file(s) downloaded from Drive and checked: {counts['good']} complete, {counts['renamed']} renamed "
             f"(the ending did not match the real type), {counts['broken']} broken, {counts['missing']} missing; {counts['low']} low resolution; "
             f"{covers} item(s) have only a cover picture, not the video"]
    return lines + [f"audit: {p}" for p in problems[:12]] + ([f"audit: ... and {len(problems) - 12} more"] if len(problems) > 12 else [])


def needs_video(item, settings):
    """A kept item with a TikTok or Instagram page whose real video has not been saved, and not given up on: a post that has no video, or is
    gone, is final; one the platform refused is tried again in a later run (it costs no try, since the cause is the server, not the post)."""
    return (settings.fetch_videos and settings.video_fetches_per_run > 0 and state_of(item) == "kept" and video_page(item)
            and not any(a.get("kind") == "video" for a in item["assets"]) and item.get("video_status") not in ("none", "gone")
            and item.get("video_tries", 0) < 2)


_VIDEO_CODES = {"blocked": contract.PLATFORM_BLOCKED, "failed": contract.UPSTREAM_BROKEN, "gone": contract.NOT_FOUND, "none": contract.NOT_FOUND}


def _video_seen(health, platform, now, status, note=""):
    """Tell the health ledger how a video download went. A post that has no video, or is gone, says nothing about the platform."""
    if health is None or platform not in ("tiktok", "instagram"):
        return
    if status == "saved":
        health.observe(f"video_{platform}", "layered", ok=True, items=1, now=now)
    else:
        health.observe(f"video_{platform}", "layered", ok=False, code=_VIDEO_CODES.get(status, contract.UPSTREAM_BROKEN), message=note, now=now)


BLOCKED_STREAK = 3          # after this many refusals in a row from one platform in one run, the rest of that platform waits for the next run


def save_videos(bank, ids, brand_name, drive, settings, runner, cookies_path=None, brand_folder=None, health=None, now="", pace_fn=None):
    """Fetch and save the real video for each given item (at most `video_fetches_per_run` a run). Every outcome is recorded on the item as
    `video_status`: saved, none (the post has no video: an image or carousel), gone, blocked (the platform refused this server) or failed.
    Returns (saved, lines)."""
    lines, saved, tried = [], 0, 0
    cache = {"brand": brand_folder}
    streak, skipped = {}, {}
    for platform in ("tiktok", "instagram"):               # a platform that refused this server recently is not asked again yet
        resting = health.is_paused(f"video_{platform}", "layered", now) if health is not None else None
        if resting:
            streak[platform] = BLOCKED_STREAK
            lines.append(resting["message"])
    pending = [i for i in ids if needs_video(bank["items"][i], settings)]
    for idea_id in pending:
        item = bank["items"][idea_id]
        platform = platform_of(item["url"])
        if streak.get(platform, 0) >= BLOCKED_STREAK:
            skipped[platform] = skipped.get(platform, 0) + 1
            continue
        if tried >= settings.video_fetches_per_run:
            lines.append(f"{len(pending) - tried} more video(s) wait for the next run (limit {settings.video_fetches_per_run} a run)")
            break
        tried += 1
        with tempfile.TemporaryDirectory() as tmp:
            found, why = runner(item["url"], tmp, cookies_path, settings.video_max_mb, settings.video_timeout_seconds)
            data = Path(found).read_bytes() if found else b""
            profile = None
            if found and pace_fn is not None:
                try:
                    profile = pace_fn(found)                       # measured while the file is on disk; a failure here never stops the saving
                except Exception:                                  # noqa: BLE001
                    profile = None
        if not found:
            head, _, browser_why = str(why).partition("; the browser route also failed: ")
            status, note = classify_failure(head, item["url"])
            _video_seen(health, platform, now, status, note)
            item.update({"video_status": status, "video_note": note})
            if status == "none":                               # an image or carousel post: the picture saved IS the creative
                for a in item["assets"]:
                    a["source"] = "media"
            if status != "blocked":
                item["video_tries"] += 1
            streak[platform] = streak.get(platform, 0) + 1 if status == "blocked" else 0
            lines.append(f"{idea_id}: no video saved: {note}" + (f" (the browser route also failed: {browser_why})" if browser_why else ""))
            continue
        check = mediacheck.check_media(data)
        if check.problems or check.kind != "video":
            item["video_tries"] += 1
            item.update({"video_status": "failed", "video_note": "; ".join(check.problems) or "what came back is not a video"})
            _video_seen(health, platform, now, "failed", item["video_note"])
            lines.append(f"{idea_id}: the video was not usable: {item['video_note']}")
            continue
        if len(data) > settings.video_max_mb * 1024 * 1024:
            item["video_tries"] += 1
            item.update({"video_status": "failed", "video_note": f"a video bigger than {settings.video_max_mb} MB"})
            _video_seen(health, platform, now, "failed", item["video_note"])
            lines.append(f"{idea_id}: {item['video_note']}")
            continue
        streak[platform] = 0
        folder = _ensure_item_folder(item, brand_name, drive, cache)
        name = f"{idea_id}-video.{check.ext}"
        file_id, md5 = _upload_verified(drive, folder, name, data, check.mime)
        item.update({"drive_folder_id": folder, "drive_folder_url": folder_url(folder), "video_note": "", "video_status": "saved"})
        _record(item, name, file_id, md5, data, check, "page")
        _video_seen(health, platform, now, "saved")
        if profile:
            item["pace"] = profile
        saved += 1
    for platform, n in skipped.items():
        lines.append(f"{n} more {platform or 'platform'} video(s) skipped this run: it refused {BLOCKED_STREAK} downloads in a row from this server (they are tried again next run)")
    return saved, lines


# ---------------------------------------------------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------------------------------------------------

SCORING_VERSION = 2          # 2 = the concept-first rubric below; an item scored under an older one is scored again, once
CATEGORIES = ("same", "adjacent", "other")
CHANNELS = ("paid social", "organic social", "creator", "email", "site", "mixed")
ITEM_FORMATS = ("ugc", "ai", "influencer", "static", "carousel", "video", "meme", "article", "other")   # what kind of content an item is
FORMAT_BOOST = 8             # added to the score of an item whose format a request asked for (the idea is still judged on its own merit)

SCORE_SYSTEM = (
    "You help a marketing agency find ideas worth turning into this brand's next creative. For each numbered item judge TWO things "
    "separately. 'fit' (0-100): how well the item's product category, audience and occasion match THIS brand and, if a request is given, "
    "THAT request. 'idea' (0-100): how strong and reusable the concept itself is: a specific hook, format, story or structure that could be "
    "re-made for our product. A generic item has no such concept: a discount or promo code, a price, a restock or 'new arrivals' notice, "
    "free shipping, a plain product shot, a list of reviews or perks with nothing distinctive, or a bare claim such as 'so comfy' or 'so tasty'. Mark those 'generic': true "
    "and give them an 'idea' under 40. Evidence counts: an ad that has run 60 or more days, or in several variants, was kept alive by an "
    "advertiser who watches results, and 150 or more days is very strong; raise 'idea' for that only when a real concept is there. Judge the "
    "idea, not who made it; a big brand's generic ad is still generic. 'category': 'same' (our own kind of product), 'adjacent' (a neighbouring category, whose idea carries over to ours) or 'other' (a product category unrelated to ours, whose idea would not carry over); judge the category from the brand context given, never from a fixed list. Reply with JSON only: {\"items\": [{\"id\": \"IB-0001\", \"fit\": 0-100, \"idea\": 0-100, \"generic\": true or false, "
    "\"category\": \"same\"|\"adjacent\"|\"other\", \"format\": \"ugc\"|\"ai\"|\"influencer\"|\"static\"|\"carousel\"|\"video\"|\"meme\"|\"article\"|\"other\", \"mechanism\": \"2 to 4 words naming the technique, such as problem-first hook, social proof, "
    "compliment hook, founder story, checklist, occasion reframe\", \"concept\": \"under 25 words: the reusable idea with the product taken out\", "
    "\"topic\": \"3 to 6 words naming the idea\", \"summary\": \"under 30 words: what it is and why it works\", \"how_to_use\": \"under 40 words: how "
    "WE could use the idea for this brand, in our own words and with our own products\", \"risk\": \"under 20 words: a claim, legal, copyright or "
    "brand-fit concern, or the word none\", \"hook_line\": \"under 20 words: the first line or first visual to open OUR version with\", \"first_test\": \"under 25 words: the cheapest first test (what to make, who sees it, what to measure)\", \"audience\": \"under 12 words: who it is for\", \"channel\": \"paid social\"|\"organic social\"|\"creator\"|\"email\"|\"site\"|\"mixed\"}]}. The 'format' is the main kind of content the item is: 'ugc' made by real customers or everyday creators, 'ai' made or edited with AI, 'influencer' a paid or gifted creator partnership post, 'static' a single-image post or ad, 'carousel' several slides, 'video' a brand-made video, 'meme' humour or a trend format, 'article' a web page or guide. If the request lists formats wanted, say so honestly when an item is in one; never stretch an item into a format it is not. Be strict: most items are ordinary, so most scores should be under 60. Use only the facts given. "
    "Never invent numbers, quotes or results.")


def brand_context(brand, store):
    """What the brand sells, from its catalogue: enough for a relevance judgement, short enough to send every time."""
    latest = store.load_latest(brand.slug) or {}
    products = [p for p in (latest.get("products") or {}).values() if isinstance(p, dict) and not p.get("excluded")]
    cats = {}
    for p in products:
        cat = p.get("category") or "other"
        cats.setdefault(cat, []).append(p)
    parts = [f"Brand: {brand.name} ({brand.domain})."]
    if cats:
        pieces = []
        for cat, plist in sorted(cats.items(), key=lambda kv: -len(kv[1])):
            lows = [price_range(p)[0] for p in plist if price_range(p)[0] is not None]
            highs = [price_range(p)[1] for p in plist if price_range(p)[1] is not None]
            span = f" ${min(lows):g}-${max(highs):g}" if lows else ""
            pieces.append(f"{len(plist)} {cat}{span}")
        parts.append("Catalogue: " + "; ".join(pieces) + ".")
        names = [p.get("title") for p in sorted(products, key=lambda p: -len(p.get("variants") or [])) if p.get("title")][:8]
        if names:
            parts.append("Example products: " + "; ".join(names) + ".")
    return " ".join(parts)


def _evidence(item, voice=None):
    """Measured facts about an item that the scoring and hook prompts may use: what yt-dlp read about the video, how it moves, and what people say about the same thing. '' when there are none (so an item without
    them is described exactly as before)."""
    bits = []
    line = VMETA.line(item.get("video_meta"))
    if line:
        bits.append(line)
    if item.get("pace"):
        bits.append(PACE.describe(item["pace"]))
    if voice:
        hit = VOICE.evidence_for(voice, f"{item.get('title', '')} {item.get('text', '')}", 1)
        if hit:
            bits.append(f"people say ({hit[0]['source']}, {hit[0]['weight']} engagement): \"{hit[0]['title'][:100]}\"")
    return "; ".join(bits)


def _item_line(item, voice=None):
    m = item["metrics"]
    facts = ", ".join(f"{k} {v}" for k, v in m.items())
    if item.get("media_format"):
        facts = (facts + ", " if facts else "") + f"ad format {item['media_format']}"
    extra = _evidence(item, voice)
    return (f'{item["id"]} [{item["kind"]}, {item["platform"]}] by {item["handle"] or "unknown"}: "{item["title"]}" - '
            f'{item["text"][:300]}' + (f" ({facts})" if facts else "") + (f" | measured: {extra}" if extra else ""))


def _voice_of(store, brand):
    """What audiences said, kept for this brand (contentintel/voice.py), or None."""
    try:
        data = store.read_extra(brand.slug, "voice")
    except Exception:                                                          # noqa: BLE001 - extra evidence never stops the bank
        return None
    if not (isinstance(data, dict) and data.get("items")):
        return None
    try:                                                                         # FOLLOW-UP 48: an item asked for ANOTHER brand is never this brand's audience voice (it fed `people_say` and the scoring prompt)
        from . import brand_guard as BG
        data, _gone = BG.quarantine_voice(brand.slug, data)
    except Exception as exc:                                                     # noqa: BLE001 - the guard never stops the bank
        print(f"{brand.slug}: note: the wrong-brand voice guard could not run ({type(exc).__name__}: {str(exc)[:120]}); the audience voice was used unchecked this run", flush=True)          # AUDIT-FIX L06: said, never swallowed
    return data if data.get("items") else None


def note_motion(bank, entries):
    """For each kept, scored item, the closest motion format from the prompt library (two shared words at least), kept as 'motion_idea' with its author and link; '' when nothing is close (not asked again). Items not yet
    given a mechanism or concept are left for a later run. Returns how many items got a format."""
    got = 0
    for item in bank["items"].values():
        if state_of(item) != "kept" or item.get("motion_idea") is not None or not (item.get("mechanism") or item.get("concept")):
            continue
        text = " ".join(str(item.get(k) or "") for k in ("mechanism", "concept", "visual_hook", "technique", "topic"))
        hit = MOTION.search(entries, text, 1)
        item["motion_idea"] = MOTION.line(hit[0])[:300] if hit else ""
        got += 1 if hit else 0
    return got


def _note_voice(bank, ids, voice):
    """Remember, on each item, the strongest thing people said about the same subject (shown in the sheet)."""
    for i in ids:
        item = bank["items"][i]
        hit = VOICE.evidence_for(voice, f"{item.get('title', '')} {item.get('text', '')}", 1) if voice else []
        if hit:
            item["people_say"] = f"{hit[0]['title'][:140]} ({hit[0]['source']}, {hit[0]['weight']} engagement)"


def _percent(value):
    return None if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100 else value


PROVEN_MIN_FIT = 50          # ...but only if it fits the brand: a long-running ad for something else is not a lesson for this brand
PROVEN_DAYS = 150            # an ad that has run this long (in a real category, not generic) is proof enough to keep, whatever its score
GENERIC_CAP = 45             # a generic item and an unrelated category are held under the usual minimum (50) however they are scored
OTHER_CAP = 45


def combined_score(fit, idea, generic, category):
    """The score code decides, not the model: the idea counts more than the fit, a generic item cannot reach the usual minimum, and an
    unrelated product category is held down however well it is made."""
    score = round(0.4 * fit + 0.6 * idea)
    if generic:
        score = min(score, GENERIC_CAP)
    if category == "other":
        score = min(score, OTHER_CAP)
    return score


def _id_lookup(wanted_ids):
    """{loose form: real id}: a model that answers 'ib-0341', ' IB-0341 ' or '0341' for IB-0341 is still understood (F18 N12: a whole batch of 8 came back with 'items' present and not one usable entry)."""
    table = {}
    for real in wanted_ids:
        text = str(real)
        table[text.strip().lower()] = real
        tail = text.rsplit("-", 1)[-1]
        if tail.isdigit():
            table.setdefault(tail.lstrip("0") or "0", real)
    return table


def _loose_id(value, table):
    key = str(value).strip().lower() if value is not None else ""
    return table.get(key) or table.get(key.rsplit("-", 1)[-1].lstrip("0") or "0") if key else None


def clean_scores(raw, wanted_ids, why=None):
    """The valid scores in a model's answer, {id: {relevance, fit, idea, generic, category, mechanism, concept, topic, summary, how_to_use,
    risk}}; anything malformed is left out. An answer with 'fit' and 'idea' is combined by combined_score; an older-style answer with only
    'relevance' is still accepted as it stands."""
    out = {}
    items = raw.get("items") if isinstance(raw, dict) else raw
    table = _id_lookup(wanted_ids)
    tally = why if why is not None else {}
    for entry in items if isinstance(items, list) else []:
        if not isinstance(entry, dict):
            tally["not an object"] = tally.get("not an object", 0) + 1
            continue
        sent = entry.get("id", entry.get("item_id", entry.get("idea_id")))
        real = sent if sent in wanted_ids else _loose_id(sent, table)
        if real is None or real not in wanted_ids:
            tally["unknown id"] = tally.get("unknown id", 0) + 1
            tally.setdefault("first_bad_id", str(sent)[:30])
            continue
        entry = dict(entry, id=real)
        texts = {k: _clip(entry.get(k), 240) for k in ("topic", "summary", "how_to_use", "risk")}
        if not texts["summary"]:
            texts["summary"] = texts["topic"] or _clip(entry.get("concept"), 240) or texts["how_to_use"]          # F20 N12: a model that scored the item but left 'summary' out (Collect #86: 6 of 8 from one batch) is read through its own topic, concept or how-to line instead of throwing the score away
        if not texts["summary"]:
            tally["no summary"] = tally.get("no summary", 0) + 1
            continue
        fit, idea = _percent(entry.get("fit")), _percent(entry.get("idea"))
        kind = str(entry.get("format") or "").strip().lower()
        channel = str(entry.get("channel") or "").strip().lower()
        extra = {"fit": None, "idea": None, "generic": False, "category": "", "mechanism": _clip(entry.get("mechanism"), 60),
                 "hook_line": _clip(entry.get("hook_line"), 160), "first_test": _clip(entry.get("first_test"), 200),
                 "audience": _clip(entry.get("audience"), 100), "channel": channel if channel in CHANNELS else "",
                 "concept": _clip(entry.get("concept"), 240), "format": kind if kind in ITEM_FORMATS else ""}
        if fit is not None and idea is not None:
            generic = entry.get("generic") is True or str(entry.get("generic")).strip().lower() in ("true", "yes")
            category = str(entry.get("category") or "").strip().lower()
            category = category if category in CATEGORIES else "adjacent"
            rel = combined_score(fit, idea, generic, category)
            extra.update({"fit": int(round(fit)), "idea": int(round(idea)), "generic": generic, "category": category})
        else:
            rel = _percent(entry.get("relevance"))
            if rel is None:
                tally["no fit/idea/relevance number"] = tally.get("no fit/idea/relevance number", 0) + 1
                continue
        out[entry["id"]] = {"relevance": int(round(rel)), **extra, **texts}
    return out


def _why_rejected(rejected):
    """', rejected: 8 unknown id (first: 'IB 341')': why the entries of an answer were refused, so the next run's summary names the cause."""
    parts = [f"{n} {why}" for why, n in rejected.items() if why != "first_bad_id"]
    if not parts:
        return ""
    return ", rejected: " + ", ".join(parts) + (f" (first id it sent: {rejected['first_bad_id']!r})" if rejected.get("first_bad_id") else "")


def _shape_of(raw):
    """What a scoring answer looked like, in a few words, so an unusable batch can be diagnosed from the run summary alone (F17 M3)."""
    if isinstance(raw, dict):
        items = raw.get("items")
        return f"an object with keys {sorted(raw)[:4]}" + (f" and {len(items)} item(s)" if isinstance(items, list) else "") if raw else "an EMPTY object"
    return f"a list of {len(raw)}" if isinstance(raw, list) else f"a {type(raw).__name__}"


def needs_scoring(item):
    """Not scored yet, or scored under an older rubric (so the bank is judged by one standard). Removed items are never scored again."""
    return item["state"] != "removed" and (item["score"] is None or item.get("scoring_version", 1) < SCORING_VERSION)


SLOW_SCORING_SECONDS = 30


SUSPECT_MIN_BATCH, SUSPECT_BELOW, SUSPECT_SHARE = 5, 30, 0.75                                     # FOLLOW-UP 50/51 D1: a batch of 5 or more with at least 75% of its scores under 30 gets one second opinion from a DIFFERENT provider (owner controls: score_suspect_min_batch, score_suspect_below, score_suspect_share)


def score_items(bank, ids, claude, brand, store, settings, budget, now, request=None, clock=time.monotonic):
    """Score unscored items in batches, most interesting first, within the call limits. Returns (scored count, lines)."""
    todo = [i for i in ids if needs_scoring(bank["items"][i])]
    todo.sort(key=lambda i: _interest(bank["items"][i]["metrics"]), reverse=True)
    todo.sort(key=lambda i: not link_expires_soon(bank["items"][i], now))                   # ANSWERS H14 (S03): an item whose picture link stops working within 3 days is scored first, so its file can be saved before the link expires
    context = brand_context(brand, store)
    voice = _voice_of(store, brand)
    voice_block = ("\nWhat audiences say right now (real posts, with engagement): " + " ".join(VOICE.prompt_lines(voice, 8).split("\n- ")).strip("- ")) if voice else ""
    ask = (f"\nRequest: {request['text']}" + (f" (occasion: {request['occasion']})" if request.get("occasion") else "")
           + (f"\nFormats wanted: {', '.join(request['formats'])}" if request.get("formats") else "")) if request else ""
    scorer = claude.for_job("idea_score") if callable(getattr(claude, "for_job", None)) else claude        # F17 M3: its own ranked lane, which requires a real items list
    scored, lines, calls, spent, slowest = 0, [], 0, 0.0, (0.0, "")
    second_done = False
    t_start = clock()
    for start in range(0, len(todo), settings.score_batch):
        if settings.max_scoring_seconds and clock() - t_start >= settings.max_scoring_seconds:
            lines.append(f"{len(todo) - start} item(s) left unscored: this run's scoring time limit ({settings.max_scoring_seconds}s per brand) is reached; they are scored first next run")
            break
        if calls >= settings.max_scoring_calls:
            lines.append(f"{len(todo) - start} item(s) left unscored: this run's limit of {settings.max_scoring_calls} scoring calls is reached")
            break
        claude_ok = budget.take()                                                              # F20 N12: the monthly Claude limit counts Claude calls ONLY. Collect #86 stopped Swoveralls' scoring on "the monthly Claude limit (300 calls)" although the free pool answers these batches first: every pool call had been counted against it
        can_pool = callable(getattr(claude, "for_job", None))                                  # a client with a free-pool lane can still answer when Claude's allowance is gone
        if not claude_ok and not can_pool:
            lines.append(f"{len(todo) - start} item(s) left unscored: the monthly {_stop_tail(budget)}")          # ANSWERS-13: which limit stopped it
            break
        routed = hasattr(claude, "allow_claude")
        if routed:
            claude.allow_claude = claude_ok
            claude.last_route = ""                                                             # so what answers THIS call is what is read afterwards
        batch = todo[start:start + settings.score_batch]
        calls += 1
        t_call = clock()
        echoed = voice_block and any(VOICE.evidence_for(voice, f"{bank['items'][i].get('title', '')} {bank['items'][i].get('text', '')}", 1) for i in batch)
        user = f"{context}{voice_block if echoed else ''}{ask}\n\nItems:\n" + "\n".join(_item_line(bank["items"][i], voice) for i in batch)          # the block is sent only when an item in this batch echoes it: otherwise the prompt is the old one
        try:
            raw = scorer.json_task(SCORE_SYSTEM, user, max_tokens=2500)
            rejected = {}
            got = clean_scores(raw, set(batch), rejected)
        except ProviderError as exc:
            if claude_ok and routed and not str(getattr(claude, "last_route", "")).startswith("claude"):
                budget.give_back()                                                             # Claude was never reached: not a Claude call
            lines.append(f"{len(batch)} item(s) not scored: {exc}")
            spent += clock() - t_call
            if not claude_ok:                                                                  # the pool had no usable answer and Claude's allowance is gone: the rest would fail the same way
                lines.append(f"{len(todo) - start - len(batch)} more item(s) left unscored: the free pool had no usable answer and the monthly Claude limit ({budget.cap} calls) is reached")
                break
            continue
        if claude_ok and routed and not str(getattr(claude, "last_route", "")).startswith("claude"):
            budget.give_back()                                                                 # the free pool answered: not a Claude call
        first_route = str(getattr(claude, "last_route", "") or "")
        for s_ in got.values():
            s_["route"] = first_route                                                           # who actually answered each item
        sus_min, sus_below, sus_share = int(getattr(settings, "score_suspect_min_batch", SUSPECT_MIN_BATCH)), float(getattr(settings, "score_suspect_below", SUSPECT_BELOW)), float(getattr(settings, "score_suspect_share", SUSPECT_SHARE * 100)) / 100
        if (not second_done and len(got) >= sus_min and sum(1 for s_ in got.values() if s_["relevance"] < sus_below) / len(got) >= sus_share and calls < settings.max_scoring_calls):
            second_done = True                                                                 # FOLLOW-UP 50/51 D1 (Collect #100: 15 of 16 new items scored under 30 by one small model, where #97 kept all 11): a batch that is almost all very low gets ONE second opinion from a DIFFERENT provider (the first provider is excluded from the lane for that call); the higher score per item is kept and each item records the route that gave the score it kept
            calls += 1
            first_provider = first_route.split("/", 1)[0] if "/" in first_route else ""
            try:
                if routed:
                    claude.last_route = ""
                    claude.exclude_providers = (first_provider,) if first_provider else ()
                raw2 = scorer.json_task(SCORE_SYSTEM, user, max_tokens=2500)
                got2 = clean_scores(raw2, set(batch), {})
            except ProviderError as exc:
                got2 = {}
                lines.append(f"scoring second opinion: asked for a batch of {len(got)} that scored almost all under {sus_below:g} (by {first_route or 'the pool'}), but a different provider could not be reached ({str(exc)[:80]}); the first answer stands")
            finally:
                if routed:
                    claude.exclude_providers = ()
            if got2:
                second_route = str(getattr(claude, "last_route", "") or "")
                raised = 0
                for idea_id, s2 in got2.items():
                    if idea_id in got and s2["relevance"] > got[idea_id]["relevance"]:
                        s2["route"] = second_route
                        got[idea_id] = s2
                        raised += 1
                same = bool(first_provider) and second_route.split("/", 1)[0] == first_provider
                lines.append(f"scoring second opinion: {len(got)} item(s) scored almost all under {sus_below:g} by {first_route or 'the pool'}; asked a different provider ({second_route or 'the pool'}" + ("; the same provider answered again because no other was usable" if same else "") + f"); the higher of the two scores was kept for {raised} item(s)")
        took = clock() - t_call
        spent += took
        if took > slowest[0]:
            slowest = (took, getattr(claude, "last_route", "") or "unknown")
        for idea_id, s in got.items():
            item = bank["items"][idea_id]
            item.update({"relevance": s["relevance"], "score": s["relevance"], "summary": s["summary"], "how_to_use": s["how_to_use"],
                         "risk": s["risk"], "scored_at": now, "model": getattr(claude, "model", ""), "fit": s["fit"], "idea": s["idea"],
                         "generic": s["generic"], "category": s["category"], "mechanism": s["mechanism"], "concept": s["concept"],
                         "format": s["format"], "scoring_version": SCORING_VERSION,
                         "scored_by": "AI: " + (str(s.get("route") or "") or str(getattr(claude, "last_route", "") or "") or str(getattr(claude, "model", "") or "route unknown"))})          # FOLLOW-UP 50 D1: who actually answered (the route), not the configured model
            if (request and s["format"] and s["format"] in (request.get("formats") or [])        # an item in a format the request asked for;
                    and not s["generic"] and s["category"] != "other"):                          # a generic or unrelated one never gets the boost
                item["score"] = item["relevance"] = min(100, item["score"] + FORMAT_BOOST)
            for key in ("hook_line", "first_test", "audience", "channel"):
                if s.get(key):
                    item[key] = s[key]
            if s["topic"] and not item["drive_folder_id"]:
                item["topic"] = s["topic"]
            scored += 1
        _note_voice(bank, list(got), voice)
        if len(got) < len(batch):
            lines.append(f"{len(batch) - len(got)} item(s) in a batch came back unusable and stay unscored ({_shape_of(raw)}{_why_rejected(rejected)}; answered by {getattr(claude, 'last_route', '') or 'unknown'})")
    if calls and spent >= SLOW_SCORING_SECONDS:                                                   # said only when it is worth reading: a quick run adds no line
        lines.append(f"scoring time: {calls} call(s), {spent:.0f}s in all ({spent / calls:.0f}s per call); the slowest took {slowest[0]:.0f}s (answered by {slowest[1]})")
    return scored, lines


# ---------------------------------------------------------------------------------------------------------------------
# keeping the bank clean: relevance, copies, the brand's own content, and the folders of what was removed
# ---------------------------------------------------------------------------------------------------------------------

def _remove(item, reason, duplicate_of=""):
    if item.get("rescued") or item.get("approved"):      # a person rescued it, or has it marked Use or Maybe now: nothing the tool does removes it
        return False
    item.update({"state": "removed", "removed_reason": reason, "duplicate_of": duplicate_of})
    return True


def is_proven(item):
    """A long-running ad: someone has kept paying for it for months, which is better evidence than any score. Not for a generic ad (a
    400-day discount code is persistent, not clever) nor for an unrelated category, and never for an item that has not been scored."""
    return ((item["metrics"].get("days_running") or 0) >= PROVEN_DAYS and not item.get("generic") and item.get("category") != "other"
            and item.get("score") is not None and (item.get("fit") is None or item["fit"] >= PROVEN_MIN_FIT))


def apply_relevance(bank, settings):
    """A scored item is kept if it scored at least the minimum and removed otherwise (so raising the minimum later tidies the bank).
    Returns how many were removed now."""
    removed = 0
    for item in bank["items"].values():
        if item["state"] == "removed" or item["score"] is None:
            continue
        if item["score"] >= settings.min_relevance or is_proven(item):             # a rescued item is protected inside _remove
            item["state"] = "kept"
        else:
            removed += 1 if _remove(item, f"not relevant enough (scored {item['score']}, the minimum is {settings.min_relevance})") else 0
    return removed


def tidy_skipped_brands(bank, skip_names):
    """Remove items from a brand the owner chose to skip (`benchmark_pages: {Name: skip}`), including ones collected before the choice.
    Names are compared the way benchmark names are, so 'Liquid Death' also matches 'liquid-death'. Returns how many were removed."""
    from .benchmarks import norm_name
    skip = {norm_name(n): n for n in skip_names if norm_name(n)}
    removed = 0
    for item in bank["items"].values():
        key = norm_name(item["handle"])
        if item["state"] != "removed" and key and key in skip:
            removed += 1 if _remove(item, f"from {skip[key]}, a brand you chose to skip") else 0
    return removed


def revive_relevant(bank, settings):
    """An item removed only for a low score comes back when the minimum is lowered to its score (a copy or the brand's own never does).
    Its Drive folder was trashed, so it gets a new one if its picture link still works. Returns how many came back."""
    back = 0
    for item in bank["items"].values():
        if (item["state"] == "removed" and item["score"] is not None and (item["score"] >= settings.min_relevance or is_proven(item))
                and item["removed_reason"].startswith("not relevant enough")):
            item.update({"state": "kept", "removed_reason": "", "removal_note": ""})
            back += 1
    return back


def relevance_bands(scores, minimum):
    """How far below the minimum the removed items scored, so the minimum can be chosen with the facts in front of you."""
    near = sum(1 for sc in scores if minimum - 10 <= sc < minimum)
    middle = sum(1 for sc in scores if minimum - 20 <= sc < minimum - 10)
    far = len(scores) - near - middle
    return (f"{len(scores)} item(s) were not relevant enough: {near} scored {max(0, minimum - 10)}-{minimum - 1}, "
            f"{middle} scored {max(0, minimum - 20)}-{max(0, minimum - 11)}, {far} scored lower. To keep more, lower ideabank.min_relevance in "
            f"research.yaml and run tidy again: items removed for a low score come back when they reach the new minimum")


def tidy_duplicates(bank):
    """Keep one original of every idea that appears more than once and remove the copies. Returns how many were removed."""
    groups = {}
    for item in bank["items"].values():
        if item["state"] != "removed" and item["fingerprint"]:
            groups.setdefault(item["fingerprint"], []).append(item)
    removed = 0
    for group in groups.values():
        if len(group) > 1:
            original = pick_original(group)
            for item in group:
                if item is not original:
                    removed += 1 if _remove(item, f"a copy of {original['id']}", original["id"]) else 0
    return removed


def tidy_own(bank, brand, own_pages, settings):
    """Remove items that turn out to be the brand's own content (a Meta page found later, say). Returns how many."""
    if not settings.skip_own_brand:
        return 0
    removed = 0
    for item in bank["items"].values():
        if item["state"] != "removed":
            why = own_reason(brand, own_pages, item)
            if why:
                removed += 1 if _remove(item, f"the brand's own content: {why}") else 0
    return removed


def trash_folders(bank, drive):
    """Move the Drive folders of removed items to the trash. A folder that cannot be moved (the service account lacks the Content manager
    role) is noted on its item and tried again next run. Returns (moved, lines)."""
    moved, stuck, reason = 0, [], ""
    for item in bank["items"].values():
        if item["state"] != "removed" or not item["drive_folder_id"]:
            continue
        try:
            drive.trash(item["drive_folder_id"])
        except DriveError as exc:
            item["removal_note"], reason = f"the folder could not be moved to the trash: {exc}", str(exc)
            stuck.append(item_folder_name(item["id"], item["topic"]))
            continue
        item.update({"trashed_folder": item["drive_folder_id"], "trashed_assets": item["assets"],        # remembered, so a rescue can take them back
                     "drive_folder_id": "", "drive_folder_url": "", "assets": [], "removal_note": ""})
        moved += 1
    lines = []
    if stuck:
        lines.append(f"{len(stuck)} folder(s) of removed items could not be moved to the Drive trash ({reason}) Give the service account the Content "
                     f"manager role in the Shared Drive, or delete them by hand: {'; '.join(stuck[:6])}" + (" ..." if len(stuck) > 6 else ""))
    return moved, lines


# ---------------------------------------------------------------------------------------------------------------------
# the sheet
# ---------------------------------------------------------------------------------------------------------------------

# ---------------------------------------------------------------------------------------------------------------------
# new in this round: one technique, at most twice; what a reviewer needs to act; what the picture shows; thumbnails; rescue
# ---------------------------------------------------------------------------------------------------------------------

TECHNIQUE_SYSTEM = (
    "You group advertising and social ideas by the technique they use, for a creative team that wants variety. Two items belong in one group "
    "when re-made they would be the same ad: the same hook structure, format or story shape (for example 'a gift guide sorted by type of "
    "person', 'a reaction clip to opening a gift', 'a before and after', 'a blind taste test'), even if the products differ. Items that merely "
    "share a topic or a product are NOT the same technique. Reply with JSON only: {\"groups\": [{\"technique\": \"2 to 5 words\", "
    "\"ids\": [\"IB-0001\", \"IB-0002\"]}]}. Only groups of two or more; each id in at most one group; leave out items that stand alone.")
ENRICH_SYSTEM = (
    "You help a creative team act on an idea they already like. For each numbered item, give four short, concrete fields for THIS brand. "
    "'hook_line' (under 20 words): the first line or first visual to open our version with. 'first_test' (under 25 words): the cheapest first "
    "test: what to make, who sees it, what to measure. 'audience' (under 12 words): who it is for. 'channel': one of paid social, organic "
    "social, creator, email, site, mixed. Use only the brand context and the item; never invent numbers, quotes or results. Reply with JSON "
    "only: {\"items\": [{\"id\": \"IB-0001\", \"hook_line\": \"\", \"first_test\": \"\", \"audience\": \"\", \"channel\": \"\"}]}.")
LOOKS = ("ugc", "polished", "ai-generated", "screenshot", "graphic", "photo", "unclear")
VISION_SYSTEM = (
    "You are a creative director looking at saved pictures from ads and social posts (a video appears as one frame). For each picture, in the "
    "order given, say what a viewer sees. 'visual_hook' (under 25 words): what is on screen and what text it carries in the first second. "
    "'look': ugc (shot by an everyday person on a phone), polished (studio or agency production), ai-generated (it looks rendered or made by "
    "AI: unnatural skin or hands, warped text, a plastic finish), screenshot, graphic (type or illustration on a plain ground), photo, or "
    "unclear. 'quality': good, ok or poor for judging the creative. Say what you can see, not what you guess. Reply with JSON only: "
    "{\"items\": [{\"id\": \"IB-0001\", \"visual_hook\": \"\", \"look\": \"\", \"quality\": \"\"}]}.")


def _compact(item):
    return f"{item['id']}: technique: {item.get('mechanism') or '-'}; idea: {item.get('concept') or item.get('summary') or '-'}; format: {item.get('format') or '-'}; score {item.get('score')}"


def clean_groups(raw, valid_ids):
    """[(technique, [ids])] from a model's answer: only ids that exist, only groups of two or more, each id once."""
    out, used = [], set()
    groups = raw.get("groups") if isinstance(raw, dict) else raw
    for entry in groups if isinstance(groups, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("ids"), list):
            continue
        ids = []
        for i in entry["ids"]:
            if i in valid_ids and i not in used and i not in ids:
                ids.append(i)
        if len(ids) >= 2:
            used.update(ids)
            out.append((_clip(entry.get("technique"), 60) or "same technique", ids))
    return out


def group_techniques(bank, claude, settings, budget):
    """Keep each technique to its best `max_per_technique` ideas (one Claude call). The rest are removed with the reason and the better ideas
    named, so a person can see them on the Rejected tab and rescue any. A proven long-running ad outranks a higher score. Returns (removed, lines)."""
    if not settings.max_per_technique or claude is None or budget is None:
        return 0, []
    kept = [it for it in bank["items"].values() if state_of(it) == "kept" and (it.get("mechanism") or it.get("concept"))]
    if len(kept) < 3:
        return 0, []
    kept.sort(key=lambda it: (it["score"] or 0), reverse=True)
    kept = kept[:150]
    if not budget.take():
        return 0, [f"techniques not compared: {_stop_why(budget)}"]          # ANSWERS-13
    try:
        groups = clean_groups(claude.json_task(TECHNIQUE_SYSTEM, "Items:\n" + "\n".join(_compact(it) for it in kept), max_tokens=2500), {it["id"] for it in kept})
    except ProviderError as exc:
        return 0, [f"techniques not compared: {exc}"]
    removed, lines = 0, []
    for name, ids in groups:
        items = [bank["items"][i] for i in ids]
        items.sort(key=lambda it: (bool(it.get("rescued") or it.get("approved")), is_proven(it), it["score"] or 0, it["metrics"].get("days_running") or 0), reverse=True)
        best = items[:settings.max_per_technique]
        for it in best:
            it["technique"] = name
        names = ", ".join(it["id"] for it in best)
        for it in items[settings.max_per_technique:]:
            if _remove(it, f"another idea with the same technique ({name}) scored higher: {names}", best[0]["id"]):
                removed += 1
    if removed:
        lines.append(f"{removed} item(s) removed: the same technique as {settings.max_per_technique} better idea(s) (see the Rejected tab to rescue any)")
    return removed, lines


def clean_enrichment(raw, wanted):
    out = {}
    items = raw.get("items") if isinstance(raw, dict) else raw
    for entry in items if isinstance(items, list) else []:
        if not isinstance(entry, dict) or entry.get("id") not in wanted:
            continue
        channel = str(entry.get("channel") or "").strip().lower()
        got = {"hook_line": _clip(entry.get("hook_line"), 160), "first_test": _clip(entry.get("first_test"), 200), "audience": _clip(entry.get("audience"), 100),
               "channel": channel if channel in CHANNELS else ""}
        if got["hook_line"] or got["first_test"]:
            out[entry["id"]] = got
    return out


def needs_enrichment(item):
    return state_of(item) == "kept" and not item.get("hook_line") and not item.get("first_test") and bool(item.get("summary") or item.get("concept"))


def enrich_items(bank, claude, brand, store, settings, budget):
    """Give kept items that were scored before these fields existed their hook line, first test, audience and channel, without touching their
    scores. Returns (filled, lines)."""
    todo = [i for i, it in bank["items"].items() if needs_enrichment(it)]
    todo.sort(key=lambda i: bank["items"][i]["score"] or 0, reverse=True)
    if not todo or claude is None or budget is None or not settings.enrich_calls_per_run:
        return 0, []
    context, filled, lines, calls = brand_context(brand, store), 0, [], 0
    voice = _voice_of(store, brand)
    for start in range(0, len(todo), settings.enrich_batch):
        if calls >= settings.enrich_calls_per_run:
            lines.append(f"{len(todo) - start} item(s) wait for their hook line and first test: this run's limit of {settings.enrich_calls_per_run} calls is reached")
            break
        if not budget.take():
            lines.append(f"{len(todo) - start} item(s) wait for their hook line and first test: {_stop_why(budget)}")          # ANSWERS-13
            break
        calls += 1
        batch = todo[start:start + settings.enrich_batch]
        user = f"{context}\n\nItems:\n" + "\n".join(_item_line(bank["items"][i], voice) for i in batch)
        try:
            got = clean_enrichment(claude.json_task(ENRICH_SYSTEM, user, max_tokens=2500), set(batch))
        except ProviderError as exc:
            lines.append(f"{len(batch)} item(s) got no hook line: {exc}")
            continue
        for idea_id, fields in got.items():
            bank["items"][idea_id].update({k: v for k, v in fields.items() if v})
            filled += 1
    return filled, lines


def clean_visuals(raw, wanted):
    """{id: visual} from a picture review's answer. ANSWERS M12 (Pool retest #22: glm-4.6v-flash answered the one probe picture with the PROMPT'S example id 'IB-0001' instead of 'p1', so a usable review
    scored 0; a real batch answered the same way would lose every picture): when `wanted` is the ordered list of the pictures sent and NONE of the answer's ids is one of them, but it holds exactly one entry
    per picture, the entries are matched to the pictures in the order given (the prompt asks for that order). A set of ids keeps the old rule; a partial id match is never reordered."""
    out = {}
    items = raw.get("items") if isinstance(raw, dict) else raw
    items = items if isinstance(items, list) else []
    if isinstance(wanted, (list, tuple)):
        entries = [e for e in items if isinstance(e, dict)]
        if entries and len(entries) == len(wanted) and not any(e.get("id") in wanted for e in entries):
            items = [{**e, "id": w} for e, w in zip(entries, wanted)]
    for entry in items:
        if not isinstance(entry, dict) or entry.get("id") not in wanted:
            continue
        look = str(entry.get("look") or "").strip().lower().replace(" ", "-")
        look = "ai-generated" if look in ("ai", "ai-rendered", "ai-made") else look
        quality = str(entry.get("quality") or "").strip().lower()
        hook = _clip(entry.get("visual_hook"), 200)
        if hook:
            out[entry["id"]] = {"visual_hook": hook, "look": look if look in LOOKS else "unclear", "visual_quality": quality if quality in ("good", "ok", "poor") else ""}
    return out


def vision_candidates(bank, settings):
    return [i for i, it in bank["items"].items() if state_of(it) == "kept" and it["assets"] and not it.get("visual_hook") and it.get("visual_tries", 0) < 2]


def visual_skip_reason(bank, claude, settings, budget):
    """ANSWERS H11 (Collect #133 printed no picture-review line at all, so Muse could not tell how many were looked at, by whom, or why none): why review_visuals looked at nothing, in plain words ('' when it would run)."""
    if not settings.vision or not settings.vision_calls_per_run:
        return "the picture look is switched off in the settings (vision / vision_calls_per_run)"
    if claude is None or budget is None or not hasattr(claude, "json_task_with_images"):
        return "no picture-capable model client in this run"
    if not vision_candidates(bank, settings):
        return "no saved picture waits for a look (every saved picture was looked at already, or none was saved)"
    return ""


def review_visuals(bank, claude, settings, budget, load_picture):
    """Let Claude look at the saved pictures (a frame of each video) and say what the viewer sees, whether it looks AI-made, and whether it is
    good enough to judge. `load_picture(item)` returns (media_type, bytes) or None. An item the picture shows to be AI-made is labelled `ai`
    (the text alone never could). Returns (reviewed, lines)."""
    todo = vision_candidates(bank, settings)
    if not todo or claude is None or budget is None or not settings.vision or not settings.vision_calls_per_run or not hasattr(claude, "json_task_with_images"):
        return 0, []
    todo.sort(key=lambda i: bank["items"][i]["score"] or 0, reverse=True)
    done, lines, calls = 0, [], 0
    for start in range(0, len(todo), settings.vision_batch):
        if calls >= settings.vision_calls_per_run:
            lines.append(f"{len(todo) - start} item(s) wait for a look at their picture: this run's limit of {settings.vision_calls_per_run} calls is reached")
            break
        batch, pictures = [], []
        for idea_id in todo[start:start + settings.vision_batch]:
            item = bank["items"][idea_id]
            item["visual_tries"] += 1
            try:
                loaded = load_picture(item)
            except Exception:                                                   # a file that cannot be fetched is skipped, not a crash
                loaded = None
            if loaded:
                batch.append(idea_id)
                pictures.append(loaded)
        if not batch:
            continue
        claude_ok = budget.take()
        pooled = hasattr(claude, "allow_claude")                                            # AUDIT-FIX C22: a routed client asks the free pool's vision models first, so the month's Claude count is no reason to stop
        if not claude_ok and not pooled:
            lines.append(f"{len(todo) - start} item(s) wait for a look at their picture: {_stop_why(budget)}")          # ANSWERS-13
            break
        if pooled:
            claude.allow_claude = claude_ok                                                 # Claude only while its allowance lasts; the pool either way
            claude.last_route = ""
        calls += 1
        listing = "\n".join(f"Picture {n}: {i} (the ad says: {_clip(bank['items'][i]['title'] or bank['items'][i]['text'], 120) or 'nothing'})" for n, i in enumerate(batch, 1))
        try:
            got = clean_visuals(claude.json_task_with_images(VISION_SYSTEM, f"The pictures, in order:\n{listing}", pictures, max_tokens=1800), list(batch))          # ANSWERS M12: the order, so an answer with the prompt's example ids is matched by position
        except ProviderError as exc:
            if claude_ok and pooled and not str(getattr(claude, "last_route", "")).startswith("claude"):
                budget.give_back()                                                          # Claude was never reached: not a Claude call
            lines.append(f"{len(batch)} picture(s) not reviewed: {exc}")
            if not claude_ok:
                lines.append(f"{len(todo) - start - len(batch)} more item(s) wait for a look at their picture: the free pool had no usable answer and the monthly Claude limit ({budget.cap} calls) is reached")
                break
            continue
        if claude_ok and pooled and not str(getattr(claude, "last_route", "")).startswith("claude"):
            budget.give_back()                                                              # the free pool answered: not a Claude call
        for idea_id, v in got.items():
            item = bank["items"][idea_id]
            item.update(v)
            if v["look"] == "ai-generated" and item.get("format") != "ai":
                item["format"] = "ai"                                         # seen in the picture itself
            done += 1
    return done, lines


def load_picture_from_drive(drive, max_bytes=20 * 1024 * 1024):
    """A function for review_visuals: the first picture of an item from Drive, shrunk to a size Claude can read; for a video, one frame."""
    def load(item):
        asset = next((a for a in item["assets"] if a.get("kind") == "image"), None) or next((a for a in item["assets"] if a.get("kind") == "video"), None)
        if not asset or asset.get("bytes", 0) > max_bytes:
            return None
        data = drive.download(asset["drive_id"])
        if asset["kind"] == "video":
            data = mediacheck.extract_frame(data)
            if not data:
                return None
        return _shrunk(data)
    return load


def _shrunk(data, longest=1200):
    """JPEG bytes no longer than `longest` pixels (Pillow), or the picture as it is when it cannot be shrunk."""
    kind = mediacheck.sniff(data)
    if mediacheck.Image is None or not kind[0]:
        return (kind[1] or "image/jpeg", data)
    import io
    im = mediacheck.Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((longest, longest))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return "image/jpeg", out.getvalue()


def tiktok_cover(url, get):
    """The thumbnail address TikTok itself gives for a video page (its public oEmbed), or ''."""
    try:
        resp = get("https://www.tiktok.com/oembed", params={"url": url}, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code >= 400:
            return ""
        thumb = (resp.json() or {}).get("thumbnail_url") or ""
    except Exception:
        return ""
    return thumb if str(thumb).startswith("https://") else ""


def resolve_covers(bank, get, settings):
    """A kept TikTok video page with no picture (a web search result has none from the collectors); ask TikTok for its thumbnail so there is something to save.
    Returns (found, lines)."""
    found, asked = 0, 0
    refreshed, stale = 0, 0
    for item in bank["items"].values():
        if cover_link_stale(item):                                                           # AUDIT-FIX S03: an expired or refused TikTok picture link is queued for a fresh one, not given up
            if asked >= settings.cover_lookups_per_run:
                stale += 1
                continue
            asked += 1
            item["link_refreshes"] = item.get("link_refreshes", 0) + 1
            thumb = tiktok_cover(item["url"], get)
            if thumb and thumb != item["media_url"]:
                item.update({"media_url": thumb, "media_role": "cover", "asset_tries": 0, "asset_note": ""})
                refreshed += 1
            continue
        if (state_of(item) != "kept" or item["media_url"] or item["assets"] or "tiktok.com" not in item["url"]
                or not video_page(item) or item.get("asset_tries", 0) >= ASSET_TRIES):
            continue
        if asked >= settings.cover_lookups_per_run:
            break
        asked += 1
        thumb = tiktok_cover(item["url"], get)
        if thumb:
            item.update({"media_url": thumb, "media_role": "cover"})
            found += 1
    lines = [f"{found} TikTok thumbnail(s) found for web results that had no picture"] if found else []
    if refreshed:
        lines.append(f"{refreshed} TikTok picture link(s) that had expired or been refused were refreshed from TikTok, so their files can be saved")
    if stale:
        lines.append(f"{stale} more expired TikTok picture link(s) wait for the next run (limit {settings.cover_lookups_per_run} lookups a run)")
    return found + refreshed, lines


def cover_link_stale(item):
    """AUDIT-FIX S03: a kept TikTok video item with no saved file whose picture link expired or was refused (TikTok's picture links stop working after a while, the post's own thumbnail is fresh): asked again
    through TikTok's oEmbed thumbnail, at most twice per item (the same limit as the Meta link refresh)."""
    note = str(item.get("asset_note") or "")
    return (state_of(item) == "kept" and bool(item.get("media_url")) and not item.get("assets") and "tiktok.com" in str(item.get("url") or "") and video_page(item)
            and item.get("link_refreshes", 0) < 2 and any(word in note for word in ("expired", "the site answered 4")))


REJECTED_COLUMNS = ["idea_id", "platform", "title", "handle", "url", "score", "fit", "idea", "format", "mechanism", "concept", "removed_reason", "duplicate_of",
                    "days_running", "likes", "views", "preview"]


def rejected_rows(bank, limit=500):
    """The removed items, newest first, with the reason each was removed, so a person can check the tool's judgement and rescue any."""
    rows = {}
    for idea_id, item in sorted(bank["items"].items(), reverse=True):
        if item["state"] != "removed" or len(rows) >= limit:
            continue
        m = item["metrics"]
        rows[idea_id] = {"idea_id": idea_id, "platform": item["platform"], "title": item["title"], "handle": item["handle"], "url": item["url"],
                         "score": "" if item["score"] is None else item["score"], "fit": "" if item.get("fit") is None else item["fit"],
                         "idea": "" if item.get("idea") is None else item["idea"], "format": item.get("format", ""), "mechanism": item.get("mechanism", ""),
                         "concept": item.get("concept", ""), "removed_reason": item["removed_reason"], "duplicate_of": item["duplicate_of"],
                         "days_running": m.get("days_running", ""), "likes": m.get("likes", ""), "views": m.get("views", ""), "preview": preview_label(item)}
    return rows


def read_rescues(worksheet):
    """The ids a person marked Use or Maybe in the Rescue column of the Rejected tab."""
    values = worksheet.get_all_values()
    if not values:
        return []
    header = [str(h).strip().lower() for h in values[0]]
    if "idea_id" not in header or "rescue" not in header:
        return []
    i_id, i_res = header.index("idea_id"), header.index("rescue")
    out = []
    for row in values[1:]:
        idea_id = str(row[i_id]).strip() if len(row) > i_id else ""
        if re.fullmatch(r"IB-\d{4,}", idea_id) and normalise_decision(row[i_res] if len(row) > i_res else "") in ("use", "maybe"):
            out.append(idea_id)
    return out


def rescue_items(bank, ids, drive=None):
    """Bring back removed items a person rescued. They stay kept whatever any later tidy-up decides. Their Drive folder is taken out of the trash
    if it still can be. Returns (rescued, lines)."""
    rescued, lines = 0, []
    for idea_id in ids:
        item = bank["items"].get(idea_id)
        if not item or item["state"] != "removed":
            continue
        item.update({"state": "kept", "rescued": True, "removed_reason": "", "duplicate_of": "", "removal_note": ""})
        if item["score"] is None:
            item["score"] = 0
        folder = item.get("drive_folder_id") or item.get("trashed_folder") or ""
        assets = item["assets"] or item.get("trashed_assets") or []
        gone = {"drive_folder_id": "", "drive_folder_url": "", "assets": [], "asset_tries": 0}
        if folder and drive is not None:
            try:
                drive.restore(folder)
                item.update({"drive_folder_id": folder, "drive_folder_url": folder_url(folder), "assets": assets})
            except DriveError:                                   # past the 30 days in the trash, or removed by hand: the files are saved afresh
                item.update(gone)
        elif folder:
            item.update(gone)
        item.pop("trashed_folder", None)
        item.pop("trashed_assets", None)
        rescued += 1
    if rescued:
        lines.append(f"{rescued} item(s) rescued from the Rejected tab and kept")
    return rescued, lines


IDEABANK_COLUMNS = ["idea_id", "kind", "platform", "title", "handle", "url", "posted_at", "score", "fit", "idea", "format", "mechanism", "technique", "concept",
                    "summary", "how_to_use", "hook_line", "first_test", "audience", "channel", "risk", "topic", "region", "request_id", "likes", "comments", "shares", "views", "days_running",
                    "signal", "preview", "visual_hook", "look", "outlier", "sound", "pace", "people_say", "motion_idea", "drive_folder", "assets", "asset_note", "added_at", "scored_at", "method", "scored_by",
                    "priority", "relevance_score", "resonance_score", "source_method", "lane", "adaptation_note"]       # FOLLOW-UP 58: appended at the END so every existing column and the owner's Decision column stay where they are


def _num_or_blank(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else ""


def source_method(item):
    """Which collection method produced the item: 'AI' (the secondary scout/intake) or 'Primary' (the existing collectors). Labelled on every row so the Sheet can be filtered and rolled up by method."""
    if item.get("ai_secondary") or item.get("lane") or item.get("explore") or item.get("wildcard") or str(item.get("origin", "")).lower().startswith("ai") or item.get("resonance_score") is not None:
        return "AI"
    return "Primary"


def rank_kept(bank, decisions=None):
    """FOLLOW-UP 60 item 3 (Stage 6 learning wired into ORDER): the kept items of one brand in the order they are worth the owner's time. Base = the item's own score; +10 when its mechanism is one the owner marked Use
    (or approved) on other items of this brand, -10 when it is one the owner set aside; +5 per 20 points of resonance (the engagement proxy, 0 when unknown). Items the owner already decided are listed last
    (nothing is waiting on them). Returns {idea_id: (rank, label)}; rank 1 is first. A pure ordering and a label: no item is removed or changed, and the owner's Decision is only READ."""
    decisions = decisions or {}
    kept = {i: it for i, it in bank["items"].items() if state_of(it) == "kept"}
    mech = lambda it: _norm(it.get("mechanism") or it.get("hook_type"))                                  # noqa: E731
    liked, disliked = {}, {}
    for i, it in kept.items():
        d = str(decisions.get(i, "")).lower()
        if mech(it) and d in ("use", "approve", "approved"):
            liked[mech(it)] = liked.get(mech(it), 0) + 1
        elif mech(it) and d in ("skip", "reject", "rejected", "remove"):
            disliked[mech(it)] = disliked.get(mech(it), 0) + 1
    scored = {}
    for i, it in kept.items():
        d = str(decisions.get(i, "")).lower()
        decided = d in ("use", "approve", "approved", "skip", "reject", "rejected", "remove", "maybe")
        base, why = float(it.get("score") or 0), []
        if mech(it) in liked:
            base += 10
            why.append(f"mechanism '{mech(it)}' is one you marked Use")
        if mech(it) in disliked and mech(it) not in liked:
            base -= 10
            why.append(f"mechanism '{mech(it)}' is one you set aside")
        res = it.get("resonance_score")
        if isinstance(res, (int, float)) and not isinstance(res, bool):
            base += 5 * (float(res) / 20.0)
            why.append(f"resonance {int(res)}")
        scored[i] = (decided, -base, i, "decided: " + d if decided else ("; ".join(why) or "by score"))
    out = {}
    for rank, i in enumerate(sorted(scored, key=lambda k: scored[k][:3]), start=1):
        out[i] = (rank, scored[i][3])
    return out


def sheet_rows(bank, decisions=None):
    rows = {}
    ranks = rank_kept(bank, decisions)
    order = sorted(bank["items"], key=lambda i: ranks.get(i, (10 ** 9, ""))[0])                    # ranked order: new rows are appended in it; rows already in the Sheet never move
    for idea_id in order:
        item = bank["items"][idea_id]
        if state_of(item) != "kept":                    # waiting to be scored, or removed: not shown
            continue
        m = item["metrics"]
        rows[idea_id] = {"idea_id": idea_id, "kind": item["kind"], "platform": item["platform"], "title": item["title"],
                         "handle": item["handle"], "url": item["url"], "posted_at": item["posted_at"],
                         "score": item["score"], "fit": "" if item.get("fit") is None else item["fit"],
                         "idea": "" if item.get("idea") is None else item["idea"], "format": item.get("format", ""), "mechanism": item.get("mechanism", ""),
                         "technique": item.get("technique", ""), "concept": item.get("concept", ""), "summary": item["summary"],
                         "how_to_use": item["how_to_use"], "hook_line": item.get("hook_line", ""), "first_test": item.get("first_test", ""),
                         "audience": item.get("audience", ""), "channel": item.get("channel", ""), "risk": item["risk"], "topic": item["topic"], "region": item["region"],
                         "request_id": item["request_id"], "likes": m.get("likes", ""), "comments": m.get("comments", ""),
                         "shares": m.get("shares", ""), "views": m.get("views", ""), "days_running": m.get("days_running", ""),
                         "signal": m.get("signal", ""), "preview": preview_label(item),
                         "visual_hook": item.get("visual_hook", ""), "look": item.get("look", ""),
                         "outlier": m.get("outlier", ""), "sound": (item.get("video_meta") or {}).get("music", ""), "pace": PACE.describe(item.get("pace")), "people_say": item.get("people_say", ""), "motion_idea": item.get("motion_idea", ""),
                         "drive_folder": item["drive_folder_url"], "assets": len(item["assets"]),
                         "asset_note": item["asset_note"], "added_at": item["added_at"], "scored_at": item["scored_at"],
                         "method": item.get("method") or method_label(item.get("platform", ""), None, item) + " (earlier run: route not recorded)",
                         "scored_by": item.get("scored_by") or ("AI scoring (route not recorded)" if item.get("scored_at") else ""),
                         "priority": f"{ranks[idea_id][0]} ({ranks[idea_id][1]})", "relevance_score": _num_or_blank(item.get("relevance_score", item.get("fit"))), "resonance_score": _num_or_blank(item.get("resonance_score")),
                         "source_method": source_method(item), "lane": item.get("lane_class") or item.get("lane", "") or "", "adaptation_note": item.get("adaptation_note", "") or ""}
    return rows


def normalise_decision(text):
    """'use', 'maybe', 'skip' or '' from whatever a person typed in the Decision column."""
    word = str(text or "").strip().lower()
    if word in DECISION_USE:
        return "use"
    if word in DECISION_MAYBE:
        return "maybe"
    if word in DECISION_SKIP:
        return "skip"
    return ""


def read_decisions(worksheet, call=None):
    """{idea_id: {"decision": use|maybe|skip|"", "notes": text}} from the Idea Bank tab. The tool never writes these columns.
    call: the Sheets retry wrapper (FOLLOW-UP 33: Brief #39 read the tab with no retry, hit Google's per-minute READ quota (429) and went on with no Decisions)."""
    values = call(worksheet.get_all_values) if call else worksheet.get_all_values()
    if not values:
        return {}
    header = [str(h).strip().lower() for h in values[0]]
    dec_cols = [n for n, h in enumerate(header) if h.startswith("decision")]                # AUDIT-FIX S02: a header renamed 'Decision (Use/Maybe/Skip)' is still the Decision column, as everywhere else in sheets.py (an exact match failed every Brief)
    if "idea_id" not in header or not dec_cols:
        raise IdeaBankError("the Idea Bank tab has no idea_id and Decision columns; run the Sheets update first")
    i_id, i_dec = header.index("idea_id"), (header.index("decision") if "decision" in header else dec_cols[0])
    i_notes = header.index("notes") if "notes" in header else None
    i_by = header.index("decided by") if "decided by" in header else None                  # ANSWERS-5: who decided (a person's name, or 'AI: <provider/model>'), read only when the tab has the column
    out = {}
    for row in values[1:]:
        idea_id = str(row[i_id]).strip() if len(row) > i_id else ""
        if re.fullmatch(r"IB-\d{4,}", idea_id):
            out[idea_id] = {"decision": normalise_decision(row[i_dec] if len(row) > i_dec else ""),
                            "notes": str(row[i_notes]).strip() if i_notes is not None and len(row) > i_notes else ""}
            by = str(row[i_by] or "").strip() if i_by is not None and len(row) > i_by else ""
            if by:
                out[idea_id]["decided_by"] = by                                                    # ANSWERS-5: only when someone filled it, so a read without names is exactly as before
    return out


# ---------------------------------------------------------------------------------------------------------------------
# one run
# ---------------------------------------------------------------------------------------------------------------------

def _counts(bank):
    out = {"new": 0, "kept": 0, "removed": 0}
    for item in bank["items"].values():
        out[state_of(item)] += 1
    return out


class _Phases:
    """Says, as it happens, which phase of the Idea Bank run is under way and how long the last one took, and keeps the total per phase for the summary line. The 81 minute Collect #70 had a 42 minute Idea Bank step that printed nothing until it ended."""

    def __init__(self, slug, out=None, clock=None):
        import time
        self.slug, self.out, self.clock = slug, out or (lambda message: print(message, flush=True)), clock or time.monotonic
        self.start = self.last = self.clock()
        self.spent = []

    def mark(self, label, detail=""):
        now = self.clock()
        took = now - self.last
        self.last = now
        self.spent.append((label, took))
        self.out(f"{self.slug}: [{now - self.start:.0f}s] {label} done in {took:.0f}s" + (f" ({detail})" if detail else ""))

    def line(self, paused=0.0):
        slow = sorted(self.spent, key=lambda x: -x[1])[:5]
        return (f"{self.slug}: time by phase (slowest first): " + ", ".join(f"{label} {took:.0f}s" for label, took in slow if took >= 1)
                + f"; total {self.last - self.start:.0f}s" + (f", of which {paused:.0f}s were the deliberate pauses between video downloads (the pace set in research.yaml)" if paused >= 1 else ""))


def method_group(item):
    """The proper name of the method that found an item, without the search terms: 'collector: tiktok via apify:clockworks/tiktok-scraper', 'web search (Research tab result)', 'AI scout angle: ...', or 'route not recorded' for an item from before the label existed."""
    m = " ".join(str(item.get("method") or "").split()).split(" (found by:")[0]
    return m or "route not recorded (item from before the method label)"


def method_line(slug, bank, ids_before):
    """FOLLOW-UP 51 (Harish, 2026-12-15): the run summary counts what came in BY METHOD, with the method's own name, for the other (collector / archive / search) methods and the AI-found ones (AI scout angles) separately, and says who scored them. Every item taken in is counted exactly once."""
    items = bank["items"]
    taken = [items[i] for i in items if i not in ids_before]
    by, ai = {}, {}
    for it in taken:
        g = method_group(it)
        row = by.setdefault(g, [0, 0])
        row[0] += 1
        row[1] += 1 if state_of(it) == "kept" else 0
        if g.startswith("AI"):
            ai[g] = ai.get(g, 0) + 1
    scored = {}
    for it in taken:
        k = str(it.get("scored_by") or "not scored this run")
        scored[k] = scored.get(k, 0) + 1
    methods = "; ".join(f"{g}: {n} taken in, {k} kept" for g, (n, k) in sorted(by.items(), key=lambda x: -x[1][0])) or "nothing was taken in"
    non_ai = sum(n for g, (n, _k) in by.items() if not g.startswith("AI"))
    return (f"{slug}: by method: {len(taken)} taken in this run = {non_ai} by the collectors and other fixed methods + {sum(ai.values())} found by AI (the AI scout's references are added by the Inspiration step); {methods}; scored by: "
            + ("; ".join(f"{k} {n}" for k, n in sorted(scored.items(), key=lambda x: -x[1])) or "nothing scored"))


def _ledger_line(slug, bank, ids_before, kept_before, after):
    """One line that makes the kept count ADD UP: kept before + what is kept now that was not (taken in this run, or brought back / judged again) - what is no longer kept (and why) = kept now; and what became of every item taken in. 'Taken in' alone is not 'kept': a new item waits to be scored (it is not shown), may be removed as a copy or as not relevant enough, and a kept item can be removed later in the same run (a copy, a very same file, a lower score). The first Collect runs printed '16 taken in, 0 removed' while the sheets did not grow."""
    items = bank["items"]
    kept_now = {i for i, it in items.items() if state_of(it) == "kept"}
    gained, lost = kept_now - kept_before, kept_before - kept_now
    intake = set(items) - ids_before
    intake_kept = intake & kept_now
    intake_removed = {i for i in intake if items[i]["state"] == "removed"}
    intake_waiting = {i for i in intake if state_of(items[i]) == "new"}
    why = {}
    for i in lost:
        reason = (items[i].get("removed_reason") or "no longer kept") if items[i]["state"] == "removed" else "no longer kept"
        key = reason.split(" (")[0][:40]
        why[key] = why.get(key, 0) + 1
    return (f"{slug}: ledger: kept {len(kept_before)} -> {after['kept']} = {len(kept_before)} + {len(gained)} now kept ({len(intake_kept)} taken in this run, {len(gained) - len(intake_kept)} brought back or judged again) - {len(lost)} no longer kept"
            + (f" ({'; '.join(f'{n} {k}' for k, n in sorted(why.items()))})" if why else "")
            + f"; of the {len(intake)} taken in: {len(intake_kept)} kept, {len(intake_removed)} dropped at once, {len(intake_waiting)} still waiting to be scored (not shown)"
            + ("" if len(kept_before) + len(gained) - len(lost) == after["kept"] else "; THE LEDGER DOES NOT ADD UP"))


def run_ideabank(brand, store, *, settings, now, claude=None, drive=None, get=None, request=None, web_sources=None,
                 dry_run=False, budget=None, since="", skip_brands=(), audit=False, video_runner=None, cookies=None, rescues=(), browser_factory=None, protected=None, health=None,
                 video_facts=None, pace_fn=None, motion_entries=None, picture_judge=None):
    """Take new sourced items into the brand's bank, keep only what is useful, save its files and score it. Returns (new ids, summary lines).

    In order: leave out the brand's own content and copies; tidy what is already in the bank the same way; score what is not scored; keep
    items that scored at least `min_relevance` and remove the rest; save pictures and videos only for the kept ones; move the Drive folders
    of removed items to the trash. Missing helpers are not errors: without Drive the files are skipped, without Claude items wait unscored."""
    lines = []
    try:                                                                                     # FOLLOW-UP 72 item 8: the Idea Bank runs apart from the Collect reads (another process): the item -> actor map they saved is loaded from THIS store's data folder (not a default path) before any item is taken in
        from . import route_ladder as _RLp
        _loaded = _RLp.load_provenance(getattr(store, "data_dir", "data"))
        if _loaded:
            lines.append(f"{brand.slug}: provenance: {_loaded} item(s) are known by the Apify actor that returned them (read from the saved map in this data folder)")
    except Exception:                                                                        # noqa: BLE001 - provenance never stops an intake
        pass
    ph = _Phases(brand.slug)
    paused = [0.0]
    if pace_fn is not None:
        real_pace = pace_fn

        def pace_fn(*a, **k):                                                                # noqa: F811 - the same pause, counted
            import time
            t = time.monotonic()
            try:
                return real_pace(*a, **k)
            finally:
                paused[0] += time.monotonic() - t
    bank = normalise_bank(store.read_ideabank(brand.slug))
    if rescues and not dry_run:
        _, notes = rescue_items(bank, rescues, drive)
        lines += [f"{brand.slug}: {n}" for n in notes]
    if protected is not None:      # the sheet was read: whoever is marked Use or Maybe NOW is protected, and no one else (a later Skip lifts it)
        approved = set(protected)
        for idea_id, item in bank["items"].items():
            item["approved"] = idea_id in approved and state_of(item) == "kept"
    pages = own_page_ids(store, brand.slug)
    skipped = {}
    ids_before = set(bank["items"])                                                       # for the ledger line at the end: which items this run took in
    new = intake_collected(bank, store.read_collected(brand.slug), settings, now, request, since, brand, pages, skipped, judge=picture_judge)
    if web_sources:
        new += intake_web(bank, web_sources, settings, now, request, brand, pages, skipped, judge=picture_judge)
    left_out = [f"{skipped['own']} of the brand's own" if skipped["own"] else "", f"{skipped['duplicate']} cop(ies)" if skipped["duplicate"] else ""]
    looked_at = len(new) + skipped["own"] + skipped["duplicate"]
    lines.append(f"{brand.slug}: {len(new)} new item(s) taken in" + (f" (of {looked_at} looked at in the whole Collected store, earlier runs included; left out {' and '.join(x for x in left_out if x)}, which are counted again every run because they are never taken in)" if any(left_out) else ""))
    if skipped["refreshed"]:
        lines.append(f"{brand.slug}: {skipped['refreshed']} picture or video link(s) were refreshed from this collection, for items with no file yet")
    if dry_run:
        lines.append(f"{brand.slug}: picture hash (duplicate layer 3): NOT RUN in a dry run (no picture is downloaded or hashed, nothing is saved); the picture layer is judged only on a real run")          # FOLLOW-UP 73 item 7: the layer's absence from a dry run is said, not silent
        return new, lines
    if skipped.get("gate", {}).get("read"):
        lines.append(DG.accounting_line(brand.slug, "primary (collected and web)", skipped["gate"], f"carry-over queue {skipped.get('carry_over_size', 0)} waiting"))
        _remember_gate(store, brand.slug, skipped["gate"], skipped.get("carry_over_size", 0), settings.max_new_per_run, now)          # FOLLOW-UP 70 item 5: the Collect summary reads these to NAME why a method took in or kept nothing
    ph.mark("intake", f"{len(new)} new")
    before = _counts(bank)
    kept_before = {i for i, it in bank["items"].items() if state_of(it) == "kept"}
    was_removed = {i for i, it in bank["items"].items() if it["state"] == "removed"}
    own = tidy_own(bank, brand, pages, settings)
    skipped_brands = tidy_skipped_brands(bank, skip_brands)
    copies = tidy_duplicates(bank)                           # before scoring, so no Claude call is spent on a copy
    revive_relevant(bank, settings)                          # before scoring too: an item that now reaches a lowered minimum is judged again
    if video_facts is not None:                              # what yt-dlp knows about each video (views, sound, captions, comments, outlier) is read BEFORE scoring so the score can use it
        try:
            wanting_facts = [i for i, it in bank["items"].items() if it.get("state") != "removed" and VMETA.wants_facts(it)]
            got_facts, notes = video_facts(bank["items"], wanting_facts)
            lines += [f"{brand.slug}: {n}" for n in notes]
            if got_facts:
                lines.append(f"{brand.slug}: facts read for {got_facts} video(s) (views, sound, captions, who posted, outlier against the poster's followers)")
        except Exception as exc:                                                   # noqa: BLE001 - extra evidence never stops the bank
            lines.append(f"{brand.slug}: video facts skipped ({exc.__class__.__name__})")
    ph.mark("tidy and video facts")
    if claude is not None and budget is not None:
        unscored = [i for i, it in bank["items"].items() if needs_scoring(it)]
        scored, notes = score_items(bank, unscored, claude, brand, store, settings, budget, now, request)
        lines += notes
        lines.append(f"{brand.slug}: {scored} item(s) scored")
        ph.mark("scoring", f"{scored} scored")
    irrelevant = apply_relevance(bank, settings)
    weak = [it["score"] for i, it in bank["items"].items()
            if it["state"] == "removed" and i not in was_removed and it["removed_reason"].startswith("not relevant enough")]
    back = sum(1 for i in was_removed if bank["items"][i]["state"] == "kept")        # brought back AND still kept after being judged again
    if back:
        lines.append(f"{brand.slug}: {back} item(s) removed earlier for a low score reach the minimum now and were brought back")
    if weak:
        lines.append(f"{brand.slug}: {relevance_bands(weak, settings.min_relevance)}")
    copies += tidy_duplicates(bank)                          # and again among the items that were kept
    if claude is not None and budget is not None:
        same_technique, notes = group_techniques(bank, claude, settings, budget)
        lines += [f"{brand.slug}: {n}" for n in notes]
        enriched, notes = enrich_items(bank, claude, brand, store, settings, budget)
        lines += [f"{brand.slug}: {n}" for n in notes]
        if enriched:
            lines.append(f"{brand.slug}: {enriched} item(s) got a hook line, first test, audience and channel")
    else:
        same_technique = 0
    ph.mark("technique groups and enrichment")
    if motion_entries:
        try:
            matched = note_motion(bank, motion_entries)
            if matched:
                lines.append(f"{brand.slug}: {matched} item(s) got a close motion format from the prompt library (column motion_idea)")
        except Exception as exc:                                                   # noqa: BLE001 - extra evidence never stops the bank
            lines.append(f"{brand.slug}: motion formats skipped ({exc.__class__.__name__})")
    if get is not None:
        _, notes = resolve_covers(bank, get, settings)
        lines += [f"{brand.slug}: {n}" for n in notes]
    ph.mark("motion formats and covers")
    waiting = sum(1 for it in bank["items"].values() if state_of(it) == "new")
    if waiting:
        lines.append(f"{brand.slug}: {waiting} item(s) wait to be scored before they are shown or get a folder"
                     + ("" if claude is not None else " (no Claude key)"))
    if audit and drive is not None:
        try:
            lines += [f"{brand.slug}: {line}" for line in audit_files(bank, drive)]
        except DriveError as exc:
            lines.append(f"{brand.slug}: the audit of saved files stopped: {exc}")
    if settings.save_assets and drive is not None and get is not None:
        _, notes = refresh_meta_links(bank, browser_factory, settings, now)
        lines += [f"{brand.slug}: {n}" for n in notes]
    ph.mark("picture and video link refresh")
    retry = [i for i, it in bank["items"].items() if needs_assets(it)]
    retry += [i for i, it in bank["items"].items() if needs_slides(it) and i not in retry]          # AUDIT-FIX S03: carousels whose other slides are not saved yet
    try:
        if settings.save_assets and drive is not None and get is not None:
            ph.out(f"{brand.slug}: saving pictures for {len(retry)} item(s) ...")
            saved, notes = save_assets(bank, retry, brand.name, drive, get, settings, now=now, judge=picture_judge, media_cfg=_gate_cfg())
            lines += notes
            lines.append(f"{brand.slug}: files saved for {saved} item(s)")
            ph.mark("saving pictures", f"{saved} item(s)")
            wanting = [i for i, it in bank["items"].items() if needs_video(it, settings)]
            if wanting and video_runner is None:
                lines.append(f"{brand.slug}: {len(wanting)} TikTok/Instagram video(s) not saved: yt-dlp is not available here, so only cover pictures are kept")
            elif wanting:
                with tempfile.TemporaryDirectory() as tmp:
                    jar = cookie_file([(cookies or {}).get("instagram"), (cookies or {}).get("tiktok")], Path(tmp) / "cookies.txt")
                    got, notes = save_videos(bank, wanting, brand.name, drive, settings, video_runner, jar, health=health, now=now, pace_fn=pace_fn)
                lines += notes
                lines.append(f"{brand.slug}: real videos saved for {got} item(s)")
                ph.mark("saving videos", f"{got} of {len(wanting)}")
        elif settings.save_assets and retry:
            lines.append(f"{brand.slug}: files not saved (no Drive folder is set up: add the IDEA_BANK_FOLDER_ID secret)")
    except DriveError as exc:
        lines.append(f"{brand.slug}: Drive stopped the saving of files: {exc}")
    if not any(str(l).startswith("picture hash (duplicate layer 3, live)") for l in lines):          # FOLLOW-UP 72 item 7: the picture layer's counts are ALWAYS printed, zero included, with the reason when no picture was saved at all
        _why = ("saving files is switched off" if not settings.save_assets else "no Drive folder is set up" if drive is None else "no download client in this run" if get is None else "no picture was saved this run")
        lines.append(f"picture hash (duplicate layer 3, live): 0 picture(s) hashed as they were saved -> 0 looked like a picture already in the bank -> 0 sent to the duplicate judge -> 0 dropped as the same creative -> 0 kept and labelled for a person ({_why})")
    if drive is not None and claude is not None and budget is not None:
        try:
            looked, notes = review_visuals(bank, claude, settings, budget, load_picture_from_drive(drive))
            lines += [f"{brand.slug}: {n}" for n in notes]
            if looked:
                lines.append(f"{brand.slug}: {looked} saved picture(s) looked at (what the viewer sees, and whether it looks AI-made)")
            elif not notes:
                lines.append(f"{brand.slug}: 0 saved picture(s) looked at: {visual_skip_reason(bank, claude, settings, budget) or 'no model gave a usable answer about the pictures'}")          # ANSWERS H11
        except DriveError as exc:
            lines.append(f"{brand.slug}: Drive stopped the look at the saved pictures: {exc}")
    else:
        lines.append(f"{brand.slug}: 0 saved picture(s) looked at: " + ("no Drive folder is set up in this run" if drive is None else "no Claude client in this run" if claude is None else "no call budget in this run"))          # REVIEW H11: the line is also said when the look could not start at all
    if drive is not None:
        try:
            moved, notes = trash_folders(bank, drive)
            lines += notes
            if moved:
                lines.append(f"{brand.slug}: {moved} folder(s) of removed items moved to the Drive trash")
        except DriveError as exc:
            lines.append(f"{brand.slug}: Drive stopped the tidy-up of folders: {exc}")
    ph.mark("visual review and folder tidy-up")
    after = _counts(bank)
    removed_now = after["removed"] - before["removed"]
    added_kept = len({i for i, it in bank["items"].items() if state_of(it) == "kept"} - kept_before)
    if added_kept and not removed_now:
        lines.append(f"{brand.slug}: the bank now holds {after['kept']} kept item(s), {added_kept} of them new in this run")
    if removed_now:
        lines.append(f"{brand.slug}: {removed_now} item(s) removed ({own} the brand's own, {skipped_brands} from brands you skip, {copies} cop(ies), "
                     f"{irrelevant} not relevant enough" + (f", {same_technique} the same technique as better ideas" if same_technique else "") + f") in this run; the bank now holds {after['kept']} kept item(s), {added_kept} of them new in this run")
    lines.append(_ledger_line(brand.slug, bank, ids_before, kept_before, after))
    lines.append(method_line(brand.slug, bank, ids_before))
    lines.append(ph.line(paused[0]))
    store.write_ideabank(brand.slug, bank)
    return new, lines
