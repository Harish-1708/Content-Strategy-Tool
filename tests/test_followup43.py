"""Follow-up 43: the AI scout for Inspiration (section 8) and the Oracle backup runner (section 9)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contentintel import inspiration as INS  # noqa: E402
from contentintel import scout as SC  # noqa: E402

NOW = "2026-12-15T00:00:00Z"
C = SC.controls({})


class ScoutClient:
    """A mocked provider: answers the angle step and the follow step from lists, records every prompt."""

    def __init__(self, angles=None, follow=None, fail_angles=False, fail_follow=False):
        self.angles, self.follow, self.calls = angles, follow, []
        self.fail_angles, self.fail_follow = fail_angles, fail_follow
        self.last_route = "groq/openai/gpt-oss-120b"

    def json_task(self, system, user, max_tokens=None):
        self.calls.append((system, user, max_tokens))
        if system == SC.ANGLE_SYSTEM:
            if self.fail_angles:
                raise RuntimeError("provider down")
            return {"angles": self.angles}
        if system == SC.FOLLOW_SYSTEM:
            if self.fail_follow:
                raise RuntimeError("timeout")
            return {"follow": self.follow or []}
        raise AssertionError("unexpected prompt")


def angle(name, *queries, why="tied to the evidence"):
    return {"angle": name, "why": why, "queries": list(queries) or [f"{name} reel"]}


# --- controls ----------------------------------------------------------------------------------------------------------------------------------

def test_the_scout_controls_are_on_by_default_adjustable_and_printed():
    assert C["scout_enabled"] is True and C["scout_max_queries"] == 24 and C["scout_max_rounds"] == 2
    cfg = INS.load_config("inspiration.yaml")
    assert SC.controls(cfg) == C and cfg["scout_enabled"] is True
    low = SC.controls({"scout_enabled": False, "scout_max_queries": "3", "scout_angles": -4})
    assert low["scout_enabled"] is False and low["scout_max_queries"] == 3 and low["scout_angles"] == 0
    line = SC.controls_line(C)
    assert "max_queries 24" in line and "max_rounds 2" in line and "deadline_seconds 240" in line and line.endswith("scout ON")
    assert SC.controls_line(low).endswith("scout OFF")


# --- deriving angles ---------------------------------------------------------------------------------------------------------------------------

def test_angles_are_derived_from_the_brand_evidence_of_a_brand_the_code_has_never_seen(tmp_path):
    brands, data = tmp_path / "brands", tmp_path / "data"
    (brands / "zorblax").mkdir(parents=True)
    (brands / "zorblax" / "story_bank_material.md").write_text("Founded by two beekeepers who hum while they work.")
    (data / "zorblax" / "extras").mkdir(parents=True)
    (data / "zorblax" / "extras" / "creative_intel.json").write_text(json.dumps({"winning": "slow honey pour"}))
    inp = {"slug": "zorblax", "name": "Zorblax Honey Co", "sells": "wildflower honey, beeswax candles", "evidence": "wildflower honey, beeswax candles Raw and local"}
    ev = SC.brand_evidence("zorblax", str(data), str(brands), NOW, inp)
    for needle in ("Zorblax Honey Co", "wildflower honey", "beekeepers", "slow honey pour", "2026-12-15"):
        assert needle in ev
    client = ScoutClient([angle("slow pour satisfying close-ups", "slow pour asmr", "satisfying pour reel")])
    got, lines = SC.derive(client, [ev], NOW, {}, C)
    assert [a["angle"] for a in got] == ["slow pour satisfying close-ups"] and lines == []
    system, user, tokens = client.calls[0]
    assert "Zorblax Honey Co" in user and "beekeepers" in user and tokens == C["scout_max_tokens"] and "invent no facts" in system


def test_the_scout_module_names_no_brand_product_occasion_emotion_or_industry():
    src = Path(SC.__file__).read_text(encoding="utf-8").lower()
    for word in ("swoveralls", "duderobe", "defi", "snack", "robe", "overall", "christmas", "halloween", "valentine", "nostalg", "wedding", "birthday", "summer", "winter", "food", "fashion", "gift"):
        assert word not in src, word
    yaml_text = Path("inspiration.yaml").read_text(encoding="utf-8").lower().split("follow-up 43 section 8")[1]
    for word in ("swoveralls", "duderobe", "christmas", "gift"):
        assert word not in yaml_text


def test_a_failed_or_empty_angle_step_leaves_the_fixed_route_and_says_so():
    got, lines = SC.derive(ScoutClient(fail_angles=True), ["Brand: X"], NOW, {}, C)
    assert got == [] and "the angle step failed (RuntimeError: provider down)" in lines[0] and "fixed-query route carries on alone" in lines[0]
    got, lines = SC.derive(ScoutClient([]), ["Brand: X"], NOW, {}, C)
    assert got == [] and "returned no usable angle" in lines[0]
    got, lines = SC.derive(ScoutClient([{"angle": "no queries", "queries": []}, {"queries": ["x y z w"]}, "junk", {"angle": "url", "queries": ["see http://a.b/c"]}]), ["Brand: X"], NOW, {}, C)
    assert got == [] and "no usable angle" in lines[0]


def test_variety_is_enforced_recent_angles_and_dead_ends_are_dropped_and_winners_come_first():
    state = {"runs": [{"at": "2026-12-14", "angles": ["Warm Montage"]}],
             "angle_stats": {SC._key("dead end idea"): {"angle": "dead end idea", "runs": 3, "gathered": 12, "kept": 0},
                             SC._key("winner idea"): {"angle": "winner idea", "runs": 2, "gathered": 9, "kept": 4},
                             SC._key("fresh idea"): {"angle": "fresh idea", "runs": 0, "gathered": 0, "kept": 0}}}
    client = ScoutClient([angle("warm montage"), angle("dead end idea"), angle("fresh idea"), angle("winner idea")])
    got, lines = SC.derive(client, ["Brand: X"], NOW, state, C)
    assert [a["angle"] for a in got] == ["winner idea", "fresh idea"]
    assert "dropped angle(s)" in lines[0] and "'warm montage' (used in one of the last 5 runs)" in lines[0] and "'dead end idea' (3 runs, 0 kept)" in lines[0]
    user = client.calls[0][1]
    assert "Warm Montage" in user and "winner idea" in user and "do not repeat" in user.lower()
    got, lines = SC.derive(ScoutClient([angle("warm montage")]), ["Brand: X"], NOW, state, C)
    assert got == [] and "every proposed angle was a repeat or a known dead end" in lines[-1]


def test_the_angle_count_and_queries_per_angle_follow_the_owner_controls():
    c = SC.controls({"scout_angles": 2, "scout_queries_per_angle": 1})
    got, _ = SC.derive(ScoutClient([angle("a one", "q1 aaa", "q2 bbb"), angle("b two"), angle("c three")]), ["Brand: X"], NOW, {}, c)
    assert len(got) == 2 and all(len(a["queries"]) == 1 for a in got)


# --- following threads -------------------------------------------------------------------------------------------------------------------------

def _web(counter=None):
    def search(q, site, n):
        if counter is not None:
            counter.append((q, site))
        return [{"title": f"{q} result {i} on {site or 'web'}", "snippet": "s", "url": f"https://x/{abs(hash(q)) % 999}/{i}"} for i in range(2)], ""
    return search


def test_round_one_asks_every_angle_and_every_ref_keeps_its_provenance():
    asked = []
    angles = [{"key": "a", "angle": "angle a", "queries": ["alpha query", "beta query"]}, {"key": "b", "angle": "angle b", "queries": ["gamma query"]}]
    cfg = {**INS.DEFAULTS, "web_sites": ["", "tiktok.com"]}
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, SC.controls({"scout_max_rounds": 1}), set(), web_search=_web(asked))
    assert len(asked) == 6 and len(refs) == 12
    assert {r["source"] for r in refs} == {"web", "tiktok"}
    one = next(r for r in refs if "alpha query" in r["title"])
    assert one["scout"] == {"angle": "angle a", "angle_key": "a", "lane": "", "query": "alpha query", "parent": ""}
    assert any("stopped: the round cap (1) was reached; 3 queries issued over 1 round(s); 12 candidate(s) handed to the judge" in l for l in lines)


def test_duplicates_are_dropped_before_judging_against_other_sources_and_earlier_rounds():
    angles = [{"key": "a", "angle": "angle a", "queries": ["same query"]}, {"key": "b", "angle": "angle b", "queries": ["same query"]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    existing = {SC._key("same query result 0 on web")}
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, SC.controls({"scout_max_rounds": 1}), existing, web_search=_web())
    assert [r["title"] for r in refs] == ["same query result 1 on web"]


def test_the_query_cap_stops_the_search_and_is_named():
    asked = []
    angles = [{"key": "a", "angle": "angle a", "queries": [f"query {i} aaa" for i in range(10)]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, SC.controls({"scout_max_queries": 4}), set(), web_search=_web(asked))
    assert len(asked) == 4 and any("stopped: the query cap (4) was reached; 4 queries issued" in l for l in lines)


def test_the_time_cap_stops_the_search_and_is_named():
    ticks = iter(range(0, 1000, 100))
    angles = [{"key": "a", "angle": "angle a", "queries": [f"query {i} aaa" for i in range(6)]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    asked = []
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, SC.controls({"scout_deadline_seconds": 250}), set(), web_search=_web(asked), clock=lambda: next(ticks))
    assert len(asked) == 2 and any("the time cap (250 s) was reached" in l for l in lines)


def test_a_promising_result_is_followed_with_its_parent_kept_and_the_round_cap_holds():
    asked = []
    angles = [{"key": "a", "angle": "angle a", "queries": ["first query"]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    first_id = None

    class Follow(ScoutClient):
        def json_task(self, system, user, max_tokens=None):
            nonlocal first_id
            first_id = user.split("\n")[0].split()[1]
            self.follow = [{"id": first_id, "why": "strong hook", "queries": ["related song", "same mechanism elsewhere", "third ignored"]}, {"id": "not-a-result", "queries": ["x y z w"]}]
            return super().json_task(system, user, max_tokens)
    refs, lines = SC.follow_threads(Follow(), angles, cfg, SC.controls({"scout_max_rounds": 2}), set(), web_search=_web(asked))
    followed = [r for r in refs if r["scout"]["parent"]]
    assert [q for q, _s in asked] == ["first query", "related song", "same mechanism elsewhere"]
    assert followed and all(r["scout"]["parent"] == first_id and r["scout"]["angle"] == "angle a" for r in followed)
    assert any("round 2" in l for l in lines) and any("the model named no thread worth following" in l or "round cap" in l for l in lines)


def test_a_failed_follow_step_keeps_what_was_found_and_a_round_with_nothing_new_stops():
    angles = [{"key": "a", "angle": "angle a", "queries": ["first query"]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    refs, lines = SC.follow_threads(ScoutClient(fail_follow=True), angles, cfg, C, set(), web_search=_web())
    assert len(refs) == 2 and any("the follow-up step failed (RuntimeError); what was found is kept" in l for l in lines)
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, C, set(), web_search=lambda q, s, n: ([], ""))
    assert refs == [] and any("stopped: a round found nothing new" in l for l in lines)


def test_a_failing_source_is_said_and_the_others_go_on():
    def bad_web(q, s, n):
        raise ValueError("blocked")
    angles = [{"key": "a", "angle": "angle a", "queries": ["a query"]}]
    cfg = {**INS.DEFAULTS, "web_sites": [""]}
    refs, lines = SC.follow_threads(ScoutClient(), angles, cfg, SC.controls({"scout_max_rounds": 1}), set(),
                                    archive_search=lambda q, n: ([{"title": "archive hit", "body": "b", "url": "u", "score": 5}], ""), web_search=bad_web)
    assert [r["source"] for r in refs] == ["archive"] and refs[0]["signals"] == {"upvotes": 5}
    assert any("web ValueError (said, the others go on)" in l for l in lines)


def test_the_two_routes_share_the_judging_cap_by_alternating():
    a = [{"id": f"f{i}"} for i in range(3)]
    b = [{"id": f"s{i}"} for i in range(2)]
    assert [r["id"] for r in SC.merge(a, b)] == ["f0", "s0", "f1", "s1", "f2"]
    assert SC.merge([], b) == b and SC.merge(a, []) == a


# --- lines, evidence, state --------------------------------------------------------------------------------------------------------------------

def test_the_chosen_model_line_says_chosen_why_and_any_fallback(tmp_path):
    (tmp_path / "ai_rankings.json").write_text(json.dumps({"measured_at": "2026-12-01T00:00:00Z", "jobs": {"inspiration_scout_json": {"generated_at": "2026-12-10T00:00:00Z",
                                                          "ranking": [{"provider": "mistral"}, {"provider": "groq"}, {"provider": "cohere"}]}}}))
    assert SC.chosen_line(tmp_path, "mistral/m-large") == "inspiration scout model: mistral/m-large, first in the order measured 2026-12-10 (mistral > groq > cohere)"
    fb = SC.chosen_line(tmp_path, "groq/g")
    assert "puts mistral first, so a FALLBACK answered (rank 2 of 3)" in fb
    assert "not in the measured order" in SC.chosen_line(tmp_path, "zhipu/z")
    assert "Claude, the last resort" in SC.chosen_line(tmp_path, "claude/c")
    assert SC.chosen_line(tmp_path, "") == "inspiration scout model: none answered (inspiration_scout_json); no measured choice to report"
    assert "no measured order for inspiration_scout_json yet" in SC.chosen_line(tmp_path / "empty", "groq/g")


def test_angle_lines_count_per_angle_from_the_saved_record_with_a_reason_for_zero():
    refs = [{"id": "w-1", "scout": {"angle": "angle a", "angle_key": "a"}}, {"id": "w-2", "scout": {"angle": "angle a", "angle_key": "a"}}, {"id": "w-3", "scout": {"angle": "angle b", "angle_key": "b"}},
            {"id": "w-4", "scout": {"angle": "angle c", "angle_key": "c"}}, {"id": "fixed-1"}]
    record = {"items": [{"id": "w-1", "marketing": {"score": 0.7}}], "set_aside": [{"id": "w-3", "reason": "resonance 0.30 is below the line", "marketing": {"score": 0.2}}]}
    lines, res = SC.angle_lines(refs, record)
    assert "inspiration scout angle 'angle a': gathered 2; kept 1; judged on marketing 1; set aside 0" in lines[0] and "0 kept" not in lines[0]
    assert "gathered 1; kept 0; judged on marketing 1; set aside 1; 0 kept because: everything was set aside (resonance 0.30 is below the line)" in lines[1]
    assert "0 kept because: none of its candidates was judged this run" in lines[2]
    assert res == {"a": {"angle": "angle a", "gathered": 2, "kept": 1}, "b": {"angle": "angle b", "gathered": 1, "kept": 0}, "c": {"angle": "angle c", "gathered": 1, "kept": 0}}


def test_the_state_accumulates_per_angle_so_the_next_run_can_tune_and_the_staleness_is_flagged(tmp_path):
    a = [{"key": "a", "angle": "angle a"}, {"key": "b", "angle": "angle b"}]
    st = SC.save_state(str(tmp_path), "2026-12-01T00:00:00Z", {}, a, {"a": {"gathered": 4, "kept": 2}}, C)
    st = SC.save_state(str(tmp_path), "2026-12-02T00:00:00Z", SC.load_state(str(tmp_path)), a, {"a": {"gathered": 3, "kept": 0}}, C)
    s = SC.load_state(str(tmp_path))
    assert s == st and s["angle_stats"]["a"] == {"angle": "angle a", "runs": 2, "gathered": 7, "kept": 2, "last_run": "2026-12-02"}
    assert s["angle_stats"]["b"]["runs"] == 2 and s["angle_stats"]["b"]["kept"] == 0 and len(s["runs"]) == 2
    assert "none stored yet" in SC.staleness_line({}, NOW, C)
    assert "last derived 2026-12-02 (13 day(s) ago; refresh cadence 7 days); derived fresh now STALE" in SC.staleness_line(s, NOW, C)
    assert "STALE" not in SC.staleness_line(s, "2026-12-05T00:00:00Z", C)
    assert SC.load_state(str(tmp_path / "nowhere")) == {}


# --- the whole Inspiration run -----------------------------------------------------------------------------------------------------------------

MECH = {"format": "montage reel", "hook": "a hook", "structure": "hook then montage", "emotion": "warmth", "music_feel": "soft", "fit": 0.9, "why": "reusable"}


class RunClient(ScoutClient):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.mech_for = []

    def json_task(self, system, user, max_tokens=None):
        if system in (SC.ANGLE_SYSTEM, SC.FOLLOW_SYSTEM):
            return super().json_task(system, user, max_tokens)
        self.calls.append((system, user, max_tokens))
        if system == INS.MECH_SYSTEM:
            return MECH
        if system.startswith(INS.MARKETING_SYSTEM.split(" Answer: ")[0][:40]):
            return {"resonance": 0.8, "originality": 0.7, "trend": None, "why": "w", "items": [{"n": n, "resonance": 0.8, "originality": 0.7} for n in range(1, 9)]}
        name = user.split("Brand: ")[1].split("\n")[0]
        return {"concept": f"{name} idea", "hook": f"POV {name}", "moments": ["a", "b", "c"], "music_feel": "warm", "cta": "shop", "claims_needed": []}


def _brands(tmp_path):
    brands = tmp_path / "brands"
    (brands / "qwv").mkdir(parents=True)
    (brands / "qwv" / "brand.yaml").write_text("slug: qwv\nname: Qwv Labs\nplatform: shopify\ndomain: qwv.com\ncategory_schema: x\n")
    (tmp_path / "fixed.yaml").write_text('queries: ["fixed route query"]\n')
    return argparse.Namespace(brands_dir=str(brands), data_dir=str(tmp_path / "data"), inspiration_config=str(tmp_path / "fixed.yaml"), research_config="research.yaml")


def test_the_inspiration_run_prints_the_scout_lines_merges_its_candidates_and_saves_the_tuning_state(tmp_path, capsys):
    from contentintel import intel_cli
    args = _brands(tmp_path)
    client = RunClient(angles=[angle("quiet craft close-ups", "quiet craft closeup"), angle("tiny reveal timing", "tiny reveal")])
    rc = intel_cli.run_inspiration(args, None, NOW, client=client, archive=lambda q, n: ([{"title": f"hit for {q}", "body": "b", "url": f"https://r/{abs(hash(q)) % 99}"}], ""))
    out = capsys.readouterr().out
    assert rc == 0
    for needle in ("inspiration scout controls (owner settings, ON by default)", "inspiration scout angles: none stored yet", "inspiration scout model: groq/openai/gpt-oss-120b",
                   "inspiration scout angles this run: quiet craft close-ups | tiny reveal timing", "inspiration scout: round 1:", "inspiration scout: stopped:",
                   "inspiration scout angle 'quiet craft close-ups': gathered", "inspiration scout angle 'tiny reveal timing': gathered"):
        assert needle in out, needle
    st = SC.load_state(str(Path(args.data_dir)))
    assert set(st["angle_stats"]) == {SC._key("quiet craft close-ups"), SC._key("tiny reveal timing")} and st["runs"][-1]["angles"] == ["quiet craft close-ups", "tiny reveal timing"]
    saved = json.loads((Path(args.data_dir) / "_shared" / "inspiration.json").read_text())
    assert saved["items"] and any("hit for quiet craft closeup" in (i.get("title") or "") for i in saved["items"])
    out2 = intel_cli.run_inspiration(args, None, "2026-12-16T00:00:00Z", client=RunClient(angles=[angle("quiet craft close-ups", "x y z w")]), archive=lambda q, n: ([], ""))
    out2 = capsys.readouterr().out
    assert "inspiration scout angles: last derived 2026-12-15 (1 day(s) ago" in out2 and "dropped angle(s): 'quiet craft close-ups' (used in one of the last 5 runs)" in out2


def test_a_scout_failure_never_fails_or_empties_the_run_and_the_fixed_route_is_said_to_carry_on(tmp_path, capsys):
    from contentintel import intel_cli
    args = _brands(tmp_path)
    rc = intel_cli.run_inspiration(args, None, NOW, client=RunClient(fail_angles=True), archive=lambda q, n: ([{"title": "plain hit", "body": "b", "url": "https://r/1"}], ""))
    out = capsys.readouterr().out
    assert rc == 0 and "the angle step failed (RuntimeError: provider down)" in out and "fixed-query route carries on alone" in out
    saved = json.loads((Path(args.data_dir) / "_shared" / "inspiration.json").read_text())
    assert any(i.get("title") == "plain hit" for i in saved["items"]) and not (Path(args.data_dir) / SC.STATE).exists()


def test_the_scout_can_be_switched_off_by_the_owner_and_says_so(tmp_path, capsys):
    from contentintel import intel_cli
    args = _brands(tmp_path)
    cfgp = tmp_path / "off.yaml"
    cfgp.write_text("scout_enabled: false\nqueries: [\"fixed route query\"]\n")
    args.inspiration_config = str(cfgp)
    client = RunClient(angles=[angle("never asked")])
    rc = intel_cli.run_inspiration(args, None, NOW, client=client, archive=lambda q, n: ([{"title": "plain hit", "body": "b", "url": "https://r/1"}], ""))
    out = capsys.readouterr().out
    assert rc == 0 and "inspiration scout: switched off in inspiration.yaml (scout_enabled: false)" in out and not any(c[0] == SC.ANGLE_SYSTEM for c in client.calls)


def test_the_scout_is_its_own_ranked_lane_with_claude_last_and_a_probe_that_scores_real_answers():
    import yaml
    from contentintel import services
    from contentintel.ai import ranking as RK
    lane = yaml.safe_load(Path("ai_lanes.yaml").read_text())["lanes"]["inspiration_scout_json"]
    assert lane["claude_fallback"] is False and all(r["provider"] != "claude" for r in lane["chain"]) and len(lane["chain"]) >= 5
    assert services.JOB_LANES["inspiration_scout"] == "inspiration_scout_json" and "inspiration_scout_json" in RK.JOBS
    assert "inspiration_scout_json" in Path(".github/workflows/pool-retest.yml").read_text()
    probe = RK.probes()["inspiration_scout_json"][0]
    system, user, score = probe
    good = {"angles": [angle("a one", "q aaa"), angle("b two", "q bbb"), angle("c three", "q ccc")]}
    assert score(good) == 1.0 and score({"angles": [angle("a one", "q aaa")]}) == 0.5 and score({}) == 0.0 and score({"angles": [{"angle": "x"}]}) == 0.0


# === section 9: the Oracle backup runner =========================================================================================================

from contentintel import oracle_backup as OB  # noqa: E402

OCFG = OB.load_config("runner.yaml")
JOB = OCFG["jobs"]["inspiration"]
T0 = "2026-12-14T08:00:00Z"                                 # the window opens
RUN = lambda status, conclusion, at: {"status": status, "conclusion": conclusion, "created_at": at}   # noqa: E731


def test_the_shipped_readiness_check_passes_and_prints_what_is_not_live_proven():
    rows = OB.check(".")
    assert all(ok for _n, ok, _d in rows), [r for r in rows if not r[1]]
    out, ok = OB.lines(".")
    assert ok and out[0] == f"oracle backup runner check: {len(rows)} of {len(rows)} pass" and "not live-proven: no Oracle account or VM exists yet (Harish's step A)" in out[-1]
    assert OB.main(["check"]) == 0


def test_the_check_catches_a_missing_file_a_leaked_value_a_changed_command_and_a_lost_lease_order(tmp_path):
    import shutil
    root = tmp_path / "r"
    shutil.copytree(".github", root / ".github")
    shutil.copytree("deploy", root / "deploy")
    shutil.copy("runner.yaml", root / "runner.yaml")
    assert all(ok for _n, ok, _d in OB.check(root, OB.load_config(root / "runner.yaml")))
    (root / "deploy/oracle/rollback.sh").unlink()
    assert not dict((n, ok) for n, ok, _d in OB.check(root, OB.load_config(root / "runner.yaml")))["deploy/oracle/rollback.sh is present"]
    shutil.copy("deploy/oracle/rollback.sh", root / "deploy/oracle/rollback.sh")
    (root / "deploy/oracle/setup.sh").write_text("#!/bin/bash\nexport GROQ_API_KEY=gsk_abcdefghijklmnop12345\n")
    res = dict((n, d) for n, ok, d in OB.check(root, OB.load_config(root / "runner.yaml")) if not ok)
    assert "value-like text in setup.sh" in res["no secret value in the deploy files (names only)"]
    shutil.copy("deploy/oracle/setup.sh", root / "deploy/oracle/setup.sh")
    cfg = OB.load_config(root / "runner.yaml")
    cfg["jobs"]["inspiration"]["command"] = "python -m contentintel something-else"
    assert "command not found in the workflow" in dict((n, d) for n, _ok, d in OB.check(root, cfg))["job inspiration: the workflow exists and runs the same command"]
    body = (root / "deploy/oracle/takeover.sh").read_text().replace("lease acquire", "lease check")
    (root / "deploy/oracle/takeover.sh").write_text(body)
    assert not dict((n, ok) for n, ok, _d in OB.check(root, OB.load_config(root / "runner.yaml")))["takeover pushes through Git and leases before it runs (no double run)"]
    (root / "deploy/oracle/env.names").write_text("lower_case=1\n")
    assert not dict((n, ok) for n, ok, _d in OB.check(root, OB.load_config(root / "runner.yaml")))["env.names lists secret NAMES only"]


def test_windows_repeat_from_the_anchor_and_the_key_names_the_window():
    assert OB.window_key("inspiration", JOB, "2026-12-14T09:00:00Z") == "inspiration@2026-12-14T08:00:00Z"
    assert OB.window_key("inspiration", JOB, "2026-12-21T07:59:00Z") == "inspiration@2026-12-14T08:00:00Z"
    assert OB.window_key("inspiration", JOB, "2026-12-21T08:00:00Z") == "inspiration@2026-12-21T08:00:00Z"
    assert OB.window_key("inspiration", JOB, "2026-12-01T00:00:00Z") == "inspiration@2026-11-30T08:00:00Z"


def test_github_succeeded_means_the_vm_does_nothing_and_a_run_still_in_time_is_waited_for():
    now = "2026-12-14T09:00:00Z"
    assert OB.decide("inspiration", JOB, [RUN("completed", "success", "2026-12-14T08:01:00Z")], {}, now, OCFG)[0] == "skip"
    act, why = OB.decide("inspiration", JOB, [RUN("in_progress", None, "2026-12-14T08:01:00Z")], {}, now, OCFG)
    assert act == "wait" and "GitHub is on" in why
    act, why = OB.decide("inspiration", JOB, [RUN("queued", None, "2026-12-14T08:50:00Z")], {}, now, OCFG)
    assert act == "wait"
    assert OB.decide("inspiration", JOB, [], {}, "2026-12-14T08:30:00Z", OCFG)[0] == "wait"
    other_window = [RUN("completed", "success", "2026-12-07T08:01:00Z")]
    assert OB.decide("inspiration", JOB, other_window, {}, "2026-12-14T08:30:00Z", OCFG)[0] == "wait"


def test_a_queue_a_failure_or_a_missed_window_is_taken_over_with_the_reason_named():
    act, why = OB.decide("inspiration", JOB, [RUN("queued", None, "2026-12-14T08:01:00Z")], {}, "2026-12-14T09:00:00Z", OCFG)
    assert act == "take" and "queued inspiration@2026-12-14T08:00:00Z for 59 minutes (limit 45)" in why
    act, why = OB.decide("inspiration", JOB, [RUN("completed", "failure", "2026-12-14T08:01:00Z")], {}, "2026-12-14T09:00:00Z", OCFG)
    assert act == "take" and "ended 'failure'" in why
    assert OB.decide("inspiration", JOB, [RUN("completed", "timed_out", "2026-12-14T08:01:00Z")], {}, "2026-12-14T09:00:00Z", OCFG)[0] == "take"
    act, why = OB.decide("inspiration", JOB, [], {}, "2026-12-14T10:00:00Z", OCFG)
    assert act == "take" and "has no run of inspiration@2026-12-14T08:00:00Z, 120 minutes after the window opened (grace 90)" in why
    assert OB.decide("inspiration", JOB, [RUN("completed", "failure", "2026-12-14T08:01:00Z")], {}, "2026-12-14T09:00:00Z", {**OCFG, "takeover_on_failure": False})[0] == "skip"
    assert OB.decide("inspiration", JOB, [], {}, "2026-12-14T10:00:00Z", {**OCFG, "enabled": False}) == ("skip", "the backup runner is switched off in runner.yaml (enabled: false)")


def test_a_window_is_never_run_twice_across_runners_done_and_lease_are_respected():
    key = "inspiration@2026-12-14T08:00:00Z"
    now = "2026-12-14T10:00:00Z"
    done = {"done": {key: {"by": "oracle-vm", "at": "2026-12-14T09:30:00Z"}}}
    act, why = OB.decide("inspiration", JOB, [], done, now, OCFG)
    assert act == "skip" and "already done by oracle-vm" in why
    held = {"held": {"key": key, "by": "github-actions", "expires_at": "2026-12-14T10:30:00Z"}}
    act, why = OB.decide("inspiration", JOB, [], held, now, OCFG)
    assert act == "skip" and "leased by github-actions" in why
    expired = {"held": {"key": key, "by": "github-actions", "expires_at": "2026-12-14T09:30:00Z"}}
    assert OB.decide("inspiration", JOB, [], expired, now, OCFG)[0] == "take"
    ok, lease = OB.acquire({}, "inspiration", JOB, "oracle-vm", now, OCFG)
    assert ok and lease["held"]["by"] == "oracle-vm" and lease["held"]["expires_at"] == "2026-12-14T11:00:00Z"
    ok2, again = OB.acquire(lease, "inspiration", JOB, "github-actions", "2026-12-14T10:10:00Z", OCFG)
    assert not ok2 and again["held"]["by"] == "oracle-vm"
    assert OB.acquire(lease, "inspiration", JOB, "oracle-vm", "2026-12-14T10:10:00Z", OCFG)[0]
    assert OB.acquire(lease, "inspiration", JOB, "github-actions", "2026-12-14T11:30:00Z", OCFG)[0]
    fin = OB.finish(lease, "inspiration", JOB, "oracle-vm", "2026-12-14T10:20:00Z", True)
    assert fin["held"] == {} and fin["done"][key]["by"] == "oracle-vm"
    assert OB.acquire(fin, "inspiration", JOB, "github-actions", "2026-12-14T10:30:00Z", OCFG)[0] is False
    failed = OB.finish(lease, "inspiration", JOB, "oracle-vm", "2026-12-14T10:20:00Z", False)
    assert failed["held"] == {} and "done" not in failed and OB.acquire(failed, "inspiration", JOB, "github-actions", "2026-12-14T10:30:00Z", OCFG)[0]
    many = {"done": {f"j@{i:03d}": {"by": "x", "at": "t"} for i in range(70)}}
    assert len(OB.finish(many, "inspiration", JOB, "oracle-vm", now, True)["done"]) == 60


def test_the_command_line_decides_leases_and_reports_a_github_outage_without_guessing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    import shutil
    shutil.copy(Path(__file__).resolve().parent.parent / "runner.yaml", "runner.yaml")
    runs = {"workflow_runs": [{"status": "queued", "conclusion": None, "created_at": "2026-12-14T08:01:00Z"}]}
    assert OB.main(["decide", "inspiration"], get=lambda url: runs, now="2026-12-14T09:00:00Z") == 0
    assert "backup: inspiration: take: GitHub queued" in capsys.readouterr().out
    assert OB.main(["decide", "inspiration"], get=lambda url: {"workflow_runs": [{"status": "completed", "conclusion": "success", "created_at": "2026-12-14T08:02:00Z"}]}, now="2026-12-14T09:00:00Z") == 10
    capsys.readouterr()

    def down(url):
        raise OSError("no route")
    assert OB.main(["decide", "inspiration"], get=down, now="2026-12-14T09:00:00Z") == 3 and "does not guess, it waits" in capsys.readouterr().out
    assert OB.main(["decide", "nope"]) == 2
    assert OB.main(["lease", "acquire", "inspiration"], now="2026-12-14T09:00:00Z") == 0
    assert json.loads(Path("data/_shared/runner_lease.json").read_text())["held"]["by"] == "oracle-vm"
    assert OB.main(["lease", "done", "inspiration"], now="2026-12-14T09:30:00Z") == 0
    assert "inspiration@2026-12-14T08:00:00Z" in json.loads(Path("data/_shared/runner_lease.json").read_text())["done"]
    assert OB.main(["lease", "acquire", "inspiration"], now="2026-12-14T09:40:00Z") == 11
    assert OB.main(["decide", "inspiration"], get=lambda url: runs, now="2026-12-14T09:45:00Z") == 10
    assert "already done by oracle-vm" in capsys.readouterr().out.splitlines()[-1]
    assert OB.main(["bogus"]) == 2


def test_fetch_runs_reads_the_public_github_list_and_the_steps_name_the_one_account_step():
    seen = []
    got = OB.fetch_runs("o/r", "inspiration.yml", lambda url: seen.append(url) or {"workflow_runs": [{"status": "completed", "conclusion": "success", "created_at": "t", "id": 9}]})
    assert got == [{"status": "completed", "conclusion": "success", "created_at": "t"}] and seen == ["https://api.github.com/repos/o/r/actions/workflows/inspiration.yml/runs?per_page=20"]
    text = "\n".join(OB.steps())
    for needle in ("SETUP", "SWITCH", "SWITCH ON / OFF", "bash deploy/oracle/setup.sh", "ROLLBACK", "KEEPALIVE", "asks for a card to verify identity", "Never paste a value anywhere else", "GitHub Actions needs no change", "each window is recorded done once", "keepalive_minutes"):
        assert needle in text or needle.replace("records", "recorded") in text, needle
    assert OB.main(["steps"]) == 0


def test_the_audit_workflow_runs_the_oracle_check():
    assert "python -m contentintel.oracle_backup 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?" in Path(".github/workflows/in-use-audit.yml").read_text()


# === Follow-up 44: wiring, sample-size guard ======================================================================================================

def test_the_inspiration_workflow_passes_the_youtube_and_search_keys_by_name_so_the_run_cannot_say_not_set():
    wf = Path(".github/workflows/inspiration.yml").read_text()
    assert "YOUTUBE_API_KEY: ${{ secrets.YOUTUBE_API_KEY }}" in wf and "SERPER_API_KEY: ${{ secrets.SERPER_API_KEY }}" in wf


def test_one_run_that_judged_a_handful_cannot_move_the_keep_line_and_says_why():
    prev = {"line": 0.5, "survived": 25, "regret": 0}
    cfg = {**INS.DEFAULTS}
    new, rec, lines = INS.tune_line(prev, cfg, [0.4], 0, 0, 0, 1, NOW)
    assert new == 0.5 and "judged only 1 (kept 0), fewer than the 8 needed before one run may lower the line (sample-size guard" in lines[0] and "old 0.50, new 0.50" in lines[0]
    new, rec, lines = INS.tune_line(prev, cfg, [0.4] * 12, 0, 0, 0, 12, NOW)
    assert new == 0.48 and "lowered" in lines[0]
    new, _r, _l = INS.tune_line(prev, {**cfg, "tune": {**cfg["tune"], "min_judged": 1}}, [0.4], 0, 0, 0, 1, NOW)
    assert new == 0.48                                                                      # the guard is an owner control


# === Follow-up 44 section 5: every scheduled job is seeded ======================================================================================

def test_every_scheduled_workflow_has_a_seeded_job_and_every_command_is_one_the_real_cli_parses():
    from contentintel import cli
    scheduled = {p.name for p in Path(".github/workflows").glob("*.yml") if "schedule:" in p.read_text()}
    assert len(OCFG["jobs"]) >= 12 and scheduled - set(OCFG.get("not_seeded") or {}) == {j["workflow"] for j in OCFG["jobs"].values()}
    parser = cli.build_parser()
    for name, job in OCFG["jobs"].items():
        args = job["command"].replace("python -u -m contentintel ", "").replace("python -m contentintel ", "").split()
        parser.parse_args(args)                                                         # SystemExit would fail the test: the command is a real one
        text = (Path(".github/workflows") / job["workflow"]).read_text()
        assert OB.same_code(job["command"], text) and OB.cron_matches(job, text)[0], name
    for needed in ("inspiration", "collect", "observatory", "acceptance", "research", "creative-intel", "provider-health", "catalogue-sync", "batch3-tools"):
        assert needed in OCFG["jobs"]
    assert set(OCFG["manual_only"]) >= {"brief", "stage-tools", "research-tools"} and "in-use-audit.yml" in OCFG["not_seeded"] and "brand-fix.yml" in OCFG["not_seeded"]          # FOLLOW-UP 70: the audit and the wrong-brand monitor now run by themselves, on GitHub's own schedule


def test_a_monthly_window_opens_on_the_anchor_day_and_a_cron_that_disagrees_with_its_anchor_is_caught():
    job = OCFG["jobs"]["story-bank-refresh"]
    assert OB.window_key("story-bank-refresh", job, "2026-12-15T00:00:00Z") == "story-bank-refresh@2026-12-02T05:17:00Z"
    assert OB.window_key("story-bank-refresh", job, "2026-12-02T05:16:00Z") == "story-bank-refresh@2026-11-02T05:17:00Z"
    assert OB.window_key("story-bank-refresh", job, "2027-01-03T00:00:00Z") == "story-bank-refresh@2027-01-02T05:17:00Z"
    assert OB.window_of(job, "2026-12-15T00:00:00Z")[1].isoformat().startswith("2027-01-02T05:17")
    assert OB.window_key("story-bank-refresh", job, "2027-01-01T00:00:00Z") == "story-bank-refresh@2026-12-02T05:17:00Z"
    text = (Path(".github/workflows") / job["workflow"]).read_text()
    assert OB.cron_matches({**job, "anchor": "2026-12-03T05:17:00Z"}, text)[0] is False
    assert OB.cron_matches({**job, "anchor": "2026-12-02T06:17:00Z"}, text)[0] is False
    assert OB.cron_matches({**job, "monthly": False, "period_hours": 168}, text)[0] is False
    weekly = (Path(".github/workflows") / "inspiration.yml").read_text()
    assert OB.cron_matches({**OCFG["jobs"]["inspiration"], "anchor": "2026-12-15T08:00:00Z"}, weekly)[0] is False           # a Tuesday anchor for a Monday cron
    assert OB.cron_matches({**OCFG["jobs"]["inspiration"], "period_hours": 24}, weekly)[0] is False
    six = (Path(".github/workflows") / "sync.yml").read_text()
    assert OB.cron_matches({**OCFG["jobs"]["catalogue-sync"], "period_hours": 12}, six)[0] is False and OB.cron_matches({**OCFG["jobs"]["catalogue-sync"], "anchor": "2026-12-15T01:17:00Z"}, six)[0] is False
    assert OB.cron_matches(OCFG["jobs"]["inspiration"], "no schedule here") == (False, "no cron in the workflow")
    assert OB.cron_matches({**OCFG["jobs"]["catalogue-sync"], "anchor": "2026-12-15T05:18:00Z"}, six)[0] is False and "minute" in OB.cron_matches({**OCFG["jobs"]["catalogue-sync"], "anchor": "2026-12-15T05:18:00Z"}, six)[1]
    assert OB.same_code("python -m contentintel collect --all --nope", (Path(".github/workflows") / "collect.yml").read_text()) is False


def test_the_check_catches_a_secret_name_missing_from_env_names_a_manual_job_with_a_schedule_and_an_unseeded_scheduled_workflow(tmp_path):
    import shutil
    root = tmp_path / "r"
    shutil.copytree(".github", root / ".github")
    shutil.copytree("deploy", root / "deploy")
    shutil.copy("runner.yaml", root / "runner.yaml")
    names = (root / "deploy/oracle/env.names").read_text().replace("GROQ_API_KEY\n", "")
    (root / "deploy/oracle/env.names").write_text(names)
    res = {n: d for n, ok, d in OB.check(root, OB.load_config(root / "runner.yaml")) if not ok}
    assert "GROQ_API_KEY" in res["env.names lists every secret NAME the seeded workflows pass"]
    shutil.copy("deploy/oracle/env.names", root / "deploy/oracle/env.names")
    (root / ".github/workflows/brief.yml").write_text((root / ".github/workflows/brief.yml").read_text().replace("on:\n", "on:\n  schedule:\n    - cron: \"0 1 * * *\"\n", 1))
    assert any("manual-only brief" in n for n, ok, _d in OB.check(root, OB.load_config(root / "runner.yaml")) if not ok)
    shutil.copy(".github/workflows/brief.yml", root / ".github/workflows/brief.yml")
    cfg = OB.load_config(root / "runner.yaml")
    del cfg["jobs"]["collect"]
    res = {n: d for n, ok, d in OB.check(root, cfg) if not ok}
    assert "not seeded: collect.yml" in res["every scheduled workflow is seeded (nothing silently left out)"]
    cfg2 = OB.load_config(root / "runner.yaml")
    cfg2["manual_only"]["brief"] = ""
    assert any("manual-only brief" in n for n, ok, _d in OB.check(root, cfg2) if not ok)


def test_switching_the_runner_off_in_runner_yaml_stops_every_decision_and_the_steps_name_on_and_off():
    off = {**OCFG, "enabled": False}
    for name, job in OCFG["jobs"].items():
        assert OB.decide(name, job, [], {}, "2026-12-20T00:00:00Z", off)[0] == "skip", name
        assert OB.decide(name, job, [], {}, "2026-12-20T00:00:00Z", OCFG)[0] in ("take", "wait"), name
    assert OB.load_config("/nonexistent.yaml")["enabled"] is True


def test_the_brand_name_with_punctuation_a_quote_or_a_possessive_is_not_called_misspelt_but_a_real_typo_still_is():
    for text in ("Love Swoveralls.", "Swoveralls' pockets", "\"Swoveralls\" rock", "Swoveralls’s fit", "(swoveralls), always", "Swoveralls!"):
        assert INS.misspelt_brand(text, "Swoveralls") == "", text
    assert INS.misspelt_brand("Swovralls rock", "Swoveralls") == "Swovralls" and INS.misspelt_brand("Swoverals.", "Swoveralls") == "Swoverals."
    assert INS.misspelt_brand("Ben & Jerry's rocks", "Ben & Jerry's") == "" and INS.misspelt_brand("Zorblax Honeys Co", "Zorblax Honey Co") == "Zorblax Honeys Co"
    assert INS.misspelt_brand("anything", "") == ""


def test_the_daily_health_run_measures_every_ranked_job_including_the_scout_lane():
    from contentintel.ai import ranking as RK
    text = Path("contentintel/ai/provider_health.py").read_text()
    assert "for name in rk.JOBS:" in text and "inspiration_scout_json" in RK.JOBS and "inspiration_scout_json" in RK.probes()
    assert "inspiration_scout_json" in Path(".github/workflows/pool-retest.yml").read_text()


def test_the_scout_raises_the_judging_cap_by_its_candidates_so_adding_it_never_halves_the_fixed_route(tmp_path, capsys):
    from contentintel import intel_cli
    args = _brands(tmp_path)
    (tmp_path / "fixed.yaml").write_text('queries: ["q one", "q two", "q three"]\nmax_judged: 2\nscout_extra_judged: 3\n')
    client = RunClient(angles=[angle("angle one", "scout q1", "scout q2")])
    rc = intel_cli.run_inspiration(args, None, NOW, client=client, archive=lambda q, n: ([{"title": f"hit {q} {i}", "body": "b", "url": f"https://r/{abs(hash(q)) % 999}/{i}"} for i in range(3)], ""))
    out = capsys.readouterr().out
    assert rc == 0 and "inspiration scout: judging cap 2 + 3 for the scout's candidates = 5" in out
    mech_calls = [c for c in client.calls if c[0] == INS.MECH_SYSTEM]
    assert len(mech_calls) == 5 and sum("scout q" in c[1] for c in mech_calls) >= 2 and sum("hit q " in c[1] for c in mech_calls) >= 2
    assert SC.controls({"scout_extra_judged": 7})["scout_extra_judged"] == 7 and SC.controls({})["scout_extra_judged"] == 24


# --- Follow-up 45: judge unusable JSON, hook repair rounds, gap lines ---------------------------------------------------------------------

def test_the_observatory_judge_reads_true_as_text_and_a_percentage_but_still_drops_what_it_cannot_read():
    from contentintel.observatory import judge as J
    out = {"competitors": [{"key": "c1", "relevant": "true", "confidence": "80%", "suitability": "direct"}, {"key": "c2", "relevant": False, "confidence": 80},
                           {"key": "c3", "relevant": "maybe", "confidence": 0.5}, {"key": "c4", "relevant": True, "confidence": "high"}, {"key": "c5", "relevant": True, "confidence": 1.5}, {"key": "zz", "relevant": True, "confidence": 0.5}]}
    got = J.parse_verdicts(out, {"c1", "c2", "c3", "c4", "c5"})
    assert set(got) == {"c1", "c2"} and got["c1"]["relevant"] is True and got["c1"]["confidence"] == 0.8 and got["c2"]["relevant"] is False and got["c2"]["confidence"] == 0.8
    assert J.parse_verdicts({"competitors": [{"key": "c1", "relevant": True, "confidence": True}]}, {"c1"}) == {}


def test_an_unusable_judge_answer_is_asked_once_more_and_the_line_says_whether_it_recovered():
    from contentintel.observatory import judge as J

    class Router:
        def __init__(self, answers):
            self.answers, self.seen = list(answers), []

        def run(self, lane, **kw):
            self.seen.append(kw["instructions"])
            return self.answers.pop(0)
    good = {"status": "ok", "output": {"competitors": [{"key": "c1", "relevant": True, "confidence": 0.9, "suitability": "direct", "evidence": [], "reason": "r"}]}, "route": {"provider": "p", "model": "m"}}
    bad = {"status": "ok", "output": {"competitors": [{"key": "c1", "relevant": True, "confidence": "high"}]}}
    cands = [{"key": "c1", "name": "A", "domain": "a.example"}]
    r = Router([bad, good])
    got, notes = J.judge_candidates(r, type("B", (), {"name": "B", "domain": "b.example", "category": "x", "claims": []})(), cands, {}, "2026-12-15T00:00:00Z")
    assert "c1" in got and len(r.seen) == 2 and "could not be used" in r.seen[1] and any("re-asked once" in n and "recovered" in n for n in notes)
    r2 = Router([bad, bad])
    got2, notes2 = J.judge_candidates(r2, type("B", (), {"name": "B", "domain": "b.example", "category": "x", "claims": []})(), cands, {}, "2026-12-15T00:00:00Z")
    assert got2 == {} and len(r2.seen) == 2 and any("still unusable" in n for n in notes2)
    r3 = Router([good])
    J.judge_candidates(r3, type("B", (), {"name": "B", "domain": "b.example", "category": "x", "claims": []})(), cands, {}, "2026-12-15T00:00:00Z")
    assert len(r3.seen) == 1                                                                                       # a usable first answer is never asked twice


def test_gap_lines_name_empty_quotes_missing_clips_and_one_reference_carrying_most_concepts():
    from contentintel import brief as BR
    brief = {"concepts": [{"quote": {}, "clips": [], "references": ["IB-1"]}, {"quote": {"text": "love it"}, "clips": [{"clip": "FT-1"}], "references": ["IB-1"]}, {"quote": {"text": "x"}, "clips": [{"clip": "FT-1"}], "references": ["IB-1", "IB-2"]}]}
    lines = BR.gap_lines(brief, "cuts", True)
    assert "gap: concept 1 carry no customer quote although stored reviews exist" in lines and "gap: cuts concept 1 list no clips" in lines and "gap: reference IB-1 is the base of 3 of 3 concepts (more than half)" in lines
    assert BR.gap_lines(brief, "cuts", False)[0].startswith("gap: cuts concept 1")
    ok = {"concepts": [{"quote": {"text": "a"}, "clips": [1], "references": ["A"]}, {"quote": {"text": "b"}, "clips": [1], "references": ["B"]}, {"quote": {"text": "c"}, "clips": [1], "references": ["C"]}]}
    assert BR.gap_lines(ok, "cuts", True) == []


def test_the_public_search_route_keeps_only_the_accounts_own_pages_and_says_plainly_when_it_found_none():
    from contentintel import public_search_route as PS
    assert PS.target_of("x", "https://x.com/NASA") == "NASA" and PS.target_of("x", "https://x.com/") == "" and PS.target_of("linkedin", "https://www.linkedin.com/company/nasa/") == "nasa"
    assert PS.target_of("linkedin", "https://www.linkedin.com/in/someone") == "" and PS.target_of("tiktok", "https://tiktok.com/@a") == ""
    assert PS.query_for("x", "NASA") == "site:x.com/NASA" and PS.query_for("linkedin", "nasa") == "site:linkedin.com/company/nasa"
    seen = []

    def search(q):
        seen.append(q)
        return [{"title": "NASA on X", "link": "https://x.com/NASA/status/1", "snippet": "a post"}, {"title": "other", "url": "https://x.com/someoneelse/status/2", "snippet": "no"},
                {"title": "wrong site", "url": "https://example.com/NASA", "snippet": "no"}, {"title": "NASA", "url": "https://twitter.com/nasa", "snippet": "profile"}]
    rows = PS.read("x", "https://x.com/NASA", search)
    assert seen == ["site:x.com/NASA"] and [r["url"] for r in rows] == ["https://x.com/NASA/status/1", "https://twitter.com/nasa"] and all(r["access_type"] == "search_snippet" for r in rows)
    n, detail = PS.check("x", "https://x.com/NASA", search)
    assert n == 2 and "snippets" in detail and "never counts" in detail
    n0, d0 = PS.check("linkedin", "https://www.linkedin.com/company/nasa/", lambda q: [{"title": "t", "url": "https://www.linkedin.com/company/other/", "snippet": ""}])
    assert n0 == 0 and "showed no page of nasa itself" in d0
    import pytest as _pt
    with _pt.raises(ValueError):
        PS.read("x", "https://x.com/", search)
    assert PS.check("linkedin", "https://www.linkedin.com/company/nasa/", lambda q: [{"title": "t", "url": "https://www.linkedin.com/company/nasa/posts/", "snippet": "s"}])[0] == 1


def test_acceptance_has_a_public_search_probe_for_x_and_linkedin_that_is_skipped_without_the_search_key():
    from contentintel import acceptance as ACC, sources as S
    reg = S.load_sources("sources.yaml")
    for sid in ("x_posts", "linkedin_posts"):
        assert "public_search" in reg.sources[sid].routes and reg.sources[sid].routes["public_search"].access_type == "search_snippet" and "apify" in reg.sources[sid].routes
        assert ACC._OBSERVATORY_ACTIONS[(sid, "public_search")] == "read_public_search"
    ctx = ACC.Context(registry=reg) if hasattr(ACC, "Context") else None
    if ctx is not None:
        probes = [p for p in ACC.build_probes(ctx) if p.route == "public_search"]
        assert {p.source for p in probes} == {"x_posts", "linkedin_posts"} and all(p.skip == "no key: set SERPER_API_KEY" for p in probes)


def test_collect_reads_youtube_on_every_plan_and_collect_run_unless_it_is_switched_off():
    import subprocess
    import yaml
    wf_text = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(wf_text)
    inp = wf[True]["workflow_dispatch"]["inputs"] if True in wf else wf["on"]["workflow_dispatch"]["inputs"]
    assert inp["use_youtube"]["default"] is True and "USE_YOUTUBE: ${{ inputs.use_youtube }}" in wf_text
    assert 'plan)               args+=(--sources "$ysources" --dry-run) ;;' in wf_text and 'collect)            args+=(--sources "$ysources") ;;' in wf_text
    lines = [ln.strip() for ln in wf_text.splitlines() if ln.strip().startswith(("sources=", 'if [ "$USE_META', 'if [ "$USE_TIKTOK', 'if [ "$USE_INSTAGRAM', 'if [ "$USE_DEEP', "ysources=", 'if [ "$USE_YOUTUBE'))]
    script = "\n".join(lines) + '\necho "$ysources"'
    def run(**env):
        full = {"USE_META_ADS": "true", "USE_TIKTOK": "true", "USE_INSTAGRAM": "true", "USE_DEEP_RESEARCH": "false", "USE_YOUTUBE": "", **env}
        return subprocess.run(["bash", "-c", script], env=full, capture_output=True, text=True).stdout.strip()
    assert run() == "meta_ads,tiktok,instagram,youtube"                       # a scheduled run has no inputs: YouTube is on
    assert run(USE_YOUTUBE="false") == "meta_ads,tiktok,instagram"
    assert run(USE_META_ADS="false", USE_TIKTOK="false", USE_INSTAGRAM="false") == "youtube"


# --- Follow-up 45 item 19: page ids and brand words are never written into the code ---------------------------------------------------------

def _code_strings(path):
    """Every string literal of a module that is not a docstring or a comment."""
    import ast
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant):
            docs.add(id(node.body[0].value))
    return [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_no_page_id_or_brand_word_is_written_into_the_executable_code():
    import re
    root = Path(__file__).resolve().parent.parent / "contentintel"
    ids, words = [], []
    brand_words = re.compile(r"swoveralls|dube ?robe|defi.?snacks", re.I)
    allowed_words = {"ai/ranking.py",                                                                  # the pool-measuring probe prompt: a fixed test text, never read as a brand fact
                     "canon.py",                                                                       # the ONE-TIME split of the owner's combined three-brand story-bank file into one file per brand (marks and titles of that file)
                     "reviews.py",                                                                     # the ONE-TIME stored-counter correction of three named brands (shows the change; rewrites only with --confirm-rewrite)
                     "cli.py",                                                                         # a help text's example folder name
                     "photo_trial.py", "video_trial.py"}                                               # trial files: help texts only, and never shipped
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for line, text in _code_strings(path):
            if re.fullmatch(r"\d{9,18}", text.strip()) and len(set(text.strip())) > 1 and text.strip() != "0123456789":          # a run of one digit (a placeholder key) and the digit alphabet are not ids
                ids.append(f"{rel}:{line}")
            if brand_words.search(text) and rel not in allowed_words:
                words.append(f"{rel}:{line}")
    assert ids == [], f"a page-id-like number is written into the code: {ids}"
    assert words == [], f"a client's name is written into executable code (brand-agnostic rule): {words}"


def test_a_pixabay_clip_must_carry_the_searched_phrases_words_not_just_one_of_them():
    from contentintel import stock_clips as SC
    assert SC.phrase_fit({"tags": "cotton, fabric, texture"}, "soft cotton overalls") > 0.33 and SC.phrase_fit({"tags": "cotton, fabric, texture"}, "soft cotton overalls") < 0.34 and SC.phrase_fit({"tags": "soft, cotton, overalls"}, "soft cotton overalls") == 1.0
    assert SC.phrase_fit({"tags": "anything"}, "the and") == 0.0
    hits = {"soft cotton overalls": [{"id": 1, "url": "u1", "page": "p1", "user": "a", "duration": 5, "tags": "cotton, fabric", "term": "t"}, {"id": 2, "url": "u2", "page": "p2", "user": "b", "duration": 5, "tags": "soft, cotton, overalls, woman", "term": "t"}]}

    def fake_get(url):
        import urllib.parse as up
        q = up.parse_qs(up.urlparse(url).query)["q"][0]
        return 200, {"hits": [{"id": h["id"], "pageURL": h["page"], "user": h["user"], "duration": h["duration"], "tags": h["tags"], "videos": {"tiny": {"url": h["url"]}}} for h in hits.get(q, [])]}
    clips, lines = SC.gather("b", [{"product": "cotton overalls", "name": "soft"}], lambda c: ["soft cotton overalls"], "KEY", fake_get)
    assert [c["id"] for c in clips] == [2] and any("33% of 'soft cotton overalls'" in ln and "left out as not about this concept" in ln for ln in lines)
    clips2, _ = SC.gather("b", [{"product": "cotton overalls", "name": "soft"}], lambda c: ["soft cotton overalls"], "KEY", fake_get, min_fit=0.3)
    assert [c["id"] for c in clips2] == [1, 2]


def test_the_engine_proof_ends_with_verdicts_drawn_from_what_it_measured_including_obscuras_standing():
    from contentintel import engines as E
    chain = [("agent_browser", {}), ("lightpanda", {}), ("chrome", {})]
    saved = {"https://a.example/": {"chosen": "agent_browser", "fullest": "chrome", "gap_words": 452, "compare": [{"engine": "agent_browser", "ok": True, "words_visible": 233}, {"engine": "lightpanda", "ok": False, "words_visible": 0}, {"engine": "chrome", "ok": True, "words_visible": 685}]},
             "https://b.example/": {"chosen": "lightpanda", "fullest": "lightpanda", "gap_words": 0, "compare": [{"engine": "agent_browser", "ok": False, "words_visible": 0}, {"engine": "lightpanda", "ok": True, "words_visible": 400}, {"engine": "chrome", "ok": True, "words_visible": 390}]}}
    lines = E.verdict_lines(saved, chain)
    assert "engine verdict: https://a.example/: the chain's choice (agent_browser) saw 452 fewer visible words than chrome: the first usable engine is fast but not the fullest on this page" in lines
    assert "engine verdict: https://b.example/: the chain's choice (lightpanda) saw as many words as any other engine (within 100)" in lines
    assert "engine verdict: agent_browser: read 1 of 2 page(s), median 233 visible words" in lines and "engine verdict: chrome: read 2 of 2 page(s), median 685 visible words" in lines
    assert any(ln.startswith("engine verdict: order the data supports: lightpanda then agent_browser then chrome") and "bakeoff.yaml chain is agent_browser then lightpanda then chrome" in ln for ln in lines)
    assert lines[-1] == "engine verdict: obscura: DROPPED from the chain, kept only as a bake-off candidate (Bake-off #32: 1 of 9 pages read, 16.43 s median, 33 % of the words)"
    assert E.verdict_lines({}, chain)[-2] == "engine verdict: no page was read, so no order is supported"
    assert "IN the chain" in E.verdict_lines({}, chain + [("obscura", {})])[-1]
    out = []
    ok, _ = E.run_proof(["https://p.example/"], out=out.append, runner=lambda *a, **k: ("<html><body>" + "word " * 400 + "</body></html>", 0.1, ""), debug_dir="")
    assert any(o.startswith("engine verdict: obscura: DROPPED") for o in out)


# --- Follow-up 46 item 6: a gap the writer left is filled from real material and said ---------------------------------------------------------

def _rev(i, body, rating=5):
    return {"id": f"R{i}", "body": body, "rating": rating, "date": f"2026-0{i}-01", "handle": "", "reviewer": "A"}


def test_an_empty_quote_gets_a_different_real_review_word_for_word_and_an_empty_cut_gets_unused_footage():
    from contentintel import brief as BR
    reviews = [_rev(1, "Soft and warm, I wear them every single day."), _rev(2, "The pockets are deep and the fit is perfect for me."), _rev(3, "Bad", 1)]
    footage = [{"id": "FT-a", "seconds": 20}, {"id": "FT-b", "seconds": 2.5}, {"id": "FT-c", "seconds": 0}, {"id": "FT-d", "seconds": 9}]
    brief = {"concepts": [{"quote": {"review_id": "R1", "text": "Soft and warm, I wear them every single day."}, "clips": [{"clip": "FT-a", "start": 0, "end": 3}]}, {"quote": {}, "clips": []}, {"clips": []}]}
    lines = BR.fill_gaps(brief, reviews, {}, footage, "cuts")
    assert brief["concepts"][1]["quote"]["review_id"] == "R2" and brief["concepts"][1]["quote"]["text"] == "The pockets are deep and the fit is perfect for me."
    assert "gap filled: concept 2 had no customer quote: given one word for word from stored review R2" in lines
    assert [p["clip"] for p in brief["concepts"][1]["clips"]] == ["FT-b", "FT-d", "FT-a"] and brief["concepts"][1]["clips"][0] == {"clip": "FT-b", "start": 0.0, "end": 2.5}      # unused first, a zero-length clip never
    assert "gap kept: concept 3 has no customer quote and no different verified review quote is left (never invented)" in lines and not brief["concepts"][2].get("quote")
    assert any(ln.startswith("gap filled: cuts concept 3 listed no clips") for ln in lines)
    # nothing to fill from: the gap stays and is said; owner controls off leave everything as written
    b2 = {"concepts": [{"quote": {}, "clips": []}]}
    got2 = BR.fill_gaps(b2, [], {}, [], "cuts")
    assert len(got2) == 1 and got2[0].startswith("gap kept: cuts brief has no clips and the brand's footage inventory is empty") and b2["concepts"][0]["quote"] == {}        # FOLLOW-UP 50 D4: an empty inventory is said loudly, never silent
    b3 = {"concepts": [{"quote": {}, "clips": []}]}
    assert BR.fill_gaps(b3, reviews, {}, footage, "cuts", fill_quotes=False, fill_clips=False) == [] and b3["concepts"][0]["quote"] == {} and b3["concepts"][0]["clips"] == []
    assert BR.fill_gaps({"concepts": [{"quote": {}}]}, reviews, {}, footage, "headline") == []
    # a quote already used in a saved brief is not reused
    b4 = {"concepts": [{"quote": {}}]}
    used = {BR._norm_quote("Soft and warm, I wear them every single day."): "BR-9"}
    BR.fill_gaps(b4, reviews, used, [], "reel")
    assert b4["concepts"][0]["quote"]["review_id"] == "R2"


def test_acceptance_says_route_by_route_whether_this_run_checked_it():
    from contentintel import acceptance as ACC
    results = [{"source": "x_posts", "action": "a", "route": "apify", "status": "passed", "items": 3, "code": "", "detail": "", "elapsed_ms": 5},
               {"source": "x_posts", "action": "a", "route": "public_search", "status": "skipped", "items": 0, "code": "", "detail": "no key: set SERPER_API_KEY", "elapsed_ms": 0},
               {"source": "reddit", "action": "a", "route": "api", "status": "failed", "items": 0, "code": "BAD", "detail": "refused", "elapsed_ms": 1}]
    lines = ACC.checked_lines(results)
    assert lines[1] == "    x_posts/apify: checked in this run: yes (passed)" and lines[3] == "    reddit/api: checked in this run: yes (failed)"
    assert lines[2].startswith("    x_posts/public_search: checked in this run: no (skipped: no key: set SERPER_API_KEY;") and "earlier run proved" in lines[2]
    assert "    x_posts/public_search: checked in this run: no" in ACC.format_results(results, {})


def test_the_credit_and_licence_of_every_stock_clip_cut_in_is_written_as_a_file_with_the_draft():
    from contentintel import stock_clips as SC
    assert SC.credits_text("b", []) == ""
    txt = SC.credits_text("b", [{"id": 7, "credit": "alice on Pixabay (https://pixabay.com/v/7)", "page": "https://pixabay.com/v/7", "concept": 2, "licence": SC.LICENCE}, {"id": 9, "concept": 3}], "2026-12-15T00:00:00Z")
    assert "2 clip(s) cut into the draft" in txt and "- clip 7: alice on Pixabay (https://pixabay.com/v/7); page https://pixabay.com/v/7; concept 2" in txt and "- clip 9: no credit line recorded; page n/a; concept 3" in txt and SC.LICENCE in txt


def test_the_slideshow_writes_credits_for_the_stock_clips_it_cut_in_and_says_zero_when_none(tmp_path, monkeypatch, capsys):
    from contentintel import batch3_cli as B3, storyboard_render as SR, stock_clips as SC
    monkeypatch.chdir(tmp_path)

    class Store:
        def read_extra(self, slug, name):
            if name == "storyboard":
                return {"boards": [{"status": "ok", "concept_no": 1, "shots": []}, {"status": "ok", "concept_no": 2, "shots": []}]}
            return {"clips": [{"id": 5, "url": "http://x/5.mp4", "concept": 1, "credit": "bob on Pixabay (p5)", "page": "p5", "licence": SC.LICENCE}, {"id": 6, "url": "http://x/6.mp4", "concept": 2, "credit": "cy on Pixabay (p6)", "page": "p6"}]}

    class Run:
        data = {}
        def start(self, *a, **k): return 1
        def finish(self, *a, **k): return None
    monkeypatch.setattr(SR, "render_board", lambda b, outdir, fetch, runner=None, stock=None: {"video": "v.mp4", "seconds": 3, "stock_used": 1 if b["concept_no"] == 1 else 0, "shots": 1, "with_still": 0})
    monkeypatch.setattr(SC, "download", lambda clips, outdir, fetch: ({c["id"]: {"path": f"{c['id']}.mp4"} for c in clips}, []))
    B3._render_slideshow("b", Store(), Run(), runner=lambda *a, **k: None, fetch=lambda u: b"", args=None, now="2026-12-15T00:00:00Z")
    credits = (tmp_path / "out" / "storyboard" / "b" / "credits.txt").read_text()
    assert "1 clip(s) cut into the draft" in credits and "bob on Pixabay" in credits and "cy on Pixabay" not in credits
    assert "credits and licence for 1 stock clip(s) written" in capsys.readouterr().out
    monkeypatch.setattr(SR, "render_board", lambda b, outdir, fetch, runner=None, stock=None: {"video": "v.mp4", "seconds": 3, "stock_used": 0, "shots": 1, "with_still": 0})
    (tmp_path / "out" / "storyboard" / "b" / "credits.txt").unlink()
    B3._render_slideshow("b", Store(), Run(), runner=lambda *a, **k: None, fetch=lambda u: b"", args=None, now="2026-12-15T00:00:00Z")
    assert "no stock clip was cut in, so there are no credits to write (explicit zero)" in capsys.readouterr().out


def test_a_wrong_brand_flag_is_corrected_only_after_a_person_sets_apply_and_a_keep_is_never_raised_again(tmp_path, capsys, monkeypatch):
    import json as _j
    from contentintel import brand_guard as BG
    monkeypatch.setenv("BRAND_FIX_ALLOW_WHOLE_FILE_APPLY", "true")          # ANSWERS-3: whole-file apply now runs only with the owner's switch on (owner decision 2026-12-22); the refusal without it is proven in tests/test_answers_a.py
    brands, data = tmp_path / "brands", tmp_path / "data"
    for slug, name, dom in (("alpha", "Alpha Goods", "alphagoods.example"), ("bravo", "Bravo Bakes", "bravobakes.example")):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {name}\ndomain: {dom}\n", encoding="utf-8")
    (data / "alpha" / "ideabank").mkdir(parents=True)
    wrong, rival = data / "alpha" / "ideabank" / "wrong.json", data / "alpha" / "ideabank" / "rival.json"
    wrong.write_text('{"idea": "Bravo Bakes loves this"}', encoding="utf-8")
    rival.write_text('{"idea": "a rival, Bravo Bakes, did this"}', encoding="utf-8")
    assert BG.main([str(data), str(brands)]) == 1
    assert not (data / "alpha" / BG.PROPOSALS).exists() and not (data / "alpha" / "wrong_brand_flags.json").exists()      # FOLLOW-UP 73 item 4: the default run writes nothing
    assert BG.main(["--propose", str(data), str(brands)]) == 1
    doc = _j.loads((data / "alpha" / BG.PROPOSALS).read_text())
    assert {r["file"]: r["decision"] for r in doc["proposals"]} == {"alpha/ideabank/wrong.json": "pending", "alpha/ideabank/rival.json": "pending"} and doc["proposals"][0]["replace_with"] == "Alpha Goods"
    assert wrong.read_text() == '{"idea": "Bravo Bakes loves this"}'                                  # nothing is rewritten while pending
    assert BG.apply_approved(str(data), str(brands)) == ["brand-fix: no proposal is set to apply (pending and keep are never touched)"]
    for r in doc["proposals"]:
        r["decision"] = "apply" if r["file"].endswith("wrong.json") else "keep"
    (data / "alpha" / BG.PROPOSALS).write_text(_j.dumps(doc), encoding="utf-8")
    out = BG.apply_approved(str(data), str(brands))
    assert len(out) == 1 and "1 mention(s) of 'Bravo Bakes' replaced by 'Alpha Goods'" in out[0]
    assert wrong.read_text() == '{"idea": "Alpha Goods loves this"}' and (tmp_path / "brand-fix-backups" / "alpha" / "ideabank" / "wrong.json.before-brand-fix").read_text() == '{"idea": "Bravo Bakes loves this"}' and not (data / "alpha" / "ideabank" / "wrong.json.before-brand-fix").exists()          # AUDIT-FIX D02: the copy is kept beside data/, never inside it
    assert rival.read_text() == '{"idea": "a rival, Bravo Bakes, did this"}'                          # a keep is never rewritten
    capsys.readouterr()
    assert BG.main([str(data), str(brands)]) == 0                                                    # wrong.json is clean now and rival.json is kept: nothing is raised again
    assert {r["file"]: r["decision"] for r in _j.loads((data / "alpha" / BG.PROPOSALS).read_text())["proposals"]} == {"alpha/ideabank/wrong.json": "applied", "alpha/ideabank/rival.json": "keep"}
    assert BG.main(["--bogus"]) == 2


def test_the_writer_is_shown_the_known_hook_formulas_before_it_writes_and_a_headline_kind_is_not():
    from contentintel import brief as BR, formulas as FORMULAS
    lib = FORMULAS.load_library(None)
    block = BR.hook_shapes_block(lib, "reel")
    assert block.startswith("Hook shapes: every spoken hook and alt_hook MUST follow ONE of these formulas, in at most 14 words.") and block.count("\n- ") >= 5 and "copy no number" in block
    assert BR.hook_shapes_block(lib, "static") == "" and BR.hook_shapes_block(None, "reel") == ""
    ex = next(e for p, _f, n, e in lib.examples() if p == "instagram")
    assert ex in block


def test_a_parked_source_says_what_covers_its_job_instead_of_no_second_route():
    from contentintel import acceptance as ACC
    res = [{"source": "deep_research", "action": "check", "route": "browser", "status": "skipped", "items": 0, "code": "", "detail": "parked", "elapsed_ms": 0}]
    line = ACC.fallback_lines(res)[0]
    assert line.startswith("  fallback for deep_research/browser (skipped): PARKED by decision, not a gap: the free provider pool covers the job") and "no second route is configured" not in line


# --- Follow-up 47 item 19: the Creative Studio later plan and order -------------------------------------------------------------------------

def test_the_creative_plan_is_complete_ordered_and_gated_and_prints_each_entrys_proof_line(capsys):
    from contentintel import creative_plan as CP
    plan = CP.load("creative_plan.yaml")
    assert all(ok for ok, _ in CP.check(plan)) and len(CP.check(plan)) == 8
    ls = CP.lines(plan)
    assert ls[0].startswith("creative plan: 9 entries in order, gate CLOSED (batch3_proven=false, harish_go=false); nothing is built, installed or spent")
    order = [ln.split(".")[1].split("(")[0].strip() for ln in ls if ln.startswith("creative ") and "." in ln.split(" ")[1]]
    assert order == ["openfilm", "flick", "animate", "hypit", "lemo", "voicestudio_app", "qwen_image", "latentsync", "muapi"]
    first = next(ln for ln in ls if ln.startswith("creative 1. openfilm"))
    assert "gated by: Batch 3 not yet proven live (the big test); Harish's go not given; its own gate: a headless `openfilm render` trial" in first and "status: planned, not started" in first
    assert sum(1 for ln in ls if ln.strip().startswith("the run must print: creative proof:")) == 9 and "ruflo" in ls[-1] and "open-seo" in ls[-1] and all(x in ls[-1] for x in CP.EXPECTED_PARKED)
    assert "no Batch 4" in " ".join(ls).replace("No Batch", "no Batch") or "Batch 4, 6 or 7" in " ".join(ls)
    opened = CP.lines({**plan, "batch3_proven": True, "harish_go": True})
    assert "gate CLOSED" in CP.lines({**plan, "batch3_proven": True, "harish_go": False})[0] and "gate CLOSED" in CP.lines({**plan, "batch3_proven": False, "harish_go": True})[0]
    assert "gate OPEN" in opened[0] and "its own gate:" in opened[3] and "Batch 3 not yet proven" not in opened[3]
    assert CP.main(["creative_plan.yaml"]) == 0 and "8 of 8 checks pass" in capsys.readouterr().out


def test_the_creative_plan_check_fails_when_an_entry_or_a_field_or_the_parked_list_is_wrong(tmp_path):
    from contentintel import creative_plan as CP
    plan = CP.load("creative_plan.yaml")
    import copy
    gone = copy.deepcopy(plan)
    gone["repos"] = [r for r in gone["repos"] if r["id"] != "muapi"]
    assert not CP.check(gone)[0][0] and not CP.check(gone)[1][0]
    nofield = copy.deepcopy(plan)
    nofield["repos"][0]["proof_line"] = ""
    assert not CP.check(nofield)[2][0] and not CP.check(nofield)[3][0]
    badproof = copy.deepcopy(plan)
    badproof["repos"][1]["proof_line"] = "it worked"
    assert not CP.check(badproof)[3][0]
    dup = copy.deepcopy(plan)
    dup["repos"][1]["rank"] = 1
    assert not CP.check(dup)[1][0]
    unparked = copy.deepcopy(plan)
    unparked["parked_stay_parked"] = unparked["parked_stay_parked"][:-1]
    assert not CP.check(unparked)[4][0]
    noswitch = copy.deepcopy(plan)
    noswitch["harish_go"] = "yes"
    assert not CP.check(noswitch)[5][0]
    assert CP.main([str(tmp_path / "missing.yaml")]) == 1


def test_the_in_use_audit_workflow_prints_the_creative_plan():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "in-use-audit.yml").read_text()
    assert 'python -m contentintel.creative_plan 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?' in wf


# --- Follow-up 47 section 13: dummy accounts for all four browsers; the password-backup proof route -----------------------------------------

def test_browser_accounts_record_all_four_browsers_on_and_name_the_password_backup_event(capsys):
    import copy
    from contentintel import browser_accounts as BA
    cfg = BA.load("browser_accounts.yaml")
    text = Path("browser_accounts.yaml").read_text(encoding="utf-8")
    assert all(ok for ok, _ in BA.check(cfg, text)) and len(BA.check(cfg, text)) == 6
    ls = BA.lines(cfg)
    assert ls[0].startswith("browser accounts: decision 2026-12-15: All browsers we use") and "No decision pending" in ls[0]
    assert [ln.split(":")[0] for ln in ls[1:5]] == ["browser account agent-browser", "browser account lightpanda", "browser account obscura", "browser account chrome"]
    assert all("dummy accounts ON" in ln and "not yet proven live" in ln for ln in ls[1:5])
    assert ls[5].startswith("password backup proof: route:") and "needs a real backup" in ls[5]
    assert BA.main(["browser_accounts.yaml"]) == 0 and "6 of 6 checks pass" in capsys.readouterr().out
    off = copy.deepcopy(cfg)
    off["browsers"][2]["dummy_accounts"] = False
    assert not BA.check(off, text)[1][0]
    three = copy.deepcopy(cfg)
    three["browsers"] = three["browsers"][:3]
    assert not BA.check(three, text)[0][0]
    empty = copy.deepcopy(cfg)
    empty["password_backup_proof"]["needed_event"] = ""
    assert not BA.check(empty, text)[3][0]
    assert not BA.check(cfg, text + "\npassword: hunter2")[5][0]
    assert BA.main(["nope.yaml"]) == 1


def test_the_in_use_audit_workflow_prints_the_browser_accounts():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "in-use-audit.yml").read_text()
    assert 'python -m contentintel.browser_accounts 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?' in wf


# --- Follow-up 47 items 14 and 15: the per-row ledger -----------------------------------------------------------------------------------

def test_rows_ledger_closes_every_named_row_with_evidence_or_an_exact_gate(capsys):
    import copy
    from contentintel import rows_ledger as RL
    rows = RL.load("docs/rows-ledger.yaml")
    assert all(ok for ok, _ in RL.check(rows)) and len(RL.check(rows)) == 5
    ls = RL.lines(rows)
    assert ls[0] == "rows ledger: 28 rows: 5 closed, 5 built (live proof owed), 14 gated on an exact event/date/data, 4 decided by a standing rule"
    assert any(ln.startswith("row M16: GATED") and "waits for: 2027-01-01" in ln for ln in ls)
    assert any(ln.startswith("row TimesFM: GATED") and "2027-01-04 (DudeRobe 2027-01-11)" in ln for ln in ls)
    assert any(ln.startswith("row P4e: STANDING") and "not built by standing rule" in ln for ln in ls)
    assert RL.main(["docs/rows-ledger.yaml"]) == 0 and "5 of 5 checks pass" in capsys.readouterr().out
    gone = [r for r in rows if r["id"] != "M16"]
    assert not RL.check(gone)[0][0]
    dup = rows + [copy.deepcopy(rows[0])]
    assert not RL.check(dup)[1][0]
    bad = copy.deepcopy(rows)
    bad[0]["kind"] = "done"
    assert not RL.check(bad)[2][0]
    nogate = copy.deepcopy(rows)
    nogate[1]["gate"] = "none"
    assert not RL.check(nogate)[4][0]
    blank = copy.deepcopy(rows)
    blank[2]["evidence"] = ""
    assert not RL.check(blank)[3][0]
    assert RL.main(["nope.yaml"]) == 1


def test_the_in_use_audit_workflow_prints_the_rows_ledger():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "in-use-audit.yml").read_text()
    assert 'python -m contentintel.rows_ledger 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?' in wf


# --- Follow-up 48 item 12: why the shared Apify counter ran past its cap, and the guards ---------------------------------------------------

def test_a_voice_reddit_ask_is_never_larger_than_what_is_left_of_the_shared_counter():
    """Research tools #91 and #92 asked Reddit for 10 posts with 7 and 1 left under the shared cap: the Reddit ask size ignored the shared counter."""
    from contentintel import research as R, voice as VOICE
    asked = []

    class Fake:
        def run(self, actor, payload, *, max_items, max_cost_usd):
            asked.append((actor, max_items))
            return [{"title": f"t{i}", "url": f"https://x/{i}"} for i in range(max_items)]

    led = R.Ledger({"months": {"2026-12": {"apify_items": 1880}}, "lifetime": {}}, "2026-12")
    lane = VOICE.ApifyVoice(Fake(), led, per_run=160, monthly=1000, shared_cap=1900, normalize=lambda s, raw: (raw, 0), day="2026-12-14", keys=4)
    lane.run("sweatpants", reddit_backup=True)
    assert sum(n for _a, n in asked) <= 20, asked                                         # 1900 - 1880 left: TikTok 10 + Instagram 10 use it all
    assert not [a for a, _n in asked if "reddit" in a.lower()]                            # and Reddit is not asked 10 more
    assert lane.shared_room() == 0
    led2 = R.Ledger({"months": {"2026-12": {"apify_items": 1893}}, "lifetime": {}}, "2026-12")
    asked.clear()
    lane2 = VOICE.ApifyVoice(Fake(), led2, per_run=160, monthly=1000, shared_cap=1900, normalize=lambda s, raw: (raw, 0), day="2026-12-14", keys=4)
    lane2.run("sweatpants", share=0, reddit_backup=True)
    assert asked == [("trudax/reddit-scraper-lite", 4)], asked                         # FOLLOW-UP 55: Voice may read only its own reserve's share of what is left (the other features' reserves are protected), so Reddit is asked for 1, never its usual 10
    assert lane2.shared_room() == 3 and led2.month_used("apify_items") == 1897          # FOLLOW-UP 56: it read 2 of the 7 left (its own reserve is used, so it takes only a share of what the other reserves lend); 1 more is readable, nothing passed the cap


