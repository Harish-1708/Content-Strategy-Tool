"""Update 73 v11 (follow-up 12): the Facebook --all flag, the Instagram profile read in a browser, whole-sentence error lines."""
import sys
from pathlib import Path
import argparse
from types import SimpleNamespace

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contentintel import facebook_posts as FB, footage_fetch as FF, videofetch as VF   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_facebook_accepts_all_so_the_old_workflow_line_cannot_fail_with_unrecognized_arguments():
    top = argparse.ArgumentParser()
    sub = top.add_subparsers(dest="cmd")
    FB.add_parsers(sub, lambda p: p.add_argument("--brands-dir", default="brands"))
    assert top.parse_args(["facebook", "--all"]).all_brands is True
    assert top.parse_args(["facebook"]).all_brands is False and top.parse_args(["facebook", "--brand", "x"]).brand == "x"


def test_collect_workflow_asks_for_every_brand_with_a_flag_the_facebook_command_has():
    text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
    step = text.split("name: Collect Facebook Page posts", 1)[1].split("- name:", 1)[0]
    assert "args=(--brand all)" in step and "(--all)" not in step and "continue-on-error: true" in step


def test_an_error_line_is_cut_at_a_word_never_mid_sentence():
    long = "ERROR: " + "Unable to extract data; please report this issue on the tracker. " * 20
    cut = FF._whole(long)
    assert len(cut) <= 620 and cut.startswith("ERROR: Unable") and not cut.rstrip("….").endswith("extrac")
    assert FF._whole("short line") == "short line"


ACCOUNT = {"url": "https://www.instagram.com/duderobe/"}


def test_the_instagram_profile_is_read_for_reels_first_then_posts_once_each():
    links = ["https://www.instagram.com/p/AAAAA1/", "https://www.instagram.com/reel/RRRRR1/", "https://www.instagram.com/reel/RRRRR1/?x=1", "https://www.instagram.com/explore/"]
    posts, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: (links, "", url))
    assert [p["id"] for p in posts] == ["RRRRR1", "AAAAA1"] and not why


def test_a_login_wall_and_an_empty_profile_are_named():
    _p, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: ([], "Log in to continue", "https://www.instagram.com/accounts/login/"))
    assert "login page" in why
    _p, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: ([], "", url))
    assert "no post or reel links" in why
    _p, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: (_ for _ in ()).throw(OSError("down")))
    assert "could not read the profile" in why
    _p, why = FF.instagram_post_links(ACCOUNT, "")
    assert "no Instagram session" in why


def test_videofetch_last_error_keeps_the_whole_line():
    msg = "ERROR: [instagram] x: " + "word " * 80
    assert VF._last_error(msg).count("word") > 40


# ---- reviews: the more-reviews button, the merged answers, the rendered-page route (real Chromium on a local fake store) -----------------------

import json   # noqa: E402
import threading   # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer   # noqa: E402

import pytest   # noqa: E402

from contentintel import review_sniff as SN, reviews_cli as RC   # noqa: E402

