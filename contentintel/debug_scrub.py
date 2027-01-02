"""ANSWERS-14 (owner decision 22 Dec 2026, answers.md item 14: the repository stays PUBLIC, so its run artifacts can be downloaded by anyone signed in to GitHub): every page sample, log and JSON file that a run
keeps in its `debug` folder is scrubbed BEFORE it is uploaded as an artifact. Cookie and Set-Cookie values, session ids, CSRF/auth/access/refresh tokens, bearer tokens, JWTs, password fields, API keys,
e-mail addresses and the VALUES of this run's own secrets (and of the cookies inside a stored login session secret) are replaced by [REDACTED...] markers; names stay, so a sample is still diagnosable.

ANSWERS-14 follow-up (22 Dec 2026 night, after the real Collect #125 and Acceptance #62 debug artifacts were checked): a logged-out Instagram "Continue as" page carried the dummy account's
name and profile picture, and a one-tap login form value (form fields written as {"name": ..., "value": ...}), none of which the first scrub caught. Now: form name/value pairs with a secret-looking
name, one-tap login values (crypted_string, ucid, nonce), profile-picture addresses, and every ACCOUNT NAME the page itself shows as the signed-in or saved account (the account chooser's
"Continue as", the viewer's user name) or this run's own *_USERNAME secrets are replaced too. Owner switches (browser.yaml `debug_scrub:`, all ON): redact_account_names,
mask_account_in_pictures (the browser blurs the account's name and picture on the page just for the debug picture, then puts the page back) and leave_out_unmasked_account_pictures (a picture of a page
that shows the account, which was not masked, is LEFT OUT of the artifact and named).

Pictures and videos (.png, .jpg, ...) cannot be scrubbed as text: they are kept and COUNTED, and the line says so (except the account pictures above). A file that is neither a picture nor readable text cannot be checked, so it is LEFT OUT of the
artifact (deleted from the folder) and named: nothing goes out unchecked. The scrub never changes the stealth layer and never stops a run.

Used by the workflows right before each debug upload: `python -m contentintel.debug_scrub debug` (Collect, Acceptance, Request; Stage tools for debug/engine-proof), and by the debug writers in code
(browser.Browser.screenshot, session_live.debug_evidence) through scrub_text()."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

import yaml

MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".mp4", ".webm", ".mov", ".mp3", ".wav", ".m4a", ".ogg", ".pdf"}
# key names whose VALUE is a secret wherever they appear as a JSON key, a key=value pair, a header or a form field
SECRET_KEYS = (r"csrf[_-]?token|csrftoken|csrfmiddlewaretoken|x-csrftoken|xsrf[_-]?token|_xsrf|fb_dtsg|jazoest|lsd|access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|authenticity_token|"
               r"authorization|session[_-]?id|sessionid|session[_-]?token|sessid|phpsessid|jsessionid|ds_user_id|ig_did|x-ig-www-claim|datr|c_user|li_at|ct0|twid|auth_token|"
               r"password|passwd|pwd|pass|secret|client[_-]?secret|api[_-]?key|apikey|x-api-key|private[_-]?key|token|"
               r"crypted_string|ucid|login_nonce|nonce|enc_password|encrypted_password")          # ANSWERS-14 follow-up: the one-tap login values of a saved-account page
_JSON_KV = re.compile(r'(?P<k>["\'](?:' + SECRET_KEYS + r')["\']\s*:\s*)(?P<q>["\'])(?P<v>[^"\']{1,4000})(?P=q)', re.I)
_QS_KV = re.compile(r'(?P<k>(?<![A-Za-z0-9_-])(?:' + SECRET_KEYS + r')=)(?P<v>[^&\s"\'<>;]{3,})', re.I)
_HEADER = re.compile(r'(?P<k>(?:^|\n)\s*(?:set-cookie|cookie|authorization|x-csrftoken|x-ig-www-claim)\s*:\s*)(?P<v>[^\n]+)', re.I)
_INPUT = re.compile(r'(?P<k><input[^>]*?name=["\'](?:' + SECRET_KEYS + r')["\'][^>]*?value=)(?P<q>["\'])(?P<v>[^"\']*)(?P=q)', re.I)
_INPUT_REV = re.compile(r'(?P<k><input[^>]*?value=)(?P<q>["\'])(?P<v>[^"\']*)(?P=q)(?P<t>[^>]*?name=["\'](?:' + SECRET_KEYS + r')["\'])', re.I)
_NV_PAIR = re.compile(r'(?P<k>\{\s*["\'](?:name|key)["\']\s*:\s*["\'](?:' + SECRET_KEYS + r')["\']\s*,\s*["\']value["\']\s*:\s*)(?P<q>["\'])(?P<v>[^"\']*)(?P=q)', re.I)          # ANSWERS-14 follow-up: {"name": "lsd", "value": "..."}
_PROFILE_PIC_KV = re.compile(r'(?P<k>["\'](?:profile_pic(?:ture)?(?:_url(?:_hd)?)?|profilePic(?:ture|Url)?|avatar(?:_?url|Thumb|Medium|Larger)?)["\']\s*:\s*(?:\{\s*["\'](?:uri|url)["\']\s*:\s*)?)(?P<q>["\'])(?P<v>https?:[^"\']{6,4000})(?P=q)', re.I)
_AVATAR_URL = re.compile(r'https?:(?:\\?/){2}[^\s"\'<>]*?(?:-19(?:\\?/)|/t1\.30497-1/|/t39\.30808-1/|tiktokcdn[^\s"\'<>]*?avt-)[^\s"\'<>]*', re.I)          # profile pictures (Instagram -19, Facebook profile, TikTok avt-)
# ANSWERS-14 follow-up: where a page names the account it is signed in as, or the saved account it offers ("Continue as"), as seen in the real Collect #125 page sample
_ACCOUNT_NAME = (
    re.compile(r'"aymh_user_fields"\s*:\s*\{[^{}]{0,3000}?"(?:name|username)"\s*:\s*"(?P<n>[^"\\]{2,80})"'),
    re.compile(r'aria-label="Continue as (?P<n>[^"<>]{2,80})"'),
    re.compile(r'aria-label="Continue (?P<n>[A-Za-z0-9._]{2,40})"'),
    re.compile(r'aria-label="Continue (?!(?:as|with|to|using|reading|anyway)\b)(?P<n>[^"<>]{2,80})"', re.I),     # ANSWERS I REVIEW: a saved Facebook profile is a full name WITH spaces ("Continue Jane Doe")
    re.compile(r'>\s*Continue as (?P<n>[^<>]{2,80}?)\s*<'),
    re.compile(r'"viewer"\s*:\s*\{[^{}]{0,2000}?"username"\s*:\s*"(?P<n>[^"\\]{2,80})"'),
    re.compile(r'"(?:logged_in_user|current_user|viewer_user)"\s*:\s*\{[^{}]{0,2000}?"(?:username|full_name)"\s*:\s*"(?P<n>[^"\\]{2,80})"'),
    re.compile(r'"xdt_viewer"\s*:\s*\{\s*"user"\s*:\s*\{[^{}]{0,2000}?"(?:username|full_name)"\s*:\s*"(?P<n>[^"\\]{2,80})"'),          # ANSWERS K1: Instagram's signed-in page names its viewer here
    re.compile(r'"linked_fb_page"\s*:\s*\{[^{}]{0,400}?"name"\s*:\s*"(?P<n>[^"\\]{2,80})"'),          # ANSWERS K CHECK (31 Dec 2026): the Facebook page linked to an account (the signed-in viewer's own, on the real pages of Sessions #62 and Acceptance #71) was kept
)
_SUGGESTED_USER = re.compile(r'"(?:user_card"\s*:\s*\{\s*"user|user)"\s*:\s*(?=\{)')                                  # ANSWERS K1: a "user" object of the page's data (its body is read to the matching brace)
_SUGGESTION_MARK = re.compile(r'"social_context"\s*:\s*"[^"]{0,80}"|"user_card"\s*:')
_NAME_IN_USER = re.compile(r'"(?:username|full_name)"\s*:\s*"(?P<n>[^"\\]{2,80})"')
_NOT_A_NAME = {"with", "to", "using", "reading", "as", "guest", "anyway", "null", "undefined", "false", "true", "instagram", "facebook", "tiktok", "google"}
_SAVED_PROFILE_PAGE = re.compile(r"Use another profile", re.I)           # ANSWERS I CHECK (29 Dec 2026): Meta's saved-profile page always shows its saved account; if no name on it is recognised, it cannot be blurred, so it is not uploaded
PICTURE_DEFAULTS = {"redact_account_names": True, "mask_account_in_pictures": True, "leave_out_unmasked_account_pictures": True}          # ANSWERS-14 follow-up: owner switches, all ON (browser.yaml debug_scrub:)
_BEARER = re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}')
_JWT = re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}')
_EMAIL = re.compile(r'(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b')
_NOT_SECRET_FIELDS = {"name", "domain", "path", "samesite", "expires", "expiry", "httponly", "secure", "hostonly", "session", "storeid", "id", "platform", "captured_at", "origin", "url"}
_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|SESSION|COOKIE|CREDENTIAL|_B64|_JSON|AUTH|_USERNAME)", re.I)


def _session_values(raw):
    """The cookie/token VALUES inside a stored login session secret (base64 JSON, or a Netscape/Header cookie text)."""
    out = set()
    for text in (raw, _b64(raw)):
        if not text:
            continue
        try:
            doc = json.loads(text)
        except ValueError:
            doc = None
        if doc is not None:
            stack = [doc]
            while stack:
                cur = stack.pop()
                if isinstance(cur, dict):
                    stack.extend(v for k, v in cur.items() if str(k).lower() not in _NOT_SECRET_FIELDS)          # a cookie's name, domain or path is not secret (redacting it would hide the name too)
                elif isinstance(cur, list):
                    stack.extend(cur)
                elif isinstance(cur, str) and len(cur) >= 8:
                    out.add(cur)
        else:
            for part in re.split(r"[;\n\t]", text):
                if "=" in part:
                    v = part.split("=", 1)[1].strip()
                    if len(v) >= 8:
                        out.add(v)
    return out


def _b64(raw):
    try:
        return base64.b64decode(str(raw).strip() + "===", validate=False).decode("utf-8")
    except Exception:                                                                             # noqa: BLE001 - not base64: nothing to add
        return ""


def secret_values(environ=None):
    """{value: secret NAME} for every secret-looking environment variable of this run (8 characters or more), and the cookie values inside the stored session secrets. Names only are ever printed."""
    env = os.environ if environ is None else environ
    out = {}
    for name, value in env.items():
        if not value or not _SECRET_ENV.search(name) or name in ("GITHUB_TOKEN_SCOPES",):
            continue
        if len(value) >= 8 or (name.endswith("_USERNAME") and len(value) >= 5):                  # the dummy account's user name is redacted too
            out[value] = name
        if name.endswith(("_SESSION_B64", "_SESSION", "_COOKIES", "_LOGIN_SESSION")):
            for v in _session_values(value):
                out.setdefault(v, f"{name} cookie")
    return out


def scrub_settings(path="browser.yaml"):
    """ANSWERS-14 follow-up: the owner switches of browser.yaml `debug_scrub:`. Missing or unreadable: every switch ON (the safe default)."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except Exception:                                                                             # noqa: BLE001 - no settings file: the defaults
        data = {}
    sec = data.get("debug_scrub") if isinstance(data, dict) else None
    sec = sec if isinstance(sec, dict) else {}
    return {k: bool(sec.get(k, v)) for k, v in PICTURE_DEFAULTS.items()}