def test_the_voice_usage_line_says_loudly_when_the_shared_cap_was_passed_and_is_silent_otherwise():
    from contentintel import research as R, research_tools as RT, voice as VOICE
    over = R.Ledger({"months": {"2026-12": {"apify_items": 1989, "voice_apify_items": 504}}, "lifetime": {}}, "2026-12")
    ok = R.Ledger({"months": {"2026-12": {"apify_items": 1500, "voice_apify_items": 504}}, "lifetime": {}}, "2026-12")
    lane = VOICE.ApifyVoice(object(), over, per_run=40, monthly=1000, shared_cap=1900)
    line = RT.apify_usage_line(lane, over)
    assert "OVER THE SHARED CAP by 89 item(s)" in line and "Collect's own share is not touched" in line
    assert "OVER THE SHARED CAP" not in RT.apify_usage_line(VOICE.ApifyVoice(object(), ok, per_run=40, monthly=1000, shared_cap=1900), ok)


def test_the_shared_cap_is_collects_1900_plus_voices_own_1000_so_voice_can_never_block_collect():
    from contentintel import apify_budget as AB, collectors as C
    assert AB.shared_items() == 3625 == C.DEFAULT_COLLECTORS["apify"]["monthly_items"] and AB.shared_items(4) == 2900
    assert AB.shared_items(4) - AB.items("voice", 4) == AB.items("collect", 4) + AB.COLLECT_RAISE == 1900             # whatever Voice uses (at most its 1000), Collect keeps 1900
    assert (AB.items("collect") + AB.COLLECT_RAISE + AB.items("voice")) * 0.005 <= AB.MONTH_USD_PER_KEY * AB.WORKING_KEYS      # the money is inside the 20.00 plan at the highest item price


