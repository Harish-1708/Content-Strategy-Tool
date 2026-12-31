"""The AI scout for Inspiration (Follow-up 43 section 8): a researcher that thinks first, searches broadly, follows promising threads within hard bounds, and hands candidates to the existing judging unchanged.

It sits between the sources and the judge and EXTENDS the fixed-query route (both run). It only proposes angles, queries and candidates: it never publishes, approves or writes a brief.
Nothing here names a brand, a product, an occasion, an emotion or an industry: the angles are derived at run time from each brand's own evidence (catalogue, claims, story bank, creative intel, the date, the kept ideas of earlier runs), so a brand added tomorrow works the same way.
Every count and cap is an owner control in inspiration.yaml (scout_*), ON by default, and the values used are printed each run. The model is the ranked lane `inspiration_scout_json` (best measured first, Claude never first); a failure, a timeout or an unusable answer
means the fixed-query route carries on alone and the summary says so. Public routes only: the same archive, YouTube API and public search the existing sources use; nothing here logs in or opens a post."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

JOB = "inspiration_scout"
LANE = "inspiration_scout_json"
STATE = Path("_shared") / "scout_state.json"
KEEP_RUNS = 30

ANGLE_SYSTEM = ("You are a creative researcher for ONE brand's social content. From the brand's own evidence below, think about which emotions, occasions, problems, desires and creative MECHANISMS (a format, a hook, a song feel, a structure) could resonate with that brand's audience, "
                "including mechanisms that work in completely unrelated industries. Then write search ANGLES: each is a short idea plus 1 to 3 plain search queries a person would type on a video or social site to find real posts that use that mechanism. "
                "Search for the mechanism and the feeling, not for the brand's own words. Use only what the evidence supports; invent no facts, numbers or quotes. Do NOT repeat the earlier angles listed. "
                "Answer JSON only: {\"angles\": [{\"angle\": \"short idea\", \"lane\": \"proven|transfer|explore (when the brief asks for lanes)\", \"why\": \"one line tied to the evidence\", \"queries\": [\"query\", ...]}]}")
FOLLOW_SYSTEM = ("You are a creative researcher following promising threads. Below are results found for earlier search angles. Pick the few that look most promising as MECHANISMS and write 1 to 2 new plain search queries for each: related formats, hooks, songs or creators, or the same mechanism in another industry. "
                 "Use only what the results show; invent nothing. Answer JSON only: {\"follow\": [{\"id\": \"result id\", \"why\": \"one line\", \"queries\": [\"query\", ...]}]}")

CONTROLS = {"scout_enabled": True, "scout_angles": 6, "scout_queries_per_angle": 2, "scout_max_queries": 24, "scout_max_rounds": 2, "scout_follow_per_round": 4,
            "scout_per_query": 5, "scout_deadline_seconds": 240, "scout_refresh_days": 7, "scout_drop_after": 3, "scout_recent_runs": 5, "scout_max_tokens": 1800, "scout_extra_judged": 24}


def controls(cfg):
    """The scout's owner controls from the Inspiration settings (defaults here ARE the ON-by-default values)."""
    c = {k: cfg.get(k, v) for k, v in CONTROLS.items()}
    c["scout_enabled"] = c["scout_enabled"] is not False
    for k in CONTROLS:
        if k != "scout_enabled":
            c[k] = max(0, int(c[k]))
    return c


def controls_line(c):
    return ("inspiration scout controls (owner settings, ON by default): " + ", ".join(f"{k[6:]} {c[k]}" for k in CONTROLS if k != "scout_enabled") + f"; scout {'ON' if c['scout_enabled'] else 'OFF'}")


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()[:90]


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def brand_evidence(slug, data_dir, brands_dir, now, inspiration_input, angles=None):
    """Everything the scout is allowed to think from, for one brand, read from what exists: its name, what the catalogue sells, approved claims (the existing brand input), the story bank material, the stored creative intel and the date.
    A missing file is simply absent: nothing is assumed."""
    parts = [f"Brand: {inspiration_input.get('name', slug)}", f"Sells: {inspiration_input.get('sells', '') or 'not known'}"]
    claims = (inspiration_input.get("evidence") or "").strip()
    if claims:
        parts.append("Catalogue and approved claims: " + claims[:700])
    try:
        from . import foundation as FD                                                          # ANSWERS K (wiring): a medical disclosure in the story bank never reaches the scout's prompt
        parts.append("Story bank: " + " ".join(FD.without_medical_disclosures((Path(brands_dir) / slug / "story_bank_material.md").read_text(encoding="utf-8"))[0].split())[:700])
    except OSError:
        pass
    intel = _read(Path(data_dir) / slug / "extras" / "creative_intel.json")
    if intel:
        parts.append("Creative intel (what has worked): " + json.dumps(intel, ensure_ascii=False)[:600])
    try:
        from . import gap_matrix as GM
        brief, _line = GM.evidence(slug, data_dir, int(angles) if angles else int(os.environ.get("SCOUT_ANGLES_HINT", "") or CONTROLS["scout_angles"]))          # FOLLOW-UP 70 item 10: the owner's configured scout_angles, not a fixed six
        if brief:
            parts.append(brief)
        if _line:
            print(_line)
    except Exception as exc:                                                                      # noqa: BLE001 - the idea brief is a help: without it the scout works from the evidence as before
        print(f"gap matrix: not built this run ({exc.__class__.__name__}: {str(exc)[:80]})")
    parts.append(f"Date: {str(now)[:10]} (consider the season and what people are doing around this date)")
    return "\n".join(parts)


