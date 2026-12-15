"""Follow-up 35 (Update 87 / v34): the Observatory judge lane is measured like every other job, the review pile is counted and older duplicates set aside, and hooks that match no formula are repaired.
Behavioural tests: each runs the real code on small inputs and asserts the numbers, so a broken rule fails here."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pytest  # noqa: E402

from contentintel import brief as BR  # noqa: E402
from contentintel import formulas as FORMULAS  # noqa: E402
from contentintel.ai import ranking as RK  # noqa: E402
from contentintel.ai import review as RV  # noqa: E402

NOW = "2026-12-14T00:00:00Z"
BRIEFS_DIR = Path(__file__).parent.parent / "briefs"


@pytest.fixture
def ruleset():
    from contentintel import rules as RU
    return RU.load_ruleset(BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")


def _queue(tmp_path, items):
    path = tmp_path / "ai_review.json"
    q = RV.ReviewQueue(path)
    for i, (lane, ids, created, decision, by) in enumerate(items):
        q.data["items"][f"r{i}"] = {"id": f"r{i}", "lane": lane, "item_ids": ids, "created": created, "decision": decision, "decided_by": by}
    return q


def test_the_judge_lane_is_measured_and_a_right_answer_beats_a_wrong_one():
    assert "competitor_intelligence" in RK.JOBS
    system, user, score = RK.probes()["competitor_intelligence"][0]
    right = {"competitors": [{"key": "c1", "relevant": True, "confidence": 0.9, "suitability": "direct"}, {"key": "c2", "relevant": True, "confidence": 0.5, "suitability": "adjacent"},
                             {"key": "c3", "relevant": False, "confidence": 0.9, "suitability": "not_competitor"}]}
    wrong = {"competitors": [{"key": "c1", "relevant": False, "confidence": 0.9}, {"key": "c2", "relevant": True, "confidence": 0.5}, {"key": "c3", "relevant": True, "confidence": 0.9}]}
    invented = {"competitors": [{"key": "zz", "relevant": True, "confidence": 0.9}]}
    assert score(right) == 1.0 and score(wrong) < RK.PASS_AT and score(invented) == 0.0 and score({}) == 0.0 and score(None) == 0.0
    assert "c1" in user and "c3" in user


def test_older_undecided_items_for_one_company_are_set_aside_and_nothing_is_deleted_or_decided(tmp_path):
    q = _queue(tmp_path, [("competitor_intelligence", ["shein"], "2026-11-01", None, ""), ("competitor_intelligence", ["shein"], "2026-12-01", None, ""),
                          ("competitor_intelligence", ["shein"], "2026-12-10", None, ""), ("competitor_intelligence", ["other"], "2026-12-02", None, ""),
                          ("competitor_intelligence", ["shein"], "2026-11-05", "approved", "person")])
    assert len(q.pending()) == 4
    assert RV.supersede_older(q, NOW) == 2
    ids = sorted(i["id"] for i in q.pending())
    assert ids == ["r2", "r3"] and len(q.data["items"]) == 5                                  # the newest per company stays; nothing deleted
    assert q.data["items"]["r0"]["superseded_by"] == "r2" and q.data["items"]["r1"]["superseded_by"] == "r2" and not q.data["items"]["r0"]["decision"]
    assert "superseded_by" not in q.data["items"]["r4"]                                        # a decided item is never touched
    assert RV.supersede_older(q, NOW) == 0                                                     # running again changes nothing


def test_a_set_aside_item_can_still_be_decided_by_a_person(tmp_path):
    q = _queue(tmp_path, [("competitor_intelligence", ["a"], "2026-11-01", None, ""), ("competitor_intelligence", ["a"], "2026-12-01", None, "")])
    RV.supersede_older(q, NOW)
    q.data["items"]["r0"]["decision"] = "approved"
    assert [i["id"] for i in q.pending()] == ["r1"] and q.data["items"]["r0"]["decision"] == "approved"


def test_the_pile_line_counts_each_group_exactly(tmp_path):
    q = _queue(tmp_path, [("competitor_intelligence", ["a"], "2026-11-01", None, ""), ("competitor_intelligence", ["a"], "2026-12-01", None, ""), ("competitor_intelligence", ["b"], "2026-12-03", None, ""),
                          ("competitor_intelligence", ["c"], "2026-12-04", "approved", RV.AUTO_PREFIX + " two providers"), ("competitor_intelligence", ["d"], "2026-12-05", "rejected", "person")])
    RV.supersede_older(q, NOW)
    line = RV.pile_lines(q)[0]
    assert "5 item(s)" in line and "2 awaiting a person (2 distinct subject(s))" in line and "1 older duplicate(s) set aside" in line and "1 decided by two agreeing providers" in line and "1 decided by a person" in line
    assert "oldest awaiting item 2026-12-01" in line


def test_the_observatory_run_prints_the_pile_policy_and_pile_lines():
    src = (Path(__file__).parent.parent / "contentintel" / "observatory" / "commands.py").read_text()
    assert "supersede_older(_q, now)" in src and "judge pile policy:" in src and "pile_lines(_q)" in src


def _lib():
    return FORMULAS.load_library(None)


class _Claude:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0


def test_hooks_matching_no_formula_are_rewritten_only_when_the_rewrite_is_a_formula_and_adds_no_number(monkeypatch, ruleset):
    lib = _lib()
    example = next(ex for p, _f, _n, ex in lib.examples() if p == "instagram" and lib.classify(ex, "instagram") and not any(ch.isdigit() for ch in ex) and len(ex.split()) <= 14)
    plain = "Soft overalls for soft days"
    assert lib.classify(plain, "instagram") is None
    brief = {"kind": "reel", "concepts": [{"name": "a", "hook": plain, "script": "s"}, {"name": "b", "hook": plain, "script": "s"}, {"name": "c", "hook": example, "script": "s"}]}
    bad_number = example + " 99"
    seen, users = {}, []

    def fake_counted(claude, budget, system, user, max_tokens):
        seen["system"], seen["user"] = system, user
        users.append(user)
        return {"hooks": [{"id": "c1.hook", "hook": example}, {"id": "c2.hook", "hook": bad_number}]}
    monkeypatch.setattr(BR, "counted_json", fake_counted)
    notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
    assert changed == 1 and brief["concepts"][0]["hook"] == example and brief["concepts"][1]["hook"] == plain and brief["concepts"][2]["hook"] == example
    assert "c1.hook" in users[0] and "c2.hook" in users[0] and "c3.hook" not in users[0]
    assert "c1.hook" not in users[1] and "last time: the rewrite added a number" in users[1] and len(users) == 3                  # round 2 asks only for the one still open and says why; round 3 asks it alone
    assert "2 hook(s) matched no known formula; 1 rewritten in 3 call(s)" in notes[0] and "c2.hook: the rewrite added a number" in notes[0]


def test_hook_repair_is_a_no_call_when_every_hook_matches_and_headlines_are_left_alone(monkeypatch, ruleset):
    lib = _lib()
    example = next(ex for p, _f, _n, ex in lib.examples() if p == "instagram" and lib.classify(ex, "instagram") and not any(ch.isdigit() for ch in ex) and len(ex.split()) <= 14)
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: pytest.fail("no call expected"))
    notes, changed = BR.repair_hooks({"kind": "reel", "concepts": [{"hook": example}]}, lib, ruleset, object(), object())
    assert changed == 0 and "0 needed repair" in notes[0]
    assert BR.repair_hooks({"kind": "static", "concepts": [{"hook": "Soft overalls for soft days"}]}, lib, ruleset, object(), object())[1] == 0


def test_a_failed_hook_repair_call_leaves_the_hooks_as_written(monkeypatch, ruleset):
    lib = _lib()
    brief = {"kind": "reel", "concepts": [{"hook": "Soft overalls for soft days", "script": "s"}]}

    def boom(*a, **k):
        raise RuntimeError("nobody answered")
    monkeypatch.setattr(BR, "counted_json", boom)
    notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
    assert changed == 0 and brief["concepts"][0]["hook"] == "Soft overalls for soft days" and "kept as written: c1.hook: the rewrite could not be asked (RuntimeError: nobody answered)" in notes[0] and "in 1 call(s)" in notes[0]


def test_the_ai_review_admin_workflow_and_cli_expose_the_pile_flag():
    root = Path(__file__).parent.parent
    assert "--pile" in (root / "contentintel" / "cli.py").read_text() and 'getattr(args, "pile"' in (root / "contentintel" / "ai" / "commands.py").read_text()
    flow = (root / ".github" / "workflows" / "ai-review-admin.yml").read_text()
    assert "python -m contentintel ai review --pile" in flow and "git commit" in flow and "catalogue-data" in flow


def test_a_rewrite_that_matches_no_formula_or_runs_long_is_not_kept(monkeypatch, ruleset):
    lib = _lib()
    example = next(ex for p, _f, _n, ex in lib.examples() if p == "instagram" and lib.classify(ex, "instagram") and not any(ch.isdigit() for ch in ex) and len(ex.split()) <= 14)
    long_but_formula = example + " " + " ".join(["really"] * 12)
    assert lib.classify(long_but_formula, "instagram") and len(long_but_formula.split()) > 14
    plain = "Soft overalls for soft days"
    brief = {"kind": "reel", "concepts": [{"hook": plain, "script": "s"}, {"hook": plain, "script": "s"}]}
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: {"hooks": [{"id": "c1.hook", "hook": "Swoveralls fit well every day"}, {"id": "c2.hook", "hook": long_but_formula}]})
    notes, changed = BR.repair_hooks(brief, lib, ruleset, object(), object())
    assert changed == 0 and brief["concepts"][0]["hook"] == plain and brief["concepts"][1]["hook"] == plain
    assert "c1.hook: the rewrite still matches no formula" in notes[0] and "c2.hook: the rewrite was" in notes[0] and "words" in notes[0]


def test_every_brief_assessment_runs_the_hook_repair_before_the_validator_bank():
    src = (Path(__file__).parent.parent / "contentintel" / "brief.py").read_text()
    a = src.index("_hn, _hc = repair_hooks(")
    b = src.index("bank = VALIDATORS.brief_bank(brief_obj, library)")
    assert a < b and "notes.extend(_hn)" in src[a:b]
