"""AUDIT-FIX B1 (AI layer): the Claude fallback meets the dollar caps and is recorded (C03), pictures go to the pool's vision models first (C22), the retest's lists survive the health run (C14),
a quota message is never read as "answer too long" (C21), the duplicate-judge probe tells judges apart (C12), the second opinion is per thread and never Claude twice (C23), the ranking probes name
no client brand (L07) and the cost estimate counts the system prompt (L09). No network: every provider, ledger and router here is local or scripted."""
import json
import threading
from pathlib import Path

import pytest
import yaml

from contentintel import contract as K
from contentintel import dup_judge as DJ
from contentintel import services as SV
from contentintel.ai import clients as C
from contentintel.ai import ranking as RK
from contentintel.ai import router as RT
from contentintel.ai import usage as U
from contentintel.claude_client import Claude
from contentintel.providers import ProviderError

from ai_helpers import NOW, PROVIDERS, LANES, edited, stack

ROOT = Path(__file__).resolve().parent.parent


# ---- helpers ----------------------------------------------------------------------------------------------------------------------------------------

class ScriptedClaude(Claude):
    """The real Claude client with its one HTTP call replaced: every answer carries Anthropic's usage field."""

    def __init__(self, text='{"ok": true}', tokens_in=1000, tokens_out=500, model="claude-sonnet-5-5"):
        super().__init__("test-key", model=model)
        self.text, self.tin, self.tout, self.posts = text, tokens_in, tokens_out, []

    def _call(self, method, url, **kw):
        self.posts.append(kw.get("json_body"))
        return {"content": [{"type": "text", "text": self.text}], "usage": {"input_tokens": self.tin, "output_tokens": self.tout}, "stop_reason": "end_turn"}


class NotClaude:
    """An inner client that is not Claude at all (as the seed judge's _NoClaude): it must never be gated or recorded as a Claude call."""
    model = "none"

    def json_task(self, system, user, max_tokens=None):
        return {"from": "not-claude"}


VISION = edited(PROVIDERS, lambda d: (d["providers"]["beta"]["models"][0].update(capabilities=["text", "vision"]), d["providers"]["alpha"]["models"][0].update(capabilities=["text"])))
LANES_V = edited(LANES, lambda d: d["lanes"].update({
    "general_json": {"max_data_class": "internal", "chain": [{"provider": "alpha", "model": "a-1"}], "output": {"format": "json", "schema": {"type": "object"}}, "max_tokens": 100},
    "general_text": {"max_data_class": "internal", "chain": [{"provider": "alpha", "model": "a-1"}], "output": {"format": "text", "min_chars": 1}, "max_tokens": 100},
    SV.VISION_LANE: {"max_data_class": "internal", "needs": ["vision"], "chain": [{"provider": "alpha", "model": "a-1"}, {"provider": "beta", "model": "b-1"}], "output": {"format": "json", "schema": {"type": "object"}}, "max_tokens": 100}}))


def failing(message="down", code=K.UPSTREAM_BROKEN):
    return C.MockClient([K.Failure(code, message)])


def routed(tmp_path, clients, inner, **kw):
    router, registry, usage, _review, _health = stack(tmp_path, clients, VISION, LANES_V)
    return SV.RoutedClaude(inner, "idea_bank", lambda: (router,), lambda: NOW, **kw), router, usage


# ---- C03: the Claude fallback meets the dollar caps and is recorded --------------------------------------------------------------------------------

def test_c03_a_claude_fallback_call_is_recorded_in_the_ledger_with_claudes_own_tokens_and_price(tmp_path):
    inner = ScriptedClaude()
    rc, _router, usage = routed(tmp_path, {"alpha": failing()}, inner)
    assert rc.json_task("s", "u") == {"ok": True} and rc.calls == ["claude"] and rc.last_route == "claude/claude-sonnet-5-5"
    day = usage.day("claude", NOW)
    assert day["requests"] == 1 and day["tokens_in"] == 1000 and day["tokens_out"] == 500
    assert day["cost_usd"] == pytest.approx(1000 * 2.0 / 1e6 + 500 * 10.0 / 1e6)                     # sonnet's price: $0.007, never $0
    assert usage.data["days"][NOW[:10]]["claude"]["by_lane"]["general_json"]["requests"] == 1
    assert U.reconcile(usage, _router.registry, NOW)["ok"]                                            # the 5% reconcile gate agrees with what was recorded


