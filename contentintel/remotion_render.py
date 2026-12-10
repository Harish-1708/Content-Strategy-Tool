"""Stage 7 layer 3 (F24, Harish's instruction of 2026-12-10: "just implement it, I want to use it"): a storyboard rendered with Remotion.

Remotion is React code that is rendered to a video by a headless Chrome. The licence question is settled: Remotion is used by ONE person (Harish), which the Remotion Free License covers (individuals and companies of up to three people); it asks for no account, card, subscription or identity,
so none is used here. No model is called and no credit is spent. This module only PREPARES the render and RUNS it:

* the licensed stills the storyboard names are fetched and copied into a public folder (`stills/c<concept>-s<shot>.<ext>`, the extension chosen from the picture's own bytes), the props (`fps`, size, shots with their seconds, on-screen line and still) are written as JSON;
* `npx remotion render` is run inside the `remotion/` project (`src/Storyboard.tsx`) with those props and that folder, and the render is TIMED (the Python clock around the real command, plus the file's own length from ffprobe);
* a shot with no usable still is a plain card (said in the notes, never a guess), exactly as in the ffmpeg draft (layer 2, storyboard_render.py), which stays as the fallback and the quick draft.

Nothing is published. The clip is a draft: a run artifact, and a copy in the brand's Drive folder (Drafts) like the other renders.
"""
import json
import shutil
import subprocess
import time
from pathlib import Path

from .storyboard_render import RenderError, probe_seconds

FPS, WIDTH, HEIGHT = 30, 1080, 1920
PROJECT = Path(__file__).resolve().parent.parent / "remotion"
COMPOSITION = "Storyboard"
RENDER_TIMEOUT = 900


def sniff_extension(data):
    """The picture's own format from its first bytes ('' when it is not a picture Chrome can draw): a still is never trusted by its URL."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return ""


def build_props(board, public_dir, fetch):
    """(props, credits, notes): the stills fetched into <public_dir>/stills and the props JSON the composition reads. A still that cannot be fetched, is too small or is not a picture becomes a plain card, with a note."""
    public = Path(public_dir)
    (public / "stills").mkdir(parents=True, exist_ok=True)
    no = board.get("concept_no", 1)
    shots, credits, notes = [], [], []
    for shot in board.get("shots") or []:
        n = shot["n"]
        entry = {"n": n, "seconds": max(0.5, float(shot.get("seconds") or 3)), "on_screen": str(shot.get("on_screen") or shot.get("spoken") or "")}
        still = shot.get("still") or {}
        if still.get("url"):
            try:
                data = fetch(still["url"])
                ext = sniff_extension(data) if data else ""
                if data and len(data) >= 2000 and ext:
                    name = f"stills/c{no}-s{n:02d}.{ext}"
                    (public / name).write_bytes(data)
                    entry["still"] = name
                    credits.append({"shot": n, "url": still["url"], "license": still.get("license", ""), "credit": still.get("credit", "")})
                else:
                    notes.append(f"shot {n}: the still came down too small or is not a picture: a plain card is used")
            except Exception as exc:                                                       # noqa: BLE001 - one picture failing never stops the clip
                notes.append(f"shot {n}: the still could not be fetched ({exc.__class__.__name__}): a plain card is used")
        else:
            notes.append(f"shot {n}: " + (still.get("missing") or "no still") + ": a plain card is used")
        shots.append(entry)
    return {"fps": FPS, "width": WIDTH, "height": HEIGHT, "brand": str(board.get("brand") or ""), "shots": shots}, credits, notes


def command(props_path, out_path, public_dir, npx="npx", browser=""):
    """The `remotion render` command (a list), run with the remotion/ folder as the working directory."""
    cmd = [npx, "remotion", "render", "src/index.ts", COMPOSITION, str(out_path), f"--props={props_path}", f"--public-dir={public_dir}", "--log=info"]
    if browser:
        cmd += [f"--browser-executable={browser}"]
    return cmd


def render_board(board, outdir, fetch, runner=subprocess.run, clock=time.monotonic, project=None, npx="npx", browser="", probe=probe_seconds):
    """Render one storyboard to <outdir>/concept-<n>-remotion.mp4. Returns {'video', 'seconds' (planned), 'measured' (the file's own length or None), 'shots', 'with_still', 'frames', 'render_seconds' (the real time the render took), 'credits', 'notes', 'engine': 'remotion'}.
    Raises RenderError with the reason when the project is not installed, there are no shots, or Remotion fails."""
    project = Path(project or PROJECT)
    if not (project / "node_modules" / "remotion").is_dir():
        raise RenderError(f"Remotion is not installed here ({project / 'node_modules'} is missing): the workflow runs `npm ci` in the remotion/ folder first")
    if not board.get("shots"):
        raise RenderError("the storyboard has no shots to render")
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    no = board.get("concept_no", 1)
    public = outdir / f"c{no}-public"
    if public.exists():
        shutil.rmtree(public)
    props, credits, notes = build_props(board, public, fetch)
    props_path = outdir / f"c{no}-props.json"
    props_path.write_text(json.dumps(props, indent=1), encoding="utf-8")
    video = outdir / f"concept-{no}-remotion.mp4"
    started = clock()
    done = runner(command(props_path.resolve(), video.resolve(), public.resolve(), npx, browser), cwd=str(project), capture_output=True, text=True, timeout=RENDER_TIMEOUT)
    elapsed = round(clock() - started, 1)
    shutil.rmtree(public, ignore_errors=True)                                           # the fetched stills are only inputs: the run artifact keeps the clip, the props and the credits, not a copy of every picture
    if done.returncode != 0:
        raise RenderError(f"Remotion failed after {elapsed} s (exit {done.returncode}): {((done.stderr or '') + (done.stdout or '')).strip()[-500:]}")
    if not video.is_file() or video.stat().st_size < 1000:
        raise RenderError(f"Remotion exited cleanly after {elapsed} s but wrote no usable file ({video.name})")
    planned = round(sum(p["seconds"] for p in props["shots"]), 1)
    frames = sum(max(1, round(p["seconds"] * FPS)) for p in props["shots"])
    (outdir / f"concept-{no}-remotion-credits.json").write_text(json.dumps({"concept": board.get("concept"), "credits": credits, "notes": notes, "render_seconds": elapsed, "frames": frames}, indent=1), encoding="utf-8")
    return {"video": str(video), "seconds": planned, "measured": probe(video) if runner is subprocess.run else None, "shots": len(props["shots"]), "with_still": len(credits), "frames": frames,
            "render_seconds": elapsed, "credits": credits, "notes": notes, "engine": "remotion"}
