"""Keeps one Google spreadsheet per brand in step with the catalogue data.

One service account serves every brand. For each brand the tool makes sure these tabs
exist, creating any that are missing:
  Products   one row per product (matched by product_id)
  Variants   one row per size/colour (matched by variant_id)
  Changes    every detected change, appended once
  Status     whether the catalogue can be trusted right now, and when it last synced

Rules that protect people's work
  * The tool owns only the columns it knows by name. Any column you add (Notes, Owner,
    anything) is never read, overwritten or reordered. Columns may sit anywhere.
  * Rows are matched by id, never by position, so sorting or filtering is safe.
  * Existing rows are updated in place; new products go to the bottom.
  * A product that leaves the catalogue keeps its row and is marked, never deleted.
  * Only cells whose value actually changed are written, so a quiet day writes almost
    nothing (just the Status tab).
Missing auto columns are added to the right of the existing ones.
"""
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import gspread
import requests
import yaml
from gspread.utils import ValueInputOption, ValueRenderOption

from .export import PRODUCT_COLUMNS, VARIANT_COLUMNS, product_rows, variant_rows
from . import benchmarks as bench
from . import health as health_mod
from . import ideabank as ib
from . import idea_decisions as IDS          # ANSWERS-5: who decided each Idea Bank row, the decision history, the AI auto-decide
from .collectors import collected_rows
from .research import research_sources
from .sync import catalogue_state, describe_event

PRODUCTS, VARIANTS, CHANGES, STATUS = "Products", "Variants", "Changes", "Status"
RESEARCH = "Research"
COLLECTED = "Collected"
BENCHMARKS = "Benchmarks"
COLLECTOR_HEALTH = "Collector Health"
IDEABANK, REQUESTS, BRIEFS, REJECTED = "Idea Bank", "Requests", "Briefs", "Rejected"
REQUEST_COLUMNS = ["request_id", "created", "status", "text", "region", "formats", "tools", "plan", "items_added", "run_notes"]
BRIEF_COLUMNS = ["brief_id", "created", "brief", "ask", "status", "items", "violations", "models", "drive_link"]
DECISIONS = ("Use", "Maybe", "Skip")
BENCHMARK_COLUMNS = ["name", "kind", "status", "page_id", "page_name", "page_followers", "reason", "candidates",
                     "checked_at", "source", "fit_check"]          # ANSWERS-11: fit_check = the benchmark checker's verdict and reason (kept / AUTO-SKIPPED / NEEDS YOU), or "decided by you"
CHANGE_COLUMNS = ["event_id", "at", "type", "product_id", "title", "handle", "summary"]
RESEARCH_COLUMNS = ["source_id", "title", "url", "domain", "published", "first_seen", "last_seen",
                    "times_seen", "providers", "purposes", "queries", "best_rank", "snippet"]
COLLECTED_COLUMNS = ["item_id", "source", "handle", "title", "text", "url", "posted_at", "likes",
                     "comments", "shares", "views", "saves", "reach", "days_running", "variants",
                     "engagement_pct", "signal", "media_url", "details", "first_seen", "last_seen", "times_seen", "queries"]
STARTER_MANUAL = {PRODUCTS: ["Notes"], RESEARCH: ["Review"], COLLECTED: ["Review"], BENCHMARKS: ["Review"],
                  IDEABANK: ["Decision", "Notes"], REQUESTS: ["Changes"], BRIEFS: ["Feedback"], REJECTED: ["Rescue"]}   # added only when a tab is brand new
STAMP = "last_updated"                          # when the tool last changed that row

NUMERIC = {"outlier", "followers_change_pct", "price_min", "price_max", "price", "compare_at_price", "engagement_pct", "success_rate_7d", "avg_items", "multiple", "trend_multiple", "views_per_day", "spend_this_month_usd"}
INTEGER = {"variant_count", "image_count", "times_seen", "best_rank", "likes", "comments", "shares", "attempts_7d", "acceptance_items",
           "views", "saves", "reach", "days_running", "variants", "page_followers", "score", "fit", "idea", "assets", "violations", "items_added",
           "products", "collections", "on_sale_products", "events_7d", "median", "approved_models", "requests_today", "daily_limit", "left_today", "requests_this_month",
           "failures_this_month", "tokens_today", "days_left", "http_status", "html_chars", "text_chars", "chars", "public_chars", "session_chars", "followers", "followers_change", "following", "employees"}
BOOLEAN = {"excluded", "in_stock", "on_sale", "available"}

_BLANK_TABS = ("Sheet1", "Sheet 1")
_RETRY_CODES = {429, 500, 502, 503}
_CHUNK = 400
_SLEEP = time.sleep


class SheetsError(Exception):
    """A problem a person can fix (sharing, a missing key, a renamed id column)."""


class DriveQuotaError(SheetsError):
    """Google refused because the service account has no Drive storage of its own."""


# ---------------------------------------------------------------------------------------
# configuration and connection

def _extract_id(value):
    value = (value or "").strip()
    match = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", value)
    return match.group(1) if match else value


def load_sheet_config(path, known_slugs):
    """sheets.yaml maps a brand to an existing spreadsheet id (or its full URL). Optional."""
    path = Path(path)
    if not path.is_file():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    extra = set(raw) - {"sheets"}
    if extra:
        raise SheetsError(f"{path}: unknown keys {sorted(extra)}")
    sheets = raw.get("sheets") or {}
    if not isinstance(sheets, dict):
        raise SheetsError(f"{path}: 'sheets' must be a list of brand: id pairs")
    out = {}
    for slug, value in sheets.items():
        if slug not in known_slugs:
            raise SheetsError(f"{path}: unknown brand {slug!r}. Known: {sorted(known_slugs)}")
        if value is not None and not isinstance(value, str):
            raise SheetsError(f"{path}: the id for {slug!r} must be text")
        out[slug] = _extract_id(value) or None
    seen = {}
    for slug, sid in out.items():                                                   # F15 item 17: two brands on one spreadsheet would show one link for all of them in the summary and mix their rows
        if sid and sid in seen:
            raise SheetsError(f"{path}: {slug!r} and {seen[sid]!r} name the same spreadsheet ({sid}); each brand needs its own")
        if sid:
            seen[sid] = slug
    return out


def parse_folder_id(text):
    """A Drive folder id, or the folder's full URL. Blank means none."""
    text = (text or "").strip()
    match = re.search(r"/folders/([A-Za-z0-9_-]+)", text)
    return (match.group(1) if match else text) or None


def parse_emails(text):
    return [e.strip() for e in (text or "").replace(";", ",").split(",") if e.strip()]


def connect(key_json):
    """Return (client, service_account_email). Never echoes the key."""
    try:
        info = json.loads(key_json)
    except (TypeError, ValueError) as exc:
        raise SheetsError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON. "
                          "Paste the whole key file into the secret.") from exc
    if not isinstance(info, dict) or not info.get("client_email") or not info.get("private_key"):
        raise SheetsError("GOOGLE_SERVICE_ACCOUNT_JSON is not a service account key "
                          "(it needs client_email and private_key).")
    return gspread.service_account_from_dict(info), info["client_email"]


def _is_storage_quota(exc):
    text = (str(exc) + " " + str(getattr(exc, "error", ""))).lower()
    return getattr(exc, "code", None) == 403 and ("storage quota" in text or "storagequotaexceeded" in text)


def _api_message(exc):
    code = getattr(exc, "code", None)
    text = str(exc)
    hint = ""
    if code in (403, 404):
        hint = (" Check the spreadsheet is shared with the service account as Editor, and that "
                "the Google Sheets API (and the Google Drive API, for auto-created sheets) is "
                "enabled for its Google Cloud project.")
    return f"Google said: {text}.{hint}"


# Google allows 60 write requests a minute per user. Waiting a few seconds after a 429 only fails again: the allowance comes back with the
# minute. So writes are paced to stay under it, and a 429 that happens anyway is waited out for a whole quota window.
WRITES_PER_MINUTE = 45
_WRITES = {"update", "batch_update", "append_rows", "delete_rows", "insert_rows", "resize", "freeze", "format", "clear", "batch_clear",
           "update_title", "add_worksheet", "share", "create"}
_RATE_WAITS = (20, 65, 65, 65, 65)            # seconds before each retry of a refused READ (a refused write waits out a full minute instead)
_TEMP_WAITS = (2, 4, 8, 16, 32)               # and of a temporary error (500, 502, 503)


class WritePacer:
    """Waits before the write that would be one too many in a minute. After a pause it counts the pause as time passed, so a no-op sleep in
    a test still moves on instead of waiting for ever."""

    def __init__(self, limit=WRITES_PER_MINUTE, window=60.0, clock=time.monotonic):
        self.limit, self.window, self.clock, self.skew, self.stamps = limit, window, clock, 0.0, []

    def _now(self):
        return self.clock() + self.skew

    def wait(self):
        now = self._now()
        self.stamps = [t for t in self.stamps if now - t < self.window]
        if len(self.stamps) >= self.limit:
            pause = self.window - (now - self.stamps[0]) + 1
            _SLEEP(pause)
            self.skew += pause
            now = self._now()
            self.stamps = [t for t in self.stamps if now - t < self.window]
        self.stamps.append(now)

    def spent(self):
        """Google refused a write for quota: this minute's allowance is gone, whatever we counted."""
        self.stamps = [self._now()] * self.limit


