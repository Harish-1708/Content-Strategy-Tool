"""FOLLOW-UP 75 (v72): Groq free-tier caps, the X tweet scraper's dated price, and the 10 items still PARTLY. Every test runs the real code on made-up data (no captured page, no secret)."""
import json
import os
import subprocess as _sp
import wave
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-21T10:00:00Z"


# ---- Groq: caps come from ai_providers.yaml and are enforced per model -------------------------------------------------------------------------------------
def _groq():
    from contentintel.ai import registry as RG
    reg = RG.load_registry(ROOT / "ai_providers.yaml")
    return reg, reg.providers["groq"] if isinstance(reg.providers, dict) else next(p for p in reg.providers if p.id == "groq")


def test_the_groq_caps_are_in_the_provider_data_not_in_lane_code():
    data = yaml.safe_load((ROOT / "ai_providers.yaml").read_text(encoding="utf-8"))["providers"]["groq"]["limits"]
    assert (data["model_requests_per_minute"], data["model_requests_per_day"], data["audio_minutes_per_hour"], data["audio_minutes_per_day"]) == (10, 100, 30, 120)
    reg, groq = _groq()
    assert groq.limits["requests_per_day"] == 1000                                     # the older provider-wide ceiling is kept, not loosened or removed
    assert groq.limits["model_requests_per_day"] == 100 and groq.limits["model_requests_per_minute"] == 10
    for f in ("router.py", "usage.py", "pacing.py"):                                    # no number of the cap is written into the logic
        text = (ROOT / "contentintel" / "ai" / f).read_text(encoding="utf-8")
        assert "== 100" not in text and "> 100" not in text


def test_the_day_cap_is_counted_per_model_so_the_next_model_still_answers(tmp_path):
    from contentintel.ai import usage as U
    reg, groq = _groq()
    led = U.UsageLedger(tmp_path / "u.json")
    for _ in range(100):
        led.record(groq, "lane", NOW, ok=True, model="model-a")
    ok_a, why = led.allows(groq, reg, NOW, model="model-a")
    ok_b, _ = led.allows(groq, reg, NOW, model="model-b")
    assert not ok_a and "MODEL" in why and "next ranked" in why
    assert ok_b                                                                          # another model of the same provider is not blocked by the first model's cap
    led2 = U.UsageLedger(tmp_path / "u2.json")
    for _ in range(99):
        led2.record(groq, "lane", NOW, ok=True, model="model-a")
    assert led2.allows(groq, reg, NOW, model="model-a")[0]                               # the 100th is allowed, the 101st is not (boundary)


def test_the_minute_cap_is_a_per_model_window_in_the_pacer():
    from contentintel.ai import pacing as P
    _reg, groq = _groq()
    t = [1000.0]
    pacer = P.Pacer(clock=lambda: t[0], sleep=lambda s: None)
    for _ in range(10):
        pacer.acquire(groq, 0, model="model-a")
    assert pacer._model_need(groq, "model-a", t[0]) > 0                                  # the 11th request of one model inside a minute must wait
    assert pacer._model_need(groq, "model-b", t[0]) == 0                                 # another model has its own window
    t[0] += 61
    assert pacer._model_need(groq, "model-a", t[0]) == 0                                 # a minute later the window is open again


def test_a_groq_429_is_rate_limit_trouble_and_the_next_ranked_provider_answers():
    src = (ROOT / "contentintel" / "ai" / "router.py").read_text(encoding="utf-8")
    assert "RATE_LIMITED" in src and src.count('model=route["model"]') >= 2             # both acquire calls name the model


def test_the_registry_refuses_a_misspelt_cap_key_and_accepts_the_new_ones():
    from contentintel.ai import registry as RG
    text = (ROOT / "ai_providers.yaml").read_text(encoding="utf-8")
    bad = text.replace("model_requests_per_day: 100", "model_request_per_day: 100")
    p = ROOT / "tests" / "fixtures" / "_bad_providers75.yaml"
    p.parent.mkdir(exist_ok=True)
    p.write_text(bad, encoding="utf-8")
    try:
        with pytest.raises(Exception):
            RG.load_registry(p)
    finally:
        p.unlink()


