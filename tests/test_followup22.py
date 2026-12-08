"""Follow-up 19 (v18): the live-test findings M6, M8, M10, M11, M12, M13, M14 and the open items that could be built and proved offline:
N6, N7, N9, items 19, 25, 30, 35, the JPEG conversion notes and the reviews sort-order retry."""
import io
from pathlib import Path
from types import SimpleNamespace


from contentintel import apify as AP
from contentintel import bakeoff as BO
from contentintel import draft_media as DM
from contentintel import mpt as MPT
from contentintel import reviews_cli as RC
from contentintel.ai.review import AUTO_PREFIX, ReviewQueue
from contentintel.clip import clip
from contentintel.store import Store


def _img(fmt="JPEG", size=(200, 300)):
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise(size, 80).convert("RGB").save(buf, fmt)
    return buf.getvalue()


# ---- M8: the pictures go where the MPT server will read them ---------------------------------------------------------------------------------------

def test_the_materials_root_is_inside_the_servers_local_videos_folder_and_follows_mpt_home():
    assert MPT.materials_root({}) == Path("/tmp/mpt/storage/local_videos/brand-pictures")
    assert MPT.materials_root({"MPT_HOME": "/work/mpt"}) == Path("/work/mpt/storage/local_videos/brand-pictures")


def test_the_server_log_verdict_says_when_pictures_were_skipped_and_when_none_were():
    bad = "skip unsafe local material: /tmp/x\nskip unsafe local material: /tmp/y\ntask t failed: no valid local video materials\n"
    text = MPT.materials_verdict(bad)
    assert "BRAND PICTURES NOT USED" in text and "skipped 2 picture(s)" in text and "1 task(s) failed" in text and "stock footage" in text
    good = MPT.materials_verdict("INFO all fine\n")
    assert "BRAND PICTURES NOT USED" not in good and "skipped none" in good
    assert "skipped none" in MPT.materials_verdict(None)


def test_the_workflow_sets_mpt_home_for_the_draft_step():
    text = Path(".github/workflows/mpt-job.yml").read_text(encoding="utf-8")
    assert "MPT_HOME: /tmp/mpt" in text


# ---- M6: nothing is cut without saying so ------------------------------------------------------------------------------------------------------------

def test_whole_keeps_short_text_and_says_how_much_of_a_long_one_is_left_out():
    assert MPT.whole("abc", 10) == "abc"
    out = MPT.whole("x" * 50, 10)
    assert out == "x" * 10 + " ... [40 more character(s) not shown]"
    assert len(MPT.whole("y" * 7000)) < 7000 and "more character(s) not shown" in MPT.whole("y" * 7000)
    assert MPT.FULL_RESPONSE == 6000


# ---- JPEG conversion notes ------------------------------------------------------------------------------------------------------------------------

def test_a_webp_is_saved_as_a_real_jpeg_and_the_conversion_is_named_while_a_jpeg_is_left_alone():
    jpg, note = DM._as_real_jpeg(_img("JPEG"))
    assert note == "" and jpg[:2] == b"\xff\xd8"
    out, note = DM._as_real_jpeg(_img("WEBP"))
    assert out[:2] == b"\xff\xd8" and note == "converted from WEBP"


def test_fetch_pictures_lists_the_conversions(tmp_path):
    seen = []
    urls = [("https://cdn/a.webp", "credit a"), ("https://cdn/b.jpg", "credit b")]
    data = {"https://cdn/a.webp": _img("WEBP"), "https://cdn/b.jpg": _img("JPEG")}
    got, notes = DM.fetch_pictures(urls, tmp_path, lambda u: data[u], limit=8, converted=seen)
    assert notes == [] and len(got) == 2 and len(seen) == 1 and "WEBP" in seen[0]
    for path, _credit in got:
        assert Path(path).read_bytes()[:2] == b"\xff\xd8"


# ---- M10: the accounting lines carry the numbers and are not cut ---------------------------------------------------------------------------------

