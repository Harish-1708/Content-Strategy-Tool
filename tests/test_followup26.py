"""v22 (Follow-up 23): the live test of v21, each defect pinned. Every assertion here fails if the behaviour it names is broken (the U78A sabotage list breaks each one on purpose)."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from contentintel import brief as BR
from contentintel import contract as K
from contentintel import draft_media as DM
from contentintel import ideabank as IB
from contentintel import learning
from contentintel import reviews as R
from contentintel import sessions as S
from contentintel.ai import omniroute as OM
from contentintel.observatory import commands as OC
from contentintel.providers import ProviderError
from contentintel.ytdlp_youtube import classify
from contentintel import rules as RU
from contentintel.store import Store
from conftest import BRIEFS_DIR

from fake_browser import FakeClaude
from test_brief import good_brief, items_of, products_for, S as BRIEF_SETTINGS
from test_sheets import baselined
from test_collectors import NOW

ROOT = Path(__file__).resolve().parent.parent
LABELS = "Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit Runs small True to size Runs large"
HEADER = "CUSTOMER REVIEWS 4.70 out of 5 Based on 2479 reviews 2066 219 106 39 49 Customer photos & videos 97.5 86.9 Sort by Most Recent Highest Rating Lowest Rating"


@pytest.fixture
def ruleset():
    return RU.load_ruleset(BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")


@pytest.fixture
def store(tmp_path, swov):
    s = Store(tmp_path / "data")
    baselined(swov, s, "swoveralls_full_72.json", 72)
    return s


# ---- 2.1 the brief's Claude gate: the pool is asked first, Claude last --------------------------------------------------------------------

class PoolFake(FakeClaude):
    """A routed client as services.RoutedClaude behaves: `allow_claude` says whether Claude may be the last route, `last_route` says who answered. `pool_works` False = the free pool has no usable answer."""

    def __init__(self, answers, pool_works=True):
        super().__init__()
        self.json_answers, self.pool_works = list(answers), pool_works
        self.allow_claude, self.last_route, self.asked = True, "", []

    def json_task(self, system, user, max_tokens=None, **kw):
        self.asked.append(self.allow_claude)
        if self.pool_works:
            self.last_route = "gateway"
        elif self.allow_claude:
            self.last_route = "claude"
        else:
            raise ProviderError("every pool route failed and Claude is not allowed")
        return super().json_task(system, user, max_tokens)


class JobClient:
    """services._JobClient: reads fall through to the routed client, but a SET on this object does not reach it (that was the trap)."""

    def __init__(self, routed):
        self._routed = routed

    def __getattr__(self, name):
        return getattr(self._routed, name)

    def json_task(self, *a, **kw):
        return self._routed.json_task(*a, **kw)


def _write(store, swov, ruleset, claude, used):
    budget = IB.ClaudeBudget(store, NOW, 300)
    budget.used = used
    return BR.write_brief(claude, swov, "Father's Day", items_of(store), products_for(store, ruleset), ruleset, BRIEF_SETTINGS, budget), budget


def test_at_the_monthly_limit_the_pool_still_writes_the_brief_and_claude_is_not_asked(store, swov, ruleset):
    pool = PoolFake([good_brief()])
    (brief, violations, notes, calls), budget = _write(store, swov, ruleset, JobClient(pool), used=300)
    assert violations == [] and pool.asked == [False] and budget.used == 300                    # Brief #19: 300 of 300 raised before the pool was ever asked


def test_a_pool_answer_below_the_limit_is_not_counted_as_a_claude_call(store, swov, ruleset):
    pool = PoolFake([good_brief()])
    (_b, _v, _n, calls), budget = _write(store, swov, ruleset, JobClient(pool), used=10)
    assert calls == 1 and pool.asked == [True] and budget.used == 10 and pool.last_route == "gateway"


def test_a_claude_answer_is_counted(store, swov, ruleset):
    pool = PoolFake([good_brief()], pool_works=False)
    (_b, _v, _n, _c), budget = _write(store, swov, ruleset, JobClient(pool), used=10)
    assert pool.last_route == "claude" and budget.used == 11


def test_a_pool_with_no_answer_and_no_allowance_left_says_the_limit_is_reached(store, swov, ruleset):
    pool = PoolFake([good_brief()], pool_works=False)
    with pytest.raises(BR.BriefError, match=r"free pool had no usable answer and the monthly Claude limit \(300 calls\) is reached"):
        _write(store, swov, ruleset, JobClient(pool), used=300)


def test_a_plain_client_at_the_limit_keeps_the_old_message_and_makes_no_call(store, swov, ruleset):
    plain = FakeClaude()
    plain.json_answers = [good_brief()]
    with pytest.raises(BR.BriefError, match=r"the monthly Claude limit \(300 calls\) is reached"):
        _write(store, swov, ruleset, plain, used=300)
    assert plain.json_calls == []


def test_a_failed_pool_call_that_never_reached_claude_gives_its_count_back(store, swov, ruleset):
    pool = PoolFake([good_brief()], pool_works=False)
    pool.allow_claude = True

    def boom(system, user, max_tokens=None, **kw):
        pool.last_route = ""                                                                       # nothing answered
        raise ProviderError("down")
    pool.json_task = boom
    budget = IB.ClaudeBudget(store, NOW, 300)
    budget.used = 5
    with pytest.raises(ProviderError):
        BR.counted_json(pool, budget, "s", "u", 100)
    assert budget.used == 5


def test_the_budget_is_a_calendar_month(store):
    b = IB.ClaudeBudget(store, "2026-12-31T23:59:00Z", 300)
    c = IB.ClaudeBudget(store, "2027-01-01T00:00:00Z", 300)
    assert b.month == "2026-12" and c.month == "2027-01"


# ---- 2.2 each review counter counts only what its name says ------------------------------------------------------------------------------

def _rv(body, i, who="A"):
    return {"id": f"RV-{i}", "body": body, "reviewer": who, "date": "2026-12-01", "rating": 5}


def test_each_cleanup_counter_counts_only_its_own_kind():
    rows = [_rv(HEADER, 1), _rv(f"Great fit {LABELS}", 2), _rv("Spaced   out    words here", 3), _rv("Plain and fine", 4), _rv("Plain and fine", 4)]
    kept, c = R.clean_detail(rows)
    assert c == {"headers": 1, "duplicates": 1, "labels": 1, "whitespace": 1} and len(kept) == 3
    assert [r["body"] for r in kept][:2] == ["Great fit", "Spaced out words here"]
    assert R.clean(rows)[1:] == (2, 2)                                                                 # the old three-number form: dropped = headers + duplicates, repaired = labels + whitespace


def test_the_counters_are_stored_separately_and_printed(store):
    slug = "swoveralls"
    store.write_extra(slug, "reviews", {"reviews": [_rv(HEADER, 1), _rv(f"Great fit {LABELS}", 2), _rv("Spaced   out", 3)]})
    data = R.load(store, slug)
    assert (data["widget_header_dropped"], data["widget_labels_stripped"], data["whitespace_only_changed"]) == (1, 1, 1) and data["duplicates_merged"] == 0
    R.merge(store, slug, [], "", NOW)
    line = R.counter_line(slug, store.read_extra(slug, "reviews"))
    assert "1 widget header(s) dropped" in line and "0 duplicate(s) merged" in line and "1 review(s) with a scale-label block removed" in line and "1 review(s) whose only change was spacing" in line
    assert R.load(store, slug)["widget_labels_stripped"] == 1                                          # loading again adds nothing: the store is already clean


def test_the_reviews_collector_prints_the_counters():
    text = (ROOT / "contentintel" / "reviews_cli.py").read_text(encoding="utf-8")
    assert "R.counter_line(slug, R.load(store, slug))" in text


# ---- 2.5 small code fixes ----------------------------------------------------------------------------------------------------------------

def test_a_label_block_that_ends_at_runs_small_or_true_to_size_is_taken_off_and_a_customers_own_words_stay():
    head = "Comfort Not comfortable Comfiest Thing Ever Quality Poor Quality Highest Quality Fit "
    assert R.strip_labels(head + "Runs small Great robe") == "Great robe"
    assert R.strip_labels(head + "Runs small True to size Soft and warm") == "Soft and warm"
    assert R.strip_labels(head + "Runs small True to size Runs large Love it, True to size.") == "Love it, True to size."
    assert R.strip_labels(head + "Runs large True to size for me") == "True to size for me"


@pytest.mark.parametrize("word", ["hug", "hugs", "hugged", "hold", "holds", "held"])
def test_the_bare_hug_and_hold_forms_are_people_words(word):
    assert DM._PEOPLE.search(f"a mom and baby {word} each other")
    assert DM._PEOPLE.search(word)


def test_the_stale_budget_comment_is_gone():
    assert "6.00 of the 20 dollars at 4 w" not in (ROOT / "tests" / "test_update65.py").read_text(encoding="utf-8")


# ---- 2.6 retention: yt-dlp's own message, and no leftover folder ------------------------------------------------------------------------

def test_a_failure_carries_ytdlps_own_message_with_secrets_scrubbed():
    err = classify("ERROR: [youtube] abc: Video unavailable. The provided YouTube account cookies are no longer valid. They have likely been rotated in the browser as a safety measure. sid=SECRETVALUE1234567890", 1)
    assert err.code == K.NOT_FOUND and "no longer valid" in err.detail and len(err.detail) <= 1500
    assert "SECRETVALUE1234567890" not in err.detail


def test_retention_prints_the_full_message_and_removes_the_cookie_folder(tmp_path, monkeypatch, capsys):
    import contentintel.ytdlp_youtube as YT
    made = []
    real = learning.youtube_cookie_file

    def recording(text, path=None):
        got = real(text, path)
        made.append(got[0])
        return got
    monkeypatch.setattr(learning, "youtube_cookie_file", recording)

    def refuse(self, target):
        raise classify("ERROR: Video unavailable. The provided YouTube account cookies are no longer valid. They have likely been rotated", 1)
    monkeypatch.setattr(YT.YtDlpYouTube, "info", refuse)
    monkeypatch.setenv("YOUTUBE_COOKIES", '[{"domain": ".youtube.com", "name": "SID", "value": "x", "path": "/", "secure": true, "expirationDate": 2000000000}]')
    store = SimpleNamespace(write_extra=lambda *a, **k: None, read_extra=lambda *a, **k: None)
    args = SimpleNamespace(action="retention", brand="b", url="https://www.youtube.com/watch?v=x", file="", seconds=0.0)
    code = learning.run_learn(args, store, NOW)
    out = capsys.readouterr().out
    assert code == 1 and "yt-dlp's own message (secrets scrubbed)" in out and "no longer valid" in out and "PRIVATE window" in out
    assert made and made[0] and not os.path.exists(os.path.dirname(made[0]))


# ---- 2.7 the Sessions check tries the login-session secret first ------------------------------------------------------------------------

def _cookie_export(sid):
    return ('[{"domain": ".instagram.com", "name": "sessionid", "value": "%s", "path": "/", "secure": true, "expirationDate": 2000000000},'
            ' {"domain": ".instagram.com", "name": "csrftoken", "value": "c", "path": "/", "secure": true, "expirationDate": 2000000000}]') % sid


def test_the_instagram_login_session_is_tried_first_and_the_old_capture_second():
    both = {"INSTAGRAM_LOGIN_SESSION": _cookie_export("NEW"), "INSTAGRAM_SESSION_B64": _cookie_export("OLD")}
    assert S.load("instagram", both, NOW).from_secret == "INSTAGRAM_LOGIN_SESSION"
    assert S.load("instagram", {"INSTAGRAM_SESSION_B64": _cookie_export("OLD")}, NOW).from_secret == "INSTAGRAM_SESSION_B64"
    broken = {"INSTAGRAM_LOGIN_SESSION": "not json at all", "INSTAGRAM_SESSION_B64": _cookie_export("OLD")}
    assert S.load("instagram", broken, NOW).from_secret == "INSTAGRAM_SESSION_B64"                    # an unusable login session does not hide a usable capture
    with pytest.raises(K.Failure, match="INSTAGRAM_LOGIN_SESSION"):
        S.load("instagram", {"INSTAGRAM_LOGIN_SESSION": "not json at all"}, NOW)
    with pytest.raises(K.Failure, match="INSTAGRAM_LOGIN_SESSION is not set, and INSTAGRAM_SESSION_B64 is not set"):
        S.load("instagram", {}, NOW)


def test_the_sessions_workflow_hands_the_login_session_to_the_check():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "sessions.yml").read_text(encoding="utf-8"))
    envs = [step.get("env") or {} for job in wf["jobs"].values() for step in job["steps"] if step.get("id") == "run"]
    assert len(envs) == 1 and envs[0]["INSTAGRAM_LOGIN_SESSION"] == "${{ secrets.INSTAGRAM_LOGIN_SESSION }}" and envs[0]["INSTAGRAM_SESSION_B64"] == "${{ secrets.INSTAGRAM_SESSION_B64 }}"


# ---- 2.8 v2ex and bilibili: which input reads them, and a bad dispatch fails fast ------------------------------------------------------

def _args(channel, what):
    return SimpleNamespace(ar_channel=channel, what=what, query="", url="", param=[], day=None)


def test_a_wrong_action_for_the_channel_fails_fast_and_names_the_input(capsys):
    code = OC._agentreach(_args("v2ex", "search"), None, None, None, [], NOW)
    out = capsys.readouterr().out
    assert code == 1 and out.count("Error:") == 1 and "v2ex has no connected action 'search'" in out and "'what' input (WHAT)" in out and "hot, node, read, user" in out and "'ar_channel' input" in out


def test_the_workflow_offers_the_v2ex_and_bilibili_actions():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "observatory.yml").read_text(encoding="utf-8"))
    options = wf[True]["workflow_dispatch"]["inputs"]["what"]["options"] if True in wf else wf["on"]["workflow_dispatch"]["inputs"]["what"]["options"]
    assert {"hot", "node", "read", "user"} <= set(options)


# ---- 4.2 / 4.3 -------------------------------------------------------------------------------------------------------------------------

def test_the_acceptance_reddit_probe_asks_for_the_size_collect_proved(monkeypatch):
    """Replaced in F24 2.3: the size was never the cause of the HTTP 400 (the actor said 'searches require a sessionToken'); the probe is back at one item and sends the stored session's token as Collect does (see test_followup27)."""
    import contentintel.session_live as SL
    seen = {}

    class Client:
        def run(self, actor, payload, max_items, max_cost_usd):
            seen.update(actor=actor, payload=payload, max_items=max_items)
            return [{"id": "x"}]
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    SL.apify_rows("reddit", "https://www.reddit.com/r/test/", Client(), environ={"REDDIT_SESSION_B64": '[{"domain": ".reddit.com", "name": "reddit_session", "value": "tok", "path": "/"}]'})
    assert seen["actor"] == "trudax/reddit-scraper-lite" and seen["max_items"] == 1 and seen["payload"]["maxItems"] == 1 and seen["payload"]["sessionToken"] == "tok"


