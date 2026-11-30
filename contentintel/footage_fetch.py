"""The brand's OWN public videos, fetched into its Footage folder automatically, so clips arrive both ways: your team uploads them, and the tool brings in what the brand has already posted.

Where the accounts come from: `own_accounts` in brands/<slug>/brand.yaml when you list them (profile addresses on TikTok, Instagram or YouTube), otherwise the social links found on the brand's own home page (the footer links every shop has).
What it does each run (Footage workflow, every Monday, before the scan): lists each account's newest posts with yt-dlp (listing only, nothing downloaded), skips every post it has already brought in, and downloads up to `max_new` new ones per brand (default 6, so the run stays small and
polite), one at a time with a pause between, each saved as one file into  <Idea Bank folder> / <Brand> / Footage / own-public / <platform> /  in Google Drive. What it brought in is recorded in data/<brand>/extras/footage_fetch.json, so a post is never fetched twice.
It uses the same video route the Idea Bank uses (yt-dlp, then the logged-in browser when the platform refuses yt-dlp). A platform that refuses (Instagram needs a login, YouTube may bot-check GitHub's addresses, TikTok may block a profile listing) is reported with the reason and left for the next run.
Only the brand's own public posts. Nothing is posted, liked or followed."""
import re
import shutil
import tempfile
import time
from pathlib import Path

PLATFORMS = {"instagram": re.compile(r"https?://(?:www\.)?instagram\.com/([A-Za-z0-9_.]{2,30})/?(?=[\"'\s<>?#]|$)"),
             "tiktok": re.compile(r"https?://(?:www\.)?tiktok\.com/@([A-Za-z0-9_.]{2,30})/?(?=[\"'\s<>?#]|$)"),
             "youtube": re.compile(r"https?://(?:www\.)?youtube\.com/(@[A-Za-z0-9_.-]{2,40}|channel/[A-Za-z0-9_-]{10,40}|c/[A-Za-z0-9_.-]{2,40}|user/[A-Za-z0-9_.-]{2,40})/?(?=[\"'\s<>?#]|$)")}
NOT_ACCOUNTS = {"p", "reel", "reels", "explore", "accounts", "about", "stories", "tv", "share", "sharer", "intent"}
MAX_NEW_DEFAULT = 6
LIST_LIMIT = 12
VIDEO_TIMEOUT = 240


def profile_url(platform, name):
    return {"instagram": f"https://www.instagram.com/{name}/", "tiktok": f"https://www.tiktok.com/@{name}", "youtube": f"https://www.youtube.com/{name}"}[platform]


def discover_accounts(html):
    """The brand's own accounts named by social links in a page: [{'platform', 'name', 'url'}], each once. Share and post addresses are not accounts."""
    found, seen = [], set()
    for platform, rx in PLATFORMS.items():
        for m in rx.finditer(str(html or "")):
            name = m.group(1)
            if name.lower() in NOT_ACCOUNTS or (platform, name.lower()) in seen:
                continue
            seen.add((platform, name.lower()))
            found.append({"platform": platform, "name": name, "url": profile_url(platform, name)})
    return found


def configured_accounts(brand_raw):
    """The `own_accounts` list of brand.yaml (profile addresses), as account records; anything that is not a TikTok, Instagram or YouTube profile address is ignored."""
    out = []
    for url in (brand_raw or {}).get("own_accounts") or []:
        found = discover_accounts(str(url))
        out += found[:1]
    return out


