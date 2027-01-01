"""ANSWERS L (1 Jan 2027, owner requirement): Instagram through the saved login AND Apify in the same run ("Apify alongside cookie, not only fallback").

The owner's words (1 Jan 2027): "cookie for named creators/profiles and logged-in context; Apify hashtag/discovery for broader public posts/reels. Merge, dedupe by URL/shortcode, per-creator/per-hashtag caps,
judge. Don't spend Apify duplicating items cookie already returned well. If cookie refused, Apify carries Instagram same run, including scheduled Collect Wed Jan 6."

What Collect now does for Instagram (apify_gateway.yaml `instagram_mix`, ON by default; every number below is a setting there):
  * NAMED PROFILES (brands/<slug>/research.yaml social.instagram.creators: user names) are read first by the saved-login browser route, one task, ahead of the hashtags, so the careful-mode pages (2 a run, the shared
    12-hour gap, one capture) go to the named creators. When a brand lists profiles and the browser read them in this run, its hashtags are NOT opened in the browser again in the same run (one logged-in read per run):
    they go to Apify.
  * HASHTAGS / DISCOVERY go to Apify in the SAME run, not only when the browser fails. A hashtag or profile the browser already returned WELL in this run is not asked of Apify again (no paying twice for what the cookie
    gave): a profile counts as returned well with at least `profile_well_items` items (3), a hashtag with at least `hashtag_well_items` (1: a hashtag page the logged-in browser read with posts on it is covered for this
    run; Apify would mostly return the same top posts).
  * If the saved login is refused (login wall, challenge, account warning, held by the fixed-address rule, inside the gap, or the careful-mode pages are used up), the browser returns nothing, so EVERY named profile
    and hashtag is asked of Apify in the same run, within Instagram's own monthly cap (apify_platforms). This needs no person: a scheduled Collect (no inputs) does the same.
  * The two routes are merged, duplicates dropped by shortcode (instagram.com/p/<code>/, /reel/<code>/, /reels/<code>/ and /tv/<code>/ are one post), then capped: at most `per_creator_cap` (5) posts of one creator
    and `per_hashtag_cap` (10) found through one hashtag are kept, so one loud account or one tag cannot fill the run. What is kept goes on to the existing judge (the Idea Bank intake and quality layer), unchanged.
Named profiles are read from Apify with apify/instagram-scraper (directUrls, resultsType posts: the same actor and input Footage and Sessions already use); hashtags with the hashtag actor research.yaml names.
"""
from __future__ import annotations

import contextlib
import re
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote, unquote

import yaml

CONFIG = str(Path(__file__).resolve().parent.parent / "apify_gateway.yaml")
DEFAULTS = {"enabled": True, "profile_well_items": 3, "hashtag_well_items": 1, "per_creator_cap": 5, "per_hashtag_cap": 10, "profile_actor": "apify/instagram-scraper",
            "profile_url": "https://www.instagram.com/{name}/"}
_CODE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([\w-]+)", re.I)
NAMED = "ig_named"


def load_config(path=CONFIG):
    cfg = dict(DEFAULTS)
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    given = data.get("instagram_mix") or {}
    if not isinstance(given, dict):
        return cfg
    if isinstance(given.get("enabled"), bool):
        cfg["enabled"] = given["enabled"]
    for key in ("profile_well_items", "hashtag_well_items", "per_creator_cap", "per_hashtag_cap"):
        if isinstance(given.get(key), int) and not isinstance(given.get(key), bool) and given[key] >= 0:
            cfg[key] = given[key]
    for key in ("profile_actor", "profile_url"):
        if isinstance(given.get(key), str) and given[key].strip():
            cfg[key] = given[key].strip()
    return cfg


# ---- shortcodes and the merge ---------------------------------------------------------------------------------------------------------------------------------------------------

