"""FOLLOW-UP 53 (v52 / Update 105): the primary Collect is pinned to the pre-AI code, the secondary way writes labelled Idea Bank items, the quality and diversity layer."""
import ast
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from contentintel import ai_secondary as AS
from contentintel import ideabank as IB
from contentintel import intel_cli as IC
from contentintel import quality as Q
from contentintel import two_way as TW
from contentintel.store import Store

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "tests/fixtures/old-collect-ad177f9-collectors.py"
NOW = "2026-12-17T10:00:00Z"
PINNED = ("plan_collections", "_meta_tasks", "run_browser_task", "normalize_meta_ad", "normalize_tiktok", "normalize_instagram", "extract_json_items",
          "extract_link_items", "merge_routes", "apify_input", "seed_urls", "tally_new", "_gather", "ensure_session", "take_pages", "add_variant_counts", "merge_auto_seeds",
          "with_own_brand", "ad_library_url", "check_followed", "apply_discovery")          # ANSWERS K FINAL (31 Dec 2026): extract_items left the list when the unused wrapper was deleted (owner-approved); the reference copy still holds it


def _functions(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return {n.name: ast.dump(n) for n in tree.body if isinstance(n, ast.FunctionDef)}


def test_the_primary_collect_functions_are_identical_to_the_pre_ai_code_of_ad177f9():
    assert hashlib.sha256(OLD.read_bytes()).hexdigest() == "7e76c135c8ee352cd08e79fb64a46522749588da059685766b63d76f3853a9a0"          # ANSWERS M7 (2 Jan 2027): the reference copy follows ensure_session's one new step (the login page's read ends at the wall; nothing about what is read changes); ANSWERS J9 and J12 (30 Dec 2026): the reference copy follows ensure_session: the saved profile name is never printed, and an empty INSTAGRAM_PROFILE_USERNAME is said; ANSWERS L (1 Jan 2027, owner requirement 2): it follows ensure_session again for Instagram's one capture per run (and the fixed-address check before a password login); nothing else in it changed
    old, new = _functions(OLD), _functions(ROOT / "contentintel/collectors.py")
    for name in PINNED:
        assert name in old and name in new, name
        assert old[name] == new[name], f"{name} no longer matches the pre-AI Collect code of ad177f9 (the primary way must not be changed by the AI features)"


def test_the_primary_collectors_know_nothing_about_the_secondary_way():
    source = (ROOT / "contentintel/collectors.py").read_text(encoding="utf-8")
    for word in ("ai_secondary", "two_way", "quality", "scout", "inspiration"):
        assert word not in source, word


def _ref(rid, fit=0.9, res=0.8, brand="b", hook="Unexpected twist"):
    return {"id": rid, "source": "youtube", "title": f"{rid} {['sunrise','kettle','garden','compass','lantern'][hash(rid) % 5]} {rid[::-1]}qx unrelated", "url": f"https://x/{rid}",
            "mechanism": {"hook": hook, "emotion": "amusement", "fit": fit, "format": "short video", "structure": "reveal", "occasions": ["any"], "why": "reusable twist"},
            "marketing": {"score": res}, "adapted": {brand: {"hook": f"hook for {rid}", "concept": "c", "cta": "go", "moments": ["m1"], "claims_needed": []}}}


def _bank():
    return {"next": 1, "items": {}}


def test_the_secondary_intake_writes_labelled_items_with_two_separate_scores_and_tags():
    bank = _bank()
    new, c = AS.intake(bank, [_ref("r1"), _ref("r2", fit=0.3, res=0.9)], "b", NOW)
    assert len(new) == 2 and c["wildcard"] == 1
    it = [i for i in bank["items"].values() if i["relevance_score"] == 90][0]
    assert it["method"].startswith("AI scout angle:") and TW.way_of(it["method"]) == TW.SECONDARY
    assert it["relevance_score"] == 90 and it["resonance_score"] == 80 and it["score"] == 90
    assert it["hook_type"] and it["emotion"] and it["occasion"] and it["adaptation_note"].startswith("how b could reuse") and it["explore"] is True
    wild = [i for i in bank["items"].values() if i["wildcard"]][0]
    assert wild["relevance_score"] == 30 and "WILDCARD" in wild["wildcard_note"] and wild["state"] == "kept"
    IB.normalise_bank(bank)


def test_the_secondary_intake_is_idempotent_and_leaves_weak_or_unadapted_references_out():
    bank = _bank()
    AS.intake(bank, [_ref("r1")], "b", NOW)
    new, c = AS.intake(bank, [_ref("r1"), _ref("r3", res=0.2), _ref("r4", brand="other")], "b", NOW)
    assert new == [] and c["already"] == 1 and c["below_resonance"] == 1 and c["not_adapted"] == 1


def _item(i, handle, title, score=70, lane_platform="tiktok", posted="2026-12-01", **extra):
    base = {"id": f"IB-{i}", "state": "kept", "score": score, "handle": handle, "title": title, "text": "", "platform": lane_platform, "posted_at": posted,
            "added_at": NOW, "technique": "", "mechanism": "", "hook_line": "", "approved": False, "idea": None}
    base.update(extra)
    return base


def _cfg(**kw):
    cfg = dict(Q.DEFAULTS)
    cfg.update(kw)
    return cfg


def test_the_quality_layer_is_more_diverse_than_pure_score_order_and_lambda_one_restores_pure_order():
    items = [_item(n, f"h{n}", f"cozy winter coffee morning ritual {w}", score=90 - n) for n, w in enumerate(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"])]
    items += [_item(10 + n, f"g{n}", w, score=70 - n) for n, w in enumerate(["garden snails marathon", "robot violin recital", "ocean glacier voyage", "puzzle lantern workshop"])]
    bank = {"next": 99, "items": {i["id"]: i for i in items}}
    lines, _ = Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg(surface_n=5, duplicate_similarity=0.99))
    ranks = {i["id"]: i.get("surface_rank") for i in items}
    first5 = {k for k, v in ranks.items() if v}
    assert len(first5) == 5 and sum(1 for k in first5 if k.startswith("IB-1") and len(k) == 5) >= 2        # the dissimilar items get in
    chosen_pure, _ = Q.select(items, _cfg(surface_n=5), NOW, lam=1.0)
    assert [i["id"] for i in chosen_pure] == [f"IB-{n}" for n in range(5)]
    assert any("intra-list diversity" in x for x in lines)


def test_the_quality_layer_labels_and_links_but_never_removes_or_changes_a_decision():
    a = _item(1, "x", "same words about summer sandals sale", score=80)
    b = _item(2, "y", "same words about summer sandals sale", score=60, approved=True)
    old = _item(3, "z", "decade old post", score=75, posted="2013-05-01")
    bank = {"next": 9, "items": {i["id"]: i for i in (a, b, old)}}
    Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg())
    assert b["cluster_of"] == "IB-1" and a.get("cluster_of") is None
    assert all(i["state"] == "kept" for i in (a, b, old)) and b["approved"] is True
    assert old["age_note"].startswith("old (2013)") and a["age_note"] == ""


def test_one_lane_one_creator_or_one_theme_dominating_prints_a_concentration_warning():
    items = [_item(n, "same", f"christmas video {['red','green','gold','snow','pine','star','bell','wreath'][n]} gifts", score=80 - n, lane_platform="youtube") for n in range(8)]
    bank = {"next": 99, "items": {i["id"]: i for i in items}}
    _, warns = Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg(max_per_creator=8, duplicate_similarity=1.1))
    joined = " ".join(warns)
    assert "one lane dominates" in joined and "one theme dominates" in joined and "christmas" in joined and "one creator dominates" in joined


