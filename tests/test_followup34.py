"""Update 82 (v29, follow-up 30): the fixes of this round, each with the check that would catch it breaking."""
import time

from contentintel import brief as B, voice as V
from contentintel.store import Store


def _record(i):
    return {"id": f"BR-{i:04d}", "ask": "a gift", "framing": {"decision": "unclear", "derived_afterwards": True},
            "content": {"audience": "a", "objective": "o", "concepts": [{"name": "One", "hook": "h", "script": "s", "cta": "c"}]}}


class _Mixed:
    """The first brief answers, the second hangs, the third answers: the run must go on past the hang."""
    def __init__(self):
        self.calls = 0

    def json_task(self, system, user, max_tokens=None):
        self.calls += 1
        if self.calls == 2:
            time.sleep(6)
        return {"framing": {"decision": "buyer", "who": "w", "why": "y", "confidence": 0.8}, "concepts": [{"n": 1, "framing": "buyer", "why": "w"}]}


def test_a_hanging_model_call_is_given_up_the_brief_skipped_and_the_run_goes_on_with_progress_lines(tmp_path, monkeypatch):
    monkeypatch.setitem(B._CLOCK, "step", "re-decide")
    store = Store(tmp_path / "d")
    for i in (1, 2, 3):
        store.write_brief("duderobe", _record(i))
    said = []
    start = time.monotonic()
    out = B.redecide_stored(store, "duderobe", "Brand", _Mixed(), per_call=1, total=60, say=said.append)
    assert time.monotonic() - start < 5.5
    assert [o[1] for o in out] == ["buyer", None, "buyer"] and "given up after" in out[1][2] and "Why: attempt 1" in out[1][2]
    text = "\n".join(said)
    assert "3 saved brief(s) still carry a code-derived or missing framing" in text and "BR-0002: asking the model for its framing (2 of 3" in text
    assert "framing re-decide done: 2 decided, 1 not answered, 0 not reached" in text
    saved = {r["id"]: r["framing"]["decision"] for r in store.list_briefs("duderobe")}
    assert saved == {"BR-0001": "buyer", "BR-0002": "unclear", "BR-0003": "buyer"}


def test_the_redecide_pass_stops_at_its_time_budget_and_says_what_it_left(tmp_path):
    store = Store(tmp_path / "d")
    for i in range(1, 5):
        store.write_brief("duderobe", _record(i))
    said = []
    out = B.redecide_stored(store, "duderobe", "Brand", _Mixed(), per_call=1, total=0, say=said.append)
    assert out == [] and any("stopped: 4 brief(s) left for the next run" in s for s in said)
    said.clear()
    B.redecide_stored(store, "duderobe", "Brand", _Mixed(), limit=1, per_call=5, total=60, say=said.append)
    assert any("stopped: 3 brief(s) left" in s and "the call limit" in s for s in said)


LATEST = {"products": {"1": {"title": "The Pants", "family": "The Pants", "category": "bottoms"}, "2": {"title": "The Shorts", "family": "The Shorts", "category": "bottoms"},
                       "3": {"title": "The DudeRobe", "family": "The DudeRobe", "category": "robes"}}}


class _Terms:
    def json_task(self, system, user, max_tokens=None):
        assert "Label: bottoms" in user and "The Pants" in user
        return {"terms": ["lounge pants", "pajama shorts", "bottoms"]}


def test_the_monitor_drops_items_found_under_a_generic_label_corrects_the_terms_and_says_so():
    voice = {"items": [{"topic": "bottoms", "title": "movie"}] * 3 + [{"topic": "dude robe", "title": "robe talk"}],
             "seed_topics": ["One of my favorite comedy movies Bottoms In Bottoms", "soft robes for dads"]}
    out, lines = V.monitor(voice, LATEST, lambda: _Terms())
    assert [i["topic"] for i in out["items"]] == ["dude robe"]
    assert out["corrected_terms"] == ["lounge pants", "pajama shorts"] and out["seed_topics"] == ["soft robes for dads"]
    text = "\n".join(lines)
    assert "got 3 stored item(s) found under the generic label 'bottoms'" in text and "dropped 3" in text
    assert "corrected search term(s) for 'bottoms': lounge pants, pajama shorts (from the model, from the brand's own product names)" in text
    assert "1 suggested topic(s) dropped as off-topic" in text and "Bottoms In Bottoms" in text


