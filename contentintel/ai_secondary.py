"""FOLLOW-UP 53 (Muse brief, Harish 2026-12-17): the SECONDARY (AI) way of Collect writes LABELLED items into the Idea Bank.

Until now the secondary loop (the Inspiration step) wrote only data/_shared/inspiration.json, so the Idea Bank showed 0 AI items and the two-way
result was cosmetic. `intake()` brings each Inspiration reference that was adapted for a brand into that brand's Idea Bank as an item whose method says
'AI scout angle: ...', carrying the Inspiration judge's own two scores kept SEPARATE (relevance = how well the mechanism fits this brand, resonance = how
strongly it should stop a viewer), the mechanism tags (hook, emotion, occasion, format) and a one-line adaptation note for THIS brand.

Nothing here touches the primary items; nothing is removed; every item is a proposal (the Idea Bank's own Decision column stays the owner's)."""
import json
from pathlib import Path

from . import ideabank as IB

SHARED = "_shared/inspiration.json"


def load_inspiration(data_dir):
    try:
        data = json.loads((Path(data_dir) / SHARED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("items") if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _pct(value):
    try:
        return max(0, min(100, int(round(float(value) * 100))))
    except (TypeError, ValueError):
        return None


def _text(value):
    if isinstance(value, (list, tuple)):
        value = "; ".join(str(v) for v in value)
    return " ".join(str(value or "").replace("['", "").replace("']", "").split())


def method_name(ref):
    mech = ref.get("mechanism") or {}
    hook = _text(mech.get("hook"))[:80]
    where = "reference from " + (_text(ref.get("source")) or "the archive") + (f", inspiration {ref.get('id')}" if ref.get("id") else "")
    return f"AI scout angle: {hook or _text(ref.get('title'))[:80]} ({where}; judged by the Inspiration judge)"


def build_item(ref, slug, idea_id, now, min_relevance):
    """The Idea Bank item for one adapted reference, or None when it has nothing to say for this brand."""
    adapted = (ref.get("adapted") or {}).get(slug)
    if not isinstance(adapted, dict):
        return None
    mech, market = ref.get("mechanism") or {}, ref.get("marketing") or {}
    relevance, resonance = _pct(mech.get("fit")), _pct(market.get("score"))
    if relevance is None or resonance is None:
        return None
    row = {"handle": _text(ref.get("source")) or "AI scout", "title": _text(ref.get("title")), "text": _text(mech.get("why")), "url": ref.get("url") or "",
           "posted_at": "", "method": method_name(ref)}
    item = IB._new_item(idea_id, "web", f"inspiration:{ref.get('id') or IB.fingerprint({'title': row['title'], 'text': '', 'handle': '', 'platform': 'ai'})}", row, now, None)
    wildcard = relevance < min_relevance
    note = _text(adapted.get("hook")) + (" | CTA: " + _text(adapted.get("cta")) if adapted.get("cta") else "")
    item.update({
        "source_actor": "ai-scout", "platform": "ai_scout", "kind": "AI scout angle", "score": relevance, "relevance": relevance, "fit": relevance, "idea": resonance,
        "relevance_score": relevance, "resonance_score": resonance, "scored_at": now, "model": "Inspiration judge (the scores come from the Inspiration step, not re-scored here)",
        "scoring_version": IB.SCORING_VERSION, "state": "kept", "mechanism": _text(mech.get("hook"))[:200], "concept": _text(adapted.get("concept"))[:200],
        "hook_line": note[:300], "technique": _text(mech.get("structure"))[:200], "format": _text(mech.get("format"))[:100],
        "summary": _text(mech.get("why"))[:400],
        "how_to_use": (note + " | moments: " + _text(adapted.get("moments")))[:600], "risk": ("needs a claim check: " + _text(adapted.get("claims_needed"))) if adapted.get("claims_needed") else "",
        "hook_type": _text(mech.get("hook"))[:120], "emotion": _text(mech.get("emotion"))[:80], "occasion": _text(mech.get("occasions"))[:120],
        "lane": "AI scout (cross-industry or adjacent reference)", "explore": True, "wildcard": wildcard, "lane_class": str((ref.get("scout") or {}).get("lane") or ""),
        "adaptation_note": f"how {slug} could reuse the mechanism (AI proposal, nothing here is canon or posted): {note}"[:400],
        "wildcard_note": (f"WILDCARD: relevance {relevance} is under the keep line {min_relevance} but resonance is {resonance}; kept as a labelled wildcard" if wildcard else ""),
    })
    item["fingerprint"] = IB.fingerprint({**item, "kind": "web result"}) if item["url"] else IB.fingerprint(item)          # a reference is the same idea when it is the same address, not when two of them share a sentence
    return item


def _is_fresh(ref, now, hours=36):
    """True when the reference was found within `hours` of this run (the scout or the gathering found it NOW), False for one that was already in the stored list."""
    from datetime import datetime
    try:
        a = datetime.fromisoformat(str(ref.get("found_at") or "").replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        return abs((b - a).total_seconds()) <= hours * 3600
    except ValueError:
        return False


def intake(bank, refs, slug, now, *, min_resonance=50, min_relevance=50, max_new=20, wildcard_min_resonance=60, gate_cfg=None, reuse=None, judge=None):
    """Add the adapted references to `bank`. Returns (new ids, counts). Items already there (by reference id or look-alike fingerprint) are skipped, never re-added or changed."""
    counts = {"added": 0, "wildcard": 0, "already": 0, "below_resonance": 0, "not_adapted": 0, "same_mechanism": 0, "ambiguous": 0, "reuse_capped": 0, "judged_same": 0, "judged_different": 0, "fresh": 0, "stored": 0, "max_new_cut": 0}
    from . import dupgate as DG
    gate_cfg = gate_cfg or DG.load_config(str(Path(__file__).resolve().parent.parent / "quality.yaml"))
    gate = DG.Gate(bank, gate_cfg)                                                       # FOLLOW-UP 54: the same layered gate, mechanism layer for AI scout items
    reuse = reuse if reuse is not None else {}
    known = {i.get("source_item_id") for i in bank["items"].values()}
    seen = {i.get("fingerprint") for i in bank["items"].values() if i.get("fingerprint")}
    new = []
    refs_done = 0
    for ref in sorted(refs, key=lambda r: -((r.get("marketing") or {}).get("score") or 0)):
        if len(new) >= max_new:
            counts["max_new_cut"] = len(refs) - refs_done                                # FOLLOW-UP 72 item 5: the references the limit stopped us from examining are counted, not silent
            break
        refs_done += 1
        if not isinstance((ref.get("adapted") or {}).get(slug), dict):
            counts["not_adapted"] += 1
            continue
        sid = f"inspiration:{ref.get('id')}"
        if sid in known:
            counts["already"] += 1
            continue
        item = build_item(ref, slug, f"IB-{bank['next']:04d}", now, min_relevance)
        if item is None:
            counts["not_adapted"] += 1
            continue
        if item["resonance_score"] < min_resonance:
            counts["below_resonance"] += 1
            continue
        if item["wildcard"] and item["resonance_score"] < wildcard_min_resonance:
            counts["below_resonance"] += 1
            continue
        if item["fingerprint"] in seen:
            counts["already"] += 1
            continue
        ref_id = str(ref.get("id") or "")
        if gate_cfg["enabled"] and ref_id and reuse.get(ref_id, 0) >= gate_cfg["reference_reuse_cap"]:
            counts["reuse_capped"] += 1                                                  # one reference may feed at most this many brands in a run; counted, never silent
            continue
        verdict = gate.classify_mechanism(item, judge)
        if verdict.kind in ("exact", "near") and "embedding" in str(verdict.layer):          # FOLLOW-UP 73 item 7: a same-meaning match by the embedding is judged here too (the web intake already does): 'same' rejects, 'different' is a variation, no answer stores and labels
            _jc = {}
            verdict = IB._judged_verdict(verdict, item, gate, judge, _jc)
            if _jc.get("judged") and verdict.kind == "new":
                counts["judged_different"] += 1
            elif _jc.get("judged"):
                counts["judged_same"] += 1
        if verdict.kind in ("exact", "near"):
            counts["same_mechanism"] += 1
            original = gate.items.get(verdict.original)
            if original is not None and gate_cfg["merge_signal"]:
                DG.merge_signal(original, item, now, f"AI scout reference {ref_id}")
            continue
        if verdict.kind == "ambiguous":
            DG.label(item, verdict)
            counts["ambiguous"] += 1
        elif verdict.layer.startswith("mechanism (judge"):
            counts["judged_different"] += 1
            DG.label(item, verdict)
        if ref_id:
            reuse[ref_id] = reuse.get(ref_id, 0) + 1
        gate.register(item)
        bank["next"] += 1
        bank["items"][item["id"]] = item
        seen.add(item["fingerprint"])
        new.append(item["id"])
        counts["added"] += 1
        counts["fresh" if _is_fresh(ref, now) else "stored"] += 1                       # FOLLOW-UP 55: rows from references found in this run's window are counted apart from rows made out of the stored list
        counts["wildcard"] += 1 if item["wildcard"] else 0
    return new, counts
