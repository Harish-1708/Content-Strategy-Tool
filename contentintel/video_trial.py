"""Video trial harness: one clip per site, go/no-go each, on dummy accounts.

The free video generation that exists lives in consumer web apps, not APIs, so
the only way to test it is a logged-in browser. This module drives that test,
one clip per site, through the same cookie-session method as the logged-in
sessions (contentintel/browser.py + contentintel/stealth.py): the dummy
account's cookies are the session, the account keeps one pinned identity, the
browser paces like a person, and every action is written to a per-run log with
a human score.

What it is NOT: a comparison across providers (each site's trial stands on
its own), a production lane, or a way to publish anything. Output is a draft
only — watermarked, personal-use, publishing OFF.

What it never does: create an account, log in with a password on a run, spend
money, generate more than ONE clip per site per run, or touch the developer's
files. It plugs into his code the way an external connection does: it imports
``contentintel.browser`` (open_browser, parse_cookies, describe_cookies) and
``contentintel.stealth`` (resolve, resolve_identity, ReadLog, human_score) and
``contentintel.human`` (resolve), reads the pacing/human/stealth blocks of
browser.yaml, and calls them — it never reimplements session handling, browser
launch or human pacing, and it never edits browser.yaml (its ``sites`` must
stay exactly the four the developer lists; this module builds its own minimal
per-site config instead of calling load_browser_settings).

Selectors and markers below are FIRST GUESSES from the per-site research
(hidden_files/video-trial-sites-research.md, read from each vendor's own
official pages on 2026-11-17), the way browser.yaml's own header says its
addresses and button names are first guesses: the first live run is expected
to correct them, and the run says plainly what it could not find. Facts the
research could only get from a third-party guide are marked "reported" and
must be confirmed in the logged-in session.

Run it: ``python -m contentintel.video_trial --site all --dry-run --brand duderobe`` first
(plan only, no browser), then without --dry-run for the real trial. One clip
per site, hard cap, enforced in code (ClipBudget).

Image studios: the same logged-in accounts also do images, and the same
trial drives them — one image per site, saved to Generated Content /
Photo / <Brand name> and one row in that brand's Catalogue sheet, tab
"Photos" (the same tab Pollinations writes). A trial with ``--site all``
runs the video studios only; an image studio is trialled by naming it
(``--site kling-image``). Pollinations stays the no-key image route
(photo_trial.py).

Where a made clip goes: ONLY to the brand the run is for. The clip is saved
to Shared Drive 'Idea Bank Automation' / Generated Content / VIDEO /
<Brand name> under the name
``YYYY-MM-DD_<brand>_<site>_<model>_<prompt-slug>.mp4``, and one row is
appended to that brand's own Catalogue sheet, tab "Video Trials", with the
Drive link. A clip for DudeRobe never lands in Swoveralls' or Defi Snacks'
folder or sheet. The save reuses the tool's own Drive and Sheets code
(contentintel/drive.py, contentintel/sheets.py, contentintel/brands.py) by
import — it never copies them and never hard-codes a folder or sheet id. A
trial that makes no clip records nothing in Drive or in the Sheet; its
verdict is already in video_trial.json. A save that fails never loses the
verdict: the trial result stands, the exact error is printed and recorded,
and the run still exits 0.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import brands as brands_mod
from . import browser as browser_mod
from . import drive as drive_mod
from . import human as human_mod
from . import stealth as stealth_mod
from .store import Store

# One clip per site per run. Not a default to tune: the trial is one clip, and
# a second generation from the same account in the same run is the shape of
# hammering a free tier, not testing it.
MAX_CLIPS_PER_SITE = 1
# A generation takes minutes, not seconds. Poll for a finished clip this long
# before calling it a no-go; a site that has not finished by then has failed
# the trial, however good its model is.
DEFAULT_MAX_WAIT_SECONDS = 600
DEFAULT_POLL_SECONDS = 30
# A clip download is a few megabytes at most on these free tiers; anything
# larger than this is not a clip.
MAX_CLIP_BYTES = 200_000_000
# The prompt used when none is given: brand-neutral, so the trial tests the
# mechanism, not a brand.
DEFAULT_PROMPT = ("A red bicycle leaning against a wooden fence in a sunny "
                  "garden, gentle breeze, steady camera")
# The log and verdicts never hold a cookie value, a password or a secret
# value — only secret NAMES and counts, the way describe_cookies does it.


class TrialError(Exception):
    """Something is wrong with the trial itself (config, budget, input); the
    message says what a person can do. A site that fails its trial is a
    verdict, not this."""


# Challenge phrases: what a real challenge actually SHOWS on the page.
# The bare word "captcha" must never be a marker: Generation #4 (2026-11-19)
# proved it false-positives twice — Dreamina loads a captcha SDK on every
# page (the word sits in a script address, captcha.js), and Google Flow's
# logged-out page carries the reCAPTCHA disclaimer in its footer. Both were
# misreported as "blocked (captcha)" when the real state was a login wall.
# challenge_or_warning therefore matches these phrases against the page's
# VISIBLE text only, never its raw HTML.
CHALLENGE_MARKERS = [
    "complete the captcha",
    "i'm not a robot",
    "verify you're human",
    "verify you are human",
    "slide to verify",
    "complete the verification",
    "verify to continue",
    "confirm it's you",
    "verify it's you",
    "unusual activity",
    "suspicious activity",
]


# ---------------------------------------------------------------------------
# The drivers: one entry per site. "reported" facts come from a third-party
# guide, not the vendor's own page, and are confirmed only in the logged-in
# session. Selectors are first guesses, to be corrected on the first live run.
# ---------------------------------------------------------------------------

DRIVERS = {
    "pixverse": {
        "label": "PixVerse",
        "kind": "video",
        "model": "V6",
        "app_url": "https://app.pixverse.ai",
        "cookies_secret": "PIXVERSE_COOKIES",
        "free": {"credits": "60 initial + 30 daily, renew 00:00 UTC, expire same day",
                 "resolution": "720p (live page default; research said 540p cap)", "watermarked": True, "commercial": False},
        "flow_notes": [
            "prompt box is the main entry; defaults V6, 720p, 16:9, 5s (live page; research said 540p)",
            "duration 1-15s (default 5s); 2 concurrent generations",
            "generations land in the Library; download from there",
        ],
        "prompt_selectors": ["textarea[placeholder*=\"Describe\" i]", "textarea",
                            "textarea[placeholder*=\"prompt\" i]",
                            "div[contenteditable=\"true\"]", "div[role=\"textbox\"]",
                            "input[placeholder*=\"prompt\" i]"],
        # A promo modal (Black Friday, Nov 2026) covers the page and its
        # backdrop intercepts every click, so the prompt box cannot be
        # typed into until the modal is closed. The close button is the
        # X at the top-right of the open dialog; dismissed best-effort
        # (if no modal is showing, nothing matches and we carry on).
        "dismiss_selectors": ["div[data-open][role=\"dialog\"] button.absolute.right-6.top-6"],
        "model_steps": [],            # V6 is the app default; nothing to select
        "generate_selectors": ["button:has-text(\"Create\")", "button:has-text(\"Generate\")",
                               "text=Generate"],
        "done_markers": ["a[href$=\".mp4\"]"],
        "download_link_contains": [".mp4"],
        "logged_in_markers": ["library", "my creations", "generate"],
        "login_wall_markers": ["log in", "sign in", "create an account"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
    "google_flow": {
        "label": "Google Flow",
        "kind": "video",
        "model": "Veo 3.1 Lite",
        "app_url": "https://flow.google.com",
        "cookies_secret": "GOOGLE_FLOW_COOKIES",
        "free": {"credits": "50/day, no rollover, refresh triggered by first generation",
                 "resolution": "720p", "watermarked": True, "commercial": False},
        "flow_notes": [
            "Google account required, 18+, Chromium browser",
            "prompt box defaults to an IMAGE model: click the model name and choose Video + Veo 3.1 Lite",
            "cost is shown before generation; generations appear as tiles",
            "non-subscribers are blocked from video generation ~2-5 PM UTC",
            "Veo 3.1 Fast/Quality retire 2026-12-05; Lite survives",
        ],
        "prompt_selectors": ["textarea", "div[contenteditable=\"true\"]", "div[role=\"textbox\"]"],
        # A new project must be opened first: the prompt box lives inside a
        # project, not on the projects list. (Research — Google's own help
        # page; never seen live. Google Flow is held for the next message.)
        "enter_selectors": ["button:has-text(\"New project\")", "text=New project"],
        "model_steps": [
            ["button:has-text(\"Veo\")", "text=Veo 3.1"],
            ["text=Veo 3.1 Lite", "button:has-text(\"Lite\")"],
        ],
        "generate_selectors": ["button:has-text(\"Generate\")", "text=Generate"],
        "done_markers": ["a[href$=\".mp4\"]"],
        "download_link_contains": [".mp4"],
        # "create" is NOT a marker: the logged-out marketing page's main
        # button is "Create with Google Flow", so "create" calls a logged-out
        # page logged in (Generation #4). "new project" / "my projects" only
        # appear in the logged-in studio.
        "logged_in_markers": ["new project", "my projects"],
        "login_wall_markers": ["sign in", "create your google account"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "out of credits", "credit limit"],
        "max_wait_seconds": 600,
        # Non-subscribers are blocked from video generation in these UTC
        # hours (Google's own help page). The runner skips the site with a
        # plain reason instead of burning a generation on the block.
        "peak_hours_utc": (14, 15, 16),
    },
    "dreamina": {
        "label": "Dreamina",
        "kind": "video",
        "model": "Seedance 2.0",
        "models": ["Seedance 2.0", "Seedance Mini"],
        # Seedance 2.5 costs 37 credits/sec at 720p: a 5s clip is 185 credits,
        # more than the reported 120/day free allowance. Free credits cannot
        # buy one 2.5 clip, so 2.5 is forbidden here, not a fallback.
        "forbidden_models": ["Seedance 2.5"],
        "app_url": "https://dreamina.capcut.com",
        "cookies_secret": "DREAMINA_COOKIES",
        "free": {"credits": "reported 120/day, no rollover (amount NOT stated on the official page)",
                 "resolution": "720p", "watermarked": True, "commercial": False},
        "flow_notes": [
            "open the Video tab, pick the model, set aspect 9:16/16:9 and length 5-10s",
            "exact price is shown on the Generate button before you commit",
            "Seedance 2.0 is 17 credits/sec, Mini 5/sec; 2.5 is 37/sec and is NOT tried",
            "preview the result, then download it",
        ],
        "prompt_selectors": ["textarea", "div[contenteditable=\"true\"]"],
        "model_steps": [
            ["text=Seedance 2.0", "button:has-text(\"Seedance 2.0\")"],
        ],
        "generate_selectors": ["button:has-text(\"Generate\")", "text=Generate"],
        "done_markers": ["a[href$=\".mp4\"]"],
        "download_link_contains": [".mp4"],
        "logged_in_markers": ["video", "my creations", "generate"],
        "login_wall_markers": ["log in", "sign in"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
    "kling": {
        "label": "Kling",
        "kind": "video",
        "model": "Kling 4.0",
        "app_url": "https://kling.ai",
        "cookies_secret": "KLING_COOKIES",
        "free": {"credits": "monthly promotional credits, amount unpublished (reported 66/month + 3 trials)",
                 "resolution": "720p only (1080p is premium-only)", "watermarked": True, "commercial": False},
        "flow_notes": [
            "creation workspace; Omni Reference is the default entry point",
            "prompt up to 8000 tokens; Generation Mode 720p; duration 3-30s (default 10s)",
            "cost is shown on the Generate button; credits are deducted at once, refunded on failure",
            "1 video per generation on Basic (reported)",
        ],
        # The prompt box is a TipTap/ProseMirror editor, not a textarea:
        # <div contenteditable="true" role="textbox" class="tiptap
        # ProseMirror"> inside .omni-prompt-editor, with an
        # .editor-placeholder overlay ("Describe the scene, or upload up to
        # 10 keyframes"). Lead with the precise ProseMirror selector — the
        # generic contenteditable match failed on the live studio page.
        "prompt_selectors": ["div.tiptap.ProseMirror",
                            ".omni-prompt-editor div[contenteditable=\"true\"]",
                            "textarea", "textarea[placeholder*=\"prompt\" i]",
                            "div[contenteditable=\"true\"]", "div[role=\"textbox\"]",
                            "input[placeholder*=\"prompt\" i]"],
        # The prompt box is not on the kling.ai homepage (a marketing page);
        # it lives in the creation studio. Go there directly: the Video
        # Generation link opens a NEW tab (target=_blank), so clicking it
        # leaves this tab on the homepage and the prompt box is never found.
        "enter_url": "https://kling.ai/app?designerRouteName=video",
        "model_steps": [],            # Omni Reference is the default entry; nothing to select
        "generate_selectors": ["button:has-text(\"Generate\")", "text=Generate"],
        "done_markers": ["a[href$=\".mp4\"]"],
        "download_link_contains": [".mp4"],
        "logged_in_markers": ["create", "my works", "credits"],
        "login_wall_markers": ["log in", "sign in", "sign up"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
    "luma": {
        # STUB ONLY. Luma states no free plan and no trial-credit amount
        # anywhere on its pages — the amount is only visible after sign-in —
        # and its trial is capped at 14 days, evaluation-only, with the
        # strongest anti-automation terms of the eight. The driver is not
        # built until Harish signs in and reports the trial-credit amount.
        # The runner fails this site with "needs sign-in check" and never
        # opens a browser or reads a cookie for it.
        "label": "Luma Dream Machine",
        "kind": "video",
        "model": "Ray3.2",
        "stub": True,
        "app_url": "https://app.lumalabs.ai",
        "cookies_secret": "LUMA_COOKIES",
        "free": {"credits": "unknown until sign-in (no free plan on the pricing page)",
                 "resolution": "unknown", "watermarked": True, "commercial": False},
        "flow_notes": ["STUB: sign in by hand and report the trial-credit amount first"],
        "prompt_selectors": [],
        "model_steps": [],
        "generate_selectors": [],
        "done_markers": [],
        "download_link_contains": [".mp4"],
        "logged_in_markers": [],
        "login_wall_markers": ["log in", "sign in"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits"],
        "max_wait_seconds": 600,
    },
    # --- image studios on the same logged-in accounts (recon only for now) ---
    # Pollinations is the only no-key image route, and its free tier caps at
    # 768px with a visible watermark — so the logged-in sites are tried for
    # images too. Research:
    # hidden_files/image-sites-research-2026-11-19.md (each vendor's own
    # pages, 2026-11-19). Selectors are FIRST GUESSES; the recon probe
    # reports the real page, the way the video recon did. No image trial
    # exists yet — these drivers capture only.
    "dreamina-image": {
        "label": "Dreamina image",
        "kind": "image",
        "model": "Seedream 5.0 Lite",
        # The image studio is its own page, not the video tab:
        # /ai-tool/home?type=image ("AI Image" in the nav). Free accounts
        # get Seedream 5.0 Lite; whether free credits reach 5.0 Pro is
        # unclear — Dreamina's own pages disagree.
        "app_url": "https://dreamina.capcut.com/ai-tool/home?type=image",
        "cookies_secret": "DREAMINA_COOKIES",
        "free": {"credits": "reported 120/day (US), one 2K Lite image = 6 credits, ~20/day",
                 "resolution": "2K (Creative Upscale to 2K/4K/8K)", "watermarked": True, "commercial": False},
        "flow_notes": [
            "image studio at /ai-tool/home?type=image; login required to generate",
            "one 2K Seedream 5.0 Lite image = 6 credits; free exports are watermarked",
            "4 preview variations, then Download",
            "captcha was observed on the video trials and the video recon — expect it here too",
        ],
        "prompt_selectors": ["textarea", "textarea[placeholder*=\"prompt\" i]",
                            "div[contenteditable=\"true\"]", "div[role=\"textbox\"]",
                            "input[placeholder*=\"prompt\" i]"],
        "model_steps": [],
        "generate_selectors": ["button:has-text(\"Generate\")", "text=Generate"],
        "done_markers": ["a[href$=\".jpg\"]", "a[href$=\".png\"]"],
        "download_link_contains": [".jpg", ".png"],
        "logged_in_markers": ["ai image", "generate", "my creations"],
        "login_wall_markers": ["log in", "sign in"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
    "kling-image": {
        "label": "Kling image",
        "kind": "image",
        "model": "Image 4.0",
        # The image studio is the sibling of the video studio:
        # designerRouteName=omni-image (video is designerRouteName=video).
        # The kolorsVersion parameter tracks the model version and may
        # change; the stable part is designerRouteName=omni-image.
        "app_url": "https://kling.ai",
        "enter_url": "https://kling.ai/app?designerRouteName=omni-image&kolorsVersion=4.0",
        "cookies_secret": "KLING_COOKIES",
        "free": {"credits": "disputed: 66/day widely quoted, but Kling's own policy suggests no daily grant, only promotional credits",
                 "resolution": "2K/4K/8K (720p + logo reported for free video; image cap not separately stated)", "watermarked": True, "commercial": False},
        "flow_notes": [
            "image studio at designerRouteName=omni-image; up to 10 reference images",
            "Image 4.0 is current; the blog guide covers IMAGE 3.0",
            "review the results, then download",
        ],
        # The video studio's prompt box is a TipTap/ProseMirror editor; the
        # image studio's is the same — Generation #4 (2026-11-19) captured
        # div.tiptap.ProseMirror on the real image page, with placeholder
        # "Describe the scene, or upload 1–10 reference images...".
        "prompt_selectors": ["div.tiptap.ProseMirror",
                            ".omni-prompt-editor div[contenteditable=\"true\"]",
                            "textarea", "textarea[placeholder*=\"prompt\" i]",
                            "div[contenteditable=\"true\"]", "div[role=\"textbox\"]",
                            "input[placeholder*=\"prompt\" i]"],
        "model_steps": [],
        # The Generate button is a real <button class="generic-button
        # critical big button-pay ..."> (Generation #4 capture) — lead with
        # that class. Plain text=Generate is NOT used: it matches the
        # sidebar "Generate" nav link first and would navigate away.
        # The button stays disabled until a prompt is typed
        # (submit-disabled-reason="Please enter content").
        "generate_selectors": ["button.generic-button.button-pay",
                               "button:has-text(\"Generate\")"],
        # A "Kling Image 4.0" promo modal (el-dialog kling-dialog-omni)
        # covers the editor on first open, plus a small promo bubble by the
        # sidebar — close both best-effort before typing, the way PixVerse's
        # modal is dismissed. The modal's headline is an image, so its
        # close control is the .close div inside the dialog.
        "dismiss_selectors": [".kling-dialog-omni .close",
                              "[data-testid=\"nav-image-40-bubble-close\"]"],
        "done_markers": ["a[href$=\".jpg\"]", "a[href$=\".png\"]"],
        "download_link_contains": [".jpg", ".png"],
        "logged_in_markers": ["create", "my works", "credits"],
        "login_wall_markers": ["log in", "sign in", "sign up"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
    "gemini-image": {
        "label": "Gemini image",
        "kind": "image",
        "model": "Nano Banana 2",
        # No separate image page: generation happens in the same chat box
        # at gemini.google.com ("Ask Gemini" bar). Type "Create an image
        # of…" and the image arrives as a card in the chat, with a Download
        # icon top-right. Free accounts default to Nano Banana 2 / 2 Lite.
        "app_url": "https://gemini.google.com",
        "cookies_secret": "GEMINI_COOKIES",
        "free": {"credits": "no published daily count (last published: up to 20/day, May 2026); limits refresh every 5h to a weekly cap",
                 "resolution": "~1K", "watermarked": True, "commercial": False},
        "flow_notes": [
            "no separate image page — type the request in the Ask Gemini bar",
            "image arrives as a card in the chat; Download icon top-right",
            "free output is SynthID-watermarked (invisible), no visible logo",
            "GEMINI_COOKIES are expired (2026-11-16) — the recon will report the login wall until they are refreshed",
        ],
        "prompt_selectors": ["div[contenteditable=\"true\"]", "div[role=\"textbox\"]",
                            "textarea", "input[placeholder*=\"Ask Gemini\" i]"],
        "model_steps": [],
        "generate_selectors": ["button[aria-label*=\"Send\" i]", "button:has-text(\"Send\")"],
        "done_markers": ["a[href$=\".jpg\"]", "a[href$=\".png\"]"],
        "download_link_contains": [".jpg", ".png"],
        "logged_in_markers": ["ask gemini", "gemini"],
        "login_wall_markers": ["sign in", "create your google account"],
        "challenge_markers": CHALLENGE_MARKERS,
        "warning_markers": ["account has been suspended", "temporarily locked", "automated behavior"],
        "credits_markers": ["not enough credits", "insufficient credits", "out of credits"],
        "max_wait_seconds": 600,
    },
}

SITE_KEYS = tuple(k for k in DRIVERS if not DRIVERS[k].get("stub"))
ALL_KEYS = tuple(DRIVERS)
VIDEO_KEYS = tuple(k for k in DRIVERS if DRIVERS[k].get("kind") == "video")
IMAGE_KEYS = tuple(k for k in DRIVERS if DRIVERS[k].get("kind") == "image")


# ---------------------------------------------------------------------------
# Settings: the pacing/human/stealth blocks of browser.yaml, read directly.
# load_browser_settings is NOT used: it requires browser.yaml's sites to be
# exactly the four the developer lists, and this module adds no site there.
# ---------------------------------------------------------------------------

def load_trial_settings(path="browser.yaml"):
    """{"pacing", "human", "stealth"} from browser.yaml, resolved the same
    way the developer's code resolves them. Raises TrialError with a plain
    reason when the file is missing or a block is wrong."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise TrialError(f"{path} is missing; it holds the pacing, human and stealth blocks this trial runs on") from None
    except (OSError, ValueError) as exc:
        raise TrialError(f"{path} could not be read ({exc})") from None
    pacing = data.get("pacing") or {}
    for key in ("min_delay_seconds", "max_delay_seconds", "scroll_pause_seconds"):
        value = pacing.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise TrialError(f"browser.yaml pacing.{key} must be a number of at least 0")
    if pacing["min_delay_seconds"] > pacing["max_delay_seconds"]:
        raise TrialError("browser.yaml pacing.min_delay_seconds cannot be more than max_delay_seconds")
    try:
        human = human_mod.resolve(data.get("human"))
    except human_mod.HumanConfigError as exc:
        raise TrialError(str(exc)) from exc
    try:
        stealth = stealth_mod.resolve(data.get("stealth"))
    except stealth_mod.StealthError as exc:
        raise TrialError(str(exc)) from exc
    return {"pacing": pacing, "human": human, "stealth": stealth}


