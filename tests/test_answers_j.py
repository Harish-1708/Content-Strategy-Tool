"""ANSWERS J (30 Dec 2026): the fixes from the runs after the answers I upload (Collect #136, Sessions #61, Acceptance #69, Brief #78, Provider health #50, Pool retest #19, Tests #1713,
Catalogue sync #199). Every test checks behaviour: the function is called and its result is read."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel import debug_scrub as DS                                                           # noqa: E402
from contentintel.ai import provider_health as PH                                                    # noqa: E402
from contentintel.ai import ranking as RK                                                            # noqa: E402

# a made-up store: the full-size overalls say "six pockets" in words, the kids' pair "5 pockets" in digits; options are a list of {name, value} as the catalogue file keeps them
PRODUCTS = {
    "overalls-navy": {"title": "Brandx - Navy", "product_type": "Overalls", "body_text": "Six pockets, adjustable straps. 95% organic cotton, 5% spandex.", "tags": [],
                      "variants": [{"options": [{"name": "Color", "value": "Navy"}, {"name": "Size", "value": "M"}], "price": 79.0}, {"options": [{"name": "Color", "value": "Sage"}], "price": 79.0}]},
    "kids-navy": {"title": "Kids Brandx - Navy", "product_type": "Overalls", "body_text": "5 pockets and a hidden zip.", "tags": [],
                  "variants": [{"options": [{"name": "Color", "value": "Navy"}], "price": 9.5}]},
}


# ---- J1: number words, counts held to their own word, exact prices --------------------------------------------------------------------------------------------------------

def test_j1_six_in_words_proves_6_in_digits_and_the_other_way_round():
    ok, why, missing = BR.catalogue_check("Brandx are an overall with 6 pockets, made of 95% cotton and 5% spandex, priced at $79.", PRODUCTS, ["Brandx"])
    assert ok and missing == [] and "6" in why                                                       # BR-0012's key message: TRUE, and no longer dropped
    assert BR.catalogue_check("Kids Brandx have five pockets.", PRODUCTS, ["Brandx"])[0] is True


def test_j1_a_count_must_stand_with_its_own_word_where_the_catalogue_counts_that_thing():
    ok, why, missing = BR.catalogue_check("Brandx have 9 pockets.", PRODUCTS, ["Brandx"])
    assert not ok and missing == ["9 pockets"] and why == "the store's own catalogue does not show 9 pockets"          # a stray 9 ($9.50) never proves "9 pockets"
    assert BR.catalogue_check("Brandx have 5 straps.", PRODUCTS, ["Brandx"])[0] is True              # the catalogue never counts straps: today's rule (a figure that stands anywhere) is kept


def test_j1_a_price_must_be_that_price():
    assert BR.catalogue_check("Kids Brandx cost $9.", PRODUCTS, ["Brandx"])[:2] == (False, "the store's own catalogue does not show $9")          # $9.50 does not show $9
    assert BR.catalogue_check("Brandx cost $79.00.", PRODUCTS, ["Brandx"])[0] is True


def test_j1_list_shaped_options_are_read():
    assert "sage" in BR.catalogue_blob(PRODUCTS) and BR.catalogue_check("Brandx come in Sage at $79.", PRODUCTS, ["Brandx"])[0] is True          # Sage stands only in a variant's options


# ---- J2: once a claim is dropped for a fact, the same fact goes everywhere -------------------------------------------------------------------------------------------------

class _Reg:
    def __init__(self, blocked):
        self.blocked = blocked

    def gate(self, text):
        return {"findings": [{"result": "BLOCKED", "sentence": s, "claim": "cl-1", "why": "the ledger says conflicted"} for s in self.blocked if s in text]}


def test_j2_a_dropped_fact_is_dropped_from_scripts_hooks_and_the_do_lines_too():
    blocked = "Brandx are an overall with 9 pockets and cost $79."
    brief = {"key_message": blocked, "dos": ["State only catalogue facts: 9 pockets, price $79.", "Show the straps."],
             "concepts": [{"name": "one", "script": "I found Brandx. They have 9 pockets. They are $79.", "hook": "Nine pockets, zero stress."}]}
    notes = BR.hold_unverified_claims(brief, _Reg([blocked]), True, products=PRODUCTS, brand_words=["Brandx"])
    c = brief["concepts"][0]
    assert "9 pockets" not in c["script"] and "They are $79." in c["script"] and "I found Brandx." in c["script"]          # only the sentence with the unproven fact goes
    assert "Nine pockets" not in c.get("hook", "")                                                   # the same fact written as a word
    assert brief["dos"] == ["Show the straps."]
    assert sum("same unproven fact dropped" in n for n in notes) >= 3 and any(h["where"] == "dos" for h in brief["held_claims"])


def test_j2_a_true_fact_elsewhere_is_kept():
    blocked = "Brandx won an award with 6 pockets."
    brief = {"key_message": blocked, "dos": ["Say 6 pockets."], "concepts": [{"name": "one", "script": "They have 6 pockets."}]}
    BR.hold_unverified_claims(brief, _Reg([blocked]), True, products=PRODUCTS, brand_words=["Brandx"])
    assert blocked not in brief["key_message"]                                                       # dropped: the catalogue cannot prove an award
    assert brief["concepts"][0]["script"] == "They have 6 pockets." and brief["dos"] == ["Say 6 pockets."]          # the award was the problem, not the pockets: nothing else is chased


# ---- J3: a daily cap is a rest, not a death --------------------------------------------------------------------------------------------------------------------------------

def test_j3_a_daily_cap_is_paused_and_never_dropped():
    assert PH.classify("Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day") == "rate_limited"
    assert PH.classify("[bazaarlink/auto:free] [429]: You have reached the daily limit") == "rate_limited"
    assert PH.classify("402 Payment Required: insufficient balance") == "credits"                    # a real out-of-credit answer is still dead
    assert PH.classify("404 model not found") == "dead"
    assert PH.state_of({"ok": False, "class": PH.classify("free-models-per-day")}) == "paused"


# ---- J4: a model found by an earlier health run stays approved while it answers ---------------------------------------------------------------------------------------------

def test_j4_a_model_found_earlier_stays_on_the_found_list_while_it_answers():
    earlier = PH.R_model("Qwen2.5-VL-72B-Instruct")
    pinned = SimpleNamespace(id="gpt-oss-20b", note="pinned in ai_providers.yaml")
    reg = SimpleNamespace(providers={"ovh": SimpleNamespace(models=(pinned, earlier))})
    probes = {("ovh", "Qwen2.5-VL-72B-Instruct"): {"ok": True}, ("ovh", "gpt-oss-20b"): {"ok": True}, ("ovh", "New-9B"): {"ok": True}}
    found = PH.found_and_passing(reg, {"ovh": ["New-9B"]}, probes)
    assert found == {"ovh": ["New-9B", "Qwen2.5-VL-72B-Instruct"]}                                   # the pinned model is not "found"; the earlier find is kept
    assert "vision" in earlier.capabilities
    probes[("ovh", "Qwen2.5-VL-72B-Instruct")] = {"ok": False}
    assert PH.found_and_passing(reg, {}, probes).get("ovh", []) == []                                      # silent today: it drops off, as before


# ---- J5: the pool retest never scores a resting provider as failed --------------------------------------------------------------------------------------------------------

class _Router:
    def __init__(self, answers, capable=lambda lane, route: True):
        self.answers, self._capable = answers, capable
        self.registry = SimpleNamespace(providers={})
        self.usage = SimpleNamespace(load=lambda prov, now: 0.0)

    def _routes(self, lane):
        return [{"provider": p, "model": m} for p, m in self.answers]

    def capable(self, lane, route):
        return self._capable(lane, route)

    def run_route(self, name, route, **kw):
        return self.answers[(route["provider"], route["model"])]


def test_j5_a_free_limit_answer_is_not_measured_so_the_route_is_not_dropped():
    lanes = {"conflict_check_json": SimpleNamespace(needs=("text",), claude_leads=False)}
    r = _Router({("ovh", "a"): {"status": "error", "reason": "the provider answered 429: its free limit was reached"},
                 ("ovh", "b"): {"status": "error", "reason": "the provider refused the request"}})
    lines = []
    rep = RK.run_ranking(r, lanes, ["conflict_check_json"], now="2026-12-30T00:00:00Z", progress=lines.append)["conflict_check_json"]
    assert [x["model"] for x in rep["not_measured"]] == ["a"] and "resting for its free limit" in rep["not_measured"][0]["why"]
    assert [x["model"] for x in rep["excluded"]] == ["b"]                                            # a real refusal is still a failure
    assert any("ovh/a: not measured: resting for its free limit" in x for x in lines)


def test_j5_a_low_score_says_why_and_a_text_model_is_named_for_a_picture_job():
    lanes = {"visual_review_json": SimpleNamespace(needs=("text", "vision"), claude_leads=False)}
    r = _Router({("google", "flash"): {"status": "ok", "output": "{}"}, ("groq", "text-only"): {"status": "ok", "output": "{}"}},
                capable=lambda lane, route: route["model"] != "text-only")
    rep = RK.run_ranking(r, lanes, ["visual_review_json"], now="2026-12-30T00:00:00Z")["visual_review_json"]
    assert rep["excluded"][0]["failures"][0].startswith("it answered, but the answer scored 0.0")
    assert rep["not_measured"][0]["model"] == "text-only" and "cannot do what the visual_review_json job needs" in rep["not_measured"][0]["why"]


# ---- J6: a missing main slice makes the catch map merge PARTLY (red) ------------------------------------------------------------------------------------------------------

def _main_merge_script():
    text = (ROOT / ".github/workflows/sabotage-catch-map.yml").read_text(encoding="utf-8")
    step = text[text.index("Merge the main slices' catch maps"):]
    body = step[step.index("python3 - <<'PY'"):]
    body = body[body.index("\n") + 1:]                                                              # the script starts on the line after the heredoc line
    body = body[:body.index("\n          PY")]
    return "\n".join(line[10:] if line.startswith("          ") else line for line in body.splitlines())


def _run_main_merge(tmp_path, slices, main_jobs):
    (tmp_path / "tests/sabotage").mkdir(parents=True)
    (tmp_path / "tests/sabotage/catch_map.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/tests.yml").write_text((ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"), encoding="utf-8")
    for i in slices:
        d = tmp_path / f"main-slices/sabotage-slice-{i}"
        d.mkdir(parents=True)
        (d / "catch_map.json").write_text(json.dumps({f"bug-{i}": "tests/test_x.py"}), encoding="utf-8")
    (tmp_path / "catchmap-state.txt").write_text("merged", encoding="utf-8")
    proc = subprocess.run([sys.executable, "-c", _main_merge_script()], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "MAIN_JOBS": str(main_jobs)})
    return proc.stdout + proc.stderr, (tmp_path / "catchmap-state.txt").read_text(encoding="utf-8").strip()


def test_j6_eleven_of_twelve_main_slices_is_partly(tmp_path):
    out, state = _run_main_merge(tmp_path, range(11), 12)
    assert state == "partial" and "CATCH MAP MAIN: PARTLY: 11 of 12 main slice map(s) found; missing main slice(s): 12/12" in out


def test_j6_all_twelve_stay_merged(tmp_path):
    out, state = _run_main_merge(tmp_path, range(12), 12)
    assert state == "merged" and "PARTLY" not in out


# ---- J7: the catalogue sync's two archive counts agree ----------------------------------------------------------------------------------------------------------------------

def test_j7_the_automatic_archive_count_is_printed_beside_the_archive_file_count(monkeypatch):
    from contentintel import sync as S
    monkeypatch.delenv("CATALOGUE_AUTO_ARCHIVE", raising=False)
    res = S.SyncResult(brand="b", state="ok", gate=SimpleNamespace(status="pass", reasons=[], count=1), count=1,
                       auto_archived=[{"product_id": "9", "title": "Model Navy"}, {"product_id": "8", "title": "Model Grey"}])
    text = S.format_report(res, None, "2026-12-30T00:00:00Z", {})
    assert "archived automatically this sync: 2 product(s)" in text


# ---- J8: the scrub counts only what it really changed -----------------------------------------------------------------------------------------------------------------------

def test_j8_a_value_already_redacted_is_not_counted_again():
    counts = {}
    once = DS.scrub_text('{"password": "hunter22secret"} Bearer abcdefghijklmnop', environ={}, counts=counts)
    assert counts == {"tokens": 1, "bearer_jwt": 1} and "hunter22secret" not in once
    again = {}
    assert DS.scrub_text(once, environ={}, counts=again) == once and again == {}


# ---- J10: a plan run never saves under the name the Collect guard counts ----------------------------------------------------------------------------------------------------

def _collect_save_script(step_name):
    text = (ROOT / ".github/workflows/collect.yml").read_text(encoding="utf-8")
    step = text[text.index(f"- name: {step_name}"):]
    body = step[step.index("run: |") + len("run: |"):]
    out = []
    for line in body.splitlines()[1:]:
        if line.strip() and not line.startswith("          "):
            break
        out.append(line[10:])
    return "\n".join(out)


def _save_in_temp_repo(tmp_path, step_name, mode):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
        subprocess.run(["git", "-C", str(tmp_path), "config", k, v], check=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/state.json").write_text("{}", encoding="utf-8")
    env = {**os.environ, "RUN_MODE": mode, "CANCELLED": "false"}
    subprocess.run(["bash", "-c", _collect_save_script(step_name)], cwd=tmp_path, env=env, capture_output=True, text=True)
    subject = subprocess.run(["git", "-C", str(tmp_path), "log", "-1", "--format=%s"], capture_output=True, text=True).stdout.strip()
    guard = subprocess.run(["git", "-C", str(tmp_path), "log", "--grep=^Collect ", "--format=%h", "-1"], capture_output=True, text=True).stdout.strip()
    return subject, guard


def test_j10_a_plan_run_saves_under_another_name_so_the_guard_does_not_count_it(tmp_path):
    for i, step in enumerate(("Save the PRIMARY result (before the secondary loop starts)", "Save the data")):
        subject, guard = _save_in_temp_repo(tmp_path / str(i), step, "plan")
        assert subject.startswith("Collect-tool state (plan run, nothing collected)") and guard == "", step


def test_j10_a_real_collect_still_saves_as_collect(tmp_path):
    subject, guard = _save_in_temp_repo(tmp_path, "Save the data", "collect")
    assert re.match(r"Collect \d{4}-\d\d-\d\dT\d\d:\d\dZ$", subject) and guard != ""


# ---- J11: the footage record never keeps the saved-profile page's words ---------------------------------------------------------------------------------------------------

def test_j11_a_saved_profile_page_is_not_quoted_and_other_pages_are_scrubbed(monkeypatch):
    from contentintel import footage_fetch as FF
    page = "See everyday moments from your close friends. dummy_profile.1 Continue Use another profile Create new account"
    q = FF._page_quote(page)
    assert "dummy_profile.1" not in q and "saved-profile login page" in q
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "dummy_profile.1")
    q2 = FF._page_quote("Log in to see photos from dummy_profile.1 and friends.")
    assert "dummy_profile.1" not in q2 and q2.startswith(' (the page said: "')
    assert FF._page_quote("   ") == ""


# ---- J12: the saved profile name comes only from the secret ---------------------------------------------------------------------------------------------------------------

def test_j12_the_name_comes_from_the_secret_and_an_empty_secret_is_said_without_a_click(monkeypatch, capsys):
    import pytest
    from contentintel import browser as B
    from contentintel import collectors as C
    from contentintel.browser import LoginWall
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "dummy_profile.1")
    assert B.load_browser_settings(str(ROOT / "browser.yaml"))["sites"]["instagram"]["saved_profile"] == "dummy_profile.1"
    monkeypatch.setenv("INSTAGRAM_PROFILE_USERNAME", "")
    ig = B.load_browser_settings(str(ROOT / "browser.yaml"))["sites"]["instagram"]
    assert "saved_profile" not in ig                                                                   # nothing in the public file
    ig = {**ig, "one_capture": False}          # ANSWERS L (1 Jan 2027, owner requirement 2): Instagram's default is now one capture with no Continue click; this proves the click for when the owner sets one_capture: false
    clicks = []

    class Br:
        identity = {"allow_login": False}

        def open(self, url):
            pass

        def wait(self, s):
            pass

        def screenshot(self, n):
            pass

        def click(self, s):
            return False

        def click_saved_profile(self, handle):
            clicks.append(handle)
            return True
    monkeypatch.setattr(C, "session_state", lambda b, c: "login_wall")
    monkeypatch.setattr(C, "check_warning", lambda *a, **k: None)
    creds = {"cookies": "[]", "cookies_from": "INSTAGRAM_LOGIN_SESSION"}
    with pytest.raises(LoginWall) as e:
        C.ensure_session(Br(), "instagram", ig, creds)
    out = capsys.readouterr().out
    assert clicks == [] and "saved profile -> not tried: INSTAGRAM_PROFILE_USERNAME is empty" in out
    assert "INSTAGRAM_PROFILE_USERNAME is empty" in str(e.value)


# ---- J13: Apify lines name the key number only ------------------------------------------------------------------------------------------------------------------------------

def test_j13_the_bounds_and_reconcile_lines_name_no_account():
    from contentintel import apify as A
    from contentintel import apify_budget as AB
    lines = A.bounds_lines([{"used": 1.0, "limit": 5.0, "ends": "2026-12-20"}], "2026-12-14", identities=[{"username": "acct_one", "email": "a@example.com", "error": ""}])
    assert lines[0].startswith("  apify bounds key 1: allowance") and "acct_one" not in "\n".join(lines)
    text = "\n".join(AB.pool_reconcile_lines(AB.pool_rows({"key1": {"used": 4.9, "limit": 5.0, "ends": "2026-12-30"}}, "2026-12-20", {"key1": "acct_one"})))
    assert "acct_one" not in text and "key1" in text


# ---- J14: 'first-time buyers' buy for themselves; the writer and the reviewer read the same rule -------------------------------------------------------------------------------

def test_j14_an_ask_without_gift_is_a_self_purchase_for_writer_reviewer_and_checks():
    from contentintel import validators as V
    ask = "A New Year comfort push for first-time buyers"
    assert BR.ask_role(ask) == "self" and BR.ask_role("A holiday gift for mums") == ""
    assert V.SELF_PURCHASE_NOTE in V.review_prompt({"title": "t", "key_message": "k", "audience": "first-time buyers", "concepts": []}, [], ask=ask)
    assert "(a self-purchase: the buyer is the wearer)" in V.review_prompt({"title": "t", "key_message": "k", "audience": "first-time buyers", "concepts": []}, [], ask=ask)
    assert V.SELF_PURCHASE_NOTE not in V.review_prompt({"title": "t", "key_message": "k", "concepts": []}, [], ask="Father's Day gifting ideas")
    gift = {"concepts": [{"name": "dad", "hook": "Your dad needs this.", "script": "I got Brandx as a gift for your dad."}]}
    assert any(f["rule"] == "ask_role" and "THEMSELVES" in f["message"] for f in BR.role_findings(gift, ask))


def test_j14_the_writer_prompt_carries_the_rule_only_when_the_ask_says_no_gift(monkeypatch):
    from contentintel import validators as V
    monkeypatch.setattr(BR, "claim_lines", lambda *a, **k: "")
    monkeypatch.setattr(BR, "_rules_text", lambda r: "")
    brand = SimpleNamespace(name="Brandx", domain="brandx.example")
    assert V.SELF_PURCHASE_NOTE in BR.build_prompt(brand, "A New Year comfort push for first-time buyers", [], {}, None, 3)
    assert V.SELF_PURCHASE_NOTE not in BR.build_prompt(brand, "A holiday gift for mums", [], {}, None, 3)