_PACER = WritePacer()


def _call(fn, *args, **kwargs):
    """Call the Google API, pacing writes under the quota and retrying rate limits and temporary errors."""
    write = getattr(fn, "__name__", "") in _WRITES
    attempt = 0
    while True:
        if write:
            _PACER.wait()
        try:
            return fn(*args, **kwargs)
        except gspread.exceptions.APIError as exc:
            if _is_storage_quota(exc):
                raise DriveQuotaError(
                    "Google says the service account has no Drive storage left, so it cannot "
                    "create files. Use spreadsheets created in your own Drive instead.") from exc
            code = getattr(exc, "code", None)
            waits = _RATE_WAITS if code == 429 else _TEMP_WAITS
            if code not in _RETRY_CODES or attempt >= len(waits):
                raise SheetsError(_api_message(exc)) from exc
            if code == 429 and write:
                _PACER.spent()                    # the pacer's next wait is a whole minute, which is what a refused write needs
            else:
                _SLEEP(waits[attempt])            # a refused read, or a temporary error
            attempt += 1


# ---------------------------------------------------------------------------------------
# values

def _plain(value):
    """A value from the observatory as the text the typing step expects: true/false in lower case, nothing as empty."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else value


def _observatory_tabs(brand, store, now, report):
    """The competitor tabs, or none. A problem here is written in the run's notes and never stops the rest of the sheet."""
    try:
        from .observatory import report as obs_report
        from .observatory.snapshots import SnapshotStore
        from . import services
        snaps = SnapshotStore(store.data_dir)
        tabs = obs_report.sheet_tabs(brand, store, snaps, now, services.load_settings(None, store.data_dir))
        from .observatory import social_profiles
        social = social_profiles.sheet_tab(obs_report.read_brand_sites(store, brand.slug), snaps)           # what the public profiles of the watched competitors show
        return tabs + ([social] if social else [])
    except ImportError:
        return []
    except Exception as exc:
        report.notes.append(f"Competitor tabs skipped: {exc}")
        return []


def _read_competitor_decisions(spreadsheet, brand, store, now, report, dry_run):
    """Before the tabs are rewritten, read what a person typed in the Competitors tab's Decision column (monitor, stop, reset) and record it. Never stops the sheet update."""
    try:
        from .observatory import report as obs_report
    except ImportError:
        return
    try:
        if "Competitors" not in [w.title for w in _call(spreadsheet.worksheets)]:         # through _call: a refused read (429) is waited out and retried, never given up on
            report.notes.append("Competitor decisions read from the sheet: 0 (no Competitors tab in this sheet yet: nothing to read, no competitor has been found for this brand)")
            return
        values = _call(_call(spreadsheet.worksheet, "Competitors").get_all_values)
        n = obs_report.apply_sheet_decisions(values, store, brand.slug, now, save=not dry_run)
        report.notes.append(f"Competitor decisions read from the sheet: {n} (Competitors tab: {max(0, len(values) - 1)} row(s) read)")
    except Exception as exc:
        report.notes.append(f"Competitor decisions not read: {exc}")


CANON_TAB_TITLE, CLAIMS_TAB_TITLE = "Canon", "Claims"
CANON_CHOICES = ["approve", "reject"]
CLAIM_CHOICES = ["verified", "blocked", "unverified", "conflicted"]


def _canon_tabs(brand, store, now, report):
    """The Canon and Claims tabs (the registries, Batch 2): none before the brand has registry events. Never stops the rest of the sheet."""
    try:
        from . import canon
        return canon.sheet_tabs(store.data_dir, brand.slug, pending_text=getattr(report, "pending_canon_text", None))
    except Exception as exc:
        report.notes.append(f"Canon and Claims tabs skipped: {exc}")
        return []


def _method_tabs(brand, store, now, report):
    """FOLLOW-UP 60 item 4: the Methods tab (Primary against AI, counted from the brand's Idea Bank). Never stops the rest of the sheet."""
    try:
        from . import method_rollup as MR
        bank = ib.normalise_bank(store.read_ideabank(brand.slug))
        return [MR.sheet_tab(store.data_dir, brand.slug, bank)]                                        # FOLLOW-UP 65 item 4: ALWAYS written (Primary and AI rows exist even with nothing counted yet), so the tab and its proof line appear on the first Sheets update
    except Exception as exc:                                                                   # noqa: BLE001
        report.notes.append(f"Methods tab skipped: {exc}")
        return []


def _read_canon_decisions(spreadsheet, brand, store, now, report, dry_run, clear=True):
    """Read the owner's Decision column in the Canon and Claims tabs (approve / reject, verified / blocked ...) and record it, before the tabs are rewritten. Only the owner can approve canon or verify a
    claim: this is the one place those decisions enter. Never stops the sheet update."""
    if spreadsheet is None:                                                                  # a dry run before the sheet exists: nothing to read
        return
    try:
        from . import canon
        titles = [w.title for w in _call(spreadsheet.worksheets)]
        if canon.CANON_TAB not in titles and canon.CLAIMS_TAB not in titles:
            return
        if not canon.Registry(store.data_dir, brand.slug).state()["claims"] and not canon.Registry(store.data_dir, brand.slug).state()["canon"]:
            report.notes.append("Canon and Claims tabs exist in the sheet but this brand has no registry events: the tabs are left as they are (nothing was removed)")      # M164
        read = lambda title: canon.rows_from_sheet(_call(_call(spreadsheet.worksheet, title).get_all_values)) if title in titles else []      # noqa: E731
        canon_rows, claim_rows = read(canon.CANON_TAB), read(canon.CLAIMS_TAB)
        if dry_run:
            report.notes.append(f"Canon and Claims decisions: {max(0, len(canon_rows) - 1)} + {max(0, len(claim_rows) - 1)} row(s) seen (dry run: none applied)")
            return
        done = canon.Registry(store.data_dir, brand.slug).owner_decisions(canon_rows, claim_rows, at=now)
        report.pending_canon_text = done.get("pending_text") or {}                                 # kept for the rewrite of the Canon tab that follows
        cleared, clear_note = 0, ""
        try:
            for title, key in ((canon.CANON_TAB, "canon"), (canon.CLAIMS_TAB, "claims")) if clear else ():          # ANSWERS-8: the Brief's live read applies decisions but leaves the cells for the Sheets update (which also rewrites the Status column)                # a decision that is now reflected in the Status column is cleared from the Decision cell
                if title in titles and done["settled"][key]:
                    cleared += _clear_settled_decisions(_call(spreadsheet.worksheet, title), set(done["settled"][key]))
        except Exception as exc:                                                                         # noqa: BLE001 - the decisions are applied and recorded; only the tidy-up failed
            clear_note = f"Canon and Claims: applied Decision cell(s) could not be cleared ({exc.__class__.__name__}); the decisions themselves were applied"
        if cleared:
            report.notes.append(f"Canon and Claims: {cleared} applied Decision cell(s) cleared (the Status column shows the result)")
        report.notes.append(f"Canon and Claims decisions read from the sheet: {done['applied']} applied" + (f"; {len(done['ignored'])} ignored: {'; '.join(done['ignored'][:3])}" + (f" (and {len(done['ignored']) - 3} more)" if len(done["ignored"]) > 3 else "") if done["ignored"] else ""))
        if clear_note:
            report.notes.append(clear_note)
    except Exception as exc:
        report.notes.append(f"Canon and Claims decisions not read: {exc}")


def _read_controls(spreadsheet, brand, store, now, report, dry_run):
    """Read the values a person changed in the Controls tab (on/off, numbers, text) and record them, before the tab is rewritten. Never stops the sheet update."""
    if spreadsheet is None:                                      # a dry run for a sheet that does not exist yet has nothing to read
        return
    try:
        from . import services
        if services.CONTROLS_TAB not in [w.title for w in _call(spreadsheet.worksheets)]:
            report.notes.append("Controls read from the sheet: 0 change(s) (no Controls tab in this sheet yet: nothing to read)")
            return
        settings = services.load_settings(None, store.data_dir)
        values = _call(_call(spreadsheet.worksheet, services.CONTROLS_TAB).get_all_values)
        changes, problems = services.apply_sheet_controls(values, settings, store.data_dir, now, save=not dry_run, sheet_id=brand.slug)
        report.notes.append(f"Controls read from the sheet: {len(changes)} change(s) ({max(0, len(values) - 1)} row(s) read)" + (": " + "; ".join(changes) if changes else ""))
        for p in problems:
            report.notes.append(f"Controls: {p}; the value was left as it was")
    except Exception as exc:
        report.notes.append(f"Controls not read: {exc}")


def _controls_tabs(brand, store, now, report):
    """The Controls tab: the platform's shared-service settings, editable in the sheet. Never stops the rest of the sheet."""
    try:
        from . import services
        return [services.sheet_tab(services.load_settings(None, store.data_dir), store.data_dir, now, sheet_id=brand.slug)]
    except Exception as exc:
        report.notes.append(f"Controls tab skipped: {exc}")
        return []


