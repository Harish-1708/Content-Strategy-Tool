"""ANSWERS M REVIEW (2 Jan 2027): the developer's review of Answers M. All names, words and dates are made up.

R1: M11 makes the reviewer's own word swaps and passes the brief when no other problem is left. The exact checks (banned phrases, banned characters, claims) had run on the text BEFORE the swaps, so a word the
reviewer asked for that breaks a rule of the brief (for example a banned word in a hook) was never checked and the brief was passed. The same exact checks now run again on the swapped text."""
import copy

import pytest

from conftest import BRIEFS_DIR
from contentintel import brief as BR
from contentintel import ideabank as IB
from contentintel import rules as RU
from contentintel.store import Store
from test_brief import claude_with, concept, good_brief, make
from test_sheets import baselined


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


def _swap_problem(where, word, say):
    return {"verdict": "revise", "problems": [{"where": where, "issue": f"'{word}' reads as AI-written (verbs); say '{say}'"}], "checklist": {}}


def _no_revisions():
    return IB.IdeaBankSettings(brief_auto_revisions=0)


def test_r1_a_harmless_swap_is_made_and_the_brief_passes(store, swov, ruleset, usable):
    brief = good_brief(concepts=[concept(name="Comfort showcase"), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _swap_problem("Concept 1 name", "showcase", "show"))
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_no_revisions())
    assert record["content"]["concepts"][0]["name"] == "Comfort show"
    assert record["review"]["verdict"] == "pass" and record["review"]["problems"] == []


def test_r1_a_swap_that_puts_a_banned_word_in_a_hook_is_not_passed(store, swov, ruleset, usable):
    brief = good_brief(concepts=[concept(hook="Sweatpants that showcase a full outfit"), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _swap_problem("Concept 1 hook", "showcase", "overalls"))
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_no_revisions())
    assert "overalls" in record["content"]["concepts"][0]["hook"], "the swap itself is still made as the reviewer asked"
    assert any(v.get("rule") == "banned_phrase" and "concept 1" in str(v.get("where")) for v in record["violations"]), record["violations"]
    assert record["status"] != "ready"
    assert any("a reviewer word swap broke 1 rule(s) of the brief" in n for n in record["notes"])


def test_r1_a_swap_that_adds_a_banned_character_is_not_passed(store, swov, ruleset, usable):
    brief = good_brief(concepts=[concept(name="Comfort showcase"), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _swap_problem("Concept 1 name", "showcase", "show!"))
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_no_revisions())
    assert any(v.get("rule") == "banned_char" for v in record["violations"]) and record["status"] != "ready"


def test_r1_findings_added_by_swap_returns_only_what_is_new(ruleset):
    brief = good_brief()
    before = BR.check_brief(brief, ruleset, {}, ())
    after = copy.deepcopy(brief)
    after["concepts"][0]["hook"] = "Say overalls out loud"
    added = BR.findings_added_by_swap(before, after, ruleset, {}, ())
    assert [(v["rule"], v["where"].split(" (")[0]) for v in added] == [("banned_phrase", "concept 1")]
    assert BR.findings_added_by_swap(BR.check_brief(after, ruleset, {}, ()), after, ruleset, {}, ()) == []


def test_r1_when_the_exact_checks_cannot_be_taken_before_the_swaps_no_swap_is_made(store, swov, ruleset, usable, monkeypatch):
    brief = good_brief(concepts=[concept(name="Comfort showcase"), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _swap_problem("Concept 1 name", "showcase", "show"))
    real = BR.check_brief

    def check_after_the_reviewer_answered(*args, **kwargs):
        if len(claude.json_calls) >= 2:                      # the writer's call, then the reviewer's: the "before the swaps" check comes after both
            raise RuntimeError("the exact checks could not run")
        return real(*args, **kwargs)

    monkeypatch.setattr(BR, "check_brief", check_after_the_reviewer_answered)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_no_revisions())
    assert record["content"]["concepts"][0]["name"] == "Comfort showcase", "no swap is made without the checks before it"
    assert record["review"]["verdict"] == "revise" and len(record["review"]["problems"]) == 1