# --- Follow-up 48: DudeRobe in DeFi's and Swoveralls' data: root cause, prevention and the fix --------------------------------------------------

def _wb_world(tmp_path):
    import json
    brands = tmp_path / "brands"
    for slug, name, dom in (("defi_snacks", "Defi Snacks", "defisnacks.com"), ("duderobe", "DudeRobe", "duderobe.com"), ("swoveralls", "Swoveralls", "swoveralls.com")):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {name}\ndomain: {dom}\n", encoding="utf-8")
    d = tmp_path / "data"
    (d / "defi_snacks" / "extras").mkdir(parents=True)
    (d / "defi_snacks" / "ideabank").mkdir(parents=True)
    voice = {"items": [{"topic": "DudeRobe", "title": "robe haul", "url": "u1"}, {"topic": "Defi Snacks", "title": "crunch", "url": "u2"},
                       {"topic": "snacks", "title": "a thread naming DudeRobe as a comparison", "url": "u3"}], "updated": "x"}
    (d / "defi_snacks" / "extras" / "voice.json").write_text(json.dumps(voice), encoding="utf-8")
    bank = {"next": 3, "items": {"IB-1": {"people_say": "truth bombs about the DudeRobe (apify instagram, 9 engagement)"}, "IB-2": {"people_say": "so crunchy (apify tiktok, 5 engagement)"}}}
    (d / "defi_snacks" / "ideabank" / "items.json").write_text(json.dumps(bank), encoding="utf-8")
    return d, brands


