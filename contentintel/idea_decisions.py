# ANSWERS-5: new module: who decided each Idea Bank row (people and AI agents), the decision history, and the high-confidence AI auto-decide for rows nobody has decided
"""ANSWERS-5 (Harish, 22 Dec 2026): Idea Bank decisions by MANY markers. Anyone on the internal team, and sometimes an AI agent, marks Use / Maybe / Skip; the tool will become a website.

What this module does (and the rules it enforces in code):
  * WHO decided. The Idea Bank tab gets two owner columns at its END (found by header NAME, never by position: Swoveralls has Decision in column Z, DudeRobe and DeFi Snacks in AF):
      'Decided by'  a person types their name; an AI agent's decision reads 'AI: <provider/model>'.
      'AI reason'   the AI's short reasoning for a decision it made (the Notes column stays the people's own and is never written).
  * HISTORY. Every live read of the Decision column is compared with the brand's decision log (data/<brand>/ideabank/decision_log.json): when a decision first appeared and by whom, and every later change, are
    appended (nothing is ever removed from the history).
  * AI AUTO-DECIDE (owner switch quality.yaml idea_auto_decide.enabled, ON by default). Only rows whose Decision AND Decided by are empty; only at or above the confidence line (quality.yaml
    idea_auto_decide.min_confidence); never a row about the brand itself (the brand's own posts are already left out of the bank, and this checks again); never a row a person ever decided or
    changed (a person's later flip, or clearing the AI's decision, always wins and is never undone); never Notes. Free pool first, Claude last, through the router and its own ranked lane
    (idea_decide_json). Before anything is written the rows are read once more and a cell that is no longer empty is left alone.
Nothing here deletes a row or a decision."""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

import yaml

DECIDED_BY = "Decided by"
AI_REASON = "AI reason"
MANUAL_COLUMNS = (DECIDED_BY, AI_REASON)                  # appended at the END of the Idea Bank tab, header only; their cells belong to the people (and to the AI only where empty)
AI_PREFIX = "AI:"
LOG_NAME = "decision_log.json"
CONFIG = Path(__file__).resolve().parent.parent / "quality.yaml"
DEFAULTS = {"enabled": True, "min_confidence": 0.85, "max_rows_per_run": 40, "batch_size": 10}
WORDS = {"use": "Use", "maybe": "Maybe", "skip": "Skip"}
LANE_JOB = "idea_decide"

SYSTEM = ("You help a marketing team triage an Idea Bank: reference ads and posts from OTHER brands that might inspire this brand's own content. For each item decide use (worth building a brief from now), "
          "maybe (possibly useful, a person should look) or skip (not useful for this brand), with a confidence from 0 to 1 and one short reason a person can check. Be conservative: give a confidence of 0.85 "
          "or more only when the answer is clear from the item itself. Never decide about an item that is the brand's own content: answer skip with confidence 0 for it. "
          'Reply with JSON only: {"decisions": [{"id": "<item id>", "decision": "use|maybe|skip", "confidence": 0.0, "reason": "<one sentence>"}]}.')
PROBE_USER = ("Brand: Probe Brand (soft organic cotton overalls for adults).\n\nItems:\n"
              "- IB-9001: competitor ad, 120 days running: a POV unboxing of soft cotton overalls with a strong first-second hook; relevance 92, resonance 88\n"
              "- IB-9002: a car tyre shop's post about wheel balancing; relevance 3, resonance 10")


def load_config(path=CONFIG):
    """The owner's settings for AI auto-decide (quality.yaml idea_auto_decide); a missing file or key keeps the default, which is ON."""
    cfg = dict(DEFAULTS)
    try:
        section = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("idea_auto_decide") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        section = {}
    if not isinstance(section, dict):
        section = {}
    if isinstance(section.get("enabled"), bool):
        cfg["enabled"] = section["enabled"]
    if isinstance(section.get("min_confidence"), (int, float)) and not isinstance(section["min_confidence"], bool) and 0.5 <= float(section["min_confidence"]) <= 1.0:
        cfg["min_confidence"] = float(section["min_confidence"])            # never below 0.5: a coin flip is not high confidence
    for key in ("max_rows_per_run", "batch_size"):
        if isinstance(section.get(key), int) and not isinstance(section[key], bool) and section[key] >= 1:
            cfg[key] = int(section[key])
    return cfg


