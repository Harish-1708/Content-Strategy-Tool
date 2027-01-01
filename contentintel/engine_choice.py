"""ANSWERS L (1 Jan 2027, owner requirement): the BROWSER CHOICE the owner picks when he starts a workflow (the `browser` box of every workflow that opens a browser).

The workflow passes the box as the environment variable CONTENTINTEL_BROWSER (`${{ inputs.browser || 'auto' }}`), so a scheduled run, which has no box, is always `auto`.
  auto          today's behaviour, unchanged: public pages through bakeoff.yaml `chain` (agent-browser, Lightpanda, Chrome, with the automatic fall-back); logged-in pages through browser_accounts.yaml
                `logged_in_lanes.order` (Chrome first, then the backup lanes).
  chrome / lightpanda / obscura / agent-browser
                public pages are read with THAT engine only (Obscura too, though it is out of the chain as NO-GO: the owner wants to test it). When it fails the page is reported unread with that engine's own reason:
                there is no silent fall-back, so a test of one engine is an honest test of that engine.
                Logged-in pages are read with that lane only (chrome, lightpanda, obscura). agent-browser has no logged-in lane in this build (its logged-in reading is only the separate agent-browser-trial
                command), so logged-in pages keep the auto order and the run says so. Every safety rule of the lanes stays: a login wall or a challenge stops the read, never a second engine.
An unknown value is read as auto, and the run says so in a plain line. Nothing here logs in, hides what a browser is or changes the stealth layer: it only chooses which existing engine reads."""
import os

ENV = "CONTENTINTEL_BROWSER"
VALUES = ("auto", "chrome", "lightpanda", "obscura", "agent-browser")
PUBLIC_ENGINE = {"chrome": "chrome", "lightpanda": "lightpanda", "obscura": "obscura", "agent-browser": "agent_browser"}          # the box's word -> the engine name in bakeoff.yaml
LOGGED_IN_LANE = {"chrome": "chrome", "lightpanda": "lightpanda", "obscura": "obscura"}                                         # agent-browser is missing on purpose: no logged-in lane exists for it
NO_AB_LANE = ("agent-browser has no logged-in lane in this build (its logged-in reading is only the separate agent-browser-trial command in Stage tools), so logged-in pages are read with the auto order; "
              "nothing for you to do unless you want the trial: run Stage tools with action agent-browser-trial")
_ANNOUNCED = []


def current(environ=None):
    """(value, note): the browser choice of this run. note is '' or the plain line that says an unknown value was read as auto."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV) or "").strip()
    value = raw.lower().replace("_", "-")
    if not value:
        return "auto", ""
    if value not in VALUES:
        return "auto", f"browser choice: '{raw[:40]}' is not one of {', '.join(VALUES)}, so auto is used (today's engine order); start the run again and pick one of those to test one browser"
    return value, ""


def public_engine(value):
    """The bakeoff.yaml engine that reads every public page, or None for auto (the whole chain)."""
    return PUBLIC_ENGINE.get(value)


def logged_in_lane(value):
    """The logged-in lane that reads every logged-in page, or None (auto, and agent-browser, which has no logged-in lane)."""
    return LOGGED_IN_LANE.get(value)


def line(value, public_names, lane_names):
    """The one line per run: which browser choice, and what it means for public and logged-in pages."""
    return f"browser choice: {value} (public pages: {' -> '.join(public_names) or 'none'}; logged-in pages: {' -> '.join(lane_names) or 'none'})"


def plan(environ=None, *, chain_path=None, lanes_cfg=None):
    """(value, public engine names, logged-in lane names, notes) from the owner's files and this run's choice. Never raises: a file that cannot be read is named in the notes."""
    value, note = current(environ)
    notes = [note] if note else []
    try:
        from . import bakeoff, engines
        public = [n for n, _ in engines.load_chain(chain_path or bakeoff.CONFIG_FILE, choice=value)[0]]
    except Exception as exc:                                                                    # noqa: BLE001 - a report line never fails a run
        public = []
        notes.append(f"browser choice: the public engine chain could not be read ({exc.__class__.__name__})")
    try:
        from . import logged_in_lanes as LL
        lc = lanes_cfg if lanes_cfg is not None else LL.config()
        auto = [lane for lane in lc["order"] if lc["on"].get(lane, lane == "chrome")]
        if not lc.get("enabled"):
            auto = ["chrome"]
        forced = logged_in_lane(value)
        lanes = [forced] if (forced and lc.get("enabled")) else auto
    except Exception as exc:                                                                    # noqa: BLE001
        lanes = []
        notes.append(f"browser choice: the logged-in lane order could not be read ({exc.__class__.__name__})")
    if value == "agent-browser":
        notes.append("browser choice: " + NO_AB_LANE)
    return value, public, lanes, notes


def announce(out=print, environ=None, **kw):
    """Print the browser-choice line (and its notes) once per run (process). Returns True when it printed."""
    if _ANNOUNCED:
        return False
    _ANNOUNCED.append(True)
    value, public, lanes, notes = plan(environ, **kw)
    out(line(value, public, lanes))
    for n in notes:
        out(n)
    return True

