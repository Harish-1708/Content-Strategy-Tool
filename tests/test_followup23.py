"""v19 (Follow-up 20): the open-source retention reader (item 33)."""
from contentintel import youtube_lint


def _info(vals, dur=30):
    n = len(vals)
    return {"duration": dur, "heatmap": [{"start_time": i * dur / n, "end_time": (i + 1) * dur / n, "value": v} for i, v in enumerate(vals)]}


def test_heatmap_reads_thirds_and_peak():
    got = youtube_lint.read_heatmap(_info([0.2, 0.2, 0.2, 0.5, 0.5, 0.5, 1.0, 0.9, 0.8]))
    assert got["points"] == 9 and got["kind"] == "heatmap"
    assert got["first_third"] == 0.2 and got["last_third"] == 0.9
    assert got["peak_at"] == 20
    assert any("look at the hook" in ln for ln in got["lines"])
    assert any("relative replay interest" in ln for ln in got["lines"])


def test_heatmap_missing_is_reported_not_invented():
    got = youtube_lint.read_heatmap({"duration": 30})
    assert got["points"] == 0 and "no public 'Most replayed'" in got["lines"][0]
    assert youtube_lint.read_heatmap({"heatmap": [{"start_time": 0, "end_time": 1, "value": 1}]})["points"] == 1


def test_ytdlp_info_returns_heatmap():
    import json
    from types import SimpleNamespace
    from contentintel.ytdlp_youtube import YtDlpYouTube
    run = lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(_info([1, 1, 1])) + "\n", stderr="")  # noqa: E731
    assert len(YtDlpYouTube(run=run, installed=True).info("abc")["heatmap"]) == 3


def test_pillow_pin_opens_avif():
    import re
    from pathlib import Path
    line = next(ln for ln in Path("requirements.txt").read_text().splitlines() if ln.startswith("Pillow"))
    major, minor = map(int, re.search(r"(\d+)\.(\d+)", line).groups())
    assert (major, minor) >= (11, 3)


def test_capped_apify_holds_the_shared_cap():
    import pytest
    from contentintel.apify import CappedApify
    from contentintel.providers import ProviderConfigError

    class Inner:
        seen = []

        def run(self, actor, payload, max_items=None, **kw):
            self.seen.append(max_items)
            return [{}] * max_items

    inner = Inner()
    pool = CappedApify(inner, used=1195, cap=1200, feature="voice")
    assert pool.room() == 5
    assert len(pool.run("a", {}, max_items=50, max_cost_usd=1.0)) == 5 and inner.seen == [5]     # asked 50, only the 5 left are read
    with pytest.raises(ProviderConfigError):
        pool.run("a", {}, max_items=1, max_cost_usd=1.0)
    assert len(inner.seen) == 1                                                 # nothing was read once the cap was used up


def test_claude_budget_give_back(tmp_path):
    from contentintel.ideabank import ClaudeBudget
    from contentintel.store import Store
    st = Store(tmp_path / "data")
    b = ClaudeBudget(st, "2026-12-08T00:00:00Z", 10)
    assert b.take() and b.take() and b.used == 2
    b.give_back()
    assert b.used == 1 and ClaudeBudget(st, "2026-12-08T00:00:00Z", 10).used == 1
    b.give_back(5)
    assert b.used == 0


def test_routed_claude_without_allowance_raises_instead_of_calling_claude():
    import pytest
    from contentintel import services
    from contentintel.providers import ProviderError

    class Claude:
        called = 0

        def json_task(self, *a, **k):
            Claude.called += 1
            return {"x": 1}

    rc = services.RoutedClaude(Claude(), "idea_score", lambda: None, lambda: "2026-12-08T00:00:00Z")
    rc.allow_claude = False
    with pytest.raises(ProviderError):
        rc.json_task("sys", "user")
    assert Claude.called == 0
    rc.allow_claude = True
    assert rc.json_task("sys", "user") == {"x": 1} and Claude.called == 1


def test_swoveralls_facebook_page_and_min_score():
    import yaml
    from contentintel.facebook_posts import pages_for
    cfg = yaml.safe_load(open("brands/swoveralls/research.yaml"))
    assert any(p["url"].rstrip("/") == "https://www.facebook.com/swoveralls" for p in pages_for(cfg["social"]))
    assert yaml.safe_load(open("observatory.yaml"))["discovery"]["min_score"] == 35


def test_single_client_apify_counts_items_read():
    from contentintel.apify import Apify
    a = Apify.__new__(Apify)
    a.items_read = 0
    a._run = lambda actor, payload, **kw: [1, 2, 3]
    from contentintel import apify as AP
    AP._LADDER.active = True                                  # the pool / capped client already judged this read (FOLLOW-UP 71 item 6: a read with no declared limits is refused, so the limits are given)
    try:
        assert len(a.run("x", {}, max_items=5, max_cost_usd=1.0)) == 3 and a.items_read == 3
    finally:
        AP._LADDER.active = False
