"""What a draft video is made FROM (Follow-up 16, N1, N2, N3, N5): the words it speaks, the words it searches footage with, the brand's own pictures, and where the finished draft is kept.
Nothing here names a brand: every function takes the brand slug and reads that brand's own saved files, so a new brand needs no code (N14)."""
import re
import urllib.parse
from pathlib import Path

LABELS = ("headline", "subline", "offer", "badge", "cta", "hook", "body", "caption", "voiceover", "on-screen")
_LABEL = re.compile(r"(?:^|(?<=\s))(" + "|".join(re.escape(l) for l in LABELS) + r")\s*:\s*", re.I)
STOP = {"the", "and", "with", "that", "this", "into", "from", "your", "for", "are", "one", "his", "her", "then", "subtly", "nearby", "both", "background", "blurred", "modern", "warm", "sleek", "smiling", "festive", "matching",
        "shot", "scene", "show", "close", "close-up", "wearing", "displayed", "holding", "reaching", "pick", "mini", "little", "small", "big", "very", "some", "over", "while", "like"}
DEFAULT_MAX_AGE_DAYS = 14                                            # how old the SEO terms may be before a draft says they are stale (mpt.yaml terms_max_age_days overrides)


def plain(text):
    """Typographic marks to plain ones: a curly apostrophe split a word in the draft's burned-in caption ("men' s"), and a dash read as a pause."""
    text = str(text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("‑", "-")
    text = text.replace("–", ", ").replace("—", ", ")
    return " ".join(text.split())


def clean_script(concept):
    """The words to SPEAK: the VALUES of a labelled card ("Headline: X Subline: Y Offer: Z ..."), never the labels. N5-1: MPT cut the labelled text at its punctuation, so each caption paired one field's value with the next field's
    LABEL ("30% off any amount Badge", "As seen on Shark Tank CTA"), and the voice read the labels aloud. A script with no labels (real spoken lines) is kept as it is. One sentence per value."""
    raw = str(concept.get("script") or "")
    pieces = _LABEL.split(raw)
    if len(pieces) < 3:
        return plain(raw)
    values = [plain(v).strip(" .!?;:,") for v in pieces[2::2]]
    values = [v for v in values if v]
    return (". ".join(values) + ".") if values else ""


def _words(text):
    return [w for w in re.findall(r"[a-z][a-z'-]{2,}", plain(text).lower()) if w not in STOP]


def seo_terms(store, slug, now=""):
    """(terms, stamp): the target keywords of the latest keyword_research the SEO lens saved for this brand, and when it was made. Read afresh on EVERY call: never a cached list (N3)."""
    data = (store.read_extra(slug, "stage_seo_lens") or {}) if hasattr(store, "read_extra") else {}
    for run in data.get("runs") or []:
        prop = ((run.get("proposals") or {}).get("keyword_research") or {})
        found = re.findall(r"keywords?:\s*([^\n]+)", str(prop.get("text") or ""), re.I)
        terms = []
        for line in found:
            for t in line.split(","):
                t = plain(t).strip(" .;").lower()
                if 2 <= len(t) <= 40 and t not in terms:
                    terms.append(t)
        if terms:
            return terms, {"source": "seo_lens keyword_research", "made_at": prop.get("at") or run.get("at") or "", "age_days": _age_days(prop.get("at") or run.get("at") or "", now)}
    return [], {"source": "none: the SEO lens has saved no keyword research for this brand", "made_at": "", "age_days": None}


def _age_days(then, now):
    from datetime import datetime
    try:
        a = datetime.fromisoformat(str(then).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(now).replace("Z", "+00:00")) if now else datetime.now(a.tzinfo)
        return max(0, (b - a).days)
    except (ValueError, TypeError):
        return None


def terms_for(concept, seo=(), board=None, limit=8):
    """Footage search PHRASES (Pixabay and Pexels search one term at a time, and "living" or "room" alone find nothing useful, N2): the product named in full, then what each storyboard shot shows, then the SEO keywords that
    share a word with the concept, then the concept's own visual direction. Whole phrases of at most three words; no brand word list."""
    out = []

    def add(t):
        t = " ".join(t.split()).strip(" ,.")
        if t and t not in out and len(t) > 2:
            out.append(t)
    product = re.sub(r"[-_]+", " ", str(concept.get("product") or "")).strip()
    pw = [w for w in product.split() if w not in STOP]
    if pw:
        add(" ".join(pw[-3:]))
        add(pw[-1])
    own = set(_words(" ".join(str(concept.get(k) or "") for k in ("name", "angle", "visual_direction", "product"))))
    for shot in ((board or {}).get("shots") or []):
        frag = [w for w in _words(shot.get("visual", ""))][:4]
        if frag:
            add(" ".join(frag[:3]))
    for t in seo:
        if own & set(_words(t)):
            add(" ".join(t.split()[:3]))
    for frag in re.split(r"[,;]| with | and ", plain(concept.get("visual_direction") or "")):
        w = _words(frag)
        if w:
            add(" ".join(w[:3]))
    return ", ".join(out[:limit])


def blocked_concepts(store, slug, brief_id):
    """{concept number: reason} for the concepts of this brief that the storyboard gate BLOCKED (N5-4): a blocked concept is never rendered."""
    sb = (store.read_extra(slug, "storyboard") or {}) if hasattr(store, "read_extra") else {}
    if not sb or (brief_id and sb.get("brief") and sb["brief"] != brief_id):
        return {}
    boards = {b.get("concept_no"): b for b in sb.get("boards") or []}
    out = {}
    for n in sb.get("blocked") or []:
        b = boards.get(n) or {}
        why = next((f.get("message", "") for f in b.get("findings") or [] if f.get("severity") == "error"), "the storyboard gate blocked it")
        out[int(n)] = why[:140]
    return out


def board_for(store, slug, brief_id, n):
    sb = (store.read_extra(slug, "storyboard") or {}) if hasattr(store, "read_extra") else {}
    if brief_id and sb.get("brief") and sb["brief"] != brief_id:
        return None
    return next((b for b in sb.get("boards") or [] if b.get("concept_no") == n), None)


def brand_pictures(board, products=(), limit=8):
    """The brand's OWN pictures for a concept, best first: the stills the storyboard chose for each shot (licence "brand-own"), then the product's other catalogue pictures. [(url, credit)]. Pollinations or stock pictures are never
    mixed in here: this is the product itself."""
    seen, out = set(), []
    for shot in ((board or {}).get("shots") or []):
        still = shot.get("still") or {}
        url = still.get("url") or ""
        if url and url not in seen and str(still.get("license", "")).startswith("brand"):
            seen.add(url)
            out.append((url, still.get("credit") or "brand"))
    for p in products:
        if not isinstance(p, dict) or p.get("excluded"):                                   # a stray non-product entry or a product the catalogue excluded is never a draft picture
            continue
        for url in ([p.get("primary_image")] + list(p.get("images") or [])):
            if url and isinstance(url, str) and url not in seen:
                seen.add(url)
                out.append((url, "catalogue"))
    return out[:limit]


def _as_real_jpeg(data):
    """M6: MPT fails the whole job when none of its local pictures opens ("no valid materials"), and a shop CDN may send WebP/AVIF under a .jpg name. Every picture is opened and re-saved as a real JPEG here; one that cannot be opened is dropped with the reason. (bytes, "") or (None, reason)."""
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            fmt = str(im.format or "").upper()
            if min(im.size) < 64:
                return None, "too small to animate"
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=92)
            return out.getvalue(), ("" if fmt == "JPEG" else f"converted from {fmt or 'an unknown format'}")
    except Exception as exc:                                                       # noqa: BLE001 - an unreadable picture is dropped, never fatal
        return None, f"not a readable picture ({exc.__class__.__name__})"


