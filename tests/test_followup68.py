"""Follow-up 68 (v66): the Voice cookie reader for TikTok and Instagram. The pages are SYNTHETIC copies of the structure of the pages the owner captured on 2026-12-20 (invented accounts and captions: no real
account, post or caption from the capture is stored in the repository)."""
import shutil
from pathlib import Path

import pytest

from contentintel import contract as K
from contentintel import research_tools as RT
from contentintel import session_reader as R
from contentintel import voice as VOICE
from contentintel.store import Store

from test_update65 import _args, checkout
from test_update64 import Get, HN, RD, Runner, SETTINGS

ROOT = Path(__file__).resolve().parent.parent


def _tt_card(user, vid, caption, likes):
    return (f'<div data-e2e="explore-item" role="button"><div><a href="https://www.tiktok.com/@{user}/video/{vid}"><canvas></canvas><div data-e2e="explore-waterfall-static-cover"><picture>'
            f'<img alt="{caption} created by {user} with sound"></picture></div><div data-e2e="explore-card-info"><div data-e2e="explore-card-like-container"><svg></svg>{likes}</div></div></a></div></div>')


EXPLORE = ('<html><body><div data-e2e="explore-item-list">' + _tt_card("alpha_one", "7700000000000000001", "Overalls haul for winter #fyp", "681.6K") + _tt_card("beta_two", "7700000000000000002", "Cat falls off the shelf", "1.2M")
           + _tt_card("gamma_3", "7700000000000000003", "Wash test of a denim overall", "3,981")
           + '<a href="https://www.tiktok.com/@alpha_one/video/7700000000000000001">again</a></div><script>var x = "<a href=/@no/video/9>";</script></body></html>')

FOR_YOU = ('<html><body><article><section data-e2e="feed-video" id="media-card-0" data-player-item-id="7700000000000000009"></section></article>'
           '<span data-e2e="like-count">24.3K</span><span data-e2e="comment-count">338</span><span data-e2e="share-count">1,182</span><span data-e2e="favorite-count">4794</span>'
           '<div data-e2e="video-desc">This overall changed my frizzy winter wardrobe</div><div data-e2e="cinema-creator-identity">shop_vava Follow</div></body></html>')


def _ig_post(user, code, when, likes, comments, caption, kind="p"):
    return (f'<article><header><img alt="{user}\'s profile picture"><a href="https://www.instagram.com/{user}/">{user}</a><time datetime="{when}">1w</time></header>'
            f'<a href="https://www.instagram.com/{kind}/{code}/"><img alt="Photo by {user} on December 06, 2026."></a>'
            f'<div>Like {likes} Comment {comments} Repost 33 Share 111 Save <a href="https://www.instagram.com/{user}/">{user}</a> {caption}</div></article>')


IG_AD = ('<article><a href="https://www.instagram.com/sponsor_co/">sponsor_co</a> Ad More options Learn more Like 15 Comment Share Save '
         '<a href="https://www.facebook.com/ads/ig_redirect/?d=zz">Learn more</a><a href="https://www.instagram.com/p/AdPost12/">x</a></article>')
IG_AD2 = ('<article><a href="https://www.instagram.com/shop_two/">shop_two</a> Sponsored Like 9 Comment 1 Share Save <a href="https://www.facebook.com/ads/ig_redirect/?d=q">buy</a>'
          '<a href="https://www.instagram.com/p/AdPost34/">x</a></article>')
IG_FEED = ('<html><body>' + _ig_post("aaa.user", "Dg111", "2026-12-07T03:51:13.000Z", "3,981", 68, "winter overall outfit idea") + IG_AD + IG_AD2
           + _ig_post("bbb_user", "Dg222", "2026-12-06T14:51:03.000Z", "439K", "1,321", "second post about overalls", kind="reel") + '</body></html>')
IG_TAG = ('<html><body><main><a href="/p/Dg333/"><img alt="Overalls styled three ways"></a><a href="/reel/Dg444/"><img alt="Denim overall try on"></a><a href="/p/Dg333/"><img alt="dup"></a><a href="/p/NoImg/"></a></main></body></html>')


def test_numbers_with_k_m_and_commas_are_read():
    assert [R.number(x) for x in ("681.6K", "1.2M", "3,981", "Like 439K", "", "no digits", "7")] == [681600, 1200000, 3981, 439000, None, None, 7]


