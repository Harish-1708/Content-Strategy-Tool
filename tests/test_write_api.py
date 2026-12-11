"""F27 9 Phase 2: the write API is built and tested here, and is not switched on."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("write_api", ROOT / "cloudrun" / "write-api" / "server.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
TOKEN = "t" * 30
GOOD = {"action": "decision", "brand": "swoveralls", "tab": "Decisions", "values": {"id": "BR-1", "decision": "approve"}}


def call(body, token=TOKEN, guard=None, writer=None, method="POST", path="/write"):
    wrote = []
    guard = guard or W.Guard(TOKEN)
    st, out = W.handle(method, path, {"Authorization": f"Bearer {token}"}, json.dumps(body).encode(), guard, writer or (lambda b, t, r: wrote.append((b, t, r))))
    return st, out, wrote


def test_a_valid_decision_is_written_to_the_listed_tab_in_the_listed_column_order():
    st, out, wrote = call(GOOD)
    assert st == 200 and out["ok"] and wrote == [("swoveralls", "Decisions", ["BR-1", "approve", "", ""])]


def test_a_wrong_token_writes_nothing_and_ten_wrong_tokens_lock_the_caller():
    guard = W.Guard(TOKEN, clock=lambda: 0.0)
    for _ in range(10):
        st, _o, wrote = call(GOOD, token="x" * 30, guard=guard)
        assert st == 401 and wrote == []
    st, out, wrote = call(GOOD, guard=guard)
    assert st == 429 and wrote == [] and "locked" in out["error"]


def test_a_short_or_missing_service_token_refuses_every_write():
    st, out, wrote = call(GOOD, token="short", guard=W.Guard("short"))
    assert st == 401 and wrote == [] and "24" in out["error"]


def test_unlisted_actions_tabs_columns_and_brand_names_are_refused_with_the_reason():
    for body, word in [({**GOOD, "action": "delete"}, "unknown action"), ({**GOOD, "tab": "Secrets"}, "not writable"),
                       ({**GOOD, "values": {"id": "1", "formula": "=1"}}, "column(s) not writable"), ({**GOOD, "brand": "../x"}, "slug"), ({**GOOD, "values": {}}, "non-empty")]:
        st, out, wrote = call(body)
        assert st == 400 and word in out["error"] and wrote == [], (body, out)


def test_a_sheet_failure_is_a_502_that_says_what_failed():
    def boom(b, t, r):
        raise RuntimeError("quota")
    st, out, _w = call(GOOD, writer=boom)
    assert st == 502 and "quota" in out["error"]


def test_health_shows_no_secret_and_the_front_end_holds_no_token():
    st, out = W.handle("GET", "/healthz", {}, b"", W.Guard(TOKEN))
    assert st == 200 and TOKEN not in json.dumps(out)
    html = (ROOT / "platform-site" / "index.html").read_text()
    assert "Bearer" in html and TOKEN not in html and 'type="password"' in html
