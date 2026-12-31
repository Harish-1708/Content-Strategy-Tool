"""ANSWERS 22 Dec 2026, builder B: items 4 (Serper keys), 7 (Gemini Deep Research OFF by owner), 12 (provider keys), 13/13b (Claude allowance), 15 (FreeLLMAPI latest that works),
19/22 (dead models taken off the approved list and switched within the same provider). Every test runs offline with scripted stand-ins: no key, no network."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import providers as P
from contentintel import research as R
from contentintel.store import Store

from conftest import ROOT
from fake_http import serper_web

NOW = "2026-12-22T07:00:00Z"
MONTH = NOW[:7]
FOUR = {"SERPER_API_KEY": "val-one", "SERPER_API_KEY_2": "val-two", "SERPER_API_KEY_3": "val-three", "SERPER_API_KEY_4": "val-four"}


def _keyed_http(answers):
    """A stand-in Serper.dev that answers per KEY: answers[key value] is (status, body)."""
    calls = []

    def http(method, url, *, params=None, json_body=None, headers=None, timeout=30):
        key = (headers or {}).get("X-API-KEY")
        calls.append(key)
        status, body = answers[key]
        return status, body, None
    http.calls = calls
    return http


OUT = (400, {"message": "Not enough credits"})
OK = (200, serper_web(3))


# ==== ITEM 4: the Serper keys =========================================================================================================

def test_all_four_serper_key_names_are_read_and_the_same_key_twice_counts_once():
    assert P.SERPER_KEY_NAMES == ("SERPER_API_KEY", "SERPER_API_KEY_2", "SERPER_API_KEY_3", "SERPER_API_KEY_4")
    assert [n for n, _ in P.serper_keys(FOUR)] == list(P.SERPER_KEY_NAMES)
    assert [n for n, _ in P.serper_keys({**FOUR, "SERPER_API_KEY_3": "val-one"})] == ["SERPER_API_KEY", "SERPER_API_KEY_2", "SERPER_API_KEY_4"]
    built = P.build_providers(FOUR, http=_keyed_http({}), sleep=lambda s: None)["serper_dev"]
    assert isinstance(built, P.SerperPool) and built.key_count == 4 and built.name == "serper_dev"
    one = P.build_providers({"SERPER_API_KEY": "v"}, sleep=lambda s: None)["serper_dev"]
    assert type(one) is P.SerperDev and one.key_name == "SERPER_API_KEY"                       # one key: the provider is exactly as before


def test_a_key_that_answers_out_of_credits_is_skipped_for_the_run_and_the_next_key_answers_the_same_search(capsys):
    http = _keyed_http({"val-one": OUT, "val-two": OK, "val-three": OK, "val-four": OK})
    pool = P.build_serper(FOUR, http=http, sleep=lambda s: None)
    got = pool.search("hoodie onesie")
    assert len(got) == 3 and http.calls == ["val-one", "val-two"] and pool.skipped == {"SERPER_API_KEY": "out of credits"}
    pool.search("second search")
    assert http.calls[-1] == "val-two" and "val-one" not in http.calls[2:]                      # never asked again in this run
    out = capsys.readouterr().out
    assert "serper: key SERPER_API_KEY out of credits - skipped for the rest of this run; the next key (SERPER_API_KEY_2) answers" in out
    assert not any(v in out for v in FOUR.values())                                             # names only, never a value


def test_only_when_every_key_is_spent_is_the_provider_out_of_credits(capsys):
    http = _keyed_http({k: OUT for k in FOUR.values()})
    pool = P.build_serper(FOUR, http=http, sleep=lambda s: None)
    with pytest.raises(P.QuotaError) as exc:
        pool.search("q")
    assert "every key is spent" in str(exc.value) and "SERPER_API_KEY_4: out of credits" in str(exc.value) and not any(v in str(exc.value) for v in FOUR.values())


def test_the_inspiration_breaker_trips_only_when_every_key_is_spent(monkeypatch, tmp_path):
    from contentintel import inspiration as INS
    from contentintel import intel_cli as IC
    monkeypatch.setattr(P, "default_http", _keyed_http({"val-one": OUT, "val-two": OK, "val-three": OK, "val-four": OK}))
    search = IC._web_mechanism_search(FOUR, Store(tmp_path / "data"), config_path=str(tmp_path / "none.yaml"))
    brk = INS.SourceBreaker(True, say=lambda s: None)
    rows, _said = search("comfort", "", 5)
    brk.answered("web")
    assert len(rows) == 3 and "web" not in brk.opened                                          # key 1 out of credits: key 2 answered, the source stays on
    monkeypatch.setattr(P, "default_http", _keyed_http({k: OUT for k in FOUR.values()}))
    search2 = IC._web_mechanism_search(FOUR, Store(tmp_path / "data2"), config_path=str(tmp_path / "none.yaml"))
    with pytest.raises(P.QuotaError) as exc:
        search2("comfort", "", 5)
    assert brk.failed("web", exc.value) is True and "web" in brk.opened                       # every key spent: now the breaker switches the source off


def _swov_research(tmp_path, swov, pool, used_month, used_life=0, keys=4):
    store = Store(tmp_path / "data")
    usage = {"months": {MONTH: {"serper_dev": used_month}}, "lifetime": {"serper_dev": used_life or used_month}}
    store.save_usage(usage)
    settings = R.load_settings(str(ROOT / "research.yaml"))
    res = R.run_research([swov], store, providers={"serper_dev": pool}, settings=settings, now=NOW, root=str(tmp_path / "no-brands"), max_queries=2)
    return store, res


def test_the_caps_are_per_key_and_summed_so_search_goes_on_past_one_keys_250(tmp_path, swov):
    http = _keyed_http({k: OK for k in FOUR.values()})
    pool = P.build_serper(FOUR, http=http, sleep=lambda s: None)
    store, res = _swov_research(tmp_path, swov, pool, 300)                                     # 300 used this month: over ONE key's 250, under the 4 x 250 = 1000 combined
    rep = res.brands["swoveralls"]
    assert len(rep.searched) == 2 and not rep.skipped and http.calls
    assert R.load_settings(str(ROOT / "research.yaml")).caps["serper_dev"].monthly_cap == 250        # the file's number is PER KEY
    text = R.format_research_report(res)
    assert "serper_dev: 302/1000; lifetime 302/9600 (4 keys combined)" in text and "serper key SERPER_API_KEY_2: this month" in text and "serper keys combined: 4 key(s); this month 302 of 1000" in text


def test_one_key_still_stops_at_its_own_250(tmp_path, swov):
    http = _keyed_http({"val-one": OK})
    single = P.build_serper({"SERPER_API_KEY": "val-one"}, http=http, sleep=lambda s: None)
    _store, res = _swov_research(tmp_path, swov, single, 300)
    assert res.brands["swoveralls"].searched == [] and http.calls == []                        # hard stop at the (one-key) cap, nothing asked


def test_the_hard_stop_is_the_combined_cap(tmp_path, swov):
    http = _keyed_http({k: OK for k in FOUR.values()})
    pool = P.build_serper(FOUR, http=http, sleep=lambda s: None)
    _store, res = _swov_research(tmp_path, swov, pool, 1000)
    assert res.brands["swoveralls"].searched == [] and http.calls == []


def test_a_key_past_its_share_borrows_when_the_others_are_spent_and_every_credit_lands_on_the_key_that_spent_it(tmp_path, swov, capsys):
    two = {"SERPER_API_KEY": "val-one", "SERPER_API_KEY_2": "val-two"}
    http = _keyed_http({"val-one": OK, "val-two": OUT})
    pool = P.build_serper(two, http=http, sleep=lambda s: None)
    store, res = _swov_research(tmp_path, swov, pool, 250, 250)                                # key 1 (all earlier credits) has used its 250 share; key 2 is out of credits; combined 250 of 500
    assert len(res.brands["swoveralls"].searched) == 2                                          # never paused while the combined credit remains
    usage = store.load_usage()
    assert usage["months"][MONTH]["serper_dev"] == 252 and usage["serper_keys"]["SERPER_API_KEY"]["months"][MONTH] == 2 and usage["serper_keys"]["SERPER_API_KEY"]["first"] and "SERPER_API_KEY_2" not in usage["serper_keys"]
    assert P.serper_key_used(usage, MONTH, list(two), "SERPER_API_KEY") == (252.0, 252.0) and P.serper_key_used(usage, MONTH, list(two), "SERPER_API_KEY_2") == (0.0, 0.0)
    out = capsys.readouterr().out
    assert "SERPER_API_KEY lends from its lifetime room (borrowing across keys" in out and "key SERPER_API_KEY_2 out of credits" in out


def test_a_retry_counts_two_on_the_one_count_and_on_the_key_that_spent_it(tmp_path):
    store = Store(tmp_path / "data")
    answers = iter([(200, {"organic": []}), (200, serper_web(2))])                             # the filtered ask finds nothing, the plain ask (the retry) answers: 2 credits
    calls = []

    def http(method, url, *, params=None, json_body=None, headers=None, timeout=30):
        calls.append(headers["X-API-KEY"])
        s, b = next(answers)
        return s, b, None
    pool = P.build_serper({"SERPER_API_KEY": "a", "SERPER_API_KEY_2": "b"}, http=http, sleep=lambda s: None)
    counted = R.CountedSearch(pool, store, "test", config_path=str(ROOT / "research.yaml"), month=MONTH)
    assert len(counted.search("q", country="us")) == 2 and calls == ["a", "a"]
    usage = store.load_usage()
    assert usage["months"][MONTH]["serper_dev"] == 2 and usage["serper_keys"]["SERPER_API_KEY"]["lifetime"] == 2 and usage["serper_keys"]["SERPER_API_KEY"]["first"]


def test_the_counted_search_refuses_only_at_the_combined_cap(tmp_path):
    store = Store(tmp_path / "data")
    store.save_usage({"months": {MONTH: {"serper_dev": 600}}, "lifetime": {"serper_dev": 600}})
    http = _keyed_http({k: OK for k in FOUR.values()})
    counted = R.CountedSearch(P.build_serper(FOUR, http=http, sleep=lambda s: None), store, "probe", config_path=str(ROOT / "research.yaml"), month=MONTH)
    assert len(counted.search("q")) == 3                                                        # 600 of 1000: allowed
    store.save_usage({"months": {MONTH: {"serper_dev": 1000}}, "lifetime": {"serper_dev": 1000}})
    with pytest.raises(R.CapReached) as exc:
        counted.search("q")
    assert "of 1000" in str(exc.value) and "4 keys combined" in str(exc.value)


def test_per_key_lines_name_each_key_its_month_lifetime_and_dates_and_the_end_of_run_print_happens(tmp_path, capsys):
    usage = {"months": {MONTH: {"serper_dev": 40}}, "lifetime": {"serper_dev": 900},
             "serper_keys": {"SERPER_API_KEY_2": {"months": {MONTH: 10}, "lifetime": 10, "first": "2026-12-22", "last": "2026-12-22"}}}
    lines = P.serper_key_lines(usage, MONTH, R.Caps(250, 2400, 0), list(P.SERPER_KEY_NAMES), {"SERPER_API_KEY_3": "out of credits"})
    assert lines[0] == "serper key SERPER_API_KEY: this month (2026-12) 30 of its 250 share, lifetime 890 of 2400; counted before per-key records began"
    assert lines[1].startswith("serper key SERPER_API_KEY_2: this month (2026-12) 10 of its 250 share, lifetime 10 of 2400; first used 2026-12-22, last used 2026-12-22")
    assert "SKIPPED for the rest of this run (out of credits)" in lines[2] and "not used yet" in lines[3] and lines[4].startswith("serper keys combined: 4 key(s); this month 40 of 1000, lifetime 900 of 9600")
    from contentintel import cli
    del P._SERPER_POOLS[:]
    pool = P.build_serper(FOUR, http=_keyed_http({k: OK for k in FOUR.values()}), sleep=lambda s: None)
    pool.search("q")
    printed = P.print_serper_keys(Store(tmp_path / "data"), R.Caps(250, 2400, 0), MONTH)
    assert any(ln.startswith("serper key SERPER_API_KEY:") and "this run 1" in ln for ln in printed) and "serper keys combined" in capsys.readouterr().out
    assert "providers_mod.print_serper_keys(" in Path(cli.__file__).read_text(encoding="utf-8")


def test_every_workflow_job_that_gets_the_first_serper_key_gets_keys_two_to_four():
    found = 0
    for path in sorted(Path(".github/workflows").glob("*.yml")):
        wf = yaml.safe_load(path.read_text(encoding="utf-8"))
        envs = [wf.get("env") or {}]
        for job in (wf.get("jobs") or {}).values():
            envs.append(job.get("env") or {})
            envs += [s.get("env") or {} for s in job.get("steps") or []]
        for env in envs:
            if "SERPER_API_KEY" in env:
                found += 1
                for n in ("SERPER_API_KEY_2", "SERPER_API_KEY_3", "SERPER_API_KEY_4"):
                    assert env.get(n) == "${{ secrets.%s }}" % n, (path.name, n)
    assert found == 12


def test_serpapi_is_a_different_provider_and_its_caps_are_untouched():
    caps = R.load_settings(str(ROOT / "research.yaml")).caps
    assert (caps["serpapi"].monthly_cap, caps["serpapi"].keep_free) == (100, 20) and P.SerpApi.env_var == "SERPAPI_API_KEY"
    assert R._scaled(caps["serpapi"], 1) is caps["serpapi"]


# ==== ITEM 12: provider keys =========================================================================================================

def _pool_jobs():
    for path in sorted(Path(".github/workflows").glob("*.yml")):
        wf = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in (wf.get("jobs") or {}).items():
            if any(s.get("uses") == "./.github/actions/ai-pool" for s in job.get("steps") or []):
                env = {**(wf.get("env") or {}), **(job.get("env") or {})}
                yield path.stem, name, env


def test_mistral_and_siliconflow_keys_reach_every_job_that_starts_the_pool():
    seen = 0
    for wf, job, env in _pool_jobs():
        if "FREEAPI_ENCRYPTION_KEY" not in env:
            assert (wf, job) == ("footage", "footage")                                             # the one pool step with no gateway secrets at all (listed as a no-model job): reported, not changed here
            continue
        seen += 1
        assert env.get("MISTRAL_API_KEY") == "${{ secrets.MISTRAL_API_KEY }}" and env.get("SILICONFLOW_API_KEY") == "${{ secrets.SILICONFLOW_API_KEY }}", (wf, job)
    assert seen == 13


def test_mistral_and_siliconflow_are_switched_on_with_approved_free_models_in_the_shared_pool_so_health_and_retest_rank_them():
    from contentintel.ai import lanes as L
    from contentintel.ai import registry as AR
    reg = AR.load_registry(ROOT / "ai_providers.yaml")
    pool = {(r["provider"], r["model"]) for r in L.load_pool(ROOT / "ai_lanes.yaml", reg)}
    for pid, models in (("mistral", ("mistral-small-latest", "mistral-large-latest")), ("siliconflow", ("Qwen/Qwen3-8B", "THUDM/GLM-4-9B-0414", "deepseek-ai/DeepSeek-R1-0528-Qwen3-8B"))):
        p = reg.provider(pid)
        assert p.enabled and not p.paid and p.credential_env and p.can_receive("public")
        removed = {(r["provider"], r["model"]) for r in json.loads((ROOT / "ai_removed_models.json").read_text(encoding="utf-8"))}          # ANSWERS H12: the Provider health run removes a dead model by itself (it removed siliconflow's DeepSeek-R1-0528-Qwen3-8B on 28 Dec); that removal is the system working, not a broken pool
        live = [m for m in models if (pid, m) not in removed]
        assert live, pid
        for m in live:
            assert reg.eligibility(pid, "public", model=m) == (True, "") and (pid, m) in pool
    lanes = L.load_lanes(ROOT / "ai_lanes.yaml", reg)
    assert any(r["provider"] == "mistral" for lane in lanes.values() for r in lane.chain)         # the Mistral routes already in the lanes now have their key and are no longer "disabled"


def test_cerebras_is_skipped_by_the_owner_paid_never_no_key_and_other_empty_secrets_are_named():
    from contentintel.ai import registry as AR
    from contentintel.ai import sheetrows as SR
    from contentintel.ai import usage as U
    from contentintel.ai import commands as CM
    reg = AR.load_registry(ROOT / "ai_providers.yaml")
    cb = reg.provider("cerebras")
    assert cb.owner_skip["date"] == "2026-12-22" and not cb.enabled and SR.key_missing(cb, {"GROQ_API_KEY": "x"}) is False
    env = {"GROQ_API_KEY": "x"}                                                                    # a run given AI secrets, with most of them empty
    lines = SR.secret_lines(reg, env)
    assert lines[0].startswith("provider secrets: CEREBRAS_API_KEY: skipped by owner (paid) on 2026-12-22") and "not a missing key and not broken" in lines[0]
    empty = lines[-1]
    assert empty.startswith("provider secrets EMPTY in this run") and "MISTRAL_API_KEY (mistral)" in empty and "SILICONFLOW_API_KEY (siliconflow)" in empty and "CEREBRAS" not in empty and "GROQ_API_KEY" not in empty
    full = {n: "x" for p in reg.providers.values() for n in p.credential_env if n != "CEREBRAS_API_KEY"}
    assert SR.secret_lines(reg, full)[-1] == "provider secrets: every enabled provider's key secret is set in this run"
    assert SR.secret_lines(reg, {})[-1] == "provider secrets: not checked: this run was given no AI provider secret"
    rows = SR.rows(reg, U.UsageLedger(Path("/nonexistent/u.json")), {}, NOW, environ=env)
    assert rows["cerebras"]["status"] == "skipped by owner (paid)" and rows["mistral"]["status"] == "no key"
    import copy
    assert "cerebras" not in {pid for pid, p in CM.all_providers_on(copy.deepcopy(reg)).providers.items() if p.enabled}      # never switched on, not even by the connection test
    assert "_sr.secret_lines(router.registry, os.environ)" in Path(CM.__file__).read_text(encoding="utf-8")


def test_an_owner_skipped_provider_cannot_be_enabled_and_needs_a_dated_reason(tmp_path):
    from contentintel.ai import registry as AR
    data = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))
    data["providers"]["cerebras"]["enabled"] = True
    p = tmp_path / "ai_providers.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(AR.RegistryError, match="decided to skip cannot be enabled"):
        AR.load_registry(p)
    data["providers"]["cerebras"]["enabled"] = False
    data["providers"]["cerebras"]["owner_skip"] = {"date": "2026-12-22"}
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(AR.RegistryError, match="owner_skip needs date and reason"):
        AR.load_registry(p)


def test_nothing_asks_for_a_pexels_key():
    from contentintel import mpt as MPT
    text = " ".join(MPT.stock_lines({}, {}) + MPT.stock_lines({}, {"PIXABAY_API_KEY": "x"}))
    assert "pexels" not in (ROOT / "ai_providers.yaml").read_text(encoding="utf-8").lower()
    assert text.count("no PEXELS_API_KEY is needed or asked for") == 2 and MPT.stock_source({}, {"PEXELS_API_KEY": "old"}) == "pixabay"


# ==== ITEM 13 / 13b: the Claude allowance ============================================================================================

def test_the_call_allowance_is_600_and_the_dollar_cap_stays_10():
    from contentintel import ideabank as IB
    from contentintel.ai import registry as AR
    assert IB.load_settings(str(ROOT / "research.yaml")).claude_monthly_calls == 600 and IB.IdeaBankSettings().claude_monthly_calls == 600
    assert AR.load_registry(ROOT / "ai_providers.yaml").monthly_usd == 10.0


def _budget(tmp_path, used_calls=0, spent=0.0, cap=600):
    from contentintel import ideabank as IB
    store = Store(tmp_path / "data")
    store.write_claude_usage({MONTH: used_calls})
    (tmp_path / "data" / "_shared").mkdir(parents=True, exist_ok=True)
    days = {NOW[:10]: {"claude": {"requests": 1, "failures": 0, "tokens_in": 1, "tokens_out": 1, "cost_usd": spent, "latency_ms": 1}}} if spent else {}
    (tmp_path / "data" / "_shared" / "ai_usage.json").write_text(json.dumps({"version": 1, "days": days}), encoding="utf-8")
    b = IB.ClaudeBudget(store, NOW, cap)
    b.REGISTRY_PATH = str(ROOT / "ai_providers.yaml")
    return b


def test_the_dollar_cap_stops_claude_cleanly_even_with_calls_left(tmp_path):
    b = _budget(tmp_path, used_calls=10, spent=10.25)
    assert b.left == 0 and b.take() is False and b.used == 10
    assert b.stop_reason().startswith("the monthly Claude dollar cap ($10.00, ai_providers.yaml budgets.monthly_usd) is reached: $10.25 spent this month")
    lines = b.lines()
    assert lines[0] == "Claude allowance this month (2026-12): calls 10 of 600 used, 590 left (research.yaml ideabank.claude_monthly_calls)"
    assert lines[1].startswith("Claude dollars: $10.25 of $10.00 this month, $0.00 left") and lines[2].startswith("Claude STOPPED: the monthly Claude dollar cap")


def test_the_call_allowance_stops_claude_first_when_it_runs_out_first(tmp_path):
    b = _budget(tmp_path, used_calls=600, spent=0.2)
    assert b.take() is False and b.stop_reason() == "the monthly Claude limit (600 calls) is reached" and b.lines()[0].endswith("calls 600 of 600 used, 0 left (research.yaml ideabank.claude_monthly_calls)")
    ok = _budget(tmp_path / "ok", used_calls=5, spent=0.2)
    assert ok.take() is True and ok.used == 6 and ok.lines()[-1].startswith("Claude allowance: both limits have room")


def test_a_stop_on_the_dollar_cap_is_said_in_the_idea_bank_line(tmp_path):
    from contentintel import ideabank as IB
    b = _budget(tmp_path, used_calls=0, spent=11.0)
    assert IB._stop_tail(b).startswith("Claude dollar cap ($10.00") and IB._stop_why(b).startswith("the monthly Claude dollar cap")


def test_idea_bank_request_and_brief_print_the_allowance_when_the_run_ends(tmp_path, monkeypatch, capsys):
    from contentintel import cli
    b = _budget(tmp_path, used_calls=3, spent=0.25)

    def fake_main(argv):
        cli._RUN["claude_budget"] = b
        return 0
    monkeypatch.setattr(cli, "_main", fake_main)
    assert cli.main(["ideabank", "--all"]) == 0
    out = capsys.readouterr().out
    assert "Claude allowance this month (2026-12): calls 3 of 600 used, 597 left" in out and "Claude dollars: $0.25 of $10.00 this month, $9.75 left" in out
    src = Path(cli.__file__).read_text(encoding="utf-8")
    assert src.count('_RUN["claude_budget"] = ') == 3                                            # Idea Bank, Request, Brief


# ==== ITEM 15: FreeLLMAPI, the latest build that works =================================================================================

GOOD = "a" * 40
PIN = json.loads((ROOT / "ai" / "gateway.lock.json").read_text(encoding="utf-8"))["gateway"]["commit"]


def test_the_fallback_is_the_last_known_good_build_else_the_pin(tmp_path):
    from contentintel.ai import gateway as GW
    lock = GW.load_lock(ROOT / "ai" / "gateway.lock.json")
    assert GW.fallback_ref(tmp_path, lock)[0] == PIN
    assert GW.record_last_good(tmp_path, "v9.9.9", GOOD, NOW) is True and GW.record_last_good(tmp_path, "v9.9.9", GOOD, "2027-01-01T00:00:00Z") is False   # written only when the build changes
    commit, why = GW.fallback_ref(tmp_path, lock)
    assert commit == GOOD and "v9.9.9" in why and "since 2026-12-22" in why
    assert GW.record_last_good(tmp_path, "x", "not-a-commit", NOW) is False
    (tmp_path / GW.LAST_GOOD_FILE).write_text('{"commit": "abc"}', encoding="utf-8")
    assert GW.fallback_ref(tmp_path, lock)[0] == PIN                                             # an unusable record is never used


class _Side:
    def __init__(self, ok=True):
        self.ok, self.stopped, self.base_url = ok, False, "http://127.0.0.1:1"

    def start(self, env, port, log_path):
        assert env["FREEAPI_CONFIG_JSON"] and "ENCRYPTION_KEY" in env
        return self

    def wait_ready(self, timeout=40):
        if not self.ok:
            from contentintel.ai.gateway import GatewayError
            raise GatewayError("the gateway exited while starting: boom")

    def bootstrap(self, password):
        return "freellmapi-unifiedkey123"

    models_status = 200

    def http(self, method, url, headers, body, timeout):
        assert headers["Authorization"] == "Bearer freellmapi-unifiedkey123" and url.endswith("/v1/models")
        return self.models_status, {"data": [{"id": "m1"}, {"id": "m2"}]}, {}

    def stop(self):
        self.stopped = True


def _built(tmp_path):
    d = tmp_path / "gateway-src"
    (d / "server" / "dist").mkdir(parents=True)
    (d / "server" / "dist" / "index.js").write_text("//", encoding="utf-8")
    return d


ENV = {"FREEAPI_ENCRYPTION_KEY": "ab" * 32, "FREEAPI_ADMIN_PASSWORD": "password123"}


def test_the_probe_starts_the_built_gateway_the_way_a_run_does_and_always_stops_it(tmp_path):
    from contentintel.ai import gateway as GW
    from contentintel.ai import registry as AR
    reg, lock = AR.load_registry(ROOT / "ai_providers.yaml"), GW.load_lock(ROOT / "ai" / "gateway.lock.json")
    d = _built(tmp_path)
    side = _Side()
    ok, detail = GW.probe_build(d, lock, ENV, reg, tmp_path / "w", sidecar=side, baseline={})
    assert ok and detail == "started, logged in, gave its key and listed 2 model(s)" and side.stopped
    bad = _Side(ok=False)
    ok, detail = GW.probe_build(d, lock, ENV, reg, tmp_path / "w", sidecar=bad, baseline={})
    assert not ok and "exited while starting" in detail and bad.stopped
    assert GW.probe_build(tmp_path / "nothing", lock, ENV, reg, tmp_path / "w", sidecar=_Side(), baseline={})[0] is False
    refused = _Side()
    refused.models_status = 401
    ok, detail = GW.probe_build(d, lock, ENV, reg, tmp_path / "w", sidecar=refused, baseline={})
    assert not ok and detail == "its model list did not answer through its own key (HTTP 401)" and refused.stopped          # a build whose API our client uses does not answer is not a working build


def _gateway_args(tmp_path, step="probe", source="latest"):
    return SimpleNamespace(gateway_step=step, gateway_source=source, gateway_dir=str(_built(tmp_path)), workdir=str(tmp_path / "w"), providers_config=str(ROOT / "ai_providers.yaml"))


def test_the_build_step_prints_the_version_used_records_it_when_it_passes_and_fails_over_when_it_does_not(tmp_path, monkeypatch, capsys):
    from contentintel.ai import commands as CM
    from contentintel.ai import gateway as GW
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    store = Store(tmp_path / "data")
    monkeypatch.setattr(GW, "built_version", lambda d, lock=None, runner=None: {"tag": "v0.17.0", "commit": GOOD, "pinned": False})
    monkeypatch.setattr(GW, "probe_build", lambda *a, **k: (True, "started, logged in, gave its key and listed 9 model(s)"))
    args = _gateway_args(tmp_path)
    assert CM.run_ai(SimpleNamespace(action="gateway", **vars(args)), store, None, NOW) == 0
    out = capsys.readouterr().out
    assert "FreeLLMAPI version used in this run: v0.17.0 (commit aaaaaaaaaa, the newest release); probe PASSED" in out and "recorded as the last known good build" in out
    assert GW.read_last_good(tmp_path / "data" / "_shared")["commit"] == GOOD and GW.read_mark(args.gateway_dir)["probe"] == "passed"
    monkeypatch.setattr(GW, "built_version", lambda d, lock=None, runner=None: {"tag": "v0.18.0", "commit": "b" * 40, "pinned": False})
    monkeypatch.setattr(GW, "probe_build", lambda *a, **k: (False, "the gateway exited while starting: broken"))
    assert CM.run_ai(SimpleNamespace(action="gateway", **vars(_gateway_args(tmp_path / "2"))), store, None, NOW) == 1
    out = capsys.readouterr().out
    assert "probe FAILED (the gateway exited while starting: broken); the last known good build is built instead" in out
    assert GW.read_last_good(tmp_path / "data" / "_shared")["commit"] == GOOD                    # a failed build is never recorded as good
    assert CM.run_ai(SimpleNamespace(action="gateway", **vars(_gateway_args(tmp_path / "3", step="fallback-ref"))), store, None, NOW) == 0
    assert f"GATEWAY_REF={GOOD}" in capsys.readouterr().out


def test_the_ai_pool_action_tries_the_latest_build_then_the_last_known_good_one():
    text = Path(".github/actions/ai-pool/action.yml").read_text(encoding="utf-8")
    assert "python -m contentintel observatory connections --all --what install --key freellmapi && python -m contentintel ai gateway --gateway-step probe --gateway-source latest" in text
    assert "ai gateway --gateway-step fallback-ref | sed -n 's/^GATEWAY_REF=//p'" in text and "--gateway-source fallback" in text and "ai/gateway.lock.json" in text
    steps = yaml.safe_load(text)["runs"]["steps"]
    assert len(steps) == 6 and all(s.get("continue-on-error") is True for s in steps[:-1])


def test_the_daily_list_update_is_kept_and_still_guards_paid_models_and_the_last_working_model():
    from contentintel.ai import provider_health as PH
    src = Path(PH.__file__).read_text(encoding="utf-8")
    assert PH.load_config(str(ROOT / "ai_health.yaml"))["auto_update"] is True and "a PAID model is never added" in src and "the LAST working model of a job is never removed" in src
    wf = Path(".github/workflows/provider-health.yml").read_text(encoding="utf-8")
    assert 'cron: "30 5 * * *"' in wf and "add_each data/_shared/provider_health.json data/_shared/ai_rankings.json" in wf


# ==== ITEMS 19 / 22: dead models off the approved list, switched within the provider ==================================================

THREE = (("nvidia", "google/gemma-4-31b-it"), ("anyapi", "dots-studio/dots-3-note-preview:free"), ("xkiro", "xkiro/mistralai/mistral-large-2512"))


def test_the_three_flagged_models_are_off_the_approved_list_and_provider_health_stops_flagging_them():
    from contentintel.ai import lane_clean as LC
    from contentintel.ai import registry as AR
    reg = AR.load_registry(ROOT / "ai_providers.yaml")
    for pid, mid in THREE:
        assert reg.model_ok(pid, mid) is False and reg.provider(pid).model(mid) is not None          # off the list, still recorded
    removed = json.loads((ROOT / "ai_removed_models.json").read_text(encoding="utf-8"))
    assert LC.still_approved(reg, removed) == [] and LC.flagged_lines([]) == []
    lanes = (ROOT / "ai_lanes.yaml").read_text(encoding="utf-8")
    assert not any(f"provider: {pid}, model: \"{mid}\"" in lanes or f"provider: {pid}, model: {mid}}}" in lanes for pid, mid in THREE)


def test_the_claude_led_lanes_are_unchanged():
    from contentintel.ai import lanes as L
    from contentintel.ai import registry as AR
    lanes = L.load_lanes(ROOT / "ai_lanes.yaml", AR.load_registry(ROOT / "ai_providers.yaml"))
    for name in ("strategic_reasoning", "brief_generation", "validation_qa"):
        assert lanes[name].claude_leads is True and lanes[name].use_pool is False and lanes[name].chain[0]["provider"] == "claude"


LANES = """lanes:
  alpha:
    chain:
      - {provider: p1, model: m1}
      - {provider: p2, model: "dead/x:free"}
      - {provider: p3, model: m3}
  beta:
    chain:
      - {provider: p2, model: "dead/x:free"}
      - {provider: p2, model: m-mid}