def load_state(data_dir):
    s = _read(Path(data_dir) / STATE)
    return s if isinstance(s, dict) else {}


def _stats(state):
    return state.get("angle_stats") if isinstance(state.get("angle_stats"), dict) else {}


def _angle_rows(raw):
    """FOLLOW-UP 50/51 D1/D7: the list of angle objects in the model's answer, whichever common shape it used: {"angles": [...]}, a bare list, {"search_angles"/"ideas"/"results": [...]}, {"angles": {"1": {...}, "2": {...}}} (an object of angles), {"angles": {"angle": ..., "queries": [...]}} (one angle), or the list as JSON text. Inspiration #16 held an 'angles' key that was not a list and read as 'no usable angle'."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for k in ("angles", "search_angles", "ideas", "results"):
            v = raw.get(k)
            if isinstance(v, str):
                try:
                    v = json.loads(v)
                except ValueError:
                    v = None
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                if any(x in v for x in ("angle", "title", "name", "queries", "search_queries")):
                    return [v]
                inner = [x for x in v.values() if isinstance(x, dict)]
                if inner:
                    return inner
    return []


def _query_list(v):
    """The queries as a list: a real list, or one text with the queries on separate lines or after semicolons."""
    if isinstance(v, str):
        v = [x for x in re.split(r"[\n;]+", v) if x.strip()]
    return v if isinstance(v, list) else []


def why_no_angle(raw):
    """One plain cause for an answer that held no usable angle, printed instead of a silent 'no usable angle' (FOLLOW-UP 50 D7)."""
    if raw in (None, "", {}, []):
        return "the model's answer was empty"
    rows = _angle_rows(raw)
    if not rows:
        keys = ", ".join(f"{k} as {type(raw[k]).__name__}" + (f" [{str(raw[k])[:60]}]" if not isinstance(raw[k], (list, dict)) else (f" with keys {sorted(map(str, raw[k]))[:4]}" if isinstance(raw[k], dict) else " (empty)")) for k in sorted(map(str, raw))[:6]) if isinstance(raw, dict) else type(raw).__name__
        return f"the answer had no list of angles (it held: {keys})"
    no_angle = sum(1 for r in rows if not isinstance(r, dict) or not str(r.get("angle") or r.get("title") or r.get("name") or "").strip())
    no_query = sum(1 for r in rows if isinstance(r, dict) and not any(len(" ".join(str(q).split())) >= 4 and "http" not in str(q).lower() for q in _query_list(r.get("queries") if r.get("queries") is not None else r.get("search_queries"))))
    return f"the answer held {len(rows)} angle(s): {no_angle} without an angle text, {no_query} without a usable search query (a query needs 4+ characters and no link)"


def parse_angles(raw, c):
    """[{key, angle, why, queries}] from the model's answer; an angle with no usable query is dropped; texts and counts are cut to the owner's controls. Whatever is wrong with the answer yields fewer angles, never an error."""
    rows = _angle_rows(raw)
    out, seen = [], set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        angle = " ".join(str(r.get("angle") or r.get("title") or r.get("name") or "").split())[:120]
        qs, qseen = [], set()
        for q in _query_list(r.get("queries") if r.get("queries") is not None else r.get("search_queries")):
            q = " ".join(str(q or "").split())[:90]
            if len(q) >= 4 and _key(q) not in qseen and "http" not in q.lower():
                qseen.add(_key(q))
                qs.append(q)
        if not angle or not qs or _key(angle) in seen:
            continue
        seen.add(_key(angle))
        out.append({"key": _key(angle), "angle": angle, "lane": " ".join(str(r.get("lane") or "").split())[:12].lower(), "why": " ".join(str(r.get("why") or "").split())[:160], "queries": qs[:c["scout_queries_per_angle"]]})
    return out


def derive(client, evidence_by_brand, now, state, c, stored=None):
    """(angles, lines). One model call for all brands' evidence together (broad ideas serve every brand), told what the recent runs already used and which angles paid off. Variety is enforced in code too: an angle whose key was used in
    the last `scout_recent_runs` runs is dropped, and an angle that ran `scout_drop_after` times with 0 kept ideas is dropped. Angles that kept ideas before are ordered first. A failure returns ([], lines saying the fixed route carries on)."""
    lines = []
    stats = _stats(state)
    recent = [a for r in (state.get("runs") or [])[-c["scout_recent_runs"]:] for a in r.get("angles", [])]
    winners = sorted((k for k, s in stats.items() if s.get("kept", 0) > 0), key=lambda k: -stats[k]["kept"])
    user = "\n\n".join(evidence_by_brand) + "\n\nEarlier angles (do not repeat): " + (" | ".join(a for a in recent[-30:]) or "none yet") \
        + "\nAngles that produced KEPT ideas (explore their neighbours): " + (" | ".join(stats[k].get("angle", k) for k in winners[:8]) or "none yet") \
        + f"\nWrite up to {c['scout_angles'] + 2} angles."
    try:
        raw = client.json_task(ANGLE_SYSTEM, user, c["scout_max_tokens"])
    except Exception as exc:                                                                     # noqa: BLE001 - the scout never fails the run
        return [], [f"inspiration scout: the angle step failed ({exc.__class__.__name__}: {str(exc)[:100]}); the fixed-query route carries on alone this run"]
    got = parse_angles(raw, c)
    if not got and hasattr(client, "exclude_providers"):                                         # FOLLOW-UP 52 (Inspiration #15/#16/#17: one provider answered with nothing usable, a 6-token reply in #17): the next best provider is asked ONCE
        first_route = str(getattr(client, "last_route", "") or "")
        first_provider = first_route.split("/", 1)[0] if "/" in first_route else ""
        lines.append(f"inspiration scout: the first answer ({first_route or 'route unknown'}) had no usable angle ({why_no_angle(raw)}); asking a different provider once")
        try:
            client.exclude_providers = (first_provider,) if first_provider else ()
            raw = client.json_task(ANGLE_SYSTEM, user, c["scout_max_tokens"])
            got = parse_angles(raw, c)
            lines.append(f"inspiration scout: second answer by {str(getattr(client, 'last_route', '') or 'route unknown')}: " + (f"{len(got)} usable angle(s)" if got else f"still no usable angle ({why_no_angle(raw)})"))
        except Exception as exc:                                                                 # noqa: BLE001
            lines.append(f"inspiration scout: the second provider failed too ({exc.__class__.__name__}: {str(exc)[:100]})")
        finally:
            client.exclude_providers = ()
    if not got:
        return [], lines + [f"inspiration scout: the model returned no usable angle ({why_no_angle(raw)}); the fixed-query route carries on alone this run"]
    used = {_key(a) for a in recent}
    kept, dropped = [], []
    for a in got:
        s = stats.get(a["key"], {})
        if a["key"] in used:
            dropped.append(f"{a['angle']!r} (used in one of the last {c['scout_recent_runs']} runs)")
        elif c["scout_drop_after"] and s.get("runs", 0) >= c["scout_drop_after"] and s.get("kept", 0) == 0:
            dropped.append(f"{a['angle']!r} ({s['runs']} runs, 0 kept)")
        else:
            kept.append(a)
    kept.sort(key=lambda a: -stats.get(a["key"], {}).get("kept", 0))                             # what paid off before is searched first, so a cap cuts the others, never the winners
    kept = kept[:c["scout_angles"]]
    from . import gap_matrix as GM                                                              # FOLLOW-UP 58: schema check, novelty vs the stored banks, and the proven/transfer/explore lanes: all on the live scout path
    print("inspiration scout: " + GM.schema_line(_angle_rows(raw), got))                                # printed, not returned: the returned lines keep their old contract (only drops are listed there)
    lcfg = GM.lane_config()
    if lcfg["enabled"]:
        if stored is not None:
            kept, nline = GM.novelty(kept, stored, float(lcfg["min_novelty"]))
            print("inspiration scout: " + nline)
        kept, lline = GM.assign_lanes(kept, lcfg)
        print("inspiration scout: " + lline)
    if dropped:
        lines.append("inspiration scout: dropped angle(s): " + "; ".join(dropped))
    if not kept:
        lines.append("inspiration scout: every proposed angle was a repeat or a known dead end; the fixed-query route carries on alone this run")
    return kept, lines


def _ref(source, title, text, url, angle, query, parent="", signals=None):
    k = _key(title or text)
    if not k:
        return None
    return {"id": f"{source}-{hashlib.sha1(k.encode()).hexdigest()[:8]}", "source": source, "title": str(title or "")[:160], "text": str(text or "")[:900], "url": url or "",
            "signals": {a: b for a, b in (signals or {}).items() if b not in (None, "")},
            "scout": {"angle": angle["angle"], "angle_key": angle["key"], "lane": angle.get("lane", ""), "query": query, "parent": parent}}


def _why(exc):
    """AUDIT-FIX C06: the class AND the message of a failure (it was the class alone: 'youtube Failure' did not say the daily budget was reached)."""
    msg = " ".join(str(exc).split())[:120]
    return f"{exc.__class__.__name__}: {msg}" if msg else exc.__class__.__name__


def search_once(query, sites, archive_search, youtube_search, web_search, per_query, angle, parent="", breaker=None):
    """[(ref)] and notes for ONE query across every available source (archive, YouTube, and the web sites configured). A source that is not available or fails is said, never fatal.
    AUDIT-FIX C06: with the run's `breaker`, a source switched off for the rest of the run (Serper out of credits, the YouTube budget reached, the archive timing out again and again) is not asked."""
    out, notes = [], []
    _shut = (lambda src: breaker.is_open(src)) if breaker is not None else (lambda src: False)          # noqa: E731
    if archive_search is not None and not _shut("archive"):
        try:
            rows, _said = archive_search(query, per_query)
            if breaker is not None:
                breaker.answered("archive") if rows else breaker.failed("archive", said=_said)
            for r in rows or []:
                x = _ref("archive", r.get("title"), r.get("body"), r.get("url", ""), angle, query, parent, {"upvotes": r.get("score") or r.get("upVotes"), "comments": r.get("numComments") or r.get("num_comments")})
                out.append(x) if x else None
        except Exception as exc:                                                                 # noqa: BLE001
            notes.append(f"archive {_why(exc)}")
            breaker.failed("archive", exc) if breaker is not None else None
    if youtube_search is not None and not _shut("youtube"):
        try:
            rows, _said = youtube_search(query, per_query)
            breaker.answered("youtube") if breaker is not None else None
            for r in rows or []:
                x = _ref("youtube", r.get("title"), r.get("description_line") or r.get("text"), r.get("url", ""), angle, query, parent, {"views": r.get("views"), "likes": r.get("likes"), "comments": r.get("comments")})
                out.append(x) if x else None
        except Exception as exc:                                                                 # noqa: BLE001
            notes.append(f"youtube {_why(exc)}")
            breaker.failed("youtube", exc) if breaker is not None else None
    if web_search is not None:
        for site in sites:
            source = {"": "web", "tiktok.com": "tiktok", "instagram.com": "instagram"}.get(site, "web")
            if _shut("web"):                                                                     # one Serper key behind the open web, TikTok and Instagram: one switch for the three
                continue
            try:
                rows, _said = web_search(query, site, per_query)
                breaker.answered("web") if breaker is not None else None
                for r in rows or []:
                    x = _ref(source, r.get("title"), r.get("snippet"), r.get("url", ""), angle, query, parent, {"posted": str(r.get("date") or "")[:10]})
                    out.append(x) if x else None
            except Exception as exc:                                                             # noqa: BLE001
                notes.append(f"{source} {_why(exc)}")
                breaker.failed("web", exc) if breaker is not None else None
    return out, notes


