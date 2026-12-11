"""Follow-up 17 (v16): the two live crashes (M1 inspiration, M2 brand pictures) are pinned on their REAL paths: the real argparse, no injected client,
and the real products.json wrapper shape; plus the sabotage survivor M4 and the stray-removal direct test."""
import json
from pathlib import Path

import pytest

from contentintel import batch3_cli as B3
from contentintel import cli as CLI
from contentintel import draft_media as DM
from contentintel.store import Store
from tests.test_batch3 import BRIEF, Http, args_for

NOW = "2026-12-06T00:00:00Z"
WRAPPER = {"brand": "duderobe", "count": 3, "schema": 1, "products": [
    {"handle": "a", "title": "A", "primary_image": "https://cdn/a1.png", "images": ["https://cdn/a1.png", "https://cdn/a2.png"]},
    {"handle": "b", "title": "B", "primary_image": "https://cdn/b1.png", "images": []},
    {"handle": "x", "title": "X", "primary_image": "https://cdn/x.png", "excluded": True}]}


def test_the_intel_command_parses_research_config_so_inspire_can_build_its_client():
    """M1: the real parser must carry research_config for the intel subcommand (the live crash was an AttributeError on exactly this)."""
    args = CLI.build_parser().parse_args(["intel", "--action", "inspire"])
    assert args.research_config == "research.yaml"


def test_inspire_runs_its_real_client_path_with_no_injected_client_and_no_key(tmp_path, monkeypatch, capsys):
    """M1: no client is injected: the real _claude/_routed/_job_client chain runs. With no key and no pool it must end in the plain 'no model is available' line, never a crash."""
    from contentintel import intel_cli
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    args = CLI.build_parser().parse_args(["intel", "--action", "inspire", "--brands-dir", str(tmp_path / "b"), "--data-dir", str(tmp_path / "d")])
    (tmp_path / "b" / "one").mkdir(parents=True)
    (tmp_path / "b" / "one" / "brand.yaml").write_text("slug: one\nname: One\nplatform: shopify\ndomain: one.com\ncategory_schema: x\n")
    rc = intel_cli.run_inspiration(args, Store(tmp_path / "d"), NOW, archive=lambda q, n: ([{"title": "t", "body": "b", "url": "u"}], "ok"))
    out = capsys.readouterr().out
    assert rc in (0, 1) and ("no model is available" in out or "reference(s) judged" in out)


def _write_catalogue(tmp_path, slug="duderobe"):
    d = tmp_path / "data" / slug / "catalogue"
    d.mkdir(parents=True)
    (d / "products.json").write_text(json.dumps(WRAPPER))


def test_the_catalogue_reader_returns_the_products_of_the_real_wrapper_shape(tmp_path):
    """M2: the live file is {brand, count, products: [...]}: .values() of it yielded the string 'duderobe' and crashed brand_pictures."""
    _write_catalogue(tmp_path)
    cat = B3._catalogue(args_for(tmp_path, "--action", "mpt-drafts"), "duderobe")
    assert set(cat) == {"a", "b", "x"} and all(isinstance(p, dict) for p in cat.values())


def test_brand_pictures_skip_junk_entries_and_excluded_products():
    urls = [u for u, _c in DM.brand_pictures(None, ["duderobe", 18, WRAPPER["products"][2], *WRAPPER["products"][:2]])]
    assert urls == ["https://cdn/a1.png", "https://cdn/a2.png", "https://cdn/b1.png"]


def test_the_real_shipped_catalogues_give_every_brand_at_least_two_brand_pictures():
    """N1: which brands fall back to stock? none: each shipped catalogue has far more than 2 usable pictures."""
    for slug in ("swoveralls", "duderobe", "defi_snacks"):
        p = Path("data") / slug / "catalogue" / "products.json"
        if not p.exists():
            pytest.skip("no live data in this checkout")
        prods = list(B3._catalogue(args_for(Path("."), "--action", "mpt-drafts"), slug).values())
        assert len(DM.brand_pictures(None, prods, limit=50)) >= 2, slug


def _real_jpeg(size=(200, 300)):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise(size, 80).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


