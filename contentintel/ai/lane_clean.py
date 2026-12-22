"""The daily provider-health run also cleans the lane chains of models that are PROVEN dead: a model that answers Not Found, or that every routed provider reports as not available, on 2 daily health runs in a row.

A timeout, a rate limit, a 5xx, a credit error or a login error never counts: it is a bad day, not a dead model, and any answer other than 'dead' (including a good answer) breaks the row. What it touches: the lane chains and the shared pool listing of ai_lanes.yaml (the entry line is removed; the registry's approved flags are not touched), the removed list
(ai_removed_models.json at the repository root: the model, the date, the reason and where it stood), and the streak ledger (data/_shared/ai_model_dead.json). The health commit message names what was removed or restored. Every run also probes the removed list and puts a model back, where it stood, when it answers again."""
import json
import re
from pathlib import Path

STREAK_TO_REMOVE = 2
ENTRY = re.compile(r'^(\s*)- \{provider: ([^,}\s]+), model: "?([^"}]+?)"?\}')
LABEL = re.compile(r"^(?:([A-Za-z_][A-Za-z0-9_]*):\s*(?:#.*)?|  ([A-Za-z_][A-Za-z0-9_]*):\s*(?:#.*)?)$")


def proven_dead(rec):
    """True only for the two proofs: the model answers Not Found, or every routed provider reports it as not available."""
    if rec.get("ok") or rec.get("class") == "skipped":
        return False
    low = str(rec.get("error") or "").lower()
    return rec.get("class") == "dead" or ("not available" in low and "every" in low) or ("not available" in low and "model" in low and "rate" not in low and "timeout" not in low)


def update_streaks(streaks, probes, now):
    """The streak ledger after today's probes: one count per day, reset by any answer that is not 'dead', untouched for a route that was not probed or skipped."""
    today = str(now)[:10]
    out = {k: dict(v) for k, v in (streaks or {}).items()}
    for (pid, mid), rec in probes.items():
        if pid == "claude" or rec.get("class") == "skipped":
            continue
        key = f"{pid}/{mid}"
        entry = out.get(key, {"streak": 0, "last": "", "reason": ""})
        if proven_dead(rec):
            if entry["last"] != today:
                entry["streak"] += 1
                entry["last"] = today
            entry["reason"] = " ".join(str(rec.get("error") or "").split())[:160]
            out[key] = entry
        else:
            out.pop(key, None)
    return out


def due(streaks):
    return sorted(k for k, v in streaks.items() if v.get("streak", 0) >= STREAK_TO_REMOVE)


def _walk(lines):
    """(index, label, position, provider, model) for every chain entry line: label = the lane or section it stands in, position = its place among that label's entries."""
    label, pos, out = "", 0, []
    for i, line in enumerate(lines):
        m = LABEL.match(line.rstrip())
        if m and not ENTRY.match(line):
            label, pos = m.group(1) or m.group(2), 0
            continue
        e = ENTRY.match(line)
        if e:
            out.append((i, label, pos, e.group(2), e.group(3)))
            pos += 1
    return out


def remove_entries(text, provider, model):
    """(new text, [{'label', 'position'}]): every chain and pool line naming exactly provider and model is removed; where each stood is returned so it can be put back."""
    lines = text.split("\n")
    gone = [(i, label, pos, lines[i]) for i, label, pos, p, m in _walk(lines) if p == provider and m == model]
    for i, _l, _p, _line in reversed(gone):
        del lines[i]
    return "\n".join(lines), [{"label": label, "position": pos, "line": line} for _i, label, pos, line in gone]


def restore_entries(text, provider, model, places, template='{provider: %s, model: %s}'):
    """Put the model back where it stood (the same lane or pool, the same position; at the end of that chain when the chain is shorter now). A place whose lane no longer exists is skipped."""
    lines = text.split("\n")
    for place in sorted(places, key=lambda p: (p["label"], p["position"])):
        walk = [w for w in _walk(lines) if w[1] == place["label"]]
        if not walk:                                                                      # the chain is empty now: it goes in right under its `chain:` line (or under the pool's own line)
            li = next((i for i, l in enumerate(lines) if (LABEL.match(l.rstrip()) and (LABEL.match(l.rstrip()).group(1) or LABEL.match(l.rstrip()).group(2)) == place["label"])), None)
            if li is None:
                continue
            ci = next((i for i in range(li + 1, min(li + 7, len(lines))) if re.match(r"^\s*chain:\s*$", lines[i])), None)
            base = lines[ci] if ci is not None else lines[li]
            lines.insert((ci if ci is not None else li) + 1, place.get("line") or (" " * (len(base) - len(base.lstrip()) + 2)) + "- " + (template % (provider, model)))
            continue
        indent = ENTRY.match(lines[walk[0][0]]).group(1)
        at = walk[min(place["position"], len(walk))][0] if place["position"] < len(walk) else walk[-1][0] + 1
        quoted = model if not (" " in model or ":" in model or model.startswith("@")) else f'"{model}"'
        lines.insert(at, place.get("line") or f"{indent}- " + (template % (provider, quoted)))
    return "\n".join(lines)


def route_for(router, provider, model):
    base = next((dict(r) for r in getattr(router, "pool", []) if r.get("provider") == provider), None)
    return {**(base or {"provider": provider}), "model": model, "gateway_model": model}


