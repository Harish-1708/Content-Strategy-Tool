"""v21 (Follow-up 22): the live test of v20, each defect pinned."""
import io
import json
import os
from pathlib import Path

import yaml
from PIL import Image

from contentintel import draft_media as DM
from contentintel import learning
from contentintel import reviews as R
from contentintel import seo_port as SEO
from contentintel.store import Store
from contentintel.ytdlp_youtube import YtDlpYouTube

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-09T12:00:00Z"
DUDE_HEADER = "CUSTOMER REVIEWS 4.70 out of 5 Based on 2479 reviews 2066 219 106 39 49 Customer photos & videos 97.5 86.9 Sort by Most Recent Highest Rating Lowest Rating"
SWOV_HEADER = "Reviews 4.74 19 reviews 5 4 3 2 stars, 0 reviews 2 1 star, 0 reviews 1 Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Runs large Write a review Latest Oldest Highest rated Lowest"
LABELS = "Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Runs large"


# ---- 2.2 the widget header is not a review -----------------------------------------------------------------------------------------

def test_a_widget_header_is_recognised_and_a_real_review_is_not():
    assert R.is_widget_header(DUDE_HEADER) and R.is_widget_header(SWOV_HEADER)
    assert R.is_widget_header("Customer Reviews 5 1 review 5 4 3 2 1 Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Runs large WRITE A REVIEW Sort & Filter")
    for real in ("Love this robe, so soft and it runs true to size. Most recent purchase from this shop!", "I read the reviews 4 times before ordering and they were right: 5 stars", "Comfiest overalls ever!"):
        assert not R.is_widget_header(real)


def test_the_scale_labels_around_a_review_are_taken_off_and_its_own_words_kept():
    assert R.strip_labels(f"Fits great, and is super comfortable {LABELS}") == "Fits great, and is super comfortable"
    assert R.strip_labels(f"{LABELS} So cool") == "So cool"
    assert R.strip_labels("Fast and easy to get a gift. Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Too large") == "Fast and easy to get a gift."


def test_no_reader_can_save_a_header_as_a_review_and_a_labelled_review_keeps_only_its_words():
    assert R.make_review(DUDE_HEADER, rating=5) is None and R.make_review(SWOV_HEADER, rating=5) is None and R.make_review(LABELS, rating=5) is None
    r = R.make_review(f"I ordered more! {LABELS}", rating=5, reviewer="Sam", date="2026-12-01")
    assert r["body"] == "I ordered more!" and r["id"] == R.review_id("Sam", "2026-12-01", "I ordered more!")


def _store_with(tmp_path, reviews):
    store = Store(tmp_path)
    R.save(store, "swoveralls", reviews, NOW)
    return store


def test_the_blobs_already_held_leave_the_quote_pool_and_the_save_says_how_many(tmp_path):
    good = {"id": "RV-good0001", "body": "Soft, warm and the pockets are deep enough for my phone.", "title": "", "rating": 5, "reviewer": "Al", "date": "2026-11-01", "handle": "x", "source": "s", "url": ""}
    old = dict(good, id="RV-old00001", body=f"Fits great, and is super comfortable {LABELS}", reviewer="Bo")
    blob1 = dict(good, id="RV-blob0001", body=DUDE_HEADER, reviewer="")
    blob2 = dict(good, id="RV-blob0002", body=SWOV_HEADER, reviewer="")
    store = _store_with(tmp_path, [good, old, blob1, blob2])
    data = R.load(store, "swoveralls")
    assert [r["id"] for r in data["reviews"]].count("RV-blob0001") == 0 and len(data["reviews"]) == 2
    assert data["widget_header_dropped"] == 2 and data["widget_labels_stripped"] == 1
    picked = R.pick_for_prompt(data["reviews"], ["x"])
    assert all(not R.is_widget_header(r["body"]) for r in picked) and any(r["body"] == "Fits great, and is super comfortable" for r in R.clean_detail(data["reviews"])[0])
    added, total = R.merge(store, "swoveralls", [], "s", NOW)
    assert added == 0 and total == 2
    on_disk = store.read_extra("swoveralls", "reviews")
    assert on_disk["count"] == 2 and on_disk["widget_header_dropped"] == 2 and all("Customer Reviews" not in r["body"] and "CUSTOMER REVIEWS" not in r["body"] for r in on_disk["reviews"])


