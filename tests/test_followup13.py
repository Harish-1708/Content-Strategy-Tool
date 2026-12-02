"""Update 73 v10 (follow-up 11 items 8, 36, 45): Facebook Page posts, the Stage 6 learning machinery, Observatory findings in the Idea Bank."""
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contentintel import collectors as C, facebook_posts as FB, ideabank as IB, learning as LN, observatory_ideas as OI   # noqa: E402
from contentintel.store import Store                                                                                    # noqa: E402

NOW = "2026-12-02T10:00:00Z"
ROOT = Path(__file__).resolve().parents[1]


def graph_post(pid="1001", text="We just restocked the comfort set", reactions=120, comments=14, shares=9):
    return {"post_id": pid, "message": {"text": text}, "reaction_count": {"count": reactions}, "comment_count": {"total_count": comments},
            "share_count": {"count": shares}, "permalink_url": f"https://www.facebook.com/brandpage/posts/{pid}"}


PAGE = {"url": "https://www.facebook.com/brandpage", "name": "Brand Page", "role": "configured"}


# ---- Facebook ------------------------------------------------------------------------------------------------------------------------------

def test_a_page_is_named_by_address_handle_or_numeric_id_and_the_same_page_is_never_read_twice():
    assert FB.page_url("brandpage") == "https://www.facebook.com/brandpage"
    assert FB.page_url("https://www.facebook.com/brandpage/?ref=x") == "https://www.facebook.com/brandpage"
    assert FB.page_url("1234567890") == "https://www.facebook.com/1234567890"
    assert FB.page_url("not a page!") == "" and FB.page_url("") == ""
    cfg = {"facebook": {"pages": ["brandpage", "https://www.facebook.com/BrandPage/"]}, "ads": {"pages": ["https://www.facebook.com/other"]}}
    state = {"items": {"x": {"status": "resolved", "name": "Rival", "page_id": "777888999"}, "y": {"status": "unresolved", "name": "Nope"}}}
    pages = FB.pages_for(cfg, state)
    assert [p["url"] for p in pages] == ["https://www.facebook.com/brandpage", "https://www.facebook.com/other", "https://www.facebook.com/777888999"]
    assert [p["role"] for p in pages] == ["configured", "own or followed", "competitor"]
    assert len(FB.pages_for({"facebook": {"pages": [f"page{i}x" for i in range(20)]}})) == FB.MAX_PAGES


def test_counts_are_read_from_numbers_objects_and_short_texts():
    assert FB._count(12) == 12 and FB._count({"count": 5}) == 5 and FB._count({"total_count": "7"}) == 7
    assert FB._count("1.2K") == 1200 and FB._count("3m") == 3000000 and FB._count("1,234") == 1234
    assert FB._count(None) is None and FB._count(True) is None and FB._count("many") is None


def test_a_post_row_carries_its_engagement_page_and_address():
    row = FB.normalize_post(graph_post(), PAGE)
    assert row["item_id"] == "facebook:1001" and row["source"] == "facebook" and row["text"] == "We just restocked the comfort set"
    assert (row["likes"], row["comments"], row["shares"]) == (120, 14, 9)
    assert row["url"] == "https://www.facebook.com/brandpage/posts/1001" and row["found_via"] == "configured"
    apify_item = {"postId": "55", "postUrl": "https://www.facebook.com/brandpage/posts/55", "text": "Gift guide", "likes": 40, "comments": 3, "shares": 1, "pageName": "Brand Page", "time": "2026-11-30T10:00:00.000Z"}
    row = FB.normalize_post(apify_item, PAGE)
    assert row["handle"] == "Brand Page" and row["likes"] == 40 and row["posted_at"] == "2026-11-30T10:00:00.000Z"
    assert FB.normalize_post({"post_id": "9"}, PAGE) is None and FB.normalize_post({"message": {"text": "no id"}}, PAGE) is None and FB.normalize_post("x") is None