def test_with_no_model_answer_the_corrected_terms_are_the_brands_own_product_names_and_a_clean_bank_says_so():
    out, lines = V.monitor({"items": [{"topic": "bottoms", "title": "x"}]}, LATEST, lambda: None)
    assert out["corrected_terms"] == ["The Pants", "The Shorts"] and "no usable model answer" in "\n".join(lines)
    clean, said = V.monitor({"items": [{"topic": "dude robe", "title": "x"}], "seed_topics": ["robes"]}, {"products": {"3": LATEST["products"]["3"]}}, None)
    assert len(clean["items"]) == 1 and clean["corrected_terms"] == [] and "nothing to drop" in said[0]


def test_the_monitors_corrected_terms_become_the_next_searches(tmp_path):
    import types
    store = Store(tmp_path / "d")
    store.write_extra("duderobe", "voice", {"items": [], "corrected_terms": ["lounge pants"]})
    brand = types.SimpleNamespace(slug="duderobe", name="DudeRobe")
    assert "lounge pants" in V.topics_for(brand, store, limit=5)


class _Drive:
    """A Drive double: a same-name file from an EARLIER run holds different bytes; a new upload holds what was sent (unless told to corrupt the first copy)."""
    def __init__(self, existing=None, corrupt_first=False):
        self.files, self.n, self.trashed, self.corrupt = dict(existing or {}), 0, [], corrupt_first

    def brand_folder(self, name):
        return "b"

    def ensure_folder(self, parent, name):
        return "f"

    def list_files(self, folder):
        return {name: fid for fid, (name, _d) in self.files.items()}

    def upload(self, folder, name, data, mime):
        self.n += 1
        fid = f"new{self.n}"
        self.files[fid] = (name, b"cut" if (self.corrupt and self.n == 1) else data)
        return fid

    def verify(self, fid, data):
        from contentintel import drive as D
        if self.files[fid][1] != data:
            raise D.DriveMismatch("Drive holds a different file from the one sent")
        return "md5"

    def trash(self, fid):
        self.trashed.append(fid)


def test_a_draft_whose_name_holds_an_earlier_different_render_is_kept_beside_it_not_dropped():
    from contentintel import draft_media as DM
    drive = _Drive({"old1": ("2026-12-12 slideshow_1.mp4", b"earlier render")})
    links, errors = DM.keep_in_drive(drive, "Brand", [{"label": "slideshow 1", "path": "/x/slideshow_1.mp4", "passed": True}], lambda p: b"this render", "2026-12-12T10:00:00Z")
    assert errors == {} and links["slideshow 1"].endswith("/new1/view")
    assert drive.files["old1"][1] == b"earlier render" and drive.files["new1"][0].startswith("2026-12-12 slideshow_1 ") and drive.files["new1"][0].endswith(".mp4")


def test_a_copy_that_arrives_cut_short_is_trashed_and_sent_once_more_before_it_counts_as_lost():
    from contentintel import draft_media as DM
    drive = _Drive(corrupt_first=True)
    links, errors = DM.keep_in_drive(drive, "Brand", [{"label": "s", "path": "/x/s.mp4", "passed": True}], lambda p: b"whole", "2026-12-12T10:00:00Z")
    assert errors == {} and drive.trashed == ["new1"] and links["s"].endswith("/new2/view")
    both = _Drive()
    both.corrupt, both.n = True, 0
    both.upload = lambda folder, name, data, mime: (both.files.__setitem__(f"x{len(both.files)}", (name, b"cut")) or f"x{len(both.files) - 1}")
    links2, errors2 = DM.keep_in_drive(both, "Brand", [{"label": "s", "path": "/x/s.mp4", "passed": True}], lambda p: b"whole", "2026-12-12T10:00:00Z")
    assert links2 == {} and "different file" in errors2["s"]


