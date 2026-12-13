"""Follow-up 31 (v30): the framing re-decide that DECIDES: its own lane with a short per-provider timeout, the reason for every failed answer, a retry after a fast failure,
and no abandoned model call that keeps the process alive."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from contentintel import brief as B
from contentintel.providers import ProviderError


def _record(n=1):
    return {"id": f"BR-{n:04d}", "ask": "a gift for mums", "content": {"audience": "adults", "objective": "sell", "concepts": [{"name": "Gift", "hook": "She will love it", "script": "x", "cta": "buy"}]}}


GOOD = {"framing": {"decision": "buyer", "who": "the person buying", "why": "the hook names what she gets", "confidence": 0.9, "alternatives": []}, "concepts": [{"n": 1, "framing": "buyer", "why": "She will love it"}]}


class _Client:
    def __init__(self, script):
        self.script, self.calls, self.notes, self.last_route = list(script), 0, [], ""

    def json_task(self, system, user, max_tokens=None):
        self.calls += 1
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, BaseException):
            self.notes.append("AI Gateway had no usable answer on lane framing_json")
            raise item
        self.last_route = "groq/openai/gpt-oss-120b"
        return item


def test_a_fast_failure_is_asked_once_more_and_the_reason_of_every_attempt_is_kept():
    c = _Client([ProviderError("pool had no usable answer"), GOOD])
    why = []
    got = B.redecide_framing(_record(), "Brand", c, timeout=30, why_out=why)
    assert got and got["decision"] == "buyer" and c.calls == 2
    assert why[0].startswith("attempt 1: ProviderError: pool had no usable answer") and "AI Gateway had no usable answer" in why[0]
    assert why[1].startswith("attempt 2: answered by groq/openai/gpt-oss-120b")


def test_two_failures_give_up_with_both_reasons_and_a_wrong_shaped_answer_is_named():
    c = _Client([ProviderError("a"), ProviderError("b")])
    why = []
    assert B.redecide_framing(_record(), "Brand", c, timeout=30, why_out=why) is None and c.calls == 2 and len(why) == 2
    c2 = _Client([{"hello": 1}])
    why2 = []
    assert B.redecide_framing(_record(), "Brand", c2, timeout=30, why_out=why2) is None
    assert any("not a usable framing" in w and "hello" in w for w in why2) and c2.calls == 2


def test_a_timeout_is_not_asked_again_on_the_same_client_and_says_so():
    class Slow(_Client):
        def json_task(self, system, user, max_tokens=None):
            self.calls += 1
            time.sleep(30)

    c = Slow([None])
    why = []
    t0 = time.monotonic()
    assert B.redecide_framing(_record(), "Brand", c, timeout=1, why_out=why) is None
    assert time.monotonic() - t0 < 5 and c.calls == 1 and "given up after" in why[0]


def test_an_abandoned_call_runs_in_a_daemon_thread_so_it_can_never_keep_the_process_alive():
    release = threading.Event()

    class Hang:
        def json_task(self, system, user, max_tokens=None):
            release.wait(30)
            return {}

    with pytest.raises(B.BriefError):
        B._call_within_budget(Hang(), "s", "u", 10, 1)
    workers = [t for t in threading.enumerate() if t.name == "budgeted-model-call"]
    assert workers and all(t.daemon for t in workers)
    release.set()


def test_the_framing_job_has_its_own_short_lane_with_a_per_provider_timeout():
    from contentintel import services
    from contentintel.ai import lanes as L, registry as R
    lanes = L.load_lanes("ai_lanes.yaml", R.load_registry("ai_providers.yaml"))
    assert services.JOB_LANES["framing"] == "framing_json"
    lane = lanes["framing_json"]
    assert lane.timeout_seconds == 20 and lane.max_tokens == 900 and lane.claude_fallback and len(lane.chain) >= 10
    assert all(l.timeout_seconds == 0 for n, l in lanes.items() if n != "framing_json")                        # no other lane was changed


def test_the_router_gives_one_provider_only_the_lane_timeout_so_a_hanging_provider_costs_seconds(tmp_path):
    import copy
    from ai_helpers import stack, NOW, LANES

    seen = []

    class Alpha:
        def complete(self, route, system, prompt, max_tokens, timeout=90, expect_platform=None, lane=None):
            seen.append(timeout)
            from contentintel.ai.clients import Completion
            return Completion(text='{"answer": "ok"}', tokens_in=1, tokens_out=1, latency_ms=5, model="a-1")

    lanes = copy.deepcopy(LANES)
    lanes["lanes"]["pub"]["timeout_seconds"] = 20
    providers = copy.deepcopy(__import__("ai_helpers").PROVIDERS)
    providers["providers"]["alpha"]["timeout_seconds"] = 300
    router, *_ = stack(tmp_path, {"alpha": Alpha()}, providers=providers, lanes=lanes)
    res = router.run("pub", data_class="public", instructions="x", now=NOW)
    assert res["status"] == "ok" and seen == [20]
    with pytest.raises(Exception):
        bad = copy.deepcopy(LANES)
        bad["lanes"]["pub"]["timeout_seconds"] = 1
        stack(tmp_path, {"alpha": Alpha()}, lanes=bad)


def test_a_framing_only_run_does_not_run_the_sheets_sync_that_followed_the_framing_pass():
    wf = Path(".github/workflows/brief.yml").read_text()
    step = wf.split("- name: Update Google Sheets")[1].split("- name: Save the data")[0]
    assert "if: ${{ !inputs.framing_only }}" in step and "timeout-minutes: 15" in step


def _site(*offers):
    return {"url": "https://shop.example/", "offers": list(offers), "pages_read": ["https://shop.example/"], "came_from": {}}


def test_an_asked_offer_the_site_states_in_shorter_words_uses_the_sites_own_phrase_and_says_so():
    from contentintel import offers as O
    page = "<html><body>" + "<p>Welcome to the shop, soft robes made with care for you and your family every day.</p>" * 8 + "<h2>Wear it like a robe</h2><p>50% off 2+ this week</p></body></html>"
    got = O.check("shop.example", "50% off 2+ robes", http=lambda url: page, now="t")
    assert got["verified"] and got["offer"].lower().startswith("50% off 2+") and got["adopted"] and "site's own phrase" in got["reason"]
    assert got["offer"] != "50% off 2+ robes"


def test_a_different_subject_amount_or_a_number_less_offer_is_never_adopted():
    from contentintel import offers as O
    assert O.adopt("30% off robes", _site("30% off pants")) == ("", "")
    assert O.adopt("40% off robes", _site("50% off robes")) == ("", "")
    assert O.adopt("free shipping", _site("free shipping over $75")) == ("", "")
    assert O.adopt("50% off 2+ robes", _site("50% off 2+"))[0] == "50% off 2+"


def test_an_offer_nothing_on_the_site_supports_still_fails_the_check_and_is_blank():
    from contentintel import offers as O
    page = "<html><body>" + "<p>Welcome to the shop, soft robes made with care for you and your family every day.</p>" * 8 + "<p>Get 10% off your first order</p></body></html>"
    got = O.check("shop.example", "70% off everything", http=lambda url: page, now="t")
    assert got["verified"] is False and got["offer"] == "" and not got["adopted"]


def test_the_stock_footage_line_names_pixabay_by_name_only_and_never_asks_for_pexels():
    from contentintel import mpt as M
    cfg = {"stock_source": "auto"}
    unset = " ".join(M.stock_lines(cfg, {}))
    assert "PIXABAY_API_KEY is NOT SET" in unset and "Pexels is dropped" in unset and "add the PEXELS" not in unset.lower()
    sec = M.stock_lines(cfg, {"PIXABAY_API_KEY": "sekret-value"})
    assert "PIXABAY_API_KEY is SET" in sec[0] and "sekret-value" not in sec[0]


def test_every_failed_acceptance_route_says_why_and_who_acts_and_gemini_is_always_named_parked():
    from contentintel import acceptance as A
    rows = [{"source": "youtube_data_api", "route": "api", "action": "search", "status": "failed", "code": "HTTP 403", "detail": "quotaExceeded", "items": 0, "elapsed_ms": 1},
            {"source": "google_trends", "route": "x", "action": "y", "status": "failed", "code": "HTTP 429", "detail": "too many requests", "items": 0, "elapsed_ms": 1},
            {"source": "pinterest_trends", "route": "x", "action": "y", "status": "failed", "code": "NEED_LOGIN", "detail": "no Pinterest session saved", "items": 0, "elapsed_ms": 1},
            {"source": "k", "route": "x", "action": "y", "status": "failed", "code": "HTTP 403", "detail": "forbidden api key", "items": 0, "elapsed_ms": 1}]
    out = A.format_results(rows)
    assert "PARKED by Harish's decision" in out.splitlines()[1]
    assert out.count("why and who acts:") == 4 and "QUOTA" in out and "RATE LIMIT" in out and "MISSING SESSION: Harish's call" in out and "PERMISSION" in out
    assert "why and who acts" not in A.format_results([{"source": "a", "route": "b", "action": "c", "status": "passed", "code": "", "detail": "", "items": 2, "elapsed_ms": 5}])


def test_the_apify_spend_line_is_followed_by_what_is_left_on_every_key_and_a_failed_read_says_why(capsys):
    from contentintel import apify_budget as AB
    lines = AB.key_lines(build=lambda env: object(), report=lambda c: (["Apify budget this cycle: $0.13 left of $5.00 across 2 key(s)", "  key 1: $4.87 of $5.00 used", "  key 2: $5.00 of $5.00 used"], 0.13))
    assert lines[0].startswith("apify per-key remaining: Apify budget this cycle") and "key 2: $5.00 of $5.00 used" in lines[2]
    assert AB.key_lines(build=lambda env: None, report=lambda c: ([], None)) == ["apify per-key remaining: no Apify key is set in this run"]

    def boom(env):
        raise OSError("network down")
    assert "could not be read (OSError: network down)" in AB.key_lines(build=boom, report=lambda c: ([], None))[0]
    AB.LEDGER[:] = []
    AB.print_spend()
    assert capsys.readouterr().out == ""                                                      # Apify not called: nothing is printed and nothing is read
    AB.spend_lines, AB.key_lines, keep = (lambda: ["apify spend this run: $0.01"]), (lambda: ["apify per-key remaining: key 1: $0.13"]), (AB.spend_lines, AB.key_lines)
    try:
        AB.print_spend()
    finally:
        AB.spend_lines, AB.key_lines = keep
    assert capsys.readouterr().out.splitlines() == ["apify spend this run: $0.01", "apify per-key remaining: key 1: $0.13"]


def test_the_voice_monitor_keeps_earlier_corrected_terms_and_always_prints_the_final_check():
    from contentintel import voice as V
    latest = {"products": {"1": {"title": "The Pants", "category": "bottoms", "family": "The Pants"}}}
    voice = {"items": [{"topic": "bottoms", "title": "x"}, {"topic": "the pants", "title": "y"}], "seed_topics": ["Bottoms in movies", "the pants fit"]}
    first, lines = V.monitor(voice, latest, judge=None)
    assert first["corrected_terms"] and any("corrected search terms in use" in ln and "(new this run)" in ln for ln in lines)
    assert lines[-1].startswith("voice quality monitor: final check: 0 stored item(s)") and all(t["topic"] != "bottoms" for t in first["items"])
    second, lines2 = V.monitor({**first, "items": [{"topic": "the pants", "title": "y"}]}, {"products": {}}, judge=None)
    assert second["corrected_terms"] == first["corrected_terms"] and any("kept from an earlier run" in ln for ln in lines2)
    clean, lines3 = V.monitor({"items": [], "seed_topics": []}, {"products": {}}, judge=None)
    assert any("none (the brand's own category names are already specific)" in ln for ln in lines3) and "expected 0" in lines3[-1]


def test_a_full_sabotage_run_ends_with_both_grand_total_lines_and_pending_slices_are_not_verdicts():
    wf = Path(".github/workflows/tests.yml").read_text()
    total = wf.split("sabotage-full-total:")[1]
    assert "needs: [sabotage-full-main, sabotage-full-observatory]" in total and "GRAND TOTAL (main)" in total and "GRAND TOTAL (observatory)" in total
    assert "sabotage-obs-slice-" in wf and "SABOTAGE_SLICE_JSON: slice-out/slice.json" in wf and 'FORCE_JAVASCRIPT_ACTIONS_TO_NODE24: "true"' in total
    assert "PENDING / NO VERDICT" in total and "NEVER STARTED" not in total
    runner = Path("tests/sabotage/run_observatory_sabotage.py").read_text()
    assert 'os.environ.get("SABOTAGE_SLICE_JSON")' in runner and '"tried": len(results)' in runner
