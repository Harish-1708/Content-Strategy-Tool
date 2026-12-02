"""The Motion Score and the Style Fingerprint of a video, measured with ffmpeg and nothing else (no Python packages).

The idea is the one in ReelMimic's perception scripts (https://github.com/edenfunf/reelmimic, MIT licence, copyright 2026 ReelMimic contributors: analyze.py and fingerprint.py's camera motion, frame difference, Lab colour and tension curve),
re-written small: ffmpeg decodes the video to a tiny raw RGB clip (48 x 27, 4 frames a second, at most 90 seconds) and plain Python reads it. What it does NOT do: optical flow, a plan comparison or beat matching (ReelMimic's own 1,900 lines).

Motion Score (0-100): how much the picture moves, from the frame-to-frame change with the cuts taken out (a cut is a change of shot, not motion), how much of the time something moves, and how strong the strongest moments are.
Style Fingerprint: the look (brightness, contrast, colour warmth, saturation, three dominant colours), the camera (static, pan, tilt or handheld, from how the picture shifts between frames), the rhythm (how even the shot lengths are) and the tension peaks (the times of the strongest change).
`pace.py` measures the shots and the sound; this adds what moves and how it looks. Reads a file, never a web address."""
import subprocess


W, H, FPS, MAX_SECONDS = 48, 27, 4, 90
CUT_DIFF = 0.22                     # mean difference (0-1) between two sampled frames above which the change is a cut, not motion
MOVE_DIFF = 0.012                   # below this the picture is still
SHIFT = 3                           # the most a column or row may shift between two frames (in thumbnail pixels) to count as camera movement


class StyleError(Exception):
    pass


def read_frames(path, runner=subprocess.run, timeout=240):
    """[bytes]: raw RGB frames of the first MAX_SECONDS seconds, W x H, FPS a second."""
    argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-an", "-t", str(MAX_SECONDS), "-vf", f"fps={FPS},scale={W}:{H}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        done = runner(argv, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise StyleError("ffmpeg is not installed here") from None
    except subprocess.TimeoutExpired:
        raise StyleError(f"ffmpeg did not finish within {timeout} seconds") from None
    data = done.stdout or b""
    size = W * H * 3
    frames = [data[i:i + size] for i in range(0, len(data) - size + 1, size)]
    if done.returncode != 0 or len(frames) < 3:
        raise StyleError("the video gave fewer than 3 frames to measure")
    return frames


def _gray(frame):
    return [(frame[i] * 299 + frame[i + 1] * 587 + frame[i + 2] * 114) // 1000 for i in range(0, len(frame), 3)]


def _diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255.0)


def _profile(gray, axis):
    if axis == "x":
        return [sum(gray[r * W + c] for r in range(H)) / H for c in range(W)]
    return [sum(gray[r * W + c] for c in range(W)) / W for r in range(H)]


def _shift(p, q):
    """The shift (in thumbnail pixels) of q against p that matches best, and how much better it is than no shift."""
    best, best_cost, zero_cost = 0, None, None
    for s in range(-SHIFT, SHIFT + 1):
        a, b = (p[s:], q[:len(q) - s]) if s >= 0 else (p[:len(p) + s], q[-s:])
        cost = sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))
        if s == 0:
            zero_cost = cost
        if best_cost is None or cost < best_cost:
            best, best_cost = s, cost
    return best, (zero_cost - best_cost)


def _hex(r, g, b):
    return f"#{int(r):02x}{int(g):02x}{int(b):02x}"


