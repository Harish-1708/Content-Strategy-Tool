"""FOLLOW-UP 65 (Update 117 / v64): the Apify numbers follow the live keys (no fixed 5 x $5), one per-key reconciliation, the yield throttle that can never starve all intake, the Reddit archive 422 retry, optional-step failures named in the
Collect result, the brand roster, parallel adaptation, the Sheets Methods tab + priority + header proof on a 0-row update, the yaml-switch sweep, the catch-map merge source and the stale-push check."""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


# ---- item 2: the pacing follows the live keys ---------------------------------------------------------------------------------------------------------

def test_the_plan_follows_the_live_key_count_and_dollars_and_the_fallback_is_said_loudly():
    from contentintel import apify_budget as AB
    assert AB.shared_items() == 3625 and AB.plan()["voice"]["per_day"] == 134              # nothing read: the fallback numbers, unchanged
    fb = AB.pacing_lines()
    assert len(fb) == 1 and "!! PACING FALLBACK, counts as PARTLY and never as Passed" in fb[0] and "no key could be read" in fb[0]
    __import__("conftest").reset_live_pool()
    AB.set_live_pool(3, 15.0)                                                              # key 1 lapsed: three keys of five dollars
    assert AB.shared_items() == 2175 and AB.plan()["voice"]["items"] == 750 and AB.plan()["collect"]["usd"] == 4.5
    __import__("conftest").reset_live_pool()
    AB.set_live_pool(4, 40.0)                                                              # keys that hold ten dollars each: the plan follows the DOLLARS, not 5 per key
    assert AB.plan()["voice"]["usd"] == 10.0 and AB.raise_for(4) == 1400
    live = AB.pacing_lines()
    assert len(live) == 1 and live[0].startswith("apify pacing: LIVE: 4 key(s) whose cycle has not ended hold $40.00 a month") and "FALLBACK" not in live[0]
    assert AB.plan(5)["voice"]["usd"] == 12.5                                              # an explicit key count still wins


def test_a_cycle_that_has_ended_is_not_a_live_key():
    from contentintel import apify_budget as AB
    r = [{"used": 0, "limit": 5, "ends": "2026-12-18"}, {"used": 1, "limit": 5, "ends": "2027-01-15"}, {"used": 0, "limit": 5, "ends": "2026-12-20"}, None]
    assert AB.live_pool_from(r, "2026-12-20") == (2, 10.0)                                 # key 1 ends TODAY (still live today); the one that ended 12-18 and the unreadable one are not counted
    assert AB.live_pool_from(r, "2026-12-21") == (1, 5.0)
    assert AB.live_pool_from(r, "") == (3, 15.0)


def test_the_gateway_read_sets_the_live_pool_and_the_run_prints_it(monkeypatch):
    from contentintel import apify_gateway as GW, apify_budget as AB, two_way as TW
    __import__("conftest").reset_live()
    cfg = GW.load_config()

    class C:
        def __init__(self, t):
            self.t = t

        def usage(self):
            return {"used": 1.0, "limit": 5.0, "ends": "2027-01-15"} if self.t != "T3" else {"used": 0.0, "limit": 5.0, "ends": "2026-12-18"}
    rd = GW.live_readings(cfg, environ={"APIFY_TOKEN": "T1", "APIFY_TOKEN_2": "T2", "APIFY_TOKEN_3": "T3"}, client_factory=C)
    monkeypatch.setattr(GW, "live_readings", lambda c, environ=None, client_factory=None: rd)
    assert GW.live_total(cfg, {}, "2026-12", "2026-12-20") == int(8.0 * 145)                   # 4 + 4 dollars on the two keys whose cycle has not ended; the one that ended counts 0
    assert AB.live_keys() == 2 and "2 key(s) whose cycle has not ended hold $10.00 a month" in AB.pacing_lines()[0]
    lines = TW.apify_gateway_lines({}, "2026-12", "2026-12-20")
    assert any(l.startswith("apify pacing: LIVE: 2 key(s)") for l in lines)
    __import__("conftest").reset_live()


# ---- item 3d: one per-key reconciliation --------------------------------------------------------------------------------------------------------------