def test_c03_the_daily_dollar_cap_refuses_the_claude_fallback_cleanly_and_claude_is_never_asked(tmp_path):
    inner = ScriptedClaude()
    rc, router, usage = routed(tmp_path, {"alpha": failing()}, inner)
    usage.record(router.registry.provider("claude"), "earlier", NOW, ok=True, tokens_in=0, tokens_out=4900, model="claude-sonnet-5-5")   # $0.049 of the $0.05 daily test cap
    with pytest.raises(ProviderError) as seen:
        rc.json_task("s", "u", max_tokens=2000)
    assert "daily spending limit would be exceeded" in str(seen.value) and inner.posts == []         # refused BEFORE the call: nothing sent, nothing spent
    assert rc.last_route == "" and any("dollar caps" in n for n in rc.notes)                          # not a Claude call: the caller gives the call count back
    assert usage.day("claude", NOW)["requests"] == 1                                                  # only the earlier call
    with pytest.raises(ProviderError):
        rc.complete("s", "u", max_tokens=2000)                                                        # complete() meets the same cap
    assert inner.posts == []


def test_c03_complete_honours_the_months_claude_allowance(tmp_path):
    inner = ScriptedClaude(text="a plain answer")
    rc, _router, usage = routed(tmp_path, {"alpha": failing()}, inner)
    rc.allow_claude = False
    with pytest.raises(ProviderError) as seen:
        rc.complete("s", "u")
    assert "monthly Claude limit" in str(seen.value) and inner.posts == []
    rc.allow_claude = True
    assert rc.complete("s", "u") == "a plain answer" and usage.day("claude", NOW)["requests"] == 1 and usage.day("claude", NOW)["tokens_out"] == 500


def test_c03_without_a_gateway_the_ledger_factory_is_used_and_saved(tmp_path):
    router, registry, usage, _r, _h = stack(tmp_path, {}, VISION, LANES_V)
    path = tmp_path / "shared" / "ai_usage.json"
    inner = ScriptedClaude()
    rc = SV.RoutedClaude(inner, "brief", lambda: None, lambda: NOW, ledger_factory=lambda: (U.UsageLedger(path), registry))
    assert rc.json_task("s", "u") == {"ok": True}
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["days"][NOW[:10]]["claude"]["requests"] == 1 and saved["days"][NOW[:10]]["claude"]["tokens_in"] == 1000
    assert SV.ai_client.__kwdefaults__["ledger_factory"] is None                                      # the shared constructor takes it (cli._routed passes one)
    assert "ledger_factory=ledger)" in (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")


def test_c03_an_inner_client_that_is_not_claude_is_never_gated_or_recorded(tmp_path):
    rc, router, usage = routed(tmp_path, {"alpha": failing()}, NotClaude())
    usage.record(router.registry.provider("claude"), "earlier", NOW, ok=True, tokens_out=4999, model="claude-sonnet-5-5")
    assert rc.json_task("s", "u") == {"from": "not-claude"} and usage.day("claude", NOW)["requests"] == 1


def test_c03_the_cap_values_are_unchanged():
    data = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))
    assert data["budgets"] == {"daily_usd": 0.5, "monthly_usd": 10.0}


# ---- C22: pictures go to the pool's vision models first --------------------------------------------------------------------------------------------

def test_c22_the_router_sends_pictures_only_to_a_vision_model_as_one_user_message(tmp_path):
    alpha, beta = C.MockClient(['{"items": []}']), C.MockClient([C.Completion(text='{"items": [{"id": "p1", "visual_hook": "a red square"}]}', tokens_in=10, tokens_out=10, latency_ms=1, model="b-1")])
    router, *_ = stack(tmp_path, {"alpha": alpha, "beta": beta}, VISION, LANES_V)
    res = router.run(SV.VISION_LANE, data_class="public", instructions="look", now=NOW, images=[("image/png", b"PNGDATA")])
    assert res["status"] == "ok" and res["route"]["provider"] == "beta" and alpha.calls == []
    prompt = beta.calls[0]["prompt"]
    assert isinstance(prompt, list) and prompt[0] == {"type": "text", "text": "look"} and prompt[1]["image_url"]["url"] == "data:image/png;base64,UE5HREFUQQ=="
    beta.script[:] = [K.Failure(K.UPSTREAM_BROKEN, "down")]
    again = router.run(SV.VISION_LANE, data_class="public", instructions="look", now=NOW, images=[("image/png", b"PNGDATA")])
    assert again["status"] == "deferred" and alpha.calls == [] and any(s["provider"] == "alpha" and "cannot do what the" in s["reason"] for s in again["skipped"])     # a text-only model is never sent pictures