def follow_threads(client, angles, cfg, c, existing_keys, archive_search=None, youtube_search=None, web_search=None, clock=time.monotonic, breaker=None, say=None):
    """([refs], lines). Round 1 asks each angle's queries; each further round (up to `scout_max_rounds` in all) asks the model which results look most promising and searches its follow-up queries. Hard bounds: total queries, rounds, follow-ups per round, a time cap,
    and a stop when a round finds nothing new. Duplicates (against what the other sources found and against earlier rounds) are dropped before judging. Every ref keeps its provenance: source, query, angle and parent result."""
    sites = list(cfg.get("web_sites") or [""])
    from .inspiration import SayLines
    start, queries_used, seen, refs, lines = clock(), 0, set(existing_keys), [], SayLines(say)          # AUDIT-FIX C09: with say=print each line is printed as it happens
    _live = [n for n, f in (("archive", archive_search), ("youtube", youtube_search), ("web", web_search)) if f is not None]
    stop = "no further round was needed"
    by_angle = {a["key"]: a for a in angles}
    pending = [(q, a, "") for a in angles for q in a["queries"]]
    rnd = 0
    while pending and rnd < max(1, c["scout_max_rounds"]):
        rnd += 1
        new_this_round = []
        for q, a, parent in pending:
            if queries_used >= c["scout_max_queries"]:
                stop = f"the query cap ({c['scout_max_queries']}) was reached"
                break
            if c["scout_deadline_seconds"] and clock() - start > c["scout_deadline_seconds"]:
                stop = f"the time cap ({c['scout_deadline_seconds']} s) was reached"
                break
            if breaker is not None and _live and all(n in breaker.opened for n in _live):          # AUDIT-FIX C06: nothing left to ask
                stop = "every source is switched off for the rest of this run (see the source breaker lines)"
                break
            queries_used += 1
            got, notes = search_once(q, sites, archive_search, youtube_search, web_search, c["scout_per_query"], a, parent, breaker=breaker)
            for note in notes:
                head, _sep, why = note.partition(": ")
                lines.append(f"inspiration scout: query {q!r}: {head} (said, the others go on)" + (f": {why}" if why else ""))
            for r in got:
                k = _key(r["title"] or r["text"])
                if k in seen:
                    continue
                seen.add(k)
                new_this_round.append(r)
        refs.extend(new_this_round)
        lines.append(f"inspiration scout: round {rnd}: {len(new_this_round)} new candidate(s) after dedupe ({queries_used} of {c['scout_max_queries']} queries used)")
        if stop != "no further round was needed":
            break
        if rnd >= c["scout_max_rounds"]:
            stop = f"the round cap ({c['scout_max_rounds']}) was reached"
            break
        if not new_this_round:
            stop = "a round found nothing new"
            break
        shown = new_this_round[:max(c["scout_follow_per_round"] * 3, 6)]
        try:
            raw = client.json_task(FOLLOW_SYSTEM, "\n".join(f"- {r['id']} ({r['source']}, found by {r['scout']['angle']!r}): {r['title']}" for r in shown) + f"\nPick at most {c['scout_follow_per_round']}.", 900)
        except Exception as exc:                                                                 # noqa: BLE001
            stop = f"the follow-up step failed ({exc.__class__.__name__}); what was found is kept"
            break
        by_id = {r["id"]: r for r in shown}
        pending = []
        for row in ((raw.get("follow") if isinstance(raw, dict) else None) or [])[:c["scout_follow_per_round"]]:
            parent = by_id.get(str((row or {}).get("id") if isinstance(row, dict) else ""))
            if not parent:
                continue
            for q in ((row.get("queries") if isinstance(row.get("queries"), list) else []))[:2]:
                q = " ".join(str(q or "").split())[:90]
                if len(q) >= 4 and "http" not in q.lower():
                    pending.append((q, by_angle.get(parent["scout"]["angle_key"], angles[0]), parent["id"]))
        if not pending:
            stop = "the model named no thread worth following"
    lines.append(f"inspiration scout: stopped: {stop}; {queries_used} quer{'y' if queries_used == 1 else 'ies'} issued over {rnd} round(s); {len(refs)} candidate(s) handed to the judge")
    return refs, lines


