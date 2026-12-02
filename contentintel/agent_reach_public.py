"""Agent-Reach's V2EX and Bilibili channels, run through each site's own public JSON API: no login, no browser, so they run on hosted runners like the GitHub channel.

V2EX: hot topics, a node's topics, one topic with its replies, one member. Bilibili: the popular list and one video's page data (not its search, which is signed per request, nor its subtitles, which need a login).
A site's refusal is reported (RATE_LIMITED, NOT_FOUND, UPSTREAM_BROKEN) and never retried. `fetch(url, headers, timeout)` can be replaced in tests; the real one makes one request."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import contract as K

V2EX = "https://www.v2ex.com/api"
BILIBILI = "https://api.bilibili.com/x/web-interface"
TEXT_MAX_CHARS = 20000


def _fetch(url, headers, timeout):
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:                    # noqa: S310 - the hosts are fixed to v2ex.com and bilibili.com by the callers below
        return response.read()


def v2ex_topic_id(target):
    found = re.search(r"v2ex\.com/t/(\d+)", str(target)) or re.fullmatch(r"(\d+)", str(target).strip())
    if not found:
        raise K.Failure(K.BAD_INPUT, "V2EX read: target must be a v2ex.com/t/<number> link or the topic number")
    return found.group(1)


def bilibili_id(target):
    found = re.search(r"\b(BV[0-9A-Za-z]{10})\b", str(target)) or re.search(r"\bav(\d+)\b", str(target), re.I)
    if not found:
        raise K.Failure(K.BAD_INPUT, "Bilibili read: target must be a bilibili.com/video/BV... link, a BV id or an av number")
    return ("bvid", found.group(1)) if found.group(1).startswith("BV") else ("aid", found.group(1))


class PublicSites:
    needs_browser = False

    def __init__(self, channel, *, fetch=None, timeout=30, environ=None):
        if channel not in ("v2ex", "bilibili"):
            raise K.Failure(K.BAD_INPUT, f"no public-API client for {channel!r}")
        self.channel, self.fetch, self.timeout, self.environ = channel, fetch or _fetch, timeout, environ

    def available(self):
        return True

    def _get(self, url):
        headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0 (compatible; contentintel-agent-reach)"}
        try:
            return json.loads(self.fetch(url, headers, self.timeout) or b"null")
        except ValueError:
            raise K.Failure(K.UPSTREAM_BROKEN, f"{self.channel} answered something that is not JSON") from None
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise K.Failure(K.NOT_FOUND, f"{self.channel} has no such page") from None
            if exc.code in (403, 412, 429):
                raise K.Failure(K.RATE_LIMITED, f"{self.channel} refused the request (HTTP {exc.code}): its rate limit or a data-centre block") from None
            raise K.Failure(K.UPSTREAM_BROKEN, f"{self.channel} answered HTTP {exc.code}") from None
        except TimeoutError:
            raise K.Failure(K.TIMEOUT, f"{self.channel} did not answer within {self.timeout} seconds") from None
        except (urllib.error.URLError, OSError) as exc:
            raise K.Failure(K.UPSTREAM_BROKEN, f"{self.channel} could not be reached ({exc.__class__.__name__})") from None

    @staticmethod
    def _v2ex_row(t, content=None):
        return {"title": t.get("title") or "", "url": t.get("url") or "", "description": "", "content": (content if content is not None else t.get("content") or "")[:TEXT_MAX_CHARS],
                "author": (t.get("member") or {}).get("username", ""), "comments": t.get("replies"), "published": t.get("created"), "node": (t.get("node") or {}).get("name", "")}

    def call(self, args):
        args = list(args)
        action, target = args[0], args[1] if len(args) > 1 else ""
        limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 10
        return (self._v2ex if self.channel == "v2ex" else self._bilibili)(action, target, limit)

    def _v2ex(self, action, target, limit):
        if action == "hot":
            return [self._v2ex_row(t) for t in (self._get(V2EX + "/topics/hot.json") or [])[:limit]]
        if action == "node":
            return [self._v2ex_row(t) for t in (self._get(V2EX + "/topics/show.json?" + urllib.parse.urlencode({"node_name": target})) or [])[:limit]]
        if action == "read":
            topic_id = v2ex_topic_id(target)
            topics = self._get(V2EX + f"/topics/show.json?id={topic_id}") or []
            if not topics:
                raise K.Failure(K.NOT_FOUND, "V2EX has no such topic")
            replies = self._get(V2EX + f"/replies/show.json?topic_id={topic_id}") or []
            text = (topics[0].get("content") or "") + "".join(f"\n@{(r.get('member') or {}).get('username', '')}: {r.get('content') or ''}" for r in replies)
            return [self._v2ex_row(topics[0], text)]
        if action == "user":
            m = self._get(V2EX + "/members/show.json?" + urllib.parse.urlencode({"username": target})) or {}
            if not m or m.get("status") == "notfound":
                raise K.Failure(K.NOT_FOUND, "V2EX has no such member")
            return [{"title": m.get("username") or "", "url": m.get("url") or "", "description": m.get("tagline") or "", "content": m.get("bio") or "", "author": m.get("username") or "", "published": m.get("created")}]
        raise K.Failure(K.BAD_INPUT, f"V2EX has no action {action!r} here (hot, node, read, user)")

    def _bilibili(self, action, target, limit):
        def row(v):
            stat = v.get("stat") or {}
            return {"title": v.get("title") or "", "url": f"https://www.bilibili.com/video/{v.get('bvid')}" if v.get("bvid") else "", "description": v.get("desc") or "", "content": v.get("desc") or "",
                    "author": (v.get("owner") or {}).get("name", ""), "likes": stat.get("like"), "views": stat.get("view"), "comments": stat.get("reply"), "published": v.get("pubdate")}
        if action == "hot":
            data = self._get(BILIBILI + "/popular?" + urllib.parse.urlencode({"ps": max(1, min(limit, 50)), "pn": 1})) or {}
            return [row(v) for v in ((data.get("data") or {}).get("list") or [])[:limit]]
        if action == "read":
            key, value = bilibili_id(target)
            data = self._get(BILIBILI + "/view?" + urllib.parse.urlencode({key: value})) or {}
            if data.get("code") not in (0, None):
                raise K.Failure(K.NOT_FOUND, f"Bilibili answered code {data.get('code')}: {data.get('message') or 'no such video'}")
            return [row(data.get("data") or {})]
        raise K.Failure(K.BAD_INPUT, f"Bilibili has no action {action!r} here (hot, read)")