def test_the_pool_reconciliation_adds_up_the_same_rows_and_counts_dry_keys_and_accounts_together():
    from contentintel import apify_budget as AB
    readings = {"key1": {"used": 5.0, "limit": 5.0, "ends": "2026-12-20"}, "key2": {"used": 1.0, "limit": 5.0, "ends": "2027-01-15"}, "key3": {"used": 0.0, "limit": 5.0, "ends": "2026-12-18"},
                "key4": {"used": 5.0, "limit": 5.0, "ends": "2027-01-01"}, "key5": "no secret"}
    accounts = {"key1": "a", "key2": "b", "key3": "c", "key4": "a", "key5": ""}
    lines = AB.pool_reconcile_lines(AB.pool_rows(readings, "2026-12-20", accounts))
    text = "\n".join(lines)
    assert "key3: cycle ended 2026-12-18: the reading ($5.00 left) is stale, COUNTED AS $0.00" in text and "(account" not in text          # ANSWERS J13: key numbers only
    assert "key5: its secret is not set in this run: NOT COUNTED ($0.00)" in text
    assert "total counted: $0.00 + $4.00 + $0.00 = $4.00 on 3 key(s) / 2 account(s); not counted: 2 key(s) (key3 ended, key5 no secret)" in text and "MISMATCH" not in text
    assert "keys with no money to spend (under $0.25, counting not-counted keys): 4 key(s) on 3 account(s): key1, key3, key4, key5" in text


def test_the_budget_headline_and_the_reconciliation_agree_once_a_date_is_given_and_nothing_changes_without_one():
    from contentintel import apify as A

    class K:
        def __init__(self, r):
            self.r = r

        def usage(self):
            return self.r

        def identity(self):
            return {"username": "u", "email": "", "error": ""}

    class Pool:
        def __init__(self, rs):
            self.clients = [K(r) for r in rs]

        def usages(self):
            return [c.usage() for c in self.clients]
    rs = [{"used": 0.0, "limit": 5.0, "ends": "2026-12-18"}, {"used": 1.0, "limit": 5.0, "ends": "2027-01-15"}, {"used": 0.0, "limit": 5.0, "ends": "2027-01-01"}]
    old_lines, old_left = A.budget_report(Pool(rs))
    assert old_left == 14.0 and "$14.00 left of $15.00 across 3 key(s)" in old_lines[0] and not any("pool reconcile" in l for l in old_lines)          # no date: as before
    lines, left = A.budget_report(Pool(rs), "2026-12-20")
    assert left == 9.0 and "$9.00 left of $10.00 across 2 key(s)" in lines[0] and "1 key(s) with an ended cycle are NOT counted (stale reading)" in lines[0]
    assert any("total counted: $4.00 + $5.00 = $9.00 on 2 key(s)" in l for l in lines)                    # the headline and the reconciliation are ONE number


def test_live_lines_carry_the_reconciliation_before_the_pool_line_and_use_the_dollar_rate_not_a_fixed_five():
    from contentintel import apify_gateway as GW
    cfg = {**GW.load_config(), "keys": [{"name": "key1", "account": "a", "lapses": "2026-12-20"}, {"name": "key2", "account": "a", "lapses": "2027-01-15"}], "items_per_usd": 100, "items_per_key": 725}
    lines = GW.live_lines(cfg, "2026-12-20", {"key1": {"used": 5.0, "limit": 5.0, "ends": "2026-12-20"}, "key2": {"used": 5.0, "limit": 5.0, "ends": "2027-01-15"}})
    assert lines[-1].startswith("apify pool LIVE: 2 key(s) read, $0.00 left") and any("keys with no money to spend" in l and "2 key(s) on 1 account(s)" in l for l in lines)
    lines = GW.live_lines(cfg, "2026-12-20", {"key1": {"used": 0.0, "limit": 5.0, "ends": "2026-12-20"}, "key2": {"used": 0.0, "limit": 5.0, "ends": "2027-01-15"}})
    assert "= about 1000 item(s) at 100 per dollar" in lines[-1]


# ---- item 3b: the yield throttle never starves all intake --------------------------------------------------------------------------------------------

def _ledger(tmp_path, monkeypatch, rows):
    from contentintel import yield_ledger as YL
    monkeypatch.setenv("CONTENTINTEL_YIELD_FILE", str(tmp_path / "y.json"))
    for source, n in rows.items():
        for _ in range(n[0]):
            YL.record(source, asked=n[1], kept=n[2])
    return YL


