"""Follow-up 38 (Update 90 / v37): Inspiration reads the open web, TikTok and Instagram through the public search, in the shared item shape; behavioural."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from contentintel import inspiration as INS  # noqa: E402
from contentintel import intel_cli as IC  # noqa: E402

CFG = INS.load_config(str(Path(__file__).parent.parent / "inspiration.yaml"))


def test_the_web_window_rotates_differs_from_youtube_and_covers_every_configured_site():
    triples, window = INS.web_queries(CFG, 0)
    assert len(triples) == 6 and window == "2 of 15 queries x 3 site(s), window starting at 3"
    assert [t[2] for t in triples[:3]] == ["web", "tiktok", "instagram"] and [t[1] for t in triples[:3]] == ["", "tiktok.com", "instagram.com"]
    assert INS.web_queries(CFG, 1)[1].endswith("window starting at 5") and not {t[0] for t in INS.web_queries(CFG, 0)[0]} & {t[0] for t in INS.web_queries(CFG, 1)[0]}
    assert INS.web_queries({**CFG, "web_queries_per_run": 0}, 0)[0] == [] and INS.web_queries({**CFG, "web_sites": ["tiktok.com"]}, 0)[0][0][2] == "tiktok"
    assert set(INS.youtube_queries(CFG, 0)[0]) != {t[0] for t in triples}


def test_each_web_source_becomes_a_reference_with_its_own_source_name_and_duplicates_are_dropped_before_judging():
    asked = []

    def fake(q, site, n):
        asked.append((q, site, n))
        return ([{"title": f"{site or 'web'} reel idea for {q}", "snippet": "a POV hook then a montage", "url": f"https://{site or 'blog.example'}/p/1", "date": "Dec 2, 2026"},
                 {"title": f"{site or 'web'} reel idea for {q}", "snippet": "same again", "url": "https://dup.example"}], "public search")
    refs, notes = INS.gather({**CFG, "inbox": []}, "/nonexistent", [], lambda q, n: ([], ""), web_search=fake, day_number=0)
    by = {}
    for r in refs:
        by.setdefault(r["source"], []).append(r)
    assert set(by) >= {"web", "tiktok", "instagram"} and len(by["tiktok"]) == 2 and len(by["web"]) == 2             # 2 queries, the in-query duplicate dropped
    assert all(a[2] == 5 for a in asked) and len(asked) == 6
    text = "\n".join(notes)
    first = INS.web_queries(CFG, 0)[0][0][0]
    assert f"web query {first!r} on tiktok.com: 2 row(s)" in text and "6 search(es) asked (2 of 15 queries x 3 site(s), window starting at 3); rows by source: instagram 4, tiktok 4, web 4" in text
    assert "duplicates are dropped before judging" in text
    assert all(r["signals"].get("posted") for r in refs if r["source"] == "tiktok")


def test_a_missing_search_or_a_failed_query_is_said_and_the_other_sources_carry_on():
    _refs, notes = INS.gather({**CFG, "inbox": []}, "/nonexistent", [], lambda q, n: ([], ""), web_search=None)
    assert "web source (open web, TikTok, Instagram through public search): not used this run (no SERPER_API_KEY or search given)" in "\n".join(notes)
    calls = []

    def fake(q, site, n):
        calls.append(site)
        if len(calls) == 1:
            raise RuntimeError("credits used up")
        return [], ""
    _refs, notes = INS.gather({**CFG, "inbox": []}, "/nonexistent", [], lambda q, n: ([], ""), web_search=fake)
    assert len(calls) == 6 and any("failed: RuntimeError: credits used up" in n for n in notes)


def test_the_web_search_is_only_built_with_a_key_and_asks_site_searches():
    assert IC._web_mechanism_search({}) is None and IC._web_mechanism_search({"SERPER_API_KEY": "  "}) is None
    fn = IC._web_mechanism_search({"SERPER_API_KEY": "k"})
    assert callable(fn)
    src = (Path(__file__).parent.parent / "contentintel" / "intel_cli.py").read_text()
    assert 'f"site:{site} {q}" if site' in src and "web_search=web_search" in src and '"inspiration: web"' in src


def test_the_apify_bounds_are_checked_against_what_apify_reports_and_only_said():
    from contentintel import apify as A
    readings = [{"used": 4.5, "limit": 5.0, "ends": "2026-12-15"}, {"used": 0.5, "limit": 5.0, "ends": "2026-12-20"}, {"used": 4.2, "limit": 4.0, "ends": "2026-12-01"}, None]
    lines = A.bounds_lines(readings, "2026-12-14")
    text = "\n".join(lines)
    assert "key 1: allowance $5.00 against the typical $5.00 of the keys read: within bounds; $0.50 left; cycle ends 2026-12-15 (1 day(s)) ; next to lapse with money left: spent first" in text
    assert "key 2: allowance $5.00" in text and "within bounds; $4.50 left; cycle ends 2026-12-20 (6 day(s))" in text and "spent first" not in lines[1]
    assert "key 3: allowance $4.00 against the typical $5.00 of the keys read: DIFFERENT (said only: no cap was changed)" in text and "already past: the reading is stale, nothing is spent on it" in text
    assert "key 4: usage could not be read: no bound can be checked for this key (explicit)" in text
    assert "apify bounds total: $14.00 across 3 readable key(s) against the expected $20.00 for 4 key(s): not comparable or different (said only)" in text
    ok = A.bounds_lines([{"used": 1.0, "limit": 5.0, "ends": "2026-12-15"}] * 4, "2026-12-14")
    assert ok[-1].endswith("within bounds") and "total: $20.00 across 4 readable key(s)" in ok[-1]


def test_the_pool_spends_the_key_whose_cycle_ends_soonest_and_still_fails_over(monkeypatch):
    from contentintel import apify as A
    from contentintel.providers import QuotaError
    calls = []

    class Key:
        def __init__(self, name, ends, left=3.0, error=None):
            self.name, self.ends, self.left, self.error = name, ends, left, error

        def usage(self):
            return {"used": 5.0 - self.left, "limit": 5.0, "ends": self.ends} if self.ends else None

        def run(self, actor, payload, *, max_items, max_cost_usd, timeout=280):
            calls.append(self.name)
            if self.error:
                raise self.error
            return [{"ok": self.name}]
    pool = A.ApifyPool(["a", "b", "c", "d"])
    pool.clients = [Key("a", "2026-12-30"), Key("b", "2026-12-15"), Key("c", ""), Key("d", "2026-12-10", left=0.0)]
    assert [i for i, _c in pool._order()] == [3, 1, 0, 2]                         # no money first (skipped at once), then soonest cycle end, then undated, in key order
    assert pool.run("x/y", {}, max_items=1, max_cost_usd=0.25) == [{"ok": "b"}] and calls == ["b"]
    pool.clients[1] = Key("b", "2026-12-15", error=QuotaError("out of credits"))
    assert pool.run("x/y", {}, max_items=1, max_cost_usd=0.25) == [{"ok": "a"}] and calls == ["b", "b", "a"]      # failover to the next soonest


def test_the_budget_report_prints_the_bounds_lines_on_every_apify_run():
    from contentintel import apify as A

    class One:
        def usage(self):
            return {"used": 1.0, "limit": 5.0, "ends": "2026-12-20"}
    lines, left = A.budget_report(One())
    assert any(l.startswith("  apify bounds key 1") for l in lines) and any("apify bounds total" in l for l in lines) and left == 4.0


def test_source_lines_count_each_source_from_the_record_and_explain_every_zero():
    record = {"items": [{"source": "reddit", "mechanism": {"format": "x"}, "adapted": {"a": 1}, "marketing": {"score": 0.7}}, {"source": "reddit", "mechanism": {"format": "y"}, "marketing": None}],
              "set_aside": [{"source": "reddit", "reason": "resonance 0.30 is below the 0.50 line", "marketing": {"score": 0.4}}, {"source": "tiktok", "reason": "not a creative mechanism: a product ad"}]}
    lines = INS.source_lines(record, {"reddit": 3, "tiktok": 1}, {"youtube": "YOUTUBE_API_KEY is not set in this run", "web": "SERPER_API_KEY is not set in this run"})
    by = {l.split("source ")[1].split(":")[0]: l for l in lines}
    assert "gathered this run 3; in the list 2 (mechanism 2, adapted for brands 1); judged on marketing 2; set aside 1 (1 x resonance below the line)" in by["reddit"] and "0 kept" not in by["reddit"]
    assert "0 kept because: gathered 1 but none survived the mechanism and marketing lines" in by["tiktok"] and "1 x not a creative mechanism" in by["tiktok"]
    assert "0 kept because: YOUTUBE_API_KEY is not set in this run" in by["youtube"] and "0 kept because: SERPER_API_KEY is not set in this run" in by["web"]
    assert "0 kept because: nothing was gathered from it this run and none is stored" in by["instagram"] and "archive" not in by          # a quiet legacy source is not listed, the four live ones always are


def test_the_inspiration_command_prints_the_per_source_lines_with_the_reason_for_each_missing_key(tmp_path, monkeypatch, capsys):
    src = open("contentintel/intel_cli.py", encoding="utf-8").read()
    assert "INS.source_lines(record, gathered, said)" in src and 'said["youtube"] = "YOUTUBE_API_KEY is not set in this run' in src and 'for s in ("web", "tiktok", "instagram"):' in src


# --- item 2: the page reader as the last honest route of the older collectors ---------------------------------------------------------------

import test_apify_backend as TA                                       # noqa: E402
import test_collectors as TC                                          # noqa: E402
from contentintel import collectors as COLL                           # noqa: E402
from contentintel import page_fallback as PF                          # noqa: E402
from contentintel import research as RES                              # noqa: E402

cfg, settings, store = TA.cfg, TA.settings, TA.store


def _collect(tmp_path, store_, brand, cfg_, settings_, factory, reader, sources=("meta_ads",)):
    TA.write_research(tmp_path, brand, {"track_own_brand": False, **TA.ONE})
    return COLL.run_collect([brand], store_, browser_factory=factory, creds=TA.CREDS, settings=settings_, browser_cfg=cfg_, ledger_cls=RES.Ledger, sources=list(sources), now=TA.NOW, run_id="run1",
                            root=str(tmp_path / "brands"), apify=None, backend="browser", page_reader=reader)


def test_link_rows_keep_only_same_site_titled_links_once_and_invent_no_numbers():
    text = "[Log in](https://x.com/login) [A very good creative idea](https://x.com/ads/123) [A very good creative idea](https://x.com/ads/123) [Elsewhere entirely](https://other.com/a/b) [Short](https://x.com/a/1) [Second real post here](https://www.x.com/p/2)"
    rows = PF.link_rows("meta_ads", "https://x.com/", text)
    assert [r["url"] for r in rows] == ["https://x.com/ads/123", "https://www.x.com/p/2"]
    assert all(r["found_via"] == "page_reader" and r["likes"] is None and r["views"] is None and "address and title only" in r["details"] for r in rows)


def test_read_task_says_no_key_without_asking_and_carries_on_past_a_failed_page():
    task = COLL.Task("meta_ads", "s", {"urls": ["https://x.com/a", "https://y.com/b"]}, "k")
    assert PF.read_task(task, None) == ([], ["not tried: JINA_API_KEY is NOT SET in this run"])
    asked = []

    def reader(url):
        asked.append(url)
        if "x.com" in url:
            raise RuntimeError("boom")
        return "[Another good creative post](https://y.com/p/9)"
    rows, steps = PF.read_task(task, reader)
    assert asked == ["https://x.com/a", "https://y.com/b"] and len(rows) == 1 and steps[0].startswith("x.com: failed: RuntimeError: boom") and steps[1] == "y.com: 1 link row(s)"
    assert PF.read_task(COLL.Task("tiktok", "s", {"hashtags": ["a"]}, "k"), reader) == ([], ["no public page address in this task (nothing to read)"])


def test_a_collector_that_reads_nothing_falls_back_to_the_page_reader_and_the_routes_line_says_so(tmp_path, store, swov, cfg, settings):
    asked = []

    def reader(url):
        asked.append(url)
        return "[A creative ad worth saving](https://www.facebook.com/ads/library/?id=99) [Another good one here](https://www.facebook.com/ads/library/?id=100)"
    f = TC.world(cfg, meta={})
    result = _collect(tmp_path, store, swov, cfg, settings, f, reader)
    line = [n for n in result.notes if n.startswith("collector routes: meta_ads")][0]
    assert asked and "delivered by page_reader (a fallback: the first route did not deliver)" in line and "browser: " in line and "page_reader: 2 item(s)" in line


def test_a_missing_reader_key_is_said_and_a_login_wall_never_reaches_the_reader(tmp_path, store, swov, cfg, settings):
    f = TC.world(cfg, meta={})
    result = _collect(tmp_path, store, swov, cfg, settings, f, None)
    line = [n for n in result.notes if n.startswith("collector routes: meta_ads")][0]
    assert "NO ROUTE DELIVERED" in line and "page_reader: returned nothing (not tried: JINA_API_KEY is NOT SET in this run)" in line
    asked = []
    f2 = TA.world(cfg)
    TA.expired_instagram(cfg, f2)
    result2 = _collect(tmp_path, store, swov, cfg, settings, f2, lambda u: asked.append(u) or "", sources=("instagram",))
    assert asked == [] and not any("page_reader" in n for n in result2.notes if n.startswith("collector routes: instagram"))


def test_navigation_links_are_not_rows_even_with_a_long_title():
    rows = PF.link_rows("meta_ads", "https://x.com/", "[Log in to continue](https://x.com/accounts/login) [Privacy and cookies policy](https://x.com/privacy) [A real creative post](https://x.com/p/1)")
    assert [r["url"] for r in rows] == ["https://x.com/p/1"]


def test_the_report_labels_a_page_reader_result(tmp_path, store, swov, cfg, settings):
    f = TC.world(cfg, meta={})
    result = _collect(tmp_path, store, swov, cfg, settings, f, lambda u: "[A creative ad worth saving](https://www.facebook.com/ads/library/?id=99)")
    detail = [r.detail for r in result.brands[swov.slug] if r.source == "meta_ads"][0]
    assert "1 items from the page reader (a fallback: address and title only, no numbers)" in detail


def test_a_security_check_never_reaches_the_reader(tmp_path, store, swov, cfg, settings, monkeypatch):
    asked, hit = [], []

    def wall(*a, **k):
        hit.append(1)
        raise COLL.Challenge("a security check came up")
    monkeypatch.setattr(COLL, "run_browser_task", wall)
    result = _collect(tmp_path, store, swov, cfg, settings, TC.world(cfg, meta={}), lambda u: asked.append(u) or "[A creative ad worth saving](https://www.facebook.com/ads/library/?id=99)")
    assert hit and asked == [] and not any("page_reader" in n for n in result.notes if n.startswith("collector routes: meta_ads"))


def test_the_collect_command_gives_the_collectors_the_page_reader():
    src = open("contentintel/cli.py", encoding="utf-8").read()
    assert 'page_reader=__import__("contentintel.youtube_collect", fromlist=["x"]).default_page_reader(os.environ)' in src


# --- item 3: the judge's auto-decide outcome, counted from the verdicts, every run --------------------------------------------------------------

import test_followup16 as T16                                          # noqa: E402
from contentintel.observatory import judge as J                        # noqa: E402


def _outcome(tmp_path, first, second, cand=None):
    queue, verdicts, notes, router = T16.judge_once(tmp_path, first, second, cand)
    return [n for n in notes if n.startswith("judge auto-decide outcome")], verdicts, queue


def test_the_outcome_line_counts_two_agreeing_providers_as_decided(tmp_path):
    lines, verdicts, _q = _outcome(tmp_path, (0.9, True), (0.85, True))
    assert lines == ["judge auto-decide outcome: 1 verdict(s): 1 decided by two agreeing providers at 0.8 or more (1 approved, 0 rejected; a person's decision replaces theirs), 0 left for a person (explicit zero)"]


def test_each_way_a_verdict_stays_with_a_person_is_named(tmp_path):
    cases = [((0.9, True), (0.9, False), "1 x the second provider disagreed or was not firm"),
             ((0.9, True), (0.5, True), "1 x the second provider disagreed or was not firm"),
             ((0.6, True), (0.9, True), "1 x first answer below 0.8: both answers shown to a person"),
             ((0.9, True), None, "1 x no second provider could be asked")]
    for first, second, expect in cases:
        lines, _v, _q = _outcome(tmp_path, first, second)
        assert "0 decided by two agreeing providers" in lines[0] and "1 left for a person: " + expect in lines[0], (first, second, lines)
    brand_itself = {"key": "own", "name": "Defi Snacks", "domain": "defi-snacks.com", "score": 50, "sources": ["meta_ads"]}
    lines, verdicts, queue = _outcome(tmp_path, (0.95, True), (0.95, True), brand_itself)
    assert "1 x the brand itself: never decided by the judge" in lines[0] and queue.data["items"][verdicts["own"]["review_id"]].get("decision") in (None, "pending", "")


def test_the_outcome_line_is_said_with_an_explicit_n_a_when_nothing_was_judged_and_never_decides():
    assert J.auto_decide_outcome({}) == "judge auto-decide outcome: n/a (0 verdicts this run)"
    assert J.left_reason("x: something odd") == "other"
    mixed = {"a": {"auto": {"decided": "rejected"}}, "b": {"review": "none"}, "c": {"review": "pending"}}
    text = J.auto_decide_outcome(mixed)
    assert "3 verdict(s): 1 decided by two agreeing providers at 0.8 or more (0 approved, 1 rejected" in text and "2 left for a person" in text and "1 x the first answer needed no review: nothing to decide" in text and "1 x no second opinion was recorded" in text


# --- item 11: Acceptance fallback lines and the parked sites -----------------------------------------------------------------------------------

from contentintel import acceptance as ACC                             # noqa: E402


def _r(source, route, status, **kw):
    return {"source": source, "route": route, "action": "check", "status": status, "items": 1, "elapsed_ms": 5, "code": "", "detail": "", **kw}


def test_a_source_with_only_one_route_says_no_second_route_exists_and_no_evasion_is_used():
    lines = ACC.fallback_lines([_r("x_posts", "apify", "failed", code="403", detail="forbidden"), _r("reddit", "api", "passed")])
    assert lines == ["  fallback for x_posts/apify (failed): no second route is configured for this source: it is read only through this route, so while it failed the source is unread (explicit; no evasion, no disguised identity is used or planned)"]


def test_a_source_with_a_working_second_route_says_it_is_still_read_and_a_dead_pair_says_unread():
    ok = ACC.fallback_lines([_r("meta_ads", "browser", "failed"), _r("meta_ads", "apify", "passed")])
    assert ok == ["  fallback for meta_ads/browser (failed): other route(s) in this run: apify PASSED (the source is still read)"]
    dead = ACC.fallback_lines([_r("tiktok", "browser", "skipped"), _r("tiktok", "apify", "failed")])
    assert len(dead) == 2 and all("(none passed: the source is unread)" in l for l in dead)
    assert ACC.fallback_lines([_r("reddit", "api", "passed")]) == ["  fallbacks: no route failed or was skipped in this run (explicit zero)"]


def test_the_acceptance_report_prints_the_fallback_lines_and_parks_boss_and_xiaohongshu_without_asking_for_anything():
    text = ACC.format_results([_r("x_posts", "apify", "failed", code="403", detail="forbidden")], {})
    assert "fallback for x_posts/apify (failed): no second route is configured" in text
    assert "Boss and Xiaohongshu: PARKED (no setup possible on a hosted runner)" in text and "no login or cookie is asked for" in text and "not a failure" in text


# --- items 9 and 10: the in-use audit (static wiring evidence) --------------------------------------------------------------------------------

from pathlib import Path                                                # noqa: E402
from contentintel import inuse_audit as IU                              # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def test_every_outside_repo_feature_in_the_real_repository_is_called_by_production_code():
    rows = {(r[1], r[0]): r for r in IU.audit(REPO)}
    assert len(rows) == len(IU.ENTRIES) >= 17
    bad = [r for r in rows.values() if not r[2].startswith("IN USE")]
    assert bad == []                                                    # ArcReel's ledger and storyboard, OpenMontage's choice, manifest and gates, Agent-Reach, Scrapling, FreeLLMAPI, the skills: all wired
    om = {r[0]: r for r in IU.audit(REPO) if r[1] == "OpenMontage"}
    assert "contentintel/batch3_cli.py" in om["pipeline manifest: every step, hash in, hash out"][3] and "contentintel/ai/router.py" in om["scored provider choice (seven weighted dimensions)"][3]
    assert "contentintel/mpt.py" in om["quality gates between steps"][3]


def test_the_six_batch_one_repositories_are_each_in_the_audit_and_wired():
    batch1 = {r[1].split(" (")[0] for r in IU.audit(REPO) if "(Batch 1)" in r[1]}
    assert batch1 == {"last30days", "yt-dlp", "ReelMimic", "OmniRoute", "Openverse", "Opus-5.5 video prompts"}
    assert all(r[2] == "IN USE (wired)" for r in IU.audit(REPO) if "(Batch 1)" in r[1])
    assert len(IU.ENTRIES) == 26


def test_a_feature_nothing_calls_is_defined_only_and_a_missing_one_is_not_found(tmp_path):
    (tmp_path / "contentintel" / "ai").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / "contentintel" / "openmontage.py").write_text("def choose(c):\n    return c\n\nclass Manifest:\n    pass\n")
    (tmp_path / "contentintel" / "other.py").write_text("import contentintel.openmontage as OM\nx = OM.choose([1])\n")
    (tmp_path / "contentintel" / "inuse_audit.py").write_text("OM.Manifest(\n")                    # the audit never counts itself
    got = {r[0]: r for r in IU.audit(tmp_path)}
    assert got["scored provider choice (seven weighted dimensions)"][2] == "IN USE (wired)" and "contentintel/other.py" in got["scored provider choice (seven weighted dimensions)"][3]
    assert got["pipeline manifest: every step, hash in, hash out"][2].startswith("DEFINED ONLY") and "not in use" in got["pipeline manifest: every step, hash in, hash out"][3]
    assert got["billing ledger: price catalogue of every model"][2] == "NOT FOUND"
    text = "\n".join(IU.lines(tmp_path))
    assert "static wiring evidence" in text and "not that a live run used it" in text and f"1 of {len(IU.ENTRIES)} feature(s) wired, 1 defined only" in text


def test_the_audit_workflow_is_manual_read_only_and_exits_non_zero_for_a_gap():
    wf = (REPO / ".github" / "workflows" / "in-use-audit.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in wf and "contents: read" in wf and "python -m contentintel.inuse_audit" in wf and "secrets." not in wf
    assert IU.main.__code__.co_consts and "return 0 if all(" in Path(IU.__file__).read_text(encoding="utf-8")


# --- item 8: the Phase 2 pre-move check --------------------------------------------------------------------------------------------------------

from contentintel import premove as PM                                  # noqa: E402


def test_every_pre_move_check_passes_on_the_real_repository_and_names_only_secret_names():
    rows = PM.checks(REPO)
    assert len(rows) == 11 and [r for r in rows if not r[1]] == []
    text = "\n".join(PM.lines(REPO))
    assert "pre-move check: 11 of 11 pass" in text and "WRITE_API_TOKEN, GOOGLE_SERVICE_ACCOUNT_JSON; optional KV LOCKS; none is needed or asked now" in text
    assert "waits for Harish saying \"move\"" in text and "no card" in text and "BEGIN" not in text
    assert "only the switch-on can prove:" in text and "the first real write from the page" in text


def test_a_missing_piece_fails_its_check_and_a_secret_value_in_the_config_is_refused(tmp_path):
    (tmp_path / "cloudflare-worker").mkdir()
    (tmp_path / "cloudflare-worker" / "worker.js").write_text('"/healthz" "/read" ACTIONS token.length < 24 size < 10 env.LOCKS per instance')
    (tmp_path / "cloudflare-worker" / "wrangler.toml").write_text("# WRITE_API_TOKEN GOOGLE_SERVICE_ACCOUNT_JSON\n\"private_key\": \"x\"")
    got = {r[0]: r for r in PM.checks(tmp_path)}
    assert got["Worker present with /healthz, /read and a write route"][1] and got["Worker refuses a weak token (24+ characters, 10+ different)"][1]
    assert not got["wrangler.toml names the secrets and holds no secret value"][1]                       # a private key in the config fails
    assert not got["Pages front end exists (read view and decision/controls forms)"][1] and not got["brand sheet ids come from one generated file"][1]
    assert sum(1 for r in got.values() if r[1]) < 11


def test_the_audit_workflow_also_runs_the_pre_move_check():
    wf = (REPO / ".github" / "workflows" / "in-use-audit.yml").read_text(encoding="utf-8")
    assert "python -m contentintel.premove" in wf


# --- item 17: the AI lanes audit ---------------------------------------------------------------------------------------------------------------

def test_the_lanes_audit_says_where_claude_stands_in_every_lane_and_flags_one_that_is_not_last(tmp_path):
    rows = {r[0]: r for r in IU.lane_audit(REPO)}
    assert rows["strategic_reasoning"][1].startswith("Claude LEADS on purpose") and rows["strategic_reasoning"][2] == 0
    assert "Claude is the LAST fallback" in rows["research_extraction"][1] and rows["research_extraction"][2] == 5
    assert not any("IN THE CHAIN" in r[1] for r in rows.values())                       # no lane in the repository has Claude ahead of a free route
    (tmp_path / "ai_lanes.yaml").write_text("lanes:\n  a:\n    chain:\n      - {provider: claude, model: m}\n      - {provider: groq, model: g}\n  b:\n    chain:\n      - {provider: groq, model: g}\n      - {provider: claude, model: m}\n  c:\n    claude_leads: true\n    chain: []\n  d:\n    chain:\n      - {provider: groq, model: g}\n")
    got = {r[0]: r[1] for r in IU.lane_audit(tmp_path)}
    assert got["a"] == "Claude is IN THE CHAIN at position 1 of 2 (not last: a flag)" and got["b"] == "Claude is LAST in the chain (after the free routes)"
    assert got["c"].startswith("Claude LEADS") and got["d"].startswith("NO Claude fallback in the lane itself")
    text = "\n".join(IU.lane_lines(tmp_path))
    assert "4 lane(s): 1 with Claude last, 1 where Claude leads on purpose, 1 without a Claude fallback, 1 flagged" in text and "never by hand" in text
    assert IU.lane_lines(tmp_path / "nowhere") == ["ai lanes audit: ai_lanes.yaml not found (explicit)"]


# --- item 17: every job line says whether Claude was used, and one closing line says how many jobs it answered ----------------------------------

def test_each_job_line_says_whether_claude_was_used_and_a_closing_line_counts_them(tmp_path, capsys):
    import json
    from contentintel.ai import job_report as JR
    (tmp_path / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-12": {"groq": {"failures": 0, "by_lane": {"a_json": {"requests": 4}, "b_json": {"requests": 1}}},
                                                                              "claude": {"failures": 0, "by_lane": {"b_json": {"requests": 2}}}}}}))
    lines = JR.job_lines(tmp_path, "2026-12-12T10:00:00Z")
    assert lines[0].endswith("; Claude: not used") and "AI job a_json: answered by groq (4 of 4 call(s))" in lines[0]
    assert "AI job b_json: answered by claude (2 of 3 call(s))" in lines[1] and lines[1].endswith("; Claude (the last resort, or the lane's own lead): 2 call(s)")
    assert JR.closing_line(tmp_path, "2026-12-12T10:00:00Z") == "AI jobs: 2 job(s) called today; Claude was used in 1 (b_json); every other job was answered by the free pool (lanes that lead with Claude by design are listed in the lanes audit)"
    assert JR.closing_line(tmp_path, "2026-12-20T00:00:00Z") == ""
    JR.print_jobs(str(tmp_path), "2026-12-12T10:00:00Z")
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 3 and out[-1].startswith("AI jobs: 2 job(s) called today")


# --- item 17: the wrong-brand-data monitor ------------------------------------------------------------------------------------------------------

def _two_brands(tmp_path):
    b, d = tmp_path / "brands", tmp_path / "data"
    for slug, name, dom in (("alpha", "Alpha Goods", "alphagoods.com"), ("bravo", "Bravo Bites", "bravobites.com"), ("tiny", "Ab", "a.b")):
        (b / slug).mkdir(parents=True)
        (b / slug / "brand.yaml").write_text(f"slug: {slug}\nname: {name}\ndomain: {dom}\n")
    return str(d), str(b), d


def test_a_file_that_names_another_brand_is_flagged_and_written_down_without_deleting(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _two_brands(tmp_path)
    (d / "alpha" / "ideabank").mkdir(parents=True)
    (d / "bravo" / "briefs").mkdir(parents=True)
    own = d / "alpha" / "ideabank" / "items.json"
    own.write_text('{"x": "Alpha Goods makes it easy"}')
    bad = d / "bravo" / "briefs" / "b1.md"
    bad.write_text("Open on a shot of the AlphaGoods.com page. Then Bravo Bites.")
    found = BG.scan(data, brands)
    assert [(f[0], f[1], f[2]) for f in found] == [("bravo", "bravo/briefs/b1.md", "alpha")]
    assert BG.correct(found, data) == [str(d / "bravo" / "wrong_brand_flags.json")]
    flags = json.loads((d / "bravo" / "wrong_brand_flags.json").read_text())["flagged"]
    assert flags[0]["names_brand"] == "alpha" and "Alpha" in flags[0]["snippet"] and bad.exists() and own.exists()
    assert BG.lines(found, brands)[0] == "wrong-brand monitor: 1 file(s) of 3 brand(s) name another brand"
    assert BG.main([data, brands]) == 1
    bad.write_text("clean")
    assert BG.main(["--propose", data, brands]) == 0 and json.loads((d / "bravo" / "wrong_brand_flags.json").read_text()) == {"flagged": []} or not (d / "bravo" / "wrong_brand_flags.json").exists()


def test_the_monitor_ignores_short_terms_whole_word_misses_and_a_brands_own_name(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _two_brands(tmp_path)
    assert "tiny" in BG.brand_terms(brands) and BG.brand_terms(brands)["tiny"] == []
    (d / "bravo" / "briefs").mkdir(parents=True)
    (d / "bravo" / "briefs" / "a.md").write_text("A tab to the alphagoodsy thing; an Ab and an a.b link; Bravo Bites rocks")
    assert BG.scan(data, brands) == []
    assert BG.main([str(tmp_path / "nodata"), str(tmp_path / "nobrands")]) == 0


def test_a_brand_name_that_contains_another_brands_name_is_not_a_finding_and_a_prefix_in_a_longer_word_is_ignored(tmp_path):
    from contentintel import brand_guard as BG
    data, brands, d = _two_brands(tmp_path)
    (Path(brands) / "gamma").mkdir()
    (Path(brands) / "gamma" / "brand.yaml").write_text("slug: gamma\nname: Alpha Goods Plus\ndomain: gammaplus.com\n")
    (d / "gamma" / "briefs").mkdir(parents=True)
    (d / "gamma" / "briefs" / "g.md").write_text("Alpha Goods Plus is the one")
    assert BG.scan(data, brands) == []
    (d / "bravo" / "briefs").mkdir(parents=True)
    (d / "bravo" / "briefs" / "w.md").write_text("see xalphagoods and alphagoodsy only")
    assert BG.scan(data, brands) == []


def test_the_audit_workflow_runs_the_wrong_brand_monitor_and_keeps_the_exit_code():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "in-use-audit.yml").read_text()
    assert "python -m contentintel.brand_guard --read-only 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?" in wf


# --- Follow-up 44 section 10 and item 12: which Apify account each key is, and a $0 key is never "spent first" -------------------------------------

def test_a_key_with_less_than_the_smallest_call_left_is_never_called_spent_first_and_is_said_to_be_skipped():
    from contentintel import apify as A
    readings = [{"used": 4.996, "limit": 5.0, "ends": "2026-12-15"}, {"used": 4.81, "limit": 5.0, "ends": "2026-12-18"}, {"used": 0.53, "limit": 5.0, "ends": "2027-01-01"}]
    lines = A.bounds_lines(readings, "2026-12-14")
    assert "$0.00 left; cycle ends 2026-12-15 (1 day(s)) ; $0.00 is below the $0.25 smallest call: nothing is spent on this key" in lines[0] and "spent first" not in lines[0]
    assert "$0.19 left" in lines[1] and "$0.19 is below the $0.25 smallest call: nothing is spent on this key" in lines[1] and "spent first" not in lines[1]
    assert "$4.47 left; cycle ends 2027-01-01 (18 day(s)) ; next to lapse with money left: spent first" in lines[2]


def test_every_bounds_line_names_the_account_of_its_key_or_says_plainly_why_not():
    from contentintel import apify as A
    readings = [{"used": 1.0, "limit": 5.0, "ends": "2026-12-20"}, {"used": 1.0, "limit": 5.0, "ends": "2026-12-21"}, None, {"used": 1.0, "limit": 5.0, "ends": "2026-12-22"}]
    who = [{"username": "alice_a", "email": "alice@example.com", "error": ""}, {"username": "", "email": "", "error": "ProviderError: 401 unauthorised"}, {"username": "carol", "email": "", "error": ""}, None]
    lines = A.bounds_lines(readings, "2026-12-14", identities=who)
    assert lines[0].startswith("  apify bounds key 1: allowance $5.00") and "alice" not in lines[0]          # ANSWERS J13 (owner decision 30 Dec 2026): the key number only; neither user name nor e-mail
    assert lines[1].startswith("  apify bounds key 2 (account: could not be read (ProviderError: 401 unauthorised)): allowance $5.00")
    assert lines[2] == "  apify bounds key 3: usage could not be read: no bound can be checked for this key (explicit)"
    assert lines[3].startswith("  apify bounds key 4 (account: not asked): allowance $5.00")
    assert lines[4].startswith("  apify bounds total:")
    assert not any("apify bounds key 1 (" in l for l in A.bounds_lines(readings, "2026-12-14"))                         # no identities asked: the line is as it was


def test_the_identity_is_read_from_apifys_users_me_cached_never_prints_the_key_and_a_failure_is_said(monkeypatch):
    from contentintel import apify as A
    from contentintel.providers import ProviderError
    calls = []
    key = A.Apify("apify_api_SECRETVALUE123")

    def ok(self, method, url, **kw):
        calls.append(url)
        return {"data": {"username": "bob_b", "email": "bob@example.com", "token": "apify_api_SECRETVALUE123"}}
    monkeypatch.setattr(A.Apify, "_call", ok)
    who = key.identity()
    assert who == {"username": "bob_b", "email": "bob@example.com", "error": ""} and calls == [f"{key.base}/users/me"] and key.identity() is who and len(calls) == 1
    assert "SECRETVALUE" not in A.identity_text(who)
    bad = A.Apify("apify_api_OTHERSECRET999")

    def fail(self, method, url, **kw):
        raise ProviderError("401 bad key apify_api_OTHERSECRET999")
    monkeypatch.setattr(A.Apify, "_call", fail)
    w = bad.identity()
    assert w["username"] == "" and w["error"].startswith("ProviderError") and "OTHERSECRET999" not in A.identity_text(w)
    empty = A.Apify("k3")
    monkeypatch.setattr(A.Apify, "_call", lambda self, m, u, **kw: {"data": {}})
    assert "names no username or email" in empty.identity()["error"]


def test_the_budget_report_carries_every_keys_account_and_an_unreadable_one_does_not_stop_the_rest():
    from contentintel import apify as A

    class K:
        def __init__(self, ident, reading):
            self.i, self.r, self.usage_error = ident, reading, ""

        def usage(self):
            return self.r

        def identity(self):
            return self.i

    class Pool:
        def __init__(self, keys):
            self.clients = keys

        def usages(self):
            return [k.usage() for k in self.clients]
    ok = {"used": 1.0, "limit": 5.0, "ends": "2026-12-30"}
    lines, left = A.budget_report(Pool([K({"username": "u1", "email": "e1@x.io", "error": ""}, ok), K({"username": "", "email": "", "error": "TimeoutError: slow"}, ok)]))
    bounds = [l for l in lines if "apify bounds key" in l]
    assert "u1" not in bounds[0] and "e1@x.io" not in bounds[0] and bounds[0].startswith("  apify bounds key 1:") and "(account: could not be read (TimeoutError: slow))" in bounds[1] and left == 8.0          # ANSWERS J13: key number only; a read failure is still said


# --- Follow-up 45 items 2 and 7: the engine chain as a route of the older collectors, in a measured order per site, switching itself -------------------------------------------------------

def _collect2(tmp_path, store_, brand, cfg_, settings_, factory, reader, engine, order, sources=("meta_ads",)):
    TA.write_research(tmp_path, brand, {"track_own_brand": False, **TA.ONE})
    return COLL.run_collect([brand], store_, browser_factory=factory, creds=TA.CREDS, settings=settings_, browser_cfg=cfg_, ledger_cls=RES.Ledger, sources=list(sources), now=TA.NOW, run_id="run1",
                            root=str(tmp_path / "brands"), apify=None, backend="browser", page_reader=reader, engine_reader=engine, order_state=order)


HTML = '<html><body><a href="/ads/library/?id=7">A creative ad worth saving</a> <a href="/privacy">Privacy and cookies policy</a> <a href="https://other.com/a/b">Elsewhere entirely</a> <a href="/p/2"><span>Second   real post</span> here</a></body></html>'


def test_html_link_rows_keep_only_same_site_titled_links_once_and_invent_no_numbers():
    rows = PF.html_link_rows("meta_ads", "https://www.facebook.com/ads/library/", HTML + HTML)
    assert [r["url"] for r in rows] == ["https://www.facebook.com/ads/library/?id=7", "https://www.facebook.com/p/2"]
    assert rows[1]["title"] == "Second real post here" and all(r["found_via"] == "engine_chain" and r["likes"] is None and "address and title only" in r["details"] for r in rows)


def test_the_route_order_is_measured_per_site_and_switches_by_itself_when_the_first_route_keeps_coming_back_empty():
    state = {}
    assert PF.route_order(state, "meta_ads") == (["page_reader", "engine_chain"], "fallback order for meta_ads: page_reader then engine_chain (nothing measured yet: the default order)")
    for _ in range(2):
        PF.record_route(state, "meta_ads", "page_reader", False, "2026-12-15")
    PF.record_route(state, "meta_ads", "engine_chain", True, "2026-12-15")
    order, line = PF.route_order(state, "meta_ads")
    assert order == ["engine_chain", "page_reader"] and "page_reader delivered 0x, empty 2x" in line and "engine_chain delivered 1x, empty 0x" in line
    assert PF.route_order(state, "tiktok")[0] == ["page_reader", "engine_chain"]                       # another site keeps its own record


def test_the_engine_chain_is_asked_when_the_page_reader_reads_nothing_and_the_choice_is_remembered(tmp_path, store, swov, cfg, settings):
    order, asked = {}, []
    f = TC.world(cfg, meta={})
    result = _collect2(tmp_path, store, swov, cfg, settings, f, lambda u: "", lambda u: asked.append(u) or (HTML, "read by chrome after agent_browser failed (blocked)"), order)
    line = [n for n in result.notes if n.startswith("collector routes: meta_ads")][0]
    assert asked and "delivered by engine_chain (a fallback: the first route did not deliver)" in line and "page_reader: returned nothing" in line and "engine_chain: 2 item(s)" in line
    assert any("fallback order for meta_ads: page_reader then engine_chain" in n for n in result.notes)
    assert order["meta_ads"]["page_reader"]["empty"] == 1 and order["meta_ads"]["engine_chain"]["delivered"] == 1
    detail = [r.detail for r in result.brands[swov.slug] if r.source == "meta_ads"][0]
    assert "2 items from the engine chain (a fallback: address and title only, no numbers)" in detail


def test_a_learned_order_asks_the_engine_chain_first_and_stops_there_when_it_delivers(tmp_path, store, swov, cfg, settings):
    order = {"meta_ads": {"page_reader": {"delivered": 0, "empty": 3, "last": ""}, "engine_chain": {"delivered": 2, "empty": 0, "last": ""}}}
    asked = []
    result = _collect2(tmp_path, store, swov, cfg, settings, TC.world(cfg, meta={}), lambda u: asked.append("reader") or "", lambda u: (HTML, "read by agent_browser"), order)
    assert asked == [] and any("fallback order for meta_ads: engine_chain then page_reader" in n for n in result.notes)
    assert order["meta_ads"]["engine_chain"]["delivered"] == 3


def test_a_login_wall_never_reaches_the_engine_chain_and_the_chain_answers_nothing_when_it_has_no_pages(tmp_path, store, swov, cfg, settings):
    asked = []
    f2 = TA.world(cfg)
    TA.expired_instagram(cfg, f2)
    _collect2(tmp_path, store, swov, cfg, settings, f2, lambda u: "", lambda u: asked.append(u) or (HTML, "x"), {}, sources=("instagram",))
    assert asked == []
    assert PF.read_task_engines(COLL.Task("tiktok", "s", {"hashtags": ["a"]}, "k"), lambda u: (HTML, "x")) == ([], ["no public page address in this task (nothing to read)"])
    assert PF.read_task_engines(COLL.Task("tiktok", "s", {"urls": ["https://t.example/a"]}, "k"), None) == ([], ["not tried: no engine chain is set up in this run"])
    rows, steps = PF.read_task_engines(COLL.Task("tiktok", "s", {"urls": ["https://t.example/a", "https://t.example/b"]}, "k"), lambda u: (_ for _ in ()).throw(RuntimeError("boom")) if u.endswith("a") else (HTML.replace("/p/2", "/p/9"), "read by chrome"))
    assert steps[0].startswith("t.example: failed: RuntimeError") and "read by chrome" in steps[1] and rows


def test_the_collect_command_hands_the_collectors_the_engine_chain_and_saves_the_learned_order():
    src = open("contentintel/cli.py", encoding="utf-8").read()
    assert "engine_reader=_engine_reader(), order_state=_order_state" in src and "_pf.save_order(store.data_dir, _order_state)" in src and "_pf.default_engine_reader()" in src