def test_the_review_accounting_line_carries_claimed_total_tolerance_and_browser_checked_and_keeps_a_long_note_whole_to_400():
    note = "stopped: " + "word " * 120
    ledger = [{"handle": "a", "held": 10, "claimed": 30, "read": 10, "pages": 2, "complete": True, "app": "judge.me", "note": note, "claimed_total": 30, "tolerance": 3, "browser_checked": True}]
    text = RC.accounting_lines("swov", ledger)
    assert "[claimed_total=30, browser_checked=True, tolerance=3]" in text
    shown = text.split("app: judge.me (")[1].split(") [claimed_total")[0]
    assert len(shown) <= 401 and shown.endswith("…")
    plain = RC.accounting_lines("swov", [{"handle": "b", "held": 1, "claimed": 1, "read": 1, "pages": 1, "complete": True, "app": "okendo", "note": ""}])
    assert "[claimed_total=1, browser_checked=False, tolerance=0]" in plain


def test_the_review_sort_orders_and_page_ceiling_are_pinned():
    assert RC.SORT_ORDERS == ("lowest_rating", "highest_rating", "oldest") and RC.MAX_SORT_PAGES == 110


# ---- M11: a decided item's reason says what decided it --------------------------------------------------------------------------------------------

def test_an_auto_decided_item_no_longer_carries_the_reason_it_was_queued_for(tmp_path):
    q = ReviewQueue(tmp_path / "r.json")
    rid = q.add(lane="x", now="2026-12-07T00:00:00Z", output="o", route="r", item_ids=["IB-1"], data_class="public", reason="this lane requires human review")
    q.decide(rid, "approved", AUTO_PREFIX + ": two providers agree", "2026-12-07T01:00:00Z", note="a and b")
    item = q.data["items"][rid]
    assert "requires human review" not in item["reason"] and item["reason"].startswith("decided approved automatically")
    assert item["reason_when_queued"] == "this lane requires human review"
    rid2 = q.add(lane="x", now="2026-12-07T00:00:00Z", output="o", route="r", item_ids=["IB-2"], data_class="public", reason="needs a person")
    q.decide(rid2, "rejected", "harish", "2026-12-07T02:00:00Z")
    assert q.data["items"][rid2]["reason"] == "decided rejected by harish" and q.data["items"][rid2]["reason_when_queued"] == "needs a person"


# ---- M13: the Apify counter moves for every read ----------------------------------------------------------------------------------------------

def test_settle_items_charges_what_a_pool_read_to_the_shared_apify_counter(tmp_path):
    store = Store(tmp_path / "d")
    pool = SimpleNamespace(items_read=7)
    line = AP.settle_items(pool, store, "2026-12-07T00:00:00Z", label="Facebook Pages")
    assert "Facebook Pages read 7" in line and "now 7" in line
    assert store.load_usage()["months"]["2026-12"]["apify_items"] == 7
    again = AP.settle_items(SimpleNamespace(items_read=10), store, "2026-12-07T00:00:00Z", already=7, label="more")
    assert "read 3" in again and store.load_usage()["months"]["2026-12"]["apify_items"] == 10
    assert AP.settle_items(SimpleNamespace(items_read=0), store, "2026-12-07T00:00:00Z") == ""
    assert AP.settle_items(object(), store, "2026-12-07T00:00:00Z") == ""
    assert store.load_usage()["months"]["2026-12"]["apify_items"] == 10


# ---- M14: a stub baseline is not compared ---------------------------------------------------------------------------------------------------------

def test_a_thin_plain_read_is_named_and_left_out_so_a_candidate_is_not_judged_against_a_block_page():
    full = "<html><body><p>" + " ".join(f"word{i}" for i in range(300)) + "</p></body></html>"
    stub = "<html><body><p>just a moment</p></body></html>"
    class R:
        def __init__(self, table): self.table = table
        def __call__(self, argv, capture_output, text, timeout):
            html = self.table[argv[0]]
            return SimpleNamespace(stdout=html, stderr="", returncode=0)
    cfg = {"engines": {"current": {"command": "cur {url}", "timeout": 5}, "cand": {"command": "cand {url}", "timeout": 5}}, "urls": ["https://a.example"], "runs": 1}
    report = BO.run_bakeoff(cfg, runner=R({"cur": stub, "cand": full}), clock=iter(range(0, 100)).__next__)
    assert report["cand"]["verdict"] == "NOT COMPARABLE"
    assert "https://a.example" in report["current"]["thin"]
    assert BO.MIN_BASE_WORDS == 150


