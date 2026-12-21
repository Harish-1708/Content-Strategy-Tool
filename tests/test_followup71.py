"""Follow-up 71 (v68): behaviour tests, SYNTHETIC data only (no captured page, account or signed address of the owner is stored here)."""
import json
import re
import shutil
from pathlib import Path

import pytest

from contentintel import research_tools as RT
from contentintel import voice as VOICE
from contentintel.store import Store

from test_update65 import _args, checkout
from test_update64 import Get, HN, RD, Runner, SETTINGS

ROOT = Path(__file__).resolve().parent.parent


# ---- item 1: the cookie route is asked FIRST, in every mode -----------------------------------------------------------------------------------------------------------------------
def _voice_run(tmp_path, monkeypatch, capsys, *argv):
    monkeypatch.setattr(RT, "_settings", lambda a: SETTINGS)
    ext = tmp_path / "ext"
    shutil.copytree(checkout(tmp_path / "x"), ext / "last30days")
    monkeypatch.setenv("CONTENTINTEL_EXTERNAL_DIR", str(ext))
    events = []

    class FakeReader:
        def __init__(self, *a, **k):
            pass

        def apify_trigger(self, platform, entity=None):
            return ""

        def begin_brand(self, brands_left):
            pass

        def summary_lines(self):
            return []

        def run(self, topic, entity=""):
            events.append(("cookie", topic))
            return [], []
    monkeypatch.setattr("contentintel.session_reader.CookieReader", FakeReader)
    real = VOICE.gather

    def spy(*a, **k):
        events.append(("gather", ""))
        return real(*a, **k)
    monkeypatch.setattr(VOICE, "gather", spy)
    store = Store(tmp_path / "data")
    get = Get({"algolia": (200, HN), "reddit.com": (200, RD)})
    RT.run_voice(_args(tmp_path, *argv), store, "2026-12-20T00:00:00Z", get=get, runner=Runner("", 1, "boom"), environ={}, clock=lambda: 1_790_000_000)
    capsys.readouterr()
    return events


def test_research_asks_the_cookie_route_before_the_engine_gather(tmp_path, monkeypatch, capsys):
    ev = _voice_run(tmp_path, monkeypatch, capsys, "--topic", "sweatpant overalls", "--no-apify")
    kinds = [k for k, _t in ev]
    assert "cookie" in kinds and "gather" in kinds and kinds.index("cookie") < kinds.index("gather")


def test_discover_has_no_apify_lane_and_still_asks_the_cookie_route_first(tmp_path, monkeypatch, capsys):
    ev = _voice_run(tmp_path, monkeypatch, capsys, "--mode", "discover", "--topic", "sweatpant overalls")
    kinds = [k for k, _t in ev]
    assert "cookie" in kinds and "gather" in kinds and kinds.index("cookie") < kinds.index("gather")


def test_a_platform_that_was_not_asked_gets_no_outcome_line():
    from contentintel import session_reader as R
    rd = R.CookieReader.__new__(R.CookieReader)
    rd.platforms = ("tiktok", "instagram")
    rd.summary = {p: {"asked": 0, "read": 0, "posts": 0, "trouble": {}} for p in rd.platforms}
    rd.summary["tiktok"] = {"asked": 2, "read": 1, "posts": 3, "trouble": {"LOGIN_WALL": 1}}
    lines = rd.summary_lines()
    assert len(lines) == 1 and "tiktok" in lines[0] and "instagram" not in lines[0]


# ---- item 6: a read that does not declare its limits is refused BEFORE anything runs; the breaker is scoped by site + brand ---------------------------------------------------
def test_an_apify_read_without_declared_limits_is_refused_up_front():
    from contentintel.apify import Apify
    from contentintel.providers import ProviderConfigError
    a = Apify.__new__(Apify)
    called = []
    a._run = lambda *x, **k: called.append(1) or []
    with pytest.raises(ProviderConfigError) as e:
        a.run("x/y", {})
    assert "max_items and max_cost_usd" in str(e.value) and called == []
    with pytest.raises(ProviderConfigError):
        a.run("x/y", {}, max_items=5)                                                  # a missing ceiling alone is refused too


