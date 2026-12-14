"""Follow-up 38 (Update 90 / v37): Inspiration reads the open web, TikTok and Instagram through the public search, in the shared item shape; behavioural."""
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
    readings = [{"used": 4.9, "limit": 5.0, "ends": "2026-12-15"}, {"used": 0.5, "limit": 5.0, "ends": "2026-12-20"}, {"used": 4.2, "limit": 4.0, "ends": "2026-12-01"}, None]
    lines = A.bounds_lines(readings, "2026-12-14")
    text = "\n".join(lines)
    assert "key 1: allowance $5.00 against the expected $5.00: within bounds; $0.10 left; cycle ends 2026-12-15 (1 day(s)) ; next to lapse with money left: spent first" in text
    assert "key 2: allowance $5.00" in text and "within bounds; $4.50 left; cycle ends 2026-12-20 (6 day(s))" in text and "spent first" not in lines[1]
    assert "key 3: allowance $4.00 against the expected $5.00: DIFFERENT (said only: no cap was changed)" in text and "already past: the reading is stale, nothing is spent on it" in text
    assert "key 4: usage could not be read: no bound can be checked for this key (explicit)" in text
    assert "apify bounds total: $14.00 across 3 readable key(s) against the expected $20.00 for four keys: not comparable or different (said only)" in text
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
    assert any(l.startswith("  apify bounds key 1:") for l in lines) and any("apify bounds total" in l for l in lines) and left == 4.0
