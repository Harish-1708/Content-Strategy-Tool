"""ANSWERS L (1 Jan 2027, owner requirement): the Apify money split PER PLATFORM, with a cap for each, a protected floor, the reserve kept for the owner, and one reconciliation line.

The owner's words (1 Jan 2027): "Apify budget: Instagram $6 max of $25, TikTok $6, Meta $3.50, Reddit $2, X+LinkedIn $1, Inspiration/other $2, Acceptance $1.50, reserve $3. Platform caps + protected floors,
actual spend by platform, cost per kept item. Reconcile live pool 5 keys/$30, $8.69 left."

How it works (every number is in apify_gateway.yaml `platform_budget`, nothing is fixed in code except the built-in defaults below, which are the owner's figures):
  * Every Apify read passes apify._ladder_run; just before the read, check() asks: which platform is this (platform_of), what has that platform spent THIS CALENDAR MONTH (UTC), and would this read take it past its cap?
    The spend is what route_ladder already saves per call in data/_shared/apify_runs.json (Apify's own reported cost where it gave one, else items x the listed price), plus this process's reads not saved yet.
    Each saved row now carries its platform too. The cycle is the calendar month because the owner's plan is a monthly plan and the keys' own cycles end on five different days (one window is needed to add up).
  * A read that does not fit is cut to what fits, or NOT MADE, with one plain line naming the platform, the cap, what was spent and what is left, and what the owner does next (raise the cap or allow the reserve).
  * Protected floor (floor_calls, default 1): each platform may always make its FIRST call(s) of the month, even when that call's estimate is more than what its cap has left, as long as the live pool still holds
    at least floor_usd (default $0.25, the smallest call Apify is ever given) -- so no platform is starved before it has been tried once. A cap of 0 means the owner switched that platform's paid reads off: the floor
    does not override it. And the other way round (protect_floors, ON): a platform that has had its first call may not spend pool money that would leave less than floor_usd for each OTHER platform that has not had its
    first call yet this month (their floor is protected from it). When the pool money is not known in this step (no key was read), that second rule is not applied and the line says so.
  * The reserve ($3) is used ONLY when the owner allows it (use_reserve: true). By default it is not used automatically, and a refused read says so. With use_reserve, a platform past its own cap may spend from the reserve
    until the reserve is spent (the reserve is shared; what all platforms took over their caps is counted against it).
  * The $25 plan is a SPENDING PLAN INSIDE the live pool. On 1 Jan the five keys' allowances add up to $30 (key 5 has a $10 allowance, the others $5), so $5 of the pool is not assigned to any platform: it stays unspent
    unless the owner raises a cap. reconcile_lines() prints this every Collect and Acceptance run, with the money left, per-platform spent/cap and cost per kept item, and which key's cycle ends next.

Enforcement runs only inside a command run (cli.main binds the command's data folder with bind() and unbinds at the end), so a library call in a test, or a tool that is not a command, is never refused by
the spend of another folder. Everything here is ON by default (platform_budget.enabled: true); the owner turns it off in the yaml.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import yaml

CONFIG = str(Path(__file__).resolve().parent.parent / "apify_gateway.yaml")
PLATFORMS = ("instagram", "tiktok", "meta", "reddit", "x_linkedin", "inspiration_other", "acceptance")
RESERVE = "reserve"
DEFAULT_CAPS = {"instagram": 6.00, "tiktok": 6.00, "meta": 3.50, "reddit": 2.00, "x_linkedin": 1.00, "inspiration_other": 2.00, "acceptance": 1.50, RESERVE: 3.00}          # the owner's figures, 1 Jan 2027 (total 25.00)
DEFAULTS = {"enabled": True, "caps": dict(DEFAULT_CAPS), "floor_calls": 1, "floor_usd": 0.25, "protect_floors": True, "use_reserve": False}
LABEL = {"instagram": "Instagram", "tiktok": "TikTok", "meta": "Meta (Facebook ads and pages)", "reddit": "Reddit", "x_linkedin": "X and LinkedIn (shared)", "inspiration_other": "Inspiration and other",
         "acceptance": "Acceptance", RESERVE: "reserve"}
_BOUND = {"dir": ""}
_READINGS = {"rows": []}           # [(key name, {"used", "limit", "ends"} | None)] as last read in this process (apify.budget_report and the gateway's live read note them here)


def bind(data_dir):
    """A command run names its data folder: from now on every Apify read is checked against the platform caps, with the spend saved in <data_dir>/_shared/apify_runs.json."""
    _BOUND["dir"] = str(data_dir or "")


def unbind():
    _BOUND["dir"] = ""


def bound():
    return _BOUND["dir"]


def load_config(path=CONFIG):
    cfg = {**DEFAULTS, "caps": dict(DEFAULT_CAPS)}
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    given = data.get("platform_budget") or {}
    if not isinstance(given, dict):
        return cfg
    for key in ("enabled", "protect_floors", "use_reserve"):
        if isinstance(given.get(key), bool):
            cfg[key] = given[key]
    if isinstance(given.get("floor_calls"), int) and not isinstance(given.get("floor_calls"), bool) and given["floor_calls"] >= 0:
        cfg["floor_calls"] = given["floor_calls"]
    if isinstance(given.get("floor_usd"), (int, float)) and not isinstance(given.get("floor_usd"), bool) and given["floor_usd"] >= 0:
        cfg["floor_usd"] = float(given["floor_usd"])
    for name, value in (given.get("caps") or {}).items():
        if name in DEFAULT_CAPS and isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            cfg["caps"][name] = float(value)
    return cfg


def plan_total(cfg=None):
    cfg = cfg or load_config()
    return round(sum(cfg["caps"].values()), 2)


def platform_of(actor, feature=""):
    """The platform a read is charged to: Acceptance by its feature (its probes test every platform and have their own $1.50); otherwise by the actor's name; anything else is Inspiration/other."""
    if str(feature or "").strip().lower() == "acceptance":
        return "acceptance"
    a = str(actor or "").lower()
    if "instagram" in a:
        return "instagram"
    if "tiktok" in a:
        return "tiktok"
    if "facebook" in a or "meta" in a:
        return "meta"
    if "reddit" in a:
        return "reddit"
    if "tweet" in a or "twitter" in a or "linkedin" in a or a.startswith("x/") or "/x-" in a:
        return "x_linkedin"
    return "inspiration_other"


