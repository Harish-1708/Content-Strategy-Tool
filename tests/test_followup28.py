"""v24 (Follow-up 25): the live test of v23, each new defect pinned. Every assertion here fails if the behaviour it names is broken."""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from contentintel import health as H
from contentintel import services as SV
from contentintel import sources as S
from contentintel.observatory import commands as OC

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


# ---- 2.1 the reset tool gets an absolute data folder ------------------------------------------------------------------------------------

def test_the_reset_tool_is_given_an_absolute_data_folder_so_it_cannot_double_the_path(tmp_path, monkeypatch):
    from contentintel.ai import omniroute as om
    (tmp_path / "node_modules" / "omniroute" / "bin").mkdir(parents=True)
    for n in ("omniroute.mjs", "reset-password.mjs"):
        (tmp_path / "node_modules" / "omniroute" / "bin" / n).write_text("x")
    monkeypatch.chdir(tmp_path)
    seen = []

    class Proc:
        returncode = None

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0
    side = om.OmniRouteSidecar(str(tmp_path / "node_modules" / "omniroute"), popen=lambda *a, **k: (seen.append((a, k)) or Proc()))
    side.wait_ready = lambda *a, **k: side
    side.start(20998, Path("ai-work/omniroute-data-x-retry1"), Path("ai-work/o.log"))                     # a RELATIVE folder, as the gateway command passes it
    start_env, start_cwd = seen[0][1]["env"], seen[0][1]["cwd"]
    assert Path(start_env["DATA_DIR"]).is_absolute() and Path(start_cwd).is_absolute()
    calls = []

    def runner(cmd, **kw):
        calls.append(kw)
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    side.reset_password_and_restart(runner=runner)
    given = calls[0]["env"]["DATA_DIR"]
    assert Path(given).is_absolute() and given == start_env["DATA_DIR"]                                    # the tool opens the same folder the server was started on
    assert str(Path(calls[0]["cwd"])) not in given and given.count("ai-work") == 1                         # and it is never the working folder joined to the relative path again


def test_a_database_not_found_failure_lists_where_the_database_file_really_is(tmp_path):
    from contentintel.ai import omniroute as om
    (tmp_path / "node_modules" / "omniroute" / "bin").mkdir(parents=True)
    for n in ("omniroute.mjs", "reset-password.mjs"):
        (tmp_path / "node_modules" / "omniroute" / "bin" / n).write_text("x")
    side = om.OmniRouteSidecar(str(tmp_path / "node_modules" / "omniroute"), popen=lambda *a, **k: None)
    data = tmp_path / "w" / "d"
    (data).mkdir(parents=True)
    (tmp_path / "w" / "d-cwd" / "deep").mkdir(parents=True)
    (tmp_path / "w" / "d-cwd" / "deep" / "storage.sqlite").write_text("x")
    side._launch = (20997, data, tmp_path / "l.log")
    bad = lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="Database not found at: /x/storage.sqlite")        # noqa: E731
    with pytest.raises(om.OmniRouteError) as e:
        side.reset_password_and_restart(runner=bad)
    assert "d-cwd/deep/storage.sqlite" in str(e.value) and str(data.resolve()) in str(e.value)


# ---- 2.2 the storyboard workflow hands the Drive folder to the run ---------------------------------------------------------------------

def test_every_workflow_that_copies_to_drive_passes_both_drive_secrets():
    src = (ROOT / ".github" / "workflows" / "storyboard.yml").read_text(encoding="utf-8")
    assert "GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}" in src and "IDEA_BANK_FOLDER_ID: ${{ secrets.IDEA_BANK_FOLDER_ID }}" in src
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):                                              # the class of defect: a step that needs the folder but is not given it
        text = wf.read_text(encoding="utf-8")
        if "--keep-in-drive" in text or "KEEP_IN_DRIVE" in text:
            assert "IDEA_BANK_FOLDER_ID" in text, wf.name


# ---- 2.3 every channel the Observatory offers has its route, and the whole run works with the real health ledger ---------------------------

def test_every_agent_reach_channel_the_workflow_offers_has_a_route_in_sources_yaml():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "observatory.yml").read_text(encoding="utf-8"))
    options = wf[True]["workflow_dispatch"]["inputs"]["ar_channel"]["options"] if True in wf else wf["on"]["workflow_dispatch"]["inputs"]["ar_channel"]["options"]
    registry = S.load_sources(str(ROOT / "sources.yaml"))
    routes = registry.source("agent_reach_research").routes
    assert set(options) <= set(routes) and {"v2ex", "bilibili"} <= set(routes)
    assert routes["v2ex"].login == "none" and routes["bilibili"].login == "none"