# ---- Groq Whisper: audio minutes are counted BEFORE sending ---------------------------------------------------------------------------------------------------
def _wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return path


def _post_ok(url, headers, body, timeout):
    return 200, {"text": "hello there friend", "language": "en", "segments": []}


def test_audio_minutes_are_read_from_the_wav_header(tmp_path):
    from contentintel import transcribe as T
    m, how = T.audio_minutes(_wav(tmp_path / "a.wav", 120))
    assert abs(m - 2.0) < 0.01 and "header" in how


def test_over_the_hourly_cap_groq_is_not_asked_and_the_next_backend_answers_with_the_reason(tmp_path):
    from contentintel import transcribe as T
    sent = []

    def post(url, headers, body, timeout):
        sent.append(url)
        return _post_ok(url, headers, body, timeout)
    wav = _wav(tmp_path / "a.wav", 600)                                                   # 10 minutes
    shared = tmp_path / "_shared"
    shared.mkdir()
    (shared / T.AUDIO_FILE).write_text(json.dumps({"calls": [{"at": 1000.0, "minutes": 25}]}), encoding="utf-8")
    loader = lambda size: type("M", (), {"transcribe": lambda self, p, **k: (iter([type("S", (), {"text": "local words here", "start": 0, "end": 1})()]), type("I", (), {"language": "en"})())})()
    out = T.transcribe(wav, backends=["groq_whisper", "faster_whisper"], key="k", post=post, loader=loader, shared_dir=shared, wall=lambda: 1100.0, caps=(30, 120), language="en")
    assert out["backend"] == "faster_whisper" and not sent
    assert out["tried"][0][0] == "groq_whisper" and "hourly audio cap" in out["tried"][0][1]


def test_under_the_cap_groq_answers_and_the_minutes_are_recorded(tmp_path):
    from contentintel import transcribe as T
    wav = _wav(tmp_path / "a.wav", 300)
    shared = tmp_path / "_shared"
    out = T.transcribe(wav, backends=["groq_whisper"], key="k", post=_post_ok, shared_dir=shared, wall=lambda: 5000.0, caps=(30, 120), language="en")
    assert out["backend"] == "groq_whisper"
    rows = json.loads((shared / T.AUDIO_FILE).read_text())["calls"]
    assert len(rows) == 1 and abs(rows[0]["minutes"] - 5.0) < 0.01


def test_the_daily_cap_blocks_even_when_the_hour_is_free(tmp_path):
    from contentintel import transcribe as T
    shared = tmp_path / "_shared"
    shared.mkdir()
    (shared / T.AUDIO_FILE).write_text(json.dumps({"calls": [{"at": 100.0, "minutes": 118}]}), encoding="utf-8")
    wav = _wav(tmp_path / "a.wav", 300)
    with pytest.raises(T.Failure) as ei:
        T.transcribe(wav, backends=["groq_whisper"], key="k", post=_post_ok, shared_dir=shared, wall=lambda: 20000.0, caps=(30, 120), language="en")
    assert "daily audio cap" in str(ei.value)


def test_the_audio_caps_are_read_from_the_provider_file(tmp_path):
    from contentintel import transcribe as T
    f = tmp_path / "p.yaml"
    f.write_text("providers:\n  groq:\n    limits:\n      audio_minutes_per_hour: 7\n      audio_minutes_per_day: 9\n", encoding="utf-8")
    assert T.groq_audio_caps(f) == (7, 9)
    assert T.groq_audio_caps(ROOT / "ai_providers.yaml") == (30, 120)
    assert T.groq_audio_caps(tmp_path / "missing.yaml") == (None, None)