def account_names(text, environ=None):
    """ANSWERS-14 follow-up: the account names this page shows as its own (signed-in viewer, saved-account chooser) plus this run's *_USERNAME secret values, ONLY those that appear in the text. Never printed."""
    text = str(text or "")
    env = os.environ if environ is None else environ
    found = set()
    for rx in _ACCOUNT_NAME:
        for m in rx.finditer(text):
            n = m.group("n").strip()
            if len(n) >= 3 and n.lower() not in _NOT_A_NAME:
                found.add(n)
    for name, value in env.items():
        v = str(value or "").strip().lstrip("@")
        if name.endswith("_USERNAME") and len(v) >= 3 and v.lower() in text.lower():
            found.add(v)
    return sorted(found, key=len, reverse=True)


def _object_end(text, start, limit=6000):
    """Index just past the object that opens at text[start] == "{" (braces inside strings are not counted); `limit` characters on when it never closes."""
    depth, in_str, esc = 0, False, False
    stop = min(len(text), start + limit)
    for i in range(start, stop):
        ch = text[i]
        if in_str:                                                                               # ANSWERS K CHECK (31 Dec 2026): an escaped quote (\\") stays inside its string
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return stop


def _label_just_before(before):
    """ANSWERS K REVIEW: True when a suggestion label stands in the same object as the user that follows it (nothing but keys and values between them, no closing brace): the label of the PREVIOUS card,
    which ends before this user's own object opens, does not count."""
    marks = list(_SUGGESTION_MARK.finditer(before))
    if not marks:
        return False
    depth, in_str, esc = 0, False, False
    for ch in before[marks[-1].end():]:                                                          # ANSWERS K CHECK (31 Dec 2026): braces inside a string value (a bio, a caption) are not counted
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return True