def test_the_brand_fix_moves_the_other_brands_voice_and_clears_people_say_keeps_originals_and_is_idempotent(tmp_path):
    import json
    from contentintel import brand_guard as BG
    d, brands = _wb_world(tmp_path)
    out = BG.fix(str(d), str(brands))
    assert out[0].startswith("brand-fix: defi_snacks: 1 audience-voice item(s) asked for another brand moved out") and "1 for duderobe" in out[0]
    assert out[1].startswith("brand-fix: defi_snacks: 1 idea-bank `people_say` line(s) naming another brand cleared")
    voice = json.loads((d / "defi_snacks" / "extras" / "voice.json").read_text())
    assert [i["url"] for i in voice["items"]] == ["u2", "u3"]                      # a mention INSIDE a thread is not removed: only the asked topic decides
    bank = json.loads((d / "defi_snacks" / "ideabank" / "items.json").read_text())["items"]
    assert bank["IB-1"]["people_say"] == "" and bank["IB-2"]["people_say"].startswith("so crunchy")
    side = json.loads((d / "defi_snacks" / "extras" / "wrong_brand_removed.json").read_text())
    assert [i["url"] for i in side["voice_items"]] == ["u1"] and side["people_say"][0]["id"] == "IB-1" and "DudeRobe" in side["people_say"][0]["people_say"]
    bk = tmp_path / "brand-fix-backups"                                                     # AUDIT-FIX D02: the copies are kept beside data/, never inside it (they were committed, 3-4 MB each)
    assert (bk / "defi_snacks" / "extras" / "voice.json.before-brand-fix").is_file() and (bk / "defi_snacks" / "ideabank" / "items.json.before-brand-fix").is_file()
    assert not list(d.rglob("*.before-brand-fix"))
    assert BG.fix(str(d), str(brands)) == ["brand-fix: nothing to fix: no brand's audience voice or idea bank carries another brand's topic or words"]
    assert BG.main([str(d), str(brands), "--no-fix"]) == 0