def test_a_quote_of_a_relabelled_review_is_still_checked_through_its_old_id():
    r = R.make_review("Soft, warm and the pockets are deep enough.", rating=5, reviewer="Bo", date="2026-11-01")
    cleaned, c = R.clean_detail([dict(r, id="RV-old00001", body="Soft, warm and the pockets are deep enough. " + LABELS)])
    assert c["headers"] + c["duplicates"] == 0 and c["labels"] + c["whitespace"] == 1 and cleaned[0]["was"] == "RV-old00001" and cleaned[0]["id"] == r["id"]
    brief = {"concepts": [{"name": "c", "quote": {"text": "Soft, warm and the pockets are deep enough.", "review_id": "RV-old00001"}}]}
    assert R.check_quotes(brief, cleaned) == []


def test_two_stored_copies_of_one_review_become_one():
    a = R.make_review("Great overalls, very warm.", rating=5, reviewer="Cy", date="2026-11-02")
    kept, c = R.clean_detail([a, dict(a)])
    assert len(kept) == 1 and c["duplicates"] == 1


# ---- 4.1 the YouTube cookie ---------------------------------------------------------------------------------------------------------

NETSCAPE = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1893456000\tSID\tsecret-sid-value\n.youtube.com\tTRUE\t/\tTRUE\t1893456000\t__Secure-3PSID\tsecret-3psid\n"


def test_the_youtube_cookie_secret_is_read_from_a_cookies_txt_or_a_json_export_and_never_printed(tmp_path):
    jar, how = learning.youtube_cookie_file(NETSCAPE, str(tmp_path / "c.txt"))
    assert jar and Path(jar).read_text(encoding="utf-8").count("\t") >= 12 and "using the YOUTUBE_COOKIES session (2 cookie(s) for youtube.com" in how
    assert "secret-sid-value" not in how and "secret-3psid" not in how and (os.stat(jar).st_mode & 0o077) == 0
    export = json.dumps([{"name": "SAPISID", "value": "tok-1", "domain": ".youtube.com", "path": "/", "secure": True, "expirationDate": 1893456000}])
    jar2, how2 = learning.youtube_cookie_file(export, str(tmp_path / "d.txt"))
    assert jar2 and "tok-1" not in how2 and "WARNING" not in how2 and "\tSAPISID\ttok-1" in Path(jar2).read_text(encoding="utf-8")
    _, how3 = learning.youtube_cookie_file(json.dumps([{"name": "PREF", "value": "x", "domain": ".youtube.com"}]), str(tmp_path / "e.txt"))
    assert "WARNING: none of them is a Google sign-in cookie" in how3


def test_a_missing_or_unusable_youtube_cookie_is_said_plainly_and_gives_no_file(tmp_path):
    assert learning.youtube_cookie_file("", str(tmp_path / "a")) == (None, "YOUTUBE_COOKIES is not set, so yt-dlp reads as a signed-out visitor (a hosted runner is often bot-checked)")
    assert learning.youtube_cookie_file("not json at all", str(tmp_path / "b"))[0] is None
    assert learning.youtube_cookie_file("# Netscape HTTP Cookie File\n", str(tmp_path / "c"))[0] is None


def test_yt_dlp_is_given_the_cookie_file_only_when_there_is_one():
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "{}", ""

    def run(cmd, **kw):
        seen.append(cmd)
        return Done()
    YtDlpYouTube(run=run, installed=True, cookies="/tmp/j.txt").info("https://www.youtube.com/watch?v=abc")
    YtDlpYouTube(run=run, installed=True).info("https://www.youtube.com/watch?v=abc")
    assert seen[0][seen[0].index("--cookies") + 1] == "/tmp/j.txt" and "--cookies" not in seen[1]


def test_the_retention_tool_step_gets_the_secret_and_the_run_says_it_writes_no_chart_files():
    wf = (ROOT / ".github" / "workflows" / "research-tools.yml").read_text(encoding="utf-8")
    assert "YOUTUBE_COOKIES: ${{ secrets.YOUTUBE_COOKIES }}" in wf
    src = (ROOT / "contentintel" / "learning.py").read_text(encoding="utf-8")
    assert "this tool writes no chart image files (no retention_out folder)" in src and "os.remove(jar)" in src


# ---- 2.4 the SEO port ---------------------------------------------------------------------------------------------------------------

class Lane:
    def __init__(self, text=None, boom=None):
        self.text, self.boom, self.calls, self.last_route = text, boom, [], "pollinations/openai-fast"

    def json_task(self, system, user, max_tokens=None):
        self.calls.append((system, user))
        if self.boom:
            raise self.boom
        return {"text": self.text}


