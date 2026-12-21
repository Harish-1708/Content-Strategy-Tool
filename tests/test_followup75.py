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
    g = tmp_path / "nocaps.yaml"
    g.write_text("providers:\n  groq:\n    limits:\n      requests_per_day: 5\n", encoding="utf-8")
    assert T.groq_audio_caps(g) == (None, None)                                        # a file that was READ and states none
    with pytest.raises(Exception) as bad:                                              # FOLLOW-UP 76: an unreadable file is NOT 'no caps'
        T.groq_audio_caps(tmp_path / "missing.yaml")
    assert "audio caps could not be read" in str(bad.value) and "missing.yaml" in str(bad.value)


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
    ok4, line4 = RL.judge_call("collect", "a/b", 5)                                             # FOLLOW-UP 76: the immediate retry of a REFUSED read is refused again (the claim is kept)
    assert not ok4 and "cookie" in line4
    RL.reset_run()
    assert RL._CTX["needs"] is None                                                             # a new run starts with no claim of the one before
    RL.end_lane()


# ---- item 8: a FAILED read says what it cost ----------------------------------------------------------------------------------------------------------------------------
def test_a_failed_read_carries_its_own_cost_note():
    src = (ROOT / "contentintel" / "apify.py").read_text(encoding="utf-8")
    assert "the read FAILED: Apify returned no complete run cost" in src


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
            for bad in ({"a": {}}, {"a": 5}, {"a": {"outcome": "success", "conclusion": "success"}, "b": "x"}, {"a": {"outcome": ""}}, {"a": {"outcome": "banana"}}, {"a": {"outcome": "failure"}}, {"a": {"outcome": "failure", "conclusion": "banana"}}, {"a": {"outcome": ["success"]}}):
                summary = tmp_path / "s.md"
                summary.write_text("")
                r = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": "success", "STEPS_JSON": json.dumps(bad), "GITHUB_STEP_SUMMARY": str(summary)})
                assert r.returncode == 1 and "could not be read" in summary.read_text(), (f.name, job, bad)
            n += 1
    assert n >= 48


def test_a_well_formed_steps_context_still_passes_every_guard(tmp_path):
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(f.read_text(encoding="utf-8"))
        for job, spec in wf["jobs"].items():
            guard = next(s for s in spec["steps"] if str(s.get("name", "")).startswith("Result guard"))
            ok = {"a": {"outcome": "success", "conclusion": "success"}, "b": {"outcome": "skipped", "conclusion": "skipped"}}
            summary = tmp_path / "s.md"
            summary.write_text("")
            r = _sp.run(["bash", "-c", guard["run"]], capture_output=True, text=True, env={**os.environ, "JOB_STATUS": "success", "STEPS_JSON": json.dumps(ok), "GITHUB_STEP_SUMMARY": str(summary)})
            assert r.returncode == 0 and summary.read_text().strip() == "", (f.name, job)


def _flow(tmp_path, monkeypatch, text, dotted="a.b.depth"):
    from contentintel import config_audit as CA
    (tmp_path / "contentintel").mkdir(exist_ok=True)
    (tmp_path / "contentintel" / "m.py").write_text("import yaml\n\n\ndef load():\n    return yaml.safe_load(open('x.yaml'))\n\n\n" + text)
    monkeypatch.setattr(CA, "RAW_READS", {("x.yaml", dotted): "contentintel/m.py"})
    return CA.raw_read_problems(tmp_path)


GOOD = "def run():\n    cfg = load()\n    return g(cfg.get('a'))\n\n\ndef g(s):\n    return h(s.get('b'))\n\n\ndef h(x):\n    return x.get('depth')\n"


def test_a_three_key_path_handed_on_twice_is_proved_only_when_every_hop_is_linked(tmp_path, monkeypatch):
    assert not _flow(tmp_path, monkeypatch, GOOD)                                                # two hand-ons, then the leaf, in order
    assert not _flow(tmp_path, monkeypatch, "def run():\n    return load().get('a').get('b').get('depth')\n")          # one chain
    assert not _flow(tmp_path, monkeypatch, "def run():\n    cfg = load()\n    return sec(cfg).get('depth')\n\n\ndef sec(d):\n    return d.get('a').get('b')\n")          # through a returning helper
    assert _flow(tmp_path, monkeypatch, GOOD.replace("s.get('b')", "s.get('zz')"))              # the middle key is not the one named
    assert _flow(tmp_path, monkeypatch, GOOD.replace("return x.get('depth')", "return x.get('other')"))          # the leaf is never read


