"""ANSWERS M (2 Jan 2027): the fixes from the Answers L test runs, proved with made-up data only (documentation addresses, made-up cookie values, fake browsers and fake answers).

M1 one logged-in Instagram try per workflow run, across ALL its steps (owner rule 2 Jan 2027; Collect #141 opened Instagram four more times from the video step after the login page)
M2 the runner's outgoing address only as a short hash (Collect #141's public log printed it raw)
M3 an Acceptance page read with a login is never kept readable in the debug files (Acceptance #75 kept check-tiktok.html and .png)
M4 Reddit: the token actor's real answer is named, and a timed-out archive question is asked once more
M5 the pool retest keeps health_at (Pool retest #22 removed it again)
M6 Queue watch reads a waiting run's own jobs (Queue watch #72 called Tests #1719 stalled while its slices ran)
M7 a login page's read ends at the wall (Collect #141's read showed 670 s)
M8 Stage tools installs Obscura for the engine proof (Stage tools #50: "obscura is not installed")
M9 the brief's missing-fields call asks in the lane's own shape (the same fault the hook repair had)
"""
import json
import types
from pathlib import Path

import pytest
import yaml

from contentintel import browser as B
from contentintel import cli
from contentintel import collectors as C
from contentintel import debug_scrub as D
from contentintel import footage_fetch as FF
from contentintel import instagram_guard as IGG
from contentintel import read_gate as RG
from contentintel import reddit_archive as RA
from contentintel import research_tools as RT
from contentintel import stealth as S
from contentintel import videofetch as VF
from contentintel.ai import ranking as RK
from contentintel.ai import validate as V
from contentintel import brief as BR

ROOT = Path(__file__).resolve().parent.parent
COOKIES = json.dumps([{"name": "sessionid", "value": "made-up-0042", "domain": ".instagram.com", "path": "/"}])
TT_COOKIES = json.dumps([{"name": "sessionid", "value": "made-up-tt-7", "domain": ".tiktok.com", "path": "/"}])


@pytest.fixture(autouse=True)
def fresh_guard(monkeypatch, tmp_path):
    monkeypatch.setattr(IGG, "RUN", {"loads": 0, "override_used": False, "result": ""})
    monkeypatch.setattr(IGG, "LOOKUP", lambda: "198.51.100.23")
    monkeypatch.setattr(IGG, "_CACHE", {})
    monkeypatch.setattr(IGG, "PAGE_LOG_PATH", str(tmp_path / "page_log.json"))
    for name in ("GITHUB_RUN_ID", IGG.PIN_ENV, IGG.OVERRIDE_ENV, "INSTAGRAM_COOKIES", "TIKTOK_COOKIES"):
        monkeypatch.delenv(name, raising=False)
    yield


SITE_CFG = {"fixed_address": True, "one_capture": True, "min_hours_between_runs": 12, "max_pages_per_day": 4}


# ---- M1: one logged-in Instagram try per run, across all steps -------------------------------------------------------------------------------------------------

def test_a_login_page_in_this_step_refuses_every_later_logged_in_instagram_load():
    assert IGG.guard_open("instagram", COOKIES, SITE_CFG, {}) is not None            # the first try goes ahead (no pin: nothing held)
    IGG.mark_result(RG.LOGIN_WALL)
    with pytest.raises(IGG.InstagramHeld, match="one try per run"):
        IGG.guard_open("instagram", COOKIES, SITE_CFG, {})
    assert IGG.RUN["loads"] == 1                                                      # the refused load was never counted as opened


def test_an_accepted_try_does_not_refuse_the_same_run_and_other_sites_are_untouched():
    IGG.guard_open("instagram", COOKIES, SITE_CFG, {})
    IGG.mark_result(RG.OK)
    assert IGG.guard_open("instagram", COOKIES, SITE_CFG, {}) is not None
    IGG.mark_result(RG.CHALLENGE)
    assert IGG.guard_open("tiktok", TT_COOKIES, SITE_CFG, {}) is None                # TikTok is not Instagram: never refused by this rule
    assert IGG.guard_open("instagram", "", SITE_CFG, {}) is None                     # a logged-out Instagram read presents no login: never refused