def _connection_tabs(store, now, report):
    """The Connections Health tab. Never stops the rest of the sheet."""
    try:
        from . import connections, services
        import os as _os
        _os.environ.setdefault("CONTENTINTEL_DATA_DIR", str(store.data_dir))
        return [connections.sheet_tab(services.load_settings(None, store.data_dir), now)]
    except Exception as exc:
        report.notes.append(f"Connections Health tab skipped: {exc}")
        return []


def _session_tabs(store, now, report):
    """The Sessions and Session Reads tabs: a readable copy of the stored-login-session record (data/_shared/sessions_health.json and sessions_reads.json), or none before the first check.
    Never stops the rest of the sheet."""
    try:
        from . import session_live as SL
        from pathlib import Path as _Path
        shared = _Path(store.data_dir) / "_shared"
        return SL.sheet_tabs(SL.SessionLedger(shared / "sessions_health.json"), SL.ReadLog(shared / "sessions_reads.json"))
    except Exception as exc:
        report.notes.append(f"Sessions tabs skipped: {exc}")
        return []


def _ai_tabs(store, now, report):
    """The AI Gateway Health tab, or none (no AI layer files, or nothing switched on or used). Never stops the rest of the sheet."""
    try:
        from .ai import registry as ai_registry
        from .ai import sheetrows as ai_rows
        from .ai import usage as ai_usage
        from pathlib import Path as _Path
        if not _Path("ai_providers.yaml").is_file():
            return []
        spec = ai_rows.tab(ai_registry.load_registry("ai_providers.yaml"), ai_usage.UsageLedger(_Path(store.data_dir) / "_shared" / "ai_usage.json"), store.read_health(), now)
        return [spec] if spec else []
    except ImportError:
        return []
    except Exception as exc:
        report.notes.append(f"AI Gateway Health tab skipped: {exc}")
        return []


def _typed(column, text):
    """The export rows are text. Sheets gets numbers and true/false where they belong."""
    if text is None or text == "":
        return ""
    text = str(text)
    if column in NUMERIC:
        try:
            return float(text)
        except ValueError:
            return text
    if column in INTEGER:
        try:
            return int(text)
        except ValueError:
            return text
    if column in BOOLEAN:
        return text == "true"
    return text


def _canon(value):
    if value is None or value == "":
        return ("s", "")
    if isinstance(value, bool):
        return ("b", value)
    if isinstance(value, (int, float)):
        return ("n", float(value))
    return ("s", str(value))


def _same(a, b):
    return _canon(a) == _canon(b)


def _col_letter(n):
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _a1(row, col):
    return f"{_col_letter(col)}{row}"


