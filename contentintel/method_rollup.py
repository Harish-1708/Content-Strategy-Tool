"""FOLLOW-UP 60 item 4: the per-METHOD tab of every brand's Sheet ("Methods"). One row per collection method (Primary, AI) counting, from the brand's own Idea Bank, how many items each method
brought, how many were kept, how many wait for a decision, what the owner decided (Use / Skip, read from the Decision column the Sheets step already reads) and the average relevance and resonance.
The tab is the tool's own and is rewritten on every sheet update; it never reads or changes the Decision column of the Idea Bank tab. Called from sheets.sync through `sheets._method_tabs`."""
from . import gap_matrix, ideabank as ib

TAB = "Methods"
COLUMNS = ["method", "items_in_bank", "kept", "waiting_for_decision", "decided_use", "decided_skip", "removed_or_not_relevant", "avg_relevance", "avg_resonance", "share_of_kept_pct", "note"]


def _avg(vals):
    vals = [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return round(sum(vals) / len(vals), 1) if vals else ""


def rows(bank, decisions):
    """{method: row} for the methods that have at least one item; Primary and AI are always listed so the owner sees both side by side."""
    acc = {m: {"items": 0, "kept": 0, "wait": 0, "use": 0, "skip": 0, "gone": 0, "rel": [], "res": []} for m in ("Primary", "AI")}
    for iid, item in bank.get("items", {}).items():
        a = acc.setdefault(ib.source_method(item), {"items": 0, "kept": 0, "wait": 0, "use": 0, "skip": 0, "gone": 0, "rel": [], "res": []})
        a["items"] += 1
        state = ib.state_of(item)
        if state == "removed":
            a["gone"] += 1
            continue
        if state != "kept":
            continue
        a["kept"] += 1
        d = str(decisions.get(iid, "")).lower()
        if d in ("use", "approve", "approved"):
            a["use"] += 1
        elif d in ("skip", "reject", "rejected", "remove"):
            a["skip"] += 1
        else:
            a["wait"] += 1
        a["rel"].append(item.get("relevance_score", item.get("fit")))
        a["res"].append(item.get("resonance_score"))
    total = sum(a["kept"] for a in acc.values())
    return {m: {"method": m, "items_in_bank": a["items"], "kept": a["kept"], "waiting_for_decision": a["wait"], "decided_use": a["use"], "decided_skip": a["skip"], "removed_or_not_relevant": a["gone"],
                "avg_relevance": _avg(a["rel"]), "avg_resonance": _avg(a["res"]), "share_of_kept_pct": round(100 * a["kept"] / total) if total else 0,
                "note": "counts come from this brand's Idea Bank; Decision is read, never written here"} for m, a in acc.items()}


def sheet_tab(data_dir, slug, bank):
    return {"title": TAB, "columns": COLUMNS, "key_col": "method", "starter_manual": (), "rows_by_key": rows(bank, gap_matrix.owner_decisions(data_dir, slug))}