def test_a_later_step_of_the_same_run_sees_the_earlier_try_in_the_page_log(tmp_path):
    log = {}
    RG.record(log, "instagram", "2027-01-02T04:28:53Z", by="collect", state=RG.LOGIN_WALL, pages=0, detail="login page",
              extra={"run_id": "777001", "workflow": "Collect"})
    Path(IGG.PAGE_LOG_PATH).write_text(json.dumps(log), encoding="utf-8")
    env = {"GITHUB_RUN_ID": "777001"}
    tried, state, line = IGG.run_try(None, env)
    assert tried and state == RG.LOGIN_WALL and "earlier step of this run (Collect, 04:28 UTC)" in line
    with pytest.raises(IGG.InstagramHeld, match="already made this run's logged-in Instagram try"):
        IGG.guard_open("instagram", COOKIES, SITE_CFG, env)
    assert IGG.guard_open("instagram", COOKIES, SITE_CFG, {"GITHUB_RUN_ID": "777002"}) is not None          # another run: its own try
    assert IGG.one_try_refusal(None, {}) == ""                                                             # outside a workflow run nothing is read from the log


def test_collect_records_how_its_try_ended_so_the_guard_knows():
    src = (ROOT / "contentintel" / "collectors.py").read_text(encoding="utf-8")
    body = src[src.index("    def instagram_telemetry(site, result_word):"):]
    body = body[:body.index("    def add_telemetry")]
    assert "IGG.mark_result(result_word)" in body
    assert "instagram_guard_mod.mark_result(_state)" in (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    assert "IGG.mark_result(rg_state)" in (ROOT / "contentintel" / "session_live.py").read_text(encoding="utf-8")


def test_the_video_step_never_hands_yt_dlp_an_instagram_login(monkeypatch, capsys):
    monkeypatch.setenv("INSTAGRAM_COOKIES", COOKIES)
    monkeypatch.setenv("TIKTOK_COOKIES", TT_COOKIES)
    monkeypatch.setattr(cli, "_RUN", {})
    got = cli._cookie_secrets()
    assert got == {"instagram": "", "tiktok": TT_COOKIES}
    assert "read WITHOUT the saved login" in capsys.readouterr().out


def test_the_cookie_file_for_the_video_step_holds_no_instagram_cookie(monkeypatch, tmp_path):
    monkeypatch.setenv("INSTAGRAM_COOKIES", COOKIES)
    monkeypatch.setenv("TIKTOK_COOKIES", TT_COOKIES)
    monkeypatch.setattr(cli, "_RUN", {})
    got = cli._cookie_secrets()
    path = VF.cookie_file([got["instagram"], got["tiktok"]], tmp_path / "cookies.txt")
    text = Path(path).read_text(encoding="utf-8")
    assert "instagram" not in text and "made-up-0042" not in text and "made-up-tt-7" in text


def test_the_video_browser_route_refuses_instagram_and_keeps_tiktok(monkeypatch):
    opened = []

    def fake_factory(cfg, creds, debug_dir):
        return lambda site: opened.append(site) or "BROWSER-" + site
    monkeypatch.setattr(cli.browser_mod, "load_browser_settings", lambda path: {"sites": {}})
    monkeypatch.setattr(cli, "_site_creds", lambda cfg, env: {"instagram": {"cookies": COOKIES}, "tiktok": {"cookies": TT_COOKIES}})
    monkeypatch.setattr(cli, "_BROWSER_FACTORY", fake_factory)
    factory = cli._video_browser_factory(types.SimpleNamespace(browser_config="browser.yaml", debug_dir="debug"))
    with pytest.raises(B.BrowserError, match="not presented by the video step"):
        factory("instagram")
    assert factory("tiktok") == "BROWSER-tiktok" and opened == ["tiktok"]
    path, why = VF.browser_download("https://www.instagram.com/reel/MADEUP1/", "/tmp", factory, 5)
    assert path is None and "not presented by the video step" in why and opened == ["tiktok"]          # the Instagram post page was never opened


def test_without_a_tiktok_login_the_video_step_has_no_logged_in_browser_at_all(monkeypatch):
    monkeypatch.setattr(cli.browser_mod, "load_browser_settings", lambda path: {"sites": {}})
    monkeypatch.setattr(cli, "_site_creds", lambda cfg, env: {"instagram": {"cookies": COOKIES}, "tiktok": {}})
    assert cli._video_browser_factory(types.SimpleNamespace(browser_config="browser.yaml", debug_dir="debug")) is None


def test_the_video_facts_present_no_instagram_login(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(VF, "cookie_file", lambda texts, path: seen.append(list(texts)) or None)
    monkeypatch.setattr(RT.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(RT.VMETA, "followers_index", lambda *a, **k: {})
    monkeypatch.setattr(RT.VMETA, "enrich_items", lambda *a, **k: [])
    args = types.SimpleNamespace(data_dir=str(tmp_path), research_config=str(ROOT / "research.yaml"))
    facts, _pace, _motion = RT.ideabank_hooks(args, None, environ={"INSTAGRAM_COOKIES": COOKIES, "TIKTOK_COOKIES": TT_COOKIES})
    assert facts is not None
    facts({}, [])
    assert seen and all(COOKIES not in t for t in seen[0]) and TT_COOKIES in seen[0]


# ---- M2: the outgoing address only as a short hash -------------------------------------------------------------------------------------------------------------

def test_the_read_log_file_holds_the_address_hash_never_the_address(tmp_path):
    log = S.ReadLog("instagram", "patchright", None, egress_ip="203.0.113.9")
    log.record("https://www.instagram.com/", 100.0, 104.0, content_chars=900)
    assert log.entries[0]["egress_ip"] == "203.0.113.9"                              # kept in memory for the run's own checks
    path = tmp_path / "read-log.jsonl"
    assert log.write_jsonl(str(path))
    text = path.read_text(encoding="utf-8")
    assert "203.0.113.9" not in text and json.loads(text)["egress_ip_hash"] == S.address_hash("203.0.113.9") and len(S.address_hash("x")) == 10


def test_the_public_collect_lines_name_the_address_only_by_its_hash():
    text = C._page_notes({"stealth": {"pages": 1, "identity": None, "engine": "plain", "proxy": None, "egress_ip": "203.0.113.9", "human_score": 40}})
    assert "203.0.113.9" not in text and f"egress address hash {S.address_hash('203.0.113.9')}" in text
    src = (ROOT / "contentintel" / "collectors.py").read_text(encoding="utf-8")
    assert "egress IP {" not in src


def test_the_scrub_hashes_a_raw_address_left_in_any_debug_text(tmp_path):
    (tmp_path / "instagram").mkdir()
    (tmp_path / "instagram" / "read-log.jsonl").write_text(json.dumps({"egress_ip": "192.0.2.44", "site": "instagram"}) + "\n", encoding="utf-8")
    (tmp_path / "summary.txt").write_text("instagram: login_wall; egress IP 192.0.2.45; human score 38/100\n", encoding="utf-8")
    counts = D.scrub_tree(tmp_path, environ={}, out=lambda *_: None, settings_path=str(ROOT / "browser.yaml"))
    joined = (tmp_path / "instagram" / "read-log.jsonl").read_text(encoding="utf-8") + (tmp_path / "summary.txt").read_text(encoding="utf-8")
    assert "192.0.2.44" not in joined and "192.0.2.45" not in joined and counts.get("addresses") == 2
    assert S.address_hash("192.0.2.44") in joined


# ---- M3: an Acceptance page read with a login never stays readable ---------------------------------------------------------------------------------------------

def _png(path):
    from PIL import Image
    Image.new("RGB", (96, 64), (200, 30, 30)).save(path)


def test_the_scrub_privatises_a_logged_in_acceptance_check_page_and_keeps_a_public_one(tmp_path):
    (tmp_path / "tiktok").mkdir()
    (tmp_path / "meta_ads").mkdir()
    (tmp_path / "tiktok" / "check-tiktok.html").write_text("<html><a data-e2e='profile-icon'>made_up_viewer</a></html>", encoding="utf-8")
    _png(tmp_path / "tiktok" / "check-tiktok.png")
    (tmp_path / "meta_ads" / "check-meta_ads.html").write_text("<html>public ad library</html>", encoding="utf-8")
    counts = D.scrub_tree(tmp_path, environ={}, out=lambda *_: None, settings_path=str(ROOT / "browser.yaml"))
    assert not (tmp_path / "tiktok" / "check-tiktok.html").exists()
    assert list((tmp_path / "tiktok").glob("check-tiktok*left-out*")) or any("left" in p.name for p in (tmp_path / "tiktok").iterdir())
    assert (tmp_path / "meta_ads" / "check-meta_ads.html").exists() and counts["logged_in_pages_left_out"] == 1
    mask = json.loads((tmp_path / "tiktok" / "check-tiktok.mask.json").read_text(encoding="utf-8")) if (tmp_path / "tiktok" / "check-tiktok.mask.json").exists() else {}
    assert mask.get("whole_picture") in ("pixelated", "left out") or not (tmp_path / "tiktok" / "check-tiktok.png").exists()


# ---- M4: Reddit ------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_timed_out_archive_question_is_asked_once_more(monkeypatch):
    calls = []

    def http(url):
        calls.append(url)
        if len(calls) == 1:
            raise TimeoutError("made-up timeout")
        return 200, json.dumps({"data": []})
    monkeypatch.setattr(RA, "_default_http", http)
    monkeypatch.setattr(RA, "RETRY_PAUSE_SECONDS", 0)
    monkeypatch.setattr(RA, "_RUN", {k: (False if isinstance(v, bool) else 0 if isinstance(v, int) else v) for k, v in RA._RUN.items() if not str(k).startswith("retried_")})
    rows, said = RA.search("sweatpant overalls", 5, subreddit="sweatpants")
    assert len(calls) == 2 and "timed out once and was asked again" in said
    calls.clear()
    monkeypatch.setattr(RA, "_default_http", lambda url: calls.append(url) or (_ for _ in ()).throw(TimeoutError("again")))
    rows, said = RA.search("sweatpant overalls", 5, subreddit="sweatpants")
    assert len(calls) == 1 and "could not be reached" in said                     # never a second retry of the same question in one run


def test_the_token_actor_s_invalid_input_answer_is_named_not_called_a_refusal():
    src = (ROOT / "contentintel" / "reddit_posts.py").read_text(encoding="utf-8")
    assert "the token actor refused earlier in this run\")" not in src
    assert "rejected the request as 'Invalid input'" in src and "earlier in this run it {state.get('token_actor_why')" in src


# ---- M5: the pool retest keeps health_at -----------------------------------------------------------------------------------------------------------------------

def test_the_pool_retest_save_keeps_the_health_run_s_fields(tmp_path):
    path = tmp_path / "ai_rankings.json"
    path.write_text(json.dumps({"measured_at": "old", "jobs": {"a": {}}, "health_at": "2027-01-01T15:30:28Z", "jobs_retest": {"x": {}}}), encoding="utf-8")
    data = RK.save(path, {"brief_json": {"ranking": []}}, "2027-01-01T19:13:47Z", retest={"brief_json": {}})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["health_at"] == "2027-01-01T15:30:28Z" and saved["measured_at"] == "2027-01-01T19:13:47Z" and saved["jobs"] == {"brief_json": {"ranking": []}}
    assert saved["jobs_retest"] == {"brief_json": {}} and data["health_at"] == saved["health_at"]


# ---- M6: Queue watch reads a waiting run's own jobs ------------------------------------------------------------------------------------------------------------

def test_queue_watch_reads_the_waiting_run_s_own_jobs_before_calling_it_stalled():
    wf = (ROOT / ".github" / "workflows" / "queue-watch.yml").read_text(encoding="utf-8")
    step = wf[wf.index('while IFS=$\'\\t\' read -r id name num event created br; do'):]
    own = step.index('actions/runs/$id/jobs')
    assert own < step.index('age=$(( (now') < step.index('STALLED:')
    assert "NOT stalled (the run has started)" in step and "(in_progress|completed)" in step
    yaml.safe_load(wf)


# ---- M7: a login page's read ends at the wall ------------------------------------------------------------------------------------------------------------------

def test_end_read_freezes_the_login_page_s_read_time(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(B.time, "time", lambda: clock["t"])
    log = S.ReadLog("instagram", "patchright", None)
    br = B.PlaywrightBrowser.__new__(B.PlaywrightBrowser)
    br.read_log, br.human, br._current_read = log, None, log.record("https://www.instagram.com/", 1000.0, 1000.0, content_chars=771)
    clock["t"] = 1004.0
    br.end_read()
    clock["t"] = 1670.0                                                              # the browser closes 11 minutes later, after the Apify reads
    br._note_read()
    assert log.entries[0]["dwell_seconds"] == 4.0
    src = (ROOT / "contentintel" / "collectors.py").read_text(encoding="utf-8")
    wall = src[src.index('    if state == "login_wall":'):]
    assert wall.index("browser.end_read()") < wall.index("raise LoginWall(")


# ---- M8: Obscura is installed for the engine proof -------------------------------------------------------------------------------------------------------------

def test_stage_tools_installs_obscura_for_the_engine_proof():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "stage-tools.yml").read_text(encoding="utf-8"))
    steps = [s for j in wf["jobs"].values() for s in j.get("steps", [])]
    obscura = next(s for s in steps if s.get("name") == "Install Obscura (bake-off engine)")
    assert "inputs.action == 'engine-proof'" in obscura["if"] and "inputs.action == 'bakeoff'" in obscura["if"]


# ---- M9: the missing-fields call answers in the lane's shape ---------------------------------------------------------------------------------------------------

def _revise_lane_schema():
    lanes = yaml.safe_load((ROOT / "ai_lanes.yaml").read_text(encoding="utf-8"))
    return (lanes.get("lanes") or lanes)["brief_revise_json"]["output"]["schema"]


def test_the_missing_fields_answer_passes_the_lane_s_own_shape_check_and_fills_the_fields(monkeypatch):
    answer = {"concepts": [{"id": "objective", "hook": "Get first-time buyers to try the overalls for New Year."},
                           {"id": "audience", "hook": "First-time buyers who want comfort."},
                           {"id": "key_message", "hook": "Comfort that looks put together."}]}
    assert V.check_schema(answer, _revise_lane_schema()) == []                          # a free route's answer in this shape is no longer turned down by the lane
    assert V.check_schema({"objective": "o", "audience": "a", "key_message": "k"}, _revise_lane_schema())        # the old flat shape is what every free route failed
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: answer)
    brief = {"objective": "", "audience": "", "key_message": "", "concepts": [{"name": "c1", "hook": "h", "angle": "a"}]}
    notes = BR.ask_missing_fields(brief, "New Year push", "Made-up Brand", object(), object())
    assert brief["objective"].startswith("Get first-time buyers") and brief["key_message"] == "Comfort that looks put together."
    assert "filled: objective, audience, key_message" in notes[0]
    assert '"concepts"' in BR.FIELDS_SYSTEM and '"hook"' in BR.FIELDS_SYSTEM


def test_an_older_flat_answer_is_still_read(monkeypatch):
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: {"audience": "Made-up audience."})
    brief = {"objective": "kept", "audience": "", "key_message": "", "concepts": []}
    notes = BR.ask_missing_fields(brief, "ask", "B", object(), object())
    assert brief["audience"] == "Made-up audience." and brief["objective"] == "kept" and "still empty: key_message" in notes[0]


