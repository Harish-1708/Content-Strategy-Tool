import copy
import os
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("CONTENTINTEL_LEGACY_GUARDS", "1")       # the existing tests were written for the guards-on behaviour; tests of the shipped (OFF) default run in a clean process
os.environ.setdefault("CONTENTINTEL_ROUTE_REASON", "off")      # FOLLOW-UP 58: tests of other things do not declare a route reason; the tests of the ladder itself turn it back on
os.environ.setdefault("CONTENTINTEL_EMBEDDINGS", "off")      # FOLLOW-UP 58: no test calls an embedding service; the embedding tests inject their own
# ANSWERS I11 (29 Dec 2026): the built-in Apify cap (collectors.DEFAULT_COLLECTORS) is worked out when the package is IMPORTED, and it reads the repository's last-known pool file
# (data/_shared/apify_pool_last.json). Collect #134 saved 30 dollars there instead of 25, so 7 tests read 4350 instead of 3625 on the next Tests run, whatever the update. The test
# process now never reads that live file, at import or later (each test still gets its own file from _reset_the_live_apify_pool); the tool's own behaviour is unchanged.
os.environ["CONTENTINTEL_POOL_FILE"] = str(Path(__import__("tempfile").gettempdir()) / f"contentintel-tests-no-pool-{os.getpid()}.json")
sys.path.insert(0, str(ROOT))

from contentintel.brands import list_brand_slugs, load_brand  # noqa: E402
from contentintel.normalize import normalize_all  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BRANDS_DIR = ROOT / "brands"
BRIEFS_DIR = ROOT / "briefs"

_CACHE = {}


def _no_real_download(url, dest, cookies, max_mb, timeout):
    return None, "no real downloads in tests"


def _no_real_browser(browser_cfg, creds, debug_dir):
    def factory(site):
        raise RuntimeError("no real browser in tests")
    return factory


def _no_real_ytdlp(*args, **kwargs):
    raise ConnectionError("no real yt-dlp in tests")


def _no_real_google(key):
    raise ConnectionError("no real Google in tests")


@pytest.fixture(autouse=True)
def tests_never_write_the_real_ledgers(monkeypatch, tmp_path):
    """FOLLOW-UP 58: the yield ledger and the embedding cache of a test live in the test's own folder, never in data/ of the repository."""
    monkeypatch.setenv("CONTENTINTEL_YIELD_FILE", str(tmp_path / "yield_ledger.json"))
    yield


@pytest.fixture(autouse=True)
def each_test_starts_with_a_fresh_engine_breaker():
    """AUDIT-FIX (sabotage runner clean copy): the engine breaker counts failed reads per engine for the whole process, so a test that made lightpanda fail twice (test_observatory_worker)
    made a LATER test see 'not asked' and fall past it. Every test starts with empty counts; a test that checks the counts sets them up itself."""
    from contentintel import engines as _en
    _en.STATS.clear()
    yield


@pytest.fixture(autouse=True)
def tests_never_touch_the_real_tools(monkeypatch):
    """GitHub has yt-dlp, a network and, in the repository, your real sheet id. A test that did not set up its own stand-in must never reach any of
    them: not the real yt-dlp (it would ask Instagram), not a real browser, not real Google, and not the repository's own sheets.yaml."""
    from contentintel import cli
    from contentintel import sheets as sheets_mod
    monkeypatch.setattr(cli, "_VIDEO_RUNNER", _no_real_download)
    monkeypatch.setattr(cli, "_BROWSER_FACTORY", _no_real_browser)
    monkeypatch.setattr(cli, "_SHEETS_CONNECT", _no_real_google)
    monkeypatch.setattr(cli, "_YTDLP_RUNNER", _no_real_ytdlp)
    monkeypatch.setattr(cli, "_YT_API_GET", _no_real_ytdlp)
    from contentintel import reddit_archive as _ra
    monkeypatch.setattr(_ra, "_default_http", lambda url, timeout=25: (_ for _ in ()).throw(OSError("no real Reddit archive in tests")))          # F14 item 1: on GitHub the real PullPush answered and two Reddit tests got real posts
    real = sheets_mod.load_sheet_config
    monkeypatch.setattr(sheets_mod, "load_sheet_config", lambda path, slugs: real(FIXTURES / "sheets_blank.yaml", slugs) if path == "sheets.yaml" else real(path, slugs))

# Saved catalogues and brief hooks the tests read. They must be uploaded to tests/fixtures/.
REQUIRED_FIXTURES = (
    "swoveralls_full_72.json", "swoveralls_truncated_30.json",
    "duderobe_fetch_a.json", "duderobe_fetch_b.json", "defi_snacks.json",
    "swoveralls_brief_hooks.json", "duderobe_brief_hooks.json",
)


def pytest_collection_modifyitems(config, items):
    """One clear message instead of a hundred file-not-found failures."""
    missing = [n for n in REQUIRED_FIXTURES if not (FIXTURES / n).is_file()]
    if missing:
        pytest.exit(
            "Test data is missing from tests/fixtures/: " + ", ".join(missing) + ". "
            "Upload those files to the tests/fixtures/ folder (README, one-time set-up, step 2).",
            returncode=4)