def chosen_line(shared_dir, route, lane=LANE):
    """The chosen/why/fallback line of item 17 for the scout: which provider/model answered, its rank in the order the retest measured (and when), and a fallback said plainly. `route` is 'provider/model' (the client's last_route) or ''."""
    ranks = _read(Path(shared_dir) / "ai_rankings.json")
    job = (ranks.get("jobs") or {}).get(lane) or {}
    order = [r.get("provider") for r in job.get("ranking") or []]
    if not route:
        return f"inspiration scout model: none answered ({lane}); no measured choice to report"
    provider = route.split("/")[0]
    measured = str(job.get("generated_at") or ranks.get("measured_at") or "")[:10]
    if provider == "claude":
        return f"inspiration scout model: {route} (Claude, the last resort: every free route in the measured order failed or was resting)"
    if not order:
        return f"inspiration scout model: {route}; no measured order for {lane} yet, so the seeded order in ai_lanes.yaml chose it (the next retest measures it)"
    if provider == order[0]:
        from .ai.job_report import route_name                                                 # AUDIT-FIX L10: the order shown as provider/model
        return f"inspiration scout model: {route}, first in the order measured {measured} ({' > '.join(route_name(r) for r in (job.get('ranking') or [])[:3])})"
    pos = order.index(provider) + 1 if provider in order else 0
    return f"inspiration scout model: {route}; the measured order {measured} puts {order[0]} first, so a FALLBACK answered" + (f" (rank {pos} of {len(order)})" if pos else " (not in the measured order)")