def site_browser_cfg(stealth_cfg):
    """The per-site config open_browser needs. Only the stealth block and the
    JSON hints: no "warmup" key, so warm-up is a no-op for these sites, and no
    browser.yaml site entry, so nothing the developer owns is touched."""
    return {"stealth": stealth_cfg, "json_url_hints": []}


def check_cookies(key, env=None):
    """(state, line) for one site's cookies secret, from the secret's name
    and counts only — never a value. "ok" means cookies are present and
    parse; "not-set-up" means the secret is missing, unreadable or holds no
    usable cookie (capture again by hand)."""
    driver = DRIVERS[key]
    env = os.environ if env is None else env
    raw = (env.get(driver["cookies_secret"]) or "").strip()
    if not raw:
        return "not-set-up", (f"no cookies secret is set ({driver['cookies_secret']}): "
                              "capture the dummy account's cookies by hand and paste them into that secret")
    try:
        browser_mod.parse_cookies(raw)
    except browser_mod.BrowserError as exc:
        return "not-set-up", (f"the cookies secret ({driver['cookies_secret']}) could not be read "
                              f"({exc}): capture again by hand")
    return "ok", browser_mod.describe_cookies(raw, site=key)


# ---------------------------------------------------------------------------
# The per-run log and the clip budget
# ---------------------------------------------------------------------------