GOOD = "keywords: Soft Overalls, fleece swoveralls, loungewear for adults, deep pockets, warm winter overalls\ntitle: Soft fleece swoveralls with deep pockets\nwhy: the products and the customers' words"


def test_the_seo_answer_is_parsed_into_whole_word_terms_a_title_and_a_reason():
    got = SEO.parse(GOOD)
    assert got["terms"] == ["soft overalls", "fleece swoveralls", "loungewear for adults", "deep pockets", "warm winter overalls"]
    assert got["title"] == "Soft fleece swoveralls with deep pockets" and got["why"].startswith("the products")
    assert SEO.parse("keywords: " + ", ".join(f"term{i}" for i in range(30)))["terms"].__len__() == SEO.MAX_TERMS
    assert SEO.parse("keywords: one two three four five six, a, ok, 12")["terms"] == []


def test_the_material_the_lane_sees_is_only_the_brands_own():
    text, counts = SEO.gather("Swoveralls", ["grid-fleece-swoveralls", "kids-swoveralls"], [{"body": "Soft and warm, deep pockets, soft"}, {"body": "So soft, warm"}], [{"title": "POV winter layering"}])
    assert "Products: grid fleece swoveralls; kids swoveralls" in text and "soft" in text.split("Words customers use most:")[1].split("\n")[0] and "POV winter layering" in text
    assert counts == {"products": 2, "review_words": counts["review_words"], "ideas": 1} and counts["review_words"] >= 3


def test_the_terms_refresh_only_when_missing_or_older_than_the_cadence_and_a_failure_keeps_the_old_ones(tmp_path):
    store = Store(tmp_path)
    lane = Lane(GOOD)
    info, note = SEO.ensure(store, "swoveralls", lane, material="m", now="2026-12-09T00:00:00Z")
    assert len(info["terms"]) == 5 and note.startswith("SEO terms: refreshed (5 term(s), title written) by pollinations/openai-fast") and len(lane.calls) == 1
    again, note = SEO.ensure(store, "swoveralls", lane, material="m", now="2026-12-20T00:00:00Z")
    assert len(lane.calls) == 1 and "fresh (11 day(s) old, cadence 14)" in note
    broken = Lane(boom=RuntimeError("every route failed"))
    kept, note = SEO.ensure(store, "swoveralls", broken, material="m", now="2026-12-24T00:00:00Z")
    assert kept["terms"] == info["terms"] and "could not answer (RuntimeError: every route failed); the older terms stay in use" in note
    thin, note = SEO.ensure(store, "swoveralls", Lane("keywords: only one"), material="m", now="2026-12-24T00:00:00Z")
    assert thin["terms"] == info["terms"] and "fewer than 3 usable terms" in note
    fresh, note = SEO.ensure(store, "swoveralls", Lane("keywords: a b c, d e f, g h i\ntitle: New"), material="m", now="2026-12-24T00:00:00Z")
    assert fresh["terms"] == ["a b c", "d e f", "g h i"] and fresh["title"] == "New"
    none, note = SEO.ensure(Store(tmp_path / "other"), "x", None, material="m", now=NOW)
    assert none == {} and "no AI client is available" in note and "none are saved yet" in note


def test_a_persons_edit_wins_and_the_refresh_never_touches_it(tmp_path):
    store = Store(tmp_path)
    store.write_extra("swoveralls", "seo_terms_edit", {"terms": ["Dad Overalls", "  "], "title": "Dad overalls", "edited_at": "2026-12-01T00:00:00Z"})
    lane = Lane(GOOD)
    info, note = SEO.ensure(store, "swoveralls", lane, material="m", now="2027-02-01T00:00:00Z")
    assert info["terms"] == ["dad overalls"] and info["edited_by_human"] and lane.calls == [] and "edited terms are in use (1)" in note
    assert store.read_extra("swoveralls", "seo_terms_edit")["terms"] == ["Dad Overalls", "  "]