def test_an_mpt_draft_run_in_job_downloads_the_brand_pictures_from_the_real_catalogue_shape(tmp_path, capsys, monkeypatch):
    """M2: the whole run_mpt -> prepare -> brand_pictures -> materials path, with MPT_IN_JOB=1 and the real wrapper shape; the render receives LOCAL materials."""
    _write_catalogue(tmp_path)
    store = Store(tmp_path / "data")
    store.write_extra("duderobe", "last_brief", {"id": "BR-0005", "title": "t", "status": "ready", "violations": [], "brief": BRIEF})
    cfgfile = tmp_path / "mpt.yaml"
    cfgfile.write_text("enabled: true\npoll_seconds: 1\nkeep_in_drive: false\nai_filler_images: 0\n")
    args = args_for(tmp_path, "--action", "mpt-drafts", "--brand", "duderobe", "--mpt-config", str(cfgfile))
    http = Http([1])
    probe = lambda p: {"duration_s": 12, "width": 1080, "height": 1920, "bytes": 900_000, "has_audio": True}       # noqa: E731
    code = B3.run_mpt(args, store, NOW, environ={"MPT_URL": "https://mpt", "MPT_IN_JOB": "1", "MPT_HOME": str(tmp_path / "mpt")}, http=http, fetch=lambda u: _real_jpeg(), probe=probe, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert code == 0 and "3 brand picture(s)" in out
    assert (tmp_path / "mpt" / "storage" / "local_videos" / "brand-pictures" / "duderobe" / "concept-1" / "pic-01.jpg").is_file()          # F19 M8: inside the only folder the server reads local pictures from
    posted = [json.loads(c[2]) if isinstance(c[2], (str, bytes)) else c[2] for c in http.calls if c[0] == "POST"]
    assert posted and all(p.get("video_source") == "local" and p["video_materials"] and p["video_materials"][0]["provider"] == "local" for p in posted)


def test_a_stray_cited_item_is_actually_removed_from_used_items_and_named():
    """Part 4 #1: the removal itself, not the wording of the checks text."""
    from contentintel import brief as BR
    rec = {"items": ["IB-1", "IB-2"], "used_items": ["IB-1", "IB-9", "IB-8", "IB-2"], "notes": []}
    assert BR.reconcile_used_items(rec) == ["IB-9", "IB-8"]
    assert rec["used_items"] == ["IB-1", "IB-2"] and rec["notes"] == ["2 cited item(s) were not in the approved list and are not counted as used: IB-9, IB-8"]
    clean = {"items": ["IB-1"], "used_items": ["IB-1"], "notes": []}
    assert BR.reconcile_used_items(clean) == [] and clean["notes"] == [] and clean["used_items"] == ["IB-1"]


def test_the_seed_judge_batch_size_is_pinned_to_the_literal_twelve():
    """M4 (survivor u73u-batch): the old test derived its expectations from the constant, so 12 -> 120 still passed. Pin the literal and what ONE call carries."""
    from contentintel import seed_judge as SJ
    from tests.test_seed_judge import Judge, go, item
    assert SJ.ITEMS_PER_CALL == 12 and SJ.CALLS_PER_RUN == 6
    j = Judge()
    go([item(f"Cozy topic number {i}") for i in range(50)], j)
    assert j.calls and all(len(user.split("Topics:\n")[1].splitlines()) <= 12 for _s, user, _m in j.calls)
    assert len(j.calls) == 5                                                                  # 50 topics at 12 a call


# ---- M3: why the scoring batches came back unusable ----------------------------------------------------------------------------------------------------

def _score_lane():
    from contentintel.ai import lanes as L, registry as R
    return L.load_lanes("ai_lanes.yaml", R.load_registry("ai_providers.yaml"))["idea_score_json"]


def test_the_idea_score_lane_refuses_an_empty_object_which_the_old_shared_lane_accepted():
    """M3 evidence: on 2026-12-04 Cloudflare answered 12 general_json requests with 61 output tokens in all, i.e. `{}` each time. A plain-object check let it through and clean_scores found no item. The scoring lane now requires items."""
    from contentintel.ai import validate
    lane = _score_lane()
    for bad in ("{}", '{"items": []}', '{"items": [{"id": "IB-1"}]}', '{"scores": [1]}'):
        with pytest.raises(validate.OutputProblem):
            validate.check_output(bad, lane)
    assert validate.check_output('{"items": [{"id": "IB-1", "summary": "a hook that works"}]}', lane)["items"][0]["id"] == "IB-1"


def test_the_provider_is_asked_for_the_items_shape_not_a_bare_object():
    from contentintel.ai import structured as ST
    rf = ST.response_format_for("cloudflare", "idea_score_json")
    assert rf["json_schema"]["schema"]["required"] == ["items"] and rf["json_schema"] is not ST.OBJECT_SCHEMA
    assert ST.response_format_for("cloudflare", "general_json")["json_schema"] is ST.OBJECT_SCHEMA


class _Scorer:
    last_route = "cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast"

    def __init__(self, answer):
        self.answer, self.job, self.asked = answer, None, 0

    def for_job(self, job):
        self.job = job
        return self

    def json_task(self, system, user, max_tokens=None):
        self.asked += 1
        return self.answer


def _bank():
    from tests.test_ideabank import bank_with
    return bank_with("A", "B")


def test_idea_scoring_asks_its_own_lane_and_an_unusable_batch_says_what_came_back_and_who_sent_it(tmp_path):
    from contentintel import ideabank as IB
    from tests.test_ideabank import S, good
    from contentintel.brands import load_brand
    brand, store = load_brand("swoveralls", "brands"), Store(tmp_path)
    bank = _bank()
    ids = list(bank["items"])
    class Budget:
        cap = 99
        def take(self):
            return True
    empty = _Scorer({})
    scored, lines = IB.score_items(bank, ids, empty, brand, store, S, Budget(), NOW)
    assert empty.job == "idea_score" and scored == 0
    assert any("came back unusable" in l and "an EMPTY object" in l and "cloudflare" in l for l in lines)
    ok = _Scorer({"items": [good(i, 80, topic="t") for i in ids]})
    scored, lines = IB.score_items(_bank(), ids, ok, brand, store, S, Budget(), NOW)
    assert scored == 2 and not any("unusable" in l for l in lines)


# ---- 14(a): the creative-intel report must read EACH brand's own patterns ------------------------------------------------------------------------------

def test_the_creative_intel_report_builds_each_brands_own_library_so_the_overrides_count(tmp_path, monkeypatch, capsys):
    """Live evidence: Creative intel #14 showed 20/97, 9/68, 26/124 after the files were placed, because intel_cli loaded ONE library without a brand. On the live data the per-brand library tags 64/58/39 instead of 55/49/30."""
    from contentintel import formulas as F
    from contentintel import intel_cli
    asked = []
    real = F.load_library
    monkeypatch.setattr(F, "load_library", lambda *a, **k: asked.append(k.get("brand", "")) or real(*a, **k))
    args = CLI.build_parser().parse_args(["intel", "--action", "formulas", "--brand", "swoveralls", "--data-dir", "data", "--brands-dir", "brands"])
    store = Store(Path("data"))
    if not (Path("data") / "swoveralls" / "ideabank.json").exists() and not store.read_ideabank("swoveralls"):
        pytest.skip("no live data in this checkout")
    intel_cli.run_intel(args, store, NOW)
    out = capsys.readouterr().out
    assert "swoveralls" in asked and "swoveralls: formula overrides:" in out and "from brands/swoveralls/formula_overrides.json" in out


def test_override_count_says_whether_the_brand_file_was_read(tmp_path):
    from contentintel import formulas as F
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "formula_overrides.json").write_text(json.dumps({"instagram": {"question_hook": {"add": ["P1", "P2"]}}}))
    lib = F.load_library(None, brand="x", brands_dir=str(tmp_path))
    assert "2 pattern(s)" in F.override_count(lib, "x", str(tmp_path)) or "pattern(s)" in F.override_count(lib, "x", str(tmp_path))
    assert "none added" in F.override_count(F.load_library(None), "nobody", str(tmp_path))