def test_exploration_is_reported_separately_and_a_bounded_share_is_reserved_for_it():
    items = [_item(n, f"known{n}", f"{a} {b} {c}", score=80, added_at="2026-12-01T00:00:00Z") for n, (a, b, c) in enumerate([("amber", "birch", "cedar"), ("dune", "ember", "fjord"), ("glade", "harbor", "island"), ("jungle", "knoll", "lagoon"), ("meadow", "nectar", "orchard"), ("prairie", "quarry", "ridge")])]
    items += [_item(20 + n, f"new{n}", f"{a} {b} {c}", score=55, added_at=NOW) for n, (a, b, c) in enumerate([("delta", "epsilon", "zeta"), ("kappa", "lambda", "sigma"), ("omega", "theta", "iota"), ("nimbus", "quartz", "vortex")])]
    bank = {"next": 99, "items": {i["id"]: i for i in items}}
    lines, _ = Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg(surface_n=6, explore_share=0.34))
    assert sum(1 for i in items if i.get("explore") and i.get("surface_rank")) == 2          # 34% of 6 rounds to 2: reserved even though six stronger known items exist
    assert any("exploration kept 4 of 4 vs exploit kept" in x for x in lines)


def test_the_quality_config_ships_with_every_control_on_and_loads():
    cfg = Q.load_config(str(ROOT / "quality.yaml"))
    assert cfg["enabled"] is True and cfg == {**Q.DEFAULTS}