def test_c22_the_routed_client_asks_the_vision_lane_first_and_claude_only_last(tmp_path):
    good = C.MockClient([C.Completion(text='{"items": [{"id": "p1", "visual_hook": "x"}]}', tokens_in=1, tokens_out=1, latency_ms=1, model="b-1")])
    inner = ScriptedClaude()
    rc, _router, usage = routed(tmp_path, {"alpha": failing(), "beta": good}, inner)
    out = rc.json_task_with_images("sys", "pics", [("image/png", b"x")], max_tokens=1800)
    assert out == {"items": [{"id": "p1", "visual_hook": "x"}]} and rc.calls == ["gateway"] and inner.posts == [] and rc.last_route == "beta/b-1"
    (tmp_path / "b").mkdir()
    rc2, _r2, usage2 = routed(tmp_path / "b", {"alpha": failing(), "beta": failing()}, ScriptedClaude())
    assert rc2.json_task_with_images("sys", "pics", [("image/png", b"x")]) == {"ok": True} and rc2.calls == ["claude"]
    assert usage2.data["days"][NOW[:10]]["claude"]["by_lane"][SV.VISION_LANE]["requests"] == 1        # Claude last, and counted
    rc2.allow_claude = False
    with pytest.raises(ProviderError):
        rc2.json_task_with_images("sys", "pics", [("image/png", b"x")])


def test_c22_the_lane_is_shipped_with_vision_models_only_and_is_ranked_with_a_picture_probe():
    from contentintel.ai import lanes as L, registry as R
    reg = R.load_registry(ROOT / "ai_providers.yaml")
    lane = L.load_lanes(ROOT / "ai_lanes.yaml", reg)[SV.VISION_LANE]
    assert lane.needs == ("vision",) and lane.chain and all("vision" in reg.provider(r["provider"]).model(r["model"]).capabilities for r in lane.chain)
    assert not lane.claude_fallback and SV.VISION_LANE in RK.JOBS
    system, user, score = RK.probes()[SV.VISION_LANE][0]
    mt, png = user["images"][0]
    assert mt == "image/png" and png.startswith(b"\x89PNG\r\n\x1a\n") and b"IHDR" in png and b"IEND" in png
    assert score({"items": [{"id": "p1", "visual_hook": "A plain red square"}]}) == 1.0 and score({"items": [{"id": "p1", "visual_hook": "a blue circle"}]}) == 0.5 and score({}) == 0.0


def test_c22_the_retest_sends_the_probe_picture_through_run_route(tmp_path):
    seen = []

    class R:
        def _routes(self, lane):
            return [{"provider": "v", "model": "m"}]

        def run_route(self, lane_name, route, *, instructions, system="", now, ignore_rests=False, images=()):
            seen.append(images)
            return {"status": "ok", "output": {"items": [{"id": "p1", "visual_hook": "red"}]}, "completion": None}
    rep = RK.run_ranking(R(), {SV.VISION_LANE: None}, [SV.VISION_LANE], now=NOW, runs=1)
    assert seen and seen[0][0][0] == "image/png" and rep[SV.VISION_LANE]["ranking"][0]["passes"] == 1