def event_id(event):
    blob = json.dumps({k: event.get(k) for k in ("at", "type", "product_id", "details")},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------------------
# report

@dataclass
class SheetReport:
    brand: str
    url: str = ""
    created_spreadsheet: bool = False
    tabs_created: list = field(default_factory=list)
    columns_added: dict = field(default_factory=dict)
    rows_updated: int = 0
    cells_updated: int = 0
    rows_added: int = 0
    rows_by_tab: dict = field(default_factory=dict)
    rows_marked_removed: int = 0
    events_added: int = 0
    notes: list = field(default_factory=list)
    dry_run: bool = False

    def _where(self):
        """' (Rejected 427)': which tabs the added rows went to, so a big number is never a mystery."""
        return " (" + ", ".join(f"{tab} {n}" for tab, n in self.rows_by_tab.items()) + ")" if self.rows_by_tab else ""

    def lines(self):
        out = [f"{self.brand}: {self.url or '(no spreadsheet yet)'}"]
        if self.dry_run:
            if self.created_spreadsheet:
                out.append("  would create a new spreadsheet")
            if self.tabs_created:
                out.append(f"  would create tabs: {', '.join(self.tabs_created)}")
            for tab, cols in self.columns_added.items():
                out.append(f"  would add columns to {tab}: {', '.join(cols)}")
            out.append(f"  would update {self.rows_updated} rows ({self.cells_updated} cells), "
                       f"add {self.rows_added} rows{self._where()}, mark {self.rows_marked_removed} as removed, "
                       f"add {self.events_added} change entries")
        else:
            if self.created_spreadsheet:
                out.append("  created a new spreadsheet")
            if self.tabs_created:
                out.append(f"  created tabs: {', '.join(self.tabs_created)}")
            for tab, cols in self.columns_added.items():
                out.append(f"  added columns to {tab}: {', '.join(cols)}")
            out.append(f"  updated {self.rows_updated} rows ({self.cells_updated} cells), "
                       f"added {self.rows_added} rows{self._where()}, marked {self.rows_marked_removed} as removed, "
                       f"new change entries: {self.events_added}")
        out.extend(f"  note: {n}" for n in self.notes)
        return out


# ---------------------------------------------------------------------------------------
# spreadsheet and tabs

def _ensure_shared(sp, store, slug, emails, info):
    """Spreadsheets the tool created are shared with the configured people; retried if needed."""
    done = set(info.get("shared_with", []))
    for email in emails:
        if email not in done:
            _call(sp.share, email, perm_type="user", role="writer", notify=False)
            done.add(email)
            info = {**info, "shared_with": sorted(done)}
            store.save_sheet_info(slug, info)
    return info


def resolve_spreadsheet(client, brand, store, config, emails, report, dry_run, bot_email,
                        folder_id=None):
    saved = store.load_sheet_info(brand.slug) or {}
    configured = config.get(brand.slug)
    sheet_id = configured or saved.get("spreadsheet_id")
    if sheet_id:
        try:
            sp = _call(client.open_by_key, sheet_id)
        except gspread.exceptions.SpreadsheetNotFound as exc:
            raise SheetsError(
                f"Spreadsheet {sheet_id} was not found. Share it with {bot_email} as Editor "
                f"(or remove the id from sheets.yaml to have a new one created).") from exc
        info = dict(saved)
        if info.get("spreadsheet_id") != sheet_id:
            info = {"spreadsheet_id": sheet_id, "url": sp.url, "created_by_tool": False}
            if not dry_run:
                store.save_sheet_info(brand.slug, info)
        report.url = f"https://docs.google.com/spreadsheets/d/{sp.id}"                  # F15 item 17: the link is built from THIS brand's own opened spreadsheet id, never from a shared value
        if info.get("created_by_tool") and not dry_run:
            _ensure_shared(sp, store, brand.slug, emails, info)
        return sp
    if not emails:
        raise SheetsError(
            f"No spreadsheet is set up for {brand.slug}. Either paste its id into sheets.yaml "
            f"(and share it with {bot_email}), or add the SHEET_SHARE_EMAIL secret so a new "
            f"one can be created and shared with you.")
    report.created_spreadsheet = True
    if dry_run:
        return None
    try:
        sp = _call(client.create, f"{brand.name} catalogue (auto-updated)", folder_id=folder_id)
    except DriveQuotaError as exc:
        raise SheetsError(
            f"Google will not let the service account create spreadsheets (it has no Drive "
            f"storage of its own). Create a blank spreadsheet for {brand.name} in your own "
            f"Google Drive, share it with {bot_email} as Editor, and paste its link next to "
            f"'{brand.slug}' in sheets.yaml. Alternatively set the SHEET_FOLDER_ID secret to a "
            f"Shared Drive folder the service account can add files to.") from exc
    info = {"spreadsheet_id": sp.id, "url": sp.url, "created_by_tool": True, "shared_with": []}
    store.save_sheet_info(brand.slug, info)
    report.url = sp.url
    _ensure_shared(sp, store, brand.slug, emails, info)
    return sp


def _is_blank(ws):
    values = _call(ws.get_all_values)
    return not any(str(c).strip() for row in values for c in row)


def _ensure_tab(sp, title, report, dry_run, created):
    """Return the worksheet called `title`, creating it if it is missing."""
    if sp is None:                                    # dry run, spreadsheet does not exist yet
        report.tabs_created.append(title)
        return None
    sheets = _call(sp.worksheets)
    for ws in sheets:
        if ws.title == title:
            return ws
    report.tabs_created.append(title)
    if (title == PRODUCTS and len(sheets) == 1 and sheets[0].title in _BLANK_TABS
            and _is_blank(sheets[0])):                # reuse the empty starter tab
        if dry_run:
            return None
        _call(sheets[0].update_title, title)
        created[title] = sheets[0]
        return sheets[0]
    if dry_run:
        return None
    ws = _call(sp.add_worksheet, title=title, rows=1000, cols=30)
    created[title] = ws
    return ws


def _prune_rows(spreadsheet, ws, key_col, remove_keys, protect=("Decision", "Notes")):
    """Delete the rows of removed items. A row where a person wrote a Decision or Notes is never deleted. All the deletions go to Google in
    ONE request (neighbouring rows as one range, last range first so the row numbers stay right): a request per row is what hit
    Google's write quota when a tidy removed 137 rows. Returns (rows deleted, rows kept because a person had written on them)."""
    values = _call(ws.get_all_values)
    header = [str(h) for h in (values[0] if values else [])]
    if key_col not in header:
        return 0, 0
    key_at = header.index(key_col)
    written = [header.index(c) for c in protect if c in header]
    doomed, kept = [], 0
    for row_no, row in enumerate(values[1:], start=2):
        key = str(row[key_at]).strip() if key_at < len(row) else ""
        if key in remove_keys:
            if any(i < len(row) and str(row[i]).strip() for i in written):
                kept += 1
            else:
                doomed.append(row_no)
    if doomed:
        doomed, moved, kept_now = _recheck_doomed(ws, values, doomed, key_col, protect)        # AUDIT-FIX C15
        kept += kept_now
        if moved or kept_now:
            print(f"sheet tidy ({ws.title}): {kept_now} row(s) a person wrote on since the read were kept; {moved} row(s) that moved or changed were left for the next run (rows are matched by key, never by an old row number)", flush=True)
    _delete_rows(spreadsheet, ws, doomed)
    return len(doomed), kept


def _recheck_doomed(ws, values, doomed, key_col, protect):
    """AUDIT-FIX C15: the rows to delete were chosen from a read made earlier, and a delete goes by ROW NUMBER: a person who sorts, filters, inserts a row or types a Decision in between would lose the wrong row.
    So, after waiting for the write slot (the pacer's wait is the long part of the window), the tab is read ONCE more and each doomed row is found again BY ITS KEY in that fresh read (at the same row number
    when its key is still there, else at the one row that now holds the key); a key that is gone or now appears twice elsewhere is left for the next run, and a row that now carries a Decision/Notes (protect)
    text is kept. Returns (fresh row numbers to delete, rows left because they moved, rows kept for new text)."""
    old_header = [str(h) for h in (values[0] if values else [])]
    old_key_at = old_header.index(key_col)
    _PACER.wait()                                                                       # take the write slot now, so the read below is the last look before the delete
    fresh = _call(ws.get_all_values)
    head = [str(h) for h in (fresh[0] if fresh else [])]
    if key_col not in head:
        return [], len(doomed), 0
    at = head.index(key_col)
    guard = [head.index(c) for c in protect if c in head]
    key_in = lambda rows, r: (str(rows[r - 1][at]).strip() if 0 < r - 1 < len(rows) and at < len(rows[r - 1]) else None)          # noqa: E731
    rows_of = {}
    for row_no in range(2, len(fresh) + 1):
        rows_of.setdefault(key_in(fresh, row_no), []).append(row_no)
    out, moved, kept = [], 0, 0
    for r in doomed:
        k = str(values[r - 1][old_key_at]).strip() if old_key_at < len(values[r - 1]) else ""
        hits = rows_of.get(k) or []
        target = r if key_in(fresh, r) == k else (hits[0] if len(hits) == 1 and hits[0] not in out else None)
        if target is None:
            moved += 1
        elif any(i < len(fresh[target - 1]) and str(fresh[target - 1][i]).strip() for i in guard):
            kept += 1
        elif target not in out:
            out.append(target)
    return sorted(out), moved, kept


def _delete_rows(spreadsheet, ws, row_numbers):
    """Delete the given 1-based rows in as few requests as possible (neighbouring rows as one range, last range first so the numbers stay right)."""
    ranges = []                                              # [first, last] of neighbouring rows, 1-based
    for row_no in sorted(row_numbers):
        if ranges and ranges[-1][1] == row_no - 1:
            ranges[-1][1] = row_no
        else:
            ranges.append([row_no, row_no])
    requests = [{"deleteDimension": {"range": {"sheetId": ws.id, "dimension": "ROWS", "startIndex": first - 1, "endIndex": last}}}
                for first, last in reversed(ranges)]
    for start in range(0, len(requests), 100):
        _call(spreadsheet.batch_update, {"requests": requests[start:start + 100]})


def _drop_unknown_rows(spreadsheet, ws, key_col, known_keys):
    """For a tab the tool owns completely (the Controls tab): delete the rows whose key is not one the tool knows any more (a control that was removed), so a stale row does not stay for ever.
    The header and rows with no key are never touched, and nothing is deleted when the tool knows no keys at all (that would be a failure to build the list, not a tab to empty).
    Returns the keys of the rows deleted."""
    if not known_keys:
        return []
    values = _call(ws.get_all_values)
    header = [str(h) for h in (values[0] if values else [])]
    if key_col not in header:
        return []
    key_at = header.index(key_col)
    doomed, dropped = [], []
    for row_no, row in enumerate(values[1:], start=2):
        key = str(row[key_at]).strip() if key_at < len(row) else ""
        if key and key not in known_keys:
            doomed.append(row_no)
            dropped.append(key)
    if doomed:
        _delete_rows(spreadsheet, ws, doomed)
    return dropped


def _clear_settled_decisions(ws, ids):
    """Clear the Decision cell of each row whose id is in `ids` (the decision was applied: the Status column holds the result). Only the Decision cell; Notes and every other cell stay. Returns how many were cleared."""
    values = _call(ws.get_all_values)
    if not values:
        return 0
    header = values[0]
    col = next((i for i, h in enumerate(header) if str(h).startswith("Decision")), None)
    if col is None:
        return 0
    letter = gspread.utils.rowcol_to_a1(1, col + 1).rstrip("0123456789")
    ranges = [f"{letter}{n}" for n, row in enumerate(values[1:], start=2) if row and str(row[0]) in ids and len(row) > col and str(row[col]).strip()]
    if ranges:
        _call(ws.batch_clear, ranges)
    return len(ranges)


def _decision_dropdown(sp, ws, choices=None):
    """A list on the Decision column (Use / Maybe / Skip for the Idea Bank; the words the Canon and Claims tabs understand for those), so a decision is picked, not typed."""
    header = _call(ws.get_all_values)[0]
    if "Decision" not in header and not any(str(h).startswith("Decision") for h in header):
        return
    col = header.index("Decision") if "Decision" in header else next(i for i, h in enumerate(header) if str(h).startswith("Decision"))
    rule = {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": d} for d in (choices or DECISIONS)]}, "showCustomUi": True, "strict": False}
    _call(sp.batch_update, {"requests": [{"setDataValidation": {
        "range": {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": 5000, "startColumnIndex": col, "endColumnIndex": col + 1},
        "rule": rule}}]})


def request_sheet_rows(requests):
    """The Requests tab: one row per request, with a one-line account of its plan."""
    from .planner import plan_summary
    rows = {}
    for r in requests:
        run = r.get("run") or {}
        rows[r["id"]] = {"request_id": r["id"], "created": r.get("created", ""), "status": r.get("status", ""), "text": r.get("text", ""),
                         "region": r.get("region", ""), "formats": ", ".join(r.get("formats") or []),
                         "tools": ", ".join(((r.get("plan") or {}).get("tools")) or r.get("allowed") or []), "plan": plan_summary(r.get("plan") or {}),
                         "items_added": len(run.get("items_added") or []), "run_notes": " | ".join((run.get("notes") or [])[:4])}
    return rows


def brief_sheet_rows(briefs):
    rows = {}
    for b in briefs:
        rows[b["id"]] = {"brief_id": b["id"], "created": b.get("created", ""), "brief": b.get("brief", ""), "ask": b.get("ask", ""),
                         "status": b.get("status", ""), "items": ", ".join(b.get("items") or []), "violations": len(b.get("violations") or []),
                         "models": ", ".join(b.get("models") or []), "drive_link": b.get("drive_link", "")}
    return rows


def _style_header(ws):
    _call(ws.freeze, rows=1)
    _call(ws.format, "1:1", {"textFormat": {"bold": True}})


def _header_proof(ws, slug, dry_run):
    """FOLLOW-UP 59 (Sheets #49 printed no proof of the five new columns): read the Idea Bank header row back from the sheet AFTER the write and say where the five
    appended columns sit and that the owner's Decision column is where it was. A failed read is said, never hidden, and never stops the update."""
    from . import ideabank as _ib
    new = ["priority"] + list(_ib.IDEABANK_COLUMNS[-5:])                                          # FOLLOW-UP 65 item 4: priority AND the five score/method columns are proved (the three Sheets read on 2026-12-20 had the five but no priority)
    if ws is None or dry_run:
        return f"header proof ({slug}): not read ({'dry run' if dry_run else 'no Idea Bank tab'}); the columns proved on a live update are {', '.join(new)}"
    try:
        head = [str(h) for h in (_call(ws.row_values, 1) or [])]
    except Exception as exc:                                                                       # noqa: BLE001 - the proof never stops the update
        return f"header proof ({slug}): could not read the header back ({type(exc).__name__})"
    pos = {c: head.index(c) + 1 for c in new if c in head}
    dec = head.index("Decision") + 1 if "Decision" in head else None
    ok = len(pos) == len(new)
    return (f"header proof ({slug}): columns proof {'OK' if ok else 'MISSING ' + ', '.join(c for c in new if c not in pos)}: "
            + ", ".join(f"{c}=col {n}" for c, n in pos.items()) + f"; Decision=col {dec if dec else 'not found'} (untouched: this tool only reads it); {len(head)} columns in all")


def _methods_proof(spreadsheet, slug, dry_run):
    """FOLLOW-UP 65 item 4: the Methods tab read back from the sheet AFTER the write: that it exists, which method rows it holds and their kept counts. Said on every update, 0 rows or not; a failed read is said, never hidden."""
    if spreadsheet is None or dry_run:
        return f"methods tab proof ({slug}): not read ({'dry run' if dry_run else 'no spreadsheet'}); the tab '{_method_title()}' is written on every update with a Primary row and an AI row"
    try:
        titles = [w.title for w in _call(spreadsheet.worksheets)]
        if _method_title() not in titles:
            return f"methods tab proof ({slug}): MISSING: no '{_method_title()}' tab in the sheet after the update"
        values = _call(_call(spreadsheet.worksheet, _method_title()).get_all_values)
    except Exception as exc:                                                                       # noqa: BLE001 - the proof never stops the update
        return f"methods tab proof ({slug}): could not read the tab back ({type(exc).__name__})"
    head = [str(h) for h in (values[0] if values else [])]
    rows = {str(r[0]): r for r in values[1:] if r and str(r[0]).strip()}
    kept = head.index("kept") if "kept" in head else None
    shown = ", ".join(f"{m} kept {rows[m][kept] if kept is not None and kept < len(rows[m]) else '?'}" for m in ("Primary", "AI") if m in rows)
    ok = "Primary" in rows and "AI" in rows
    return f"methods tab proof ({slug}): {'OK' if ok else 'INCOMPLETE'}: '{_method_title()}' tab present with {len(rows)} method row(s) ({shown or 'no Primary or AI row'}); the Decision column of the Idea Bank is only read, never written by this tab"


def _method_title():
    from . import method_rollup as MR
    return MR.TAB


def _sync_table(ws, *, tab, columns, rows_by_key, key_col, report, dry_run,
                starter_manual=(), update_existing=True, removed=None, stamp=None):
    """Bring one tab in line with `rows_by_key` without touching columns the tool doesn't own."""
    values = _call(ws.get_all_values, value_render_option=ValueRenderOption.unformatted) \
        if ws is not None else []
    header = [str(h) if h is not None else "" for h in (values[0] if values else [])]
    while header and header[-1] == "":
        header.pop()
    has_data = any(str(c).strip() for row in values for c in row)
    if has_data and key_col not in header:
        raise SheetsError(f"The {tab} tab has content but no '{key_col}' column, so rows cannot "
                          f"be matched. Nothing was written to it. Restore the header or "
                          f"delete the tab and run again.")
    new_header = list(header)
    added = []
    for col in columns:
        if col not in new_header:
            new_header.append(col)
            added.append(col)
    stamp_name, stamp_value = stamp if stamp else (None, None)
    if stamp_name and stamp_name not in new_header:
        new_header.append(stamp_name)
        added.append(stamp_name)
    if not has_data:
        for col in starter_manual:
            if col not in new_header:
                new_header.append(col)
                added.append(col)
    if added and header:
        report.columns_added[tab] = added
    index = {}
    for i, name in enumerate(new_header):
        index.setdefault(name, i)
    key_idx = index[key_col]

    existing = {}
    for row_no, row in enumerate(values[1:], start=2):
        if key_idx < len(row):
            key = "" if row[key_idx] is None else str(row[key_idx])
            if key and key not in existing:
                existing[key] = (row_no, row)

    cell_updates = []
    touched_rows = set()
    to_append = []
    for key, desired in rows_by_key.items():
        if key in existing:
            if not update_existing:
                continue
            row_no, row = existing[key]
            for col in columns:
                ci = index[col]
                old = row[ci] if ci < len(row) else ""
                if not _same(old, desired[col]):
                    cell_updates.append((row_no, ci + 1, desired[col]))
                    touched_rows.add(row_no)
        else:
            to_append.append([desired[n] if n in columns
                              else (stamp_value if n == stamp_name else "")
                              for n in new_header])

    marked = 0
    marked_cells = 0                                                                              # ANSWERS-10: label cells written (a removed row can have more than one), kept apart from the row count
    marked_rows = set()
    if removed and update_existing:
        marked_keys = set()
        for col_name, label_for in (removed if isinstance(removed, list) else [removed]):          # ANSWERS-10: one or more columns are labelled on a row whose item left (the Products tab also shows its catalogue status)
            ci = index[col_name]
            for key, (row_no, row) in existing.items():
                if key not in rows_by_key:
                    label = label_for(key)
                    old = row[ci] if ci < len(row) else ""
                    if not _same(old, label):
                        cell_updates.append((row_no, ci + 1, label))
                        marked_rows.add(row_no)
                        marked_cells += 1
                        if key not in marked_keys:
                            marked_keys.add(key)
                            marked += 1

    # Stamp every row the tool changed, and any row whose stamp is blank (older rows get the
    # time of the first run after the column appeared).
    stamp_cells = []
    if stamp_name and update_existing:
        si = index[stamp_name]
        for key, (row_no, row) in existing.items():
            old = row[si] if si < len(row) else ""
            if row_no in touched_rows or row_no in marked_rows or str(old).strip() == "":
                stamp_cells.append((row_no, si + 1, stamp_value))

    report.rows_updated += len(touched_rows)
    report.cells_updated += len(cell_updates) - marked_cells
    report.rows_added += len(to_append)
    if to_append:
        report.rows_by_tab[tab] = report.rows_by_tab.get(tab, 0) + len(to_append)
    report.rows_marked_removed += marked
    if dry_run or ws is None:
        return

    need_rows = len(values) + len(to_append) + 1
    need_cols = len(new_header)
    if ws.row_count < need_rows or ws.col_count < need_cols:
        _call(ws.resize, rows=max(ws.row_count, need_rows + 200),
              cols=max(ws.col_count, need_cols + 2))
    if new_header != header:
        _call(ws.update, values=[new_header], range_name=f"A1:{_a1(1, len(new_header))}")
    writes = cell_updates + stamp_cells
    if writes:
        writes = _recheck_rows(ws, writes, {row_no: key for key, (row_no, _row) in existing.items()}, key_col, new_header, tab, report)          # AUDIT-FIX C15
    for i in range(0, len(writes), _CHUNK):
        chunk = [{"range": _a1(r, c), "values": [[v]]} for r, c, v in writes[i:i + _CHUNK]]
        _call(ws.batch_update, chunk)
    for i in range(0, len(to_append), _CHUNK):
        _call(ws.append_rows, to_append[i:i + _CHUNK],
              value_input_option=ValueInputOption.raw, table_range="A1")


def _recheck_rows(ws, writes, key_of_row, key_col, header, tab, report):
    """AUDIT-FIX C15: the cell writes of _sync_table go by row numbers from the read at its start; a person who sorted, filtered or inserted rows since then would get tool columns written beside ANOTHER idea
    (and its human Decision). One more read, after waiting for the write slot, checks the key cell of every target row: a row whose key is still there is written as planned; a row that moved is written where
    its key now is (only when exactly one row holds it); a key that is gone or ambiguous is left for the next run; when the header itself changed (columns moved), no cell is written this time.
    Returns the writes to make, with fresh row numbers."""
    _PACER.wait()                                                                       # take the write slot now, so the read below is the last look before the writes
    render = ValueRenderOption.unformatted                                              # the same render as the read at the start of _sync_table
    fresh = _call(ws.get_all_values, value_render_option=render)
    head = [str(h) if h is not None else "" for h in (fresh[0] if fresh else [])]
    while head and head[-1] == "":
        head.pop()
    if head != list(header):
        report.notes.append(f"{tab}: the header changed while the sheet update ran, so {len(writes)} cell write(s) were left for the next run (columns are never written by an old position)")
        return []
    at = head.index(key_col)
    key_at = lambda r: ("" if not (0 < r - 1 < len(fresh)) or at >= len(fresh[r - 1]) or fresh[r - 1][at] is None else str(fresh[r - 1][at]))          # noqa: E731
    rows_of = {}
    for row_no in range(2, len(fresh) + 1):
        if key_at(row_no):
            rows_of.setdefault(key_at(row_no), []).append(row_no)
    out, left = [], 0
    for r, c, v in writes:
        k = key_of_row.get(r, "")
        hits = rows_of.get(k, [])
        if k and key_at(r) == k:
            out.append((r, c, v))
        elif k and len(hits) == 1:
            out.append((hits[0], c, v))
        else:
            left += 1
    if left:
        report.notes.append(f"{tab}: {left} cell write(s) were left for the next run: their row moved, was removed or now appears twice since the read (rows are matched by key, never by an old row number)")
    return out


CATALOGUE_STATUS_COLUMNS = ["catalogue_status", "status_since"]                                # ANSWERS-10


def _catalogue_status_cells(entry, record):
    """ANSWERS-10: the Products tab's catalogue_status and status_since cells for one product: the status the sync recorded in the registry; a product in the feed with no recorded status yet reads from the feed (available / out of stock)."""
    from .sync import catalogue_status_of
    return {"catalogue_status": catalogue_status_of(entry, record), "status_since": (entry or {}).get("status_since") or ""}


def shared_rows_review(data_dir, show=5):
    """ANSWERS I10 (owner decision, 29 Dec 2026: "show no-brand rows to Harish, don't auto-assign wrong client"): the rows collected with no brand (data/_shared/<area>/collected.jsonl), for the owner's review
    on every brand's Status tab. Read only: nothing here files a row under a brand. Returns '' when there are none, else the count by area and the first few rows as 'handle: title'."""
    import json as _json
    areas, shown, total = {}, [], 0
    for path in sorted(Path(data_dir, "_shared").glob("*/collected.jsonl")):
        try:
            with open(path, encoding="utf-8") as fh:
                batches = [_json.loads(line) for line in fh if line.strip()]
        except (OSError, ValueError):
            continue
        for batch in batches:
            for item in batch.get("items") or []:
                total += 1
                areas[path.parent.name] = areas.get(path.parent.name, 0) + 1
                if len(shown) < show:
                    shown.append(f"{str(item.get('handle') or 'unknown').strip()[:40]}: {' '.join(str(item.get('title') or item.get('url') or '').split())[:70]}")
    if not total:
        return ""
    return (f"{total} waiting for your review (" + ", ".join(f"{a} {n}" for a, n in areas.items()) + "): " + "; ".join(shown) + ("; ..." if total > len(shown) else "")
            + ". No brand uses them, and none is filed under a brand by itself: to keep a row for a brand, run the same search again with that brand chosen (Actions > Observatory)")


def _status_rows(brand, store, latest, registry, now):
    state = catalogue_state(brand.slug, store, now)
    records = (latest or {}).get("products", {})
    needs = sorted(r["title"] for r in records.values() if r["readiness"]["state"] == "needs_facts")
    dormant = [e for e in registry.values() if e.get("catalogue_status") == "dormant"]              # ANSWERS-10: once a product's status is recorded as dormant it is counted, not listed again every update
    gone = sorted(e["title"] for e in registry.values() if e["presence"] == "suspected_removed" and e.get("catalogue_status") != "dormant")
    notes = "; ".join(state["reasons"]) or "None"
    return [
        ["Brand", brand.name],
        ["Catalogue usable for generation", "Yes" if state["usable"] else "NO"],
        ["Notes", notes],
        ["Last good sync (UTC)", state.get("last_good_run_at") or "never"],
        ["Products in catalogue", len(records) if latest else ""],
        ["Products needing facts", f"{len(needs)}: {', '.join(needs)}" if needs else 0],
        ["Suspected removals", f"{len(gone)}: {', '.join(gone)}" if gone else 0],
        ["Dormant products", f"{len(dormant)} (gone from the store; status recorded in the Products tab's catalogue_status column; kept, never deleted)" if dormant else 0],          # ANSWERS-10
        ["Rows with no brand", shared_rows_review(store.data_dir) or 0],                                     # ANSWERS I10: shown to the owner for review, never filed under a brand by itself
        ["This sheet updated (UTC)", now],
        ["Source of truth", "The data folder in the GitHub repository. This sheet is a copy: "
                            "use only the extra columns you added."],
    ]


def _refresh_idea_decisions(spreadsheet, brand, store, report):
    """FOLLOW-UP 70 item 3: the Methods tab, the priority column and the shown order all use the owner's Decision column. Read it LIVE from the Idea Bank tab first (only read: the Decision and Notes cells are never written
    here), keep the last-good copy fresh, and say in the summary whether the live read or an older copy decided. A failed read says the age of the copy used."""
    if spreadsheet is None:
        report.notes.append("Idea Bank decisions: no sheet yet, so no Decision column to read (the saved copy, if any, is used and labelled)")
        return
    try:
        ws = _call(spreadsheet.worksheet, IDEABANK)
    except gspread.exceptions.WorksheetNotFound:
        report.notes.append("Idea Bank decisions read live: 0 (no Idea Bank tab in this sheet yet); Decision column unchanged: nothing is written to it")
        return
    except Exception as exc:                                                                    # noqa: BLE001
        report.notes.append(f"Idea Bank decisions NOT read live ({exc.__class__.__name__}); " + _cache_label(store, brand.slug))
        return
    try:
        got = ib.read_decisions(ws, call=_call)
        _save_decisions_cache(store, brand.slug, got)
        report.notes.append(f"Idea Bank decisions read live: {len(got)} decision(s) from the sheet just now; cache used: no; the Methods tab, the priority column and the shown order use them; the Decision and Notes columns are never written by this step")
        report.notes.append(_history_note(store, brand.slug, got))                                   # ANSWERS-5: who decided, and when a decision first appeared, kept as history
    except Exception as exc:                                                                    # noqa: BLE001 - a failed read never stops the sheet; the older copy is used and its date is said
        report.notes.append(f"Idea Bank decisions NOT read live ({str(exc)[:100]}); " + _cache_label(store, brand.slug))


def _cache_label(store, slug):
    cached = _load_decisions_cache(store, slug)
    return (f"the copy saved at {cached['saved_at']} ({len(cached['decisions'])} decision(s)) is used: it may be older than the sheet" if cached else "no saved copy exists either, so no decision is used this run")


def update_brand_sheet(brand, store, spreadsheet, now, dry_run=False, report=None, health_rows=None):
    """Sync one brand's spreadsheet. Returns a SheetReport."""
    report = report or SheetReport(brand=brand.slug, dry_run=dry_run)
    report.dry_run = dry_run
    if spreadsheet is not None and not report.url:
        report.url = spreadsheet.url
    latest = store.load_latest(brand.slug)
    registry = store.load_registry(brand.slug)
    records = (latest or {}).get("products", {})
    created = {}

    ws = _ensure_tab(spreadsheet, PRODUCTS, report, dry_run, created)
    rows = {r["product_id"]: {c: _typed(c, r[c]) for c in PRODUCT_COLUMNS}
            for r in product_rows(records)}
    for key, row in rows.items():                                                             # ANSWERS-10: the catalogue status (available / out of stock / dormant / missing from feed) and since when, from the registry
        row.update(_catalogue_status_cells(registry.get(key), records.get(key)))

    def product_label(key):
        presence = (registry.get(key) or {}).get("presence")
        return presence if presence in ("suspected_removed", "confirmed_removed") else "not_in_feed"
    _sync_table(ws, tab=PRODUCTS, columns=PRODUCT_COLUMNS + CATALOGUE_STATUS_COLUMNS, rows_by_key=rows, key_col="product_id",
                report=report, dry_run=dry_run, starter_manual=STARTER_MANUAL[PRODUCTS],
                removed=[("status", product_label), ("catalogue_status", lambda key: _catalogue_status_cells(registry.get(key), None)["catalogue_status"]),
                         ("status_since", lambda key: _catalogue_status_cells(registry.get(key), None)["status_since"])], stamp=(STAMP, now))          # ANSWERS-10: a product no longer in the feed keeps its row and shows dormant / missing from feed

    ws = _ensure_tab(spreadsheet, VARIANTS, report, dry_run, created)
    rows = {str(r["variant_id"]): {c: _typed(c, r[c]) for c in VARIANT_COLUMNS}
            for r in variant_rows(records)}
    _sync_table(ws, tab=VARIANTS, columns=VARIANT_COLUMNS, rows_by_key=rows, key_col="variant_id",
                report=report, dry_run=dry_run, removed=("available", lambda key: "removed"),
                stamp=(STAMP, now))

    ws = _ensure_tab(spreadsheet, CHANGES, report, dry_run, created)
    events = {}
    for ev in store.read_changes(brand.slug):
        row = {"event_id": event_id(ev), "at": ev["at"], "type": ev["type"],
               "product_id": ev["product_id"], "title": ev["title"], "handle": ev["handle"],
               "summary": describe_event(ev)}
        events[row["event_id"]] = row
    before = report.rows_added
    _sync_table(ws, tab=CHANGES, columns=CHANGE_COLUMNS, rows_by_key=events, key_col="event_id",
                report=report, dry_run=dry_run)
    report.events_added = report.rows_added - before
    report.rows_added = before
    report.rows_by_tab.pop(CHANGES, None)                  # change entries are counted on their own

    sources = research_sources(store.read_searches(brand.slug))
    if sources:                                  # the tab appears once there is something to show
        ws = _ensure_tab(spreadsheet, RESEARCH, report, dry_run, created)
        rows = {sid: {c: _typed(c, row[c]) for c in RESEARCH_COLUMNS}
                for sid, row in sources.items()}
        _sync_table(ws, tab=RESEARCH, columns=RESEARCH_COLUMNS, rows_by_key=rows,
                    key_col="source_id", report=report, dry_run=dry_run,
                    starter_manual=STARTER_MANUAL[RESEARCH])

    items = collected_rows(store.read_collected(brand.slug))
    if items:                                    # ads, social posts and deep research reports
        ws = _ensure_tab(spreadsheet, COLLECTED, report, dry_run, created)
        rows = {iid: {c: _typed(c, "" if row[c] is None else row[c]) for c in COLLECTED_COLUMNS}
                for iid, row in items.items()}
        _sync_table(ws, tab=COLLECTED, columns=COLLECTED_COLUMNS, rows_by_key=rows,
                    key_col="item_id", report=report, dry_run=dry_run,
                    starter_manual=STARTER_MANUAL[COLLECTED])

    benchmark_state = bench.clean_state(store.read_benchmarks(brand.slug))
    if benchmark_state["items"]:                 # which advertiser page each benchmark brand means, and what needs a decision
        ws = _ensure_tab(spreadsheet, BENCHMARKS, report, dry_run, created)
        from . import benchmark_check as _BC
        _checks = _BC.load_checks(store.data_dir, brand.slug)
        try:
            from .research import load_brand_research as _lbr
            _manual = _lbr(brand)["collect"]["ads"]["benchmark_pages"]
        except Exception:                                                                    # noqa: BLE001 - no readable research file: only the checker's verdicts are shown
            _manual = {}
        rows = {row["name"]: {c: _typed(c, row[c]) for c in BENCHMARK_COLUMNS}
                for row in _BC.with_fit_cells(bench.sheet_rows(benchmark_state), _checks, _manual).values()}          # ANSWERS-11: fit_check shows the checker's verdict (an uncertain page reads NEEDS YOU); the Review column stays yours
        _sync_table(ws, tab=BENCHMARKS, columns=BENCHMARK_COLUMNS, rows_by_key=rows, key_col="name",
                    report=report, dry_run=dry_run, starter_manual=STARTER_MANUAL[BENCHMARKS])

    if health_rows:                              # how each source and route is doing, and which have earned trust (the same on every brand's sheet)
        ws = _ensure_tab(spreadsheet, COLLECTOR_HEALTH, report, dry_run, created)
        rows = {r["route_key"]: {c: _typed(c, r[c]) for c in health_mod.SHEET_COLUMNS} for r in health_rows}
        _sync_table(ws, tab=COLLECTOR_HEALTH, columns=health_mod.SHEET_COLUMNS, rows_by_key=rows, key_col="route_key", report=report, dry_run=dry_run)

    _refresh_idea_decisions(spreadsheet, brand, store, report)
    try:                                                                                       # FOLLOW-UP 71 item 4: the read-only wrong-brand guard inside the Sheets update (a note in the report; nothing is changed)
        from . import brand_guard as _BG
        report.notes.append(_BG.live_check_line("Sheets", store.data_dir))
    except Exception:                                                                          # noqa: BLE001 - the guard never stops a sheet update
        pass
    _read_competitor_decisions(spreadsheet, brand, store, now, report, dry_run)
    _read_controls(spreadsheet, brand, store, now, report, dry_run)
    _read_canon_decisions(spreadsheet, brand, store, now, report, dry_run)
    for tab in _observatory_tabs(brand, store, now, report) + _method_tabs(brand, store, now, report) + _canon_tabs(brand, store, now, report) + _controls_tabs(brand, store, now, report) + _connection_tabs(store, now, report) + _session_tabs(store, now, report) + _ai_tabs(store, now, report):     # what the competitor observatory has found, and how the AI providers are doing
        ws = _ensure_tab(spreadsheet, tab["title"], report, dry_run, created)
        rows = {key: {c: _typed(c, _plain(row.get(c))) for c in tab["columns"]} for key, row in tab["rows_by_key"].items()}
        try:
            _sync_table(ws, tab=tab["title"], columns=tab["columns"], rows_by_key=rows, key_col=tab["key_col"], report=report, dry_run=dry_run,
                        starter_manual=tab["starter_manual"], stamp=(STAMP, now))
        except Exception as exc:                                                       # noqa: BLE001 - one tab that cannot be synced (say, its id column was deleted) never stops the others
            report.notes.append(f"{tab['title']}: not synced ({exc.__class__.__name__}: {str(exc)[:160]}); the other tabs were")
            continue
        if ws is not None and not dry_run and tab["title"] in (CANON_TAB_TITLE, CLAIMS_TAB_TITLE):
            try:
                _decision_dropdown(spreadsheet, ws, CANON_CHOICES if tab["title"] == CANON_TAB_TITLE else CLAIM_CHOICES)
            except Exception as exc:                                                   # noqa: BLE001 - the list is a convenience
                report.notes.append(f"{tab['title']}: the Decision list was not set ({exc.__class__.__name__})")
        if tab.get("drop_unknown") and ws is not None and not dry_run:
            try:
                dropped = _drop_unknown_rows(spreadsheet, ws, tab["key_col"], set(rows))
                if dropped:
                    report.notes.append(f"{tab['title']}: removed {len(dropped)} row(s) for controls that no longer exist ({', '.join(dropped[:5])}{', ...' if len(dropped) > 5 else ''})")
            except Exception as exc:                                       # a tidy that fails never stops the sheet
                report.notes.append(f"{tab['title']}: stale rows were not removed ({exc.__class__.__name__})")

    bank = ib.normalise_bank(store.read_ideabank(brand.slug))
    from . import gap_matrix as _gm                                                            # FOLLOW-UP 60 item 3: the owner's Use/Skip orders what is shown (read only)
    shown = ib.sheet_rows(bank, _gm.owner_decisions(store.data_dir, brand.slug))
    gone = {i for i, it in bank["items"].items() if ib.state_of(it) != "kept"}      # copies, the brand's own, not relevant, or not scored yet
    ws = None
    if shown:                                    # items judged useful, waiting for a human decision
        ws = _ensure_tab(spreadsheet, IDEABANK, report, dry_run, created)
        rows = {iid: {c: _typed(c, row[c]) for c in ib.IDEABANK_COLUMNS} for iid, row in shown.items()}
        _sync_table(ws, tab=IDEABANK, columns=ib.IDEABANK_COLUMNS, rows_by_key=rows, key_col="idea_id", report=report,
                    dry_run=dry_run, starter_manual=STARTER_MANUAL[IDEABANK])
        if ws is not None and not dry_run and IDEABANK in created:
            _decision_dropdown(spreadsheet, ws)
    elif spreadsheet is not None:                          # FOLLOW-UP 60 item 4: also with nothing to show, the tab (if there is one) is found so its header can still be proved
        try:
            ws = _call(spreadsheet.worksheet, IDEABANK)
        except gspread.exceptions.WorksheetNotFound:
            ws = None
        if ws is not None and not dry_run:                 # an older tab with nothing to show still gets the five columns at its END (header only; no row is touched)
            try:
                _sync_table(ws, tab=IDEABANK, columns=ib.IDEABANK_COLUMNS, rows_by_key={}, key_col="idea_id", report=report, dry_run=dry_run, starter_manual=STARTER_MANUAL[IDEABANK])
            except Exception as exc:                                                   # noqa: BLE001 - never stops the update
                report.notes.append(f"Idea Bank: header not refreshed ({exc.__class__.__name__})")
    report.notes.append(_header_proof(ws, brand.slug, dry_run))                                # proof on EVERY update, 0 rows or not
    if ws is not None and gone and not dry_run:
        deleted, kept_rows = _prune_rows(spreadsheet, ws, "idea_id", gone)
        if deleted or kept_rows:
            report.notes.append(f"Idea Bank: removed {deleted} row(s) of items that were copies, the brand's own content or not relevant enough"
                                + (f"; kept {kept_rows} row(s) you had written a Decision or Notes on" if kept_rows else ""))

    rejected = ib.rejected_rows(bank)
    ws = None
    if rejected:                                 # what the tool removed and why, so its judgement can be checked and anything rescued
        ws = _ensure_tab(spreadsheet, REJECTED, report, dry_run, created)
        rows = {iid: {c: _typed(c, row[c]) for c in ib.REJECTED_COLUMNS} for iid, row in rejected.items()}
        _sync_table(ws, tab=REJECTED, columns=ib.REJECTED_COLUMNS, rows_by_key=rows, key_col="idea_id", report=report,
                    dry_run=dry_run, starter_manual=STARTER_MANUAL[REJECTED])
    elif spreadsheet is not None:
        try:
            ws = _call(spreadsheet.worksheet, REJECTED)
        except gspread.exceptions.WorksheetNotFound:
            ws = None
    back = {i for i, it in bank["items"].items() if it["state"] != "removed"}                   # rescued, or never removed: off this tab
    if ws is not None and back and not dry_run:
        _prune_rows(spreadsheet, ws, "idea_id", back, protect=("Rescue",))                      # a row with a Rescue mark written on it stays

    requests_made = store.list_requests(brand.slug)
    if requests_made:
        ws = _ensure_tab(spreadsheet, REQUESTS, report, dry_run, created)
        rows = {rid: {c: _typed(c, row[c]) for c in REQUEST_COLUMNS} for rid, row in request_sheet_rows(requests_made).items()}
        _sync_table(ws, tab=REQUESTS, columns=REQUEST_COLUMNS, rows_by_key=rows, key_col="request_id", report=report,
                    dry_run=dry_run, starter_manual=STARTER_MANUAL[REQUESTS])

    briefs_made = store.list_briefs(brand.slug)
    if briefs_made:
        ws = _ensure_tab(spreadsheet, BRIEFS, report, dry_run, created)
        rows = {bid: {c: _typed(c, row[c]) for c in BRIEF_COLUMNS} for bid, row in brief_sheet_rows(briefs_made).items()}
        _sync_table(ws, tab=BRIEFS, columns=BRIEF_COLUMNS, rows_by_key=rows, key_col="brief_id", report=report,
                    dry_run=dry_run, starter_manual=STARTER_MANUAL[BRIEFS])

    ws = _ensure_tab(spreadsheet, STATUS, report, dry_run, created)
    if ws is not None and not dry_run:
        _call(ws.clear)
        _call(ws.update, values=_status_rows(brand, store, latest, registry, now), range_name="A1")
    if not dry_run:
        for title, new_ws in created.items():
            if title != STATUS:
                _style_header(new_ws)
    report.notes.append(_methods_proof(spreadsheet, brand.slug, dry_run))                         # FOLLOW-UP 65 item 4: the Methods tab proved from the sheet itself, after everything is written
    return report


def has_spreadsheet(brand, store, config):
    """Is there already a spreadsheet for this brand (named in sheets.yaml, or recorded when the tool made one)? Reading must never make one."""
    return bool(config.get(brand.slug) or (store.load_sheet_info(brand.slug) or {}).get("spreadsheet_id"))


def _save_decisions_cache(store, slug, decisions):
    import json as _json
    import datetime as _dt
    try:
        path = Path(store.data_dir) / slug / "extras" / "decisions_cache.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps({"saved_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "decisions": decisions}, indent=1), encoding="utf-8")
    except OSError:
        pass