@pytest.mark.parametrize("channel", ["v2ex", "bilibili"])
def test_the_hot_run_goes_through_the_real_health_ledger_and_saves(monkeypatch, capsys, channel, tmp_path):
    class Cli:
        needs_browser, environ = False, {}

        def call_action(self, ch, what, clean, argv, fallback):
            return [{"title": "A hot topic", "url": f"https://example.test/{ch}/1"}]
    monkeypatch.setattr(SV, "agent_reach_client", lambda *a, **k: Cli())
    registry = S.load_sources(str(ROOT / "sources.yaml"))
    ledger = H.HealthLedger({}, registry)                                                                  # the REAL ledger: its status() looks the route up, which is where runs 50-52 died
    store = MagicMock()
    args = SimpleNamespace(ar_channel=channel, what="hot", query="", url="", param=[], day=None, sources_config=str(ROOT / "sources.yaml"))
    code = OC._agentreach(args, store, ledger, {"instagram": {"timeout_seconds": 5}}, [SimpleNamespace(slug="b", name="B")], "2026-12-11T10:00:00Z")
    assert code == 0 and "1 result(s)" in capsys.readouterr().out
    record = store.append_collected.call_args[0][1]
    assert record["provenance"]["access_tier"] == "official_api" and record["provenance"]["access_type"] == "site_data"        # recorded as a known route, not "unknown"


def test_every_channel_the_catalogue_can_actually_run_has_a_route():
    from contentintel import agent_reach_catalog as CAT
    routes = set(S.load_sources(str(ROOT / "sources.yaml")).source("agent_reach_research").routes)
    runnable = {name for name, c in CAT.CHANNELS.items() if c.get("integration") != "none"}              # xueqiu and xiaoyuzhou have no integration yet, so nothing can dispatch them
    assert runnable and runnable <= routes


# ---- 2.5 Reddit: what the stored cookies say about themselves, and a refresh from the stored session -------------------------------------

def _jwt(exp):
    import base64
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")           # noqa: E731
    return f"{enc({'alg': 'none'})}.{enc({'exp': exp})}.sig"


def _env(*pairs):
    cookies = [{"domain": ".reddit.com", "name": n, "value": v, "path": "/"} for n, v in pairs]
    return {"REDDIT_SESSION_B64": json.dumps(cookies)}


def test_the_report_says_when_each_stored_cookie_expired_by_its_own_claim_and_never_prints_a_value():
    from contentintel import voice as V
    env = _env(("reddit_session", "opaque-value-123"), ("token_v2", _jwt(1_000_000)))
    lines = V.reddit_token_report(env, now_epoch=2_000_000)
    assert lines == ["reddit_session: no expiry claim readable", "token_v2: expired 1970-01-12 13:46 UTC (its own claim)"]
    assert "opaque-value-123" not in " ".join(lines) and V.reddit_token_report(_env(("token_v2", _jwt(9_999_999_999))), now_epoch=1)[0].startswith("token_v2: valid until")
    assert V.reddit_token_report({}) == []


def test_a_refresh_asks_reddit_with_the_stored_session_and_takes_the_new_token_cookie():
    from contentintel import voice as V
    seen = {}

    class Resp:
        headers = SimpleNamespace(get_all=lambda name: ["loid=1; Path=/", "token_v2=NEW.TOKEN.VALUE; Path=/; Secure"])

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def http(request, timeout=0):
        seen["cookie"] = request.get_header("Cookie")
        return Resp()
    token, why = V.reddit_refreshed_token(_env(("reddit_session", "S1"), ("token_v2", "OLD")), http=http)
    assert token == "NEW.TOKEN.VALUE" and why == "" and "reddit_session=S1" in seen["cookie"]
    assert V.reddit_refreshed_token({}, http=http) == ("", "no stored Reddit session")
    assert V.reddit_refreshed_token(_env(("token_v2", "OLD")), http=http)[1].startswith("the stored session holds no reddit_session")


def test_a_refused_or_empty_refresh_says_why():
    import urllib.error
    from contentintel import voice as V

    def refused(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 403, "no", {}, None)

    class Empty:
        headers = SimpleNamespace(get_all=lambda name: ["loid=1"])

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    env = _env(("reddit_session", "S1"))
    assert V.reddit_refreshed_token(env, http=refused) == ("", "Reddit answered HTTP 403 to the refresh request")
    assert "no new token_v2" in V.reddit_refreshed_token(env, http=lambda r, timeout=0: Empty())[1]