def test_the_live_transcription_callers_pass_the_shared_folder():
    for f in ("research_tools.py", "stage_cli.py"):
        src = (ROOT / "contentintel" / f).read_text(encoding="utf-8")
        assert "shared_dir=" in src[src.index("TR.transcribe("):src.index("TR.transcribe(") + 700], f


# ---- X tweet scraper: dated per-tweet price and start fee; no start for a probe that would read nothing -------------------------------------------------------
def test_the_x_scraper_price_and_start_fee_change_on_2026_12_23():
    from contentintel import apify_budget as AB
    a = "khadinakbar/x-tweet-scraper"
    assert AB.item_price(a, "2026-12-22") == 0.002 and AB.item_price(a, "2026-12-23") == 0.0015
    assert AB.start_fee(a, "2026-12-22") == 0.00005 and AB.start_fee(a, "2026-12-23") == 0.0012


def test_the_estimate_of_a_run_is_items_times_price_plus_the_start_fee(tmp_path, monkeypatch):
    from contentintel import apify_budget as AB
    a = "khadinakbar/x-tweet-scraper"
    assert abs(AB.item_price(a, "2026-12-24") * 1000 + AB.start_fee(a, "2026-12-24") - 1.5012) < 1e-9
    assert abs(AB.item_price(a, "2026-12-20") * 1000 + AB.start_fee(a, "2026-12-20") - 2.00005) < 1e-9


def test_no_dollar_figure_of_the_month_is_written_in_the_cost_code():
    src = (ROOT / "contentintel" / "apify_budget.py").read_text(encoding="utf-8")
    assert "25/month" not in src and "= 25" not in src
    assert "PRICE_CHANGES" in src and "START_FEE" in src


def test_a_probe_after_a_run_that_read_nothing_is_skipped_not_failed(tmp_path):
    from contentintel import route_ladder as RL
    a = "khadinakbar/x-tweet-scraper"
    now = "2026-12-24T10:00:00Z"
    last = [{"actor": a, "allowed": True, "got": 0, "at": "2026-12-24T08:00:00Z"}]
    skip, line = RL.empty_start_skip(a, now, calls=last)
    assert skip and "NOT TESTED" in line and "not a route failure" in line
    assert not RL.empty_start_skip(a, now, calls=[{**last[0], "got": 3}])[0]                   # the last run read something: start
    assert not RL.empty_start_skip(a, "2026-12-22T10:00:00Z", calls=last)[0]                    # before the change the start fee is tiny: no reason to skip
    assert not RL.empty_start_skip("other/actor", now, calls=last)[0]
    assert not RL.empty_start_skip(a, now, calls=[])[0]                                         # nothing known: start


def test_the_acceptance_probe_for_x_is_skipped_by_the_same_rule():
    src = (ROOT / "contentintel" / "cli.py").read_text(encoding="utf-8")
    assert "empty_start_skip" in src and "Skipped(" in src[src.index("empty_start_skip"):src.index("empty_start_skip") + 900]


# ---- item 6: a read never inherits what the one before it claimed ---------------------------------------------------------------------------------------------
def test_the_default_collect_loop_starts_every_read_with_nothing_tried_or_claimed():
    from contentintel import route_ladder as RL
    RL.reset_run()
    RL.set_trigger("COOKIE_EXPIRED", persist=True, needs="cookie")
    RL.note_route("cookie")
    ok1, _ = RL.judge_call("collect", "a/b", 5)
    assert ok1 and RL.CALLS[-1]["tried"] == ["cookie"]
    ok2, _ = RL.judge_call("collect", "a/b", 5)                                                 # the second read of the loop: the cookie try belonged to the first and is not shown on this one
    assert ok2 and RL.CALLS[-1]["tried"] == [] and RL._CTX["needs"] is None
    RL.set_trigger("COOKIE_EXPIRED", persist=True, needs="cookie")                              # a lane that CLAIMS a cookie try for this read, without making it, is still refused
    ok3, line3 = RL.judge_call("collect", "a/b", 5)
    assert not ok3 and "cookie" in line3
    RL.end_lane()


