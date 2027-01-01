"""Answers L (1 Jan 2027): what the real runs showed.

Part 1, Tests #1717: 46 deliberate breaks ended TIMEOUT (never verified) in every full sabotage run, because a broken copy that its first test files did not catch had what was left of 30 minutes for
the whole suite, while the clean copy's whole suite alone took 27 to 38 minutes on the same runners. The runner now finds the catching file by the function around the broken text, finds the tests of a
module with a short name (cli.py), gives the whole-suite run a limit measured from the clean copy, and never lets it run past the slice's hard stop. A TIMEOUT is still never counted as caught.

Part 2, Brief #80: the story-bank refresh asked only Serper (at its cap: 12 of 12 searches failed), the hook repair asked its lane for an answer shape the lane turns down (every free answer was rejected)
and then stopped at Claude's empty answer, an empty answer that ran out of room was not asked again with more room, and the job line credited a provider that answered nothing.
Behavioural tests with made-up names and fakes; no network."""
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "sabotage"))
sys.path.insert(0, str(Path(__file__).parent))

import run_sabotage as RS  # noqa: E402

from contentintel import brief as BR  # noqa: E402
from contentintel import formulas as FORMULAS  # noqa: E402
from contentintel import providers as P  # noqa: E402
from contentintel import research as R  # noqa: E402
from contentintel import search_fallback as SF  # noqa: E402
from contentintel.store import Store  # noqa: E402

MONTH = time.strftime("%Y-%m", time.gmtime())


# ---- Part 1: the sabotage runner ---------------------------------------------------------------------------------------------------------------------------------------------------

