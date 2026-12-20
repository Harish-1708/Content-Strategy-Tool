"""FOLLOW-UP 70: tests of the fixes, on synthetic data only (no real account page, no network)."""
import io
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"


def _png(shade, size=64):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (size, size), (shade, shade, shade))
    d = ImageDraw.Draw(img)
    d.rectangle([8, 8, 40, 30], fill=(255 - shade, 40, 40))
    d.ellipse([20, 30, 56, 60], fill=(10, 200, 90))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---- item 6: a raw single-key read walks the ladder; the breaker is scoped by site and session ----

def test_a_raw_single_key_read_is_refused_without_a_declared_reason(monkeypatch):
    from contentintel import apify as AP, route_ladder as RL
    monkeypatch.setenv("CONTENTINTEL_ROUTE_REASON", "on")
    RL.reset_run()
    RL.require_trigger(True)
    seen = []
    client = AP.Apify.__new__(AP.Apify)
    client.items_read = 0
    monkeypatch.setattr(AP.Apify, "_run", lambda self, actor, payload, **k: seen.append(actor) or [{"a": 1}])
    with pytest.raises(Exception, match="declared no reason"):
        client.run("clockworks/tiktok-scraper", {"q": "x"}, max_items=3, max_cost_usd=1)
    assert seen == []                                                                     # nothing was read: the bypass is closed
    RL.set_trigger("CHALLENGE")
    assert client.run("clockworks/tiktok-scraper", {"q": "x"}, max_items=3, max_cost_usd=1) == [{"a": 1}]
    assert seen == ["clockworks/tiktok-scraper"] and RL.CALLS[-1]["trigger"] == "CHALLENGE"


def test_the_breaker_is_scoped_by_site_not_by_actor_name():
    from contentintel import route_ladder as RL
    assert RL.site_of("clockworks/tiktok-scraper") == RL.site_of("other/tiktok-profile") == "tiktok"
    assert RL.site_of("apify/instagram-scraper") == "instagram"
    RL.reset_run()
    RL.BREAKER.record("tiktok", RL.session_of(), "CHALLENGE")
    RL.BREAKER.record("tiktok", RL.session_of(), "CHALLENGE")
    assert not RL.gate("another/tiktok-actor")[0] and RL.gate("apify/instagram-scraper")[0]


# ---- item 7: the picture hash has a live producer, and an ambiguous twin goes to the judge ----

def _bank(*pairs):
    base = {"state": "kept", "assets": [], "platform": "meta_ads", "handle": "", "title": "", "text": ""}
    return {"items": {i: {**base, **extra} for i, extra in pairs}}


def test_save_assets_hashes_pictures_and_sends_a_twin_to_the_judge(monkeypatch):
    from contentintel import ideabank as IB, dupgate as DG
    a, b = _png(30), _png(30)
    h = DG.phash_bytes(a)
    assert len(h) == 16 and h == DG.phash_bytes(b)
    bank = _bank(("one", {"phash": h}), ("two", {}))
    asked = []
    lines, stats = [], {"hashed": 0, "twins": 0, "judged": 0, "removed": 0, "waiting": 0}

    class Check:
        kind = "image"

    gone = []
    monkeypatch.setattr(IB, "_remove", lambda item, why, other: gone.append((why, other)) or True)
    out = IB._picture_twin(bank, "two", bank["items"]["two"], a, Check, lambda i, o: asked.append(1) or True, None, lines, stats)
    assert out is True and asked == [1] and gone and "duplicate judge agreed" in gone[0][0]
    assert bank["items"]["two"]["phash"] == h and stats == {"hashed": 1, "twins": 1, "judged": 1, "removed": 1, "waiting": 0}
    # a judge that says "different execution" keeps the item and labels it
    bank = _bank(("one", {"phash": h}), ("two", {}))
    stats = {"hashed": 0, "twins": 0, "judged": 0, "removed": 0, "waiting": 0}
    assert IB._picture_twin(bank, "two", bank["items"]["two"], a, Check, lambda i, o: False, None, [], stats) is False
    assert stats["waiting"] == 1 and "did not call it the same creative" in bank["items"]["two"]["asset_note"]
    # a different picture is no twin
    bank = _bank(("one", {"phash": DG.phash_bytes(_png(200, 96))}), ("two", {}))
    other = _png(30)
    bank["items"]["one"]["phash"] = "ffffffffffffffff"
    stats = {"hashed": 0, "twins": 0, "judged": 0, "removed": 0, "waiting": 0}
    assert IB._picture_twin(bank, "two", bank["items"]["two"], other, Check, None, None, [], stats) is False and stats["twins"] == 0


