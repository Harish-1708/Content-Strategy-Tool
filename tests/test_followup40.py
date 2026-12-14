"""Follow-up 36 (Update 88 / v35): the truncated site phrase, the Sheets 429 line every run, judge throughput and second-provider lines every run, the Acceptance denominator and matrix recount,
and the per-brand Stage 6 lines. Behavioural: each runs the real code and asserts the printed numbers."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
from contentintel import acceptance as AC  # noqa: E402
from contentintel import learning as LN  # noqa: E402
from contentintel import matrix_count as MC  # noqa: E402
from contentintel import offers as OF  # noqa: E402
from contentintel.observatory import judge as JD  # noqa: E402


def test_a_site_phrase_with_an_abbreviation_is_kept_whole_and_an_ordinary_sentence_end_still_ends_it():
    assert OF.parse_offers("<p>Free shipping on all U.S. orders</p>") == ["Free shipping on all U.S. orders"]
    assert OF.parse_offers("<p>Free shipping on orders over $50 in the U.S.A today</p>") == ["Free shipping on orders over $50 in the U.S.A today"]
    assert OF.parse_offers("<div>30% off sitewide. Ends Sunday</div>") == ["30% off sitewide"]                    # a normal full stop still ends the phrase
    assert OF.parse_offers("<p>Free shipping. Easy returns</p>") == ["Free shipping"]
    assert OF.parse_offers("<p>Buy 2, get 1 free. Today only</p>") == ["Buy 2, get 1 free"]


def test_the_decisions_read_says_cache_used_no_on_a_live_read_and_yes_on_a_fallback(tmp_path, monkeypatch, capsys):
    from contentintel import sheets as S
    store = SimpleNamespace(data_dir=tmp_path)
    brand = SimpleNamespace(slug="b")
    monkeypatch.setattr(S, "resolve_spreadsheet", lambda *a, **k: SimpleNamespace(worksheet=lambda name: object()))
    monkeypatch.setattr(S, "_call", lambda fn, *a, **k: fn(*a, **k))
    state = {"fail": False}

    def fake_read(ws, call=None):
        if state["fail"]:
            raise S.SheetsError("Quota exceeded for Read requests")
        return {"IB-0003": {"decision": "maybe", "notes": "n"}, "IB-0004": {"decision": "use", "notes": ""}}
    monkeypatch.setattr(S.ib, "read_decisions", fake_read)
    kw = dict(key_json="{}", share_emails=[], config={}, connect_fn=lambda k: (object(), "bot@x"))
    S.fetch_decisions(brand, store, **kw)
    live = capsys.readouterr().out
    assert "read live (2 decision(s)); cache used: no" in live
    state["fail"] = True
    S.fetch_decisions(brand, store, **kw)
    assert "cache used: YES" in capsys.readouterr().out


class _Router:
    def run(self, *a, **k):
        return {"status": "failed", "reason": "nobody answered"}


def test_the_judge_says_its_throughput_and_second_provider_counts_on_every_run_including_zero():
    verdicts, notes = JD.judge_candidates(_Router(), SimpleNamespace(domain="b.example", name="B"), [], {}, "2026-12-14T00:00:00Z")
    assert verdicts == {} and any(n.startswith("judge throughput: n/a (0 candidates were asked") for n in notes)
    assert any(n.startswith("judge second provider: 0 second answer(s) asked, 0 agreed") for n in notes)
    cand = {"key": "c1", "name": "Cozy", "domain": "cozy.example"}
    verdicts, notes = JD.judge_candidates(_Router(), SimpleNamespace(domain="b.example", name="B"), [cand], {}, "2026-12-14T00:00:00Z")
    assert any(n.startswith("judge throughput: 0 verdict(s) from 1 candidate(s)") for n in notes) and any("no AI verdict for 1 candidate(s)" in n for n in notes)


def test_the_acceptance_denominator_is_named_check_by_check_and_a_skip_is_not_a_pass():
    results = [{"source": "facebook", "route": "stored_session", "action": "read", "status": "passed", "items": 3, "elapsed_ms": 10, "code": "", "detail": ""},
               {"source": "x", "route": "apify", "action": "read", "status": "failed", "items": 0, "elapsed_ms": 5, "code": "HTTP 403", "detail": "blocked"},
               {"source": "pinterest", "route": "api", "action": "read", "status": "skipped", "items": 0, "elapsed_ms": 0, "code": "", "detail": "no credits left"}]
    text = AC.format_results(results, {})
    assert "denominator: 3 route check(s) were listed in this run:" in text
    assert "passed (1): facebook/stored_session" in text and "failed (1): x/apify" in text and "skipped (1): pinterest/api" in text and "a skipped route is NOT a pass" in text
    assert "matrix recount" in text
    assert "failed (0)" in AC.format_results(results[:1], {}) and "failed (0): none (explicit zero)" in AC.format_results(results[:1], {})


def test_the_matrix_is_counted_from_the_file_and_a_missing_file_is_named(tmp_path):
    (tmp_path / "docs" / "platform").mkdir(parents=True)
    (tmp_path / "contentintel").mkdir()
    (tmp_path / "contentintel" / "real.py").write_text("x = 1\n")
    (tmp_path / "docs" / "platform" / "integration-matrix.md").write_text(
        "| Area | Service | Status | Connected in | Automated tests | Live | Reason |\n|---|---|---|---|---|---|---|\n"
        "| A | S1 | Connected | contentintel/real.py::f | contentintel/real.py::t | | |\n"
        "| B | S2 | Connected | contentintel/ghost.py::f | contentintel/real.py::t | | |\n"
        "| C | S3 | Not applicable | | | | no use |\n| D | S4 | Not connected | | | | later |\n")
    c = MC.count(tmp_path)
    assert (c["rows"], c["Connected"], c["Not applicable"], c["Not connected"]) == (4, 2, 1, 1) and c["missing_code"] == ["contentintel/ghost.py"]
    line = MC.line(tmp_path)
    assert "4 rows: 2 Connected, 1 Not applicable, 1 Not connected" in line and "1 named file(s) do not exist: contentintel/ghost.py" in line
    real = MC.count(Path(__file__).parent.parent)
    assert real["rows"] == real["Connected"] + real["Not applicable"] + real["Not connected"] and not real["missing_code"] and not real["missing_tests"]


def test_the_stage6_lines_say_coverage_before_and_after_how_matched_and_whether_learning_changed():
    before = {"ads": 100, "matched": 2, "at": "2026-12-13T11:31:00Z"}
    cov = {"ads": 110, "matched": 5}
    lines = LN.stage6_lines("duderobe", before, cov, [{"basis": "link"}, {"basis": "text"}, {"basis": "text"}], [{"source": "facebook"}, {"source": "facebook"}, {"source": "tiktok"}],
                            [{"own": True, "page": "p"}, {"page": "q"}], ["a"], ["b"])
    assert "coverage before: 2 of 100 ads matched at 2026-12-13; after: 5 of 110 ads matched (+3); matched by link 1, text 2" in lines[0]
    assert "3 public post(s) to match against (facebook 2, tiktok 1); 2 Page(s) compared, own Page found: yes" in lines[1]
    assert "the lesson changed (1 line(s) before, 1 now)" in lines[2]
    zero = LN.stage6_lines("defi", {}, {"ads": 0, "matched": 0}, [], [], [], [], [])
    assert "no earlier engagement run saved" in zero[0] and "after: 0 of 0 ads matched" in zero[0] and "no basis (0 matched)" in zero[0]
    assert "none: 0 from facebook, instagram, tiktok" in zero[1] and "own Page found: no" in zero[1] and "no lesson lines before or after (explicit zero)" in zero[2]
    assert "the lesson lines are the same as the last run" in LN.stage6_lines("d", {}, {"ads": 1, "matched": 0}, [], [], [], ["x"], ["x"])[2]


def test_the_collect_engagement_run_prints_the_stage6_lines_before_saving_the_lesson():
    src = (Path(__file__).parent.parent / "contentintel" / "learning.py").read_text()
    a = src.index("for line in stage6_lines(args.brand")
    assert a < src.index('store.write_extra(args.brand, "learning_public", dict(pub, at=now))', a) and "before_eng = store.read_extra" in src