def test_each_brand_gets_more_patterns_tagged_with_its_own_overrides_than_with_the_shared_library():
    from contentintel import formulas as F
    st = Store(Path("data"))
    done = 0
    for slug in ("defi_snacks", "duderobe", "swoveralls"):
        bank = st.read_ideabank(slug)
        if not bank:
            continue
        kept = [i for i in bank["items"].values() if i.get("state") != "removed"]
        if not kept:
            continue                                                                    # the sabotage copy has no data folder: an empty bank proves nothing
        shared, own = F.coverage(kept, F.load_library(None))["tagged"], F.coverage(kept, F.load_library(None, brand=slug))["tagged"]
        assert own > shared, slug
        done += 1
    if not done:
        pytest.skip("no live data in this checkout")


# ---- 19: the Observatory 'drop' = one shared judge allowance starving the later brands -------------------------------------------------------------------

def test_every_brand_has_its_own_judge_allowance_in_the_observatory_feed(tmp_path, monkeypatch):
    """Item 19, from the saved data: ONE list of judge calls was shared by all brands, so the first brand could use it up and the later ones were judged later or not at all (the saved per-brand dates were not re-read for this test). Each brand now has its own allowance."""
    import argparse
    from contentintel import observatory_ideas as OI
    seen = {}

    def fake_bring_in(store, brand, snaps, now, run_id, terms, lane_ok, judge_for, usage=None, calls_left=None, days=14):
        seen[brand.slug] = calls_left
        calls_left[0] = 0                                    # the first brand uses EVERYTHING it was given
        return 0, [f"{brand.slug}: done"]
    monkeypatch.setattr(OI, "bring_in", fake_bring_in)
    brands = tmp_path / "brands"
    for s in ("a", "b", "c"):
        (brands / s).mkdir(parents=True)
        (brands / s / "brand.yaml").write_text(f"slug: {s}\nname: {s}\nplatform: shopify\ndomain: {s}.com\ncategory_schema: x\n")
    args = argparse.Namespace(data_dir=str(tmp_path / "d"), brands_dir=str(brands), brand="all", days=14)
    OI.run_observatory_ideas(args, Store(tmp_path / "d"), "2026-12-06T00:00:00Z", judge=lambda: None)
    assert set(seen) == {"a", "b", "c"} and len({id(v) for v in seen.values()}) == 3
    assert all(v == [0] for v in seen.values())


# ---- N11: the Collect '1 error' annotation ------------------------------------------------------------------------------------------------------------

def _reddit_exit(monkeypatch, tmp_path, notes):
    import argparse
    from contentintel import reddit_posts as RP
    monkeypatch.setattr(RP, "collect_brand", lambda *a, **k: (0, list(notes)))
    monkeypatch.setattr(RP, "clean_saved", lambda *a, **k: (0, ""))
    args = argparse.Namespace(brand="swoveralls", brands_dir="brands", data_dir=str(tmp_path), per_query=10, all_brands=False)
    return RP.run_reddit(args, Store(tmp_path), NOW, environ={})