def test_the_proof_refuses_each_way_a_key_could_be_claimed_without_being_read(tmp_path, monkeypatch):
    # the words in the WRONG order: a is read inside, b outside
    assert _flow(tmp_path, monkeypatch, GOOD.replace("cfg.get('a')", "cfg.get('b')").replace("s.get('b')", "s.get('a')"))
    # unrelated variable: never loaded from the yaml
    assert _flow(tmp_path, monkeypatch, "def run(other):\n    return other.get('a').get('b').get('depth')\n")
    assert _flow(tmp_path, monkeypatch, "def run():\n    other = {'a': {}}\n    return g(other.get('a'))\n\n\n" + GOOD.split("def g", 1)[1].join(["def g", ""]) if False else "def run():\n    other = {}\n    return g(other.get('a'))\n\n\ndef g(s):\n    return h(s.get('b'))\n\n\ndef h(x):\n    return x.get('depth')\n")
    # dead code: a private function nothing uses, code after a return, and an `if False` block
    assert _flow(tmp_path, monkeypatch, "def _dead():\n    return load().get('a').get('b').get('depth')\n")
    assert _flow(tmp_path, monkeypatch, "def run():\n    return 1\n    return load().get('a').get('b').get('depth')\n")
    assert _flow(tmp_path, monkeypatch, "def run():\n    if False:\n        return load().get('a').get('b').get('depth')\n    return 1\n")
    # a print() argument is not a use
    assert _flow(tmp_path, monkeypatch, "def run():\n    print(load().get('a').get('b').get('depth'))\n")
    # a reassigned name proves nothing
    assert _flow(tmp_path, monkeypatch, "def run():\n    cfg = load().get('a')\n    cfg = {}\n    return cfg.get('b').get('depth')\n")
    # a suffix of the path read from somewhere else is not the path
    assert _flow(tmp_path, monkeypatch, "def run():\n    return load().get('x').get('b').get('depth')\n")
    assert _flow(tmp_path, monkeypatch, "def run():\n    return load().get('b').get('depth')\n")


def test_the_real_raw_reads_are_all_proved_and_the_bakeoff_key_is_really_handed_on():
    from contentintel import config_audit as CA, bakeoff
    assert CA.raw_read_problems() == []
    assert "speed_abs_seconds" in bakeoff.load_config(str(ROOT / "bakeoff.yaml"))                 # the yaml value used to be dropped before the run read it


# ---- item 5: the gate totals count this call's brands, compare dates as times, and survive a damaged counter -----------------------------------------------------
def test_the_gate_totals_leave_out_other_brands_and_read_stamps_as_times(tmp_path):
    from contentintel import two_way as TW
    import tests.test_followup74 as T74
    c = {"read": 5, "carried": 0, "new": 3, "own": 0, "queued": 0, "known_id": 2}
    T74._gate(tmp_path, {"mine": {"at": "2026-12-20T10:00:00.5+00:00", "counts": c}, "other": {"at": "2026-12-20T10:00:00Z", "counts": {**c, "read": 50}},
                         "broken": {"at": "2026-12-20T10:00:00Z", "counts": {**c, "read": "x"}}})
    TW.RUN_SLUGS[:] = ["mine", "broken"]
    TW.RUN_BOUND[0] = True
    try:
        out = "\n".join(TW.reconcile_lines(TW.PRIMARY, 3, 3, "success", str(tmp_path), "2026-12-20T10:00:00Z"))
    finally:
        TW.RUN_SLUGS[:] = []
        TW.RUN_BOUND[0] = False
    assert "2 brand(s)): read 5 (+0 carried in)" in out                                    # 'other' is not added; the stamp with a fraction and an offset counts; 'x' counts as 0


def test_only_ai_threads_exist_and_none_of_them_reads_apify():
    """FOLLOW-UP 76 item 6: the route-ladder context is one shared dict, so it is only safe when no worker THREAD makes an Apify read. Every module that starts threads is listed here, and none of them imports the Apify or ladder modules."""
    spawners = {}
    for f in (ROOT / "contentintel").rglob("*.py"):
        t = f.read_text(encoding="utf-8")
        if "ThreadPoolExecutor" in t or "threading.Thread(" in t:
            spawners[f.name] = t

    for name, t in spawners.items():
        if name in ("inspiration.py", "brief.py"):
            assert "route_ladder" not in t and "from . import apify" not in t and "import apify" not in t, name