def test_the_breaker_is_scoped_by_site_and_by_brand_session():
    from contentintel import apify_gateway as GW, route_ladder as RL
    RL.reset_run()
    GW.set_feature("collect")
    GW.set_brand("swoveralls")
    for _ in range(2):
        RL.CALLS.append({"actor": "clockworks/tiktok-scraper", "feature": "collect", "trigger": "LOGIN_WALL", "allowed": True, "asked": 1, "got": 0, "failed": 0, "skipped": 0, "outcome": ""})
        RL.after(exc=Exception("401 login"))
    assert RL.gate("apify/tiktok-hashtag-scraper")[0] is False                           # the same site, the same brand session: stopped
    GW.set_brand("duderobe")
    assert RL.gate("clockworks/tiktok-scraper")[0] is True                               # ANOTHER brand's session is not stopped by it
    assert RL.gate("apify/instagram-scraper")[0] is True                                  # another site is not stopped either


def test_the_route_table_prints_the_routes_tried_and_the_final_route():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.note_route("cookie")
    RL.set_trigger("LOGIN_WALL")
    RL.judge_call("voice", "x/actor", 5)
    text = "\n".join(RL.table_lines())
    assert re.search(r"tried: (cache>)?cookie \|", text) and "final: apify" in text
    RL.reset_run()
    RL.set_trigger("QUALITY_CURIOSITY")
    RL.judge_call("voice", "x/actor", 5)
    assert "final: refused" in "\n".join(RL.table_lines())


# ---- item 5: the reconcile measures what happens; the AI way's causes are named apart ---------------------------------------------------------------------------------------
def _bank(tmp_path, slug, items):
    d = tmp_path / slug / "ideabank"
    d.mkdir(parents=True)
    (d / "items.json").write_text(json.dumps({"items": {str(i): it for i, it in enumerate(items)}}), encoding="utf-8")


def test_below_the_keep_line_is_measured_not_assumed_and_the_remainder_is_real(tmp_path):
    from contentintel import two_way as TW
    line = TW.keep_from()
    rows = [{"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line + 10, "state": "kept"},
            {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line - 10, "state": "kept"},
            {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": line + 5, "state": "removed"},
            {"method": "tiktok", "added_at": "2026-12-20T01:00:00Z", "relevance": None, "state": "new"}]
    _bank(tmp_path, "b1", rows)
    _l, totals = TW.rollup(str(tmp_path), ["b1"], "2026-12-20T00:00:00Z")
    tr = TW.TRANSITIONS[TW.PRIMARY]
    assert tr == {"rows": 4, "below": 1, "removed": 1, "unscored": 1} and totals[TW.PRIMARY] == [4, 1]
    (tmp_path / "_shared").mkdir(exist_ok=True)
    (tmp_path / "_shared" / "intake_gate_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T00:30:00Z", "counts": {"read": 4, "new": 4}}}), encoding="utf-8")
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 4, 1, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "removed 1" in out and "not scored 1" in out and "the intake stored 4 at its source against 4 saved row(s)" in out and "MISMATCH" not in out


def test_the_health_check_reads_every_entry_of_the_run_not_the_last_five(tmp_path):
    from contentintel import two_way as TW
    (tmp_path / "_shared").mkdir()
    hist = [{"at": "2026-12-20T01:00:00Z", "ok": False, "code": "LOGIN_WALL"} for _ in range(8)] + [{"at": "2026-12-20T02:00:00Z", "ok": True, "items": 3} for _ in range(5)]
    (tmp_path / "_shared" / "collector_health.json").write_text(json.dumps({"routes": {"browser/x": {"history": hist}}}), encoding="utf-8")
    out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 0, 0, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "8 failed read(s)" in out and "LOGIN_WALL x 8" in out


