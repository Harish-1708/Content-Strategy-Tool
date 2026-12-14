"""Batch 3: MoneyPrinterTurbo (MPT), the open-source short-video generator, driven through its HTTP API from briefs. BUILT FOR A HOST AND SWITCHED OFF.
MPT is a web application: it has to be RUNNING somewhere (Cloud Run is the planned host, see docs/platform/mpt-cloud-run.md). A GitHub job starts, runs and stops, so it cannot host it, and cookies cannot help (there is
no site to log into: it is software you install). So nothing here runs until the owner says a host is ready: `mpt.yaml` has `enabled: false`, and even then MPT_URL must name the host.
What it does when on: (1) DRAFTS: one draft video per concept of a brief; (2) EXECUTABLE BRIEFS: only a brief that passed the claims gate and the brief rules is turned into jobs (a brief that needs review is refused with the reason); (3) HOOK A/B RENDERS:
the same concept rendered with several different opening lines, labelled A, B, C, so the hooks can be compared. PUBLISHING IS OFF AND CANNOT BE SWITCHED ON HERE: this module has no publish, upload or post function at all;
a draft is a file for the owner to look at. Free stock footage (Pixabay by default, free with no card, because Pexels has paused new key issuance; Pexels when its key exists) is what MPT uses: the key goes into MPT's own configuration on the host, not into this tool."""
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

CONFIG = "mpt.yaml"
DEFAULTS = {"enabled": False, "brand_pictures": True, "ai_filler_images": 2, "terms_max_age_days": 14, "keep_in_drive": True, "stock_fallback": False, "stock_source": "auto", "aspect": "9:16", "voice": "en-US-JennyNeural-Female", "clip_seconds": 4, "max_hooks": 3, "timeout_seconds": 900, "poll_seconds": 10}


class MptOff(Exception):
    pass


class MptError(Exception):
    pass


def load_config(path=CONFIG):
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except OSError:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be a mapping")
    unknown = set(raw) - set(DEFAULTS) - {"publishing"}
    if unknown:
        raise ValueError(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k != "publishing"}}                       # `publishing` is read and ignored: there is nothing to switch on
    cfg["enabled"] = cfg["enabled"] is True
    cfg["stock_fallback"] = cfg["stock_fallback"] is True                                       # F22: OFF by the owner's decision: a stock clip never stands in for a brand picture
    cfg["max_hooks"] = max(1, min(5, int(cfg["max_hooks"])))
    return cfg


def stock_lines(cfg, environ):
    """FOLLOW-UP 31 RF4: the stock-footage route in plain words. Pexels was dropped on 2026-12-10 (it issues no new keys) and is NEVER asked for; Pixabay is the route: set or not set by NAME only (the value is never printed).
    An older line from a renderer that still says 'add PEXELS_API_KEY / PIXABAY_API_KEY' is answered here: only PIXABAY_API_KEY matters."""
    pix = bool((environ.get("PIXABAY_API_KEY") or "").strip())
    src = stock_source(cfg, environ)
    if pix:
        return [f"stock footage: PIXABAY_API_KEY is SET; footage is fetched from {src} (Pexels is dropped: no PEXELS_API_KEY is needed or asked for)"]
    return ["stock footage: PIXABAY_API_KEY is NOT SET, so no stock clips can be fetched; the slideshow of the brand's own pictures still renders. Add the PIXABAY_API_KEY secret in GitHub Secrets (free, no card, pixabay.com/api/docs). "
            "Pexels is dropped: no PEXELS_API_KEY is needed or asked for"]


def stock_source(cfg, environ):
    """Where MoneyPrinterTurbo takes its stock footage from: 'pexels' or 'pixabay' (both free, no card). `auto` uses Pexels when a Pexels key exists and otherwise PIXABAY: Pexels has paused new key issuance (checked 2026-11-23),
    so Pixabay is the default until a Pexels key can be created. The keys themselves live in MoneyPrinterTurbo's own configuration on the host, not in this tool."""
    choice = cfg.get("stock_source", "auto")
    if choice in ("pexels", "pixabay"):
        return choice
    return "pixabay"                                                                             # FOLLOW-UP 32: Pexels is dropped; an old PEXELS_API_KEY in the environment no longer switches the source


def default_get_json(url, timeout=20):
    import json as _json
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "KelsonResearchBot/1.0"}), timeout=timeout) as r:                  # noqa: S310 - a fixed https address of the stock provider
            return r.status, _json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception as exc:                                                                                                                            # noqa: BLE001
        return 0, {"error": type(exc).__name__}


