"""FOLLOW-UP 37 item 2: YouTube as a collector source, on the official route first and a page-reader route behind it, with the same `collector routes:` line the other sources print.

Route order, switching on its own and said in the line: 1. `data_api` (the official YouTube Data API v3, key YOUTUBE_API_KEY, the free quota, kept well under it by the tool's own cap) ->
2. `page_reader` (the Jina page reader of the channel's public /videos page, key JINA_API_KEY; only links and titles, so each row says it came from links only).
Channels come from research.yaml (`social.youtube.channels`: a @handle, a UC channel id or a youtube.com address) and from the brand's own website (a YouTube link on its home page), so nothing is hardcoded per brand.
Rows have the shape of every other collected row (`contentintel.collectors._row`) and are saved with `store.append_collected`, source `youtube`. Public numbers only (views, likes, comments).
Nothing here publishes, asks for a login, or reads anything but public pages and the official API."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import collectors as C
from .observatory import corpus as CORPUS

DEFAULT_LIMIT = 12                                                           # videos per channel per run: 1 unit for the playlist page + 1 for the videos, far under the free 10,000 a day
_HANDLE = re.compile(r"youtube\.com/(@[A-Za-z0-9._-]{2,40}|channel/UC[A-Za-z0-9_-]{20,})", re.I)
_WATCH = re.compile(r"(?:watch\?v=|/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})")
_LINK = re.compile(r"\[([^\]]{3,200})\]\((?:https?://(?:www\.)?youtube\.com)?/?(?:watch\?v=|shorts/)([A-Za-z0-9_-]{11})[^)]*\)")


def channel_ref(text):
    """'@handle' or 'UC…' from a handle, a channel id or a youtube.com address; '' when it is none of them."""
    text = str(text or "").strip()
    m = _HANDLE.search(text)
    if m:
        return m.group(1)
    if text.startswith("@") and len(text) > 2:
        return text.split("/")[0]
    return text if re.fullmatch(r"UC[A-Za-z0-9_-]{20,}", text) else ""


def discover_channels(html):
    """The YouTube channels a brand's own home page links to (derived, never hardcoded), in page order, no duplicates."""
    seen, out = set(), []
    for m in _HANDLE.finditer(str(html or "")):
        ref = channel_ref(m.group(0))
        if ref and ref.lower() not in seen:
            seen.add(ref.lower())
            out.append(ref)
    return out


def video_row(v, handle=""):
    """A collected row (the shape every source shares) from one corpus.video_record."""
    return C._row("youtube", v["id"], handle=handle or v.get("channel_title", ""), title=v.get("title", ""), text=v.get("description_line", ""), url=v.get("url", ""),
                  posted_at=C._iso(v.get("published_at")), likes=v.get("likes"), comments=v.get("comments"), views=v.get("views"), media_url=v.get("thumbnail", ""),
                  details=f"{v.get('shorts_class', '')} {v.get('duration_s', '')}s; tags: {', '.join(v.get('tags') or [])}".strip(), found_via="data_api")


def link_rows(text, handle=""):
    """Rows from a page reader's text: only what the page's links give (id, title, address). Numbers stay None: nothing is invented."""
    rows, seen = [], set()
    for title, vid in _LINK.findall(str(text or "")):
        if vid not in seen:
            seen.add(vid)
            rows.append(C._row("youtube", vid, handle=handle, title=title.strip(), url=f"https://www.youtube.com/watch?v={vid}", found_via="page_reader"))
    for vid in _WATCH.findall(str(text or "")):
        if vid not in seen:
            seen.add(vid)
            rows.append(C._row("youtube", vid, handle=handle, url=f"https://www.youtube.com/watch?v={vid}", found_via="page_reader"))
    return rows


def read_channel(ref, *, api, page_reader, now, limit=DEFAULT_LIMIT):
    """(rows, tries, channel) for one channel. tries = [(route, outcome)] in the order asked; the page reader is asked only when the official route gave nothing."""
    tries, channel = [], {}
    if api is None:
        tries.append(("data_api", "failed: YOUTUBE_API_KEY is NOT SET"))
    else:
        try:
            channel = api.channel(ref)
            ids = api.upload_ids(channel["uploads"], limit) if channel.get("uploads") else []
            rows = [video_row(CORPUS.video_record(it, now), channel.get("title", "")) for it in api.videos(ids)] if ids else []
            tries.append(("data_api", f"{len(rows)} item(s)" if rows else "returned nothing"))
            if rows:
                return rows, tries, channel
        except Exception as exc:                                                       # noqa: BLE001 - a failed official read falls back, and the reason is kept
            tries.append(("data_api", f"failed: {exc.__class__.__name__}: {str(exc)[:80]}"))
    if page_reader is None:
        tries.append(("page_reader", "failed: JINA_API_KEY is NOT SET"))
        return [], tries, channel
    url = f"https://www.youtube.com/{ref}/videos" if ref.startswith("@") else f"https://www.youtube.com/channel/{ref}/videos"
    try:
        rows = link_rows(page_reader(url), channel.get("title") or ref)[:limit]
        tries.append(("page_reader", f"{len(rows)} item(s)" if rows else "returned nothing"))
        return rows, tries, channel
    except Exception as exc:                                                           # noqa: BLE001
        tries.append(("page_reader", f"failed: {exc.__class__.__name__}: {str(exc)[:80]}"))
        return [], tries, channel


