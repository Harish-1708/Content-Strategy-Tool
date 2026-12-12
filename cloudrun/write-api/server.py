"""The write API (F27 9, Phase 2): the ONE small service a web front end calls to change something. Sheets and Drive stay the data store; nothing here stores data itself.

Built, tested and NOT switched on: GitHub Actions + the Google Sheet stays the running platform until the owner says move. Runs on Google Cloud Run's free tier (scale to zero, one instance).
  GET  /healthz           -> {"ok": true, "writes": [...], "reads": [...]}   (no secret, no data)
  GET  /read?brand=&tab=  -> {"ok": true, "rows": [...]}   the last rows of Decisions or Controls (same Bearer token)
  POST /write             -> {"ok": true, ...}  header  Authorization: Bearer <WRITE_API_TOKEN>
                             body {"action": "decision", "brand": "<slug>", "tab": "Decisions", "values": {"id": "...", "decision": "approve"}}
Only the actions in ACTIONS can write, only into the tabs listed for them, and only the columns listed; anything else is refused with the reason. The Sheet itself is reached with the service account
already used by the Sheets sync (GOOGLE_SERVICE_ACCOUNT_JSON), through the Sheets API. The token is compared in constant time and ten wrong tokens from ONE address in five minutes lock THAT address for five minutes (the owner on another address is not locked out). The write is RAW and a value that starts like a formula is neutralised; a missing Decisions/Controls tab is created with its header row, and a tab with another header is refused.
"""
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ACTIONS = {
    "decision": {"tabs": ("Decisions",), "columns": ("id", "decision", "note", "by")},
    "control": {"tabs": ("Controls",), "columns": ("key", "value", "by")},
}
READABLE = ("Decisions", "Controls")
MAX_BODY = 8192
LOCK_AFTER, LOCK_WINDOW = 10, 300.0


def header_for(tab):
    """The header row a writable tab must have: 'at' (set by the service, UTC) then the tab's columns."""
    for rule in ACTIONS.values():
        if tab in rule["tabs"]:
            return ["at"] + list(rule["columns"])
    return []


def neutralise(value):
    """F28 R9: a value is text, never a formula. The Sheets write is RAW (no parsing at all) AND a value that starts like a formula gets a leading apostrophe, so a copy into another sheet stays text too."""
    v = str(value)[:500]
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


class Guard:
    """The token check with a lock-out PER CALLER (F28 R9): ten wrong tokens from one address lock THAT address for five minutes; the owner on another address is not locked out, and a caller who is locked cannot even test a token."""
    def __init__(self, token, clock=time.monotonic):
        self.token, self.clock, self.misses = token or "", clock, {}

    def allowed(self, header, caller="unknown"):
        now = self.clock()
        mine = [t for t in self.misses.get(caller, []) if now - t < LOCK_WINDOW]
        self.misses[caller] = mine
        if len(mine) >= LOCK_AFTER:
            return False, "locked: too many wrong tokens from this address, wait five minutes"
        sent = header[7:] if str(header or "").startswith("Bearer ") else ""
        if not self.token or len(self.token) < 24 or len(set(self.token)) < 10:
            return False, "the service has no strong token (24+ characters, at least 10 different ones) configured, so it refuses every write"
        if not hmac.compare_digest(sent.encode(), self.token.encode()):
            mine.append(now)
            return False, "wrong token"
        return True, ""


def validate(body):
    """(clean_row_or_None, reason). Whitelist only: action, tab and columns must be listed."""
    if not isinstance(body, dict):
        return None, "the body must be a JSON object"
    rule = ACTIONS.get(body.get("action"))
    if not rule:
        return None, f"unknown action '{body.get('action')}' (allowed: {', '.join(ACTIONS)})"
    if body.get("tab") not in rule["tabs"]:
        return None, f"the tab '{body.get('tab')}' is not writable by '{body['action']}' (allowed: {', '.join(rule['tabs'])})"
    brand = str(body.get("brand") or "")
    if not brand or not all(c.isalnum() or c in "-_" for c in brand):
        return None, "brand must be a slug"
    values = body.get("values")
    if not isinstance(values, dict) or not values:
        return None, "values must be a non-empty object"
    extra = sorted(set(values) - set(rule["columns"]))
    if extra:
        return None, f"column(s) not writable: {', '.join(extra)} (allowed: {', '.join(rule['columns'])})"
    return {"brand": brand, "tab": body["tab"], "row": [neutralise(values.get(c, "")) for c in rule["columns"]], "columns": list(rule["columns"])}, ""


def _sheet(brand):
    """The brand's spreadsheet through the SAME service account and sheets.yaml the Sheets sync uses. contentintel.sheets.connect returns (client, service_account_email): the CLIENT is the first item."""
    from contentintel import sheets as S
    key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not key:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not set on the service")
    client, _email = S.connect(key)
    import yaml
    path = os.environ.get("SHEETS_CONFIG", "sheets.yaml")
    known = list(((yaml.safe_load(open(path, encoding="utf-8")) or {}).get("sheets") or {}))                     # load_sheet_config refuses a brand it was not told about, so it is told every brand the file names
    ids = S.load_sheet_config(path, known)
    sheet_id = ids.get(brand)
    if not sheet_id:
        raise RuntimeError(f"no sheet is configured for '{brand}'")
    return client.open_by_key(sheet_id)


