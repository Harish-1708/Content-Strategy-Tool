"""FOLLOW-UP 54: the layered duplicate gate (Muse research, Harish 2026-12-17: only new content stored, new variations never lost).

Cheapest layer first, stop at the first hit; one gate for every intake path, judged inside each brand's bank:
  0 canonical identity: the platform's own media id (TikTok video, Instagram shortcode, YouTube video, Reddit post, Meta ad) and the canonical address
  1 exact text: SHA-256 of the normalised text (case, emoji, hashtags, mentions, links, spacing ignored; the stored text is untouched)
  2 near-duplicate: word-shingle overlap through an inverted shingle index (exact Jaccard on the candidates that share shingles; at this bank size it is cheaper
    than MinHash signatures and gives the exact value MinHash only estimates)
  3 media: perceptual-hash distance, only when an item carries a hash
  4 mechanism: overlap of the mechanism and angle text for AI scout items, with an optional judge for the ambiguous band
A duplicate is not stored; its signal is merged into the original. An ambiguous variation is stored, labelled (near_copy_of, similarity) and clustered, never dropped.
Nothing is ever removed or overwritten here: a person's decision on the original is untouched, and a removed item stays in the seen set."""
import hashlib
import re
import os
import unicodedata
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import yaml

DEFAULTS = {"enabled": True, "layer_canonical": True, "layer_exact": True, "layer_near": True, "layer_media": True, "layer_semantic": True,
            "near_threshold": 0.92, "cross_creator_threshold": 0.95, "ambiguous_threshold": 0.65, "short_text_tokens": 6, "shingle_words": 3,
            "media_hamming": 5, "media_hamming_ambiguous": 10, "semantic_duplicate": 0.9, "semantic_ambiguous": 0.6, "reference_reuse_cap": 3,
            "carry_over": True, "merge_signal": True,
            "layer_embedding": True, "embedding_duplicate": 0.93, "embedding_ambiguous": 0.85}          # FOLLOW-UP 58: layer 5, meaning similarity (Jina embeddings, cached, backups): ON by default; it only acts when a provider key is set
TRACKING = ("utm_", "fbclid", "gclid", "igshid", "srsltid", "mc_", "ref", "si", "feature", "sessionid", "session", "sid", "cid", "_ga")
_PATTERNS = (("tiktok", re.compile(r"tiktok\.com/@[\w.]+/video/(\d+)")), ("instagram", re.compile(r"instagram\.com/(?:p|reel|reels|tv)/([\w-]+)")),
             ("youtube", re.compile(r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|embed/)|youtu\.be/)([\w-]{6,})")), ("reddit", re.compile(r"reddit\.com/r/\w+/comments/(\w+)")),
             ("meta_ads", re.compile(r"facebook\.com/ads/library/\?(?:[^#]*&)?id=(\d+)")))
_URL, _TAG, _MENTION = re.compile(r"https?://\S+|www\.\S+"), re.compile(r"[#@]\w+"), None


EMBEDDERS = []


def finish_embeddings():
    """FOLLOW-UP 58: called at the end of every run: saves each embedder's cache (only new or changed texts were embedded) and returns the lines to print (provider, embedded vs cached, tokens against the free allowance)."""
    lines = []
    for e in EMBEDDERS:
        e.save()
        lines += e.report()
    del EMBEDDERS[:]
    return lines


def load_config(path="quality.yaml"):
    cfg = dict(DEFAULTS)
    try:
        given = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("duplicate_gate") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        given = {}
    for key, value in given.items():
        if key in DEFAULTS and isinstance(value, bool) == isinstance(DEFAULTS[key], bool) and isinstance(value, (bool, int, float)):
            cfg[key] = value
    return cfg


def platform_id(url):
    """(platform, media id) read from the shape of the address, or None. No brand or site list: only the platforms' own address patterns."""
    for name, pattern in _PATTERNS:
        found = pattern.search(str(url or ""))
        if found:
            return name, found.group(1)
    return None


