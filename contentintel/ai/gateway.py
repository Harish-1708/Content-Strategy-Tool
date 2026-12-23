"""The FreeLLMAPI gateway as a sidecar: build its configuration, start it on localhost, get its key, stop it, mask its logs.

Pinned by ai/gateway.lock.json (tag and full commit). The gateway never receives a secret that is not needed: only enabled
providers get a key. Every baseline model that is not on the approved-model allowlist is switched off in its configuration,
and its remote catalogue is disabled, so nothing outside version control can change what is routable.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

from ..safety import scrub
from .clients import default_http

ADMIN_EMAIL = "sidecar@localhost.invalid"
_SETUP_CODE = re.compile(r"(?i)(setup code:?\s*)[A-Z0-9]{6,}")
_UNIFIED_KEY = re.compile(r"freellmapi-[A-Za-z0-9_\-]{8,}")


class GatewayError(Exception):
    pass


def load_lock(path="ai/gateway.lock.json"):
    lock = json.loads(Path(path).read_text(encoding="utf-8"))
    commit = lock.get("gateway", {}).get("commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise GatewayError("the gateway pin must be a full 40-character commit hash")
    return lock


def _credential(provider, environ):
    values = [environ.get(name, "").strip() for name in provider.credential_env]
    if not provider.credential_env or not all(values):
        return None
    return ":".join(values)         # Cloudflare's adapter reads account_id:token


def build_config(registry, environ, baseline_models):
    """(config, report). baseline_models: {platform: [modelId, ...]} as shipped with the pinned gateway (docs/ai/provider_inventory.json)."""
    password = environ.get("FREEAPI_ADMIN_PASSWORD", "")
    if len(password) < 8:
        raise GatewayError("FREEAPI_ADMIN_PASSWORD (at least 8 characters) is required: without an admin the gateway prints an open setup code")
    keys, skipped, models = [], [], []
    for p in registry.providers.values():
        if p.id == "claude" or p.direct or p.omniroute:
            continue                                    # Claude, and providers with a direct client, are never sent through the gateway
        if not p.enabled:
            continue
        cred = _credential(p, environ)
        if cred is None and p.credential_env:
            skipped.append({"provider": p.id, "reason": "enabled, but no credential in the environment: " + ", ".join(p.credential_env)})
            continue
        if p.credential_env:
            keys.append({"platform": p.gateway_platform, "key": cred, "label": "actions", "enabled": True})
        else:                                           # a key-less provider (Kilo): an entry with no key makes the gateway store its own 'no-key' row; without one it reports 'no key configured for their platform'
            keys.append({"platform": p.gateway_platform, "label": "actions", "enabled": True})
    live = {k["platform"] for k in keys} | {p.gateway_platform for p in registry.providers.values() if p.enabled and not p.credential_env and p.id != "claude" and not p.direct and not p.omniroute}
    for platform, ids in sorted(baseline_models.items()):
        provider = next((p for p in registry.providers.values() if p.gateway_platform == platform), None)
        for model_id in ids:
            on = bool(provider and provider.enabled and platform in live and registry.model_ok(provider.id, model_id))
            models.append({"platform": platform, "modelId": model_id, "enabled": on, "fallbackEnabled": on})
    config = {"admin": {"email": ADMIN_EMAIL, "password": password}, "keys": keys, "models": models}
    return config, {"keys": [k["platform"] for k in keys], "skipped": skipped, "models_on": sum(1 for m in models if m["enabled"]), "models_off": sum(1 for m in models if not m["enabled"])}


def gateway_env(lock, environ, *, port, db_path, config):
    """The environment for the gateway process. Settings that must stay unset are removed, never inherited."""
    env = {k: v for k, v in environ.items() if k not in lock.get("must_stay_unset", [])}
    env.update(lock["required_env"])
    encryption = environ.get("FREEAPI_ENCRYPTION_KEY", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", encryption):
        raise GatewayError("FREEAPI_ENCRYPTION_KEY must be 64 hex characters")
    env.update({"PORT": str(port), "ENCRYPTION_KEY": encryption, "FREEAPI_DB_PATH": str(Path(db_path).resolve()), "FREEAPI_CONFIG_JSON": json.dumps(config)})
    return env


def redact_log(text):
    """A gateway log line with the first-run setup code, its own key and any provider secret hidden."""
    return scrub(_UNIFIED_KEY.sub("***", _SETUP_CODE.sub(lambda m: m.group(1) + "***", text)))


class Sidecar:
    def __init__(self, gateway_dir, lock, *, popen=subprocess.Popen, http=default_http, sleep=time.sleep, clock=time.monotonic):
        self.dir, self.lock, self.popen, self.http, self.sleep, self.clock = gateway_dir, lock, popen, http, sleep, clock
        self.proc, self.base_url, self.log_path = None, "", None

    def start(self, env, port, log_path):
        self.base_url, self.log_path = f"http://127.0.0.1:{port}", Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)          # the scratch folder (ai-work) may not exist yet: discover starts the gateway without `ai check` having made it
        self.proc = self.popen(["node", "server/dist/index.js"], cwd=self.dir, env=env, stdout=open(self.log_path, "w"), stderr=subprocess.STDOUT)
        return self

    def wait_ready(self, timeout=40):
        end = self.clock() + timeout
        while self.clock() < end:
            if self.proc.poll() is not None:
                raise GatewayError("the gateway exited while starting: " + self.log_tail())
            try:
                status, _, _ = self.http("GET", self.base_url + "/v1/models", headers={}, body=None, timeout=2)
                if status in (200, 401):
                    return
            except Exception:
                pass
            self.sleep(0.5)
        raise GatewayError("the gateway did not become ready in time: " + self.log_tail())

    def bootstrap(self, password):
        """Log in as the provisioned admin and read the unified key. Returns the key (never logged)."""
        status, body, _ = self.http("POST", self.base_url + "/api/auth/login", headers={"Content-Type": "application/json"},
                                    body={"email": ADMIN_EMAIL, "password": password}, timeout=20)
        token = body.get("token") if isinstance(body, dict) else None
        if status != 200 or not token:
            raise GatewayError(f"the gateway admin login failed ({status})")
        status, body, _ = self.http("GET", self.base_url + "/api/settings/api-key", headers={"Authorization": "Bearer " + token}, body=None, timeout=20)
        key = body.get("apiKey") if isinstance(body, dict) else None
        if status != 200 or not key:
            raise GatewayError(f"the gateway did not give its key ({status})")
        return key

    def admin_models(self, password):
        status, body, _ = self.http("POST", self.base_url + "/api/auth/login", headers={"Content-Type": "application/json"}, body={"email": ADMIN_EMAIL, "password": password}, timeout=20)
        status, rows, _ = self.http("GET", self.base_url + "/api/models", headers={"Authorization": "Bearer " + body["token"]}, body=None, timeout=20)
        return rows if isinstance(rows, list) else []

    def add_missing_models(self, password, registry, environ):
        """Add to the gateway every APPROVED model of a provider that is switched on here (it has its credential, or needs none) and that the pinned gateway's own catalogue does not hold, through the
        gateway's own add-model call. Newer models (Kilo's free routes, for one) therefore need no newer gateway pin. A model that is already there is left alone (HTTP 409 is fine); a provider that
        is not switched on gets nothing added, so no model is ever on without its credential. Returns (added, problems): lists of 'platform:model' and of 'platform:model (reason)'."""
        added, problems = [], []
        status, body, _ = self.http("POST", self.base_url + "/api/auth/login", headers={"Content-Type": "application/json"}, body={"email": ADMIN_EMAIL, "password": password}, timeout=20)
        token = body.get("token") if isinstance(body, dict) else None
        if status != 200 or not token:
            return added, [f"the admin login failed ({status})"]
        auth = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        status, rows, _ = self.http("GET", self.base_url + "/api/models", headers=auth, body=None, timeout=20)
        have = {(r.get("platform"), r.get("model_id") or r.get("modelId")) for r in (rows if isinstance(rows, list) else [])}
        for p in registry.providers.values():
            if p.id == "claude" or p.direct or p.omniroute or not p.enabled:
                continue
            if p.credential_env and _credential(p, environ) is None:
                continue                                    # no credential here: nothing of this provider is switched on, so nothing is added
            for m in p.models:
                if not m.approved or (p.gateway_platform, m.id) in have:
                    continue
                status, out, _ = self.http("POST", self.base_url + "/api/models", headers=auth, body={"platform": p.gateway_platform, "modelId": m.id, "displayName": m.id}, timeout=20)
                if status in (200, 201):
                    added.append(f"{p.gateway_platform}:{m.id}")
                elif status != 409:
                    reason = ((out or {}).get("error") or {}).get("message") if isinstance(out, dict) else ""
                    problems.append(f"{p.gateway_platform}:{m.id} (HTTP {status}{': ' + str(reason)[:100] if reason else ''})")
        return added, problems

    def isolate_models(self, password):
        """Make every enabled model its own group in the gateway. The gateway groups the same model across providers (gpt-oss-120b at Groq and at OpenRouter) and, when the provider asked first fails,
        quietly answers from another provider in the group, which this platform then has to refuse. Splitting each platform:model into its own group makes a request go to exactly that provider, so
        a failure shows its real error. Returns (ok, message); a gateway that does not offer this is not an error (the approval check still refuses a different provider)."""
        try:
            status, body, _ = self.http("POST", self.base_url + "/api/auth/login", headers={"Content-Type": "application/json"}, body={"email": ADMIN_EMAIL, "password": password}, timeout=20)
            token = body.get("token") if isinstance(body, dict) else None
            if status != 200 or not token:
                return False, f"the admin login failed ({status})"
            auth = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
            status, rows, _ = self.http("GET", self.base_url + "/api/models", headers=auth, body=None, timeout=20)
            members = sorted({f"{r['platform']}:{r.get('model_id') or r.get('modelId')}" for r in (rows if isinstance(rows, list) else []) if r.get("platform") and r.get("platform") != "custom" and (r.get("model_id") or r.get("modelId")) and r.get("enabled")})
            if status != 200 or not members:
                return False, f"no enabled models were listed ({status})"
            status, body, _ = self.http("PUT", self.base_url + "/api/settings/unify", headers=auth, body={"enabled": False, "overrides": {"merges": [], "splits": [{"member": m} for m in members]}}, timeout=20)
            if status != 200:
                return False, f"the gateway did not accept the grouping change ({status})"
            return True, f"{len(members)} model(s) are each their own group"
        except Exception as exc:                                  # noqa: BLE001 - never stops a run
            return False, f"{exc.__class__.__name__}: {str(exc)[:120]}"

    def log_tail(self, lines=12):
        try:
            return redact_log("".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines(True)[-lines:]))[:1500]
        except Exception:
            return ""

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except Exception:
                self.proc.kill()


def baseline_from_inventory(path="docs/ai/provider_inventory.json"):
    inv = json.loads(Path(path).read_text(encoding="utf-8"))
    return {p["id"]: [m["modelId"] for m in p["models"]] for p in inv["platforms"] if p["models"]}


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_ready(environ=None):
    environ = environ if environ is not None else os.environ
    return bool(environ.get("FREEAPI_ENCRYPTION_KEY") and environ.get("FREEAPI_ADMIN_PASSWORD"))


# ---- ANSWERS-15: the newest FreeLLMAPI build that WORKS, with the last known good build as the automatic fallback ------------------------------------------------
LAST_GOOD_FILE = "freellmapi_last_good.json"                                              # data/_shared/: written at run time by the build step's probe (never shipped in the repository)
VERSION_MARK = ".contentintel-gateway.json"                                               # inside the built gateway folder: which build this run uses, read by the AI notes


def read_last_good(shared_dir):
    """ANSWERS-15: {tag, commit, since} of the last FreeLLMAPI build that passed its probe here, or None (no record, unreadable, or not a full commit hash)."""
    try:
        d = json.loads((Path(shared_dir) / LAST_GOOD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not re.fullmatch(r"[0-9a-f]{40}", str(d.get("commit", ""))):
        return None
    return {"tag": str(d.get("tag") or ""), "commit": d["commit"], "since": str(d.get("since") or "")}


def record_last_good(shared_dir, tag, commit, now):
    """ANSWERS-15: remember a build that passed its probe. The file changes only when the build changes (so runs side by side do not fight over a date). Returns True when it was written."""
    if not re.fullmatch(r"[0-9a-f]{40}", str(commit or "")):
        return False
    old = read_last_good(shared_dir)
    if old and old["commit"] == commit:
        return False
    p = Path(shared_dir) / LAST_GOOD_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"tag": tag or "", "commit": commit, "since": str(now)[:10]}, indent=1) + "\n", encoding="utf-8")
    return True


def fallback_ref(shared_dir, lock):
    """ANSWERS-15: (commit, why) of the build to fall back to when the newest one fails: the last build that passed its probe here, else the pin in ai/gateway.lock.json (never a guess)."""
    good = read_last_good(shared_dir)
    if good:
        return good["commit"], f"the last known good build {good['tag'] or good['commit'][:10]} (passed its probe here since {good['since'] or '?'}; data/_shared/{LAST_GOOD_FILE})"
    pin = lock["gateway"]
    return pin["commit"], f"the pinned build {pin.get('tag') or pin['commit'][:10]} (ai/gateway.lock.json: no build has passed its probe here yet)"


def built_version(gateway_dir, lock=None, runner=subprocess.run):
    """ANSWERS-15: {tag, commit, pinned} of the built gateway folder: its commit (git), the release tag that points at it (read from the repository's tags; '' when none does) and whether it is the lock's pin."""
    def git(*a):
        done = runner(["git", "-C", str(gateway_dir), *a], capture_output=True, text=True, timeout=60)
        return done.stdout if done.returncode == 0 else ""
    commit = git("rev-parse", "HEAD").strip()
    tag = ""
    for line in git("ls-remote", "--tags", "origin").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == commit and "refs/tags/" in parts[1]:
            tag = parts[1].split("refs/tags/")[-1].replace("^{}", "")
            break
    pin = ((lock or {}).get("gateway") or {}).get("commit", "")
    return {"tag": tag, "commit": commit, "pinned": bool(commit) and commit == pin}


def version_text(v, source=""):
    """ANSWERS-15: 'v0.16.20 (commit 88b1b3744d, newest release)' for the log."""
    if not v or not v.get("commit"):
        return "unknown (the built folder has no readable commit)"
    what = {"latest": "the newest release", "fallback": "the fallback build"}.get(source, source)
    return f"{v.get('tag') or 'no release tag'} (commit {v['commit'][:10]}" + (", the pin in ai/gateway.lock.json" if v.get("pinned") else "") + (f", {what}" if what else "") + ")"


def probe_build(gateway_dir, lock, environ, registry, workdir, *, sidecar=None, baseline=None):
    """ANSWERS-15: start the BUILT gateway exactly as a run does (the real configuration, only enabled providers with their keys), wait until it answers, log in, read its key and list its models through
    that key: the calls this tool makes on every run. No provider is called and nothing is spent. Returns (ok, detail); the gateway is always stopped."""
    if not Path(gateway_dir, "server/dist/index.js").is_file():
        return False, f"nothing is built at {gateway_dir}"
    side = None
    try:
        config, _report = build_config(registry, environ, baseline if baseline is not None else baseline_from_inventory())
        port = free_port()
        side = sidecar or Sidecar(gateway_dir, lock)
        Path(workdir).mkdir(parents=True, exist_ok=True)
        side.start(gateway_env(lock, environ, port=port, db_path=Path(workdir) / "gateway-probe.db", config=config), port, Path(workdir) / "gateway-probe.log")
        side.wait_ready(timeout=60)
        key = side.bootstrap(environ["FREEAPI_ADMIN_PASSWORD"])
        status, body, _ = side.http("GET", side.base_url + "/v1/models", headers={"Authorization": "Bearer " + key}, body=None, timeout=20)
        if status != 200:
            return False, f"its model list did not answer through its own key (HTTP {status})"
        n = len(body.get("data") or []) if isinstance(body, dict) else 0
        return True, f"started, logged in, gave its key and listed {n} model(s)"
    except GatewayError as exc:
        return False, redact_log(str(exc))[:300]
    except Exception as exc:                                                              # noqa: BLE001 - a probe never stops the job; it only decides which build is used
        return False, f"{exc.__class__.__name__}: {redact_log(str(exc))[:200]}"
    finally:
        if side is not None:
            side.stop()


def write_mark(gateway_dir, version, source, probe_ok, detail):
    """ANSWERS-15: which build this run uses, kept in the built folder for the AI notes of the same job."""
    try:
        Path(gateway_dir, VERSION_MARK).write_text(json.dumps({**(version or {}), "source": source, "probe": "passed" if probe_ok else "FAILED", "detail": detail}) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_mark(gateway_dir):
    try:
        d = json.loads(Path(gateway_dir, VERSION_MARK).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError, TypeError):
        return None
