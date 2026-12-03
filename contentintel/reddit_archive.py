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
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as resp:                                    # noqa: S310 - fixed https host
        return resp.status, resp.read().decode("utf-8", "replace")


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


def search(query, n=10, *, subreddit="", since_days=365, http=None, now=None):
    """(rows, note): up to n archive posts matching query, best-scored first. Never raises: a refusal, a timeout or an unreadable answer is the note and rows is []."""
    http = http or _default_http
    now = now or datetime.now(timezone.utc)
    after = int(now.timestamp()) - int(since_days) * 86400
    url = f"{BASE}?q={quote(str(query))}&size={max(1, min(int(n), 50))}&sort=desc&sort_type=score&after={after}"
    if subreddit:
        url += f"&subreddit={quote(re.sub(r'^r/', '', str(subreddit)))}"
    try:
        status, text = http(url)
    except Exception as exc:                                                       # noqa: BLE001 - a diagnostic, never a new failure
        return [], f"the Reddit archive could not be reached ({exc.__class__.__name__})"
    if status != 200:
        return [], f"the Reddit archive answered HTTP {status}"
    try:
        data = json.loads(text)
    except ValueError:
        return [], "the Reddit archive answered something that is not JSON"
    raw = data.get("data") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return [], "the Reddit archive answer held no list of posts"
    rows = [r for r in (normalize(d) for d in raw) if r]
    return rows[:n], f"the Reddit archive returned {len(rows)} post(s) for {query!r}"
