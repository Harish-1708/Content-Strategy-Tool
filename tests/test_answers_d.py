"""ANSWERS items 5, 8 and 9 (Harish's answers, 22 Dec 2026).

5  Idea Bank decisions by many markers: a 'Decided by' record (a person's name, or 'AI: <provider/model>'), the decision history, and the high-confidence AI auto-decide that never touches a
   person's Decision or Notes, never decides a row about the brand itself, and never undoes a person's later flip.
8  Canon is dynamic: read live each run, version and history kept, never invented; DudeRobe-style briefs keep needs-review claims held while canon sections wait.
9  Stage 6 learning: public engagement + ad run duration, labelled a resonance proxy, not performance; the Meta Ads Manager CSV import works end to end and never invents spend or conversions.
Behavioural: each test runs the real code on fakes (no Google, no AI provider)."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from gspread.utils import ValueRenderOption

sys.path.insert(0, os.path.dirname(__file__))
from fake_sheets import FakeSpreadsheet  # noqa: E402

from contentintel import idea_decisions as IDS  # noqa: E402
from contentintel import ideabank as IB  # noqa: E402
from contentintel import sheets  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-22T18:00:00Z"
BRAND = SimpleNamespace(slug="swoveralls", name="Swoveralls", domain="swoveralls.com")


# ---- helpers ---------------------------------------------------------------------------------------------------------------------------

def _tab(header, rows):
    sp = FakeSpreadsheet("s1", blank_tab=False)
    ws = sp.add_worksheet("Idea Bank", 200, 40)
    for r, row in enumerate([header] + rows, start=1):
        for c, v in enumerate(row, start=1):
            if v != "":
                ws.cells[(r, c)] = v
    return ws


def _cells(ws):
    values = ws.get_all_values(value_render_option=ValueRenderOption.unformatted)
    head = values[0]
    return {row[head.index("idea_id")]: dict(zip(head, row + [""] * (len(head) - len(row)))) for row in values[1:]}


def _bank(**extra):
    items = {"IB-0001": {"id": "IB-0001", "state": "kept", "score": 90, "platform": "tiktok", "kind": "post", "handle": "cozyco", "title": "POV unboxing of soft overalls", "text": "", "url": "u1", "metrics": {"days_running": 40}, "assets": []},
             "IB-0002": {"id": "IB-0002", "state": "kept", "score": 80, "platform": "meta_ads", "kind": "ad", "handle": "otherbrand", "title": "Gift guide", "text": "", "url": "u2", "metrics": {}, "assets": []},
             "IB-0003": {"id": "IB-0003", "state": "kept", "score": 70, "platform": "instagram", "kind": "post", "handle": "swoveralls", "title": "our own launch", "text": "", "url": "u3", "metrics": {}, "assets": []},
             "IB-0004": {"id": "IB-0004", "state": "kept", "score": 60, "platform": "web", "kind": "web result", "handle": "", "title": "Winter layering ideas", "text": "", "url": "u4", "metrics": {}, "assets": []},
             "IB-0005": {"id": "IB-0005", "state": "kept", "score": 50, "platform": "tiktok", "kind": "post", "handle": "x", "title": "Low fit thing", "text": "", "url": "u5", "metrics": {}, "assets": []}}
    items.update(extra)
    return {"items": items, "next": 6}


class FakeAI:
    """A routed client stand-in: for_job names the lane asked; last_route says who answered; the answer is fixed per id."""

    def __init__(self, answers, route="zhipu/glm-4.7-flash", side=None):
        self.answers, self.route, self.side, self.jobs, self.prompts = answers, route, side, [], []
        self.allow_claude, self.last_route = True, ""

    def for_job(self, job):
        self.jobs.append(job)
        return self

    def json_task(self, system, user, max_tokens=None):
        self.prompts.append(user)
        if self.side:
            self.side()
        self.last_route = self.route
        return {"decisions": [dict(id=i, **a) for i, a in self.answers.items() if i in user]}


HEADER_Z = ["idea_id", "title"] + [f"c{i}" for i in range(23)] + ["Decision", "Notes", "Decided by", "AI reason"]          # Swoveralls: Decision is column Z
HEADER_AF = ["idea_id", "title"] + [f"c{i}" for i in range(29)] + ["Decision", "Notes", "Decided by", "AI reason"]         # DudeRobe / DeFi Snacks: Decision is column AF


def _row(header, iid, decision="", notes="", by="", reason=""):
    row = [""] * len(header)
    row[0], row[1] = iid, f"title {iid}"
    for name, v in (("Decision", decision), ("Notes", notes), ("Decided by", by), ("AI reason", reason)):
        row[header.index(name)] = v
    return row


ANSWERS = {"IB-0001": {"decision": "use", "confidence": 0.93, "reason": "a strong POV hook on soft overalls, close to the brand"},
           "IB-0002": {"decision": "skip", "confidence": 0.95, "reason": "a generic gift list"},
           "IB-0003": {"decision": "use", "confidence": 0.99, "reason": "the brand's own launch"},
           "IB-0004": {"decision": "maybe", "confidence": 0.60, "reason": "could work, unclear"},
           "IB-0005": {"decision": "skip", "confidence": 0.97, "reason": "low fit"}}


# ---- item 5 ----------------------------------------------------------------------------------------------------------------------------

def test_5_decision_columns_are_found_by_header_name_in_column_z_and_af():
    assert sheets._col_letter(HEADER_Z.index("Decision") + 1) == "Z" and sheets._col_letter(HEADER_AF.index("Decision") + 1) == "AF"
    for header in (HEADER_Z, HEADER_AF):
        col = IDS.columns(header)
        assert header[col["decision"]] == "Decision" and header[col["decided_by"]] == "Decided by" and header[col["ai_reason"]] == "AI reason" and header[col["notes"]] == "Notes"
    assert IDS.columns(["idea_id", "Decision (Use/Maybe/Skip)"])["decision"] == 1          # AUDIT-FIX S02: a renamed Decision header still counts


def test_5_read_decisions_carries_decided_by_only_when_the_tab_has_the_column():
    ws = _tab(HEADER_AF, [_row(HEADER_AF, "IB-0001", "Use", "nice", "Sam"), _row(HEADER_AF, "IB-0002", "Skip", "", "AI: zhipu/glm-4.7-flash"), _row(HEADER_AF, "IB-0003", "Maybe")])
    got = IB.read_decisions(ws)
    assert got == {"IB-0001": {"decision": "use", "notes": "nice", "decided_by": "Sam"}, "IB-0002": {"decision": "skip", "notes": "", "decided_by": "AI: zhipu/glm-4.7-flash"},
                   "IB-0003": {"decision": "maybe", "notes": ""}}                                       # Decided by blank: the row reads exactly as before
    old = _tab(["idea_id", "Decision", "Notes"], [["IB-0001", "Use", ""]])
    assert IB.read_decisions(old) == {"IB-0001": {"decision": "use", "notes": ""}}          # an older tab reads exactly as before


def test_5_the_idea_bank_step_adds_decided_by_and_ai_reason_at_the_end_header_only_even_with_the_switch_off(tmp_path, monkeypatch):
    from contentintel.store import Store
    store = Store(tmp_path)
    ws = _tab(["idea_id", "title", "Decision", "Notes"], [["IB-0001", "old title", "Use", "keep this"], ["IB-0002", "b", "", ""]])
    monkeypatch.setattr(sheets, "resolve_spreadsheet", lambda *a, **k: ws.spreadsheet)
    monkeypatch.setattr(store, "read_ideabank", lambda slug: _bank())
    monkeypatch.setattr(IDS, "load_config", lambda path=None: dict(IDS.DEFAULTS, enabled=False))
    ai = FakeAI(ANSWERS)
    lines = sheets.auto_decide_ideas(BRAND, store, key_json="{}", share_emails=[], config={}, connect_fn=lambda key: (None, "bot@x"), client=ai, now=NOW)
    values = ws.get_all_values(value_render_option=ValueRenderOption.unformatted)
    assert values[0] == ["idea_id", "title", "Decision", "Notes", "Decided by", "AI reason"]
    assert values[1][:4] == ["IB-0001", "old title", "Use", "keep this"] and values[1][4:] in ([], ["", ""]) and values[2][2:] in (["", ""], ["", "", "", ""])          # no row cell is written
    assert "added at the end of the tab: Decided by, AI reason" in lines[0] and any("OFF (switched off by the owner" in x for x in lines) and ai.prompts == []
    again = sheets.auto_decide_ideas(BRAND, store, key_json="{}", share_emails=[], config={}, connect_fn=lambda key: (None, "bot@x"), client=ai, now=NOW)
    assert "Decided by, AI reason present (found by name)" in again[0] and ws.get_all_values()[0] == values[0]          # never added twice
    src = (ROOT / "contentintel" / "sheets.py").read_text()
    assert "dry_run=dry_run, starter_manual=STARTER_MANUAL[IDEABANK])" in src                                           # the Sheets update itself is unchanged


def test_5_history_records_first_decision_who_and_every_change(tmp_path):
    d = str(tmp_path)
    IDS.record_history(d, "b", {"IB-0001": {"decision": "use", "decided_by": "Sam"}, "IB-0002": {"decision": ""}}, "2026-12-20T10:00:00Z")
    got = IDS.record_history(d, "b", {"IB-0001": {"decision": "skip", "decided_by": "Priya"}, "IB-0002": {"decision": "maybe", "decided_by": ""}}, "2026-12-21T10:00:00Z")
    rows = IDS.load_log(d, "b")["rows"]
    assert rows["IB-0001"]["first"] == {"at": "2026-12-20T10:00:00Z", "decision": "use", "by": "Sam", "source": "sheet"}
    assert [h["decision"] for h in rows["IB-0001"]["history"]] == ["use", "skip"] and rows["IB-0001"]["current"]["by"] == "Priya" and rows["IB-0001"]["human"] is True
    assert rows["IB-0002"]["first"]["by"] == "not named (Decided by is blank)" and got == {"first": 1, "changed": 1, "human_flips": 0}
    again = IDS.record_history(d, "b", {"IB-0001": {"decision": "skip", "decided_by": "Priya"}}, "2026-12-22T10:00:00Z")
    assert again == {"first": 0, "changed": 0, "human_flips": 0} and len(IDS.load_log(d, "b")["rows"]["IB-0001"]["history"]) == 2          # nothing changed: nothing added


def test_5_ai_decides_only_open_rows_at_high_confidence_never_the_brand_itself_and_never_people_cells(tmp_path):
    ws = _tab(HEADER_Z, [_row(HEADER_Z, "IB-0001"), _row(HEADER_Z, "IB-0002", notes="Sam: check the music"), _row(HEADER_Z, "IB-0003"), _row(HEADER_Z, "IB-0004"),
                         _row(HEADER_Z, "IB-0005", decision="Use", notes="I like it", by="Harish")])
    ai = FakeAI(ANSWERS)
    rep = IDS.auto_decide(BRAND, _bank(), ws, ai, data_dir=str(tmp_path), cfg=dict(IDS.DEFAULTS), now=NOW)
    got = _cells(ws)
    assert ai.jobs == ["idea_decide"]                                                                  # its own ranked lane
    assert got["IB-0001"]["Decision"] == "Use" and got["IB-0001"]["Decided by"] == "AI: zhipu/glm-4.7-flash" and "POV hook" in got["IB-0001"]["AI reason"] and "0.93" in got["IB-0001"]["AI reason"]
    assert got["IB-0002"]["Decision"] == "Skip" and got["IB-0002"]["Notes"] == "Sam: check the music"          # a person's Notes are never written
    assert got["IB-0003"]["Decision"] == "" and got["IB-0003"]["Decided by"] == ""                       # about the brand itself: never decided
    assert got["IB-0004"]["Decision"] == "" and rep["below"] == ["IB-0004"]                              # below the confidence line: left for a person
    assert got["IB-0005"]["Decision"] == "Use" and got["IB-0005"]["Decided by"] == "Harish" and got["IB-0005"]["Notes"] == "I like it"          # a person's decision stands
    assert "IB-0005" not in "".join(ai.prompts) and "IB-0003" not in "".join(ai.prompts)
    assert rep["skipped"]["about the brand itself"] == 1 and rep["skipped"]["already decided in the sheet"] == 1
    line = rep["lines"][0]
    assert "2 row(s) decided by the AI (Use 1, Maybe 0, Skip 1) by AI: zhipu/glm-4.7-flash" in line and "confidence 0.85 or more" in line and "1 row(s) below that line" in line
    assert any("AI decided IB-0001 Use (confidence 0.93)" in x for x in rep["lines"])
    log = IDS.load_log(str(tmp_path), "swoveralls")["rows"]
    assert log["IB-0001"]["first"]["source"] == "ai" and log["IB-0001"]["first"]["by"] == "AI: zhipu/glm-4.7-flash"


def test_5_a_persons_later_flip_always_wins_and_the_ai_never_decides_that_row_again(tmp_path):
    d = str(tmp_path)
    ws = _tab(HEADER_AF, [_row(HEADER_AF, "IB-0001"), _row(HEADER_AF, "IB-0002")])
    IDS.auto_decide(BRAND, _bank(), ws, FakeAI(ANSWERS), data_dir=d, cfg=dict(IDS.DEFAULTS), now=NOW)
    assert _cells(ws)["IB-0001"]["Decision"] == "Use" and _cells(ws)["IB-0002"]["Decision"] == "Skip"
    # the AI's own decision read back is not a change
    assert IDS.record_history(d, "swoveralls", IB.read_decisions(ws), "2026-12-22T19:00:00Z") == {"first": 0, "changed": 0, "human_flips": 0}
    # a person flips IB-0001 to Skip without changing Decided by, and clears IB-0002 altogether
    col = HEADER_AF.index("Decision") + 1
    ws.cells[(2, col)] = "Skip"
    for c in (col, col + 2, col + 3):
        ws.cells.pop((3, c), None)
    got = IDS.record_history(d, "swoveralls", IB.read_decisions(ws), "2026-12-22T20:00:00Z")
    assert got["human_flips"] == 2
    rows = IDS.load_log(d, "swoveralls")["rows"]
    assert rows["IB-0001"]["current"] == {"decision": "skip", "by": "a person (the Decided by cell still names the AI)", "source": "sheet"} and rows["IB-0002"]["history"][-1]["decision"] == "(cleared)"
    ai = FakeAI(dict(ANSWERS, **{"IB-0002": {"decision": "use", "confidence": 0.99, "reason": "x"}}))
    rep = IDS.auto_decide(BRAND, _bank(), ws, ai, data_dir=d, cfg=dict(IDS.DEFAULTS), now="2026-12-23T08:00:00Z")
    assert rep["decided"] == [] and ai.prompts == [] and _cells(ws)["IB-0001"]["Decision"] == "Skip" and _cells(ws)["IB-0002"]["Decision"] == ""          # never undone, never re-decided


def test_5_a_row_a_person_fills_while_the_ai_is_deciding_is_left_alone(tmp_path):
    ws = _tab(HEADER_Z, [_row(HEADER_Z, "IB-0001"), _row(HEADER_Z, "IB-0002")])
    col = HEADER_Z.index("Decision") + 1

    def person_types():
        ws.cells[(2, col)] = "Maybe"
    rep = IDS.auto_decide(BRAND, _bank(), ws, FakeAI(ANSWERS, side=person_types), data_dir=str(tmp_path), cfg=dict(IDS.DEFAULTS), now=NOW)
    got = _cells(ws)
    assert got["IB-0001"]["Decision"] == "Maybe" and got["IB-0001"]["Decided by"] == "" and got["IB-0002"]["Decision"] == "Skip"
    assert [d["id"] for d in rep["decided"]] == ["IB-0002"] and rep["skipped"]["a person filled the row while the AI was deciding"] == 1


def test_5_the_owner_switch_is_on_by_default_and_off_writes_nothing(tmp_path):
    assert IDS.load_config()["enabled"] is True and IDS.load_config()["min_confidence"] == 0.85          # read from quality.yaml as shipped
    assert IDS.load_config(tmp_path / "missing.yaml") == IDS.DEFAULTS and IDS.DEFAULTS["enabled"] is True
    bad = tmp_path / "q.yaml"
    bad.write_text("idea_auto_decide:\n  enabled: false\n  min_confidence: 0.2\n")
    cfg = IDS.load_config(bad)
    assert cfg["enabled"] is False and cfg["min_confidence"] == 0.85                                  # never below 0.5
    ws = _tab(HEADER_Z, [_row(HEADER_Z, "IB-0001")])
    ai = FakeAI(ANSWERS)
    rep = IDS.auto_decide(BRAND, _bank(), ws, ai, data_dir=str(tmp_path), cfg=cfg, now=NOW)
    assert ai.prompts == [] and _cells(ws)["IB-0001"]["Decision"] == "" and "OFF (switched off by the owner" in rep["lines"][0]


def test_5_the_free_pool_answer_gives_back_the_claude_count_and_claude_is_last(tmp_path):
    class Budget:
        def __init__(self):
            self.used, self.back = 0, 0

        def take(self, n=1):
            self.used += 1
            return True

        def give_back(self, n=1):
            self.back += 1
    b = Budget()
    ws = _tab(HEADER_Z, [_row(HEADER_Z, "IB-0001")])
    IDS.auto_decide(BRAND, _bank(), ws, FakeAI(ANSWERS), data_dir=str(tmp_path), cfg=dict(IDS.DEFAULTS), budget=b, now=NOW)
    assert b.used == 1 and b.back == 1                                                                # the pool answered: not a Claude call
    from contentintel import services
    from contentintel.ai import lanes, ranking
    lane = lanes.load_lanes(str(ROOT / "ai_lanes.yaml"))["idea_decide_json"]
    assert services.JOB_LANES["idea_decide"] == "idea_decide_json" and "idea_decide_json" in ranking.JOBS
    assert lane.claude_fallback is True and lane.claude_leads is False and len(lane.chain) >= 5 and all(r["provider"] != "claude" for r in lane.chain)
    assert IDS.probe_score({"decisions": [{"id": "IB-9001", "decision": "use", "confidence": 0.9, "reason": "fits"}, {"id": "IB-9002", "decision": "skip", "confidence": 0.9, "reason": "tyres"}]}) == 1.0
    assert IDS.probe_score({"decisions": [{"id": "IB-9001", "decision": "use", "confidence": 0.9, "reason": "a"}, {"id": "IB-9002", "decision": "use", "confidence": 0.9, "reason": "b"}]}) == 0.5


def test_5_auto_decide_ideas_end_to_end_adds_the_columns_and_writes_through_the_sheet(tmp_path, monkeypatch):
    from contentintel.store import Store
    store = Store(tmp_path)
    ws = _tab(["idea_id", "title", "Decision", "Notes"], [["IB-0001", "a", "", ""], ["IB-0002", "b", "Use", "mine"]])
    monkeypatch.setattr(sheets, "resolve_spreadsheet", lambda *a, **k: ws.spreadsheet)
    monkeypatch.setattr(store, "read_ideabank", lambda slug: _bank())
    lines = sheets.auto_decide_ideas(BRAND, store, key_json="{}", share_emails=[], config={}, connect_fn=lambda key: (None, "bot@x"), client=FakeAI(ANSWERS), now=NOW)
    got = _cells(ws)
    assert ws.get_all_values()[0] == ["idea_id", "title", "Decision", "Notes", "Decided by", "AI reason"]
    assert got["IB-0001"]["Decision"] == "Use" and got["IB-0001"]["Decided by"].startswith("AI: ") and got["IB-0002"]["Decision"] == "Use" and got["IB-0002"]["Decided by"] == ""
    assert any("1 row(s) decided by the AI" in x for x in lines) and any("decision history" in x for x in lines)


def test_5_the_idea_bank_command_runs_auto_decide_and_prints_it(tmp_path, monkeypatch, capsys):
    from contentintel import cli
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setattr(cli.sheets_mod, "load_sheet_config", lambda *a, **k: {})
    monkeypatch.setattr(cli.sheets_mod, "has_spreadsheet", lambda *a, **k: True)
    seen = {}

    def fake(brand, store, **kw):
        seen.update(kw)
        return [f"{brand.slug}: AI auto-decide: ON ...; 3 row(s) decided by the AI"]
    monkeypatch.setattr(cli.sheets_mod, "auto_decide_ideas", fake)
    args = SimpleNamespace(dry_run=False, sheets_config="sheets.yaml", brands_dir=str(ROOT / "brands"))
    client = FakeAI({})
    lines = cli._auto_decide(BRAND, SimpleNamespace(data_dir=str(tmp_path)), args, client, None, NOW)
    assert lines == ["swoveralls: AI auto-decide: ON ...; 3 row(s) decided by the AI"] and seen["client"] is client
    src = (ROOT / "contentintel" / "cli.py").read_text()
    body = src[src.index("def _ideabank("):src.index("def _auto_decide(")]
    assert "lines = list(lines) + _auto_decide(brand, store, args, claude, budget, now)" in body and "if not args.dry_run:" in body


def test_5_every_live_read_of_decisions_records_the_history_the_brief_included(tmp_path, monkeypatch, capsys):
    from contentintel.store import Store
    store = Store(tmp_path)
    ws = _tab(HEADER_AF, [_row(HEADER_AF, "IB-0001", "Use", "", "Sam")])
    monkeypatch.setattr(sheets, "resolve_spreadsheet", lambda *a, **k: ws.spreadsheet)
    got = sheets.fetch_decisions(BRAND, store, key_json="{}", share_emails=[], config={}, connect_fn=lambda key: (None, "bot@x"))
    assert got["IB-0001"]["decision"] == "use" and "decision history: 1 new decision(s)" in capsys.readouterr().out
    assert IDS.load_log(str(tmp_path), "swoveralls")["rows"]["IB-0001"]["first"]["by"] == "Sam"
    src = (ROOT / "contentintel" / "cli.py").read_text()
    brief = src[src.index("def _brief(args, store):"):]
    assert "decisions = sheets_mod.fetch_decisions(" in brief                                         # the Brief reads the Decision column live at brief time


# ---- item 8: canon is dynamic --------------------------------------------------------------------------------------------------------

from contentintel import canon as C  # noqa: E402


def _reg(tmp_path, brand="duderobe"):
    return C.Registry(str(tmp_path), brand, gate=C.load_gate("missing.yaml"))


def test_8_canon_is_read_live_each_run_and_a_change_counts_on_the_next_read_with_its_history_kept(tmp_path):
    r = _reg(tmp_path)
    a = r.propose_canon("positioning", "Robes for grown-ups who like comfort.", "skill", "sha", "2026-12-01T08:00:00Z")
    r.propose_canon("language", "Warm, plain words.", "skill", "sha", "2026-12-01T08:00:00Z")
    v1 = _reg(tmp_path).canon_version()
    assert v1["approved"] == {} and v1["waiting"] == ["language", "positioning"]
    r.decide_canon(a, "approved", C.OWNER, "2026-12-02T08:00:00Z")
    fresh = _reg(tmp_path)                                                                           # a NEW run reads the log again: nothing is cached or frozen
    v2 = fresh.canon_version()
    assert fresh.canonical() == {"positioning": "Robes for grown-ups who like comfort."} and v2["version"] > v1["version"] and v2["digest"] != v1["digest"] and v2["waiting"] == ["language"]
    b = fresh.propose_canon("positioning", "Robes for everyone.", "skill", "sha2", "2026-12-03T08:00:00Z")
    fresh.decide_canon(b, "approved", C.OWNER, "2026-12-04T08:00:00Z")                              # the owner changes their mind: the new text replaces the old one, the old one stays in the history
    third = _reg(tmp_path)
    assert third.canonical()["positioning"] == "Robes for everyone." and third.state()["canon"][a]["status"] == "superseded"
    hist = third.canon_history("positioning")
    assert [h["event"] for h in hist] == ["proposed", "approved by the owner", "proposed", "approved by the owner"] and [h["by"] for h in hist] == ["tool", "owner", "tool", "owner"]
    line = third.version_line()
    assert line.startswith("duderobe: CANON VERSION v") and "1 section(s) approved, 1 waiting for the owner (language)" in line and "read live" in line


def test_8_the_tool_never_invents_canon_and_a_non_owner_decision_is_not_in_the_history(tmp_path):
    r = _reg(tmp_path)
    a = r.propose_canon("positioning", "Text", "skill", "sha", "2026-12-01T08:00:00Z")
    with pytest.raises(C.CanonError):
        r.decide_canon(a, "approved", C.TOOL, "2026-12-01T09:00:00Z")
    r.append("canon_decided", C.TOOL, "2026-12-01T09:00:00Z", id=a, decision="approved")              # a forged line: the replay ignores it, the history leaves it out
    fresh = _reg(tmp_path)
    assert fresh.canonical() == {} and [h["event"] for h in fresh.canon_history()] == ["proposed"] and fresh.canon_version()["decisions"] == 0


def test_8_new_story_bank_facts_are_unverified_and_a_contradiction_keeps_both_for_the_owner(tmp_path):
    r = _reg(tmp_path)
    old = r.add_claim("DudeRobe was founded in 2019", "origin", "unverified", "https://a.example", "seed", C.TOOL, "2026-12-01T08:00:00Z")
    r.set_claim_status(old, "verified", C.OWNER, "2026-12-01T09:00:00Z")
    new = r.add_conflict("DudeRobe was founded in 2021", "origin", "https://b.example", "a refresh found another year", old, "2026-12-02T08:00:00Z")
    claims = _reg(tmp_path).state()["claims"]
    assert claims[old]["status"] == "verified" and claims[new]["status"] == "conflicted" and new in claims[old]["conflicts_with"] and old in claims[new]["conflicts_with"]
    src = (ROOT / "contentintel" / "story_refresh.py").read_text()
    assert 'reg.add_claim(_short(fact, 400), cat, "unverified", url, reason, C.TOOL, now)' in src and "reg.add_conflict(" in src          # a refresh fact enters only as unverified, a contradiction as conflicted
    with pytest.raises(C.CanonError):
        r.add_claim("DudeRobe won an award", "award", "verified", "x", "y", C.TOOL, "2026-12-02T09:00:00Z")


def test_8_a_brief_keeps_needs_review_while_canon_sections_wait_and_names_them(tmp_path):
    from contentintel import brief as BR
    from contentintel.store import Store
    store = Store(tmp_path)
    r = _reg(tmp_path)
    a = r.propose_canon("positioning", "DudeRobe robes are cut for big and tall men.", "skill", "sha", "2026-12-01T08:00:00Z")
    r.decide_canon(a, "approved", C.OWNER, "2026-12-01T09:00:00Z")
    r.propose_canon("proof_points", "DudeRobe was featured in GQ.", "skill", "sha", "2026-12-01T08:00:00Z")          # waiting for the owner
    reg, block, notes = BR.canon_layer(store, "duderobe")
    assert "DudeRobe robes are cut for big and tall men." in block and "featured in GQ" not in block                    # only approved canon is used
    assert any("1 section(s) still wait for the owner's decision (proof_points)" in n and "stays NEEDS_REVIEW" in n for n in notes)
    assert reg.gate("DudeRobe was featured in GQ.")["verdict"] == "NEEDS_REVIEW"                                     # a waiting section never clears a claim
    r.decide_canon(r.state()["canon"] and [e for e in r.state()["canon"].values() if e["section"] == "proof_points"][0]["id"], "approved", C.OWNER, "2026-12-05T08:00:00Z")
    assert _reg(tmp_path).gate("DudeRobe was featured in GQ.")["verdict"] == "OK"                                     # once the owner decides, the next run follows
    src = (ROOT / "contentintel" / "brief.py").read_text()
    assert 'record["canon_version"] = ' in src


def test_8_the_brief_reads_canon_decisions_live_from_the_sheet_without_clearing_the_cells(tmp_path, monkeypatch):
    from contentintel.store import Store
    store = Store(tmp_path)
    r = _reg(tmp_path)
    a = r.propose_canon("positioning", "Text A", "skill", "sha", "2026-12-01T08:00:00Z")
    sp = FakeSpreadsheet("s1", blank_tab=False)
    ws = sp.add_worksheet("Canon", 50, 10)
    for c, v in enumerate(["ID", "Section", "Text", "Status", "Source", "Proposed", "Gate note", "Decision (approve / reject)"], start=1):
        ws.cells[(1, c)] = v
    for c, v in enumerate([a, "positioning", "Text A", "proposed", "skill", "2026-12-01", "", "approve"], start=1):
        ws.cells[(2, c)] = v
    monkeypatch.setattr(sheets, "resolve_spreadsheet", lambda *a, **k: sp)
    lines = sheets.read_canon_live(BRAND_D, store, key_json="{}", share_emails=[], config={"duderobe": "s1"}, connect_fn=lambda key: (None, "bot@x"), now="2026-12-22T18:00:00Z")
    assert _reg(tmp_path).canonical() == {"positioning": "Text A"} and "1 applied" in lines[0]
    assert ws.cells[(2, 8)] == "approve"                                                                               # the cell stays for the Sheets update (which also rewrites the Status column)
    assert sheets.read_canon_live(SimpleNamespace(slug="nobrand", name="x"), store, key_json="{}", share_emails=[], config={}, connect_fn=lambda key: (None, "bot@x"))[0].startswith("nobrand: canon read live: no sheet yet")
    src = (ROOT / "contentintel" / "cli.py").read_text()
    brief = src[src.index("def _brief(args, store):"):]
    assert brief.index("sheets_mod.read_canon_live(") < brief.index("decisions = sheets_mod.fetch_decisions(")


BRAND_D = SimpleNamespace(slug="duderobe", name="DudeRobe", domain="duderobe.com")


def test_8_the_canon_state_line_prints_the_version_every_run(tmp_path, capsys):
    from contentintel import batch2_cli as B2
    r = _reg(tmp_path)
    r.propose_canon("positioning", "Text", "skill", "sha", "2026-12-01T08:00:00Z")
    B2._auto_canon(r, "duderobe", "2026-12-22T18:00:00Z")
    out = capsys.readouterr().out
    assert "CANON STATE:" in out and "canon: duderobe: CANON VERSION v" in out


# ---- item 9: Stage 6 learning ------------------------------------------------------------------------------------------------------

from contentintel import learning as LN  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "meta_ads_manager_export.csv"


def test_9_a_real_meta_ads_manager_export_is_read_end_to_end_and_results_are_purchases_only_when_they_are(tmp_path, capsys):
    from contentintel.store import Store
    info = {}
    rows, skipped = LN.parse_results_csv(FIXTURE.read_text(encoding="utf-8-sig"), info)
    assert [r["ad"] for r in rows] == ["Cozy POV unboxing v1", "Gift guide carousel", "Winter layering blog", "Founder story 15s"] and skipped == 1
    first, traffic = rows[0], rows[2]
    assert first["spend"] == 1204.8 and first["purchases"] == 48.0 and first["revenue"] == 4310.4 and first["campaign"] == "Prospecting | Winter" and first["adset"] == "Broad 25-54" and first["currency"] == "USD"
    assert traffic["purchases"] == 0.0 and traffic["clicks"] == 1210.0                         # the Purchases column is empty for a traffic ad: 0 purchases, its 1210 link-click Results are NOT purchases
    assert info["columns"]["purchases"] == "Purchases" and info["currency"] == "USD" and info["missing"] == []
    store = Store(tmp_path)
    args = SimpleNamespace(action="import", brand="swoveralls", file=str(FIXTURE), brands_dir=str(ROOT / "brands"))
    assert LN.run_learn(args, store, NOW) == 0
    out = capsys.readouterr().out
    assert "read 4 result row(s)" in out and "4 new" in out and "purchases <- 'Purchases'" in out and "currency USD" in out and "memory (REAL results from the export): campaign 'Prospecting | Winter'" in out
    assert len(LN.load(store, "swoveralls")["results"]) == 4
    assert LN.run_learn(args, store, NOW) == 0 and "0 new" in capsys.readouterr().out            # the same export twice adds nothing
    block = LN.public_learning_block(store, "swoveralls")
    assert "From the Meta Ads Manager export the owner imported (REAL results as the export states them, 4 row(s), 2026-11-01 to 2026-11-01" in block


def test_9_missing_columns_stay_missing_and_no_conversion_or_spend_is_made_up():
    text = "Ad name,Amount spent (GBP),Impressions,Link clicks,Results,Result indicator\nA,100,20000,300,300,actions:link_click\nB,200,30000,100,12,actions:offsite_conversion.fb_pixel_purchase\n"
    info = {}
    rows, _ = LN.parse_results_csv(text, info)
    assert rows[0]["purchases"] is None and rows[1]["purchases"] == 12.0 and rows[0]["revenue"] is None and rows[0]["currency"] == "GBP" and rows[0]["spend"] == 100.0
    assert info["missing"] == ["revenue"] and info["currency"] == "GBP"
    memory = LN.brand_memory(rows, min_spend=10, min_impressions=10)
    assert memory and all(m["verdict"] == "no conversion data" and m["roas"] is None for m in memory)          # no purchase value column: no return on spend is judged
    no_spend = LN.parse_results_csv("Ad name,Impressions\nA,5000\n")[0]
    assert no_spend[0]["spend"] is None and no_spend[0]["purchases"] is None and no_spend[0]["revenue"] is None


def test_9_ad_run_duration_is_measured_and_every_place_labels_it_a_resonance_proxy_not_performance(tmp_path):
    from contentintel.store import Store
    ads = [{"handle": "Swoveralls", "days_running": 10, "title": "own"}, {"handle": "Swoveralls", "days_running": 50, "title": "own long"},
           {"handle": "The Oodie", "days_running": 120, "title": "Oodie hoodie blanket"}, {"handle": "The Oodie", "days_running": 40, "title": "b"},
           {"handle": "Madepants", "days_running": None, "title": "no run length"}, {"handle": "Madepants", "days_running": True, "title": "bad"}]
    rd = LN.run_duration(ads, {"swoveralls"})
    assert rd["ads"] == 6 and rd["with_days"] == 4 and rd["median_days"] == 45 and rd["long_runners"] == 3 and rd["own"]["page"] == "Swoveralls" and rd["own"]["median_days"] == 30
    assert rd["longest"][0] == {"page": "The Oodie", "days": 120, "title": "Oodie hoodie blanket"} and all(x["page"] != "Swoveralls" for x in rd["longest"])
    lines = LN.run_duration_lines(rd)
    assert all("resonance proxy, not performance" in x for x in lines[:1]) and "no spend or sales" in lines[0]
    assert LN.run_duration_lines(LN.run_duration([]))[0].endswith("(explicit zero)")
    assert "RESONANCE PROXY, NOT PERFORMANCE" in LN.PROXY_LABEL and "NOT what sold" in LN.PROXY_LABEL and "no spend, conversion or sales figure is used or made up" in LN.PROXY_LABEL
    assert any("Ad run duration" in x and "resonance proxy, not performance" in x for x in LN.LIMITS)
    store = Store(tmp_path)
    store.write_extra("swoveralls", "engagement", {"page_level": [], "ads": 4, "matched": 0, "run_duration": rd})
    got = LN.public_learning(store, "swoveralls")
    assert got["run_duration"]["with_days"] == 4 and any("Ad run duration" in x for x in got["lines"])
    block = LN.public_learning_block(store, "swoveralls")
    assert "RESONANCE PROXY, NOT PERFORMANCE" in block.split("\n")[0] and "state no number from it" in block
    six = LN.stage6_lines("swoveralls", {}, {"ads": 4, "matched": 0}, [], [], [], [], [])
    assert six[0].startswith("swoveralls: Stage 6 (public engagement and ad run duration: a resonance proxy, not performance)")


def test_9_the_collect_engagement_run_saves_and_prints_ad_run_duration(tmp_path, capsys, monkeypatch):
    from contentintel.store import Store
    store = Store(tmp_path)
    items = [{"source": "meta_ads", "item_id": "meta_ads:1", "handle": "Cozy Co", "days_running": 90, "title": "a"}, {"source": "meta_ads", "item_id": "meta_ads:2", "handle": "Cozy Co", "days_running": 5, "title": "b"}]
    monkeypatch.setattr(store, "read_collected", lambda slug: [{"items": items}])
    assert LN.run_learn(SimpleNamespace(action="engagement", brand="swoveralls", brands_dir=str(ROOT / "brands")), store, NOW) == 0
    out = capsys.readouterr().out
    assert "swoveralls: Ad run duration (public Ad Library; a resonance proxy, not performance): 2 of 2 ads carry a run length; median 47.5 days; 1 (50%) have run 30+ days" in out
    assert store.read_extra("swoveralls", "engagement")["run_duration"]["long_runners"] == 1


def test_9_an_export_uploaded_to_imports_is_read_by_the_next_collect_by_itself_once(tmp_path, capsys, monkeypatch):
    import shutil
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(store, "read_collected", lambda slug: [])
    args = SimpleNamespace(action="engagement", brand="swoveralls", brands_dir=str(ROOT / "brands"))
    assert LN.run_learn(args, store, NOW) == 0
    assert "no Meta Ads Manager export at imports/swoveralls-ad-results.csv (READY for one" in capsys.readouterr().out and not LN.load(store, "swoveralls")["results"]
    (tmp_path / "imports").mkdir()
    shutil.copy(FIXTURE, tmp_path / "imports" / "swoveralls-ad-results.csv")
    assert LN.run_learn(args, store, NOW) == 0
    out = capsys.readouterr().out
    assert "read 4 result row(s) from imports/swoveralls-ad-results.csv" in out and "4 new" in out and len(LN.load(store, "swoveralls")["results"]) == 4
    LN.run_learn(args, store, NOW)
    assert "0 new" in capsys.readouterr().out and len(LN.load(store, "swoveralls")["results"]) == 4                  # never added twice
    assert (ROOT / "imports" / "README.md").is_file()
    text = (ROOT / "contentintel" / "learning.py").read_text()
    assert "READY route" in text and "export your ads" not in text.lower() and "please export" not in text.lower()


def test_5_the_brief_preflight_says_how_many_approved_rows_an_ai_decided(tmp_path, monkeypatch, capsys):
    from contentintel import cli
    from contentintel.store import Store
    store = Store(tmp_path)
    bank = {"items": {"IB-0001": {"id": "IB-0001", "state": "kept", "score": 80}, "IB-0002": {"id": "IB-0002", "state": "kept", "score": 70}, "IB-0003": {"id": "IB-0003", "state": "kept", "score": 60}}, "next": 4}
    monkeypatch.setattr(store, "read_ideabank", lambda slug: bank)
    monkeypatch.setattr(cli.sheets_mod, "fetch_decisions", lambda *a, **k: {"IB-0001": {"decision": "use", "decided_by": "Sam"}, "IB-0002": {"decision": "use", "decided_by": "AI: zhipu/glm-4.7-flash"},
                                                                           "IB-0003": {"decision": "use"}})
    assert cli._brief_preflight(SimpleNamespace(include_maybe=False, request="", propose=8), store, SimpleNamespace(slug="swoveralls"), "{}", object()) == 0
    out = capsys.readouterr().out
    assert "who decided the 3 approved row(s): 1 by a named person, 1 by an AI agent (IB-0002;" in out and "1 with Decided by blank" in out


def test_5_a_client_without_a_pool_lane_is_said_out_loud(tmp_path):
    class PlainClaude:
        model = "claude-x"

        def json_task(self, system, user, max_tokens=None):
            return {"decisions": [{"id": "IB-0001", "decision": "use", "confidence": 0.9, "reason": "fits"}]}
    ws = _tab(HEADER_Z, [_row(HEADER_Z, "IB-0001")])
    rep = IDS.auto_decide(BRAND, _bank(), ws, PlainClaude(), data_dir=str(tmp_path), cfg=dict(IDS.DEFAULTS), now=NOW)
    assert _cells(ws)["IB-0001"]["Decided by"] == "AI: claude/claude-x" and any("Claude was asked directly" in x for x in rep["lines"])
