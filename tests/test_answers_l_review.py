"""ANSWERS L REVIEW (1 Jan 2027): the developer's review of Answers L. All names and dates are made up.

R1: a REJECTED Instagram session keeps its last proof date for the record (owner requirement 5), and that date must never be used as live proof. The first build switched the kept date back on as soon as a later check
said CANNOT CHECK, UNCONFIRMED or BLOCKED (states that learn nothing), so the browser worker could read with a session the site had just refused."""
import pytest

from contentintel import session_live as SL

T_ACCEPTED, T_REJECTED, T_LATER = "2027-01-01T03:36:00Z", "2027-01-01T04:10:00Z", "2027-01-01T09:00:00Z"


def _rejected_ledger(tmp_path):
    led = SL.SessionLedger(tmp_path / "sessions_health.json")
    led.record("instagram", SL.ACCEPTED, "logged in", T_ACCEPTED, via="browser", secret="INSTAGRAM_LOGIN_SESSION")
    assert led.proved("instagram", T_REJECTED)
    led.record("instagram", SL.REJECTED, "login page", T_REJECTED, route_note="address hash 0123456789, chrome")
    return led


@pytest.mark.parametrize("state", [SL.REJECTED, SL.CANNOT_CHECK, SL.UNCONFIRMED, SL.BLOCKED])
def test_r1_the_kept_proof_is_never_live_proof_in_any_later_state(tmp_path, state):
    led = _rejected_ledger(tmp_path)
    assert led.proved_on("instagram") == T_ACCEPTED and not led.proved("instagram", T_REJECTED)
    led.record("instagram", state, "later check", T_LATER)
    assert led.proved_on("instagram") == T_ACCEPTED, "the date is still kept for the record"
    assert not led.proved("instagram", T_LATER), f"a kept proof after a rejection was used as live proof once the state was {state}"


def test_r1_a_new_accepted_check_makes_it_live_proof_again(tmp_path):
    led = _rejected_ledger(tmp_path)
    led.record("instagram", SL.CANNOT_CHECK, "later check", T_LATER)
    led.record("instagram", SL.ACCEPTED, "logged in", "2027-01-01T10:00:00Z", via="browser", secret="INSTAGRAM_LOGIN_SESSION")
    assert led.proved("instagram", "2027-01-01T10:05:00Z")
    assert "proof_kept_after_rejection" not in led.data["instagram"]


def test_r1_the_saved_file_keeps_the_mark_so_the_next_run_does_not_use_it(tmp_path):
    led = _rejected_ledger(tmp_path)
    led.record("instagram", SL.UNCONFIRMED, "later check", T_LATER)
    led.save()
    again = SL.SessionLedger(tmp_path / "sessions_health.json")
    assert not again.proved("instagram", T_LATER) and again.proved_on("instagram") == T_ACCEPTED


def test_r1_other_platforms_are_unchanged_a_doubtful_check_keeps_their_proof(tmp_path):
    led = SL.SessionLedger(tmp_path / "sessions_health.json")
    led.record("tiktok", SL.ACCEPTED, "logged in", T_ACCEPTED, via="browser", secret="TIKTOK_SESSION_B64")
    led.record("tiktok", SL.CANNOT_CHECK, "later check", T_LATER)
    assert led.proved("tiktok", T_LATER)