def test_the_mpt_footage_terms_use_the_port_first_and_the_stale_note_says_what_refreshes_them(tmp_path):
    store = Store(tmp_path)
    store.write_extra("swoveralls", "stage_seo_lens", {"runs": [{"at": "2026-11-24T00:00:00Z", "proposals": {"keyword_research": {"text": "keywords: old term one, old term two", "at": "2026-11-24T00:00:00Z"}}}]})
    terms, stamp = DM.seo_terms(store, "swoveralls", NOW)
    assert terms == ["old term one", "old term two"] and stamp["age_days"] == 15
    note = DM.freshness_note(stamp, 14)
    assert "STALE" in note and "they refresh by themselves the next time a brief is written for this brand (the SEO port)" in note and "seo_terms_edit.json" in note
    SEO.ensure(store, "swoveralls", Lane(GOOD), material="m", now=NOW)
    terms, stamp = DM.seo_terms(store, "swoveralls", NOW)
    assert terms[0] == "soft overalls" and stamp["source"] == "seo port (auto-approved)" and stamp["age_days"] == 0


def test_the_prompt_block_and_the_brief_stamp_carry_the_terms_and_title():
    info = {"terms": ["a b", "c d"], "title": "T", "source": "seo port (auto-approved)", "made_at": NOW}
    assert "a b, c d" in SEO.prompt_block(info) and "SEO title to use or adapt for the post or page: T" in SEO.prompt_block(info) and SEO.prompt_block({}) == ""
    assert SEO.stamp_brief({}, info)["seo"] == {"terms": ["a b", "c d"], "title": "T", "source": "seo port (auto-approved)", "made_at": NOW, "edited_by_human": False}
    assert "seo" not in SEO.stamp_brief({}, {})


def test_the_seo_lane_is_ranked_with_the_pool_first_and_claude_last_and_is_routed():
    from contentintel import services
    lanes = yaml.safe_load((ROOT / "ai_lanes.yaml").read_text(encoding="utf-8"))["lanes"]
    lane = lanes["seo_terms_json"]
    assert lane["claude_fallback"] is True and lane["chain"][0] == {"provider": "pollinations", "model": "pollinations/openai-fast"} and all(r["provider"] != "claude" for r in lane["chain"])
    assert services.JOB_LANES["seo_terms"] == "seo_terms_json" and "seo_terms_json" in __import__("contentintel.ai.ranking", fromlist=["x"]).JOBS


# ---- 2.1 / 5 the filler picker -----------------------------------------------------------------------------------------------------

def _jpeg(fill, noise=False, size=(64, 64), low=False):
    import random
    im = Image.new("RGB", (240, 240) if low else size, fill)
    if low:                                                                          # nearly flat but a real-sized file (fetch_pictures drops anything under 2000 bytes as "too small")
        rnd = random.Random(7)
        px = im.load()
        for x in range(240):
            for y in range(240):
                px[x, y] = tuple(max(0, min(255, c + rnd.randint(-2, 2))) for c in fill)
    if noise:
        px = im.load()
        for x in range(size[0]):
            for y in range(size[1]):
                px[x, y] = ((x * 37 + y * 11) % 200 + 20, (x * 13 + y * 29) % 180 + 30, (x * 7 + y * 53) % 160 + 40)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def test_the_filler_prompt_takes_the_people_words_out_and_asks_for_a_still_life():
    p = DM.filler_prompt("a mom cuddling her baby in a cozy robe, soft light, holding a toy")
    for word in ("mom", "baby", "cuddling", "holding", "toy"):
        assert word not in p.split("empty cosy room")[0].lower()
    assert "cozy robe" in p and "soft light" in p and p.endswith("no people, no faces, no hands, no dolls, no toys, no text, no logo")
    assert DM.filler_prompt("").startswith("empty cosy room")


def test_the_filler_check_rejects_a_flat_picture_and_one_filled_with_skin_colour_and_keeps_a_textured_one():
    assert DM.filler_ok(_jpeg((120, 120, 120)))[0] is False and "nearly flat" in DM.filler_ok(_jpeg((120, 120, 120)))[1]
    ok, why = DM.filler_ok(_jpeg((224, 172, 140), noise=False))
    assert ok is False and "nearly flat" in why
    skin = Image.new("RGB", (64, 64), (224, 160, 130))
    px = skin.load()
    for x in range(64):
        for y in range(64):
            px[x, y] = (224 - (x % 7), 160 - (y % 9), 130 - ((x + y) % 5))
    buf = io.BytesIO()
    skin.save(buf, "JPEG", quality=95)
    assert DM.filler_ok(buf.getvalue(), flat_below=0.5)[0] is False and "skin-coloured" in DM.filler_ok(buf.getvalue(), flat_below=0.5)[1]
    assert DM.filler_ok(_jpeg((10, 10, 10), noise=True)) == (True, "") and DM.filler_ok(b"not an image")[0] is False