def test_a_throttled_source_is_lifted_to_its_full_ask_every_third_ask(tmp_path, monkeypatch):
    YL = _ledger(tmp_path, monkeypatch, {"collect/a": (4, 10, 0), "collect/b": (4, 10, 6)})              # a keeps nothing, b keeps well
    seen = [YL.throttle("collect", "a", 20, floor=0.5, min_runs=3, lift_every=3) for _ in range(5)]
    assert [n for n, _l in seen] == [10, 10, 10, 20, 10]
    assert "yield throttle: collect/a kept 0 of 40 asked" in seen[0][1] and "1 of 3 throttled asks before a full-ask lift" in seen[0][1]
    assert seen[3][1].startswith("yield throttle LIFT: collect/a was throttled 3 times in a row") and "FULL 20" in seen[3][1]
    assert YL.throttle("collect", "b", 20)[0] == 20                                                        # a source that works is asked exactly what it asked
    n, line = YL.throttle("collect", "a", 20, lift_every=0)
    assert n == 10 and "LIFT" not in line                                                                   # 0 = never lift (owner setting)


def test_when_every_tracked_source_is_under_the_line_none_is_throttled(tmp_path, monkeypatch):
    YL = _ledger(tmp_path, monkeypatch, {"collect/a": (4, 10, 0), "collect/b": (4, 10, 1), "collect/c": (4, 10, 0)})
    for name in "abc":
        n, line = YL.throttle("collect", name, 20)
        assert n == 20 and line.startswith("yield throttle SUSPENDED: every one of the 3 tracked source(s) of collect is under the 30% line") and f"collect/{name} is asked the FULL 20" in line
    YL.record("collect/c", asked=10, kept=9)
    YL.record("collect/c", asked=10, kept=9)
    YL.record("collect/c", asked=100, kept=90)
    n, line = YL.throttle("collect", "a", 20)
    assert n == 10 and line.startswith("yield throttle: collect/a")                                       # one source recovered: the throttle is back for the others


def test_the_ladder_prints_what_the_throttle_did(tmp_path, monkeypatch, capsys):
    text = (ROOT / "contentintel/apify.py").read_text()
    assert "lift_every=int(cfg.get(\"yield_lift_every\", 3))" in text and "            print(_yline)" in text
    assert "yield_lift_every: 3" in (ROOT / "apify_gateway.yaml").read_text()


# ---- item 3c: the Reddit archive and the optional steps ------------------------------------------------------------------------------------------------

def test_a_422_from_the_archive_is_asked_again_with_only_the_search_words_and_a_403_is_not_worked_around():
    from contentintel import reddit_archive as RA
    calls = []

    def http422(url):
        calls.append(url)
        return (422, "") if "sort_type" in url else (200, json.dumps({"data": [{"id": "a1", "title": "overalls fit", "selftext": "", "permalink": "/r/x/comments/a1/"}]}))
    rows, note = RA.search("overalls", 5, subreddit="r/streetwear", http=http422)
    assert len(rows) == 1 and note.startswith("the Reddit archive answered HTTP 422 to the full query (sorted, date window); asked again with only the search words and size: HTTP 200; ")
    assert len(calls) == 2 and "sort_type" in calls[0] and "sort_type" not in calls[1] and "subreddit=streetwear" in calls[1]
    rows, note = RA.search("overalls", 5, http=lambda url: (403, ""))
    assert rows == [] and "HTTP 403 (a refusal: not worked around" in note
    rows, note = RA.search("overalls", 5, http=lambda url: (422, ""))
    assert rows == [] and "HTTP 422 to the full query" in note and "HTTP 422" in note.split("asked again")[1]


def test_the_default_archive_http_reports_the_archives_own_status():
    """The conftest replaces the real function in every test, so the REAL one is rebuilt from the module's own source and run with a urlopen that answers 422."""
    from urllib.error import HTTPError
    from urllib.request import Request
    src = (ROOT / "contentintel/reddit_archive.py").read_text()
    code = src[src.index("def _default_http"):src.index("def _iso")]

    def boom(req, timeout=0):
        raise HTTPError("https://x", 422, "Unprocessable", {}, None)
    ns = {"Request": Request, "urlopen": boom, "USER_AGENT": "t"}
    exec(code, ns)                                                                                      # noqa: S102 - the function's own text, nothing else
    assert ns["_default_http"]("https://x/") == (422, "")