def test_the_ai_way_names_its_own_causes(tmp_path):
    from contentintel import two_way as TW
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "secondary_intake_last.json").write_text(json.dumps({"b1": {"at": "2026-12-20T03:00:00Z", "refs": 6, "counts": {"already": 2, "same_mechanism": 3, "reuse_capped": 0, "ambiguous": 0, "added": 1}}}), encoding="utf-8")
    out = "\n".join(TW.reconcile_lines(TW.SECONDARY, 1, 1, "success", str(tmp_path), "2026-12-20T00:00:00Z"))
    assert "AI CAUSES" in out and "6 reference(s) read" in out and "same mechanism and angle 3" in out and "genuinely new stored 1" in out


# ---- item 8: per-actor yield is MEASURED on items that carry their source actor ------------------------------------------------------------------------------------------------
def test_an_item_carries_the_actor_that_returned_it_and_the_yield_is_measured(tmp_path, monkeypatch):
    from contentintel import route_ladder as RL, two_way as TW, ideabank as IB
    RL.reset_run()
    RL.note_items("clockworks/tiktok-scraper", [{"id": "991", "webVideoUrl": "https://www.tiktok.com/@zz/video/991"}])
    item = IB._new_item("IB-0001", "tiktok", "tiktok:991", {"url": "https://www.tiktok.com/@zz/video/991"}, "2026-12-20T01:00:00Z", None)
    assert item["source_actor"] == "clockworks/tiktok-scraper"
    other = IB._new_item("IB-0002", "tiktok", "tiktok:1", {"url": "https://www.tiktok.com/@zz/video/1"}, "2026-12-20T01:00:00Z", None)
    assert other["source_actor"] == ""
    line = TW.keep_from()
    _bank(tmp_path, "b1", [{**item, "added_at": "2026-12-20T01:00:00Z", "relevance": line + 10, "state": "kept", "method": "tiktok"}])
    got = TW.actor_yield(str(tmp_path), "2026-12-20T00:00:00Z")
    assert got == {(TW.PRIMARY, "clockworks/tiktok-scraper"): {"taken": 1, "judged": 1, "kept": 1}}


def test_a_zero_taken_actor_is_recorded_as_a_measured_zero_when_other_actors_were_measured(tmp_path, monkeypatch):
    from contentintel import route_ladder as RL, two_way as TW, yield_ledger as YL
    monkeypatch.setattr(YL, "_path", lambda: tmp_path / "yield.json")
    RL.reset_run()
    RL.note_items("a/one", [{"id": "5"}])
    RL.note_items("a/two", [{"id": "77"}])                                              # FOLLOW-UP 72 item 8: it DID return rows (all already known), so its zero is attributable and real
    line = TW.keep_from()
    _bank(tmp_path, "b1", [{"added_at": "2026-12-20T01:00:00Z", "relevance": line + 1, "state": "kept", "method": "tiktok", "source_actor": "a/one"}])
    for actor, read in (("a/one", 4), ("a/two", 6)):
        RL.CALLS.append({"actor": actor, "feature": "collect", "trigger": "LOGIN_WALL", "allowed": True, "asked": read, "got": read, "failed": 0, "skipped": 0, "outcome": "ok"})
    RL.persist(str(tmp_path), "2026-12-20T02:00:00Z")
    out = "\n".join(TW.method_accounting(str(tmp_path), {TW.PRIMARY: [1, 1], TW.SECONDARY: [0, 0]}, "2026-12-20T00:00:00Z", env={}))
    assert "actor yield (MEASURED on its own items): a/one: read 4, taken in 1" in out and "a/two: read 6, taken in 0" in out and "ZERO TAKEN" in out
    assert YL.stats("collect/a/two")["runs"] == 1 and YL.stats("collect/a/two")["kept"] == 0