def is_ai(text):
    return str(text or "").strip().lower().startswith(AI_PREFIX.lower())


def columns(header):
    """{id, decision, notes, decided_by, ai_reason} -> column index (or None), found by header NAME (case and spaces ignored). Decision is the column named 'Decision', else the first whose name starts with it."""
    low = [str(h or "").strip().lower() for h in header]

    def at(name):
        return low.index(name) if name in low else None
    dec = at("decision")
    if dec is None:
        dec = next((i for i, h in enumerate(low) if h.startswith("decision")), None)
    return {"id": at("idea_id"), "decision": dec, "notes": at("notes"), "decided_by": at(DECIDED_BY.lower()), "ai_reason": at(AI_REASON.lower())}


def _cell(row, i):
    return "" if i is None or i >= len(row) or row[i] is None else str(row[i]).strip()


# ---------------------------------------------------------------------------------------------------------------------
# the history: when a decision first appeared and by whom, every later change
# ---------------------------------------------------------------------------------------------------------------------

def log_path(data_dir, slug):
    return Path(data_dir) / slug / "ideabank" / LOG_NAME


def load_log(data_dir, slug):
    try:
        got = json.loads(log_path(data_dir, slug).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) and isinstance(got.get("rows"), dict) else {"rows": {}}
    except (OSError, ValueError):
        return {"rows": {}}