def test_posts_are_found_by_shape_anywhere_in_the_pages_data_and_by_links_when_the_data_is_unreadable():
    data = [{"data": {"node": {"timeline": {"edges": [{"node": graph_post("1")}, {"node": {"unrelated": True}}, {"node": graph_post("2", text="Second")}]}}}}]
    found = FB.posts_in_data(data, PAGE)
    assert sorted(found) == ["facebook:1", "facebook:2"]
    links = [{"href": "https://www.facebook.com/brandpage/posts/pfbid02abc?ref=x", "text": "Our story"}, {"href": "https://www.facebook.com/brandpage/about", "text": "About"},
             {"href": "https://www.facebook.com/permalink.php?story_fbid=4242&id=1", "text": "Old"}, {"href": "https://www.facebook.com/reel/777", "text": "Reel"}]
    got = FB.posts_in_links(links, PAGE)
    assert sorted(got) == ["facebook:4242", "facebook:777", "facebook:pfbid02abc"]
    assert got["facebook:pfbid02abc"]["url"] == "https://www.facebook.com/brandpage/posts/pfbid02abc"


def brand(slug="demo"):
    return SimpleNamespace(slug=slug, name="Demo")


def test_the_browser_read_saves_one_record_per_page_with_its_posts_and_a_second_read_adds_nothing(tmp_path):
    store = Store(tmp_path / "data")
    seen = []

    def launcher(url):
        seen.append(url)
        return [graph_post("1"), graph_post("2", text="Another post")], [{"href": "https://www.facebook.com/brandpage/posts/3", "text": "third"}], "Brand Page posts", url
    cfg = {"facebook": {"pages": ["brandpage"]}}
    new, notes = FB.collect_brand(brand(), cfg, None, store, NOW, "r1", state_dict={"cookies": []}, launcher=launcher)
    assert new == 3 and seen == ["https://www.facebook.com/brandpage"]
    records = store.read_collected("demo")
    assert len(records) == 1 and records[0]["source"] == "facebook" and records[0]["via"] == "browser" and len(records[0]["items"]) == 3
    assert any("3 Facebook post(s) read from 1 Page(s), 3 new" in n for n in notes)
    new, _ = FB.collect_brand(brand(), cfg, None, store, NOW, "r2", state_dict={"cookies": []}, launcher=launcher)
    assert new == 0 and len(store.read_collected("demo")) == 2                                   # the same posts are not new: counted 0 (the record is the visit)


def test_a_session_facebook_does_not_accept_stops_the_run_with_a_plain_line_and_apify_reads_instead(tmp_path):
    store = Store(tmp_path / "data")
    opened = []

    def launcher(url):
        opened.append(url)
        return [], [], "Log in to Facebook", "https://www.facebook.com/login/?next=x"

    class FakeApify:
        def run(self, actor, payload, *, max_items, max_cost_usd, **kw):
            assert actor == "apify/facebook-posts-scraper" and payload["startUrls"][0]["url"].endswith("/brandpage") and payload["resultsLimit"] == FB.PER_PAGE
            return [{"postId": "9", "postUrl": "https://www.facebook.com/brandpage/posts/9", "text": "From the backup", "likes": 5, "pageUrl": "https://www.facebook.com/brandpage"}]
    cfg = {"facebook": {"pages": ["brandpage", "secondpage"]}}
    new, notes = FB.collect_brand(brand(), cfg, None, store, NOW, "r", state_dict={"cookies": []}, apify=FakeApify(), launcher=launcher)
    assert opened == ["https://www.facebook.com/brandpage"]                                      # the second Page was never opened after the login page showed
    assert any("did not accept the stored session" in n and "FACEBOOK_SESSION_B64" in n for n in notes)
    assert new == 1 and store.read_collected("demo")[0]["items"][0]["text"] == "From the backup"
    assert "FACEBOOK_SESSION_B64" not in "".join(notes).replace("FACEBOOK_SESSION_B64 with", "")


def test_without_a_session_or_apify_the_run_says_what_is_missing_and_without_pages_what_to_add(tmp_path):
    store = Store(tmp_path / "data")
    new, notes = FB.collect_brand(brand(), {"facebook": {"pages": ["brandpage"]}}, None, store, NOW, "r")
    assert new == 0 and any("no stored Facebook session" in n for n in notes) and any("no APIFY_TOKEN" in n for n in notes) and any(n.startswith("demo: 0 Facebook post(s)") for n in notes)
    new, notes = FB.collect_brand(brand(), {}, None, store, NOW, "r")
    assert new == 0 and "social.facebook.pages" in notes[0] and store.read_collected("demo") == []


