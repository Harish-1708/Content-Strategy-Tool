"""FOLLOW-UP 54: the Apify gateway. One shared 2900 counter let Collect starve Voice and Acceptance (#101 Swoveralls refused, #55 red). Now every read names its feature; a feature
may always spend its own monthly reserve, may borrow only from a shared surplus (never from another feature's unused reserve) with a per-run borrow cap, and the unused reserves
fall into the surplus in the last days of the month. A read that does not fit is refused BEFORE any spend with one loud line naming the feature, the ask, what is left and who answered instead.
The total cap is still the hard stop."""
import calendar
import os
from datetime import date
from pathlib import Path

import yaml

FEATURES = ("collect", "voice", "acceptance", "inspiration", "other")
ALIASES = {"observatory": "other", "reviews": "other", "research": "other", "sessions_read": "other", "footage": "collect", "facebook": "collect", "reddit": "collect", "reddit_backup": "collect"}
DEFAULTS = {"enabled": True, "total": 3625, "explicit_reserves": False, "reserve": {"collect": 1200, "voice": 700, "acceptance": 400, "inspiration": 200, "other": 200},
            "surplus": 200, "items_per_key": 725, "items_per_usd": 145, "live_total": True, "borrow_cap_per_run": 1.0, "lend_fraction": 1.0, "release_unused_days_before_month_end": 3,
            "prefetch_skip": True, "query_cooldown_hours": 20, "require_route_reason": True, "yield_throttle": True, "cost_per_kept_ceiling_usd": 1.0, "yield_floor": 0.5, "yield_min_runs": 3, "yield_lift_every": 3}          # FOLLOW-UP 58: ladder switches, ALL ON by default (owner turns one off here)
CONFIG = str(Path(__file__).resolve().parent.parent / "apify_gateway.yaml")
_ACTIVE = [None]
_RUN_BORROW = {}


class UnknownFeature(ValueError):
    """An Apify read that names no known feature is refused loudly, never spent under a guess."""


def canonical(feature):
    name = str(feature or "").strip().lower()
    name = ALIASES.get(name, name)
    if name not in FEATURES:
        raise UnknownFeature(f"Apify read refused: feature {feature!r} is not one of {', '.join(FEATURES)}; every Apify read must name its feature (apify_gateway.yaml)")
    return name


def set_feature(feature):
    _ACTIVE[0] = canonical(feature)
    return _ACTIVE[0]


def active():
    return _ACTIVE[0]


_BRAND = [""]


def set_brand(slug):
    """FOLLOW-UP 71 item 6: the brand whose session the next reads belong to (the breaker is scoped by site + this brand's session, so one brand's expired session never stops another brand's reads)."""
    _BRAND[0] = str(slug or "")
    return _BRAND[0]


def active_brand():
    return _BRAND[0]


_PERSISTED = {}      # FOLLOW-UP 75 item 9: PER DATA FOLDER (resolved path): how many of _STEPS each folder already holds, so saving to a second folder is not skipped and a folder is not written twice.                                                                             # FOLLOW-UP 74 item 9: how many of _STEPS are already in the file (a second persist writes only the new ones, and the reconcile never counts one decision twice)
_STEPS = []                                                                                  # FOLLOW-UP 72 item 9: one entry per preflight of this run: (feature, 'LIVE' | 'FALLBACK', asked, may read)


def reset_run():
    _RUN_BORROW.clear()
    del _STEPS[:]
    _PERSISTED.clear()


def persist_steps(data_dir, at):
    """FOLLOW-UP 73 item 9: the run's gateway decisions are kept in <data_dir>/_shared/apify_steps.json (newest 500), so the Collect result step, which is ANOTHER process than the reads, prints the same per-step account. Best effort: a failed write is said by the caller's silence, never a stop."""
    _key = str(Path(data_dir).resolve())
    fresh = _STEPS[_PERSISTED.get(_key, 0):]
    if not fresh:
        return 0
    import json as _j
    path = Path(data_dir) / "_shared" / "apify_steps.json"
    try:
        old = _j.loads(path.read_text(encoding="utf-8"))
        old = old if isinstance(old, list) else []
    except (OSError, ValueError):
        old = []
    old += [{"at": str(at), "feature": f, "basis": b, "asked": int(a), "allowed": int(al)} for (f, b, a, al) in fresh]
    del old[:-500]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_j.dumps(old, indent=1), encoding="utf-8")
    except OSError:
        return 0
    _PERSISTED[_key] = len(_STEPS)
    return len(fresh)