def frame_size(aspect):
    """The picture size of MPT's video_aspect ('9:16' -> 1080x1920, '16:9', '1:1'); None for anything else."""
    return {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}.get(str(aspect).strip())


def fit_to_frame(jpeg, size=(1080, 1920)):
    """F21 N5: (jpeg bytes, True when changed). MPT cover-crops a picture that is not the frame's shape (the bundle picture lost the ends of its headline) and bars it in black when it contracts it. A picture whose shape is more than 4% off the frame is laid whole, centred, on a blurred copy of itself that fills the frame, so nothing is cropped and no black bar shows. A picture already the right shape is returned untouched."""
    try:
        import io
        from PIL import Image, ImageFilter
        W, H = size
        with Image.open(io.BytesIO(jpeg)) as im:
            im = im.convert("RGB")
            w, h = im.size
            if abs((w / h) - (W / H)) / (W / H) <= 0.04:
                return jpeg, False
            cover = max(W / w, H / h)
            bg = im.resize((round(w * cover), round(h * cover)))
            left, top = (bg.width - W) // 2, (bg.height - H) // 2
            bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(36))
            contain = min(W / w, H / h)
            fg = im.resize((max(1, round(w * contain)), max(1, round(h * contain))))
            bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
            out = io.BytesIO()
            bg.save(out, "JPEG", quality=92)
            return out.getvalue(), True
    except Exception:                                                              # noqa: BLE001 - a picture that cannot be fitted is used as it is
        return jpeg, False


