"""AUDIT-FIX group A1: the wrong-brand leaks (C01, C24), the Apify cap (C04/C11, C28, C29, C30), the YouTube lane's daily units (C10), the Reddit archive breaker (C26),
Facebook posts stored once (D01) and the Instagram account security check (C13). Every test here fails on the code before the fix."""
import base64
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contentintel import apify as AP                                  # noqa: E402
from contentintel import apify_gateway as GW                          # noqa: E402
from contentintel import collectors as C                              # noqa: E402
from contentintel import facebook_posts as FB                         # noqa: E402
from contentintel import reddit_archive as RA                         # noqa: E402
from contentintel import reddit_routes as RR                          # noqa: E402
from contentintel import services as SV                               # noqa: E402
from contentintel import session_live as SL                           # noqa: E402
from contentintel import sessions as S                                # noqa: E402
from contentintel import two_way as TW                                # noqa: E402
from contentintel import youtube_collect as YC                        # noqa: E402
from contentintel.observatory import commands as OC                   # noqa: E402
from contentintel.store import Store                                  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = "2026-12-21T10:00:00Z"
MONTH, TODAY = NOW[:7], NOW[:10]


@pytest.fixture(autouse=True)
def _clean_process_state():
    """The live Apify reading and the archive breaker are process-wide: each test starts clean and leaves nothing behind."""
    __import__("conftest").reset_live()
    RA._RUN.update({"fails": 0, "open": False, "full_refused": False})
    yield
    __import__("conftest").reset_live()
    GW._LIVE_SLEEP = None
    RA._RUN.update({"fails": 0, "open": False, "full_refused": False})


def _brand(slug):
    return SimpleNamespace(slug=slug, name=slug.upper())


def _ledger():
    led = MagicMock()
    led.is_paused.return_value = None
    led.status.return_value = {}
    return led


# ---- C01: a global Agent-Reach query is never appended to every brand ------------------------------------------------------------------------

class _ArCli:
    needs_browser, environ = False, {}

    def __init__(self):
        self.calls = 0

    def call_action(self, channel, what, clean, argv, fallback):
        self.calls += 1
        return [{"title": "IINDIEGOGO - Brand X 2.0", "url": "https://www.youtube.com/watch?v=abc", "channel": "Brand X"}]


def _ar_args(tmp_path, brand="", all_=False):
    return SimpleNamespace(ar_channel="youtube", what="search", query="Brand X", url="", param=[], day=None, sources_config=str(ROOT / "sources.yaml"),
                           brand=brand, all=all_, data_dir=str(tmp_path / "data"))


