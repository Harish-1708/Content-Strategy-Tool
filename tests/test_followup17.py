"""Follow-up 15 (v14): the second opinion on every verdict, the Reddit relevance filter on every route, the archive after a skipped actor, the page cap per profile, the brief's reconciled note,
the real concept number, the correction loop, the creative-intel ideas, the Sheets guard and the numbered-brief shape the MPT job reads."""
from types import SimpleNamespace

import pytest

from contentintel import batch3_cli as B3
from contentintel import brief as BR
from contentintel import canon as C
from contentintel import footage_fetch as FF
from contentintel import formulas as F
from contentintel import reddit_posts as RP
from contentintel import sheets as SH
from contentintel import storyboard as SB
from contentintel import verify_claims as VC
from contentintel import voice as V
from test_apify_budget import lane
from test_followup16 import BrokenAlways, PageStore, archive_rows, judge_once

AT = "2026-12-04T10:00:00Z"


def test_a_low_confidence_first_answer_still_gets_a_second_opinion_that_is_shown_with_it(tmp_path):
    queue, verdicts, notes, router = judge_once(tmp_path, (0.6, True), (0.9, True))
    v = verdicts["rival"]
    assert len(router.calls) == 2 and router.calls[1] == ("p1",) and v["second"]["provider"] == "p2" and v["second"]["agrees"] is True
    assert queue.data["items"][v["review_id"]]["decision"] == "" and any("below 0.8" in n and "agrees" in n for n in notes)


def test_the_numbered_brief_record_keeps_its_content_apart_from_the_rules_folder_name():
    record = {"id": "BR-0005", "brief": "swoveralls-rules", "content": {"concepts": [{"name": "A"}]}}
    assert B3.brief_content(record) == {"concepts": [{"name": "A"}]}
    assert B3.brief_content({"brief": {"concepts": []}}) == {"concepts": []} and B3.brief_content({"brief": "name"}) == {} and B3.brief_content(None) == {}


def test_a_post_needs_half_of_the_topics_words_or_the_brand_word_not_one_generic_word():
    assert V.on_topic({"title": "healthy chocolate bars"}, "healthy chocolate snack")
    assert not V.on_topic({"title": "Starbucks new snack menu"}, "healthy chocolate snack")
    assert V.on_topic({"title": "Defi Snacks review"}, "healthy chocolate snack", extra=("defi",))
    assert not V.on_topic({"title": "My Burger King has no burgers"}, "Defi Snacks review")


class ReddStore:
    def __init__(self, records=None):
        self.records, self.extras = records or [], {}

    def read_collected(self, slug):
        return list(self.records)

    def rewrite_collected(self, slug, records):
        self.records = list(records)

    def read_extra(self, slug, name):
        return self.extras.get(name)

    def write_extra(self, slug, name, data):
        self.extras[name] = data


def test_saved_junk_and_repeated_posts_are_taken_out_and_kept_with_the_reason():
    junk = {"title": "My Burger King has no burgers", "handle": "r/DeFi", "item_id": "a"}
    good = {"title": "Best overalls for welding", "handle": "r/Workwear", "item_id": "b"}
    rec = {"source": RP.SOURCE, "seeds": {"searches": ["overalls"]}, "items": [junk, good, dict(good, item_id="c")]}
    store = ReddStore([rec, {"source": "other", "items": [junk]}])
    removed, note = RP.clean_saved(store, SimpleNamespace(slug="swoveralls", name="Swoveralls"), AT)
    assert removed == 2 and "2 saved Reddit row(s) removed" in note
    assert store.records[0]["items"] == [good] and store.records[1]["items"] == [junk]                 # only Reddit rows are touched
    assert [d["why"] for d in store.extras["reddit_dropped"]["dropped"]] == ["off-topic", "repeat"]


def test_the_actors_own_answer_is_filtered_too():
    a = BrokenAlways()
    lv = lane(a)
    notes = []
    kept = lv._relevant_reddit([{"title": "My Burger King has no burgers"}, {"title": "overalls for work"}], "overalls", notes)
    assert [r["title"] for r in kept] == ["overalls for work"] and any("off-topic" in n for n in notes)


