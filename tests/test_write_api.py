"""F27 9 / F28 R9: the write API (Cloud Run) is built and tested here, and is not switched on. The tests use the REAL contentintel.sheets.connect signature (it returns (client, email)): the first version of this file faked the writer itself, so the first real write would have raised."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("write_api", ROOT / "cloudrun" / "write-api" / "server.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
TOKEN = "k7Qx2mZp9Lw4Vb8Nc3Rt6Yh1Fs5Dg0"
GOOD = {"action": "decision", "brand": "swoveralls", "tab": "Decisions", "values": {"id": "BR-1", "decision": "approve"}}


def call(body, token=TOKEN, guard=None, writer=None, method="POST", path="/write", caller="1.1.1.1", reader=None):
    wrote = []
    guard = guard or W.Guard(TOKEN)
    st, out = W.handle(method, path, {"Authorization": f"Bearer {token}"}, json.dumps(body).encode(), guard, writer or (lambda b, t, r: wrote.append((b, t, r))), reader or (lambda b, t, n: []), caller)
    return st, out, wrote


def test_a_valid_decision_is_written_to_the_listed_tab_in_the_listed_column_order():
    st, out, wrote = call(GOOD)
    assert st == 200 and out["ok"] and wrote == [("swoveralls", "Decisions", ["BR-1", "approve", "", ""])]
    assert out["wrote"]["columns"] == ["at", "id", "decision", "note", "by"]


def test_a_wrong_token_writes_nothing_and_ten_wrong_tokens_lock_that_caller_only():
    guard = W.Guard(TOKEN, clock=lambda: 0.0)
    for _ in range(10):
        st, _o, wrote = call(GOOD, token="x" * 30, guard=guard, caller="9.9.9.9")
        assert st == 401 and wrote == []
    st, out, wrote = call(GOOD, guard=guard, caller="9.9.9.9")
    assert st == 429 and wrote == [] and "locked" in out["error"]
    st, out, wrote = call(GOOD, guard=guard, caller="2.2.2.2")                     # F28 R9: the owner on another address is NOT locked out
    assert st == 200 and wrote


def test_a_short_or_missing_service_token_refuses_every_write():
    st, out, wrote = call(GOOD, token="short", guard=W.Guard("short"))
    assert st == 401 and wrote == [] and "24" in out["error"]


def test_unlisted_actions_tabs_columns_and_brand_names_are_refused_with_the_reason():
    for body, word in [({**GOOD, "action": "delete"}, "unknown action"), ({**GOOD, "tab": "Secrets"}, "not writable"),
                       ({**GOOD, "values": {"id": "1", "formula": "=1"}}, "column(s) not writable"), ({**GOOD, "brand": "../x"}, "slug"), ({**GOOD, "values": {}}, "non-empty")]:
        st, out, wrote = call(body)
        assert st == 400 and word in out["error"] and wrote == [], (body, out)


def test_a_value_that_starts_like_a_formula_is_neutralised():
    st, _o, wrote = call({**GOOD, "values": {"id": "=IMPORTXML(\"http://x\")", "decision": "+1", "note": "-2", "by": "@x"}})
    assert st == 200 and all(cell.startswith("'") for cell in wrote[0][2]), wrote


def test_a_sheet_failure_is_a_502_that_says_what_failed():
    def boom(b, t, r):
        raise RuntimeError("quota")
    st, out, _w = call(GOOD, writer=boom)
    assert st == 502 and "quota" in out["error"]


def test_the_read_view_needs_the_token_and_a_listed_tab():
    rows = [{"at": "2026-12-12T00:00:00Z", "id": "BR-1"}]
    st, out, _w = call({}, method="GET", path="/read?brand=swoveralls&tab=Decisions", reader=lambda b, t, n: rows)
    assert st == 200 and out["rows"] == rows
    st, out, _w = call({}, method="GET", path="/read?brand=swoveralls&tab=Secrets")
    assert st == 400
    st, out, _w = call({}, method="GET", path="/read?brand=swoveralls&tab=Decisions", token="bad" * 10)
    assert st == 401


def test_health_shows_no_secret_and_the_front_end_holds_no_token_and_shows_cells_as_text():
    st, out = W.handle("GET", "/healthz", {}, b"", W.Guard(TOKEN))
    assert st == 200 and TOKEN not in json.dumps(out) and out["reads"] == ["Decisions", "Controls"]
    html = (ROOT / "platform-site" / "index.html").read_text()
    assert "Bearer" in html and TOKEN not in html and 'type="password"' in html
    assert "textContent" in html and "innerHTML" not in html                       # a cell from the Sheet can never become markup
    assert "/read?brand=" in html and '"control"' in html                          # the read view and the controls form exist


# ---- the REAL sheets.connect signature (the bug that tests with a faked writer could not catch)
class FakeWS:
    def __init__(self, header):
        self.header, self.appended, self.options = header, [], []

    def row_values(self, n):
        return self.header

    def append_row(self, row, value_input_option=None):
        self.appended.append(row)
        self.options.append(value_input_option)

    def update(self, values, cell, value_input_option=None):
        self.header = values[0]

    def get_all_values(self):
        return [self.header] + [["x"] * len(self.header)]


class WorksheetNotFound(Exception):
    pass


class FakeBook:
    def __init__(self, tabs):
        self.tabs, self.added = dict(tabs), []

    def worksheet(self, title):
        if title not in self.tabs:
            raise WorksheetNotFound(title)
        return self.tabs[title]

    def add_worksheet(self, title, rows, cols):
        self.added.append(title)
        self.tabs[title] = FakeWS([])
        return self.tabs[title]


class FakeClient:
    def __init__(self, book):
        self.book, self.opened = book, []

    def open_by_key(self, key):
        self.opened.append(key)
        return self.book


def wire(monkeypatch, tabs):
    from contentintel import sheets as S
    book = FakeBook(tabs)
    client = FakeClient(book)
    monkeypatch.setattr(S.gspread, "service_account_from_dict", lambda info: client)            # the real S.connect runs: it returns (client, email)
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", json.dumps({"client_email": "svc@x.iam", "private_key": "k"}))
    monkeypatch.setenv("SHEETS_CONFIG", str(ROOT / "sheets.yaml"))
    return book, client


def test_the_real_writer_uses_the_client_from_connect_and_appends_raw_with_a_time(monkeypatch):
    book, client = wire(monkeypatch, {"Decisions": FakeWS(["at", "id", "decision", "note", "by"])})
    W.sheets_writer("swoveralls", "Decisions", ["BR-1", "approve", "", ""])
    ws = book.tabs["Decisions"]
    assert len(ws.appended) == 1 and ws.appended[0][1:] == ["BR-1", "approve", "", ""] and ws.appended[0][0].endswith("Z")
    assert ws.options == ["RAW"] and client.opened == ["1r2YK5IFnO-tAxNUNjs3cBGKSPtrhUdUy_FiG5XClEoQ"]


def test_a_missing_tab_is_created_with_its_header_and_a_tab_of_another_shape_is_refused(monkeypatch):
    book, _c = wire(monkeypatch, {})
    W.sheets_writer("swoveralls", "Controls", ["judge_run_max", "40", "x"])
    assert book.added == ["Controls"] and book.tabs["Controls"].header == ["at", "key", "value", "by"]
    book2, _c2 = wire(monkeypatch, {"Decisions": FakeWS(["something", "else"])})
    with pytest.raises(RuntimeError, match="different header"):
        W.sheets_writer("swoveralls", "Decisions", ["1", "approve", "", ""])
    assert book2.tabs["Decisions"].appended == []


def test_an_unknown_brand_or_a_missing_key_is_an_error_that_says_so(monkeypatch):
    wire(monkeypatch, {})
    with pytest.raises(RuntimeError, match="no sheet is configured"):
        W.sheets_writer("nobrand", "Decisions", ["1", "approve", "", ""])
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    with pytest.raises(RuntimeError, match="GOOGLE_SERVICE_ACCOUNT_JSON"):
        W.sheets_writer("swoveralls", "Decisions", ["1", "approve", "", ""])
