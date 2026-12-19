"""FOLLOW-UP 57 (item 8): the ambiguous-duplicate judge, wired. Two AI scout ideas share a mechanism but are not word-for-word copies: are they the SAME angle (a copy, not kept) or a different EXECUTION
of it (a variation, kept)? The free pool answers through its own ranked lane (duplicate_judge_json); the second opinion is asked of a DIFFERENT provider (exclude_providers); two agreeing answers decide,
a disagreement or a missing answer leaves the item stored and labelled for a person (the gate's own 'ambiguous' outcome). Nothing here names a brand or a topic."""
import json

SYSTEM = ("You compare two short marketing ideas that use the same creative mechanism. Say whether they are the SAME angle (the viewer would feel they are watching the same idea twice: a copy) "
          "or a DIFFERENT execution of the mechanism (a new setting, audience, emotion, occasion or proof that makes it worth keeping as its own idea). "
          "Answer JSON only: {\"same\": true or false, \"why\": \"one short sentence\"}.")
PROBE_USER = ("Idea A: A parent reads the child's old drawing aloud at the dinner table and everyone laughs at how it matches today.\n"
              "Idea B: A parent reads the child's old drawing aloud at the dinner table and everyone laughs at how it matches today.\n")


def _text(item):
    return " | ".join(str(item.get(k) or "") for k in ("mechanism", "hook_line", "concept", "angle", "title"))[:600]


def user_prompt(item, other):
    return f"Idea A: {_text(other)}\nIdea B: {_text(item)}"


def _same(out):
    if isinstance(out, dict) and isinstance(out.get("same"), bool):
        return out["same"]
    if isinstance(out, list) and out:
        return _same(out[0])
    return None


def probe_score(out):
    """The ranking probe: two identical ideas must be called the same angle."""
    return 1.0 if _same(out) is True else 0.0


def make_judge(client, max_pairs=15, report=None):
    """judge(item, other) -> True (same angle) / False (different execution) / None (not decided). `client` is the routed client for the duplicate_judge job; a client without a pool returns None always."""
    state = {"calls": 0}
    rep = report if report is not None else {}
    rep.update({"cap_pairs": int(max_pairs), "asked": 0, "agreed": 0, "disagreed": 0, "unanswered": 0, "capped": 0})

    def ask(item, other, exclude=()):
        if hasattr(client, "exclude_providers"):
            client.exclude_providers = tuple(exclude)
        try:
            out = client.json_task(SYSTEM, user_prompt(item, other), 200)
        except Exception:                                                                  # noqa: BLE001 - an unanswered judge leaves the item for a person
            return None, ""
        finally:
            if hasattr(client, "exclude_providers"):
                client.exclude_providers = ()
        route = str(getattr(client, "last_route", "") or "")
        return _same(out), route.split("/")[0]

    def judge(item, other):
        if rep["asked"] >= max_pairs:                                                       # the cap is in PAIRS: one pair costs two calls to two different providers (15 pairs = 30 calls)
            rep["capped"] += 1
            return None
        state["calls"] += 2
        rep["asked"] += 1
        first, provider = ask(item, other)
        if first is None:
            rep["unanswered"] += 1
            return None
        second, _p2 = ask(item, other, exclude=(provider,) if provider else ())
        if second is None:
            rep["unanswered"] += 1
            return None
        if first == second:
            rep["agreed"] += 1
            return first
        rep["disagreed"] += 1
        return None
    return judge


def report_line(rep):
    if not rep or not rep.get("asked") and not rep.get("capped"):
        return "duplicate judge: no ambiguous pair needed a judge this run"
    return (f"duplicate judge: {rep['asked']} ambiguous pair(s) asked of two different providers: {rep['agreed']} decided by two agreeing answers, {rep['disagreed']} disagreed (left for a person), "
            f"{rep['unanswered']} not answered (left for a person)" + (f"; {rep['capped']} not asked (the cap of {rep.get('cap_pairs', 15)} pairs = {2 * rep.get('cap_pairs', 15)} calls)" if rep["capped"] else ""))


def dump(rep):
    return json.dumps(rep, sort_keys=True)