# ---- M1 (Footage): its Instagram lister follows the one-try rule too ------------------------------------------------------------------------------------------

class _PageStore:
    def __init__(self):
        self.log = {}

    def read_page_log(self):
        return json.loads(json.dumps(self.log))

    def write_page_log(self, data):
        self.log = data


def test_footage_stops_after_its_one_try_meets_the_login_page_and_records_it(tmp_path):
    called, store = [], _PageStore()
    lister = FF.guarded_instagram_lister(store, "2027-01-02T10:00:00Z", COOKIES, {"min_hours_between_runs": 0, "max_profiles_per_run": 3, "max_pages_per_day": 99},
                                         health_path=str(tmp_path / "none.json"), reader=lambda a, c: (called.append(a), ([], "Instagram showed its login page"))[1])
    first = lister("made_up_a")
    assert first[0] == [] and lister.stopped()                                                     # stopped at once, so the downloads carry no Instagram login even when this was the only profile
    second = lister("made_up_b")
    assert called == ["made_up_a"] and "one try per run" in second[1]
    assert IGG.RUN["result"] == RG.LOGIN_WALL and IGG.RUN["loads"] == 1
    entry = store.log["history"]["instagram"][-1]
    assert entry["by"] == "footage" and entry["capture_hash"] == IGG.short_hash(COOKIES) and "made-up-0042" not in json.dumps(store.log)