def test_an_apify_failure_is_reported_not_raised(tmp_path):
    class Broken:
        def run(self, *a, **k):
            raise RuntimeError("actor failed: out of credit")
    new, notes = FB.collect_brand(brand(), {"facebook": {"pages": ["brandpage"]}}, None, Store(tmp_path / "d"), NOW, "r", apify=Broken(), backend="apify")
    assert new == 0 and any("Apify could not read the Pages: actor failed" in n for n in notes)


def test_the_research_file_accepts_facebook_pages_and_refuses_unknown_keys():
    cfg = C.parse_collect_config({"social": {"facebook": {"pages": ["brandpage"]}}}, "x")
    assert cfg["facebook"]["pages"] == ["brandpage"]
    with pytest.raises(C.CollectError):
        C.parse_collect_config({"social": {"facebook": {"groups": ["x"]}}}, "x")
    assert C.parse_collect_config({}, "x")["facebook"] == {"pages": []}


def test_facebook_rows_flow_into_the_idea_bank_as_social_posts():
    assert "facebook" in IB.IdeaBankSettings().sources and IB.KINDS["facebook"] == "social post"
    row = FB.normalize_post(graph_post(), PAGE)
    record = {"at": NOW, "source": "facebook", "items": [row]}
    rows = C.collected_rows([record])
    assert rows["facebook:1001"]["source"] == "facebook" and rows["facebook:1001"]["likes"] == 120


def test_the_command_reads_the_brands_pages_end_to_end(tmp_path, capsys):
    brands = tmp_path / "brands"
    shutil.copytree(ROOT / "brands" / "swoveralls", brands / "swoveralls")
    research = brands / "swoveralls" / "research.yaml"
    data = yaml.safe_load(research.read_text(encoding="utf-8")) if research.is_file() else {}
    data.setdefault("social", {})["facebook"] = {"pages": ["swoveralls"]}
    research.write_text(yaml.safe_dump(data), encoding="utf-8")
    store = Store(tmp_path / "data")
    args = SimpleNamespace(brand="swoveralls", brands_dir=str(brands), backend="browser", per_page=5)
    code = FB.run_facebook(args, store, NOW, environ={"FACEBOOK_SESSION_B64": "not base64!"}, apify=None)
    out = capsys.readouterr().out
    assert "FACEBOOK_SESSION_B64 could not be used" in out and "it is not valid base64" in out and "no stored Facebook session" in out
    assert code == 1 and store.read_collected("swoveralls") == []                                   # a bad session is said, nothing is invented
    code = FB.run_facebook(args, store, NOW, environ={}, launcher=lambda url: ([graph_post("7")], [], "ok", url), apify=None)
    assert code == 0 and [i["item_id"] for r in store.read_collected("swoveralls") for i in r["items"]] == ["facebook:7"]


def test_collect_offers_facebook_as_a_default_on_input_with_the_stored_session_and_no_new_secret():
    text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    inputs = wf[True]["workflow_dispatch"]["inputs"] if True in wf else wf["on"]["workflow_dispatch"]["inputs"]
    assert inputs["use_facebook"]["default"] is True
    step = next(s for s in wf["jobs"]["collect"]["steps"] if s.get("id") == "facebook")
    assert step["env"]["FACEBOOK_SESSION_B64"] == "${{ secrets.FACEBOOK_SESSION_B64 }}" and "contentintel facebook" in step["run"]
    assert "use_facebook != false" in step["if"]


# ---- learning ------------------------------------------------------------------------------------------------------------------------------

CSV = ("Ad name,Amount spent (USD),Impressions,Link clicks,Purchases,Purchase conversion value,Angle,Format,Day\n"
       "Ad one,\"1,200.50\",90000,1500,40,3600,proof,video,2026-11-01\n"
       "Ad two,300,30000,250,3,200,comfort,image,2026-11-01\n"
       ",50,100,1,0,0,x,x,2026-11-01\n"
       "Ad three,0,0,0,0,0,gift,image,2026-11-01\n")


def test_an_ads_manager_export_is_read_with_its_own_column_names_and_odd_rows_are_counted_not_guessed():
    rows, skipped = LN.parse_results_csv(CSV)
    assert [r["ad"] for r in rows] == ["Ad one", "Ad two"] and skipped == 2
    assert rows[0]["spend"] == 1200.5 and rows[0]["revenue"] == 3600.0 and rows[0]["angle"] == "proof" and rows[0]["date"] == "2026-11-01"
    assert LN.parse_results_csv("")[0] == [] and LN.parse_results_csv("nothing,here\n1,2\n")[1] == 1