def shortcode(value):
    """The post's shortcode from an address (/p/, /reel/, /reels/, /tv/, with or without the creator's name before it, any query) or a row (its url, else its item id). '' when there is none. Case is kept: shortcodes are case-sensitive."""
    if isinstance(value, dict):
        code = shortcode(value.get("url") or "")
        if code:
            return code
        ident = str(value.get("item_id") or "")
        return ident.split(":", 1)[1] if ident.startswith("instagram:") else ""
    found = _CODE.search(str(value or ""))
    return found.group(1) if found else ""


def _rich(row):
    return sum(1 for v in row.values() if v not in (None, "", [], {}))


def dedupe(rows):
    """(rows, dropped): one row per shortcode (a row with no shortcode is kept as it is); the richer copy is kept and its blanks are filled from the other, and the places each was found through are joined."""
    found, order, dropped = {}, [], 0
    for row in rows:
        code = shortcode(row) or f"__{id(row)}"
        if code not in found:
            found[code] = dict(row)
            order.append(code)
            continue
        dropped += 1
        old = found[code]
        base, other = (row, old) if _rich(row) > _rich(old) else (old, row)
        merged = dict(base)
        for k, v in other.items():
            if merged.get(k) in (None, "", [], {}) and v not in (None, "", [], {}):
                merged[k] = v
        labels = [x for x in f"{old.get('found_via', '')} | {row.get('found_via', '')}".split(" | ") if x]
        merged["found_via"] = " | ".join(dict.fromkeys(labels))
        found[code] = merged
    return [found[c] for c in order], dropped


def _labels(row):
    return [x.strip() for x in str(row.get("found_via") or "").split(" | ") if x.strip()]


def creator_of(row):
    handle = str(row.get("handle") or "").strip().lstrip("@").lower()
    if handle:
        return handle
    at = [x for x in _labels(row) if x.startswith("@")]
    return at[0][1:].lower() if at else ""


def apply_caps(rows, per_creator, per_hashtag):
    """(kept, dropped_by_creator, dropped_by_hashtag): rows in order; a row whose creator already has `per_creator` kept rows is dropped; a row found only through hashtags that each already have `per_hashtag` kept rows
    is dropped. 0 switches a cap off."""
    kept, by_creator, by_tag, dc, dt = [], {}, {}, 0, 0
    for row in rows:
        who = creator_of(row)
        if per_creator and who and by_creator.get(who, 0) >= per_creator:
            dc += 1
            continue
        tags = [x for x in _labels(row) if x.startswith("#")]
        if per_hashtag and tags and all(by_tag.get(t.lower(), 0) >= per_hashtag for t in tags):
            dt += 1
            continue
        kept.append(row)
        if who:
            by_creator[who] = by_creator.get(who, 0) + 1
        for t in tags:
            if by_tag.get(t.lower(), 0) < per_hashtag or not per_hashtag:
                by_tag[t.lower()] = by_tag.get(t.lower(), 0) + 1
                break
    return kept, dc, dt


def finish(rows, cfg=None, seen=None):
    """(rows, line): the merged rows of both routes, deduplicated by shortcode (also against `seen`, the shortcodes an earlier Instagram task of the same brand kept in this run: a post found through a named profile
    and again through a hashtag is kept once) and capped per creator and per hashtag, and one plain line saying what each step removed. `seen` grows with what is kept."""
    cfg = cfg or load_config()
    merged, dup = dedupe(rows)
    if seen is not None:
        before = len(merged)
        merged = [r for r in merged if not shortcode(r) or shortcode(r) not in seen]
        dup += before - len(merged)
    kept, dc, dt = apply_caps(merged, int(cfg["per_creator_cap"]), int(cfg["per_hashtag_cap"]))
    if seen is not None:
        seen.update(shortcode(r) for r in kept if shortcode(r))
    line = (f"instagram merge: {len(rows)} row(s) from the saved login and Apify -> {len(merged)} after dropping {dup} duplicate(s) by shortcode -> {len(kept)} kept after the caps "
            f"({dc} over {cfg['per_creator_cap']} per creator, {dt} over {cfg['per_hashtag_cap']} per hashtag; instagram_mix in apify_gateway.yaml); these go on to the judge")
    return kept, line


