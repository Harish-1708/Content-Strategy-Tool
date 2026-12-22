"""Stage 10: the browser bake-off. Public pages only: the engines read the SAME list of public addresses and are compared on three things that matter to this tool: did the page come back, how fast, and how much of
what the current engine saw did the candidate also see. Nothing here logs in, solves a puzzle or hides what the browser is (no fingerprint spoofing, no stealth, no captcha solving: a page that shows a check is
reported as a check). The logged-in trial of agent-browser is a separate, later step with the cookie-session mechanism and its caps (cap, gap, rest, read log); this file never touches a session.

Engines are configured in bakeoff.yaml: each is a command template that prints the page's HTML to stdout (`{url}` is replaced). An engine with no command, or whose program is not installed on the machine, is reported
as NOT RUN with the reason, never skipped silently and never faked. The go/no-go gate (set by the owner): a candidate is GO only if, on the same pages, it answers at least as often as the current engine,
sees at least 90 percent of the words the current engine saw, and its median time is not more than twice the current engine's."""
from .clip import last_problem_line
import re
import shlex
import shutil
import statistics
import subprocess
import time

import yaml

CONFIG_FILE = "bakeoff.yaml"
PARITY_AT, SPEED_FACTOR = 0.9, 2.0
SPEED_ABS_S = 3.0            # F27 9.5: a plain curl takes ~0.5 s, so 'within 2x of curl' is under 1 s and no rendering engine can pass it (Lightpanda 1.58 s and agent-browser 2.04 s were NO-GO on that alone). The collectors already wait 8-30 s per page, so an engine ALSO passes when its median is under this many seconds (bakeoff.yaml `speed_abs_seconds`). The old ratio still passes too. Obscura (26.58 s) fails both.
MIN_BASE_WORDS = 150    # F19 M14: a plain read with fewer words than this is a stub or a block page, not the page: nothing is compared against it
CHECK_WORDS = ("verify you are human", "captcha", "are you a robot", "access denied", "unusual traffic", "just a moment")


def load_config(path=CONFIG_FILE):
    data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    engines = data.get("engines") or {}
    if not isinstance(engines, dict) or not engines or "current" not in engines:
        raise ValueError(f"{path}: needs an engines map with the current engine named 'current'")
    for name, e in engines.items():
        if not isinstance(e, dict) or set(e) - {"label", "command", "timeout", "note"}:
            raise ValueError(f"{path}: engine {name!r} may only have label, command, timeout and note")
    return {"engines": engines, "urls": [str(u) for u in (data.get("urls") or [])], "runs": int(data.get("runs", 3)), "min_baseline_words": int(data.get("min_baseline_words", MIN_BASE_WORDS)),
            "speed_abs_seconds": float(data.get("speed_abs_seconds", SPEED_ABS_S))}          # FOLLOW-UP 76 item 14: the stricter proof found this key was NEVER handed on (the yaml value was ignored, the default always used)


# AUDIT-FIX W15: the page engines are outside programs installed at their newest release (Obscura from its 'latest' release, Lightpanda nightly, agent-browser from npm; the owner's choice is to keep "latest").
# They read PUBLIC pages and need no secret, so the process each engine runs in gets the run's environment WITHOUT anything that looks like a secret (keys, tokens, passwords, cookies and stored sessions).
# PATH, HOME, the browser caches and switches such as LIGHTPANDA_DISABLE_TELEMETRY are kept, so an engine behaves exactly as before.
_SECRET_NAME = re.compile(r"(_KEY|_KEYS|_TOKEN|_TOKENS|_SECRET|_PASSWORD|_B64|_COOKIES|_JSON|_CREDENTIALS)(_?[0-9]+)?$|SECRET|PASSWORD|SESSION|COOKIE|CREDENTIAL|^GITHUB_TOKEN$|^ACTIONS_(RUNTIME|ID_TOKEN_REQUEST)_", re.I)


def outside_tool_env(environ=None):
    """A copy of the environment for an outside program, with every secret-looking variable left out (names only are tested; no value is read or printed)."""
    import os
    env = os.environ if environ is None else environ
    return {k: v for k, v in env.items() if not _SECRET_NAME.search(k)}


