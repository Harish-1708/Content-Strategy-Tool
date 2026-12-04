"""Update 73 v12 (follow-up 13): archive Reddit, page states, strict JSON, reconcile gate, per-brand adapt, canon text path, correction loop, in-job MPT, agent-browser trial, DeFi Drive folder."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from contentintel import reddit_archive as RA, footage_fetch as FF, formulas as F, mpt as MPT, canon as C, verify_claims as VC  # noqa: E402
from contentintel import agent_browser_trial as ABT, drive as D  # noqa: E402
from contentintel.ai import structured as S, clients as CL, usage as U  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
AT = "2026-12-03T10:00:00Z"


# ---- Reddit archive and Instagram page states -------------------------------------------------------------------------------------------------
def test_the_reddit_archive_returns_normalised_rows_and_never_raises():
    body = json.dumps({"data": [{"id": "a1", "title": "Hello", "selftext": "[removed]", "permalink": "/r/x/comments/a1/hello/", "score": 5, "num_comments": 2, "created_utc": 1760000000, "subreddit": "x"}, {"id": "", "title": "no id"}]})
    rows, note = RA.search("hello", 5, http=lambda url, timeout=25: (200, body))
    assert len(rows) == 1 and rows[0]["url"].startswith("https://www.reddit.com/r/x/") and rows[0]["body"] == "" and rows[0]["score"] == 5
    rows2, note2 = RA.search("hello", 5, http=lambda url, timeout=25: (_ for _ in ()).throw(OSError("down")))
    assert rows2 == [] and note2


def test_instagram_page_states_are_told_apart():
    assert FF.page_state("We locked your account to protect it") == "locked"
    assert FF.page_state("Confirm it's you", "https://www.instagram.com/challenge/") == "challenge"
    assert FF.page_state("Log in to see more") == "login_wall"
    assert FF.page_state("This account is private") == "private"
    assert FF.page_state("Sorry, this page isn't available.") == "not_found"
    assert FF.page_state("a normal profile with posts") == ""


# ---- strict JSON output ---------------------------------------------------------------------------------------------------------------------------
def test_strict_json_is_asked_only_on_json_lanes_for_known_providers():
    assert S.response_format_for("cerebras", "general_json")["type"] == "json_schema"
    assert S.response_format_for("groq", "general_json") == {"type": "json_object"}
    assert S.response_format_for("groq", "writing") is None and S.response_format_for("unknown", "general_json") is None
    assert S.response_format_for("groq", "general_json", refused={"groq"}) is None and S.response_format_for("github", "general_json") is None


def test_a_provider_that_refuses_the_response_format_is_asked_again_without_it_once():
    calls = []

    def http(method, url, *, headers, body, timeout):
        calls.append(dict(body))
        if "response_format" in body:
            return 400, {"error": {"message": "response_format is not supported"}}, {}
        return 200, {"choices": [{"message": {"content": "{}"}}], "usage": {}, "model": "m", "_routed_via": {"platform": "groq"}}, {}
    client = CL.GatewayClient("http://127.0.0.1:1", "k", http=http)
    done = client.complete({"provider": "groq", "model": "m"}, "", "p", 10, expect_platform="groq", lane="general_json")
    assert done.text == "{}" and "response_format" in calls[0] and "response_format" not in calls[1] and "groq" in client.refused
    client.complete({"provider": "groq", "model": "m"}, "", "p", 10, expect_platform="groq", lane="general_json")
    assert "response_format" not in calls[2]                                              # remembered for the run


# ---- the 5% reconcile gate ------------------------------------------------------------------------------------------------------------------------
class _P:
    def __init__(self, paid, price=None):
        self.paid, self.price_per_million = paid, price or {}


class _Reg:
    def __init__(self, providers):
        self.providers = providers


def _ledger(cost, lane_cost=None, pid="claude"):
    led = U.UsageLedger("/nonexistent/x.json")
    led.data = {"days": {"2026-12-03": {pid: {"requests": 1, "failures": 0, "tokens_in": 1_000_000, "tokens_out": 0, "cost_usd": cost, "latency_ms": 0, "by_lane": {"l": {"requests": 1, "tokens": 1, "cost_usd": cost if lane_cost is None else lane_cost}}}}}}
    return led


def test_the_reconcile_gate_passes_within_five_percent_and_fails_beyond_it():
    reg = _Reg({"claude": _P(True, {"input": 3.0, "output": 15.0})})
    assert U.reconcile(_ledger(3.0), reg, AT)["ok"] and U.reconcile(_ledger(3.10), reg, AT)["ok"]
    bad = U.reconcile(_ledger(3.5), reg, AT)
    assert not bad["ok"] and bad["rows"][0]["status"] == "MISMATCH" and "FAILED" in U.reconcile_lines(bad)[0]
    split = U.reconcile(_ledger(3.0, lane_cost=2.0), reg, AT)
    assert not split["ok"] and "jobs" in split["rows"][0]["why"]


def test_a_free_provider_must_be_recorded_at_zero_and_an_unpriced_one_cannot_be_checked():
    assert U.reconcile(_ledger(0.0, pid="groq"), _Reg({"groq": _P(False)}), AT)["ok"]
    assert not U.reconcile(_ledger(0.5, pid="groq"), _Reg({"groq": _P(False)}), AT)["ok"]
    out = U.reconcile(_ledger(1.0, pid="x"), _Reg({"x": _P(True)}), AT)
    assert out["rows"][0]["status"] == "cannot check" and out["ok"] and out["checked"] == 0


# ---- cross-brand ideas ------------------------------------------------------------------------------------------------------------------------------
def test_cross_brand_ideas_adapt_per_target_brand_and_fill_winning_items_from_the_best_scoring_items():
    reports = [{"brand": "a", "formulas": [{"formula": "ig:1", "name": "Numbered", "winners": 1}], "winners": [], "opportunities": [{"id": "IB-7", "formula": "ig:1", "score": 0.9}]},
               {"brand": "b", "formulas": [{"formula": "ig:1", "name": "Numbered", "winners": 1}], "winners": [{"formula": "ig:1", "id": "IB-2"}], "opportunities": []},
               {"brand": "c", "formulas": [], "winners": [], "opportunities": []}]
    cross = F.cross_brand(reports, {"c": {"name": "Cee Co", "sells": "wool socks"}})
    idea = cross["ideas"][0]
    assert idea["winning_items"] == {"a": ["IB-7"], "b": ["IB-2"]}
    assert set(idea["adapt_by_brand"]) == {"c"} and "Cee Co" in idea["adapt_by_brand"]["c"] and "wool socks" in idea["adapt_by_brand"]["c"] and "never copy" in idea["adapt_by_brand"]["c"]


# ---- the canon text path and the correction loop ----------------------------------------------------------------------------------------------------
def _registry(tmp_path):
    return C.Registry(tmp_path, "brand_x")


def test_an_owner_edit_of_the_canon_text_with_approve_becomes_a_new_approved_entry_and_without_approve_is_named(tmp_path):
    r = _registry(tmp_path)
    cid = r.propose_canon("positioning", "made with a trademarked design", "skill", "11" * 32, AT)
    r.decide_canon(cid, "approved", C.OWNER, AT)
    values = [["id", "text", "Decision"], [cid, "made with a trademarked name", ""]]
    done = r.owner_decisions(C.rows_from_sheet(values), [], at=AT)
    assert done["applied"] == 0 and any("only taken with Decision = approve" in i for i in done["ignored"]) and r.canonical() == {"positioning": "made with a trademarked design"}
    values[1][2] = "approve"
    done = r.owner_decisions(C.rows_from_sheet(values), [], at=AT)
    assert done["applied"] == 1 and r.canonical() == {"positioning": "made with a trademarked name"} and r.state()["canon"][cid]["status"] == "superseded"
    done = r.owner_decisions(C.rows_from_sheet(values), [], at=AT)
    assert done["applied"] == 0                                                         # applied once


class _Judge:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def json_task(self, system, user, max_tokens=None):
        self.calls += 1
        return self.answer


def test_a_corrected_claim_is_proposed_unverified_and_only_from_the_sources_own_words(tmp_path):
    r = _registry(tmp_path)
    cid = r.add_claim("Over 1,698 five-star reviews", "social_proof", "unverified", "", "", C.TOOL, AT) if "social_proof" in C.CATEGORIES else r.add_claim("Over 1,698 five-star reviews", sorted(C.CATEGORIES)[0], "unverified", "", "", C.TOOL, AT)
    claim = r.state()["claims"][cid]
    contra = [{"url": "https://news.example/a", "domain": "news.example", "quote": "The brand has 1,746 five-star reviews as of December 2026", "close": True, "risk": "low", "medium": "page"}]
    rep = {"calls": 0, "errors": 0, "notes": []}
    new = VC.propose_correction(r, claim, contra, judge=_Judge({"corrected": "The brand has 1,746 five-star reviews", "quote": "1,746 five-star reviews as of December 2026"}), now=AT, report=rep)
    got = r.state()["claims"][new]
    assert new and got["status"] == "unverified" and "PROPOSED CORRECTION" in got["reason"] and r.state()["claims"][cid]["status"] == "unverified"
    bad = VC.propose_correction(r, claim, contra, judge=_Judge({"corrected": "The brand has 9,999 reviews", "quote": "9,999 reviews"}), now=AT, report=rep)
    badtext = r.state()["claims"][bad]["text"]                                                                  # v14: no correction is kept, but the owner gets an OPEN QUESTION that carries no number of its own
    assert badtext.startswith("Open question:") and "9,999" not in badtext and rep["corrections"][-1]["kind"] == "open question" and any("offered as an open question" in n for n in rep["notes"])
    nothing = VC.propose_correction(r, claim, contra, judge=_Judge({"corrected": "", "quote": ""}), now=AT, report=rep)
    assert r.state()["claims"][nothing]["text"].startswith("Open question:")


# ---- MoneyPrinterTurbo in the job, agent-browser trial, DeFi Drive folder -------------------------------------------------------------------
def test_mpt_in_the_job_is_accepted_only_on_a_loopback_address_with_the_flag():
    cfg = MPT.load_config(str(ROOT / "mpt.yaml"))
    assert MPT.ensure_on(cfg, {"MPT_URL": "http://127.0.0.1:8080", "MPT_IN_JOB": "1"}) == "http://127.0.0.1:8080"
    for env in ({"MPT_URL": "http://127.0.0.1:8080"}, {"MPT_URL": "http://example.com:8080", "MPT_IN_JOB": "1"}, {"MPT_URL": "http://127.0.0.1.evil.com:8080", "MPT_IN_JOB": "1"}):
        try:
            MPT.ensure_on(cfg, env)
            raise AssertionError("must be refused")
        except MPT.MptOff:
            pass


def test_the_in_job_workflow_has_no_publish_path_and_pins_the_version():
    text = (ROOT / ".github/workflows/mpt-job.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    assert wf["permissions"] == {"contents": "write"} and "MPT_REF: 5c6f14f" in text and "publish" not in text.lower().replace("no publish path", "").replace("not published", "")
    assert "secrets.PIXABAY_API_KEY" in text and "Cloud Run" in text and "MPT_IN_JOB" in text


class _Store:
    def __init__(self):
        self.log = {}

    def read_page_log(self):
        return json.loads(json.dumps(self.log))

    def write_page_log(self, data):
        self.log = data


def _runner(html):
    def run(cmd, **kw):
        out = html if cmd[1:3] == ["get", "html"] else "ok"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")
    return run


COOKIES = json.dumps([{"name": "sessionid", "value": "v", "domain": ".instagram.com", "path": "/"}])
CFG = {"min_hours_between_runs": 12, "max_pages_per_day": 6}


def test_the_agent_browser_trial_reads_one_page_logs_it_and_the_gap_then_stops_a_second_read(tmp_path):
    store, log = _Store(), tmp_path / "log.json"
    entry = ABT.run_trial(store, AT, "instagram", "https://www.instagram.com/x/", COOKIES, CFG, runner=_runner("<html>" + "post " * 600 + "</html>"), health_path=str(tmp_path / "h.json"), log_path=str(log))
    assert entry["state"] == "READ" and store.log["days"]["2026-12-03"]["instagram"] == 1 and "sessionid" not in log.read_text(encoding="utf-8")
    again = ABT.run_trial(store, "2026-12-03T11:00:00Z", "instagram", "https://www.instagram.com/x/", COOKIES, CFG, runner=_runner("x"), health_path=str(tmp_path / "h.json"), log_path=str(log))
    assert again["state"] == "NOT RUN" and "gate" in again["gate"]


def test_the_agent_browser_trial_stops_on_a_rejected_session_and_on_a_login_wall(tmp_path):
    (tmp_path / "h.json").write_text(json.dumps({"instagram": {"state": "REJECTED"}}), encoding="utf-8")
    store = _Store()
    out = ABT.run_trial(store, AT, "instagram", "https://www.instagram.com/x/", COOKIES, CFG, runner=_runner("x"), health_path=str(tmp_path / "h.json"), log_path=str(tmp_path / "l.json"))
    assert out["state"] == "NOT RUN" and "REJECTED" in out["note"] and not store.log
    wall = ABT.run_trial(_Store(), AT, "instagram", "https://www.instagram.com/x/", COOKIES, CFG, runner=_runner("<html>Log in to Instagram</html>"), health_path=str(tmp_path / "none.json"), log_path=str(tmp_path / "l2.json"))
    assert wall["state"] == "LOGIN WALL" and "no retry" in wall["note"]


def test_defi_images_go_to_the_folder_the_owner_named_and_other_brands_by_name():
    from contentintel.cli import _brand_drive_folders
    folders = _brand_drive_folders(str(ROOT / "brands"))
    assert folders.get("Defi Snacks") == "1snKjvrdy69FZbJxaps7aqfVscSU1Rt-J"
    client = D.DriveClient(None, "root", "e@x")
    client.brand_folders = folders
    assert client.brand_folder("Defi Snacks") == "1snKjvrdy69FZbJxaps7aqfVscSU1Rt-J"