pool:
  - {provider: p1, model: m1}
  - {provider: p2, model: "dead/x:free"}
"""


def _reg(models):
    from contentintel.ai.registry import Model, Provider, Registry
    def prov(pid, ms):
        return Provider(id=pid, label=pid, enabled=True, experimental=False, paid=False, ceiling="public", override={}, approved_classes=("public",), credential_env=(), gateway_platform=pid,
                        terms={"status": "verified"}, limits={}, price_per_million={}, models=tuple(Model(id=m, approved=True, capabilities=("text",), price={}) for m in ms))
    return Registry(providers={"p1": prov("p1", ["m1"]), "p2": prov("p2", models), "p3": prov("p3", ["m3"])}, daily_usd=0.5, monthly_usd=10.0)


DEAD = {"ok": False, "class": "dead", "error": "Not Found"}
RANKS = {"jobs": {"alpha": {"ranking": [{"provider": "p2", "model": "m-first", "mean_score": 0.41, "passes": 1}, {"provider": "p2", "model": "m-best", "mean_score": 0.88, "passes": 1}]},
                  "other": {"ranking": [{"provider": "p2", "model": "m-mid", "mean_score": 0.7, "passes": 1}, {"provider": "p2", "model": "m-best", "mean_score": 0.6, "passes": 1}]}}}


def _world(tmp_path, ranks=RANKS):
    lanes, dead, removed = tmp_path / "ai_lanes.yaml", tmp_path / "data" / "ai_model_dead.json", tmp_path / "ai_removed_models.json"
    lanes.write_text(LANES, encoding="utf-8")
    dead.parent.mkdir(parents=True)
    (dead.parent / "ai_rankings.json").write_text(json.dumps(ranks), encoding="utf-8")
    return dict(lanes_path=lanes, dead_path=dead, removed_path=removed)


def test_a_dead_model_is_taken_off_the_approved_list_and_each_place_gets_the_strongest_measured_model_of_the_same_provider(tmp_path):
    from contentintel.ai import lane_clean as LC
    kw = _world(tmp_path)
    router = SimpleNamespace(registry=_reg(["dead/x:free", "m-first", "m-best", "m-mid", "m-unmeasured"]))
    probes = {("p2", "dead/x:free"): DEAD}
    LC.clean(probes, router, {}, "2026-12-21T05:00:00Z", **kw)
    r = LC.clean(probes, router, {}, NOW, **kw)
    text = kw["lanes_path"].read_text(encoding="utf-8")
    alpha = text.split("beta:")[0]
    assert "dead/x:free" not in text and "{provider: p2, model: m-best}" in alpha and "m-first" not in alpha          # the strongest MEASURED one for this job (0.88), never the first listed (0.41)
    assert "      - {provider: p1, model: m1}\n      - {provider: p2, model: m-best}\n      - {provider: p3, model: m3}" in alpha                       # in the same place
    beta = text.split("beta:")[1].split("pool:")[0]
    assert "m-best" in beta and "m-mid" in beta                                                  # beta already had m-mid, so the strongest measured model NOT already there replaces the dead one (m-best: 0.88)
    entry = json.loads(kw["removed_path"].read_text(encoding="utf-8"))[0]
    assert entry["unapproved"] is True and {s["label"]: s["to"] for s in entry["switched"]} == {"alpha": "m-best", "beta": "m-best", "pool": "m-best"}
    assert any(ln.startswith("  AUTO-REMOVED from the approved list: p2/dead/x:free (reason: Not Found)") for ln in r["lines"])
    assert any(ln.startswith("  switched alpha: p2/dead/x:free -> p2/m-best (same provider, measured for alpha: score 0.880") for ln in r["lines"])
    assert any(ln.startswith("::notice title=Model auto-removed::p2/dead/x:free") for ln in r["lines"]) and "switched within provider" in LC.message_part(r)
    assert "m-unmeasured" not in text                                                            # never chosen blind
    assert LC.still_approved(router.registry, json.loads(kw["removed_path"].read_text(encoding="utf-8"))) == []          # taken off the list by the run itself: nothing left for the owner to flag


def test_the_registry_reads_the_removal_routes_nothing_to_it_and_lets_it_come_back(tmp_path):
    from contentintel.ai import lane_clean as LC
    from contentintel.ai import registry as AR
    data = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))
    p = tmp_path / "ai_providers.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    (tmp_path / "ai_removed_models.json").write_text(json.dumps([{"provider": "groq", "model": "openai/gpt-oss-20b", "date": "2026-12-22", "reason": "Not Found", "unapproved": True, "places": []}]), encoding="utf-8")
    reg = AR.load_registry(p)
    assert reg.model_ok("groq", "openai/gpt-oss-20b") is True                                   # still listed: the lane file loads and the gateway keeps it on, so its probe can bring it back
    ok, why = reg.eligibility("groq", "public", model="openai/gpt-oss-20b")
    assert not ok and "taken off the approved list by the daily health run" in why
    assert reg.eligibility("groq", "public", model="openai/gpt-oss-120b") == (True, "")
    assert LC.still_approved(reg, json.loads((tmp_path / "ai_removed_models.json").read_text(encoding="utf-8"))) == []
    lifted = LC._probe_registry(reg)
    assert lifted.eligibility("groq", "public", model="openai/gpt-oss-20b") == (True, "") and reg.auto_removed("groq", "openai/gpt-oss-20b")      # lifted for the removed-list probe only


def test_a_removed_model_that_answers_again_is_put_back_and_the_removal_is_lifted(tmp_path):
    from contentintel.ai import lane_clean as LC
    kw = _world(tmp_path, ranks={"jobs": {}})
    router = SimpleNamespace(registry=_reg(["dead/x:free"]))
    probes = {("p2", "dead/x:free"): DEAD}
    LC.clean(probes, router, {}, "2026-12-21T05:00:00Z", **kw)
    r = LC.clean(probes, router, {}, NOW, **kw)
    assert any("no switch in alpha: no other approved, measured working model of p2" in ln for ln in r["lines"])
    back = LC.clean({}, router, {}, "2026-12-23T05:00:00Z", probe=lambda router, entries, cfg, now: {"p2/dead/x:free": {"ok": True}}, **kw)
    assert back["restored"] == ["p2/dead/x:free"] and json.loads(kw["removed_path"].read_text(encoding="utf-8")) == [] and kw["lanes_path"].read_text(encoding="utf-8") == LANES


def test_the_owner_switches_turn_the_new_rule_off_and_the_old_flag_comes_back(tmp_path):
    from contentintel.ai import lane_clean as LC
    from contentintel.ai import provider_health as PH
    cfg = PH.load_config(str(ROOT / "ai_health.yaml"))
    assert cfg["auto_unapprove_dead"] is True and cfg["switch_within_provider"] is True           # ON by default
    kw = _world(tmp_path)
    router = SimpleNamespace(registry=_reg(["dead/x:free", "m-best"]))
    probes = {("p2", "dead/x:free"): DEAD}
    off = {"auto_unapprove_dead": False, "switch_within_provider": False}
    LC.clean(probes, router, off, "2026-12-21T05:00:00Z", **kw)
    r = LC.clean(probes, router, off, NOW, **kw)
    entry = json.loads(kw["removed_path"].read_text(encoding="utf-8"))[0]
    assert entry["unapproved"] is False and entry["switched"] == [] and "m-best" not in kw["lanes_path"].read_text(encoding="utf-8")
    assert [e["model"] for e in r["still_approved"]] == ["dead/x:free"]                          # off: removed from the chains and FLAGGED, as before


def test_mistral_routes_now_route():
    from contentintel.ai import registry as AR
    reg = AR.load_registry(ROOT / "ai_providers.yaml", removed_path=ROOT / "tests" / "fixtures" / "answers_k" / "no_health_removals.json")          # ANSWERS K: the configuration itself, not today's health removals (30 Dec: mistral-large-latest)
    assert reg.eligibility("mistral", "internal", model="mistral-small-latest") == (True, "") and reg.eligibility("mistral", "public", model="mistral-large-latest") == (True, "")


# ==== ITEM 7: Gemini Deep Research stays built, OFF by owner decision ==================================================================

def test_gemini_deep_research_reads_off_by_owner_decision_not_unverified_or_broken(tmp_path):
    from contentintel import acceptance as A
    from contentintel import collectors as C
    from contentintel import health as H
    from contentintel import sources as S
    ledger = H.HealthLedger.load(Store(tmp_path / "data"), S.load_sources(ROOT / "sources.yaml"))
    rows = {r["route_key"]: r for r in ledger.rows(NOW)}
    dr = rows["deep_research|browser"]
    assert dr["status"] == "OFF by owner decision" and dr["limits"].startswith("OFF by owner decision: parked by Harish's decision")
    assert rows["meta_ads|browser"]["status"] != "OFF by owner decision"
    assert "OFF by owner decision" in H.format_report(list(rows.values()))
    assert "deep_research" in A.PARKED and callable(C.collect_deep_research) and "deep_research" in C.SOURCES            # still built, never removed
    for wf in ("collect.yml", "request.yml"):
        inputs = yaml.safe_load(Path(".github/workflows", wf).read_text(encoding="utf-8"))[True]["workflow_dispatch"]["inputs"]
        assert inputs["use_deep_research"]["default"] is False                                        # the owner's OFF


def test_every_change_is_marked_for_review():
    for f in ("contentintel/providers.py", "contentintel/research.py", "contentintel/ai/lane_clean.py", "contentintel/ai/registry.py", "contentintel/ai/gateway.py", "contentintel/ai/sheetrows.py", "contentintel/health.py", "contentintel/ideabank.py"):
        assert re.search(r"# ANSWERS-\d+", (ROOT / f).read_text(encoding="utf-8")) or "ANSWERS-" in (ROOT / f).read_text(encoding="utf-8"), f