class TrialLog:
    """One entry per trial action, written as JSONL. Same shape as the
    stealth layer's per-read log (site, timing, human score), so the two logs
    read the same way. Nothing secret is ever recorded: no cookie value, no
    password, no secret value — only secret names and counts."""

    def __init__(self):
        self.entries = []

    def record(self, site, action, started_at, ended_at, content_chars=0,
               mouse_moves=0, scroll_events=0, pauses=0, error=None):
        dwell = max(ended_at - started_at, 0.0)
        entry = {
            "site": site,
            "action": action,
            "started_at": started_at,
            "ended_at": ended_at,
            "dwell_seconds": round(dwell, 2),
            "content_chars": content_chars,
            "mouse_moves": mouse_moves,
            "scroll_events": scroll_events,
            "pauses": pauses,
            "human_score": stealth_mod.human_score(dwell, content_chars, mouse_moves,
                                                   scroll_events, pauses),
        }
        if error:
            entry["error"] = str(error)[:200]
        self.entries.append(entry)
        return entry

    def mean_human_score(self, site=None):
        scores = [e["human_score"] for e in self.entries
                  if site is None or e["site"] == site]
        return round(sum(scores) / len(scores)) if scores else None

    def write_jsonl(self, path):
        """Write the entries as JSONL. Nothing is written when nothing was
        recorded (an empty file would never reach the repository: GitHub's web
        upload skips empty files). Returns False when nothing was written."""
        if not self.entries:
            return False
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                for entry in self.entries:
                    handle.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError:
            return False
        return True


class ClipBudget:
    """The hard cap, enforced in code: one clip per site per run. A second
    generation from the same account in the same run is refused before the
    button is pressed, so a retry or a bug can never double-spend free
    credits."""

    def __init__(self, limit=MAX_CLIPS_PER_SITE):
        self.limit = limit
        self.spent = {}

    def allow(self, site):
        return self.spent.get(site, 0) < self.limit

    def record(self, site, unit="clip"):
        """Spend one generation for a site. Raises TrialError when the site's
        cap is already spent — call this BEFORE pressing Generate. `unit` is
        "clip" for a video site and "image" for an image studio, so the
        refusal names what it refused."""
        if not self.allow(site):
            raise TrialError(f"{site}: the clip budget is spent ({self.limit} {unit} per site per run); "
                             "a second generation is refused")
        self.spent[site] = self.spent.get(site, 0) + 1


# ---------------------------------------------------------------------------
# Verdicts
# ---------------------------------------------------------------------------

VERDICTS = ("go", "no-go", "blocked", "skipped", "not-set-up")


def verdict(site, state, reason, clip=None, human_score=None, seconds=0.0):
    """One site's trial result. "go" means one generation was made and
    downloaded (a clip for a video site, an image for an image studio);
    "no-go" means the trial ran and the site failed it; "blocked" means a
    challenge or an account warning stopped it; "skipped" means it was not
    attempted (dry run, peak hours, stub); "not-set-up" means no usable
    cookies. A no-go is a successful trial finding, not a run failure. The
    "clip" field holds the saved file's path either way — the verdict file
    (video_trial.json) covers both kinds of trial."""
    if state not in VERDICTS:
        raise TrialError(f"unknown verdict {state!r}")
    return {"site": site, "model": DRIVERS[site]["model"], "verdict": state,
            "reason": reason, "clip": clip, "human_score": human_score,
            "seconds": round(seconds, 1)}