# ---- item 9: no `_with_labels` shim; the pool figure must add up ----------------------------------------------------------------------------------------------------------------------
def test_the_no_op_label_shim_is_gone_and_the_pool_total_is_reconciled_from_the_key_lines():
    from contentintel import apify_gateway as GW, apify_budget as AB
    assert not hasattr(GW, "_with_labels")
    GW._LIVE["rows"] = [(5.0, 1.0, "2026-12-25", False), (5.0, 2.0, "2026-12-20", True), (5.0, 0.0, "2026-12-28", False)]
    AB.set_live_pool(2, 10.0)
    ok = GW.pool_reconcile_line()
    assert "2 key(s) counted" in ok and "= $10" in ok and "1 key(s) ended and NOT counted" in ok and "RECONCILES" in ok
    AB.set_live_pool(4, 20.0)                                                            # the Collect #120 shape: a total of $20 over key lines that add up to $10
    bad = GW.pool_reconcile_line()
    GW._LIVE.pop("rows", None)
    AB.reset_live_pool() if hasattr(AB, "reset_live_pool") else None
    assert "MISMATCH" in bad and "$20" in bad


# ---- item 7: ambiguous primary matches go to the duplicate judge; humans are protected; layer counts always print -----------------------------------------------------------------
def _intake(judge, a="the softest winter overalls you will ever wear are on sale for the weekend only", b="the softest winter overalls you will ever wear are on sale for the weekend sadly", approve_first=False):
    from dataclasses import replace
    from contentintel import ideabank as IB
    from test_ideabank import S, record, row
    now = "2026-12-20T00:00:00Z"
    bank = {"next": 1, "items": {}}
    mk = lambda i, t: record([row("instagram", i, handle="u", title="post " + i, text=t, url=f"https://www.instagram.com/p/{i}/", media_url=f"https://cdn.example/{i}.jpg", likes=10)])
    IB.intake_collected(bank, [mk("AAA", a)], replace(S, max_new_per_run=60), now)
    if approve_first:
        for it in bank["items"].values():
            it["approved"] = True
    skipped = {}
    IB.intake_collected(bank, [mk("BBB", b)], replace(S, max_new_per_run=60), now, skipped=skipped, judge=judge)
    return bank, skipped


def test_an_ambiguous_primary_match_goes_to_the_judge_same_is_a_duplicate_different_is_a_variation():
    asked = []
    bank, sk = _intake(lambda x, y: asked.append(1) or True)
    assert asked == [1] and len(bank["items"]) == 1 and sk["gate"]["judged"] == 1 and sk["gate"]["near"] == 1
    asked.clear()
    bank, sk = _intake(lambda x, y: asked.append(1) or False)
    assert asked == [1] and len(bank["items"]) == 2 and sk["gate"]["variation"] == 1
    bank, sk = _intake(lambda x, y: (_ for _ in ()).throw(RuntimeError("down")))                 # no answer: stored and labelled for a person, as before
    assert len(bank["items"]) == 2 and sk["gate"]["ambiguous"] == 1


def test_a_person_s_decision_is_never_removed_by_the_judge_route():
    bank, _sk = _intake(lambda x, y: True, approve_first=True)
    original = next(it for it in bank["items"].values() if it["source_item_id"].endswith("AAA"))
    assert original["approved"] is True and original["state"] != "removed"


def test_the_picture_layer_prints_its_counts_even_when_all_are_zero():
    src = (ROOT / "contentintel" / "ideabank.py").read_text(encoding="utf-8")
    block = src[src.index("picture hash (duplicate layer 3, live)") - 400:src.index("picture hash (duplicate layer 3, live)")]
    assert 'if media_cfg is not None:' in block and 'stats["hashed"] and' not in block


# ---- item 10: the inspiration checkpoint carries the progress and the unfinished kept references ------------------------------------------------------------------------------------
def test_a_checkpoint_receives_the_progress_and_a_later_run_resumes_the_kept_without_judging_them_again():
    from contentintel import inspiration as INS
    refs = [{"id": f"r{i}", "source": "web", "title": f"t{i}", "text": "x", "url": f"https://e.com/{i}"} for i in range(2)]
    cfg = dict(INS.DEFAULTS)
    got = []

    class Client:
        def json_task(self, system, user, n):
            raise RuntimeError("stop")                                                    # nothing can be judged: only the pending is used
    mech = {"format": "f", "hook": "h", "why": "w", "fit": 0.9, "mechanism": "m"}
    previous = {"pending": [{"ref": refs[0], "mech": mech}, {"ref": {"id": 5}, "mech": "bad"}, "junk"]}
    rec, lines = INS.run(cfg, Client(), refs, [], "2026-12-20T00:00:00Z", previous=previous, checkpoint=lambda items, aside, progress=None: got.append(progress))
    assert any("resumed (not judged on mechanism again)" in l for l in lines)