def test_footage_does_not_open_instagram_when_this_run_already_met_the_login_page(tmp_path):
    IGG.mark_result(RG.LOGIN_WALL)
    called = []
    lister = FF.guarded_instagram_lister(_PageStore(), "2027-01-02T10:00:00Z", COOKIES, {"min_hours_between_runs": 0, "max_profiles_per_run": 3, "max_pages_per_day": 99},
                                         health_path=str(tmp_path / "none.json"), reader=lambda a, c: (called.append(a), (["u"], ""))[1])
    posts, why = lister("made_up_a")
    assert posts == [] and not called and "one try per run" in why and lister.stopped()


def test_footage_with_an_accepted_profile_read_carries_on_as_before(tmp_path):
    called = []
    lister = FF.guarded_instagram_lister(_PageStore(), "2027-01-02T10:00:00Z", COOKIES, {"min_hours_between_runs": 0, "max_profiles_per_run": 3, "max_pages_per_day": 99},
                                         health_path=str(tmp_path / "none.json"), reader=lambda a, c: (called.append(a), (["https://www.instagram.com/p/MADEUP/"], ""))[1])
    assert lister("a")[0] and lister("b")[0] and called == ["a", "b"] and not lister.stopped()


# ---- M10: a step that read no Apify key never calls the keys empty ---------------------------------------------------------------------------------------------

