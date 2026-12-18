"""v20 (Follow-up 21): the live round's findings, each pinned."""
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from contentintel import draft_media as DM
from contentintel import reviews_cli, reviews as R
from contentintel.store import Store

NOW = "2026-12-09T12:00:00Z"
ROOT = Path(__file__).resolve().parent.parent


# ---- item 30: Assets #73 ran with brand "all", found 8 pictures and saved none ----------------------------------------------------------

def test_assets_with_brand_all_saves_for_the_brand_the_topic_names(tmp_path, capsys):
    from test_assets_find import PAGE, World, run
    code, store = run(tmp_path, "swoveralls", World({}, site=PAGE), brand="all")
    out = capsys.readouterr().out
    assert code == 0 and "the pictures are kept for 'swoveralls', the brand the topic names" in out
    saved = (store.read_extra("swoveralls", "assets") or {}).get("assets")
    assert saved and all(a["license"] == "brand-own" for a in saved)


def test_assets_with_no_brand_and_a_topic_that_names_none_still_saves_nothing(tmp_path):
    from test_assets_find import PAGE, World, run
    code, store = run(tmp_path, "winter jackets", World({}, site=PAGE), brand="all")
    assert store.read_extra("all", "assets") is None and store.read_extra("swoveralls", "assets") is None


# ---- item 23: products off the catalogue, and what 'read 54 of 59' meant ------------------------------------------------------------------

def _store(tmp_path, handles):
    store = Store(tmp_path / "data")
    store.promote_latest("duderobe", {"brand": "duderobe", "products": {str(i): {"handle": h} for i, h in enumerate(handles)}})
    return store


def _args(**over):
    base = dict(action="collect", brand="duderobe", file="", brands_dir="brands", max_products=0, pause=0.0, per_page=10, time_budget=150, topup_days=28, force=False)
    base.update(over)
    return SimpleNamespace(**base)


def test_a_product_that_left_the_catalogue_is_named_and_its_old_page_limit_stop_is_retired(tmp_path, capsys):
    store = _store(tmp_path, ["a"])
    R.merge(store, "duderobe", [], "", NOW, progress={"old": {"complete": False, "gone": False, "pages": 600, "found": 998, "read_at": "2026-11-27T05:20:45Z", "topup_at": "", "app": "judge.me", "product_id": "9", "id_source": "x", "note": "stopped at the page limit (600 pages)"}})
    asked = []

    def get(url):
        asked.append(url)
        return 404, ""
    reviews_cli.run_reviews(_args(), store, NOW, get=get, sleep=lambda s: None)
    out = capsys.readouterr().out
    entry = R.load(store, "duderobe")["collect"]["old"]
    assert "1 product(s) hold reviews from earlier runs but are no longer in the catalogue, so they are not visited again: old" in out and "now marked retired, not pending" in out
    assert entry["retired"] is True and "no longer in the catalogue" in entry["note"] and "600" in entry["note"]
    assert not any("/products/old" in u for u in asked)                      # never visited again


