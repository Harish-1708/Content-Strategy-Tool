"""FOLLOW-UP 58 (Harish decision 2026-12-19: embeddings YES, Jina primary + backups): a meaning-similarity layer for the duplicate gate and the Inspiration candidate dedupe.
Providers in order (the first that answers wins; a failure / 429 / out-of-allowance moves to the next, never mixing vectors from different models in one comparison):
  1. Jina  jina-embeddings-v3 (existing JINA_API_KEY; 256 dimensions, Matryoshka)   WIRED NOW
  2. Cloudflare Workers AI @cf/baai/bge-m3 (CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN)   WIRED, dormant until the Phase 2 Cloudflare account's two secrets exist
  3. Voyage AI (VOYAGE_API_KEY; slow fallback: 3 RPM without a payment method)   WIRED, dormant until the key exists
  4. LOCAL BAAI/bge-small-en-v1.5 (fastembed, ONNX, 384 dimensions, no key, no allowance)   WIRED (FOLLOW-UP 60 item 6): used only when 1-3 cannot answer; the workflow installs fastembed and caches the model
     between runs (actions/cache on ~/.cache/fastembed), so the download is paid once. A run without fastembed installed simply has no local backup (said in the report line).
Every vector is cached by sha256(text) + model + dimensions in data/_shared/embeddings.json, only NEW or CHANGED texts are embedded, and each run prints the provider used, the texts embedded vs cached and the tokens used against
the free allowance (a local counter: Jina's own balance is not read here). Owner switch: quality.yaml duplicate_gate.layer_embedding (ON by default). Brand-agnostic."""
import hashlib
import json
import math
import os
from pathlib import Path

import requests

