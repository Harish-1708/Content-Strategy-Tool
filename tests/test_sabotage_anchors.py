"""F19 M9: a deliberate-bug check whose target text no longer exists exactly once puts no bug in, so it protects nothing and the full sabotage run reports it as an ERROR hours later (Tests #1370: 32 of them).
This test runs every check's target against the tree on every push, so the ordinary test run says so first. It reads the same lists the two sabotage scripts run, with their retargets applied."""
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "sabotage"))


def _problems(mutations):
    bad = []
    for m in mutations:
        mid, path, old = m[0], m[1], m[2]
        file = ROOT / path
        if not file.is_file():
            bad.append(f"{mid}: {path} does not exist")
            continue
        text = file.read_text(encoding="utf-8")
        count = text.count(old)
        if count != 1:
            bad.append(f"{mid}: the text to break is found {count} time(s) in {path} (it must be exactly once)")
        elif m[3] == old:
            bad.append(f"{mid}: the broken text is the same as the real text")
    return bad


def test_every_check_of_the_first_script_targets_text_that_exists_exactly_once():
    import run_sabotage as RS
    from retargets69 import apply as apply69
    from retargets74 import apply as apply74
    from retargets106 import apply as apply106
    mutations, _parked = apply69(list(RS.MUTATIONS))
    mutations = apply106(apply74(mutations))
    assert len(mutations) > 1800
    assert _problems(mutations) == []


def test_every_check_of_the_observatory_script_targets_text_that_exists_exactly_once():
    import run_observatory_sabotage as RO
    assert len(RO.MUTATIONS) > 1000
    assert _problems(RO.MUTATIONS) == []


def test_the_problem_finder_itself_sees_a_target_that_moved(tmp_path):
    """The finder is not allowed to pass everything: a made-up target must be reported (the check of the check)."""
    bad = _problems([("x-moved", "bakeoff.yaml", "this text is not in the file at all", "y"), ("x-same", "bakeoff.yaml", "urls", "urls")])
    assert any("found 0 time(s)" in b for b in bad)
    assert _problems([("x-missing", "no/such/file.py", "a", "b")]) == ["x-missing: no/such/file.py does not exist"]


def test_the_retargets_of_update_74_each_carry_a_description_or_keep_the_old_one():
    from retargets74 import RETARGET, RETIRED
    assert len(RETARGET) == 33 and set(RETARGET).isdisjoint(RETIRED) and all(len(v) == 4 for v in RETARGET.values())