def angle_lines(refs, record):
    """Per scout angle, counted from the saved record: gathered this run (the refs), kept (in the list), judged on marketing, set aside, and the reason when 0 were kept. Also returns {angle_key: {...}} for the self-tuning state."""
    ids = {}
    for r in refs:
        s = r.get("scout")
        if s:
            ids.setdefault(s["angle_key"], {"angle": s["angle"], "ids": set()})["ids"].add(r["id"])
    items, aside = record.get("items", []), record.get("set_aside", [])
    out, result = [], {}
    for k, v in ids.items():
        kept = [i for i in items if i.get("id") in v["ids"]]
        away = [a for a in aside if a.get("id") in v["ids"]]
        judged = sum(1 for x in kept + away if x.get("marketing"))
        line = f"inspiration scout angle {v['angle']!r}: gathered {len(v['ids'])}; kept {len(kept)}; judged on marketing {judged}; set aside {len(away)}"
        if not kept:
            why = "everything was set aside (" + ", ".join(sorted({str(a.get('reason') or '')[:40] for a in away})) + ")" if away else "none of its candidates was judged this run (already known from an earlier run, or beyond the judging cap)"
            line += f"; 0 kept because: {why}"
        out.append(line)
        result[k] = {"angle": v["angle"], "gathered": len(v["ids"]), "kept": len(kept)}
    return out, result