def test_c01_a_global_agentreach_query_goes_once_to_the_shared_area_and_into_no_brand_store(tmp_path, monkeypatch, capsys):
    cli = _ArCli()
    monkeypatch.setattr(SV, "agent_reach_client", lambda *a, **k: cli)
    store = Store(tmp_path / "data")
    code = OC._agentreach(_ar_args(tmp_path, all_=True), store, _ledger(), {"instagram": {"timeout_seconds": 5}}, [_brand("alpha"), _brand("beta"), _brand("gamma")], NOW)
    out = capsys.readouterr().out
    assert code == 0
    for slug in ("alpha", "beta", "gamma"):
        assert store.read_collected(slug) == []                                                    # before the fix: the same rows in all three brands' stores
    shared = (tmp_path / "data" / "_shared" / "agent_reach" / "collected.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(shared) == 1 and json.loads(shared[0])["scope"] == "unscoped" and json.loads(shared[0])["items"][0]["handle"] == "Brand X"
    assert cli.calls == 1                                                                          # fetched once, not once per brand
    assert "kept once in data/_shared/agent_reach/collected.jsonl" in out and "1 result(s)" in out


def test_c01_an_empty_brand_counts_as_no_brand_chosen_and_a_chosen_brand_still_gets_its_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(SV, "agent_reach_client", lambda *a, **k: _ArCli())
    store = Store(tmp_path / "data")
    OC._agentreach(_ar_args(tmp_path, brand=""), store, _ledger(), {"instagram": {"timeout_seconds": 5}}, [_brand("alpha"), _brand("beta")], NOW)
    assert store.read_collected("alpha") == [] and store.read_collected("beta") == []
    OC._agentreach(_ar_args(tmp_path, brand="alpha"), store, _ledger(), {"instagram": {"timeout_seconds": 5}}, [_brand("alpha")], NOW)
    got = store.read_collected("alpha")
    assert len(got) == 1 and got[0]["source"] == "agent_reach_research" and "scope" not in got[0] and store.read_collected("beta") == []


# ---- C24: Reddit collect keeps the global --query/--subreddit out of each brand's own list ------------------------------------------------------

def _reddit_setup(tmp_path, monkeypatch):
    brands_dir = tmp_path / "brands"
    for slug, sub in (("alpha", "alphasub"), ("beta", "betasub")):
        (brands_dir / slug).mkdir(parents=True)
        (brands_dir / slug / "observatory.yaml").write_text(f"reddit:\n  subreddits: [{sub}]\n  queries: []\n", encoding="utf-8")
    seen = []

    def fake_collect(route, client, targets, limit):
        seen.append(list(targets))
        return [{"item_id": f"reddit:{label}", "title": label} for _kind, label in targets], []
    monkeypatch.setattr(RR, "collect", fake_collect)
    monkeypatch.setattr(RR, "RedditAPI", lambda *a, **k: object())
    settings = {"reddit": {"posts_per_target": 5, "max_targets": 20, "timeout_seconds": 5, "api_approval": {}}, "politeness": {"contact": "owner@example.com"}}
    return brands_dir, seen, settings


def _reddit_args(tmp_path, brands_dir, brand="", all_=False):
    return SimpleNamespace(what="collect", route="api", subreddit="globalsub", query="global words", brand=brand, all=all_, brands_dir=str(brands_dir),
                           data_dir=str(tmp_path / "data"), sources_config=str(ROOT / "sources.yaml"))


def test_c24_reddit_reads_each_brands_own_list_and_the_global_extras_only_once_into_the_shared_area(tmp_path, monkeypatch, capsys):
    brands_dir, seen, settings = _reddit_setup(tmp_path, monkeypatch)
    store = Store(tmp_path / "data")
    code = OC._reddit(_reddit_args(tmp_path, brands_dir, all_=True), store, _ledger(), settings, [_brand("alpha"), _brand("beta")], NOW)
    assert code == 0
    assert seen[0] == [("r", "alphasub")] and seen[1] == [("r", "betasub")]                          # before the fix: globalsub and 'global words' were in every brand's list
    assert seen[2] == [("r", "globalsub"), ("q", "global words")] and len(seen) == 3                  # the extras: read once, for the shared area
    alpha_keys = [b["key"] for b in store.read_collected("alpha")]
    assert alpha_keys == ["api:alphasub"] and all("global" not in json.dumps(b) for b in store.read_collected("beta"))
    shared = [json.loads(x) for x in (tmp_path / "data" / "_shared" / "reddit" / "collected.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(shared) == 1 and shared[0]["scope"] == "unscoped" and shared[0]["seeds"] == ["globalsub", "global words"]
    assert "read once and kept in data/_shared/reddit/" in capsys.readouterr().out


def test_c24_a_chosen_brand_still_gets_the_extra_query_and_subreddit(tmp_path, monkeypatch):
    brands_dir, seen, settings = _reddit_setup(tmp_path, monkeypatch)
    store = Store(tmp_path / "data")
    OC._reddit(_reddit_args(tmp_path, brands_dir, brand="alpha"), store, _ledger(), settings, [_brand("alpha")], NOW)
    assert seen == [[("r", "alphasub"), ("r", "globalsub"), ("q", "global words")]]
    assert not (tmp_path / "data" / "_shared" / "reddit").exists()


# ---- C04 / C11: the hard Apify cap is the LIVE cap when the keys were read ------------------------------------------------------------------

class _Inner:
    def __init__(self):
        self.asked = []

    def run(self, actor, payload, **kw):
        self.asked.append(kw.get("max_items"))
        return [{"id": 1}]


def _usage_store(tmp_path, used):
    store = Store(tmp_path / "data")
    store.save_usage({"months": {MONTH: {"apify_items": used}}, "lifetime": {}})
    return store


def _pretend_live_read(left_usd, used0):
    GW._LIVE.update({"done": True, "left_usd": left_usd, "keys": 5, "ended": 0, "used0": used0})


def test_c04_capped_uses_the_live_cap_from_the_keys_not_the_configured_one(tmp_path, capsys):
    store = _usage_store(tmp_path, 3625)
    _pretend_live_read(15.80, 3625)                                                                 # 3625 used + 15.80 x 145 = 5916, as Collect #123 read
    pool = AP.capped(_Inner(), store, NOW, 3625, "collect")
    assert pool.cap == 5916 and pool.cap_source == "live"                                          # before the fix: 3625, and every read refused
    assert pool.room() > 0
    assert "apify cap for collect: 5916 item(s) (the LIVE cap the keys hold)" in capsys.readouterr().out


def test_c04_with_no_key_read_the_configured_cap_stands_and_the_refusal_says_so(tmp_path):
    store = _usage_store(tmp_path, 3625)
    GW._LIVE.update({"done": True, "left_usd": None})                                              # no key could be read in this process
    pool = AP.capped(_Inner(), store, NOW, 3625, "collect")
    assert pool.cap == 3625 and pool.cap_source == "configured"
    with pytest.raises(AP.ProviderConfigError) as exc:
        pool.run("some/actor", {}, max_items=5, max_cost_usd=0.5)
    assert "(3625 of 3625) (the CONFIGURED cap: no Apify key could be read" in str(exc.value)


def test_c11_the_acceptance_check_path_uses_the_live_cap(tmp_path):
    store = _usage_store(tmp_path, 3625)
    _pretend_live_read(15.80, 3625)
    settings = C.load_collector_settings(str(ROOT / "research.yaml"))
    from contentintel.research import Ledger
    cap, src = C._check_apify_cap(settings, Ledger(store.load_usage(), MONTH), NOW)
    assert (cap, src) == (5916, "live")
    GW._LIVE.update({"done": True, "left_usd": None})
    assert C._check_apify_cap(settings, Ledger(store.load_usage(), MONTH), NOW) == (settings.apify_monthly_items, "configured")
    src_text = (ROOT / "contentintel" / "collectors.py").read_text(encoding="utf-8")
    assert "_cap, _src = _check_apify_cap(settings, ledger, now)" in src_text and "if settings.apify_monthly_items - ledger.month_used(\"apify_items\") < items:" not in src_text


class _CheckApify:
    """UPDATE 127 (v74): an Apify stand-in for the Acceptance check path that records every read it is asked for."""
    def __init__(self):
        self.calls = []

    def run(self, actor, payload, max_items=None, max_cost_usd=None):
        self.calls.append(actor)
        return []


def _acceptance_apify_row(tmp_path):
    from contentintel import browser as B
    from contentintel.research import Ledger
    store = _usage_store(tmp_path, 3625)
    settings = C.load_collector_settings(str(ROOT / "research.yaml"))
    cfg = B.load_browser_settings(str(ROOT / "browser.yaml"))
    fake = _CheckApify()
    rows = C.check_collectors(None, {}, settings, cfg, store, Ledger, NOW, ["tiktok"], items=3, apify=fake, backend="apify")
    return rows[0], fake, settings


def test_c11_the_acceptance_check_reads_through_apify_while_the_live_cap_has_room(tmp_path):
    """UPDATE 127 (v74): the call site itself, not the source text: 3625 of the configured 3625 are used, the keys still hold credit, so the check must make its read (the Collect #123 situation)."""
    _pretend_live_read(15.80, 3625)
    row, fake, settings = _acceptance_apify_row(tmp_path)
    assert settings.apify_monthly_items == 3625
    assert fake.calls and "no Apify items left" not in row["detail"]


def test_c11_the_acceptance_check_skips_and_says_so_when_the_keys_cannot_be_read(tmp_path):
    GW._LIVE.update({"done": True, "left_usd": None})
    row, fake, _settings = _acceptance_apify_row(tmp_path)
    assert fake.calls == [] and "skipped: no Apify items left under your monthly cap (3625 of 3625, the CONFIGURED cap" in row["detail"]


# ---- C28: the live key read is retried before falling back ------------------------------------------------------------------------------------

def _cfg(*names):
    return {"keys": [{"name": n, "secret": f"TOK_{n}"} for n in names], "items_per_usd": 145, "live_total": True}


def test_c28_a_key_whose_read_fails_once_is_asked_again_and_the_live_cap_is_used(capsys):
    calls, sleeps = [], []
    GW._LIVE_SLEEP = sleeps.append

    class Client:
        def __init__(self, token):
            self.token = token

        def usage(self):
            calls.append(self.token)
            if len(calls) == 1:
                raise ConnectionError("blip")
            return {"limit": 5.0, "used": 1.0, "ends": ""}
    got = GW.live_total(_cfg("k1"), {"months": {}}, MONTH, TODAY, environ={"TOK_k1": "x"}, client_factory=Client)
    assert got == int(4.0 * 145) and calls == ["x", "x"] and sleeps == [GW.LIVE_RETRY_WAITS[0]]          # before the fix: None (one try per process) and the fallback cap for the whole run
    assert "retry 1 of 2" in capsys.readouterr().out


def test_c28_retries_are_bounded_and_a_key_with_no_secret_is_never_retried():
    calls, sleeps = [], []
    GW._LIVE_SLEEP = sleeps.append

    class Dead:
        def __init__(self, token):
            pass

        def usage(self):
            calls.append(1)
            raise TimeoutError("down")
    assert GW.live_total(_cfg("k1", "k2"), {"months": {}}, MONTH, TODAY, environ={"TOK_k1": "x"}, client_factory=Dead) is None
    assert len(calls) == 1 + len(GW.LIVE_RETRY_WAITS) and sleeps == list(GW.LIVE_RETRY_WAITS)        # k2 has no secret: never asked


# ---- C29: the summary step reports the live cap the Collect step recorded -------------------------------------------------------------------

def test_c29_the_summary_uses_the_live_reading_recorded_by_the_collect_step(tmp_path):
    usage = {"months": {MONTH: {"apify_items": 3625}}}

    class Client:
        def __init__(self, token):
            pass

        def usage(self):
            return {"limit": 25.0, "used": 9.2, "ends": ""}
    GW.live_total(_cfg("k1"), usage, MONTH, TODAY, environ={"TOK_k1": "x"}, client_factory=Client)            # the Collect step: keys read live
    __import__("conftest").reset_live()                                                                                         # the summary step: a new process with no keys
    line = GW.adopt_recorded_live(TODAY)
    assert "uses the LIVE reading the Collect step recorded" in line and "$15.80 left" in line
    cap_line = TW.apify_cap_line(usage, MONTH, today=TODAY)
    assert "FALLBACK" not in cap_line and "cap is reached" not in cap_line and "of 5916 items used" in cap_line          # before the fix: "APIFY CAP (FALLBACK ...) ... the CONFIGURED cap is reached"


def test_c29_a_reading_from_another_day_is_not_used_and_a_process_that_read_keys_keeps_its_own(tmp_path):
    rec = GW._live_record_file()
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"day": "2026-12-20", "left_usd": 15.8, "keys": 5, "ended": 0, "used0": 10, "rows": [], "pool": [5, 25.0]}), encoding="utf-8")
    assert "not today, so it is not used" in GW.adopt_recorded_live(TODAY) and GW._LIVE["left_usd"] is None
    _pretend_live_read(3.0, 7)
    assert GW.adopt_recorded_live("2026-12-20") == "" and GW._LIVE["left_usd"] == 3.0
    src = (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")
    assert src.index("_GWs.adopt_recorded_live(now[:10])") < src.index("TW.apify_cap_line(store.load_usage(), now[:7], today=now[:10])")


# ---- C30: reddit_fallback_actor is a known key; an unreadable file keeps Reddit ON ---------------------------------------------------------------

def test_c30_reddit_fallback_actor_in_research_yaml_no_longer_stops_collect(tmp_path):
    cfg = tmp_path / "research.yaml"
    cfg.write_text("collectors:\n  apify:\n    reddit_fallback_actor: someone/reddit-actor\n", encoding="utf-8")
    C.load_collector_settings(str(cfg))                                                             # before the fix: CollectError unknown 'reddit_fallback_actor'
    assert AP.reddit_fallback_actor(str(cfg)) == "someone/reddit-actor"


def test_c30_an_unreadable_research_yaml_does_not_hold_reddit_and_says_so(tmp_path, capsys):
    bad = tmp_path / "research.yaml"
    bad.write_text("collectors: [unclosed\n", encoding="utf-8")
    assert AP.reddit_held(str(bad)) is False and AP.reddit_held(str(tmp_path / "missing.yaml")) is False
    out = capsys.readouterr().out
    assert "::warning::" in out and "reddit_hold takes its default (false: Reddit through Apify stays ON)" in out
    held = tmp_path / "held.yaml"
    held.write_text("collectors:\n  apify:\n    reddit_hold: true\n", encoding="utf-8")
    assert AP.reddit_held(str(held)) is True                                                       # the owner's own hold still works


# ---- C10: the YouTube lane's daily units are saved per Pacific day ---------------------------------------------------------------------------

def test_c10_the_youtube_lane_count_survives_a_new_process_on_the_same_day(tmp_path):
    data = tmp_path / "data"
    api = YC.default_api({"YOUTUBE_API_KEY": "k"}, str(data), NOW)
    api.quota.spend(101)
    saved = json.loads((data / "_shared" / "youtube_quota.json").read_text(encoding="utf-8"))
    assert saved["used"] == 101                                                                    # before the fix: never saved, every process started at 0
    again = YC.default_api({"YOUTUBE_API_KEY": "k"}, str(data), NOW)
    assert again.quota.used == 101 and again.quota.cap == 2000
    nextday = YC.default_api({"YOUTUBE_API_KEY": "k"}, str(data), "2026-12-23T10:00:00Z")
    assert nextday.quota.used == 0


def test_c10_the_cap_comes_from_inspiration_yaml_and_is_enforced_across_processes(tmp_path, monkeypatch):
    cfg = tmp_path / "inspiration.yaml"
    cfg.write_text("youtube_daily_unit_cap: 150\n", encoding="utf-8")
    assert YC.lane_daily_units(str(cfg)) == 150 and YC.lane_daily_units(str(tmp_path / "missing.yaml")) == 2000
    monkeypatch.setattr(YC, "lane_daily_units", lambda path="inspiration.yaml": 150)
    data = tmp_path / "data"
    YC.default_api({"YOUTUBE_API_KEY": "k"}, str(data), NOW).quota.spend(101)
    second = YC.default_api({"YOUTUBE_API_KEY": "k"}, str(data), NOW)
    with pytest.raises(Exception) as exc:
        second.quota.spend(101)
    assert "daily limit for YouTube (150 units" in str(exc.value)
    from contentintel import inspiration as INS
    assert INS.load_config(str(ROOT / "inspiration.yaml"))["youtube_daily_unit_cap"] == 2000


# ---- C26: the Reddit archive breaker and the remembered 422 ----------------------------------------------------------------------------------

def test_c26_two_timeouts_in_a_row_skip_the_archive_for_the_rest_of_the_run(monkeypatch, capsys):
    calls = []

    def slow(url, timeout=25):
        calls.append(url)
        raise TimeoutError("timed out")
    monkeypatch.setattr(RA, "_default_http", slow)
    notes = [RA.search(q, 5)[1] for q in ("a", "b", "c", "d")]
    assert len(calls) == 2                                                                         # before the fix: 4 calls, 25 s each
    assert "could not be reached (TimeoutError)" in notes[0] and "skipped for the rest of this run" in notes[2] and "skipped for the rest of this run" in notes[3]
    assert capsys.readouterr().out.count("the archive is skipped for the rest of this run") == 1


def test_c26_an_answer_resets_the_count_and_an_injected_client_is_never_cut_off(monkeypatch):
    seq = iter([TimeoutError("t"), (200, json.dumps({"data": []})), TimeoutError("t"), (200, json.dumps({"data": []}))])

    def flaky(url, timeout=25):
        nxt = next(seq)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt
    monkeypatch.setattr(RA, "_default_http", flaky)
    for q in ("a", "b", "c", "d"):
        RA.search(q, 5)
    assert RA._RUN["open"] is False
    own = []

    def injected(url):
        own.append(url)
        raise TimeoutError("t")
    for q in ("a", "b", "c"):
        RA.search(q, 5, http=injected)
    assert len(own) == 3


def test_c26_after_one_422_the_short_form_is_asked_straight_away(monkeypatch):
    calls = []

    def answer(url, timeout=25):
        calls.append(url)
        return (422, "") if "sort=desc" in url else (200, json.dumps({"data": [{"id": "p1", "title": "a post"}]}))
    monkeypatch.setattr(RA, "_default_http", answer)
    rows1, note1 = RA.search("first", 5)
    rows2, note2 = RA.search("second", 5)
    assert len(rows1) == 1 and len(rows2) == 1 and "HTTP 422" in note1
    assert len(calls) == 3 and "sort=desc" not in calls[2]                                          # before the fix: 4 calls (the 422 doubled every query)
    assert "refused the full query form earlier in this run" in note2


# ---- D01: a Facebook Page post is stored once; later reads update its counts ---------------------------------------------------------------

def _graph_post(pid, reactions):
    return {"post_id": pid, "message": {"text": f"post {pid}"}, "reaction_count": {"count": reactions}, "comment_count": {"total_count": 1},
            "share_count": {"count": 0}, "permalink_url": f"https://www.facebook.com/brandpage/posts/{pid}"}


def test_d01_the_same_page_posts_are_not_stored_again_and_their_counts_are_updated_in_place(tmp_path):
    store = Store(tmp_path / "data")
    cfg = {"facebook": {"pages": ["brandpage"]}}
    reactions = {"n": 10}

    def launcher(url):
        return [_graph_post("1", reactions["n"]), _graph_post("2", 5)], [], "Brand Page posts", url
    for run in ("r1", "r2", "r3"):
        FB.collect_brand(_brand("demo"), cfg, None, store, NOW, run, state_dict={"cookies": []}, launcher=launcher)
        reactions["n"] += 10
    records = store.read_collected("demo")
    items = [i for r in records for i in r["items"]]
    assert len(records) == 3 and len(items) == 2                                                   # before the fix: 6 items (every visit stored both posts again)
    post1 = next(i for i in items if i["item_id"] == "facebook:1")
    assert post1["likes"] == 30 and post1["counts_read_at"] == NOW                                  # the latest counts, on the one stored copy
    assert records[1]["already_stored"] == 2 and records[1]["items"] == []


def test_d01_a_new_post_is_still_stored_and_counted_new(tmp_path):
    store = Store(tmp_path / "data")
    cfg = {"facebook": {"pages": ["brandpage"]}}
    posts = [[_graph_post("1", 1)], [_graph_post("1", 2), _graph_post("9", 3)]]

    def launcher(url):
        return posts.pop(0), [], "Brand Page posts", url
    FB.collect_brand(_brand("demo"), cfg, None, store, NOW, "r1", state_dict={"cookies": []}, launcher=launcher)
    new, notes = FB.collect_brand(_brand("demo"), cfg, None, store, NOW, "r2", state_dict={"cookies": []}, launcher=launcher)
    assert new == 1 and [i["item_id"] for i in store.read_collected("demo")[1]["items"]] == ["facebook:9"]
    assert any("1 already-stored post(s) had their counts updated in place" in n for n in notes)


# ---- C13: landing on Instagram's account security check needs the owner -------------------------------------------------------------------

VALUE = "SECRETVALUE0123456789ABCDEF"
CHALLENGE_URL = "https://www.instagram.com/auth_platform/challengepicker/?apc=AbCdEf&next=%2F"


def _environ(platform):
    spec = S.PLATFORMS[platform]
    names = list(spec["required"]) or [spec["any_of"][0]]
    exp = datetime.fromisoformat("2027-06-01T00:00:00+00:00").timestamp()
    cookies = [{"name": n, "value": VALUE + n, "domain": "." + spec["hosts"][0], "path": "/", "httpOnly": True, "secure": True, "expires": exp} for n in names]
    return {spec["secret"]: base64.b64encode(json.dumps({"cookies": cookies, "origins": []}).encode()).decode()}


class _Browser:
    def __init__(self, url):
        self.url, self.opened = url, []

    def open(self, url):
        self.opened.append(url)

    def exists(self, selectors):
        return False

    def text(self, selectors):
        return ""


def _proof(url):
    import contextlib

    @contextlib.contextmanager
    def opener(site, cfg, pacing, text, debug, headless=True):
        yield _Browser(url)
    session = S.load("instagram", _environ("instagram"), "2026-12-19T10:00:00Z")
    return SL.browser_proof("instagram", S.PLATFORMS["instagram"], session, opener=opener, sleep=lambda s: None)


@pytest.mark.parametrize("url", [CHALLENGE_URL, "https://www.instagram.com/challenge/?next=/", "https://www.instagram.com/accounts/suspended/", "https://www.instagram.com/checkpoint/123/"])
def test_c13_a_landing_on_the_account_security_check_is_a_refusal_the_owner_must_clear(url):
    got = _proof(url)
    assert got["state"] == SL.REJECTED and SL.REJECTED in SL.OWNER_ACTION                          # before the fix: UNCONFIRMED "check 1 of 3" (or a BLOCKED warning)
    assert "clear the security check" in got["reason"] and "capture a new session" in got["reason"] and "apc=" not in got["reason"]


def test_c13_a_half_drawn_page_on_the_normal_address_is_still_unconfirmed():
    got = _proof("https://www.instagram.com/")
    assert got["state"] == SL.UNCONFIRMED and "after waiting and one reload" in got["reason"]
    assert not SL.account_check_landing("https://www.instagram.com/explore/tags/challenge_accepted/") and not SL.account_check_landing("https://evil.example/instagram.com/challenge/")


def test_c13_the_worker_route_gives_the_same_owner_instruction(tmp_path):
    import subprocess
    spec = S.PLATFORMS["instagram"]

    def worker(argv, env=None, **kw):
        job = json.loads(Path(argv[-2]).read_text(encoding="utf-8"))
        page = {"ok": True, "status": 200, "final_url": CHALLENGE_URL, "title": "Instagram", "text": "x " * 40, "html": "<html>" + "x " * 200 + "</html>"}
        Path(argv[-1]).write_text(json.dumps({"ok": True, "results": [page for _ in job["items"]]}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")
    settings = SV.load_settings(None, str(tmp_path / "data"))
    ledger = SL.SessionLedger(tmp_path / "sessions_health.json")
    row = SL.check_platform("instagram", settings, "owner@example.com", sys.executable, environ=_environ("instagram"), runner=worker, now="2026-12-19T10:00:00Z", ledger=ledger, proof=lambda *a, **k: None)
    assert row["state"] == SL.REJECTED and "clear the security check" in row["reason"] and spec["label"] in row["reason"]