def _load_decisions_cache(store, slug):
    import json as _json
    try:
        got = _json.loads((Path(store.data_dir) / slug / "extras" / "decisions_cache.json").read_text(encoding="utf-8"))
        return got if isinstance(got.get("decisions"), dict) and got.get("saved_at") else None
    except (OSError, ValueError):
        return None


def fetch_decisions(brand, store, *, key_json, share_emails, config, folder_id=None, connect_fn=connect):
    """{idea id: {decision, notes}} as a person filled them in on the brand's Idea Bank tab."""
    client, bot_email = connect_fn(key_json)
    report = SheetReport(brand=brand.slug, dry_run=False)
    sp = resolve_spreadsheet(client, brand, store, config, share_emails, report, False, bot_email, folder_id=folder_id)
    try:
        ws = _call(sp.worksheet, IDEABANK)
    except gspread.exceptions.WorksheetNotFound as exc:
        raise SheetsError("the brand's sheet has no Idea Bank tab yet: run the Sheets update first") from exc
    try:
        got = ib.read_decisions(ws, call=_call)                                           # a refused read (429) is waited out and retried: 20s, 65s, 65s, 65s, 65s
        _save_decisions_cache(store, brand.slug, got)
        print(_history_note(store, brand.slug, got))                                     # ANSWERS-5: the decision history (who, when) is kept on every live read, the Brief's included
        print(f"{brand.slug}: Idea Bank decisions read live ({len(got)} decision(s)); cache used: no; the last-good copy was refreshed (a refused read is retried 20s, 65s, 65s, 65s, 65s, and only then is the last-good copy used)")        # FOLLOW-UP 36: said every run, so the 429 path is read without waiting for an event
        return got
    except ib.IdeaBankError as exc:
        raise SheetsError(str(exc)) from exc
    except SheetsError as exc:
        cached = _load_decisions_cache(store, brand.slug)
        if cached is None:
            raise
        print(f"{brand.slug}: the Idea Bank read failed after every retry ({str(exc)[:100]}); the last good read of {cached['saved_at']} ({len(cached['decisions'])} decisions) is used and the run says so; cache used: YES")
        return cached["decisions"]


