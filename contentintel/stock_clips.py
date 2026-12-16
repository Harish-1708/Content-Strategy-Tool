"""FOLLOW-UP 32 RF4: stock footage from PIXABAY (free, key in the PIXABAY_API_KEY secret, name only ever printed). Pexels is dropped.

For each concept of the brand's last ready brief, the footage phrases (draft_media.terms_for) are searched on Pixabay's video API; the clips found are recorded in
data/<brand>/extras/stock_clips.json with their licence line and credit, and a clip's small file is downloaded to a draft folder when asked. NOTHING is published: a clip here is only
material for a draft. A search that finds nothing is said, never forced: 0 clips is printed as 0 with the reason."""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

API = "https://pixabay.com/api/videos/"
LICENCE = "Pixabay Content Licence (free to use, no attribution required; the credit line is kept anyway)"


def search(term, key, get, per_page=5):
    """[{id, url (small mp4), page, user, duration, tags, term}] for ONE phrase, or ([], why) when the call failed. `get(url)` returns (status, parsed JSON)."""
    if not str(key or "").strip():
        return [], "PIXABAY_API_KEY is not set in this run"
    url = API + "?" + urllib.parse.urlencode({"key": key, "q": term, "per_page": max(3, int(per_page)), "safesearch": "true"})
    try:
        status, data = get(url)
    except Exception as exc:                                                              # noqa: BLE001 - the reason is the answer
        return [], f"{exc.__class__.__name__}: {re.sub(r'key=[^&\\s]+', 'key=[SET]', str(exc))[:120]}"
    if status != 200 or not isinstance(data, dict):
        return [], f"Pixabay answered HTTP {status}" + (" (rate limit: the search is repeated next run)" if status == 429 else "")
    hits = []
    for h in data.get("hits") or []:
        vids = h.get("videos") or {}
        pick = vids.get("tiny") or vids.get("small") or vids.get("medium") or {}
        if pick.get("url"):
            hits.append({"id": h.get("id"), "url": pick["url"], "page": h.get("pageURL") or "", "user": h.get("user") or "", "duration": h.get("duration"), "tags": str(h.get("tags") or "")[:120], "term": term})
    return hits, ""


_SKIP = {"the", "and", "with", "for", "your", "from", "into", "that", "this", "video", "videos", "clip", "footage", "free", "stock"}


def _w(text):
    import re as _r
    return {x for x in _r.findall(r"[a-z]{3,}", str(text).lower()) if x not in _SKIP}


def _topic_words(concept, phrases):
    """The words that make a clip about THIS concept: its product, name, angle, visual direction and the phrases searched. Derived from the concept itself, no brand or product word list."""
    own = " ".join(str((concept or {}).get(k) or "") for k in ("product", "name", "angle", "visual_direction")) + " " + " ".join(phrases)
    return {x.rstrip("s") for x in _w(own)}


def relevant(hit, topic):
    """A hit is used only when at least one of its tags (stem) is one of the concept's words."""
    tags = {x.rstrip("s") for x in _w(hit.get("tags", ""))}
    return bool(tags & topic)


MIN_PHRASE_FIT = 0.5                                                                      # FOLLOW-UP 45 item 10: the share of the SEARCHED PHRASE's words that a clip's tags must carry (a two-word phrase needs one of its words, a three-word phrase two)


def phrase_fit(hit, phrase):
    """The share (0 to 1) of the phrase's content words (stems) found in the hit's tags: 'soft cotton overalls' against tags 'cotton, fabric, texture' is 0.33 and is left out; a hit about the whole phrase is 1.0. A phrase with no content word fits nothing."""
    want = {x.rstrip("s") for x in _w(phrase)}
    if not want:
        return 0.0
    tags = {x.rstrip("s") for x in _w(hit.get("tags", ""))}
    return len(want & tags) / len(want)