def test_a_tiktok_grid_gives_one_row_per_video_with_author_caption_and_likes_and_ignores_scripts():
    rows = R.parse_tiktok(EXPLORE)
    assert [r["url"] for r in rows] == ["https://www.tiktok.com/@alpha_one/video/7700000000000000001", "https://www.tiktok.com/@beta_two/video/7700000000000000002", "https://www.tiktok.com/@gamma_3/video/7700000000000000003"]
    assert rows[0]["text"] == "Overalls haul for winter #fyp" and rows[0]["likes"] == 681600 and rows[1]["likes"] == 1200000 and rows[2]["likes"] == 3981
    assert rows[0]["details"] == "@alpha_one" and rows[0]["source"] == "tiktok"
    assert not any("/@no/" in r["url"] for r in rows)


def test_the_for_you_feed_gives_the_visible_video_with_all_its_counters():
    (row,) = R.parse_tiktok(FOR_YOU)
    assert row["url"] == "https://www.tiktok.com/@shop_vava/video/7700000000000000009" and row["likes"] == 24300 and row["comments"] == 338 and row["shares"] == 1182
    assert row["text"].startswith("This overall changed") and row["details"] == "@shop_vava"


def test_instagram_feed_posts_are_read_with_counts_and_time_and_ads_are_skipped():
    rows = R.parse_instagram(IG_FEED)
    assert [r["url"] for r in rows] == ["https://www.instagram.com/p/Dg111/", "https://www.instagram.com/reel/Dg222/"]
    a, b = rows
    assert (a["likes"], a["comments"], a["shares"]) == (3981, 68, 111) and a["posted_at"] == "2026-12-07T03:51:13.000Z" and a["details"] == "@aaa.user" and a["text"] == "winter overall outfit idea"
    assert (b["likes"], b["comments"]) == (439000, 1321) and b["text"] == "second post about overalls"
    assert not any("AdPost12" in r["url"] or "AdPost34" in r["url"] or "sponsor_co" in r["details"] for r in rows)


def test_an_instagram_tag_grid_gives_cover_alt_text_and_skips_duplicates_and_cells_without_a_picture():
    rows = R.parse_instagram(IG_TAG)
    assert [(r["url"], r["text"]) for r in rows] == [("https://www.instagram.com/p/Dg333/", "Overalls styled three ways"), ("https://www.instagram.com/reel/Dg444/", "Denim overall try on")]


def test_a_page_with_no_posts_or_broken_html_gives_no_rows_and_never_raises():
    assert R.parse_tiktok("") == [] and R.parse_instagram("<html><body><div>login</div>") == [] and R.parse_tiktok("<a href='x'><b></a></b><<<") == []


def test_the_address_read_for_a_topic():
    assert R.page_url("tiktok", "sweatpant overalls") == "https://www.tiktok.com/search?q=sweatpant%20overalls"
    assert R.page_url("instagram", "Sweatpant Overalls!") == "https://www.instagram.com/explore/tags/sweatpantoveralls/" and R.page_url("tiktok", "  ") == ""


class _Ledger:
    def __init__(self, ok=True):
        self.ok = ok

    def proved(self, platform, now, via="browser"):
        return self.ok


def _reader(monkeypatch, pages, ledger=None, settings=None, secret=True, contact="me@x.example", platforms=("tiktok", "instagram")):
    from contentintel import sessions as S
    if secret:
        monkeypatch.setattr(S, "load", lambda platform, environ=None, now="": object())
    else:
        def boom(platform, environ=None, now=""):
            raise K.Failure(K.NEED_SETUP, "no stored session")
        monkeypatch.setattr(S, "load", boom)
    seen = []

    def worker(platform, url, settings_, contact_, python, environ, runner, *, with_session, reading=False, **kw):
        seen.append((platform, url, with_session, reading))
        got = pages[platform]
        if isinstance(got, Exception):
            raise got
        return got
    return R.CookieReader(settings if settings is not None else {}, {}, None, "2026-12-20T10:00:00Z", ledger if ledger is not None else _Ledger(), contact=contact, python="py", worker_page=worker, platforms=platforms), seen