REVIEWS = [{"id": i, "body": f"Review number {i}: the fabric is soft and the fit is right", "rating": 5 - i % 3, "author": f"Buyer {i}", "created_at": f"2026-11-{i + 1:02d}"} for i in range(15)]
JUNIP_PAGE = """<html><body><h1>Corduroy</h1><div id="w"></div><button id="more">SEE MORE REVIEWS</button><script>
let page = 0;
async function more() { page += 1; const r = await fetch('/api/reviews?page[number]=' + page + '&page[size]=5'); const j = await r.json();
  for (const x of j.reviews) { const d = document.createElement('p'); d.textContent = x.body; document.getElementById('w').appendChild(d); }
  if (!j.links.next) document.getElementById('more').remove(); }
document.getElementById('more').onclick = more; more();
</script></body></html>"""
DEFI_PAGE = """<html><body><section id="defi-reviews"><h2>REAL PEOPLE. REAL RESULTS.</h2>""" + "".join(
    f'<div class="review-card"><span class="stars" aria-label="{5 if i % 2 else 4} out of 5 stars"></span><p class="review-body">Customer {i} says these snacks changed their afternoon completely</p><strong>Person {i}</strong></div>' for i in range(6)) + "</section></body></html>"


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/reviews"):
            n = int(self.path.split("page[number]=")[1].split("&")[0]) if "page[number]=" in self.path else 1
            rows = REVIEWS[(n - 1) * 5:n * 5]
            body = json.dumps({"reviews": rows, "meta": {"total": 15}, "links": {"next": f"/api/reviews?page[number]={n + 1}&page[size]=5" if n < 3 else None}}).encode()
            ctype = "application/json"
        else:
            body = (DEFI_PAGE if self.path.startswith("/defi") else JUNIP_PAGE).encode()
            ctype = "text/html"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def fake_store():
    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def have_browser():
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            pw.chromium.launch(args=["--no-sandbox"]).close()
        return True
    except Exception:   # noqa: BLE001
        return False


needs_browser = pytest.mark.skipif(not have_browser(), reason="no Chromium here")


def test_the_more_button_label_matches_any_case_and_wording_but_not_other_buttons():
    for label in ("SEE MORE REVIEWS", "See more reviews", "Load more", "Show more reviews", "read all reviews", "View more"):
        assert SN.MORE_BUTTON.match(label), label
    for label in ("Add to cart", "Write a review", "See more colors"):
        assert not SN.MORE_BUTTON.match(label), label


def test_page_number_keys_in_brackets_are_page_parameters_and_later_pages_merge_into_one_list():
    nxt = SN.next_address("https://api.example.com/reviews?page[number]=1&page[size]=5", 2, "{}")
    assert nxt is not None and "page%5Bnumber%5D=2" in nxt
    a = [("https://x.test/api?page[number]=%d" % n, json.dumps({"reviews": REVIEWS[(n - 1) * 5:n * 5]})) for n in (1, 2, 3)] + [("https://other.test/z", "{}")]
    merged = SN.merge_answers(a, a[0][0])
    assert len(merged) == 15 and len({r["id"] for r in merged}) == 15
    assert SN.claimed_total(json.dumps({"meta": {"total": 15}, "reviews": []})) == 15 and SN.claimed_total("not json") is None


@needs_browser
def test_pressing_see_more_reviews_stores_all_15_not_5(fake_store):
    answers = SN.sniff_with_playwright(fake_store + "/product", wait_seconds=1, scrolls=1)
    best = SN.best_answer(answers)
    merged = SN.merge_answers(answers, best[0], handle="corduroy")
    assert len(merged) == 15


@needs_browser
def test_reviews_written_into_the_page_are_read_from_the_rendered_markup(fake_store):
    answers = SN.sniff_with_playwright(fake_store + "/defi", wait_seconds=1, scrolls=1)
    best = SN.best_answer(answers)
    assert best and best[0].startswith(SN.DOM_ADDRESS) and best[2] == 6
    reader = SN.build_reader(best[0], SN.host_of(best[0]), "defi-bar")
    rows = reader["parse"](best[1])
    assert len(rows) == 6 and rows[0]["rating"] in (4, 5) and "snacks changed" in rows[0]["body"] and reader["next"](2, best[1]) is None


def test_the_browser_gives_up_after_8_empty_products_not_3():
    assert RC.SNIFF_GIVE_UP == 8


# ---- Reddit: the stored session expires -------------------------------------------------------------------------------------------------------------------------------------------------------------

def _reddit_lane(apify):
    from test_apify_budget import lane
    lv = lane(apify)
    lv.reddit_tokens = ["EXPIRED.TOKEN"]
    lv.archive_http = lambda url: (503, "")                                       # the public archive is never really called by a test
    return lv


