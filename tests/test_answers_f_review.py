"""Review of the Answers F update (24 Dec 2026): three behaviours the update's own tests did not pin.
Each was found by a deliberate break that only the sabotage anchor check noticed (the text moved), while no behavioural test failed:
  1. N10: only a REJECTED page tries the next stored session; an unconfirmed or blocked page (a bot check) never asks a second session.
  2. N17: only an undeclared route is recorded and saved; any other error in the health lookup still stops Collect.
  3. N12: the debug file is scrubbed when it is written (the workflow's scrub step is a second layer, not the only one)."""
import pytest

import test_answers_f as TF
from contentintel import session_live as SL
from conftest import ROOT


@pytest.fixture()
def settings(tmp_path):
    return TF.SV.load_settings(None, str(tmp_path / "data"))


@pytest.fixture()
def ledger(tmp_path):
    return SL.SessionLedger(tmp_path / "sessions_health.json")


def _proof_always(state, reason, seen, extra=""):
    def proof(platform, spec, session):
        seen.append(session.expires_on())
        return {"state": state, "reason": reason + extra, "evidence": {"route": SL.PROOF_ROUTE, "polls": 1, "landed": "https://www.instagram.com/", "look": {"title": "Instagram", "landed": "https://www.instagram.com/", "signs_found": {}, "picture": "x.png"}}}
    return proof


@pytest.mark.parametrize("state", [SL.UNCONFIRMED, SL.BLOCKED])
def test_n10_an_unconfirmed_or_blocked_page_never_asks_the_second_stored_session(state, settings, ledger, tmp_path, monkeypatch):
    seen = []
    row = TF._check(settings, ledger, TF._two_secrets(), _proof_always(state, "the page gave no answer", seen), tmp_path, monkeypatch)
    assert seen == ["2027-12-22"], "a bot check or a half-drawn page must not be asked again with another session"
    assert row["state"] != SL.ACCEPTED and "next stored secret" not in row["reason"]


def test_n12_the_debug_file_is_scrubbed_when_it_is_written(settings, ledger, tmp_path, monkeypatch):
    leak = "someone.private@example.com"
    seen = []
    TF._check(settings, ledger, TF._two_secrets(), _proof_always(SL.REJECTED, "the page showed the account ", seen, extra=leak), tmp_path, monkeypatch)
    text = (tmp_path / "debug" / "sessions-check" / "instagram.json").read_text(encoding="utf-8")
    assert leak not in text, "an e-mail address in a verdict reason must not reach the debug file (the file is public once uploaded)"


def test_n17_any_other_error_in_the_health_lookup_still_stops_collect(tmp_path, swov, monkeypatch):
    import test_apify_backend as TA
    import test_collectors as TC
    from contentintel import browser as B
    from contentintel import collectors as COLL
    from contentintel import health as H
    from contentintel import research as RES
    from contentintel.store import Store
    from dataclasses import replace
    from stage1_helpers import registry as shipped_registry
    monkeypatch.chdir(ROOT)
    cfg = B.load_browser_settings("browser.yaml")
    collector_settings = replace(COLL.load_collector_settings("does-not-exist.yaml"), benchmarks_enabled=False)
    store = Store(tmp_path / "data")
    reg = shipped_registry(tmp_path)
    led = H.HealthLedger({}, reg)

    def broken(*a, **k):
        raise RuntimeError("the health ledger itself broke")
    led.status = broken
    TA.write_research(tmp_path, swov, {"track_own_brand": False, **TA.ONE})
    reader = lambda url: "[A creative ad worth saving](https://www.facebook.com/ads/library/?id=99) [Another good one here](https://www.facebook.com/ads/library/?id=100)"  # noqa: E731
    with pytest.raises(RuntimeError, match="health ledger itself broke"):
        COLL.run_collect([swov], store, browser_factory=TC.world(cfg, meta={}), creds=TA.CREDS, settings=collector_settings, browser_cfg=cfg, ledger_cls=RES.Ledger, sources=["meta_ads"], now=TA.NOW,
                         run_id="run1", root=str(tmp_path / "brands"), apify=None, backend="browser", page_reader=reader, health=led, registry=reg)