def verdict_line(entry):
    """One plain line for the run log, the way the tool's other runs print.
    The saved file is a "clip" for a video site and an "image" for an image
    studio."""
    state = entry["verdict"].upper()
    made = "image" if DRIVERS[entry["site"]].get("kind") == "image" else "clip"
    line = f"video-trial: {entry['site']}: {state} — {entry['reason']}"
    if entry.get("clip"):
        line += f" ({made}: {entry['clip']})"
    if entry.get("drive_link"):
        line += f" (saved: {entry['drive_link']})"
    if entry.get("save_error"):
        line += f" (Drive save failed: {entry['save_error']})"
    return line


# ---------------------------------------------------------------------------
# The per-brand save: a made clip goes ONLY to the brand the run is for.
# ---------------------------------------------------------------------------

GENERATED_FOLDER = "Generated Content"
VIDEO_FOLDER = "VIDEO"
VIDEO_TRIALS_TAB = "Video Trials"
VIDEO_TRIALS_HEADERS = ["Date", "Brand", "Site", "Model", "Prompt", "Verdict",
                        "Clip", "Credits used", "Notes"]
VIDEO_MIME = "video/mp4"

# The image side: a made image goes to Generated Content / Photo /
# <Brand name>, and one row is added to the brand's Catalogue sheet, tab
# "Photos" — the same tab Pollinations writes, with the same header. The
# header MUST match photo_trial.PHOTOS_HEADERS exactly: the tab already
# exists with that header, and the save refuses to write under a different
# one.
PHOTO_FOLDER = "Photo"
PHOTOS_TAB = "Photos"
PHOTOS_HEADERS = ["Date", "Brand", "Source", "Model", "Prompt", "Verdict",
                  "Photo", "Credits used", "Notes"]


def _slugify(text, limit=40):
    """A filename piece: lower case, runs of anything but letters and digits
    become one hyphen, no leading or trailing hyphen, never empty. A long
    piece is cut at a hyphen, never in the middle of a word."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    if len(slug) > limit:
        cut = slug[:limit]
        if "-" in cut:
            cut = cut[:cut.rfind("-")]
        slug = cut.rstrip("-")
    return slug or "clip"


def clip_filename(date_str, brand_slug, site, model, prompt):
    """YYYY-MM-DD_<brand>_<site>_<model>_<prompt-slug>.mp4 — the brand is in
    the name, so a clip can never be mistaken for another brand's."""
    return (f"{date_str}_{brand_slug}_{_slugify(site, limit=30)}_"
            f"{_slugify(model, limit=30)}_{_slugify(prompt)}.mp4")


def image_filename(date_str, brand_slug, site, model, prompt, ext):
    """YYYY-MM-DD_<brand>_<site>_<model>_<prompt-slug>.<ext> — the same
    shape as a clip name, with the image's own extension (jpg or png, by
    what the site actually returned). The brand is in the name, so an image
    can never be mistaken for another brand's."""
    return (f"{date_str}_{brand_slug}_{_slugify(site, limit=30)}_"
            f"{_slugify(model, limit=30)}_{_slugify(prompt)}.{ext}")


def detect_image(data):
    """("jpg", "image/jpeg") or ("png", "image/png") from the first bytes,
    else None. Mirrors photo_trial.detect_image — the two must agree, since
    both write the Photos tab. Anything that is not a JPEG or a PNG is never
    a saved image: an error page must never land in a brand's Drive folder
    as a photo."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    return None


def resolve_brand(slug, brands_dir="brands"):
    """The brand profile for a slug, or a TrialError that says plainly what
    is wrong. The slug must be one of the tool's own brand keys."""
    try:
        return brands_mod.load_brand(slug, brands_dir)
    except (brands_mod.BrandError, OSError) as exc:
        known = brands_mod.list_brand_slugs(brands_dir)
        raise TrialError(f"unknown brand {slug!r}"
                         + (f" (known brands: {', '.join(known)})" if known else "")
                         + f": {exc}") from exc


def save_plan_lines(brand, key, prompt, run_date):
    """The dry-run plan for where one site's generation would go. No API call is
    made: the Drive path is folder names, and the sheet is named from the
    tool's own mapping. The Luma stub makes no clip, so nothing is saved."""
    driver = DRIVERS[key]
    if driver.get("stub"):
        return ["    save: none — the Luma stub makes no clip, so nothing is saved"]
    if driver.get("kind") == "image":
        # The extension is known only when the image comes back (JPEG or
        # PNG, by its bytes); the plan names the .jpg form.
        filename = image_filename(run_date, brand.slug, key, driver["model"], prompt, "jpg")
        return [
            f"    save: Drive: Generated Content / Photo / {brand.name} / {filename} (under the IDEA_BANK_FOLDER_ID root; .png when the site returns a PNG)",
            f"    save: Sheet: the {brand.slug} Catalogue sheet (sheets.yaml), tab \"Photos\" — one row per saved image",
        ]
    filename = clip_filename(run_date, brand.slug, key, driver["model"], prompt)
    return [
        f"    save: Drive: Generated Content / VIDEO / {brand.name} / {filename} (under the IDEA_BANK_FOLDER_ID root)",
        f"    save: Sheet: the {brand.slug} Catalogue sheet (sheets.yaml), tab \"Video Trials\" — one row per saved clip",
    ]


class BrandSaver:
    """Saves one trial clip to the brand's own Drive folder and records it in
    the brand's own sheet. The Drive folder and the sheet are found through
    the tool's own mapping (the brand's name for the folder, sheets.yaml for
    the sheet) — never a hard-coded id. `drive_client` / `sheets_client` /
    `store` are injected by tests; on a real run they are built from the
    run's secrets. save() raises TrialError with a plain reason when the
    Drive part fails; when only the Sheet row fails it returns the Drive
    link together with the reason, so the clip is never lost silently."""

    def __init__(self, brand, env, data_dir="data", sheets_config="sheets.yaml",
                 brands_dir="brands", drive_client=None, sheets_client=None, store=None):
        self.brand = brand
        self.env = env
        self.data_dir = data_dir
        self.sheets_config = sheets_config
        self.brands_dir = brands_dir
        self._drive = drive_client
        self._sheets = sheets_client
        self._sheets_email = "test@example.invalid"
        self._store = store

    def save(self, site, model, prompt, clip_rel_path, out_dir, run_date, media="video"):
        """(drive_link, sheet_error): the Drive link when the generation reached
        the brand's folder (None when it did not), and the plain reason the
        Sheet row was not written (None when it was). `media` is "video" for
        a clip (Generated Content / VIDEO, "Video Trials" tab) or "image" for
        a picture (Generated Content / Photo, "Photos" tab). An image that is
        not a JPEG or a PNG is refused here, never saved."""
        clip_path = Path(out_dir) / clip_rel_path
        try:
            data = clip_path.read_bytes()
        except OSError as exc:
            raise TrialError(f"the downloaded {media} {clip_rel_path} could not be read ({exc})") from exc
        if media == "image":
            found = detect_image(data)
            if found is None:
                raise TrialError(f"the made image {clip_rel_path} is not a JPEG or a PNG")
            ext, mime = found
            filename = image_filename(run_date, self.brand.slug, site, model, prompt, ext)
        else:
            mime = VIDEO_MIME
            filename = clip_filename(run_date, self.brand.slug, site, model, prompt)
        link = self._save_to_drive(filename, data, mime, media)
        try:
            self._record_in_sheet(site, model, prompt, run_date, link, media)
        except TrialError as exc:
            return link, str(exc)
        return link, None

    # ---- Drive -----------------------------------------------------------------

    def _drive_client(self):
        if self._drive is not None:
            return self._drive
        key = (self.env.get("GOOGLE_SERVICE_ACCOUNT_JSON") or "").strip()
        if not key:
            raise TrialError("GOOGLE_SERVICE_ACCOUNT_JSON is not set, so the clip cannot be saved to Drive; "
                             "add the service-account key as a secret")
        try:
            root = drive_mod.parse_folder_id(self.env.get("IDEA_BANK_FOLDER_ID", ""))
        except drive_mod.DriveError as exc:
            raise TrialError(str(exc)) from exc
        if not root:
            raise TrialError("IDEA_BANK_FOLDER_ID is not set, so the brand's Drive folder cannot be found; "
                             "add the Idea Bank folder id as a secret")
        try:
            session, email = drive_mod.connect(key)
        except drive_mod.DriveError as exc:
            raise TrialError(str(exc)) from exc
        self._drive = drive_mod.DriveClient(session, root, email)
        return self._drive

    def _save_to_drive(self, filename, data, mime, media):
        """The generation in Generated Content / VIDEO or Photo / <Brand name>.
        A file with the same name (the same trial run twice) is trashed first,
        so one name never holds two generations; the trash is best-effort. The
        bytes are verified after the upload, the way ideabank._upload_verified
        does it."""
        folder = VIDEO_FOLDER if media == "video" else PHOTO_FOLDER
        try:
            client = self._drive_client()
            generated_id = client.ensure_folder(client.root_id, GENERATED_FOLDER)
            media_id = client.ensure_folder(generated_id, folder)
            brand_id = client.ensure_folder(media_id, self.brand.name)
            existing = client.list_files(brand_id)
            if filename in existing:
                try:
                    client.trash(existing[filename])
                except drive_mod.DriveError:
                    pass
            file_id = client.upload(brand_id, filename, data, mime)
            try:
                client.verify(file_id, data)
            except drive_mod.DriveMismatch as exc:
                raise TrialError(f"Drive holds a different file from the one sent ({exc})") from exc
            return drive_mod.file_url(file_id)
        except drive_mod.DriveError as exc:
            raise TrialError(str(exc)) from exc

    # ---- Sheet -----------------------------------------------------------------

    def _sheets_client(self):
        if self._sheets is not None:
            return self._sheets, self._sheets_email
        from . import sheets as sheets_mod
        key = (self.env.get("GOOGLE_SERVICE_ACCOUNT_JSON") or "").strip()
        if not key:
            raise TrialError("GOOGLE_SERVICE_ACCOUNT_JSON is not set, so the Sheet row cannot be written; "
                             "add the service-account key as a secret")
        try:
            client, email = sheets_mod.connect(key)
        except sheets_mod.SheetsError as exc:
            raise TrialError(str(exc)) from exc
        return client, email

    def _record_in_sheet(self, site, model, prompt, run_date, link, media):
        """One row in the brand's own sheet, tab "Video Trials" for a clip or
        "Photos" for an image. The tab is created with its header when it is
        missing; a tab whose header was changed by hand is left alone and the
        save fails plainly, so a row is never written under the wrong columns.
        The row shape is the same for both tabs: the site sits in the Source
        column for an image, the Site column for a clip."""
        from . import sheets as sheets_mod
        from gspread.exceptions import GSpreadException
        from gspread.utils import ValueInputOption
        tab = VIDEO_TRIALS_TAB if media == "video" else PHOTOS_TAB
        headers = VIDEO_TRIALS_HEADERS if media == "video" else PHOTOS_HEADERS
        try:
            client, email = self._sheets_client()
            known = set(brands_mod.list_brand_slugs(self.brands_dir)) or {self.brand.slug}
            config = sheets_mod.load_sheet_config(self.sheets_config, known)
            store = self._store or Store(self.data_dir)
            report = sheets_mod.SheetReport(brand=self.brand.slug)
            folder_id = sheets_mod.parse_folder_id(self.env.get("SHEET_FOLDER_ID", ""))
            sp = sheets_mod.resolve_spreadsheet(client, self.brand, store, config, [],
                                               report, False, email, folder_id=folder_id)
            ws = None
            for candidate in sp.worksheets():
                if candidate.title == tab:
                    ws = candidate
                    break
            if ws is None:
                ws = sp.add_worksheet(title=tab, rows=1000, cols=30)
                self._write_header(ws, media)
            else:
                values = ws.get_all_values()
                if not values:
                    self._write_header(ws, media)
                else:
                    header = [str(h) for h in values[0]]
                    while header and header[-1] == "":
                        header.pop()
                    if header != headers:
                        raise TrialError(
                            f"the {tab!r} tab in the {self.brand.slug} sheet has a different header "
                            f"({', '.join(header) or 'blank'}); fix the header by hand or delete the tab and run again")
            row = [run_date, self.brand.slug, site, model, prompt, "go", link, "", ""]
            ws.append_rows([row], value_input_option=ValueInputOption.raw, table_range="A1")
        except (sheets_mod.SheetsError, GSpreadException) as exc:
            raise TrialError(str(exc)) from exc

    @staticmethod
    def _write_header(ws, media):
        headers = VIDEO_TRIALS_HEADERS if media == "video" else PHOTOS_HEADERS
        ws.update(values=[list(headers)], range_name="A1")
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})