def shown_accounts(text):
    """ANSWERS K1 (Sessions #62 and Acceptance #71: the saved Instagram page kept the user names and display names of its "Suggested for you" list, which come from the logged-in account's own
    contacts): the user names and display names of the accounts a page SUGGESTS to the logged-in account (a "user" object inside a suggestion card, or one with its "social_context" right after it
    (before the next user) or right before it), longest first. ANSWERS K REVIEW: the object is read to its own closing brace (a user object with an inner object before its names was skipped), and a
    suggestion label written BEFORE its user marks that user too (the last name of such a list was kept). A public creator whose post the page shows is not a suggestion and is kept, so the page
    still says what it was reading. Only for redacting text; never printed."""
    text = str(text or "")
    found = set()
    hits = [(m.start(), m.end()) for m in _SUGGESTED_USER.finditer(text)]
    prev_end = 0
    for k, (start, body_start) in enumerate(hits):
        end = _object_end(text, body_start)
        body = text[body_start:end]
        next_start = hits[k + 1][0] if k + 1 < len(hits) else len(text)
        after = text[start:min(next_start, end + 4000)]
        before = text[max(prev_end, start - 300):start]
        prev_end = max(prev_end, end)
        if not (after.startswith('"user_card"') or _SUGGESTION_MARK.search(after) or _label_just_before(before)):
            continue
        for n in _NAME_IN_USER.finditer(body):
            name = n.group("n").strip()
            if len(name) >= 3 and name.lower() not in _NOT_A_NAME and not name.startswith("[") and "REDACTED" not in name:
                found.add(name)
    return sorted(found, key=len, reverse=True)