def test_a_rejected_filler_is_replaced_by_the_next_candidate_never_by_a_stock_clip(tmp_path):
    urls = DM.ai_filler_urls("cozy robe", 2, tries=3)
    assert len(urls) == 6 and len({u for u, _ in urls}) == 6 and all("&seed=" in u for u, _ in urls)
    answers = iter([_jpeg((120, 120, 120), low=True), _jpeg((10, 10, 10), noise=True, size=(240, 240)), _jpeg((120, 120, 120), low=True), _jpeg((10, 10, 10), noise=True, size=(240, 240)), _jpeg((10, 10, 10), noise=True, size=(240, 240))])
    refused = []
    got, notes = DM.fetch_pictures(urls, tmp_path / "f", lambda u: next(answers), limit=2, accept=DM.filler_ok, rejected=refused)
    assert len(got) == 2 and len(refused) == 2 and all("nearly flat" in r for r in refused) and sum("skipped" in n for n in notes) == 2
    nothing, _n = DM.fetch_pictures(urls, tmp_path / "g", lambda u: _jpeg((120, 120, 120), low=True), limit=2, accept=DM.filler_ok, rejected=[])
    assert nothing == []
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text(encoding="utf-8")
    assert "a shot with no usable picture is skipped, no stock clip is put in its place" in src


# ---- 2.1 the footage terms line ----------------------------------------------------------------------------------------------------

def test_the_script_line_prints_whole_search_phrases_and_says_where_they_come_from():
    concept = {"script": "Headline: The gift she'll actually use. Subline: Mom & LittleDude bundle", "product": "mom-and-littledude-bundle", "visual_direction": "cozy robes, mother and child"}
    terms = DM.terms_for(concept, ["mom and littledude bundle"], None)
    line = DM.script_line(1, concept, ["mom and littledude bundle"], terms)
    assert "footage search phrases (5, from the product name" in line and "mom littledude bundle; bundle; cozy robes; mother; child;" in line and "m; o; m" not in line
    assert "SEO keywords in the script: 1 of 1 on file (mom and littledude bundle)" in line


# ---- the Apify raise ----------------------------------------------------------------------------------------------------------------

def test_the_apify_cap_is_raised_to_2900_collect_1900_plus_voice_1000_from_the_reserve_and_the_other_caps_stay():
    from contentintel import apify_budget as AB
    from contentintel import collectors as C
    cfg = yaml.safe_load((ROOT / "research.yaml").read_text(encoding="utf-8"))["collectors"]["apify"]
    assert cfg["monthly_items"] == C.DEFAULT_COLLECTORS["apify"]["monthly_items"] == AB.shared_items() == AB.items("collect", AB.WORKING_KEYS) + AB.raise_for(AB.WORKING_KEYS) + AB.items("voice", AB.WORKING_KEYS) == 3625
    assert cfg["items_per_run"] == 30 and cfg["max_cost_per_run_usd"] == 1.0 and AB.plan(4)["collect"]["per_day"] == 160
    assert AB.COLLECT_RAISE * AB.COST_PER_ITEM["collect"] <= AB.plan(4)["reserve"]["usd"] and AB.plan(4)["voice"]["items"] == 1000


# ---- N5 filler rule: no stock clip stands in for a brand picture --------------------------------------------------------------------

def _drafts_run(tmp_path, capsys, fetch, extra_cfg="ai_filler_images: 0\n", states=(1,)):
    from contentintel import batch3_cli as B3
    from tests.test_batch3 import BRIEF, Http, args_for
    from tests.test_followup20 import _write_catalogue
    _write_catalogue(tmp_path)
    store = Store(tmp_path / "data")
    store.write_extra("duderobe", "last_brief", {"id": "BR-0005", "title": "t", "status": "ready", "violations": [], "brief": BRIEF})
    cfgfile = tmp_path / "mpt.yaml"
    cfgfile.write_text("enabled: true\npoll_seconds: 1\nkeep_in_drive: false\n" + extra_cfg)
    args = args_for(tmp_path, "--action", "mpt-drafts", "--brand", "duderobe", "--mpt-config", str(cfgfile))
    http = Http(list(states))
    probe = lambda p: {"duration_s": 12, "width": 1080, "height": 1920, "bytes": 900_000, "has_audio": True}       # noqa: E731
    code = B3.run_mpt(args, store, "2026-12-06T00:00:00Z", environ={"MPT_URL": "https://mpt", "MPT_IN_JOB": "1", "MPT_HOME": str(tmp_path / "mpt")}, http=http, fetch=fetch, probe=probe, sleep=lambda s: None)
    posted = [json.loads(c[2]) if isinstance(c[2], (str, bytes)) else c[2] for c in http.calls if c[0] == "POST"]
    return code, capsys.readouterr().out, posted