def ensure_tab(book, tab):
    """The tab, created with its header row when it is missing; a tab that exists with a DIFFERENT header is refused (nothing is written into a tab of another shape)."""
    header = header_for(tab)
    try:
        ws = book.worksheet(tab)
    except Exception as exc:                                                              # noqa: BLE001 - gspread.WorksheetNotFound, matched by name so the tests need no gspread
        if type(exc).__name__ != "WorksheetNotFound":
            raise
        ws = book.add_worksheet(title=tab, rows=1000, cols=len(header))
        ws.update([header], "A1", value_input_option="RAW")
        return ws
    have = [str(x) for x in (ws.row_values(1) or [])][:len(header)]
    if have != header:
        raise RuntimeError(f"the tab '{tab}' exists with a different header ({have}); refusing to write into it (expected {header})")
    return ws


def sheets_writer(brand, tab, row):
    """Append one row (UTC time first) to the brand's tab. RAW: nothing in the row is ever parsed as a formula."""
    from datetime import datetime, timezone
    ws = ensure_tab(_sheet(brand), tab)
    ws.append_row([datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")] + list(row), value_input_option="RAW")


def sheets_reader(brand, tab, limit=50):
    """The last `limit` rows of a readable tab, newest first, as dicts."""
    ws = ensure_tab(_sheet(brand), tab)
    rows = ws.get_all_values()
    head, body = (rows[0], rows[1:]) if rows else (header_for(tab), [])
    return [dict(zip(head, r)) for r in body[-limit:]][::-1]


def handle(method, path, headers, raw, guard, writer=sheets_writer, reader=sheets_reader, caller="unknown"):
    """(status, dict). Pure: the HTTP layer below only moves bytes."""
    from urllib.parse import parse_qs, urlparse
    url = urlparse(path)
    if method == "OPTIONS":
        return 204, {}
    if method == "GET" and url.path == "/healthz":
        return 200, {"ok": True, "writes": sorted(ACTIONS), "reads": list(READABLE), "token_configured": bool(guard.token)}
    if method in ("POST", "GET") and url.path in ("/write", "/read"):
        ok, why = guard.allowed(headers.get("Authorization", ""), caller)
        if not ok:
            return (429 if why.startswith("locked") else 401), {"ok": False, "error": why}
        if url.path == "/read":
            q = parse_qs(url.query)
            brand, tab = (q.get("brand") or [""])[0], (q.get("tab") or [""])[0]
            if tab not in READABLE or not brand or not all(c.isalnum() or c in "-_" for c in brand):
                return 400, {"ok": False, "error": f"read needs a brand slug and a tab from: {', '.join(READABLE)}"}
            try:
                limit = max(1, min(200, int((q.get("limit") or ["50"])[0])))
                return 200, {"ok": True, "brand": brand, "tab": tab, "rows": reader(brand, tab, limit)}
            except Exception as exc:                                                       # noqa: BLE001
                return 502, {"ok": False, "error": f"the Sheet read failed: {type(exc).__name__}: {str(exc)[:200]}"}
        if len(raw) > MAX_BODY:
            return 413, {"ok": False, "error": "body too large"}
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return 400, {"ok": False, "error": "the body is not JSON"}
        clean, reason = validate(body)
        if clean is None:
            return 400, {"ok": False, "error": reason}
        try:
            writer(clean["brand"], clean["tab"], clean["row"])
        except Exception as exc:                                                           # noqa: BLE001 - say what failed, never a secret
            return 502, {"ok": False, "error": f"the Sheet write failed: {type(exc).__name__}: {str(exc)[:200]}"}
        return 200, {"ok": True, "wrote": {"brand": clean["brand"], "tab": clean["tab"], "columns": ["at"] + clean["columns"]}}
    return 404, {"ok": False, "error": "not found"}


def make_handler(guard, writer=sheets_writer, reader=sheets_reader):
    class H(BaseHTTPRequestHandler):
        def _go(self, method):
            n = min(int(self.headers.get("Content-Length") or 0), MAX_BODY + 1)
            caller = (self.headers.get("X-Forwarded-For") or self.client_address[0] or "unknown").split(",")[0].strip()                    # Cloud Run puts the caller's address first
            status, out = handle(method, self.path, self.headers, self.rfile.read(n) if n else b"", guard, writer, reader, caller)
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", os.environ.get("ALLOWED_ORIGIN", ""))
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._go("GET")

        def do_POST(self):
            self._go("POST")

        def do_OPTIONS(self):
            self._go("OPTIONS")

        def log_message(self, *a):
            pass
    return H


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), make_handler(Guard(os.environ.get("WRITE_API_TOKEN", "")))).serve_forever()