def _probe(monkeypatch, env, answers):
    from contentintel import session_live as SL
    from contentintel import voice as V
    sent = []

    class Client:
        def run(self, actor, payload, max_items=1, max_cost_usd=0):
            sent.append(payload.get("sessionToken"))
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
    monkeypatch.setattr(V, "reddit_refreshed_token", lambda environ, http=None: ("FRESH", "") if env.get("_refresh") else ("", "Reddit answered HTTP 403 to the refresh request"))
    return SL, Client(), sent


def test_the_reddit_probe_reads_with_a_refreshed_token_when_every_stored_token_has_expired(monkeypatch):
    env = {**_env(("reddit_session", "S1"), ("token_v2", "T2")), "_refresh": "1"}
    exp = RuntimeError("Invalid input - sessionToken has expired")
    SL, client, sent = _probe(monkeypatch, env, [exp, exp, [{"text": "a post", "url": "https://www.reddit.com/r/x/1"}]])
    rows = SL.apify_rows("reddit", "https://www.reddit.com/r/x/", client, now="2026-12-11T10:00:00Z", environ=env)
    assert sent == ["S1", "T2", "FRESH"] and rows[0]["text"] == "a post" and "refreshed from the stored session" in rows[0]["note"]


def test_the_reddit_probe_failure_names_the_refresh_result_and_what_the_cookies_say(monkeypatch):
    from contentintel import contract as K
    env = _env(("reddit_session", "SECRETSESSION9"), ("token_v2", _jwt(10)))
    exp = RuntimeError("Invalid input - sessionToken has expired")
    SL, client, sent = _probe(monkeypatch, env, [exp, exp])
    with pytest.raises(K.Failure) as e:
        SL.apify_rows("reddit", "https://www.reddit.com/r/x/", client, now="2026-12-11T10:00:00Z", environ=env)
    msg = str(e.value.message if hasattr(e.value, "message") else e.value)
    assert "tried 2 stored session token(s)" in msg and "a refresh from the stored session was tried: Reddit answered HTTP 403" in msg
    assert "token_v2: expired 1970-01-01 00:00 UTC (its own claim)" in msg and "SECRETSESSION9" not in msg and [t for t in sent if t] == ["SECRETSESSION9", _jwt(10)] and "the no-login actors failed too" in msg


# ---- 2.4 the reviewer is told the ask and what the tool already checked; its contradicted problems are set aside, in the open ---------------------

def _brief_with_quote():
    return {"title": "T", "key_message": "A gift dad will wear", "audience": "Mums shopping for husbands", "offer": "",
            "donts": ["Do not mention Shark Tank or any unverified endorsements"],
            "concepts": [{"name": "A", "hook": "The gift he cannot say no to", "script": "line one\nShop now", "cta": "Shop now", "visual_direction": "a living room",
                          "quote": {"review_id": "RV-1", "text": "They are great"}}]}


REV = [{"id": "RV-1", "body": "For granddaughter and now I want one. They are great", "title": "", "rating": 5, "reviewer": "Donna", "date": "2026-12-09"}]


def test_the_reviewer_is_told_the_ask_the_audience_and_what_the_tool_already_checked():
    from contentintel import brief as BR
    from contentintel import validators as V
    brief = _brief_with_quote()
    facts = BR.reviewer_facts(brief, REV, [])
    assert any("concept 1's quote is word for word from stored review RV-1" in f for f in facts) and any("claims gate found no endorsement" in f for f in facts)
    prompt = V.review_prompt(brief, [], "rules", ask="a holiday gift for mums", facts=facts)
    assert "THE ASK (judge hook_confirms_the_ask against THIS, not against the key message): a holiday gift for mums" in prompt
    assert "Audience the brief names: Mums shopping for husbands" in prompt and "ALREADY CHECKED BY THE TOOL" in prompt and "not claims the brief makes" in prompt
    assert BR.reviewer_facts({"concepts": [dict(brief["concepts"][0], quote={"review_id": "RV-1", "text": "They are fabulous"})]}, REV, [{"severity": "error"}]) == []


def test_a_reviewer_problem_the_exact_checks_contradict_is_set_aside_and_named():
    from contentintel import brief as BR
    brief = _brief_with_quote()
    review = {"verdict": "revise", "checklist": {"hook_confirms_the_ask": True, "no_unverifiable_claim": False},
              "problems": [{"where": "Concept 1 Script", "issue": "Contains invented customer quote not verified"},
                           {"where": "All concepts Hook/Copy", "issue": "Claim 'As seen on Shark Tank' may be unverifiable"}]}
    out, dropped = BR.drop_contradicted(review, brief, REV, [])
    assert len(dropped) == 2 and out["problems"] == [] and out["verdict"] == "pass" and out["dropped_problems"] == dropped
    assert "word for word from a stored review" in dropped[0] and "only in a Don'ts line" in dropped[1]


