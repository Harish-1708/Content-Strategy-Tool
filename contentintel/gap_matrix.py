"""FOLLOW-UP 58: the brand idea brief and the gap matrix (mechanism x emotion x occasion x format), the 40/35/25 lane plan, angle novelty against what is stored, and the learning signal from the owner's Use / reject
decisions. Everything is DERIVED AT RUN TIME from the Idea Banks on disk: no brand, topic, emotion or occasion is written here. The scout (scout.brand_evidence / scout.derive) calls these on every Inspiration run and
Collect's AI scout stage, so this is on the live path. Owner controls (quality.yaml `lanes:`) are ON by default.
  lanes proven 40 / transfer 35 / explore 25 : proven = neighbours of what already kept or was approved; transfer = a mechanism that works for ANOTHER brand or industry, adapted to this one (trending even without a direct
  fit, labelled as an adaptation); explore = a new angle the bank does not cover (the gaps)."""
import json
import re
from pathlib import Path

AXES = ("mechanism", "emotion", "occasion", "format")
LANES = ("proven", "transfer", "explore")
DEFAULT_LANES = {"enabled": True, "proven": 40, "transfer": 35, "explore": 25, "min_novelty": 0.35, "thin_at_most": 1, "trend_top": 6}


def lane_config(path="quality.yaml"):
    cfg = dict(DEFAULT_LANES)
    try:
        import yaml
        given = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("lanes") or {}
    except Exception:                                                                       # noqa: BLE001 - ON by default
        given = {}
    for k, v in given.items():
        if k in cfg and isinstance(v, (bool, int, float)) and isinstance(v, bool) == isinstance(cfg[k], bool):
            cfg[k] = v
    return cfg


def _norm(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()).split())[:60]


def axis_value(item, axis):
    v = item.get(axis)
    if axis == "format" and not v:
        v = item.get("kind") or item.get("platform")
    return _norm(v)