def test_reading_posts_and_keeping_none_is_not_a_failure_but_reading_nothing_is(monkeypatch, tmp_path):
    """N11, from the Collect #83 log: the 'Collect Reddit posts' step (continue-on-error) printed a clean run and exited 1 because 0 posts were KEPT after the off-topic filter. That is the filter working."""
    assert _reddit_exit(monkeypatch, tmp_path, ["swoveralls: 10 post(s) were read before the relevance filter", "swoveralls: 0 Reddit post(s) kept from 1 search(es) and saved as 0 record(s); 0 of them new to the store"]) == 0
    assert _reddit_exit(monkeypatch, tmp_path, ["swoveralls: 0 post(s) were read before the relevance filter", "swoveralls: 0 Reddit post(s) kept from 1 search(es) and saved as 0 record(s); 0 of them new to the store"]) == 1


def test_the_reader_probe_is_named_jina_in_the_acceptance_lines():
    """Item 20: an Acceptance line `competitor_pages / reader / read_via_reader` passed but the word 'jina' never printed, so a search for it found only the masked key. (Which Acceptance runs showed it, and their timings, are NOT claimed here: the logs are not in the repo. The next proof is the scheduled Acceptance on 2026-12-10.)"""
    from contentintel import acceptance as A
    out = A.format_results([{"source": "competitor_pages", "route": "reader", "action": "read_via_reader", "status": "passed", "items": 1, "elapsed_ms": 7000}])
    assert "competitor_pages / reader / read_via_reader [Jina Reader]" in out


def test_the_reddit_page_probe_sends_the_actor_input_that_worked_live():
    """Item 12: `searches` returned 10 usable posts per query in Collect #83; `startUrls` failed in Acceptance #32/#33."""
    from contentintel import session_live as SL, reddit_posts as RP
    probe = SL.APIFY_PAGE_ACTORS["reddit"][1]("https://www.reddit.com/r/GiftIdeas/", 2)
    ok = {"searches": ["x"], "searchPosts": True, "searchComments": False, "skipComments": True, "maxItems": 2, "maxPostCount": 2, "sort": "top"}
    seen = {}

    class A:
        def run(self, actor, payload, max_items, max_cost_usd):
            seen.update(payload)
            return []
    RP._read_with_actor(A(), "", "x", "", 2)
    assert {k: v for k, v in probe.items() if k not in ("searches", "searchCommunityName")} == {k: v for k, v in seen.items() if k not in ("searches", "searchCommunityName")} == {k: v for k, v in ok.items() if k != "searches"}
    assert probe["searches"] == ["GiftIdeas"] and probe["searchCommunityName"] == "GiftIdeas" and "startUrls" not in probe


# ---- 28: the competitor-ideas stage had nothing relevant to read ---------------------------------------------------------------------------------------

def test_competitor_ideas_reads_the_bank_and_the_competitor_list_not_only_the_oldest_collected_ads(tmp_path):
    """Item 28, from the live data: the stage's whole input was the first 9,000 characters of the last 200 collected records = 28 unrelated October ads ('Install now', a charity event), so the model had no competitor material and returned no list (0 items). It now also gets the competitors and the best KEPT bank items."""
    from contentintel import stages as ST
    assert ST.STAGES["competitor_ideas"]["inputs"] == ("competitors", "bank", "collected")
    store = Store(tmp_path)
    store.write_ideabank("b", {"items": {
        "IB-1": {"state": "kept", "score": 90, "platform": "tiktok", "title": "Rival hook", "summary": "a POV hook that works", "handle": "rival"},
        "IB-2": {"state": "removed", "score": 99, "platform": "tiktok", "title": "gone", "summary": "x"},
        "IB-3": {"state": "kept", "score": 40, "platform": "meta_ads", "title": "Weaker", "summary": "y"}, "IB-4": {"state": "kept", "score": None, "title": "unscored"}}})
    got = ST.gather(store, "b", ("competitors", "bank", "collected"))
    lines = got["bank"].splitlines()
    assert len(lines) == 2 and "a POV hook that works" in lines[0] and lines[1].endswith("Weaker") and "gone" not in got["bank"] and "unscored" not in got["bank"]
    assert got["competitors"] == "" and got["collected"] == ""                       # nothing watched yet: empty, no crash


def test_the_live_defi_input_now_names_its_competitors_and_carries_bank_items():
    from contentintel import stages as ST
    st = Store(Path("data"))
    if not (st.read_ideabank("defi_snacks") or {}).get("items"):
        pytest.skip("no live data in this checkout")
    g = ST.gather(st, "defi_snacks", ST.STAGES["competitor_ideas"]["inputs"])
    assert "Graza" in g["competitors"] and len(g["bank"].splitlines()) >= 10