def test_a_real_problem_is_never_set_aside():
    from contentintel import brief as BR
    brief = _brief_with_quote()
    review = {"verdict": "revise", "checklist": {"hook_confirms_the_ask": False}, "problems": [{"where": "Concept 1 hook", "issue": "The hook does not speak to the mum who buys"}, {"where": "Concept 1", "issue": "Claim 'The gift he cannot say no to' is a boast"}]}
    out, dropped = BR.drop_contradicted(review, brief, REV, [])
    assert dropped == [] and out is review                                                              # the second names a phrase that IS shown to creators: kept
    wrong = dict(brief, concepts=[dict(brief["concepts"][0], quote={"review_id": "RV-1", "text": "They are fabulous"})])
    quote_issue = {"verdict": "revise", "checklist": {}, "problems": [{"where": "Concept 1", "issue": "Contains invented customer quote not verified"}]}
    assert BR.drop_contradicted(quote_issue, wrong, REV, [])[1] == []                                   # a quote that does NOT match its review is a real problem


# ---- item 13: the OpenMontage manifest is saved by both workflows that can run it -----------------------------------------------------------

@pytest.mark.parametrize("workflow", ["batch3-tools.yml", "mpt-job.yml"])
def test_a_workflow_that_can_run_the_openmontage_pipeline_saves_its_manifest(workflow):
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    assert "openmontage" in text and re.search(r"add_each [^\n]*data/\*/extras/openmontage_run\.json", text)


# ---- P4c: the stale reasons on decided review items (guarded, off by default) ---------------------------------------------------------------

def _queue(tmp_path):
    from contentintel.ai import review as RV
    q = RV.ReviewQueue(tmp_path / "ai_review.json")
    for n, (decision, who, note) in enumerate([("approved", "auto-judge: groq/a 0.80 + cloudflare/b 0.90", "two providers agreed at 0.8 or more"), ("rejected", "Harish", "off topic")], start=1):
        rid = q.add(lane="competitor_intelligence", now="2026-11-11T00:00:00Z", output={}, route={"provider": "p", "model": "m"}, item_ids=[], data_class="internal", reason=RV.QUEUED_REASON)
        item = q.data["items"][rid]
        item.update({"decision": decision, "decided_by": who, "decided_at": "2026-11-12T00:00:00Z", "note": note})                    # decided BEFORE the M11 fix: the reason is still the queued one
    q.add(lane="x", now="2026-11-13T00:00:00Z", output={}, route={"provider": "p", "model": "m"}, item_ids=[], data_class="internal", reason=RV.QUEUED_REASON)       # still waiting: must stay as it is
    return q


def test_the_stale_reasons_are_only_shown_until_the_owner_confirms(tmp_path):
    from contentintel.ai import review as RV
    q = _queue(tmp_path)
    before = json.dumps(q.data, sort_keys=True)
    lines, changed = RV.correct_stale_reasons(q)
    assert changed == 0 and json.dumps(q.data, sort_keys=True) == before and any("WOULD change the reason text only" in ln for ln in lines) and "2 decided item(s) still carry" in lines[0]


def test_a_confirmed_correction_writes_exactly_the_wording_a_new_decision_gets_and_touches_nothing_else(tmp_path):
    from contentintel.ai import review as RV
    q = _queue(tmp_path)
    before = {rid: dict(item) for rid, item in q.data["items"].items()}
    lines, changed = RV.correct_stale_reasons(q, confirm=True)
    assert changed == 2
    after = q.data["items"]
    assert after["AR-0001"]["reason"] == "decided approved automatically: groq/a 0.80 + cloudflare/b 0.90 (two providers agreed at 0.8 or more)" and after["AR-0002"]["reason"] == "decided rejected by Harish (off topic)"
    for rid in ("AR-0001", "AR-0002"):
        assert after[rid]["reason_when_queued"] == RV.QUEUED_REASON
        assert {k: v for k, v in after[rid].items() if k not in ("reason", "reason_when_queued")} == {k: v for k, v in before[rid].items() if k != "reason"}
    assert after["AR-0003"] == before["AR-0003"]                                                                        # a pending item is not decided: untouched
    assert RV.correct_stale_reasons(q, confirm=True)[1] == 0                                                            # and a second run changes nothing