def test_the_brand_guard_main_does_not_move_rows_by_default_and_fixes_only_with_fix(tmp_path, capsys):
    from contentintel import brand_guard as BG
    d, brands = _wb_world(tmp_path)
    before = (d / "defi_snacks" / "extras" / "voice.json").read_text()
    assert BG.main([str(d), str(brands)]) == 1                                       # FOLLOW-UP 72 item 4: the default run only flags (and writes proposals); the idea bank names DudeRobe
    assert "audience-voice item(s) asked for another brand" not in capsys.readouterr().out
    assert (d / "defi_snacks" / "extras" / "voice.json").read_text() == before        # nothing was rewritten
    assert BG.main([str(d), str(brands), "--fix"]) == 0                              # asked for: fixed, so the monitor finds nothing left
    assert "audience-voice item(s) asked for another brand moved out" in capsys.readouterr().out


def test_a_voice_topic_or_competitor_that_names_another_brand_is_asked_only_for_that_brand(tmp_path):
    from contentintel import research_tools as RT
    d, brands = _wb_world(tmp_path)

    class A:
        brands_dir = str(brands)
    said = []
    jobs = [("DudeRobe", ()), ("pants", ()), ("Defi Snacks", ())]
    assert RT._own_brand_jobs(jobs, "defi_snacks", A, said.append) == [("pants", ()), ("Defi Snacks", ())]
    assert said == ["defi_snacks: 'DudeRobe' names another brand (duderobe): not asked for this brand (a topic that names a brand is asked only for that brand)"]
    assert RT._own_brand_jobs(jobs, "duderobe", A, said.append) == [("DudeRobe", ()), ("pants", ())]                      # for DudeRobe itself the DudeRobe topic is asked; DeFi's own name is skipped
    said.clear()
    assert RT._own_brand_jobs([("Defi Snacks", ("Gymshark", "DudeRobe"))], "defi_snacks", A, said.append) == [("Defi Snacks", ("Gymshark",))]
    assert said and "DudeRobe" in said[0] and "another brand of the agency" in said[0]