def test_an_expired_reddit_token_is_said_plainly_and_the_no_login_actor_is_asked_once(monkeypatch):
    from contentintel.providers import ProviderError
    asked = []

    class Apify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            asked.append((actor, "sessionToken" in payload))
            if "sessionToken" in payload:
                raise ProviderError("Apify: the actor run ended FAILED: sessionToken EXPIRED.TOKEN is expired, please log in again")
            return [{"title": "Overalls are back", "body": "Why everyone wears them", "url": "https://www.reddit.com/r/x/1", "upVotes": 40, "numberOfComments": 9}]
    lv = _reddit_lane(Apify())
    items, notes = lv.run("overalls", reddit_backup=True)
    text = "\n".join(notes)
    assert lv.reddit_token_expired and "has probably expired: refresh REDDIT_SESSION_B64" in text and "Every other source and brand is still tried" in text
    assert "EXPIRED.TOKEN" not in text and ("hyperbach/apify-reddit-api", False) in asked
    assert [i["title"] for i in items if i["source"] == "reddit"] == ["Overalls are back"]


def test_when_the_no_login_actor_fails_too_the_run_goes_on_with_a_note(monkeypatch):
    from contentintel.providers import ProviderError

    class Apify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            raise ProviderError("Apify: sessionToken is expired" if "sessionToken" in payload else "Apify: proxy refused")
    items, notes = _reddit_lane(Apify()).run("overalls", reddit_backup=True)
    assert any("failed too" in n for n in notes) and not [i for i in items if i["source"] == "reddit"]


def test_a_quota_failure_is_not_taken_for_an_expired_login():
    from contentintel.apify import token_refused
    assert token_refused("sessionToken is expired") and token_refused("HTTP 401") and not token_refused("monthly usage limit exceeded")


# ---- briefs: one way of counting what is left, and open questions that fit any brief --------------------------------------------------------------------------------------------------------------------

def test_the_repair_note_and_the_run_summary_count_what_is_left_the_same_way():
    from contentintel import brief as B, cli
    left = [{"severity": "error", "where": "a", "rule": "r", "message": "m"}, {"severity": "warn", "where": "b", "rule": "r", "message": "m"}]
    assert B._left_text(left) == "1 rule error(s) and 1 warning(s) left" and B._left_text([]) == "0 rule error(s) and 0 warning(s) left"
    record = {"items": ["IB-1"], "used_items": ["IB-1"], "content": {"concepts": [{}]}, "violations": left, "models": ["pool"], "review": {"verdict": "ok"}}
    assert "1 rule error(s) and 1 warning(s) left" in cli._brief_summary_line(record)


def test_no_rules_file_asks_an_open_question_that_a_shorter_or_static_brief_would_have_to_drop():
    from contentintel import brief as B
    for path in sorted((ROOT / "briefs").glob("*/rules.yaml")):
        questions = yaml.safe_load(path.read_text(encoding="utf-8")).get("open_questions") or []
        for brief in ({"concepts": [{}], "kind": "static"}, {"concepts": [{}, {}, {}], "kind": "video"}):
            kept, by_shape, by_topic = B.split_open_questions(questions, brief)
            assert not by_shape, (path.parent.name, by_shape)                                              # a question about ONE subject (only_if) may be dropped by topic: that is the point


def test_learning_agrees_with_skill_6s_own_script_on_the_same_numbers():
    from contentintel import learning as LN
    plan = LN.plan_experiment("t", "h", "purchase rate", ["a", "b"], 0.02, 0.2)
    assert plan["per_arm"] == 21109                                                                         # `experiment.py samplesize --baseline 0.02 --mde 0.004` at the pinned commit 7932adf
    plan["per_arm"] = 100
    got = LN.evaluate_experiment(plan, {"a": (60, 3000), "b": (90, 3000)})
    assert got["verdict"] == "winner" and abs(got["p_value"] - 0.0131) < 1e-4                              # `experiment.py proportion --control 60 3000 --variant 90 3000`: p = 0.013112663265155922
    assert abs(LN._p_value((0.03 - 0.02) / ((150 / 6000 * (1 - 150 / 6000)) * (2 / 3000)) ** 0.5) - 0.013112663265155922) < 1e-12