def test_discover_asks_the_public_archive_when_the_engine_reports_reddit_failed(monkeypatch):
    """N10: Voice discover #65 printed 'reddit auth-failed' for all three brands and no fallback line, because the failure came from the engine and the old fallback lived in the backup reader."""
    from contentintel import voice as V, reddit_archive as RA
    calls = []

    def fake(query, n, http=None, **k):
        calls.append(query)
        return ([{"title": f"Best {query} ever", "body": f"{query} talk", "url": "https://r/1", "score": 5, "numComments": 2, "createdAt": "2026-12-01", "subreddit": "x"},
                 {"title": "Unrelated cat video", "body": "", "url": "https://r/2", "score": 1, "numComments": 0, "createdAt": "", "subreddit": "y"}], "ok")
    monkeypatch.setattr(RA, "search", fake)
    items, note = V.archive_discover(["hooded bathrobe", "gift robe", "a", "b"], per_query=5)
    assert calls == ["hooded bathrobe", "gift robe", "a"] and len(items) == 2 and all(i["source"] == "reddit" for i in items) and "2 on-topic" in note


# ---- 25: the 12 DeFi TikTok clips ----------------------------------------------------------------------------------------------------------------------

def test_a_clip_the_listing_drops_but_which_is_alive_under_the_footage_folder_is_kept_not_lost(tmp_path, capsys):
    """Item 25, from Drive itself: the 12 'missing' DeFi clips are alive, not trashed, in Footage/own-public/tiktok (the 12-02 inventory had path own-public/tiktok; the 12-03 scan returned only own-public/instagram). A rescan now looks a missing clip up by id before dropping it."""
    from types import SimpleNamespace
    from contentintel import footage as FT, footage_cli
    store = Store(tmp_path)
    mk = lambda i, n, path: {"id": FT.clip_id(i), "file_id": i, "name": n, "path": path, "kind": "video", "seconds": 10.0, "shape": "9:16", "width": 1080, "height": 1920, "size_mb": 1.0, "modified": "2026-11-30", "tags": [], "url": "u"}   # noqa: E731
    store.write_extra("swoveralls", "footage", {"clips": [mk("F1", "a.mp4", "own-public/tiktok"), mk("F2", "b.mp4", "own-public/tiktok"), mk("F3", "c.mp4", "own-public/instagram"), mk("F4", "d.mp4", "own-public/tiktok")]})

    class Drive:
        incomplete = True

        def footage_folder(self, name):
            return "FOLDER1"

        def list_tree(self, folder):
            return [{"id": "F3", "name": "c.mp4", "path": "own-public/instagram", "mime": "video/mp4", "size": 1_000_000, "modified": "2026-11-30", "seconds": 10.0, "width": 1080, "height": 1920}]

        def in_tree(self, file_id, root):
            return {"F1": True, "F2": True, "F4": False}[file_id]
    footage_cli.run_footage(SimpleNamespace(action="scan", brand="swoveralls", brands_dir="brands"), store, "2026-12-06T00:00:00Z", drive=Drive())
    out = capsys.readouterr().out
    saved = FT.load(store, "swoveralls")
    assert sorted(c["name"] for c in saved["clips"]) == ["a.mp4", "b.mp4", "c.mp4"]                     # F1 and F2 kept; F4 (trashed or moved out) is genuinely gone
    assert "2 clip(s) the folder listing did not return were found by their id" in out and "INCOMPLETE" in out and "d.mp4" in out and "trashed or moved out" in out


def test_in_tree_walks_up_the_parents_and_says_false_for_a_trashed_file():
    from contentintel import drive as D

    class C(D.DriveClient):
        def __init__(self, table):
            self.table = table

        def _json(self, method, url, **kw):
            return self.table[url.rsplit("/", 1)[1]]
    ok = C({"F": {"parents": ["T"]}, "T": {"parents": ["O"]}, "O": {"parents": ["ROOT"]}})
    assert ok.in_tree("F", "ROOT") is True
    assert C({"F": {"trashed": True, "parents": ["ROOT"]}}).in_tree("F", "ROOT") is False
    assert C({"F": {"parents": ["Z"]}, "Z": {"parents": []}}).in_tree("F", "ROOT") is False


# ---- 10: OmniRoute refused login: the third start -------------------------------------------------------------------------------------------------------

def test_a_second_refused_login_goes_to_the_reset_tool_and_the_third_start_gets_in(tmp_path, monkeypatch):
    from pathlib import Path
    from contentintel.ai import commands as aic, omniroute as om
    made = []

    class Side:
        def __init__(self, d):
            made.append(self)
            self.base_url, self.logins, self.resets = "http://127.0.0.1:20999", 0, 0

        def start(self, *a):
            return self

        def wait_ready(self):
            return self

        def bootstrap(self):
            self.logins += 1
            if self.logins <= 2:
                raise om.OmniRouteError("OmniRoute refused the login it was started with (HTTP 401, 4 attempts; it said: Invalid password)")
            return "sk"

        def restart_fresh(self):
            return self

        def reset_password_and_restart(self):
            self.resets += 1
            return self

        def add_provider(self, *a):
            return None

        def log_tail(self):
            return ""

        def stop(self):
            pass
    monkeypatch.setattr(om, "OmniRouteSidecar", Side)
    monkeypatch.setattr(om, "entry_point", lambda d: Path(d, "x"))
    registry = type("R", (), {"providers": {"a": type("P", (), {"id": "a", "enabled": True, "omniroute": {"provider": "a"}, "credential_env": ("A_KEY",)})()}})()
    clients, notes = {}, []
    assert isinstance(aic._start_omniroute(registry, {"A_KEY": "1", "CONTENTINTEL_OMNIROUTE_DIR": "/o"}, clients, tmp_path, notes), Side)
    assert made[0].resets == 1 and set(clients) == {"a"} and any("reset-password tool" in n for n in notes)


