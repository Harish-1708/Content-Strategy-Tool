"""AUDIT-FIX group A2 (Content Strategy Tool audit, 2026-12-21): the shared Serper credit cap (C05, L15), the run-level source breaker (C06), the fair cut before judging (C07), the archive top-up rotation (C08),
the time budget inside the judging loops (C09), the atomic and checked Inspiration save (C25), atomic shared JSON writes (L13) and the double 'inspiration:' prefix (L16).
Every provider here is mocked: nothing touches the network."""
import argparse
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contentintel import inspiration as INS  # noqa: E402
from contentintel import intel_cli as IC  # noqa: E402
from contentintel import providers as P  # noqa: E402
from contentintel import research as R  # noqa: E402
from contentintel import route_ladder as RL  # noqa: E402
from contentintel import scout as SC  # noqa: E402
from contentintel.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MONTH = time.strftime("%Y-%m", time.gmtime())


class FakeHttp:
    """Serper's HTTP answers, scripted: each POST pops the next answer and is counted (one POST = one Serper credit)."""

    def __init__(self, answers=None, status=200):
        self.answers, self.status, self.calls = list(answers or []), status, []

    def __call__(self, method, url, *, params=None, json_body=None, headers=None, timeout=30):
        self.calls.append(json_body)
        body = self.answers.pop(0) if self.answers else {"organic": [{"title": "t", "link": "https://example.org/a", "snippet": "s", "position": 1}]}
        return self.status, body, None


def _usage(tmp_path):
    return Store(tmp_path / "data").load_usage()


def _serper(http):
    return P.SerperDev("k", http=http, sleep=lambda s: None)


# --- C05: every Serper search goes through the shared, counted path ---------------------------------------------------------------------------

def test_a_counted_serper_search_is_charged_to_the_shared_ledger_and_saved_at_once(tmp_path):
    http = FakeHttp()
    s = R.counted(_serper(http), Store(tmp_path / "data"), "test feature")
    assert isinstance(s, R.CountedSearch)
    got = s.search("a query", num=5)
    assert [r.url for r in got] == ["https://example.org/a"] and len(http.calls) == 1
    u = _usage(tmp_path)
    assert u["months"][MONTH]["serper_dev"] == 1 and u["lifetime"]["serper_dev"] == 1
    s.search("another query")
    u = _usage(tmp_path)
    assert u["months"][MONTH]["serper_dev"] == 2 and u["lifetime"]["serper_dev"] == 2 and s.used == 2
    assert s.name == "serper_dev" and s.label == "Serper.dev"                                       # everything else is the provider's own


@pytest.mark.parametrize("months,lifetime", [({MONTH: {"serper_dev": 250}}, {"serper_dev": 250}), ({}, {"serper_dev": 2400})])
def test_the_existing_monthly_and_lifetime_caps_refuse_a_counted_search_before_anything_is_asked(tmp_path, months, lifetime):
    store = Store(tmp_path / "data")
    store.save_usage({"months": months, "lifetime": lifetime})
    http = FakeHttp()
    s = R.counted(_serper(http), store, "Inspiration web")
    with pytest.raises(P.QuotaError) as err:
        s.search("q")
    assert isinstance(err.value, R.CapReached) and http.calls == []
    assert "no credits left under the cap" in str(err.value) and "research.yaml providers.serper_dev" in str(err.value) and "the Inspiration web search was not made" in str(err.value)
    assert store.load_usage() == {"months": months, "lifetime": lifetime}                           # nothing charged
    assert R.load_settings("research.yaml").caps["serper_dev"].monthly_cap == 250 and R.load_settings("research.yaml").caps["serper_dev"].lifetime_cap == 2400   # the caps themselves are unchanged


def test_a_held_ledger_keeps_a_counted_charge_when_it_is_saved_later(tmp_path):
    store = Store(tmp_path / "data")
    held = R.Ledger(store.load_usage(), MONTH)                                                     # Collect's own ledger, loaded at the start of its run
    held.charge("apify_items", 5)
    R.counted(_serper(FakeHttp()), store, "benchmark page finder").search("q")                     # the page finder searches during Collect
    store.save_usage(held.usage)                                                                   # Collect saves its ledger later
    u = store.load_usage()
    assert u["lifetime"]["serper_dev"] == 1 and u["lifetime"]["apify_items"] == 5