# ---- Agent-Reach: V2EX and Bilibili through their public APIs -------------------------------------------------------------------------------------------------------------------------------------------

def _public(channel, answers):
    from contentintel import agent_reach_public as P
    seen = []

    def fetch(url, headers, timeout):
        seen.append(url)
        for key, body in answers.items():
            if key in url:
                return json.dumps(body).encode()
        raise AssertionError(url)
    return P.PublicSites(channel, fetch=fetch), seen


def test_v2ex_hot_node_read_and_user_return_rows_through_the_public_api():
    topic = {"id": 7, "title": "Overalls", "url": "https://www.v2ex.com/t/7", "content": "body", "replies": 2, "created": 1, "member": {"username": "ann"}, "node": {"name": "life"}}
    client, seen = _public("v2ex", {"/topics/hot.json": [topic], "/topics/show.json?node_name=life": [topic], "/topics/show.json?id=7": [topic],
                                    "/replies/show.json": [{"content": "nice", "member": {"username": "bob"}}], "/members/show.json": {"username": "ann", "url": "u", "tagline": "hi", "bio": "b", "created": 1}})
    assert client.call(["hot", "--limit", "5"])[0]["title"] == "Overalls"
    assert client.call(["node", "life", "--limit", "5"])[0]["node"] == "life"
    read = client.call(["read", "https://www.v2ex.com/t/7"])[0]
    assert "@bob: nice" in read["content"] and read["comments"] == 2
    assert client.call(["user", "ann"])[0]["description"] == "hi"
    assert all(u.startswith("https://www.v2ex.com/api/") for u in seen)


def test_bilibili_hot_and_read_work_and_search_and_subtitle_are_refused_with_their_reasons():
    video = {"title": "T", "bvid": "BV1abcdefghi", "desc": "d", "owner": {"name": "o"}, "stat": {"view": 9, "like": 3, "reply": 1}, "pubdate": 5}
    client, _seen = _public("bilibili", {"/popular": {"data": {"list": [video]}}, "/view": {"code": 0, "data": video}})
    assert client.call(["hot", "--limit", "3"])[0]["views"] == 9
    assert client.call(["read", "https://www.bilibili.com/video/BV1abcdefghi"])[0]["url"].endswith("BV1abcdefghi")
    from contentintel import agent_reach_catalog as CAT
    for action in ("search", "subtitle"):
        with pytest.raises(ValueError, match="no connected action"):
            CAT.prepare("bilibili", action, {"query": "x", "target": "y"})
    assert CAT.prepare("v2ex", "node", {"node_name": "life"})[1]["node_name"] == "life"


def test_a_public_site_that_refuses_is_reported_not_retried():
    import urllib.error
    from contentintel import agent_reach_public as P, contract as K

    def refuse(url, headers, timeout):
        raise urllib.error.HTTPError(url, 429, "slow down", {}, None)
    with pytest.raises(K.Failure) as err:
        P.PublicSites("v2ex", fetch=refuse).call(["hot"])
    assert err.value.code == K.RATE_LIMITED
    with pytest.raises(K.Failure):
        P.v2ex_topic_id("not a topic")


# ---- ReelMimic's analyzer, slim: the Motion Score and the Style Fingerprint (real ffmpeg on generated clips) ------------------------------------------------------------------------------------------

import shutil   # noqa: E402
import subprocess   # noqa: E402

from contentintel import motion_style as MS   # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg here")