def read_canon_live(brand, store, *, key_json, share_emails, config, folder_id=None, connect_fn=connect, now=None):
    """ANSWERS-8 (canon is dynamic): the owner's Decision column in the Canon and Claims tabs read LIVE at brief time, with the same reader the Sheets update uses, so a canon decision made in the sheet
    since the last Sheets update counts in THIS brief. Decisions are applied to the append-only log (history kept); the Decision cells are left for the Sheets update to clear. Returns the notes."""
    if not has_spreadsheet(brand, store, config):                                               # reading must never make a spreadsheet
        return [f"{brand.slug}: canon read live: no sheet yet, so the canon in data/{brand.slug}/registry is used as it is"]
    client, bot_email = connect_fn(key_json)
    report = SheetReport(brand=brand.slug, dry_run=False)
    sp = resolve_spreadsheet(client, brand, store, config, share_emails, report, False, bot_email, folder_id=folder_id)
    _read_canon_decisions(sp, brand, store, now or _dt_now(), report, False, clear=False)
    return [f"{brand.slug}: canon read live at brief time: " + "; ".join(n for n in report.notes if n.startswith("Canon")) if any(n.startswith("Canon") for n in report.notes)
            else f"{brand.slug}: canon read live at brief time: no Canon or Claims tab in the sheet, the registry is used as it is"]