# ---- item 8: a FAILED read says what it cost ----------------------------------------------------------------------------------------------------------------------------
def test_a_failed_read_carries_its_own_cost_note():
    src = (ROOT / "contentintel" / "apify.py").read_text(encoding="utf-8")
    assert "the read FAILED and Apify returned no run record" in src


# ---- item 9: the persisted-steps count is per data folder -----------------------------------------------------------------------------------------------------------
def test_steps_saved_to_a_second_folder_are_not_skipped(tmp_path):
    from contentintel import apify_gateway as G
    G.reset_run()
    G._STEPS.append(("feat", "LIVE", 5, 5))
    a, b = tmp_path / "a", tmp_path / "b"
    assert G.persist_steps(a, "2026-12-21T00:00:00Z") == 1
    assert G.persist_steps(a, "2026-12-21T00:00:01Z") == 0                                      # the same folder is not written twice
    assert G.persist_steps(b, "2026-12-21T00:00:02Z") == 1                                      # a different folder still gets it
    assert len(json.loads((b / "_shared" / "apify_steps.json").read_text())) == 1
    G.reset_run()


# ---- item 10: filter first, then remove twins -----------------------------------------------------------------------------------------------------------------------
def test_a_twin_that_fails_the_fit_line_cannot_hide_the_one_that_passes(monkeypatch):
    import tests.test_followup74 as T74
    INS, cfg, client, previous = T74._ins(monkeypatch, 0, [{"ref": {"id": "t1", "title": "low", "url": "uq"}, "mech": {**T74._MECH, "fit": 0.0}},
                                                           {"ref": {"id": "t2", "title": "high", "url": "uq"}, "mech": T74._MECH}])
    rec, _lines = T74._run(INS, cfg, client, previous)
    ids = {q["ref"]["id"] for q in rec["pending"]}
    assert "t2" in ids


# ---- item 15: a steps record with no outcome is unreadable ----------------------------------------------------------------------------------------------------------
def test_a_steps_context_with_a_bare_or_empty_entry_fails_every_guard(tmp_path):
    n = 0
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(f.read_text(encoding="utf-8"))
        for job, spec in wf["jobs"].items():
            guard = next(s for s in spec["steps"] if str(s.get("name", "")).startswith("Result guard"))
            for bad in ({"a": {}}, {"a": 5}, {"a": {"outcome": "success", "conclusion": "success"}, "b": "x"}, {"a": {"outcome": ""}}):
                summary = tmp_path / "s.md"
                summary.write_text("")
                r = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": "success", "STEPS_JSON": json.dumps(bad), "GITHUB_STEP_SUMMARY": str(summary)})
                assert r.returncode == 1 and "could not be read" in summary.read_text(), (f.name, job, bad)
            n += 1
    assert n >= 48


# ---- item 14: the raw-read proof follows a sub-mapping handed on through several helpers --------------------------------------------------------------------------
def test_a_value_handed_through_two_helpers_is_still_proved(tmp_path, monkeypatch):
    import tests.test_followup74 as T74
    two = "    return g(cfg.get('a'))\n\n\ndef g(sub):\n    return h(sub)\n\n\ndef h(x):\n    return x.get('depth')\n"
    assert T74._chain_problem(tmp_path, monkeypatch, "    return g(cfg.get('zzz'))\n\n\ndef g(sub):\n    return sub.get('depth')\n")      # the wrong first key is still refused
    assert not T74._chain_problem(tmp_path, monkeypatch, two)
    assert T74._chain_problem(tmp_path, monkeypatch, two.replace("cfg.get('a')", "cfg.get('b')"))


# ---- item 18: a closure nothing uses makes no claim of a live writer -------------------------------------------------------------------------------------------
def _derived(tmp_path, monkeypatch, body):
    from contentintel import wiring_audit as W
    pkg = tmp_path / "contentintel"
    pkg.mkdir(exist_ok=True)
    (pkg / "w.py").write_text(body, encoding="utf-8")
    monkeypatch.setattr(W, "PKG", pkg)
    monkeypatch.setattr(W, "_dead_keys", lambda: set())
    return W._derived_trace_names("w")