def test_the_archive_is_asked_even_when_the_actor_is_skipped_for_want_of_allowance_or_money():
    a = BrokenAlways()
    lv = lane(a)
    lv.archive_http = lambda url, timeout=25: (200, archive_rows(3))
    lv.committed_usd = lv.run_usd_cap                                            # the run's money cap is used up: the actor is not asked
    items, notes = lv.run("overalls", reddit_backup=True)
    assert [i for i in items if i["source"] == "reddit"] and any("not asked (this run has already committed" in n for n in notes)


def test_the_days_page_cap_is_checked_before_every_profile_not_once_per_run(tmp_path):
    store = PageStore()
    store.log = {"days": {"2026-12-04": {"instagram": 3}}}
    called = []
    lister = FF.guarded_instagram_lister(store, AT, "[]", {"min_hours_between_runs": 0, "max_profiles_per_run": 5, "max_pages_per_day": 4}, health_path=str(tmp_path / "n.json"),
                                         reader=lambda a, c: (called.append(a), (["u"], ""))[1])
    first, second = lister("a"), lister("b")
    assert called == ["a"] and "for today are used" in second[1] and lister.stopped() and first[0] == ["u"]


def test_a_stray_cited_item_is_not_counted_and_the_repair_note_carries_the_combined_sentence():
    record = {"items": ["i1", "i2"], "used_items": ["i1", "zz"], "violations": [], "validator_findings": [{"severity": "error", "rule": "r1", "where": "w", "message": "m"}], "review": {"verdict": "revise", "problems": []}, "status": "needs review"}
    text = BR.checks_text(record)
    assert "validator bank: 1 error(s)" in text and "reviewer: revise" in text and "because of" in text


def test_a_gate_finding_names_the_real_concept_number():
    board = SB.build({"name": "Boiler", "format": "reel", "script": "Hook line here. Next line follows."}, brief_id="BR-1", concept_no=3)
    lib = F.load_library(__import__("contentintel.connections", fromlist=["x"]).external_dir())
    findings = SB.check(board, lib, claim_gate=lambda b: [{"where": "concept 1: hook", "rule": "x", "severity": "error", "message": "m"}])
    assert [f["where"] for f in findings if f["rule"] == "x"] == ["concept 3: hook"]


class Corrector:
    def __init__(self, answers):
        self.answers, self.seen = answers, []

    def json_task(self, system, user, max_tokens=None):
        self.seen.append(system[:20])
        return self.answers.pop(0)


def seeded(tmp_path):
    from pathlib import Path
    reg = C.Registry(tmp_path / "data", "swoveralls")
    C.apply_seed(reg, C.load_seed(Path("brands/swoveralls/claims_seed.yaml")), AT)
    return reg


def contra(url, quote):
    return {"url": url, "domain": url.split("/")[2], "quote": quote, "close": True, "risk": "low", "medium": "press"}


def test_a_wrong_claim_gets_every_quotation_tried_then_an_open_question_and_a_corrected_canon_proposal(tmp_path):
    reg = seeded(tmp_path)
    claim = next(c for c in reg.state()["claims"].values() if c["text"].startswith("Awards"))
    q1, q2 = "The firm was founded in 2019 according to the company register entry.", "Swoveralls was founded in 2019, the register says about the firm."
    report = {"calls": 0, "errors": 0, "notes": []}
    judge = Corrector([{"corrected": "", "quote": ""}, {"corrected": "Swoveralls was founded in 2019.", "quote": "Swoveralls was founded in 2019, the register says"}])
    new_id = VC.propose_correction(reg, claim, [contra("https://a.example.com/1", q1), contra("https://b.example.com/2", q2)], judge=judge, now=AT, report=report)
    assert len(judge.seen) == 2 and reg.state()["claims"][new_id]["text"] == "Swoveralls was founded in 2019." and report["corrections"][0]["kind"] == "corrected claim"
    reg2 = seeded(tmp_path / "b")
    claim2 = next(c for c in reg2.state()["claims"].values() if c["text"].startswith("Awards"))
    report2 = {"calls": 0, "errors": 0, "notes": []}
    judge2 = Corrector([{"corrected": "", "quote": ""}, {"open_question": "Is it true Swoveralls won awards? A register says otherwise."}])
    open_id = VC.propose_correction(reg2, claim2, [contra("https://a.example.com/1", q1)], judge=judge2, now=AT, report=report2)
    got = reg2.state()["claims"][open_id]
    assert got["status"] == "unverified" and got["text"].startswith("Is it true") and "OPEN QUESTION" in got["reason"] and report2["corrections"][0]["kind"] == "open question" and any("offered as an open question" in n for n in report2["notes"])


