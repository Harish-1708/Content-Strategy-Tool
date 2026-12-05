"""Follow-up 16 (v15): the inspiration lane (N4) judges MECHANISM, adapts to every brand, and names no brand."""
import json
from pathlib import Path

from contentintel import inspiration as INS

MECH = {"format": "montage reel", "hook": "POV: one more christmas in the 90s", "structure": "POV hook then small warm moments", "emotion": "nostalgia", "music_feel": "one warm song", "occasions": ["christmas", "summer"], "fit": 0.9, "why": "reusable"}


class Client:
    def __init__(self, fit=0.9, fail_adapt_for=()):
        self.calls, self.fit, self.fail = [], fit, fail_adapt_for

    def json_task(self, system, user, max_tokens=None):
        self.calls.append((system, user))
        if system == INS.MECH_SYSTEM:
            return {**MECH, "fit": self.fit}
        if any(f in user for f in self.fail):
            raise RuntimeError("boom")
        name = user.split("Brand: ")[1].split("\n")[0]
        return {"concept": f"{name} montage", "hook": f"POV: {name}", "moments": ["a", "b", "c"], "music_feel": "warm", "cta": "shop", "claims_needed": []}


BRANDS = [{"slug": "a", "name": "Alpha", "sells": "robes"}, {"slug": "b", "name": "Beta", "sells": "snacks"}, {"slug": "c", "name": "Gamma", "sells": ""}]
CFG = {**INS.DEFAULTS, "inbox": [{"url": "https://x/1", "title": "t1", "note": "n"}]}


def test_every_brand_is_adapted_from_one_mechanism_and_no_brand_is_named_in_the_module():
    rec, lines = INS.run(CFG, Client(), [{"id": "inbox-1", "source": "inbox", "title": "t1", "text": "", "url": "u"}], BRANDS, "2026-12-05")
    item = rec["items"][0]
    assert set(item["adapted"]) == {"a", "b", "c"} and item["adapted"]["b"]["hook"] == "POV: Beta"
    assert item["adapted"]["a"]["status"].startswith("proposal")
    src = Path(INS.__file__).read_text(encoding="utf-8").lower() + Path("inspiration.yaml").read_text(encoding="utf-8").lower()
    for word in ("swoveralls", "duderobe", "defi", "snack"):
        assert word not in src


def test_a_low_fit_mechanism_is_set_aside_and_said_so():
    rec, lines = INS.run(CFG, Client(fit=0.3), [{"id": "x-1", "source": "archive", "title": "t", "text": "", "url": ""}], BRANDS, "now")
    assert rec["items"] == [] and any("set aside" in l and "0.30" in l for l in lines)


def test_one_failed_adaptation_does_not_stop_the_other_brands():
    rec, _ = INS.run(CFG, Client(fail_adapt_for=("Beta",)), [{"id": "x-1", "source": "inbox", "title": "t", "text": "", "url": ""}], BRANDS, "now")
    item = rec["items"][0]
    assert set(item["adapted"]) == {"a", "c"} and item["not_adapted"] == ["b: RuntimeError"]


def test_the_mechanism_is_judged_without_the_brand_and_the_adaptation_is_given_it():
    c = Client()
    INS.run(CFG, c, [{"id": "x-1", "source": "inbox", "title": "t", "text": "", "url": ""}], BRANDS[:1], "now")
    judge = [u for s, u in c.calls if s == INS.MECH_SYSTEM][0]
    adapt = [u for s, u in c.calls if s == INS.ADAPT_SYSTEM][0]
    assert "Alpha" not in judge and "Alpha" in adapt and "robes" in adapt