def test_a_failed_optional_step_is_named_and_the_collect_counts_as_partly():
    from contentintel import two_way as TW
    ok = TW.optional_step_lines("Facebook Page posts=success;Reddit posts=success;Sheets=skipped")
    assert ok == ["optional steps: Facebook Page posts success, Reddit posts success, Sheets skipped"]
    bad = TW.optional_step_lines("Facebook Page posts=success;Reddit posts=failure;Public engagement=cancelled")
    text = "\n".join(bad)
    assert "OPTIONAL STEP FAILED: Reddit posts (failure): the run is still green because this step is allowed to fail, so this Collect counts as PARTLY and never as Passed" in text
    assert "OPTIONAL STEP FAILED: Public engagement (cancelled)" in text and "::warning title=Optional step failed::Reddit posts ended with failure" in text
    assert "RESULT PARTLY: 2 optional step(s) failed: Reddit posts, Public engagement" in text
    assert TW.optional_step_lines("") == []
    wf = (ROOT / ".github/workflows/collect.yml").read_text()
    assert "OPTIONAL_STEPS:" in wf and "Reddit posts=${{ steps.reddit.outcome }}" in wf and "Facebook Page posts=${{ steps.facebook.outcome }}" in wf


def test_method_accounting_prints_the_optional_step_lines_from_the_environment(tmp_path):
    from contentintel import two_way as TW
    out = TW.method_accounting(str(tmp_path), {TW.PRIMARY: [1, 0], TW.SECONDARY: [0, 0]}, "2026-12-20T00:00:00Z", env={"OPTIONAL_STEPS": "Reddit posts=failure"})
    assert any("OPTIONAL STEP FAILED: Reddit posts (failure)" in l for l in out)


# ---- item 3a: the brand roster ------------------------------------------------------------------------------------------------------------------------

def test_the_roster_names_the_brands_of_the_brands_folder_and_the_strays(tmp_path):
    from contentintel.brands import roster_lines
    brands, data = tmp_path / "brands", tmp_path / "data"
    for slug in ("alpha", "beta"):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {slug}\n")
    (brands / "notabrand").mkdir()
    for d in ("alpha", "kashmir", "_shared"):
        (data / d).mkdir(parents=True)
    sheets = tmp_path / "sheets.yaml"
    sheets.write_text("sheets:\n  alpha: abc\n  gamma: def\n")
    lines = roster_lines(str(brands), str(sheets), str(data))
    text = "\n".join(lines)
    assert lines[0] == "BRAND ROSTER: 2 brand(s) from brands/*/brand.yaml: alpha, beta; Google Sheets wired in sheets.yaml: alpha, gamma"
    assert "BRAND ROSTER WARNING: 'beta' is a brand folder with no sheet in sheets.yaml" in text and "sheets.yaml names 'gamma' but there is no brands/gamma/brand.yaml" in text
    assert "no brand.yaml, so NOT brands and never run: notabrand" in text and "belong to no brand (left alone, never read as brands): kashmir" in text and "_shared" not in text


def test_the_real_roster_is_the_three_clients_and_it_is_printed_by_collect_and_inspiration():
    from contentintel.brands import roster_lines
    first = roster_lines(str(ROOT / "brands"), str(ROOT / "sheets.yaml"), str(ROOT / "tests/fixtures/none"))
    assert first == ["BRAND ROSTER: 3 brand(s) from brands/*/brand.yaml: defi_snacks, duderobe, swoveralls; Google Sheets wired in sheets.yaml: defi_snacks, duderobe, swoveralls"]
    ic = (ROOT / "contentintel/intel_cli.py").read_text()
    assert ic.count("roster_lines as _roster") == 2 and "inspiration per brand (kept this run, adapted for that brand" in ic


# ---- item 3e: parallel adaptation ---------------------------------------------------------------------------------------------------------------------

class _SlowAdaptClient:
    """Answers the mechanism judgment at once and each adaptation after a pause, counting how many adaptations are in flight together."""
    def __init__(self):
        from contentintel import inspiration as INS
        self.INS, self.live, self.peak, self.lock, self.adapted = INS, 0, 0, threading.Lock(), 0

    def json_task(self, system, user, max_tokens=None):
        if system == self.INS.MECH_SYSTEM:
            return {"format": "montage reel", "hook": "POV hook", "structure": "hook then moments", "emotion": "nostalgia", "music_feel": "warm", "occasions": [], "fit": 0.9, "why": "reusable"}
        if system != self.INS.ADAPT_SYSTEM:
            return {}
        with self.lock:
            self.live += 1
            self.peak = max(self.peak, self.live)
        time.sleep(0.05)
        name = user.split("Brand: ")[1].split("\n")[0]
        with self.lock:
            self.live -= 1
            self.adapted += 1
        return {"concept": f"{name} montage", "hook": f"POV: {name}", "moments": ["a", "b", "c"], "music_feel": "warm", "cta": "shop", "claims_needed": []}