def _tree(tmp_path, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    RS._TEST_TEXTS.clear()
    return tmp_path


def test_the_function_around_the_broken_text_finds_the_test_file_that_calls_it(tmp_path):
    work = _tree(tmp_path, {"contentintel/widgets.py": "def other():\n    return 1\n\n\ndef verified_gadget(name):\n    if len(name) < 3:\n        return ''\n    return name\n",
                            "tests/test_aaa.py": "def test_a():\n    assert True\n", "tests/test_gadget_rules.py": "from contentintel.widgets import verified_gadget\n\ndef test_g():\n    assert verified_gadget('ab') == ''\n"})
    assert RS.def_tests(work, "contentintel/widgets.py", "if len(name) < 3:") == ["tests/test_gadget_rules.py"]
    assert RS.def_tests(work, "contentintel/widgets.py", "text that is not there") == [] and RS.def_tests(work, "contentintel/missing.py", "x") == []
    assert "tests/test_gadget_rules.py" in RS.first_tests(work, "contentintel/widgets.py", "zz-none", "if len(name) < 3:")
    RS._TEST_TEXTS.clear()


def test_the_function_is_found_from_the_untouched_project_when_the_copy_is_already_broken(tmp_path, monkeypatch):
    original = _tree(tmp_path / "orig", {"contentintel/widgets.py": "def verified_gadget(name):\n    if len(name) < 3:\n        return ''\n    return name\n"})
    broken = _tree(tmp_path / "copy", {"contentintel/widgets.py": "def verified_gadget(name):\n    if False:\n        return ''\n    return name\n",
                                       "tests/test_gadget_rules.py": "from contentintel.widgets import verified_gadget\n\ndef test_g():\n    assert verified_gadget('ab') == ''\n"})
    monkeypatch.setattr(RS, "ROOT", original)
    assert RS.def_tests(broken, "contentintel/widgets.py", "if len(name) < 3:") == ["tests/test_gadget_rules.py"]          # run_tests is handed the BROKEN copy (Tests #1717's real case)
    assert RS.first_tests(broken, "contentintel/widgets.py", "zz-none", "if len(name) < 3:")[0] == "tests/test_gadget_rules.py"          # and it runs first, before the module's other tests
    RS._TEST_TEXTS.clear()


def test_a_workflow_break_starts_at_the_tests_that_name_that_workflow_file(tmp_path):
    work = _tree(tmp_path, {".github/workflows/gather.yml": "steps:\n  - run: echo one\n", "tests/test_other.py": "def test_o():\n    assert 'gather' != 'x'\n",
                            "tests/test_gather_flow.py": "W = '.github/workflows/gather.yml'\nV = 'gather.yml'\ndef test_w():\n    pass\n"})
    assert RS.def_tests(work, ".github/workflows/gather.yml", "echo one") == ["tests/test_gather_flow.py"]
    RS._TEST_TEXTS.clear()


def test_a_module_with_a_short_name_gets_the_test_files_that_import_it(tmp_path):
    work = _tree(tmp_path, {"contentintel/cli.py": "def main():\n    return 0\n", "tests/test_client_things.py": "client = 1\ndef test_c():\n    assert client\n",
                            "tests/test_cmd_a.py": "from contentintel import cli\ndef test_a():\n    assert cli.main() == 0\n    assert cli.main() == 0\n",
                            "tests/test_cmd_b.py": "import contentintel.cli\ndef test_b():\n    pass\n"})
    assert RS.short_module_tests(work, "contentintel/cli.py") == ["tests/test_cmd_a.py", "tests/test_cmd_b.py"]          # the file that only says 'client' is not one of them
    assert RS.related_tests(work, "contentintel/cli.py") == []                                                          # the old rule skipped it: why every cli.py check timed out
    assert RS.short_module_tests(work, "contentintel/widgets.py") == []
    RS._TEST_TEXTS.clear()


def test_the_whole_suite_run_of_a_broken_copy_gets_the_measured_clean_time_and_never_passes_the_hard_stop(monkeypatch):
    monkeypatch.setattr(RS, "CLEAN_SECONDS", 1650.0)
    monkeypatch.setattr(RS, "FULL_FACTOR", 1.75)
    monkeypatch.setattr(RS, "STARTED", time.monotonic())
    monkeypatch.setattr(RS, "DEADLINE_MINUTES", 300.0)
    monkeypatch.delenv("SABOTAGE_HARD_STOP_MINUTES", raising=False)
    assert RS.full_suite_limit(1500) == int(1650 * 1.75) + 300                                                     # 3187 s, not what was left of 1800
    assert RS.full_suite_limit(9000) == 9000                                                                       # never less than before
    monkeypatch.setattr(RS, "STARTED", time.monotonic() - 329 * 60)                                                # one minute before the hard stop (300 + 30)
    assert RS.full_suite_limit(1500) == 60                                                                          # at most the minute that is left (60 s is the floor)
    monkeypatch.setenv("SABOTAGE_HARD_STOP_MINUTES", "0")
    assert RS.full_suite_limit(1500) == 3187
    monkeypatch.setattr(RS, "CLEAN_SECONDS", None)
    assert RS.full_suite_limit(1500) == 1500                                                                       # nothing measured: the old limit


def test_the_rest_of_the_suite_skips_the_first_files_that_already_passed_and_uses_the_longer_limit(monkeypatch, tmp_path):
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw["timeout"]))
        return SimpleNamespace(returncode=0 if len(calls) == 1 else 1, stdout="FAILED tests/test_late.py::t - x\n1 failed", stderr="")
    monkeypatch.setattr(RS.subprocess, "run", fake)
    monkeypatch.setattr(RS, "first_tests", lambda *a: ["tests/test_p.py", "tests/test_q.py"])
    monkeypatch.setattr(RS, "CLEAN_SECONDS", 1650.0)
    monkeypatch.setattr(RS, "STARTED", time.monotonic())
    monkeypatch.setattr(RS, "DEADLINE_MINUTES", 300.0)
    monkeypatch.delenv("SABOTAGE_TESTS", raising=False)
    monkeypatch.delenv("SABOTAGE_HARD_STOP_MINUTES", raising=False)
    code, _tail = RS.run_tests(tmp_path, "contentintel/x.py", timeout=1800, mid="m9")
    assert code == 1 and RS.LAST_OUTPUT["m9"] == "tests/test_late.py"
    assert calls[1][0][-3:] == ["--ignore=tests/test_p.py", "--ignore=tests/test_q.py", "tests"] and calls[1][1] == int(1650 * 1.75) + 300
    calls.clear()
    monkeypatch.setattr(RS, "first_tests", lambda *a: [])
    RS.run_tests(tmp_path, timeout=3600)                                                                           # the clean copy keeps its own limit and its plain whole-suite run
    assert calls[0][0][-1] == "tests" and calls[0][1] == 3600 and not any(a.startswith("--ignore") for a in calls[0][0])