def test_gather_reads_inbox_archive_and_set_aside_posts_and_dedupes(tmp_path):
    d = tmp_path / "a" / "extras"
    d.mkdir(parents=True)
    (d / "reddit_dropped.json").write_text(json.dumps({"dropped": [{"why": "off-topic", "item": {"title": "A cozy montage", "text": "x"}}, {"why": "spam", "item": {"title": "no"}}]}))
    cfg = {**INS.DEFAULTS, "inbox": ["https://x/1"], "queries": ["q1"], "occasions": ["summer"]}
    seen = []

    def arch(q, n):
        seen.append(q)
        return [{"title": "Same post", "body": "b", "url": "u"}], f"ok {q}"
    refs, notes = INS.gather(cfg, tmp_path, ["a"], arch)
    assert seen == ["q1", "summer nostalgia montage", "summer POV"]
    assert [r["source"] for r in refs] == ["inbox", "archive", "set-aside"]            # the repeated archive post is kept once; the spam row is not a reference
    assert refs[2]["title"] == "A cozy montage"


def test_the_inbox_example_is_in_the_shipped_config_and_the_lane_is_wired():
    cfg = INS.load_config("inspiration.yaml")
    assert cfg["enabled"] and any("90s" in str(r) for r in cfg["inbox"]) and len(cfg["queries"]) >= 4
    from contentintel import services
    from contentintel.ai import ranking
    assert services.JOB_LANES["inspiration"] == "inspiration_json" and "inspiration_json" in ranking.JOBS
    assert "inspiration_json" in Path("ai_lanes.yaml").read_text() and "inspiration_json" in Path(".github/workflows/pool-retest.yml").read_text()


def test_unknown_setting_is_refused(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("enabled: true\nbogus: 1\n")
    try:
        INS.load_config(p)
    except ValueError as e:
        assert "bogus" in str(e)
    else:
        raise AssertionError("accepted")


def test_run_inspiration_saves_proposals_for_every_brand_folder(tmp_path, monkeypatch):
    import argparse
    from contentintel import intel_cli
    brands = tmp_path / "brands"
    for s in ("one", "two"):
        (brands / s).mkdir(parents=True)
        (brands / s / "brand.yaml").write_text(f"slug: {s}\nname: Brand {s}\nplatform: shopify\ndomain: {s}.com\ncategory_schema: x\n")
    args = argparse.Namespace(brands_dir=str(brands), data_dir=str(tmp_path / "data"), inspiration_config="inspiration.yaml", research_config="research.yaml")
    rc = intel_cli.run_inspiration(args, None, "2026-12-05T00:00:00Z", client=Client(), archive=lambda q, n: ([], "ok"))
    saved = json.loads((tmp_path / "data" / "_shared" / "inspiration.json").read_text())
    assert rc == 0 and saved["items"] and set(saved["items"][0]["adapted"]) == {"one", "two"}


def test_formula_overrides_are_read_per_brand_slug_and_never_leak_between_brands(tmp_path):
    """F16 N14: a pattern in one brand's folder reaches that brand's library only; a brand with no file gets none."""
    from contentintel import formulas as F
    for slug, pat in (("one", "ONE-PATTERN"), ("two", "TWO-PATTERN")):
        (tmp_path / slug).mkdir()
        (tmp_path / slug / "formula_overrides.json").write_text(json.dumps({"instagram": {"question_hook": {"add": [pat]}}}))
    (tmp_path / "three").mkdir()

    def adds(slug):
        lib = F.load_library(None, brand=slug, brands_dir=str(tmp_path))
        return (lib.overrides.get("instagram", {}).get("question_hook", {}) or {}).get("add", [])
    assert adds("one") == ["ONE-PATTERN"] and adds("two") == ["TWO-PATTERN"] and "ONE-PATTERN" not in adds("three")


def test_the_three_shipped_override_files_load_and_add_patterns():
    from contentintel import formulas as F
    for slug in ("swoveralls", "duderobe", "defi_snacks"):
        lib = F.load_library(None, brand=slug, brands_dir="brands")
        added = sum(len(e.get("add", [])) for e in lib.overrides.get("instagram", {}).values())
        assert added >= 3, slug


def test_the_scoring_backlog_can_shrink_each_run_intake_is_below_scoring_capacity():
    from contentintel import ideabank as IB
    s = IB.IdeaBankSettings()
    assert s.score_batch * s.max_scoring_calls > 2 * s.max_new_per_run          # F16 N12: capacity per run is several times the intake, so waiting items are drained