def _dt_now():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _history_note(store, slug, decisions):
    """ANSWERS-5: record who decided what and when (data/<slug>/ideabank/decision_log.json, history kept) from a live read. Never stops a run."""
    try:
        got = IDS.record_history(store.data_dir, slug, decisions)
        return (f"{slug}: Idea Bank decision history: {got['first']} new decision(s), {got['changed']} change(s), {got['human_flips']} AI decision(s) changed by a person this read; " + IDS.history_line(store.data_dir, slug).split(": ", 2)[-1])
    except Exception as exc:                                                                    # noqa: BLE001
        return f"{slug}: Idea Bank decision history not recorded ({exc.__class__.__name__}: {str(exc)[:100]})"


def auto_decide_ideas(brand, store, *, key_json, share_emails, config, folder_id=None, connect_fn=connect, client=None, budget=None, now=None):
    """ANSWERS-5: the owner columns 'Decided by' and 'AI reason' at the END of the brand's Idea Bank tab (header cells only, added whatever the switch says, so a person always has a place to type their
    name), then the AI auto-decide (quality.yaml idea_auto_decide, ON by default): only rows nobody decided, only at high confidence, Decided by = 'AI: <model>'. Returns its report lines."""
    cfg = IDS.load_config()
    client_, bot_email = connect_fn(key_json)
    report = SheetReport(brand=brand.slug, dry_run=False)
    sp = resolve_spreadsheet(client_, brand, store, config, share_emails, report, False, bot_email, folder_id=folder_id)
    try:
        ws = _call(sp.worksheet, IDEABANK)
    except gspread.exceptions.WorksheetNotFound:
        return [f"{brand.slug}: AI auto-decide: the sheet has no Idea Bank tab yet: 0 rows decided"]
    values = _call(ws.get_all_values)
    head = [str(h) if h is not None else "" for h in (values[0] if values else [])]
    while head and head[-1] == "":
        head.pop()
    missing = [c for c in IDS.MANUAL_COLUMNS if c not in head]
    added = []
    if head and missing:                                                                         # the two owner columns go at the END (header cell only), so the AI's reason has a place that is not Notes
        if ws.col_count < len(head) + len(missing):
            _call(ws.resize, cols=len(head) + len(missing) + 2)
        _call(ws.update, values=[head + missing], range_name=f"A1:{_a1(1, len(head) + len(missing))}")
        added = missing
    lines = [f"{brand.slug}: Idea Bank owner columns: " + (f"added at the end of the tab: {', '.join(added)} (header only; type your name in Decided by when you decide a row)" if added else
                                                         f"{', '.join(IDS.MANUAL_COLUMNS)} present (found by name)")]
    bank = ib.normalise_bank(store.read_ideabank(brand.slug))
    rep = IDS.auto_decide(brand, bank, ws, client, data_dir=store.data_dir, cfg=cfg, call=_call, budget=budget, now=now)
    return lines + rep["lines"] + [IDS.history_line(store.data_dir, brand.slug)]


