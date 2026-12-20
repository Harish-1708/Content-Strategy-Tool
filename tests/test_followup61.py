"""FOLLOW-UP 61 (Update 113 / v60): hook repair shortest first with a checkpoint per hook, the Inspiration checkpoint, AI-stage brand scoping, the route-order line, routes.py wired, live Apify balances."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_hook_repair_asks_the_shortest_hook_first_and_prints_a_checkpoint(monkeypatch, capsys):
    from contentintel import brief as BR
    seen = []

    class Lib:
        def examples(self):
            return []
    monkeypatch.setattr(BR, "_hook_targets", lambda b, l, k: [("c1.hook", 1, "hook", "one two three four five six seven"), ("c2.hook", 2, "hook", "short one")])
    monkeypatch.setattr(BR, "_hook_round", lambda brief, lib, rs, cl, bud, grp, why, shapes, call_seconds=None: (seen.append([t[0] for t in grp]) or ([f"{grp[0][0]} now follows 'X'"], {})))
    notes, changed = BR.repair_hooks({"kind": "video", "concepts": []}, Lib(), None, None, None)
    assert seen[0] == ["c2.hook", "c1.hook"]                                           # shortest first
    out = capsys.readouterr().out
    assert "hook repair: checkpoint: round 1, c2.hook, c1.hook (2, 7 words)" in out and changed >= 1


def test_hook_repair_tells_the_model_each_hooks_length():
    text = (ROOT / "contentintel/brief.py").read_text()
    assert "the rewrite must be at most" in text and "words, the rewrite" in text


def test_inspiration_saves_a_checkpoint_before_adapting_and_the_cli_merges_it_atomically():
    ins = (ROOT / "contentintel/inspiration.py").read_text()
    assert "checkpoint=None" in ins and '_ckpt("after judging on mechanism and marketing, before adapting")' in ins and '_ckpt("time limit")' in ins and "if len(items) % 3 == 0" in ins
    cli = (ROOT / "contentintel/intel_cli.py").read_text()
    assert "checkpoint=_checkpoint" in cli and "tmp.replace(path)" in cli


def test_inspiration_run_calls_the_checkpoint_with_what_is_kept_so_far():
    from contentintel import inspiration as INS
    calls = []
    cfg = dict(INS.load_config("inspiration.yaml")) if hasattr(INS, "load_config") else None
    assert cfg is not None and "parallel_judges" in cfg
    cfg["max_judged"] = 2
    cfg["marketing_per_run"] = 0

    class C:
        def json_task(self, system, user, n):
            return {"format": "f", "hook": "h", "fit": 0.9, "why": "w", "structure": "s", "audience": "a", "verdict": "keep", "score": 0.9, "resonance": 0.9, "originality": 0.9, "trend": None}
    try:
        INS.run(cfg, C(), [{"id": "a", "source": "web", "title": "t", "text": "x", "url": "u", "signals": {}}], [], "2026-12-20T00:00:00Z", previous={}, checkpoint=lambda items, aside: calls.append((len(items), len(aside))))
    except Exception:                                                                    # the scripted client may not satisfy every parser; the first checkpoint comes before any adaptation
        pass
    assert calls and calls[0][0] == 0


def test_a_single_brand_input_scopes_the_ai_stage_to_that_brand(tmp_path):
    from contentintel import intel_cli as IC
    brands = tmp_path / "brands"
    for s in ("a", "b", "c"):
        (brands / s).mkdir(parents=True)
        (brands / s / "brand.yaml").write_text(f"slug: {s}\nname: {s}\nplatform: shopify\ndomain: {s}.com\ncategory_schema: x\n")
    one = argparse.Namespace(brand="b", brands_dir=str(brands))
    allb = argparse.Namespace(brand="all", brands_dir=str(brands))
    assert IC._slugs(one) == ["b"] and IC._slugs(allb) == ["a", "b", "c"] and IC._slugs(argparse.Namespace(brands_dir=str(brands))) == ["a", "b", "c"]
    assert "brands touched: b (single brand" in IC.scope_line(one, ["b"], "AI scout")
    assert "SCOPE LEAK" in IC.scope_line(one, ["a", "b"], "AI scout") and "SCOPE LEAK" not in IC.scope_line(allb, ["a", "b", "c"], "x")
    src = (ROOT / "contentintel/intel_cli.py").read_text()
    body = src.split("def run_inspiration")[1].split("\ndef ")[0]
    assert "slugs = _slugs(args)" in body and "slugs = list_brand_slugs(" not in body


def test_the_route_order_line_counts_reads_by_reason():
    from contentintel import route_ladder as RL
    RL.reset_run()
    assert RL.table_lines()[1].startswith("route order: cookie, free and browser routes first, Apify only on a classified trouble (ENFORCED): 0 Apify read(s)")
    RL.CALLS.extend([{"feature": "f", "actor": "a", "asked": 1, "trigger": "CHALLENGE", "allowed": True, "got": 1, "failed": 0, "skipped": 0, "outcome": ""},
                     {"feature": "f", "actor": "a", "asked": 1, "trigger": "OWNER_BACKEND", "allowed": True, "got": 1, "failed": 0, "skipped": 0, "outcome": ""},
                     {"feature": "f", "actor": "a", "asked": 1, "trigger": "UNCLASSIFIED", "allowed": False, "got": 0, "failed": 0, "skipped": 0, "outcome": ""}])
    line = [l for l in RL.table_lines() if l.startswith("route order")][0]
    assert "3 Apify read(s) this run = 1 after a classified trouble + 1 you asked for + 1 refused + 1 unclassified" in line
    RL.reset_run()


def test_routes_py_has_a_live_caller_and_the_line_never_fails_the_run(monkeypatch):
    from contentintel import cli
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    line = cli._official_route_line()
    assert line.startswith("official-API route (routes.py):") and "NO ROUTE DELIVERED ANYTHING" in line and "YOUTUBE_API_KEY" in line
    assert "_official_route_line()" in (ROOT / "contentintel/cli.py").read_text().split("def _acceptance_cmd")[1]


def test_live_apify_balances_name_a_key_cycle_that_disagrees_with_the_file_and_do_not_assume_five_keys():
    from contentintel import apify_gateway as GW
    cfg = {"keys": [{"name": "key1", "secret": "T1", "lapses": "2026-12-20"}, {"name": "key2", "secret": "T2", "lapses": "2027-01-15"}, {"name": "key3", "secret": "T3", "lapses": ""}], "items_per_key": 725, "total": 3625}

    class Client:
        def __init__(self, token):
            self.token = token

        def usage(self):
            return {"T1": {"used": 4.0, "limit": 5.0, "ends": "2026-12-19"}, "T2": {"used": 1.0, "limit": 5.0, "ends": "2027-01-20"}}[self.token]
    readings = GW.live_readings(cfg, environ={"T1": "T1", "T2": "T2"}, client_factory=Client)
    assert readings["key3"] == "no secret"
    lines = GW.live_lines(cfg, "2026-12-20", readings)
    text = "\n".join(lines)
    assert "key1 LIVE: $4.00 of $5.00 used, $1.00 left, cycle ends 2026-12-19 (ENDED: counted as 0 left)" in text
    assert "the file says 2027-01-15 but Apify says the cycle ends 2027-01-20" in text
    assert "apify pool LIVE: 2 key(s) read, $4.00 left of $10.00" in text and "the configured total is 3625" in text
    none = GW.live_lines(cfg, "2026-12-20", {})
    assert "no key could be read" in none[-1]


def test_the_collect_methods_summary_prints_the_live_balances():
    assert "GW.live_lines(cfg, today, GW.live_readings(cfg))" in (ROOT / "contentintel/two_way.py").read_text()