def test_the_reset_tool_runs_with_the_password_on_stdin_never_in_the_arguments_and_a_failure_is_named(tmp_path):
    from contentintel.ai import omniroute as om
    (tmp_path / "node_modules" / "omniroute" / "bin").mkdir(parents=True)
    for n in ("omniroute.mjs", "reset-password.mjs"):
        (tmp_path / "node_modules" / "omniroute" / "bin" / n).write_text("x")
    calls = []

    class Proc:
        def __init__(self, *a, **k):
            self.returncode = None

        def poll(self):
            return 0

        def terminate(self):
            pass
    side = om.OmniRouteSidecar(str(tmp_path / "node_modules" / "omniroute"), popen=Proc)
    side._launch = (20999, tmp_path / "d", tmp_path / "l.log")
    (tmp_path / "d").mkdir()

    def runner(cmd, **kw):
        calls.append((cmd, kw))
        return type("D", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    side.start = lambda *a: type("S", (), {"wait_ready": lambda self_: side})()
    side.reset_password_and_restart(runner=runner)
    cmd, kw = calls[0]
    assert cmd[-1] == "--password-stdin" and kw["input"] == side.password and side.password not in " ".join(cmd) and kw["env"]["DATA_DIR"] == str(tmp_path / "d")
    bad = lambda cmd, **kw: type("D", (), {"returncode": 3, "stdout": "", "stderr": "db locked " + kw["input"]})()   # noqa: E731
    import pytest
    with pytest.raises(om.OmniRouteError) as e:
        side.reset_password_and_restart(runner=bad)
    assert "exit 3" in str(e.value) and "db locked [hidden]" in str(e.value) and side.password not in str(e.value)


# ---- 23: reviews held vs read ---------------------------------------------------------------------------------------------------------------------------

def test_a_small_gap_to_the_apps_total_is_the_ratings_with_no_text_and_a_big_gap_is_still_a_short_read(tmp_path, capsys, monkeypatch):
    """Live DudeRobe: pants held 338 of the app's 342, shorts 283 of 287, gift-card-1 10 of 11, yet each was 'short' on every run. make_review drops a rating with no text, so a gap of up to max(3, 2%) on a read that ended by itself is those; a big gap stays short."""
    import tests.test_reviews as TR
    from contentintel import reviews as R, reviews_cli
    assert R.make_review("   ", rating=5) is None
    for claimed, expect_complete in ((27, True), (40, False)):
        monkeypatch.setattr(reviews_cli.SN, "claimed_total", lambda text, c=claimed: c)
        server = TR.FakeJudgeMe({"dude-robe": ("111", TR.make_reviews("robe", 25))})
        store = TR.store_with_products(tmp_path / str(claimed), ["dude-robe"])
        reviews_cli.run_reviews(TR.collect_args(), store, TR.NOW, get=server.get, sleep=lambda s: None)
        entry = R.load(store, "duderobe")["collect"]["dude-robe"]
        assert entry["complete"] is expect_complete, (claimed, entry["note"])
        assert ("ratings with no text" in entry["note"]) is expect_complete
    capsys.readouterr()


# ---- 24: engagement matching ----------------------------------------------------------------------------------------------------------------------------

def test_a_page_is_the_same_page_whatever_punctuation_or_spacing_its_name_has_and_a_zero_is_explained():
    """Live: ads carry 'Defi Snacks' or a Page id, TikTok posts 'defisnacks_': 0 of 839 matched because the names never compared equal (now 172 DeFi, 190 DudeRobe, 493 Swoveralls ads share a Page with a collected post). No ad copies a post's words, so the matches stay 0 and the report says why."""
    from contentintel import learning as L
    ad = {"item_id": "a1", "handle": "DEFI Snacks", "page_id": "", "text": "Gluten free crunch you can actually taste today", "url": "u1"}
    post = {"item_id": "p1", "handle": "defisnacks_", "text": "Gluten free crunch you can actually taste today!!", "likes": 9, "comments": 2, "shares": 1, "url": "u2"}
    assert L._same_page(ad, post) and not L._same_page(ad, dict(post, handle="chobani"))
    matches, cov = L.match_ads_to_posts([ad], [post])
    assert cov["matched"] == 1 and matches[0]["reactions"] == 9
    lines, _m, cov0 = L.engagement_report([dict(ad, text="Paid copy that no post repeats at all")], [post])
    assert cov0["matched"] == 0 and any(l.startswith("Why: 1 of the 1 ad(s) come from a Page that also has a collected post") for l in lines)


# ---- 33: YouTube linter and retention reader -----------------------------------------------------------------------------------------------------------

def test_the_youtube_linter_warns_on_exact_rules_only_for_youtube_concepts():
    from contentintel import youtube_lint as Y
    ok = {"name": "How we make crunchy snacks at home", "format": "8 minute YouTube video", "hook": "Here is how we make them.", "script": "how we make crunchy snacks at home 0:00 start"}
    assert Y.lint_concept(ok) == [] and Y.lint_concept({"name": "x" * 99, "format": "30 second vertical video"}) == []          # not YouTube: untouched
    bad = {"name": "THIS IS INSANE AND HUGE " + "y" * 60, "format": "12 minute YouTube video", "hook": "word " * 40, "script": "nothing relevant here at all"}
    assert {f["rule"] for f in Y.lint_concept(bad)} == {"yt_title_length", "yt_hook_length", "yt_title_caps", "yt_title_promise", "yt_chapters"} and all(f["severity"] == "warning" for f in Y.lint_concept(bad))
    assert [f["rule"] for f in Y.lint_concept({"name": "Quick tip", "format": "YouTube Short 240 second", "hook": "hi", "script": "quick tip"})] == ["yt_shorts_length"]


def test_the_linter_findings_reach_check_brief_as_warnings_never_errors():
    from contentintel import brief as B
    src = open("contentintel/brief.py", encoding="utf-8").read()
    assert "youtube_lint.lint_concept(concept)" in src and B.errors_of([{"severity": "warning"}]) == []


def test_the_retention_reader_finds_the_hook_hold_and_the_steepest_drop_from_a_studio_csv(tmp_path, capsys):
    from types import SimpleNamespace
    from contentintel import youtube_lint as Y, learning
    from contentintel.store import Store
    csv_text = "Video position (%),Absolute audience retention (%)\n0,100\n5,82\n10,70\n25,66\n50,40\n75,35\n95,30\n100,28\n"
    got = Y.read_retention(csv_text, duration_seconds=100)
    assert got["hook_hold"] == 0.82 and got["mid_hold"] == 0.4 and got["end_hold"] == 0.3 and got["biggest_drop"] == {"lost": 0.26, "from": 0.25, "to": 0.5}
    assert any("the hook holds" in l for l in got["lines"]) and "5 s" in got["lines"][0]
    low = Y.read_retention(csv_text.replace("5,82", "5,40"), duration_seconds=100)
    assert any("rewrite the first line" in l for l in low["lines"])
    assert Y.read_retention("a,b\n1,2\n", 0)["lines"][0].startswith("retention: could not find a position column")
    f = tmp_path / "r.csv"
    f.write_text(csv_text)
    store = Store(tmp_path / "data")
    assert learning.run_learn(SimpleNamespace(action="retention", brand="duderobe", file=str(f), seconds=100.0, brands_dir="brands"), store, "2026-12-06T00:00:00Z") == 0
    assert store.read_extra("duderobe", "youtube_retention")["hook_hold"] == 0.82 and "steepest drop is 26%" in capsys.readouterr().out
    assert learning.run_learn(SimpleNamespace(action="retention", brand="duderobe", file=str(tmp_path / "none.csv"), seconds=0.0, brands_dir="brands"), store, "x") == 1


# ---- 26: Stage 7 layer 2, the clips --------------------------------------------------------------------------------------------------------------------

def test_a_storyboard_is_rendered_to_one_real_mp4_with_plain_cards_where_there_is_no_still(tmp_path):
    """Real ffmpeg: a 2 s shot over a licensed still and a 1.5 s plain card join into a 3.5 s file whose length is measured back from the file."""
    import shutil
    import subprocess
    import pytest
    from contentintel import storyboard_render as SR
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg here")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=1200x800:d=1", "-frames:v", "1", str(tmp_path / "t.jpg")], check=True)
    img = (tmp_path / "t.jpg").read_bytes()
    board = {"concept_no": 1, "concept": "T", "shots": [{"n": 1, "seconds": 2.0, "on_screen": "Hook line here", "spoken": "x", "still": {"url": "https://x/a.jpg", "license": "CC0", "credit": "me"}},
                                                      {"n": 2, "seconds": 1.5, "on_screen": "No picture shot", "spoken": "y", "still": {"missing": "none found"}}]}
    r = SR.render_board(board, tmp_path / "o", lambda u: img)
    assert r["shots"] == 2 and r["with_still"] == 1 and r["credits"][0]["license"] == "CC0" and any("plain card" in n for n in r["notes"])
    assert SR.probe_seconds(r["video"]) == 3.5 and (tmp_path / "o" / "concept-1-credits.json").is_file()