def words(html):
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def run_engine(engine, url, *, runner=subprocess.run, clock=time.monotonic):
    """(html or None, seconds, why): one read of one public address by one engine's command."""
    cmd = str(engine.get("command") or "").strip()
    if not cmd:
        return None, 0.0, "no command is configured for this engine"
    argv = [part.replace("{url}", url) for part in shlex.split(cmd)]             # shlex, not a blank split: a quoted `sh -c '...'` command (agent-browser) stayed whole instead of breaking at its spaces ("Unterminated quoted string", Stage tools #7)
    if not shutil.which(argv[0]) and runner is subprocess.run:
        return None, 0.0, f"{argv[0]} is not installed on this machine"
    t0 = clock()
    try:
        extra = {"env": outside_tool_env()} if runner is subprocess.run else {}                     # AUDIT-FIX W15: a real engine process gets no secret (a test's fake runner is called as before)
        done = runner(argv, capture_output=True, text=True, timeout=int(engine.get("timeout", 60)), **extra)
    except Exception as exc:                                                                # noqa: BLE001
        return None, round(clock() - t0, 2), f"{type(exc).__name__}: {str(exc)[:120]}"
    out = getattr(done, "stdout", "") or ""
    if getattr(done, "returncode", 1) != 0 or len(out) < 200:
        code = getattr(done, "returncode", "?")
        kind = ""
        if code == 0:                                                                       # FOLLOW-UP 54 (DeFi: 'exit 0, 15 characters:' with no reason): an exit-0 read with almost nothing is classified, and what the characters were is shown
            shown = " ".join(out.split())[:60]
            kind = (" [EMPTY READ: the engine exited cleanly but returned " + ("nothing" if not shown else f"only {shown!r}") + " (an empty page body, a blocked page or an engine that did not wait for the page)]")
        return None, round(clock() - t0, 2), f"exit {code}, {len(out)} characters: " + last_problem_line(getattr(done, "stderr", "") or "") + kind
    return out, round(clock() - t0, 2), ""


def brand_urls(brands_dir="brands"):
    """The home page of each brand's own shop (from its brand file: the owner's own public sites), used when neither bakeoff.yaml nor the run names any address, so a bake-off dispatched with nothing typed in runs instead of failing on dispatch (Bake-off #14).
    Nothing is built into the code: a brand with no shop address adds nothing."""
    from .brands import list_brand_slugs, load_brand
    out = []
    for slug in list_brand_slugs(brands_dir):
        try:
            domain = (load_brand(slug, brands_dir).domain or "").strip()
        except Exception:                                                                    # noqa: BLE001 - one unreadable brand file must not stop the others
            continue
        if domain:
            out.append(f"https://{domain}/")
    return out