def test_the_reader_reads_both_platforms_through_the_session_and_keeps_only_on_topic_posts(monkeypatch):
    rd, seen = _reader(monkeypatch, {"tiktok": {"ok": True, "html": EXPLORE, "title": "TikTok"}, "instagram": {"ok": True, "html": IG_FEED, "title": "Instagram"}})
    items, notes = rd.run("overalls")
    assert [(p, w, r) for p, _u, w, r in seen] == [("tiktok", True, True), ("instagram", True, True)]               # always WITH the session, as a reading
    assert {i["source"] for i in items} == {"tiktok", "instagram"} and len(items) == 4                                # 2 on-topic TikTok (overalls haul, denim overall wash), 2 Instagram
    assert all(i["entity"] == "" for i in items)
    assert any("voice cookie reader tiktok: read https://www.tiktok.com/search?q=overalls through the stored session" in n and "3 post(s) found, 2 on topic 'overalls', 2 added" in n for n in notes)
    tk = next(i for i in items if "Overalls haul" in i["title"])
    assert tk["engagement"] == {"likes": 681600} and tk["weight"] == 681600 and tk["mode"] == "session" and tk["url"] == "https://www.tiktok.com/@alpha_one/video/7700000000000000001"
    ig = next(i for i in items if i["source"] == "instagram" and "winter overall" in i["title"])
    assert ig["engagement"] == {"likes": 3981, "comments": 68, "shares": 111} and ig["published"].startswith("2026-12-07")


def test_every_gate_is_a_printed_reason_and_nothing_is_read(monkeypatch):
    pages = {"tiktok": {"ok": True, "html": EXPLORE}, "instagram": {"ok": True, "html": IG_FEED}}
    rd, seen = _reader(monkeypatch, pages, ledger=_Ledger(False))
    _i, notes = rd.run("overalls")
    assert not seen and all("skipped: no live proof yet for" in n for n in notes) and len(notes) == 2
    _i, again = rd.run("overalls")
    assert again == []                                                                                              # a reason is said once per run, not once per topic
    rd, seen = _reader(monkeypatch, pages, secret=False)
    assert not seen and "no stored tiktok session in this run (TIKTOK_SESSION_B64 is not set or cannot be read)" in rd.run("overalls")[1][0]
    rd, seen = _reader(monkeypatch, pages, contact="")
    assert "no contact address (OBSERVATORY_CONTACT)" in rd.run("overalls")[1][0] and not seen
    off = {"services": {"stored_sessions": {"channels": {"tiktok": False}}}}
    rd, seen = _reader(monkeypatch, pages, settings=off)
    _i, notes = rd.run("overalls")
    assert [s[0] for s in seen] == ["instagram"] and "the tiktok session is switched off (services.stored_sessions.channels.tiktok)" in notes[0]


def test_a_login_wall_or_a_failure_stops_that_platform_for_the_rest_of_the_run(monkeypatch):
    wall = {"ok": True, "html": "<html><title>Log in</title><body><form><input type='password'>Log in to TikTok</form></body></html>", "title": "Log in | TikTok", "status": 200}
    rd, seen = _reader(monkeypatch, {"tiktok": wall, "instagram": K.Failure(K.RATE_LIMITED, "slow down")})
    _i, notes = rd.run("overalls")
    assert any("tiktok" in n and "NOT READ (the page was a login wall, a challenge or an error" in n for n in notes) and any("instagram" in n and "NOT READ (RATE_LIMITED" in n for n in notes)
    n_before = len(seen)
    _i, notes2 = rd.run("denim")
    assert len(seen) == n_before and all("stopped for this run" in n for n in notes2)


def test_the_page_limit_per_platform_is_kept_and_said(monkeypatch):
    rd, seen = _reader(monkeypatch, {"tiktok": {"ok": True, "html": EXPLORE}}, platforms=("tiktok",))
    said = []
    for t in ("a b", "c d", "e f", "g h", "i j"):
        said += rd.run(t)[1]
    assert len(seen) == R.MAX_PAGES_PER_PLATFORM == 3
    assert sum("the page limit for this run (3 per platform) is reached" in n for n in said) == 1                   # said once, not once per refused topic