def test_the_adaptation_calls_run_side_by_side_and_the_result_is_the_same_as_one_by_one():
    from contentintel import inspiration as INS
    refs = [{"id": f"x-{i}", "source": "inbox", "title": f"t{i}", "text": "", "url": f"u{i}"} for i in range(6)]
    brands = [{"slug": s, "name": n, "sells": "x"} for s, n in (("a", "Alpha"), ("b", "Beta"), ("c", "Gamma"))]
    par = _SlowAdaptClient()
    rec, lines = INS.run({**INS.DEFAULTS, "parallel_judges": 4}, par, refs, brands, "2026-12-20")
    one = _SlowAdaptClient()
    rec1, _ = INS.run({**INS.DEFAULTS, "parallel_judges": 1}, one, refs, brands, "2026-12-20")
    assert par.peak >= 2 and one.peak == 1                                                              # side by side with the default setting, one by one when the owner sets 1
    assert par.adapted == one.adapted == 18 and {i["id"]: sorted(i["adapted"]) for i in rec["items"]} == {i["id"]: sorted(i["adapted"]) for i in rec1["items"]}
    assert any(l == "inspiration: adapting 6 reference(s) for 3 brand(s), up to 4 adaptation call(s) at a time (owner setting parallel_judges; the whole-run clock and the checkpoints still apply)" for l in lines)


# ---- item 4: Sheets Methods + priority + header proof on a zero-row update -----------------------------------------------------------------------------

def _old_sheet(brand_slug="swoveralls"):
    """A spreadsheet shaped like the three live ones read on 2026-12-20: an Idea Bank tab with the five score/method columns but NO priority column, the owner's Decision and Notes, one row with Decision=Use, and NO Methods tab."""
    import fake_sheets as F
    from contentintel import ideabank as ib
    sp = F.FakeSpreadsheet("sid", "Brand sheet", blank_tab=True)
    ws = sp.add_worksheet("Idea Bank", 1000, 60)
    old = [c for c in ib.IDEABANK_COLUMNS if c != "priority"]
    head = old + ["Decision", "Notes"]
    row = ["held-1"] + [""] * (len(head) - 1)
    row[head.index("Decision")] = "Use"
    ws.update(values=[head, row], range_name="A1")
    return sp, ws, head


def test_a_zero_row_sheets_update_adds_priority_and_the_methods_tab_proves_both_and_never_writes_decision(tmp_path):
    from contentintel import sheets as S
    from contentintel.brands import load_brand
    from contentintel.store import Store
    sp, ws, head = _old_sheet()
    before = {c: ws.cells.get((2, i + 1), "") for i, c in enumerate(head)}
    rep = S.update_brand_sheet(load_brand("swoveralls", str(ROOT / "brands")), Store(tmp_path / "data"), sp, "2026-12-20T10:00:00Z")
    notes = "\n".join(rep.notes)
    assert "header proof (swoveralls): columns proof OK: priority=col 53, relevance_score=col 46, resonance_score=col 47, source_method=col 48, lane=col 49, adaptation_note=col 50; Decision=col 51 (untouched: this tool only reads it)" in notes
    assert "methods tab proof (swoveralls): OK: 'Methods' tab present with 2 method row(s) (Primary kept 0, AI kept 0)" in notes
    assert "Methods" in [w.title for w in sp.worksheets()]
    values = ws.get_all_values()
    assert values[0][-1] == "priority" and values[0][head.index("Decision")] == "Decision"                                   # appended at the END: every existing column, Decision included, stays where it was
    assert {c: ws.cells.get((2, i + 1), "") for i, c in enumerate(head)} == before and ws.cells[(2, head.index("Decision") + 1)] == "Use"


def test_the_header_proof_names_priority_and_says_which_columns_are_missing():
    from contentintel import ideabank as ib, sheets as S

    class WS:
        def __init__(self, head):
            self.head = head

        def row_values(self, n):
            return list(self.head)
    full = ["idea_id", "Decision"] + ["priority"] + list(ib.IDEABANK_COLUMNS[-5:])
    assert "columns proof OK: priority=col 3" in S._header_proof(WS(full), "x", False)
    missing = S._header_proof(WS([c for c in full if c != "priority"]), "x", False)
    assert "MISSING priority" in missing
    assert "MISSING" in S._methods_proof(sp_without_methods(), "x", False)


