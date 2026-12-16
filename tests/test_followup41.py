"""Follow-up 37 (Update 89 / v36): YouTube as a collector source with the official route first and the page reader behind it. Behavioural: fake API and reader, real store, real rows."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import pytest  # noqa: E402

from contentintel import collectors as C  # noqa: E402
from contentintel import youtube_collect as Y  # noqa: E402
from contentintel.store import Store  # noqa: E402

NOW = "2026-12-14T12:00:00Z"
ITEM = {"id": "abcdefghijk", "snippet": {"channelId": "UCxxxxxxxxxxxxxxxxxxxxxx", "channelTitle": "Swov", "title": "Cozy day", "publishedAt": "2026-12-01T10:00:00Z", "description": "line one\nline two", "tags": ["cozy"],
                                          "thumbnails": {"high": {"url": "https://i.ytimg.com/x.jpg"}}}, "statistics": {"viewCount": "1200", "likeCount": "80", "commentCount": "5"}, "contentDetails": {"duration": "PT45S", "caption": "false"}}


class FakeAPI:
    def __init__(self, fail=None, empty=False):
        self.fail, self.empty, self.calls = fail, empty, []

    def channel(self, ref):
        self.calls.append(("channel", ref))
        if self.fail:
            raise self.fail
        return {"id": "UCxxxxxxxxxxxxxxxxxxxxxx", "title": "Swov", "handle": ref, "subscribers": 10, "video_count": 3, "uploads": "UUplaylist"}

    def upload_ids(self, playlist, limit):
        self.calls.append(("upload_ids", playlist, limit))
        return [] if self.empty else ["abcdefghijk"]

    def videos(self, ids):
        self.calls.append(("videos", tuple(ids)))
        return [ITEM]


PAGE = "Videos\n[Cozy day at home](https://www.youtube.com/watch?v=aaaaaaaaaaa)\n[Short one](https://www.youtube.com/shorts/bbbbbbbbbbb)\nsee https://youtu.be/ccccccccccc"


def _brand(slug="swov", domain="swov.example"):
    return SimpleNamespace(slug=slug, domain=domain)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


def _run(store, **kw):
    base = dict(env={"YOUTUBE_API_KEY": "k", "JINA_API_KEY": "j"}, now=NOW, run_id="r1", configs={"swov": {"youtube": {"channels": ["@swoveralls"]}}}, api=FakeAPI(), page_reader=lambda url: PAGE)
    base.update(kw)
    return Y.run([_brand()], store, **base)


def test_the_official_route_delivers_and_the_page_reader_is_not_asked(store):
    asked = []
    lines = _run(store, page_reader=lambda url: asked.append(url) or PAGE)
    text = "\n".join(lines)
    assert asked == [] and "delivered by data_api (data_api: 1 item(s))" in text and "a fallback" not in text
    assert "YOUTUBE_API_KEY SET, JINA_API_KEY SET" in text and "'k'" not in text and '"j"' not in text
    assert "youtube channel record (from research.yaml)" in text and '"uploads": "UUplaylist"' in text
    rec = store.read_collected("swov")[0]
    row = rec["items"][0]
    assert rec["source"] == "youtube" and rec["via"] == "data_api" and rec["from_site_data"] == 1
    assert row["item_id"] == "youtube:abcdefghijk" and row["views"] == 1200 and row["likes"] == 80 and row["comments"] == 5 and row["title"] == "Cozy day" and row["found_via"] == "data_api"
    assert "1 video(s) saved, 1 new, via data_api; public numbers only" in text and "YouTube collector: 1 video(s) saved in this run" in text


def test_a_failed_official_read_falls_back_to_the_page_reader_and_says_what_it_cannot_give(store):
    lines = _run(store, api=FakeAPI(fail=RuntimeError("quota used up")))
    text = "\n".join(lines)
    assert "delivered by page_reader (a fallback: the first route did not deliver)" in text and "data_api: failed: RuntimeError: quota used up" in text
    assert "links and titles only: views, likes and comments are not available on this route" in text
    rows = store.read_collected("swov")[0]["items"]
    assert {r["item_id"] for r in rows} == {"youtube:aaaaaaaaaaa", "youtube:bbbbbbbbbbb", "youtube:ccccccccccc"} and all(r["views"] is None and r["found_via"] == "page_reader" for r in rows)
    assert rows[0]["title"] == "Cozy day at home"


def test_an_official_read_that_returns_nothing_also_falls_back(store):
    text = "\n".join(_run(store, api=FakeAPI(empty=True)))
    assert "data_api: returned nothing" in text and "delivered by page_reader" in text


def test_no_keys_means_both_routes_say_not_set_and_nothing_is_saved(store):
    lines = _run(store, env={}, api=None, page_reader=None)
    text = "\n".join(lines)
    assert "YOUTUBE_API_KEY NOT SET, JINA_API_KEY NOT SET" in text and "NO ROUTE DELIVERED" in text and "data_api: failed: YOUTUBE_API_KEY is NOT SET" in text and "page_reader: failed: JINA_API_KEY is NOT SET" in text
    assert store.read_collected("swov") == [] and "0 videos saved (explicit zero" in text and "YouTube collector: 0 video(s) saved in this run" in text


def test_a_brand_with_no_channel_says_zero_and_a_home_page_link_is_found_without_hardcoding(store):
    text = "\n".join(_run(store, configs={}, get_home=lambda url: "<p>no social</p>"))
    assert "0 channels (none in research.yaml social.youtube.channels, none linked from the home page, and the tool's own channel search accepted none" in text and store.read_collected("swov") == []
    seen = []
    lines = _run(store, configs={}, get_home=lambda url: seen.append(url) or '<a href="https://www.youtube.com/@brandown">yt</a>')
    assert seen == ["https://swov.example"] and any("youtube @brandown" in line or "(swov @brandown)" in line for line in lines) and any("(from the brand's home page)" in line for line in lines)


def test_a_second_run_counts_the_same_videos_as_not_new(store):
    _run(store)
    assert "1 video(s) saved, 0 new" in "\n".join(_run(store))


def test_a_dry_run_reads_nothing(store):
    api = FakeAPI()
    text = "\n".join(_run(store, api=api, dry_run=True))
    assert api.calls == [] and "dry run, not read" in text and store.read_collected("swov") == []


def test_channel_references_in_every_form_and_the_page_links_parse():
    assert Y.channel_ref("https://www.youtube.com/@swoveralls/videos") == "@swoveralls" and Y.channel_ref("@x1") == "@x1" and Y.channel_ref("UC" + "a" * 22) == "UC" + "a" * 22 and Y.channel_ref("swoveralls") == ""
    assert Y.discover_channels('<a href="https://youtube.com/@Ab">x</a> <a href="https://www.youtube.com/@ab">y</a>') == ["@Ab"]
    assert [r["item_id"] for r in Y.link_rows(PAGE)] == ["youtube:aaaaaaaaaaa", "youtube:bbbbbbbbbbb", "youtube:ccccccccccc"]


def test_the_collect_config_accepts_youtube_channels_and_rejects_other_keys():
    cfg = C.parse_collect_config({"social": {"youtube": {"channels": ["@a", "UC" + "b" * 22]}}}, "t")
    assert cfg["youtube"]["channels"] == ["@a", "UC" + "b" * 22]
    assert C.parse_collect_config({}, "t")["youtube"] == {"channels": []}
    with pytest.raises(C.CollectError):
        C.parse_collect_config({"social": {"youtube": {"playlists": ["x"]}}}, "t")


def test_the_collect_command_runs_the_youtube_collector_by_default_and_keeps_it_out_of_the_browser_sources():
    src = (Path(__file__).parent.parent / "contentintel" / "cli.py").read_text()
    assert "yt_mod.run(brands, store" in src and '[n for n in wanted if n != "youtube"]' in src and "youtube" not in C.SOURCES
    assert "page_reader=yt_mod.default_page_reader(env)" in src and "api=yt_mod.default_api(env, store.data_dir, now)" in src


def test_inspiration_asks_youtube_a_rotating_window_of_the_configured_queries_and_itemises_the_source():
    from contentintel import inspiration as INS
    cfg = INS.load_config(str(Path(__file__).parent.parent / "inspiration.yaml"))
    q0, w0 = INS.youtube_queries(cfg, 0)
    q1, w1 = INS.youtube_queries(cfg, 1)
    assert len(q0) == 5 and w0 == "5 of 15, window starting at 0" and w1 == "5 of 15, window starting at 5" and not set(q0) & set(q1)
    assert INS.youtube_queries({**cfg, "youtube_queries_per_run": 0}, 0)[0] == []
    asked = []

    def fake(q, n):
        asked.append((q, n))
        return ([{"title": f"Reel about {q}", "description_line": "a hook", "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "views": 5000, "likes": 90, "published_at": "2026-12-01T00:00:00Z"}], "official") if q == q0[0] else ([], "")
    refs, notes = INS.gather({**cfg, "inbox": [], "queries": cfg["queries"]}, "/nonexistent", [], lambda q, n: ([], "archive empty"), youtube_search=fake, day_number=0)
    yt = [r for r in refs if r["source"] == "youtube"]
    assert [a[0] for a in asked] == q0 and all(a[1] == 6 for a in asked)
    assert len(yt) == 1 and yt[0]["signals"]["views"] == 5000 and yt[0]["url"].endswith("aaaaaaaaaaa")
    text = "\n".join(notes)
    assert f"YouTube query {q0[0]!r}: 1 row(s)" in text and "YouTube source: 5 queries asked (5 of 15, window starting at 0); duplicates are dropped before judging" in text and "1 from youtube" in text
    refs2, notes2 = INS.gather(cfg, "/nonexistent", [], lambda q, n: ([], ""), youtube_search=None)
    assert not [r for r in refs2 if r["source"] == "youtube"] and "YouTube source: not used this run" in "\n".join(notes2)


def test_a_youtube_query_that_fails_is_said_and_the_others_still_run():
    from contentintel import inspiration as INS
    cfg = INS.load_config(str(Path(__file__).parent.parent / "inspiration.yaml"))
    calls = []

    def fake(q, n):
        calls.append(q)
        if len(calls) == 1:
            raise RuntimeError("quota")
        return [], ""
    _refs, notes = INS.gather(cfg, "/nonexistent", [], lambda q, n: ([], ""), youtube_search=fake)
    assert len(calls) == 5 and any("failed: RuntimeError: quota" in n for n in notes)


def test_the_inspiration_command_wires_the_youtube_search_and_always_prints_its_lines():
    src = (Path(__file__).parent.parent / "contentintel" / "intel_cli.py").read_text()
    assert "youtube_search=yt_search, day_number=day" in src and '"inspiration: YouTube"' in src


def _runner():
    sys.path.insert(0, str(Path(__file__).parent / "sabotage"))
    import run_observatory_sabotage as RS
    return RS


def test_the_catch_map_puts_the_file_that_caught_a_bug_first_and_keeps_every_other_file_after_it(tmp_path, monkeypatch):
    RS = _runner()
    (tmp_path / "tests").mkdir()
    for name in ("test_a.py", "test_b.py", "test_c.py"):
        (tmp_path / "tests" / name).write_text("def test_x():\n    pass\n")
    seen = {}

    def fake_run(cmd, **kw):
        seen["files"] = [a for a in cmd if a.startswith("tests/")]
        return SimpleNamespace(returncode=1, stdout="FAILED tests/test_c.py::test_x - boom", stderr="")
    monkeypatch.setattr(RS.subprocess, "run", fake_run)
    monkeypatch.setattr(RS, "TESTS", [])
    monkeypatch.setattr(RS, "related_tests", lambda workdir, rel: ["tests/test_b.py"])
    monkeypatch.delenv("SABOTAGE_TESTS", raising=False)
    monkeypatch.setitem(RS.CATCH_MAP, "m1", "tests/test_c.py")
    ok, tail = RS.run_tests(tmp_path, "contentintel/x.py", "m1")
    assert not ok and seen["files"] == ["tests/test_c.py", "tests/test_b.py", "tests/test_a.py"]          # mapped file first, related next, EVERY other file still follows
    RS.run_tests(tmp_path, "contentintel/x.py", "unmapped")
    assert seen["files"] == ["tests/test_b.py", "tests/test_a.py", "tests/test_c.py"]
    assert RS.caught_by(tail) == "tests/test_c.py" and RS.caught_by("all passed") == ""


def test_a_missing_or_broken_catch_map_is_an_empty_map(tmp_path):
    RS = _runner()
    assert RS.load_catch_map(tmp_path / "none.json") == {}
    (tmp_path / "bad.json").write_text("{not json")
    assert RS.load_catch_map(tmp_path / "bad.json") == {}
    (tmp_path / "ok.json").write_text('{"a": "tests/test_x.py", "b": 3, "c": "elsewhere.py"}')
    assert RS.load_catch_map(tmp_path / "ok.json") == {"a": "tests/test_x.py"}


def test_the_stage6_observatory_to_ideabank_line_counts_from_the_saved_file(tmp_path):
    from contentintel import learning as LN
    store = SimpleNamespace(data_dir=tmp_path)
    assert "no Idea Bank file yet" in LN.observatory_ideabank_line(store, "b") and "0 Observatory items (explicit zero)" in LN.observatory_ideabank_line(store, "b")
    (tmp_path / "b" / "ideabank").mkdir(parents=True)
    items = [{"source_item_id": "observatory:x1", "state": "kept"}, {"source_item_id": "observatory:x2", "state": "removed"}, {"source_item_id": "observatory:x3", "state": "removed"},
             {"source_item_id": "meta_ads:9", "state": "kept"}, {"source_item_id": "", "state": "kept"}]
    (tmp_path / "b" / "ideabank" / "items.json").write_text(__import__("json").dumps({"items": items, "next": 6}))
    assert LN.observatory_ideabank_line(store, "b") == "b: Stage 6 Observatory to Idea Bank: 3 of 5 Idea Bank item(s) came from the Observatory (kept 1, removed 2)"
    (tmp_path / "c" / "ideabank").mkdir(parents=True)
    (tmp_path / "c" / "ideabank" / "items.json").write_text(__import__("json").dumps({"items": {"a": {"source_item_id": "meta_ads:1", "state": "kept"}}}))
    assert "0 of 1 Idea Bank item(s) came from the Observatory (0: explicit zero)" in LN.observatory_ideabank_line(store, "c")


def test_the_collect_engagement_run_prints_the_observatory_to_ideabank_line():
    src = (Path(__file__).parent.parent / "contentintel" / "learning.py").read_text()
    assert "+ [observatory_ideabank_line(store, args.brand)]:" in src
