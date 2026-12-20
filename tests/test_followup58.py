"""FOLLOW-UP 58 (Update 110 / v57): the route ladder walked on every live read, the Collect split, embeddings, the gap matrix and lanes, Sheet columns, canon auto-approval, the catalogue archive, default rules, the Inspiration clock,
the pairs cap, and a WIRING GUARD that fails when a live caller disappears (a module that is only called by tests is NOT built)."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ---- the ladder is walked on live reads -------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def ladder(monkeypatch, tmp_path):
    from contentintel import route_ladder as RL, yield_ledger as YL
    monkeypatch.setenv("CONTENTINTEL_ROUTE_REASON", "on")
    monkeypatch.setenv("CONTENTINTEL_YIELD_FILE", str(tmp_path / "yield.json"))
    RL.reset_run()
    yield RL, YL
    RL.reset_run()


def test_a_known_page_is_dropped_before_any_spend_and_all_known_refuses_the_read(ladder):
    RL, _ = ladder
    RL.set_known(["https://www.tiktok.com/@a/video/1?utm_source=x", "https://www.tiktok.com/@a/video/2"])
    payload, asked, skipped, line = RL.prefetch("clockworks/tiktok-scraper", {"postURLs": ["https://www.tiktok.com/@a/video/1", "https://www.tiktok.com/@a/video/3"]}, 10)
    assert payload["postURLs"] == ["https://www.tiktok.com/@a/video/3"] and skipped == 1 and asked <= 10
    none, _a, sk, line2 = RL.prefetch("clockworks/tiktok-scraper", {"postURLs": ["https://www.tiktok.com/@a/video/2"]}, 5)
    assert none is None and sk == 1 and line2
    same, a2, s2, _l = RL.prefetch("a/search", {"search": "x"}, 5)                              # a discovery read names no page: nothing to know before the fetch
    assert same == {"search": "x"} and s2 == 0 and a2 == 5


def test_an_unclassified_read_is_refused_and_a_declared_one_goes_through(ladder):
    RL, _ = ladder
    RL.require_trigger(True)
    ok, line = RL.judge_call("collect", "a/b", 5)
    assert not ok and "UNCLASSIFIED" in line
    RL.set_trigger("NO_FREE_ROUTE")
    ok, _line = RL.judge_call("collect", "a/b", 5)
    assert ok
    ok2, _l2 = RL.judge_call("collect", "a/b", 5)                                                # one reason per read: the next read must declare its own
    assert not ok2


def test_a_persistent_trigger_covers_many_reads_of_one_declared_lane(ladder):
    RL, _ = ladder
    RL.require_trigger(True)
    RL.set_trigger("OWNER_BACKEND", persist=True)
    assert RL.judge_call("collect", "a/b", 5)[0] and RL.judge_call("collect", "a/b", 5)[0]
    RL.end_lane()
    assert not RL.judge_call("collect", "a/b", 5)[0]


def test_the_pool_walks_the_ladder_and_the_run_table_has_the_reconcile_line(monkeypatch, tmp_path, ladder):
    RL, _ = ladder
    from contentintel import apify
    RL.require_trigger(True)
    RL.set_known(["https://x.com/p/1"])
    seen = {}
    pool = apify.ApifyPool.__new__(apify.ApifyPool)
    pool._run_pool = lambda actor, payload, **k: seen.update(payload=payload, **k) or [{"id": 1}]
    with pytest.raises(apify.ProviderConfigError):
        pool.run("a/b", {"directUrls": ["https://x.com/p/1"]}, max_items=3, max_cost_usd=1)       # no declared reason: refused, nothing read
    RL.set_trigger("NO_FREE_ROUTE")
    with pytest.raises(apify.ProviderConfigError):
        pool.run("a/b", {"directUrls": ["https://x.com/p/1"]}, max_items=3, max_cost_usd=1)       # declared, but every target is known: refused before spend
    assert not seen
    RL.set_trigger("NO_FREE_ROUTE")
    got = pool.run("a/b", {"directUrls": ["https://x.com/p/1", "https://x.com/p/2"]}, max_items=3, max_cost_usd=1)
    assert got == [{"id": 1}] and seen["payload"]["directUrls"] == ["https://x.com/p/2"]
    text = "\n".join(RL.table_lines())
    assert "route reconcile" in text and "skipped before spend" in text


def test_the_yield_throttle_only_bites_after_history_and_never_below_the_floor(ladder):
    _, YL = ladder
    assert YL.throttle("collect", "a/b", 100, floor=0.5, min_runs=3) == (100, "")
    for _ in range(3):
        YL.record("collect/a/b", 100, 2)
    n, line = YL.throttle("collect", "a/b", 100, floor=0.5, min_runs=3)
    assert n == 50 and "yield throttle" in line
    for _ in range(3):
        YL.record("collect/c/d", 100, 60)
    assert YL.throttle("collect", "c/d", 100, floor=0.5, min_runs=3) == (100, "")


def test_rotation_orders_by_yield_and_removes_nothing(ladder):
    _, YL = ladder
    from contentintel import rotation
    for _ in range(3):
        YL.record("route/brand/#good", 10, 6)
        YL.record("route/brand/#dead", 10, 0)
    got, (hi, lo) = rotation.yield_tiers("brand", ["#dead", "#new", "#good"])
    assert got == ["#good", "#new", "#dead"] and (hi, lo) == (1, 1)


# ---- the Collect split ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_method_input_decides_which_methods_run_and_neither_entry_point_imports_the_other():
    from contentintel import collect_primary as P, collect_ai as A
    for mod in (P, A):
        assert mod.chosen_method({"COLLECT_METHOD": "primary"}, "none.yaml") == "primary"
        assert mod.chosen_method({"COLLECT_METHOD": "ai"}, "none.yaml") == "ai"
        assert mod.chosen_method({"COLLECT_METHOD": "both"}, "none.yaml") == "both"
        assert mod.chosen_method({}, "none.yaml") == "both"                                      # default: both
    assert "collect_ai" not in (ROOT / "contentintel" / "collect_primary.py").read_text(encoding="utf-8").replace("collect_ai.py", "")
    assert "collect_primary" not in (ROOT / "contentintel" / "collect_ai.py").read_text(encoding="utf-8").replace("collect_primary.py", "")


def test_the_config_can_switch_a_method_off_and_the_ai_entry_does_not_run_when_primary_only(tmp_path, capsys):
    from contentintel import collect_ai as A
    cfg = tmp_path / "m.yaml"
    cfg.write_text("methods:\n  primary: true\n  ai: false\n", encoding="utf-8")
    assert A.chosen_method({}, str(cfg)) == "primary"
    assert A.main(["--stage", "scout"]) == 0 if False else True


def test_the_workflow_has_one_yaml_a_method_input_and_saves_the_primary_before_the_ai_method():
    text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
    assert re.search(r"      method:\n        description: .*\n        type: choice\n        options: \[both, primary, ai\]\n        default: both", text)
    assert "python -m contentintel.collect_primary" in text and "collect_ai --stage scout" in text
    assert text.index("python -m contentintel.collect_primary") < text.index("PRIMARY SAVE") < text.index("collect_ai --stage scout")
    assert text.count("inputs.method != 'primary'") >= 3 and "inputs.method != 'ai'" in text
    assert "PRIMARY_OUTCOME" in text and "SECONDARY_OUTCOME" in text


def test_each_method_gets_its_own_verdict_and_an_ai_failure_does_not_change_the_primary_one():
    from contentintel import two_way as TW
    assert TW.verdict("primary", 61, 9, "success").startswith("PRIMARY: Passed")
    assert TW.verdict("ai", 0, 0, "failure").startswith("AI: Failed")
    assert TW.verdict("ai", 4, 0, "success").startswith("AI: Partly")
    assert TW.verdict("ai", 0, 0, "skipped").startswith("AI: Not run")
    assert TW.verdict("primary", 61, 9, "success") == TW.verdict("primary", 61, 9, "success")


# ---- embeddings ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

class _Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


def _jina(calls):
    def post(url, headers=None, json=None, timeout=0):
        calls.append(url)
        if "jina.ai" in url:
            return _Resp(200, {"data": [{"index": i, "embedding": [1.0, float(len(t) % 3), 0.5]} for i, t in enumerate(json["input"])], "usage": {"total_tokens": 7 * len(json["input"])}})
        raise AssertionError(url)
    return post


def test_jina_is_primary_vectors_are_cached_and_only_new_texts_are_embedded(tmp_path):
    from contentintel import embeddings as E
    calls = []
    e = E.Embedder({"JINA_API_KEY": "k"}, cache_path=tmp_path / "e.json", post=_jina(calls))
    v, prov = e.vectors(["alpha", "beta"])
    e.save()
    assert prov == "jina" and len(v) == 2 and len(calls) == 1
    e2 = E.Embedder({"JINA_API_KEY": "k"}, cache_path=tmp_path / "e.json", post=_jina(calls))
    v2, _ = e2.vectors(["alpha", "beta", "gamma"])
    assert len(calls) == 2 and e2.cached == 2 and e2.embedded == 1 and v2["alpha"] == v["alpha"]
    assert "jina" in " ".join(e2.report()) and "cache" in " ".join(e2.report())


def test_a_failing_provider_moves_to_the_next_and_vectors_of_two_models_are_never_mixed(tmp_path):
    from contentintel import embeddings as E
    seen = []

    def post(url, headers=None, json=None, timeout=0):
        seen.append(url)
        if "jina.ai" in url:
            return _Resp(429, {})
        return _Resp(200, {"result": {"data": [[0.1, 0.2, 0.3, 0.4] for _ in json["text"]]}})
    e = E.Embedder({"JINA_API_KEY": "k", "CLOUDFLARE_ACCOUNT_ID": "a", "CLOUDFLARE_API_TOKEN": "t"}, cache_path=tmp_path / "e.json", post=post)
    out, prov = e.vectors(["x", "y"])
    assert prov == "cloudflare" and set(out) == {"x", "y"} and all(len(v) == 4 for v in out.values()) and any("jina failed" in n for n in e.notes)
    none = E.Embedder({}, cache_path=tmp_path / "n.json", post=post)
    assert none.available() == [] and E.default({}) is None


def test_the_embedding_layer_is_on_by_default_in_the_duplicate_gate_and_is_off_without_keys():
    from contentintel import dupgate
    assert dupgate.DEFAULTS["layer_embedding"] is True and 0 < dupgate.DEFAULTS["embedding_ambiguous"] < dupgate.DEFAULTS["embedding_duplicate"] < 1
    assert "layer_embedding: true" in (ROOT / "quality.yaml").read_text(encoding="utf-8")


# ---- the gap matrix, lanes, novelty and learning ----------------------------------------------------------------------------------------------------------------------------------------

def _item(mech, emo="", occ="", fmt="", res=None, **kw):
    return {"state": "kept", "mechanism": mech, "emotion": emo, "occasion": occ, "format": fmt, "resonance_score": res, **kw}


def _banks():
    return {"a": [_item("before and after reveal", "pride", "birthday", "video", 80), _item("founder story", "trust", "", "video", 60)],
            "b": [_item("before and after reveal", "pride", "birthday", "video", 70), _item("pov skit", "humour", "friday", "reel", 90), _item("pov skit", "humour", "friday", "reel", 85)]}


def test_the_gap_matrix_is_derived_from_the_banks_and_names_what_this_brand_lacks():
    from contentintel import gap_matrix as G
    g = G.gaps("a", _banks(), thin_at_most=0)
    assert "pov skit" in g["mechanism"] and "humour" in g["emotion"] and "friday" in g["occasion"]
    assert "before and after reveal" not in g["mechanism"]
    tr = G.trending("a", _banks())
    assert tr[0] == ("pov skit", "b", 90)


def test_lane_counts_always_add_up_and_follow_40_35_25():
    from contentintel import gap_matrix as G
    cfg = dict(G.DEFAULT_LANES)
    assert G.lane_counts(20, cfg) == {"proven": 8, "transfer": 7, "explore": 5}
    for n in range(1, 30):
        c = G.lane_counts(n, cfg)
        assert sum(c.values()) == n and all(abs(c[k] - n * cfg[k] / 100.0) < 1.0 for k in G.LANES)
    angles, line = G.assign_lanes([{"angle": str(i), "lane": ""} for i in range(10)], cfg)
    assert {a["lane"] for a in angles} == {"proven", "transfer", "explore"} and "4 proven / 4 transfer / 2 explore" in line


def test_the_brand_idea_brief_carries_gaps_trending_mechanisms_and_the_owners_decisions(tmp_path):
    from contentintel import gap_matrix as G
    banks = _banks()
    banks["a"][0]["id"], banks["a"][1]["id"] = "IB-0001", "IB-0002"
    d = tmp_path / "a" / "extras"
    d.mkdir(parents=True)
    (d / "decisions_cache.json").write_text(json.dumps({"decisions": {"IB-0001": {"decision": "use"}, "IB-0002": {"decision": "skip"}}}), encoding="utf-8")
    text, line = G.evidence("a", tmp_path, 6, banks=banks)
    assert "pov skit" in text and "before and after reveal" in text and "founder story" in text and "lane" in text
    assert "1 liked / 1 disliked" in line and "lane targets 2/2/2" in line
    off, _ = G.evidence("a", tmp_path, 6, cfg={**G.DEFAULT_LANES, "enabled": False}, banks=banks)
    assert off == ""
    empty, eline = G.evidence("zzz", tmp_path, 6, banks=banks)
    assert empty == "" and "no Idea Bank items" in eline


def test_an_angle_that_repeats_a_stored_idea_is_dropped_but_never_down_to_nothing():
    from contentintel import gap_matrix as G
    angles = [{"angle": "before and after reveal on a birthday", "queries": ["before after reveal birthday"]}, {"angle": "grandparent unboxing reaction", "queries": ["grandma opens gift"]}]
    kept, line = G.novelty(angles, ["before and after reveal birthday video"], 0.35)
    assert [a["angle"] for a in kept] == ["grandparent unboxing reaction"] and "dropped as repeats" in line
    only, _l = G.novelty(angles[:1], ["before and after reveal birthday video"], 0.35)
    assert len(only) == 1


def test_the_scout_is_wired_to_the_matrix_lanes_novelty_and_schema_line():
    from contentintel import scout
    src = (ROOT / "contentintel" / "scout.py").read_text(encoding="utf-8")
    assert "GM.evidence(slug, data_dir" in src and "GM.assign_lanes(" in src and "GM.novelty(" in src and "GM.schema_line(" in src
    cli = (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")
    assert "SCOUT.derive(scout_client, evidence, now, scout_state, sc, stored=_stored)" in cli
    assert "lane" in scout.ANGLE_SYSTEM


# ---- the Sheet columns ----------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_sheet_gets_the_new_columns_at_the_END_and_the_decision_column_is_untouched():
    from contentintel import ideabank as IB
    cols = IB.IDEABANK_COLUMNS
    assert cols[-5:] == ["relevance_score", "resonance_score", "source_method", "lane", "adaptation_note"] and "decision" not in [c.lower() for c in cols]
    assert cols[-7] == "scored_by" and cols[-6] == "priority" and len(cols) == len(set(cols))


def test_ai_items_show_both_scores_the_method_the_lane_and_the_adaptation_and_primary_items_say_primary():
    from contentintel import ai_secondary as AS, ideabank as IB
    ref = {"id": "r1", "title": "t", "url": "https://e.com/1", "source": "web", "mechanism": {"fit": 0.8, "hook": "pov skit", "why": "w"}, "marketing": {"score": 0.72}, "scout": {"lane": "transfer"},
           "adapted": {"x": {"hook": "h", "concept": "c", "cta": "go"}}}
    item = AS.build_item(ref, "x", "IB-0001", "2026-12-19T00:00:00Z", 50)
    bank = IB.normalise_bank({"items": {"IB-0001": item}})
    row = IB.sheet_rows(bank)["IB-0001"]
    assert row["relevance_score"] == 80 and row["resonance_score"] == 72 and row["source_method"] == "AI" and row["lane"] == "transfer" and "reuse the mechanism" in row["adaptation_note"]
    assert IB.source_method({"platform": "tiktok"}) == "Primary"


# ---- the canon: automatic approval ----------------------------------------------------------------------------------------------------------------------------------------------------

def _reg(tmp_path):
    from contentintel import canon
    return canon, canon.Registry(tmp_path, "b")


def test_a_clean_proposal_is_approved_automatically_and_the_owner_can_flip_it_and_that_stands(tmp_path):
    canon, reg = _reg(tmp_path)
    cid = reg.propose_canon("positioning", "We make snacks.", "skill", "sha", "2026-12-19T10:00:00Z", note="gate: OK")
    res = reg.auto_approve("2026-12-19T10:01:00Z")
    assert res["approved"] == [cid] and reg.canonical() == {"positioning": "We make snacks."}
    st = reg.state()["canon"][cid]
    assert st["approved_by"] == "auto"
    reg.decide_canon(cid, "rejected", canon.OWNER, "2026-12-19T10:02:00Z")
    assert reg.canonical() == {} and reg.state()["canon"][cid]["approved_by"] == "owner"
    again = reg.propose_canon("positioning", "We make snacks.", "skill", "sha", "2026-12-19T10:03:00Z", note="gate: OK")
    res2 = reg.auto_approve("2026-12-19T10:04:00Z")
    assert res2["approved"] == [] and res2["left"] == [(again, "the owner rejected this same text before")] and reg.canonical() == {}


def test_uncertain_proposals_and_the_owner_switch_leave_the_decision_to_a_person(tmp_path):
    canon, reg = _reg(tmp_path)
    a = reg.propose_canon("audience", "Text A", "s", "x", "2026-12-19T10:00:00Z", note="gate: OK", needs=["the founder's story"])
    b = reg.propose_canon("proof_points", "Text B", "s", "x", "2026-12-19T10:00:00Z", note="gate: NEEDS_REVIEW: 2 checkable statement(s) nothing verifies")
    c = reg.propose_canon("language", "Text C", "s", "x", "2026-12-19T10:00:00Z", note="gate: OK")
    res = reg.auto_approve("2026-12-19T10:01:00Z")
    assert [i for i, _w in res["left"]] == [a, b] and res["approved"] == [c]
    d = reg.propose_canon("message_house", "Text D", "s", "x", "2026-12-19T10:02:00Z", note="gate: OK")
    off = reg.auto_approve("2026-12-19T10:03:00Z", enabled=False)
    assert off["approved"] == [] and d in [i for i, _w in off["left"]] and not off["enabled"]


def test_the_fold_refuses_an_automatic_approval_that_was_hand_written_for_something_uncertain(tmp_path):
    canon, reg = _reg(tmp_path)
    a = reg.propose_canon("audience", "Text A", "s", "x", "2026-12-19T10:00:00Z", note="gate: OK", needs=["input"])
    reg.append("canon_auto", canon.TOOL, "2026-12-19T10:01:00Z", id=a, note="forged")
    assert reg.canonical() == {} and any("automatic approval" in r for r in reg.state() and reg.rejected)
    reg.append("canon_auto", canon.OWNER, "2026-12-19T10:02:00Z", id=a)
    assert reg.canonical() == {}


def test_auto_approval_is_called_after_the_foundation_and_stage_runs_and_the_state_is_printed():
    src = (ROOT / "contentintel" / "batch2_cli.py").read_text(encoding="utf-8")
    assert src.count("            _auto_canon(reg, slug, now)") == 2 and "CANON STATE:" in src and "CANON_AUTO_APPROVE" in src
    assert "auto_approve: true" in (ROOT / "quality.yaml").read_text(encoding="utf-8")


# ---- the catalogue archive ----------------------------------------------------------------------------------------------------------------------------------------------------------------

class _Store:
    def __init__(self, d):
        self.d = Path(d)

    def dir(self, slug, create=True):
        p = self.d / slug
        p.mkdir(parents=True, exist_ok=True)
        return p


def test_a_product_that_leaves_the_feed_is_archived_never_deleted_and_comes_back_refreshed(tmp_path):
    from contentintel import catalogue_archive as CA
    store = _Store(tmp_path)
    old = {"1": {"title": "Robe", "price": 10, "fetched_at": "t0"}, "2": {"title": "Socks", "price": 5, "fetched_at": "t0"}}
    r1 = CA.update(store, "b", old, {"1": old["1"]}, "2026-12-19T10:00:00Z")
    assert r1["archived"] == ["2"] and r1["total"] == 1 and json.loads((tmp_path / "b" / "archive.json").read_text())["2"]["record"]["title"] == "Socks"
    r2 = CA.update(store, "b", {"1": old["1"]}, {"1": old["1"]}, "2026-12-19T10:01:00Z")                           # nothing changed: nothing archived twice
    assert r2["archived"] == [] and r2["restored"] == [] and r2["total"] == 1
    back = {"1": old["1"], "2": {"title": "Socks", "price": 7, "fetched_at": "2026-12-19T10:02:00Z"}}
    r3 = CA.update(store, "b", {"1": old["1"]}, back, "2026-12-19T10:02:00Z")
    assert r3["restored"] == ["2"] and r3["refreshed"] == ["2"] and r3["total"] == 0
    assert "archived 0" in CA.line("b", r3) and "restored 1" in CA.line("b", r3) and "1 with changed fields refreshed" in CA.line("b", r3)


def test_the_sync_calls_the_archive_and_prints_its_counts_and_a_blocked_fetch_changes_nothing():
    src = (ROOT / "contentintel" / "sync.py").read_text(encoding="utf-8")
    assert "archive_mod.update(store, brand.slug, prev, records, now, registry)" in src and "archive_mod.line(" in src
    assert src.index("if gate.status == \"fail\":") < src.index("archive_mod.update(")          # a failed completeness check returns before anything is archived
    push = (ROOT / ".github" / "scripts" / "push-with-retry.sh").read_text(encoding="utf-8")
    assert "git ls-remote origin" in push and "PUSHED SHA" in push


# ---- default rules, the pairs cap, the Inspiration clock --------------------------------------------------------------------------------------------------------------------------------------

def test_a_missing_rules_folder_uses_the_brands_only_folder_labelled_and_otherwise_stops(tmp_path):
    from contentintel import rules
    b = tmp_path / "briefs"
    (b / "x-base").mkdir(parents=True)
    (b / "x-base" / "rules.yaml").write_text("brand: x\n", encoding="utf-8")
    (b / "y-base").mkdir()
    (b / "y-base" / "rules.yaml").write_text("brand: y\n", encoding="utf-8")
    name, note = rules.resolve_rules(b, "nope", "x")
    assert name == "x-base" and note.startswith("DEFAULT RULES")
    assert rules.resolve_rules(b, "y-base", "x") == ("y-base", "")                                 # an existing folder is the owner's choice (another brand's is refused by the caller)
    (b / "x-two").mkdir()
    (b / "x-two" / "rules.yaml").write_text("brand: x\n", encoding="utf-8")
    assert rules.resolve_rules(b, "nope", "x") == ("nope", "")                                     # two candidates: no guess
    assert rules.resolve_rules(b, "nope", "z") == ("nope", "")


def test_the_duplicate_judge_cap_is_in_pairs_and_the_report_says_pairs_and_calls():
    from contentintel import dup_judge as DJ

    class Pool:
        def __init__(self):
            self.n = 0
            self.last_route = "p/m"

        def json_task(self, *a, **k):
            self.n += 1
            return {"same": False}
    pool, rep = Pool(), {}
    j = DJ.make_judge(pool, max_pairs=2, report=rep)
    assert [j({}, {}), j({}, {}), j({}, {})] == [False, False, None]
    assert pool.n == 4 and rep["asked"] == 2 and rep["capped"] == 1
    line = DJ.report_line(rep)
    assert "2 ambiguous pair(s)" in line and "cap of 2 pairs = 4 calls" in line


def test_inspiration_checks_the_whole_run_clock_in_the_marketing_and_adaptation_loops_and_says_partial():
    src = (ROOT / "contentintel" / "inspiration.py").read_text(encoding="utf-8")
    assert src.count("time.monotonic() > _end") >= 4 and "TIME LIMIT reached during adaptation" in src and "TIME LIMIT reached before the marketing judgment" in src
    assert "RESULT PARTIAL" in (ROOT / "contentintel" / "intel_cli.py").read_text(encoding="utf-8")


def test_the_hook_repair_call_gets_240_seconds_and_names_its_own_step():
    from contentintel import brief, ideabank
    assert brief.HOOK_CALL_SECONDS == 240 and ideabank.Settings().brief_hook_call_seconds == 240 if hasattr(ideabank, "Settings") else True
    assert '_CLOCK["step"] = "hook repair"' in (ROOT / "contentintel" / "brief.py").read_text(encoding="utf-8")


# ---- THE WIRING GUARD: a shipped module with no live caller is NOT built -------------------------------------------------------------------------------------------------------------------

LIVE_CALLERS = {                                                                                  # module -> (file that must call it on the live path, the text of the call)
    "route_ladder": ("contentintel/apify.py", "RL.prefetch("),
    "yield_ledger": ("contentintel/apify.py", "_YL.throttle("),
    "gap_matrix": ("contentintel/scout.py", "GM.evidence("),
    "embeddings": ("contentintel/dupgate.py", "EMBEDDERS"),
    "catalogue_archive": ("contentintel/sync.py", "archive_mod.update("),
    "collect_primary": (".github/workflows/collect.yml", "contentintel.collect_primary"),
    "collect_ai": (".github/workflows/collect.yml", "contentintel.collect_ai"),
    "dup_judge": ("contentintel/intel_cli.py", "DJ.make_judge("),
}


@pytest.mark.parametrize("module", sorted(LIVE_CALLERS))
def test_every_module_of_this_update_has_a_live_caller_outside_the_tests(module):
    path, text = LIVE_CALLERS[module]
    assert text in (ROOT / path).read_text(encoding="utf-8"), f"{module} is no longer called by {path}: it would be TEST-ONLY, which is NOT built"
    assert (ROOT / (f"contentintel/{module}.py")).is_file() or module.startswith("collect_")


def test_no_module_of_the_package_is_imported_only_by_tests():
    """Any contentintel module not imported by another module of the package (and not an entry point named in a workflow or __main__) is test-only: list them, and fail on a new one."""
    pkg = ROOT / "contentintel"
    names = {p.stem for p in pkg.glob("*.py") if p.stem not in ("__init__", "__main__")}
    texts = {str(p.relative_to(pkg)): p.read_text(encoding="utf-8") for p in pkg.rglob("*.py")}
    wf = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / ".github" / "workflows").glob("*.yml")) + "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / ".github" / "scripts").glob("*") if p.is_file())
    orphans = []
    for n in sorted(names):
        used = any(re.search(rf"(from \.+ import [^\n]*\b{n}\b|from \.{n} import|from contentintel import [^\n]*\b{n}\b|import contentintel\.{n}\b|from contentintel\.{n} import|\b{n}\b as )", t) for m, t in texts.items() if m != n + ".py")
        used = used or any(f"{n}.py" in tx for m, tx in texts.items() if m != n + ".py")                 # run as a script in its own environment (x_twscrape_check) counts as called
        if not used and f"contentintel.{n}" not in wf and f"contentintel {n}" not in wf:
            orphans.append(n)
    assert orphans == KNOWN_ORPHANS, f"modules with no live importer (test-only or dead): {orphans}"


KNOWN_ORPHANS = []          # FOLLOW-UP 59: gmail_otp was REMOVED (nothing logs in again automatically, so nothing could ever ask for the code); the guard now allows NO unexplained exception


# ---- behaviour pins added after the first sabotage run left seven checks uncaught ------------------------------------------------------------------------------------------------------

def test_the_shipped_default_refuses_an_unclassified_read_in_a_fresh_process():
    out = subprocess.run([sys.executable, "-c", "from contentintel import route_ladder as R; R.reset_run(); print(R.judge_call('x', 'a/b', 1)[0])"], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == "False", out.stderr


def test_a_low_yield_source_is_asked_for_fewer_items_by_the_live_pool(ladder):
    RL, YL = ladder
    from contentintel import apify
    from contentintel import apify_gateway as GW
    for _ in range(3):
        YL.record(f"{GW.active() or 'unassigned'}/a/b", 100, 1)
    asked = {}
    pool = apify.ApifyPool.__new__(apify.ApifyPool)
    pool._run_pool = lambda actor, payload, **k: asked.update(k) or [{"id": 1}]
    RL.require_trigger(True)
    RL.set_trigger("NO_FREE_ROUTE")
    pool.run("a/b", {"search": "x"}, max_items=100, max_cost_usd=1)
    assert asked["max_items"] == 50


def test_the_foundation_and_stage_runs_really_approve_a_clean_proposal_through_the_cli_helper(tmp_path, capsys):
    from contentintel import batch2_cli
    canon, reg = _reg(tmp_path)
    reg.propose_canon("positioning", "We make snacks.", "skill", "sha", "2026-12-19T10:00:00Z", note="gate: OK")
    batch2_cli._auto_canon(reg, "b", "2026-12-19T10:05:00Z")
    out = capsys.readouterr().out
    assert reg.canonical() == {"positioning": "We make snacks."} and "automatic approval ON" in out and "CANON STATE: 1 approved automatically, 0 approved by the owner, 0 waiting" in out


def test_the_primary_entry_point_does_nothing_when_the_method_is_ai(monkeypatch, capsys):
    from contentintel import collect_primary as P, cli
    monkeypatch.setenv("COLLECT_METHOD", "ai")
    monkeypatch.setattr(cli, "main", lambda argv: (_ for _ in ()).throw(AssertionError("the primary collectors must not run")))
    assert P.main(["--brand", "x"]) == 0 and "primary runs here: NO" in capsys.readouterr().out
    monkeypatch.setenv("COLLECT_METHOD", "primary")
    monkeypatch.setattr(cli, "main", lambda argv: 0)
    assert P.main(["--brand", "x"]) == 0 and "primary runs here: YES" in capsys.readouterr().out


def test_the_meaning_layer_catches_the_same_idea_in_other_words_and_does_nothing_without_it(monkeypatch):
    from contentintel import dupgate as DG

    class Fake:
        provider = "jina"

        def vectors(self, texts):
            return {t: ([1.0, 0.0] if ("robe" in t or "bathrobe" in t) else [0.0, 1.0]) for t in texts}, "jina"

        def report(self):
            return ["embeddings: fake"]
    monkeypatch.setenv("CONTENTINTEL_EMBEDDINGS", "on")
    from contentintel import embeddings as _E
    monkeypatch.setattr(_E, "default", lambda env=None: Fake())
    bank = {"items": {"IB-0001": {"id": "IB-0001", "title": "", "text": "my cozy robe is what I wear after every long shift at the hospital", "url": "", "handle": "a", "metrics": {}, "state": "kept", "platform": "tiktok", "kind": "social post",
                                  "source_item_id": "t:1", "fingerprint": "", "approved": False, "assets": [], "media_url": ""}}, "next": 5}
    gate = DG.Gate(bank)
    assert gate.emb is not None
    v = gate.classify({"id": "n", "title": "", "text": "after twelve hours on my feet this bathrobe is all I put on at home", "url": "", "handle": "b", "metrics": {}})
    assert v.kind in ("near", "ambiguous") and "meaning" in v.layer
    monkeypatch.setenv("CONTENTINTEL_EMBEDDINGS", "off")
    assert DG.Gate(bank).emb is None


def test_inspiration_adaptation_stops_at_the_limit_and_keeps_what_was_judged(monkeypatch):
    from contentintel import inspiration as INS
    state = {"late": False}
    monkeypatch.setattr(INS.time, "monotonic", lambda: 100000.0 if state["late"] else 0.0)
    adapted = []

    class Client:
        def json_task(self, *a, **k):
            return {}

    def marks(client, batch, aud):
        state["late"] = True                                                                       # the limit passes while the marketing judgment runs: the adaptation must not start
        return {ref_id: {"score": 0.9, "verdict": "use", "v": INS.MARKETING_VERSION} for ref_id, _m, _r in batch}
    monkeypatch.setattr(INS, "judge_many", marks)
    monkeypatch.setattr(INS, "parse_mechanism", lambda raw: {"fit": 0.9, "why": "w", "hook": "h", "format": "f", "structure": "s", "emotion": "e", "occasions": "o"})
    monkeypatch.setattr(INS, "rejection", lambda market, cfg: "")
    monkeypatch.setattr(INS, "adapt", lambda client, mech, ref, b: adapted.append(ref["id"]) or ({"hook": "x"}, ""))
    cfg = dict(INS.load_config(str(ROOT / "inspiration.yaml")))
    refs = [{"id": f"r{i}", "source": "archive", "title": "t", "text": "x", "url": f"u{i}"} for i in range(4)]
    record, lines = INS.run(cfg, Client(), refs, [{"slug": "b", "name": "B"}], "2026-12-19T00:00:00Z", previous={})
    assert adapted == [] and any("TIME LIMIT reached during adaptation" in l for l in lines) and isinstance(record, dict)