# ---- the named-profile task ------------------------------------------------------------------------------------------------------------------------------------------------------

def named_profiles(cfg):
    return [str(p).strip().lstrip("@") for p in ((cfg or {}).get("instagram") or {}).get("creators") or [] if str(p).strip().lstrip("@")]


def is_named(task):
    return task.source == "instagram" and bool((task.payload or {}).get("profiles"))


def profile_task(cfg, task_cls, key_fn):
    """The Instagram task for a brand's named profiles (None when none are listed): payload {"hashtags": [], "profiles": [...], NAMED: True}, keyed like every task."""
    names = named_profiles(cfg)
    if not names:
        return None
    payload = {"hashtags": [], "profiles": names, NAMED: True}
    return task_cls("instagram", f"{len(names)} named profile(s) (saved login first)", payload, key_fn("instagram", {"profiles": names}), len(names))


def with_named_profiles(tasks, cfg, task_cls, key_fn, mix_cfg=None):
    """The planned tasks with the named-profile task placed just before the first Instagram task (or at the end), so the browser's careful pages go to the named creators first. Unchanged when switched off or none listed."""
    mix_cfg = mix_cfg or load_config()
    if not mix_cfg.get("enabled", True):
        return list(tasks)
    task = profile_task(cfg, task_cls, key_fn)
    if task is None:
        return list(tasks)
    out = list(tasks)
    at = next((i for i, t in enumerate(out) if t.source == "instagram"), len(out))
    out.insert(at, task)
    return out


def normalise_task(task):
    """A task of named profiles carries an empty hashtag list (the pinned seed reader expects one) and the named flag; one rebuilt from the missed-items queue gets both back. Any other task is returned as it is."""
    if not is_named(task):
        return task
    p = dict(task.payload)
    if "hashtags" in p and p.get(NAMED):
        return task
    p.setdefault("hashtags", [])
    p[NAMED] = True
    return replace(task, payload=p)


def browser_view(task, site_cfg, mix_cfg=None):
    """(task, site settings) for the browser read of a named-profile task: the pinned seed reader opens `hashtag_url` for each entry of `hashtags`, so the profile names are handed over as the entries and the address
    template is the profile page; each page is labelled '@name' so every row says which creator it came from. Any other task is returned as it is."""
    if not is_named(task):
        return task, site_cfg
    mix_cfg = mix_cfg or load_config()
    template = str(site_cfg.get("profile_url") or mix_cfg["profile_url"])
    names = list(task.payload["profiles"])
    labels = {template.format(name=quote(n)): "@" + n for n in names}
    view_cfg = dict(site_cfg, hashtag_url=template.replace("{name}", "{tag}"))
    view_cfg.pop("hashtag_via_search_first", None)
    view_cfg.pop("hashtag_via_search_on_error", None)
    return replace(task, payload={**task.payload, "hashtags": names, "labels": labels}), view_cfg


# ---- what Apify is asked for ------------------------------------------------------------------------------------------------------------------------------------------------------

def seeds(task):
    """[label]: '@name' for each named profile, '#tag' for each hashtag."""
    if is_named(task):
        return ["@" + n for n in task.payload["profiles"]]
    return ["#" + t for t in (task.payload or {}).get("hashtags") or []]


def counts(rows):
    """{label: rows found through it} from the rows' found_via (case ignored)."""
    out = {}
    for row in rows:
        for label in dict.fromkeys(x.lower() for x in _labels(row)):
            out[label] = out.get(label, 0) + 1
    return out