def test_a_step_with_no_readable_key_says_not_known_instead_of_no_money():
    from contentintel import apify_budget as AB
    rows = [{"name": f"key{i}", "account": "", "state": "no_secret", "limit": 0.0, "raw_left": 0.0, "counted": 0.0, "ends": "", "why": ""} for i in range(1, 6)]
    text = "\n".join(AB.pool_reconcile_lines(rows))
    assert "NOT KNOWN in this step" in text and "5 key(s) on" not in text
    rows[0].update(state="counted", limit=5.0, raw_left=4.0, counted=4.0)
    text = "\n".join(AB.pool_reconcile_lines(rows))
    assert "keys with no money to spend (under $0.25, counting not-counted keys): 4 key(s)" in text          # with one key read, the old count stands


# ---- M11: the reviewer's own word swaps are made by the tool ---------------------------------------------------------------------------------------------------

def _br0015_like():
    brief = {"title": "New Year Comfort Push", "concepts": [{"name": f"c{n}", "hook": "h", "tests": "t"} for n in range(1, 5)]
             + [{"name": "New Year color showcase", "tests": "Tests a fast color-option showcase for first-time buyers.", "hook": "New Year colors: pick one, wear it.",
                 "customer_quote": "I showcase mine every day"}]}
    review = {"verdict": "revise", "problems": [{"where": "Concept 5 (New Year color showcase) name", "issue": "'showcase' reads as AI-written (verbs); say 'show'."},
                                                {"where": "Concept 5 (New Year color showcase) tests", "issue": "'showcase' reads as AI-written (verbs); say 'show'."}]}
    return brief, review