def sp_without_methods():
    import fake_sheets as F
    return F.FakeSpreadsheet("s", "t")


def test_the_methods_tab_is_written_even_with_an_empty_idea_bank():
    src = (ROOT / "contentintel/sheets.py").read_text()
    assert "return [MR.sheet_tab(store.data_dir, brand.slug, bank)]" in src and 'if bank["items"] else []' not in src.split("def _method_tabs")[1].split("def _read_canon_decisions")[0]


# ---- item 5: the yaml-switch sweep ----------------------------------------------------------------------------------------------------------------------

def test_every_key_of_the_fast_yaml_files_is_proved_read_by_a_loader_or_a_named_module():
    from contentintel import config_audit as C
    result = C.sweep(only={"apify_gateway.yaml", "inspiration.yaml", "quality.yaml", "bakeoff.yaml", "claims_gate.yaml", "collect_methods.yaml", "concat.yaml", "mpt.yaml"})
    assert set(result) == {"apify_gateway.yaml", "inspiration.yaml", "quality.yaml", "bakeoff.yaml", "claims_gate.yaml", "collect_methods.yaml", "concat.yaml", "mpt.yaml"}
    assert {f: r["unread"] for f, r in result.items() if r["unread"]} == C.EXPECTED_UNREAD
    assert result["apify_gateway.yaml"]["keys"] >= 23 and not C.raw_read_problems()
    for key in ("prefetch_skip", "require_route_reason", "yield_throttle", "query_cooldown_hours", "yield_lift_every"):
        assert f"gateway.{key}" in result["apify_gateway.yaml"]["proved"], key


def test_the_sweep_catches_a_switch_the_loader_never_reads(tmp_path, monkeypatch):
    from contentintel import config_audit as C
    (tmp_path / "toy.yaml").write_text("gateway:\n  read_me: true\n  ignored: true\nnumber: 3\n")
    mod = type(sys)("toyloader")

    def load(path):
        cfg = yaml.safe_load(Path(path).read_text())
        return {"read_me": cfg["gateway"]["read_me"], "number": cfg["number"]}
    mod.load = load
    monkeypatch.setitem(sys.modules, "toyloader", mod)
    monkeypatch.setitem(C.LOADERS, "toy.yaml", [("toyloader", "load")])
    r = C.sweep(tmp_path, only={"toy.yaml"})["toy.yaml"]
    assert r["unread"] == ["gateway.ignored"] and sorted(r["proved"]) == ["gateway.read_me", "number"]
    assert "!! 1 NOT READ by any code: gateway.ignored" in C.summary_lines({"toy.yaml": r})[0]


def test_the_effective_gateway_settings_are_printed_in_the_collect_result():
    from contentintel import config_audit as C
    line = C.effective_lines()[0]
    assert line.startswith("apify gateway settings in effect") and "prefetch_skip=True" in line and "yield_lift_every=3" in line and "total=3625" in line
    src = (ROOT / "contentintel/two_way.py").read_text()
    assert "C.effective_lines()" in src or "effective_lines" in src


# ---- item 6: queue and catch map ------------------------------------------------------------------------------------------------------------------------

def _fake_gh(bindir, table):
    bindir.mkdir(parents=True, exist_ok=True)
    gh = bindir / "gh"
    gh.write_text("#!/usr/bin/env bash\n" + table)
    gh.chmod(0o755)


def _merge_script():
    wf = yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
    return next(s for s in wf["jobs"]["merge"]["steps"] if s.get("name") == "Merge the slice maps into one catch map")["run"]