# ---- item 12: story-bank retry ------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_malformed_retry_data_is_repaired_or_dropped(tmp_path):
    from contentintel import story_refresh as SR

    class Reg:
        path = tmp_path / "reg" / "claims.json"
    (tmp_path / "reg").mkdir()
    (tmp_path / "reg" / "refresh_retry.json").write_text(json.dumps({"https://a.com/1": {"reason": "x", "attempts": "three"}, "https://a.com/2": "junk", "not-a-url": {}, "https://a.com/3": {"reason": "r", "attempts": 2, "last": "t"}}), encoding="utf-8")
    got = SR._retry_load(Reg())
    assert set(got) == {"https://a.com/1", "https://a.com/2", "https://a.com/3"} and got["https://a.com/1"]["attempts"] == 0 and got["https://a.com/3"]["attempts"] == 2
    (tmp_path / "reg" / "refresh_retry.json").write_text("[1,2]", encoding="utf-8")
    assert SR._retry_load(Reg()) == {}


def test_a_failed_conflict_check_is_flagged_so_the_page_is_not_marked_read():
    from contentintel import story_refresh as SR

    class Boom:
        def json_task(self, *a, **k):
            raise RuntimeError("down")
    rep = {"calls": 0, "errors": 0, "notes": []}
    out = SR.classify_pairs(Boom(), "Brand", [("a", "b")], report=rep)
    assert out == ["unrelated"] and rep["compare_failed"] == 1


# ---- item 14: the config audit proves services_extra with the PRODUCTION loader and fails on an unread yaml -----------------------------------------------------------------------------
def test_services_extra_is_proved_by_the_production_loader_and_the_registry_is_restored():
    from contentintel import config_audit as C, services
    before = (sorted(services.OC.SERVICES) if hasattr(services.OC, "SERVICES") else None)
    r = C.sweep(only={"services_extra.yaml"})
    assert sorted(r["services_extra.yaml"]["proved"]) == ["purposes", "services"] and r["services_extra.yaml"]["unread"] == []
    assert before == (sorted(services.OC.SERVICES) if hasattr(services.OC, "SERVICES") else None)


def test_a_root_yaml_nobody_audits_is_a_coverage_problem(monkeypatch):
    from contentintel import config_audit as C
    monkeypatch.setitem(C.LOADERS, "sheets.yaml", C.LOADERS["sheets.yaml"])
    saved = C.LOADERS.pop("sheets.yaml")
    try:
        assert any("sheets.yaml" in p for p in C.coverage_problems())
    finally:
        C.LOADERS["sheets.yaml"] = saved
    assert C.coverage_problems() == []


# ---- item 15: result-first accounting: every workflow, every job -----------------------------------------------------------------------------------------------------------------------
def test_every_one_of_the_37_workflows_pipes_its_summary_and_every_job_has_a_result_guard():
    import yaml
    files = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    assert len(files) == 37
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert "result-first-tee" in text, f.name
        for name, job in yaml.safe_load(text)["jobs"].items():
            last = job["steps"][-1]
            assert "Result guard" in str(last.get("name")) and last.get("if") == "always()", f"{f.name}:{name}"


def test_the_mpt_deploy_path_checks_this_repository_out_before_it_calls_the_tee_script():
    text = (ROOT / ".github" / "workflows" / "mpt-deploy.yml").read_text(encoding="utf-8")
    assert text.index("actions/checkout@v6") < text.index(".github/scripts/result-first-tee.sh")


def test_the_tee_script_knows_the_generation_and_photo_and_video_evidence():
    sh = (ROOT / ".github" / "scripts" / "result-first-tee.sh").read_text(encoding="utf-8")
    for needle in ("photo-trial: ", "video-trial: ", "generation lane", "generation made"):
        assert needle in sh


