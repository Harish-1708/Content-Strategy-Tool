"""Update 81 (v28, follow-up 29): the fixes of this round, each with the check that would catch it breaking."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from contentintel import apify_budget, brief as B, inspiration as I, seed_judge as S, voice as V
from contentintel.observatory import judge as J
from contentintel.store import Store

ROOT = Path(__file__).resolve().parents[1]


def _merge_mod():
    spec = importlib.util.spec_from_file_location("mjc", ROOT / ".github/scripts/merge-json-conflict.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_two_providers_that_disagree_do_not_demote_a_candidate():
    split = {"ai": {"relevant": False, "confidence": 0.95, "review": "none", "second": {"agrees": False, "confidence": 0.9}}}
    agreed = {"ai": {"relevant": False, "confidence": 0.95, "review": "none", "second": {"agrees": True, "confidence": 0.95}}}
    unsure = {"ai": {"relevant": False, "confidence": 0.95, "review": "none", "second": {"agrees": True, "confidence": 0.1}}}
    assert J.blocks_auto_add(split) is False and J.blocks_auto_add(unsure) is False and J.blocks_auto_add(agreed) is True


def test_a_keyed_merge_of_two_duplicated_files_does_not_duplicate_again():
    m = _merge_mod()
    out = m.merge_keyed("key", [{"key": "a", "n": 1}], [{"key": "a", "n": 2, "last_seen": "2"}, {"key": "a", "n": 3, "last_seen": "1"}], [{"key": "a", "n": 1}, {"key": "b"}])
    assert sorted(r["key"] for r in out) == ["a", "b"] and [r for r in out if r["key"] == "a"][0]["n"] == 2


def test_a_brand_name_misspelt_in_an_adaptation_is_found_and_the_exact_name_is_not():
    assert I.misspelt_brand("Swooveralls are comfy", "Swoveralls") and I.misspelt_brand("Swoveralls are comfy", "Swoveralls") == ""


def test_a_claim_the_brand_never_made_is_not_supported_and_one_it_made_is():
    ev = "Organic cotton overalls. Machine washable."
    assert I.claim_supported("organic cotton", ev) is True and I.claim_supported("lifetime warranty", ev) is False


def test_a_set_aside_reference_appears_once_with_this_runs_reason():
    got = I._unique_aside([{"id": "1", "r": "new"}], [{"id": "1", "r": "old"}, {"id": "2"}])
    assert [a["id"] for a in got] == ["1", "2"] and got[0]["r"] == "new"


def test_a_stored_yes_without_fit_and_connection_is_not_firm():
    assert S.firm_yes({"yes": True}) is False and S.firm_yes({"yes": True, "fit": 0.8, "connection": "same shopper"}) is True and S.firm_yes({"yes": False}) is True


def test_the_voice_removal_line_explains_every_item_and_flags_an_unexplained_one():
    ok = V.removal_line("x", {"items": [1, 2], "merge_stats": {"start": 2, "fresh": 1, "collapsed": 1, "cut": 0}})
    bad = V.removal_line("x", {"items": [1], "merge_stats": {"start": 2, "fresh": 1, "collapsed": 1, "cut": 0}})
    assert "2 -> 2" in ok and "-0 unexplained" in ok and "THIS SHOULD BE 0" not in ok and "-1 unexplained" in bad and "THIS SHOULD BE 0" in bad


def test_generic_apparel_labels_are_not_voice_topics():
    for word in ("bottoms", "tops", "apparel", "clothing"):
        assert word in V.GENERIC_LABELS


def test_a_brief_with_no_framing_record_cannot_be_ready_but_a_missing_concept_label_only_warns():
    none = B.framing_findings({"concepts": [{"name": "a"}]})
    assert any(f["rule"] == "framing_missing" and f["severity"] == "error" and f["where"] == "framing" for f in none)
    fine = B.framing_findings({"framing": {"decision": "buyer", "why": "the ask names gifts"}, "concepts": [{"name": "a"}]})
    assert fine and all(f["severity"] == "warning" for f in fine)


class _Pool:
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def json_task(self, system, user, max_tokens=None, **kw):
        self.seen.append((system, user))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _record():
    return {"id": "BR-0001", "ask": "a holiday gift for dads", "content": {"audience": "women buying for men", "objective": "gift orders",
            "concepts": [{"name": "One", "hook": "Find him the perfect gift", "script": "you pick it", "cta": "shop"}, {"name": "Two", "hook": "He opens it", "script": "he wears it", "cta": "shop"}]}}


def test_an_old_briefs_framing_is_decided_by_the_model_from_its_own_evidence_per_concept():
    pool = _Pool({"framing": {"decision": "buyer", "who": "women buying for men", "why": "the hooks say find him a gift", "confidence": 0.8, "alternatives": ["none"]},
                  "concepts": [{"n": 1, "framing": "buyer", "why": "find him"}, {"n": 2, "framing": "recipient", "why": "he opens it"}]})
    got = B.redecide_framing(_record(), "Brand", pool)
    assert got["decision"] == "buyer" and got["per_concept"] == ["buyer", "recipient"] and got["decided_afterwards_by_model"] is True and got["alternatives"] == []
    assert "The ask: a holiday gift for dads" in pool.seen[0][1] and "Concept 2" in pool.seen[0][1]


def test_an_old_brief_the_model_could_not_decide_keeps_its_label_and_says_so(tmp_path):
    assert B.redecide_framing(_record(), "Brand", _Pool(RuntimeError("down"))) is None
    store = Store(tmp_path / "d")
    store.write_brief("swoveralls", _record())
    out = B.redecide_stored(store, "swoveralls", "Brand", _Pool({"nothing": 1}))
    assert out == [("BR-0001", None, "no usable answer: the code-derived label stands")] and "framing" not in store.list_briefs("swoveralls")[0]


def test_stored_briefs_are_decided_once_and_a_decided_one_is_left_alone(tmp_path):
    store = Store(tmp_path / "d")
    store.write_brief("swoveralls", _record())
    pool = _Pool({"framing": {"decision": "buyer", "who": "w", "why": "y", "confidence": 0.7}, "concepts": [{"n": 1, "framing": "buyer"}, {"n": 2, "framing": "buyer"}]})
    first = B.redecide_stored(store, "swoveralls", "Brand", pool)
    again = B.redecide_stored(store, "swoveralls", "Brand", pool)
    assert len(first) == 1 and again == [] and len(pool.seen) == 1


def test_a_concept_framed_as_self_purchase_that_is_written_as_a_gift_is_an_error():
    brief = {"framing": {"decision": "self", "who": "shoppers for themselves", "why": "the ask says for me"}, "audience": "adults",
             "concepts": [{"name": "a", "framing": "self", "hook": "A gift for your mum", "script": "s", "cta": "c"}]}
    got = B.role_findings(brief, "clothes for me")
    assert any(f["rule"] == "ask_role" and f["severity"] == "error" and "THEMSELVES" in f["message"] for f in got)
    ok = dict(brief, concepts=[dict(brief["concepts"][0], hook="Treat yourself to comfort")])
    assert not any("THEMSELVES" in f["message"] for f in B.role_findings(ok, "clothes for me"))


def test_the_apify_spend_line_says_it_is_an_estimate_and_a_floor():
    rows = [{"actor": "clockworks/tiktok-scraper", "items": 10, "estimate_usd": 0.05, "ceiling_usd": 1.0, "priced": True}]
    text = "\n".join(apify_budget.spend_lines(rows))
    assert "ESTIMATE and a FLOOR" in text and "start fees" in text and "Do not read it as a ceiling" in text


def test_the_main_sabotage_runner_prints_slice_counts_and_says_when_a_slice_never_started(tmp_path, capsys):
    sys.path.insert(0, str(ROOT / "tests" / "sabotage"))
    import run_sabotage as R
    out = tmp_path / "s.json"
    os.environ["SABOTAGE_SLICE_JSON"] = str(out)
    try:
        R._slice_summary("2/12", 0, 0, False)
        assert "SLICE 2/12: NEVER STARTED ITS CHECKS" in capsys.readouterr().out
        assert json.loads(out.read_text())["started"] is False
        R._slice_summary("3/12", 5, 5, True)
        assert json.loads(out.read_text()) == {"slice": "3/12", "tried": 5, "caught": 5, "started": True}
    finally:
        del os.environ["SABOTAGE_SLICE_JSON"]


def test_the_workflows_install_ffmpeg_from_a_static_build_when_apt_fails_and_sum_the_main_slices():
    tests_yml = (ROOT / ".github/workflows/tests.yml").read_text()
    assert tests_yml.count("static-ffmpeg") >= 4 and "sabotage-full-total" in tests_yml and "GRAND TOTAL (main)" in tests_yml and "NEVER STARTED ITS CHECKS" in tests_yml
    assert "framing_only" in (ROOT / ".github/workflows/brief.yml").read_text()


def test_a_new_run_never_overwrites_the_old_record_without_keeping_it(tmp_path):
    from contentintel import openmontage as OM
    path = tmp_path / "BR-1_manifest.json"
    first = OM.Manifest("run-1", path, "2026-12-01T10:00:00Z")
    first.close("2026-12-01T10:05:00Z")
    OM.Manifest("run-2", path, "2026-12-02T10:00:00Z")
    lines = (tmp_path / "BR-1_manifest_history.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["run"] == "run-1" and json.loads(lines[0])["status"] == "complete"
    OM.Manifest("run-3", path, "2026-12-03T10:00:00Z")
    runs = [json.loads(x)["run"] for x in (tmp_path / "BR-1_manifest_history.jsonl").read_text().splitlines()]
    assert runs == ["run-1", "run-2"]


def test_the_aged_out_count_comes_from_the_saved_records():
    from contentintel.observatory import commands as C
    book = {"candidates": [{"last_seen": "2026-10-01T00:00:00Z", "score": 5},                        # old, strong, no verdict: counts
                           {"last_seen": "2026-12-10T00:00:00Z", "score": 5},                         # recent: no
                           {"last_seen": "2026-10-01T00:00:00Z", "score": 1},                         # weak: no
                           {"last_seen": "2026-10-01T00:00:00Z", "score": 5, "ai": {"x": 1}},         # judged: no
                           {"last_seen": "2026-10-01T00:00:00Z", "score": 5, "ai_rejected": {"x": 1}}]}
    assert C.aged_count(book, 3, "2026-12-12T00:00:00Z", 30) == 1 and C.aged_count(book, 3, "not a date", 30) == 0


def test_one_deadline_is_shared_between_the_brands_and_never_exceeds_what_is_left(monkeypatch):
    import types
    from contentintel.observatory import commands as C
    args = types.SimpleNamespace(brand="a,b,c", all=False)
    monkeypatch.setattr(C, "_brands", lambda a: ["a", "b", "c"])                                                              # the real one reads the config; the maths is what is tested
    cfg = {"judge_minutes": 60}
    first = C._share(args, cfg)
    second = C._share(args, cfg)
    assert 1100 <= first <= 1200 and second >= first and C._share(None, cfg) == 3600


def test_a_brief_decided_when_it_was_written_is_left_alone_and_a_code_derived_one_is_decided(tmp_path):
    store = Store(tmp_path / "d")
    written = dict(_record(), id="BR-0001", framing={"decision": "buyer", "who": "w", "why": "y", "derived_afterwards": False})
    derived = dict(_record(), id="BR-0002", framing={"decision": "unclear", "derived_afterwards": True})
    store.write_brief("swoveralls", written)
    store.write_brief("swoveralls", derived)
    pool = _Pool({"framing": {"decision": "recipient", "who": "w", "why": "y", "confidence": 0.7}, "concepts": [{"n": 1, "framing": "recipient"}, {"n": 2, "framing": "recipient"}]})
    out = B.redecide_stored(store, "swoveralls", "Brand", pool)
    kept = {r["id"]: r for r in store.list_briefs("swoveralls")}
    assert [o[0] for o in out] == ["BR-0002"] and kept["BR-0002"]["framing"]["decision"] == "recipient" and kept["BR-0001"]["framing"]["decision"] == "buyer"


def test_the_worker_gets_its_brand_sheet_ids_from_sheets_yaml_and_the_built_file_is_current():
    spec = importlib.util.spec_from_file_location("bs", ROOT / "cloudflare-worker" / "build-sheets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    built = json.loads((ROOT / "cloudflare-worker" / "sheets.generated.json").read_text())
    assert built == mod.build() and set(built) >= {"swoveralls", "duderobe", "defi_snacks"} and all(len(v) >= 20 for v in built.values())
    assert mod.main(["--check"]) == 0
    assert mod.sheet_id("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUv/edit#gid=0") == "1AbCdEfGhIjKlMnOpQrStUv"
    assert 'import GENERATED_SHEETS from "./sheets.generated.json"' in (ROOT / "cloudflare-worker" / "worker.js").read_text()


def test_a_weak_token_is_refused_by_both_write_services_because_no_shared_lockout_store_is_needed_then():
    from importlib import util
    spec = util.spec_from_file_location("srv", ROOT / "cloudrun" / "write-api" / "server.py")
    srv = util.module_from_spec(spec)
    spec.loader.exec_module(srv)
    guard = srv.Guard("t" * 30)
    ok, why = guard.allowed("Bearer " + "t" * 30, "1.1.1.1")
    assert ok is False and "strong token" in why
    assert srv.Guard("k7Qx2mZp9Lw4Vb8Nc3Rt6Yh1Fs5Dg0").allowed("Bearer k7Qx2mZp9Lw4Vb8Nc3Rt6Yh1Fs5Dg0", "1.1.1.1")[0] is True


def _fake_get(table):
    def get(url):
        for key, (status, body) in table.items():
            if key in url:
                return status, json.dumps(body)
        return 404, "no such fixture"
    return get


META_OK = {"data": [{"id": "1", "page_name": "Rival", "ad_creative_bodies": ["Soft overalls"], "ad_creation_time": "2026-11-01", "ad_snapshot_url": "https://fb/ads/1"}]}
YT_CH = {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}}}]}
YT_PL = {"items": [{"snippet": {"title": "Video one", "publishedAt": "2026-11-02T00:00:00Z", "resourceId": {"videoId": "v1"}}}]}


def test_the_ad_library_api_route_maps_ads_and_says_which_secret_it_needs():
    from contentintel import routes as R
    got = R.meta_ad_library_api(_fake_get({"ads_archive": (200, META_OK)}), "tok", "overalls")
    assert got == [{"id": "1", "page": "Rival", "text": "Soft overalls", "started": "2026-11-01", "snapshot": "https://fb/ads/1"}]
    with pytest.raises(LookupError, match="META_AD_LIBRARY_TOKEN"):
        R.meta_ad_library_api(_fake_get({}), "", "x")
    with pytest.raises(RuntimeError, match="refused"):
        R.meta_ad_library_api(_fake_get({"ads_archive": (200, {"error": {"message": "bad token"}})}), "t", "x")


def test_the_youtube_uploads_route_reads_the_uploads_playlist_and_needs_a_key():
    from contentintel import routes as R
    got = R.youtube_uploads(_fake_get({"/channels": (200, YT_CH), "/playlistItems": (200, YT_PL)}), "k", "UCabc")
    assert got == [{"id": "v1", "title": "Video one", "published": "2026-11-02T00:00:00Z"}]
    with pytest.raises(LookupError, match="YOUTUBE_API_KEY"):
        R.youtube_uploads(_fake_get({}), "", "UCabc")


def test_a_platform_falls_back_in_order_records_every_route_and_never_silently_returns_nothing():
    from contentintel import routes as R
    get = _fake_get({"ads_archive": (403, "forbidden")})
    res = R.read_with_fallback("meta_ads", R.routes_for("meta_ads", get=get, environ={"META_AD_LIBRARY_TOKEN": "t"}, apify=lambda: [{"id": "a"}]))
    assert res["ok"] and res["route"] == "Apify" and res["tried"][0][1].startswith("failed:") and "a fallback" in res["summary"]
    none = R.read_with_fallback("meta_ads", R.routes_for("meta_ads", get=get, environ={}, apify=lambda: [], stored_session=lambda: []))
    assert none["ok"] is False and "NO ROUTE DELIVERED ANYTHING" in none["summary"] and "not set up" in none["summary"] and "returned nothing" in none["summary"]
    assert R.read_with_fallback("x", [])["summary"].endswith("no route is configured); nothing was returned, and this is a failure, not an empty result")
    first = R.read_with_fallback("youtube", R.routes_for("youtube", get=_fake_get({"/channels": (200, YT_CH), "/playlistItems": (200, YT_PL)}), environ={"YOUTUBE_API_KEY": "k"}, channel_id="UCabc"))
    assert first["route"] == "YouTube Data API" and "a fallback" not in first["summary"]


def test_the_job_report_names_the_provider_why_and_what_fell_back(tmp_path):
    from contentintel.ai import job_report as JR
    (tmp_path / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-12": {"groq": {"failures": 1, "by_lane": {"brief_json": {"requests": 2}}},
                                                                              "mistral": {"failures": 0, "by_lane": {"brief_json": {"requests": 6}, "seed_judge_json": {"requests": 3}}}}}}))
    (tmp_path / "ai_rankings.json").write_text(json.dumps({"measured_at": "2026-12-10T00:00:00Z", "jobs": {"brief_json": {"ranking": [{"provider": "mistral", "model": "m"}, {"provider": "groq", "model": "g"}]}}}))
    lines = JR.job_lines(tmp_path, "2026-12-12T10:00:00Z")
    assert len(lines) == 2 and "AI job brief_json: answered by mistral (6 of 8 call(s))" in lines[0] and "first in the order measured 2026-12-10" in lines[0] and "groq 2" in lines[0]
    assert "no measured order for this job: the seeded order is used" in lines[1] and JR.job_lines(tmp_path, "2026-12-20T00:00:00Z") == []
    (tmp_path / "ai_rankings.json").write_text(json.dumps({"jobs": {"brief_json": {"ranking": [{"provider": "groq", "model": "g"}]}}}))
    assert "a fallback took over" in JR.job_lines(tmp_path, "2026-12-12T10:00:00Z")[0]


def test_the_brief_summary_states_how_varied_the_concepts_are_and_names_repeats():
    brief = {"concepts": [{"hook": "A", "references": ["IB-1"], "quote": {"text": "Love it"}}, {"hook": "B", "references": ["IB-1"], "quote": {"text": "love  it"}},
                          {"hook": "C", "references": ["IB-2"], "quote": {"text": ""}}]}
    line = B.diversity_line(brief)
    assert "3 concept(s) use 2 different reference set(s), 1 different quote(s) and 3 different hook(s)" in line and "REPEATS (same references and same quote): concept 1 and 2" in line
    assert "REPEATS" not in B.diversity_line({"concepts": [{"hook": "A", "references": ["IB-1"]}, {"hook": "B", "references": ["IB-2"]}]}) and B.diversity_line({}) == ""


def test_a_model_call_cannot_run_past_the_briefs_time_budget(monkeypatch):
    import time as _t

    class Slow:
        def json_task(self, system, user, max_tokens=None):
            _t.sleep(6)
            return {"ok": 1}

    class Quick:
        def json_task(self, system, user, max_tokens=None):
            return {"ok": 1}

    monkeypatch.setitem(B._CLOCK, "step", "writer")
    started = _t.monotonic()
    with pytest.raises(B.BriefError, match="time budget ended while the writer call was still running"):
        B._call_within_budget(Slow(), "s", "u", 10, 1.2)
    assert _t.monotonic() - started < 4.5
    assert B._call_within_budget(Quick(), "s", "u", 10, 5) == {"ok": 1} and B._call_within_budget(Quick(), "s", "u", 10, None) == {"ok": 1}


def test_an_offers_extra_condition_cannot_be_vouched_for_by_a_different_offer_on_the_site():
    from contentintel import offers as O
    other = {"offers": ["30% off robes", "free gift with orders over $75"], "url": "https://x.example"}
    ok, _phrase, reason = O.verify("30% off robes with orders", other)
    assert ok is False and "different conditions" in reason
    same = {"offers": ["30% off robes", "30% off robes with orders"], "url": "https://x.example"}
    assert O.verify("30% off robes with orders", same)[0] is True


class _Grid:
    def __init__(self, loaded, total, blank):
        self.state = {"loaded": loaded, "total": total, "blank": blank, "tiles": total + blank, "spinner": False}

    def images_state(self, *a, **k):
        return dict(self.state)

    def wait(self, seconds):
        pass


def test_the_stalled_grid_notice_explains_that_n_of_n_images_counts_only_tiles_that_drew():
    from contentintel import collectors as C
    cfg = {"settle_images": {"max_seconds": 60, "poll_seconds": 5, "stall_polls": 3}}
    note = C.settle_images(_Grid(6, 6, 4), cfg)
    assert note.startswith("the grid stalled: 6 of 6 images drawn, 4 blank tile(s)") and "counts only tiles that drew an image" in note and "the blank tiles are what stalled" in note