def test_the_mpt_job_retries_the_apt_install_and_fails_only_when_the_tools_are_still_missing():
    text = (ROOT / ".github" / "workflows" / "mpt-job.yml").read_text(encoding="utf-8")
    assert "for attempt in 1 2 3; do" in text and "ffmpeg imagemagick && break" in text and "could not be installed from apt after 3 attempts" in text


# ---- item 10 the deliberate wrong-password proof -----------------------------------------------------------------------------------------

class _Recorder(OM.OmniRouteSidecar):
    def __init__(self):
        super().__init__("/nowhere", sleep=lambda s: None)
        self.sent = []

    def _request(self, method, path, body=None, headers=None, timeout=20):
        if path == "/api/auth/login":
            self.sent.append(body["password"])
            return (200, {"success": True}) if body["password"] == self.password else (401, {"error": "Invalid password"})
        return 201, {"key": "k"}


def test_the_proof_switch_is_off_by_default_and_sends_the_real_password(monkeypatch):
    monkeypatch.delenv("CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS", raising=False)
    side = _Recorder()
    side.starts_made = 1
    assert side.proof_wrong_starts == 0 and side.bootstrap() == "k" and side.sent == [side.password]


def test_the_proof_switch_sends_a_wrong_password_on_the_first_start_only_and_says_so(monkeypatch):
    monkeypatch.setenv("CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS", "1")
    side = _Recorder()
    side.starts_made = 1
    with pytest.raises(OM.OmniRouteError, match=r"refused the login.*PROOF RUN: start 1 was sent a deliberately wrong password"):
        side.bootstrap()
    assert len(side.sent) == OM.LOGIN_ATTEMPTS and side.password not in side.sent
    side.starts_made = 2
    assert side.bootstrap() == "k"                                                                      # the second start gets the real password and recovers