def probe_removed(router, entries, cfg, now):
    """{'provider/model': rec} for every model on the removed list: one tiny call each, the way the daily probes are made."""
    out = {}
    for e in entries:
        res = router.run_route("canary", route_for(router, e["provider"], e["model"]), instructions=cfg["probe_prompt"], now=now, ignore_rests=True)
        out[f"{e['provider']}/{e['model']}"] = {"ok": res.get("status") == "ok", "error": str(res.get("reason", res.get("status")))[:160], "status": res.get("status")}
    return out


def _load(path, default):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def clean(probes, router, cfg, now, *, lanes_path, dead_path, removed_path, probe=probe_removed):
    """Apply one health run to the lane chains. Returns {'removed': [...], 'restored': [...], 'lines': [...], 'written': [...]}; writes only the three files named above."""
    lanes_path, dead_path, removed_path = Path(lanes_path), Path(dead_path), Path(removed_path)
    today = str(now)[:10]
    streaks = update_streaks(_load(dead_path, {}), probes, now)
    removed_list = _load(removed_path, [])
    text = lanes_path.read_text(encoding="utf-8")
    result = {"removed": [], "restored": [], "lines": [], "written": []}
    answers = probe(router, removed_list, cfg, now) if removed_list else {}
    back = set()
    for e in reversed(removed_list):                                                     # newest removal first: each place was counted after the removals before it, so putting them back in reverse gives the file as it was
        rec = answers.get(f"{e['provider']}/{e['model']}", {})
        if rec.get("ok"):
            text = restore_entries(text, e["provider"], e["model"], e.get("places", []))
            back.add(f"{e['provider']}/{e['model']}")
            result["restored"].append(f"{e['provider']}/{e['model']}")
            result["lines"].append(f"  restored {e['provider']}/{e['model']}: it answers again (removed {e['date']} as: {e['reason']})")
    keep = [e for e in removed_list if f"{e['provider']}/{e['model']}" not in back]
    for key in due(streaks):
        pid, mid = key.split("/", 1)
        new_text, places = remove_entries(text, pid, mid)
        if not places:
            streaks.pop(key, None)                                                       # it stands in no chain any more: nothing to clean
            continue
        text = new_text
        keep.append({"provider": pid, "model": mid, "date": today, "reason": streaks[key]["reason"] or "not found", "runs_dead": streaks[key]["streak"], "places": places,
                     "lanes": sorted({p["label"] for p in places})})
        result["removed"].append(key)
        result["lines"].append(f"  removed {key} from {len(places)} chain(s): dead on {streaks[key]['streak']} daily runs in a row ({streaks[key]['reason'][:100]})")
        streaks.pop(key, None)
    flagged = still_approved(getattr(router, "registry", None), keep)                   # AUDIT-FIX L02: a removed model the registry still approves is said every run, never kept silently
    result["still_approved"] = flagged
    result["lines"] += flagged_lines(flagged)
    if result["removed"] or result["restored"]:
        lanes_path.write_text(text, encoding="utf-8")
        removed_path.write_text(json.dumps(keep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        result["written"] += [str(lanes_path), str(removed_path)]
    dead_path.parent.mkdir(parents=True, exist_ok=True)
    before = _load(dead_path, {})
    if streaks != before:
        dead_path.write_text(json.dumps(streaks, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        result["written"].append(str(dead_path))
    return result


def still_approved(registry, removed_list):
    """AUDIT-FIX L02: the entries of the removed list (ai_removed_models.json) whose model is still `approved: true` in ai_providers.yaml. The lane clean-up removes a dead model from the lane chains only and
    never touches the registry's approved flags (the owner's file), so such a model can come back through any path that reads the approved flags (discovery, the shared pool listing): it is FLAGGED here, and the flag is
    left for the owner to change."""
    out = []
    if registry is None or not hasattr(registry, "providers"):
        return out
    for e in removed_list or []:
        p = registry.providers.get(e.get("provider")) if isinstance(registry.providers, dict) else None
        m = p.model(e.get("model")) if p is not None and hasattr(p, "model") else None
        if m is not None and getattr(m, "approved", False):
            out.append(e)
    return out


def flagged_lines(flagged):
    """AUDIT-FIX L02: one line per removed model that is still approved, plus a warning line naming them all; nothing when there is none."""
    if not flagged:
        return []
    names = [f"{e['provider']}/{e['model']}" for e in flagged]
    return ([f"  FLAG: {e['provider']}/{e['model']} was removed from the lane chains on {e.get('date', '?')} ({str(e.get('reason', ''))[:100]}) but is still approved: true in ai_providers.yaml; "
             "the approved flag is the owner's to change (this run does not touch it)" for e in flagged]
            + [f"::warning title=Removed models still approved::{len(flagged)} model(s) in ai_removed_models.json are still approved in ai_providers.yaml: {', '.join(names)}"])


def message_part(result):
    parts = []
    if result["removed"]:
        parts.append("removed dead model(s): " + ", ".join(result["removed"][:4]))
    if result["restored"]:
        parts.append("restored: " + ", ".join(result["restored"][:4]))
    return "; ".join(parts)