def test_c22_picture_review_with_a_routed_client_gives_the_call_count_back_when_the_pool_answered():
    from contentintel import ideabank as IB
    from types import SimpleNamespace

    class Budget:
        cap, used, back = 300, 0, 0

        def take(self):
            self.used += 1
            return True

        def give_back(self):
            self.back += 1

    class Pooled:
        allow_claude, last_route = True, ""

        def json_task_with_images(self, system, user, images, max_tokens=None):
            self.last_route = "google/gemini-3.5-flash"
            return {"items": [{"id": "IB-1", "visual_hook": "a hand holds overalls", "look": "ugc", "quality": "good"}]}
    bank = {"items": {"IB-1": {"state": "kept", "assets": [{"kind": "image"}], "score": 50, "title": "t", "text": "", "visual_tries": 0}}}
    settings = SimpleNamespace(vision=True, vision_calls_per_run=3, vision_batch=4)
    budget = Budget()
    done, _lines = IB.review_visuals(bank, Pooled(), settings, budget, lambda item: ("image/png", b"x"))
    assert done == 1 and budget.back == 1 and bank["items"]["IB-1"]["visual_hook"] == "a hand holds overalls"


# ---- C14: the retest's lists survive the health run -------------------------------------------------------------------------------------------------

def _lanes():
    from contentintel.ai import lanes as L, registry as R
    return L.load_lanes(ROOT / "ai_lanes.yaml", R.load_registry(ROOT / "ai_providers.yaml"))


def test_c14_a_stale_health_list_falls_back_to_the_last_retest_not_the_static_list(tmp_path):
    lanes = _lanes()
    lane = "claim_verify_json"
    static = [(r["provider"], r["model"]) for r in lanes[lane].chain]
    a, b = static[1], static[2]
    data = {"measured_at": "2026-11-20T00:00:00Z", "jobs": {lane: {"ranking": [{"provider": a[0], "model": a[1]}], "excluded": [], "generated_by": "health", "generated_at": "2026-11-25T05:30:00Z"}},
            "jobs_retest": {lane: {"ranking": [{"provider": b[0], "model": b[1]}], "excluded": [], "measured_at": "2026-11-20T00:00:00Z"}}}
    f = tmp_path / "ai_rankings.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    fresh, notes = RK.apply_overlay(lanes, f, "2026-11-26T05:30:00Z", 3)
    assert (fresh[lane].chain[0]["provider"], fresh[lane].chain[0]["model"]) == a and any("1 day(s) old, by the daily health run" in n for n in notes)
    stale, notes2 = RK.apply_overlay(lanes, f, "2026-12-01T05:30:00Z", 3)
    assert (stale[lane].chain[0]["provider"], stale[lane].chain[0]["model"]) == b
    assert any("the last pool retest's list is used (measured 2026-11-20, 11 day(s) old)" in n for n in notes2) and not any("the static list is used" in n for n in notes2)


@pytest.mark.skipif(not (ROOT / "data" / "_shared" / RK.RANKINGS_FILE).is_file(), reason="the shipped rankings file lives in the repository's data folder, which the sabotage run's clean copy leaves out (UPDATE 127, v74)")
def test_c14_the_shipped_rankings_file_still_loads():
    lanes = _lanes()
    out, notes = RK.apply_overlay(lanes, ROOT / "data" / "_shared" / RK.RANKINGS_FILE, "2026-12-21T00:00:00Z", 3)
    assert set(out) == set(lanes) and notes and not any("could not be read" in n for n in notes)


def test_c14_retest_jobs_keeps_the_retest_lists_apart_and_reads_an_old_file():
    old = {"measured_at": "2026-12-01T00:00:00Z", "jobs": {"x": {"ranking": [{"provider": "p"}]}, "y": {"ranking": [{"provider": "q"}], "generated_by": "health", "generated_at": "2026-12-02T00:00:00Z"}}}
    kept = RK.retest_jobs(old, {}, NOW)
    assert set(kept) == {"x"} and kept["x"]["measured_at"] == "2026-12-01T00:00:00Z"                 # a list the health run wrote is not a retest list
    newer = RK.retest_jobs({**old, "jobs_retest": kept}, {"z": {"ranking": [{"provider": "r"}]}, "e": {"ranking": []}}, "2026-12-05T00:00:00Z")
    assert set(newer) == {"x", "z"} and newer["z"]["measured_at"] == "2026-12-05T00:00:00Z" and newer["x"]["measured_at"] == "2026-12-01T00:00:00Z"