def save_state(data_dir, now, state, angles, results, c):
    """Self-tuning evidence: per angle, runs / gathered / kept over time (never a hidden preference): the next run reads it, prints it, and drops or explores by it."""
    stats = dict(_stats(state))
    for a in angles:
        s = stats.get(a["key"], {"angle": a["angle"], "runs": 0, "gathered": 0, "kept": 0})
        r = results.get(a["key"], {"gathered": 0, "kept": 0})
        stats[a["key"]] = {"angle": a["angle"], "runs": s["runs"] + 1, "gathered": s["gathered"] + r["gathered"], "kept": s["kept"] + r["kept"], "last_run": str(now)[:10]}
    runs = (state.get("runs") or []) + [{"at": str(now)[:10], "angles": [a["angle"] for a in angles]}]
    new = {"derived_at": str(now)[:10], "refresh_days": c["scout_refresh_days"], "runs": runs[-KEEP_RUNS:], "angle_stats": stats}
    p = Path(data_dir) / STATE
    from .store import _write_text
    _write_text(p, json.dumps(new, indent=1, sort_keys=True, ensure_ascii=False))                  # AUDIT-FIX L13: atomic (a temporary file moved into place), so a kill mid-write never leaves a cut-off state file
    return new


def staleness_line(state, now, c):
    """Printed every run: when the angles were last derived and whether that is past the refresh cadence. The angles are re-derived every run; this says how long the state the tuning relies on has gone without a fresh derivation."""
    at = str(state.get("derived_at") or "")
    if not at:
        return f"inspiration scout angles: none stored yet; derived fresh now (refresh cadence {c['scout_refresh_days']} days)"
    try:
        from datetime import date
        age = (date.fromisoformat(str(now)[:10]) - date.fromisoformat(at)).days
    except ValueError:
        return f"inspiration scout angles: last derived {at}; age unknown; derived fresh now"
    flag = f" STALE: past the {c['scout_refresh_days']}-day cadence, so the self-tuning figures are old" if age > c["scout_refresh_days"] else ""
    return f"inspiration scout angles: last derived {at} ({age} day(s) ago; refresh cadence {c['scout_refresh_days']} days); derived fresh now{flag}"


def merge(refs, scout_refs):
    """The fixed-query candidates and the scout's candidates alternate, so the judging cap (max_judged) is shared by both routes and neither can crowd the other out."""
    out, a, b = [], list(refs), list(scout_refs)
    while a or b:
        if a:
            out.append(a.pop(0))
        if b:
            out.append(b.pop(0))
    return out