def _name_rx(name):
    return re.compile(r'(?<![A-Za-z0-9_])@?' + re.escape(name) + r'(?![A-Za-z0-9_])', re.I)


def _subn_new(rx, repl, text):
    """ANSWERS J8 (Stored login sessions #61: "0 changed" beside "50 token/session/password value(s) replaced"): rx.subn, counting only the matches the replacement really changed; a value already
    written as [REDACTED] by an earlier scrub is matched again but is not counted as replaced again."""
    hits = [0]

    def one(m):
        new = repl(m) if callable(repl) else m.expand(repl)
        if new != m.group(0):
            hits[0] += 1
        return new
    return rx.sub(one, text), hits[0]


_EGRESS_KV = re.compile(r'"egress_ip"\s*:\s*"(?P<ip>[0-9A-Fa-f:.]{3,45})"')                          # ANSWERS M2 (Acceptance #75's read log kept the runner's raw address)
_EGRESS_TEXT = re.compile(r'egress IP (?P<ip>(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f:]{3,45}:[0-9A-Fa-f]{1,4})')
LOGGED_IN_CHECK_PAGE = re.compile(r"^check-(instagram|tiktok|facebook|x|twitter|reddit|linkedin|youtube_session|gemini)\.html?$", re.I)          # ANSWERS M3: an Acceptance page read WITH a login


def _addr_hash(ip):
    from .stealth import address_hash
    return address_hash(ip)