def test_the_run_prints_the_corrections_it_proposed():
    from contentintel import batch2_cli as B2
    tail = B2._outcome_tail({"outcomes": {}, "corrections": [{"wrong": "claim-0001", "proposed": "claim-0009", "kind": "open question"}]})
    assert "1 correction(s) proposed for the owner" in tail and "claim-0001 -> claim-0009 (open question" in tail


def test_the_creative_intel_idea_with_nobody_left_to_adapt_it_for_says_so_and_each_idea_is_once():
    def rep(brand, rows):
        return {"brand": brand, "formulas": [{"formula": f, "winners": w, "items": 3, "name": "Question hook"} for f, w in rows]}
    cross = F.cross_brand([rep("a", [("ig:26", 1)]), rep("b", [("ig:26", 2)])], {})
    ideas = cross["ideas"]
    assert [i["formula"] for i in ideas] == ["ig:26"] and "nothing to adapt" in ideas[0]["adapt"] and ideas[0]["unused_in"] == []


def test_two_brands_cannot_name_the_same_spreadsheet(tmp_path):
    cfg = tmp_path / "sheets.yaml"
    cfg.write_text("sheets:\n  a: 'ID1'\n  b: 'https://docs.google.com/spreadsheets/d/ID1/edit'\n", encoding="utf-8")
    with pytest.raises(SH.SheetsError, match="same spreadsheet"):
        SH.load_sheet_config(cfg, {"a", "b"})


def test_the_ffmpeg_step_skips_an_install_when_it_is_already_there_and_never_waits_endlessly():
    from pathlib import Path
    text = Path(".github/workflows/collect.yml").read_text(encoding="utf-8")
    assert "command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null && break" in text and "timeout 300 sudo apt-get install" in text and "--no-install-recommends" in text


def test_the_pair_only_reclassify_prints_the_source_tally_and_names_the_pair_claims_it_did_not_re_check(tmp_path, capsys, monkeypatch):
    from test_verify_claims import cli_args, fake_cfg
    from contentintel import batch2_cli as B2
    from contentintel import cli
    from contentintel import skills as SK
    cfg, root = fake_cfg(tmp_path)
    monkeypatch.setattr(SK, "load_config", lambda p: cfg)
    monkeypatch.setattr(SK, "checkout_dir", lambda c, *a, **k: root)
    monkeypatch.setattr(SK, "verify", lambda *a, **k: {"ok": True, "problems": []})
    reg = seeded(tmp_path)
    anchor = next(iter(reg.state()["claims"]))
    reg.add_conflict("Swoveralls was founded in 1999.", "origin", "", "a note says otherwise", anchor, AT)
    paired = sorted(c["id"] for c in reg.state()["claims"].values() if c["status"] == "conflicted" and c.get("conflicts_with"))
    assert paired                                                                                       # the seed leaves pair conflicts with no public source link
    args = cli_args(tmp_path, "--action", "reclassify-conflicts")
    B2.run_canon(args, cli.Store(args.data_dir), AT, clients=lambda: (Corrector([]), lambda q: [], lambda u: None))
    out = capsys.readouterr().out
    assert "of 0 source-conflicted claim(s), 0 were re-checked this run and 0 were NOT re-checked" in out
    assert f"{len(paired)} pair-conflicted claim(s) were NOT re-checked" in out and paired[0] in out