def load_json(name):
    if name not in _CACHE:
        with open(FIXTURES / name, encoding="utf-8") as fh:
            _CACHE[name] = json.load(fh)
    return copy.deepcopy(_CACHE[name])


def raw_products(name):
    """Fresh copy of the products list from a saved catalogue fixture."""
    return load_json(name)["products"]


@pytest.fixture(scope="session")
def brands():
    return load_all(BRANDS_DIR)


@pytest.fixture
def swov(brands):
    return brands["swoveralls"]


@pytest.fixture
def dude(brands):
    return brands["duderobe"]


@pytest.fixture
def defi(brands):
    return brands["defi_snacks"]


@pytest.fixture
def swov_records(swov):
    records, problems = normalize_all(raw_products("swoveralls_full_72.json"), swov)
    assert not problems
    return records


def by_title(records, title):
    matches = [r for r in records.values() if r["title"] == title]
    assert len(matches) == 1, f"{title!r}: {len(matches)} matches"
    return matches[0]


def by_handle(records, handle):
    matches = [r for r in records.values() if r["handle"] == handle]
    assert len(matches) == 1, f"{handle!r}: {len(matches)} matches"
    return matches[0]


class FakeServer:
    """Pretends to be /products.json. `page_size` caps each page like Shopify's default."""

    def __init__(self, products, page_size=30, repeat_first_page=False):
        self.products = products
        self.page_size = page_size
        self.repeat_first_page = repeat_first_page
        self.calls = []

    def __call__(self, url, params):
        self.calls.append((url, dict(params)))
        page = params["page"]
        size = min(params["limit"], self.page_size)
        if self.repeat_first_page:
            page = 1
        start = (page - 1) * size
        return {"products": self.products[start:start + size]}


@pytest.fixture(autouse=True)
def fresh_sheet_write_pacer(monkeypatch):
    """The sheet write pacer counts writes over a real minute. Every test starts with an empty count, so one test's writes can never make
    another wait, and no test really sleeps (a test that wants to see the waiting builds its own WritePacer)."""
    from contentintel import sheets
    monkeypatch.setattr(sheets, "_PACER", sheets.WritePacer())
    monkeypatch.setattr(sheets, "_SLEEP", lambda seconds: None)           # no test really waits; a test that checks the waits records them itself


@pytest.fixture(autouse=True)
def _reset_guards():
    """Guard switches are process-wide: every test starts from the environment's default and leaves nothing behind."""
    from contentintel import guards
    guards.configure(None)
    yield
    guards.configure(None)


@pytest.fixture(autouse=True)
def no_real_provider_calls(monkeypatch):
    """The free providers that need no key (OVH, AI Horde) are ready on any machine with a network, so on a hosted runner a test that goes through the routed client would reach a REAL provider and get a real
    answer instead of its scripted one. No test reaches a provider on the internet: only this machine's own address (the local gateway and OmniRoute tests start real local servers) is allowed through."""
    from urllib.parse import urlsplit
    from contentintel.ai import clients as ai_clients
    real = ai_clients.default_http

    def guarded(method, url, *, headers, body, timeout):
        if urlsplit(str(url)).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ConnectionError("no real provider calls in tests: " + str(urlsplit(str(url)).hostname))
        return real(method, url, headers=headers, body=body, timeout=timeout)
    monkeypatch.setattr(ai_clients, "default_http", guarded)


@pytest.fixture(autouse=True)
def _no_real_browser_for_the_sessions_proof(monkeypatch):
    """The sessions check proves TikTok and Instagram with a real browser when a run of the tool has one; the tests never start one (a test that wants the proof passes its own `opener`)."""
    monkeypatch.setenv("CONTENTINTEL_SESSIONS_BROWSER_PROOF", "0")


@pytest.fixture(autouse=True)
def _session_debug_goes_to_a_temporary_folder(tmp_path, monkeypatch):
    """FOLLOW-UP 32: the session checks write their debug evidence to debug/session-debug; a test must never leave files in the repository."""
    from contentintel import session_live
    monkeypatch.setattr(session_live, "DEBUG_DIR", tmp_path / "session-debug")


@pytest.fixture(autouse=True)
def _tests_never_write_into_the_real_run_summary(monkeypatch):
    """FOLLOW-UP 55 (Tests #1611): a test that exercised the slice-summary code wrote 'SLICE 2/12: NEVER STARTED ITS CHECKS' into the REAL step summary of the Tests run on GitHub (GITHUB_STEP_SUMMARY is set there), so the run looked as if a sabotage slice had failed. No test writes to the real summary or the real slice files; a test that needs them sets them itself."""
    for name in ("GITHUB_STEP_SUMMARY", "SABOTAGE_SLICE_JSON", "SABOTAGE_CATCH_JSON", "GITHUB_RUN_ID", "GITHUB_JOB", "RUNNER_TEMP"):
        monkeypatch.delenv(name, raising=False)          # FOLLOW-UP 56 (Tests #1620/#1621, 4 tests failed on GitHub and passed everywhere else): GITHUB_RUN_ID is set on GitHub, so the AI-jobs report kept a 'printed earlier in this run' marker in RUNNER_TEMP that the FIRST test to print the block created and every later test (and the JSON-printing stage-1 tests) then read: 'AI jobs: unchanged since the block printed earlier in this run' replaced the block and the JSON had extra text after it. No test may see a run id, a job name or the runner's temp folder unless it sets them itself


