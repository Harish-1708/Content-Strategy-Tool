"""Stage 7 layer 2 (F17 item 26): the storyboard rendered to a silent draft clip, by ffmpeg alone.

No model, no credits, no outside render host: each shot's licensed still gets a slow zoom for the shot's seconds, the shot's on-screen line is burned in, and the shots are joined in order into one MP4. A shot with no still gets a plain brand-colour card with its line (said in the notes, never hidden). Spoken lines are NOT voiced here (the MoneyPrinterTurbo job voices and cuts drafts); this is the visual rough cut that follows the storyboard exactly, with a credits sidecar for every still it used.
"""
import json
import re
import subprocess
from pathlib import Path

WIDTH, HEIGHT, FPS = 1080, 1920, 25
FONT_CANDIDATES = ("/usr/share/fonts/opentype/inter/InterDisplay-Medium.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")


class RenderError(Exception):
    pass


def _font():
    for f in FONT_CANDIDATES:
        if Path(f).is_file():
            return f
    return ""


def _wrap(text, width=22):
    words, lines, cur = str(text or "").split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return "\n".join(lines + ([cur] if cur else []))


def shot_command(shot, still_path, out_path, text_file, ffmpeg="ffmpeg", font=""):
    """The ffmpeg command for one shot (a list): a zoom over the still (or a plain card when there is none), the on-screen line burned in."""
    secs = max(0.5, float(shot.get("seconds") or 3))
    frames = int(round(secs * FPS))
    drawtext = f"drawtext=textfile='{text_file}':fontcolor=white:fontsize=64:line_spacing=12:box=1:boxcolor=black@0.55:boxborderw=24:x=(w-text_w)/2:y=h*0.72" + (f":fontfile='{font}'" if font else "")
    if still_path:
        graph = f"scale={WIDTH * 2}:{HEIGHT * 2}:force_original_aspect_ratio=increase,crop={WIDTH * 2}:{HEIGHT * 2},zoompan=z='min(zoom+0.0007,1.15)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},{drawtext},format=yuv420p"
        return [ffmpeg, "-y", "-loglevel", "error", "-loop", "1", "-i", str(still_path), "-vf", graph, "-t", f"{secs:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-an", str(out_path)]
    graph = f"{drawtext},format=yuv420p"
    return [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x1c1c24:s={WIDTH}x{HEIGHT}:r={FPS}:d={secs:.2f}", "-vf", graph, "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-an", str(out_path)]


def render_board(board, outdir, fetch, runner=subprocess.run, ffmpeg="ffmpeg"):
    """Render one storyboard ({shots: [...]}) to <outdir>/concept-<n>.mp4. fetch(url) -> bytes. Returns {'video': path, 'seconds': float, 'shots': n, 'with_still': k, 'credits': [...], 'notes': [...]}. Raises RenderError when ffmpeg fails."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    no = board.get("concept_no", 1)
    notes, credits, parts, with_still = [], [], [], 0
    font = _font()
    for shot in board.get("shots") or []:
        n = shot["n"]
        still_path = None
        still = shot.get("still") or {}
        if still.get("url"):
            try:
                data = fetch(still["url"])
                if data and len(data) >= 2000:
                    still_path = outdir / f"c{no}-s{n:02d}.img"
                    still_path.write_bytes(data)
                    credits.append({"shot": n, "url": still["url"], "license": still.get("license", ""), "credit": still.get("credit", "")})
                    with_still += 1
                else:
                    notes.append(f"shot {n}: the still came down too small to be a picture: a plain card is used")
            except Exception as exc:                                                       # noqa: BLE001 - one picture failing never stops the clip
                notes.append(f"shot {n}: the still could not be fetched ({exc.__class__.__name__}): a plain card is used")
        else:
            notes.append(f"shot {n}: " + (still.get("missing") or "no still") + ": a plain card is used")
        text_file = outdir / f"c{no}-s{n:02d}.txt"
        text_file.write_text(_wrap(shot.get("on_screen") or shot.get("spoken") or ""), encoding="utf-8")
        part = outdir / f"c{no}-s{n:02d}.mp4"
        done = runner(shot_command(shot, still_path, part, text_file, ffmpeg, font), capture_output=True, text=True, timeout=180)
        if done.returncode != 0:
            raise RenderError(f"ffmpeg failed on shot {n} (exit {done.returncode}): {(done.stderr or '').strip()[-300:]}")
        parts.append(part)
    if not parts:
        raise RenderError("the storyboard has no shots to render")
    listing = outdir / f"c{no}-list.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    video = outdir / f"concept-{no}.mp4"
    done = runner([ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(video)], capture_output=True, text=True, timeout=180)
    if done.returncode != 0:
        raise RenderError(f"ffmpeg could not join the shots (exit {done.returncode}): {(done.stderr or '').strip()[-300:]}")
    (outdir / f"concept-{no}-credits.json").write_text(json.dumps({"concept": board.get("concept"), "credits": credits, "notes": notes}, indent=1), encoding="utf-8")
    return {"video": str(video), "seconds": round(sum(float(s.get("seconds") or 0) for s in board["shots"]), 1), "shots": len(parts), "with_still": with_still, "credits": credits, "notes": notes}


def probe_seconds(path, ffprobe="ffprobe", runner=subprocess.run):
    """The real length of a rendered file in seconds (None when it cannot be read): the proof the clip is whole."""
    done = runner([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=60)
    try:
        return round(float(re.findall(r"[\d.]+", done.stdout)[0]), 1)
    except (IndexError, ValueError):
        return None
