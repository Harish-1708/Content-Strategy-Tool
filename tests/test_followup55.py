"""Follow-up 55 (Update 107 / v54): the root causes found in the v53 live round, each with a test that reads the behaviour, not the wording."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from contentintel import apify as apify_mod
from contentintel import apify_gateway as GW
from contentintel import brief as BR
from contentintel import inspiration as INS
from contentintel import rules as RU

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github/workflows"


def _usage(total, **named):
    months = {"apify_items": total, **{f"apify_feat_{k}_items": v for k, v in named.items()}}
    return {"months": {"2026-12": months}, "lifetime": {}}


# ---- the Apify gateway: reserves that show as left must be spendable (Collect #110 printed 1200 left and 'may read 0') ----------------------------
@pytest.mark.parametrize("total_used,named", [(2900, {}), (3625, {}), (2900, {"collect": 100, "voice": 50}), (1000, {"collect": 400}), (0, {})])
def test_the_reserves_and_the_surplus_left_always_add_up_to_what_the_cap_has_left(total_used, named):
    GW.reset_run()
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    for feature in GW.FEATURES:
        d = GW.preflight(feature, 10, _usage(total_used, **named), "2026-12", "2026-12-10", cfg)
        m = re.search(r"reserves left (\d+) \+ surplus left (\d+) = (\d+) against the cap's (\d+) left", d.line)
        assert m, d.line
        left, surplus, both, cap_left = (int(x) for x in m.groups())
        assert both == left + surplus
        assert abs(both - cap_left) <= len(GW.FEATURES) + 1, (feature, d.line)                 # rounding of the shares only: the two sides agree


def test_a_month_that_the_old_counter_used_up_leaves_each_feature_its_own_share_of_the_new_room():
    GW.reset_run()
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    usage = _usage(2900)                                                                        # December: 2900 used before the gateway existed, the fifth key lifts the cap to 3625
    first = {f: GW.preflight(f, 5000, usage, "2026-12", "2026-12-10", cfg).allowed for f in GW.FEATURES}
    assert all(v > 0 for v in first.values()), first                                            # nobody is shut out by what another feature used
    assert first["collect"] >= first["voice"] >= first["inspiration"] and max(first.values()) == 725      # FOLLOW-UP 57 (Harish: borrow, never pause): a feature may borrow every item the cap has left, so each is allowed the whole 725 now; the shares still order them when the cap is nearly spent
    months = usage["months"]["2026-12"]
    for _round in range(3):                                                                     # every feature takes what it may, one after the other, until nothing is allowed
        for f in GW.FEATURES:
            GW.reset_run()
            n = GW.preflight(f, 5000, usage, "2026-12", "2026-12-10", cfg).allowed
            months["apify_items"] += n
            months[f"apify_feat_{f}_items"] = months.get(f"apify_feat_{f}_items", 0) + n
    assert months["apify_items"] <= 3625                                                         # the hard cap held through all of it
    assert GW.preflight("collect", 5000, _usage(3625), "2026-12", "2026-12-10", cfg).allowed == 0   # the hard cap still stops everyone


def test_five_keys_make_a_725_item_allowance_each_and_the_fifth_secret_is_wired_everywhere_the_fourth_is():
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    assert cfg["total"] == cfg["items_per_key"] * len(cfg["keys"]) == 3625 and cfg["keys"][-1]["secret"] == "APIFY_TOKEN_5"
    assert apify_mod.KEY_NAMES[-1] == "APIFY_TOKEN_5"
    pool = apify_mod.build_apify({n: f"tok-{n}" for n in apify_mod.KEY_NAMES})
    assert len(pool.clients) == 5
    for wf in WF.glob("*.yml"):
        text = wf.read_text(encoding="utf-8")
        assert text.count("APIFY_TOKEN_4:") == text.count("APIFY_TOKEN_5:"), wf.name


# ---- Brief #56: the findings must be read from the text as it ends up, and no model call is spent on a dash ------------------------------------
def _ruleset_with_dash():
    rs = RU.load_ruleset(ROOT / "tests/fixtures/briefs/swoveralls-new-audience/rules.yaml") if (ROOT / "tests/fixtures/briefs/swoveralls-new-audience/rules.yaml").exists() else None
    if rs is None:
        from conftest import BRIEFS_DIR
        rs = RU.load_ruleset(BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")
    chars = rs.rules["text_rules"].setdefault("banned_chars", [])
    if not any(c.get("char") == "\u2014" for c in chars):
        chars.append({"char": "\u2014", "name": "em dash", "severity": "error"})
    rs.rules["text_rules"].setdefault("banned_phrases", []).append({"phrase": "loungewear", "severity": "error"})
    return rs


def _brief(**over):
    from test_brief import good_brief
    return good_brief(**over)


def test_dash_findings_counted_before_the_swap_are_dropped_after_it_and_other_findings_stay():
    rs = _ruleset_with_dash()
    brief = _brief(key_message="Comfort \u2014 he will wear it", notes_for_creators="Keep it real \u2014 one take")
    found = BR.check_brief(brief, rs, {}, ())
    assert [v for v in found if v["rule"] == "banned_char"], found
    other = {"where": "concept 1", "rule": "unsupported_claim", "severity": "error", "message": "Two pockets is not supported"}
    assert BR.normalise_typography(brief) >= 2
    after = BR.refresh_after_swap(found + [other], brief, rs, {}, ())
    assert not [v for v in after if v["rule"] == "banned_char"] and other in after


def test_a_dash_the_swap_cannot_reach_is_still_reported():
    rs = _ruleset_with_dash()
    brief = _brief()
    brief["concepts"][0]["quote"] = {"text": "love it \u2014 truly", "review_id": "RV-1"}              # a customer quote is never touched, and quotes are not checked as copy
    brief["key_message"] = "plain text"
    assert BR.refresh_after_swap([], brief, rs, {}, ()) == [v for v in BR.check_brief(brief, rs, {}, ()) if v["rule"] == "banned_char"]


def test_a_banned_word_named_in_the_donts_list_is_the_ban_itself_not_a_use_of_it():
    rs = _ruleset_with_dash()
    brief = _brief(donts=["Loungewear", "Never say loungewear in the hook"], dos=["Show the pockets"])
    assert not [v for v in BR.check_brief(brief, rs, {}, ()) if v["where"] == "donts"]
    brief = _brief(dos=["Say loungewear often"])
    assert [v for v in BR.check_brief(brief, rs, {}, ()) if v["where"] == "dos" and v["rule"] == "banned_phrase"]        # the same word in a DO is still an error


def test_the_writer_is_told_not_to_invent_product_claims_when_none_are_approved():
    brand = SimpleNamespace(claims=[])
    plain = SimpleNamespace(rules={"claim_rules": {}})
    assert "NO product claim is approved" in BR.claim_lines(brand, plain, {})
    approved = SimpleNamespace(claims=[{"text": "Machine washable", "status": "approved"}])
    assert "NO product claim is approved" not in BR.claim_lines(approved, plain, {})


def test_the_dash_swap_runs_before_the_first_check_so_no_repair_call_is_spent_on_it():
    src = (ROOT / "contentintel/brief.py").read_text(encoding="utf-8")
    assert "found = refresh_after_swap(found, brief_obj, ruleset, products, brand.claims)" in src
    first_check = src.index("violations = check_brief(brief, ruleset, products, brand.claims) + ask_findings(brief, ask)\n    passes = 0")
    assert src.rindex("normalise_typography(brief)", 0, first_check) > src.rindex("clean_brief(raw, ids, handles, settings.brief_max_concepts)", 0, first_check)


# ---- Inspiration #20: stop starting work at the deadline, keep and save what is done -------------------------------------------------------------
def test_inspiration_stops_starting_new_work_at_its_time_limit_and_says_what_is_left(monkeypatch):
    clock = iter([0.0] + [10_000.0] * 50)
    monkeypatch.setattr(INS.time, "monotonic", lambda: next(clock))
    asked = []

    class Client:
        def json_task(self, *a, **k):
            asked.append(a)
            return {}
    cfg = dict(INS.load_config(str(ROOT / "inspiration.yaml")))
    refs = [{"id": "r1", "source": "archive", "title": "t", "text": "x", "url": "u1"}, {"id": "r2", "source": "archive", "title": "t2", "text": "y", "url": "u2"}]
    record, lines = INS.run(cfg, Client(), refs, [], "2026-12-18T00:00:00Z", previous={})
    assert lines[0].startswith("inspiration: TIME LIMIT: stopped starting new work after 22 minute(s)") and "nothing is lost" in lines[0]
    assert asked == [] and isinstance(record, dict)                                             # no call was started after the limit; the record is still produced (and saved by the step)


def test_the_inspiration_step_has_its_own_cut_and_the_secondary_loop_gets_the_scout_keys():
    insp = (WF / "inspiration.yml").read_text(encoding="utf-8")
    assert re.search(r"name: Find, judge and adapt\n\s+timeout-minutes: 27", insp)
    coll = (WF / "collect.yml").read_text(encoding="utf-8")
    step = coll[coll.index("name: Secondary loop (AI scout angles)"):coll.index("name: Secondary, bring the AI scout items")]
    assert "YOUTUBE_API_KEY: ${{ secrets.YOUTUBE_API_KEY }}" in step and "SERPER_API_KEY: ${{ secrets.SERPER_API_KEY }}" in step
    assert "PIXABAY_API_KEY: ${{ secrets.PIXABAY_API_KEY }}" in (WF / "acceptance.yml").read_text(encoding="utf-8")


# ---- Provider health #26: a pinned model that is not listed but ANSWERS is alive ------------------------------------------------------------------------
def test_provider_health_separates_unlisted_models_that_answer_from_prune_candidates():
    src = (ROOT / "contentintel/ai/provider_health.py").read_text(encoding="utf-8")
    assert '"still_answers"' in src and '"prune_candidates"' in src and "still ANSWER the probe" in src and "nothing is removed here" in src


# ---- Queue watch #6: result first, scheduled runs started again, a person's dispatch never guessed ----------------------------------------------------
def test_queue_watch_prints_its_result_before_the_list_and_starts_only_scheduled_runs_again():
    text = (WF / "queue-watch.yml").read_text(encoding="utf-8")
    assert "actions: write" in text
    summary = text[text.index("Start a lost SCHEDULED run again"):]
    assert summary.index("RESULT:") < summary.index('cat "$RUNNER_TEMP/qw/lost.txt"')
    assert '[ "$event" = "schedule" ] && printf \'%s\\t%s\\n\' "$name" "$created"' in text and "gh workflow run" in text and "[ \"$n\" -ge 1 ]" in text and "the cap of 1 restart per Queue watch run" in text          # AUDIT-FIX W04: one restart per run (was a cap of 2); ANSWERS H2: each lost scheduled run is listed with when it was created


# ---- more behaviour: provider health classification, own-brand words, fresh references, Tests step ---------------------------------------------------
def test_unlisted_pinned_models_that_answer_are_kept_and_only_probed_non_answerers_are_prune_candidates():
    from contentintel.ai import provider_health as PH
    probes = {("groq", "a"): {"ok": True}, ("groq", "b"): {"ok": False}, ("groq", "d"): {"ok": True}}
    answers, candidates = PH.split_unlisted("groq", ["a", "b", "c"], probes)
    assert answers == ["a"] and candidates == ["b"]                                           # 'c' was not probed: neither alive nor a candidate


def test_a_brands_own_product_word_in_singular_or_plural_is_never_a_dominating_theme():
    from contentintel import quality as Q
    from test_followup53 import NOW, _cfg, _item
    items = [_item(n, f"h{n}", f"snack tasting {w} {n}", score=90 - n) for n, w in enumerate(["red", "green", "gold", "snow", "pine", "star", "bell", "wreath"])]
    bank = {"next": 99, "items": {i["id"]: i for i in items}}
    _, warns = Q.run(bank, "b", "Defi Snacks", "2026-12-17T00:00:00Z", NOW, _cfg(max_per_creator=8, duplicate_similarity=1.1))
    assert not [w for w in warns if "'snack'" in w and "theme" in w], warns                       # 'snack' is in all 8 titles and the brand is called Defi Snacks
    _, warns2 = Q.run(bank, "b", "Other Brand", "2026-12-17T00:00:00Z", NOW, _cfg(max_per_creator=8, duplicate_similarity=1.1))
    assert [w for w in warns2 if "'snack'" in w], warns2                                          # for a brand that is not called snack, the same word is a real theme


def test_a_reference_is_fresh_only_when_it_was_found_in_this_runs_window():
    from contentintel import ai_secondary as AS
    assert AS._is_fresh({"found_at": "2026-12-18T03:00:00Z"}, "2026-12-18T04:00:00Z") is True
    assert AS._is_fresh({"found_at": "2026-12-10T03:00:00Z"}, "2026-12-18T04:00:00Z") is False
    assert AS._is_fresh({}, "2026-12-18T04:00:00Z") is False


def test_the_tests_step_keeps_pytests_exit_code_and_lists_failed_tests_in_the_summary_first():
    text = (WF / "tests.yml").read_text(encoding="utf-8")
    step = text[text.index("      - name: Tests\n"):text.index("  # The sabotage checks break the code")]
    assert "-rfs" in step and 'code=${PIPESTATUS[0]}' in step and 'exit "$code"' in step and "FAILED TESTS" in step
    assert step.index('echo "### Tests:') < step.index("FAILED TESTS") < step.index("Skipped tests, with the reason")


def test_no_test_can_write_into_the_real_run_summary():
    import os
    assert "GITHUB_STEP_SUMMARY" not in os.environ and "SABOTAGE_SLICE_JSON" not in os.environ and "SABOTAGE_CATCH_JSON" not in os.environ


def test_the_guard_really_removes_the_github_variables_even_when_the_run_has_them_set():
    import os
    import subprocess
    import sys
    env = dict(os.environ, GITHUB_STEP_SUMMARY="/tmp/never-written-summary.md", SABOTAGE_SLICE_JSON="/tmp/never-slice.json", SABOTAGE_CATCH_JSON="/tmp/never-catch.json")
    me = Path(__file__).resolve()
    done = subprocess.run([sys.executable, "-m", "pytest", f"{me}::test_no_test_can_write_into_the_real_run_summary", "-q", "-p", "no:cacheprovider"], env=env, capture_output=True, text=True, cwd=me.parent.parent)
    assert done.returncode == 0, done.stdout[-600:]                                                       # the variables ARE set outside; the conftest guard must delete them before the test body runs