@pytest.fixture(autouse=True)
def _reset_the_live_apify_pool(tmp_path, monkeypatch):
    """FOLLOW-UP 65 item 2: the live key count and dollars (apify_budget.set_live_pool) and the fallback notes are process-wide: every test starts from the fallback numbers and leaves nothing behind."""
    monkeypatch.setenv("CONTENTINTEL_POOL_FILE", str(tmp_path / "_pool_last_known.json"))                 # FOLLOW-UP 67: the last-known pool file is per test, so no test reads another's pool
    reset_live_pool()
    yield
    reset_live_pool()


import pytest as _pytest_f70


@_pytest_f70.fixture(autouse=True)
def _fresh_route_ladder_run():
    """FOLLOW-UP 70 item 6: a raw single-key Apify read now walks the route ladder too, so each test starts with a fresh breaker, call list and reason (as a new run does)."""
    from contentintel import route_ladder as _RL
    _RL.reset_run()
    from contentintel import two_way as _TW76
    _TW76.RUN_BOUND[0] = False
    _TW76.RUN_SLUGS[:] = []
    reset_provenance()
    from contentintel import yield_ledger as _YLc
    _YLc.bind("")                                                                    # FOLLOW-UP 73 item 8: a data folder bound by one test never leaks into the next
    yield


# ---- ANSWERS K FINAL (31 Dec 2026): helpers that only tests use, moved here from contentintel -----------------------------------------------------
# Harish approved deleting the definitions that nothing live calls (the 50-definitions check of 31 Dec 2026). These five were test helpers inside the
# package: each clears process-wide state between tests or loads every brand. A production run is a fresh process and never called them.

def load_all(brands_dir="brands"):
    """Every brand in brands_dir, by slug (was contentintel.brands.load_all)."""
    return {slug: load_brand(slug, brands_dir) for slug in list_brand_slugs(brands_dir)}


def reset_live_pool():
    """Forget the live Apify key count, dollars and fallback notes (was apify_budget.reset_live_pool)."""
    from contentintel import apify_budget as AB
    AB._LIVE_POOL.update({"keys": None, "usd": None})
    AB._FALLBACK.clear()


def reset_live():
    """Forget the once-per-run live Apify reading (was apify_gateway.reset_live)."""
    from contentintel import apify_gateway as GW
    GW._LIVE.update({"done": False, "left_usd": None, "keys": 0, "ended": 0, "used0": 0})


def reset_provenance():
    """Forget the in-memory item -> actor map (was route_ladder.reset_provenance)."""
    from contentintel import route_ladder as RL
    RL.PROV.clear()


def unregister_service(name):
    """Take out a service a test registered (was services.unregister_service)."""
    from contentintel import services as SV
    from contentintel.observatory import config as OC
    OC.SERVICE_REGISTRY.pop(name, None)
    SV._refresh_controls()


def unregister_purpose(name):
    """Take out a purpose a test registered (was services.unregister_purpose and observatory.config.unregister_purpose)."""
    from contentintel import services as SV
    from contentintel.observatory import config as OC
    OC.PURPOSES = tuple(p for p in OC.PURPOSES if p != name)
    OC.AI_PURPOSES = tuple(p for p in OC.AI_PURPOSES if p != name)
    SV._refresh_controls()


@pytest.fixture(autouse=True)
def instagram_runs_from_the_pinned_address(monkeypatch):
    """ANSWERS L (1 Jan 2027): a logged-in Instagram read now needs the runner's address to equal the owner's pinned one (instagram_guard.py). The tests written before it were about other things, so each test
    starts on a made-up pinned address (a documentation address) that the fake address lookup also returns, with no owner override; the tests of the rule itself (test_answers_l_instagram.py) change both."""
    from contentintel import instagram_guard as _igg
    monkeypatch.setenv("INSTAGRAM_FIXED_ADDRESS", "203.0.113.10")
    monkeypatch.delenv("INSTAGRAM_OWNER_OVERRIDE", raising=False)
    monkeypatch.setattr(_igg, "LOOKUP", lambda: "203.0.113.10")
    _igg._CACHE.clear(); _igg.RUN.update(loads=0, override_used=False, result="")          # ANSWERS M1: how the last test's Instagram try ended never carries into the next test
    monkeypatch.setattr(_igg, "PAGE_LOG_PATH", "tests/fixtures/no-such-page-log.json")          # ANSWERS M1: a test never reads the repository's real page log for the one-try rule
    yield
    _igg._CACHE.clear(); _igg.RUN.update(loads=0, override_used=False, result="")