# ---------------------------------------------------------------------------
# Page checks: is the session logged in, and did the site challenge or warn it?
# The login-wall markers win over the logged-in markers (a signed-out page
# can still show a prompt box in its code — the Gemini lesson in
# browser.yaml): any doubt counts as not logged in.
# ---------------------------------------------------------------------------

def _page_text(browser):
    """The page's visible text when the browser can give it, else its HTML.
    Lower-cased, for marker matching."""
    try:
        text = browser.text(["body"]) or ""
    except Exception:
        text = ""
    if text:
        return text.lower()
    try:
        return (browser.html() or "").lower()
    except Exception:
        return ""


def _page_html(browser):
    try:
        return (browser.html() or "").lower()
    except Exception:
        return ""


def logged_in_state(browser, driver):
    """("in", "") when the page shows the logged-in site, ("wall", reason)
    when it shows a login page, ("unknown", reason) when neither is shown.
    Any doubt counts as not logged in."""
    page = _page_text(browser)
    html = _page_html(browser)
    for marker in driver["login_wall_markers"]:
        if marker.lower() in page or marker.lower() in html:
            return "wall", f"the site shows its login page ({marker})"
    for marker in driver["logged_in_markers"]:
        if marker.lower() in page or marker.lower() in html:
            return "in", ""
    return "unknown", "no sign of being logged in was found on the page"


def _visible_text(browser):
    """The page's visible text, lower-cased — never its raw HTML. A
    challenge is something the page SHOWS; the word "captcha" in a script
    address or a stylesheet is not a challenge, and neither is the
    reCAPTCHA disclaimer in a page footer. No fallback to HTML: when the
    page shows no text, there is no visible challenge to report."""
    try:
        return (browser.text(["body"]) or "").lower()
    except Exception:
        return ""


def challenge_or_warning(browser, driver):
    """("challenge", reason) or ("warning", reason) when the page shows one,
    else None. A challenge or a warning stops the site's trial at once — using
    the account again straight away is what turns a warning into a ban.
    Only the page's VISIBLE text counts (see _visible_text): Generation #4
    (2026-11-19) misreported Google Flow and Dreamina as "blocked (captcha)"
    because the old check also read the raw HTML, where "captcha" sits in
    Dreamina's captcha.js script address and in Flow's reCAPTCHA footer
    disclaimer. Both pages showed no challenge widget at all."""
    page = _visible_text(browser)
    for marker in driver["challenge_markers"]:
        if marker.lower() in page:
            return "challenge", f"the site asked for a check ({marker}); a person must clear it"
    for marker in driver["warning_markers"]:
        if marker.lower() in page:
            return "warning", f"the site warned the account ({marker}); the account rests"
    return None


def credits_exhausted(browser, driver):
    """True when the page says the free credits are gone."""
    html = _page_html(browser)
    page = _page_text(browser)
    return any(m.lower() in html or m.lower() in page for m in driver["credits_markers"])


def _human_counts(browser):
    """What the page's read has looked like so far, for the trial log. A
    real browser carries a Human; a test fake does not."""
    human = getattr(browser, "human", None)
    if human is None:
        return 0, 0, 0
    return getattr(human, "moves", 0), getattr(human, "scrolls", 0), getattr(human, "pauses", 0)


def _short(exc):
    return " ".join(str(exc).split())[:160]


# ---------------------------------------------------------------------------
# One site's trial
# ---------------------------------------------------------------------------

class TrialContext:
    """Everything a site's trial needs, so tests can replace the browser and
    the clock without touching a real site."""

    def __init__(self, settings, env, out_dir, prompt, log, budget,
                 browser_factory=None, now=None,
                 max_wait_seconds=None, poll_seconds=DEFAULT_POLL_SECONDS,
                 brand=None, saver=None, run_date=None,
                 data_dir="data", sheets_config="sheets.yaml"):
        self.settings = settings
        self.env = env
        self.out_dir = Path(out_dir)
        self.prompt = prompt
        self.log = log
        self.budget = budget
        self.browser_factory = browser_factory or real_browser_factory
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.max_wait_seconds = max_wait_seconds
        self.poll_seconds = poll_seconds
        if brand is None:
            raise TrialError("no brand was given; the trial must know which brand it is for "
                             "before it generates anything (--brand swoveralls, duderobe or defi_snacks)")
        self.brand = brand
        self.saver = saver
        self.run_date = run_date or self.now().strftime("%Y-%m-%d")
        self.data_dir = data_dir
        self.sheets_config = sheets_config

    def save_clip(self, site, clip_rel_path):
        """Save the downloaded generation to the brand's Drive folder and record it
        in the brand's sheet. Returns (link, error): the Drive link (None when
        the generation did not reach Drive) and the plain reason the save failed
        (None when it worked). A failed save never loses the verdict — the
        trial result stands and the error is printed and recorded. The media
        follows the site's kind: a clip goes to VIDEO / "Video Trials", an
        image to Photo / "Photos"."""
        saver = self.saver
        if saver is None:
            saver = BrandSaver(self.brand, self.env, data_dir=self.data_dir,
                               sheets_config=self.sheets_config)
            self.saver = saver
        try:
            link, sheet_error = saver.save(site, DRIVERS[site]["model"], self.prompt,
                                           clip_rel_path, self.out_dir, self.run_date,
                                           media=DRIVERS[site]["kind"])
        except TrialError as exc:
            print(f"video-trial: {site}: Drive save failed — {exc} (the generation stays in the run's files)")
            return None, str(exc)
        if sheet_error:
            print(f"video-trial: {site}: generation saved to Drive ({link}) but the Sheet row was not written — {sheet_error}")
        else:
            print(f"video-trial: {site}: saved to the brand's Drive — {link}")
        return link, sheet_error