def run_bakeoff(config, *, runner=subprocess.run, clock=time.monotonic, urls=None):
    """{engine: {ran, why, answered, tried, median_seconds, parity, checks, verdict}} plus the gate verdict per candidate against 'current'."""
    urls = urls or config["urls"]
    reads = {}
    report = {}
    for name, engine in config["engines"].items():
        rows = {}
        why_not = ""
        for url in urls:
            for _ in range(max(1, config["runs"])):
                html, seconds, why = run_engine(engine, url, runner=runner, clock=clock)
                if html is None and ("no command" in why or "not installed" in why):
                    why_not = why
                    break
                rows.setdefault(url, []).append((html, seconds, why))
            if why_not:
                break
        reads[name] = rows
        if why_not:
            report[name] = {"ran": False, "why": why_not, "verdict": "NOT RUN"}
            continue
        tried = sum(len(v) for v in rows.values())
        ok = [(u, h, s) for u, v in rows.items() for h, s, _w in v if h is not None]
        report[name] = {"ran": True, "tried": tried, "answered": len(ok), "median_seconds": round(statistics.median([s for _u, _h, s in ok]), 2) if ok else 0.0,
                        "checks": sum(1 for _u, h, _s in ok if any(w in (h or "").lower() for w in CHECK_WORDS)), "why": next((w for v in rows.values() for _h, _s, w in v if w), ""), "verdict": ""}
    floor_words = int(config.get("min_baseline_words", MIN_BASE_WORDS))
    base = report.get("current", {})
    base_reads = {u: next((h for h, _s, _w in v if h), "") for u, v in reads.get("current", {}).items()}
    if base.get("ran"):
        base["words"] = {u: len(words(h)) for u, h in base_reads.items()}                      # F19 M14: what the plain read actually saw per address, so a thin baseline shows
        base["thin"] = sorted(u for u, n in base["words"].items() if n < floor_words)
    for name, r in report.items():
        if not r["ran"] or name == "current":
            if name == "current":
                r["verdict"] = "BASELINE" if r["ran"] else "NOT RUN"
            continue
        parities, gains, per_url = [], [], {}
        for u, v in reads[name].items():
            theirs = next((h for h, _s, _w in v if h), "")
            ref = words(base_reads.get(u, ""))
            per_url[u] = {"engine_words": len(words(theirs)), "baseline_words": len(ref), "shared": len(ref & words(theirs))}
            if len(ref) < floor_words:
                continue                                                                          # a stub baseline is not a yardstick: this address is left out of parity and gain, and said so below
            if ref:
                parities.append(len(ref & words(theirs)) / len(ref))
                seen = words(theirs)
                gains.append(len(seen - ref) / len(seen) if seen else 0.0)
        r["per_url"] = per_url
        r["compared"] = len(parities)
        r["parity"] = round(statistics.mean(parities), 3) if parities else 0.0
        r["gain"] = round(statistics.mean(gains), 3) if gains else 0.0                # the share of the words it saw that the plain read did NOT: what rendering the page adds
        answers_ok = (r["answered"] / r["tried"]) >= (base.get("answered", 0) / base["tried"] if base.get("tried") else 1)
        abs_s = float(config.get("speed_abs_seconds", SPEED_ABS_S))
        r["speed_rule"] = ("ratio" if (not base.get("median_seconds") or r["median_seconds"] <= SPEED_FACTOR * base["median_seconds"]) else "absolute" if r["median_seconds"] <= abs_s else "")
        fast_ok = bool(r["speed_rule"])
        r["verdict"] = "GO" if (answers_ok and r["parity"] >= PARITY_AT and fast_ok and r["checks"] <= base.get("checks", 0)) else "NO-GO"
        if not parities and base.get("thin"):
            r["verdict"] = "NOT COMPARABLE"                                                      # F19 M14: the plain read was a stub everywhere, so the words cannot say anything either way
    return report


def format_report(report, urls):
    lines = [f"Browser bake-off on {len(urls)} public address(es); no login, no stealth, no puzzle solving. Gate: answers at least as often as the current engine, sees at least {int(PARITY_AT * 100)}% of its words, median time within {SPEED_FACTOR:g}x of it OR under {SPEED_ABS_S:g} s."]
    for name, r in report.items():
        if not r["ran"]:
            lines.append(f"  {name}: NOT RUN: {r['why']}")
        else:
            lines.append(f"  {name}: {r['verdict']}: answered {r['answered']} of {r['tried']}, median {r['median_seconds']} s, security checks {r['checks']}" + (f", sees {int(r.get('parity', 0) * 100)}% of the current engine's words" if "parity" in r else "") + (f"; last problem: {r['why']}" if r["why"] else ""))
    base = report.get("current", {})
    if base.get("words"):
        lines.append("  the plain read saw, per address: " + ", ".join(f"{u} {n} words" for u, n in base["words"].items()) + (f"; THIN (a plain read with too few words is a stub or a block page, so left out of every comparison): {', '.join(base['thin'])}" if base.get("thin") else ""))
    for n, r in report.items():
        if r.get("ran") and "per_url" in r:
            lines.append(f"  {n}: compared on {r.get('compared', 0)} of {len(r['per_url'])} address(es)" + ("; " + "; ".join(f"{u}: engine {d['engine_words']} words, plain {d['baseline_words']}, shared {d['shared']}" for u, d in r["per_url"].items())))
    lines += [f"  {n}: adds {int(r['gain'] * 100)}% words the plain read does not see (what rendering the page adds); the gate verdict stays {r['verdict']}" for n, r in report.items() if r.get("ran") and "gain" in r]
    return "\n".join(lines)