def test_the_baseline_word_floor_can_be_set_in_the_config(tmp_path):
    p = tmp_path / "b.yaml"
    p.write_text("runs: 1\nmin_baseline_words: 7\nurls: []\nengines:\n  current:\n    command: x\n    timeout: 5\n")
    assert BO.load_config(p)["min_baseline_words"] == 7
    p.write_text("runs: 1\nurls: []\nengines:\n  current:\n    command: x\n    timeout: 5\n")
    assert BO.load_config(p)["min_baseline_words"] == BO.MIN_BASE_WORDS


# ---- item 35: cut at a word ------------------------------------------------------------------------------------------------------------------------

def test_clip_cuts_at_a_word_and_marks_the_cut():
    text = "alpha beta gamma delta " * 30
    out = clip(text, 50)
    assert out.endswith("…") and len(out) <= 51 and not out[:-1].endswith(("alph", "bet", "gamm", "delt"))
    assert clip("short", 50) == "short"


def test_collected_text_is_cut_at_a_word_not_mid_word():
    from contentintel import collectors as C
    out = C._clip("lorem ipsum " * 400)
    assert out.endswith("…") and out[:-1].split(" ")[-1] in ("lorem", "ipsum")


# ---- item 30: "all" + a brand's own name finds that brand ------------------------------------------------------------------------------------

def test_the_assets_brand_all_with_a_brand_name_as_the_topic_resolves_that_brand(tmp_path):
    from contentintel import research_tools as RT
    for slug, name in (("swoveralls", "Swoveralls"), ("duderobe", "DubeRobe")):
        d = tmp_path / slug
        d.mkdir()
        (d / "brand.yaml").write_text(f"slug: {slug}\nname: {name}\nplatform: shopify\ndomain: {slug}.com\ncategory_schema: x\n")
    assert RT.resolve_asset_brand("all", "Swoveralls", str(tmp_path)) == "swoveralls"
    assert RT.resolve_asset_brand("", "swoveralls", str(tmp_path)) == "swoveralls"
    assert RT.resolve_asset_brand("duderobe", "anything", str(tmp_path)) == "duderobe"
    assert RT.resolve_asset_brand("all", "winter jackets", str(tmp_path)) == ""


# ---- item 25: moved-out clips are located and moved back ----------------------------------------------------------------------------------

class _Drive:
    def __init__(self):
        self.moved = []

    def find_by_name(self, name):
        return {"a.mp4": [{"id": "F1", "name": "a.mp4", "path": "", "mime": "video/mp4", "size": 5, "modified": "", "seconds": 3, "width": 720, "height": 1280}]}.get(name, [])

    def in_tree(self, file_id, folder):
        return False

    def place_of(self, file_id):
        return "My Drive / Idea Bank / DeFi / Old"

    def move_into(self, file_id, folder_id):
        self.moved.append((file_id, folder_id))
        return ["OLDPARENT"]

    def list_tree(self, folder):
        return [{"id": "F1", "name": "a.mp4", "path": "", "mime": "video/mp4", "size": 5, "modified": "", "seconds": 3, "width": 720, "height": 1280}]


class _Store:
    def read_extra(self, slug, name):
        return {"fetched": {"tiktok:1": {"name": "a.mp4"}}} if name == "footage_fetch" else None


def test_a_clip_moved_out_of_footage_is_located_and_moved_back_by_default(capsys, monkeypatch):
    from contentintel import footage_cli as FC
    monkeypatch.delenv("FOOTAGE_RESTORE_MOVED", raising=False)
    drive = _Drive()
    out = FC._account_for_fetched("defi", _Store(), drive, "FOLDER", [])
    text = capsys.readouterr().out
    assert drive.moved == [("F1", "FOLDER")] and "My Drive / Idea Bank / DeFi / Old" in text and "a.mp4" in text
    assert [c["name"] for c in out] == ["a.mp4"]


def test_the_move_back_can_be_switched_off(capsys, monkeypatch):
    from contentintel import footage_cli as FC
    monkeypatch.setenv("FOOTAGE_RESTORE_MOVED", "0")
    drive = _Drive()
    out = FC._account_for_fetched("defi", _Store(), drive, "FOLDER", [])
    assert drive.moved == [] and out == []
    assert "My Drive / Idea Bank / DeFi / Old" in capsys.readouterr().out