def save_log(data_dir, slug, log):
    path = log_path(data_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(log, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_history(data_dir, slug, decisions, now=None):
    """Compare a live read ({idea_id: {decision, notes, decided_by?}}) with the log and append what changed. Returns {first, changed, human_flips}.
    A decision whose Decided by names the AI and equals what the AI wrote is the AI's own (no change); any other change of a row the AI decided is a PERSON's flip: recorded, and the AI never decides
    that row again. A person's name is taken from Decided by; when it is blank the history says so."""
    now = now or _now()
    log = load_log(data_dir, slug)
    rows = log["rows"]
    out = {"first": 0, "changed": 0, "human_flips": 0}
    for iid, got in sorted((decisions or {}).items()):
        got = got or {}
        decision = str(got.get("decision") or "")
        by_cell = str(got.get("decided_by") or "").strip()
        row = rows.get(iid)
        if row is None and not decision:
            continue
        row = rows.setdefault(iid, {"first": None, "current": {"decision": "", "by": "", "source": ""}, "history": [], "human": False, "ai_decided": False})
        cur = row["current"]
        if cur.get("source") == "ai":
            if decision == cur.get("decision") and (not by_cell or is_ai(by_cell)):
                continue                                                                    # the AI's own decision, read back: nothing changed
            human, flip = True, True                                                        # any other change of a row the AI decided is a person's flip
            by = by_cell if by_cell and not is_ai(by_cell) else ("a person (the Decided by cell still names the AI)" if by_cell else "not named (Decided by is blank)")
        else:
            by = by_cell or "not named (Decided by is blank)"
            if decision == cur.get("decision") and by == cur.get("by"):
                continue
            human, flip = not is_ai(by_cell), False                                         # 'AI: ...' typed by an outside AI agent is that agent's decision, not a person's
        entry = {"at": now, "decision": decision or "(cleared)", "by": by, "source": "sheet"}
        row["history"].append(entry)
        row["current"] = {"decision": decision, "by": by, "source": "sheet"}
        if human:
            row["human"] = True
        if flip:
            out["human_flips"] += 1
        if row["first"] is None and decision:
            row["first"] = entry
            out["first"] += 1
        else:
            out["changed"] += 1
    if out["first"] or out["changed"]:
        log["updated"] = now
        save_log(data_dir, slug, log)
    return out


def record_ai(data_dir, slug, done, now=None):
    """Record decisions the AI wrote ([{id, decision, by, confidence, reason}]) in the history."""
    if not done:
        return
    now = now or _now()
    log = load_log(data_dir, slug)
    for d in done:
        row = log["rows"].setdefault(d["id"], {"first": None, "current": {}, "history": [], "human": False, "ai_decided": False})
        entry = {"at": now, "decision": d["decision"], "by": d["by"], "source": "ai", "confidence": d["confidence"], "reason": d["reason"][:300]}
        row["history"].append(entry)
        row["current"] = {"decision": d["decision"], "by": d["by"], "source": "ai"}
        row["ai_decided"] = True
        if row["first"] is None:
            row["first"] = entry
    log["updated"] = now
    save_log(data_dir, slug, log)


def history_line(data_dir, slug):
    rows = load_log(data_dir, slug)["rows"]
    if not rows:
        return f"{slug}: Idea Bank decision history: none recorded yet (data/{slug}/ideabank/{LOG_NAME} starts with the first live read that finds a decision)"
    by = {}
    for r in rows.values():
        who = (r.get("current") or {}).get("by") or "?"
        by["AI" if is_ai(who) else who] = by.get("AI" if is_ai(who) else who, 0) + 1
    flips = sum(1 for r in rows.values() if r.get("ai_decided") and r.get("human"))
    return (f"{slug}: Idea Bank decision history: {len(rows)} row(s) with a recorded decision, current decider: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items(), key=lambda x: -x[1])[:6])
            + f"; {flips} AI decision(s) later changed by a person (those rows are never decided by the AI again)")


# ---------------------------------------------------------------------------------------------------------------------
# AI auto-decide
# ---------------------------------------------------------------------------------------------------------------------

def _a1(row, col):
    letters, n = "", col
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{row}"


def _item_line(iid, item):
    m = item.get("metrics") or {}
    bits = [str(item.get("platform") or ""), str(item.get("kind") or "")]
    if m.get("days_running"):
        bits.append(f"{m['days_running']} days running")
    for k in ("likes", "comments", "shares", "views"):
        if m.get(k) not in (None, ""):
            bits.append(f"{k} {m[k]}")
    rel, res = item.get("relevance_score", item.get("fit")), item.get("resonance_score")
    text = " ".join(str(item.get(k) or "") for k in ("title", "text", "mechanism", "concept")).split()
    return (f"- {iid}: " + ", ".join(b for b in bits if b) + f"; relevance {rel if rel is not None else '?'}, resonance {res if res is not None else '?'}, score {item.get('score')}: "
            + " ".join(text)[:420])


def parse_decisions(raw, ids):
    """{id: (decision, confidence, reason)} from the model's answer; anything malformed, unknown or about an id it was not asked is dropped (never guessed)."""
    out = {}
    rows = raw.get("decisions") if isinstance(raw, dict) else None
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        iid, dec = str(r.get("id") or "").strip(), str(r.get("decision") or "").strip().lower()
        try:
            conf = float(r.get("confidence"))
        except (TypeError, ValueError):
            continue
        reason = " ".join(str(r.get("reason") or "").split())
        if iid in ids and dec in WORDS and 0.0 <= conf <= 1.0 and reason:
            out[iid] = (dec, conf, reason[:300])
    return out


def probe_score(out):
    """The pool retest's check for the idea_decide_json lane: the clear fit is use with high confidence, the unrelated tyre shop is skip."""
    got = parse_decisions(out, {"IB-9001", "IB-9002"})
    a, b = got.get("IB-9001"), got.get("IB-9002")
    return round(0.5 * bool(a and a[0] == "use" and a[1] >= 0.7) + 0.5 * bool(b and b[0] == "skip"), 3)


def candidates(values, bank, brand, data_dir, slug):
    """(rows the AI may decide [(idea_id, item)], {why skipped: count}). Only rows whose Decision AND Decided by are empty, kept in the bank, not about the brand itself, never decided or changed by a person."""
    from . import ideabank as ib
    if not values:
        return [], {"no Idea Bank rows": 1}
    col = columns(values[0])
    if col["id"] is None or col["decision"] is None:
        return [], {"the tab has no idea_id and Decision columns": 1}
    log = load_log(data_dir, slug)["rows"]
    out, skipped, seen = [], {}, set()

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    for row in values[1:]:
        iid = _cell(row, col["id"])
        if not re.fullmatch(r"IB-\d{4,}", iid) or iid in seen:
            continue
        seen.add(iid)
        if _cell(row, col["decision"]):
            skip("already decided in the sheet")
            continue
        if _cell(row, col["decided_by"]) or _cell(row, col["ai_reason"]):
            skip("Decided by or AI reason already filled")
            continue
        hist = log.get(iid) or {}
        if hist.get("human") or hist.get("history"):
            skip("decided or changed before (a person's flip always wins)")
            continue
        item = (bank.get("items") or {}).get(iid)
        if not item or ib.state_of(item) != "kept":
            skip("not a kept Idea Bank item")
            continue
        safe = {"handle": item.get("handle") or "", "url": item.get("url") or "", "title": item.get("title") or "", "text": item.get("text") or "", "page_id": item.get("page_id") or ""}
        if brand is not None and ib.own_reason(brand, (), safe):
            skip("about the brand itself")
            continue
        out.append((iid, item))
    return out, skipped


def auto_decide(brand, bank, ws, client, *, data_dir, cfg=None, call=None, budget=None, now=None):
    """Decide the open rows of one brand's Idea Bank tab where the AI is confident. Returns {enabled, decided: [...], below, asked, skipped, errors, lines}. Never raises for a model or sheet problem."""
    cfg = cfg or load_config()
    call = call or (lambda fn, *a, **k: fn(*a, **k))
    slug = brand.slug
    rep = {"enabled": cfg["enabled"], "decided": [], "below": [], "asked": 0, "skipped": {}, "errors": [], "lines": []}
    if not cfg["enabled"]:
        rep["lines"].append(f"{slug}: AI auto-decide: OFF (switched off by the owner: quality.yaml idea_auto_decide.enabled); every Decision stays the people's")
        return rep
    if client is None:
        rep["lines"].append(f"{slug}: AI auto-decide: no AI client in this run (neither a free-pool provider nor Claude is configured): 0 rows decided")
        return rep
    values = call(ws.get_all_values)
    todo, rep["skipped"] = candidates(values, bank, brand, data_dir, slug)
    todo = sorted(todo, key=lambda x: -float(x[1].get("score") or 0))[:cfg["max_rows_per_run"]]
    job = client.for_job(LANE_JOB) if callable(getattr(client, "for_job", None)) else client
    if job is client and todo:
        rep["errors"].append("this client has no free-pool lane (the owner's routing, services.ai_gateway.routes.idea_bank, does not send the Idea Bank to the gateway): Claude was asked directly")
    context = f"Brand: {brand.name}" + (f" ({brand.domain})" if getattr(brand, "domain", "") else "") + "."
    planned = {}
    for start in range(0, len(todo), cfg["batch_size"]):
        batch = todo[start:start + cfg["batch_size"]]
        claude_ok = budget.take() if budget is not None else True
        routed = hasattr(client, "allow_claude")
        if routed:
            client.allow_claude = claude_ok
            client.last_route = ""
        elif not claude_ok:
            rep["errors"].append("the monthly Claude allowance is used up and no free-pool route is configured")
            break
        rep["asked"] += 1
        try:
            raw = job.json_task(SYSTEM, context + "\n\nItems:\n" + "\n".join(_item_line(i, it) for i, it in batch), 120 + 90 * len(batch))
        except Exception as exc:                                                                    # noqa: BLE001 - a failed batch leaves its rows for a person
            if budget is not None and claude_ok and routed and not str(getattr(client, "last_route", "")).startswith("claude"):
                budget.give_back()
            rep["errors"].append(f"{len(batch)} row(s) not decided: {exc.__class__.__name__}: {str(exc)[:120]}")
            continue
        route = str(getattr(client, "last_route", "") or getattr(job, "last_route", "") or "") or f"claude/{getattr(client, 'model', '') or 'unknown model'}"
        if budget is not None and claude_ok and routed and not route.startswith("claude"):
            budget.give_back()                                                                  # the free pool answered: not a Claude call
        for iid, (dec, conf, reason) in parse_decisions(raw, {i for i, _ in batch}).items():
            if conf >= cfg["min_confidence"]:
                planned[iid] = {"id": iid, "decision": dec, "confidence": round(conf, 2), "reason": reason, "by": f"{AI_PREFIX} {route}"}
            else:
                rep["below"].append(iid)
    if planned:
        rep["decided"] = write_decisions(ws, planned, call, rep)
        record_ai(data_dir, slug, rep["decided"], now)
    rep["lines"] = summary_lines(slug, rep, cfg)
    return rep


def write_decisions(ws, planned, call, rep):
    """Write Decision, Decided by and AI reason for the planned rows, after ONE more read: a row whose key moved is written where it now is (only when exactly one row holds it); a row whose Decision,
    Decided by or AI reason is no longer empty (a person typed meanwhile) is left alone; a header that lacks the columns writes nothing. Returns the decisions really written."""
    fresh = call(ws.get_all_values)
    if not fresh:
        return []
    col = columns(fresh[0])
    if None in (col["id"], col["decision"], col["decided_by"], col["ai_reason"]):
        rep["errors"].append("the Idea Bank tab lacks the Decided by / AI reason columns (the Sheets update adds them at the end): nothing was written")
        return []
    where = {}
    for n, row in enumerate(fresh[1:], start=2):
        where.setdefault(_cell(row, col["id"]), []).append(n)
    updates, done = [], []
    for iid, d in sorted(planned.items()):
        rows = where.get(iid) or []
        if len(rows) != 1:
            rep["errors"].append(f"{iid}: not written (its row is gone or appears twice)")
            continue
        row = fresh[rows[0] - 1]
        if _cell(row, col["decision"]) or _cell(row, col["decided_by"]) or _cell(row, col["ai_reason"]):
            rep["skipped"]["a person filled the row while the AI was deciding"] = rep["skipped"].get("a person filled the row while the AI was deciding", 0) + 1
            continue
        for c, v in ((col["decision"], WORDS[d["decision"]]), (col["decided_by"], d["by"]), (col["ai_reason"], f"{d['reason']} (confidence {d['confidence']:.2f})")):
            updates.append({"range": _a1(rows[0], c + 1), "values": [[v]]})
        done.append(d)
    for i in range(0, len(updates), 90):
        call(ws.batch_update, updates[i:i + 90])
    return done


def summary_lines(slug, rep, cfg):
    by = {}
    for d in rep["decided"]:
        by[d["decision"]] = by.get(d["decision"], 0) + 1
    models = sorted({d["by"] for d in rep["decided"]})
    lines = [f"{slug}: AI auto-decide: ON (owner switch quality.yaml idea_auto_decide.enabled); {len(rep['decided'])} row(s) decided by the AI"
             + (f" (Use {by.get('use', 0)}, Maybe {by.get('maybe', 0)}, Skip {by.get('skip', 0)}) by {', '.join(models)}" if rep["decided"] else "")
             + f"; only at confidence {cfg['min_confidence']:.2f} or more; {len(rep['below'])} row(s) below that line left for a person; {rep['asked']} AI call(s)"
             + ("; not considered: " + ", ".join(f"{k} {v}" for k, v in sorted(rep["skipped"].items())) if rep["skipped"] else "")
             + ". Decided by reads 'AI: ...' on those rows; the reason is in the AI reason column; a person's later change always wins and is never undone"]
    for d in rep["decided"][:12]:
        lines.append(f"{slug}: AI decided {d['id']} {WORDS[d['decision']]} (confidence {d['confidence']:.2f}): {d['reason'][:160]}")
    if len(rep["decided"]) > 12:
        lines.append(f"{slug}: ... and {len(rep['decided']) - 12} more AI decision(s) (each with its reason in the sheet and in data/{slug}/ideabank/{LOG_NAME})")
    for e in rep["errors"][:4]:
        lines.append(f"{slug}: AI auto-decide note: {e}")
    return lines


def approved_by_line(slug, decisions, approved_ids):
    """ANSWERS-5: who decided the rows a brief is built from: how many of the approved rows a person decided and how many an AI decided (Decided by = 'AI: ...'), so an AI decision is never mistaken for a person's."""
    ids = list(approved_ids)
    ai = sorted(i for i in ids if is_ai((decisions.get(i) or {}).get("decided_by")))
    named = sorted(i for i in ids if (decisions.get(i) or {}).get("decided_by") and i not in ai)
    return (f"{slug}: who decided the {len(ids)} approved row(s): {len(named)} by a named person, {len(ai)} by an AI agent" + (f" ({', '.join(ai[:8])}{' ...' if len(ai) > 8 else ''}; Decided by says which model, the AI reason column says why)" if ai else "")
            + f", {len(ids) - len(named) - len(ai)} with Decided by blank")


__all__ = ["approved_by_line", "DECIDED_BY", "AI_REASON", "MANUAL_COLUMNS", "load_config", "columns", "record_history", "record_ai", "history_line", "candidates", "auto_decide", "write_decisions", "parse_decisions", "probe_score"]