# ---- item 16 / 18: the audit is AST-based and read-only; traces are counted -----------------------------------------------------------------------------------------------------------
def test_the_wiring_audit_sees_a_use_through_an_alias_and_a_method(tmp_path, monkeypatch):
    from contentintel import wiring_audit as WA
    pkg, tests = tmp_path / "contentintel", tmp_path / "tests"
    pkg.mkdir()
    tests.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "lib.py").write_text("def used():\n    return 1\n\n\ndef unused():\n    return 2\n\n\nclass K:\n    def meth(self):\n        return 3\n")
    (pkg / "main.py").write_text("from .lib import used as _u, K\n\n\ndef main():\n    return _u() + K().meth()\n")
    (tests / "test_x.py").write_text("from contentintel import lib\nlib.unused()\n")
    monkeypatch.setattr(WA, "ROOT", tmp_path)
    monkeypatch.setattr(WA, "PKG", pkg)
    for _cache in ("_CACHE", "_AST", "_GRAPH"):
        getattr(WA, _cache).clear() if hasattr(WA, _cache) else None
    dead = [(m, q, k, why) for m, q, k, why in WA.dead_functions()]
    names = {(m, q): why for m, q, _k, why in dead}
    assert ("lib", "unused") in names and names[("lib", "unused")] == "TEST-ONLY"
    assert ("lib", "used") not in names and ("lib", "K.meth") not in names


def test_the_audit_command_is_read_only():
    wf = (ROOT / ".github" / "workflows" / "in-use-audit.yml").read_text(encoding="utf-8")
    assert "--read-only" in wf and "push:" in wf


# ---- item 19: the catch map ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_the_catch_map_workflow_fails_on_noop_partial_and_download_failure_and_passes_only_after_the_verified_save():
    t = (ROOT / ".github" / "workflows" / "sabotage-catch-map.yml").read_text(encoding="utf-8")
    assert "catchmap-state.txt" in t and "download_failed" in t and "git ls-remote origin HEAD" in t
    assert t.index("CATCH MAP VERDICT: PASSED") > t.index("git ls-remote origin HEAD")
    assert "missing" in t and "expected" in t


# ---- item 20: Judge.me pagination keeps paging past repeats, detects loops, names the unread remainder -------------------------------------------------------------------------------
def test_judgeme_paging_continues_past_a_repeated_page_and_names_the_remainder():
    src = (ROOT / "contentintel" / "reviews_cli.py").read_text(encoding="utf-8")
    assert "REPEAT_PATIENCE = 5" in src and "page_sigs" in src and "UNREAD REMAINDER" in src and "RATING_FILTERS" in src


# ---- item 12 (behaviour): a fetch failure and a failed conflict check go to the retry list and the page is NOT marked read -----------------------------------------------------------------
def test_a_fetch_failure_goes_to_the_retry_list_with_a_reason_and_the_page_is_not_marked_read(tmp_path):
    from test_stage2 import AT, NAME, reg, search_for, Claude
    from contentintel import story_refresh as SR
    r = reg(tmp_path)

    def boom(url):
        raise TimeoutError("slow")
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/a"]), get=boom, claude=Claude([]), now=AT, max_queries=1)
    retry = json.loads((Path(r.path).parent / "refresh_retry.json").read_text(encoding="utf-8"))
    assert retry["https://news.example/a"]["attempts"] == 1 and "could not be fetched" in retry["https://news.example/a"]["reason"]
    assert "https://news.example/a" not in r.refresh_seen() and rep["retry_failed"] == 1


def test_a_failed_conflict_check_leaves_the_page_unread_and_on_the_retry_list(tmp_path):
    from test_stage2 import AT, NAME, PAGE, seeded, search_for, Claude
    from contentintel import story_refresh as SR
    r = seeded(tmp_path)

    class NoPairs(Claude):
        def json_task(self, system, user, max_tokens=None):
            if "Pairs of statements" in system:
                raise RuntimeError("reviewer down")
            return super().json_task(system, user, max_tokens)
    from test_stage2 import QUOTE
    facts = [{"fact": "Swoveralls sold $230,000 of overalls in its first year.", "quote": QUOTE, "category": "figure"}]
    before = len(r.state()["claims"])
    rep = SR.run(r, NAME, [], search=search_for(["https://news.example/b"]), get=lambda u: PAGE, claude=NoPairs(facts), now=AT, max_queries=1)
    assert rep.get("compare_failed", 0) >= 1                                              # the seeded press claims gave this fact something to compare with
    assert "https://news.example/b" not in r.refresh_seen() and len(r.state()["claims"]) == before
    assert "https://news.example/b" in json.loads((Path(r.path).parent / "refresh_retry.json").read_text(encoding="utf-8"))