def scrub_text(text, environ=None, counts=None, values=None, settings=None):
    """The text with every secret value replaced; counts (a dict) is increased per kind: secret_values, cookies_headers, tokens, bearer_jwt, emails."""
    counts = counts if counts is not None else {}
    out = str(text or "")

    def bump(kind, n):
        if n:
            counts[kind] = counts.get(kind, 0) + n
    vals = secret_values(environ) if values is None else values
    sets = PICTURE_DEFAULTS if settings is None else settings
    names = account_names(out, environ) if sets.get("redact_account_names", True) else []          # ANSWERS-14 follow-up: read before anything is replaced (an env user name is also a secret value)
    for v in sorted(vals, key=len, reverse=True):
        if v in out:
            bump("secret_values", out.count(v))
            out = out.replace(v, f"[REDACTED:{vals[v]}]")
    out, n = _subn_new(_HEADER, lambda m: m.group("k") + "[REDACTED]", out)
    bump("cookies_headers", n)
    for rx in (_INPUT, _JSON_KV):
        out, n = _subn_new(rx, lambda m: m.group("k") + m.group("q") + "[REDACTED]" + m.group("q"), out)
        bump("tokens", n)
    out, n = _subn_new(_INPUT_REV, lambda m: m.group("k") + m.group("q") + "[REDACTED]" + m.group("q") + m.group("t"), out)
    bump("tokens", n)
    out, n = _subn_new(_NV_PAIR, lambda m: m.group("k") + m.group("q") + "[REDACTED]" + m.group("q"), out)
    bump("tokens", n)
    out, n = _subn_new(_QS_KV, lambda m: m.group("k") + "[REDACTED]", out)
    bump("tokens", n)
    for name in names:                                                                             # ANSWERS-14 follow-up: the account's own name, wherever the page shows it
        out, n = _subn_new(_name_rx(name), "[ACCOUNT NAME REDACTED]", out)
        bump("account_names", n)
    if sets.get("redact_account_names", True):
        for name in shown_accounts(out):                                                           # ANSWERS K1: any other account the page shows by name (suggestions, followers, comments), wherever it appears
            out, n = _subn_new(_name_rx(name), "[ACCOUNT NAME REDACTED]", out)
            bump("account_names", n)
    out, n = _subn_new(_PROFILE_PIC_KV, lambda m: m.group("k") + m.group("q") + "[PROFILE PICTURE REDACTED]" + m.group("q"), out)
    bump("profile_pictures", n)
    out, n = _subn_new(_AVATAR_URL, "[PROFILE PICTURE REDACTED]", out)
    bump("profile_pictures", n)
    out, n = _subn_new(_EGRESS_KV, lambda m: '"egress_ip_hash": "' + _addr_hash(m.group("ip")) + '"', out)          # ANSWERS M2: a raw outgoing address in a read log becomes its short hash
    bump("addresses", n)
    out, n = _subn_new(_EGRESS_TEXT, lambda m: "egress address hash " + _addr_hash(m.group("ip")), out)                # ANSWERS M2: and in a plain line
    bump("addresses", n)
    out, n = _subn_new(_BEARER, lambda m: m.group(1) + " [REDACTED]", out)
    bump("bearer_jwt", n)
    out, n = _subn_new(_JWT, "[REDACTED JWT]", out)
    bump("bearer_jwt", n)
    out, n = _subn_new(_EMAIL, "[EMAIL REDACTED]", out)
    bump("emails", n)
    return out


LOGGED_IN_PIXEL_BLOCK = 32                                                                      # ANSWERS L2: one block of the whole-picture pixelation, in pixels (a line of text is about 14 pixels tall, so no letter survives)
LOGGED_IN_NOTE_SUFFIX = ".page-left-out.txt"