def test_a_picture_twin_never_removes_without_the_judge(monkeypatch):
    from contentintel import ideabank as IB, dupgate as DG
    data = _png(60)
    bank = _bank(("one", {"phash": DG.phash_bytes(data)}), ("two", {}))
    stats = {"hashed": 0, "twins": 0, "judged": 0, "removed": 0, "waiting": 0}

    class Check:
        kind = "image"
    assert IB._picture_twin(bank, "two", bank["items"]["two"], data, Check, None, None, [], stats) is False
    assert stats["waiting"] == 1 and "for a person" in bank["items"]["two"]["asset_note"]


# ---- item 8: the gap matrix reads the bank where the tool keeps it ----

def test_the_gap_matrix_reads_the_real_bank_path(tmp_path):
    from contentintel import gap_matrix as GM
    d = tmp_path / "brand-a" / "ideabank"
    d.mkdir(parents=True)
    (d / "items.json").write_text(json.dumps({"items": {"1": {"state": "kept", "title": "t"}, "2": {"state": "removed"}}}))
    old = tmp_path / "brand-b"
    old.mkdir()
    (old / "ideabank.json").write_text(json.dumps({"items": {"1": {"state": "kept"}}}))
    got = GM.load_banks(str(tmp_path))
    assert list(got) == ["brand-a", "brand-b"] and len(got["brand-a"]) == 1


def test_the_dead_yield_rank_is_gone():
    from contentintel import yield_ledger as YL
    assert not hasattr(YL, "rank")


# ---- item 9: every fallback number is labelled ----

def test_the_fallback_label_line_says_live_or_fallback():
    from contentintel import apify_gateway as GW, apify_budget as AB
    cfg = GW.load_config()
    saved = dict(AB._LIVE_POOL)
    try:
        AB._LIVE_POOL.update({"keys": None, "usd": None})
        line = GW.fallback_label_line(cfg, None)
        assert "FALLBACK in use" in line and "5 keys x $5" in line and "counts as PARTLY and never as Passed" in line and "700" in line and "145" in line and "3625" in line
        AB._LIVE_POOL.update({"keys": 5, "usd": 25.0})
        line = GW.fallback_label_line(cfg, 4000)
        assert "replaced by the LIVE cap" in line and "5 key(s) / $25.00: LIVE" in line and "scaled to 875" in line and "PARTLY" not in line
    finally:
        AB._LIVE_POOL.update(saved)


# ---- item 14: the config audit says PASSED / FAILED first and fails on unread ----

def test_the_config_audit_verdict_fails_on_an_unread_key():
    from contentintel import config_audit as CA
    ok = {"a.yaml": {"keys": 2, "proved": ["x"], "raw": [], "unread": []}}
    bad = {"a.yaml": {"keys": 2, "proved": ["x"], "raw": [], "unread": ["y"]}}
    assert CA.verdict_line(ok, []).startswith("CONFIG AUDIT RESULT: PASSED")
    assert CA.verdict_line(bad, []).startswith("CONFIG AUDIT RESULT: FAILED")
    assert CA.verdict_line(ok, ["claim"]).startswith("CONFIG AUDIT RESULT: FAILED")


# ---- item 16: the wiring audit recurses, proves call sites and lists dead functions ----

