"""YouTube linter (Stage 5) and retention reader (Stage 6), F17 item 33.

* `lint_concept(concept)`: exact checks on one brief concept that is for YouTube (its format names YouTube, Shorts or a long video). Code, not opinion; every finding is a WARNING, so a brief is never blocked by it.
* `read_retention(csv_text, duration_seconds)`: reads a YouTube Studio "Audience retention" CSV export (a file the person uploads: no login, no cookies) and says how many viewers stay through the hook, where they leave and how the video compares with the usual curve.
"""
import csv
import io
import re

TITLE_MAX = 70                  # YouTube shows about 70 characters of a title in search before it cuts it
HOOK_MAX_WORDS = 30             # the hook is spoken inside the first 5-10 seconds: a long first line is not a hook
SHORTS_MAX_SECONDS = 180        # Shorts may now run up to 3 minutes
CHAPTER_AFTER_SECONDS = 480     # a video longer than this needs chapters (timestamps)
STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "your", "you", "is", "it", "this", "that", "how", "why", "what"}


def is_youtube(concept):
    text = f"{concept.get('format', '')} {concept.get('platform', '')}".lower()
    return any(w in text for w in ("youtube", "shorts", "long-form", "long form"))


def _words(text):
    return [w for w in re.findall(r"[a-z0-9']+", str(text or "").lower()) if w not in STOP and len(w) > 2]


def _seconds(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)?\s*(?:\d+)?\s*(min|minute|m\b|sec|second|s\b)", str(text or "").lower())
    if not m:
        return None
    value = float(m.group(1))
    return value * 60 if m.group(2).startswith(("min", "m")) else value


def lint_concept(concept):
    """[{rule, severity: 'warning', message}] for one concept; [] when it is not for YouTube or passes."""
    if not is_youtube(concept):
        return []
    out = []

    def warn(rule, message):
        out.append({"rule": rule, "severity": "warning", "message": message})
    name, hook, script = str(concept.get("name") or ""), str(concept.get("hook") or ""), str(concept.get("script") or "")
    if len(name) > TITLE_MAX:
        warn("yt_title_length", f"the title is {len(name)} characters; YouTube cuts a title near {TITLE_MAX}, so the end would not be seen")
    if len(hook.split()) > HOOK_MAX_WORDS:
        warn("yt_hook_length", f"the hook is {len(hook.split())} words; it is spoken in the first seconds, so keep it to {HOOK_MAX_WORDS} or fewer")
    caps = [w for w in re.findall(r"\b[A-Z]{3,}\b", name) if w not in ("DIY", "USA", "FAQ")]
    if len(caps) > 1:
        warn("yt_title_caps", f"the title shouts in capitals ({', '.join(caps[:3])}); one capitalised word at most")
    title_words = set(_words(name))
    if title_words and script and len(title_words & set(_words(script + " " + hook))) / len(title_words) < 0.5:
        warn("yt_title_promise", "less than half of the title's words appear in the hook or script: the video may not deliver what the title promises")
    length = _seconds(concept.get("format"))
    fmt = str(concept.get("format") or "").lower()
    if "short" in fmt and length and length > SHORTS_MAX_SECONDS:
        warn("yt_shorts_length", f"a Short is at most {SHORTS_MAX_SECONDS} seconds; this one is {length:g}")
    if length and length > CHAPTER_AFTER_SECONDS and not re.search(r"\b\d{1,2}:\d{2}\b", script):
        warn("yt_chapters", "a video this long needs chapters: add timestamps (0:00 ...) to the script so viewers can jump")
    return out


def _pct(value):
    s = str(value or "").strip().replace("%", "").replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v / 100 if v > 1.5 else v