def real_browser_factory(ctx, key, cookies_text):
    """The real browser for one site, through the developer's open_browser:
    the stealth identity, the human pacing and the per-read log come from his
    code, not from here. The returned value is a context manager."""
    cfg = site_browser_cfg(ctx.settings["stealth"])
    return browser_mod.open_browser(key, cfg, ctx.settings["pacing"], cookies_text,
                                    str(ctx.out_dir / key), human=ctx.settings["human"])


def _record(ctx, site, action, started_at, browser=None, error=None):
    moves, scrolls, pauses = _human_counts(browser) if browser is not None else (0, 0, 0)
    try:
        chars = len(browser.html() or "") if browser is not None else 0
    except Exception:
        chars = 0
    return ctx.log.record(site, action, started_at, time.time(), content_chars=chars,
                          mouse_moves=moves, scroll_events=scrolls, pauses=pauses,
                          error=error)


def _pick_model(ctx, browser, driver):
    """The first selectable model from the driver's list. A forbidden model
    is never picked, even when it is the only one on the page: free credits
    cannot buy it, so picking it would spend the trial on a paid model."""
    for step in driver["model_steps"]:
        if browser.click(step):
            return True
    if not driver["model_steps"]:
        return True
    return False


def _wait_state(browser):
    """One short line describing the page while a generation is waited on:
    the credit balance, any task stage wording (analyzing / generating /
    queued / failed / error), and any progress percentage. Generation #8
    timed out with no task and no charge, and the timeout capture alone
    cannot show whether the generation ever started, stalled, or failed
    mid-way — the state log is the timeline. Only the parts that change are
    interesting, so keep it to one short line."""
    text = _visible_text(browser)
    parts = []
    balance = re.search(r"assets\s+(\d+)", text)
    if balance:
        parts.append("balance=" + balance.group(1))
    for word in ("analyzing", "generating", "queued", "failed", "error"):
        if word in text:
            parts.append(word)
    progress = re.findall(r"(\d+)\s*%", text)
    if progress:
        parts.append("progress=" + ",".join(sorted(set(progress), key=int)[:3]) + "%")
    return " ".join(parts) if parts else "(no state)"


def _wait_for_done(ctx, browser, driver, site):
    """Poll for a finished generation. Returns ("done", "") or ("timeout", reason).
    A challenge or a warning found while waiting stops the poll at once.
    NOTE: "text=Download" is NOT a done marker — it matches persistent UI
    (a "Download App" link in the header), so the trial concluded "done"
    seconds after pressing Generate, before any video existed, and then
    found no clip to download. Only a real video element or an .mp4 link
    proves a clip finished. NOTE 2: "video[src]" is NOT a done marker
    either — PixVerse's creation page always carries a showcase video
    (media.pixverse.ai/asset/media/En-720-Pix.mp4), so the trial concluded
    "done" the moment it polled and then found no downloadable clip. Only
    a downloadable .mp4 link proves a clip finished AND can be downloaded.
    The same holds for an image: a showcase picture on the page is not a
    done signal — only a downloadable .jpg/.png link proves an image
    finished AND can be downloaded."""
    limit = driver["max_wait_seconds"] if ctx.max_wait_seconds is None else ctx.max_wait_seconds
    waited = 0.0
    last_state = None
    states_path = None
    while waited < limit:
        found = challenge_or_warning(browser, driver)
        if found is not None:
            return found[0], found[1]
        # Stop at once when the site says the free credits are gone, instead
        # of waiting the whole ten minutes for a generation that will never
        # start. run_site's timeout branch reports the credits reason.
        if credits_exhausted(browser, driver):
            return "timeout", "the free credits are exhausted"
        if browser.exists(driver["done_markers"]):
            return "done", ""
        # Record how the page looks while waiting, only when it changes.
        # The state log (wait-states.jsonl in the site's output folder, in
        # the artifact) is the timeline of the wait.
        state = _wait_state(browser)
        if state != last_state:
            last_state = state
            if states_path is None:
                site_dir = ctx.out_dir / site
                site_dir.mkdir(parents=True, exist_ok=True)
                states_path = site_dir / "wait-states.jsonl"
            with open(states_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"waited_seconds": round(waited, 2),
                                         "state": state}) + "\n")
        browser.wait(ctx.poll_seconds)
        waited += ctx.poll_seconds
    return "timeout", f"generation did not finish within {int(limit // 60)} minutes"


def _download_clip(ctx, browser, driver, site):
    """Download the finished generation with the session's own cookies.
    Returns the saved path (relative to the run directory) or None when no
    generation could be found or fetched. For an image studio the bytes must
    be a JPEG or a PNG — anything else (an error page, a login redirect) is
    skipped, never saved."""
    links = browser.links(driver["download_link_contains"])
    for link in links:
        url = link.get("href", "")
        if not url.startswith("https://"):
            continue
        status, body = browser.fetch_bytes(url, driver["app_url"], MAX_CLIP_BYTES)
        if status >= 400 or not body:
            continue
        site_dir = ctx.out_dir / site
        site_dir.mkdir(parents=True, exist_ok=True)
        if driver.get("kind") == "image":
            found = detect_image(body)
            if found is None:
                continue
            ext, _mime = found
            path = site_dir / image_filename(ctx.run_date, ctx.brand.slug, site,
                                             driver["model"], ctx.prompt, ext)
        else:
            path = site_dir / clip_filename(ctx.run_date, ctx.brand.slug, site,
                                            driver["model"], ctx.prompt)
        path.write_bytes(body)
        return str(path.relative_to(ctx.out_dir))
    return None


def run_site(key, ctx):
    """One site's trial. Returns a verdict dict. Never raises for a site
    that fails its trial — a failed trial is a verdict; only a broken run
    raises TrialError."""
    driver = DRIVERS[key]
    started = time.time()
    log = ctx.log

    def finish(state, reason, clip=None):
        seconds = time.time() - started
        return verdict(key, state, reason, clip=clip,
                       human_score=log.mean_human_score(key), seconds=seconds)

    # The stub: no browser is opened and no cookie is read for Luma. Its
    # trial-credit amount is unknown until Harish signs in and reports it.
    if driver.get("stub"):
        log.record(key, "stub", started, time.time(),
                   error="needs sign-in check: no free plan stated, trial-credit amount only visible after sign-in")
        return finish("skipped", "needs sign-in check: sign in by hand and report the trial-credit amount first")

    # Peak hours (Google Flow): non-subscribers are blocked from video
    # generation in these UTC hours. Skip with a plain reason instead of
    # burning a generation on the block.
    peak = driver.get("peak_hours_utc")
    if peak is not None and ctx.now().hour in peak:
        log.record(key, "peak-hours", started, time.time(),
                   error="peak hours for non-subscribers (~2-5 PM UTC)")
        return finish("skipped", "peak hours for non-subscribers (~2-5 PM UTC); run outside that window")

    # Cookies first: a missing or unreadable secret is "not set up", never a
    # browser that opens and fails.
    state, line = check_cookies(key, ctx.env)
    if state != "ok":
        log.record(key, "cookies", started, time.time(), error=line)
        return finish("not-set-up", line)
    cookies_text = (ctx.env.get(driver["cookies_secret"]) or "").strip()

    try:
        with ctx.browser_factory(ctx, key, cookies_text) as browser:
            opened_at = time.time()
            browser.open(driver["app_url"])
            _record(ctx, key, "open-app", opened_at, browser)
            found = challenge_or_warning(browser, driver)
            if found is not None:
                kind, reason = found
                browser.screenshot("challenge-or-warning")
                return finish("blocked", reason)
            login, reason = logged_in_state(browser, driver)
            if login != "in":
                if login == "wall":
                    detail = "cookies missing or expired — capture a new session by hand"
                else:
                    detail = reason
                browser.screenshot("login-wall")
                return finish("not-set-up", detail)
            # Dismiss a promo modal that covers the landing page (best effort:
            # if no modal is showing, nothing matches and we carry on).
            if driver.get("dismiss_selectors"):
                browser.click(driver["dismiss_selectors"])
            # Enter the creation studio when the prompt box is not on the
            # landing page: navigate there directly, in this tab (a link
            # click can open a new tab and leave this one behind).
            if driver.get("enter_url"):
                browser.open(driver["enter_url"])
            # Enter the workspace when the prompt box sits behind a button
            # (best effort: if we are already in a project, nothing matches
            # and we carry on).
            if driver.get("enter_selectors"):
                browser.click(driver["enter_selectors"])
            # Dismiss again AFTER entering the studio: a promo can open when
            # the studio loads, after the first dismiss. Generation #6
            # (2026-11-19) failed exactly this way — the "Kling Image 4.0"
            # modal was open on the studio page, over the editor, and every
            # prompt selector failed to click through it, even though the
            # editor was on the page. Best effort either way.
            if driver.get("dismiss_selectors"):
                browser.click(driver["dismiss_selectors"])
            if not _pick_model(ctx, browser, driver):
                browser.screenshot("no-model")
                return finish("no-go", "the free model could not be selected "
                              f"({', '.join(driver.get('models', [driver['model']]))}); "
                              "the page may have changed — the selectors are first guesses")
            typed_at = time.time()
            if not browser.type_text(driver["prompt_selectors"], ctx.prompt):
                browser.screenshot("no-prompt-box")
                return finish("no-go", "the prompt box could not be found; "
                              "the selectors are first guesses — correct them from the debug capture")
            _record(ctx, key, "type-prompt", typed_at, browser)
            # The budget is spent BEFORE Generate is pressed, so a retry or
            # a bug can never make a second generation.
            ctx.budget.record(key, unit="image" if driver.get("kind") == "image" else "clip")
            gen_at = time.time()
            if not browser.click(driver["generate_selectors"]):
                browser.screenshot("no-generate-button")
                return finish("no-go", "the Generate button could not be found; "
                              "the selectors are first guesses — correct them from the debug capture")
            _record(ctx, key, "generate", gen_at, browser)
            # Capture the page right after Generate: Generation #7's wait
            # timed out with no task, no charge and no error anywhere — the
            # generation never started, and the timeout capture alone cannot
            # tell whether the click failed to submit or the site failed the
            # task at once. This capture shows the button's immediate state
            # (loading? idle?) and any task card or error toast.
            browser.screenshot("after-generate")
            done, reason = _wait_for_done(ctx, browser, driver, key)
            if done == "challenge":
                browser.screenshot("challenge-or-warning")
                return finish("blocked", reason)
            if done == "warning":
                browser.screenshot("challenge-or-warning")
                return finish("blocked", reason)
            if done == "timeout":
                if credits_exhausted(browser, driver):
                    return finish("no-go", "the free credits are exhausted")
                browser.screenshot("generation-timeout")
                return finish("no-go", reason)
            clip = _download_clip(ctx, browser, driver, key)
            if clip is None:
                browser.screenshot("no-download")
                made = "image" if driver.get("kind") == "image" else "clip"
                return finish("no-go", f"generation finished but no {made} could be downloaded")
            link, save_error = ctx.save_clip(key, clip)
            made = "image" if driver.get("kind") == "image" else "clip"
            entry = finish("go", f"one {driver['model']} {made} made and downloaded", clip=clip)
            if link:
                entry["drive_link"] = link
            if save_error:
                entry["save_error"] = save_error
            return entry
    except browser_mod.LoginWall as exc:
        return finish("not-set-up", f"the site shows its login page ({_short(exc)}); "
                      "cookies missing or expired — capture a new session by hand")
    except browser_mod.AccountWarning as exc:
        return finish("blocked", f"{_short(exc)}; the account rests")
    except browser_mod.Challenge as exc:
        return finish("blocked", f"{_short(exc)}; a person must clear it")
    except browser_mod.BrowserError as exc:
        return finish("no-go", _short(exc))
    except TrialError as exc:
        # The budget refusing a second clip is a no-go for this site, not a
        # broken run: the trial's question is answered (the cap held).
        return finish("no-go", str(exc))