def test_the_wiring_audit_covers_subpackages_and_lists_test_only_functions():
    from contentintel import wiring_audit as WA
    names = [m for m in WA._modules()]
    assert any("." in str(m) for m in names), "subpackages are audited"
    assert not (ROOT / "contentintel" / "ai" / "coordinator.py").exists()
    dead = WA.dead_functions()
    text = json.dumps(dead, default=str)
    for gone in ("charge_feature", "start_patchright", "launch_plain", "apply_verdicts", "candidates_for_job"):
        assert gone not in text, gone


# ---- items 2, 4, 11, 13, 15, 18, 19: the workflows ----

def _wf(name):
    return yaml.safe_load((WF / name).read_text())


def test_the_voice_browser_install_needs_the_instagram_login_session():
    text = (WF / "research-tools.yml").read_text()
    assert "INSTAGRAM_LOGIN_SESSION" in text and 'USE_COOKIE_READER" != "false"' in text


def test_the_brand_guard_is_scheduled_and_applies_approved_proposals():
    wf = (WF / "brand-fix.yml").read_text()
    assert "schedule:" in wf and "apply_approved" in wf and "--apply-approved" in wf
    assert yaml.safe_load(wf)[True]["schedule"][0]["cron"] == "23 4 * * *"


def test_the_engines_install_in_all_four_page_reading_workflows():
    for name in ("collect.yml", "observatory.yml", "research-tools.yml", "research.yml"):
        assert "install-engines.sh" in (WF / name).read_text(), name
    sh = (ROOT / ".github" / "scripts" / "install-engines.sh").read_text()
    assert "agent-browser" in sh and "lightpanda" in sh.lower() and "exit 0" in sh


def test_every_workflow_reports_through_the_result_first_tee():
    missing = [p.name for p in WF.glob("*.yml") if "result-first-tee" not in p.read_text()]
    assert missing == []


def test_the_queue_watch_names_real_concurrency_groups():
    text = (WF / "queue-watch.yml").read_text()
    assert "group-of.sh" in text and "Concurrency groups" in text and "LIKELY CAUSE" in text
    sh = (ROOT / ".github" / "scripts" / "group-of.sh").read_text()
    assert "group_of" in sh


def test_the_audit_workflow_is_scheduled_and_runs_the_config_audit():
    text = (WF / "in-use-audit.yml").read_text()
    assert "schedule:" in text and "contentintel.config_audit" in text and "wiring_audit" in text


def test_a_catch_map_with_no_slice_files_says_partly():
    text = (WF / "sabotage-catch-map.yml").read_text()
    assert 'print(f"CATCH MAP VERDICT: PARTLY (slice files found: 0' in text and "echo \"CATCH MAP VERDICT: PARTLY" in text and "slice files found" in text and "entries before/after" in text and "save commit" in text


# ---- item 12: a transient failure is not marked read ----

def test_the_story_retry_list_keeps_reason_and_attempts(tmp_path):
    from contentintel import story_refresh as SR

    class Reg:
        path = tmp_path / "events.json"
    SR._retry_save(Reg, {"https://x.example/a": {"reason": "timeout", "attempts": 1}})
    assert SR._retry_load(Reg)["https://x.example/a"]["attempts"] == 1


# ---- item 17: the three Claude-led lanes are a recorded owner decision ----

def test_the_three_claude_lanes_carry_the_pending_decision_note():
    text = (ROOT / "ai_lanes.yaml").read_text()
    assert "PENDING OWNER DECISION" in text


def test_inspiration_checkpoints_during_mechanism_and_marketing_judging():
    text = (ROOT / "contentintel" / "inspiration.py").read_text()
    assert '_ckpt("during mechanism judging")' in text and '_ckpt("during marketing judging")' in text
    assert text.index("def _ckpt(why)") < text.index("for ref, mech, _err in _answers():")          # defined before the first judging loop that uses it