def test_a_drive_refusal_to_move_a_clip_is_printed_not_hidden(capsys, monkeypatch):
    from contentintel import footage_cli as FC
    monkeypatch.delenv("FOOTAGE_RESTORE_MOVED", raising=False)
    class Refusing(_Drive):
        def move_into(self, file_id, folder_id):
            raise RuntimeError("403 the file is not one this app made")
    out = FC._account_for_fetched("defi", _Store(), Refusing(), "FOLDER", [])
    text = capsys.readouterr().out
    assert out == [] and "403" in text


def test_clips_over_the_lookup_limit_are_counted_in_a_line():
    import inspect
    from contentintel import footage_cli as FC
    assert "not looked up" in inspect.getsource(FC._account_for_fetched)


# ---- the ideabank scoring time limit (N12) -------------------------------------------------------------------------------------------------------

def test_the_idea_bank_scoring_time_limit_default_is_1500_seconds():
    from contentintel import ideabank as IB
    import dataclasses
    fields = {f.name: f.default for f in dataclasses.fields(IB.Settings)} if hasattr(IB, "Settings") and dataclasses.is_dataclass(IB.Settings) else {}
    if fields:
        assert fields["max_scoring_seconds"] == 1500
    else:
        assert "max_scoring_seconds: int = 1500" in Path("contentintel/ideabank.py").read_text(encoding="utf-8")


# ---- item 23(a): when the default order runs out, other sort orders are tried and said ----------------------------------------------------------

def test_a_review_app_that_stops_giving_new_reviews_early_is_asked_again_in_other_sort_orders_and_the_run_says_what_each_gave(tmp_path, capsys):
    import json as _json
    from contentintel import reviews as R
    from contentintel import reviews_cli
    from test_reviews import FakeJudgeMe, NOW, block, collect_args, make_reviews, store_with_products
    default = make_reviews("same", 10)
    low = make_reviews("low", 10)

    class Capped(FakeJudgeMe):
        def get(self, url):
            if "reviews_for_widget" in url:
                self.asked.append(url)
                rows = low if "sort_by=lowest_rating" in url and "page=1&" in url + "&" else default
                if "sort_by=lowest_rating" in url and "page=1&" not in url + "&":
                    rows = []
                return 200, _json.dumps({"total": 20, "html": "".join(block(r) for r in rows)})
            return super().get(url)
    server = Capped({"capped": ("1", default)})
    store = store_with_products(tmp_path, ["capped"])
    reviews_cli.run_reviews(collect_args(), store, NOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    sorted_asks = [u for u in server.asked if "sort_by=" in u]
    assert sorted_asks and "sort_by=lowest_rating" in sorted_asks[0]
    assert "sort order 'lowest_rating' gave 10 more review(s)" in out and "other sort orders were tried: 20 held now of the app's 20" in R.load(store, "duderobe")["collect"]["capped"]["note"]


# ---- item 25: the Drive calls themselves ---------------------------------------------------------------------------------------------------------

def _client(monkeypatch, replies):
    from contentintel import drive as D
    calls = []
    c = D.DriveClient.__new__(D.DriveClient)
    def fake(method, url, **kw):
        calls.append((method, url, kw.get("params")))
        return replies.pop(0)
    monkeypatch.setattr(c, "_json", fake, raising=False)
    return c, calls


def test_move_into_takes_the_file_out_of_its_old_folders_and_returns_where_it_was(monkeypatch):
    c, calls = _client(monkeypatch, [{"id": "F", "parents": ["P1", "P2"]}, {"id": "F", "parents": ["NEW"]}])
    assert c.move_into("F", "NEW") == ["P1", "P2"]
    assert calls[1][0] == "PATCH" and calls[1][2]["addParents"] == "NEW" and calls[1][2]["removeParents"] == "P1,P2"


def test_place_of_names_the_folder_path_from_the_top(monkeypatch):
    c, _calls = _client(monkeypatch, [{"id": "F", "name": "a.mp4", "parents": ["B"]}, {"id": "B", "name": "Old", "parents": ["A"]}, {"id": "A", "name": "DeFi", "parents": []}])
    assert c.place_of("F") == "DeFi / Old"