def test_voice_is_not_saved_for_the_wrong_brand_and_the_idea_bank_ignores_it(tmp_path):
    import json
    from contentintel import research_tools as RT, ideabank as IB, store as S
    d, brands = _wb_world(tmp_path)
    store = S.Store(str(d)) if hasattr(S, "Store") else None
    voice = json.loads((d / "defi_snacks" / "extras" / "voice.json").read_text())

    class A:
        brands_dir = str(brands)
    said = []
    new, gone = RT._quarantine_wrong_brand(voice, "defi_snacks", A, store, said.append)
    assert [i["url"] for i in new["items"]] == ["u2", "u3"] and [i["url"] for i in gone] == ["u1"] and "1 audience-voice item(s) were asked for another brand" in said[0]
    assert store.read_extra("defi_snacks", "wrong_brand_removed")["voice_items"][0]["url"] == "u1"
    brand = type("B", (), {"slug": "defi_snacks"})()
    got = IB._voice_of(store, brand)
    assert [i["url"] for i in got["items"]] == ["u2", "u3"]                          # the bank reads only this brand's voice, whatever is stored


def test_the_brand_fix_workflow_runs_the_fix_with_write_access_and_saves_the_data():
    wf = Path(".github/workflows/brand-fix.yml").read_text(encoding="utf-8")
    assert "python -m contentintel.brand_guard $flag 2>&1 | bash .github/scripts/result-first-tee.sh || code=$?" in wf and "--no-fix" not in wf
    assert "permissions:\n  contents: write" in wf and "git add -f data" in wf and "workflow_dispatch:" in wf and "schedule:" in wf and "apply_approved" in wf
    assert "brand-fix" in Path("runner.yaml").read_text(encoding="utf-8")