def test_a_whole_suite_run_cut_by_its_limit_is_timeout_never_caught(monkeypatch, tmp_path):
    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(RS, "prepare_copy", lambda dest: Path(dest).mkdir(parents=True))
    monkeypatch.setattr(RS, "apply", lambda *a: None)
    monkeypatch.setattr(RS.subprocess, "run", slow)
    mid, status, detail, _what = RS.one(("m-slow", "contentintel/x.py", "a", "b", "a slow one"))
    assert status == "TIMEOUT" and "NOT verified" in detail


def test_the_runner_measures_the_clean_copy_before_any_broken_copy_runs():
    src = (ROOT / "tests/sabotage/run_sabotage.py").read_text(encoding="utf-8")
    assert "CLEAN_SECONDS = _start_time.monotonic() - _clean_began" in src and "limit = full_suite_limit(limit)" in src
    assert src.index("CLEAN_SECONDS = _start_time.monotonic() - _clean_began") < src.index("queue = mapped_order(todo, CATCH_MAP)")


def test_every_check_that_timed_out_in_tests_1717_now_starts_at_a_test_file_that_can_catch_it(tmp_path):
    """The 46 ids of Tests #1717's TIMEOUT lines: each now has first files (catch map, or found by name on the BROKEN copy, as run_tests sees it) that exist, and none was dropped."""
    ids = json.loads((ROOT / "tests/fixtures/answers_l/t1717_timeouts.json").read_text(encoding="utf-8"))
    assert len(ids) == 46 and len(set(ids)) == 46
    catch = RS.load_catch_map()
    from retargets69 import apply as a69
    from retargets74 import apply as a74
    from retargets106 import apply as a106
    muts, _parked = a69(list(RS.MUTATIONS))
    by = {m[0]: m for m in a106(a74(muts))}
    RS._TEST_TEXTS.clear()
    missing = []
    for mid in ids:
        assert mid in by, mid                                                                                      # no break was dropped
        _m, rel, old, _new, _what = by[mid]
        saved = dict(RS.CATCH_MAP)
        RS.CATCH_MAP.clear()
        RS.CATCH_MAP.update(catch)
        work = tmp_path / mid
        (work / Path(rel).parent).mkdir(parents=True, exist_ok=True)
        (work / "tests").symlink_to(ROOT / "tests")
        (work / rel).write_text((ROOT / rel).read_text(encoding="utf-8").replace(old, _new), encoding="utf-8")          # the copy the runner hands to run_tests is already broken
        try:
            first = RS.first_tests(work, rel, mid, old)
        finally:
            RS.CATCH_MAP.clear()
            RS.CATCH_MAP.update(saved)
        if not first or not all((ROOT / f).is_file() for f in first):
            missing.append(mid)
    RS._TEST_TEXTS.clear()
    assert not missing, missing


# ---- Part 2: Brief #80 -------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def ruleset():
    from contentintel import rules as RU
    return RU.load_ruleset(ROOT / "briefs" / "swoveralls-new-audience" / "rules.yaml")


def _good_hook(lib):
    return next(ex for p, _f, _n, ex in lib.examples() if p == "instagram" and lib.classify(ex, "instagram") and not any(ch.isdigit() for ch in ex) and len(ex.split()) <= 14)


def test_the_hook_repair_answer_shape_is_one_the_revise_lane_accepts(ruleset):
    from contentintel.ai import lanes as L
    from contentintel.ai import registry as REG
    from contentintel.ai import validate as V
    lane = L.load_lanes(ROOT / "ai_lanes.yaml", REG.load_registry(ROOT / "ai_providers.yaml"))["brief_revise_json"]
    assert '"concepts"' in BR.HOOK_REPAIR_SYSTEM and '"hooks"' not in BR.HOOK_REPAIR_SYSTEM
    asked = json.dumps({"concepts": [{"id": "c1.hook", "hook": "Nobody tells you this about lounge wear", "formula": "x"}]})
    assert V.check_output(asked, lane)["concepts"][0]["id"] == "c1.hook"                                          # a free route's answer in the asked shape passes the lane
    with pytest.raises(V.OutputProblem):
        V.check_output(json.dumps({"hooks": [{"id": "c1.hook", "hook": "Nobody tells you this"}]}), lane)          # the old shape: every free answer was turned down (Brief #80)