def test_the_history_file_is_committed_and_two_sides_of_a_conflict_are_both_kept(tmp_path):
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    wf = (root / ".github/workflows/batch3-tools.yml").read_text()
    assert "data/*/extras/openmontage_run_history.jsonl" in wf.split("add_each data/")[1] and "data/*/extras/mpt_manifest_history.jsonl" in wf.split("add_each data/")[1]
    script = (root / ".github/scripts/push-with-retry.sh").read_text()
    snippet = [ln for ln in script.splitlines() if ln.strip().startswith("*.jsonl)")][0].split(") ", 1)[1].split(' "$f"')[0]
    f = tmp_path / "h.jsonl"
    f.write_text('{"run":"a"}\n<<<<<<< HEAD\n{"run":"b"}\n=======\n{"run":"c"}\n>>>>>>> x\n{"run":"a"}\n')
    code = snippet.replace("python3 -c ", "").strip()
    subprocess.run(["python3", "-c", code.strip("'"), str(f)], check=True)
    assert f.read_text().splitlines() == ['{"run":"a"}', '{"run":"b"}', '{"run":"c"}']


def test_a_403_offer_page_switches_routes_logs_each_attempt_and_prints_only_a_verified_offer():
    import urllib.error
    from contentintel import offers as O
    page = "<html><body>" + "<p>Welcome to the shop, our new season is here and everything is made with care for you.</p>" * 8 + "<p>Get 20% off sitewide this week</p></body></html>"

    def refused(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

    def engine(url):
        return page

    r = O.RouteReader(normal=refused, engine=engine, reader=lambda u, k: "never reached", jina_key="k")
    got = O.check("shop.example", "20% off sitewide", http=r, now="t")
    assert got["verified"] and got["offer"] == "20% off sitewide"
    log = [(a["route"], a["ok"]) for a in r.attempts]
    assert log[0] == ("normal read", False) and ("engine chain", True) in log and r.winner == "engine chain"
    assert any("HTTP Error 403" in a["why"] for a in r.attempts) and any("switching" in ln for ln in r.lines())


def test_when_every_route_fails_the_offer_is_blank_and_the_last_way_out_is_named():
    from contentintel import offers as O

    def no(url):
        raise OSError("blocked")

    r = O.RouteReader(normal=no, engine=no, reader=lambda u, k: (_ for _ in ()).throw(O.OfferReadError("not configured: no JINA_API_KEY secret")), jina_key="")
    got = O.check("shop.example", "20% off sitewide", http=r, now="t")
    assert got["offer"] == "" and got["verified"] is False
    assert any(a["route"] == "owner allows the runner" and not a["ok"] for a in r.attempts)
    assert any("not configured" in a["why"] for a in r.attempts if a["route"] == "page reader")


def test_a_check_page_from_a_route_is_not_taken_as_the_shop_and_no_disguised_identity_exists():
    from contentintel import offers as O
    from pathlib import Path
    seen = []
    r = O.RouteReader(normal=lambda u: "<html><title>Just a moment...</title></html>", engine=lambda u: seen.append(u) or ("<p>Get 10% off all orders</p>" + "<p>words words words words words</p>" * 20), reader=lambda u, k: "")
    assert "10% off" in r("https://shop.example/")
    assert r.attempts[0]["ok"] is False and "check page" in r.attempts[0]["why"]
    src = Path(O.__file__).read_text()
    assert src.count("User-Agent") == 2 and "KelsonOfferCheck/1.0" in src and "Chrome/" not in src and "AppleWebKit" not in src


def _tcfg(**kw):
    from contentintel import inspiration as INS
    cfg = dict(INS.DEFAULTS)
    cfg["tune"] = {**INS.DEFAULTS["tune"], **kw}
    return cfg


def test_keep_line_starts_at_half_logs_spread_and_holds_without_evidence():
    from contentintel import inspiration as INS
    line, rec, lines = INS.tune_line(None, _tcfg(), [0.1, 0.3, 0.5, 0.6, 0.8], 0, 0, 2, 5, "t")
    assert line == 0.5 and "old 0.50, new 0.50" in lines[0] and "min 0.10" in lines[0] and "median 0.50" in lines[0] and "kept as it is" in lines[0]
    assert INS.tune_line(None, _tcfg(), [], 0, 0, 0, 0, "t")[2][0].count("none (nothing was scored)") == 1


def test_keep_line_rises_on_regret_lowers_only_without_regret_and_stays_in_bounds():
    from contentintel import inspiration as INS
    up, rec, lines = INS.tune_line({"line": 0.5}, _tcfg(), [0.6], 15, 8, 3, 10, "t")
    assert up == 0.52 and "raised" in lines[0] and rec["regret"] == 0 and rec["survived"] == 0
    capped = INS.tune_line({"line": 0.60}, _tcfg(), [0.6], 5, 20, 3, 10, "t")[0]
    assert capped == 0.60
    down, _r, l2 = INS.tune_line({"line": 0.5}, _tcfg(), [0.6], 25, 0, 1, 20, "t")
    assert down == 0.48 and "lowered" in l2[0]
    floor = INS.tune_line({"line": 0.45}, _tcfg(), [0.6], 25, 0, 1, 20, "t")[0]
    assert floor == 0.45
    assert INS.tune_line({"line": 0.5}, _tcfg(), [0.6], 25, 0, 10, 20, "t")[0] == 0.5          # many kept: no reason to loosen
    assert INS.tune_line({"line": 0.5}, _tcfg(enabled=False), [0.6], 5, 30, 1, 20, "t")[0] == 0.5


def test_the_run_judges_by_the_line_the_earlier_runs_set_and_saves_the_tuning_record():
    from contentintel import inspiration as INS

    class C:
        def json_task(self, *a, **k):
            return {}
    rec, lines = INS.run(_tcfg(), C(), [], [], "2026-12-13", previous={"items": [], "set_aside": [], "tuning": {"line": 0.54, "survived": 3, "regret": 1, "watch": []}})
    assert rec["reject_line"]["reject_below"] == 0.54 and rec["tuning"]["line"] == 0.54 and rec["tuning"]["survived"] == 3
    assert any("keep line (self-tuning" in ln and "old 0.54" in ln for ln in lines)


def test_gemini_is_parked_in_acceptance_not_run_not_a_failure():
    from contentintel import acceptance as A
    assert "deep_research" in A.PARKED and "parked by Harish's decision" in A.PARKED["deep_research"]
    class H:
        def is_paused(self, *a): return None
    p = A.Probe("deep_research", "check", "browser", None, A.PARKED["deep_research"])
    res = A.run_acceptance([p], health=H(), store=None, now="t", version="v", run_id="r")
    assert res[0]["status"] == "skipped" and "parked by Harish's decision" in res[0]["detail"]
    assert "0 failed" in A.format_results(res)


def test_a_sabotage_slice_heading_is_interim_pending_until_it_finishes(tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("run_sabotage_x", Path(__file__).resolve().parent / "sabotage" / "run_sabotage.py")
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent / "sabotage"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    summary = tmp_path / "s.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    mod._slice_pending("3/12", 40, 0)
    assert not summary.exists() or "PENDING" not in summary.read_text()                         # FOLLOW-UP 32 RF8: the interim heading is in the log only
    mod._slice_summary("3/12", 40, 40, True)
    text = summary.read_text()
    assert "40 of 40 deliberate bug(s) caught (FINAL:" in text and "interim 'PENDING' heading" in text and text.count("###") == 1
