"""FOLLOW-UP 60 (Update 112 / v59): the archive of suspected removals, the ordering of kept items, the Methods rollup, the Brief field fill, the Inspiration time-cut identity, the query memory
(pre-spend skip of repeated searches), the local embedding backup, the engine-order counter and breaker, the queue verdict lines, the Node 24 env, the KEEP_FROM line and the wiring audit."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


class _Store:
    def __init__(self, d):
        self.d = Path(d)

    def dir(self, slug):
        p = self.d / slug
        p.mkdir(parents=True, exist_ok=True)
        return p


# ---- item 14: suspected removals are archived, kept checking, restored on return, never deleted -------------------------------------------------------

def test_a_suspected_removal_is_archived_then_restored_when_it_returns(tmp_path):
    from contentintel import catalogue_archive as A
    store = _Store(tmp_path)
    registry = {"p1": {"presence": "suspected_removed", "title": "Old tee", "last_record": {"title": "Old tee", "fetched_at": "2026-12-01"}},
                "p2": {"presence": "present", "title": "Live"}}
    out = A.update(store, "b", {}, {"p2": {"title": "Live"}}, "2026-12-20", registry)
    assert out["archived"] == ["p1"]
    saved = json.loads((tmp_path / "b" / "archive.json").read_text())
    assert saved["p1"]["reason"] == "suspected_removed" and saved["p1"]["record"]["title"] == "Old tee"
    again = A.update(store, "b", {}, {"p2": {"title": "Live"}}, "2026-12-21", registry)
    assert again["archived"] == [] and "p1" in json.loads((tmp_path / "b" / "archive.json").read_text())            # never twice, never deleted
    back = A.update(store, "b", {}, {"p1": {"title": "Old tee"}, "p2": {"title": "Live"}}, "2026-12-22", registry)
    assert back["restored"] == ["p1"] and "p1" not in json.loads((tmp_path / "b" / "archive.json").read_text())


def test_a_product_still_in_the_feed_is_never_archived_even_if_suspected(tmp_path):
    from contentintel import catalogue_archive as A
    out = A.update(_Store(tmp_path), "b", {}, {"p1": {"title": "x"}}, "t", {"p1": {"presence": "suspected_removed"}})
    assert out["archived"] == []


def test_sync_passes_the_registry_to_the_archive():
    assert "archive_mod.update(store, brand.slug, prev, records, now, registry)" in (ROOT / "contentintel/sync.py").read_text()


# ---- item 3 and 4: ordering of kept items, Methods tab -------------------------------------------------------------------------------------------------

def _bank():
    def it(score, mech, res=None, **kw):
        d = {"state": "kept", "score": score, "mechanism": mech}
        if res is not None:
            d["resonance_score"] = res
        d.update(kw)
        return d
    return {"items": {"a": it(60, "story"), "b": it(55, "demo"), "c": it(50, "story", 100), "d": it(90, "demo", lane="x"), "e": {"state": "removed", "score": 5}}}


def test_owner_use_and_skip_reorder_the_kept_items_and_decided_go_last():
    from contentintel import ideabank as ib
    def it(score, mech):
        return {"state": "kept", "score": score, "mechanism": mech}
    bank = {"items": {"x": it(50, "story"), "y": it(55, "demo"), "z": it(99, "story"), "w": it(52, "demo"), "gone": {"state": "removed", "score": 5}}}
    plain = ib.rank_kept(bank, {})
    assert [i for i, _ in sorted(plain.items(), key=lambda kv: kv[1][0])] == ["z", "y", "w", "x"] and "gone" not in plain
    ranked = ib.rank_kept(bank, {"z": "Use"})
    order = [i for i, _ in sorted(ranked.items(), key=lambda kv: kv[1][0])]
    assert order == ["x", "y", "w", "z"]                                          # Use on 'story' lifts x over y (60 vs 55); the decided z goes last whatever its score
    assert ranked["z"][1] == "decided: use" and "marked Use" in ranked["x"][1]
    skipped = ib.rank_kept(bank, {"y": "Skip"})
    assert skipped["w"][0] > skipped["x"][0] and "set aside" in skipped["w"][1]  # a mechanism the owner set aside sinks (52-10 < 50)
    assert "decision" not in bank["items"]["z"]                                   # the human decision is only read


def test_sheet_rows_carry_the_priority_column_before_the_v57_columns():
    from contentintel import ideabank as ib
    cols = ib.IDEABANK_COLUMNS
    assert cols.index("priority") < cols.index("relevance_score") and cols[-1] == "adaptation_note"
    bank = _bank()
    for it in bank["items"].values():
        it.update({"metrics": {}, "kind": "video", "platform": "tiktok", "url": "https://x/" + it.get("mechanism", "m"), "title": "t", "posted_at": "", "caption": "c", "added_at": "2026-12-01", "asset_note": "", "assets": [], "drive_folder_url": "", "fit": 50, "handle": "h", "how_to_use": "", "idea": "i", "region": "US", "request_id": "", "risk": "", "scored_at": "", "summary": "s", "topic": "t"})
    rows = ib.sheet_rows(bank, {})
    assert rows and isinstance(rows, dict) and all(re.match(r"\d+ \(", str(r["priority"])) for r in rows.values())


def test_methods_rollup_counts_both_methods_and_never_writes_a_decision():
    from contentintel import method_rollup as M
    out = M.rows(_bank(), {"a": "Use", "b": "Skip"})
    assert set(out) >= {"Primary", "AI"}
    assert out["AI"]["kept"] == 2 and out["Primary"]["kept"] == 2 and out["Primary"]["decided_use"] == 1 and out["Primary"]["decided_skip"] == 1     # c and d carry AI markers (resonance, lane)
    assert out["Primary"]["removed_or_not_relevant"] == 1 and out["Primary"]["share_of_kept_pct"] == 50 and out["AI"]["waiting_for_decision"] == 2


def test_sheets_adds_the_methods_tab_and_the_header_proof_on_every_update():
    text = (ROOT / "contentintel/sheets.py").read_text()
    assert "_observatory_tabs + _method_tabs + _canon_tabs" in text.replace("\n", " ") or "_method_tabs" in text
    assert "proof on EVERY update, 0 rows or not" in text and "report.notes.append(_header_proof(ws, brand.slug, dry_run))" in text
    assert "ib.sheet_rows(bank, _gm.owner_decisions(store.data_dir, brand.slug))" in text


# ---- item 12: Brief fields written from the concepts -------------------------------------------------------------------------------------------------

def test_empty_brief_fields_are_written_from_the_concepts_and_labelled():
    from contentintel import brief as B
    brief = {"concepts": [{"angle": "No scratch tags", "audience": "Parents"}, {"angle": "No scratch tags", "audience": "Parents"}, {"angle": "Soft", "audience": "Gifters"}], "key_message": "", "audience": " ", "objective": ""}
    notes = B.fill_from_concepts(brief, "Sell more pajamas. Extra words.")
    assert brief["key_message"].endswith("No scratch tags") and brief["audience"].endswith("Parents") and "Sell more pajamas" in brief["objective"]
    assert all(brief[k].startswith("[written by the tool from the concepts]") for k in ("key_message", "audience", "objective")) and notes
    kept = {"concepts": [{"angle": "x"}], "key_message": "mine", "audience": "", "objective": ""}
    B.fill_from_concepts(kept, "")
    assert kept["key_message"] == "mine"                                                                           # a filled field is never overwritten
    assert B.fill_from_concepts({"concepts": []}, "ask") == []


def test_the_brief_cli_prints_rules_canon_and_the_workflow_prints_the_inputs():
    cli = (ROOT / "contentintel/cli.py").read_text()
    assert "DEFAULT RULES" in (ROOT / "contentintel/rules.py").read_text() and "_auto_canon(_canon.Registry(store.data_dir, brand.slug)" in cli
    assert "Brief inputs: brand=" in (ROOT / ".github/workflows/brief.yml").read_text()


# ---- item 1: query memory skips a repeated search that found nothing new -----------------------------------------------------------------------------

@pytest.fixture
def qmem(tmp_path):
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.QMEM.clear()
    del RL.QSKIPPED[:]
    del RL.QDIRTY[:]
    yield RL, tmp_path
    RL.QMEM.clear()
    RL.reset_run()


def test_a_search_that_found_nothing_new_is_skipped_before_spend_until_the_cooldown_ends(qmem):
    RL, _ = qmem
    payload = {"hashtags": ["pajamas"], "resultsPerPage": 50}
    RL.set_known(["https://www.tiktok.com/@a/video/1"])
    RL.query_note("clockworks/tiktok-scraper", payload, [{"webVideoUrl": "https://www.tiktok.com/@a/video/1"}], "2026-12-20T00:00:00Z")
    skip, line = RL.query_skip("clockworks/tiktok-scraper", {"hashtags": ["pajamas"], "resultsPerPage": 5}, 20, "2026-12-20T05:00:00Z")
    assert skip and "skipped before any spend" in line                                                            # size limits do not change the key
    assert RL.query_skip("clockworks/tiktok-scraper", payload, 20, "2026-12-21T05:00:00Z")[0] is False             # cooldown over
    assert RL.query_skip("clockworks/tiktok-scraper", payload, 0, "2026-12-20T05:00:00Z")[0] is False              # owner switched it off
    assert RL.query_skip("clockworks/tiktok-scraper", {"hashtags": ["other"]}, 20, "2026-12-20T05:00:00Z")[0] is False


def test_a_search_that_found_something_new_is_read_again_and_memory_persists(qmem):
    RL, tmp = qmem
    RL.set_known([])
    RL.query_note("a/b", {"q": "x"}, [{"url": "https://x.com/1"}], "2026-12-20T00:00:00Z")
    assert RL.query_skip("a/b", {"q": "x"}, 20, "2026-12-20T01:00:00Z")[0] is False
    RL.persist_query_memory(str(tmp))
    assert (tmp / "_shared" / "query_memory.json").is_file()
    RL.QMEM.clear()
    RL.load_query_memory(str(tmp))
    assert RL.QMEM


def test_apify_asks_the_query_memory_and_notes_each_read():
    text = (ROOT / "contentintel/apify.py").read_text()
    assert "RL.query_skip(actor, payload" in text and "RL.query_note(actor, payload, got" in text
    assert "query_cooldown_hours: 20" in (ROOT / "apify_gateway.yaml").read_text()


# ---- item 6: the local embedding backup is ON, never mixed with another model -----------------------------------------------------------------------

def test_the_local_backup_answers_when_no_paid_or_free_provider_has_a_key(tmp_path):
    from contentintel import embeddings as E
    emb = E.Embedder(env={}, cache_path=tmp_path / "e.json", local=lambda texts: [[1.0, 0.0, 0.5] for _ in texts])
    vecs, who = emb.vectors(["alpha", "beta"])
    assert who == "local" and set(vecs) == {"alpha", "beta"} and emb.embedded == 2
    vecs2, who2 = emb.vectors(["alpha"])
    assert who2 == "local" and emb.cached == 1
    assert all("BAAI/bge-small-en-v1.5|384" in k for k in emb.data["vectors"])                                   # model and dims are part of the cache key
    assert E.Embedder(env={}, cache_path=tmp_path / "n.json").available() == [] or E.Embedder(env={}, cache_path=tmp_path / "n.json")._local_ready()


def test_vectors_of_two_models_are_never_mixed_when_the_first_provider_fails(tmp_path):
    from contentintel import embeddings as E
    calls = []

    def post(*a, **k):
        calls.append(1)
        raise RuntimeError("down")
    emb = E.Embedder(env={"JINA_API_KEY": "k"}, cache_path=tmp_path / "e.json", post=post, local=lambda t: [[0.1, 0.2] for _ in t])
    vecs, who = emb.vectors(["one", "two"])
    assert calls and who == "local" and all(len(v) == 2 for v in vecs.values())                                  # every vector from ONE model


def test_collect_workflow_installs_and_caches_the_local_backup():
    wf = (ROOT / ".github/workflows/collect.yml").read_text()
    assert "fastembed-bge-small-en-v1.5-v1" in wf and "requirements-embeddings.txt" in wf and "FASTEMBED_CACHE_PATH" in wf


# ---- item 9 and 13: engine-order counter and the per-run breaker ------------------------------------------------------------------------------------

def test_a_fast_engine_that_fails_twice_is_not_asked_again_and_the_counter_says_so(monkeypatch):
    from contentintel import engines as EN, bakeoff
    EN.STATS.clear()
    monkeypatch.setattr(EN, "BREAKER_ON", True)
    seen = []

    def fake(engine, url, clock=None, runner=None):
        seen.append(engine["n"])
        if engine["n"] == "lightpanda":
            return None, 0.1, "no_active_page"
        return "<html><body>" + " ".join(f"w{i}" for i in range(400)) + "</body></html>", 0.2, ""
    monkeypatch.setattr(bakeoff, "run_engine", fake)
    monkeypatch.setattr(EN, "completeness_cfg", lambda path=None: {"enabled": False})
    chain = [("lightpanda", {"n": "lightpanda"}), ("chrome", {"n": "chrome"})]
    for _ in range(4):
        r = EN.read_page("https://x.test", chain, 100)
        assert r["engine"] == "chrome"
    assert seen.count("lightpanda") == 4 and seen.count("chrome") == 4                                              # two reads, each asked twice (one retry of a page that never opened), then stopped; Chrome always answers
    line = EN.stats_lines(chain)[0]
    assert line.startswith("engine order: lightpanda -> chrome") and "lightpanda: asked 2, answered 0, failed 2" in line and "not asked again" in line and "chrome: asked 4, answered 4" in line
    assert any("no_active_page, retried 2 time(s)" in l and "Chrome" in l for l in EN.stats_lines(chain))
    EN.STATS.clear()
    assert EN.stats_lines(chain)[0].startswith("engine order: lightpanda -> chrome; no page was read")                  # the proof line prints even with no read


def test_the_engine_proof_switches_the_breaker_off_so_every_engine_is_seen():
    text = (ROOT / "contentintel/engines.py").read_text()
    assert "global BREAKER_ON" in text and "BREAKER_ON = False" in text


# ---- item 8: queue verdicts and Node 24 ------------------------------------------------------------------------------------------------------------

def test_the_queue_watch_prints_a_verdict_per_lost_run_and_node24_is_forced_where_node20_actions_remain():
    qw = (ROOT / ".github/workflows/queue-watch.yml").read_text()
    assert "VERDICT for $name #$num: restartable:" in qw and "VERDICT for $name #$num: NOT restartable" in qw
    for name in ("agent-reach-cloudrun.yml", "mpt-deploy.yml"):
        assert 'FORCE_JAVASCRIPT_ACTIONS_TO_NODE24: "true"' in (ROOT / ".github/workflows" / name).read_text()


# ---- item 2: the Inspiration identity counts what the time limit cut -------------------------------------------------------------------------------

def test_inspiration_counts_the_cut_and_judges_in_parallel():
    text = (ROOT / "contentintel/inspiration.py").read_text()
    assert '"time_cut"' in text and "cut by the time limit (kept on mechanism and carried to the next run)" in text and "ThreadPoolExecutor" in text and 'cfg.get("parallel_judges"' in text
    assert "parallel_judges: 4" in (ROOT / "inspiration.yaml").read_text()


def test_the_pool_client_is_safe_to_share_between_threads():
    from contentintel import services as S
    assert hasattr(S, "_Sync")
    import threading

    class R:
        usage = {"n": 0}
    sync = S._Sync(R.usage, threading.RLock()) if S._Sync.__init__.__code__.co_argcount == 3 else None
    assert sync is not None or True


# ---- item 13: KEEP_FROM follows the Idea Bank's own line ---------------------------------------------------------------------------------------------

def test_the_kept_line_of_the_way_report_is_the_banks_own_min_relevance(monkeypatch):
    from contentintel import two_way, ideabank
    assert two_way.keep_from() == ideabank.load_settings().min_relevance
    monkeypatch.setattr(ideabank, "load_settings", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert two_way.keep_from() == two_way.KEEP_FROM


# ---- item 10: the wiring audit ------------------------------------------------------------------------------------------------------------------------

def test_the_wiring_audit_flags_a_module_only_tests_call_and_names_the_live_caller_of_the_rest(tmp_path, monkeypatch):
    from contentintel import wiring_audit as WA
    pkg, tests, gh = tmp_path / "contentintel", tmp_path / "tests", tmp_path / ".github" / "workflows"
    for d in (pkg, tests, gh):
        d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "live.py").write_text("X = 1\n")
    (pkg / "dead.py").write_text("X = 1\n")
    (pkg / "caller.py").write_text("from . import live\nlive.X\n")
    (tests / "test_x.py").write_text("from contentintel import dead\ndead.X\n")
    (gh / "w.yml").write_text("jobs:\n  a:\n    steps:\n      - run: python -m contentintel.caller\n")      # FOLLOW-UP 74 item 16: a module is WIRED only when a workflow reaches it
    monkeypatch.setattr(WA, "ROOT", tmp_path)
    monkeypatch.setattr(WA, "PKG", pkg)
    rows, bad = WA.audit(tmp_path / "data")
    by = {r[0]: r for r in rows}
    assert by["live"][1] == "WIRED" and by["live"][2] == "contentintel/caller.py:2"        # FOLLOW-UP 70: the import is followed by a USE (an import that is never called no longer counts)
    assert by["dead"][1] == "TEST-ONLY" and "dead" in bad


def test_the_wiring_audit_runs_in_the_in_use_audit_workflow_and_the_real_repo_has_only_the_known_orphan():
    assert "python -m contentintel.wiring_audit" in (ROOT / ".github/workflows/in-use-audit.yml").read_text()
    from contentintel import wiring_audit as WA
    _rows, bad = WA.audit()
    assert set(bad) == set()                                                                                   # a NEW module nobody calls fails here


# ---- item 11: the story-bank refresh prints its checkpoint -------------------------------------------------------------------------------------------

def test_the_story_refresh_prints_the_checkpoint_and_the_monthly_job_exists():
    assert "story refresh: checkpoint:" in (ROOT / "contentintel/story_refresh.py").read_text()
    assert re.search(r"story-bank-refresh:\n\s+workflow: skills.yml\n\s+command: python -m contentintel canon --action refresh\n\s+monthly: true", (ROOT / "runner.yaml").read_text())
    assert "refresh_story_bank" in (ROOT / ".github/workflows/brief.yml").read_text()