def test_the_same_export_imported_twice_adds_nothing_the_second_time():
    rows, _ = LN.parse_results_csv(CSV)
    both, added = LN.merge_results([], rows)
    assert added == 2
    again, added = LN.merge_results(both, rows)
    assert added == 0 and len(again) == 2


def test_the_memory_calls_winners_and_losers_only_with_enough_spend_and_says_what_a_small_group_still_needs():
    memory = {(m["dimension"], m["name"]): m for m in LN.brand_memory(LN.sample_rows())}
    assert memory[("angle", "proof")]["verdict"] == "winner" and memory[("angle", "comfort")]["verdict"] == "loser"
    assert memory[("angle", "gift")]["verdict"] == "too early" and "60 more spend" in memory[("angle", "gift")]["note"] and "3000 more impressions" in memory[("angle", "gift")]["note"]
    assert memory[("angle", "price")]["verdict"] == "in line"
    lines = LN.memory_lines(list(memory.values()))
    assert lines[0].startswith("angle 'proof': winner") and lines[-1].endswith("before it can be judged")
    assert LN.brand_memory([]) == []


def test_an_experiment_needs_its_planned_sample_before_a_winner_and_a_real_gap_after_it():
    plan = LN.plan_experiment("hook test", "proof beats comfort", "purchase rate", ["proof", "comfort"], 0.02, 0.25)
    assert plan["per_arm"] > 5000 and plan["status"] == "planned"
    small = LN.evaluate_experiment(plan, {"proof": (60, 2000), "comfort": (30, 2000)})
    assert small["verdict"] == "needs more data" and "no winner is declared on a small sample" in small["detail"]
    n = plan["per_arm"]
    win = LN.evaluate_experiment(plan, {"proof": (int(n * 0.03), n), "comfort": (int(n * 0.02), n)})
    assert win["verdict"] == "winner" and win["winner"] == "proof" and win["p_value"] < 0.05
    tie = LN.evaluate_experiment(plan, {"proof": (int(n * 0.0201), n), "comfort": (int(n * 0.02), n)})
    assert tie["verdict"] == "no difference yet"
    with pytest.raises(ValueError):
        LN.plan_experiment("x", "h", "m", ["only"], 0.02)
    with pytest.raises(ValueError):
        LN.plan_experiment("x", "h", "m", ["a", "b"], 0)


def test_an_ad_is_matched_to_its_public_post_on_the_same_page_and_the_coverage_and_both_limits_are_stated():
    ads = [{"item_id": "meta_ads:1", "handle": "Brand Page", "page_id": "11", "text": "New comfort set is here. Shop now!", "url": ""},
           {"item_id": "meta_ads:2", "handle": "Brand Page", "page_id": "11", "text": "A dark offer only an ad ever showed", "url": ""},
           {"item_id": "meta_ads:3", "handle": "Rival", "page_id": "22", "text": "New comfort set is here. Shop now!", "url": ""}]
    posts = [{"item_id": "facebook:9", "handle": "Brand Page", "page_id": "11", "text": "New comfort set is here! Shop now", "url": "u", "likes": 90, "comments": 4, "shares": 2}]
    matches, cov = LN.match_ads_to_posts(ads, posts)
    assert [m["ad"] for m in matches] == ["meta_ads:1"] and matches[0]["reactions"] == 90          # the Rival's identical words are not matched across Pages
    assert cov == {"ads": 3, "matched": 1, "share": 0.33}
    lines, _m, _c = LN.engagement_report(ads, posts, own_handles=["brand page"])
    assert lines[0].startswith("Public engagement matched to 1 of 3 ad(s) (33% coverage); a proxy only.")
    assert any("PROXY for resonance" in line and "not for conversion" in line for line in lines) and any("dark post" in line for line in lines)
    assert any(line.startswith("own post facebook:9: 90 reactions, 4 comments, 2 shares") for line in lines)
    by_link = LN.match_ads_to_posts([{"item_id": "a", "url": "same", "text": ""}], [{"item_id": "p", "url": "same", "text": ""}])[0]
    assert by_link[0]["score"] == 1.0
    assert LN.match_ads_to_posts([], posts)[1] == {"ads": 0, "matched": 0, "share": 0.0}