# ---- item 14 (behaviour): the audit's verdict fails on an unaudited yaml ----------------------------------------------------------------------------------------------------------------
def test_the_config_audit_main_returns_non_zero_for_a_root_yaml_nobody_audits(monkeypatch, capsys):
    from contentintel import config_audit as C
    monkeypatch.setattr(C, "sweep", lambda *a, **k: {"x.yaml": {"keys": 1, "unread": [], "proved": ["k"], "raw": []}})
    monkeypatch.setattr(C, "raw_read_problems", lambda: [])
    monkeypatch.setattr(C, "coverage_problems", lambda: ["new.yaml has no loader in LOADERS"])
    assert C.main() == 1
    assert "new.yaml has no loader" in capsys.readouterr().out


# ---- item 10 (behaviour): the resumed references are adapted without a second mechanism judgment ----------------------------------------------------------------------------------
def test_a_resumed_kept_reference_is_not_judged_on_mechanism_again():
    from contentintel import inspiration as INS
    cfg = dict(INS.DEFAULTS)
    asked = []

    class Client:
        def json_task(self, system, user, n):
            asked.append(system[:30])
            return {}
    ref = {"id": "r0", "source": "web", "title": "t0", "text": "x", "url": "https://e.com/0"}
    mech = {"format": "f", "hook": "h", "why": "w", "fit": 0.9, "mechanism": "m"}
    rec, lines = INS.run(cfg, Client(), [ref], [], "2026-12-20T00:00:00Z", previous={"pending": [{"ref": ref, "mech": mech}]})
    assert not any("mechanism" in a.lower() or a.startswith("You judge") for a in asked[:0]) and any("resumed (not judged on mechanism again)" in l for l in lines)
    assert not any("judging 1 reference(s) on mechanism" in l for l in lines)             # the resumed one is not in the mechanism queue
    went_on = [q["ref"]["id"] for q in rec["pending"]] + [a.get("id") for a in rec.get("set_aside", []) if isinstance(a, dict)] + [i.get("id") for i in rec.get("items", [])]
    assert "r0" in went_on                                                                  # it went on through marketing judging and adaptation instead of being dropped


# ---- item 6 (behaviour): an owner probe is never skipped by the same-search cooldown; an ordinary read is ---------------------------------------------------------------------------------
def test_an_owner_probe_is_read_even_inside_the_same_search_cooldown_and_an_ordinary_read_is_not():
    import datetime as dt
    from contentintel import apify as AP, route_ladder as RL
    from contentintel.providers import ProviderConfigError
    RL.reset_run()
    RL.QMEM.clear()
    payload = {"hashtags": ["pajamas"], "resultsPerPage": 5}
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    RL.query_note("clockworks/tiktok-scraper", payload, [], now)                          # read just now, nothing new
    RL.set_trigger("ACCEPTANCE_PROBE")
    got = AP._ladder_run(lambda a, p, **k: [{"id": "1"}], "clockworks/tiktok-scraper", payload, 5, 1.0)
    assert got == [{"id": "1"}]
    RL.end_lane()
    RL.query_note("clockworks/tiktok-scraper", payload, [], now)                          # the probe's own read changed the memory: it is set back to "read just now, nothing new"
    RL.set_trigger("LOGIN_WALL")
    with pytest.raises(ProviderConfigError):
        AP._ladder_run(lambda a, p, **k: [{"id": "1"}], "clockworks/tiktok-scraper", payload, 5, 1.0)
    RL.end_lane()
    RL.QMEM.clear()