def gather(slug, concepts, terms_for, key, get, limit_terms=3, per_term=3, min_fit=MIN_PHRASE_FIT):
    """Search the footage phrases of every concept. Returns (clips, lines): every clip once (by id), and the lines that say what was searched and found per concept (an explicit 0 when nothing)."""
    clips, lines, seen = [], [], set()
    dropped_total = 0
    for n, concept in enumerate(concepts, start=1):
        raw = terms_for(concept)
        raw = ", ".join(str(x) for x in raw) if isinstance(raw, (list, tuple)) else str(raw)           # a list of phrases or one comma text; never walked character by character (Batch 3 #29 searched 's', 'w', 'o')
        phrases = [p.strip() for p in raw.split(",") if len(p.strip()) > 2][:limit_terms]
        found = 0
        off_topic = []
        topic = _topic_words(concept, phrases)
        why = ""
        empty = []
        for phrase in phrases:
            hits, why = search(phrase, key, get, per_page=per_term)
            if why:
                break
            if not hits:
                empty.append(phrase)
            for h in hits[:per_term]:
                fit = phrase_fit(h, phrase)
                if not relevant(h, topic) or fit < min_fit:
                    off_topic.append(f"{h.get('id')} ('{str(h.get('tags'))[:40]}', {fit:.0%} of '{phrase}')")
                    continue
                if h["id"] not in seen:
                    seen.add(h["id"])
                    clips.append({**h, "concept": n, "licence": LICENCE, "credit": f"{h['user']} on Pixabay ({h['page']})".strip()})
                    found += 1
        lines.append(f"stock clips: {slug}: concept {n}: searched {', '.join(phrases) or 'nothing (no footage phrase)'}: {found} clip(s) found" + (f"; stopped: {why}" if why else ""))
        dropped_total += len(off_topic)
        if off_topic:
            lines.append(f"stock clips: {slug}: concept {n}: {len(off_topic)} hit(s) left out as not about this concept (their tags share no word with its product, angle or footage phrases, or carry under the minimum share of the searched phrase's words): " + "; ".join(off_topic[:4]))
        for phrase in empty:                                                                  # a zero-hit phrase is named, right after the concept's line
            lines.append(f"stock clips: {slug}: concept {n}: Pixabay answered HTTP 200 for '{phrase}' with no usable clip (no hit, or a hit without a downloadable file)")
    lines.append(f"stock clips: {slug}: {dropped_total} hit(s) were dropped by the topic and phrase-fit rules (a hit must carry at least {MIN_PHRASE_FIT:.0%} of the searched phrase's words and share a word with the concept's topic); the rest of any shortfall is repeats of a clip already counted, so a clip is never lost silently")
    lines.append(f"stock clips: {slug}: {len(clips)} clip(s) found in all (Pixabay, licence kept with each; nothing published)")
    return clips, lines


def save(path, slug, clips, now):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"slug": slug, "checked_at": now, "source": "pixabay", "licence": LICENCE, "count": len(clips), "clips": clips}, indent=1), encoding="utf-8")
    return path


def credits_text(slug, used, now=""):
    """FOLLOW-UP 46 item 10: the credit and licence of every stock clip cut into a draft, as a plain text a person can attach to the draft: one block per clip (id, credit line, page, licence). Pixabay needs no attribution; the credit is kept anyway. '' when no clip was used."""
    used = [c for c in used if isinstance(c, dict)]
    if not used:
        return ""
    head = [f"Stock footage credits for {slug} ({str(now)[:10] or 'undated'}): {len(used)} clip(s) cut into the draft", f"Licence: {LICENCE}", ""]
    body = [f"- clip {c.get('id')}: {c.get('credit') or 'no credit line recorded'}; page {c.get('page') or 'n/a'}; concept {c.get('concept')}; licence kept: {c.get('licence') or LICENCE}" for c in used]
    return "\n".join(head + body) + "\n"


MAX_BYTES = 20 * 1024 * 1024


def download(clips, outdir, fetch):
    """Download the small file of every clip into outdir (<id>.mp4). fetch(url) -> bytes. Returns ({clip id: {path, ...}}, lines). A clip that cannot be fetched, or that is empty or larger than 20 MB, is left out and SAID."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    got, lines = {}, []
    for c in clips:
        try:
            data = fetch(c["url"])
        except Exception as exc:                                                              # noqa: BLE001 - one clip failing never stops the rest
            lines.append(f"stock clips: clip {c.get('id')}: not downloaded ({exc.__class__.__name__})")
            continue
        if not data or len(data) < 5000 or len(data) > MAX_BYTES:
            lines.append(f"stock clips: clip {c.get('id')}: not used ({len(data or b'')} bytes: empty, too small to be a video, or over 20 MB)")
            continue
        path = outdir / f"{c['id']}.mp4"
        path.write_bytes(data)
        got[c["id"]] = {**c, "path": str(path), "bytes": len(data)}
    lines.append(f"stock clips: {len(got)} of {len(clips)} clip(s) downloaded")
    return got, lines