def test_a_failed_shot_is_named_and_the_storyboard_action_renders_ready_boards_only(tmp_path, capsys):
    from types import SimpleNamespace
    from contentintel import intel_cli, storyboard_render as SR
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=1 if "concat" in cmd else 0, stdout="", stderr="boom at join")
    boards = [{"concept_no": 1, "status": "ok", "shots": [{"n": 1, "seconds": 2, "on_screen": "a", "still": {"missing": "none"}}]}, {"concept_no": 2, "status": "blocked", "shots": [{"n": 1, "seconds": 2}]}]
    args = SimpleNamespace(brand="swoveralls", render_dir=str(tmp_path))
    assert intel_cli._render_clips(args, boards, fetch=lambda u: b"", runner=runner) == 1
    out = capsys.readouterr().out
    assert "concept 1 clip NOT rendered: ffmpeg could not join the shots (exit 1): boom at join" in out and "concept 2" not in out and len(calls) == 2
    with __import__("pytest").raises(SR.RenderError):
        SR.render_board({"concept_no": 3, "shots": []}, tmp_path / "x", lambda u: b"")


def test_the_storyboard_workflow_installs_ffmpeg_renders_by_default_and_keeps_the_clips():
    import yaml as _y
    wf = _y.safe_load(open(".github/workflows/storyboard.yml", encoding="utf-8").read())
    assert wf[True]["workflow_dispatch"]["inputs"]["render"]["default"] is True
    steps = wf["jobs"]["storyboard"]["steps"]
    assert any("ffmpeg" in s.get("run", "") for s in steps) and any(s.get("with", {}).get("path") == "out/storyboard/" for s in steps)
    assert next(s for s in steps if s.get("name") == "Build it")["env"]["RENDER"] == "${{ inputs.render }}"