def test_br0015s_only_problems_are_word_swaps_the_tool_makes_and_the_verdict_becomes_pass():
    brief, review = _br0015_like()
    out, notes = BR.apply_reviewer_word_swaps(review, brief)
    c5 = brief["concepts"][4]
    assert c5["name"] == "New Year color show" and c5["tests"] == "Tests a fast color-option show for first-time buyers."
    assert c5["customer_quote"] == "I showcase mine every day"                                       # never inside a quote
    assert out["verdict"] == "pass" and out["problems"] == [] and "exactly as the reviewer asked" in notes[0] and review["verdict"] == "revise"


def test_a_reviewer_problem_that_is_not_a_named_swap_stays_and_keeps_the_revise_verdict():
    brief, review = _br0015_like()
    review["problems"].append({"where": "Concept 2 hook", "issue": "the hook does not name the New Year"})
    out, notes = BR.apply_reviewer_word_swaps(review, brief)
    assert out["verdict"] == "revise" and [p["where"] for p in out["problems"]] == ["Concept 2 hook"] and "1 other reviewer problem(s) stay" in notes[0]
    untouched = {"verdict": "revise", "problems": [{"where": "Concept 1 hook", "issue": "'delve' reads as AI-written (verbs); say 'look'."}]}
    out2, notes2 = BR.apply_reviewer_word_swaps(untouched, {"concepts": [{"hook": "no such word"}]})
    assert out2 is untouched and notes2 == []                                                      # nothing to swap: the problem stays as the reviewer wrote it
    assert BR.apply_reviewer_word_swaps({"verdict": "pass", "problems": []}, brief) == ({"verdict": "pass", "problems": []}, [])
    quoted = {"concepts": [{"script": 'Open on the line "I showcase these every weekend" from a buyer.'}]}
    q_review = {"verdict": "revise", "problems": [{"where": "Concept 1 script", "issue": "'showcase' reads as AI-written (verbs); say 'show'."}]}
    out3, notes3 = BR.apply_reviewer_word_swaps(q_review, quoted)
    assert "I showcase these" in quoted["concepts"][0]["script"] and out3["verdict"] == "revise" and notes3 == []          # a field holding a quotation is never touched