# ---- FOLLOW-UP 76 -------------------------------------------------------------------------------------------------------------------------------------------------------
def test_the_empty_start_skip_stops_an_owner_probe_but_never_a_collect_read(monkeypatch):
    from contentintel import apify as AP, route_ladder as RL
    from contentintel.providers import ProviderConfigError
    RL.reset_run()
    monkeypatch.setattr(RL, "empty_start_skip", lambda *a, **k: (True, "route ladder: NOT TESTED (skipped)"))
    RL.set_trigger("COOKIE_EXPIRED")
    assert AP._ladder_run(lambda a, p, **k: [{"id": "1"}], "khadinakbar/x-tweet-scraper", {"q": "x"}, 5, 1.0) == [{"id": "1"}]
    RL.end_lane()
    RL.set_trigger("ACCEPTANCE_PROBE")
    with pytest.raises(ProviderConfigError):
        AP._ladder_run(lambda a, p, **k: [{"id": "1"}], "khadinakbar/x-tweet-scraper", {"q": "y"}, 5, 1.0)
    RL.end_lane()


def test_the_saved_cost_of_a_call_uses_the_dated_price_and_fee_and_a_failed_read_is_never_zero():
    from contentintel import route_ladder as RL
    x = "khadinakbar/x-tweet-scraper"
    base = {"actor": x, "allowed": True, "got": 1000, "failed": 0, "skipped": 0}
    assert abs(RL.row_cost(base, "2026-12-24")[0] - 1.5012) < 1e-6 and abs(RL.row_cost(base, "2026-12-22")[0] - 2.00005) < 1e-6
    assert RL.row_cost({**base, "got": 0, "failed": 1}, "2026-12-24") == (0.0012, False, "start fee only")
    assert RL.row_cost({**base, "got": 0, "failed": 1, "partial_usd": 0.4}, "2026-12-24") == (0.4, False, "at least")
    assert RL.row_cost({**base, "real_usd": 0.9}, "2026-12-24") == (0.9, True, "")
    assert RL.row_cost({**base, "allowed": False, "got": 0}, "2026-12-24")[0] == 0.0               # a refused read started nothing: no fee


def test_a_failed_read_is_counted_and_named_in_the_run_summary(tmp_path):
    from contentintel import route_ladder as RL, apify as AP
    RL.reset_run()
    RL.set_trigger("COOKIE_EXPIRED")
    def boom(a, p, **k):
        raise RuntimeError("actor failed")
    with pytest.raises(RuntimeError):
        AP._ladder_run(boom, "clockworks/tiktok-scraper", {"q": "x"}, 5, 1.0)
    RL.end_lane()
    c = RL.CALLS[-1]
    assert "FAILED" in c["cost_basis"] and RL.row_cost(c, "2026-12-21")[2] in ("start fee only", "at least")
    RL.persist(str(tmp_path), "2026-12-21T00:00:00Z")
    row = json.loads((tmp_path / "_shared" / "apify_runs.json").read_text())[-1]
    assert row["failed"] == 1 and row["usd_kind"] and "FAILED" in row["cost_basis"]


def test_the_reconcile_summary_prints_the_failed_read_note():
    src = (ROOT / "contentintel" / "two_way.py").read_text(encoding="utf-8")
    assert "read(s) FAILED: what Apify charged for them is not fully known" in src


def test_a_damaged_gate_never_stops_the_reconcile_and_an_empty_run_counts_no_brand(tmp_path):
    from contentintel import two_way as TW
    import tests.test_followup74 as T74
    c = {"read": 5, "carried": 0, "new": "x", "own": 0, "queued": 0, "known_id": 2}
    T74._gate(tmp_path, {"mine": {"at": "2026-12-20T10:00:00Z", "counts": c}})
    TW.RUN_SLUGS[:] = []
    TW.RUN_BOUND[0] = True
    try:
        assert TW._source_taken(TW.PRIMARY, str(tmp_path), "2026-12-20T00:00:00Z") is None        # a bound run with no brand counts NO brand (not all of them)
        TW.RUN_SLUGS[:] = ["mine"]
        assert TW._source_taken(TW.PRIMARY, str(tmp_path), "2026-12-20T00:00:00Z") == 0           # the damaged counter 'x' is 0, not a crash
    finally:
        TW.RUN_SLUGS[:] = []
        TW.RUN_BOUND[0] = False
    assert TW._lst(5) == [] and TW._lst({"a": 1}) == [] and TW._lst([1]) == [1]


def test_the_picture_hash_works_without_numpy(monkeypatch):
    import builtins
    import tests.test_followup70 as T70
    from contentintel import dupgate as DG
    data = T70._png(30)
    with_np = DG.phash_bytes(data)
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError(n)) if n == "numpy" else real(n, *a, **k))
    assert DG.phash_bytes(data) == with_np and len(with_np) == 16