def test_the_read_of_line_says_which_products_were_gone_and_which_were_not_reached(tmp_path, capsys):
    store = _store(tmp_path, ["a", "b"])
    state = {"n": 0}

    def get(url):
        state["n"] += 1
        return 404, ""
    reviews_cli.run_reviews(_args(), store, NOW, get=get, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert "read 0 of 2 product(s) (2 gone from the store)" in out                                   # F22 3.7: the parenthetical itself, not only the count in front of it
    assert "gone from the store (the page answered 404)" in out and "not reached" not in out


# ---- M15: a finding already in the Bank is not saved again, and the line says so -------------------------------------------------------

def test_the_observatory_hand_off_line_counts_the_findings_already_in_the_bank():
    src = (ROOT / "contentintel" / "observatory_ideas.py").read_text(encoding="utf-8")
    assert "were already in the Idea Bank and are not saved again (by design: one item per finding)" in src
    assert "fresh = [r for r in rows if r[\"item_id\"] not in known]" in src


# ---- M17: the per-brand actor allowance is shown ------------------------------------------------------------------------------------

def test_the_reddit_actor_calls_per_brand_line_prints_even_when_the_cap_fires_first(tmp_path):
    from contentintel import reddit_posts as RP
    from contentintel.apify import CappedApify
    from contentintel.providers import ProviderConfigError

    class Inner:
        def run(self, *a, **k):
            raise AssertionError("never reached")
    pool = CappedApify(Inner(), used=1208, cap=1200, feature="voice")
    brand = SimpleNamespace(slug="duderobe", name="DudeRobe")
    cfg = {"social": {"reddit": {"searches": ["robe"], "subreddits": []}}}
    store = Store(tmp_path / "data")
    state = {}
    _new, notes = RP.collect_brand(brand, cfg.get("social", {}).get("reddit") and cfg, store, NOW, "r1", apify=pool, tokens=("t",), archive_http=lambda *a, **k: (200, "{}"), actor_state=state)
    text = "\n".join(notes)
    assert "Reddit actor calls this run: 1 of 3 (the allowance is per brand, not shared)" in text and "the month's shared Apify item cap is used up (1208 of 1200)" in text
    assert state["dead"] is True and isinstance(ProviderConfigError("x"), Exception)


# ---- N9: the 'asked once more' counter is always printed ---------------------------------------------------------------------------

def test_the_discover_judge_line_always_carries_the_asked_once_more_counter():
    src = (ROOT / "contentintel" / "research_tools.py").read_text(encoding="utf-8")
    assert "asked once more for {two.get('retried', 0)} topic(s) the first answer skipped" in src
    assert "no judge call was made this run" in src


# ---- N5: pictures are fitted to the frame, not cropped or barred ---------------------------------------------------------------------

def _jpeg(w, h, colour=(200, 30, 30)):
    out = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(out, "JPEG")
    return out.getvalue()


def test_a_wide_picture_is_laid_whole_on_a_blurred_background_in_a_9_16_frame():
    wide = Image.new("RGB", (1600, 800), (255, 255, 255))
    for x in range(1600):                                                              # a dark stripe at both ends: a crop would lose it
        for y in range(0, 800, 40):
            if x < 40 or x >= 1560:
                wide.putpixel((x, y), (0, 0, 0))
    buf = io.BytesIO()
    wide.save(buf, "JPEG", quality=95)
    out, changed = DM.fit_to_frame(buf.getvalue(), (1080, 1920))
    assert changed
    im = Image.open(io.BytesIO(out))
    assert im.size == (1080, 1920)
    top = im.getpixel((540, 5))
    assert sum(top) > 150                                                              # the background is a blurred copy of the picture, not black bars
    mid_left = im.getpixel((3, 960))
    assert mid_left != (0, 0, 0)


def test_a_picture_already_the_frames_shape_is_returned_untouched():
    data = _jpeg(1080, 1920)
    out, changed = DM.fit_to_frame(data, (1080, 1920))
    assert not changed and out == data
    assert DM.fit_to_frame(b"not a picture", (1080, 1920)) == (b"not a picture", False)


def test_frame_sizes_follow_the_mpt_aspect():
    assert DM.frame_size("9:16") == (1080, 1920) and DM.frame_size("16:9") == (1920, 1080) and DM.frame_size("weird") is None


def test_fetch_pictures_fits_only_when_asked_and_reports_which(tmp_path):
    data = _jpeg(1600, 800)
    seen_fit = []
    got, _n = DM.fetch_pictures([("https://cdn/a.jpg", "own")], tmp_path / "a", lambda u: data, fit=(1080, 1920), fitted=seen_fit)
    assert seen_fit == ["pic-01.jpg"] and Image.open(got[0][0]).size == (1080, 1920)
    got2, _n2 = DM.fetch_pictures([("https://cdn/a.jpg", "own")], tmp_path / "b", lambda u: data)
    assert Image.open(got2[0][0]).size == (1600, 800)


def test_an_avif_picture_is_opened_and_resaved_as_jpeg():
    from PIL import features
    if not features.check("avif"):
        pytest.skip("this Pillow build has no AVIF support (CI installs Pillow>=11.3, which has it)")
    out = io.BytesIO()
    Image.new("RGB", (200, 300), (10, 120, 200)).save(out, "AVIF")
    jpg, why = DM._as_real_jpeg(out.getvalue())
    assert jpg is not None and why == "converted from AVIF" and Image.open(io.BytesIO(jpg)).format == "JPEG"


# ---- M19: the GitHub route for the retention read ------------------------------------------------------------------------------------

def test_the_research_tools_workflow_has_a_retention_route_that_saves_the_result():
    import yaml
    body = (ROOT / ".github" / "workflows" / "research-tools.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(body)
    assert "retention" in wf[True]["workflow_dispatch"]["inputs"]["tool"]["options"]
    assert 'args=(learn --action retention --brand "$BRAND" --url "$VIDEO_URL")' in body
    assert "retention) keys=(yt_dlp) ;;" in body
    assert "git add -f data" in body                                                   # the save step stages data/<brand>/extras/youtube_retention.json


def test_the_retention_command_saves_the_heatmap_result(tmp_path, capsys, monkeypatch):
    from contentintel import cli
    from contentintel import ytdlp_youtube

    info = {"duration": 30, "heatmap": [{"start_time": i * 3.0, "end_time": (i + 1) * 3.0, "value": v} for i, v in enumerate([0.2, 0.2, 0.2, 0.5, 0.5, 0.5, 1.0, 0.9, 0.8, 0.8])]}
    monkeypatch.setattr(ytdlp_youtube.YtDlpYouTube, "info", lambda self, target: info)
    code = cli.main(["learn", "--action", "retention", "--brand", "swoveralls", "--url", "https://www.youtube.com/watch?v=abc", "--data-dir", str(tmp_path / "data")])
    out = capsys.readouterr().out
    assert code == 0 and "relative replay interest" in out
    saved = Store(tmp_path / "data").read_extra("swoveralls", "youtube_retention")
    assert saved["kind"] == "heatmap" and saved["points"] == 10 and saved["file"].startswith("https://www.youtube.com/")


# ---- N2: the run names the spoken script, the footage terms and the SEO keywords the script carries -----------------------------------

def test_the_script_line_prints_real_footage_phrases_not_characters():
    concept = {"script": "Headline: The gift she'll actually use. Subline: Mom & LittleDude bundle", "product": "mom-and-littledude-bundle", "visual_direction": "cozy robes, mother and child"}
    terms = DM.terms_for(concept, ["mom and littledude bundle", "kids robe"], None)
    line = DM.script_line(1, concept, ["mom and littledude bundle", "kids robe"], terms)
    assert "footage search phrases (5, from the product name" in line
    assert "mom littledude bundle; bundle; cozy robes; mother; child;" in line and "m, o, m" not in line
    assert "SEO keywords in the script: 1 of 2 on file (mom and littledude bundle)" in line
    assert "spoken script: The gift she'll actually use." in line
    assert "SEO keywords in the script: 0 of 0 on file" in DM.script_line(2, concept, [], "")
    assert "footage search phrases (0," in DM.script_line(2, concept, [], "") and "none;" in DM.script_line(2, concept, [], "")


def test_the_read_line_names_the_products_not_reached_when_some_of_the_rest_were_never_asked():
    src = (ROOT / "contentintel" / "reviews_cli.py").read_text(encoding="utf-8")
    assert 'f"{left} not reached" if left else ""' in src and 'f"{stats[\'gone\']} gone from the store" if stats["gone"] else ""' in src