def list_posts(account, runner, limit=LIST_LIMIT, timeout=120):
    """(posts, reason): the account's newest posts as [{'id', 'url', 'title', 'seconds'}], by yt-dlp's listing (nothing downloaded). `reason` says why when nothing could be listed."""
    import json
    try:
        done = runner(["yt-dlp", "--flat-playlist", "--dump-json", "--quiet", "--no-warnings", "--playlist-end", str(limit), "--socket-timeout", "20", account["url"]], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return [], "yt-dlp is not installed"
    except Exception as exc:                                                              # noqa: BLE001 - a hang or crash of the lister is reported, never raised
        return [], f"the listing failed ({exc.__class__.__name__})"
    posts = []
    for line in (done.stdout or "").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        vid = str(row.get("id") or "")
        url = row.get("webpage_url") or row.get("url") or ""
        if vid and url.startswith("http"):
            posts.append({"id": vid, "url": url, "title": str(row.get("title") or "")[:80], "seconds": row.get("duration")})
    if not posts:
        last = [ln for ln in (done.stderr or "").strip().splitlines() if ln.strip()]
        return [], (last[-1][:200] if last else "yt-dlp listed no posts")
    return posts, ""


def safe_name(platform, post):
    slug = re.sub(r"[^a-z0-9]+", "-", post["title"].lower()).strip("-")[:40]
    return f"{platform}-{post['id']}" + (f"-{slug}" if slug else "") + ".mp4"


def load(store, slug):
    return store.read_extra(slug, "footage_fetch") or {"fetched": {}, "accounts": [], "failures": []}


def fetch_brand(brand, brand_raw, store, drive, now, *, run_list, download, get, sleep=time.sleep, max_new=MAX_NEW_DEFAULT, max_mb=200, pause=8.0):
    """Fetch what is new for one brand. Returns (lines to print, number of clips brought in)."""
    ledger = load(store, brand.slug)
    accounts = configured_accounts(brand_raw)
    source = "listed in brand.yaml (own_accounts)"
    if not accounts and getattr(brand, "domain", ""):
        try:
            status, html = get(f"https://{brand.domain}/")
            accounts = discover_accounts(html) if status == 200 else []
        except Exception:                                                                 # noqa: BLE001
            accounts = []
        source = "found in the social links of the brand's home page"
    lines = []
    if not accounts:
        return [f"{brand.slug}: no own accounts to fetch from (none listed as own_accounts in brand.yaml and none found on the home page)"], 0
    lines.append(f"{brand.slug}: own accounts {source}: " + ", ".join(f"{a['platform']} {a['name']}" for a in accounts))
    folder = drive.footage_folder(brand.name)
    brought, failures = 0, []
    for account in accounts:
        if brought >= max_new:
            lines.append(f"{brand.slug}: stopped at {max_new} new clip(s) for this run; the next run continues")
            break
        posts, why = list_posts(account, run_list)
        if not posts:
            failures.append({"account": f"{account['platform']} {account['name']}", "at": now, "why": why})
            lines.append(f"{brand.slug}: {account['platform']} {account['name']}: nothing listed ({why})")
            continue
        new = [p for p in posts if f"{account['platform']}:{p['id']}" not in ledger["fetched"]]
        lines.append(f"{brand.slug}: {account['platform']} {account['name']}: {len(posts)} recent post(s), {len(new)} not fetched yet")
        parent = None
        for post in new:
            if brought >= max_new:
                break
            tmp = tempfile.mkdtemp(prefix="footage-")
            try:
                path, reason = download(post["url"], tmp, None, max_mb, VIDEO_TIMEOUT)
                if not path:
                    failures.append({"account": f"{account['platform']} {account['name']}", "post": post["id"], "at": now, "why": str(reason)[:200]})
                    lines.append(f"{brand.slug}:   {account['platform']} {post['id']}: not fetched ({str(reason)[:140]})")
                    continue
                if parent is None:
                    parent = drive.ensure_folder(drive.ensure_folder(folder, "own-public"), account["platform"])
                name = safe_name(account["platform"], post)
                data = Path(path).read_bytes()
                drive.upload(parent, name, data, "video/mp4")
                ledger["fetched"][f"{account['platform']}:{post['id']}"] = {"name": name, "at": now, "seconds": post.get("seconds"), "url": post["url"], "size_mb": round(len(data) / 1_000_000, 1)}
                brought += 1
                lines.append(f"{brand.slug}:   {account['platform']} {post['id']}: saved as {name} ({round(len(data) / 1_000_000, 1)} MB)")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            sleep(pause)
    ledger["accounts"] = [f"{a['platform']}:{a['name']}" for a in accounts]
    ledger["failures"] = (failures + ledger.get("failures", []))[:30]
    ledger["updated"] = now
    store.write_extra(brand.slug, "footage_fetch", ledger)
    lines.append(f"{brand.slug}: brought in {brought} new clip(s); {len(ledger['fetched'])} fetched in all" + (f"; {len(failures)} refused or failed (reasons above)" if failures else ""))
    return lines, brought