def fetch_pictures(urls, outdir, fetch, limit=8, converted=None, fit=None, fitted=None):
    """Save the pictures under outdir and return the local paths of those that came down whole (a path, never a link: MPT reads local materials from disk). [(path, credit)]."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    got, notes = [], []
    for i, (url, credit) in enumerate(urls[:limit], 1):
        try:
            data = fetch(url)
        except Exception as exc:                                                       # noqa: BLE001 - one picture failing must not stop the draft
            notes.append(f"{url[:60]}: {exc.__class__.__name__}")
            continue
        if not data or len(data) < 2000:
            notes.append(f"{url[:60]}: too small to be a picture")
            continue
        path = outdir / f"pic-{i:02d}.jpg"
        data, why = _as_real_jpeg(data)
        if data is None:
            notes.append(f"{url[:60]}: {why}")
            continue
        if fit:
            data, did = fit_to_frame(data, fit)
            if did and fitted is not None:
                fitted.append(path.name)
        if why and converted is not None:                                           # M6: say which pictures were re-saved, so the run log shows the conversion fired
            converted.append(why)
        path.write_bytes(data)
        got.append((str(path.resolve()), credit))
    return got, notes


def ai_filler_url(prompt, width=1080, height=1920):
    """A Pollinations picture address for a BACKGROUND or filler shot. Free, no key; its pictures carry the Pollinations mark and are non-commercial, so they are for drafts and backgrounds, never the product shot."""
    return "https://image.pollinations.ai/prompt/" + urllib.parse.quote(plain(prompt)[:300]) + f"?width={width}&height={height}&nologo=true&model=flux"


def materials_for(pictures, fillers=()):
    """MPT's `video_materials` list: brand pictures first, then filler. Each is a local file MPT animates (image_motion)."""
    return [{"provider": "local", "url": p, "duration": 0} for p, _c in list(pictures) + list(fillers)]


def freshness_note(stamp, max_age_days):
    age = stamp.get("age_days")
    if stamp.get("made_at") == "":
        return "terms: no SEO keywords saved for this brand, so the footage terms come from the storyboard and the brief only"
    if age is None:
        return f"terms: SEO keywords from {stamp.get('made_at')}"
    flag = f"STALE: older than the {max_age_days}-day cadence, run the SEO lens again" if age > max_age_days else f"fresh (cadence {max_age_days} days)"
    return f"terms: SEO keywords from {stamp['made_at'][:10]} ({age} day(s) old): {flag}"


def keep_in_drive(drive, brand_name, results, read_bytes, now):
    """N13/item 13: copy each finished draft to the brand's Drive folder (Drafts sub-folder, same brand-folder pattern as the other uploads) so it does not vanish with the 7-day run artifact. Proven by Drive's own size and checksum.
    Returns {label: drive link}; a failure is reported in `errors`, never raised."""
    from . import drive as D
    links, errors = {}, {}
    try:
        folder = drive.ensure_folder(drive.brand_folder(brand_name), "Drafts")
    except D.DriveError as exc:
        return {}, {"*": str(exc)[:160]}
    existing = {}
    try:
        existing = drive.list_files(folder)
    except D.DriveError:
        pass
    for r in results:
        path = r.get("path")
        if not path or r.get("passed") is False:
            continue
        name = D.safe_name(f"{now[:10]} {Path(path).name}")
        data = read_bytes(path)
        try:
            fid = existing.get(name)
            if not fid:
                fid = drive.upload(folder, name, data, "video/mp4")
            drive.verify(fid, data)
            links[r["label"]] = f"https://drive.google.com/file/d/{fid}/view"
        except D.DriveError as exc:
            errors[r["label"]] = str(exc)[:160]
    return links, errors
