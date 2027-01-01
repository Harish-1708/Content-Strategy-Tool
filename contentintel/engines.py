"""F28 R11: one public-page reader with a fixed order of engines and an AUTOMATIC fall-back to Chrome.

Order (from bakeoff.yaml > chain): the fast engines first (agent-browser, then Lightpanda: both measured GO in Bake-off #32), Chrome last. An engine's answer is used only when it is a real page:
enough different words (the bake-off's own floor) and none of the block-page phrases. Anything else (not installed, a timeout, an empty or blocked answer) goes to the next engine and is RECORDED, so
a run summary can say which engine read the page and which ones failed first. Public pages only: nothing here logs in, hides what the browser is or solves a check; a page that shows a check is reported as a check.
Obscura is not in the chain: Bake-off #32 measured it NO-GO (1 of 9 pages, 16.43 s median, 33 % of the words), so it stays a bake-off candidate only. `force_fail` makes named engines fail on purpose, which is how the fall-back is proven live."""
import os
import re
import sys
import time

from . import bakeoff
from . import engine_choice

CHAIN = ("agent_browser", "lightpanda", "chrome")
CHROME_COMMAND = f"{sys.executable} -m contentintel.engines chrome-dump {{url}}"


def load_chain(path=bakeoff.CONFIG_FILE, choice=None):
    """(ordered list of (name, engine dict)), min words). The chain comes from bakeoff.yaml `chain:` (a list of engine names) with Chrome as an engine named `chrome` that defaults to this module's own command.
    ANSWERS L (1 Jan 2027, owner requirement): `choice` is the run's browser choice (None: read it from CONTENTINTEL_BROWSER, see engine_choice.py). auto keeps the chain exactly as configured; a named engine gives a chain
    of that ONE engine, marked forced, so read_page never falls back to another engine and a test of that engine is honest. Obscura can be forced although it is out of the chain (the owner wants to test it)."""
    import yaml
    data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    engines = dict(data.get("engines") or {})
    engines.setdefault("chrome", {"label": "Chrome (Playwright Chromium)", "command": CHROME_COMMAND, "timeout": 60})
    names = [str(n) for n in (data.get("chain") or CHAIN)]
    unknown = [n for n in names if n not in engines]
    if unknown:
        raise ValueError(f"{path}: chain names engine(s) that are not configured: {', '.join(unknown)}")
    if names[-1] != "chrome":
        raise ValueError(f"{path}: the chain must end with chrome, so a page is never left unread because a fast engine failed")
    chain = [(n, engines[n]) for n in names]
    value = choice if choice is not None else engine_choice.current()[0]
    forced = engine_choice.public_engine(value)
    if forced:                                                                                   # ANSWERS L: the owner picked one browser for this run: only that engine reads (an engine missing from bakeoff.yaml is reported NOT RUN by run_engine, never faked)
        chain = [(forced, {**(engines.get(forced) or {"label": forced, "command": ""}), "forced": True})]
    return chain, int(data.get("min_baseline_words", bakeoff.MIN_BASE_WORDS))


def is_forced(chain):
    """ANSWERS L: True when the chain is the one engine the run's browser choice forced (no fall-back, no breaker, no completeness probe)."""
    return len(chain or []) == 1 and bool(chain[0][1].get("forced"))