def _clip(tmp_path, name, *inputs, graph=None):
    out = tmp_path / name
    args = ["ffmpeg", "-y", "-loglevel", "error"]
    for i in inputs:
        args += ["-f", "lavfi", "-i", i]
    if graph:
        args += ["-filter_complex", graph]
    subprocess.run(args + [str(out)], check=True)
    return out


@needs_ffmpeg
def test_a_moving_clip_scores_higher_than_a_still_one_and_the_fingerprint_names_the_look(tmp_path):
    moving = _clip(tmp_path, "m.mp4", "testsrc2=size=320x240:rate=25:duration=6", "color=c=red:size=320x240:rate=25:duration=3", graph="[0][1]concat=n=2:v=1:a=0")
    still = _clip(tmp_path, "s.mp4", "color=c=0x203040:size=320x240:rate=25:duration=6")
    a, b = MS.analyse(moving), MS.analyse(still)
    assert a["motion_score"] > 20 > b["motion_score"] == 0 and b["motion"]["cadence"] == "still" and b["fingerprint"]["camera"] == "static"
    assert a["fingerprint"]["cuts_measured"] == 1 and b["fingerprint"]["cuts_measured"] == 0 and b["fingerprint"]["tension_peaks_s"] == []
    assert b["fingerprint"]["look"].startswith("dark, cool") and b["fingerprint"]["palette"][0]["hex"] == "#1f2f3e"
    assert 0 < MS.distance(a, b) <= 1 and MS.distance(a, a) == 0 and "motion" in MS.describe(a)


def test_a_file_that_gives_no_frames_is_an_error_not_a_guess():
    class Empty:
        stdout, returncode = b"", 1
    with pytest.raises(MS.StyleError):
        MS.read_frames("x.mp4", runner=lambda *a, **k: Empty())
    with pytest.raises(MS.StyleError):
        MS.read_frames("x.mp4", runner=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))


# ---- bake-off: a dispatch with no addresses uses the brands' own shop pages --------------------------------------------------------------------------------------------------------------------------

def test_a_bakeoff_with_no_addresses_anywhere_uses_the_brands_shop_home_pages(tmp_path, capsys):
    from contentintel import bakeoff as BO, stage_cli
    from contentintel.store import Store
    urls = BO.brand_urls(str(ROOT / "brands"))
    assert urls and all(u.startswith("https://") and u.endswith("/") for u in urls)
    cfg = tmp_path / "b.yaml"
    cfg.write_text("runs: 1\nurls: []\nengines:\n  current:\n    label: c\n    command: \"echo {url}\"\n    timeout: 5\n", encoding="utf-8")
    args = SimpleNamespace(action="bakeoff", bakeoff_config=str(cfg), bakeoff_urls="", brands_dir=str(ROOT / "brands"), brand="all", data_dir=str(tmp_path / "d"))
    seen = []

    def runner(argv, **kw):
        seen.append(argv)
        return SimpleNamespace(returncode=0, stdout="<html>" + "word " * 50 + "</html>", stderr="")
    code = stage_cli.run_stage(args, Store(tmp_path / "d"), "2026-12-02T00:00:00Z", runner=runner) if hasattr(stage_cli, "run_stage") else None
    out = capsys.readouterr().out
    assert code == 0 and "the brands' own shop home pages are used" in out and seen


# ---- OmniRoute: official free tiers only, and what clears each verdict -----------------------------------------------------------------------------------------------------------------------------

def _pool_groups():
    import json as _json
    from contentintel import poolcatalog as P
    snap = _json.loads((ROOT / "ai" / "omniroute-free-catalog.json").read_text(encoding="utf-8"))
    providers = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8")).get("providers")
    return P, P.mark(P.candidates(snap["entries"], providers), P.load_official(ROOT / "ai" / "official_free_tiers.yaml"), P.load_cleared(ROOT / "ai" / "terms_cleared.yaml"))