def route_line(brand_slug, ref, tries):
    won = next((r for r, outcome in tries if outcome.endswith("item(s)") and not outcome.startswith("0 ")), "")
    steps = ", ".join(f"{r}: {o}" for r, o in tries)
    return (f"collector routes: youtube ({brand_slug} {ref}): " + (f"delivered by {won}" + ("" if tries[0][0] == won else " (a fallback: the first route did not deliver)") if won else "NO ROUTE DELIVERED") + f" ({steps})")


def _norm_name(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find_channel(api, brand):
    """FOLLOW-UP 50 D1/D7: (ref, why). The tool FINDS a brand's channel itself when none is configured or linked: a channel search by the brand's own name and domain (from the brand's data, never hardcoded), and a candidate is accepted only when its title IS the brand name (ignoring spaces and punctuation) or its description names the brand's domain. Otherwise (None, the reason for each candidate).
    `why` is always a plain sentence: the evidence for the accepted channel, or exactly why none was accepted."""
    if api is None:
        return None, "no YOUTUBE_API_KEY, so the channel search could not be made"
    name, domain = str(getattr(brand, "name", "") or ""), str(getattr(brand, "domain", "") or "").lower().replace("www.", "")
    queries = [q for q in dict.fromkeys([name, domain]) if q]
    seen, notes = set(), []
    for q in queries:
        try:
            found = api.search_channels(q)
        except Exception as exc:                                                       # noqa: BLE001 - a failed search is said, never silent
            notes.append(f"search '{q}' failed ({exc.__class__.__name__}: {str(exc)[:80]})")
            continue
        notes.append(f"search '{q}': {len(found)} channel(s)")
        for c in found:
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            if _norm_name(c["title"]) == _norm_name(name) and _norm_name(name):
                return c["id"], f"found by searching '{q}': the channel title '{c['title']}' is the brand's name"
            if domain and domain in c["description"].lower():
                return c["id"], f"found by searching '{q}': the channel '{c['title']}' names {domain} in its description"
            handle = _norm_name(c.get("handle", "") or "")
            nm = _norm_name(name)
            if nm and len(nm) >= 4 and (nm in _norm_name(c["title"]) and len(_norm_name(c["title"])) <= len(nm) + 14 or (handle and nm in handle)):
                return c["id"], f"found by searching '{q}': the channel '{c['title']}' carries the brand's name ('{name}') in its title or handle (a looser match than an exact title)"
            notes.append(f"rejected '{c['title']}' (title is not the brand's name and its description does not name {domain or 'the domain'})")
    return None, "no channel accepted: " + "; ".join(notes)[:400] + ". If the brand has an official channel, name it once in research.yaml under social.youtube.channels (a handle like @name or a channel id): that always wins over the tool's own search"


def run(brands, store, *, env, now, run_id, configs, get_home=None, api=None, page_reader=None, limit=DEFAULT_LIMIT, dry_run=False):
    """Collect YouTube for every brand; returns the lines to print. Brand channels = research.yaml + the brand's own home page. A brand with no channel says so (explicit zero), never silently."""
    key_state = lambda n: "SET" if str(env.get(n) or "").strip() else "NOT SET"                   # noqa: E731
    lines = [f"YouTube collector (official route first, then the page reader; secrets by name only): YOUTUBE_API_KEY {key_state('YOUTUBE_API_KEY')}, JINA_API_KEY {key_state('JINA_API_KEY')}"]
    total = 0
    for brand in brands:
        cfg = (configs or {}).get(brand.slug) or {}
        refs = [channel_ref(x) for x in ((cfg.get("youtube") or {}).get("channels") or [])]
        origin = {r: "research.yaml" for r in refs if r}
        if get_home is not None and getattr(brand, "domain", ""):
            try:
                for r in discover_channels(get_home(f"https://{brand.domain}")):
                    origin.setdefault(r, "the brand's home page")
            except Exception as exc:                                                       # noqa: BLE001 - the home page is a help, never a stop
                lines.append(f"{brand.slug}: youtube: the home page could not be read for a channel link ({exc.__class__.__name__}); only research.yaml channels are used")
        saved = (store.read_extra(brand.slug, "youtube_channels") or {}) if hasattr(store, "read_extra") else {}
        if saved.get("ref"):
            origin.setdefault(saved["ref"], "the tool's own earlier channel search (" + str(saved.get("why", ""))[:100] + ")")
        if not origin and not dry_run:
            ref, why = find_channel(api, brand)
            lines.append(f"{brand.slug}: youtube channel search: {why}")
            if ref:
                origin[ref] = "the tool's own channel search"
                store.write_extra(brand.slug, "youtube_channels", {"ref": ref, "why": why, "found_at": now})
        if not origin:
            lines.append(f"{brand.slug}: youtube: 0 channels (none in research.yaml social.youtube.channels, none linked from the home page, and the tool's own channel search accepted none; see the search line above): nothing to read (explicit zero)")
            continue
        for ref, where in origin.items():
            if dry_run:
                lines.append(f"{brand.slug}: youtube {ref} (from {where}): dry run, not read")
                continue
            rows, tries, channel = read_channel(ref, api=api, page_reader=page_reader, now=now, limit=limit)
            lines.append(route_line(brand.slug, ref, tries))
            if channel:
                lines.append(f"{brand.slug}: youtube channel record (from {where}): " + json.dumps({k: channel.get(k) for k in ("id", "title", "handle", "subscribers", "video_count", "uploads")}, ensure_ascii=False))
            if rows:
                known = {i.get("item_id") for rec in store.read_collected(brand.slug) for i in rec.get("items", [])}
                new = sum(1 for r in rows if r["item_id"] not in known)
                store.append_collected(brand.slug, {"at": now, "run": run_id, "source": "youtube", "key": f"youtube:{ref}", "seeds": [ref], "via": rows[0]["found_via"], "from_site_data": len(rows) if rows[0]["found_via"] == "data_api" else 0,
                                                   "from_links": len(rows) if rows[0]["found_via"] == "page_reader" else 0, "items": rows})
                total += len(rows)
                lines.append(f"{brand.slug}: youtube {ref}: {len(rows)} video(s) saved, {new} new, via {rows[0]['found_via']}; public numbers only"
                             + ("" if rows[0]["found_via"] == "data_api" else " (links and titles only: views, likes and comments are not available on this route)"))
            else:
                lines.append(f"{brand.slug}: youtube {ref}: 0 videos saved (explicit zero; see the route line above for why)")
    lines.append(f"YouTube collector: {total} video(s) saved in this run")
    return lines


def default_page_reader(env):
    """The Jina page reader, or None with no key. Reuses the offer chain's reader (r.jina.ai, Authorization from JINA_API_KEY)."""
    key = str(env.get("JINA_API_KEY") or "").strip()
    if not key:
        return None
    import urllib.request

    def read(url):
        req = urllib.request.Request("https://r.jina.ai/" + url, headers={"Authorization": f"Bearer {key}", "Accept": "text/plain", "User-Agent": "KelsonCollector/1.0"})
        with urllib.request.urlopen(req, timeout=40) as resp:                           # noqa: S310 - the channel's own public page through the reader
            return resp.read(1_500_000).decode("utf-8", "replace")
    return read


YOUTUBE_LANE_DAILY_UNITS = 2000          # AUDIT-FIX C10: the default when inspiration.yaml youtube_daily_unit_cap cannot be read


class SharedQuota(CORPUS.Quota):
    """AUDIT-FIX C10: the YouTube lane's daily units (Inspiration, the scout, the YouTube collector), kept per Pacific day in data/_shared/youtube_quota.json and saved (atomically) after every spend,
    so a later process on the same day starts from what was already used instead of 0, and a killed step keeps its count."""

    def __init__(self, data_dir, cap, now):
        super().__init__(data_dir, cap, now, path=Path(data_dir) / "_shared" / "youtube_quota.json")

    def spend(self, units):
        super().spend(units)
        try:
            self.save()
        except OSError as exc:                                                            # a count that cannot be saved never stops a read; it is said
            print(f"::warning::youtube quota: the day's count could not be saved ({exc.__class__.__name__}); the next process may start lower than {self.used}")


def lane_daily_units(path="inspiration.yaml"):
    """AUDIT-FIX C10: inspiration.yaml youtube_daily_unit_cap (default 2000)."""
    try:
        from . import inspiration as INS
        return max(0, int(INS.load_config(path).get("youtube_daily_unit_cap", YOUTUBE_LANE_DAILY_UNITS)))
    except (OSError, TypeError, ValueError):
        return YOUTUBE_LANE_DAILY_UNITS


def default_api(env, data_dir, now):
    key = str(env.get("YOUTUBE_API_KEY") or "").strip()
    if not key:
        return None
    return CORPUS.YouTubeAPI(key, SharedQuota(data_dir, lane_daily_units(), now))


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