def steps_since(data_dir, since):
    """The decisions persisted by the processes of THIS run (at >= since), as the same tuples _STEPS holds."""
    import json as _j
    try:
        rows = _j.loads((Path(data_dir) / "_shared" / "apify_steps.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [(r.get("feature"), r.get("basis"), int(r.get("asked") or 0), int(r.get("allowed") or 0)) for r in rows if isinstance(r, dict) and str(r.get("at") or "") >= str(since or "")]


def step_reconcile_lines(data_dir=None, since=""):
    """FOLLOW-UP 72 item 9: per STEP, which cap decided each read: the LIVE cap (read from the keys) or the FALLBACK (the configured number). Every step is counted, a mix of both in one run is printed as a MISMATCH (a read decided on a different cap than its neighbours), and a run with no read says so. [str]."""
    steps = (list(_STEPS[_PERSISTED.get(str(Path(data_dir).resolve()), 0):]) + steps_since(data_dir, since)) if data_dir else list(_STEPS)          # FOLLOW-UP 74 item 9: decisions of this process that are already in the file come from the file only (never counted twice);                  # FOLLOW-UP 73 item 9: this process's decisions plus those the earlier processes of the run persisted
    if not steps:
        return ["apify step reconcile: no gateway decision was made in this run (no Apify read was asked for)"]
    live = [x for x in steps if x[1] == "LIVE"]
    fb = [x for x in steps if x[1] == "FALLBACK"]
    per = {}
    for f, basis, ask, allowed in steps:
        d = per.setdefault(f, [0, 0, 0, 0])
        d[0 if basis == "LIVE" else 1] += 1
        d[2] += int(ask)
        d[3] += int(allowed)
    lines = [f"apify step reconcile: {len(steps)} gateway decision(s): {len(live)} on the LIVE cap, {len(fb)} on the FALLBACK cap" + (" (!! MISMATCH: the run mixes both: the reads were not decided on one cap)" if live and fb else "") + ("; FALLBACK counts as PARTLY, never Passed" if fb else "")]
    lines += [f"  {f}: {d[0]} live + {d[1]} fallback decision(s); asked {d[2]}, allowed {d[3]}" for f, d in sorted(per.items())]
    return lines


def load_config(path=CONFIG):
    cfg = {**DEFAULTS, "reserve": dict(DEFAULTS["reserve"])}
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    given = data.get("gateway") or {}
    for key in ("enabled", "explicit_reserves", "live_total", "prefetch_skip", "require_route_reason", "yield_throttle"):          # FOLLOW-UP 63: the ladder switches in the yaml were never read (only DEFAULTS counted): now the owner's value is used
        if isinstance(given.get(key), bool):
            cfg[key] = given[key]
    for key in ("total", "surplus", "release_unused_days_before_month_end", "items_per_key", "items_per_usd"):
        if isinstance(given.get(key), int) and not isinstance(given.get(key), bool) and given[key] >= 0:
            cfg[key] = given[key]
    for key in ("query_cooldown_hours", "cost_per_kept_ceiling_usd"):
        if isinstance(given.get(key), (int, float)) and not isinstance(given.get(key), bool) and given[key] >= 0:
            cfg[key] = float(given[key])
    if isinstance(given.get("yield_floor"), (int, float)) and not isinstance(given.get("yield_floor"), bool) and 0 <= given["yield_floor"] <= 1:
        cfg["yield_floor"] = float(given["yield_floor"])
    if isinstance(given.get("yield_min_runs"), int) and not isinstance(given.get("yield_min_runs"), bool) and given["yield_min_runs"] >= 0:
        cfg["yield_min_runs"] = given["yield_min_runs"]
    if isinstance(given.get("yield_lift_every"), int) and not isinstance(given.get("yield_lift_every"), bool) and given["yield_lift_every"] >= 0:
        cfg["yield_lift_every"] = given["yield_lift_every"]
    if os.environ.get("CONTENTINTEL_PREFETCH", "").strip().lower() in ("off", "0", "false", "no"):          # FOLLOW-UP 63 item 6: the BASELINE arm of the A/B pair (Collect input prefetch = off): nothing is skipped before spend
        cfg["prefetch_skip"] = False
        cfg["query_cooldown_hours"] = 0.0
    if isinstance(given.get("lend_fraction"), (int, float)) and 0 <= given["lend_fraction"] <= 1:
        cfg["lend_fraction"] = float(given["lend_fraction"])
    if isinstance(given.get("borrow_cap_per_run"), (int, float)) and 0 <= given["borrow_cap_per_run"] <= 1:
        cfg["borrow_cap_per_run"] = float(given["borrow_cap_per_run"])
    for name, value in (given.get("reserve") or {}).items():
        if name in FEATURES and isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            cfg["reserve"][name] = value
    cfg["keys"] = [k for k in (data.get("keys") or []) if isinstance(k, dict) and k.get("name")]
    return cfg


def plan(cfg, total=None):
    """{feature: reserve items} and the surplus. A changed total re-splits every reserve in the same proportions unless the owner wrote explicit reserves."""
    reserves, surplus = dict(cfg["reserve"]), int(cfg["surplus"])
    asked = int(total if total is not None else cfg["total"])
    base = sum(reserves.values()) + surplus
    if not cfg["explicit_reserves"] and base and asked != base:
        factor = asked / base
        reserves = {k: int(v * factor) for k, v in reserves.items()}
        surplus = int(surplus * factor)
    return reserves, surplus


def feature_used(usage, month, feature):
    return (usage.get("months", {}).get(month, {}) or {}).get(f"apify_feat_{feature}_items", 0)


def effective_use(usage, month, reserves, surplus_total):
    """FOLLOW-UP 55 (Collect #110 printed 'own reserve of 1200 (1200 left)' and 'may read 0'): items the shared counter holds that no feature owns (the whole of the month before this gateway existed, and any read that named no feature)
    are spread over the reserves and the surplus in the same proportions as the reserves themselves, so the reserves left AND the surplus left always add up to what the cap really has left. A reserve is never shown as spendable when the cap cannot pay it.
    Returns ({feature: items used incl. its share of the unowned ones}, the surplus's own share of them, the unowned count)."""
    named = {f: feature_used(usage, month, f) for f in FEATURES}
    unowned = max(0.0, total_used(usage, month) - sum(named.values()))
    base = sum(reserves.values()) + surplus_total
    if not unowned or not base:
        return {f: named[f] for f in FEATURES}, 0, 0
    eff = {f: named[f] + int(round(unowned * reserves[f] / base)) for f in FEATURES}
    return eff, int(round(unowned * surplus_total / base)), int(round(unowned))


def total_used(usage, month):
    return (usage.get("months", {}).get(month, {}) or {}).get("apify_items", 0)


def days_left(today, month):
    y, m = int(month[:4]), int(month[5:7])
    last = calendar.monthrange(y, m)[1]
    d = today if isinstance(today, date) else date.fromisoformat(str(today)[:10])
    return max(0, last - d.day)


class Decision:
    def __init__(self, feature, ask, allowed, reserve_left, surplus_left, from_reserve, from_surplus, released, line, blocked):
        self.feature, self.ask, self.allowed, self.reserve_left, self.surplus_left = feature, ask, allowed, reserve_left, surplus_left
        self.from_reserve, self.from_surplus, self.released, self.line, self.blocked = from_reserve, from_surplus, released, line, blocked


_LIVE = {"done": False, "left_usd": None, "keys": 0, "ended": 0, "used0": 0}


def live_total(cfg, usage, month, today, environ=None, client_factory=None):
    """FOLLOW-UP 62 item 2: the month's item cap from what the keys HOLD, read once per run from Apify (live_readings): items already used this month + (money left on the keys whose cycle has not ended) x items_per_usd.
    No key count and no dollar total is written in code: a key that lapses or is added changes the cap by itself, and the cap never pauses a feature while credit remains. None when no key could be read
    (then the configured `total` stands and the line says so)."""
    if not cfg.get("live_total", True):
        return None
    if not _LIVE["done"]:
        _LIVE["done"] = True
        rd = _live_readings_with_retry(cfg, environ, client_factory)
        got = [r for r in rd.values() if isinstance(r, dict)]
        if got:
            day = str(today)[:10]
            live = [r for r in got if not (r.get("ends") and r["ends"] < day)]
            _LIVE.update({"left_usd": sum(max(0.0, r["limit"] - r["used"]) for r in live), "keys": len(got), "ended": len(got) - len(live), "used0": int(total_used(usage, month))})          # the items used BEFORE the read: the money read is what was left at that moment
            from . import apify_budget as _AB                                              # FOLLOW-UP 65 item 2: the pacing numbers (key count, dollars) follow what was just read, never a fixed 4 or 5 keys x 5 dollars
            _AB.set_live_pool(*_AB.live_pool_from(got, day))
            _LIVE["rows"] = [(r.get("limit"), r.get("used"), r.get("ends") or "", bool(r.get("ends") and r["ends"] < day)) for r in got]
            _LIVE["names"] = [str(k) for k, r in rd.items() if isinstance(r, dict)]                 # ANSWERS L: which key each row is, for the per-platform reconciliation ('next key cycle to end')
            try:
                from . import apify_platforms as _AP
                if not _AP._READINGS["rows"]:
                    _AP.note_readings({k: (r if isinstance(r, dict) else None) for k, r in rd.items()})
            except Exception:                                                              # noqa: BLE001 - a report aid never stops the cap
                pass
            _record_live(cfg, month, day, _AB.live_pool_from(got, day))                         # AUDIT-FIX C29: kept for a later step of the same run (the summary has no keys)
    if _LIVE["left_usd"] is None:
        return None
    return int(_LIVE["used0"]) + int(_LIVE["left_usd"] * float(cfg.get("items_per_usd", 145)))


def _live_record_file():
    """AUDIT-FIX C29: the live reading of this run, beside the last-known pool file (data/_shared/ in a run; per test under the tests' pool file)."""
    from . import apify_budget as _AB
    return _AB._pool_file().with_name("apify_live_cap.json")


def _record_live(cfg, month, day, pool):
    """AUDIT-FIX C29: save what the keys held when the Collect step read them, so the summary step (which has no APIFY_TOKEN* and must not get them) reports the same live cap instead of the fallback."""
    import json
    from datetime import datetime, timezone
    rec = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "day": day, "month": month, "left_usd": _LIVE["left_usd"], "keys": _LIVE["keys"], "ended": _LIVE["ended"], "used0": _LIVE["used0"],
           "rows": [list(r) for r in _LIVE.get("rows") or []], "pool": list(pool), "items_per_usd": cfg.get("items_per_usd", 145), "names": list(_LIVE.get("names") or [])}
    try:
        path = _live_record_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def adopt_recorded_live(today):
    """AUDIT-FIX C29: in a step that read no key itself (the Collect summary), use the live reading an earlier step of the same day recorded, and say so. Returns the line to print ('' when nothing to say).
    Never reads a key and never replaces a reading this process made itself."""
    import json
    if _LIVE["left_usd"] is not None:
        return ""
    try:
        rec = json.loads(_live_record_file().read_text(encoding="utf-8"))
        left = float(rec["left_usd"])
    except (OSError, ValueError, KeyError, TypeError):
        return "apify cap source: this summary step reads no Apify key and no live reading was recorded by an earlier step today, so the configured cap is the fallback below"
    if str(rec.get("day") or "") != str(today)[:10]:
        return f"apify cap source: the last recorded live reading is from {rec.get('day') or 'an unknown day'}, not today, so it is not used; the configured cap is the fallback below"
    _LIVE.update({"done": True, "left_usd": left, "keys": int(rec.get("keys") or 0), "ended": int(rec.get("ended") or 0), "used0": int(rec.get("used0") or 0), "rows": [tuple(r) for r in rec.get("rows") or []], "names": [str(n) for n in rec.get("names") or []]})
    pool = rec.get("pool") or []
    if len(pool) == 2 and int(pool[0] or 0) > 0 and float(pool[1] or 0) > 0:
        from . import apify_budget as _AB
        _AB._LIVE_POOL.update({"keys": int(pool[0]), "usd": float(pool[1])})
    return (f"apify cap source: this summary step reads no Apify key; it uses the LIVE reading the Collect step recorded at {rec.get('at')} "
            f"({_LIVE['keys']} key(s) read, ${left:.2f} left, {_LIVE['used0']} used before the read)")


LIVE_RETRY_WAITS = (2, 5)          # AUDIT-FIX C28: seconds before the 1st and 2nd retry of a key whose account read failed (bounded: 2 retries)
_LIVE_SLEEP = None                 # tests replace this; None means time.sleep


def _live_readings_with_retry(cfg, environ=None, client_factory=None):
    """AUDIT-FIX C28: live_readings, with the keys whose read FAILED (a secret is set but the account read raised) asked again up to len(LIVE_RETRY_WAITS) times with a short wait. A key with no secret
    is never retried. One network blip no longer leaves the whole run on the configured (fallback) cap."""
    import time
    rd = live_readings(cfg, environ, client_factory)
    sleep = _LIVE_SLEEP or time.sleep
    for n, wait in enumerate(LIVE_RETRY_WAITS, 1):
        failed = [k for k in cfg.get("keys") or [] if isinstance(rd.get(k["name"]), str) and rd[k["name"]].startswith("could not be read")]
        if not failed:
            break
        print(f"apify live cap: {len(failed)} key(s) could not be read ({', '.join(k['name'] for k in failed)}); retry {n} of {len(LIVE_RETRY_WAITS)} in {wait:g}s")
        sleep(wait)
        again = live_readings({**cfg, "keys": failed}, environ, client_factory)
        rd.update(again)
    return rd


def effective_cap(configured, usage, month, today, cfg=None):
    """FOLLOW-UP 64 item 5: the month's item cap a caller must test against: the LIVE cap when the keys can be read, else the configured number. A caller that took `configured - used` as its ask would pause
    Collect, Voice or Acceptance while a live key still holds credit (configured 3625 against a live cap above it); every ask is built from this instead. Free: one account read per key per process."""
    cfg = cfg or load_config()
    live = live_total(cfg, usage, month, today) if cfg.get("enabled", True) else None
    return (int(live), "live") if live is not None else (int(configured), "configured")


def pool_reconcile_line():
    """FOLLOW-UP 71 item 9: the pool dollars printed anywhere are the SUM of the per-key readings that were counted (a key whose cycle has ended is listed, not counted); a total that differs from that sum is printed as a MISMATCH, never as a number that cannot be added up from the key lines. No dollar figure is written in code."""
    from . import apify_budget as _AB
    rows = _LIVE.get("rows") or []
    if not rows:
        return "apify pool reconcile: PARTLY: no key could be read in this run, so no per-key dollars exist to add up (the pool figures are FALLBACK)"
    counted = [r for r in rows if not r[3]]
    ended = [r for r in rows if r[3]]
    total = round(sum(float(r[0] or 0) for r in counted), 2)
    pool = _AB._LIVE_POOL.get("usd")
    ok = pool is not None and abs(float(pool) - total) < 0.005
    return (f"apify pool reconcile: {len(counted)} key(s) counted (limits " + " + ".join(f"${float(r[0] or 0):g}" for r in counted) + f" = ${total:g}); {len(ended)} key(s) ended and NOT counted (" + (", ".join(f"${float(r[0] or 0):g} ended {r[2]}" for r in ended) or "none")
            + f"); pool total printed ${float(pool or 0):g}: " + ("RECONCILES" if ok else "!! MISMATCH: counted keys do not add up to the printed total"))


def cap_proof_lines(cfg, usage, month, today, live=None):
    """FOLLOW-UP 63 (Apify live cap proof): the cap and the never-pause rule, shown in the RESULT summary (the per-read lines are in the Collect log). Reads the live keys once per process (a free account read).
    `live` may be given (tests); otherwise live_total() is asked."""
    configured = int(cfg.get("total", 0))
    if live is None:
        live = live_total(cfg, usage, month, today) if cfg.get("enabled", True) else None
    used = int(total_used(usage, month))
    if live is None:
        return ([f"apify cap proof: PARTLY, NOT PROVEN live: no key could be read (or live_total is switched off), so the cap is the configured {configured} item(s); used {used}. Check that APIFY_TOKEN .. APIFY_TOKEN_5 are set"])
    room = live - used
    diff = live - configured
    return ([f"apify cap proof: the cap is LIVE: {live} item(s) = {_LIVE['used0']} used before the read + ${_LIVE['left_usd']:.2f} left on {_LIVE['keys'] - _LIVE['ended']} key(s) whose cycle has not ended ({_LIVE['ended']} ended) x {cfg.get('items_per_usd', 145)} items per dollar; "
            f"the configured {configured} is only the fallback and differs by {diff:+d}",
            f"apify never-pause proof: {used} of {live} item(s) used, {max(0, room)} of room left: " + ("reads continue, no feature is refused while the live keys hold credit" if room > 0 else "!! THE LIVE CAP IS USED UP: this is the only case in which a read is refused (credit on the live keys is exhausted)")])


def fallback_label_line(cfg, live):
    """FOLLOW-UP 70 item 9: every built-in fallback number is LABELLED where it can decide something: the configured total (3625), items per dollar (145), the 5-keys x 5-dollars pool and Collect's raise (700, scaled with the live dollars). One line, saying for each whether the LIVE reading replaced it or the
    fallback decided (and so the run counts as PARTLY, never Passed). The $25 pool is never hard-coded here: the live dollars the keys report decide, and the old 20-dollar figure only scales the raise (700 items for 20 dollars)."""
    from . import apify_budget as _AB
    liveread = live is not None
    pool = _AB._LIVE_POOL
    parts = [f"cap {int(cfg.get('total', 0))}: " + ("replaced by the LIVE cap" if liveread else "FALLBACK in use"),
             f"items per dollar {cfg.get('items_per_usd', 145)}: " + ("applied to the live dollars" if liveread else "FALLBACK (no live dollars)"),
             "pool " + (f"{pool['keys']} key(s) / ${pool['usd']:.2f}: LIVE" if pool.get("keys") else f"{_AB.WORKING_KEYS} keys x ${_AB.MONTH_USD_PER_KEY:g}: FALLBACK"),
             f"Collect raise {_AB.COLLECT_RAISE} (per 20 dollars): " + (f"scaled to {_AB.raise_for(pool['keys'])} by the live pool" if pool.get("keys") else "FALLBACK scaling")]
    return "apify fallback values: " + "; ".join(parts) + ("" if liveread else "; !! counts as PARTLY and never as Passed")


def preflight(feature, ask, usage, month, today, cfg=None, total=None, record=True):
    """How many of `ask` items this feature may read now, from its own reserve first and then from the surplus, and one plain line saying so."""
    cfg = cfg or load_config()
    feature = canonical(feature)
    live = live_total(cfg, usage, month, today) if cfg.get("enabled", True) else None
    configured_total = total if total is not None else cfg["total"]
    if live is not None:
        total = live                                                                           # FOLLOW-UP 62 item 2: the cap IS what the live keys hold; the configured number is only the fallback
    reserves, surplus_total = plan(cfg, total)
    cap_total = int(total if total is not None else cfg["total"])
    hard_left = max(0, cap_total - total_used(usage, month))
    used, legacy_surplus, unowned = effective_use(usage, month, reserves, surplus_total)
    own_left = max(0, reserves[feature] - used[feature])
    borrowed_all = sum(max(0, used[f] - reserves[f]) for f in FEATURES)
    surplus_left = max(0, surplus_total - legacy_surplus - borrowed_all)
    released = 0
    if days_left(today, month) <= int(cfg["release_unused_days_before_month_end"]):
        released = sum(max(0, reserves[f] - used[f]) for f in FEATURES if f != feature)       # in the last days the other features' unused reserves are free for anyone
        surplus_left += released
    borrow_room = max(0, int(surplus_total * float(cfg["borrow_cap_per_run"])) - _RUN_BORROW.get(feature, 0)) if surplus_total else 0
    if released:
        borrow_room += released
    from_reserve = min(ask, own_left)
    from_surplus = min(ask - from_reserve, surplus_left, borrow_room)
    from_others = 0
    if ask - from_reserve - from_surplus > 0 and hard_left > from_reserve + from_surplus:         # FOLLOW-UP 56 (Collect #111: 'READ CUT: collect has used 1200 of its 1500 reserve and the surplus cannot cover the rest' while 675 items sat unused in other reserves; owner rule 2026-12-18: borrow from the other reserves, never pause, hard stop only when the whole cap is gone)
        lendable = int(sum(max(0, reserves[f] - used[f]) for f in FEATURES if f != feature) * float(cfg.get("lend_fraction", 1.0)))
        from_others = max(0, min(ask - from_reserve - from_surplus, lendable, hard_left - from_reserve - from_surplus))
    allowed = min(from_reserve + from_surplus + from_others, hard_left)
    from_reserve = min(from_reserve, allowed)
    from_surplus = allowed - from_reserve                                                              # surplus and what is lent by the other reserves are one 'borrowed' number for the callers; the line below shows them apart
    blocked = allowed <= 0 and ask > 0
    if not cfg["enabled"]:
        allowed, from_reserve, from_surplus, blocked = min(ask, hard_left), min(ask, hard_left), 0, hard_left <= 0 and ask > 0
    line = (f"Apify gateway: {feature}: asked {ask}, may read {allowed} (taking {from_reserve} from its own reserve of {reserves[feature]} ({own_left} left) and {from_surplus} from the surplus ({surplus_left} left"
            + (f" (of which {from_others} lent by the other features' unused reserves: a feature that needs more is never paused while the cap has items left)" if from_others else "")
            + (f", {released} released from unused reserves in the last {cfg['release_unused_days_before_month_end']} days of the month" if released else "") + f"); all Apify use {total_used(usage, month):g} of {cap_total}"
            + (f"; {unowned} item(s) counted before the gateway or with no feature named are spread over the reserves" if unowned else "")
            + f"; reserves left {sum(max(0, reserves[f] - used[f]) for f in FEATURES)} + surplus left {surplus_left - released} = {sum(max(0, reserves[f] - used[f]) for f in FEATURES) + surplus_left - released} against the cap's {hard_left} left)")
    line += (f"; cap from the LIVE keys: {_LIVE['keys']} key(s) read, ${_LIVE['left_usd']:.2f} left on the keys whose cycle has not ended ({_LIVE['ended']} ended) x {cfg.get('items_per_usd', 145)} items per dollar + {_LIVE['used0']} used before the read = {cap_total} (the configured {configured_total} is only the fallback)"
             if live is not None else f"; !! FALLBACK CAP, counts as PARTLY and never as Passed: cap from the configured total {cap_total} (no Apify key could be read in this run, so nothing live is known: a lapsed key or a different key count is NOT reflected)")
    if blocked or allowed < ask:
        why = (f"the month's whole cap is used up ({total_used(usage, month):g} of {cap_total})" if hard_left <= 0 else
               f"{feature} has used {used[feature]:g} of its {reserves[feature]} reserve and the surplus cannot cover the rest")
        line += f". {'NO READ MADE' if blocked else 'READ CUT'}: {why}; the next route answers instead (archive, cookies, browser or free route)"
    from . import route_ladder as _RLp
    if record and _RLp._CTX.get("trigger") != "ACCEPTANCE_PROBE":                                         # FOLLOW-UP 73 item 9: an owner-requested probe asks the gateway too, but it is not a read of the run; counting it inflated the step account
        _STEPS.append((feature, "LIVE" if live is not None else "FALLBACK", int(ask), int(allowed)))
    return Decision(feature, ask, allowed, own_left, surplus_left, from_reserve, from_surplus, released, line, blocked)


def note_borrow(feature, n):
    _RUN_BORROW[feature] = _RUN_BORROW.get(feature, 0) + int(n)


def charge_active(usage, month, n):
    """Called from Ledger.charge('apify_items'): the active feature gets the items; a read with no feature set is counted as 'unassigned' and said, never lost."""
    feature = _ACTIVE[0] or "unassigned"
    months = usage.setdefault("months", {}).setdefault(month, {})
    name = f"apify_feat_{feature}_items"
    months[name] = round(months.get(name, 0) + n, 4)


def report_lines(usage, month, today, cfg=None, total=None):
    """Month-to-date by feature against its reserve, the surplus left, and what is released."""
    cfg = cfg or load_config()
    reserves, surplus_total = plan(cfg, total)
    used, legacy_surplus, _unowned = effective_use(usage, month, reserves, surplus_total)
    unassigned = (usage.get("months", {}).get(month, {}) or {}).get("apify_feat_unassigned_items", 0)
    borrowed = sum(max(0, used[f] - reserves[f]) for f in FEATURES)
    lines = ["Apify month to date by feature (items used / own reserve, unowned items spread by share): " + ", ".join(f"{f} {used[f]:g}/{reserves[f]}" for f in FEATURES)
             + f"; surplus {max(0, surplus_total - legacy_surplus - borrowed)} of {surplus_total} left" + (f"; counted before this gateway existed or with no feature named: {unassigned:g}" if unassigned else "")
             + f"; all Apify use {total_used(usage, month):g} of {int(total if total is not None else cfg['total'])}"]
    if days_left(today, month) <= int(cfg["release_unused_days_before_month_end"]):
        lines.append(f"Apify month end: {days_left(today, month)} day(s) left, so unused reserves are released into the surplus now ({sum(max(0, reserves[f] - used[f]) for f in FEATURES)} item(s))")
    return lines


def key_lines(cfg, today, serving=None, readings=None):
    """Per key: name, account, lapse date (from apify_gateway.yaml, never hardcoded), items it served this run, and money left where it was read. Soonest lapse is spent first."""
    keys = list(cfg.get("keys") or [])
    day = str(today)[:10]

    def lapse(k):
        return str(k.get("lapses") or "9999-12-31")
    ordered = sorted(keys, key=lapse)
    out = []
    for i, k in enumerate(ordered):
        text = str(k.get("lapses") or "")
        state = "no lapse date set" if not text else ("LAPSED" if text < day else f"lapses {text}")
        served = (serving or {}).get(k["name"], 0)
        money = (readings or {}).get(k["name"])
        out.append(f"  Apify key {k['name']} ({k.get('secret', '')}; account {k.get('account') or 'not set in apify_gateway.yaml'}): {state}; served {served} item(s) this run"
                   + (f"; ${money:.2f} left" if money is not None else "") + ("; spent first (lapses soonest)" if i == 0 and text else ""))
    return out


def live_readings(cfg, environ=None, client_factory=None):
    """FOLLOW-UP 61 item 8: {key name: {'used','limit','ends'} or None} read LIVE from Apify's own account endpoint for every key listed in apify_gateway.yaml whose secret is set in this run
    (a read of the account limits costs nothing). Nothing is assumed about how many keys exist or what each holds."""
    import os
    env = environ if environ is not None else os.environ
    out = {}
    for k in cfg.get("keys") or []:
        token = (env.get(k.get("secret", "")) or "").strip()
        if not token:
            out[k["name"]] = "no secret"
            continue
        try:
            if client_factory is None:
                from . import apify as _ap
                client = _ap.Apify(token)
            else:
                client = client_factory(token)
            out[k["name"]] = client.usage()
        except Exception as exc:                                                         # noqa: BLE001 - a status line never fails a run
            out[k["name"]] = f"could not be read ({exc.__class__.__name__})"
    return out


def live_lines(cfg, today, readings):
    """The live view of the pool, printed in every Collect: per key the balance and cycle end Apify reports, a mismatch with the date written in apify_gateway.yaml, and the pool derived from what the keys
    actually hold (not from a fixed '5 keys x $25')."""
    day = str(today)[:10]
    lines, live_left, live_limit, read_n = [], 0.0, 0.0, 0
    for k in sorted(cfg.get("keys") or [], key=lambda k: str(k.get("lapses") or "9999-12-31")):
        r = (readings or {}).get(k["name"])
        if isinstance(r, dict):
            read_n += 1
            left = max(0.0, r["limit"] - r["used"])
            ended = bool(r.get("ends")) and r["ends"] < day
            live_left += 0.0 if ended else left
            live_limit += r["limit"]
            note = ""
            if r.get("ends") and str(k.get("lapses") or "") and r["ends"] != str(k["lapses"]):
                note = f"; the file says {k['lapses']} but Apify says the cycle ends {r['ends']} (Apify is right: correct apify_gateway.yaml)"
            lines.append(f"  Apify key {k['name']} LIVE: ${r['used']:.2f} of ${r['limit']:.2f} used, ${left:.2f} left, cycle ends {r.get('ends') or 'unknown'}" + (" (ENDED: counted as 0 left)" if ended else "") + note)
        else:
            lines.append(f"  Apify key {k['name']} LIVE: " + (str(r) if r else "not read") + ("" if r == "no secret" else "") )
    per = float(cfg.get("items_per_usd") or 0)                                                       # FOLLOW-UP 65 item 2: items per dollar from the config (it was items_per_key / a fixed 5.0)
    if read_n:
        lines.append(f"apify pool LIVE: {read_n} key(s) read, ${live_left:.2f} left of ${live_limit:.2f} in their current cycles" + (f" = about {int(live_left * per)} item(s) at {per:.0f} per dollar" if per else "") + f"; the configured total is {cfg.get('total')} (a total above what the live keys hold is NOT reachable: lower `total` in apify_gateway.yaml)")
    else:
        lines.append("apify pool LIVE: no key could be read in this run (secrets not set here or Apify did not answer); the configured numbers stand and are labelled as configured, not live")
    from . import apify_budget as _AB                                                            # FOLLOW-UP 65 item 3d: the same readings, added up once, with the keys and accounts that have no money (printed before the pool summary line, which stays last)
    names = [k["name"] for k in sorted(cfg.get("keys") or [], key=lambda k: str(k.get("lapses") or "9999-12-31"))]
    recon = _AB.pool_reconcile_lines(_AB.pool_rows({n: (readings or {}).get(n) for n in names}, day, {k["name"]: k.get("account") for k in cfg.get("keys") or []}))
    return lines[:-1] + recon + lines[-1:]