def _run_merge(tmp, run_id, artifact_counts, listing, numbers, expect_files, jobs=None):          # ANSWERS-N1: jobs = {run id: count of sabotage jobs that did not end skipped}
    (tmp / ".github/scripts").mkdir(parents=True)
    (tmp / ".github/scripts/result-first-tee.sh").write_text((ROOT / ".github/scripts/result-first-tee.sh").read_text())
    (tmp / "tests/sabotage").mkdir(parents=True)
    (tmp / "tests/sabotage/catch_map.json").write_text(json.dumps({"old-bug": "tests/test_a.py"}))
    cases = "\n".join(f'  *"runs/{i}/jobs"*) echo {n};;' for i, n in (jobs or {}).items()) + "\n" + "\n".join(f'  *"runs/{i}/artifacts"*) echo {n};;' for i, n in artifact_counts.items())
    nums = "\n".join(f'  *"actions/runs/{i} "*|*"actions/runs/{i}") echo {n};;' for i, n in numbers.items())
    _fake_gh(tmp / "bin", f'''case "$1 $2" in
  "run list") echo "{listing}";;
  "run download") mkdir -p obs-slices/sabotage-obs-slice-1; echo '{json.dumps(expect_files)}' > obs-slices/sabotage-obs-slice-1/catch_map.json;;
  "api repos/r/actions/runs/{run_id}") echo {numbers.get(run_id, "")};;
  *) case "$*" in
{cases}
{nums}
  esac;;
esac
''')
    env = {**os.environ, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "x", "REPO": "r", "RUN_ID": str(run_id), "GITHUB_STEP_SUMMARY": str(tmp / "summary.md")}
    done = subprocess.run(["bash", "-c", _merge_script()], cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
    return done.stdout + done.stderr, (tmp / "summary.md").read_text() if (tmp / "summary.md").exists() else ""


def test_the_catch_map_merge_looks_back_to_the_full_sabotage_run_and_names_it(tmp_path):
    # ANSWERS-N1 (owner decision 22 Dec 2026): the look-back is kept for a person's button with NO Tests run named; a Tests run that triggered the merge is read on its own
    out, summ = _run_merge(tmp_path, "", {300: 0, 200: 0, 100: 18}, "300\n200\n100", {100: 1656}, {"new-bug": "tests/test_b.py"}, jobs={100: 9})
    text = out + summ
    assert "no Tests run was named; looking back for the newest finished Tests run on main that has slice maps" in text
    assert "CATCH MAP SOURCE: Tests #1656 (run id 100), the newest finished Tests run on main that has slice maps (no Tests run was named)" in text
    assert "CATCH MAP RESULT: MERGED 1 slice file(s) from Tests #1656: 2 bug(s) mapped to the test file that catches each (1 before)" in text
    assert json.loads((tmp_path / "tests/sabotage/catch_map.json").read_text()) == {"new-bug": "tests/test_b.py", "old-bug": "tests/test_a.py"}
    assert json.loads((tmp_path / "tests/sabotage/catch_map_source.json").read_text())["run_number"] == "1656"


def test_the_catch_map_merge_with_no_slice_maps_anywhere_is_a_notice_never_a_proof(tmp_path):
    # ANSWERS-N1: no slice maps by design is a green NOTICE that says so (it was a red no-op until 22 Dec 2026); it is still never presented as a merge or a proof
    out, summ = _run_merge(tmp_path, "", {300: 0, 200: 0}, "300\n200", {300: 1680}, {})
    text = out + summ
    assert "CATCH MAP SOURCE: none: no finished Tests run on main with slice maps was found in the last 40 runs" in text
    assert "CATCH MAP RESULT: NOTICE:" in text and "::notice title=Catch map: nothing to merge" in text and "MERGED" not in text
    assert (tmp_path / "catchmap-state.txt").read_text().strip() == "notice"
    assert not (tmp_path / "tests/sabotage/catch_map_source.json").exists()


def test_a_full_sabotage_run_that_left_no_slice_map_is_still_a_loud_no_op_never_a_proof(tmp_path):
    out, summ = _run_merge(tmp_path, 300, {300: 0}, "300", {300: 1680}, {}, jobs={300: 20})          # sabotage jobs ran, including the full observatory slices (the fake answers 20 for both job reads)
    text = out + summ
    assert "CATCH MAP RESULT: NO-OP, PARTLY: nothing was merged; this is NOT proof that the catch map is complete" in text and "::warning title=Catch map not merged" in text
    assert (tmp_path / "catchmap-state.txt").read_text().strip() == "noop"


def test_a_cancelled_push_run_never_starts_a_catch_map_merge_and_the_stale_push_check_exists():
    wf = yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
    cond = wf["jobs"]["merge"]["if"]                                                                   # ANSWERS G N20: a cancelled PUSH run still never merges; only a full run (workflow_dispatch) stopped by its time limit is merged
    assert "contains(fromJSON('[\"success\",\"failure\"]'), github.event.workflow_run.conclusion)" in cond and "github.event.workflow_run.conclusion == 'cancelled' && github.event.workflow_run.event == 'workflow_dispatch'" in cond
    assert "event == 'push'" not in cond
    tests = (ROOT / ".github/workflows/tests.yml").read_text()
    assert "PUSH HEAD CHECK: CURRENT" in tests and "PUSH HEAD CHECK: STALE" in tests and 'gh run cancel "$GITHUB_RUN_ID"' in tests and "actions: write" in tests
    assert "SLICES AT ONCE: $AT_ONCE of the 12 main slices run side by side (default 8;" in tests and "TRADE-OFF" in tests
    assert yaml.safe_load(tests)["jobs"]["test"]["steps"][1]["if"] == "${{ github.event_name == 'push' }}"


def test_the_stale_push_check_cancels_a_stale_run_and_leaves_a_current_one(tmp_path):
    wf = yaml.safe_load((ROOT / ".github/workflows/tests.yml").read_text())
    script = next(s for s in wf["jobs"]["test"]["steps"] if str(s.get("name", "")).startswith("Is this still the newest code"))["run"]
    script = script.replace("sleep 45", "true")
    git = tmp_path / "bin"
    git.mkdir()
    (git / "git").write_text('#!/usr/bin/env bash\nprintf "%s\\trefs/heads/main\\n" "$FAKE_HEAD"\n')
    (git / "gh").write_text('#!/usr/bin/env bash\necho "cancel requested: $*" >> "$LOG"\n')
    for f in ("git", "gh"):
        (git / f).chmod(0o755)
    log = tmp_path / "log"

    def run(head):
        env = {**os.environ, "PATH": f"{git}:{os.environ['PATH']}", "FAKE_HEAD": head, "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "77", "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md"), "LOG": str(log), "GH_TOKEN": "x"}
        return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30).stdout
    assert "PUSH HEAD CHECK: CURRENT: this run tests aaaaaaa" in run("a" * 40) and not log.exists()
    out = run("b" * 40)
    assert "PUSH HEAD CHECK: STALE: this run tests aaaaaaa but main is already at bbbbbbb" in out and "cancel requested: run cancel 77" in log.read_text()
    assert "could not read the head" in run("")


# ---- the two checks the first narrow sabotage found nobody was making -----------------------------------------------------------------------------------

def test_the_voice_lane_is_sized_from_the_keys_that_were_read_not_the_secrets_that_are_set(tmp_path, capsys):
    """Three secrets are set, one key cannot be read: the Voice lane must be sized for the 2 live keys (2 x 40 items in a run), and say where the number came from."""
    import contentintel.research_tools as RT2
    from contentintel.store import Store

    class OneKey:
        def __init__(self, r):
            self.r = r

        def usage(self):
            return self.r
    clients = [OneKey({"used": 1.0, "limit": 5.0, "ends": "2027-01-15"}), OneKey({"used": 2.0, "limit": 5.0, "ends": "2027-01-15"}), OneKey(None)]

    class Pool:
        def __init__(self):
            self.clients = clients

        def usages(self):
            return [c.usage() for c in clients]
    orig = RT2.apify_mod.build_apify
    RT2.apify_mod.build_apify = lambda environ: Pool()
    try:
        args = type("A", (), {"apify_cap": None, "brand": "x"})()
        lane, _ = RT2._apify_lane(args, Store(tmp_path / "d"), "2026-12-20T00:00:00Z", {"APIFY_TOKEN": "t"})
    finally:
        RT2.apify_mod.build_apify = orig
    out = capsys.readouterr().out
    assert lane.keys == 2 and lane.per_run == 80, (lane.keys, lane.per_run)
    assert "apify pacing: LIVE: 2 key(s)" in out and "PACING FALLBACK" not in out


def test_the_collect_result_names_the_brands_it_is_about_first(tmp_path):
    import contextlib
    import io
    from contentintel import intel_cli as IC
    data = tmp_path / "data"
    data.mkdir()
    store = type("S", (), {"data_dir": str(data), "load_usage": lambda self: {}})()
    args = argparse.Namespace(brand="all", brands_dir=str(ROOT / "brands"), since="2026-12-19T00:00:00Z")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        IC.run_collect_methods(args, store, "2026-12-20T12:00:00Z")
    first = [l for l in buf.getvalue().splitlines() if l.strip()][0]
    assert first.startswith("BRAND ROSTER: 3 brand(s) from brands/*/brand.yaml") and all(n in first for n in ("defi_snacks", "duderobe", "swoveralls")), first