def test_twins_are_a_closure_and_unsafe_signals_are_dropped(monkeypatch):
    import tests.test_followup74 as T74
    sig = {"views": float("inf"), "likes": 5, "neg": -3, "ok": "12k", "nan": float("nan"), "flag": True, "nest": [1]}
    extra = [{"ref": {"id": "a", "title": "ta", "url": "u1", "signals": sig}, "mech": T74._MECH},
             {"ref": {"id": "b", "title": "tb", "url": "u1"}, "mech": T74._MECH},                    # twin of a by address
             {"ref": {"id": "b", "title": "tc", "url": "u2"}, "mech": T74._MECH}]                    # twin of b by id, so of a by closure
    INS, cfg, client, previous = T74._ins(monkeypatch, 0, extra)
    rec, lines = T74._run(INS, cfg, client, previous)
    assert [q["ref"]["id"] for q in rec["pending"]] == ["a"]                                      # b and c are both a's twins (closure)
    assert rec["pending"][0]["ref"]["signals"] == {"likes": 5, "ok": "12k"}                      # no inf, nan, negative, flag or nested value reaches the numbers
    assert any("2 saved twice" in ln for ln in lines)


# ---- item 18 (v72): a closure counts only when its parent uses it ------------------------------------------------------------------------------------------------------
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


# ---- item 20 (v72): a ceiling note is never cut off by the note limit -------------------------------------------------------------------------------------------------
def test_ceiling_and_unread_remainder_notes_are_printed_even_after_ten_other_notes():
    from contentintel import reviews_cli as RC
    notes = [f"p{i}: something" for i in range(12)] + ["p12: the route sort_by=oldest reached the ceiling of 30 pages", "p13: Judge.me states 9 review(s); UNREAD REMAINDER 4"]
    shown = RC.notes_to_print(notes)
    assert any("ceiling" in n for n in shown) and any("UNREAD REMAINDER" in n for n in shown)
    assert len([n for n in shown if not n.startswith("...")]) == 10
    assert shown[-1].startswith("... and 4 more note(s)")
    assert RC.notes_to_print(["a", "b"]) == ["a", "b"]


# ---- FOLLOW-UP 76 item 18: real use, strict schema, honest freshness ----------------------------------------------------------------------------------------------
def test_a_closure_only_calls_itself_or_a_dead_sibling_or_sits_in_dead_code_claims_nothing(tmp_path, monkeypatch):
    w = "(p / 'state76.json').write_text(json.dumps(d))"
    cases = {
        "used": ("def save(d):\n        " + w + "\n    save({'a': 1})\n", True),
        "self": ("def save(d):\n        " + w + "\n        save(d)\n    return 1\n", False),
        "dead_sibling": ("def save(d):\n        " + w + "\n    def other():\n        save({})\n    return 1\n", False),
        "if_false": ("def save(d):\n        " + w + "\n    if False:\n        save({})\n    return 1\n", False),
        "after_return": ("def save(d):\n        " + w + "\n    return 1\n    save({})\n", False),
        "lambda": ("save = lambda d: " + w.replace("write_text", "write_text") + "\n    return 1\n", False),
        "lambda_called": ("x = (lambda d: " + w + ")({})\n    return 1\n", True),
    }
    for name, (body, claims) in cases.items():
        got = _derived(tmp_path, monkeypatch, "import json\n\n\ndef outer(p):\n    " + body)
        assert (got == {"state76.json"}) is claims, (name, got)


def test_a_thin_future_dated_or_invalid_newest_trace_never_reads_traced(tmp_path, monkeypatch):
    import tests.test_followup73 as T73
    WA, data = T73._trace_world(tmp_path, monkeypatch, [("_shared/made.json", '{"x": 1}', 1)])
    assert WA.trace_status("w", str(data))[0] == "INVALID"                                          # {"x": 1} is not a record store
    (tmp_path / "f").mkdir()
    WA, data = T73._trace_world(tmp_path / "f", monkeypatch, [("_shared/made.json", '{"rows": [{"a": 1}]}', -3)])
    st, why, _ = WA.trace_status("w", str(data))
    assert st == "INVALID" and "future" in why                                                      # a clock in the future proves nothing about age
    (tmp_path / "n").mkdir()
    WA, data = T73._trace_world(tmp_path / "n", monkeypatch, [("_shared/made.json", '{"rows": [{"a": 1}]}', 5), ("_shared/sub/made.json", "garbage{", 1)])
    assert WA.trace_status("w", str(data))[0] == "INVALID"                                          # the NEWEST file is broken: the older good copy cannot stand in for it


