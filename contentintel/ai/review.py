"""The human-review queue: important AI outputs wait here for a person's decision.

Stored in data/_shared/ai_review.json. The system only ever adds items; a decision is written by a person
(through `ai review`) and is never overwritten by a later run.
"""
import json
from pathlib import Path


AUTO_PREFIX = "auto-judge"          # a decision whose decided_by starts with this was made by the judge (two providers agreeing); a person can still flip it


class ReviewQueue:
    def __init__(self, path):
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
        except ValueError:
            data = {}
        self.data = data if isinstance(data, dict) and isinstance(data.get("items"), dict) else {"next": 1, "items": {}}
        self.data.setdefault("next", 1)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, *, lane, now, output, route, item_ids, data_class, reason):
        rid = f"AR-{self.data['next']:04d}"
        self.data["next"] += 1
        self.data["items"][rid] = {"id": rid, "created": now, "lane": lane, "reason": reason, "data_class": data_class, "item_ids": list(item_ids),
                                   "route": route, "output": output, "decision": "", "decided_by": "", "decided_at": "", "note": ""}
        return rid

    def pending(self):
        return [i for i in self.data["items"].values() if not i["decision"] and not i.get("superseded_by")]

    def decide(self, rid, decision, who, now, note=""):
        if decision not in ("approved", "rejected"):
            raise ValueError("decision must be approved or rejected")
        item = self.data["items"].get(rid)
        if item is None:
            raise KeyError(f"no review item {rid}")
        if item["decision"] and not str(item["decided_by"]).startswith(AUTO_PREFIX):
            raise ValueError(f"{rid} was already {item['decision']} by {item['decided_by']}; a decision is not overwritten")
        if item["decision"]:                                                      # F14 item 43: only a decision the judge made by itself can be flipped, and by a person: the earlier one is kept in the item
            item.setdefault("overridden", []).append({k: item[k] for k in ("decision", "decided_by", "decided_at", "note")})
        item.update({"decision": decision, "decided_by": who, "decided_at": now, "note": note})
        # F19 M11: once decided, the reason must say WHAT decided it, not why it was queued ("this lane requires human review" on an item two providers already approved). The reason it was queued stays in reason_when_queued.
        item.setdefault("reason_when_queued", item.get("reason", ""))
        item["reason"] = (f"decided {decision} automatically: {who.removeprefix(AUTO_PREFIX).strip(': ')} ({note})" if str(who).startswith(AUTO_PREFIX) else f"decided {decision} by {who}" + (f" ({note})" if note else ""))
        return item


QUEUED_REASON = "this lane requires human review"
STALE_REASONS_EXPECTED = 17          # F25 P4c: the count found in the saved data at b0b8863 (AR-0065 to AR-0191); a different count is reported, never forced


def stale_reasons(queue):
    """Decided items whose reason is still the text they were queued with (decided before the M11 fix wrote the deciding party): [(id, what the reason should read)]."""
    out = []
    for rid, item in sorted(queue.data["items"].items()):
        if item.get("decision") and item.get("reason") == QUEUED_REASON and item.get("decided_by"):
            who, note, decision = str(item["decided_by"]), item.get("note", ""), item["decision"]
            fixed = (f"decided {decision} automatically: {who.removeprefix(AUTO_PREFIX).strip(': ')} ({note})" if who.startswith(AUTO_PREFIX) else f"decided {decision} by {who}" + (f" ({note})" if note else ""))
            out.append((rid, fixed))
    return out


def correct_stale_reasons(queue, confirm=False):
    """F25 P4c: give the older decided items the reason the M11 fix gives new ones, EXACTLY the wording decide() writes. Off by default: without confirm it only says what it would change and writes nothing. The decision, who decided, when and the note are never touched; the queued reason is kept in reason_when_queued. Returns (lines, changed)."""
    found = stale_reasons(queue)
    if not found:
        return ["no decided item still carries the reason it was queued with: nothing to correct"], 0
    lines = [f"{len(found)} decided item(s) still carry the reason \"{QUEUED_REASON}\" ({found[0][0]} to {found[-1][0]})" + ("" if len(found) == STALE_REASONS_EXPECTED else f" (the owner's list had {STALE_REASONS_EXPECTED}; this is what the saved data holds now)")]
    for rid, fixed in found:                                                          # F26 2.7: every item is listed (17 of 17), each in full: no "first 3", no cut-off wording
        lines.append(f"  {rid}: {'would read' if not confirm else 'now reads'}: {fixed}")
    if not confirm:
        lines.append("WOULD change the reason text only (no change made: add --confirm-rewrite / the confirm_rewrite input to make it)")
        return lines, 0
    for rid, fixed in found:
        item = queue.data["items"][rid]
        item.setdefault("reason_when_queued", item["reason"])
        item["reason"] = fixed
    lines.append(f"CHANGED {len(found)} reason(s); decisions, deciders, times and notes are unchanged")
    return lines, len(found)


def supersede_older(queue, now):
    """FOLLOW-UP 35 §3.6 (the pile: 716 items awaiting a person for 400 companies, because every judge run queued a new item for a company it had already judged).
    For each company, only the NEWEST undecided item still needs a person; every older undecided item about the same company is marked `superseded_by` the newest one. Nothing is deleted or decided: the older
    items keep their output, a person can still decide any of them, and a decided item is never touched. Items about several companies at once are left alone. Returns the number newly marked."""
    groups = {}
    for item in sorted(queue.data["items"].values(), key=lambda i: (i.get("created", ""), i["id"])):
        if item.get("decision") or item.get("superseded_by") or len(item.get("item_ids") or []) != 1:
            continue
        groups.setdefault((item.get("lane"), item["item_ids"][0]), []).append(item)
    marked = 0
    for items in groups.values():
        for older in items[:-1]:
            older["superseded_by"] = items[-1]["id"]
            older["superseded_at"] = now
            marked += 1
    return marked


def pile_lines(queue):
    """The pile in numbers, every run: who must still decide what. Counted from the queue file itself."""
    items = list(queue.data["items"].values())
    waiting = [i for i in items if not i["decision"] and not i.get("superseded_by")]
    set_aside = [i for i in items if not i["decision"] and i.get("superseded_by")]
    auto = [i for i in items if i["decision"] and str(i.get("decided_by", "")).startswith(AUTO_PREFIX)]
    person = [i for i in items if i["decision"] and not str(i.get("decided_by", "")).startswith(AUTO_PREFIX)]
    companies = {(i.get("lane"), tuple(i.get("item_ids") or [])) for i in waiting}
    oldest = min((i.get("created", "") for i in waiting), default="")
    return [f"judge pile: {len(items)} item(s) in the review queue: {len(waiting)} awaiting a person ({len(companies)} distinct subject(s)), {len(set_aside)} older duplicate(s) set aside as superseded by a newer verdict for the same subject (nothing deleted, any can still be decided), "
            f"{len(auto)} decided by two agreeing providers, {len(person)} decided by a person" + (f"; oldest awaiting item {oldest[:10]}" if oldest else "")]