def test_every_real_start_is_counted_so_the_proof_knows_which_start_it_is_on(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS", "1")
    launcher = tmp_path / "bin" / "omniroute.mjs"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("//", encoding="utf-8")
    side = OM.OmniRouteSidecar(str(tmp_path), popen=lambda *a, **k: SimpleNamespace(poll=lambda: None), sleep=lambda s: None)
    side.start(1234, tmp_path / "d1", tmp_path / "l.log")
    assert side.starts_made == 1
    side.start(1234, tmp_path / "d2", tmp_path / "l.log")
    assert side.starts_made == 2


def test_proof_two_also_refuses_the_second_start(monkeypatch):
    monkeypatch.setenv("CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS", "2")
    side = _Recorder()
    for start in (1, 2):
        side.starts_made = start
        with pytest.raises(OM.OmniRouteError, match="PROOF RUN"):
            side.bootstrap()
    side.starts_made = 3
    assert side.bootstrap() == "k"


def test_the_gateway_workflow_has_the_proof_input_off_by_default():
    text = (ROOT / ".github" / "workflows" / "ai-gateway.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
    assert inputs["omniroute_proof"]["default"] == "0" and "CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS: ${{ inputs.omniroute_proof }}" in text


# ---- 3.2 the SEO lane's measured order ---------------------------------------------------------------------------------------------------

def test_the_seo_lane_starts_in_the_measured_order_and_groq_oss_is_last():
    lanes = yaml.safe_load((ROOT / "ai_lanes.yaml").read_text(encoding="utf-8"))
    lane = (lanes.get("lanes") or lanes)["seo_terms_json"]
    models = [c["model"] for c in lane["chain"]]
    assert models[:6] == ["pollinations/openai-fast", "bazaarlink/auto:free", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "aihorde/any", "pollinations/mistral", "requesty/google/gemma-4-31b-it"]
    assert models[-1] == "openai/gpt-oss-120b" and len(models) == len(set(models))
    assert "RANKING NOT YET MEASURED" in lane["description"]                                           # still pinned by test_ai_config: the daily health run has not measured this lane


def test_the_sabotage_counts_in_the_docstrings_are_the_counts_that_run():
    sys.path.insert(0, str(ROOT / "tests" / "sabotage"))
    from retargets69 import RETIRED as R69
    from retargets74 import RETIRED as R74
    assert len(R69) + len(R74) == 5
    text = (ROOT / "tests" / "sabotage" / "retargets69.py").read_text(encoding="utf-8")
    assert "1,884 entries, of which 1,879 run" in text
    assert "1,879 of them run" in (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def test_the_edited_workflows_are_valid_yaml():
    for name in ("mpt-job.yml", "sessions.yml", "observatory.yml", "ai-gateway.yml", "tests.yml"):
        assert yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