def measure(frames):
    """The Motion Score and the Style Fingerprint from decoded frames: a dict of plain numbers and words."""
    grays = [_gray(f) for f in frames]
    diffs = [_diff(a, b) for a, b in zip(frames, frames[1:])]                     # on all three colour channels: a cut from red to blue changes little in brightness but a lot in colour
    cut_idx = [i for i, d in enumerate(diffs) if d >= CUT_DIFF]
    moving = [d for d in diffs if d < CUT_DIFF]
    mean_move = sum(moving) / len(moving) if moving else 0.0
    active = sum(1 for d in moving if d >= MOVE_DIFF) / len(moving) if moving else 0.0
    ranked = sorted(moving, reverse=True)
    strong = sum(ranked[:max(1, len(ranked) // 10)]) / max(1, len(ranked[:max(1, len(ranked) // 10)])) if ranked else 0.0
    score = round(min(100.0, (min(mean_move / 0.08, 1.0) * 55) + (active * 25) + (min(strong / 0.2, 1.0) * 20)), 1)
    cadence = "still" if score < 12 else "calm" if score < 30 else "steady" if score < 55 else "busy" if score < 75 else "frantic"
    # camera: the picture sliding sideways or up and down between frames, away from cuts
    xs, ys = [], []
    for i in range(len(grays) - 1):
        if i in cut_idx or diffs[i] < MOVE_DIFF:
            continue
        sx, gx = _shift(_profile(grays[i], "x"), _profile(grays[i + 1], "x"))
        sy, gy = _shift(_profile(grays[i], "y"), _profile(grays[i + 1], "y"))
        if gx > 0.4:
            xs.append(sx)
        if gy > 0.4:
            ys.append(sy)
    moved = len(xs) + len(ys)
    share = moved / max(1, len([d for d in moving if d >= MOVE_DIFF]))
    ax, ay = (sum(xs) / len(xs) if xs else 0.0), (sum(ys) / len(ys) if ys else 0.0)
    if share < 0.25:
        camera = "static" if mean_move < 0.03 else "subject moves, camera still"
    elif abs(ax) >= abs(ay) * 1.5 and abs(ax) >= 0.5:
        camera = "pan " + ("left" if ax > 0 else "right")
    elif abs(ay) >= abs(ax) * 1.5 and abs(ay) >= 0.5:
        camera = "tilt " + ("up" if ay > 0 else "down")
    else:
        camera = "handheld or mixed"
    # look
    n = len(frames)
    lum, sat, warm, tot = [], [], 0.0, [0.0, 0.0, 0.0]
    bins = {}
    for f in frames[::max(1, n // 30)]:
        px = [(f[i], f[i + 1], f[i + 2]) for i in range(0, len(f), 3)]
        ys_ = [(r * 299 + g * 587 + b * 114) / 1000 for r, g, b in px]
        mean = sum(ys_) / len(ys_)
        lum.append((mean, (sum((y - mean) ** 2 for y in ys_) / len(ys_)) ** 0.5))
        sat.append(sum((max(p) - min(p)) / (max(p) or 1) for p in px) / len(px))
        for r, g, b in px:
            tot[0] += r
            tot[1] += g
            tot[2] += b
            key = (r // 64, g // 64, b // 64)
            c = bins.setdefault(key, [0, 0, 0, 0])
            c[0] += 1
            c[1] += r
            c[2] += g
            c[3] += b
    pixels = sum(c[0] for c in bins.values()) or 1
    warm = (tot[0] - tot[2]) / pixels / 255.0
    top = sorted(bins.values(), key=lambda c: -c[0])[:3]
    palette = [{"hex": _hex(c[1] / c[0], c[2] / c[0], c[3] / c[0]), "share": round(c[0] / pixels, 2)} for c in top]
    brightness = sum(m for m, _ in lum) / len(lum) / 255.0
    contrast = sum(s for _, s in lum) / len(lum) / 255.0
    saturation = sum(sat) / len(sat)
    # rhythm and tension
    edges = [0] + [i + 1 for i in cut_idx] + [len(frames)]
    lengths = [(b - a) / FPS for a, b in zip(edges, edges[1:]) if b > a]
    mean_len = sum(lengths) / len(lengths)
    cv = (sum((x - mean_len) ** 2 for x in lengths) / len(lengths)) ** 0.5 / mean_len if len(lengths) > 1 and mean_len else 0.0
    rhythm = "one shot" if len(lengths) < 2 else "even" if cv < 0.35 else "varied" if cv < 0.8 else "irregular"
    order = sorted(range(len(diffs)), key=lambda i: -diffs[i])
    peaks = []
    for i in order:
        if diffs[i] < MOVE_DIFF:
            break                                                      # a still picture has no tension peaks
        t = round((i + 1) / FPS, 1)
        if all(abs(t - p) >= 2.0 for p in peaks):
            peaks.append(t)
        if len(peaks) == 3:
            break
    return {"motion_score": score, "motion": {"cadence": cadence, "mean_change": round(mean_move, 4), "moving_share": round(active, 2), "strongest_moments": round(strong, 3)},
            "fingerprint": {"camera": camera, "brightness": round(brightness, 2), "contrast": round(contrast, 2), "warmth": round(warm, 2), "saturation": round(saturation, 2), "palette": palette,
                            "look": ("dark" if brightness < 0.3 else "bright" if brightness > 0.65 else "mid-tone") + (", warm" if warm > 0.06 else ", cool" if warm < -0.06 else ", neutral") + (", vivid" if saturation > 0.5 else ", muted" if saturation < 0.2 else ""),
                            "rhythm": rhythm, "shot_length_spread": round(cv, 2), "tension_peaks_s": peaks, "cuts_measured": len(cut_idx)},
            "seconds_measured": round(n / FPS, 1)}


def analyse(path, runner=subprocess.run):
    """The motion and style profile of a video file, or StyleError."""
    return measure(read_frames(path, runner))


def describe(profile):
    if not profile:
        return ""
    fp = profile["fingerprint"]
    return (f"motion {profile['motion_score']:g}/100 ({profile['motion']['cadence']}); camera: {fp['camera']}; look: {fp['look']}; rhythm: {fp['rhythm']}; "
            f"dominant colours {', '.join(c['hex'] for c in fp['palette'])}; tension peaks at {', '.join(f'{t:g}s' for t in fp['tension_peaks_s']) or 'none'}")


def distance(a, b):
    """How far apart two fingerprints are, 0 (the same) to 1 (opposite), from the look, the motion and the rhythm."""
    fa, fb = a["fingerprint"], b["fingerprint"]
    parts = [abs(fa["brightness"] - fb["brightness"]), abs(fa["contrast"] - fb["contrast"]), abs(fa["saturation"] - fb["saturation"]), min(1.0, abs(fa["warmth"] - fb["warmth"]) * 2),
             abs(a["motion_score"] - b["motion_score"]) / 100.0, min(1.0, abs(fa["shot_length_spread"] - fb["shot_length_spread"]))]
    return round(sum(parts) / len(parts), 3)
