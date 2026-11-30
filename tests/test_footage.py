"""The footage inventory built from the brand's Drive folder, and the cuts brief that uses it (Update 73 v6)."""
from pathlib import Path
from types import SimpleNamespace

import yaml

from contentintel import drive as D
from contentintel import footage as FT
from contentintel import footage_cli
from contentintel.store import Store

NOW = "2026-11-27T08:00:00Z"
FILES = [
    {"id": "f1", "name": "IMG_0001_unboxing.mov", "path": "unboxing", "mime": "video/quicktime", "size": 52_000_000, "modified": "2026-11-01T10:00:00Z", "seconds": 14.5, "width": 1080, "height": 1920},
    {"id": "f2", "name": "sarah-zip-demo.mp4", "path": "creators/Sarah", "mime": "video/mp4", "size": 20_000_000, "modified": "2026-11-20T10:00:00Z", "seconds": 31.0, "width": 1920, "height": 1080},
    {"id": "f3", "name": "fresh-upload.mp4", "path": "", "mime": "video/mp4", "size": 9_000_000, "modified": "2026-11-26T10:00:00Z", "seconds": None, "width": None, "height": None},
    {"id": "f4", "name": "navy-front.jpg", "path": "stills", "mime": "image/jpeg", "size": 2_000_000, "modified": "2026-10-01T10:00:00Z", "seconds": None, "width": 1000, "height": 1000},
    {"id": "f5", "name": "shot-list.docx", "path": "", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "size": 5000, "modified": "2026-10-02T10:00:00Z", "seconds": None, "width": None, "height": None},
]


def test_the_inventory_is_built_from_the_files_with_stable_numbers_shapes_tags_and_the_other_files_ignored():
    clips, ignored = FT.build_inventory(FILES)
    assert ignored == 1 and [c["name"] for c in clips] == ["fresh-upload.mp4", "sarah-zip-demo.mp4", "navy-front.jpg", "IMG_0001_unboxing.mov"]
    by = {c["name"]: c for c in clips}
    assert by["IMG_0001_unboxing.mov"]["shape"] == "vertical" and by["sarah-zip-demo.mp4"]["shape"] == "horizontal" and by["navy-front.jpg"]["shape"] == "square" and by["fresh-upload.mp4"]["shape"] == ""
    assert by["sarah-zip-demo.mp4"]["tags"] == ["creators", "sarah", "zip", "demo"] and by["IMG_0001_unboxing.mov"]["tags"] == ["unboxing"]
    assert by["sarah-zip-demo.mp4"]["id"] == FT.clip_id("f2") and FT.clip_id("f2") == FT.clip_id("f2") != FT.clip_id("f1") and by["sarah-zip-demo.mp4"]["id"].startswith("FT-") and by["fresh-upload.mp4"]["seconds"] is None
    assert by["sarah-zip-demo.mp4"]["size_mb"] == 20.0 and by["sarah-zip-demo.mp4"]["url"] == "https://drive.google.com/file/d/f2/view" and by["navy-front.jpg"]["kind"] == "image"
    assert FT.shape(0, 0) == "" and FT.shape(1080, 1080) == "square" and FT.shape(1000, 1100) == "square"


def test_the_writer_is_shown_only_video_clips_that_have_a_length_newest_first():
    clips, _ = FT.build_inventory(FILES)
    block = FT.prompt_block(clips)
    assert block.startswith("Footage you may cut from. Use ONLY these clips") and block.index("sarah-zip-demo") < block.index("IMG_0001_unboxing") and "fresh-upload" not in block and "navy-front" not in block
    assert f"- {FT.clip_id('f2')}: creators/Sarah/sarah-zip-demo.mp4 (31 s, horizontal; creators, sarah, zip, demo)" in block and FT.prompt_block([]) == ""


def brief_of(*clip_lists, fmt="15 second cut"):
    return {"concepts": [{"name": f"C{i}", "format": fmt, "clips": parts} for i, parts in enumerate(clip_lists, start=1)]}


def test_a_cuts_concept_must_cut_from_real_clips_inside_their_length_and_close_to_the_format_length():
    clips, _ = FT.build_inventory(FILES)
    a, b = FT.clip_id("f1"), FT.clip_id("f2")
    target = lambda fmt: 15                                                                                                               # noqa: E731
    ok = FT.check_clips(brief_of([{"clip": a, "start": 0, "end": 8}, {"clip": b, "start": 10, "end": 17}]), clips, target)
    assert ok == []
    assert [f["rule"] for f in FT.check_clips(brief_of([]), clips, target)] == ["cuts_no_clips"]
    assert [f["rule"] for f in FT.check_clips(brief_of([{"clip": "FT-nope00", "start": 0, "end": 3}]), clips, target)] == ["cuts_unknown_clip"]
    assert [f["rule"] for f in FT.check_clips(brief_of([{"clip": a, "start": 5, "end": 5}]), clips, target)] == ["cuts_bad_times"]
    past = FT.check_clips(brief_of([{"clip": a, "start": 10, "end": 20}]), clips, target)
    assert [f["rule"] for f in past] == ["cuts_past_the_end"] and "14.5 s long" in past[0]["message"] and past[0]["severity"] == "error"
    long = FT.check_clips(brief_of([{"clip": b, "start": 0, "end": 30}]), clips, target)
    assert [f["rule"] for f in long] == ["cuts_length"] and long[0]["severity"] == "warning"


