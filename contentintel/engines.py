"""F28 R11: one public-page reader with a fixed order of engines and an AUTOMATIC fall-back to Chrome.

Order (from bakeoff.yaml > chain): the fast engines first (agent-browser, then Lightpanda: both measured GO in Bake-off #32), Chrome last. An engine's answer is used only when it is a real page:
enough different words (the bake-off's own floor) and none of the block-page phrases. Anything else (not installed, a timeout, an empty or blocked answer) goes to the next engine and is RECORDED, so
a run summary can say which engine read the page and which ones failed first. Public pages only: nothing here logs in, hides what the browser is or solves a check; a page that shows a check is reported as a check.
Obscura is not in the chain: Bake-off #32 measured it NO-GO (1 of 9 pages, 16.43 s median, 33 % of the words), so it stays a bake-off candidate only. `force_fail` makes named engines fail on purpose, which is how the fall-back is proven live."""
import sys
import time

from . import bakeoff

CHAIN = ("agent_browser", "lightpanda", "chrome")
CHROME_COMMAND = f"{sys.executable} -m contentintel.engines chrome-dump {{url}}"


def load_chain(path=bakeoff.CONFIG_FILE):
    """(ordered list of (name, engine dict)), min words). The chain comes from bakeoff.yaml `chain:` (a list of engine names) with Chrome as an engine named `chrome` that defaults to this module's own command."""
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
    return [(n, engines[n]) for n in names], int(data.get("min_baseline_words", bakeoff.MIN_BASE_WORDS))


def usable(html, min_words):
    """(ok, why): a real page has enough different words and no block-page phrase."""
    text = (html or "").lower()
    if len(bakeoff.words(html)) < min_words:
        return False, f"only {len(bakeoff.words(html))} different words (needs {min_words})"
    hit = next((w for w in bakeoff.CHECK_WORDS if w in text), "")
    return (False, f"the page shows a check ('{hit}')") if hit else (True, "")


def read_page(url, chain, min_words=bakeoff.MIN_BASE_WORDS, *, force_fail=(), runner=None, clock=time.monotonic):
    """{'html', 'engine', 'seconds', 'tried': [{'engine','ok','seconds','why'}], 'fell_back'} : the first engine that gives a usable page wins; html is '' and engine '' when every engine failed."""
    kw = {"runner": runner} if runner else {}
    tried = []
    for name, engine in chain:
        if name in force_fail:
            tried.append({"engine": name, "ok": False, "seconds": 0.0, "why": "forced to fail for the fall-back proof"})
            continue
        html, secs, why = bakeoff.run_engine(engine, url, clock=clock, **kw)
        if html is not None:
            ok, why = usable(html, min_words)
            if ok:
                tried.append({"engine": name, "ok": True, "seconds": secs, "why": ""})
                return {"html": html, "engine": name, "seconds": secs, "tried": tried, "fell_back": len(tried) > 1}
        tried.append({"engine": name, "ok": False, "seconds": secs, "why": why})
    return {"html": "", "engine": "", "seconds": 0.0, "tried": tried, "fell_back": True}


def describe(result):
    first = result["tried"][0]["engine"] if result["tried"] else "?"
    fails = "; ".join(f"{t['engine']} failed ({t['why']})" for t in result["tried"] if not t["ok"])
    if result["engine"]:
        return f"read by {result['engine']} in {result['seconds']} s" + (f" after {fails}" if fails else f" (first choice {first})")
    return f"no engine could read the page: {fails}"


def chrome_dump(url):
    """Print the page's rendered HTML from Playwright Chromium (the engine the logged-in collectors already use, here with no session)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        try:
            page = browser.new_page()
            page.goto(url, wait_until="load", timeout=45000)
            sys.stdout.write(page.content())
        finally:
            browser.close()


def run_proof(urls, config=bakeoff.CONFIG_FILE, *, out=print, runner=None):
    """The live proof: every address read once normally, then once with the first fast engine FORCED to fail (the fall-back must carry the read), then once with every fast engine forced to fail (Chrome alone). Returns (ok, lines)."""
    chain, min_words = load_chain(config)
    fast = [n for n, _ in chain if n != "chrome"]
    ok = True
    for url in urls:
        normal = read_page(url, chain, min_words, runner=runner)
        out(f"engine-proof: {url}: normal: {describe(normal)}")
        one = read_page(url, chain, min_words, force_fail=fast[:1], runner=runner)
        out(f"engine-proof: {url}: first engine forced to fail: {describe(one)}")
        alone = read_page(url, chain, min_words, force_fail=fast, runner=runner)
        out(f"engine-proof: {url}: all fast engines forced to fail: {describe(alone)}")
        good = bool(normal["engine"]) and bool(one["engine"]) and one["fell_back"] and alone["engine"] == "chrome"
        out(f"engine-proof: {url}: {'PROVEN' if good else 'NOT PROVEN'}: fall-back chain " + ("answered at every step" if good else "did not answer at every step"))
        ok = ok and good
    return ok, urls


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "chrome-dump":
        chrome_dump(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "proof":
        urls = sys.argv[2:] or bakeoff.brand_urls()[:3]                                   # no addresses given: the brands' own shop home pages, three of them
        ok_, _ = run_proof(urls)
        sys.exit(0 if ok_ else 1)
    else:
        print("usage: python -m contentintel.engines chrome-dump <url> | proof <url>...")
        sys.exit(2)