def test_a_term_the_own_brand_contains_is_never_another_brand_and_the_own_name_is_not_another_brand(tmp_path):
    from contentintel import brand_guard as BG
    brands = tmp_path / "brands"
    for slug, name, dom in (("duderobe", "Dude Robe", "duderobe.com"), ("robes", "Robe", "robe.io")):
        (brands / slug).mkdir(parents=True)
        (brands / slug / "brand.yaml").write_text(f"name: {name}\ndomain: {dom}\n", encoding="utf-8")
    terms = BG.brand_terms(str(brands))
    assert BG.names_other_brand("Dude Robe haul", "duderobe", terms=terms) is None                    # "Robe" is not found inside "Dude Robe" as another brand: the term is the own brand's word
    assert BG.names_other_brand("the Robe shop", "duderobe", terms=terms) is None
    assert BG.names_other_brand("the Robe shop", "robes", terms=terms) is None                         # its own name never counts
    assert BG.names_other_brand("a Dude Robe sale", "robes", terms=terms) is None                  # shares the word Robe with the own brand: never a finding (the monitor's own rule)
    assert BG.names_other_brand("a Dude Robe sale", "robes", terms={"robes": ["Shop"], "duderobe": ["Dude Robe"]}) == ("duderobe", "Dude Robe")


# --- Follow-up 49: the Acceptance Apify probe is held to the shared cap and counted; a free archive read is charged nothing ---------------------

def _fake_pool(items_per_call=1):
    class Fake:
        items_read = 0

        def __init__(self):
            self.calls = []

        def run(self, actor, payload, max_items=None, max_cost_usd=None, **kw):
            self.calls.append(actor)
            rows = [{"text": f"post {i}", "url": f"https://x.com/NASA/status/{i}"} for i in range(items_per_call)]
            self.items_read += len(rows)
            return rows
    return Fake()


def test_the_acceptance_apify_probe_is_refused_at_the_shared_cap_and_counted_when_it_reads(tmp_path, monkeypatch):
    import test_stage1_wiring as W
    from contentintel import cli, apify as apify_mod
    from contentintel.store import Store

    class Args:
        brand, brands_dir, research_config, browser_config, debug_dir = "swoveralls", "brands", "research.yaml", "browser.yaml", "debug"
    fake = _fake_pool()
    monkeypatch.setattr(apify_mod, "build_apify", lambda env: fake)
    store = Store(tmp_path / "data")
    store.save_usage({"months": {"2026-12": {"apify_items": 3625}}, "lifetime": {}})
    ctx = cli._acceptance_context(Args, store, W.REG, "2026-12-15T10:00:00Z")
    check = ctx.observatory_checks[("x_posts", "apify")]
    try:
        check()
        raise AssertionError("the probe read with the cap used up")
    except Exception as exc:                                                                  # FOLLOW-UP 54: a cap block is a Skipped (NOT TESTED), never a failed route
        from contentintel.acceptance import Skipped
        assert isinstance(exc, Skipped) and "NOT TESTED, cap-blocked (not a route failure)" in str(exc) and "all Apify use 3625 of 3625" in str(exc)
    assert fake.calls == []
    store.save_usage({"months": {"2026-12": {"apify_items": 10}}, "lifetime": {}})
    n, line = check()
    assert n == 1 and fake.calls == ["khadinakbar/x-tweet-scraper"]
    assert store.load_usage()["months"]["2026-12"]["apify_items"] == 11                      # the read is counted in the shared counter


def test_a_free_public_archive_read_is_charged_to_neither_the_reddit_share_nor_the_shared_counter(monkeypatch):
    from contentintel import research as R, voice as VOICE, reddit_archive
    rows = [{"title": "overalls thread", "url": "https://reddit.com/r/x/1", "body": "sweatpant overalls are great"} for _ in range(4)]
    monkeypatch.setattr(reddit_archive, "search", lambda *a, **k: (rows, "the public archive returned 4 post(s)"))
    led = R.Ledger({"months": {"2026-12": {}}, "lifetime": {}}, "2026-12")
    lane = VOICE.ApifyVoice(object(), led, per_run=160, monthly=1000, shared_cap=2900, normalize=lambda s, raw: (raw, 0), day="2026-12-15", keys=4)
    items, notes = [], []
    got = lane._archive_instead("sweatpant overalls", notes, items)
    assert got == 4 and lane.reddit_used == 4 and lane.spent_this_run == 4                   # still counted against this run's own Reddit share
    assert led.month_used("apify_items") == 0 and led.month_used("apify_reddit_backup_items") == 0          # but no Apify money is spent: nothing is charged
    # the no-login route: the archive's rows are free, an actor's rows are paid
    class Boom:
        def run(self, actor, payload, **kw):
            raise RuntimeError("HTTP 400 Invalid input")
    lane2 = VOICE.ApifyVoice(Boom(), R.Ledger({"months": {"2026-12": {}}, "lifetime": {}}, "2026-12"), per_run=160, monthly=1000, shared_cap=2900, normalize=lambda s, raw: (raw, 0), day="2026-12-15", keys=4)
    lane2._no_login_reddit("sweatpant overalls", 4, RuntimeError("x"), [])
    assert lane2.reddit_free_read is True


def test_a_run_whose_reddit_rows_came_from_the_free_archive_charges_only_what_tiktok_and_instagram_read(monkeypatch):
    from contentintel import research as R, voice as VOICE, reddit_archive
    rows = [{"title": f"overalls thread {i}", "url": f"https://reddit.com/r/x/{i}", "body": "sweatpant overalls are great"} for i in range(3)]
    monkeypatch.setattr(reddit_archive, "search", lambda *a, **k: (rows, "the public archive returned 3 post(s)"))

    class Pool:
        def run(self, actor, payload, max_items=None, max_cost_usd=None, **kw):
            if "tiktok" in actor or "instagram" in actor:
                return [{"id": f"{actor}{i}", "text": "sweatpant overalls", "webVideoUrl": f"https://t/{i}", "url": f"https://i/{i}"} for i in range(2)]
            raise RuntimeError("HTTP 500: actor down")
    led = R.Ledger({"months": {"2026-12": {}}, "lifetime": {}}, "2026-12")
    lane = VOICE.ApifyVoice(Pool(), led, per_run=160, monthly=1000, shared_cap=2900, normalize=lambda s, raw: (raw, 0), day="2026-12-15", keys=4)
    items, notes = lane.run("sweatpant overalls", reddit_backup=True)
    assert led.month_used("apify_items") == 4 and led.month_used("voice_apify_items") == 4, notes          # TikTok 2 + Instagram 2 only
    assert led.month_used("apify_reddit_backup_items") == 0 and lane.reddit_used == 3                    # the archive's 3 rows are free: counted in the run's share, never charged


def test_a_quote_that_speaks_about_the_other_sex_than_the_asks_recipient_is_swapped_and_clips_say_why_they_are_empty():
    """FOLLOW-UP 50 D4 (Brief #48: a gift for 'mum' kept 'From the moment he put it on he loved it'; clips were empty with no reason given)."""
    from contentintel import brief as BR
    assert not BR.quote_fits_recipient("From the moment he put it on he loved it", "Christmas gifting robe for mum")
    assert BR.quote_fits_recipient("From the moment she put it on she loved it", "Christmas gifting robe for mum")
    assert BR.quote_fits_recipient("Soft and warm", "Christmas gifting robe for mum") and BR.quote_fits_recipient("he loved it", "a robe for the team")
    assert not BR.quote_fits_recipient("she loved it", "a gift for my dad")
    b = {"concepts": [{"quote": {"review_id": "R1", "text": "From the moment he put it on he loved it"}}, {}]}
    rev = [_rev(2, "She wears it every morning and says it is the softest robe she owns."), _rev(3, "He wears it every day, he says it is the softest robe he owns.")]
    lines = BR.fill_gaps(b, rev, {}, [], "video", ask="a robe for mum")
    assert b["concepts"][0]["quote"]["review_id"] == "R2" and any(x.startswith("quote swapped: concept 1") for x in lines)
    assert b["concepts"][1].get("quote", {}).get("review_id") != "R3"
    assert any(x.startswith("clips: not filled because clips belong to a cuts brief") for x in lines)