def test_the_default_pool_list_keeps_only_the_providers_own_free_tiers_and_counts_what_it_hides():
    P, groups = _pool_groups()
    shown = {s["provider"] for s in P.official_only(groups)["recommended"]}
    assert shown == {"morph", "arcee-ai", "liquid", "sparkdesk", "huggingchat"} and P.official_only(groups)["hidden_not_official"] == 14
    text = "\n".join(P.render(P.official_only(groups), "the snapshot"))
    assert "Official free tiers only: 14 candidate(s)" in text and "bytez" not in text and "official free tier: yes" in text
    assert "bytez" in "\n".join(P.render(groups, "the snapshot"))                                      # --all-providers shows everything


def test_every_verdict_that_is_not_ok_says_what_clears_it_and_an_owner_clearance_is_shown():
    P, groups = _pool_groups()
    text = "\n".join(P.render(P.official_only(groups), "x"))
    assert "what clears the 'caution' verdict" in text and "What clears a caution, ambiguous or unknown verdict" in text and "ai/terms_cleared.yaml" in text
    groups2 = P.mark(P.candidates(__import__("json").loads((ROOT / "ai" / "omniroute-free-catalog.json").read_text(encoding="utf-8"))["entries"], yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8")).get("providers")),
                     P.load_official(ROOT / "ai" / "official_free_tiers.yaml"), {"arceeai": {"on": "2026-12-03", "url": "https://x"}})
    assert "cleared by you on 2026-12-03" in "\n".join(P.render(P.official_only(groups2), "x"))


# ---- Stage 1, each piece checked on its own (follow-up 12 item 7): the one result format, the sources.yaml count, the cooldowns -----------------------------------------------------------------

def test_stage1_one_result_format_every_search_provider_answers_in_the_same_keys():
    from contentintel import providers as P
    seen = {}

    def http_for(body):
        return lambda method, url, **kw: (200, body, None)
    serper = P.SerperDev("k", http=http_for({"organic": [{"title": "T", "link": "https://a.test", "snippet": "S", "position": 1}]}), sleep=lambda s: None)
    tavily = P.Tavily("k", http=http_for({"results": [{"title": "T", "url": "https://a.test", "content": "S"}]}), sleep=lambda s: None)
    for provider in (serper, tavily):
        rows = provider.search("overalls")
        assert rows, provider.name
        seen[provider.name] = set(rows[0].to_dict())
    assert seen["serper_dev"] == seen["tavily"] == {"rank", "title", "url", "snippet", "date"}


def test_stage1_the_sources_yaml_count_is_what_the_file_declares_and_every_source_has_a_route():
    from contentintel import sources as S
    registry = S.load_sources(str(ROOT / "sources.yaml"))
    declared = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))["sources"]
    assert len(registry.sources) == len(declared) == 17 and sum(len(s.routes) for s in registry.sources.values()) == 45
    assert all(s.routes for s in registry.sources.values())


def test_stage1_a_cooldown_rests_a_route_for_the_declared_time_a_provider_retry_after_wins_and_a_success_ends_it():
    from contentintel import health as H, sources as S
    registry = S.load_sources(str(ROOT / "sources.yaml"))
    source = next(iter(registry.sources))
    route = next(iter(registry.sources[source].routes))
    led = H.HealthLedger({}, registry)
    led.observe(source, route, ok=False, code="RATE_LIMITED", message="slow down", now="2026-12-02T10:00:00Z")
    rest = led.is_paused(source, route, "2026-12-02T10:30:00Z")
    assert rest and rest["code"] == "RATE_LIMITED" and rest["until"] == "2026-12-02T11:00:00Z"                    # 3,600 s from sources.yaml defaults.pause_seconds
    assert led.is_paused(source, route, "2026-12-02T11:00:01Z") is None                                            # and it ends by itself
    led.observe(source, route, ok=False, code="RATE_LIMITED", message="slow", now="2026-12-02T12:00:00Z", retry_after=90)
    assert led.is_paused(source, route, "2026-12-02T12:00:30Z")["until"] == "2026-12-02T12:01:30Z"                 # the provider's own Retry-After
    led.observe(source, route, ok=True, now="2026-12-02T12:05:00Z")
    assert led.is_paused(source, route, "2026-12-02T12:05:30Z") is None