def pixelate_whole_picture(path, block=LOGGED_IN_PIXEL_BLOCK):
    """ANSWERS L2 (1 Jan 2027, owner requirement: the tester read the signed-in person's first name, feed account names and suggested names in sessions-check-instagram-accepted.png although it was
    masked; the repository is public and its run artifacts can be downloaded): the WHOLE picture is pixelated in place, in blocks of `block` pixels, so the page's layout stays visible and no text can be read.
    Pillow is the picture library the tool already uses. (True, what was done) or (False, why); on False the picture is removed, never kept readable."""
    path = Path(path)
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.load()
            rgb = im.convert("RGB")
        w, h = rgb.size
        small = rgb.resize((max(1, w // block), max(1, h // block)), Image.BOX)
        small.resize((w, h), Image.NEAREST).save(path, "PNG")
        return True, f"the whole picture was pixelated in {block}-pixel blocks (layout visible, no text readable)"
    except Exception as exc:                                                                     # noqa: BLE001 - a picture that cannot be pixelated is not kept
        try:
            path.unlink()
        except OSError:
            pass
        return False, f"the picture could not be pixelated ({exc.__class__.__name__}), so it was not saved"


def leave_out_logged_in_page(stem, signs=(), why="the session check saw a logged-in page"):
    """ANSWERS L2: the rendered HTML of a logged-in page is never kept for the debug file (feed account names, suggested names and places were readable in it). Any <stem>.html is removed and
    <stem>.page-left-out.txt says it was left out on purpose and which signs were found (selectors only, never page text). Returns the note's path."""
    stem = Path(stem)
    for suffix in (".html", ".htm"):
        try:
            (stem.parent / (stem.name + suffix)).unlink()
        except OSError:
            pass
    note = stem.parent / (stem.name + LOGGED_IN_NOTE_SUFFIX)
    found = [str(x) for x in signs or () if str(x).strip()]
    try:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("The page's HTML was left out of the debug file on purpose (ANSWERS L2): " + why + ", and a logged-in page shows the account's own name, the accounts in its feed and suggested accounts.\n"
                        + "Signs of a logged-in page found: " + (", ".join(found[:12]) if found else "none recorded here") + "\n"
                        + "The picture next to it, if any, is pixelated as a whole so no name can be read. Nothing for the owner to do.\n", encoding="utf-8")
    except OSError:
        pass
    return note


def privatise_logged_in_proof(picture, signs=(), why="the session check saw a logged-in page"):
    """ANSWERS L2: the debug files of ONE page that showed a logged-in state: its HTML left out (with a note), its picture pixelated as a whole (or removed when that cannot be done). Safe to call twice.
    Returns {'page': ..., 'picture': ...} in plain words for the log."""
    picture = Path(picture)
    stem = picture.with_suffix("") if picture.suffix else picture
    note = stem.parent / (stem.name + LOGGED_IN_NOTE_SUFFIX)
    done_before = note.exists()
    leave_out_logged_in_page(stem, signs, why)
    out = {"page": "left out on purpose (a logged-in page)"}
    png = stem.parent / (stem.name + ".png")
    if not png.exists():
        out["picture"] = "none"
        return out
    rep = _mask_report(stem.parent / (stem.name + ".mask.json"))
    if done_before and rep.get("whole_picture") == "pixelated":
        out["picture"] = "already pixelated as a whole"
        return out
    ok, said = pixelate_whole_picture(png)
    out["picture"] = said
    try:
        rep.update({"whole_picture": "pixelated" if ok else "left out", "why": said})
        (stem.parent / (stem.name + ".mask.json")).write_text(json.dumps(rep), encoding="utf-8")
    except OSError:
        pass
    return out


def _mask_report(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def scrub_tree(root, environ=None, out=print, settings_path="browser.yaml"):
    """Scrub every file under root in place. Returns the counts. Never raises: a file that cannot be checked is removed from the folder (left out of the artifact) and named.
    ANSWERS-14 follow-up: a picture whose own page sample (same name, .html) shows the account and that was not masked when it was taken (its .mask.json) is left out too, and named."""
    root = Path(root)
    counts = {"files": 0, "changed": 0, "pictures_kept": 0, "left_out": 0, "pictures_masked": 0, "account_pictures_left_out": 0}
    if not root.exists():
        out(f"debug scrub (ANSWERS-14): {root}: no such folder, nothing to scrub (nothing is uploaded)")
        return counts
    sets = scrub_settings(settings_path)
    vals = secret_values(environ)
    left, left_pics = [], []
    logged_in_pages = []
    for page in sorted(p for p in root.rglob("*") if p.is_file() and re.search(r"-accepted\.html?$", p.name, re.I)):          # ANSWERS L2 (defence in depth): a logged-in page's HTML that was still written is never uploaded
        said = privatise_logged_in_proof(page.with_suffix(".png"), (), "its name says the session check accepted it (a logged-in page)")
        logged_in_pages.append(f"{page.relative_to(root)} (picture: {said['picture']})")
    for page in sorted(p for p in root.rglob("*") if p.is_file() and LOGGED_IN_CHECK_PAGE.search(p.name)):          # ANSWERS M3 (Acceptance #75 kept tiktok/check-tiktok.html and .png: a logged-in feed with a readable account name)
        said = privatise_logged_in_proof(page.with_suffix(".png"), (), "the Acceptance check read this page with the stored login (a logged-in page)")
        logged_in_pages.append(f"{page.relative_to(root)} (picture: {said['picture']})")
    counts["logged_in_pages_left_out"] = len(logged_in_pages)
    files = sorted(p for p in root.rglob("*") if p.is_file())
    shows_account = set()                                                                        # pages (path without suffix) that show the account, read BEFORE they are scrubbed
    unnamed_profile_pages = set()                                                                # ANSWERS I CHECK: saved-profile pages on which no account name was recognised (the name may be one no pattern knows)
    texts = {}
    for path in files:
        if path.suffix.lower() in MEDIA:
            continue
        try:
            texts[path] = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            texts[path] = None
            continue
        if path.suffix.lower() in (".html", ".htm") and account_names(texts[path], environ):
            shows_account.add(path.with_suffix(""))
        elif path.suffix.lower() in (".html", ".htm") and _SAVED_PROFILE_PAGE.search(texts[path]):
            unnamed_profile_pages.add(path.with_suffix(""))
    for path in files:
        if path.suffix.lower() in MEDIA:
            stem = path.with_suffix("")
            if stem in unnamed_profile_pages and path.suffix.lower() not in (".mp3", ".wav", ".m4a", ".ogg"):          # ANSWERS I CHECK: never kept, whatever the switch says: nothing on it could be blurred
                try:
                    path.unlink()
                except OSError:
                    pass
                counts["account_pictures_left_out"] += 1
                left_pics.append(str(path.relative_to(root)) + " (a saved-profile page whose account name was not recognised, so it could not be blurred)")
                continue
            if stem in shows_account and path.suffix.lower() not in (".mp3", ".wav", ".m4a", ".ogg"):
                rep = _mask_report(stem.parent / (stem.name + ".mask.json"))
                if rep.get("masking") == "on" and int(rep.get("masked_elements") or 0) > 0 and int(rep.get("still_visible") or 0) == 0:          # ANSWERS H16: and nothing found left uncovered
                    counts["pictures_masked"] += 1
                    counts["pictures_kept"] += 1
                    continue
                if sets["leave_out_unmasked_account_pictures"]:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                    counts["account_pictures_left_out"] += 1
                    left_pics.append(str(path.relative_to(root)) + (f" (the blur left {int(rep.get('still_visible'))} place(s) uncovered)" if int(rep.get("still_visible") or 0) > 0 else ""))
                    continue
            counts["pictures_kept"] += 1
            continue
        counts["files"] += 1
        text = texts.get(path)
        if path.with_suffix("") in unnamed_profile_pages and path.suffix.lower() in (".html", ".htm"):          # ANSWERS I CHECK: its text may hold the unrecognised name, so the page sample is left out too
            text = None
        if text is None:
            try:
                path.unlink()
            except OSError:
                pass
            counts["left_out"] += 1
            left.append(str(path.relative_to(root)) + (" (a saved-profile page whose account name was not recognised)" if path.with_suffix("") in unnamed_profile_pages else ""))
            continue
        clean = scrub_text(text, environ=environ, counts=counts, values=vals, settings=sets)
        if clean != text:
            counts["changed"] += 1
            path.write_text(clean, encoding="utf-8")
    out(f"debug scrub (ANSWERS-14): {root}: {counts['files']} text file(s) checked, {counts['changed']} changed: {counts.get('cookies_headers', 0)} cookie/auth header value(s), {counts.get('tokens', 0)} token/session/password value(s), "
        f"{counts.get('bearer_jwt', 0)} bearer/JWT value(s), {counts.get('emails', 0)} e-mail address(es), {counts.get('addresses', 0)} raw outgoing address(es) hashed, {counts.get('account_names', 0)} account name(s), {counts.get('profile_pictures', 0)} profile picture address(es), "
        f"{counts.get('secret_values', 0)} value(s) of this run's own secrets ({len(vals)} secret value(s) known, by name only) replaced; "
        f"{counts['pictures_kept']} picture/video file(s) kept ({counts['pictures_masked']} of a page that showed the account, with its name and picture blurred before it was taken; a picture cannot be scrubbed as text)"
        + (f"; {counts['account_pictures_left_out']} picture(s) of a page that showed the account and were NOT masked, LEFT OUT (browser.yaml debug_scrub.leave_out_unmasked_account_pictures): {', '.join(left_pics[:10])}" if left_pics else "")
        + (f"; LEFT OUT of the artifact (not readable as text, so not checkable, or a page that could show an unrecognised account name): {', '.join(left[:10])}" if left else "")
        + (f"; {len(logged_in_pages)} logged-in page(s) found still saved as HTML: their HTML LEFT OUT with a note in its place and their picture pixelated as a whole (ANSWERS L2; nothing for the owner to do): {', '.join(logged_in_pages[:10])}" if logged_in_pages else ""))
    return counts


# ANSWERS-14 follow-up: blur the account's own name and picture on the page JUST for the debug picture; UNMASK_JS puts every touched element back. Nothing is clicked, typed or sent.
MASK_JS = """(names) => {
  const low = names.map(n => String(n).toLowerCase()).filter(n => n.length >= 3);
  const hit = s => { s = String(s || '').toLowerCase(); return low.some(n => s.includes(n)); };
  const els = new Set();
  const walk = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let t;
  while ((t = walk.nextNode())) { const p = t.parentElement; if (p && !/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(p.tagName) && hit(t.nodeValue)) els.add(p); }
  document.querySelectorAll('[aria-label],[alt],[title]').forEach(e => { if (hit(e.getAttribute('aria-label')) || hit(e.getAttribute('alt')) || hit(e.getAttribute('title'))) els.add(e); });
  document.querySelectorAll('img,image,picture,canvas,video,[style*="background-image"]').forEach(e => {
    const src = [e.getAttribute('src'), e.getAttribute('href'), e.getAttribute('xlink:href'), e.getAttribute('style'), e.getAttribute('alt')].join(' ');
    if (/-19\\/|t1\\.30497-1|t39\\.30808-1|avt-|avatar|profile/i.test(src)) els.add(e.closest('svg') || e);
  });
  let n = 0;
  els.forEach(e => { if (!e.style) return; e.setAttribute('data-ci-debug-mask', e.style.filter || '-'); e.style.filter = 'blur(18px)'; n++; });
  return n;
}"""
# ANSWERS H16 (W10: the blur was checked only by hand): after the blur, the same search again, counting every place that still shows a name or the account picture WITHOUT a blurred element around it.
# 0 means every place found is covered; more than 0 and the scrub step leaves the picture out, as for an unmasked one.
VERIFY_JS = """(names) => {
  const low = names.map(n => String(n).toLowerCase()).filter(n => n.length >= 3);
  const hit = s => { s = String(s || '').toLowerCase(); return low.some(n => s.includes(n)); };
  const covered = e => { for (let x = e; x; x = x.parentElement) { if (x.hasAttribute && x.hasAttribute('data-ci-debug-mask')) return true; } return false; };
  let left = 0;
  const walk = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let t;
  while ((t = walk.nextNode())) { const p = t.parentElement; if (p && !/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(p.tagName) && hit(t.nodeValue) && !covered(p)) left++; }
  document.querySelectorAll('[aria-label],[alt],[title]').forEach(e => { if ((hit(e.getAttribute('aria-label')) || hit(e.getAttribute('alt')) || hit(e.getAttribute('title'))) && !covered(e)) left++; });
  document.querySelectorAll('img,image,picture,canvas,video,[style*="background-image"]').forEach(e => {
    const src = [e.getAttribute('src'), e.getAttribute('href'), e.getAttribute('xlink:href'), e.getAttribute('style'), e.getAttribute('alt')].join(' ');
    if (/-19\\/|t1\\.30497-1|t39\\.30808-1|avt-|avatar|profile/i.test(src) && !covered(e.closest('svg') || e)) left++;
  });
  return left;
}"""
UNMASK_JS = """() => { document.querySelectorAll('[data-ci-debug-mask]').forEach(e => { const v = e.getAttribute('data-ci-debug-mask'); e.style.filter = (v === '-' ? '' : v); e.removeAttribute('data-ci-debug-mask'); }); return true; }"""


def mask_plan(html, environ=None, settings_path="browser.yaml"):
    """(names to blur, masking on?) for a debug picture of this page. Names stay in memory only; the caller records just how many were found and how many elements were blurred."""
    sets = scrub_settings(settings_path)
    return account_names(html, environ), sets["mask_account_in_pictures"]


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv) or ["debug"]
    for folder in args:
        try:
            scrub_tree(folder)
        except Exception as exc:                                                                  # noqa: BLE001 - fail closed: the folder is emptied rather than uploaded unchecked
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
            print(f"debug scrub (ANSWERS-14): {folder}: the scrub failed ({exc.__class__.__name__}), so the folder was REMOVED and nothing from it is uploaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