def _probe(browser, selectors):
    """{selector: found} for each selector, judged on its own via
    browser.exists — so the build is fixed from the real page, not a guess."""
    return {sel: browser.exists([sel]) for sel in selectors}


def recon_site(key, ctx):
    """Visit one site and capture what its creation page actually shows — no
    generation is attempted, nothing is typed, nothing is saved to Drive or a
    sheet. Returns a recon report dict. Never raises for a site that fails
    its recon — a failed recon is a report, the same way a failed trial is a
    verdict."""
    driver = DRIVERS[key]
    started = time.time()
    log = ctx.log

    def finish(state, reason, **extra):
        report = {"site": key, "label": driver["label"], "model": driver["model"],
                  "state": state, "reason": reason,
                  "human_score": log.mean_human_score(key),
                  "seconds": round(time.time() - started, 1)}
        report.update(extra)
        return report

    # The stub: no browser is opened and no cookie is read for Luma. Its
    # trial-credit amount is unknown until Harish signs in and reports it.
    if driver.get("stub"):
        log.record(key, "stub", started, time.time(),
                   error="needs sign-in check: no free plan stated, trial-credit amount only visible after sign-in")
        return finish("skipped", "needs sign-in check: sign in by hand and report the trial-credit amount first")

    # Peak hours (Google Flow): non-subscribers are blocked from video
    # generation in these UTC hours. Skip with a plain reason instead of
    # burning a generation on the block.
    peak = driver.get("peak_hours_utc")
    if peak is not None and ctx.now().hour in peak:
        log.record(key, "peak-hours", started, time.time(),
                   error="peak hours for non-subscribers (~2-5 PM UTC)")
        return finish("skipped", "peak hours for non-subscribers (~2-5 PM UTC); run outside that window")

    # Cookies first: a missing or unreadable secret is "not set up", never a
    # browser that opens and fails.
    state, line = check_cookies(key, ctx.env)
    if state != "ok":
        log.record(key, "cookies", started, time.time(), error=line)
        return finish("not-set-up", line)
    cookies_text = (ctx.env.get(driver["cookies_secret"]) or "").strip()

    try:
        with ctx.browser_factory(ctx, key, cookies_text) as browser:
            opened_at = time.time()
            browser.open(driver["app_url"])
            _record(ctx, key, "open-app", opened_at, browser)
            found = challenge_or_warning(browser, driver)
            if found is not None:
                kind, reason = found
                browser.screenshot("recon-challenge-or-warning")
                return finish("blocked", reason)
            login, reason = logged_in_state(browser, driver)
            if login != "in":
                if login == "wall":
                    detail = "cookies missing or expired — capture a new session by hand"
                else:
                    detail = reason
                browser.screenshot("recon-login-wall")
                return finish("not-set-up", detail, login=login)
            # Dismiss a promo modal that covers the page (best effort) and
            # enter the creation studio, the same way the trial does — the
            # recon must reach the page the trial would type into.
            if driver.get("dismiss_selectors"):
                browser.click(driver["dismiss_selectors"])
            if driver.get("enter_url"):
                browser.open(driver["enter_url"])
            if driver.get("enter_selectors"):
                browser.click(driver["enter_selectors"])
            # Capture the creation page as it actually is, then probe every
            # selector the driver would use — so the build is fixed from the
            # real page, not from a guess.
            browser.screenshot("recon")
            _record(ctx, key, "recon", opened_at, browser)
            try:
                visible = (browser.text(["body"]) or "").strip()
            except Exception:
                visible = ""
            pages_opened = [driver["app_url"]]
            if driver.get("enter_url"):
                pages_opened.append(driver["enter_url"])
            return finish("ok", "creation page captured; selectors probed",
                          login=login, pages_opened=pages_opened,
                          credits_exhausted=credits_exhausted(browser, driver),
                          prompt_selectors=_probe(browser, driver["prompt_selectors"]),
                          generate_selectors=_probe(browser, driver["generate_selectors"]),
                          dismiss_selectors=_probe(browser, driver.get("dismiss_selectors", [])),
                          model_steps=[_probe(browser, step) for step in driver["model_steps"]],
                          done_markers=_probe(browser, driver["done_markers"]),
                          visible_text=visible[:2000])
    except browser_mod.LoginWall as exc:
        return finish("not-set-up", f"the site shows its login page ({_short(exc)}); "
                      "cookies missing or expired — capture a new session by hand")
    except browser_mod.AccountWarning as exc:
        return finish("blocked", f"{_short(exc)}; the account rests")
    except browser_mod.Challenge as exc:
        return finish("blocked", f"{_short(exc)}; a person must clear it")
    except browser_mod.BrowserError as exc:
        return finish("no-go", _short(exc))
    except TrialError as exc:
        return finish("no-go", str(exc))


def recon_line(entry):
    """One line of the recon report, for the run summary."""
    return f"{entry['site']}: {entry['state'].upper()} — {entry['reason']}"


def run_recon(keys, settings, env, out_dir, brand=None, recon_path=None,
              browser_factory=None, now=None, dry_run=False):
    """Visit each site and capture its creation page. Returns (reports,
    exit_code). Exit 0 when every site got a report. A recon never generates
    anything and never saves to Drive or a sheet — it only captures and
    probes, so the drivers can be built from the real pages."""
    if brand is None:
        raise TrialError("no brand was given; the recon must know which brand it is for "
                         "before it captures anything")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log = TrialLog()
    budget = ClipBudget()
    ctx = TrialContext(settings, env, out_dir, "", log, budget,
                       browser_factory=browser_factory, now=now,
                       brand=brand, data_dir="data", sheets_config="sheets.yaml")
    reports = []
    if dry_run:
        print("generation recon: dry run — the plan only, no browser is opened")
        print(f"  brand: {brand.slug} ({brand.name})")
        for key in keys:
            for line in plan_lines(key):
                print(line)
            state, line = check_cookies(key, env)
            print(f"  cookies ({DRIVERS[key]['cookies_secret']}): {line}")
            reports.append({"site": key, "label": DRIVERS[key]["label"],
                            "model": DRIVERS[key]["model"], "state": "skipped",
                            "reason": "dry run — no browser opened",
                            "human_score": None, "seconds": 0.0})
    else:
        for key in keys:
            entry = recon_site(key, ctx)
            reports.append(entry)
            print(recon_line(entry))
    log_path = str(out_dir / "trial-log.jsonl")
    log.write_jsonl(log_path)
    mean = log.mean_human_score()
    if mean is not None and any(e["dwell_seconds"] > 0 for e in log.entries):
        print(f"generation recon: mean human score {mean} over {len(log.entries)} logged action(s)")
    result = {"run_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
              "brand": brand.slug, "mode": "recon", "reports": reports}
    target = Path(recon_path) if recon_path else out_dir / "recon.json"
    try:
        if target.parent != Path("."):
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"generation recon: could not write the report to {target} ({exc})")
        return reports, 1
    print(f"generation recon: report written to {target}")
    return reports, 0