def test_the_learn_command_imports_remembers_and_runs_on_sample_data(tmp_path, capsys, monkeypatch):
    store = Store(tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "imports").mkdir()
    (tmp_path / "imports" / "demo-ad-results.csv").write_text(CSV, encoding="utf-8")
    args = SimpleNamespace(action="memory", brand="demo", file="")
    assert LN.run_learn(args, store, NOW) == 0 and "nothing has been learned" in capsys.readouterr().out
    args.action = "import"
    assert LN.run_learn(args, store, NOW) == 0 and "2 new; the store holds 2" in capsys.readouterr().out
    assert LN.run_learn(args, store, NOW) == 0 and "0 new; the store holds 2" in capsys.readouterr().out
    args.action = "memory"
    assert LN.run_learn(args, store, NOW) == 0 and "demo: angle" in capsys.readouterr().out
    assert LN.run_learn(SimpleNamespace(action="sample", brand="", file=""), store, NOW) == 0
    assert "experiment verdict: needs more data" in capsys.readouterr().out
    assert LN.run_learn(SimpleNamespace(action="import", brand="", file=""), store, NOW) == 1
    assert LN.run_learn(SimpleNamespace(action="import", brand="demo", file="missing.csv"), store, NOW) == 1 and "no results export" in capsys.readouterr().out
    store.append_collected("demo", {"at": NOW, "source": "facebook", "items": [{"item_id": "facebook:9", "source": "facebook", "handle": "H", "text": "Same words here", "likes": 5}]})
    store.append_collected("demo", {"at": NOW, "source": "meta_ads", "items": [{"item_id": "meta_ads:1", "source": "meta_ads", "handle": "H", "text": "Same words here"}]})
    assert LN.run_learn(SimpleNamespace(action="engagement", brand="demo", file=""), store, NOW) == 0
    assert "matched to 1 of 1 ad(s)" in capsys.readouterr().out


# ---- Observatory findings in the Idea Bank -------------------------------------------------------------------------------------------------

def seeded_store(tmp_path):
    from contentintel.observatory import report
    from contentintel.observatory.snapshots import SnapshotStore
    store = Store(tmp_path / "data")
    store.dir("demo")
    report.write_discovery(store, "demo", {"candidates": [
        {"key": "rivalco", "name": "Rival Overalls Co", "domain": "rivalco.com", "status": "monitoring", "score": 80, "reasons": ["sells overalls", "ran 6 ads"], "first_seen": NOW},
        {"key": "tiny", "name": "Tiny Weak", "domain": "tiny.com", "status": "weak", "score": 5, "reasons": [], "first_seen": NOW}]}, NOW)
    report.write_brand_sites(store, "demo", [{"id": "rival-site", "name": "Rival Site", "domain": "rival.example"}], NOW)
    snaps = SnapshotStore(tmp_path / "data")
    snaps.append_events("rival-site", [
        {"event_id": "e1", "at": "2026-12-01T09:00:00Z", "severity": "major", "type": "new_product", "summary": "Launched a corduroy overalls range", "subject": {"url": "https://rival.example/products/cord"}},
        {"event_id": "e2", "at": "2026-12-01T09:05:00Z", "severity": "notable", "type": "price_change", "summary": "Quarterly stock-market newsletter published", "subject": {"url": "https://rival.example/blog/q"}},
        {"event_id": "e3", "at": "2026-12-01T09:06:00Z", "severity": "minor", "type": "title_change", "summary": "Tweaked a title", "subject": {}},
        {"event_id": "e4", "at": "2026-12-01T09:07:00Z", "severity": "major", "type": "baseline_recorded", "summary": "Baseline", "subject": {}}])
    return store, snaps


def lane_ok(item, terms):
    return any(t in f"{item.get('title', '')} {item.get('summary', '')}".lower() for t in terms)


def test_observatory_findings_are_listed_without_weak_candidates_minor_changes_or_baselines(tmp_path):
    store, snaps = seeded_store(tmp_path)
    items = OI.items_for(store, "demo", snaps, NOW)
    assert sorted(i["key"] for i in items) == ["candidate:rivalco", "event:e1", "event:e2"]
    assert next(i for i in items if i["key"] == "event:e1")["url"] == "https://rival.example/products/cord"