def check_stock_keys(environ, getter=default_get_json):
    """[(provider, state, detail)] for the free stock footage providers, by NAME only (a key's value is never printed): NOT SET, SET and ANSWERED (one real test search: LIVE-PROVEN), or SET but REJECTED / unreachable.
    The key MoneyPrinterTurbo uses lives in ITS own configuration on the host; this reports the GitHub secret that the deploy hands it."""
    rows = []
    key = (environ.get("PIXABAY_API_KEY") or "").strip()
    if not key:
        rows.append(("pixabay", "NOT SET", "no PIXABAY_API_KEY in this run's environment: add the secret (pixabay.com/api/docs, free, no card)"))
    else:
        status, data = getter(f"https://pixabay.com/api/?key={key}&q=sweatpants&per_page=3&safesearch=true")
        if status == 200 and isinstance(data, dict) and "totalHits" in data:
            rows.append(("pixabay", "SET and ANSWERED", f"a test search returned {len(data.get('hits') or [])} result(s) of {data.get('totalHits')}: the key is LIVE-PROVEN"))
        elif status in (400, 401, 403):
            rows.append(("pixabay", "SET but REJECTED", f"Pixabay answered {status}: the key was refused"))
        else:
            rows.append(("pixabay", "SET but not proven", f"Pixabay answered {status or 'nothing'}: try again"))
    rows.append(("pexels", "SET" if (environ.get("PEXELS_API_KEY") or "").strip() else "NOT SET", "Pexels has paused new key issuance (checked 2026-11-23): none is needed while Pixabay answers"))
    return rows


def ensure_on(cfg, environ):
    """The base URL of the host, or MptOff with the reason. Both the owner's switch and a host address are needed."""
    url = (environ.get("MPT_URL") or "").strip().rstrip("/")
    if environ.get("MPT_IN_JOB") == "1" and re.match(r"^http://(127\.0\.0\.1|localhost):\d+$", url):                  # the in-job route (mpt-job.yml): MoneyPrinterTurbo runs INSIDE the GitHub job on this machine; no outside host. Only a loopback address qualifies.
        return url
    if not cfg["enabled"]:
        raise MptOff("MoneyPrinterTurbo is OFF (mpt.yaml: enabled: false): it stays off until the owner says a host is ready")
    url = (environ.get("MPT_URL") or "").strip().rstrip("/")
    if not url.startswith("https://"):
        raise MptOff("MPT_URL is not set to the https address of the MoneyPrinterTurbo host: nothing can be rendered without a running instance")
    return url


def default_http(method, url, body=None, timeout=60, token=""):
    """One JSON call to the host. `token` is the Google identity token a private Cloud Run service asks for (MPT_TOKEN): the service is deployed WITHOUT public access, so nobody else can use it."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "KelsonResearchBot/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:                                  # noqa: S310 - the owner's own https host
            return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            return exc.code, {}


FULL_RESPONSE = 6000      # M6/F19: the whole server answer is printed (it was cut at 160 characters, then at 1500); a longer one ends with a note that says how much was left out, never silently


def whole(text, limit=None):
    """The text in full up to `limit` characters; beyond that it ends with how many characters were left out (never cut without saying so)."""
    text, limit = str(text), int(limit or FULL_RESPONSE)
    return text if len(text) <= limit else text[:limit] + f" ... [{len(text) - limit} more character(s) not shown]"


def materials_root(environ=None):
    """F19 M8: the ONLY folder MPT's server reads local pictures from is ./storage/local_videos inside its own folder (it skipped all 26 pictures under /tmp/mpt-materials: "path is outside the allowed directory").
    The brand pictures are staged there. MPT_HOME is where the job cloned MPT (default /tmp/mpt)."""
    import os
    env = os.environ if environ is None else environ
    return Path(env.get("MPT_HOME") or "/tmp/mpt") / "storage" / "local_videos" / "brand-pictures"


def materials_verdict(log_text):
    """F19 M8: what the server's own log says about the pictures it was sent: how many it skipped as outside the allowed folder, how many tasks failed for want of valid materials. One line either way, so a stock draft cannot pass for a brand-pictures draft."""
    skipped = len(re.findall(r"skip unsafe local material", log_text or ""))
    failed = len(re.findall(r"no valid local video materials", log_text or ""))
    if skipped or failed:
        return (f"mpt: BRAND PICTURES NOT USED: the server skipped {skipped} picture(s) as unsafe (outside its allowed folder) and {failed} task(s) failed for want of valid local materials; "
                "those drafts are stock footage")
    return "mpt: brand pictures: the server skipped none and no task failed for want of materials"