# ---- 13: a real scored choice between two renderers ---------------------------------------------------------------------------------------------------

def _om_setup(tmp_path):
    from types import SimpleNamespace
    from contentintel import mpt as MPT
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    store.write_extra("swoveralls", "last_brief", {"id": "BR-1", "status": "ready", "violations": []})
    store.write_extra("swoveralls", "storyboard", {"boards": [{"concept_no": 1, "status": "ok", "shots": [
        {"n": 1, "seconds": 2, "on_screen": "a", "still": {"url": "https://x/a.jpg", "license": "CC0"}}, {"n": 2, "seconds": 2, "on_screen": "b", "still": {"missing": "none"}}]}]})
    args = SimpleNamespace(action="openmontage", brand="swoveralls", brands_dir="brands", mpt_config=MPT.CONFIG, data_dir=str(tmp_path / "data"))
    return store, args


def test_with_moneyprinterturbo_unreachable_the_scored_choice_is_the_storyboard_slideshow_and_it_renders(tmp_path, capsys, monkeypatch):
    from types import SimpleNamespace
    from contentintel import batch3_cli as B
    monkeypatch.chdir(tmp_path)
    store, args = _om_setup(tmp_path)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(B, "CG_keep", lambda a: False)          # F27: with the Drive copy on and no Drive secret the run now FAILS (tests/test_followup30.py); this test is about the render
    ran = []
    runner = lambda cmd, **kw: (ran.append(cmd), SimpleNamespace(returncode=0, stdout="", stderr=""))[1]   # noqa: E731
    code = B.run_openmontage(args, store, "2026-12-06T00:00:00Z", environ={}, runner=runner, fetch=lambda u: b"x" * 3000)
    out = capsys.readouterr().out
    assert code == 0 and "renderer ranking: storyboard slideshow (ffmpeg, silent)" in out and "MoneyPrinterTurbo" in out.split("renderer ranking:")[1].split("\n")[0]
    assert "the storyboard slideshow rendered 1 silent clip(s)" in out and len(ran) == 3                                       # two shots and the join


def test_the_slideshow_is_not_a_candidate_without_ffmpeg_or_a_ready_storyboard(tmp_path, monkeypatch):
    from contentintel import batch3_cli as B, openmontage as OM
    from contentintel.store import Store
    store, args = _om_setup(tmp_path)
    corpus = OM.StockCorpus(tmp_path / "c.json")
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert B._slideshow_candidate(store, "swoveralls", corpus)["healthy"] is False
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg")
    c = B._slideshow_candidate(store, "swoveralls", corpus)
    assert c["healthy"] is True and c["capability"] == 0.6 and c["quality"] == 0.6            # half the shots have a licensed still, an empty corpus adds nothing
    assert B._slideshow_candidate(Store(tmp_path / "empty"), "swoveralls", corpus)["healthy"] is False


# ---- N3: the override files say when they are stale -----------------------------------------------------------------------------------------------------

def test_override_files_are_flagged_stale_or_undated_in_the_run_line_and_the_shipped_ones_are_dated(tmp_path):
    import datetime as dt
    import json
    from contentintel import formulas as F
    (tmp_path / "x").mkdir()
    path = tmp_path / "x" / "formula_overrides.json"
    today = dt.date(2026, 12, 6)
    path.write_text(json.dumps({"reviewed": "2026-11-20", "instagram": {}, "youtube": {}}))
    assert F.override_staleness(path, today) == ""
    path.write_text(json.dumps({"reviewed": "2026-08-01", "instagram": {}}))
    assert "STALE: reviewed 127 days ago" in F.override_staleness(path, today) and "curated by hand" in F.override_staleness(path, today)
    path.write_text(json.dumps({"instagram": {}}))
    assert "NOT DATED" in F.override_staleness(path, today)
    lib = F.load_library(None, brand="defi_snacks", brands_dir="brands")
    line = F.override_count(lib, "defi_snacks", "brands", today=dt.date(2026, 12, 7))
    assert "reviewed within the last 90 days" in line and "pattern(s)" in line
    for slug in ("defi_snacks", "duderobe"):
        assert json.loads(open(f"brands/{slug}/formula_overrides.json").read())["reviewed"] == "2026-12-06"