CACHE_PATH = "data/_shared/embeddings.json"
FREE_ALLOWANCE_TOKENS = 10_000_000                                                         # Jina's one-time free tokens (shared with Reader and Reranker), the counter's starting allowance
PROVIDERS = (
    {"name": "jina", "model": "jina-embeddings-v3", "dims": 256, "env": ("JINA_API_KEY",)},
    {"name": "cloudflare", "model": "@cf/baai/bge-m3", "dims": 1024, "env": ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")},
    {"name": "voyage", "model": "voyage-3.5-lite", "dims": 512, "env": ("VOYAGE_API_KEY",)},
    {"name": "local", "model": "BAAI/bge-small-en-v1.5", "dims": 384, "env": ()},
)
BATCH = 64


def _h(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class Embedder:
    def __init__(self, env=None, cache_path=CACHE_PATH, post=None, cache_limit=6000, local=None):
        self.env = os.environ if env is None else env
        self._local, self._local_model = local, None                                    # `local`: a callable (texts) -> vectors, for tests; None = fastembed when it is installed
        self.path, self.post, self.limit = Path(cache_path), post or requests.post, cache_limit
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("vectors", {})
        self.data.setdefault("tokens_used", 0)
        self.embedded, self.cached, self.notes, self.provider, self.dirty = 0, 0, [], None, False
        self.dead = set()
        self.loaded_tokens = int(self.data.get("tokens_used", 0))
        self.loaded_n = len(self.data["vectors"])

    def _local_ready(self):
        if self._local is not None:
            return True
        import importlib.util
        return importlib.util.find_spec("fastembed") is not None

    def available(self):
        return [p for p in PROVIDERS if all((self.env.get(k) or "").strip() for k in p["env"]) and p["name"] not in self.dead and (p["name"] != "local" or self._local_ready())]

    def _key(self, text, p):
        return f"{_h(text)}|{p['model']}|{p['dims']}"

    def _call_local(self, p, texts):
        if self._local is not None:
            return [list(v) for v in self._local(list(texts))]
        if self._local_model is None:
            from fastembed import TextEmbedding                                        # imported only when the local backup is actually needed (the model is loaded from the cache the workflow restores)
            self._local_model = TextEmbedding(model_name=p["model"], cache_dir=self.env.get("FASTEMBED_CACHE_PATH") or None)
        return [[float(x) for x in v] for v in self._local_model.embed(list(texts))]

    def _call(self, p, texts):
        if p["name"] == "local":
            return self._call_local(p, texts)
        if p["name"] == "jina":
            r = self.post("https://api.jina.ai/v1/embeddings", headers={"Authorization": "Bearer " + self.env["JINA_API_KEY"].strip(), "Content-Type": "application/json"},
                          json={"model": p["model"], "task": "text-matching", "dimensions": p["dims"], "input": list(texts)}, timeout=60)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            body = r.json()
            self.data["tokens_used"] += int((body.get("usage") or {}).get("total_tokens") or 0)
            return [d["embedding"] for d in sorted(body["data"], key=lambda d: d.get("index", 0))]
        if p["name"] == "cloudflare":
            url = f"https://api.cloudflare.com/client/v4/accounts/{self.env['CLOUDFLARE_ACCOUNT_ID'].strip()}/ai/run/{p['model']}"
            r = self.post(url, headers={"Authorization": "Bearer " + self.env["CLOUDFLARE_API_TOKEN"].strip()}, json={"text": list(texts)}, timeout=60)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            return r.json()["result"]["data"]
        r = self.post("https://api.voyageai.com/v1/embeddings", headers={"Authorization": "Bearer " + self.env["VOYAGE_API_KEY"].strip()},
                      json={"input": list(texts), "model": p["model"], "output_dimension": p["dims"]}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        body = r.json()
        self.data["tokens_used"] += int((body.get("usage") or {}).get("total_tokens") or 0)
        return [d["embedding"] for d in sorted(body["data"], key=lambda d: d.get("index", 0))]

    def vectors(self, texts):
        """({text: vector}, provider-name or None). ALL returned vectors come from ONE provider/model (compare within-model only): if the first provider fails part-way, every text is re-asked of the next provider."""
        texts = [t for t in dict.fromkeys(str(t or "").strip()[:2000] for t in texts) if t]
        if not texts:
            return {}, self.provider
        for p in self.available():
            out, need = {}, []
            for t in texts:
                v = self.data["vectors"].get(self._key(t, p))
                (out.__setitem__(t, v) if v else need.append(t))
            try:
                for i in range(0, len(need), BATCH):
                    batch = need[i:i + BATCH]
                    for t, v in zip(batch, self._call(p, batch)):
                        v = [round(float(x), 5) for x in v]
                        self.data["vectors"][self._key(t, p)] = v
                        out[t] = v
                        self.dirty = True
                        self.embedded += 1
            except Exception as exc:                                                       # noqa: BLE001 - a failing provider moves to the next; reason said once
                self.dead.add(p["name"])
                self.notes.append(f"embeddings: {p['name']} failed ({exc.__class__.__name__}: {str(exc)[:80]}); the next provider answers instead (vectors of different models are never mixed)")
                continue
            self.cached += len(texts) - len(need)
            self.provider = p["name"]
            return out, p["name"]
        self.notes.append("embeddings: no provider answered (none has its key set, or every one failed); the word-overlap layers decide alone")
        return {}, None

    def save(self):
        if not self.dirty:
            return
        try:                                                                                 # FOLLOW-UP 59 (live: 'embedded now 1235, 0 from the cache' on every brand): one embedder per brand each loaded the file at its start and the LAST to save overwrote the others. Now the file on disk is re-read and MERGED at save time.
            disk = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            disk = {}
        merged = dict(disk.get("vectors") or {})
        merged.update(self.data["vectors"])
        self.data["vectors"] = merged
        self.data["tokens_used"] = int(disk.get("tokens_used", 0)) + int(self.data.get("tokens_used", 0)) - self.loaded_tokens
        self.loaded_tokens = int(self.data["tokens_used"])
        vec = self.data["vectors"]
        if len(vec) > self.limit:                                                           # oldest first out: the cache stays small enough for the repository
            for k in list(vec)[:len(vec) - self.limit]:
                del vec[k]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass

    def report(self):
        left = max(0, FREE_ALLOWANCE_TOKENS - int(self.data.get("tokens_used", 0)))
        avail = self.available()
        used = self.provider or (f"{avail[0]['name']} (ready, not asked: nothing needed a vector in this run)" if avail else "none (no embedding key is set in this step: JINA_API_KEY, CLOUDFLARE_*, VOYAGE_API_KEY, and the local backup fastembed is not installed)")
        if self.provider == "local" or any(p["name"] == "local" for p in avail):
            used += f"; local backup {'USED' if self.provider == 'local' else 'ready'} (BAAI/bge-small-en-v1.5, 384 dimensions, cached by text+model+dimensions, its vectors are never compared with another model's)"
        return [f"embeddings: provider {used}; {self.embedded} text(s) embedded now, {self.cached} taken from the cache; tokens used so far {int(self.data.get('tokens_used', 0))}, about {left} of the {FREE_ALLOWANCE_TOKENS} free tokens left (a local counter); cache file {self.path} holds {len(self.data['vectors'])} vector(s) ({self.loaded_n} when this run started)"] + self.notes


def text_of(item):
    return " ".join(str(item.get(k) or "") for k in ("mechanism", "hook_line", "concept", "angle", "title", "text", "caption", "description"))[:1500].strip()


def default(env=None):
    """An Embedder, or None when no provider has its key (the layer then does nothing and says so)."""
    e = Embedder(env)
    return e if e.available() else None