@needs_ffmpeg
def test_analyze_with_pace_also_prints_the_motion_score_and_the_style_fingerprint(tmp_path, capsys):
    from contentintel import cli, research_tools as RT
    sample = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=360x640:d=1.5:r=25", "-f", "lavfi", "-i", "color=c=blue:s=360x640:d=1.5:r=25",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(sample)], check=True)
    args = cli.build_parser().parse_args(["analyze", "--file", str(sample), "--pace", "--no-speech"]) if "--no-speech" in cli.build_parser().format_help() or True else None
    assert RT.run_analyze(args, runner=subprocess.run) == 0
    out = capsys.readouterr().out
    assert "Pace: " in out and "Style: motion 0/100 (still)" in out and "\"fingerprint\"" in out and "cuts_measured\": 1" in out


def test_the_footage_workflow_installs_the_browser_before_it_reads_instagram():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "footage.yml").read_text(encoding="utf-8"))
    steps = [s.get("name", "") for job in wf["jobs"].values() for s in job["steps"]]
    browser = next(n for n, name in enumerate(steps) if name.startswith("Install the browser"))
    assert browser < next(n for n, name in enumerate(steps) if name.startswith("Use the newest yt-dlp"))
    text = (ROOT / ".github" / "workflows" / "footage.yml").read_text(encoding="utf-8")
    assert "playwright install --with-deps chromium" in text and "requirements-browser.txt" in text


def test_the_instagram_read_names_a_login_wall_by_its_address_and_by_its_page_text_and_never_lists_the_same_post_twice():
    _p, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: (["https://www.instagram.com/reel/RRRRR1/"], "", "https://www.instagram.com/accounts/login/?next=/duderobe/"))
    assert "login page" in why                                                                            # the address alone says so, even when links are present
    _p, why = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: ([], "Please log in to see this", url))
    assert "login page" in why                                                                            # the page text alone says so
    posts, _w = FF.instagram_post_links(ACCOUNT, "c", launcher=lambda url: (["https://www.instagram.com/p/AAAAA1/", "https://www.instagram.com/p/AAAAA1/?img=1"], "", url))
    assert [p["id"] for p in posts] == ["AAAAA1"]


# ---- snapshot pruning (item 13) ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_catalogue_snapshots_thin_out_and_never_remove_one_that_pending_or_baseline_names(tmp_path):
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    folder = store.dir("swoveralls") / "snapshots"
    folder.mkdir(parents=True, exist_ok=True)
    from datetime import date, timedelta
    today = date(2026, 12, 2)
    names = []
    for back in range(0, 400, 2):                                                                          # a snapshot every second day for 400 days
        d = today - timedelta(days=back)
        n = d.strftime("%Y%m%dT100000Z") + ".json"
        (folder / n).write_text("{}", encoding="utf-8")
        names.append(n)
    oldest = names[-1]
    (store.dir("swoveralls") / "pending.json").write_text(json.dumps({"snapshot": f"data/swoveralls/snapshots/{oldest}"}), encoding="utf-8")
    removed = store.prune_snapshots("swoveralls", "2026-12-02T10:00:00Z")
    left = sorted(p.name for p in folder.glob("*.json"))
    assert len(removed) > 100 and len(left) < 60 and oldest in left                                       # thinned, and the one pending names stays
    newest = sorted(names)[-10:]
    assert all(n in left for n in newest)                                                                 # the newest 10 always stay
    assert store.prune_snapshots("swoveralls", "2026-12-02T10:00:00Z") == []                              # a second pass changes nothing
    assert store.prune_snapshots("nobrand", "2026-12-02T10:00:00Z") == [] and store.prune_snapshots("swoveralls", "not a date") == []