def _month(day):
    return str(day or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:7]


def _saved_rows(data_dir):
    try:
        rows = json.loads((Path(data_dir) / "_shared" / "apify_runs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def spend(month, data_dir=None, calls=None, day=None):
    """{platform: {"usd": dollars spent this month, "calls": reads that really ran}}: the saved rows of the month in <data_dir>/_shared/apify_runs.json plus this process's reads not saved yet
    (route_ladder.CALLS, priced the way route_ladder.persist will save them). A refused read (allowed false) costs nothing and is not a call."""
    from . import route_ladder as RL
    out = {p: {"usd": 0.0, "calls": 0} for p in PLATFORMS}
    rows = [r for r in _saved_rows(data_dir) if str(r.get("at") or "")[:7] == month] if data_dir else []
    for r in rows:
        p = r.get("platform") if r.get("platform") in out else platform_of(r.get("actor"), r.get("feature"))
        out[p]["usd"] += float(r.get("usd") or 0.0)
        out[p]["calls"] += 1 if r.get("allowed") else 0
    for c in (RL.CALLS if calls is None else calls):
        if not c.get("allowed"):
            continue
        p = platform_of(c.get("actor"), c.get("feature"))
        try:
            out[p]["usd"] += float(RL.row_cost(c, str(day or month + "-01"))[0])
        except Exception:                                                                    # noqa: BLE001 - a read that cannot be priced counts as a call at no known cost
            pass
        out[p]["calls"] += 1
    for p in out:
        out[p]["usd"] = round(out[p]["usd"], 4)
    return out


class Decision:
    def __init__(self, ok, asked, allowed, platform, line):
        self.ok, self.asked, self.allowed, self.platform, self.line = ok, asked, allowed, platform, line


def _live_left():
    """Dollars the live keys still hold (read in this process or recorded today by an earlier step), or None when unknown."""
    try:
        from . import apify_gateway as GW
        left = GW._LIVE.get("left_usd")
        return None if left is None else float(left)
    except Exception:                                                                        # noqa: BLE001
        return None


def check(actor, feature, asked, day=None, data_dir=None, cfg=None, live_left="read", calls=None):
    """Decision for one Apify read of `asked` items: ok (maybe cut to `allowed` items) or not made. `line` says why in plain words ('' when there is nothing to say). Never raises."""
    cfg = cfg or load_config()
    asked = int(asked or 0)
    if not cfg.get("enabled", True) or asked <= 0:
        return Decision(True, asked, asked, platform_of(actor, feature), "")
    data_dir = data_dir if data_dir is not None else _BOUND["dir"]
    if not data_dir and calls is None:
        return Decision(True, asked, asked, platform_of(actor, feature), "")                # not inside a command run: nothing to check against (see the module note)
    from . import apify_budget as AB
    day = str(day or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
    p = platform_of(actor, feature)
    caps = cfg["caps"]
    cap = float(caps.get(p, 0.0))
    spent = spend(_month(day), data_dir or None, calls, day)
    used, made = spent[p]["usd"], spent[p]["calls"]
    price, fee = float(AB.item_price(actor, day)), float(AB.start_fee(actor, day))
    pool = _live_left() if live_left == "read" else live_left
    floor_usd = float(cfg.get("floor_usd", 0.25))
    name = LABEL.get(p, p)
    left = max(0.0, cap - used)
    reserve_left = 0.0
    if cfg.get("use_reserve"):
        over = sum(max(0.0, spent[q]["usd"] - float(caps.get(q, 0.0))) for q in PLATFORMS)
        reserve_left = max(0.0, float(caps.get(RESERVE, 0.0)) - over)
    est = asked * price + fee

    def fit(money):
        return asked if price <= 0 else max(0, min(asked, int(math.floor((money - fee) / price + 1e-9))))

    if cap <= 0:
        return Decision(False, asked, 0, p, f"apify platform cap: the read of {actor} for {name} was NOT made: {name}'s monthly cap is $0.00 (apify_gateway.yaml platform_budget caps.{p}), so its paid reads are off; nothing was spent. Owner: set a cap above 0 to switch them on")
    in_floor = made < int(cfg.get("floor_calls", 1))
    if in_floor and (pool is None or pool >= floor_usd):
        if est <= left:
            return Decision(True, asked, asked, p, "")
        return Decision(True, asked, asked, p, f"apify platform cap: {name} may make this read although about ${est:.2f} is more than the ${left:.2f} its ${cap:.2f} cap has left: it is its first call this month (the protected floor: platform_budget floor_calls {cfg.get('floor_calls', 1)}, with the pool holding " + (f"${pool:.2f}" if pool is not None else "an unread amount") + ")")
    allowed, why = asked, ""
    room = left + reserve_left
    if est > room:
        allowed = fit(room)
        why = (f"{name} has spent ${used:.2f} of its ${cap:.2f} monthly cap this month (${left:.2f} left" + (f", plus ${reserve_left:.2f} of the reserve the owner allowed" if cfg.get("use_reserve") else "; the $" + format(float(caps.get(RESERVE, 0.0)), ".2f") + " reserve is NOT used automatically: platform_budget use_reserve is false") + ")")
    if cfg.get("protect_floors", True) and pool is not None:
        others = [q for q in PLATFORMS if q != p and float(caps.get(q, 0.0)) > 0 and spent[q]["calls"] < int(cfg.get("floor_calls", 1))]
        keep = floor_usd * len(others)
        spendable = max(0.0, pool - keep)
        if allowed * price + fee > spendable:
            allowed = min(allowed, fit(spendable))
            why = (why + "; " if why else "") + f"the live pool holds ${pool:.2f} and ${keep:.2f} of it is protected for the {len(others)} other platform(s) that have not had their first call this month (${floor_usd:.2f} each: " + ", ".join(others) + ")"
    if allowed >= asked:
        return Decision(True, asked, asked, p, "")
    if allowed >= 1:
        return Decision(True, asked, allowed, p, f"apify platform cap: the read of {actor} for {name} is CUT from {asked} to {allowed} item(s) (about ${allowed * price + fee:.2f}): {why}")
    return Decision(False, asked, 0, p, f"apify platform cap: the read of {actor} for {name} was NOT made (about ${est:.2f} for {asked} item(s)): {why}. Nothing was spent. Owner: raise caps.{p} or set use_reserve: true in apify_gateway.yaml platform_budget if you want more {name} reads this month")


# ---- the reconciliation line ---------------------------------------------------------------------------------------------------------------------------------------------------

def note_readings(readings):
    """What the keys reported (apify.budget_report / the gateway's live read): [(name, reading or None)] or {name: reading}. Kept for reconcile_lines; a report is never changed by this."""
    rows = list(readings.items()) if isinstance(readings, dict) else [(f"key {n}", r) for n, r in enumerate(readings, 1)]
    _READINGS["rows"] = [(str(n), r if isinstance(r, dict) else None) for n, r in rows]


def _readings():
    if _READINGS["rows"]:
        return _READINGS["rows"]
    try:
        from . import apify_gateway as GW
        names = list(GW._LIVE.get("names") or [])
        rows = list(GW._LIVE.get("rows") or [])
        return [(names[i] if i < len(names) else f"key {i + 1}", {"limit": r[0], "used": r[1], "ends": r[2]}) for i, r in enumerate(rows)]
    except Exception:                                                                        # noqa: BLE001
        return []


def kept_by_platform(data_dir, since):
    """{platform: items kept after the judge} from the Idea Bank items that carry their source actor and were added since `since` (two_way.actor_yield: the same measure Collect's method accounting uses)."""
    if not data_dir:
        return None
    try:
        from . import two_way as TW
        got = TW.actor_yield(data_dir, since)
    except Exception:                                                                        # noqa: BLE001 - a report line never fails a run
        return None
    out = {p: 0 for p in PLATFORMS}
    for (_way, actor), row in got.items():
        out[platform_of(actor)] += int(row.get("kept") or 0)
    return out


def reconcile_lines(day=None, data_dir=None, readings=None, cfg=None, calls=None, kept=None, run_since=None):
    """The owner's plan against the live pool, in words that add up: pool total (sum of the keys' allowances as read), the $25 plan inside it, money left, per-platform spent/cap and cost per kept item, and the next key
    cycle to end. `readings` [(name, reading)] (default: the last ones read in this process). `kept` {platform: n} (default: measured from the Idea Bank since the month began). [str]; never raises."""
    try:
        cfg = cfg or load_config()
        day = str(day or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
        month = _month(day)
        data_dir = data_dir if data_dir is not None else _BOUND["dir"]
        rows = readings if readings is not None else _readings()
        rows = list(rows.items()) if isinstance(rows, dict) else list(rows)
        live = [(n, r) for n, r in rows if isinstance(r, dict) and not (r.get("ends") and str(r["ends"]) < day)]
        plan = plan_total(cfg)
        out = []
        if live:
            pool = round(sum(float(r["limit"]) for _n, r in live), 2)
            left = round(sum(max(0.0, float(r["limit"]) - float(r["used"])) for _n, r in live), 2)
            free = round(pool - plan, 2)
            out.append(f"apify plan vs pool: the live pool is ${pool:.2f} = " + " + ".join(f"${float(r['limit']):.2f}" for _n, r in live) + f" (the monthly allowances of {len(live)} key(s) as read now); ${left:.2f} of it is left. "
                       f"The owner's plan is ${plan:.2f} (" + ", ".join(f"{p} ${cfg['caps'][p]:.2f}" for p in list(PLATFORMS) + [RESERVE]) + "). The plan is a SPENDING PLAN INSIDE the pool: "
                       + (f"${free:.2f} of the pool is not assigned to any platform and stays unspent unless the owner raises a cap" if free > 0 else f"the pool is ${-free:.2f} SMALLER than the plan, so the caps cannot all be reached this month" if free < 0 else "the two are equal"))
            ended = [(n, r) for n, r in rows if isinstance(r, dict) and r.get("ends") and str(r["ends"]) < day]
            if ended:
                out.append("  keys whose cycle has ended (not counted in the pool until Apify reports the new cycle): " + ", ".join(f"{n} (ended {r['ends']})" for n, r in ended))
            nxt = sorted((r.get("ends") or "9999", n, r) for n, r in live if r.get("ends"))
            if nxt:
                e, n, r = nxt[0]
                out.append(f"  next key cycle to end: {n} on {e} (${max(0.0, float(r['limit']) - float(r['used'])):.2f} left on it; what is not spent by then lapses, so it is spent first)")
        else:
            out.append(f"apify plan vs pool: the Apify keys were not read in this step, so the live pool is not known here; the owner's plan is ${plan:.2f} and it is a spending plan inside whatever the keys hold")
        spent = spend(month, data_dir or None, calls, day)
        if kept is None:
            kept = kept_by_platform(data_dir, month + "-01")
        run_spent = spend(month, None, calls, day) if run_since is not None else None
        for p in PLATFORMS:
            cap = cfg["caps"][p]
            u = spent[p]["usd"]
            k = None if kept is None else int(kept.get(p, 0))
            per = ("not measured in this step" if k is None else "not judged (Acceptance only tests the routes)" if p == "acceptance" and not k else "none kept" if not k else f"${u / k:.3f} per kept item ({k} kept)")
            out.append(f"  {p}: ${u:.2f} spent this month of its ${cap:.2f} cap (${max(0.0, cap - u):.2f} left; {spent[p]['calls']} call(s)); cost per kept item this month: {per}"
                       + (f"; this run: ${run_spent[p]['usd']:.2f}" if run_spent is not None and run_spent[p]["usd"] else ""))
        total = round(sum(spent[p]["usd"] for p in PLATFORMS), 2)
        over = round(sum(max(0.0, spent[p]["usd"] - cfg["caps"][p]) for p in PLATFORMS), 2)
        out.append(f"  reserve: ${cfg['caps'][RESERVE]:.2f}, " + ("the owner allows it (use_reserve: true)" if cfg.get("use_reserve") else "NOT used automatically (platform_budget use_reserve: false; the owner sets it to true to allow it)") + f"; taken over the caps this month ${over:.2f}; all platforms spent ${total:.2f} this month of the ${plan:.2f} plan")
        return out
    except Exception as exc:                                                                 # noqa: BLE001 - a report line never fails a run
        return [f"apify plan vs pool: not printed ({exc.__class__.__name__}: {str(exc)[:100]})"]


def run_lines(data_dir, since, day=None):
    """This run's Apify spend per platform (the saved rows of the run: at >= since) against the items kept after the judge from this run (Idea Bank items that carry their source actor, added since `since`):
    cost per kept item per platform, 'none kept' when nothing was kept. [str]; never raises."""
    try:
        rows = [r for r in _saved_rows(data_dir) if str(r.get("at") or "") >= str(since or "")]
        usd = {p: 0.0 for p in PLATFORMS}
        for r in rows:
            p = r.get("platform") if r.get("platform") in usd else platform_of(r.get("actor"), r.get("feature"))
            usd[p] += float(r.get("usd") or 0.0)
        kept = kept_by_platform(data_dir, since) or {}
        parts = []
        for p in PLATFORMS:
            if not usd[p] and not kept.get(p):
                continue
            k = int(kept.get(p, 0))
            parts.append(f"{p} ${usd[p]:.3f} spent, " + (f"{k} kept = ${usd[p] / k:.3f} per kept item" if k else "none kept"))
        return ["apify cost per kept item this run, by platform (spend from the run's saved reads; kept = scored at or above the keep line by the judge): " + ("; ".join(parts) if parts else "no Apify spend and nothing kept from Apify in this run")]
    except Exception as exc:                                                                 # noqa: BLE001 - a report line never fails a run
        return [f"apify cost per kept item this run: not printed ({exc.__class__.__name__}: {str(exc)[:100]})"]