def test_only_the_real_serper_is_wrapped_and_none_stays_none(tmp_path):
    other = SimpleNamespace(name="serper_dev", search=lambda q, num=10: [])
    assert R.counted(other, Store(tmp_path), "x") is other and R.counted(None, Store(tmp_path), "x") is None
    once = R.counted(_serper(FakeHttp()), Store(tmp_path), "x")
    assert R.counted(once, Store(tmp_path), "x") is once


def test_the_inspiration_web_search_is_counted(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(P, "default_http", http)
    fn = IC._web_mechanism_search({"SERPER_API_KEY": "k"}, Store(tmp_path / "data"))
    rows, said = fn("montage", "tiktok.com", 5)
    assert rows and http.calls[0]["q"] == "site:tiktok.com montage"
    assert _usage(tmp_path)["lifetime"]["serper_dev"] == 1
    Store(tmp_path / "data").save_usage({"months": {MONTH: {"serper_dev": 250}}, "lifetime": {"serper_dev": 250}})
    with pytest.raises(P.QuotaError):
        fn("montage", "", 5)
    assert len(http.calls) == 1


def test_the_cli_finders_probes_and_registry_search_are_counted(tmp_path, monkeypatch):
    from contentintel import cli
    from contentintel import main_page
    http = FakeHttp()
    real = _serper(http)
    args = SimpleNamespace(data_dir=str(tmp_path / "data"), research_config="research.yaml")
    monkeypatch.setattr(cli, "_search_providers", lambda a, purpose: {"serper_dev": real})
    seen = {}
    monkeypatch.setattr(main_page, "make_finder", lambda serper, claude, get_html, label="": seen.setdefault("finder", serper))
    cli._page_finder_status(SimpleNamespace(json_task=lambda *a, **k: {}), args)
    assert isinstance(seen["finder"], R.CountedSearch)
    seen["finder"].search("benchmark page")
    assert _usage(tmp_path)["lifetime"]["serper_dev"] == 1
    monkeypatch.setattr(cli, "_routed", lambda *a, **k: None)
    _claude, search, _get = cli._registry_clients(args, Store(tmp_path / "data"))
    search("canon query")
    assert _usage(tmp_path)["lifetime"]["serper_dev"] == 2
    wrapped = cli._counted_serper(real, args, None, "public-search probe")
    assert isinstance(wrapped, R.CountedSearch) and wrapped.store.data_dir == Path(args.data_dir)


def test_every_direct_serper_use_in_the_audited_places_goes_through_the_counted_path():
    for rel, n in (("contentintel/cli.py", 4), ("contentintel/research_tools.py", 2)):
        text = (ROOT / rel).read_text()
        direct = [ln for ln in text.splitlines() if '.get("serper_dev")' in ln]
        assert len(direct) == n, rel
        assert all("counted" in ln for ln in direct), [ln.strip()[:120] for ln in direct if "counted" not in ln]
    text = (ROOT / "contentintel/intel_cli.py").read_text()
    assert "provider = SerperDev(key)" not in text and "provider = _R.counted(pool, store" in text and "pool = build_serper(env)" in text          # ANSWERS-4 (2026-12-22): the Serper key pool (every key set), still through the counted path


# --- L15: what a Serper search really spent is charged --------------------------------------------------------------------------------------

def _empty_then_results():
    return FakeHttp([{"organic": []}, {"organic": [{"title": "t", "link": "https://example.org/b", "position": 1}]}])


def test_serper_counts_the_retry_without_filters_as_a_second_credit(tmp_path):
    http = _empty_then_results()
    sd = _serper(http)
    got = sd.search("q", country="us", recency="week")
    assert len(http.calls) == 2 and got and sd.last_spent == 2 and P.spent_credits(sd, 1) == 2
    s = R.counted(_serper(_empty_then_results()), Store(tmp_path / "data"), "x")
    s.search("q", country="us")
    assert _usage(tmp_path)["lifetime"]["serper_dev"] == 2


def test_the_research_provider_check_charges_two_credits_for_a_double_search(tmp_path):
    http = FakeHttp([{"organic": []}, {"organic": [{"title": "t", "link": "https://example.org/b"}]}, {"news": [{"title": "n", "link": "https://example.org/n"}]}])
    store = Store(tmp_path / "data")
    (tmp_path / "r.yaml").write_text("defaults:\n  country: us\n")
    settings = R.load_settings(tmp_path / "r.yaml")
    rows = R.check_providers({"serper_dev": _serper(http)}, store, settings, "2026-12-21T00:00:00Z")
    assert len(http.calls) == 3 and [r["credits"] for r in rows] == [2, 1]
    assert store.load_usage()["lifetime"]["serper_dev"] == 3


# --- C06: the source breaker ---------------------------------------------------------------------------------------------------------------

CFG = {**INS.DEFAULTS, "queries": ["a", "b", "c", "d", "e"], "occasions": ["x", "y", "z", "w", "v"], "inbox": [], "web_queries_per_run": 2, "youtube_queries_per_run": 5}


def test_serper_out_of_credits_stops_the_web_source_for_the_rest_of_the_run_with_one_line():
    said, calls = [], []

    def web(q, site, n):
        calls.append((q, site))
        raise P.QuotaError("Serper.dev is out of credits (HTTP 400)")
    brk = INS.SourceBreaker(True, say=said.append)
    _refs, notes = INS.gather(CFG, "/nonexistent", [], lambda q, n: ([], ""), web_search=web, breaker=brk)
    assert len(calls) == 1                                                                         # 6 without the breaker
    assert len(said) == 1 and said[0].startswith("serper (open web, TikTok, Instagram): QuotaError: Serper.dev is out of credits (HTTP 400) - skipped for the rest of this run")
    assert any("failed: QuotaError: Serper.dev is out of credits" in n for n in notes)
    assert "web" in brk.opened and brk.skipped["web"] == 5 and "5 later ask(s) not made" in brk.summary()


def test_the_youtube_budget_refusal_and_two_archive_timeouts_switch_those_sources_off():
    yt_calls, arch_calls = [], []

    def yt(q, n):
        yt_calls.append(q)
        exc = RuntimeError("the tool's own daily limit for YouTube (2000 units) would be crossed; this waits for tomorrow")
        exc.budget = True
        raise exc

    def arch(q, n):
        arch_calls.append(q)
        return [], "the Reddit archive could not be reached (TimeoutError)"
    said = []
    INS.gather(CFG, "/nonexistent", [], arch, youtube_search=yt, breaker=INS.SourceBreaker(True, say=said.append))
    assert len(yt_calls) == 1 and len(arch_calls) == 2                                            # 5 YouTube and 30 archive calls without the breaker
    assert any(s.startswith("youtube: RuntimeError: the tool's own daily limit") for s in said) and any(s.startswith("reddit archive: 2 timeouts in a row") for s in said)


def test_the_owner_switch_off_keeps_asking_every_query():
    calls = []

    def web(q, site, n):
        calls.append(q)
        raise P.QuotaError("Serper.dev is out of credits (HTTP 400)")
    said = []
    INS.gather(CFG, "/nonexistent", [], lambda q, n: ([], ""), web_search=web, breaker=INS.SourceBreaker(False, say=said.append))
    assert len(calls) == 6 and said == []
    assert INS.load_config("inspiration.yaml")["source_breaker"] is True                          # ON by default


def test_the_scout_shares_the_breaker_and_its_notes_carry_the_message():
    calls = []

    def web(q, site, n):
        calls.append((q, site))
        raise P.QuotaError("Serper.dev is out of credits (HTTP 400)")
    angles = [{"key": "a", "angle": "angle a", "queries": ["q1", "q2"]}, {"key": "b", "angle": "angle b", "queries": ["q3"]}]
    cfg = {**INS.DEFAULTS, "web_sites": ["", "tiktok.com", "instagram.com"]}
    said = []
    brk = INS.SourceBreaker(True, say=said.append)
    refs, lines = SC.follow_threads(SimpleNamespace(json_task=lambda *a, **k: {}), angles, cfg, SC.controls({"scout_max_rounds": 1}), set(),
                                    archive_search=lambda q, n: ([{"title": f"hit {q}", "body": "b", "url": f"u/{q}"}], ""), web_search=web, breaker=brk)
    assert len(calls) == 1 and len(refs) == 3                                                      # 9 web calls without the breaker; the archive goes on
    assert any("web QuotaError (said, the others go on): Serper.dev is out of credits (HTTP 400)" in ln for ln in lines)
    calls.clear()
    INS.gather(CFG, "/nonexistent", [], lambda q, n: ([], ""), web_search=web, breaker=brk)       # the same run's later pass: not asked at all
    assert calls == []


def test_a_scout_with_every_source_switched_off_stops_asking():
    brk = INS.SourceBreaker(True, say=lambda s: None)
    brk.failed("web", P.QuotaError("Serper.dev is out of credits (HTTP 400)"))
    angles = [{"key": "a", "angle": "angle a", "queries": ["q1", "q2", "q3"]}]
    refs, lines = SC.follow_threads(SimpleNamespace(json_task=lambda *a, **k: {}), angles, {**INS.DEFAULTS}, SC.controls({}), set(),
                                    web_search=lambda q, s, n: (_ for _ in ()).throw(AssertionError("asked")), breaker=brk)
    assert refs == [] and any("every source is switched off for the rest of this run" in ln for ln in lines) and any("0 queries issued" in ln for ln in lines)


# --- C07: a fair mix before judging ----------------------------------------------------------------------------------------------------------

def test_gather_hands_on_a_fair_mix_not_the_archive_rows_first():
    def arch(q, n):
        return [{"title": f"archive {q} {i}", "body": "b", "url": f"https://r/{q}/{i}", "createdAt": f"2026-12-{(i % 9) + 1:02d}T00:00:00Z"} for i in range(8)], ""

    def yt(q, n):
        return [{"title": f"yt {q} {i}", "url": f"https://y/{q}/{i}", "published_at": "2026-12-01"} for i in range(2)], ""

    def web(q, site, n):
        return [{"title": f"web {site} {q} {i}", "snippet": "s", "url": f"https://w/{site}/{q}/{i}"} for i in range(2)], ""
    refs, notes = INS.gather({**CFG, "max_judged": 10}, "/nonexistent", [], arch, youtube_search=yt, web_search=web)
    by = {}
    for r in refs:
        by[r["source"]] = by.get(r["source"], 0) + 1
    assert len(refs) == 20 and by == {"archive": 4, "youtube": 4, "web": 4, "tiktok": 4, "instagram": 4}   # it was 20 archive rows and nothing else
    archive = [r for r in refs if r["source"] == "archive"]
    assert [r["signals"]["posted"] for r in archive] == sorted((r["signals"]["posted"] for r in archive), reverse=True)    # newest first inside a source
    assert any(n.startswith("inspiration: handed on after the fair cut: 20 of ") for n in notes)


def test_the_fair_cut_changes_nothing_under_the_limit():
    rows = [{"id": str(i), "source": "archive" if i % 2 else "youtube", "signals": {}} for i in range(6)]
    assert INS.fair_cut(rows, 6) == rows and INS.fair_cut(rows, 10) == rows


# --- C08: top-up passes ask archive queries not yet asked in this run ------------------------------------------------------------------------

def test_a_top_up_pass_never_asks_the_same_archive_query_again():
    asked_calls, asked = [], set()

    def arch(q, n):
        asked_calls.append(q)
        return [], ""
    INS.gather(CFG, "/nonexistent", [], arch, day_number=3, asked=asked)
    assert len(asked_calls) == 15 and asked == set(asked_calls)                                   # the first pass asks every query, as before
    _refs, notes = INS.gather(CFG, "/nonexistent", [], arch, day_number=4, asked=asked)
    assert len(asked_calls) == 15                                                                  # it asked all 15 again
    assert any(n.startswith("inspiration: archive: 15 of 15 queries were already asked in this run") for n in notes)


def test_a_top_up_pass_asks_the_queries_a_cut_first_pass_left_from_a_rotating_start():
    asked = {"a", "b", "c", "d", "e", "x nostalgia montage"}
    calls = []
    INS.gather(CFG, "/nonexistent", [], lambda q, n: calls.append(q) or ([], ""), day_number=2, asked=asked)
    left = [q for q in list(CFG["queries"]) + [f"{o} nostalgia montage" for o in CFG["occasions"]] + [f"{o} POV" for o in CFG["occasions"]] if q not in {"a", "b", "c", "d", "e", "x nostalgia montage"}]
    assert sorted(calls) == sorted(left) and calls[0] == left[2]


# --- C09: the time budget inside the loops ---------------------------------------------------------------------------------------------------

def test_bounded_map_abandons_a_call_still_running_at_the_deadline():
    gate = threading.Event()

    def fn(x):
        if x == "slow":
            gate.wait(5)
        return x.upper()
    t0 = time.monotonic()
    out, late = INS.bounded_map(fn, ["a", "slow", "b"], 3, time.monotonic() + 0.3)
    assert time.monotonic() - t0 < 2 and late == 1 and out[0] == "A" and out[2] == "B" and out[1] is INS._LATE
    gate.set()


class SlowClient:
    """Answers the mechanism judgment slowly (a hung provider) and records when each call started."""

    def __init__(self, delay):
        self.delay, self.calls, self.gate = delay, [], threading.Event()

    def json_task(self, system, user, max_tokens=None):
        self.calls.append(system)
        self.gate.wait(self.delay)
        return {"format": "montage", "hook": "h", "structure": "s", "emotion": "e", "music_feel": "m", "occasions": [], "fit": 0.9, "why": "w"}


def test_a_hung_model_call_is_abandoned_at_the_limit_and_the_run_still_returns_its_record(monkeypatch):
    monkeypatch.setattr(INS, "CALL_GRACE_SECONDS", -59.6)                                          # the hard limit 0.4 s after the start (max_minutes is at least 1)
    client = SlowClient(8)
    refs = [{"id": f"web-{i}", "source": "web", "title": f"t{i}", "text": "x", "url": f"https://w/{i}", "signals": {}} for i in range(2)]
    t0 = time.monotonic()
    record, lines = INS.run({**INS.DEFAULTS, "max_minutes": 1, "parallel_judges": 2}, client, refs, [], "2026-12-21T00:00:00Z", previous={})
    took = time.monotonic() - t0
    client.gate.set()
    assert took < 4                                                                                # it waited 8 s for the hung calls before
    assert any("2 mechanism judging call(s) were still running" in ln and "abandoned" in ln for ln in lines)
    assert lines[0].startswith("inspiration: TIME LIMIT: stopped starting new work") and record["judged_this_run"] == 0


class QuickClient:
    def json_task(self, system, user, max_tokens=None):
        if system == INS.MECH_SYSTEM:
            return {"format": "montage", "hook": "h", "structure": "s", "emotion": "e", "music_feel": "m", "occasions": [], "fit": 0.9, "why": "w"}
        if "items" in system:
            return {"items": [{"n": n, "creative": True, "resonance": 0.8, "originality": 0.7, "trend": None, "why": "w"} for n in range(1, 9)]}
        return {"concept": "B idea", "hook": "POV B", "moments": ["a"], "music_feel": "m", "cta": "c", "claims_needed": []}


def test_a_checkpoint_is_written_after_every_group_of_mechanism_verdicts():
    saved = []
    refs = [{"id": f"web-{i}", "source": "web", "title": f"t{i}", "text": "x", "url": f"https://w/{i}", "signals": {}} for i in range(4)]
    _record, lines = INS.run({**INS.DEFAULTS, "parallel_judges": 2}, QuickClient(), refs, [{"slug": "b", "name": "B", "sells": ""}], "2026-12-21T00:00:00Z", previous={},
                             checkpoint=lambda items, aside, progress=None: saved.append(progress))
    during = [ln for ln in lines if "checkpoint (during mechanism judging)" in ln]
    assert len(during) == 2                                                                        # none before: the first came after max(6, 3 x workers) verdicts
    assert saved[0]["judged_on_mechanism"] == 2


def test_the_progress_lines_are_printed_while_the_run_works():
    said = []

    class Watch(QuickClient):
        def json_task(self, system, user, max_tokens=None):
            self.seen = getattr(self, "seen", None) or len(said)
            return super().json_task(system, user, max_tokens)
    client = Watch()
    refs = [{"id": "web-1", "source": "web", "title": "t", "text": "x", "url": "https://w/1", "signals": {}}]
    _record, lines = INS.run({**INS.DEFAULTS}, client, refs, [{"slug": "b", "name": "B", "sells": ""}], "2026-12-21T00:00:00Z", previous={}, say=said.append)
    assert client.seen >= 2 and said == list(lines)                                                # lines were said before the first model call, and every returned line was said


def test_the_budget_keeps_five_minutes_under_the_step_limit():
    assert INS.budget_minutes({"max_minutes": 22}, {"CONTENTINTEL_STEP_MINUTES": "25"})[0] == 20
    assert INS.budget_minutes({"max_minutes": 22}, {"CONTENTINTEL_STEP_MINUTES": "27"})[0] == 22
    assert INS.budget_minutes({"max_minutes": 22}, {"CONTENTINTEL_STEP_MINUTES": "60"})[0] == 22  # never raised
    assert INS.budget_minutes({"max_minutes": 22}, {})[0] == 22
    for wf, step in ((".github/workflows/collect.yml", "25"), (".github/workflows/inspiration.yml", "27")):
        text = (ROOT / wf).read_text()
        assert f'CONTENTINTEL_STEP_MINUTES: "{step}"' in text and f"timeout-minutes: {step}" in text


def test_the_gathering_starts_no_query_after_its_deadline():
    calls = []
    _refs, notes = INS.gather(CFG, "/nonexistent", [], lambda q, n: calls.append(q) or ([], ""), youtube_search=lambda q, n: calls.append(q) or ([], ""),
                              deadline=100.0, clock=lambda: 101.0)
    assert calls == [] and any(n.startswith("inspiration: finding-stage time limit:") and "15 archive queries not asked" in n and "5 youtube queries not asked" in n for n in notes)


# --- the whole command: C05 wiring, C09 budget, C25 save, L16 prefix ------------------------------------------------------------------------

class RunClient:
    last_route = ""

    def json_task(self, system, user, max_tokens=None):
        if system == SC.ANGLE_SYSTEM:
            return {"angles": []}
        return QuickClient().json_task(system, user, max_tokens)


def _args(tmp_path):
    brands = tmp_path / "brands"
    (brands / "qwv").mkdir(parents=True)
    (brands / "qwv" / "brand.yaml").write_text("slug: qwv\nname: Qwv Labs\nplatform: shopify\ndomain: qwv.com\ncategory_schema: x\n")
    (tmp_path / "fixed.yaml").write_text('queries: ["fixed route query"]\noccasions: []\ninbox: []\n')
    return argparse.Namespace(brands_dir=str(brands), data_dir=str(tmp_path / "data"), inspiration_config=str(tmp_path / "fixed.yaml"), research_config="research.yaml", brand="all")


def test_the_command_says_its_budget_prefixes_notes_once_and_saves_atomically(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("CONTENTINTEL_STEP_MINUTES", "25")
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    from contentintel import store as ST
    replaced = []
    real_write = ST._write_text
    monkeypatch.setattr(ST, "_write_text", lambda path, text: replaced.append(str(path)) or real_write(path, text))      # the atomic writer (temporary file + os.replace)
    rc = IC.run_inspiration(_args(tmp_path), None, "2026-12-21T00:00:00Z", client=RunClient(), archive=lambda q, n: ([{"title": "plain hit", "body": "b", "url": "https://r/1"}], "1 post(s)"))
    out = capsys.readouterr().out
    assert rc == 0
    assert "inspiration: time budget 20 minute(s): the workflow step's limit is 25" in out
    assert "inspiration: inspiration:" not in out and "inspiration: 1 post(s)" in out
    path = tmp_path / "data" / "_shared" / "inspiration.json"
    assert str(path) in replaced and json.loads(path.read_text())["items"]


def test_an_unreadable_record_is_said_and_kept_as_bak_not_silently_taken_as_empty(tmp_path, capsys):
    path = tmp_path / "_shared" / "inspiration.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"items": [{"id": "x"}], "set_aside": [')                                      # cut off by a kill
    assert IC._load_shared_record(path) == {}
    out = capsys.readouterr().out
    assert "::warning title=Inspiration record unreadable::" in out and "inspiration.json.bak" in out
    assert (tmp_path / "_shared" / "inspiration.json.bak").read_text() == '{"items": [{"id": "x"}], "set_aside": ['
    assert IC._load_shared_record(tmp_path / "missing.json") == {} and capsys.readouterr().out == ""


# --- L13: the shared files are written atomically ------------------------------------------------------------------------------------------

def test_the_route_ladder_and_scout_files_are_written_through_an_atomic_replace(tmp_path, monkeypatch):
    from contentintel import store as ST
    replaced = []
    real_replace = ST.os.replace
    monkeypatch.setattr(ST.os, "replace", lambda a, b: replaced.append(Path(b).name) or real_replace(a, b))
    monkeypatch.setattr(RL, "QDIRTY", True, raising=False)
    monkeypatch.setattr(RL, "QMEM", {"actor|{}": {"at": "2099-01-01T00:00:00Z"}})                 # this test's own memory (other tests leave entries in the module's dict)
    RL.persist_query_memory(str(tmp_path))
    monkeypatch.setattr(RL, "CALLS", [{"feature": "f", "actor": "a", "trigger": "t", "allowed": True, "asked": 1, "got": 1, "failed": 0}])
    monkeypatch.setattr(RL, "PROV", {"item1": "a"})
    RL.persist(str(tmp_path), "2026-12-21T00:00:00Z")
    SC.save_state(str(tmp_path), "2026-12-21T00:00:00Z", {}, [{"key": "a", "angle": "angle a"}], {}, SC.controls({}))
    assert {"query_memory.json", "apify_runs.json", "apify_provenance.json", "scout_state.json"} <= set(replaced)
    assert json.loads((tmp_path / "_shared" / "query_memory.json").read_text()) == {"actor|{}": {"at": "2099-01-01T00:00:00Z"}}