def canonical_url(url):
    """Lower-case host without www, default port and fragment dropped, tracking parameters dropped, identity parameters (v, id, p, ...) kept and sorted, no trailing slash."""
    text = str(url or "").strip()
    if not text:
        return ""
    parts = urlsplit(text if "//" in text else "//" + text)
    host = (parts.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    if parts.port and parts.port not in (80, 443):
        host += f":{parts.port}"
    keep = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if not any(k.lower() == t or k.lower().startswith(t) for t in TRACKING if t.endswith("_") or t.startswith("_")) and k.lower() not in TRACKING)
    path = parts.path.rstrip("/")
    return host + path + ("?" + urlencode(keep) if keep else "")


def normalise(text):
    """Text for COMPARISON only: NFKC, case-folded, links, hashtags and mentions removed, everything that is not a letter or digit turned into one space."""
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    text = _URL.sub(" ", text)
    stripped = " ".join(re.sub(r"[^\w]+|_", " ", _TAG.sub(" ", text)).split())
    if len(stripped.split()) < 3:                                                        # a post that is only hashtags and mentions is compared by those words, so two such posts are not both 'empty'
        return " ".join(re.sub(r"[^\w]+|_", " ", text).split())
    return stripped


def shingles(norm, size=3):
    words = norm.split()
    if len(words) < size:
        return frozenset(words)
    return frozenset(" ".join(words[i:i + size]) for i in range(len(words) - size + 1))


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def hamming(a, b):
    try:
        return bin(int(str(a), 16) ^ int(str(b), 16)).count("1")
    except ValueError:
        return 64