def seeds_for_apify(task, browser_rows, mix_cfg=None):
    """(labels to ask Apify for, line): every seed the browser did NOT return well in this run. '' line when there is nothing worth saying."""
    mix_cfg = mix_cfg or load_config()
    well = int(mix_cfg["profile_well_items"] if is_named(task) else mix_cfg["hashtag_well_items"])
    got = counts(browser_rows)
    ask = [s for s in seeds(task) if got.get(s.lower(), 0) < max(1, well)]
    covered = [s for s in seeds(task) if s not in ask]
    if not covered:
        return ask, ""
    what = "profile" if is_named(task) else "hashtag"
    line = (f"instagram: Apify is NOT asked for {len(covered)} {what}(s) the saved login already returned well in this run (at least {max(1, well)} item(s) each: " + ", ".join(covered[:8]) + ("..." if len(covered) > 8 else "")
            + f"; instagram_mix {what}_well_items)" + (f"; Apify is asked for the other {len(ask)}" if ask else "; nothing is left to ask Apify for"))
    return ask, line


def apify_request(task, labels, n, actors, mix_cfg=None):
    """(actor, input) for the Apify read of these seeds: named profiles by their profile addresses (apify/instagram-scraper), hashtags exactly as the pinned apify_input asks (same actor, same fields)."""
    mix_cfg = mix_cfg or load_config()
    if is_named(task):
        names = [s[1:] for s in labels]
        per = max(1, n // max(1, len(names)))
        return mix_cfg["profile_actor"], {"directUrls": [mix_cfg["profile_url"].format(name=quote(x)) for x in names], "resultsType": "posts", "resultsLimit": per}
    tags = [s[1:] for s in labels]
    return actors["instagram"], {"hashtags": tags, "resultsType": "posts", "resultsLimit": max(1, n // max(1, len(tags)))}


def _attribute(item, labels, named):
    """The seed an Apify item belongs to: the owner's user name for a profile read; for a hashtag read, the tag named in the item's input address, else in its hashtag list or caption; else the only seed asked; else ''."""
    if named:
        who = str(item.get("ownerUsername") or (item.get("owner") or {}).get("username") or (item.get("user") or {}).get("username") or "").lower()
        for s in labels:
            if s[1:].lower() == who:
                return s
        src = str(item.get("inputUrl") or "")
        for s in labels:
            if f"/{s[1:].lower()}/" in src.lower() + "/":
                return s
        return labels[0] if len(labels) == 1 else ""
    src = unquote(str(item.get("inputUrl") or item.get("input") or "")).lower()
    tags = [str(t).lower().lstrip("#") for t in item.get("hashtags") or [] if isinstance(t, str)]
    cap = item.get("caption")
    cap = (cap.get("text") if isinstance(cap, dict) else cap) or ""
    for s in labels:
        t = s[1:].lower()
        if (src and (f"/tags/{t}" in src or src.endswith(t))) or t in tags or f"#{t}" in str(cap).lower():
            return s
    return labels[0] if len(labels) == 1 else ""


def normalise(raw, task, labels, normalize_items):
    """(rows, unreadable) from Apify items, each row labelled with the seed it came from (found_via), so the per-creator and per-hashtag caps and the 'returned well' count see Apify rows too."""
    rows, bad = [], 0
    named = is_named(task)
    for item in raw or []:
        got, b = normalize_items("instagram", [item])
        bad += b
        for row in got:
            label = _attribute(item, labels, named) if isinstance(item, dict) else ""
            if label:
                row["found_via"] = " | ".join(dict.fromkeys([x for x in str(row.get("found_via") or "").split(" | ") if x] + [label]))
            rows.append(row)
    return rows, bad


@contextlib.contextmanager
def reason(code):
    """The route-ladder reason for one Instagram Apify read, then the lane's own reason back: OWNER_SPLIT when the read is the owner's 'alongside' rule, the lane's own (ROUTE_FAILED in a scheduled fallback run)
    when the saved login was refused. None keeps the lane's reason."""
    from . import route_ladder as RL
    saved = (RL._CTX.get("trigger"), RL._CTX.get("persist"), RL._CTX.get("needs"))
    if code:
        RL._CTX["trigger"], RL._CTX["needs"] = code, None
    try:
        yield
    finally:
        RL._CTX["trigger"], RL._CTX["persist"], RL._CTX["needs"] = saved
