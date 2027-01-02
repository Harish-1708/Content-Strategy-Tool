"""v23 (Follow-up 24): the live test of v22, each defect pinned, and the Remotion render. Every assertion here fails if the behaviour it names is broken (the U79A sabotage list breaks each one on purpose)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from contentintel import apify as APIFY
from contentintel import brief as BR
from contentintel import contract as K
from contentintel import ideabank as IB
from contentintel import intel_cli
from contentintel import learning
from contentintel import remotion_render as RR
from contentintel import research as RES
from contentintel import reviews as R
from contentintel import session_live as SL
from contentintel import services as SV
from contentintel import storyboard_render as SBR
from contentintel.observatory import commands as OC
from contentintel.store import Store
from contentintel.ytdlp_youtube import YtDlpYouTube, classify

from conftest import BRIEFS_DIR
from contentintel import rules as RU
from test_brief import claude_with, concept, good_brief, items_of, make, products_for, BAD
from test_collectors import NOW
from test_sheets import baselined

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture
def ruleset():
    return RU.load_ruleset(BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")


@pytest.fixture
def store(tmp_path, swov):
    s = Store(tmp_path / "data")
    baselined(swov, s, "swoveralls_full_72.json", 72)
    return s


@pytest.fixture
def usable(monkeypatch):
    monkeypatch.setattr(BR, "catalogue_state", lambda slug, store, now: {"usable": True, "reasons": []})


# ---- 2.1 the Brief: ask drift, the repair loop, the automatic revision ----------------------------------------------------------------------

ASK = "Create a static ad brief as a holiday gift for mums"


def _mum(**over):
    return concept(hook="A cosy gift she will love, mum", **over)


def test_the_ask_names_its_audience_and_every_concept_must_name_it():
    assert BR.ask_audience(ASK) == "mum" and BR.ask_audience("a gift for the dads") == "dad" and BR.ask_audience("a short video for the overalls") == "" and BR.ask_audience("") == ""
    brief = good_brief(concepts=[_mum(), concept(name="Dad reacts", hook="Dad opens his sweatpants"), concept(name="Third", hook="A gift for the man who has everything")])
    found = BR.ask_findings(brief, ASK)
    assert [f["where"] for f in found] == ["concept 2 (Dad reacts)", "concept 3 (Third)"] and all(f["rule"] == "ask_audience" and f["severity"] == "error" for f in found)
    assert "mums" in found[0]["message"] and BR.ask_findings(brief, "a short video for the overalls") == [] and BR.ask_findings(good_brief(concepts=[_mum(), _mum(name="Two")]), ASK) == []
    assert BR.ask_findings(good_brief(concepts=[concept(never=["never say mum"], hook="Soft overalls")]), ASK) != []          # the never list does not count as speaking to her


def _write(store, swov, ruleset, claude, ask, settings=None):
    return BR.write_brief(claude, swov, ask, items_of(store), products_for(store, ruleset), ruleset, settings or IB.IdeaBankSettings(), IB.ClaudeBudget(store, NOW, 100))


TWO_BAD = good_brief(concepts=[concept(hook="Sweatpants wow!"), concept(name="Second", hook="Dad wow!")])
ONE_BAD = good_brief(concepts=[concept(hook="Sweatpants that zip up"), concept(name="Second", hook="Dad wow!")])


def test_the_repair_runs_until_no_error_is_left_not_once(store, swov, ruleset):
    claude = claude_with(TWO_BAD, ONE_BAD, good_brief())
    brief, violations, notes, calls = _write(store, swov, ruleset, claude, "Father's Day")
    assert violations == [] and calls == 3 and len(claude.json_calls) == 3
    assert notes[0].startswith("one repair pass: 1 rule error(s)") and notes[1].startswith("repair pass 2: 0 rule error(s)")


def test_the_repair_stops_when_a_pass_changes_nothing_or_makes_it_worse(store, swov, ruleset):
    claude = claude_with(TWO_BAD, TWO_BAD, good_brief())
    _, violations, notes, calls = _write(store, swov, ruleset, claude, "Father's Day")
    assert len(violations) == 2 and calls == 2 and len(claude.json_answers) == 1                  # no third call: the same two errors came back
    worse = good_brief(concepts=[concept(hook="a b!"), concept(name="S", hook="c d!"), concept(name="T", hook="e f!")])
    claude = claude_with(ONE_BAD, worse, good_brief())
    _, violations, notes, calls = _write(store, swov, ruleset, claude, "Father's Day")
    assert len(violations) == 1 and calls == 2 and "the repair made the brief worse and was not used" in notes and len(claude.json_answers) == 1


def test_the_repair_pass_limit_is_a_setting(store, swov, ruleset):
    claude = claude_with(TWO_BAD, ONE_BAD, good_brief())
    _, violations, notes, calls = _write(store, swov, ruleset, claude, "Father's Day", IB.IdeaBankSettings(brief_repair_passes=1))
    assert len(violations) == 1 and calls == 2 and len(claude.json_answers) == 1
    assert IB.IdeaBankSettings().brief_repair_passes == 3 and IB.IdeaBankSettings().brief_auto_revisions == 2


def test_a_brief_that_drifted_from_the_ask_is_repaired_before_it_is_saved(store, swov, ruleset):
    drifted = good_brief(concepts=[_mum(), concept(name="Dad reacts", hook="Dad opens his sweatpants"), concept(name="Third", hook="A gift for the man who has everything")])
    claude = claude_with(drifted, good_brief(concepts=[_mum(), _mum(name="Two"), _mum(name="Three")]))
    brief, violations, notes, calls = _write(store, swov, ruleset, claude, ASK)
    assert violations == [] and calls == 2 and [c["name"] for c in brief["concepts"]] == ["Comfort switch", "Two", "Three"]
    told = claude.json_calls[1][1]
    assert f"The ask: {ASK}" in told and "concept 2 (Dad reacts)" in told and "never names or speaks to them" in told           # the repair is told the ask and which concepts to rewrite


def test_a_repair_that_drifts_further_from_the_ask_is_not_used(store, swov, ruleset):
    two = good_brief(concepts=[_mum(), concept(name="Dad reacts", hook="Dad opens his sweatpants"), concept(name="Third", hook="A gift for the man who has everything")])
    three = good_brief(concepts=[concept(name="A", hook="For him"), concept(name="Dad reacts", hook="Dad opens his sweatpants"), concept(name="Third", hook="A gift for the man who has everything")])
    claude = claude_with(two, three, good_brief())
    brief, violations, notes, calls = _write(store, swov, ruleset, claude, ASK)
    assert [c["name"] for c in brief["concepts"]] == ["Comfort switch", "Dad reacts", "Third"] and len(violations) == 2 and "the repair made the brief worse and was not used" in notes and calls == 2


def test_the_settings_file_loads_the_new_brief_limits():
    s = IB.load_settings(str(ROOT / "research.yaml"))
    assert (s.brief_max_calls, s.brief_repair_passes, s.brief_auto_revisions) == (12, 3, 2)


REVISE = {"verdict": "revise", "problems": [{"where": "concept 1", "issue": "It does not confirm the ask"}], "checklist": {}}
PASS = {"verdict": "pass", "problems": [], "checklist": {}}


def test_a_brief_the_reviewer_rejects_is_revised_by_the_tool_before_it_is_saved(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), REVISE, good_brief(title="Revised"), PASS)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings())
    assert record["status"] == "ready" and record["content"]["title"] == "Revised" and record["review"]["verdict"] == "pass" and len(claude.json_calls) == 4
    assert any(n.startswith("automatic revision 1: 0 error(s) and no revise verdict left") for n in record["notes"])
    assert "It does not confirm the ask" in claude.json_calls[2][1] and "(independent reviewer)" in claude.json_calls[2][1]             # the revision is told what the reviewer said


def test_an_automatic_revision_that_is_worse_is_not_used_and_the_limit_is_a_setting(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), REVISE, BAD, BAD, PASS)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings())
    assert record["status"] == "needs review" and record["content"]["title"] == "Father's Day comfort" and any("automatic revision 1 was not better and was not used" in n for n in record["notes"])          # ANSWERS M11: the note now gives the errors, the verdict and the reviewer problems it compared
    claude = claude_with(good_brief(), REVISE)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=0))
    assert record["status"] == "needs review" and len(claude.json_calls) == 2 and not any("automatic revision" in n for n in record["notes"])


def test_the_automatic_revisions_stop_at_their_limit_and_at_the_call_limit(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), REVISE, good_brief(), REVISE, good_brief(), REVISE)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=2))
    assert record["status"] == "needs review" and len(claude.json_calls) == 6 and sum(1 for n in record["notes"] if n.startswith("automatic revision")) == 2
    claude = claude_with(good_brief(), REVISE)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_max_calls=1))
    assert len(claude.json_calls) == 2 and any("the 1-call limit for one brief is used" in n for n in record["notes"])


# ---- 2.2 Observatory: the CLI choices and an action with no input ----------------------------------------------------------------------

def test_the_command_line_accepts_every_action_the_catalogue_connects():
    import argparse
    p = argparse.ArgumentParser()
    OC.add_arguments(p)
    for what in ("hot", "node", "user", "read", "search"):
        assert p.parse_args(["agentreach", "--what", what]).what == what
    with pytest.raises(SystemExit):
        p.parse_args(["agentreach", "--what", "no-such-action"])


def test_an_action_with_no_input_runs_instead_of_dying_on_the_first_parameter(monkeypatch, capsys):
    class Cli:
        needs_browser, environ = False, {}

        def call_action(self, channel, what, clean, argv, fallback):
            self.seen = (channel, what, dict(clean))
            return [{"title": "A hot topic", "url": "https://www.v2ex.com/t/1"}]
    cli = Cli()
    monkeypatch.setattr(SV, "agent_reach_client", lambda *a, **k: cli)
    ledger = MagicMock()
    ledger.is_paused.return_value = None
    ledger.status.return_value = {}
    store = MagicMock()
    args = SimpleNamespace(ar_channel="v2ex", what="hot", query="", url="", param=[], day=None, sources_config=str(ROOT / "sources.yaml"))
    code = OC._agentreach(args, store, ledger, {"instagram": {"timeout_seconds": 5}}, [SimpleNamespace(slug="b", name="B")], "2026-12-10T10:00:00Z")
    out = capsys.readouterr().out
    assert code == 0 and cli.seen[:2] == ("v2ex", "hot") and "1 result(s)" in out and "A hot topic" in out and store.append_collected.called
    args = SimpleNamespace(ar_channel="v2ex", what="read", query="", url="", param=[], day=None, sources_config=str(ROOT / "sources.yaml"))
    assert OC._agentreach(args, store, ledger, {"instagram": {"timeout_seconds": 5}}, [SimpleNamespace(slug="b", name="B")], "2026-12-10T10:00:00Z") == 1 and "read needs --url" in capsys.readouterr().out


# ---- 2.3 Acceptance Reddit: the stored session token -------------------------------------------------------------------------------------

def _reddit_env(*values):
    cookies = [{"domain": ".reddit.com", "name": name, "value": value, "path": "/"} for name, value in zip(("reddit_session", "token_v2"), values)]
    return {"REDDIT_SESSION_B64": json.dumps(cookies)}


def test_the_reddit_probe_sends_the_stored_session_token_and_one_item(monkeypatch):
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    seen = []

    class Client:
        def run(self, actor, payload, max_items, max_cost_usd):
            seen.append((payload, max_items))
            return [{"text": "a post"}]
    rows = SL.apify_rows("reddit", "https://www.reddit.com/r/test/", Client(), environ=_reddit_env("tok-A", "tok-B"))
    assert seen == [(seen[0][0], 1)] and seen[0][0]["sessionToken"] == "tok-A" and seen[0][0]["maxItems"] == 1 and rows and rows[0]["actor"] == "trudax/reddit-scraper-lite"


def test_the_reddit_probe_tries_the_next_token_when_the_actor_refuses_the_first_and_never_prints_one(monkeypatch):
    monkeypatch.setattr(SL, "reddit_held", lambda: False)
    tried = []

    class Client:
        def run(self, actor, payload, max_items, max_cost_usd):
            tried.append(payload["sessionToken"])
            if payload["sessionToken"] == "tok-A":
                raise RuntimeError("HTTP 400: Invalid input - searches require a sessionToken (tok-A)")
            return [{"text": "a post"}]
    assert SL.apify_rows("reddit", "https://www.reddit.com/r/test/", Client(), environ=_reddit_env("tok-A", "tok-B"))
    assert tried == ["tok-A", "tok-B"]

    class Refusing:
        def run(self, actor, payload, max_items, max_cost_usd):
            raise RuntimeError(f"HTTP 400: Invalid input - sessionToken {payload['sessionToken']}")
    with pytest.raises(K.Failure) as info:
        SL.apify_rows("reddit", "https://www.reddit.com/r/test/", Refusing(), environ=_reddit_env("tok-A", "tok-B"))
    assert "tok-A" not in str(info.value) and "tok-B" not in str(info.value) and "[token]" in str(info.value) and "tried 2 stored session token(s)" in str(info.value)


def test_the_reddit_probe_without_a_stored_session_says_what_to_capture_and_asks_apify_nothing(monkeypatch):
    monkeypatch.setattr(SL, "reddit_held", lambda: False)

    class Never:
        def run(self, *a, **k):
            raise AssertionError("Apify must not be called without a token")
    with pytest.raises(K.Failure, match="REDDIT_SESSION_B64"):
        SL.apify_rows("reddit", "https://www.reddit.com/r/test/", Never(), environ={})
    assert SL.apify_rows.__defaults__[-1] is None                                       # the environment is read at call time, not frozen at import


def test_the_acceptance_workflow_hands_the_reddit_session_to_the_run():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "acceptance.yml").read_text(encoding="utf-8"))
    step = [s for job in wf["jobs"].values() for s in job["steps"] if s.get("name") == "Check each route"]
    assert len(step) == 1 and step[0]["env"]["REDDIT_SESSION_B64"] == "${{ secrets.REDDIT_SESSION_B64 }}" and step[0]["env"]["APIFY_TOKEN"]          # the step that makes the Apify Reddit read gets the token source


# ---- 2.4 the retention message ---------------------------------------------------------------------------------------------------------

FORMAT_ERROR = "ERROR: [youtube] _4D31xgTi0o: Requested format is not available. Use --list-formats for a list of available formats"


def test_a_format_error_is_never_called_a_missing_video():
    failure = classify(FORMAT_ERROR, 1)
    assert failure.code == K.UPSTREAM_BROKEN and "video is not available" not in str(failure) and "format problem, not a missing video" in str(failure) and "Requested format is not available" in failure.detail
    assert classify("ERROR: [youtube] abc: This video is not available", 1).code == K.NOT_FOUND and str(classify("ERROR: Video unavailable", 1)) == "YouTube says this video is not available"
    assert classify("Sign in to confirm you're not a bot", 1).code == K.PLATFORM_BLOCKED


def test_the_video_read_for_retention_asks_for_the_metadata_only():
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout=json.dumps({"id": "x", "heatmap": []}) + "\n", stderr="")
    YtDlpYouTube(run=run, installed=True).info("x")
    assert "--ignore-no-formats-error" in calls[0] and "--skip-download" in calls[0]


def _retention_run(monkeypatch, capsys, message):
    import contentintel.ytdlp_youtube as YT

    def refuse(self, target):
        raise classify(message, 1)
    monkeypatch.setattr(YT.YtDlpYouTube, "info", refuse)
    monkeypatch.setenv("YOUTUBE_COOKIES", '[{"domain": ".youtube.com", "name": "SID", "value": "x", "path": "/", "secure": true, "expirationDate": 2000000000}]')
    store = SimpleNamespace(write_extra=lambda *a, **k: None, read_extra=lambda *a, **k: None)
    code = learning.run_learn(SimpleNamespace(action="retention", brand="b", url="https://www.youtube.com/watch?v=x", file="", seconds=0.0), store, NOW)
    return code, capsys.readouterr().out


def test_a_format_error_prints_the_full_message_and_no_cookie_advice(monkeypatch, capsys):
    code, out = _retention_run(monkeypatch, capsys, FORMAT_ERROR)
    assert code == 1 and "yt-dlp could not read" in out and "Requested format is not available" in out                  # the full message is printed
    assert "format problem, not a missing video" in out and "this is a FORMAT message, not a missing video" in out and "Studio CSV route" in out
    assert "PRIVATE window" not in out and "rotated" not in out and "video is not available" not in out                  # the format error is not blamed on the session


def test_the_cookie_advice_is_a_likely_cause_not_a_fact(monkeypatch, capsys):
    code, out = _retention_run(monkeypatch, capsys, "ERROR: Video unavailable. The provided YouTube account cookies are no longer valid. They have likely been rotated in the browser")
    assert code == 1 and "A likely cause (not proven here) is that YouTube rotated the session" in out and "is rotated by YouTube within minutes" not in out and "Studio CSV route" in out and "FORMAT message" not in out


# ---- 2.5 the stored review counters ------------------------------------------------------------------------------------------------------

def _stored(tmp_path, slug, labels):
    store = Store(tmp_path / "data")
    store.write_extra(slug, "reviews", {"reviews": [], "widget_header_dropped": 26, "widget_labels_stripped": labels})
    return store


def test_the_counter_correction_only_shows_the_change_until_the_owner_confirms(tmp_path):
    store = _stored(tmp_path, "duderobe", 345)
    line, changed = R.correct_counters(store, "duderobe", NOW)
    assert not changed and "WOULD change" in line and "widget_labels_stripped: 345 -> 0" in line and "whitespace_only_changed: absent -> 345" in line
    assert store.read_extra("duderobe", "reviews")["widget_labels_stripped"] == 345
    line, changed = R.correct_counters(store, "duderobe", NOW, confirm=True)
    data = store.read_extra("duderobe", "reviews")
    assert changed and data["widget_labels_stripped"] == 0 and data["whitespace_only_changed"] == 345 and data["widget_header_dropped"] == 26 and data["counters_corrected"]["at"] == NOW
    assert "duplicates_merged" not in data
    again, changed = R.correct_counters(store, "duderobe", NOW, confirm=True)
    assert not changed and "already corrected" in again and store.read_extra("duderobe", "reviews")["whitespace_only_changed"] == 345
    assert "0 review(s) with a scale-label block removed, 345 review(s) whose only change was spacing" in R.counter_line("duderobe", store.read_extra("duderobe", "reviews"))


def test_the_counter_correction_values_and_its_guards(tmp_path):
    assert {k: (v["now"]["widget_labels_stripped"], v["now"]["whitespace_only_changed"]) for k, v in R.COUNTER_CORRECTIONS.items()} == {"duderobe": (0, 345), "swoveralls": (188, 24), "defi_snacks": (0, 4)}
    store = _stored(tmp_path, "swoveralls", 300)                                              # a counter that has moved since is never overwritten
    line, changed = R.correct_counters(store, "swoveralls", NOW, confirm=True)
    assert not changed and "not the value this correction expects" in line and store.read_extra("swoveralls", "reviews")["widget_labels_stripped"] == 300
    assert not R.correct_counters(store, "unknown-brand", NOW, confirm=True)[1]


def test_the_counter_correction_is_off_by_default_in_the_command_and_the_workflow(tmp_path):
    from contentintel import reviews_cli
    import argparse
    p = argparse.ArgumentParser()
    reviews_cli.add_arguments(p) if hasattr(reviews_cli, "add_arguments") else None
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "reviews.yml").read_text(encoding="utf-8"))
    inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
    assert "correct-counters" in inputs["action"]["options"] and inputs["confirm_rewrite"]["default"] is False and inputs["action"]["default"] == "collect"
    store = _stored(tmp_path, "defi_snacks", 4)
    args = SimpleNamespace(action="correct-counters", brand="defi_snacks", brands_dir="brands")
    reviews_cli.run_reviews(args, store, NOW, get=lambda u: "")
    assert store.read_extra("defi_snacks", "reviews")["widget_labels_stripped"] == 4
    args.confirm_rewrite = True
    reviews_cli.run_reviews(args, store, NOW, get=lambda u: "")
    assert store.read_extra("defi_snacks", "reviews")["widget_labels_stripped"] == 0 and store.read_extra("defi_snacks", "reviews")["whitespace_only_changed"] == 4


# ---- 2.6 apify-budget: the billing cycles against the counters --------------------------------------------------------------------------

def test_a_cycle_start_is_one_month_before_its_end():
    assert APIFY.cycle_start("2026-12-20") == "2026-11-20" and APIFY.cycle_start("2027-01-01") == "2026-12-01" and APIFY.cycle_start("2026-03-31") == "2026-02-28" and APIFY.cycle_start("nonsense") == ""


READINGS = [{"used": 2.0, "limit": 5.0, "ends": "2026-12-20"}, {"used": 2.0, "limit": 5.0, "ends": "2026-12-15"}, {"used": 2.0, "limit": 5.0, "ends": "2026-12-18"}, {"used": 3.45, "limit": 5.0, "ends": "2027-01-01"}]


def test_the_reconciliation_says_the_counters_and_the_billing_cover_different_periods_and_waits_for_history():
    lines = APIFY.reconcile_lines(READINGS, {}, "2026-12-10")
    text = "\n".join(lines)
    assert "key 1: 2026-11-20, key 2: 2026-11-15, key 3: 2026-11-18, key 4: 2026-12-01" in text and "not compared as they are" in text and "is empty (it begins with this version)" in text and "can first be counted by the first run on or after 2027-01-01" in text
    assert "starts 2026-12-02" in "\n".join(APIFY.reconcile_lines(READINGS, {"2026-12-02": 5}, "2026-12-10"))


def test_the_reconciliation_counts_the_items_inside_the_window_and_flags_billing_over_the_ceiling():
    daily = {"2026-11-14": 999, "2026-11-15": 400, "2026-12-01": 600, "2026-12-09": 428}
    text = "\n".join(APIFY.reconcile_lines(READINGS, daily, "2026-12-10"))
    assert "1428 item(s) counted from 2026-11-15 to 2026-12-10" in text and "= $7.14 at most" in text and "billed $9.45" in text and "OVER the ceiling" in text
    ok = "\n".join(APIFY.reconcile_lines([{"used": 5.0, "limit": 5.0, "ends": "2026-12-20"}], {"2026-11-20": 2000}, "2026-12-10"))
    assert "= $10.00 at most" in ok and "consistent" in ok and "OVER" not in ok


def test_the_ledger_keeps_a_day_by_day_history_of_the_shared_apify_counter(tmp_path):
    led = RES.Ledger({}, "2026-12")
    led.today_fn = lambda: "2026-12-10"
    led.charge("apify_items", 5)
    led.charge("voice_apify_items", 3)
    led.charge("apify_items", 2)
    assert led.usage["apify_daily"] == {"2026-12-10": 7} and led.month_used("apify_items") == 7
    for n in range(80):
        led.today_fn = (lambda n=n: f"2026-{(n // 28) + 1:02d}-{(n % 28) + 1:02d}")
        led.charge("apify_items", 1)
    assert len(led.usage["apify_daily"]) == RES.Ledger.DAILY_KEPT


def test_the_reconciliation_since_the_last_reading_compares_the_billing_with_the_counters_in_between():
    prev = {"at": "2026-12-10", "used": [2.0, 2.0, 2.0, 3.45], "items": 1000}
    now = [{"used": 2.5, "limit": 5.0}, {"used": 2.0, "limit": 5.0}, {"used": 2.1, "limit": 5.0}, {"used": 3.45, "limit": 5.0}]
    text = "\n".join(APIFY.delta_lines(now, prev, 1200, "2026-12-11"))
    assert "Apify billed +$0.60" in text and "counters added 200 item(s)" in text and "= $1.000 at most" in text and "consistent" in text and "OVER" not in text
    over = "\n".join(APIFY.delta_lines(now, prev, 1050, "2026-12-11"))
    assert "= $0.250 at most" in over and "OVER the ceiling" in over
    renewed = "\n".join(APIFY.delta_lines([{"used": 0.1, "limit": 5.0}] + now[1:], prev, 1200, "2026-12-11"))
    assert "key(s) 1 renewed their cycle" in renewed and "cannot be compared" in renewed and "billed +" not in renewed
    assert "no earlier reading is stored yet" in "\n".join(APIFY.delta_lines(now, None, 5, "2026-12-11"))
    assert "could not be read" in "\n".join(APIFY.delta_lines([None] + now[1:], prev, 1200, "2026-12-11")) and "number of keys changed" in "\n".join(APIFY.delta_lines(now[:2], prev, 1200, "2026-12-11"))


def test_the_apify_budget_command_prints_the_reconciliation(monkeypatch, tmp_path, capsys):
    from contentintel import research_tools as RT

    class Client:
        clients = []

        def usages(self):
            return READINGS
    monkeypatch.setattr(RT.apify_mod, "build_apify", lambda environ: Client())
    monkeypatch.setattr(RT.apify_mod, "budget_report", lambda client, today="": (["Apify budget this cycle: x"], 3.55))
    store = Store(tmp_path / "data")
    usage = store.load_usage()
    usage["apify_daily"] = {"2026-11-15": 1428}
    store.save_usage(usage)
    code = RT.run_apify_budget(SimpleNamespace(data_dir=str(tmp_path / "data")), environ={"APIFY_TOKEN": "x"})
    out = capsys.readouterr().out
    assert code == 0 and "reconcile:" in out and "1428 item(s) counted from 2026-11-15" in out and "no earlier reading is stored yet" in out
    assert store.load_usage()["apify_billed_last"]["used"] == [2.0, 2.0, 2.0, 3.45]                       # this run stored its reading
    RT.run_apify_budget(SimpleNamespace(data_dir=str(tmp_path / "data")), environ={"APIFY_TOKEN": "x"})
    assert "Apify billed +$0.00" in capsys.readouterr().out                                                # the next run compares against it


# ---- 2.7 the Sessions check names its secret ----------------------------------------------------------------------------------------------

def test_the_sessions_check_prints_which_secret_the_checked_session_came_from():
    src = (ROOT / "contentintel" / "session_live.py").read_text(encoding="utf-8")
    assert "[session read from the secret {row['from_secret']}]" in src and 'from_secret=str(getattr(session, "from_secret", "") or "")' in src


# ---- the Remotion render ------------------------------------------------------------------------------------------------------------------

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 3000
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 3000
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 3000
AVIF = b"\x00\x00\x00\x1cftypavif" + b"\x00" * 3000


def _board(shots=None):
    return {"concept_no": 2, "concept": "Cost confession", "brand": "Swoveralls", "shots": shots or [
        {"n": 1, "seconds": 3.0, "on_screen": "One missing clause", "still": {"url": "https://x/a", "license": "CC0", "credit": "A"}},
        {"n": 2, "seconds": 2.5, "on_screen": "New overalls", "still": {"url": "https://x/b"}},
        {"n": 3, "seconds": 1.0, "on_screen": "Shop now", "still": {"missing": "no usable picture found"}}]}


def test_a_picture_is_known_by_its_own_bytes_not_by_its_address():
    assert [RR.sniff_extension(b) for b in (JPEG, PNG, WEBP, AVIF)] == ["jpg", "png", "webp", "avif"] and RR.sniff_extension(b"<html>not a picture</html>") == "" and RR.sniff_extension(b"") == ""


def test_the_props_carry_the_shots_the_stills_and_a_note_for_every_plain_card(tmp_path):
    pics = {"https://x/a": JPEG, "https://x/b": b"<html>blocked</html>" * 200}
    props, credits, notes = RR.build_props(_board(), tmp_path / "public", lambda u: pics[u])
    assert (props["fps"], props["width"], props["height"], props["brand"]) == (30, 1080, 1920, "Swoveralls")
    assert [(s["n"], s["seconds"], s["on_screen"], s.get("still")) for s in props["shots"]] == [(1, 3.0, "One missing clause", "stills/c2-s01.jpg"), (2, 2.5, "New overalls", None), (3, 1.0, "Shop now", None)]
    assert (tmp_path / "public" / "stills" / "c2-s01.jpg").read_bytes() == JPEG and credits == [{"shot": 1, "url": "https://x/a", "license": "CC0", "credit": "A"}]
    assert "shot 2: the still came down too small or is not a picture: a plain card is used" in notes and "shot 3: no usable picture found: a plain card is used" in notes

    def boom(url):
        raise OSError("refused")
    _, credits, notes = RR.build_props(_board(), tmp_path / "p2", boom)
    assert credits == [] and any("could not be fetched (OSError)" in n for n in notes)


def test_the_render_command_is_the_remotion_render_with_the_props_and_the_pictures():
    cmd = RR.command("/o/p.json", "/o/c.mp4", "/o/public")
    assert cmd[:5] == ["npx", "remotion", "render", "src/index.ts", "Storyboard"] and cmd[5] == "/o/c.mp4" and "--props=/o/p.json" in cmd and "--public-dir=/o/public" in cmd and not any("browser-executable" in c for c in cmd)
    assert "--browser-executable=/usr/bin/chromium" in RR.command("/o/p.json", "/o/c.mp4", "/o/public", browser="/usr/bin/chromium")


def _installed(tmp_path):
    (tmp_path / "proj" / "node_modules" / "remotion").mkdir(parents=True)
    return tmp_path / "proj"


def test_a_remotion_render_is_timed_and_reports_what_it_made(tmp_path):
    project, ran = _installed(tmp_path), []
    ticks = iter([100.0, 142.37])

    def runner(cmd, **kw):
        ran.append((cmd, kw))
        Path(cmd[5]).write_bytes(b"\x00" * 5000)
        assert Path(cmd[5].replace("concept-2-remotion.mp4", "c2-props.json")).is_file() and (Path(cmd[7].split("=", 1)[1]) / "stills" / "c2-s01.jpg").is_file()
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    got = RR.render_board(_board(), tmp_path / "out", lambda u: JPEG, runner=runner, clock=lambda: next(ticks), project=project)
    assert got["engine"] == "remotion" and got["render_seconds"] == 42.4 and got["frames"] == 90 + 75 + 30 and got["seconds"] == 6.5 and got["shots"] == 3 and got["with_still"] == 2 and got["video"].endswith("concept-2-remotion.mp4")
    assert ran[0][1]["cwd"] == str(project) and ran[0][1]["timeout"] == RR.RENDER_TIMEOUT
    assert not (tmp_path / "out" / "c2-public").exists()                                      # the fetched pictures are not kept in the run artifact
    saved = json.loads((tmp_path / "out" / "concept-2-remotion-credits.json").read_text())
    assert saved["render_seconds"] == 42.4 and saved["frames"] == 195


def test_a_remotion_render_that_cannot_run_says_why(tmp_path):
    with pytest.raises(SBR.RenderError, match="Remotion is not installed here"):
        RR.render_board(_board(), tmp_path / "o", lambda u: JPEG, project=tmp_path / "nowhere")
    project = _installed(tmp_path)
    with pytest.raises(SBR.RenderError, match="no shots"):
        RR.render_board({"concept_no": 1, "shots": []}, tmp_path / "o", lambda u: JPEG, project=project)
    failing = lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="Error: Chrome did not start")          # noqa: E731
    with pytest.raises(SBR.RenderError, match=r"Remotion failed after .* s \(exit 1\): Error: Chrome did not start"):
        RR.render_board(_board(), tmp_path / "o", lambda u: JPEG, runner=failing, project=project)
    silent = lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr="")                                   # noqa: E731
    with pytest.raises(SBR.RenderError, match="wrote no usable file"):
        RR.render_board(_board(), tmp_path / "o", lambda u: JPEG, runner=silent, project=project)


def _clip_args(**over):
    base = dict(brand="swoveralls", brands_dir="brands", render_dir=None, engine="both", keep_in_drive=True, remotion_browser="")
    base.update(over)
    return SimpleNamespace(**base)


def _ok_board():
    return {**_board(), "status": "ok"}


def _fake_ffmpeg(cmd, **kw):
    if cmd[0] == "ffmpeg" or "ffmpeg" in str(cmd[0]):
        Path(cmd[-1]).write_bytes(b"\x00" * 3000)
    return SimpleNamespace(returncode=0, stdout="", stderr="")


def test_the_storyboard_command_renders_both_clips_by_default_and_keeps_them_in_drive(tmp_path, monkeypatch, capsys):
    args = _clip_args(render_dir=str(tmp_path / "out"))
    made, kept = [], []

    def remotion(cmd, **kw):
        Path(cmd[5]).write_bytes(b"\x00" * 5000)
        made.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(RR, "PROJECT", tmp_path)
    (tmp_path / "node_modules" / "remotion").mkdir(parents=True)
    monkeypatch.setattr(intel_cli, "_keep_clips", lambda a, m, now, drive_client=None: kept.append([x["label"] for x in m]) or "kept")
    monkeypatch.setattr(SBR, "probe_seconds", lambda p: 6.5)
    monkeypatch.setattr(RR, "probe_seconds", lambda p: 6.5)
    code = intel_cli._render_clips(args, [_ok_board()], lambda u: JPEG, _fake_ffmpeg, now=NOW, remotion_runner=remotion, drive_client=object())
    out = capsys.readouterr().out
    assert code == 0 and "REMOTION clip" in out and "render time" in out and len(made) == 1 and kept == [["concept 2 (ffmpeg draft)", "concept 2 (Remotion)"]]


def test_the_engine_chooses_which_clips_and_a_failed_remotion_render_turns_the_run_red_but_the_draft_is_still_made(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(RR, "PROJECT", tmp_path)
    (tmp_path / "node_modules" / "remotion").mkdir(parents=True)
    monkeypatch.setattr(SBR, "probe_seconds", lambda p: 6.5)
    called = []
    boom = lambda cmd, **kw: called.append(cmd) or SimpleNamespace(returncode=1, stdout="", stderr="no chrome")                  # noqa: E731
    code = intel_cli._render_clips(_clip_args(render_dir=str(tmp_path / "o1"), keep_in_drive=False), [_ok_board()], lambda u: JPEG, _fake_ffmpeg, now=NOW, remotion_runner=boom)
    out = capsys.readouterr().out
    assert code == 1 and "REMOTION clip NOT rendered: Remotion failed" in out and "concept 2 clip:" in out and (tmp_path / "o1" / "swoveralls" / "concept-2.mp4").is_file()
    called.clear()
    assert intel_cli._render_clips(_clip_args(render_dir=str(tmp_path / "o2"), engine="ffmpeg", keep_in_drive=False), [_ok_board()], lambda u: JPEG, _fake_ffmpeg, now=NOW, remotion_runner=boom) == 0 and called == []
    assert intel_cli._render_clips(_clip_args(render_dir=str(tmp_path / "o3"), engine="remotion", keep_in_drive=False), [_ok_board()], lambda u: JPEG, _fake_ffmpeg, now=NOW, remotion_runner=boom) == 1
    assert not (tmp_path / "o3" / "swoveralls" / "concept-2.mp4").exists()


def test_the_command_line_offers_the_engine_and_drive_options_on_by_default():
    import argparse
    root = argparse.ArgumentParser()
    intel_cli.add_parsers(root.add_subparsers(dest="cmd"), lambda p: p.add_argument("--brands-dir", default="brands"))
    p = root
    args = p.parse_args(["intel", "--action", "storyboard"])
    assert args.engine == "both" and args.keep_in_drive is True and args.render is True and args.remotion_browser == ""
    assert p.parse_args(["intel", "--action", "storyboard", "--engine", "ffmpeg", "--no-keep-in-drive"]).keep_in_drive is False
    with pytest.raises(SystemExit):
        p.parse_args(["intel", "--action", "storyboard", "--engine", "blender"])


def test_the_storyboard_workflow_installs_remotion_and_passes_the_engine_and_drive_secret():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "storyboard.yml").read_text(encoding="utf-8"))
    inputs = (wf.get(True) or wf.get("on"))["workflow_dispatch"]["inputs"]
    assert inputs["engine"]["default"] == "both" and set(inputs["engine"]["options"]) == {"both", "ffmpeg", "remotion"} and inputs["keep_in_drive"]["default"] is True
    steps = wf["jobs"]["storyboard"]["steps"]
    node = [s for s in steps if str(s.get("uses", "")).startswith("actions/setup-node")]
    install = [s for s in steps if "npm ci" in str(s.get("run", ""))]
    assert len(node) == 1 and node[0]["with"]["node-version"] == "24" and len(install) == 1 and install[0]["working-directory"] == "remotion" and "npx remotion browser ensure" in install[0]["run"] and "libnss3" in install[0]["run"]
    build = [s for s in steps if s.get("name") == "Build it"][0]
    assert build["env"]["GOOGLE_SERVICE_ACCOUNT_JSON"] == "${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}" and "--engine" in build["run"] and "--no-keep-in-drive" in build["run"]
    assert (ROOT / "remotion" / "package-lock.json").is_file()


def test_the_remotion_project_is_pinned_and_carries_no_installed_packages_or_secrets():
    pkg = json.loads((ROOT / "remotion" / "package.json").read_text(encoding="utf-8"))
    deps = {**pkg["dependencies"], **pkg["devDependencies"]}
    assert pkg["private"] is True and all(v[0].isdigit() for v in deps.values()) and {"remotion", "@remotion/cli", "react", "react-dom"} <= set(deps)
    assert (ROOT / "remotion" / "src" / "Storyboard.tsx").is_file() and (ROOT / "remotion" / "src" / "Root.tsx").is_file()
    source = (ROOT / "remotion" / "src" / "Storyboard.tsx").read_text(encoding="utf-8") + (ROOT / "remotion" / "src" / "Root.tsx").read_text(encoding="utf-8")
    assert "process.env" not in source and "fetch(" not in source


def test_the_docs_say_the_remotion_layer_exists_and_what_has_not_run_on_a_runner():
    text = (ROOT / "docs" / "platform" / "creative-intelligence.md").read_text(encoding="utf-8")
    assert "Layer 3: the Remotion render" in text and "Free License" in text and "never yet on a GitHub runner" in text and "wait for the Remotion licence" not in text


def test_a_failure_out_of_the_pool_that_is_not_a_provider_answer_is_not_counted_as_a_claude_call(store):
    from test_followup26 import PoolFake
    pool = PoolFake([good_brief()], pool_works=False)
    pool.allow_claude = True

    def boom(system, user, max_tokens=None, **kw):
        pool.last_route = ""
        raise ValueError("a bug in a route, not a provider answer")
    pool.json_task = boom
    budget = IB.ClaudeBudget(store, NOW, 300)
    budget.used = 5
    with pytest.raises(ValueError):
        BR.counted_json(pool, budget, "s", "u", 100)
    assert budget.used == 5


def test_a_never_line_may_quote_the_banned_word_to_forbid_it_and_the_repair_is_told_so():
    assert "may quote it" in BR.REPAIR_SYSTEM and "not even inside" not in BR.REPAIR_SYSTEM and "plainly for that person" in BR.REPAIR_SYSTEM
    never_line = good_brief(concepts=[concept(never=["Never use the word 'loungewear'"])])
    ruleset_path = ROOT / "briefs" / "duderobe-swipe-to-robe" / "rules.yaml"
    found = BR.check_brief(BR.clean_brief(never_line, {"IB-0001", "IB-0002"}, {"swoveralls-navy"}, 8)[0], RU.load_ruleset(ruleset_path), {"swoveralls-navy": {"handle": "swoveralls-navy", "status": "active"}}, ())
    assert not any(v["rule"] == "banned_phrase" and v["where"].endswith("never") for v in found)             # F26: the exact BR-0010 finding is no longer raised: "Never use the word 'loungewear'" forbids the word, it does not say it


def test_a_failure_of_the_automatic_revision_never_loses_the_brief_already_written(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), REVISE)                                                 # nothing is scripted for the revision itself: it fails
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=1))
    assert record["status"] == "needs review" and record["content"]["title"] == "Father's Day comfort" and any(n.startswith("automatic revision 1 failed") and "the version before it is kept" in n for n in record["notes"])


def test_the_last_repair_note_carries_the_final_checks_sentence_the_summary_line_gives(store, swov, ruleset, usable):
    claude = claude_with(TWO_BAD, good_brief(), PASS)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=0))
    note = [n for n in record["notes"] if n.startswith("one repair pass")]
    assert note and "0 rule error(s)" in note[0] and "validator bank: " in note[0] and "(the same sentence the summary line gives, after the validator bank and the reviewer ran)" in note[0]
    assert "rules and claims only" not in note[0]                    # the early wording is replaced by the final counts


# ---- v24 (F25 2.4): the reviewer sees the ask; what the exact checks contradict is set aside in the open -----------------------------------

FALSE_ALARM = {"verdict": "revise", "checklist": {"no_unverifiable_claim": False},
               "problems": [{"where": "Concept 1 Script", "issue": "Contains invented customer quote not verified"}, {"where": "All concepts Hook/Copy", "issue": "Claim 'As seen on Shark Tank' may be unverifiable"}]}


def test_the_reviewer_is_given_the_ask_and_its_false_alarms_are_set_aside_in_the_open(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), FALSE_ALARM)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=0), ask="Father's Day gifting")
    review_prompt = [c[1] for c in claude.json_calls if "independent reviewer" in c[0]][0]
    assert "THE ASK (judge hook_confirms_the_ask against THIS, not against the key message): Father's Day gifting" in review_prompt and "ALREADY CHECKED BY THE TOOL" in review_prompt
    assert record["review"]["verdict"] == "pass" and record["review"]["problems"] == [] and len(record["review"]["dropped_problems"]) == 2 and record["status"] == "ready"
    assert any(n.startswith("reviewer problem(s) set aside because the tool's own exact checks contradict them") and "Shark Tank" in n for n in record["notes"])


def test_a_revision_that_leaves_more_reviewer_problems_at_the_same_error_count_is_not_used(store, swov, ruleset, usable):
    one = {"verdict": "revise", "problems": [{"where": "concept 1", "issue": "The hook is vague"}], "checklist": {}}
    three = {"verdict": "revise", "problems": [{"where": "concept 1", "issue": "The hook is vague"}, {"where": "concept 2", "issue": "Nor is this one"}, {"where": "concept 3", "issue": "Nor this"}], "checklist": {}}
    claude = claude_with(good_brief(), one, good_brief(title="Worse"), three)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(brief_auto_revisions=1))
    assert record["content"]["title"] != "Worse" and len(record["review"]["problems"]) == 1


def test_the_automatic_revision_is_told_the_ask_decides_what_a_hook_must_confirm(store, swov, ruleset, usable):
    claude = claude_with(good_brief(), REVISE, good_brief(title="Revised"), PASS)
    make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=IB.IdeaBankSettings(), ask="A holiday gift for mums")
    revise_call = [c for c in claude.json_calls if "You are REVISING" in c[0]][0]
    assert "Keep each concept's framing" in revise_call[0] and "do NOT assume one fixed role" in revise_call[0] and "the buyer (the person who decides to buy), unless" not in revise_call[0]
    assert "The brief to revise" in revise_call[1] and "A holiday gift for mums" in revise_call[1]
