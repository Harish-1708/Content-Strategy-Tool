"""AUDIT-FIX group B2: tests of the audit fixes C02, C11, C17, C16, L05, C20, S02, L06, L01 and C15 (synthetic data only: no network, gspread is the in-memory fake)."""
import io
import math
import random
import subprocess
import sys
import types
from pathlib import Path

import pytest

from contentintel import brief as BR
from contentintel import canon as C
from contentintel import dupgate as DG
from contentintel import ideabank as IB
from contentintel import reviews as RV
from contentintel import sheets
from contentintel import store as ST

import test_brief as TB
import test_verify_claims as TV
from fake_sheets import FakeSpreadsheet

ROOT = Path(__file__).resolve().parent.parent


# ---- C02: the picture hash -------------------------------------------------------------------------------------------------------------

def _png_of(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _pictures():
    from PIL import Image
    rng = random.Random(5)
    out = {}
    noise = Image.new("RGB", (90, 70))
    noise.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(90 * 70)])
    out["noise"] = noise
    grad = Image.new("L", (64, 64))
    grad.putdata([int(255 * x / 63) for y in range(64) for x in range(64)])
    out["gradient"] = grad
    vgrad = Image.new("L", (64, 64))
    vgrad.putdata([int(255 * y / 63) for y in range(64) for x in range(64)])
    out["vertical gradient"] = vgrad
    for s in (4, 8, 15):
        chk = Image.new("L", (64, 64))
        chk.putdata([((x // s + y // s) % 2) * 255 for y in range(64) for x in range(64)])
        out[f"checker {s}"] = chk
    circle = Image.new("L", (64, 64))
    circle.putdata([255 if (x - 32) ** 2 + (y - 32) ** 2 < 25 * 25 else 0 for y in range(64) for x in range(64)])
    out["circle"] = circle
    out["flat"] = Image.new("L", (64, 64), 128)
    return out


class _Arr:
    """Just enough of a numpy array for dupgate.phash's fast path, with plain floats. Its matrix product adds the products in four SIMD lanes, as a BLAS library does: the result can differ from the plain
    path in the last bits, which is exactly what must never change a hash."""

    def __init__(self, rows):
        self.rows = rows                                                   # a list of lists (2-D) or a flat list (1-D)

    @property
    def two_d(self):
        return bool(self.rows) and isinstance(self.rows[0], list)

    def reshape(self, n, m):
        return _Arr([list(self.rows[i * m:(i + 1) * m]) for i in range(n)])

    def __getitem__(self, idx):
        if not self.two_d:                                                  # k[None, :] and k[:, None]
            return _Arr([list(self.rows)]) if idx[0] is None else _Arr([[x] for x in self.rows])
        rs, cs = idx
        return _Arr([row[cs] for row in self.rows[rs]])

    def _shape(self):
        return len(self.rows), len(self.rows[0])

    def _bin(self, other, op, swap=False):
        a, b = (other, self) if swap else (self, other)
        get = lambda v, i, j: v if not isinstance(v, _Arr) else v.rows[i if len(v.rows) > 1 else 0][j if len(v.rows[0]) > 1 else 0]          # noqa: E731
        shapes = [v._shape() for v in (a, b) if isinstance(v, _Arr)]
        n, m = max(s[0] for s in shapes), max(s[1] for s in shapes)
        return _Arr([[op(get(a, i, j), get(b, i, j)) for j in range(m)] for i in range(n)])

    __add__ = lambda s, o: s._bin(o, lambda x, y: x + y)                    # noqa: E731
    __radd__ = lambda s, o: s._bin(o, lambda x, y: x + y, True)             # noqa: E731
    __mul__ = lambda s, o: s._bin(o, lambda x, y: x * y)                    # noqa: E731
    __rmul__ = lambda s, o: s._bin(o, lambda x, y: x * y, True)             # noqa: E731
    __truediv__ = lambda s, o: s._bin(o, lambda x, y: x / y)                # noqa: E731

    @property
    def T(self):
        return _Arr([list(c) for c in zip(*self.rows)])

    def __matmul__(self, other):
        def dot(row, col):                                                  # four running sums, one per SIMD lane, added at the end: how an AVX2 BLAS adds a dot product
            lanes = [0.0, 0.0, 0.0, 0.0]
            for i, (a, b) in enumerate(zip(row, col)):
                lanes[i % 4] += a * b
            return sum(lanes)
        cols = list(zip(*other.rows))
        return _Arr([[dot(row, col) for col in cols] for row in self.rows])

    def __iter__(self):
        return iter(self.rows)


def _fake_numpy():
    np = types.ModuleType("numpy")
    np.pi = math.pi
    np.asarray = lambda px, dtype=float: _Arr([dtype(x) for x in px])
    np.arange = lambda n: _Arr(list(range(n)))
    np.cos = lambda a: _Arr([[math.cos(x) for x in row] for row in a.rows])
    return np


def test_a_valid_png_never_gets_an_empty_hash(monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)                         # numpy is in no requirements file: the plain path must hash every picture
    for name, img in _pictures().items():
        h = DG.phash_bytes(_png_of(img))
        assert len(h) == 16 and int(h, 16) >= 0, name


def test_the_numpy_path_and_the_plain_path_give_the_same_hash_bit_for_bit(monkeypatch):
    pics = {name: _png_of(img) for name, img in _pictures().items()}
    monkeypatch.setitem(sys.modules, "numpy", None)
    plain = {name: DG.phash_bytes(data) for name, data in pics.items()}
    monkeypatch.setitem(sys.modules, "numpy", _fake_numpy())
    fast = {name: DG.phash_bytes(data) for name, data in pics.items()}
    assert all(len(h) == 16 for h in fast.values())
    assert fast == plain                                                    # gradients, checkerboards and flat colour have coefficients that are mathematically equal: summation order must not flip a bit


def test_a_picture_that_cannot_be_read_says_why_once(capsys):
    DG._NO_HASH_SAID.clear()
    assert DG.phash_bytes(b"not a picture") == "" and DG.phash_bytes(b"still not a picture") == ""
    out = capsys.readouterr().out
    assert out.count("picture hash: no hash for a picture (") == 1 and "the picture duplicate layer skips it" in out


def test_the_two_follow_up_70_picture_tests_pass_with_numpy_blocked():
    code = ("import sys; sys.modules['numpy'] = None; import pytest; "
            "sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider', "
            "'tests/test_followup70.py::test_save_assets_hashes_pictures_and_sends_a_twin_to_the_judge', "
            "'tests/test_followup70.py::test_a_picture_twin_never_removes_without_the_judge']))")
    got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert got.returncode == 0 and "2 passed" in got.stdout, got.stdout[-2000:] + got.stderr[-2000:]


@pytest.fixture
def store(tmp_path, swov):
    s = ST.Store(tmp_path / "data")
    TB.baselined(swov, s, "swoveralls_full_72.json", 72)
    return s


@pytest.fixture
def ruleset():
    return TB.RU.load_ruleset(TB.BRIEFS_DIR / "swoveralls-new-audience" / "rules.yaml")


@pytest.fixture
def usable(monkeypatch):
    monkeypatch.setattr(BR, "catalogue_state", lambda slug, store, now: {"usable": True, "reasons": []})


# ---- C11: 'ready' only on a reviewer pass and with core fields the model wrote --------------------------------------------------------------

def test_ready_blockers_names_a_missing_pass_and_core_fields_copied_from_the_ask():
    model = {"objective": "Win gift orders", "audience": "adults buying for dad", "key_message": "Comfort he will wear"}
    assert BR.ready_blockers({"verdict": "pass"}, model) == []
    assert BR.ready_blockers({"verdict": "revise"}, model) == []            # a revise verdict already makes it 'needs review' on its own
    for verdict in ("unclear", "unavailable", None):
        why = BR.ready_blockers({"verdict": verdict} if verdict else {}, model)
        assert len(why) == 1 and why[0].startswith("reviewer did not answer"), verdict
    copied = dict(model, audience="[written by the tool from the ask] The people the ask is aimed at: x", key_message="  [written by the tool from the ask] The one idea the ask names: x")
    why = BR.ready_blockers({"verdict": "pass"}, copied)
    assert why == ["core fields written by the tool from the ask (audience, key_message): a person or a revision must write them"]
    assert BR.ready_blockers({"verdict": "unclear"}, copied, need_pass=False, need_model_fields=False) == []          # both owner switches off: the old behaviour
    assert BR._ready_switches() == (True, True)                             # both switches are ON in quality.yaml


def test_an_unclear_reviewer_keeps_the_brief_needing_review_with_the_reason(store, ruleset, usable, swov):
    unclear = TB.make(store, swov, ruleset, {"claude-sonnet-5-5": TB.claude_with(TB.good_brief(), {"verdict": "maybe", "problems": []})})
    assert unclear["review"]["verdict"] == "unclear" and unclear["status"] == "needs review"
    assert any(n.startswith("not ready: reviewer did not answer (verdict 'unclear'") for n in unclear["notes"])
    assert "because of reviewer did not answer" in BR.checks_text(unclear)


def test_core_fields_written_from_the_ask_keep_the_brief_needing_review_and_the_text_stays(store, ruleset, usable, swov):
    copied = TB.good_brief(audience="[written by the tool from the ask] The people the ask is aimed at: Father's Day gifting")
    rec = TB.make(store, swov, ruleset, {"claude-sonnet-5-5": TB.claude_with(copied, {"verdict": "pass", "problems": [], "checklist": {}})})
    assert rec["review"]["verdict"] == "pass" and rec["status"] == "needs review"
    assert rec["content"]["audience"].startswith("[written by the tool from the ask]")
    assert any(n.startswith("not ready: core fields written by the tool from the ask (audience)") for n in rec["notes"])
    last = store.read_extra("swoveralls", "last_brief")
    assert last["id"] == rec["id"] and last["status"] == "needs review"


# ---- C17: the claims hold covers every field the gate reads, and a licence without guidelines -----------------------------------------------

class _Reg:
    """A ledger whose gate flags any sentence with 'award' as matching an UNVERIFIED claim."""

    def gate(self, text):
        import re
        found = [{"sentence": s, "result": "NEEDS_REVIEW", "claim": "claim-0001", "why": "the ledger says unverified: Awards"} for s in re.split(r"(?<=[.!?])\s+", text) if "award" in s.lower()]
        return {"verdict": "NEEDS_REVIEW" if found else "OK", "findings": found}


def test_an_unverified_claim_is_held_out_of_every_field_creators_read():
    brief = {"title": "Award winning overalls", "objective": "Sell more. We won an award.", "audience": "dads", "key_message": "Soft", "tone": "warm", "notes_for_creators": "",
             "concepts": [{"name": "n", "hook": "h", "script": "s", "cta": "c", "visual_direction": "Show the award trophy. Then the zip.", "angle": "An award story.", "tests": "t", "never": ["never mention the award"]}]}
    notes = BR.hold_unverified_claims(brief, _Reg())
    c = brief["concepts"][0]
    assert c["visual_direction"] == "Then the zip." and c["angle"] == ""
    assert brief["objective"] == "Sell more." and brief["title"].startswith("[claim held for the owner")
    assert c["never"] == ["never mention the award"]                       # a Don'ts line forbids: it is not held
    wheres = {h["where"] for h in brief["held_claims"]}
    assert {"title", "objective", "concept n visual_direction", "concept n angle"} <= wheres and len(notes) == len(brief["held_claims"])


def test_a_licensed_claim_whose_guidelines_were_not_received_is_held_until_confirmed():
    claims = [{"text": "As seen on Shark Tank", "status": "licensed", "guidelines": "pending"}, {"text": "Made in USA", "status": "approved", "guidelines": "received"}, {"text": "Old line", "status": "expired"}]
    assert BR.licence_pending_claims(claims) == ["As seen on Shark Tank"]
    brief = {"title": "Robes", "objective": "o", "audience": "a", "key_message": "k", "tone": "t", "notes_for_creators": "As seen on Shark Tank! Keep it real.",
             "concepts": [{"name": "n", "hook": "As seen on shark tank, the robe.", "script": "Open the box.\nAs Seen On Shark Tank and loved.", "cta": "c", "visual_direction": "v", "angle": "", "tests": ""}]}
    notes = BR.hold_unverified_claims(brief, None, True, pending=BR.licence_pending_claims(claims))
    c = brief["concepts"][0]
    assert brief["notes_for_creators"] == "Keep it real." and c["script"] == "Open the box." and "shark tank" not in c["hook"].lower()
    assert all("usage guidelines have not been received" in h["why"] for h in brief["held_claims"]) and len(notes) == 3
    assert all("records the guidelines" in n for n in notes)
    assert BR.hold_unverified_claims({"title": "As seen on Shark Tank"}, None, False, pending=["As seen on Shark Tank"]) == []          # the owner switch still turns the hold off


# ---- C16: one tool source is 'verified (tool, single source)', a risky source alone needs the owner -------------------------------------------

def test_one_low_risk_source_gives_the_tool_status_the_gate_allows_and_the_owner_can_tick(tmp_path):
    reg = TV.seeded(tmp_path)
    cid = TV.claim_id(reg, "Awards")
    reg.record_evidence(cid, [TV.ev("body.org", TV.QUOTE_B, risk="low", medium="interview")], [], "verified", TV.AT)
    claim = reg.state()["claims"][cid]
    assert claim["status"] == C.TOOL_VERIFIED == "verified (tool, single source)" and claim["reason"].startswith("VERIFIED FROM ONE SOURCE (spot-check it)")
    gate = reg.gate("Swoveralls won several awards for its design.")
    assert gate["verdict"] != "BLOCKED" and not any(f["claim"] == cid for f in gate["findings"])
    assert [r for r in reg.claim_rows()[1:] if r[0] == cid][0][3] == C.TOOL_VERIFIED                     # the Claims tab shows it for the owner's tick
    with pytest.raises(C.CanonError):
        reg.set_claim_status(cid, C.TOOL_VERIFIED, C.TOOL, TV.AT)                                         # only the evidence fold writes it
    reg.set_claim_status(cid, "verified", C.OWNER, TV.AT)
    assert reg.state()["claims"][cid]["status"] == "verified"


def test_a_claim_the_tool_verified_from_one_source_counts_as_given_to_the_model(tmp_path):
    """UPDATE 127 (v74): foundation._claims_unmatched takes the tool's one-source status as a claim the model may rely on (it is trusted, listed for the owner's tick); an unverified one is still unmatched."""
    from contentintel import foundation as FD
    reg = TV.seeded(tmp_path)
    cid = TV.claim_id(reg, "Awards")
    text = reg.state()["claims"][cid]["text"]
    assert FD._claims_unmatched([text], reg, "") == [text[:120]]                                        # still unverified: not given to the model
    reg.record_evidence(cid, [TV.ev("body.org", TV.QUOTE_B, risk="low", medium="interview")], [], "verified", TV.AT)
    assert reg.state()["claims"][cid]["status"] == C.TOOL_VERIFIED
    assert FD._claims_unmatched([text], reg, "") == []


def test_a_claim_only_a_risky_source_supports_stays_with_the_owner_and_the_check_says_so(tmp_path):
    reg = TV.seeded(tmp_path)
    cid = TV.claim_id(reg, "Awards")
    url = "https://brand.example.com/about"
    done, report = TV.run(reg, TV.Judge({"Probe Design Award": TV.supports(TV.QUOTE_A, True, "high", "page")}), [url], {url: TV.page(TV.QUOTE_A)})
    claim = reg.state()["claims"][cid]
    assert claim["status"] == "unverified" and claim["needs_owner"] is True and "only the owner can verify it" in claim["reason"]
    assert report["outcomes"][cid] == "unverified" and any("left for the owner to verify" in n for n in report["notes"])
    assert any(f["claim"] == cid and f["result"] == "NEEDS_REVIEW" for f in reg.gate("Swoveralls won several awards for its design.")["findings"])
    reg2 = TV.seeded(tmp_path / "two")
    c2 = TV.claim_id(reg2, "Awards")
    reg2.record_evidence(c2, [TV.ev("a.com"), TV.ev("b.org", TV.QUOTE_B, risk="high")], [], "verified", TV.AT)
    assert reg2.state()["claims"][c2]["status"] == "verified"                                         # two sources, one of them low risk: verified as before


def test_the_brief_lists_tool_verified_claims_to_spot_check_and_a_section_check_counts_them(tmp_path):
    reg = TV.seeded(tmp_path)
    cid = TV.claim_id(reg, "Awards")
    reg.record_evidence(cid, [TV.ev("body.org", TV.QUOTE_B)], [], "verified", TV.AT)
    _reg, block, notes = BR.canon_layer(SimpleStore(tmp_path / "data"), "swoveralls")
    assert any(n.startswith("claims to spot-check (1; verified by the tool from ONE source") and cid in n for n in notes)
    assert "MAY STATE AS FACT (verified):\n- Awards" in block
    reg3 = TV.seeded(tmp_path / "three")
    c3 = TV.claim_id(reg3, "Awards")
    url = "https://news.example.org/a"
    done, report = TV.run(reg3, TV.Judge({"Probe Design Award": TV.supports(TV.QUOTE_A)}), [url], {url: TV.page(TV.QUOTE_A)})
    assert done == [c3] and reg3.state()["claims"][c3]["status"] == C.TOOL_VERIFIED and report["outcomes"][c3] == "verified"
    again, _ = TV.run(reg3, TV.Judge({"Probe Design Award": TV.supports(TV.QUOTE_A)}), [url], {url: TV.page(TV.QUOTE_A)})
    assert again == []                                                                                  # already verified by the tool: not checked again


class SimpleStore:
    def __init__(self, data_dir):
        self.data_dir = data_dir


# ---- L05: last_brief only after the brief record is saved -------------------------------------------------------------------------------------

def test_a_failed_brief_save_leaves_no_last_brief_pointing_at_it(store, ruleset, usable, swov, monkeypatch):
    def broken(slug, record, docx=None):
        raise OSError("disk full")
    monkeypatch.setattr(store, "write_brief", broken)
    with pytest.raises(OSError):
        TB.make(store, swov, ruleset, {"claude-sonnet-5-5": TB.claude_with(TB.good_brief(), {"verdict": "pass", "problems": [], "checklist": {}})})
    assert store.read_extra("swoveralls", "last_brief") is None


# ---- C20: an unreadable Idea Bank is never read as empty -----------------------------------------------------------------------------------------

def test_an_unreadable_idea_bank_stops_the_run_and_is_never_overwritten(tmp_path, capsys):
    s = ST.Store(tmp_path / "data")
    s.write_ideabank("swoveralls", {"next": 3, "items": {"IB-0001": {"title": "a"}, "IB-0002": {"title": "b"}}})
    path = tmp_path / "data" / "swoveralls" / "ideabank" / "items.json"
    damaged = path.read_text(encoding="utf-8").replace("{", "<<<<<<< HEAD\n{", 1)
    path.write_text(damaged, encoding="utf-8")
    with pytest.raises(ST.StoreError, match="cannot be read as JSON .* NOT treated as empty"):
        s.read_ideabank("swoveralls")
    assert path.read_text(encoding="utf-8") == damaged
    (tmp_path / "data" / "swoveralls" / "extras").mkdir(parents=True)
    (tmp_path / "data" / "swoveralls" / "extras" / "voice.json").write_text("{oops", encoding="utf-8")
    assert s.read_extra("swoveralls", "voice") is None
    (tmp_path / "data" / "swoveralls" / "briefs").mkdir(parents=True)
    (tmp_path / "data" / "swoveralls" / "briefs" / "BR-0001.json").write_text("{oops", encoding="utf-8")
    assert s.list_briefs("swoveralls") == []
    out = capsys.readouterr().out
    assert "warning: data/swoveralls/extras/voice.json cannot be read as JSON" in out and "warning: brief file BR-0001.json of swoveralls cannot be read as JSON" in out


# ---- S02: a renamed Decision header is still the Decision column -----------------------------------------------------------------------------------

def test_a_decision_header_with_a_hint_is_still_read():
    sp = FakeSpreadsheet("s", blank_tab=False)
    ws = sp.add_worksheet("Idea Bank", 20, 6)
    ws.update([["idea_id", "title", "Decision (Use/Maybe/Skip)", "Notes"], ["IB-0001", "t", "Use", "go"], ["IB-0002", "t", "skip", ""]], range_name="A1")
    got = IB.read_decisions(ws)
    assert got["IB-0001"] == {"decision": "use", "notes": "go"} and got["IB-0002"]["decision"] == "skip"


# ---- L06: the wrong-brand voice guard never fails silently -----------------------------------------------------------------------------------------

def test_a_voice_guard_error_is_said(tmp_path, monkeypatch, capsys):
    from contentintel import brand_guard as BG
    s = ST.Store(tmp_path / "data")
    s.write_extra("swoveralls", "voice", {"items": [{"text": "straps slip"}]})

    def boom(slug, data):
        raise RuntimeError("guard broke")
    monkeypatch.setattr(BG, "quarantine_voice", boom)
    got = IB._voice_of(s, types.SimpleNamespace(slug="swoveralls"))
    assert got == {"items": [{"text": "straps slip"}]}                      # the guard still never stops the bank
    assert "swoveralls: note: the wrong-brand voice guard could not run (RuntimeError: guard broke)" in capsys.readouterr().out


# ---- L01: a quote is compared squashed on both sides, and an empty one is never verbatim ------------------------------------------------------------

def test_a_quote_is_matched_squashed_against_the_title_and_an_empty_one_is_refused():
    reviews = [{"id": "R-1", "body": "Love them.", "title": "Best \u2019overalls\u2019   ever", "reviewer": "a", "date": "", "rating": 5}]
    ok = {"concepts": [{"name": "n", "quote": {"text": "Best 'overalls' ever", "review_id": "R-1"}}]}
    assert RV.check_quotes(ok, reviews) == []
    empty = {"concepts": [{"name": "n", "quote": {"text": '" . "', "review_id": "R-1"}}]}
    assert [f["rule"] for f in RV.check_quotes(empty, reviews)] == ["quote_not_verbatim"]


# ---- C15: Sheets rows are found again by key just before a delete or a write ------------------------------------------------------------------------

class _EditDuringWait:
    """The pacer's wait is the long part of the window between the read and the write: a person edits the sheet during the FIRST wait."""

    def __init__(self, edit):
        self.edit, self.done = edit, False

    def wait(self):
        if not self.done:
            self.done = True
            self.edit()

    def spent(self):
        pass


def _tab(keys, extra=None):
    sp = FakeSpreadsheet("s", blank_tab=False)
    ws = sp.add_worksheet("Idea Bank", 1000, 26)
    ws.update([["idea_id", "Decision", "Notes"]] + [[k, "", ""] for k in keys], range_name="A1")
    for (row, col), value in (extra or {}).items():
        ws._put(row, col, value)
    return sp, ws


def test_a_row_inserted_or_a_decision_typed_before_the_delete_never_loses_the_wrong_row(monkeypatch):
    keys = [f"IB-{n:04d}" for n in range(1, 7)]
    sp, ws = _tab(keys)

    def person_edits():
        rows = ws.get_all_values()
        ws.cells = {}
        ws.update([rows[0], ["IB-0099", "Use", "a person's new row"]] + rows[1:], range_name="A1")        # a row inserted at the top: every row number below moves by one
        ws._put(4, 2, "Use")                                                                             # and a Decision typed on IB-0002 (now row 4)
    monkeypatch.setattr(sheets, "_PACER", _EditDuringWait(person_edits))
    deleted, kept = sheets._prune_rows(sp, ws, "idea_id", {"IB-0001", "IB-0002", "IB-0005"})
    left = [r[0] for r in ws.get_all_values()[1:]]
    assert left == ["IB-0099", "IB-0002", "IB-0003", "IB-0004", "IB-0006"] and (deleted, kept) == (2, 1)


def test_tool_cells_land_on_the_right_idea_after_a_person_sorts_the_tab(monkeypatch):
    sp = FakeSpreadsheet("s", blank_tab=False)
    ws = sp.add_worksheet("T", 100, 10)
    ws.update([["id", "v", "Decision"], ["a", "1", "Use"], ["b", "2", ""], ["c", "3", "Skip"]], range_name="A1")

    def person_sorts():
        ws.update([["c", "3", "Skip"], ["b", "2", ""], ["a", "1", "Use"]], range_name="A2")
    monkeypatch.setattr(sheets, "_PACER", _EditDuringWait(person_sorts))
    report = sheets.SheetReport("x")
    sheets._sync_table(ws, tab="T", columns=["id", "v"], rows_by_key={"a": {"id": "a", "v": "A"}, "b": {"id": "b", "v": "2"}, "c": {"id": "c", "v": "C"}}, key_col="id", report=report, dry_run=False)
    rows = {r[0]: r for r in ws.get_all_values()[1:]}
    assert rows["a"][1:] == ["A", "Use"] and rows["c"][1:] == ["C", "Skip"] and rows["b"][1] == "2"


def test_a_header_that_changed_before_the_writes_writes_no_cell(monkeypatch):
    sp = FakeSpreadsheet("s", blank_tab=False)
    ws = sp.add_worksheet("T", 100, 10)
    ws.update([["id", "v"], ["a", "1"]], range_name="A1")
    monkeypatch.setattr(sheets, "_PACER", _EditDuringWait(lambda: ws.update([["v", "id"], ["1", "a"]], range_name="A1")))
    report = sheets.SheetReport("x")
    sheets._sync_table(ws, tab="T", columns=["id", "v"], rows_by_key={"a": {"id": "a", "v": "X"}}, key_col="id", report=report, dry_run=False)
    assert ws.get_all_values() == [["v", "id"], ["1", "a"]] and any("the header changed while the sheet update ran" in n for n in report.notes)


def test_an_unchanged_tab_is_written_exactly_as_before():
    sp = FakeSpreadsheet("s", blank_tab=False)
    ws = sp.add_worksheet("T", 100, 10)
    ws.update([["id", "v"], ["a", "1"], ["a", "dup"], ["b", "2"]], range_name="A1")
    report = sheets.SheetReport("x")
    sheets._sync_table(ws, tab="T", columns=["id", "v"], rows_by_key={"a": {"id": "a", "v": "A"}, "b": {"id": "b", "v": "B"}}, key_col="id", report=report, dry_run=False)
    assert ws.get_all_values() == [["id", "v"], ["a", "A"], ["a", "dup"], ["b", "B"]] and report.notes == []          # a duplicated key is written on its first row, as before
    assert report.cells_updated == 2
