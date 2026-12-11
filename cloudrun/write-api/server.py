"""The write API (F27 9, Phase 2): the ONE small service a web front end calls to change something. Sheets and Drive stay the data store; nothing here stores data itself.

Built, tested and NOT switched on: GitHub Actions + the Google Sheet stays the running platform until the owner says move. Runs on Google Cloud Run's free tier (scale to zero, one instance).
  GET  /healthz           -> {"ok": true, "writes": [...]}            (no secret, no data)
  POST /write             -> {"ok": true, ...}  header  Authorization: Bearer <WRITE_API_TOKEN>
                             body {"action": "decision", "brand": "<slug>", "tab": "Decisions", "values": {"id": "...", "decision": "approve"}}
Only the actions in ACTIONS can write, only into the tabs listed for them, and only the columns listed; anything else is refused with the reason. The Sheet itself is reached with the service account
already used by the Sheets sync (GOOGLE_SERVICE_ACCOUNT_JSON), through the Sheets API. The token is compared in constant time and ten wrong tokens in five minutes lock the caller for five minutes.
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
MAX_BODY = 8192
LOCK_AFTER, LOCK_WINDOW = 10, 300.0


class Guard:
    def __init__(self, token, clock=time.monotonic):
        self.token, self.clock, self.misses = token or "", clock, []

    def allowed(self, header):
        now = self.clock()
        self.misses = [t for t in self.misses if now - t < LOCK_WINDOW]
        if len(self.misses) >= LOCK_AFTER:
            return False, "locked: too many wrong tokens, wait five minutes"
        sent = header[7:] if str(header or "").startswith("Bearer ") else ""
        if not self.token or len(self.token) < 24:
            return False, "the service has no token of at least 24 characters configured, so it refuses every write"
        if not hmac.compare_digest(sent.encode(), self.token.encode()):
            self.misses.append(now)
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
    return {"brand": brand, "tab": body["tab"], "row": [str(values.get(c, ""))[:500] for c in rule["columns"]], "columns": list(rule["columns"])}, ""


def sheets_writer(brand, tab, row):
    """Append one row to the brand's Sheet tab through the Sheets API (the same service account and sheet map the sync uses)."""
    from contentintel import sheets as S
    key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not key:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not set on the service")
    client = S.connect(key)
    cfg = S.load_sheet_config(os.environ.get("SHEETS_CONFIG", "sheets.yaml"), [brand])
    sheet_id = cfg[brand] if isinstance(cfg, dict) else None
    if not sheet_id:
        raise RuntimeError(f"no sheet is configured for '{brand}'")
    client.open_by_key(sheet_id if isinstance(sheet_id, str) else getattr(sheet_id, "id", str(sheet_id))).worksheet(tab).append_row(row, value_input_option="USER_ENTERED")


def handle(method, path, headers, raw, guard, writer=sheets_writer):
    """(status, dict). Pure: the HTTP layer below only moves bytes."""
    if method == "GET" and path == "/healthz":
        return 200, {"ok": True, "writes": sorted(ACTIONS), "token_configured": bool(guard.token)}
    if method == "POST" and path == "/write":
        ok, why = guard.allowed(headers.get("Authorization", ""))
        if not ok:
            return (429 if why.startswith("locked") else 401), {"ok": False, "error": why}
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
        except Exception as exc:                                                       # noqa: BLE001 - say what failed, never a secret
            return 502, {"ok": False, "error": f"the Sheet write failed: {type(exc).__name__}: {str(exc)[:200]}"}
        return 200, {"ok": True, "wrote": {"brand": clean["brand"], "tab": clean["tab"], "columns": clean["columns"]}}
    return 404, {"ok": False, "error": "not found"}


def make_handler(guard, writer=sheets_writer):
    class H(BaseHTTPRequestHandler):
        def _go(self, method):
            n = min(int(self.headers.get("Content-Length") or 0), MAX_BODY + 1)
            status, out = handle(method, self.path, self.headers, self.rfile.read(n) if n else b"", guard, writer)
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", os.environ.get("ALLOWED_ORIGIN", ""))
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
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
