"""ANSWERS M CHECK (2 Jan 2027): the check of the developer's review of Answers M. All names, words and dates are made up.

The developer's R1 runs the exact checks again after the reviewer's word swaps (M11). Three routes still let swapped-in words pass unchecked:
1. when the brief rules could not be repeated, the brief was saved as ready although nobody had checked the new words;
2. when the claims gate failed after the brief rules had found a broken rule, that finding was thrown away and the brief was ready;
3. the validator bank (hook length, missing fields, invisible characters) had run before the swaps and was not run again.
Each check is now tried on its own, the bank runs again, and words that could not be checked keep the brief from being ready."""
import types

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


def _review(where, word, say):
    return {"verdict": "revise", "problems": [{"where": where, "issue": f"'{word}' reads as AI-written (verbs); say '{say}'"}], "checklist": {}}


def _banned_swap_brief():
    return good_brief(concepts=[concept(hook="Sweatpants that showcase a full outfit"), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])


def _settings():
    return IB.IdeaBankSettings(brief_auto_revisions=0)


def test_words_that_could_not_be_checked_again_never_make_the_brief_ready(store, swov, ruleset, usable, monkeypatch):
    claude = claude_with(_banned_swap_brief(), _review("Concept 1 hook", "showcase", "overalls"))

    def broken(*args, **kwargs):
        raise RuntimeError("the checks are down")

    monkeypatch.setattr(BR, "findings_added_by_swap", broken)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_settings())
    assert "overalls" in record["content"]["concepts"][0]["hook"]
    assert record["status"] != "ready", "a brief whose swapped-in words nobody checked was saved as ready"
    assert any(v.get("rule") == "swap_not_rechecked" and v.get("severity") == "error" for v in record["violations"]), record["violations"]
    assert any("could not be repeated after the reviewer's word swaps (the brief rules (RuntimeError)): the swaps stand and the brief is not passed" in n for n in record["notes"])


def test_a_failed_claims_gate_never_drops_what_the_brief_rules_found(store, swov, ruleset, usable, monkeypatch):
    claude = claude_with(_banned_swap_brief(), _review("Concept 1 hook", "showcase", "overalls"))
    registry = types.SimpleNamespace(canon_version=lambda: {"version": 1, "digest": "made-up", "approved": 0, "waiting": 0})
    monkeypatch.setattr(BR, "canon_layer", lambda store, slug: (registry, "", []))
    monkeypatch.setattr(BR, "hold_unverified_claims", lambda *args, **kwargs: [])

    def gate(brief, reg):
        if "overalls" in str(brief["concepts"][0].get("hook")):
            raise RuntimeError("the gate is down")
        return []

    monkeypatch.setattr(BR, "gate_violations", gate)
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_settings())
    rules = [v.get("rule") for v in record["violations"]]
    assert "banned_phrase" in rules, rules
    assert "swap_not_rechecked" in rules and record["status"] != "ready"
    assert any("(the claims gate (RuntimeError))" in n for n in record["notes"])


def test_the_validator_bank_runs_again_on_the_swapped_words(store, swov, ruleset, usable):
    hook = "Sweatpants that showcase " + " ".join(["comfy"] * 40) + " today"
    brief = good_brief(concepts=[concept(hook=hook), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _review("Concept 1 hook", "showcase", "show off all of it"))
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_settings())
    assert "show off all of it" in record["content"]["concepts"][0]["hook"]
    assert record["status"] != "ready", "a swap that made the hook a paragraph was passed"
    assert any("a reviewer word swap broke" in n and "hook_too_long" in n for n in record["notes"]), record["notes"]
    assert not any(v.get("rule") == "hook_too_long" for v in record["violations"]), "a bank finding is counted once, with the bank, never doubled into the rule findings"


def test_a_harmless_swap_on_a_long_hook_still_passes(store, swov, ruleset, usable):
    hook = "Sweatpants that showcase " + " ".join(["comfy"] * 30) + " today"
    brief = good_brief(concepts=[concept(hook=hook), concept(name="Dad reacts", hook="Dad opens his sweatpants", references=["IB-0002"])])
    claude = claude_with(brief, _review("Concept 1 hook", "showcase", "show"))
    record = make(store, swov, ruleset, {"claude-sonnet-5-5": claude}, settings=_settings())
    assert record["review"]["verdict"] == "pass"
    assert not any(v.get("rule") == "swap_not_rechecked" for v in record["violations"])
    assert not any("a reviewer word swap broke" in n for n in record["notes"])