_HIDDEN = re.compile(r"<(script|style|noscript|template|svg)\b.*?</\1\s*>", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
CHALLENGE_MAX_WORDS = 300    # a real challenge page is a stub: a page with more visible words than this is a page, whatever a footer or a script says


def visible_text(html):
    """What a person would read: the page with scripts, styles, templates, svg and every tag removed (F29 R2: 'captcha' inside a normal shop page's SCRIPT text is not a check)."""
    return " ".join(_TAGS.sub(" ", _HIDDEN.sub(" ", html or "")).split())


def check_hit(html):
    """(phrase, where, context) for a REAL challenge page, else ('', '', ''). A check phrase counts only in the page's TITLE, or in its VISIBLE text when that text is a stub (under CHALLENGE_MAX_WORDS words)."""
    m = _TITLE.search(html or "")
    title = " ".join(_TAGS.sub(" ", m.group(1)).split()).lower() if m else ""
    for w in bakeoff.CHECK_WORDS:
        if w in title:
            return w, "title", title[:120]
    text = visible_text(html)
    low = text.lower()
    if len(text.split()) < CHALLENGE_MAX_WORDS:
        for w in bakeoff.CHECK_WORDS:
            i = low.find(w)
            if i >= 0:
                return w, "visible text", text[max(0, i - 60): i + 80]
    return "", "", ""


def raw_hits(html):
    """The check words found anywhere in the raw source (scripts included), with the context of the first hit: the diagnosis a NOT PROVEN needs, and the proof that a word was only in source."""
    low = (html or "").lower()
    out = []
    for w in bakeoff.CHECK_WORDS:
        i = low.find(w)
        if i >= 0:
            out.append({"word": w, "context": " ".join((html or "")[max(0, i - 50): i + 70].split())})
    return out


def usable(html, min_words):
    """(ok, why): a real page has enough different words (counted on what is READ, not on script text) and is not a challenge page (see check_hit)."""
    n = len(bakeoff.words(visible_text(html)))
    if n < min_words:
        return False, f"only {n} different words in the visible text (needs {min_words})"
    hit, where, _ctx = check_hit(html)
    return (False, f"the page shows a check ('{hit}' in its {where})") if hit else (True, "")


# ---- FOLLOW-UP 60 item 9: the ENGINE-ORDER COUNTER and the per-run breaker. Engine proof showed Lightpanda failing 3 of 3 (no_active_page) while Chrome carried every read: the chain order is honoured as always
# (agent-browser, Lightpanda, Chrome), every read is counted per engine, and a FAST engine that failed twice in a row in this run is not asked again in this run (Chrome and the engines that answer carry on), said once.
STATS = {}                                   # engine name -> {"asked": n, "ok": n, "failed": n, "streak": consecutive failures, "last_why": text}
SKIP_AFTER = 2
NO_PAGE = re.compile(r"no_active_page|no active page", re.I)
BREAKER_ON = True                            # the live proof switches it off: it must SEE every engine fail or answer on every address


def _stat(name):
    s = STATS.setdefault(name, {"asked": 0, "ok": 0, "failed": 0, "streak": 0, "last_why": ""})
    for k, v in (("kind", "public"), ("last_site", ""), ("last_result", ""), ("seconds", 0.0), ("last_seconds", 0.0)):                 # ANSWERS L (owner requirement): the per-engine proof record: task kind, site, result, seconds, failure reason
        s.setdefault(k, v)
    return s


def _record(st, url, ok, secs, why=""):
    """ANSWERS L: what this engine did on this page, kept on its proof record (the host only, never a full address with a query)."""
    from urllib.parse import urlparse
    st["last_site"] = (urlparse(str(url)).hostname or str(url))[:80]
    st["last_result"] = "answered" if ok else "failed"
    st["last_seconds"] = round(float(secs or 0), 2)
    st["seconds"] = round(float(st.get("seconds") or 0) + float(secs or 0), 2)
    if not ok:
        st["last_why"] = why


def proof_label(s):
    """ANSWERS L (owner requirement): an engine with no answered read in this run is 'not proven', never 'working'."""
    return f"[proven: {s['ok']} answered read(s)]" if int(s.get("ok") or 0) > 0 else "[not proven: 0 answered reads]"


def class_line():
    """The failure class the live proof saw, said once (Engine #47): a fast engine whose page never opened is a navigation failure of THAT engine, not an unreadable site: Chrome reads the same page."""
    bad = {n: s for n, s in STATS.items() if s.get("retried")}
    return [f"engine failure class: {', '.join(f'{n}: no_active_page, retried {s['retried']} time(s)' for n, s in bad.items())}; the page opens in Chrome, so the site is readable and the fast engine's navigation step is what failed"] if bad else []


def stats_lines(chain=None):
    """The engine-order counter for the summary: the chain order, then per engine how many reads it was asked, answered, failed (and why), and which were stopped for the rest of the run."""
    if not STATS:
        return ["engine order: " + " -> ".join(n for n, _ in (chain or [])) + "; no page was read through the chain in this run (the counter and the 2-failure breaker are active; Chrome is always the last rung)"] if chain else []
    order = [n for n, _ in (chain or [])] or list(STATS)
    parts = []
    for n in order:
        s = STATS.get(n)
        if s:
            parts.append(f"{n}: asked {s['asked']}, answered {s['ok']}, failed {s['failed']}" + f", public pages, {float(s.get('seconds') or 0):.1f} s in all" + (f", last {s.get('last_result') or '?'} on {s['last_site']}" if s.get("last_site") else "")
                         + (f" (last: {str(s['last_why'])[:60]})" if s["failed"] else "") + (" [not asked again this run]" if s["streak"] >= SKIP_AFTER and n != "chrome" else "") + " " + proof_label(s))
    return ["engine order: " + " -> ".join(order) + "; " + "; ".join(parts)] + class_line()


def read_page(url, chain, min_words=bakeoff.MIN_BASE_WORDS, *, force_fail=(), runner=None, clock=time.monotonic):
    """{'html', 'engine', 'seconds', 'tried': [{'engine','ok','seconds','why'}], 'fell_back'} : the first engine that gives a usable page wins; html is '' and engine '' when every engine failed."""
    kw = {"runner": runner} if runner else {}
    tried = []
    forced = is_forced(chain)                                                                    # ANSWERS L: the owner's browser choice named one engine: every page is asked of it (no breaker), and nothing else reads
    for name, engine in chain:
        if name in force_fail:
            tried.append({"engine": name, "ok": False, "seconds": 0.0, "why": "forced to fail for the fall-back proof", "words_raw": 0, "words_visible": 0, "source_check_words": [], "text_start": ""})
            continue
        st = _stat(name)
        if BREAKER_ON and st["streak"] >= SKIP_AFTER and name != "chrome" and not force_fail and not forced:                 # failed twice in a row in this run: not asked again (Chrome is always asked)
            tried.append({"engine": name, "ok": False, "seconds": 0.0, "why": f"not asked: it failed {st['streak']} reads in a row in this run ({str(st['last_why'])[:60]})", "words_raw": 0, "words_visible": 0, "source_check_words": [], "text_start": ""})
            continue
        html, secs, why = bakeoff.run_engine(engine, url, clock=clock, **kw)
        st["asked"] += 1
        if html is None and NO_PAGE.search(str(why)) and name != "chrome":                       # FOLLOW-UP 61 item 1 (Engine #47: 'No active page. Use "open" ... (no_active_page)' on 3 of 3 sites): the engine's navigation did not open the page; the same engine is tried ONCE more, then the chain goes on to Chrome
            html, secs2, why2 = bakeoff.run_engine(engine, url, clock=clock, **kw)
            st["retried"] = st.get("retried", 0) + 1
            secs, why = secs + secs2, (why2 if html is None else why)
            if html is None:
                why = f"no_active_page (the page never opened, retried once): {str(why2)[:80]}"
        dbg = {"words_raw": len(bakeoff.words(html)) if html else 0, "words_visible": len(bakeoff.words(visible_text(html))) if html else 0, "source_check_words": raw_hits(html) if html else [], "text_start": visible_text(html)[:1500] if html else ""}
        if html is not None:
            ok, why = usable(html, min_words)
            if ok:
                st["ok"] += 1
                st["streak"] = 0
                _record(st, url, True, secs)
                tried.append({"engine": name, "ok": True, "seconds": secs, "why": "", **dbg})
                result = {"html": html, "engine": name, "seconds": secs, "tried": tried, "fell_back": len(tried) > 1}
                if forced:                                                                   # ANSWERS L: a forced read is that engine's own: no completeness probe by another engine
                    result["forced"] = True
                    return result
                if not force_fail and completeness_cfg()["enabled"]:
                    _complete(result, chain, url, min_words, kw, clock, name, dbg["words_visible"])
                return result
        st["failed"] += 1
        st["streak"] += 1
        _record(st, url, False, secs, why)
        tried.append({"engine": name, "ok": False, "seconds": secs, "why": why, **dbg})
    return {"html": "", "engine": "", "seconds": 0.0, "tried": tried, "fell_back": not forced, **({"forced": True} if forced else {})}


def completeness_cfg(path=None):
    """FOLLOW-UP 54 (Stage tools #43: the first usable engine saw 233 words of duderobe.com, lightpanda 685): the owner controls of the completeness check, in bakeoff.yaml under `completeness:` (ON by default)."""
    cfg = {"enabled": True, "ratio": 1.5, "min_gap": 100}
    try:
        import yaml
        data = (yaml.safe_load(open(path or bakeoff.CONFIG_FILE, encoding="utf-8")) or {}).get("completeness") or {}
        for key in cfg:
            if key in data and isinstance(data[key], (bool, int, float)):
                cfg[key] = data[key]
    except Exception:                                                                        # noqa: BLE001 - the defaults stand
        pass
    return cfg


def _complete(result, chain, url, min_words, kw, clock, chosen_name, chosen_words):
    """One cheap second read by the next fast engine in the chain (never Chrome as a probe): when it sees clearly more visible words, the FULLER read is taken and the rule that fired is logged on the result."""
    cfg = completeness_cfg()
    probes = [(n, e) for n, e in chain if n != chosen_name and n != "chrome"]
    after = [p for p in probes if [n for n, _ in chain].index(p[0]) > [n for n, _ in chain].index(chosen_name)] or probes
    if not after:
        result["rule"] = "completeness: no second fast engine to probe with"
        return
    pname, pengine = after[0]
    html, secs, _why = bakeoff.run_engine(pengine, url, clock=clock, **kw)
    if html is None:
        result["rule"] = f"completeness: probe by {pname} gave no page; the first usable read stands ({chosen_words} words)"
        return
    ok, _ = usable(html, min_words)
    words = len(bakeoff.words(visible_text(html)))
    result["probe"] = {"engine": pname, "words_visible": words, "seconds": secs}
    if ok and words > chosen_words * float(cfg["ratio"]) and words - chosen_words >= int(cfg["min_gap"]):
        result.update({"html": html, "engine": pname, "seconds": secs, "fell_back": True, "rule": f"completeness: {pname} saw {words} visible words against {chosen_name}'s {chosen_words}: the fuller read is taken (first-OK rule overridden)"})
    else:
        result["rule"] = f"completeness: probe by {pname} saw {words} visible words against {chosen_name}'s {chosen_words}: the first usable read stands"


def describe(result):
    first = result["tried"][0]["engine"] if result["tried"] else "?"
    fails = "; ".join(f"{t['engine']} failed ({t['why']})" for t in result["tried"] if not t["ok"])
    if result.get("forced"):                                                                   # ANSWERS L: the run log names the engine the owner's browser choice forced, and says plainly that nothing else was tried
        if result["engine"]:
            return f"read by {result['engine']} in {result['seconds']} s (forced by the browser choice: no other engine is used in this run)"
        why = next((t["why"] for t in result["tried"] if not t["ok"]), "") or "no reason given"
        return f"not read: the browser choice forced {first} only and it failed ({why}); no other engine was tried, so this is {first}'s own result. Start the run with browser auto to read with the usual chain"
    if result["engine"]:
        return f"read by {result['engine']} in {result['seconds']} s" + (f" after {fails}" if fails else f" (first choice {first})") + (f"; {result['rule']}" if result.get("rule") else "")
    return f"no engine could read the page: {fails}"


def chrome_dump(url):
    """Print the page's rendered HTML from Playwright Chromium (the engine the logged-in collectors already use, here with no session)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        try:
            page = browser.new_page()
            try:
                page.goto(url, wait_until="load", timeout=45000)
            except Exception as exc:                                                         # noqa: BLE001 - FOLLOW-UP 54 (compare mode timed out at 45 s while the chain read the same site in 4 s): a page that never reaches 'load' is still read once its DOM is there
                if "Timeout" not in f"{type(exc).__name__} {exc}":
                    raise
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
            sys.stdout.write(page.content())
        finally:
            browser.close()


def compare_engines(url, chain, min_words=bakeoff.MIN_BASE_WORDS, *, runner=None, clock=time.monotonic, pages_dir=""):
    """FOLLOW-UP 34 §3.2 (DudeRobe 685 vs 233 words): EVERY engine of the chain reads the page, not only the first usable one, and each page's visible text is saved (pages_dir/<engine>.txt) so the words can be compared.
    Returns {'rows': [{engine, ok, seconds, words_visible, why}], 'chosen': first usable engine, 'fullest': engine with most visible words, 'gap': words fuller - chosen, 'lines': [...]}.
    The chain itself still takes the FIRST usable engine (speed); this says plainly when a later engine saw clearly more."""
    kw = {"runner": runner} if runner else {}
    rows, lines = [], []
    for name, engine in chain:
        html, secs, why = bakeoff.run_engine(engine, url, clock=clock, **kw)
        words = len(bakeoff.words(visible_text(html))) if html else 0
        ok, why2 = usable(html, min_words) if html is not None else (False, why)
        rows.append({"engine": name, "ok": bool(ok), "seconds": secs, "words_visible": words, "why": "" if ok else why2})
        if html and pages_dir:
            os.makedirs(pages_dir, exist_ok=True)
            with open(os.path.join(pages_dir, f"{name}.txt"), "w", encoding="utf-8") as fh:
                fh.write(visible_text(html))
    usable_rows = [r for r in rows if r["ok"]]
    chosen = usable_rows[0] if usable_rows else None
    fullest = max(rows, key=lambda r: r["words_visible"]) if rows and max(r["words_visible"] for r in rows) else None
    gap = (fullest["words_visible"] - chosen["words_visible"]) if (chosen and fullest) else 0
    for r in rows:
        lines.append(f"engine-compare: {url}: {r['engine']}: {'ok' if r['ok'] else 'not usable'} in {r['seconds']} s, {r['words_visible']} visible words" + (f" ({r['why']})" if r["why"] else ""))
    if chosen and fullest and gap > max(50, chosen["words_visible"] // 2):
        lines.append(f"engine-compare: {url}: VERDICT: the chain takes the first usable engine ({chosen['engine']}, {chosen['words_visible']} words) but {fullest['engine']} saw {fullest['words_visible']} words: {gap} more. The first-OK rule can miss page text; pages saved for comparison" + (f" in {pages_dir}" if pages_dir else ""))
    elif chosen:
        lines.append(f"engine-compare: {url}: VERDICT: the first usable engine ({chosen['engine']}, {chosen['words_visible']} words) is within the fullest read ({fullest['engine'] if fullest else '?'}, {fullest['words_visible'] if fullest else 0} words)")
    else:
        lines.append(f"engine-compare: {url}: VERDICT: no engine gave a usable page")
    return {"rows": rows, "chosen": chosen["engine"] if chosen else "", "fullest": fullest["engine"] if fullest else "", "gap": gap, "lines": lines}


OBSCURA_EVIDENCE = "Bake-off #32: 1 of 9 pages read, 16.43 s median, 33 % of the words"


def verdict_lines(saved, chain, min_gap=100):
    """FOLLOW-UP 45 item 7: the verdicts, from what this proof measured (nothing is decided from memory). saved = {url: {'compare': rows, 'chosen', 'fullest', 'gap_words'}}.
    Per engine: pages read / pages tried and the median visible words; the chain order the data supports (engines that read more pages, then more words, first; Chrome stays last as the automatic fall-back); the 685-vs-233 question answered
    per page (did the engine the chain chose see clearly fewer words than a later one); and Obscura's standing: out of the chain with its evidence."""
    names = [n for n, _ in chain]
    stats = {n: {"ok": 0, "tried": 0, "words": []} for n in names}
    lines = []
    for url, rec in (saved or {}).items():
        for row in rec.get("compare") or []:
            st = stats.get(row.get("engine"))
            if st is None:
                continue
            st["tried"] += 1
            if row.get("ok"):
                st["ok"] += 1
                st["words"].append(int(row.get("words_visible") or 0))
        gap = int(rec.get("gap_words") or 0)
        if rec.get("fullest") and rec.get("chosen") and rec["fullest"] != rec["chosen"] and gap >= min_gap:
            lines.append(f"engine verdict: {url}: the chain's choice ({rec['chosen']}) saw {gap} fewer visible words than {rec['fullest']}: the first usable engine is fast but not the fullest on this page")
        elif rec.get("chosen"):
            lines.append(f"engine verdict: {url}: the chain's choice ({rec['chosen']}) saw as many words as any other engine (within {min_gap})")
    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else 0
    fast = [n for n in names if n != "chrome"]
    ranked = sorted(fast, key=lambda n: (-(stats[n]["ok"] / stats[n]["tried"] if stats[n]["tried"] else 0), -median(stats[n]["words"]), names.index(n))) + [n for n in names if n == "chrome"]
    for n in names:
        st = stats[n]
        lines.append(f"engine verdict: {n}: read {st['ok']} of {st['tried']} page(s), median {median(st['words'])} visible words")
    measured = any(stats[n]["tried"] for n in names)
    lines.append("engine verdict: order the data supports: " + " then ".join(ranked) + (" (the same as bakeoff.yaml chain)" if ranked == names else f" (bakeoff.yaml chain is {' then '.join(names)}: change it only if this repeats on the next proof)") if measured else "engine verdict: no page was read, so no order is supported")
    lines.append("engine verdict: obscura: " + ("DROPPED from the chain, kept only as a bake-off candidate (" + OBSCURA_EVIDENCE + ")" if "obscura" not in names else "IN the chain: check its numbers"))
    return lines


RUNGS = (("agent_browser", "agent-browser (opens the page first, then reads; .github/scripts/agent-browser-read.sh)"), ("lightpanda", "Lightpanda (lightpanda fetch --dump html)"))


def rung_proof_lines(saved):
    """FOLLOW-UP 63 (agent-browser real proof): one line per fast rung saying whether IT, on its own, opened and read each page in the engine proof (from the all-engines comparison, which asks every rung) or why not.
    A rung that was not in the chain says so. 'NOT PROVEN' quotes the rung's own reason (for agent-browser: its `no_active_page` text) so the failure is readable in the summary."""
    lines = []
    for name, label in RUNGS:
        got, failed = [], []
        for url, rec in saved.items():
            row = next((r for r in rec.get("compare", []) if r.get("engine") == name), None)
            if row is None:
                continue
            (got if row.get("ok") else failed).append((url, row))
        if not got and not failed:
            lines.append(f"engine-proof: {name} rung: not in the chain of this run, so nothing is proven for it")
            continue
        for url, row in got:
            lines.append(f"engine-proof: {name} rung: PROVEN on {url}: {label} read {row['words_visible']} visible words in {row['seconds']} s")
        for url, row in failed:
            lines.append(f"engine-proof: {name} rung: NOT PROVEN on {url}: {row.get('why') or 'no reason given'}")
        lines.append(f"engine-proof: {name} rung: {len(got)} of {len(got) + len(failed)} page(s) read")
    return lines


def run_proof(urls, config=bakeoff.CONFIG_FILE, *, out=print, runner=None, debug_dir="debug/engine-proof"):
    """The live proof: every address read once normally, then once with the first fast engine FORCED to fail (the fall-back must carry the read), then once with every fast engine forced to fail (Chrome alone). Returns (ok, lines)."""
    global BREAKER_ON
    BREAKER_ON = False
    chain, min_words = load_chain(config)
    if is_forced(chain):                                                                    # ANSWERS L: the owner picked one browser for this proof: that engine alone reads every address, so the proof is that engine's own
        return forced_proof(urls, chain, min_words, out=out, runner=runner, debug_dir=debug_dir)
    fast = [n for n, _ in chain if n != "chrome"]
    ok = True
    saved = {}
    for url in urls:
        normal = read_page(url, chain, min_words, runner=runner)
        out(f"engine-proof: {url}: normal: {describe(normal)}")
        one = read_page(url, chain, min_words, force_fail=fast[:1], runner=runner)
        out(f"engine-proof: {url}: first engine forced to fail: {describe(one)}")
        alone = read_page(url, chain, min_words, force_fail=fast, runner=runner)
        out(f"engine-proof: {url}: all fast engines forced to fail: {describe(alone)}")
        good = bool(normal["engine"]) and bool(one["engine"]) and one["fell_back"] and alone["engine"] == "chrome"
        for label, r in (("normal", normal), ("first forced", one), ("all fast forced", alone)):
            for t in r["tried"]:
                out(f"engine-proof: {url}: [{label}] {t['engine']}: {'ok' if t['ok'] else 'failed'} in {t['seconds']} s, {t['words_visible']} visible words ({t['words_raw']} in source)" + (f", source-only check words: {', '.join(h['word'] for h in t['source_check_words'])}" if t["source_check_words"] else "") + (f": {t['why']}" if t["why"] else ""))
        out(f"engine-proof: {url}: {'PROVEN' if good else 'NOT PROVEN'}: fall-back chain " + ("answered at every step" if good else "did not answer at every step"))
        import re as _re
        cmp_ = compare_engines(url, chain, min_words, runner=runner, pages_dir=os.path.join(debug_dir, "pages", _re.sub(r"[^a-z0-9]+", "-", url.lower()).strip("-")[:60]) if debug_dir else "")
        for _l in cmp_["lines"]:
            out(_l)
        saved[url] = {"compare": cmp_["rows"], "chosen": cmp_["chosen"], "fullest": cmp_["fullest"], "gap_words": cmp_["gap"], "proven": good, "normal": normal["tried"], "first_forced": one["tried"], "all_fast_forced": alone["tried"]}
        ok = ok and good
    for _v in verdict_lines(saved, chain):
        out(_v)
    for _v in rung_proof_lines(saved):                                                      # FOLLOW-UP 63: the agent-browser and Lightpanda rungs, each proven or not on its own
        out(_v)
    if debug_dir and saved:                                                                 # F29 R2: a NOT PROVEN can always be diagnosed: per engine the words, the check-word context and the start of the visible text
        import json
        os.makedirs(debug_dir, exist_ok=True)
        with open(os.path.join(debug_dir, "engine-proof.json"), "w", encoding="utf-8") as fh:
            json.dump(saved, fh, indent=1)
        out(f"engine-proof: debug saved to {debug_dir}/engine-proof.json (uploaded as the engine-proof-debug artifact)")
    return ok, urls


def forced_proof(urls, chain, min_words=bakeoff.MIN_BASE_WORDS, *, out=print, runner=None, debug_dir="debug/engine-proof"):
    """ANSWERS L (1 Jan 2027, owner requirement): the engine proof with ONE engine forced by the run's browser choice. Every address is read by that engine only (no fall-back, no breaker), and the verdict is
    PROVEN only for the pages it really read; an engine that read none is NOT PROVEN with its own reasons. Returns (ok, urls): ok is True when it read every address."""
    name = chain[0][0]
    saved, got = {}, 0
    for url in urls:
        r = read_page(url, chain, min_words, runner=runner)
        out(f"engine-proof: {url}: {describe(r)}")
        for t in r["tried"]:
            out(f"engine-proof: {url}: [forced {name}] {t['engine']}: {'ok' if t['ok'] else 'failed'} in {t['seconds']} s, {t['words_visible']} visible words ({t['words_raw']} in source)" + (f": {t['why']}" if t["why"] else ""))
        got += 1 if r["engine"] else 0
        saved[url] = {"forced": name, "read": bool(r["engine"]), "tried": r["tried"]}
    verdict = "PROVEN" if urls and got == len(urls) else ("PARTLY PROVEN" if got else "NOT PROVEN")
    out(f"engine-proof: {name} (forced by the browser choice): {verdict}: read {got} of {len(urls)} page(s) on its own; nothing else was tried, so these numbers are {name}'s alone")
    if debug_dir and saved:
        import json
        os.makedirs(debug_dir, exist_ok=True)
        with open(os.path.join(debug_dir, "engine-proof.json"), "w", encoding="utf-8") as fh:
            json.dump(saved, fh, indent=1)
        out(f"engine-proof: debug saved to {debug_dir}/engine-proof.json (uploaded as the engine-proof-debug artifact)")
    return bool(urls) and got == len(urls), urls


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "chrome-dump":
        chrome_dump(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "proof":
        engine_choice.announce()                                                           # ANSWERS L: the browser-choice line of this run
        urls = sys.argv[2:] or bakeoff.brand_urls()[:3]                                   # no addresses given: the brands' own shop home pages, three of them
        ok_, _ = run_proof(urls)
        sys.exit(0 if ok_ else 1)
    else:
        print("usage: python -m contentintel.engines chrome-dump <url> | proof <url>...")
        sys.exit(2)