class FakeDrive:
    def __init__(self, files):
        self.files, self.made = files, []

    def footage_folder(self, name):
        self.made.append(name)
        return "FOLDER1"

    def list_tree(self, folder):
        return self.files


def test_the_footage_command_scans_the_drive_folder_saves_the_inventory_and_says_where_the_clips_go(tmp_path, capsys):
    store = Store(tmp_path / "data")
    args = SimpleNamespace(action="scan", brand="swoveralls", brands_dir="brands")
    fake = FakeDrive(FILES)
    assert footage_cli.run_footage(args, store, NOW, drive=fake) == 0
    out = capsys.readouterr().out
    assert fake.made == ["Swoveralls"]                                                                                                    # the brand's own folder, by the brand's name
    assert "scanned Swoveralls/Footage: 4 clip(s) (3 video, 45.5 s in all), 1 video(s) with no length read by Drive yet, 1 other file(s) ignored" in out
    saved = FT.load(store, "swoveralls")
    assert saved["count"] == 4 and saved["videos"] == 3 and saved["total_seconds"] == 45.5 and saved["without_length"] == 1 and saved["folder_url"].endswith("/FOLDER1") and "built by the tool" in saved["note"]
    footage_cli.run_footage(SimpleNamespace(action="status", brand="swoveralls", brands_dir="brands"), store, NOW)
    assert "4 clip(s) (3 video, 45.5 s in all, 1 without a length yet), scanned 2026-11-27" in capsys.readouterr().out
    assert footage_cli.run_footage(SimpleNamespace(action="scan", brand="swoveralls", brands_dir="brands"), store, NOW, drive=None, missing="IDEA_BANK_FOLDER_ID") == 1
    assert "the IDEA_BANK_FOLDER_ID secret is not set" in capsys.readouterr().out
    empty = Store(tmp_path / "e")
    footage_cli.run_footage(args, empty, NOW, drive=FakeDrive([]))
    assert "The folder is empty: put the clips in https://drive.google.com/drive/folders/FOLDER1" in capsys.readouterr().out
    footage_cli.run_footage(SimpleNamespace(action="status", brand="swoveralls", brands_dir="brands"), Store(tmp_path / "none"), NOW)
    assert "no footage inventory yet: put the clips in <Idea Bank folder>/Swoveralls/Footage" in capsys.readouterr().out


def test_the_drive_client_lists_a_whole_folder_tree_with_video_lengths_and_makes_the_footage_folder():
    class Client(D.DriveClient):
        def __init__(self):
            self.calls, self.root_id = [], "ROOT"

        def _json(self, method, url, **kw):
            q = kw["params"]["q"]
            self.calls.append(q)
            if "'ROOT'" in q:
                return {"files": [{"id": "sub", "name": "unboxing", "mimeType": D.FOLDER}, {"id": "a", "name": "a.mp4", "mimeType": "video/mp4", "size": "100", "videoMediaMetadata": {"durationMillis": "12500", "width": 1080, "height": 1920}}]}
            return {"files": [{"id": "b", "name": "b.jpg", "mimeType": "image/jpeg", "imageMediaMetadata": {"width": 10, "height": 10}}]}
    got = Client().list_tree("ROOT")
    assert [(f["name"], f["path"], f["seconds"]) for f in got] == [("a.mp4", "", 12.5), ("b.jpg", "unboxing", None)] and got[0]["width"] == 1080 and got[1]["width"] == 10
    made = []

    class Maker(D.DriveClient):
        def __init__(self):
            self.root_id = "ROOT"

        def ensure_folder(self, parent, name):
            made.append((parent, name))
            return f"{name}-id"
    assert Maker().footage_folder("Swoveralls") == "Footage-id" and made == [("ROOT", "Swoveralls"), ("Swoveralls-id", "Footage")]