def test_a_finding_sharing_a_brand_word_is_priority_the_rest_are_judged_by_the_pool_and_a_no_is_dropped(tmp_path):
    store, snaps = seeded_store(tmp_path)
    asked = []

    class Judge:
        def json_task(self, system, user, max_tokens=None):
            asked.append(user)
            return {"verdicts": [{"i": 0, "could_help": False}]}
    added, lines = OI.bring_in(store, brand(), snaps, NOW, "r1", ["overalls"], lane_ok, lambda: Judge())
    assert added == 2 and len(asked) == 1 and "stock-market newsletter" in asked[0] and "overalls" not in asked[0].split("Topics:")[1]
    rows = [i for rec in store.read_collected("demo") for i in rec["items"]]
    assert sorted(r["item_id"] for r in rows) == ["observatory:candidate-rivalco", "observatory:event-e1"]
    assert {r["found_via"] for r in rows} == {"priority"} and all(r["source"] == "observatory" for r in rows)
    assert "2 priority" in lines[0] and "1 dropped" in lines[0] and "2 new item(s) saved for the Idea Bank" in lines[0]
    again, _ = OI.bring_in(store, brand(), snaps, NOW, "r2", ["overalls"], lane_ok, lambda: Judge())
    assert again == 0 and len(asked) == 1                                                       # the pool's no is remembered: never judged twice, nothing saved twice


def test_a_yes_from_the_pool_lands_in_the_idea_bank_as_an_item(tmp_path):
    store, snaps = seeded_store(tmp_path)

    class Yes:
        def json_task(self, system, user, max_tokens=None):
            return {"verdicts": [{"i": 0, "could_help": True}]}
    added, _ = OI.bring_in(store, brand(), snaps, NOW, "r", ["overalls"], lane_ok, lambda: Yes())
    assert added == 3
    rows = C.collected_rows(store.read_collected("demo"))
    assert {r["details"].rsplit("; ", 1)[1].rstrip(")") for r in rows.values()} == {"priority", "judged"}
    settings = IB.IdeaBankSettings()
    bank = IB.normalise_bank(store.read_ideabank("demo"))
    new = IB.intake_collected(bank, store.read_collected("demo"), settings, NOW)
    assert len(new) == 3 and all(bank["items"][i]["platform"] == "observatory" and bank["items"][i]["kind"] == "competitor finding" for i in new)


def test_without_a_pool_model_the_unjudged_finding_waits_and_is_not_assumed_useful(tmp_path):
    store, snaps = seeded_store(tmp_path)
    added, lines = OI.bring_in(store, brand(), snaps, NOW, "r", ["overalls"], lane_ok, lambda: None)
    assert added == 2 and "1 left for the next run" in lines[0] and "no pool model is available" in lines[0]


def test_nothing_found_is_said_plainly(tmp_path):
    from contentintel.observatory.snapshots import SnapshotStore
    store = Store(tmp_path / "data")
    added, lines = OI.bring_in(store, brand(), SnapshotStore(tmp_path / "data"), NOW, "r", ["x"], lane_ok, lambda: None)
    assert added == 0 and "nothing new to bring in" in lines[0]


def test_collect_brings_observatory_findings_before_the_idea_bank_step():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8"))
    ids = [s.get("id") for s in wf["jobs"]["collect"]["steps"]]
    assert ids.index("observatoryideas") < ids.index("ideabank") and ids.index("facebook") < ids.index("ideabank")
    step = next(s for s in wf["jobs"]["collect"]["steps"] if s.get("id") == "observatoryideas")
    assert "contentintel observatory-ideas" in step["run"]


# ---- Footage cookies (item 46) -------------------------------------------------------------------------------------------------------------