def test_a_concept_with_no_usable_brand_picture_is_skipped_and_no_stock_clip_is_put_in_its_place(tmp_path, capsys):
    code, out, posted = _drafts_run(tmp_path, capsys, fetch=lambda u: b"")
    assert code == 0 and posted == [] and "concept 1: NOT rendered: no brand picture could be used for it and no stock clip is put in its place (mpt.yaml stock_fallback is false)" in out
    assert "nothing to render: every concept was skipped" in out
    assert not any(p.get("video_source") in ("pixabay", "pexels") for p in posted)


def test_with_stock_fallback_switched_on_the_old_behaviour_returns(tmp_path, capsys):
    code, out, posted = _drafts_run(tmp_path, capsys, fetch=lambda u: b"", extra_cfg="ai_filler_images: 0\nstock_fallback: true\n")
    assert posted and all(p["video_source"] in ("pixabay", "pexels") for p in posted) and "no stock clip is put in its place" not in out


def test_one_usable_brand_picture_is_enough_to_build_the_draft_from_the_pictures_that_remain(tmp_path, capsys):
    from tests.test_followup20 import _real_jpeg
    good = _real_jpeg()
    calls = iter([good])                                                              # the first picture comes down, every other picture fails; the video itself downloads

    def fetch(url):
        return next(calls, b"") if "cdn" in url else b"v" * 60000
    code, out, posted = _drafts_run(tmp_path, capsys, fetch=fetch)
    assert code == 0 and len(posted) == 1 and posted[0]["video_source"] == "local" and len(posted[0]["video_materials"]) == 1
    assert "concept 1: 1 brand picture(s) staged" in out and "concept 2: NOT rendered: no brand picture could be used" in out


def test_the_filler_line_says_how_many_were_kept_and_why_the_rest_were_skipped(tmp_path, capsys):
    from tests.test_followup20 import _real_jpeg
    (tmp_path / "b").mkdir()
    flat = _jpeg((120, 120, 120), low=True)
    code, out, posted = _drafts_run(tmp_path, capsys, fetch=lambda u: flat, extra_cfg="ai_filler_images: 2\n")
    assert code == 0 and "concept 1: filler: 0 of 2 wanted kept; 6 candidate(s) skipped (it is nearly flat" in out
    assert "a shot with no usable picture is skipped, no stock clip is put in its place" in out and all(p["video_source"] == "local" for p in posted)
    textured = _real_jpeg()
    code, out, posted = _drafts_run(tmp_path / "b", capsys, fetch=lambda u: textured, extra_cfg="ai_filler_images: 2\n")
    assert "concept 1: filler: 2 of 2 wanted kept" in out and "no stock clip is put in its place" not in out


def test_the_config_default_is_no_stock_fallback_and_the_after_failure_retry_is_off_with_it():
    from contentintel import mpt as MPT
    assert MPT.load_config(str(ROOT / "mpt.yaml"))["stock_fallback"] is False and MPT.DEFAULTS["stock_fallback"] is False
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text(encoding="utf-8")
    assert 'stock_source=(MPT.stock_source(cfg, environ) if cfg["stock_fallback"] else "")' in src


def test_a_brand_pictures_job_that_fails_inside_mpt_is_retried_from_stock_only_when_stock_fallback_is_on(tmp_path, capsys):
    from tests.test_followup20 import _real_jpeg
    good = _real_jpeg()
    fetch = lambda u: good if "cdn" in u else b"v" * 60000                      # noqa: E731
    (tmp_path / "on").mkdir()
    (tmp_path / "off").mkdir()
    code, out, posted = _drafts_run(tmp_path / "on", capsys, fetch, extra_cfg="ai_filler_images: 0\nstock_fallback: true\n", states=(-1, 1))
    assert "trying once more with stock footage" in out and any(p["video_source"] in ("pixabay", "pexels") for p in posted)
    code, out, posted = _drafts_run(tmp_path / "off", capsys, fetch, extra_cfg="ai_filler_images: 0\n", states=(-1, 1))
    assert "trying once more with stock footage" not in out and not any(p["video_source"] in ("pixabay", "pexels") for p in posted) and "failed the job" in out