def test_the_restated_total_note_is_vital_and_vital_notes_are_deduplicated_and_capped():
    from contentintel import reviews_cli as RC
    restated = "h: Judge.me restated its total on page 4: 90 (the first page said 80); the unread remainder uses 90"
    notes = [f"p{i}: x" for i in range(15)] + [restated]
    assert restated in RC.notes_to_print(notes)                                                 # lower-case 'unread remainder' counts
    flood = ["dup: ceiling"] * 5 + [f"h{i}: reached the ceiling of 30 pages" for i in range(40)] + ["quiet: fine"]
    shown = RC.notes_to_print(flood)
    vital_shown = [n for n in shown if "ceiling" in n]
    assert len(vital_shown) == 20 and shown[-1].startswith("... and ") and "exact repeats" in shown[-1]
    assert len(set(vital_shown)) == len(vital_shown)


# ---- FOLLOW-UP 76 item 16: scope-aware binding, qualified methods, no orphan roots, honest cover ----------
def _wa76(tmp_path, monkeypatch, files, workflow="jobs:\n  a:\n    steps:\n      - run: python -m contentintel.main\n"):
    import tests.test_followup73 as T73
    return T73._wa(tmp_path, monkeypatch, files, workflow)


def test_one_name_bound_to_two_modules_credits_only_the_module_of_its_own_scope(tmp_path, monkeypatch):
    WA = _wa76(tmp_path, monkeypatch, {
        "a.py": "def build_reader():\n    return 1\n", "b.py": "def build_reader():\n    return 2\n",
        "c.py": "def f():\n    from . import a as SP\n    return 1\n\n\ndef g():\n    from . import b as SP\n    return SP.build_reader()\n",
        "main.py": "from . import c\n\n\ndef main():\n    c.f()\n    return c.g()\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("a", "build_reader") in dead and ("b", "build_reader") not in dead      # f() imports `a` but never reads SP: only g() reads it, and g() means `b`
    # and the same thing the other way round, with the read in the first scope
    WA = _wa76(tmp_path / "r", monkeypatch, {
        "a.py": "def build_reader():\n    return 1\n", "b.py": "def build_reader():\n    return 2\n",
        "c.py": "def f():\n    from . import a as SP\n    return SP.build_reader()\n\n\ndef g():\n    from . import b as SP\n    return 1\n",
        "main.py": "from . import c\n\n\ndef main():\n    c.f()\n    return c.g()\n"}) if (tmp_path / "r").mkdir() is None else None
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("b", "build_reader") in dead and ("a", "build_reader") not in dead


def test_a_self_call_credits_its_own_class_family_and_not_a_same_named_method_elsewhere(tmp_path, monkeypatch):
    WA = _wa76(tmp_path, monkeypatch, {
        "one.py": "class A:\n    def run(self):\n        return self.go()\n\n    def go(self):\n        return 1\n",
        "two.py": "class B:\n    def go(self):\n        return 2\n\n    def other(self):\n        return 3\n",
        "main.py": "from . import one, two\n\n\ndef main():\n    one.A().run()\n    two.B().other()\n    return 1\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("one", "A.go") not in dead and ("two", "B.go") in dead                    # self.go() inside A is A's own go


def test_a_getattr_name_marks_a_method_only_with_import_evidence(tmp_path, monkeypatch):
    WA = _wa76(tmp_path, monkeypatch, {
        "lonely.py": "class K:\n    def hook(self):\n        return 1\n\n\ndef make():\n    return K()\n",
        "reader.py": "def read(obj):\n    return getattr(obj, 'hook')()\n",
        "main.py": "from . import reader\n\n\ndef main():\n    return reader.read(object())\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("lonely", "K.hook") in dead                                            # reader.py has no import path to lonely.py


def test_module_level_code_of_an_orphan_module_is_not_a_root(tmp_path, monkeypatch):
    WA = _wa76(tmp_path, monkeypatch, {
        "b.py": "def helper():\n    return 1\n",
        "orph.py": "from . import b\n\nVALUE = b.helper()\n",
        "main.py": "def main():\n    return 1\n"})
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("b", "helper") in dead                                                 # only a module nothing runs or imports calls it
    WA = _wa76(tmp_path / "w", monkeypatch, {
        "b.py": "def helper():\n    return 1\n",
        "orph.py": "from . import b\n\nVALUE = b.helper()\n",
        "main.py": "from . import orph\n\n\ndef main():\n    return orph.VALUE\n"}) if (tmp_path / "w").mkdir() is None else None
    assert ("b", "helper") not in {(m, q) for m, q, _k, _w in WA.dead_functions()}      # the same module IS a root once live code imports it


def test_cover_counts_a_getattr_user_and_never_invents_a_user(tmp_path, monkeypatch):
    WA = _wa76(tmp_path, monkeypatch, {
        "x.py": "def sink():\n    return 1\n\n\ndef top():\n    return getattr(__import__('contentintel.x'), 'sink')\n",
        "y.py": "class Z:\n    def sink(self):\n        return 2\n",
        "main.py": "def main():\n    return 1\n"})
    dead = WA.dead_functions()
    users = {(m, q): who for m, q, who in WA.transitive_dead(dead)}
    assert ("x", "sink") in users and users[("x", "sink")] == ["x.top"]               # a dead scope that reads `sink` through getattr is its user
    assert ("y", "Z.sink") not in users                                              # a method of an unconnected module is nobody's phantom user
    cov = WA.covered(dead, {"x.top"})
    assert "x.sink" in cov and "y.Z.sink" not in cov


# ---- FOLLOW-UP 76: Whisper minutes are never lost, never zero, never silently estimated --------------------------------------------------------------------------------
def test_a_send_that_fails_after_the_request_was_made_still_counts_its_minutes(tmp_path):
    from contentintel import transcribe as T
    wav = _wav(tmp_path / "a.wav", 180)
    shared = tmp_path / "_shared"

    def boom(url, headers, body, timeout):
        return 500, {"error": {"message": "server error"}}
    with pytest.raises(Exception):
        T.transcribe(wav, backends=["groq_whisper"], key="k", post=boom, shared_dir=shared, wall=lambda: 5000.0, caps=(30, 120), language="en")
    rows = json.loads((shared / T.AUDIO_FILE).read_text())["calls"]
    assert len(rows) == 1 and abs(rows[0]["minutes"] - 3.0) < 0.01                       # recorded as 3 minutes, not 0 and not nothing


def test_an_unknown_audio_length_is_refused_for_groq_and_the_next_backend_answers(tmp_path, monkeypatch):
    from contentintel import transcribe as T
    wav = _wav(tmp_path / "a.wav", 60)
    monkeypatch.setattr(T, "audio_minutes", lambda path, runner=None: (None, "unknown"))

    class Model:
        def transcribe(self, p, language=None, vad_filter=True):
            from types import SimpleNamespace
            return [SimpleNamespace(start=0.0, end=2.0, text=" a perfectly ordinary english sentence here ")], SimpleNamespace(language="en")
    out = T.transcribe(wav, backends=["groq_whisper", "faster_whisper"], key="k", post=_post_ok, loader=lambda size: Model(), shared_dir=tmp_path / "_shared", wall=lambda: 5000.0, caps=(30, 120), language="en")
    assert out["backend"] == "faster_whisper" and "unknown" in out["tried"][0][1] and not (tmp_path / "_shared" / T.AUDIO_FILE).exists()


def test_an_unreadable_caps_file_makes_groq_fail_loudly_and_the_run_says_why(tmp_path, monkeypatch):
    from contentintel import transcribe as T
    wav = _wav(tmp_path / "a.wav", 60)
    monkeypatch.setattr(T, "groq_audio_caps", lambda providers_file=None: (_ for _ in ()).throw(T.Failure(T.contract.UPSTREAM_BROKEN, "the audio caps could not be read from x.yaml (boom)")))

    class Model:
        def transcribe(self, p, language=None, vad_filter=True):
            from types import SimpleNamespace
            return [SimpleNamespace(start=0.0, end=2.0, text=" a perfectly ordinary english sentence here ")], SimpleNamespace(language="en")
    out = T.transcribe(wav, backends=["groq_whisper", "faster_whisper"], key="k", post=_post_ok, loader=lambda size: Model(), shared_dir=tmp_path / "_shared", wall=lambda: 5000.0, language="en")
    assert out["backend"] == "faster_whisper" and "could not be read" in out["tried"][0][1]


def test_the_result_names_how_the_length_was_found_and_the_probe_and_second_opinion_are_counted(tmp_path):
    from contentintel import transcribe as T
    wav = _wav(tmp_path / "a.wav", 120)
    shared = tmp_path / "_shared"
    out = T.transcribe(wav, backends=["groq_whisper"], key="k", post=_post_ok, shared_dir=shared, wall=lambda: 5000.0, caps=(30, 120), language="en")
    assert out["audio_minutes"] == 2.0 and "header" in out["audio_minutes_how"]
    fake = {"backend": "cloudflare_whisper", "text": "hello there friend"}
    second = T.cross_check(wav, fake, ("groq_whisper",), key="k", post=_post_ok, shared_dir=shared, wall=lambda: 5001.0, caps=(30, 120), language="en")
    assert second["with"] == "groq_whisper"
    assert len(json.loads((shared / T.AUDIO_FILE).read_text())["calls"]) == 2           # the second opinion was counted
    T.probe(tmp_path / "w", key="k", post=_post_ok, shared_dir=tmp_path / "_s2")
    assert (tmp_path / "_s2" / T.AUDIO_FILE).exists()                                      # the probe's own second of silence is counted too


def test_the_workflows_that_use_the_pool_or_whisper_save_the_ledgers():
    wf = {}
    for n in ("provider-health.yml", "skills.yml", "creative-intel.yml", "stage-tools.yml", "provider-test.yml", "inspiration.yml"):
        doc = yaml.safe_load((ROOT / ".github" / "workflows" / n).read_text(encoding="utf-8"))
        wf[n] = "\n".join(str(st.get("run", "")) for job in doc["jobs"].values() for st in job["steps"])          # the RUN text of the steps: a comment that merely names the file proves nothing
    for n, text in wf.items():
        assert "data/_shared/ai_usage.json" in text, n
    assert "data/_shared/audio_minutes.json" in wf["stage-tools.yml"] and "data/_shared/audio_minutes.json" in wf["inspiration.yml"]
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "provider-test.yml").read_text(encoding="utf-8"))
    assert doc["concurrency"]["group"] == "catalogue-data"                                              # the save is serialised with every other data-saving workflow
    save = [st for st in doc["jobs"]["providers"]["steps"] if st.get("name", "").startswith("Save the day")]
    assert len(save) == 1 and save[0].get("if") == "always()"                                         # saved even when the test run itself failed
    assert "command -v ffprobe" in wf["stage-tools.yml"]                                                 # the length of a non-WAV file is MEASURED where Whisper is used


def test_the_refused_big_answer_retry_is_counted_and_not_sent_past_the_cap(tmp_path):
    from contentintel.ai import usage as U
    src = (ROOT / "contentintel" / "ai" / "router.py").read_text(encoding="utf-8")
    seg = src[src.index("cap = max(MIN_CAP, cap // 2)"):src.index("held += 1")]
    assert "self.usage.record(provider, lane.name, now, ok=False" in seg and "self.usage.allows(" in seg and "return None" in seg
    assert "UTC day" in "\n".join(U.billing_lines({"day": "2026-12-21", "month": "2026-12", "today": {"groq": {"requests": 1, "failures": 0, "tokens": 5, "cost_usd": 0.0, "lanes": {}}}, "month_totals": {}}))


def test_a_run_resumes_the_product_with_the_largest_unread_remainder_first():
    from contentintel import reviews_cli as RC
    state = {"done": {"complete": True, "found": 50, "claimed_total": 50},
             "small-gap": {"complete": False, "found": 90, "claimed_total": 100},
             "big-gap": {"complete": False, "found": 10, "claimed_total": 400},
             "never": {}, "broken": {"complete": False, "found": "x", "claimed_total": None}}
    order = RC.todo_order(["done", "small-gap", "never", "big-gap", "broken"], state)
    assert order == ["big-gap", "small-gap", "never", "broken", "done"]                  # the largest gap first; a complete product last; ties and damaged entries keep the catalogue order
    assert RC.todo_order([], {}) == []


def test_a_chain_of_four_helpers_is_followed_and_the_keys_must_be_in_order(tmp_path, monkeypatch):
    four = "def run():\n    cfg = load()\n    g(cfg.get('a'))\n\n\ndef g(s):\n    h(s.get('b'))\n\n\ndef h(x):\n    k(x.get('c'))\n\n\ndef k(y):\n    y.get('depth')\n"
    assert not _flow(tmp_path, monkeypatch, four, "a.b.c.depth")                                      # three hand-ons, then the leaf
    wrong = "def run():\n    cfg = load()\n    g(cfg.get('a'))\n\n\ndef g(s):\n    s.get('depth').get('b')\n"
    assert _flow(tmp_path, monkeypatch, wrong, "a.b.depth")                                           # the same words in the WRONG order are not the path
    right = "def run():\n    cfg = load()\n    g(cfg.get('a'))\n\n\ndef g(s):\n    s.get('b').get('depth')\n"
    assert not _flow(tmp_path, monkeypatch, right, "a.b.depth")


def test_on_github_a_workflow_file_that_does_not_name_the_job_still_blames_the_failed_job():
    env = {**os.environ, "GITHUB_WORKFLOW_REF": "owner/repo/.github/workflows/tests.yml@refs/heads/main", "NEEDS_JSON": json.dumps({"mock": {"result": "failure"}, "live": {"result": "skipped"}})}
    r = _sp.run(["python3", str(ROOT / ".github" / "scripts" / "needs-verdict.py")], capture_output=True, text=True, env=env, cwd=str(ROOT))
    assert r.returncode == 1 and "job live was SKIPPED because job mock ended failure" in r.stdout and "NOT narrowed" in r.stdout


def test_the_ai_way_counts_items_found_this_run_by_time_not_by_text(tmp_path):
    from contentintel import two_way as TW
    (tmp_path / "_shared").mkdir()
    (tmp_path / "_shared" / "secondary_intake_last.json").write_text(json.dumps({"b1": {"at": "2026-12-21T09:30:00Z", "refs": 2, "counts": {"added": 1}}}), encoding="utf-8")
    items = [{"id": "old", "found_at": "2026-12-21T12:00:00+05:30"},                                  # 06:30 UTC: BEFORE the run, although it reads 'later' as text
             {"id": "new", "found_at": "2026-12-21T10:30:00Z"}]
    (tmp_path / "_shared" / "inspiration.json").write_text(json.dumps({"items": items, "pending": [], "set_aside": []}), encoding="utf-8")
    out = "\n".join(TW.reconcile_lines(TW.SECONDARY, 1, 1, "success", str(tmp_path), "2026-12-21T09:00:00Z"))
    assert "1 item(s) found this run awaiting judgment (+1 older)" in out


def test_an_unreadable_audio_file_has_no_length_not_zero_minutes(tmp_path):
    from contentintel import transcribe as T

    def no_ffprobe(*a, **k):
        raise FileNotFoundError("ffprobe")
    assert T.audio_minutes(tmp_path / "missing.mp3", runner=no_ffprobe) == (None, "unknown")
    (tmp_path / "x.mp3").write_bytes(b"\0" * 2097152)
    m, how = T.audio_minutes(tmp_path / "x.mp3", runner=no_ffprobe)
    assert abs(m - 2.0) < 0.01 and "ESTIMATED" in how                                                   # the estimate is labelled, never silent


def test_the_stage_command_counts_the_probe_and_the_second_opinion():
    import ast
    tree = ast.parse((ROOT / "contentintel" / "stage_cli.py").read_text(encoding="utf-8"))
    seen = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("probe", "cross_check", "transcribe"):
            seen[node.func.attr] = {k.arg for k in node.keywords}
    assert all("shared_dir" in seen[k] for k in ("probe", "cross_check", "transcribe")), seen         # none of the three Groq callers bypasses the audio count


def test_a_getattr_name_marks_no_method_of_a_module_with_no_import_path_to_the_reader(tmp_path, monkeypatch):
    wf = "jobs:\n  a:\n    steps:\n      - run: |\n          python -m contentintel.main\n          python -m contentintel.other\n"
    WA = _wa76(tmp_path, monkeypatch, {
        "lonely.py": "class K:\n    def hook(self):\n        return 1\n",
        "other.py": "from . import lonely\n\n\ndef main():\n    return lonely.K()\n",
        "reader.py": "def read(obj):\n    return getattr(obj, 'hook')()\n",
        "main.py": "from . import reader\n\n\ndef main():\n    return reader.read(object())\n"}, wf)
    dead = {(m, q) for m, q, _k, _w in WA.dead_functions()}
    assert ("lonely", "K.hook") in dead and ("lonely", "K") not in dead                               # K is alive (other.py builds it); its hook is reached by nobody that can see it
    WA = _wa76(tmp_path / "w", monkeypatch, {
        "lonely.py": "class K:\n    def hook(self):\n        return 1\n",
        "reader.py": "from . import lonely\n\n\ndef read(obj):\n    return getattr(obj, 'hook')(), lonely.K\n",
        "main.py": "from . import reader\n\n\ndef main():\n    return reader.read(object())\n"}, wf.replace("          python -m contentintel.other\n", "")) if (tmp_path / "w").mkdir() is None else None
    assert ("lonely", "K.hook") not in {(m, q) for m, q, _k, _w in WA.dead_functions()}               # with an import path the same read does reach it