def test_the_correction_gives_the_same_text_decide_gives(tmp_path):
    from contentintel.ai import review as RV
    q = _queue(tmp_path)
    expected = dict(RV.stale_reasons(q))["AR-0001"]                                                                      # what the correction would write for the stale item
    rid = q.add(lane="x", now="2026-11-13T00:00:00Z", output={}, route={"provider": "p", "model": "m"}, item_ids=[], data_class="internal", reason=RV.QUEUED_REASON)
    q.decide(rid, "approved", "auto-judge: groq/a 0.80 + cloudflare/b 0.90", "2026-11-14T00:00:00Z", "two providers agreed at 0.8 or more")
    assert q.data["items"][rid]["reason"] == expected                                                                    # and what decide() writes today for the same decision


def test_the_review_correction_is_off_by_default_in_the_command_and_the_workflow():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ai-review-admin.yml").read_text(encoding="utf-8"))
    inputs = (wf.get(True) or wf["on"])["workflow_dispatch"]["inputs"]
    assert inputs["confirm_rewrite"]["default"] is False
    from contentintel import cli
    args = cli.build_parser().parse_args(["ai", "review", "--correct-reasons"]) if hasattr(cli, "build_parser") else None
    assert args is None or (args.correct_reasons is True and args.confirm_rewrite is False)


@pytest.mark.parametrize("channel,payload,expect", [
    ("v2ex", [{"title": "A hot V2EX topic", "url": "https://www.v2ex.com/t/1", "replies": 3, "member": {"username": "u"}, "node": {"name": "n"}, "content": "x", "created": 1}], "A hot V2EX topic"),
    ("bilibili", {"code": 0, "data": {"list": [{"title": "A hot video", "bvid": "BV1xx", "desc": "d", "owner": {"name": "o"}, "stat": {"like": 1, "view": 2, "reply": 3}, "pubdate": 4}]}}, "A hot video")])
def test_the_hot_run_works_end_to_end_with_the_real_client_the_real_ledger_and_a_fake_site(monkeypatch, capsys, channel, payload, expect):
    from contentintel import agent_reach_public as P
    monkeypatch.setattr(SV, "agent_reach_client", lambda settings, ch, purpose, **kw: P.PublicSites(ch, fetch=lambda url, headers, timeout: json.dumps(payload).encode()))
    registry = S.load_sources(str(ROOT / "sources.yaml"))
    store = MagicMock()
    args = SimpleNamespace(ar_channel=channel, what="hot", query="", url="", param=[], day=None, sources_config=str(ROOT / "sources.yaml"))
    code = OC._agentreach(args, store, H.HealthLedger({}, registry), {"instagram": {"timeout_seconds": 5}}, [SimpleNamespace(slug="b", name="B")], "2026-12-11T10:00:00Z")
    out = capsys.readouterr().out
    assert code == 0 and "1 result(s)" in out and expect in out, out
    saved = store.append_collected.call_args[0][1]
    assert saved["via"] == channel and saved["items"][0]["title"] == expect


def test_a_token_whose_own_claim_says_it_expired_is_tried_last_and_nothing_is_dropped():
    from contentintel import voice as V
    env = _env(("reddit_session", _jwt(1_000)), ("token_v2", "opaque-but-unknown"))
    assert V.reddit_session_tokens(env) == ["opaque-but-unknown", _jwt(1_000)]
    env = _env(("reddit_session", "opaque"), ("token_v2", _jwt(9_999_999_999)))
    assert V.reddit_session_tokens(env) == ["opaque", _jwt(9_999_999_999)]                                 # unknown or valid keep Collect's order


def test_the_reset_tool_gets_an_absolute_folder_even_when_the_launch_record_holds_a_relative_one(tmp_path, monkeypatch):
    from contentintel.ai import omniroute as om
    (tmp_path / "node_modules" / "omniroute" / "bin").mkdir(parents=True)
    for n in ("omniroute.mjs", "reset-password.mjs"):
        (tmp_path / "node_modules" / "omniroute" / "bin" / n).write_text("x")
    monkeypatch.chdir(tmp_path)
    side = om.OmniRouteSidecar(str(tmp_path / "node_modules" / "omniroute"), popen=lambda *a, **k: None)
    side._launch = (20996, Path("ai-work/omniroute-data-y"), Path("ai-work/l.log"))
    side.start = lambda *a: SimpleNamespace(wait_ready=lambda: side)
    seen = []
    side.reset_password_and_restart(runner=lambda cmd, **kw: (seen.append(kw), SimpleNamespace(returncode=0, stdout="", stderr=""))[1])
    assert seen[0]["env"]["DATA_DIR"] == str((tmp_path / "ai-work" / "omniroute-data-y").resolve())