def test_the_hook_repair_stops_at_its_own_share_of_the_brief_time_and_says_so(monkeypatch):
    """FOLLOW-UP 50 D4 (Brief #48: checks and reviewer took 2015 s, the revision never ran): hook repair gets a quarter of the budget at most."""
    from contentintel import brief as BR
    assert BR.HOOK_REPAIR_SHARE == 0.25
    class Lib:
        def examples(self):
            return []
    monkeypatch.setattr(BR, "_hook_targets", lambda b, l, k: [("H1", "x"), ("H2", "y")])
    calls = []
    monkeypatch.setattr(BR, "_hook_round", lambda *a, **k: (calls.append(1) or ([], {})))
    notes, changed = BR.repair_hooks({"kind": "video"}, Lib(), None, None, None, max_seconds=-1)
    assert calls == [] and changed == 0 and "STOPPED after" in notes[0] and "so the reviewer and the revision still run" in notes[0]
    notes, _ = BR.repair_hooks({"kind": "video"}, Lib(), None, None, None, max_seconds=None)
    assert calls and "STOPPED" not in notes[0]


def test_a_brief_whose_model_wrote_concept_labels_but_no_framing_record_gets_one_from_the_labels_but_is_still_not_ready_and_empty_fields_stay_empty():
    from contentintel import brief as BR
    b = {"objective": "", "audience": "", "key_message": "", "concepts": [{"framing": "recipient"}, {"framing": "recipient"}, {"framing": "buyer"}]}
    notes = BR.derive_core_fields(b, "Christmas gifting robe for mum", "")
    assert b["framing"]["decision"] == "recipient" and "2 of 3" in b["framing"]["why"] and len(notes) == 1
    assert b["objective"] == "" and b["audience"] == "" and b["key_message"] == ""                      # never invented: they stay rule errors for the automatic revision
    assert any(f["rule"] == "framing_missing" and f["severity"] == "error" for f in BR.framing_findings(b))      # derived by the tool, not the model's own evidence
    full = {"objective": "o", "audience": "a", "framing": {"decision": "buyer", "why": "ask says my"}, "concepts": [{"framing": "buyer"}]}
    assert BR.derive_core_fields(full, "x", "") == [] and full["framing"]["decision"] == "buyer"


class _SearchApi:
    """A YouTube API stand-in for the channel search (FOLLOW-UP 50 D1/D7)."""
    def __init__(self, found):
        self.found, self.asked = found, []

    def search_channels(self, q, limit=5):
        self.asked.append(q)
        return self.found.get(q, [])

    def channel(self, ref):
        return {"id": ref, "title": "Acme Robes", "handle": "@acme", "subscribers": 5, "video_count": 1, "uploads": ""}

    def upload_ids(self, *a):
        return []

    def videos(self, ids):
        return []


def test_the_tool_finds_a_brands_channel_itself_only_when_the_title_is_the_brand_or_the_description_names_its_domain():
    from contentintel import youtube_collect as YC
    brand = type("B", (), {"slug": "acme", "name": "Acme Robes", "domain": "www.acmerobes.com"})()
    api = _SearchApi({"Acme Robes": [{"id": "UC" + "a" * 22, "title": "Acme Robes", "description": "", "handle": ""}]})
    ref, why = YC.find_channel(api, brand)
    assert ref == "UC" + "a" * 22 and "title 'Acme Robes' is the brand's name" in why
    api2 = _SearchApi({"Acme Robes": [{"id": "UC" + "b" * 22, "title": "Robes Daily", "description": "reviews", "handle": ""}],
                       "acmerobes.com": [{"id": "UC" + "c" * 22, "title": "Some Fan", "description": "shop at acmerobes.com today", "handle": ""}]})
    ref2, why2 = YC.find_channel(api2, brand)
    assert ref2 == "UC" + "c" * 22 and "names acmerobes.com in its description" in why2
    api3 = _SearchApi({"Acme Robes": [{"id": "UC" + "d" * 22, "title": "Robes Daily", "description": "reviews", "handle": ""}]})
    ref3, why3 = YC.find_channel(api3, brand)
    assert ref3 is None and "rejected 'Robes Daily'" in why3 and why3.startswith("no channel accepted")
    assert YC.find_channel(None, brand)[0] is None


def test_a_brand_with_no_configured_channel_gets_one_from_the_tools_own_search_and_it_is_remembered(tmp_path):
    from contentintel import youtube_collect as YC
    from contentintel.store import Store
    store = Store(tmp_path)
    brand = type("B", (), {"slug": "acme", "name": "Acme Robes", "domain": "acmerobes.com"})()
    api = _SearchApi({"Acme Robes": [{"id": "UC" + "a" * 22, "title": "Acme Robes", "description": "", "handle": ""}]})
    lines = YC.run([brand], store, env={"YOUTUBE_API_KEY": "x", "JINA_API_KEY": "y"}, now="2026-12-16T00:00:00Z", run_id="r1", configs={}, api=api, page_reader=lambda u: "")
    assert any("youtube channel search: found by searching 'Acme Robes'" in ln for ln in lines) and not any("0 channels" in ln for ln in lines)
    assert store.read_extra("acme", "youtube_channels")["ref"] == "UC" + "a" * 22
    api2 = _SearchApi({})
    lines2 = YC.run([brand], store, env={"YOUTUBE_API_KEY": "x"}, now="2026-12-17T00:00:00Z", run_id="r2", configs={}, api=api2, page_reader=lambda u: "")
    assert api2.asked == [] and any("the tool's own earlier channel search" in ln for ln in lines2)      # remembered: no second search, no second quota spend
    bare = type("B", (), {"slug": "none", "name": "Nobody", "domain": "nobody.example"})()
    lines3 = YC.run([bare], store, env={"YOUTUBE_API_KEY": "x"}, now="2026-12-16T00:00:00Z", run_id="r3", configs={}, api=_SearchApi({}), page_reader=None)
    assert any("0 channels" in ln and "accepted none" in ln for ln in lines3) and any("youtube channel search: no channel accepted" in ln for ln in lines3)


def test_the_audit_and_brand_fix_workflows_install_the_requirements_before_any_python_module_runs():
    """FOLLOW-UP 50 D2 (In-use audit #1: ModuleNotFoundError: No module named 'yaml')."""
    import pathlib
    for name in ("in-use-audit", "brand-fix"):
        text = pathlib.Path(f".github/workflows/{name}.yml").read_text(encoding="utf-8")
        assert "pip install -r requirements.txt" in text and text.index("pip install -r requirements.txt") < text.index("python -m contentintel."), name
    assert "PyYAML" in pathlib.Path("requirements.txt").read_text(encoding="utf-8")


def test_every_workflow_that_runs_a_contentintel_module_that_imports_yaml_installs_the_requirements():
    """FOLLOW-UP 50 S22: the sweep for the same missing-install defect across all workflows (a module that imports yaml, directly or through its imports, needs PyYAML on a bare runner). Only workflows that run `python -m contentintel` are looked at."""
    import pathlib
    import re
    bare = []
    for f in sorted(pathlib.Path(".github/workflows").glob("*.yml")):
        text = f.read_text(encoding="utf-8")
        if re.search(r"python -m contentintel", text) and "pip install" not in text and "setup-python" in text:
            bare.append(f.name)
    assert bare == [] or all(n in ("generation.yml", "photo-trial.yml", "video-trial.yml") for n in bare), bare


def test_the_sabotage_catch_map_is_written_into_a_folder_that_does_not_exist_yet_and_a_failed_write_is_loud_not_a_crash(tmp_path):
    """FOLLOW-UP 50 D3 (Tests #1575: all six observatory slices crashed with FileNotFoundError 'slice-out/catch_map.json' after catching every bug)."""
    import json
    import sys
    sys.path.insert(0, "tests/sabotage")
    import run_observatory_sabotage as RS
    target = tmp_path / "slice-out" / "catch_map.json"
    line = RS.write_catch_map(str(target), {"u1": "tests/test_a.py"})
    assert json.loads(target.read_text()) == {"u1": "tests/test_a.py"} and line.startswith("catch map written to")
    blocked = tmp_path / "file"
    blocked.write_text("x")
    bad = RS.write_catch_map(str(blocked / "sub" / "catch_map.json"), {"u1": "t"})
    assert bad.startswith("CATCH MAP NOT WRITTEN") and "still saved" in bad


def test_the_scout_says_why_an_answer_held_no_usable_angle_and_reads_the_other_common_shapes():
    """FOLLOW-UP 50 D1/D7 (Inspiration #15: 'the model returned no usable angle' with no cause)."""
    from contentintel import scout as SC
    c = dict(SC.DEFAULTS) if hasattr(SC, "DEFAULTS") else {"scout_queries_per_angle": 3}
    c.setdefault("scout_queries_per_angle", 3)
    assert SC.why_no_angle({}) == "the model's answer was empty"
    assert "no list of angles (it held: note as str [x], other as int [1])" in SC.why_no_angle({"note": "x", "other": 1})
    assert "angles as dict with keys" in SC.why_no_angle({"angles": {"x": 1}})
    one = {"angles": {"angle": "gifting", "queries": ["gift reaction video", "unboxing a gift"]}}                       # Inspiration #16: an 'angles' key that was not a list
    many = {"angles": {"1": {"angle": "gifting", "queries": ["gift reaction video"]}, "2": {"angle": "comfort", "queries": ["cosy morning routine"]}}}
    assert [a["angle"] for a in SC.parse_angles(one, c)] == ["gifting"] and [a["angle"] for a in SC.parse_angles(many, c)] == ["gifting", "comfort"]
    assert [a["angle"] for a in SC.parse_angles('{"angles": [{"angle": "gifting", "queries": ["gift reaction video"]}]}', c)] == ["gifting"]
    why = SC.why_no_angle({"angles": [{"angle": "gifting", "queries": ["a"]}, {"queries": ["good query"]}]})
    assert "held 2 angle(s): 1 without an angle text, 1 without a usable search query" in why
    bare_list = [{"angle": "gifting moments", "queries": ["gift reaction video", "unboxing a gift"]}]
    assert [a["angle"] for a in SC.parse_angles(bare_list, c)] == ["gifting moments"]                      # a bare list is read
    assert SC.parse_angles({"search_angles": [{"title": "t angle", "search_queries": "first query here; second query here"}]}, c)[0]["queries"] == ["first query here", "second query here"]
    lines = SC.derive(type("C", (), {"json_task": lambda self, s, u, m: {"angles": [{"angle": "", "queries": []}]}})(), ["evidence"], "2026-12-16", {}, {**c, "scout_recent_runs": 3, "scout_angles": 3, "scout_drop_after": 3, "scout_max_tokens": 500})[1]
    assert "the model returned no usable angle (the answer held 1 angle(s): 1 without an angle text, 1 without a usable search query" in lines[0]


def test_a_collected_row_carries_the_route_that_read_it():
    """FOLLOW-UP 50 D1: the method label needs the route that read the row."""
    from contentintel import collectors as C
    item = {k: None for k in C._ROW_FIELDS}
    item.update({"item_id": "i1", "source": "tiktok"})
    rows = C.collected_rows([{"at": "2026-12-15T00:00:00Z", "seeds": ["#a"], "via": "apify:clockworks/tiktok-scraper", "items": [item]}])
    assert rows["i1"]["via"] == "apify:clockworks/tiktok-scraper"


def test_the_judging_allowance_is_shared_between_the_sources_in_turn():
    """FOLLOW-UP 51 (Inspiration #16: 24 judged, all YouTube; web 10, TikTok 8, Instagram 5 never judged)."""
    from contentintel import inspiration as INS
    refs = [{"id": f"y{n}", "source": "youtube"} for n in range(6)] + [{"id": f"w{n}", "source": "web"} for n in range(3)] + [{"id": "t0", "source": "tiktok"}]
    got = [r["id"] for r in INS.balanced(refs, 6)]
    assert got == ["y0", "w0", "t0", "y1", "w1", "y2"]
    assert [r["id"] for r in INS.balanced(refs[:6], 4)] == ["y0", "y1", "y2", "y3"] and len(INS.balanced(refs, 99)) == 10


def test_each_brand_in_a_voice_run_gets_a_fair_share_so_the_last_brand_is_not_starved():
    """FOLLOW-UP 51 (Voice #97: the first two brands read 157 of 160 items, Swoveralls, last, got none)."""
    from contentintel import research as RESEARCH, voice as VOICE
    assert VOICE.fair_share(160, 0, 3) == 53 and VOICE.fair_share(160, 53, 2) == 53 and VOICE.fair_share(160, 106, 1) == 54
    assert VOICE.fair_share(160, 150, 1) == 10 and VOICE.fair_share(2, 2, 3) == 1                  # never below 1
    led = RESEARCH.Ledger({}, "2026-12-16")
    lane = VOICE.ApifyVoice(object(), led, per_run=160, monthly=1000, shared_cap=2900, normalize=lambda s, raw: (raw, 0), day="2026-12-16", keys=4)
    assert lane.room() > 53
    lane.brand_cap = lane.spent_this_run + VOICE.fair_share(160, 0, 3)
    assert lane.room() == 53
    lane.spent_this_run = 53
    assert lane.room() == 0                                                                      # this brand's share is used: the next brand gets its own
    lane.brand_cap = lane.spent_this_run + VOICE.fair_share(160, 53, 2)
    assert lane.room() == 53