def test_c14_the_health_run_no_longer_erases_the_retest_lists(tmp_path):
    import test_provider_health as TPH
    rankings_path = tmp_path / "ai_rankings.json"
    router = TPH.router_for(tmp_path)
    probes = TPH.all_ok(router)
    retest = {"measured_at": "2026-11-20T00:00:00Z", "jobs": {name: {"ranking": [{"provider": "groq", "model": "openai/gpt-oss-120b", "passes": 2, "runs": 2}], "excluded": []} for name in RK.JOBS}}
    rankings_path.write_text(json.dumps(retest), encoding="utf-8")
    from contentintel.ai import provider_health as PH
    res = PH.run_health(router, router.lanes, router.registry, probes=probes, discovered={}, now="2026-11-25T05:30:00Z", cfg=dict(TPH.CFG), health_path=tmp_path / "h.json", rankings_path=rankings_path)
    assert res["rankings"] is not None, "the scripted health run wrote no list"
    written = res["rankings"]
    replaced = [n for n, j in written["jobs"].items() if j.get("generated_by") == "health"]
    assert replaced and all(written["jobs_retest"][n]["ranking"] == retest["jobs"][n]["ranking"] for n in replaced)


def test_c14_the_rank_command_writes_the_retest_key(tmp_path):
    import test_ranking as TR
    from types import SimpleNamespace
    from contentintel.ai import commands as aic
    from contentintel.store import Store
    lanes = {n: SimpleNamespace(name=n) for n in RK.JOBS}
    usage = review = SimpleNamespace(save=lambda: None)
    assert aic._rank(TR.rank_args(tmp_path, jobs="conflict_check_json"), lanes, TR.FakeRouter(), usage, review, None, Store(str(tmp_path)), NOW, "live", []) == 0
    data = json.loads((tmp_path / "_shared" / RK.RANKINGS_FILE).read_text(encoding="utf-8"))
    assert data["jobs_retest"]["conflict_check_json"]["ranking"][0]["provider"] == "a" and data["jobs_retest"]["conflict_check_json"]["measured_at"] == NOW


# ---- C21: a quota message is never "answer too long" ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["quota exceeded", "You exceeded your current quota, please check your plan and billing details", "exceeded your current plan",
                                     "Rate limit reached for model on tokens per day (TPD): Limit 100000, Used 99000", "too many requests",
                                     "You exceeded your quota of 100000 output tokens for the day", "the maximum output tokens of your current plan were exceeded"])          # UPDATE 127 (v74): the last two read as BOTH "too long" and "quota": the quota reading must win
def test_c21_a_quota_or_plan_message_never_lowers_the_cap(tmp_path, message):
    sizes = []
    alpha = C.MockClient(['{"answer": "x"}'])

    def complete(route, system, prompt, max_tokens, **kw):
        sizes.append(max_tokens)
        raise K.Failure(K.BAD_INPUT, message)
    alpha.complete = complete
    lanes = edited(LANES, lambda d: d["lanes"]["pub"].update(max_tokens=8000, claude_fallback=False))
    router, *_ = stack(tmp_path, {"alpha": alpha}, None, lanes)
    assert router.run("pub", data_class="public", instructions="q", now=NOW)["status"] == "deferred"
    assert sizes == [8000] and router.learned_caps == {}


@pytest.mark.parametrize("message", ["max_tokens is too large: the maximum is 2048", "maximum output exceeded", "This model's maximum context length is 8192 tokens", "the requested output exceeds the limit of 4096 tokens"])
def test_c21_a_real_too_long_message_still_lowers_the_cap(message):
    assert RT.TOO_BIG.search(message) and not RT.QUOTA.search(message)


# ---- C12: the duplicate-judge probe tells judges apart ----------------------------------------------------------------------------------------------

def test_c12_a_constant_answer_scores_half_and_fails_only_a_discriminating_judge_passes():
    same, diff = {"same": True}, {"same": False}
    assert DJ.probe_score_pair([same, same]) == 0.5 < RK.PASS_AT and DJ.probe_score_pair([diff, diff]) == 0.5 < RK.PASS_AT
    assert DJ.probe_score_pair([same, diff]) == 1.0 and DJ.probe_score_pair(same) == 0.0 and DJ.probe_score_pair(None) == 0.0
    system, user, score = RK.probes()["duplicate_judge_json"][0]
    assert user == (DJ.PROBE_USER, DJ.PROBE_USER_DIFFERENT) and score is DJ.probe_score_pair and DJ.PROBE_USER != DJ.PROBE_USER_DIFFERENT