def fetch_rescues(brand, store, *, key_json, share_emails, config, folder_id=None, connect_fn=connect):
    """[idea id] a person marked Use or Maybe in the Rescue column of the brand's Rejected tab (none if there is no such tab yet)."""
    client, bot_email = connect_fn(key_json)
    report = SheetReport(brand=brand.slug, dry_run=False)
    sp = resolve_spreadsheet(client, brand, store, config, share_emails, report, False, bot_email, folder_id=folder_id)
    try:
        ws = _call(sp.worksheet, REJECTED)
    except gspread.exceptions.WorksheetNotFound:
        return []
    return ib.read_rescues(ws)


def run_sheets(brands, store, *, key_json, share_emails, config, now, dry_run=False,
               connect_fn=connect, folder_id=None, health_rows=None):
    """Update every given brand's sheet. Returns [(slug, SheetReport | None, error text | None)].

    One brand failing never stops the others. Returns None when no key is configured."""
    if not key_json:
        return None
    client, bot_email = connect_fn(key_json)
    results = []
    for brand in brands:
        report = SheetReport(brand=brand.slug, dry_run=dry_run)
        try:
            sp = resolve_spreadsheet(client, brand, store, config, share_emails, report,
                                     dry_run, bot_email, folder_id=folder_id)
            update_brand_sheet(brand, store, sp, now, dry_run=dry_run, report=report, health_rows=health_rows)
            results.append((brand.slug, report, None))
        except (SheetsError, gspread.exceptions.GSpreadException,
                requests.exceptions.RequestException) as exc:
            results.append((brand.slug, None, str(exc) or exc.__class__.__name__))
    return results