def test_footage_hands_yt_dlp_the_session_the_collectors_get_in_with_one_capture_per_site():
    import json
    from contentintel import cli
    login = json.dumps([{"name": "sessionid", "value": "LOGIN-ID", "domain": ".instagram.com", "path": "/"}])
    old = json.dumps([{"name": "sessionid", "value": "OLD-ID", "domain": ".instagram.com", "path": "/"}])
    tt = json.dumps([{"name": "sessionid", "value": "TT-ID", "domain": ".tiktok.com", "path": "/"}])
    texts, notes = cli.footage_cookie_texts({"INSTAGRAM_LOGIN_SESSION": login, "INSTAGRAM_COOKIES": old, "TIKTOK_COOKIES": tt, "YOUTUBE_COOKIES": "yt"})
    assert "LOGIN-ID" in texts[0] and "OLD-ID" not in texts[0] and texts[1] == tt and texts[2] == "yt"
    line = next(n for n in notes if n.startswith("instagram cookies"))
    assert "INSTAGRAM_LOGIN_SESSION" in line and "INSTAGRAM_COOKIES not used: one capture per site" in line and "LOGIN-ID" not in "".join(notes)
    texts, notes = cli.footage_cookie_texts({"INSTAGRAM_COOKIES": old})
    assert texts[0] == old and "instagram cookies for yt-dlp: INSTAGRAM_COOKIES" in notes[0] and "tiktok: no cookies are set" in notes[1]
    texts, notes = cli.footage_cookie_texts({"INSTAGRAM_LOGIN_SESSION": "garbage", "INSTAGRAM_COOKIES": old})
    assert texts[0] == old and any("INSTAGRAM_LOGIN_SESSION is set but" in n for n in notes)
    texts, notes = cli.footage_cookie_texts({})
    assert texts == ["", "", ""] and all("no cookies are set" in n for n in notes)


def test_the_footage_workflow_passes_the_login_session_and_uses_the_newest_yt_dlp():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "footage.yml").read_text(encoding="utf-8"))
    steps = next(iter(wf["jobs"].values()))["steps"]
    run = next(s for s in steps if s.get("name") == "Run it")
    assert run["env"]["INSTAGRAM_LOGIN_SESSION"] == "${{ secrets.INSTAGRAM_LOGIN_SESSION }}" and run["env"]["INSTAGRAM_SESSION_B64"] == "${{ secrets.INSTAGRAM_SESSION_B64 }}"
    assert any("pip install --upgrade yt-dlp" in str(s.get("run", "")) for s in steps)


# ---- Trend velocity (item 10) --------------------------------------------------------------------------------------------------------------

def test_events_are_counted_per_week_from_the_first_event_to_now():
    from contentintel import velocity as V
    times = ["2026-11-02T00:00:00Z", "2026-11-20T00:00:00Z", "2026-11-21T00:00:00Z", "2026-12-01T00:00:00Z", "2027-01-01T00:00:00Z", "junk"]
    counts = V.weekly_counts(times, "2026-12-02T00:00:00Z")
    assert sum(counts) == 4 and len(counts) == 5 and counts[-1] == 1 and counts[0] == 1             # a future event and a junk date are not counted
    assert V.weekly_counts([], NOW) == []


def test_a_short_history_gives_a_neutral_score_and_says_how_many_weeks_it_rests_on():
    from contentintel import velocity as V
    r = V.reading([1, 2, 3])
    assert r["enough"] is False and r["score"] == 0.5 and r["velocity"] is None and "only 3 week(s) of history: 4 are needed" in r["note"]
    assert V.reading([])["score"] == 0.5


def test_a_speeding_up_steady_and_fading_series_are_told_apart():
    from contentintel import velocity as V
    up, steady, down = V.reading([1, 1, 2, 4, 6, 9]), V.reading([3, 3, 3, 3, 3, 3]), V.reading([9, 6, 4, 2, 1, 0])
    assert up["direction"] == "speeding up" and up["score"] > 0.7 and up["velocity"] > 0
    assert steady["direction"] == "steady" and steady["score"] == 0.5 and steady["velocity"] == 0
    assert down["direction"] == "slowing down" and down["score"] < 0.3 and down["velocity"] < 0
    assert V.reading([0, 0, 0, 0])["momentum"] == 1.0                                                # a quiet series is steady, not a division by zero


def test_the_velocity_command_reads_the_observatory_history_and_saves_it(tmp_path, capsys):
    from contentintel import velocity as V
    store, snaps = seeded_store(tmp_path)
    args = SimpleNamespace(brand="demo", brands_dir=str(ROOT / "brands"), data_dir=str(tmp_path / "data"))
    shutil.copytree(ROOT / "brands" / "swoveralls", tmp_path / "brands" / "demo")
    args.brands_dir = str(tmp_path / "brands")
    assert V.run_velocity(args, store, "2026-12-02T00:00:00Z") == 0
    out = capsys.readouterr().out
    assert "demo: only 1 week(s) of history" in out and "Rival Site: only 1 week(s) of history" in out
    saved = store.read_extra("demo", "velocity")
    assert saved["combined"]["weeks"] == 1 and saved["combined"]["score"] == 0.5