def test_the_swaps_run_inside_the_brief_s_review_step_and_the_revision_note_names_what_it_compared():
    src = (ROOT / "contentintel" / "brief.py").read_text(encoding="utf-8")
    body = src[src.index("    def assess(brief_obj, found):"):]
    body = body[:body.index("        return found, bank, rev")]
    assert body.index("drop_contradicted(rev") < body.index("apply_reviewer_word_swaps(rev, brief_obj)") < body.index('independent review: {rev')
    assert "reviewer problem(s) against" in src and "made the brief worse ({after[0]}" not in src


# ---- M12: a picture review that copied the prompt's example id is matched by position --------------------------------------------------------------------------

def test_a_review_with_the_prompts_example_ids_is_matched_to_the_pictures_in_order():
    from contentintel import ideabank as IBK
    raw = {"items": [{"id": "IB-0001", "visual_hook": "A man on a sofa in grey overalls.", "look": "ugc", "quality": "good"},
                     {"id": "IB-0001", "visual_hook": "Three colour swatches on white.", "look": "graphic", "quality": "ok"}]}
    got = IBK.clean_visuals(raw, ["IB-1700", "IB-1701"])
    assert got["IB-1700"]["visual_hook"].startswith("A man") and got["IB-1701"]["look"] == "graphic"
    assert IBK.clean_visuals(raw, ["IB-1700"]) == {}                                                # one picture, two entries: never guessed
    partial = {"items": [{"id": "IB-1701", "visual_hook": "B", "look": "ugc"}, {"id": "IB-0001", "visual_hook": "A", "look": "ugc"}]}
    assert list(IBK.clean_visuals(partial, ["IB-1700", "IB-1701"])) == ["IB-1701"]                  # a partial id match is never reordered
    src = (ROOT / "contentintel" / "ideabank.py").read_text(encoding="utf-8")
    assert "max_tokens=1800), list(batch))" in src
    from contentintel.ai import ranking as RK2
    assert RK2.probes()["visual_review_json"][0][2]({"items": [{"id": "IB-0001", "visual_hook": "A red square.", "look": "graphic"}]}) == 1.0