def phash(path):
    """64-bit perceptual hash (DCT) of an image file (a path or a file object) as 16 hex characters, or '' when it cannot be read."""
    try:
        from PIL import Image
        img = Image.open(path).convert("L").resize((32, 32))
        px = list(img.tobytes())
        n = 32
        try:
            import numpy as np                                                          # the fast path when numpy is installed
            a = np.asarray(px, dtype=float).reshape(n, n)
            k = np.arange(n)
            dct = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * n))
            low = [[float(x) for x in row] for row in (dct @ a @ dct.T)[:8, :8]]
        except ImportError:                                                             # FOLLOW-UP 76: numpy is NOT in requirements.txt, so the Tests job (and any workflow without it) got '' for every picture; the same transform in plain Python (8 x 8 low coefficients only) gives the hash there too
            import math
            c = [[math.cos(math.pi * (2 * x + 1) * u / (2 * n)) for x in range(n)] for u in range(8)]
            rows = [[sum(c[v][y] * px[y * n + x] for y in range(n)) for x in range(n)] for v in range(8)]
            low = [[sum(rows[v][x] * c[u][x] for x in range(n)) for u in range(8)] for v in range(8)]
        flat = [round(x, 6) for row in low for x in row]                                # AUDIT-FIX C02: the two paths add the same products in a different order (BLAS vs plain sums), so a coefficient that is mathematically 0 or tied (gradients, flat colour, symmetric shapes) came out as +-1e-10 noise and its bit differed between numpy and plain Python; rounding to 6 decimals (coefficients are sums of 0-255 pixels, real differences are far larger) makes both paths give the SAME hash
        rest = sorted(flat[1:])
        m = len(rest)
        med = rest[m // 2] if m % 2 else (rest[m // 2 - 1] + rest[m // 2]) / 2.0
        bits = [x > med for x in flat]
        return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"
    except Exception as e:                                                               # noqa: BLE001 - a picture that cannot be read simply has no hash
        _note_no_hash(e)
        return ""


_NO_HASH_SAID = set()


def _note_no_hash(err):
    """AUDIT-FIX C02: an empty hash was silent, so the picture layer was dead in production for weeks with no line in any run (0 of 3,787 items hashed). Say WHY once per run and reason."""
    why = f"{type(err).__name__}: {err}"[:160]
    if why not in _NO_HASH_SAID:
        _NO_HASH_SAID.add(why)
        print(f"picture hash: no hash for a picture ({why}); the picture duplicate layer skips it", flush=True)


def phash_bytes(data):
    """FOLLOW-UP 70 item 7: the perceptual hash of a picture held in memory (the live producer: ideabank.save_assets calls it for every picture it saves)."""
    import io
    return phash(io.BytesIO(data))


def body_of(item):
    return " ".join(str(item.get(k) or "") for k in ("title", "text"))


class Verdict:
    def __init__(self, kind, layer="", original="", similarity=None, note=""):
        self.kind, self.layer, self.original, self.similarity, self.note = kind, layer, original, similarity, note

    def __repr__(self):
        return f"Verdict({self.kind}, {self.layer}, {self.original}, {self.similarity})"


class Gate:
    """The seen set of one brand's bank. classify() judges one candidate; register() adds a stored one so later candidates in the same run are judged against it too."""

    def __init__(self, bank, cfg=None):
        self.cfg = cfg or load_config()
        self.pid, self.url, self.text, self.sets, self.inv, self.items, self.mech = {}, {}, {}, {}, {}, {}, {}
        for item in bank["items"].values():
            self.register(item)
        self.emb, self.emb_vecs, self.emb_hits = None, None, 0
        if self.cfg.get("layer_embedding", True) and self.cfg.get("enabled", True) and os.environ.get("CONTENTINTEL_EMBEDDINGS", "").lower() != "off":
            from . import embeddings as _EMB
            self.emb = _EMB.default()                                                      # None when no provider has its key: the layer is then inactive and the report says so
            if self.emb is not None and self.emb not in EMBEDDERS:
                EMBEDDERS.append(self.emb)

    def _embedding_pool(self):
        """{item id: vector} for the bank, all from ONE provider (embedded once, then cached by content hash + model + dimensions)."""
        if self.emb_vecs is None:
            from . import embeddings as _EMB
            texts = {iid: _EMB.text_of(it) for iid, it in self.items.items()}
            vec, prov = self.emb.vectors([t for t in texts.values() if t])
            self.emb_vecs = {iid: vec[t] for iid, t in texts.items() if t in vec}
            self.emb_provider = prov
        return self.emb_vecs

    def embedding_best(self, item):
        """(id, cosine) of the most similar bank item by meaning, or (None, 0.0) when the layer is inactive or no vector could be made. The candidate is embedded by the SAME provider as the bank."""
        if self.emb is None:
            return None, 0.0
        pool = self._embedding_pool()
        if not pool:
            return None, 0.0
        from . import embeddings as _EMB
        text = _EMB.text_of(item)
        vec, prov = self.emb.vectors([text]) if text else ({}, None)
        v = vec.get(text[:2000].strip())
        if not v or prov != getattr(self, "emb_provider", None):
            return None, 0.0
        best, sim = None, 0.0
        for iid, w in pool.items():
            if iid == item.get("id"):
                continue
            c = _EMB.cosine(v, w)
            if c > sim:
                best, sim = iid, c
        return best, sim


    def _keys(self, item):
        pid = platform_id(item.get("url"))
        if not pid and str(item.get("source_item_id") or "").count(":") == 1 and item.get("source_item_id").split(":")[0] in ("meta_ads", "tiktok", "instagram"):
            pid = tuple(item["source_item_id"].split(":"))
        norm = normalise(body_of(item))
        return pid, canonical_url(item.get("url")), norm

    def register(self, item):
        iid = item.get("id") or ""
        pid, url, norm = self._keys(item)
        self.items[iid] = item
        if pid:
            self.pid.setdefault(pid, iid)
        if url and "/" in url:
            self.url.setdefault(url, iid)
        if norm:
            self.text.setdefault(hashlib.sha256(norm.encode()).hexdigest(), iid)
            sh = shingles(norm, int(self.cfg["shingle_words"]))
            self.sets[iid] = (sh, len(norm.split()))
            for s in sh:
                self.inv.setdefault(s, set()).add(iid)
        if item.get("mechanism") or item.get("hook_line"):
            self.mech[iid] = frozenset(normalise(" ".join(str(item.get(k) or "") for k in ("mechanism", "hook_line", "concept"))).split())

    def classify(self, item):
        cfg = self.cfg
        if not cfg["enabled"]:
            return Verdict("new")
        pid, url, norm = self._keys(item)
        if cfg["layer_canonical"]:
            if pid and pid in self.pid:
                return Verdict("exact", "known id", self.pid[pid])
            if url and "/" in url and url in self.url:
                return Verdict("exact", "canonical address", self.url[url])
        tokens = len(norm.split())
        if cfg["layer_exact"] and norm and tokens >= cfg["short_text_tokens"]:
            digest = hashlib.sha256(norm.encode()).hexdigest()
            if digest in self.text:
                return Verdict("exact", "exact text", self.text[digest], 1.0)
        handle = str(item.get("handle") or "").lower()
        if cfg["layer_near"] and norm:
            sh = shingles(norm, int(cfg["shingle_words"]))
            cand = {}
            for s in sh:
                for iid in self.inv.get(s, ()):
                    cand[iid] = cand.get(iid, 0) + 1
            best, best_sim = None, 0.0
            for iid in cand:
                sim = jaccard(sh, self.sets[iid][0])
                if sim > best_sim:
                    best, best_sim = iid, sim
            if best is not None:
                orig = self.items[best]
                same = (str(orig.get("handle") or "").lower() == handle) or not handle or not str(orig.get("handle") or "")
                if tokens < cfg["short_text_tokens"] and not (same and handle and url and url == canonical_url(orig.get("url"))):
                    if best_sim >= cfg["ambiguous_threshold"]:                              # short generic text: a second signal is required to block; it is stored, labelled
                        return Verdict("ambiguous", "short text", best, round(best_sim, 3), "short text: overlap alone never blocks")
                elif best_sim >= (cfg["near_threshold"] if same else cfg["cross_creator_threshold"]):
                    return Verdict("near", "near-duplicate", best, round(best_sim, 3))
                elif best_sim >= cfg["ambiguous_threshold"]:
                    return Verdict("ambiguous", "variation" if same else "reposted by another creator", best, round(best_sim, 3))
        if cfg["layer_media"] and item.get("phash"):
            for iid, other in self.items.items():
                if other.get("phash"):
                    d = hamming(item["phash"], other["phash"])
                    if d <= cfg["media_hamming"]:
                        return Verdict("ambiguous" if handle != str(other.get("handle") or "").lower() or norm != normalise(body_of(other)) else "near", "same picture", iid, round(1 - d / 64, 3), f"picture hash distance {d}")
                    if d <= cfg["media_hamming_ambiguous"]:
                        return Verdict("ambiguous", "similar picture", iid, round(1 - d / 64, 3), f"picture hash distance {d}")
        if self.emb is not None and cfg.get("layer_embedding", True) and norm and tokens >= cfg["short_text_tokens"]:          # layer 5: the same MEANING in other words
            best, sim = self.embedding_best(item)
            if best is not None and sim >= cfg["embedding_duplicate"]:
                self.emb_hits += 1
                return Verdict("near", "same meaning (embedding)", best, round(sim, 3))
            if best is not None and sim >= cfg["embedding_ambiguous"]:
                return Verdict("ambiguous", "similar meaning (embedding)", best, round(sim, 3))
        return Verdict("new")

    def classify_mechanism(self, item, judge=None):
        """Layer 4 for AI scout items: the same mechanism and angle already in this brand's bank?"""
        cfg = self.cfg
        if not (cfg["enabled"] and cfg["layer_semantic"]):
            return Verdict("new")
        words = frozenset(normalise(" ".join(str(item.get(k) or "") for k in ("mechanism", "hook_line", "concept"))).split())
        if len(words) < 4:
            return Verdict("new")
        best, best_sim = None, 0.0
        via_emb = False                                                                    # FOLLOW-UP 73 item 7: the candidate came from the embedding's ambiguous band, not from shared words
        for iid, other in self.mech.items():
            sim = jaccard(words, other)
            if sim > best_sim:
                best, best_sim = iid, sim
        if (best is None or best_sim < cfg["semantic_ambiguous"]) and self.emb is not None and cfg.get("layer_embedding", True):
            ebest, esim = self.embedding_best(item)                                           # the words differ, the meaning may not: the embedding finds the same angle in other words
            if ebest is not None and esim >= cfg["embedding_duplicate"]:
                self.emb_hits += 1
                return Verdict("exact", "mechanism (same meaning, embedding)", ebest, round(esim, 3))
            if ebest is not None and esim >= cfg["embedding_ambiguous"]:
                best, best_sim, via_emb = ebest, max(esim, cfg["semantic_ambiguous"]), True
        if best is None or best_sim < cfg["semantic_ambiguous"]:
            return Verdict("new")
        if best_sim >= cfg["semantic_duplicate"] and not via_emb:                          # an embedding AMBIGUOUS match is never lifted to a rejection by the word-overlap line: it goes to the judge below
            return Verdict("exact", "mechanism", best, round(best_sim, 3))
        if judge is not None:
            try:
                same = judge(item, self.items[best])
            except Exception:                                                            # noqa: BLE001 - a judge that fails leaves the item stored and labelled
                same = None
            if same is True:
                return Verdict("near", "mechanism (judge: same angle)", best, round(best_sim, 3))
            if same is False:
                return Verdict("new", "mechanism (judge: different execution)", best, round(best_sim, 3))
        return Verdict("ambiguous", "mechanism (similar meaning, embedding)" if via_emb else "mechanism", best, round(best_sim, 3), "same mechanism, execution not judged")


def merge_signal(original, candidate, now, via=""):
    """What a duplicate still tells us goes into the ORIGINAL: seen again, fresher numbers, a longer run, how it was found. Decisions and scores are never touched."""
    original["seen_count"] = int(original.get("seen_count") or 1) + 1
    original["last_seen_at"] = now
    metrics, other = original.setdefault("metrics", {}), candidate.get("metrics") or {}
    for key, value in other.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > (metrics.get(key) or 0):
            metrics[key] = value
    if via:
        seen = original.setdefault("also_seen_via", [])
        if via not in seen and len(seen) < 5:
            seen.append(via)


def new_counts():
    return {"read": 0, "known_id": 0, "canonical_url": 0, "exact_text": 0, "near": 0, "media": 0, "mechanism": 0, "ambiguous": 0, "new": 0, "own": 0, "queued": 0, "carried": 0}


def count(counts, verdict):
    if verdict.kind == "new":
        counts["new"] += 1
    elif verdict.kind == "ambiguous":
        counts["ambiguous"] += 1
        counts["new"] += 1
    else:
        key = {"known id": "known_id", "canonical address": "canonical_url", "exact text": "exact_text", "near-duplicate": "near", "same picture": "media", "mechanism": "mechanism"}.get(verdict.layer, "near")
        counts[key] += 1


def label(item, verdict):
    item["near_copy_of"] = verdict.original
    item["near_copy_similarity"] = verdict.similarity
    item["near_copy_note"] = f"{verdict.layer}: kept as a labelled variation of {verdict.original}" + (f" ({verdict.note})" if verdict.note else "")


def accounting_line(brand, method, counts, extra=""):
    return (f"duplicate gate: {brand}: {method}: read {counts['read']} -> exact duplicate {counts['known_id'] + counts['canonical_url'] + counts['exact_text']} "
            f"(known id {counts['known_id']}, canonical address {counts['canonical_url']}, exact text {counts['exact_text']}) -> near-duplicate {counts['near']} -> same picture {counts['media']} "
            f"-> same mechanism {counts['mechanism']} -> ambiguous stored-labelled {counts['ambiguous']} -> genuinely new stored {counts['new']} -> own-brand {counts['own']} "
            f"-> queued over the cap {counts['queued']} (carried in from the last run: {counts['carried']})" + (f"; {extra}" if extra else ""))