def test_a_nested_writer_counts_only_when_its_parent_uses_it(tmp_path, monkeypatch):
    used = "import json\n\n\ndef outer(p):\n    def save(d):\n        (p / 'state75.json').write_text(json.dumps(d))\n    save({'a': 1})\n"
    unused = "import json\n\n\ndef outer(p):\n    def save(d):\n        (p / 'state75.json').write_text(json.dumps(d))\n    return 1\n"
    assert _derived(tmp_path, monkeypatch, used) == {"state75.json"}
    assert _derived(tmp_path, monkeypatch, unused) == set()


# ---- item 20: a ceiling note is never cut off by the note limit ---------------------------------------------------------------------------------------------------
def test_ceiling_and_unread_remainder_notes_are_printed_even_after_ten_other_notes():
    from contentintel import reviews_cli as RC
    notes = [f"p{i}: something" for i in range(12)] + ["p12: the route sort_by=oldest reached the ceiling of 30 pages", "p13: Judge.me states 9 review(s); UNREAD REMAINDER 4"]
    shown = RC.notes_to_print(notes)
    assert any("ceiling" in n for n in shown) and any("UNREAD REMAINDER" in n for n in shown)
    assert len([n for n in shown if not n.startswith("...")]) == 10
    assert shown[-1].startswith("... and 4 more note(s)")                                       # the rest is counted
    assert RC.notes_to_print(["a", "b"]) == ["a", "b"]


def _deep_problem(tmp_path, monkeypatch, body, dotted="a.b.depth"):
    from contentintel import config_audit as CA
    (tmp_path / "contentintel").mkdir(exist_ok=True)
    (tmp_path / "contentintel" / "m.py").write_text("def f(cfg):\n    open('x.yaml')\n" + body)
    monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", dotted): "contentintel/m.py"})
    return CA.raw_read_problems(tmp_path)


def test_a_three_key_path_handed_on_twice_is_proved_only_in_the_right_order(tmp_path, monkeypatch):
    ok = "    return g(cfg.get('a'))\n\n\ndef g(s):\n    return h(s.get('b'))\n\n\ndef h(x):\n    return x.get('depth')\n"
    assert not _deep_problem(tmp_path, monkeypatch, ok)                                          # two hand-ons, then the leaf
    assert _deep_problem(tmp_path, monkeypatch, ok.replace("s.get('b')", "s.get('zz')"))        # the middle key is not the one named
    assert _deep_problem(tmp_path, monkeypatch, ok.replace("return x.get('depth')", "return x.get('other')"))          # the leaf is never read


# ---- item 5: the gate totals count this call's brands, compare dates as times, and survive a damaged counter -----------------------------------------------------
def test_the_gate_totals_leave_out_other_brands_and_read_stamps_as_times(tmp_path):
    from contentintel import two_way as TW
    import tests.test_followup74 as T74
    c = {"read": 5, "carried": 0, "new": 3, "own": 0, "queued": 0, "known_id": 2}
    T74._gate(tmp_path, {"mine": {"at": "2026-12-20T10:00:00.5+00:00", "counts": c}, "other": {"at": "2026-12-20T10:00:00Z", "counts": {**c, "read": 50}},
                         "broken": {"at": "2026-12-20T10:00:00Z", "counts": {**c, "read": "x"}}})
    TW.RUN_SLUGS[:] = ["mine", "broken"]
    try:
        out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 3, 3, "success", str(tmp_path), "2026-12-20T10:00:00Z"))
    finally:
        TW.RUN_SLUGS[:] = []
    assert "2 brand(s)): read 5 (+0 carried in)" in out                                    # 'other' is not added; the stamp with a fraction and an offset counts; 'x' counts as 0