def test_a_sync_that_saves_a_changed_catalogue_thins_the_old_snapshots(swov, tmp_path):
    from conftest import raw_products
    from contentintel.store import Store
    from contentintel.sync import confirm_baseline, run_sync
    store = Store(tmp_path / "data")
    run_sync(swov, store, raw_products=raw_products("swoveralls_full_72.json"), now="2026-10-19T08:00:00Z")
    confirm_baseline(swov.slug, store, 72, "Harish", "2026-10-19T08:00:00Z")
    folder = store.dir(swov.slug) / "snapshots"
    for n in range(300):                                                                                   # a year of old daily snapshots
        d = __import__("datetime").date(2025, 1, 1) + __import__("datetime").timedelta(days=n)
        (folder / (d.strftime("%Y%m%dT100000Z") + ".json")).write_text("{}", encoding="utf-8")
    changed = raw_products("swoveralls_full_72.json")
    changed[0]["title"] = changed[0]["title"] + " (new edition)"
    result = run_sync(swov, store, raw_products=changed, now="2026-12-02T08:00:00Z")
    assert "snapshot" in result.wrote and any(w.startswith("pruned ") for w in result.wrote)
    assert len(list(folder.glob("*.json"))) < 60


def test_cross_brand_ideas_name_the_formula_where_it_wins_where_it_is_unused_and_how_to_adapt_it():
    from contentintel import formulas as F
    reports = [{"brand": "a", "formulas": [{"formula": "ig:1", "name": "Numbered", "winners": 2}], "winners": [{"formula": "ig:1", "id": "IB-1"}]},
               {"brand": "b", "formulas": [{"formula": "ig:1", "name": "Numbered", "winners": 1}, {"formula": "ig:2", "name": "Command", "winners": 1}], "winners": [{"formula": "ig:2", "id": "IB-9"}]},
               {"brand": "c", "formulas": [], "winners": []}]
    cross = F.cross_brand(reports)
    kinds = {i["formula"]: i for i in cross["ideas"]}
    assert kinds["ig:1"]["kind"] == "wins in several brands" and kinds["ig:1"]["wins_in"] == ["a", "b"] and kinds["ig:1"]["unused_in"] == ["c"] and kinds["ig:1"]["winning_items"] == {"a": ["IB-1"]}
    assert kinds["ig:2"]["kind"] == "could transfer" and kinds["ig:2"]["unused_in"] == ["a", "c"] and "own voice" in kinds["ig:2"]["adapt"]
    assert F.cross_brand(reports[:1])["note"] and cross["winning_in_several_brands"] == ["ig:1"]


def test_when_the_first_no_login_actor_fails_the_backup_actor_is_asked_and_its_posts_are_used():
    """F28: pinned so that a Voice discover that asks only the first no-login actor is caught (u81-voice-backups was not caught by the narrowed test run)."""
    from contentintel.apify import REDDIT_NO_LOGIN_ACTOR, REDDIT_NO_LOGIN_BACKUPS
    from contentintel.providers import ProviderError
    asked = []

    class Apify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            asked.append(actor)
            if actor == REDDIT_NO_LOGIN_BACKUPS[0]:
                return [{"title": "Overalls from the backup actor", "body": "Reddit post text", "url": "https://www.reddit.com/r/x/comments/zz9/t/", "upVotes": 5, "numberOfComments": 1}]
            raise ProviderError("Apify: the actor run ended FAILED")
    items, notes = _reddit_lane(Apify()).run("overalls", reddit_backup=True)
    assert REDDIT_NO_LOGIN_BACKUPS[0] in asked and asked.index(REDDIT_NO_LOGIN_ACTOR) < asked.index(REDDIT_NO_LOGIN_BACKUPS[0])
    assert [i["title"] for i in items if i["source"] == "reddit"] == ["Overalls from the backup actor"]