def load_banks(data_dir, slugs=None):
    """{slug: [item dicts]} from the brand's Idea Bank: data/<slug>/ideabank/items.json (where the tool really keeps it: FOLLOW-UP 70 item 8, the old path ideabank.json never existed, so no live gap, trending, decision or
    novelty evidence ever received an item), then the old data/<slug>/ideabank.json when only that exists. A missing or unreadable bank is simply absent."""
    out = {}
    root = Path(data_dir)
    for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        if d.name.startswith("_") or (slugs and d.name not in slugs):
            continue
        bank = None
        for rel in (Path("ideabank") / "items.json", Path("ideabank.json")):
            try:
                bank = json.loads((d / rel).read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if not isinstance(bank, dict):
            continue
        items = [i for i in (bank.get("items") or {}).values() if isinstance(i, dict) and i.get("state") != "removed"]
        if items:
            out[d.name] = items
    return out


def matrix(items):
    """{axis: {value: count}} for one set of items."""
    m = {a: {} for a in AXES}
    for it in items:
        for a in AXES:
            v = axis_value(it, a)
            if v:
                m[a][v] = m[a].get(v, 0) + 1
    return m


def gaps(slug, banks, thin_at_most=1, top=4):
    """{axis: [values that appear in OTHER brands' banks (or are common here) but are thin or absent in this brand's bank]}: the under-covered corners, derived from the data."""
    mine = matrix(banks.get(slug, []))
    others = matrix([i for s, items in banks.items() if s != slug for i in items])
    out = {}
    for a in AXES:
        cand = sorted(((n, v) for v, n in others[a].items() if mine[a].get(v, 0) <= thin_at_most), reverse=True)
        out[a] = [v for n, v in cand[:top]]
    return out


def trending(slug, banks, top=6):
    """The strongest mechanisms from OTHER brands' banks by resonance (the cross-brand / cross-industry 'trending' material to adapt): [(mechanism, brand, resonance)]."""
    rows = []
    for s, items in banks.items():
        if s == slug:
            continue
        for it in items:
            r, m = it.get("resonance_score"), it.get("mechanism") or it.get("hook_type")
            if isinstance(r, (int, float)) and m:
                rows.append((float(r), str(m)[:110], s))
    rows.sort(reverse=True)
    seen, out = set(), []
    for r, m, s in rows:
        if _norm(m) in seen:
            continue
        seen.add(_norm(m))
        out.append((m, s, int(r)))
        if len(out) >= top:
            break
    return out


def owner_decisions(data_dir, slug):
    """{idea_id: 'use'|'maybe'|'skip'} from the last Decision column read the Sheets step saved for this brand (data/<slug>/extras/decisions_cache.json); {} when none has been read yet."""
    try:
        got = json.loads((Path(data_dir) / slug / "extras" / "decisions_cache.json").read_text(encoding="utf-8")).get("decisions") or {}
    except (OSError, ValueError):
        return {}
    return {k: str((v or {}).get("decision") or "").lower() for k, v in got.items() if isinstance(v, dict)}


def learning(slug, banks, decisions=None):
    """The owner's own signal for this brand: mechanisms of items marked Use/approved (liked) and of items set aside or removed (disliked), plus the resonance proxy of the best kept. Feeds the scout's evidence."""
    liked, disliked = {}, {}
    decisions = decisions or {}
    for it in banks.get(slug, []):
        d = str(decisions.get(it.get("id") or it.get("idea_id") or "") or it.get("decision") or it.get("owner_decision") or "").lower()
        m = _norm(it.get("mechanism") or it.get("hook_type"))
        if not m:
            continue
        if d in ("use", "approve", "approved"):
            liked[m] = liked.get(m, 0) + 1
        elif d in ("skip", "reject", "rejected", "remove"):
            disliked[m] = disliked.get(m, 0) + 1
    return sorted(liked, key=lambda k: -liked[k])[:6], sorted(disliked, key=lambda k: -disliked[k])[:6]


def lane_counts(n, cfg):
    """How many of `n` angles go to each lane (largest remainder, so the three always sum to n)."""
    tot = float(cfg["proven"] + cfg["transfer"] + cfg["explore"]) or 1.0
    raw = {k: n * cfg[k] / tot for k in LANES}
    out = {k: int(raw[k]) for k in LANES}
    for k in sorted(LANES, key=lambda k: -(raw[k] - out[k]))[:n - sum(out.values())]:
        out[k] += 1
    return out


def evidence(slug, data_dir, n_angles, cfg=None, banks=None):
    """The brand idea brief the scout reads (text) and a one-line summary for the log. Built from the banks on disk; with no bank it says so and the scout carries on as before."""
    cfg = cfg or lane_config()
    if not cfg["enabled"]:
        return "", ""
    banks = banks if banks is not None else load_banks(data_dir)
    if not banks.get(slug):
        return "", f"gap matrix: {slug}: no Idea Bank items yet, so nothing is under-covered by data (the scout works from the brand evidence alone)"
    g = gaps(slug, banks, int(cfg["thin_at_most"]))
    tr = trending(slug, banks, int(cfg["trend_top"]))
    liked, disliked = learning(slug, banks, owner_decisions(data_dir, slug))
    counts = lane_counts(n_angles, cfg)
    parts = ["Idea brief for this brand (derived from the Idea Banks; use it, do not repeat it):"]
    if any(g.values()):
        parts.append("Under-covered corners of the bank (values other brands use that this brand's bank has little or none of): " + "; ".join(f"{a}: {', '.join(v)}" for a, v in g.items() if v))
    if tr:
        parts.append("Strong mechanisms from other brands to ADAPT (trending even without a direct fit; say in the angle how it is adapted): " + " | ".join(f"{m} [{s}, resonance {r}]" for m, s, r in tr))
    if liked:
        parts.append("The owner approved items using: " + ", ".join(liked) + " (explore their neighbours)")
    if disliked:
        parts.append("The owner set aside / removed items using: " + ", ".join(disliked) + " (avoid these)")
    parts.append(f"Give each angle a \"lane\": proven (a neighbour of what kept or was approved) {counts['proven']}, transfer (a mechanism from another brand or industry, adapted) {counts['transfer']}, explore (a new corner the bank does not cover) {counts['explore']} angle(s).")
    line = (f"gap matrix: {slug}: {sum(len(v) for v in g.values())} under-covered value(s) over {len([a for a in g if g[a]])} axes, {len(tr)} cross-brand mechanism(s) to adapt, {len(liked)} liked / {len(disliked)} disliked mechanism(s) from the owner's decisions; "
            f"lane targets {counts['proven']}/{counts['transfer']}/{counts['explore']} (proven/transfer/explore = {cfg['proven']}/{cfg['transfer']}/{cfg['explore']} %)")
    return "\n".join(parts), line


def assign_lanes(angles, cfg):
    """Tag every angle with a lane: the model's own label when it is one of the three, else filled to meet the quotas (proven first, then transfer, then explore). Returns (angles, line)."""
    want = lane_counts(len(angles), cfg)
    have = {k: 0 for k in LANES}
    for a in angles:
        lane = str(a.get("lane") or "").strip().lower()
        a["lane"] = lane if lane in LANES and have[lane] < max(1, want[lane]) else ""
        if a["lane"]:
            have[a["lane"]] += 1
    for a in angles:
        if not a["lane"]:
            for k in LANES:
                if have[k] < want[k]:
                    a["lane"] = k
                    have[k] += 1
                    break
            else:
                a["lane"] = "explore"
                have["explore"] += 1
    return angles, f"lanes: {have['proven']} proven / {have['transfer']} transfer / {have['explore']} explore angle(s) of {len(angles)} (target {cfg['proven']}/{cfg['transfer']}/{cfg['explore']} %)"


def _words(text):
    return frozenset(w for w in _norm(text).split() if len(w) > 2)


def novelty(angles, stored_texts, min_novelty=0.35):
    """(kept angles, line). An angle whose words overlap a stored idea/angle so much that its novelty (1 - best Jaccard) is under `min_novelty` is dropped as a repeat of what the bank already holds; the line says how many of how many were new."""
    stored = [w for w in (_words(t) for t in stored_texts) if w]
    kept, dropped = [], []
    for a in angles:
        w = _words(a.get("angle", "") + " " + " ".join(a.get("queries", [])[:2]))
        best = max((len(w & s) / len(w | s) for s in stored if w), default=0.0)
        a["novelty"] = round(1 - best, 2)
        (kept if a["novelty"] >= min_novelty else dropped).append(a)
    line = f"angle novelty vs the stored banks: {len(kept)} of {len(angles)} angle(s) new (novelty >= {min_novelty:.2f})" + (": dropped as repeats of stored ideas: " + "; ".join(f"{a['angle']!r} ({a['novelty']})" for a in dropped) if dropped else "")
    return (kept or angles[:1]) if angles else [], line                                     # never drop to nothing: the least-bad angle still runs, said in the line


def schema_line(raw_rows, parsed):
    """Schema validation of the scout's answer: how many rows were usable and the reasons the others were not."""
    bad = len(raw_rows) - len(parsed)
    return f"scout schema: {len(parsed)} of {len(raw_rows)} row(s) valid (an angle name and at least one usable query)" + (f"; {bad} dropped (missing angle, no query, a link instead of a query, or a repeat inside the answer)" if bad > 0 else "")