def test_a_page_that_comes_back_but_has_no_readable_post_is_partly_and_says_the_layout_may_have_changed(monkeypatch):
    rd, _s = _reader(monkeypatch, {"tiktok": {"ok": True, "html": "<html><body><div>something new</div></body></html>"}}, platforms=("tiktok",))
    items, notes = rd.run("overalls")
    assert items == [] and "0 post(s) found" in notes[0] and "!! PARTLY: the page came back but no post could be read from it" in notes[0]


def test_the_voice_run_calls_the_reader_for_every_ask_and_saves_its_items(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(RT, "_settings", lambda a: SETTINGS)
    ext = tmp_path / "ext"
    shutil.copytree(checkout(tmp_path / "x"), ext / "last30days")
    monkeypatch.setenv("CONTENTINTEL_EXTERNAL_DIR", str(ext))
    asked = []

    class FakeReader:
        def __init__(self, *a, **k):
            pass

        def apify_trigger(self, platform, entity=None):
            return ""

        def begin_brand(self, brands_left):
            pass

        def summary_lines(self):
            return []

        def run(self, topic, entity=""):
            asked.append((topic, entity))
            it = VOICE._row_item({"url": "https://www.tiktok.com/@zz/video/1", "title": "Overalls haul for winter", "text": "Overalls haul for winter and more words", "likes": 5}, "tiktok", topic, mode="session")
            it["entity"] = entity
            return [it], ["voice cookie reader tiktok: read https://www.tiktok.com/search?q=x through the stored session: 1 post(s) found"]
    monkeypatch.setattr("contentintel.session_reader.CookieReader", FakeReader)
    store = Store(tmp_path / "data")
    get = Get({"algolia": (200, HN), "reddit.com": (200, RD)})
    RT.run_voice(_args(tmp_path, "--topic", "sweatpant overalls", "--no-apify"), store, "2026-12-20T00:00:00Z", get=get, runner=Runner("", 1, "boom"), environ={}, clock=lambda: 1_790_000_000)
    out = capsys.readouterr().out
    assert asked == [("sweatpant overalls", "")] and "voice cookie reader tiktok: read https://www.tiktok.com/search?q=x" in out
    saved = store.read_extra("swoveralls", "voice") or {}
    assert any(i.get("source") == "tiktok" and "Overalls haul" in i.get("title", "") for i in saved.get("items", []))
    asked.clear()
    RT.run_voice(_args(tmp_path, "--topic", "sweatpant overalls", "--no-apify", "--no-cookie-reader"), store, "2026-12-20T00:00:00Z", get=get, runner=Runner("", 1, "boom"), environ={}, clock=lambda: 1_790_000_000)
    assert asked == []


def test_the_cookie_reader_is_on_by_default_has_a_switch_and_the_workflow_hands_it_what_it_needs():
    import argparse
    from contentintel import cli
    ns = cli.build_parser().parse_args(["voice", "--brand", "x"])
    assert ns.cookie_reader is True and cli.build_parser().parse_args(["voice", "--brand", "x", "--no-cookie-reader"]).cookie_reader is False
    assert isinstance(ns, argparse.Namespace)
    wf = (ROOT / ".github/workflows/research-tools.yml").read_text()
    assert "cookie_reader:" in wf and "OBSERVATORY_CONTACT: ${{ secrets.OBSERVATORY_CONTACT }}" in wf and "--no-cookie-reader" in wf and 'export SCRAPLING_PYTHON="$RUNNER_TEMP/scrapling-env/bin/python"' in wf


def test_the_parser_reads_the_real_captures_when_they_are_present_but_the_repo_stores_none_of_them():
    """Local check only: the owner's captures hold real accounts and are never copied into the repository."""
    cap = Path("/tmp/ttig/TIKTOK & INSTAGRAM")
    if not cap.is_dir():
        pytest.skip("the owner's capture folder is not on this machine")
    assert len(R.parse_tiktok((cap / "Explore - Find your favorite videos on TikTok.html").read_text(encoding="utf-8", errors="replace"))) == 19
    assert len(R.parse_instagram((cap / "Instagram.html").read_text(encoding="utf-8", errors="replace"))) == 3
    assert not any(p.suffix == ".html" and "TikTok" in p.name for p in (ROOT / "tests").rglob("*"))