def test_the_footage_workflow_runs_weekly_and_scans_by_default_and_says_where_the_clips_go():
    wf = yaml.safe_load(Path(".github/workflows/footage.yml").read_text(encoding="utf-8"))
    text = Path(".github/workflows/footage.yml").read_text(encoding="utf-8")
    assert wf[True]["schedule"] == [{"cron": "15 6 * * 1"}] and wf[True]["workflow_dispatch"]["inputs"]["action"]["default"] == "fetch_and_scan"
    assert "<Idea Bank folder> / <Brand name> / Footage /" in text and "GOOGLE_SERVICE_ACCOUNT_JSON" in text and "IDEA_BANK_FOLDER_ID" in text and "add_each data/*/extras/footage.json" in text and "bash .github/scripts/push-with-retry.sh" in text


# ---- the brand's own public videos are brought in automatically ---------------------------------------------------------------------------------------------------------------------------------------

import json as _json

from contentintel import footage_fetch as FF

HOME = ('<footer><a href="https://www.instagram.com/swoveralls/">IG</a> <a href="https://www.instagram.com/p/ABC123/">post</a> <a href="https://www.tiktok.com/@swoveralls">TT</a> '
        '<a href="https://www.youtube.com/@swoveralls">YT</a> <a href="https://www.instagram.com/swoveralls/">again</a> <a href="https://www.instagram.com/explore/">x</a></footer>')


def test_the_brands_own_accounts_come_from_its_yaml_or_from_the_social_links_on_its_home_page():
    found = FF.discover_accounts(HOME)
    assert [(a["platform"], a["name"]) for a in found] == [("instagram", "swoveralls"), ("tiktok", "swoveralls"), ("youtube", "@swoveralls")]                  # a post, an explore page and a repeat are not accounts
    assert found[0]["url"] == "https://www.instagram.com/swoveralls/" and found[1]["url"] == "https://www.tiktok.com/@swoveralls" and found[2]["url"] == "https://www.youtube.com/@swoveralls"
    listed = FF.configured_accounts({"own_accounts": ["https://www.tiktok.com/@brandone", "https://example.com/nothing", "https://www.instagram.com/brandone/"]})
    assert [(a["platform"], a["name"]) for a in listed] == [("tiktok", "brandone"), ("instagram", "brandone")] and FF.configured_accounts({}) == [] and FF.discover_accounts(None) == []


class Done:
    def __init__(self, out="", err="", code=0):
        self.stdout, self.stderr, self.returncode = out, err, code


def test_an_accounts_newest_posts_are_listed_by_yt_dlp_with_a_reason_when_nothing_comes_back():
    lines = "\n".join(_json.dumps(r) for r in ({"id": "a1", "webpage_url": "https://www.tiktok.com/@s/video/a1", "title": "Zip demo!", "duration": 14.5}, {"id": "", "url": "x"}, {"id": "b2", "url": "https://www.tiktok.com/@s/video/b2", "title": ""})) + "\nnot json\n"
    seen = []

    def runner(cmd, **kw):
        seen.append(cmd)
        return Done(lines)
    posts, why = FF.list_posts({"platform": "tiktok", "url": "https://www.tiktok.com/@s"}, runner)
    assert why == "" and [p["id"] for p in posts] == ["a1", "b2"] and posts[0]["seconds"] == 14.5 and "--flat-playlist" in seen[0] and seen[0][-1] == "https://www.tiktok.com/@s" and "--playlist-end" in seen[0]
    assert FF.list_posts({"url": "u"}, lambda c, **k: Done("", "ERROR: Sign in to confirm you're not a bot\n", 1))[1] == "ERROR: Sign in to confirm you're not a bot"
    assert FF.list_posts({"url": "u"}, lambda c, **k: Done(""))[1] == "yt-dlp listed no posts" and FF.list_posts({"url": "u"}, lambda c, **k: (_ for _ in ()).throw(FileNotFoundError()))[1] == "yt-dlp is not installed"
    assert FF.safe_name("tiktok", {"id": "a1", "title": "Zip demo!"}) == "tiktok-a1-zip-demo.mp4" and FF.safe_name("youtube", {"id": "z", "title": ""}) == "youtube-z.mp4"


class UploadDrive(FakeDrive):
    def __init__(self):
        super().__init__([])
        self.folders, self.uploads = [], []

    def ensure_folder(self, parent, name):
        self.folders.append((parent, name))
        return f"{parent}/{name}"

    def upload(self, parent, name, data, mime):
        self.uploads.append((parent, name, len(data), mime))


def fetch_world(tmp_path, posts, failing=()):
    store = Store(tmp_path / "data")
    drive = UploadDrive()
    asked = []

    def run_list(cmd, **kw):
        plat = "instagram" if "instagram" in cmd[-1] else "tiktok" if "tiktok" in cmd[-1] else "youtube"
        return Done("\n".join(_json.dumps({"id": p, "url": f"https://www.{plat}.com/x/{p}", "title": f"Clip {p}", "duration": 9}) for p in posts))

    def download(url, dest, cookies, max_mb, timeout):
        asked.append(url)
        pid = url.rsplit("/", 1)[1]
        if pid in failing:
            return None, "ERROR: HTTP Error 403: Forbidden"
        path = Path(dest) / "video.mp4"
        path.write_bytes(b"x" * 2000)
        return path, ""
    return store, drive, asked, dict(run_list=run_list, download=download, get=lambda url: (200, HOME), sleep=lambda s: None)


