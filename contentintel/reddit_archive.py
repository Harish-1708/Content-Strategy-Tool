"""Reddit posts from a public archive (PullPush), the route that needs no login, no proxy and no Apify money.

Why it exists (Follow-up 13, items 4 and 29): both Trudax Reddit actors failed live (Voice #49: "Invalid input";
Acceptance #30: "run-failed") and both default to Apify's RESIDENTIAL proxy, which is on hold by the owner's
decision. An archive API is asked over plain HTTPS from the runner. It is a public service run by others: it can
be slow, lag behind Reddit by days, or be down, so every failure is a plain note, never an exception, and the
caller carries on with the other sources. Nothing here logs in, hides who is asking or works around a block.
"""
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

BASE = "https://api.pullpush.io/reddit/search/submission/"
USER_AGENT = "contentintel/1.0 (research tool; reads public Reddit posts through an archive)"


def _default_http(url, timeout=25):
    from urllib.error import HTTPError
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as resp:                                # noqa: S310 - fixed https host
            return resp.status, resp.read().decode("utf-8", "replace")
    except HTTPError as exc:                                                       # FOLLOW-UP 65 item 3c: the archive's own refusal is reported as ITS status (HTTP 422 / 403), not as 'could not be reached'
        return exc.code, ""


def _iso(epoch):
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def normalize(d):
    """One archive submission as the row shape the Reddit lanes already use ({title, body, url, score, numComments, createdAt, subreddit, id}), or None without an id or words."""
    if not isinstance(d, dict):
        return None
    ident = str(d.get("id") or "").strip()
    title = str(d.get("title") or "").strip()
    body = str(d.get("selftext") or d.get("body") or "").strip()
    if body in ("[removed]", "[deleted]"):
        body = ""
    if not ident or not (title or body):
        return None
    link = str(d.get("permalink") or "")
    url = "https://www.reddit.com" + link if link.startswith("/") else str(d.get("full_link") or d.get("url") or "")
    if not url.startswith("http"):
        url = f"https://www.reddit.com/comments/{ident}/"
    return {"id": ident, "title": title, "body": body, "url": url, "score": d.get("score") or 0,
            "numComments": d.get("num_comments") or 0, "createdAt": _iso(d.get("created_utc")),
            "subreddit": str(d.get("subreddit") or "")}


def _url(query, n, subreddit, after, full=True):
    url = f"{BASE}?q={quote(str(query))}&size={max(1, min(int(n), 50))}"
    if full:
        url += f"&sort=desc&sort_type=score&after={after}"
    if subreddit:
        url += f"&subreddit={quote(re.sub(r'^r/', '', str(subreddit)))}"
    return url


def search(query, n=10, *, subreddit="", since_days=365, http=None, now=None):
    """(rows, note): up to n archive posts matching query, best-scored first. Never raises: a refusal, a timeout or an unreadable answer is the note and rows is [].
    FOLLOW-UP 65 item 3c (Collect #120: the archive answered HTTP 422 / 403 for every brand): HTTP 422 means the archive rejected a PARAMETER of the query, so the same question is asked ONCE more with only the search words, the size and the subreddit (no sort or date window), and the note says both answers.
    HTTP 403 is a refusal: it is reported as it is and never worked around (nothing here hides who is asking)."""
    http = http or _default_http
    now = now or datetime.now(timezone.utc)
    after = int(now.timestamp()) - int(since_days) * 86400
    note_prefix = ""
    try:
        status, text = http(_url(query, n, subreddit, after))
        if status == 422:
            first = status
            status, text = http(_url(query, n, subreddit, after, full=False))
            note_prefix = f"the Reddit archive answered HTTP {first} to the full query (sorted, date window); asked again with only the search words and size: HTTP {status}; "
    except Exception as exc:                                                       # noqa: BLE001 - a diagnostic, never a new failure
        return [], f"{note_prefix}the Reddit archive could not be reached ({exc.__class__.__name__})"
    if status != 200:
        return [], f"{note_prefix}the Reddit archive answered HTTP {status}" + (" (a refusal: not worked around; the Apify actor and the browser routes are the other ways to Reddit)" if status == 403 else "")
    try:
        data = json.loads(text)
    except ValueError:
        return [], f"{note_prefix}the Reddit archive answered something that is not JSON"
    raw = data.get("data") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return [], f"{note_prefix}the Reddit archive answer held no list of posts"
    rows = [r for r in (normalize(d) for d in raw) if r]
    return rows[:n], f"{note_prefix}the Reddit archive returned {len(rows)} post(s) for {query!r}"
