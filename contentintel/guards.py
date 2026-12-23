"""Guards: every protection that could stop or slow a request is an owner switch.

ANSWERS-21 (owner decision 22 Dec 2026, replaces "every guard OFF"): each guard has a CLASS. A destructive-protection guard (it keeps data from being overwritten or destroyed, or keeps the tool from fetching
private/internal addresses) is ON by default; an owner-decision guard (it would block the owner's own explicit call) stays OFF by default. The owner can still turn ANY guard ON or OFF in the Controls tab,
with `observatory controls`, or in observatory.yaml (services.guards.channels.<guard>), and code asks `guards.on("name")` at the moment it would act. Setting CONTENTINTEL_LEGACY_GUARDS=1 starts with every
guard ON, as Updates 1 to 40 behaved.

With the rest guard OFF a site that refuses is tried again a few times (the `retry` settings), and if it still does not work the result is marked failed and the run moves on to the next site.
"""
from __future__ import annotations

import os

GUARDS = {
    "robots_txt": "obey each site's robots.txt (OFF: robots.txt is not consulted before a request)",
    "private_address_block": "refuse addresses that point inside a private network, and local or internal host names (OFF: any address is fetched)",
    "rest_after_refusal": "rest a site or channel for hours or days after a refusal, rate limit or account warning (OFF: try again a few times, mark it failed, and move on)",
    "hosted_runner_block": "refuse to run browser-login channels (Instagram, Reddit, X and similar through OpenCLI) on a GitHub-hosted runner (OFF: try anyway)",
    "reddit_approval_required": "require a recorded Reddit approval before the official Reddit API route runs (OFF: it runs whenever the credentials exist)",
    "ideabank_no_shrink": "refuse to save an Idea Bank that has lost items the saved bank holds (an empty or failed Collect never overwrites a good Idea Bank) (OFF: whatever the run built is saved)",          # ANSWERS-21
}

DESTRUCTIVE = "destructive-protection"
OWNER = "owner-decision"
# ANSWERS-21: the class of every guard decides its default: destructive-protection ON, owner-decision OFF (the owner can turn any of them either way).
GUARD_CLASS = {
    "robots_txt": OWNER,                       # obeying robots.txt would refuse pages the owner asked for
    "private_address_block": DESTRUCTIVE,      # the owner asked for it ON (answers item 21): never fetch private/internal addresses
    "rest_after_refusal": OWNER,               # resting a route skips runs the owner asked for (note: it also spares the dummy account after a warning)
    "hosted_runner_block": OWNER,              # refusing to run on a GitHub runner blocks the owner's own runs
    "reddit_approval_required": OWNER,         # an approval gate the owner did not ask for
    "ideabank_no_shrink": DESTRUCTIVE,         # an empty or failed Collect never overwrites a good Idea Bank
}


def default(name):
    """ANSWERS-21: the shipped default of one guard: ON for a destructive-protection guard, OFF for an owner-decision guard; every guard ON with CONTENTINTEL_LEGACY_GUARDS=1."""
    return legacy() or GUARD_CLASS.get(name) == DESTRUCTIVE


def defaults():
    return {g: default(g) for g in GUARDS}


def summary_line():
    """ANSWERS-21: every guard with its class, its default and its value now, on one line (printed by `observatory controls` and the In-use audit)."""
    return "guards (ANSWERS-21: destructive-protection ON by default, owner-decision OFF by default; the owner can turn any of them on or off): " + "; ".join(
        f"{g} [{GUARD_CLASS[g]}] default {'ON' if default(g) else 'OFF'}, now {'ON' if on(g) else 'OFF'}" for g in GUARDS)


def legacy():
    """True when the environment asks for every guard to start ON."""
    return os.environ.get("CONTENTINTEL_LEGACY_GUARDS", "") == "1"


_state = None                                   # {guard: bool} once configured


def configure(source):
    """Set the guards from settings (a settings dict with services.guards), from a plain {guard: bool} dict (the worker process gets one in its job), or None to forget and reload lazily."""
    global _state
    if source is None:
        _state = None
        return
    if "services" in source:
        sec = source["services"].get("guards") or {}
        master = sec.get("enabled", True)
        channels = sec.get("channels") or {}
        _state = {g: bool(master and channels.get(g, default(g))) for g in GUARDS}          # ANSWERS-21: a guard the settings do not name takes its class default
    else:
        _state = {g: bool(source.get(g, default(g))) for g in GUARDS}


def snapshot():
    """The current state of every guard, for a job file sent to another process."""
    return {g: on(g) for g in GUARDS}


def on(name):
    """True when the owner has this guard ON (it may act). Unknown names are never ON."""
    global _state
    if name not in GUARDS:
        return False
    if _state is None:
        try:                                    # first use in this process: read the owner's settings once
            from . import services
            configure(services.load_settings(None, os.environ.get("CONTENTINTEL_DATA_DIR", "data")))
        except Exception:                       # noqa: BLE001 - a broken settings file must never stop a run: fall back to the defaults
            _state = defaults()                 # ANSWERS-21: the class defaults (destructive-protection ON)
    return _state[name]