def test_new_own_videos_are_saved_into_the_footage_folder_once_with_a_cap_and_every_refusal_is_reported(tmp_path):
    from contentintel.brands import load_brand
    brand = load_brand("swoveralls", "brands")
    store, drive, asked, deps = fetch_world(tmp_path, ["p1", "p2", "p3", "p4"], failing={"p2"})
    lines, brought = FF.fetch_brand(brand, {}, store, drive, NOW, max_new=2, **deps)
    out = "\n".join(lines)
    assert brought == 2 and "own accounts found in the social links of the brand's home page: instagram swoveralls, tiktok swoveralls, youtube @swoveralls" in out
    assert "instagram: 4 recent post(s), 4 not fetched yet" not in out and "instagram swoveralls: 4 recent post(s), 4 not fetched yet" in out
    assert "instagram p2: not fetched (ERROR: HTTP Error 403: Forbidden)" in out and "stopped at 2 new clip(s) for this run; the next run continues" in out
    assert [u[1] for u in drive.uploads] == ["instagram-p1-clip-p1.mp4", "instagram-p3-clip-p3.mp4"]
    assert drive.uploads[0][0] == "FOLDER1/own-public/instagram" and drive.uploads[0][3] == "video/mp4" and drive.made == ["Swoveralls"]
    ledger = FF.load(store, "swoveralls")
    assert sorted(ledger["fetched"]) == ["instagram:p1", "instagram:p3"] and ledger["accounts"][0] == "instagram:swoveralls" and ledger["failures"][0]["post"] == "p2" and ledger["updated"] == NOW
    store2, drive2, asked2, deps2 = fetch_world(tmp_path / "again", ["p1", "p2", "p3", "p4"])
    store2.write_extra("swoveralls", "footage_fetch", ledger)
    _lines, more = FF.fetch_brand(brand, {}, store2, drive2, NOW, max_new=20, **deps2)
    assert "https://www.instagram.com/x/p1" not in asked2 and "https://www.instagram.com/x/p3" not in asked2                                               # a post already brought in is never fetched again
    assert "https://www.instagram.com/x/p2" in asked2 and "https://www.tiktok.com/x/p1" in asked2 and more == 2 + 4 + 4 and len(FF.load(store2, "swoveralls")["fetched"]) == 12
    none_lines, none = FF.fetch_brand(brand, {}, store, drive, NOW, **{**deps, "get": lambda url: (200, "<html></html>")})
    assert none == 0 and "no own accounts to fetch from" in none_lines[0]
    listed_lines, listed = FF.fetch_brand(brand, {"own_accounts": ["https://www.youtube.com/@brandone"]}, fetch_world(tmp_path / "yaml", ["v1"])[0], UploadDrive(), NOW, **fetch_world(tmp_path / "yaml2", ["v1"])[3])
    assert "own accounts listed in brand.yaml (own_accounts): youtube @brandone" in "\n".join(listed_lines) and listed == 1


def test_the_footage_command_fetches_then_scans_and_a_failing_fetch_never_stops_the_scan(tmp_path, capsys):
    store, drive, asked, deps = fetch_world(tmp_path, ["q1"])
    drive.files = FILES
    args = SimpleNamespace(action="fetch_and_scan", brand="swoveralls", brands_dir="brands", max_new=3)
    assert footage_cli.run_footage(args, store, NOW, drive=drive, fetch_deps=deps) == 0
    out = capsys.readouterr().out
    assert "brought in 3 new clip(s)" in out and "scanned Swoveralls/Footage: 4 clip(s)" in out and FT.load(store, "swoveralls")["count"] == 4
    deps["get"] = lambda url: (_ for _ in ()).throw(RuntimeError("down"))
    deps["run_list"] = lambda cmd, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    assert footage_cli.run_footage(args, store, NOW, drive=drive, fetch_deps=deps) == 0
    assert "scanned Swoveralls/Footage" in capsys.readouterr().out
    only = SimpleNamespace(action="fetch", brand="swoveralls", brands_dir="brands", max_new=1)
    assert footage_cli.run_footage(only, store, NOW, drive=None, missing="IDEA_BANK_FOLDER_ID") == 1 and "cannot fetch" in capsys.readouterr().out
    wf = Path(".github/workflows/footage.yml").read_text(encoding="utf-8")
    assert "fetch_and_scan" in wf and "footage_fetch.json" in wf and "CLIPS ARRIVE BOTH WAYS" in wf and "own_accounts" in wf