def test_a_rewrite_in_the_lane_shape_is_kept_and_an_old_shape_answer_is_still_read(monkeypatch, ruleset):
    lib = FORMULAS.load_library(None)
    good = _good_hook(lib)
    for key in ("concepts", "hooks"):
        brief = {"kind": "reel", "concepts": [{"name": "a", "hook": "Soft overalls for soft days", "script": "s"}]}
        monkeypatch.setattr(BR, "counted_json", lambda *a, **k: {key: [{"id": "c1.hook", "hook": good}]})
        notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
        assert changed == 1 and brief["concepts"][0]["hook"] == good, key


def test_an_empty_claude_answer_does_not_end_the_hook_repair_the_next_round_asks_again(monkeypatch, ruleset):
    lib = FORMULAS.load_library(None)
    good = _good_hook(lib)
    brief = {"kind": "reel", "concepts": [{"name": "a", "hook": "Soft overalls for soft days", "script": "s"}]}
    asks = []

    def fake(claude, budget, system, user, max_tokens, **kw):
        asks.append(user)
        if len(asks) == 1:
            raise P.ProviderError("Claude: the answer had no text")
        return {"concepts": [{"id": "c1.hook", "hook": good}]}
    monkeypatch.setattr(BR, "counted_json", fake)
    notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
    assert changed == 1 and brief["concepts"][0]["hook"] == good and len(asks) == 2
    assert "last time: " + BR.EMPTY_REWRITE in asks[1] and "1 rewritten in 2 call(s)" in notes[0]


def test_a_call_that_was_refused_still_stops_the_hook_repair(monkeypatch, ruleset):
    lib = FORMULAS.load_library(None)
    brief = {"kind": "reel", "concepts": [{"name": "a", "hook": "Soft overalls for soft days", "script": "s"}]}
    asks = []

    def refused(*a, **k):
        asks.append(1)
        raise P.ProviderError("the free pool had no usable answer and Claude is not asked: the monthly Claude limit is reached")
    monkeypatch.setattr(BR, "counted_json", refused)
    notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
    assert changed == 0 and len(asks) == 1 and "could not be asked" in notes[0]


class _Http:
    def __init__(self, bodies):
        self.bodies, self.sent = list(bodies), []

    def __call__(self, method, url, *, params=None, json_body=None, headers=None, timeout=30):
        self.sent.append(json_body)
        return 200, self.bodies.pop(0), None


def test_an_empty_claude_answer_that_ran_out_of_room_is_asked_again_with_twice_the_room():
    from contentintel.claude_client import Claude
    http = _Http([{"content": [], "stop_reason": "max_tokens"}, {"content": [{"type": "text", "text": '{"concepts": []}'}], "stop_reason": "end_turn"}])
    c = Claude("k", http=http, sleep=lambda s: None)
    assert c.json_task("s", "u", max_tokens=700) == {"concepts": []}
    assert [b["max_tokens"] for b in http.sent] == [700, 1400]


def test_an_empty_claude_answer_that_was_not_cut_off_stays_an_empty_answer():
    from contentintel.claude_client import Claude, TruncatedError
    http = _Http([{"content": [], "stop_reason": "end_turn"}, {"content": [], "stop_reason": "end_turn"}])
    with pytest.raises(P.ProviderError) as got:
        Claude("k", http=http, sleep=lambda s: None).json_task("s", "u", max_tokens=700)
    assert "the answer had no text" in str(got.value) and not isinstance(got.value, TruncatedError) and [b["max_tokens"] for b in http.sent] == [700, 700]          # asked once more plainly, as before; no bigger room


class _Prov:
    def __init__(self, name, rows=(), error=None):
        self.name, self.rows, self.error, self.asked = name, list(rows), error, 0

    def search(self, query, num=10):
        self.asked += 1
        if self.error is not None:
            raise self.error
        return [SimpleNamespace(url=u, title=t) for u, t in self.rows]


def test_a_capped_search_provider_is_skipped_for_the_run_and_the_next_one_answers():
    capped = _Prov("serper_dev", error=R.CapReached("Serper.dev: no credits left under the cap"))
    second = _Prov("tavily", rows=[("https://example.org/story", "A story")])
    said = []
    search = SF.ordered([("serper_dev", capped), ("tavily", second)], say=said.append)
    for _ in range(12):
        assert search("Brandname award") == [{"url": "https://example.org/story", "title": "A story"}]
    assert capped.asked == 1 and second.asked == 12 and len(said) == 1 and "serper_dev cannot answer in this run (CapReached" in said[0]