def read_log_tail(path="/tmp/mpt.log", lines=40):
    """The last lines of the MPT server's own log, so a failed job says WHY in the run log. Never raises; says so when the file is missing."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"(the MPT server log {path} could not be read: {exc.__class__.__name__})"
    tail = [ln for ln in text.splitlines() if ln.strip()][-lines:]
    return "\n".join(tail) if tail else f"(the MPT server log {path} is empty)"


class Client:
    def __init__(self, base_url, http=default_http, sleep=time.sleep, clock=time.monotonic):
        self.base, self.http, self.sleep, self.clock = base_url.rstrip("/"), http, sleep, clock

    def create(self, params):
        status, body = self.http("POST", self.base + "/api/v1/videos", params, 60)
        task = ((body or {}).get("data") or {}).get("task_id")
        if status != 200 or not task:
            raise MptError(f"MPT did not accept the job (HTTP {status}): {whole(body)}")
        return str(task)

    def wait(self, task_id, timeout=900, poll=10):
        """The finished task: {state, progress, videos}. state 1 is complete, -1 failed (MPT's own codes); a job not finished in `timeout` seconds raises."""
        t0 = self.clock()
        while True:
            status, body = self.http("GET", f"{self.base}/api/v1/tasks/{task_id}", None, 30)
            data = (body or {}).get("data") or {}
            if status == 200 and data.get("state") == 1:
                return {"state": 1, "progress": data.get("progress", 100), "videos": [str(v) for v in (data.get("videos") or [])]}
            if status != 200 or data.get("state") == -1:
                raise MptError(f"MPT failed the job (HTTP {status}, state {data.get('state')}, progress {data.get('progress')}): {whole(body)}")
            if self.clock() - t0 > timeout:
                raise MptError(f"MPT did not finish within {timeout} seconds (progress {data.get('progress')})")
            self.sleep(poll)


def terms_from(text, limit=6):
    stop = {"the", "and", "with", "that", "this", "show", "shot", "then", "into", "from", "your", "for", "are", "one", "his", "her"}
    words = [w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in stop]
    return ", ".join(list(dict.fromkeys(words))[:limit])


def params_for(concept, cfg, *, hook=None, brand="", source="pixabay", terms="", materials=None, motion="zoom"):
    """The MPT request for one concept (a draft). `hook` replaces the opening line of the script (an A/B variant). Nothing in it asks MPT to publish: it has no such field.
    F16: the script is the VALUES of the concept's card (draft_media.clean_script: no "Headline:" labels, plain apostrophes), the footage terms are phrases (draft_media.terms_for), and with `materials` the picture
    source is the brand's own pictures on disk (video_source "local") instead of stock."""
    from . import draft_media as DM
    script = DM.clean_script(concept)
    if hook:
        rest = script.split(". ", 1)[1] if ". " in script else ""
        script = (DM.plain(hook).strip().rstrip(".") + ". " + rest).strip()
    if not script:
        raise MptError(f"the concept {concept.get('name', '')!r} has no script")
    params = {"video_subject": str(concept.get("name") or brand or "draft")[:100], "video_script": script, "video_terms": terms or terms_from(concept.get("visual_direction") or script),
              "video_aspect": cfg["aspect"], "video_clip_duration": cfg["clip_seconds"], "voice_name": cfg["voice"], "video_count": 1, "subtitle_enabled": True, "video_source": source}
    if materials:
        params.update(video_source="local", video_materials=materials, image_motion=motion)
    return params


def jobs_from_brief(brief, cfg, *, status="ready", violations=(), brand="", source="pixabay", blocked=None, skipped=None, prepare=None):
    """EXECUTABLE BRIEFS: [(label, params)] for a brief that is fit to execute. A brief that needs review, or has any error violation (a blocked claim, a broken rule), is refused with the reason: a draft video
    is never made from a brief a person has not cleared. `blocked` {concept number: reason} (the storyboard gate): those concepts are NOT rendered and are listed in `skipped` (F16 N5-4). `prepare(n, concept)` gives
    {terms, materials} for a concept."""
    errors = [v for v in violations if v.get("severity") == "error"]
    if status != "ready" or errors:
        why = "; ".join(f"{v.get('where', '')}: {v.get('message', '')}"[:100] for v in errors[:3]) or f"its status is {status!r}, not 'ready'"
        raise MptError("the brief is not executable: " + why)
    jobs = []
    for n, c in enumerate(brief.get("concepts", []), 1):
        if not c.get("script"):
            continue
        if blocked and n in blocked:
            if skipped is not None:
                skipped.append((f"concept {n}", blocked[n]))
            continue
        extra = (prepare(n, c) if prepare else {}) or {}
        if extra.get("skip"):                                                                          # F22: no brand picture could be used and no stock clip stands in for it: the concept is skipped (the caller prints the reason)
            continue
        jobs.append((f"concept {n}", params_for(c, cfg, brand=brand, source=source, terms=extra.get("terms", ""), materials=extra.get("materials"))))
    return jobs


def hook_variants(concept, hooks, cfg, brand="", source="pixabay", terms="", materials=None):
    """HOOK A/B RENDERS: [(label, params)], the same concept with each hook as its opening line: A is the concept's own, then B, C... (at most max_hooks in all)."""
    out = [("A (the concept's own hook)", params_for(concept, cfg, brand=brand, source=source, terms=terms, materials=materials))]
    for i, hook in enumerate([h for h in hooks if str(h).strip()][: cfg["max_hooks"] - 1], 1):
        out.append((f"{chr(65 + i)} ({str(hook).strip()[:40]})", params_for(concept, cfg, hook=str(hook), brand=brand, source=source, terms=terms, materials=materials)))
    return out


def video_urls(client, task, video):
    """F14 item 22: MPT answers with a path as often as with a full address (the job that failed in Actions was given a relative task path, "unknown url type"). Every way it can be read, best first: the address as given when it is
    complete; otherwise the server's own address plus the path; then MPT's task folder (/tasks/<task id>/<file>) on the same server."""
    video = str(video).strip()
    if video.startswith(("http://", "https://")):
        return [video]
    base = str(getattr(client, "base", "") or "").rstrip("/")
    name = video.replace("\\", "/").rsplit("/", 1)[-1]
    out = [f"{base}/{video.lstrip('/')}"]
    out += [f"{base}/tasks/{task}/{name}", f"{base}/api/v1/download/{task}/{name}"]
    return list(dict.fromkeys(u for u in out if base))


def _fetch_first(client, task, video, fetch):
    """The first address that answers; the last error is raised as an MptError that names every address tried."""
    errors = []
    for url in video_urls(client, task, video):
        try:
            data = fetch(url)
            if data:
                return data
            errors.append(f"{url}: empty answer")
        except Exception as exc:                                                         # noqa: BLE001 - try the next address
            errors.append(f"{url}: {exc.__class__.__name__}: {str(exc)[:60]}")
    raise MptError("the video could not be downloaded from any address MPT's answer points to: " + "; ".join(errors)[:300])


def render(client, jobs, cfg, *, manifest=None, outdir=None, fetch=None, probe=None, gate=None, stock_source="", log_tail=None, say=print):
    """Make each job and keep the result: [{label, task_id, videos, path, measured, passed, failures}]. With a manifest each step is recorded; with `fetch`, `probe` and `gate` the video is downloaded, measured and checked."""
    from . import openmontage as OM
    results = []
    for label, params in jobs:
        step = manifest.start(label, "moneyprinterturbo", params) if manifest else None
        entry = {"label": label}
        try:
            try:
                task = client.create(params)
                done = client.wait(task, cfg["timeout_seconds"], cfg["poll_seconds"])
            except MptError as first:
                if params.get("video_source") != "local" or not stock_source or "failed the job" not in str(first):
                    raise
                # M6: the job that used the brand's own pictures failed inside MPT. Say why as far as the server says, then make the draft once from stock footage so the run still gives a video.
                entry["local_error"] = whole(first)
                say(f"mpt: {label}: the brand-pictures job failed inside MPT: {first}")
                if log_tail:
                    say("mpt: the MPT server's own log (last lines):\n" + log_tail())
                params = {k: v for k, v in params.items() if k not in ("video_materials", "image_motion")}
                params["video_source"] = stock_source
                entry["fallback"] = f"stock footage ({stock_source}) after the brand-pictures job failed"
                say(f"mpt: {label}: trying once more with stock footage ({stock_source})")
                task = client.create(params)
                done = client.wait(task, cfg["timeout_seconds"], cfg["poll_seconds"])
            entry.update(task_id=task, videos=done["videos"])
            if done["videos"] and outdir and fetch:
                path = Path(outdir) / f"{re.sub(r'[^a-z0-9]+', '-', label.lower()).strip('-')}-{task[:8]}.mp4"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(_fetch_first(client, task, done["videos"][0], fetch))
                entry["path"] = str(path)
                if probe and gate is not None:
                    entry["measured"] = probe(path)
                    entry["passed"], entry["failures"] = OM.quality_gate(entry["measured"], gate)
            ok = entry.get("passed", True)
            if manifest:
                manifest.finish(step, output=entry.get("path", ", ".join(done["videos"])), gate=entry.get("failures"), ok=ok, note="" if ok else "quality gate failed")
        except (MptError, OSError) as exc:
            entry.update(error=whole(exc))
            if log_tail:                                                            # F19 M6: printed on every failure, also when the stock retry failed after the pictures job did (the log is newer then)
                say("mpt: the MPT server's own log" + (" after the stock retry" if entry.get("local_error") else "") + " (last lines):\n" + log_tail())
            if manifest:
                manifest.finish(step, ok=False, note=str(exc)[:200])
        results.append(entry)
    return results