def read_retention(csv_text, duration_seconds=0):
    """Reads Studio's retention export. Accepts a position column ('Video position (%)', 'Elapsed video time ratio', or seconds) and a retention column ('Absolute audience retention (%)', 'Audience watch ratio'). Returns {points, hook_hold, mid_hold, end_hold, biggest_drop, lines}; a file with no readable pair gives {'lines': [why]}."""
    rows = list(csv.DictReader(io.StringIO(str(csv_text or "").strip())))
    if not rows:
        return {"points": 0, "lines": ["retention: the file has no rows"]}
    cols = list(rows[0])
    pos_col = next((c for c in cols if re.search(r"position|elapsed|time|second", c, re.I)), None)
    ret_col = next((c for c in cols if re.search(r"retention|watch ratio|watching", c, re.I)), None)
    if not pos_col or not ret_col:
        return {"points": 0, "lines": [f"retention: could not find a position column and a retention column in: {', '.join(cols)[:160]}"]}
    seconds_mode = "second" in pos_col.lower() or (duration_seconds and any((_f(r[pos_col]) or 0) > 1.5 for r in rows) and "%" not in pos_col)
    pts = []
    for r in rows:
        x, y = _f(r[pos_col]), _pct(r[ret_col])
        if x is None or y is None:
            continue
        pts.append(((x / duration_seconds if seconds_mode and duration_seconds else (x / 100 if x > 1.5 else x)), y))
    pts.sort()
    if len(pts) < 3:
        return {"points": len(pts), "lines": ["retention: fewer than 3 readable points"]}

    def at(frac):
        return min(pts, key=lambda p: abs(p[0] - frac))[1]
    first = at(min(0.05, 5 / duration_seconds) if duration_seconds else 0.05)
    mid, end = at(0.5), at(0.95)
    drop = max(((pts[i][1] - pts[i + 1][1], pts[i][0], pts[i + 1][0]) for i in range(len(pts) - 1)), key=lambda t: t[0])
    where = lambda f: (f"{f * duration_seconds:.0f}s" if duration_seconds else f"{f:.0%} in")   # noqa: E731
    lines = [f"retention: {first:.0%} are still watching after the first {'5 s' if duration_seconds else '5%'} (the hook); {mid:.0%} at the half-way point; {end:.0%} near the end.",
             f"retention: the steepest drop is {drop[0]:.0%} of viewers between {where(drop[1])} and {where(drop[2])}."]
    lines.append("retention: the hook loses most of the audience (under 70% stay): rewrite the first line." if first < 0.7 else "retention: the hook holds (70% or more stay through the start).")
    return {"points": len(pts), "hook_hold": round(first, 3), "mid_hold": round(mid, 3), "end_hold": round(end, 3), "biggest_drop": {"lost": round(drop[0], 3), "from": round(drop[1], 3), "to": round(drop[2], 3)}, "lines": lines}


def read_heatmap(info, duration_seconds=0):
    """Open-source retention route (no Studio export, no login): yt-dlp's 'heatmap' field (YouTube's public 'Most replayed' graph) for any public video.
    It is RELATIVE replay interest (1.0 = the most replayed moment), not the share of viewers still watching, so the lines say so. Returns the same shape as read_retention."""
    segs = [h for h in (info or {}).get("heatmap") or [] if isinstance(h, dict) and _f(h.get("value")) is not None and _f(h.get("end_time")) is not None]
    if len(segs) < 3:
        return {"points": len(segs), "lines": ["retention: this video has no public 'Most replayed' graph (YouTube shows it only on videos with enough views); nothing to read"]}
    total = float(duration_seconds or (info or {}).get("duration") or 0) or max(_f(h["end_time"]) for h in segs)
    segs.sort(key=lambda h: _f(h.get("start_time")) or 0)
    third = total / 3
    avg = lambda a, b: (lambda v: sum(v) / len(v) if v else 0.0)([_f(h["value"]) for h in segs if a <= ((_f(h.get("start_time")) or 0) + _f(h["end_time"])) / 2 < b])   # noqa: E731
    first, mid, last = avg(0, third), avg(third, 2 * third), avg(2 * third, total + 1)
    peak = max(segs, key=lambda h: _f(h["value"]))
    lo = min(segs[: max(1, len(segs) // 2)] if len(segs) > 4 else segs, key=lambda h: _f(h["value"]))
    lines = ["retention (open-source 'Most replayed', relative replay interest, not the share of viewers still watching): "
             f"first third {first:.0%}, middle third {mid:.0%}, last third {last:.0%} of the peak.",
             f"retention: the most replayed moment is at {_f(peak.get('start_time')) or 0:.0f}s; the quietest stretch of the first half is at {_f(lo.get('start_time')) or 0:.0f}s."]
    lines.append("retention: replay interest is lowest in the opening third: look at the hook." if first < min(mid, last) else "retention: the opening third is not the weakest part.")
    return {"points": len(segs), "kind": "heatmap", "first_third": round(first, 3), "mid_third": round(mid, 3), "last_third": round(last, 3), "peak_at": _f(peak.get("start_time")) or 0, "lines": lines}


def _f(value):
    try:
        return float(str(value).strip().replace("%", "").replace(",", "."))
    except ValueError:
        return None