# ---------------------------------------------------------------------------
# The run: plan (dry run) or trial
# ---------------------------------------------------------------------------

def plan_lines(key):
    """The dry-run plan for one site: model, free limits, flow, and what is
    still unknown. No browser is opened."""
    driver = DRIVERS[key]
    free = driver["free"]
    lines = [f"  {key} ({driver['label']}, {driver['model']}):"]
    lines.append(f"    free: {free['credits']}; {free['resolution']}; "
                 f"{'watermarked' if free['watermarked'] else 'no watermark'}; "
                 f"{'commercial' if free['commercial'] else 'non-commercial'}")
    for note in driver["flow_notes"]:
        lines.append(f"    - {note}")
    if driver.get("stub"):
        lines.append("    STUB: no driver built until the sign-in check reports the trial credits")
    return lines


def run_trial(keys, prompt, settings, env, out_dir, brand=None, verdicts_path=None,
              dry_run=False, browser_factory=None, saver=None,
              now=None, max_wait_seconds=None, poll_seconds=DEFAULT_POLL_SECONDS,
              data_dir="data", sheets_config="sheets.yaml"):
    """Run the trial for the given sites. Returns (verdicts, exit_code).
    Exit 0 when every site got a verdict — a no-go is a successful trial
    finding, not a run failure. Exit 1 only when the run itself broke (the
    verdicts could not be written). A missing cookies secret is "not-set-up",
    never a failure, the way the sessions workflow treats it. `brand` is the
    resolved brand the run is for; without it the run refuses to start, so a
    generation can never be made for no brand at all."""
    if brand is None:
        raise TrialError("no brand was given; the trial must know which brand it is for "
                         "before it generates anything")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log = TrialLog()
    budget = ClipBudget()
    ctx = TrialContext(settings, env, out_dir, prompt, log, budget,
                       browser_factory=browser_factory,
                       now=now, max_wait_seconds=max_wait_seconds,
                       poll_seconds=poll_seconds, brand=brand, saver=saver,
                       data_dir=data_dir, sheets_config=sheets_config)
    verdicts = []
    if dry_run:
        print("video-trial: dry run — the plan only, no browser is opened")
        print(f"  brand: {brand.slug} ({brand.name}) — generations go only to this brand's Drive folder and sheet")
        for key in keys:
            for line in plan_lines(key):
                print(line)
            for line in save_plan_lines(brand, key, prompt, ctx.run_date):
                print(line)
            state, line = check_cookies(key, env)
            print(f"  cookies ({DRIVERS[key]['cookies_secret']}): {line}")
            verdicts.append(verdict(key, "skipped", "dry run — no browser opened"))
    else:
        for key in keys:
            entry = run_site(key, ctx)
            verdicts.append(entry)
            print(verdict_line(entry))
    log_path = str(out_dir / "trial-log.jsonl")
    log.write_jsonl(log_path)
    mean = log.mean_human_score()
    # Only when something was actually browsed: a cookies check records an
    # entry with no dwell, and a "mean human score 0" for that would be noise.
    if mean is not None and any(e["dwell_seconds"] > 0 for e in log.entries):
        print(f"video-trial: mean human score {mean} over {len(log.entries)} logged action(s)")
    result = {"run_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
              "prompt": prompt, "brand": brand.slug, "dry_run": dry_run,
              "verdicts": verdicts}
    target = Path(verdicts_path) if verdicts_path else out_dir / "video_trial.json"
    try:
        if target.parent != Path("."):
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"video-trial: could not write the verdicts to {target} ({exc})")
        return verdicts, 1
    print(f"video-trial: verdicts written to {target}")
    return verdicts, 0


def trial_keys(site):
    """The sites a trial runs for one --site value. "all" is the video
    studios only; a named site is itself, video or image — an image studio
    is trialled by naming it, one at a time."""
    if site == "all":
        return list(VIDEO_KEYS)
    return [site]


def main(argv=None):
    """FOLLOW-UP 70 item 15: the run's result is the LAST line AND is picked up by the result-first block (it starts with RESULT:), so a failed or timed-out run never leaves an empty summary."""
    try:
        code = _main(argv)
    except SystemExit as exc:                                                                  # a refused argument keeps its exit (callers and tests read it), after the RESULT line
        print("video-trial: RESULT: FAILED, NOT the expected result: the arguments were refused (exit code " + str(exc.code) + ")")
        raise
    except Exception as exc:                                                                   # noqa: BLE001 - said, then re-raised as a failing exit code
        print(f"video-trial: RESULT: FAILED, NOT the expected result: {exc.__class__.__name__}: {str(exc)[:160]}")
        raise
    dry = "--dry-run" in (argv if argv is not None else sys.argv[1:])
    print("video-trial: RESULT: " + (("dry run finished, expected result: the plan was printed and no " + ("image" if "video" == "photo" else "generation") + " was made") if code == 0 and dry else "finished, expected result: the trial ran and its verdict is above" if code == 0 else f"FAILED, NOT the expected result (exit code {code}): the lines above say why"))
    return code


def _main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m contentintel.video_trial",
        description="One generation per site, go/no-go each, on dummy accounts through the existing "
                    "cookie-session method. Video studios make clips, image studios make images. "
                    "Drafts only, publishing OFF, free tiers only.")
    parser.add_argument("--site", choices=["all"] + list(ALL_KEYS), default="all",
                        help="one site, or all of them (each is judged on its own either way); "
                             "\"all\" is the video studios only — name an image studio to trial it")
    parser.add_argument("--brand", required=True,
                        help="the brand this trial is for (swoveralls, duderobe or defi_snacks); "
                             "the generation goes ONLY to that brand's Drive folder and sheet")
    parser.add_argument("--brands-dir", default="brands",
                        help="the folder holding the brand profiles (default: brands)")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT,
                        help="the prompt for the one generation (default: a brand-neutral scene)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan and the cookie checks only; never open a browser")
    parser.add_argument("--recon", action="store_true",
                        help="visit each site and capture its creation page (screenshot + HTML + a probe of "
                             "every selector the driver would use); never generate anything, never save to "
                             "Drive or a sheet — the captures are the board the drivers are built from")
    parser.add_argument("--recon-out", default=None,
                        help="where to write recon.json (default: <out>/recon.json)")
    parser.add_argument("--out", default="debug/video-trial",
                        help="where the clips, the trial log and the verdicts go")
    parser.add_argument("--verdicts", default=None,
                        help="where to write video_trial.json (default: <out>/video_trial.json)")
    parser.add_argument("--browser-config", default="browser.yaml",
                        help="the browser.yaml that holds the pacing, human and stealth blocks")
    parser.add_argument("--max-wait-seconds", type=int, default=None,
                        help="how long to poll for a finished generation (default: each driver's own limit)")
    parser.add_argument("--poll-seconds", type=int, default=DEFAULT_POLL_SECONDS,
                        help="how often to check whether the clip is finished")
    args = parser.parse_args(argv)
    if not args.recon and not args.prompt.strip():
        print("video-trial: the prompt is empty; give one with --prompt")
        return 1
    if args.max_wait_seconds is not None and args.max_wait_seconds < 1:
        print("video-trial: --max-wait-seconds must be at least 1")
        return 1
    if args.poll_seconds < 1:
        print("video-trial: --poll-seconds must be at least 1")
        return 1
    try:
        brand = resolve_brand(args.brand, args.brands_dir)
    except TrialError as exc:
        print(f"video-trial: {exc}")
        return 1
    try:
        settings = load_trial_settings(args.browser_config)
    except TrialError as exc:
        print(f"video-trial: {exc}")
        return 1
    if args.recon:
        # Recon captures any site — video studios and image studios alike.
        keys = list(ALL_KEYS) if args.site == "all" else [args.site]
        _, code = run_recon(keys, settings, os.environ, args.out,
                            brand=brand, recon_path=args.recon_out, dry_run=args.dry_run)
        return code
    # A trial runs any site: a video studio makes a clip, an image studio
    # makes an image. --site all is the video studios only; an image studio
    # is trialled by naming it.
    keys = trial_keys(args.site)
    _, code = run_trial(keys, args.prompt, settings, os.environ, args.out,
                        brand=brand, verdicts_path=args.verdicts, dry_run=args.dry_run,
                        max_wait_seconds=args.max_wait_seconds,
                        poll_seconds=args.poll_seconds)
    return code


if __name__ == "__main__":
    sys.exit(main())