def test_the_secondary_actions_run_end_to_end_and_the_collect_summary_counts_the_ai_items(tmp_path, capsys):
    data = tmp_path / "data"
    store = Store(str(data))
    slug = "b"
    bank = _bank()
    prim = IB._new_item("IB-0001", "tiktok", "tiktok:1", {"handle": "p", "title": "a primary collected post", "text": "", "via": "apify:x"}, NOW, None)
    prim.update({"state": "kept", "score": 65})
    bank["items"]["IB-0001"] = prim
    bank["next"] = 2
    store.write_ideabank(slug, bank)
    (data / "_shared").mkdir(parents=True, exist_ok=True)
    (data / "_shared/inspiration.json").write_text(json.dumps({"items": [_ref("r9")]}))
    args = SimpleNamespace(brand=slug, brands_dir=str(tmp_path / "brands"), data_dir=str(data), since="2026-12-17T00:00:00Z", research_config=str(ROOT / "research.yaml"),
                           quality_config=str(ROOT / "quality.yaml"))
    (tmp_path / "brands" / slug).mkdir(parents=True)
    assert IC.run_secondary_intake(args, store, NOW) == 0
    assert IC.run_quality(args, store, NOW) == 0
    out = capsys.readouterr().out
    assert "1 AI scout item(s) added" in out and "SECONDARY_ADDED=1" in out and "quality layer: b: surfaced 2 of 2 kept" in out
    assert "primary taken in this run: 1; items whose state or decision the layer changed: 0" in out
    lines, totals = TW.rollup(data, [slug], "2026-12-17T00:00:00Z")
    assert totals[TW.PRIMARY] == [1, 1] and totals[TW.SECONDARY] == [1, 1]


def test_the_collect_workflow_saves_the_primary_result_before_the_secondary_loop_and_bounds_the_loop():
    text = (ROOT / ".github/workflows/collect.yml").read_text()
    save1, sec, intake, qual, sheets2, methods, save2 = (text.index(x) for x in (
        "- name: Save the PRIMARY result", "- name: Secondary loop", "- name: Secondary, bring the AI scout items", "- name: Secondary, quality and diversity",
        "- name: Update Google Sheets again", "- name: Collect result by method", "- name: Save the data"))
    assert save1 < sec < intake < qual < sheets2 < methods < save2
    assert "git commit" in text[save1:sec] and "push-with-retry" in text[save1:sec] and "PRIMARY SAVE" in text[save1:sec]
    assert "timeout-minutes: 25" in text[sec:intake] and "collect_ai --stage intake" in text[intake:qual] and "collect_ai --stage quality" in text[qual:sheets2]
    assert "steps.secintake.outputs.added" in text[sheets2:methods]


def test_the_apify_cap_is_said_loudly_when_used_up_and_quietly_counted_otherwise():
    full = TW.apify_cap_line({"months": {"2026-12": {"apify_items": 2900}}}, "2026-12", cap=2900)
    assert full.startswith("APIFY CAP REACHED: 2900 of 2900") and "expected to be thin or skipped" in full
    assert TW.apify_cap_line({"months": {"2026-12": {"apify_items": 100}}}, "2026-12", cap=2900) == "Apify allowance 2026-12: 100 of 2900 items used (2800 left)"


def test_the_collect_summary_says_the_primary_result_was_saved_in_its_own_step():
    lines, _ = TW.rollup(Path("/nonexistent"), [], "2026-12-17T00:00:00Z")
    assert "saved (committed) in its own step before the secondary loop started" in lines[0]


def test_the_brief_writer_share_and_the_story_refresh_time_are_owner_controls_that_ship_on():
    settings = IB.load_settings(str(ROOT / "research.yaml"))
    assert settings.brief_writer_percent == 60
    brief = (ROOT / "contentintel/brief.py").read_text(encoding="utf-8")
    assert 'brief_writer_percent' in brief and "**_cap" in brief and 'if revise or not _minutes else' in brief
    cli = (ROOT / "contentintel/batch2_cli.py").read_text(encoding="utf-8")
    assert '"--max-seconds", type=int, default=420' in cli and "max_seconds=args.max_seconds" in cli
    wf = (ROOT / ".github/workflows/brief.yml").read_text(encoding="utf-8")
    assert "story_seconds:" in wf and '--max-seconds "${STORY_SECONDS:-420}"' in wf


def test_the_inspiration_breadth_line_names_the_sources_and_warns_when_one_theme_dominates():
    same = [{"title": f"Christmas {w} gift video", "source": "youtube"} for w in ("red", "green", "gold", "snow", "pine")]
    line, warn = Q.breadth(same)
    assert line.startswith("inspiration breadth: 5 kept reference(s) this run; sources: youtube 5") and "'christmas' in 5" in line
    assert "one theme dominates" in warn and "christmas" in warn
    mixed = [{"title": t, "source": s} for t, s in (("garden robot", "web"), ("ocean puzzle", "tiktok"), ("kettle story", "youtube"), ("lantern trick", "archive"))]
    assert Q.breadth(mixed)[1] == "" and Q.breadth([]) == ("", "")
    assert "_Q.breadth(_new)" in (ROOT / "contentintel/intel_cli.py").read_text(encoding="utf-8")