def test_c12_the_retest_leaves_out_a_judge_that_always_says_same():
    class R:
        def _routes(self, lane):
            return [{"provider": "yes", "model": "m"}, {"provider": "smart", "model": "m"}]

        def run_route(self, lane_name, route, *, instructions, system="", now, ignore_rests=False):
            if route["provider"] == "yes":
                return {"status": "ok", "output": {"same": True}, "completion": None}
            return {"status": "ok", "output": {"same": instructions == DJ.PROBE_USER}, "completion": None}
    rep = RK.run_ranking(R(), {"duplicate_judge_json": None}, ["duplicate_judge_json"], now=NOW, runs=2)["duplicate_judge_json"]
    assert [r["provider"] for r in rep["ranking"]] == ["smart"] and [r["provider"] for r in rep["excluded"]] == ["yes"]


# ---- C23: the second opinion is per thread, reaches the router, and is never Claude twice -----------------------------------------------------------

def test_c23_the_exclusion_is_per_thread_and_a_job_client_passes_it_to_the_router(tmp_path):
    rc = SV.RoutedClaude(NotClaude(), "autoseeds", lambda: None, lambda: NOW)
    rc.exclude_providers = ("groq",)
    other = []
    t = threading.Thread(target=lambda: other.append(rc.exclude_providers))
    t.start()
    t.join()
    assert other == [()] and rc.exclude_providers == ("groq",)
    asked = []

    class Stack:
        lanes = {"duplicate_judge_json": 1}

        def run(self, lane, **kw):
            asked.append(kw.get("exclude_providers", ()))
            return {"status": "ok", "output": {"same": True}, "route": {"provider": "zhipu", "model": "m"}}
    rc2 = SV.RoutedClaude(NotClaude(), "autoseeds", lambda: (Stack(),), lambda: NOW)
    jc = rc2.for_job("duplicate_judge")
    jc.exclude_providers = ("openrouter",)
    assert rc2.exclude_providers == ("openrouter",) and "exclude_providers" not in vars(jc)
    jc.json_task("s", "u")
    assert asked == [("openrouter",)]


def test_c23_a_first_answer_from_claude_is_left_for_a_person():
    class Pool:
        def __init__(self):
            self.n, self.exclude_providers, self.last_route = 0, (), ""

        def json_task(self, system, user, max_tokens=None):
            self.n += 1
            self.last_route = "claude/claude-sonnet-5-5"
            return {"same": True}
    pool, rep = Pool(), {}
    judge = DJ.make_judge(pool, report=rep)
    assert judge({"mechanism": "a"}, {"mechanism": "a"}) is None and pool.n == 1 and rep["not_independent"] == 1 and rep["agreed"] == 0
    assert "answered first by Claude" in DJ.report_line(rep)


# ---- L07 / L09 --------------------------------------------------------------------------------------------------------------------------------------

def test_l07_the_ranking_probes_send_no_client_brand_word():
    text = json.dumps({k: [[s, u if isinstance(u, (str, list, tuple)) else u.get("text")] for s, u, _f in v] for k, v in RK.probes().items()}, ensure_ascii=False).lower()
    assert "swoveralls" not in text


def test_l09_the_cost_estimate_counts_the_system_prompt(tmp_path):
    claude = C.MockClient(["a long careful answer"])
    router, *_ = stack(tmp_path, {"claude": claude})
    big = router.run("secret", data_class="restricted", instructions="short", system="s" * 60000, now=NOW)        # 20,000 tokens of system prompt at $2 a million + 3,000 out at $10: over the $0.05 test cap
    assert big["status"] == "deferred" and claude.calls == [] and any("daily spending limit would be exceeded" in s["reason"] for s in big["skipped"])
    small = router.run("secret", data_class="restricted", instructions="short", system="be careful", now=NOW)
    assert small["status"] == "needs_review" and len(claude.calls) == 1