def test_a_one_off_failure_is_asked_again_and_every_provider_used_up_raises_the_last_error():
    flaky = _Prov("serper_dev", error=P.ProviderError("HTTP 500"))
    second = _Prov("tavily", rows=[])
    search = SF.ordered([("serper_dev", flaky), ("tavily", second)], say=None)
    assert search("q1") == [] and search("q2") == [] and flaky.asked == 2 and second.asked == 2          # an empty answer ends the query: nothing else is spent on it
    all_spent = SF.ordered([("a", _Prov("a", error=P.QuotaError("out"))), ("b", _Prov("b", error=R.CapReached("cap")))], say=None)
    with pytest.raises(R.CapReached):
        all_spent("q")
    assert SF.ordered([], say=None) is None


class _FakeHttp:
    def __init__(self, body):
        self.body, self.calls = body, []

    def __call__(self, method, url, *, params=None, json_body=None, headers=None, timeout=30):
        self.calls.append(url)
        return 200, self.body, None


def test_the_story_bank_search_follows_research_yaml_order_each_under_its_own_cap(tmp_path, monkeypatch):
    from contentintel import cli
    serper_http = _FakeHttp({"organic": [{"title": "s", "link": "https://example.org/s", "snippet": "", "position": 1}]})
    tavily_http = _FakeHttp({"results": [{"title": "From tavily", "url": "https://example.org/t", "content": ""}]})
    found = {"tavily": P.Tavily("k2", http=tavily_http, sleep=lambda s: None), "serper_dev": P.SerperDev("k1", http=serper_http, sleep=lambda s: None)}
    monkeypatch.setattr(cli, "_search_providers", lambda a, purpose: found)
    monkeypatch.setattr(cli, "_routed", lambda *a, **k: None)
    monkeypatch.delenv("RUSTXNG_URL", raising=False)
    args = SimpleNamespace(data_dir=str(tmp_path / "data"), research_config=str(ROOT / "research.yaml"))
    store = Store(tmp_path / "data")
    chain = cli._registry_search_chain(args, store)
    assert [n for n, _p in chain] == ["serper_dev", "tavily"] and all(isinstance(p, R.CountedSearch) for _n, p in chain)
    store.save_usage({"months": {MONTH: {"serper_dev": 250}}, "lifetime": {"serper_dev": 250}})                       # Serper at its cap, as in Brief #80
    _claude, search, _get = cli._registry_clients(args, store)
    assert search("Brandname award") == [{"url": "https://example.org/t", "title": "From tavily"}]
    assert serper_http.calls == [] and len(tavily_http.calls) == 1                                                   # Serper was not asked (no credit spent over its cap); Tavily answered
    assert store.load_usage()["months"][MONTH]["tavily"] == 1                                                        # and Tavily's own cap was charged
    store.save_usage({"months": {MONTH: {"serper_dev": 250, "tavily": 600}}, "lifetime": {"serper_dev": 250, "tavily": 600}})
    _claude, search, _get = cli._registry_clients(args, store)
    with pytest.raises(R.CapReached):
        search("Brandname award")                                                                                    # every provider at its cap: the refresh still counts and names the failure


def test_the_job_line_credits_the_provider_that_answered_and_says_plainly_when_none_did(tmp_path):
    from contentintel.ai import job_report as JR
    from contentintel.ai import usage as U
    shared = tmp_path / "_shared"
    shared.mkdir()
    led = U.UsageLedger(shared / "ai_usage.json")
    p = lambda pid: SimpleNamespace(id=pid, paid=False, prices={}, models=[])          # noqa: E731
    for _ in range(5):
        led.record(p("provone"), "story_json", "2026-12-31T05:00:00Z", ok=False)
    for ok in (True, True):
        led.record(p("provtwo"), "story_json", "2026-12-31T05:00:00Z", ok=ok)
    for _ in range(3):
        led.record(p("provone"), "dead_json", "2026-12-31T05:00:00Z", ok=False)
    led.save()
    lines = {ln.split(":")[0]: ln for ln in JR.job_lines(shared, "2026-12-31T06:00:00Z")}
    assert "answered by provtwo (2 of 7 call(s))" in lines["AI job story_json"] and "others used: provone 5" in lines["AI job story_json"]
    assert "NO provider answered (3 call(s), none usable; most calls went to provone, 3)" in lines["AI job dead_json"] and "answered by" not in lines["AI job dead_json"].split(";")[0]
